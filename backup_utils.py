"""SQLite 在线热备、校验与本地预览图 ZIP 安全打包/恢复工具。"""

from __future__ import annotations

import os
import shutil
import sqlite3
import stat
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from database import Database


class BackupError(Exception):
    """创建数据备份包失败。"""


class RestoreError(BackupError):
    """校验或恢复数据备份包失败。"""


_IGNORED_PREVIEW_FILENAMES = frozenset({"thumbs.db", "desktop.ini"})
_ALLOWED_PREVIEW_EXTS = frozenset({".jpg", ".jpeg", ".png", ".webp", ".bmp"})
_MAX_RESTORE_UNCOMPRESSED_BYTES = 2 * 1024 * 1024 * 1024
_REQUIRED_TABLE_COLUMNS: dict[str, set[str]] = {
    "categories": {"id", "name", "is_pinned", "sort_order", "created_at"},
    "prompts": {
        "id",
        "category_id",
        "title",
        "prompt_text",
        "preview_filename",
        "original_path",
        "original_filename",
        "is_pinned",
        "sort_order",
        "created_at",
        "updated_at",
    },
    "settings": {"key", "value"},
}


def _should_include_preview_file(path: Path) -> bool:
    """过滤系统缓存与临时文件，仅打包真实预览图文件。"""
    if not path.is_file():
        return False
    lower_name = path.name.lower()
    if lower_name in _IGNORED_PREVIEW_FILENAMES:
        return False
    return not lower_name.endswith(".tmp")


@dataclass(frozen=True)
class BackupReport:
    """一次成功备份的统计信息。"""

    archive_path: Path
    db_bytes: int
    preview_count: int
    total_bytes: int


@dataclass(frozen=True)
class BackupSummary:
    """备份包校验通过后的摘要信息，用于二次确认展示。"""

    archive_path: Path
    category_count: int
    prompt_count: int
    preview_count: int
    missing_preview_count: int
    db_bytes: int
    archive_bytes: int


@dataclass(frozen=True)
class RestoreReport:
    """一次成功恢复的统计信息。"""

    archive_path: Path
    rollback_archive_path: Path
    category_count: int
    prompt_count: int
    preview_count: int
    missing_preview_count: int


def default_backup_filename(now: datetime | None = None) -> str:
    """生成带时间戳的默认备份压缩包文件名。"""
    current = now if now is not None else datetime.now()
    return f"PromptBook_backup_{current.strftime('%Y%m%d_%H%M%S')}.zip"


def default_pre_restore_filename(now: datetime | None = None) -> str:
    """生成恢复前自动回滚快照的默认文件名。"""
    current = now if now is not None else datetime.now()
    return f"PromptBook_pre_restore_{current.strftime('%Y%m%d_%H%M%S')}.zip"


def _unique_archive_path(directory: Path, filename: str) -> Path:
    """在回滚目录中生成不与已有文件冲突的目标 ZIP 路径。"""
    candidate = directory / filename
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    index = 1
    while True:
        alt = directory / f"{stem}_{index}{suffix}"
        if not alt.exists():
            return alt
        index += 1


