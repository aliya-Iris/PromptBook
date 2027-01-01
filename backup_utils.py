"""SQLite 在线热备与本地预览图 ZIP 安全打包工具。"""

from __future__ import annotations

import os
import sqlite3
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from database import Database


class BackupError(Exception):
    """创建数据备份包失败。"""


_IGNORED_PREVIEW_FILENAMES = frozenset({"thumbs.db", "desktop.ini"})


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


def default_backup_filename(now: datetime | None = None) -> str:
    """生成带时间戳的默认备份压缩包文件名。"""
    current = now if now is not None else datetime.now()
    return f"PromptBook_backup_{current.strftime('%Y%m%d_%H%M%S')}.zip"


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