def _parse_and_validate_archive_entries(
    archive: zipfile.ZipFile,
) -> tuple[zipfile.ZipInfo, list[tuple[zipfile.ZipInfo, str]]]:
    """校验 ZIP 目录结构、防路径穿越、防符号链接、防压缩炸弹。"""
    db_info: zipfile.ZipInfo | None = None
    preview_entries: list[tuple[zipfile.ZipInfo, str]] = []
    seen_preview_names: set[str] = set()
    total_uncompressed = 0

    for info in archive.infolist():
        mode = info.external_attr >> 16
        if stat.S_ISLNK(mode):
            raise RestoreError(f"备份包包含不安全的符号链接条目：{info.filename}")

        raw_name = info.filename.replace("\\", "/")
        if not raw_name or raw_name.startswith("/") or ":" in raw_name:
            raise RestoreError(f"备份包包含非法路径：{info.filename}")

        parts = [part for part in raw_name.split("/") if part not in ("", ".")]
        if any(part == ".." for part in parts):
            raise RestoreError(f"备份包包含路径穿越条目：{info.filename}")

        if info.file_size < 0:
            raise RestoreError(f"备份包条目大小异常：{info.filename}")
        total_uncompressed += info.file_size
        if total_uncompressed > _MAX_RESTORE_UNCOMPRESSED_BYTES:
            raise RestoreError("备份包解压后体积超过安全上限（2 GB），已拒绝导入。")

        if info.is_dir():
            continue

        normalized = "/".join(parts)
        if normalized == "data/prompts.db":
            if db_info is not None:
                raise RestoreError("备份包中存在重复的 data/prompts.db。")
            db_info = info
            continue

        if len(parts) == 3 and parts[0] == "data" and parts[1] == "previews":
            file_name = parts[2]
            lower_name = file_name.lower()
            if lower_name in _IGNORED_PREVIEW_FILENAMES or lower_name.endswith(".tmp"):
                continue
            ext = Path(file_name).suffix.lower()
            if ext not in _ALLOWED_PREVIEW_EXTS:
                raise RestoreError(
                    f"备份包的 previews/ 目录包含不支持的文件：{file_name}"
                )
            if lower_name in seen_preview_names:
                raise RestoreError(f"备份包包含重复的预览图文件名：{file_name}")
            seen_preview_names.add(lower_name)
            preview_entries.append((info, file_name))
            continue

        raise RestoreError(
            f"备份包不符合 PromptBook 标准 data/ 结构，发现多余条目：{info.filename}"
        )

    if db_info is None:
        raise RestoreError("备份包中缺少 data/prompts.db。")
    return db_info, preview_entries


def _inspect_sqlite_db(
    db_file: Path,
    available_previews: set[str],
) -> tuple[int, int, int]:
    """校验 SQLite 完整性、三张表及必需列名，并统计数据条数与缺失预览图数。"""
    conn = sqlite3.connect(str(db_file))
    try:
        integrity_row = conn.execute("PRAGMA integrity_check").fetchone()
        if not integrity_row or integrity_row[0] != "ok":
            raise RestoreError("备份包中的数据库完整性校验未通过。")

        existing_tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        for table_name, required_cols in _REQUIRED_TABLE_COLUMNS.items():
            if table_name not in existing_tables:
                raise RestoreError(f"备份数据库缺少必需的数据表：{table_name}")
            actual_cols = {
                row[1]
                for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()
            }
            missing_cols = sorted(required_cols - actual_cols)
            if missing_cols:
                raise RestoreError(
                    f"备份数据库表 {table_name} 缺少字段：{', '.join(missing_cols)}"
                )

        category_count = int(
            conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0]
        )
        prompt_count = int(
            conn.execute("SELECT COUNT(*) FROM prompts").fetchone()[0]
        )
        referenced_previews = [
            row[0]
            for row in conn.execute(
                "SELECT preview_filename FROM prompts WHERE preview_filename != ''"
            ).fetchall()
        ]
        missing_preview_count = sum(
            1 for name in referenced_previews if name not in available_previews
        )
        return category_count, prompt_count, missing_preview_count
    finally:
        conn.close()


def _stream_zip_entry(
    archive: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    destination: Path,
    *,
    remaining_budget: list[int] | None = None,
) -> int:
    """按白名单目标路径流式解压单个条目，并按实际读取字节数防压缩炸弹。"""
    written = 0
    chunk_size = 64 * 1024
    try:
        with archive.open(info, "r") as src, open(destination, "wb") as dst:
            while True:
                chunk = src.read(chunk_size)
                if not chunk:
                    break
                if remaining_budget is not None:
                    remaining_budget[0] -= len(chunk)
                    if remaining_budget[0] < 0:
                        raise RestoreError(
                            "备份包解压后体积超过安全上限（2 GB），已拒绝导入。"
                        )
                dst.write(chunk)
                written += len(chunk)
    except RestoreError:
        destination.unlink(missing_ok=True)
        raise
    return written


def inspect_backup_archive(archive_path: str | Path) -> BackupSummary:
    """校验 ZIP 备份包并返回摘要统计；任何不合法或损坏均抛出 RestoreError。"""
    target = Path(archive_path).expanduser().resolve()
    if not target.is_file():
        raise RestoreError(f"找不到备份文件：{target}")

    try:
        archive_bytes = target.stat().st_size
        remaining_budget = [_MAX_RESTORE_UNCOMPRESSED_BYTES]
        with zipfile.ZipFile(target, mode="r") as archive:
            db_info, preview_entries = _parse_and_validate_archive_entries(archive)
            with tempfile.TemporaryDirectory(prefix="promptbook_inspect_") as tmp_dir:
                temp_db_path = Path(tmp_dir) / "prompts.db"
                db_bytes = _stream_zip_entry(
                    archive,
                    db_info,
                    temp_db_path,
                    remaining_budget=remaining_budget,
                )
                available_previews = {name for _, name in preview_entries}
                category_count, prompt_count, missing_preview_count = (
                    _inspect_sqlite_db(temp_db_path, available_previews)
                )
        return BackupSummary(
            archive_path=target,
            category_count=category_count,
            prompt_count=prompt_count,
            preview_count=len(preview_entries),
            missing_preview_count=missing_preview_count,
            db_bytes=db_bytes,
            archive_bytes=archive_bytes,
        )
    except RestoreError:
        raise
    except (OSError, zipfile.BadZipFile, sqlite3.Error, ValueError) as exc:
        raise RestoreError(f"备份包校验失败：{exc}") from exc


def _restore_sqlite_from_file(db: Database, source_db_path: Path) -> None:
    """在线将 source_db_path 的完整内容原子恢复到现有 SQLite 连接中。"""
    if db.conn.in_transaction:
        db.conn.rollback()
    src_conn = sqlite3.connect(str(source_db_path))
    try:
        src_conn.backup(db.conn)
    finally:
        src_conn.close()
    db._create_tables()
    integrity_row = db.conn.execute("PRAGMA integrity_check").fetchone()
    if not integrity_row or integrity_row[0] != "ok":
        raise RestoreError("恢复后的数据库完整性校验未通过。")


def restore_data_backup(
    db: Database,
    previews_dir: str | Path,
    archive_path: str | Path,
    *,
    rollback_dir: str | Path | None = None,
) -> RestoreReport:
    """校验备份包、生成覆盖前自动回滚快照，并安全热恢复数据库与预览图。"""
    summary = inspect_backup_archive(archive_path)
    target_archive = summary.archive_path

    if rollback_dir is not None:
        target_rollback_dir = Path(rollback_dir).expanduser().resolve()
    else:
        target_rollback_dir = db.db_path.resolve().parent.parent / "backups"
    target_rollback_dir.mkdir(parents=True, exist_ok=True)
    rollback_zip = _unique_archive_path(
        target_rollback_dir, default_pre_restore_filename()
    )

    try:
        create_data_backup(db, previews_dir, rollback_zip)
    except BackupError as exc:
        raise RestoreError(f"生成覆盖前自动回滚快照失败，已取消恢复：{exc}") from exc

    previews_path = Path(previews_dir).resolve()
    new_previews_tmp: Path | None = None
    old_previews_bak: Path | None = None
    previews_swapped = False
    db_write_started = False

    try:
        previews_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="promptbook_restore_") as tmp_dir:
            staged_db = Path(tmp_dir) / "prompts.db"
            new_previews_tmp = Path(
                tempfile.mkdtemp(
                    prefix=".promptbook_restore_previews_",
                    dir=str(previews_path.parent),
                )
            )
            remaining_budget = [_MAX_RESTORE_UNCOMPRESSED_BYTES]
            with zipfile.ZipFile(target_archive, mode="r") as archive:
                db_info, preview_entries = _parse_and_validate_archive_entries(archive)
                _stream_zip_entry(
                    archive,
                    db_info,
                    staged_db,
                    remaining_budget=remaining_budget,
                )
                for info, file_name in preview_entries:
                    _stream_zip_entry(
                        archive,
                        info,
                        new_previews_tmp / file_name,
                        remaining_budget=remaining_budget,
                    )

            if previews_path.exists():
                old_previews_bak = Path(
                    tempfile.mkdtemp(
                        prefix=".promptbook_old_previews_",
                        dir=str(previews_path.parent),
                    )
                )
                shutil.rmtree(old_previews_bak)
                os.replace(previews_path, old_previews_bak)
            os.replace(new_previews_tmp, previews_path)
            new_previews_tmp = None
            previews_swapped = True

            db_write_started = True
            _restore_sqlite_from_file(db, staged_db)

        if old_previews_bak is not None and old_previews_bak.exists():
            try:
                shutil.rmtree(old_previews_bak)
            except OSError:
                pass
            old_previews_bak = None

        return RestoreReport(
            archive_path=target_archive,
            rollback_archive_path=rollback_zip,
            category_count=summary.category_count,
            prompt_count=summary.prompt_count,
            preview_count=summary.preview_count,
            missing_preview_count=summary.missing_preview_count,
        )
    except (OSError, zipfile.BadZipFile, sqlite3.Error, ValueError, RestoreError) as exc:
        # 尽力回滚 previews/ 目录
        if previews_swapped:
            try:
                if previews_path.exists():
                    shutil.rmtree(previews_path)
            except OSError:
                pass
        if new_previews_tmp is not None and new_previews_tmp.exists():
            try:
                shutil.rmtree(new_previews_tmp)
            except OSError:
                pass
        if old_previews_bak is not None and old_previews_bak.exists():
            try:
                if not previews_path.exists():
                    os.replace(old_previews_bak, previews_path)
            except OSError:
                pass

        # 若已开始覆盖数据库，尽力从自动回滚快照恢复旧数据库
        if db_write_started and rollback_zip.is_file():
            try:
                with tempfile.TemporaryDirectory(
                    prefix="promptbook_rollback_"
                ) as rb_dir:
                    rb_db = Path(rb_dir) / "prompts.db"
                    with zipfile.ZipFile(rollback_zip, mode="r") as rb_archive:
                        rb_info = rb_archive.getinfo("data/prompts.db")
                        _stream_zip_entry(rb_archive, rb_info, rb_db)
                    _restore_sqlite_from_file(db, rb_db)
            except (OSError, zipfile.BadZipFile, sqlite3.Error, KeyError, RestoreError):
                pass

        raise RestoreError(
            f"恢复备份失败：{exc}\n覆盖前自动回滚备份已保存至：{rollback_zip}"
        ) from exc


def create_data_backup(
    db: Database,
    previews_dir: str | Path,
    destination_zip: str | Path,
) -> BackupReport:
    """将数据库（在线热备）与全部预览图原子打包为标准 data/ 结构 ZIP。

    ZIP 内固定包含：
    - data/prompts.db
    - data/previews/<filename>（若预览目录存在）
    """
    target_zip = Path(destination_zip).expanduser()
    if target_zip.suffix.lower() != ".zip":
        target_zip = target_zip.with_name(f"{target_zip.name}.zip")
    target_zip = target_zip.resolve()

    previews_path = Path(previews_dir)
    temp_zip_path: Path | None = None

    try:
        target_zip.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="promptbook_backup_") as tmp_dir:
            temp_db_path = Path(tmp_dir) / "prompts.db"
            backup_conn = sqlite3.connect(str(temp_db_path))
            try:
                db.conn.backup(backup_conn)
            finally:
                backup_conn.close()

            db_bytes = temp_db_path.stat().st_size

            preview_files: list[Path] = []
            if previews_path.is_dir():
                preview_files = sorted(
                    (
                        item
                        for item in previews_path.iterdir()
                        if _should_include_preview_file(item)
                    ),
                    key=lambda item: item.name,
                )

            fd, raw_temp_zip = tempfile.mkstemp(
                prefix=".promptbook_backup_",
                suffix=".tmp",
                dir=str(target_zip.parent),
            )
            os.close(fd)
            temp_zip_path = Path(raw_temp_zip)

            with zipfile.ZipFile(temp_zip_path, mode="w") as archive:
                archive.write(
                    temp_db_path,
                    arcname="data/prompts.db",
                    compress_type=zipfile.ZIP_DEFLATED,
                )
                for file_path in preview_files:
                    archive.write(
                        file_path,
                        arcname=f"data/previews/{file_path.name}",
                        compress_type=zipfile.ZIP_STORED,
                    )

        os.replace(temp_zip_path, target_zip)
        temp_zip_path = None
        total_bytes = target_zip.stat().st_size
        return BackupReport(
            archive_path=target_zip,
            db_bytes=db_bytes,
            preview_count=len(preview_files),
            total_bytes=total_bytes,
        )
    except (OSError, sqlite3.Error, zipfile.BadZipFile, ValueError) as exc:
        if temp_zip_path is not None:
            try:
                temp_zip_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise BackupError(f"创建备份包失败：{exc}") from exc
