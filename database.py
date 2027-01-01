"""SQLite 数据层：主目录（categories）与次目录（prompts）。"""

from __future__ import annotations

import sqlite3
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def get_base_dir() -> Path:
    """返回程序所在目录；打包后取 exe 所在目录，否则取源码目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_resource_path(relative_path: str | Path) -> Path:
    """只读静态资源路径；用户数据仍走 get_base_dir()，绝不从 _MEIPASS 读写。"""
    relative = Path(relative_path)
    if getattr(sys, "frozen", False):
        bundle_dir = getattr(sys, "_MEIPASS", None)
        if bundle_dir:
            bundled = Path(bundle_dir) / relative
            if bundled.exists():
                return bundled
    return get_base_dir() / relative


def get_default_db_path() -> Path:
    return get_base_dir() / "data" / "prompts.db"


@dataclass(frozen=True)
class DeleteReport:
    """硬删除结果，供界面或后续图片模块清理预览图。"""

    deleted_prompts: int = 0
    preview_filenames: tuple[str, ...] = ()


class Database:
    """单线程桌面应用使用的 SQLite 封装。"""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else get_default_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.create_function(
            "pb_casefold",
            1,
            lambda value: value.casefold() if isinstance(value, str) else "",
            deterministic=True,
        )
        self._create_tables()

    def _create_tables(self) -> None:
        with self.conn:
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS categories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT UNIQUE NOT NULL,
                    is_pinned INTEGER DEFAULT 0,
                    sort_order INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS prompts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category_id INTEGER REFERENCES categories(id),
                    title TEXT NOT NULL,
                    prompt_text TEXT DEFAULT '',
                    preview_filename TEXT DEFAULT '',
                    original_path TEXT DEFAULT '',
                    original_filename TEXT DEFAULT '',
                    is_pinned INTEGER DEFAULT 0,
                    sort_order INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT
                )
                """
            )
            self.conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_prompts_category_order
                ON prompts (category_id, is_pinned DESC, sort_order ASC, id ASC)
                """
            )
            user_version = self.conn.execute("PRAGMA user_version").fetchone()[0]
            if user_version == 0:
                self.conn.execute("PRAGMA user_version = 1")

    def close(self) -> None:
        try:
            self.conn.close()
        except sqlite3.ProgrammingError:
            pass

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.close()

    @staticmethod
    def _clean_text(value: str, label: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{label}不能为空")
        return value.strip()

    @staticmethod
    def _as_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
        return dict(row) if row is not None else None

    # ---------- 设置（settings） ----------

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self.conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row is not None else default

    def set_setting(self, key: str, value: str) -> None:
        if not isinstance(key, str) or not key:
            raise ValueError("设置键不能为空")
        if not isinstance(value, str):
            raise TypeError("设置值必须是文本")
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO settings (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )

    @staticmethod
    def _split_partitions(
        rows: Sequence[sqlite3.Row | dict[str, Any]],
    ) -> tuple[list[int], list[int]]:
        pinned: list[int] = []
        normal: list[int] = []
        for row in rows:
            target = pinned if int(row["is_pinned"]) else normal
            target.append(int(row["id"]))
        return pinned, normal

    def _renumber_categories(self, ordered_ids: Sequence[int]) -> None:
        for order, category_id in enumerate(ordered_ids):
            self.conn.execute(
                "UPDATE categories SET sort_order = ? WHERE id = ?",
                (order, int(category_id)),
            )

    def _renumber_prompts(self, ordered_ids: Sequence[int]) -> None:
        for order, prompt_id in enumerate(ordered_ids):
            self.conn.execute(
                "UPDATE prompts SET sort_order = ? WHERE id = ?",
                (order, int(prompt_id)),
            )

    @staticmethod
    def _distinct_ids(ordered_ids: Sequence[int], label: str) -> list[int]:
        if isinstance(ordered_ids, (str, bytes)):
            raise ValueError(f"{label}顺序不合法")
        try:
            cleaned = [int(item) for item in ordered_ids]
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{label}顺序不合法") from exc
        if len(set(cleaned)) != len(cleaned):
            raise ValueError(f"{label}顺序中存在重复条目")
        return cleaned

    # ---------- 主目录（categories） ----------

    def list_categories(self) -> list[dict[str, Any]]:
        """按默认排序返回全部主目录，并附带各自包含的次目录数量。"""
        rows = self.conn.execute(
            """
            SELECT c.*,
                   (SELECT COUNT(*) FROM prompts p WHERE p.category_id = c.id)
                       AS subdirectory_count
            FROM categories c
            ORDER BY c.is_pinned DESC, c.sort_order ASC, c.id ASC
            """
        ).fetchall()
        return [dict(row) for row in rows]

    def get_category(self, category_id: int) -> dict[str, Any] | None:
        row = self.conn.execute(
            """
            SELECT c.*,
                   (SELECT COUNT(*) FROM prompts p WHERE p.category_id = c.id)
                       AS subdirectory_count
            FROM categories c
            WHERE c.id = ?
            """,
            (category_id,),
        ).fetchone()
        return self._as_dict(row)

    def create_category(self, name: str) -> int:
        """新建主目录：强制普通区、未置顶，并追加到当前末尾。"""
        clean_name = self._clean_text(name, "主目录名称")
        with self.conn:
            cursor = self.conn.execute(
                """
                INSERT INTO categories (name, is_pinned, sort_order)
                SELECT ?, 0, COALESCE(MAX(sort_order) + 1, 0)
                FROM categories
                """,
                (clean_name,),
            )
        return int(cursor.lastrowid)

    def rename_category(self, category_id: int, new_name: str) -> bool:
        clean_name = self._clean_text(new_name, "主目录名称")
        with self.conn:
            cursor = self.conn.execute(
                "UPDATE categories SET name = ? WHERE id = ?",
                (clean_name, category_id),
            )
        return cursor.rowcount > 0

    def count_prompts(self, category_id: int) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) AS total FROM prompts WHERE category_id = ?",
            (category_id,),
        ).fetchone()
        return int(row["total"])

    def delete_category(self, category_id: int) -> DeleteReport:
        """硬删除主目录及其全部次目录，返回需要清理的预览文件名。"""
        with self.conn:
            rows = self.conn.execute(
                """
                SELECT preview_filename FROM prompts
                WHERE category_id = ?
                ORDER BY id ASC
                """,
                (category_id,),
            ).fetchall()
            exists = self.conn.execute(
                "SELECT 1 FROM categories WHERE id = ?", (category_id,)
            ).fetchone()
            if exists is None:
                return DeleteReport()
            self.conn.execute(
                "DELETE FROM prompts WHERE category_id = ?", (category_id,)
            )
            self.conn.execute("DELETE FROM categories WHERE id = ?", (category_id,))
        previews = tuple(
            row["preview_filename"]
            for row in rows
            if row["preview_filename"]
        )
        return DeleteReport(deleted_prompts=len(rows), preview_filenames=previews)

    def set_category_pinned(self, category_id: int, is_pinned: bool) -> bool:
        """置顶放到置顶区末尾；取消置顶放到普通区末尾。"""
        desired = 1 if is_pinned else 0
        with self.conn:
            rows = self.conn.execute(
                """
                SELECT id, is_pinned FROM categories
                ORDER BY is_pinned DESC, sort_order ASC, id ASC
                """
            ).fetchall()
            target = next(
                (row for row in rows if int(row["id"]) == int(category_id)), None
            )
            if target is None:
                return False
            if int(target["is_pinned"]) == desired:
                return True
            pinned_ids, normal_ids = self._split_partitions(rows)
            pinned_ids = [item for item in pinned_ids if item != int(category_id)]
            normal_ids = [item for item in normal_ids if item != int(category_id)]
            if desired:
                pinned_ids.append(int(category_id))
            else:
                normal_ids.append(int(category_id))
            self.conn.execute(
                "UPDATE categories SET is_pinned = ? WHERE id = ?",
                (desired, int(category_id)),
            )
            self._renumber_categories(pinned_ids + normal_ids)
        return True

    def reorder_categories(
        self, is_pinned: bool, ordered_ids: Sequence[int]
    ) -> bool:
        """只重排指定分区；other partition 的顺序与置顶状态保持不变。"""
        desired = self._distinct_ids(ordered_ids, "主目录")
        with self.conn:
            rows = self.conn.execute(
                """
                SELECT id, is_pinned FROM categories
                ORDER BY is_pinned DESC, sort_order ASC, id ASC
                """
            ).fetchall()
            pinned_ids, normal_ids = self._split_partitions(rows)
            expected = pinned_ids if is_pinned else normal_ids
            if len(desired) != len(expected) or set(desired) != set(expected):
                raise ValueError("只能在同一个分区内调整主目录顺序")
            ordered = (
                desired + normal_ids if is_pinned else pinned_ids + desired
            )
            self._renumber_categories(ordered)
        return True

    def migrate_prompts_and_delete_category(
        self, source_category_id: int, target_category_id: int
    ) -> bool:
        """把来源主目录的全部次目录迁到目标后删掉空来源，不删除预览图。"""
        source_id = int(source_category_id)
        target_id = int(target_category_id)
        if source_id == target_id:
            raise ValueError("迁移目标不能是当前主目录")
        with self.conn:
            source = self.conn.execute(
                "SELECT 1 FROM categories WHERE id = ?", (source_id,)
            ).fetchone()
            if source is None:
                return False
            target = self.conn.execute(
                "SELECT 1 FROM categories WHERE id = ?", (target_id,)
            ).fetchone()
            if target is None:
                raise ValueError("目标主目录不存在")

            source_rows = self.conn.execute(
                """
                SELECT id, is_pinned FROM prompts
                WHERE category_id = ?
                ORDER BY is_pinned DESC, sort_order ASC, id ASC
                """,
                (source_id,),
            ).fetchall()
            target_rows = self.conn.execute(
                """
                SELECT id, is_pinned FROM prompts
                WHERE category_id = ?
                ORDER BY is_pinned DESC, sort_order ASC, id ASC
                """,
                (target_id,),
            ).fetchall()
            moved_pinned, moved_normal = self._split_partitions(source_rows)
            target_pinned, target_normal = self._split_partitions(target_rows)
            final_order = (
                target_pinned
                + moved_pinned
                + target_normal
                + moved_normal
            )
            self.conn.execute(
                """
                UPDATE prompts
                SET category_id = ?, updated_at = CURRENT_TIMESTAMP
                WHERE category_id = ?
                """,
                (target_id, source_id),
            )
            self._renumber_prompts(final_order)
            self.conn.execute(
                "DELETE FROM categories WHERE id = ?", (source_id,)
            )
        return True

    # ---------- 搜索 ----------

    def search(self, query: str) -> dict[str, list[dict[str, Any]]]:
        """只对主目录名、次目录标题、原文件名做 Unicode 大小写不敏感子串搜索。"""
        needle = query.strip().casefold() if isinstance(query, str) else ""
        if not needle:
            return {"categories": [], "prompts": []}

        category_rows = self.conn.execute(
            """
            SELECT c.*,
                   (SELECT COUNT(*) FROM prompts p WHERE p.category_id = c.id)
                       AS subdirectory_count
            FROM categories c
            WHERE instr(pb_casefold(c.name), ?) > 0
            ORDER BY c.is_pinned DESC, c.sort_order ASC, c.id ASC
            """,
            (needle,),
        ).fetchall()
        prompt_rows = self.conn.execute(
            """
            SELECT p.*, c.name AS category_name
            FROM prompts p
            JOIN categories c ON c.id = p.category_id
            WHERE instr(pb_casefold(p.title), ?) > 0
               OR instr(pb_casefold(p.original_filename), ?) > 0
            ORDER BY c.is_pinned DESC, c.sort_order ASC, c.id ASC,
                     p.is_pinned DESC, p.sort_order ASC, p.id ASC
            """,
            (needle, needle),
        ).fetchall()
        return {
            "categories": [dict(row) for row in category_rows],
            "prompts": [dict(row) for row in prompt_rows],
        }

    # ---------- 次目录 / 提示词条目（prompts） ----------

    def list_prompts(self, category_id: int) -> list[dict[str, Any]]:
        """按默认排序返回某个主目录下的全部次目录。"""
        rows = self.conn.execute(
            """
            SELECT * FROM prompts
            WHERE category_id = ?
            ORDER BY is_pinned DESC, sort_order ASC, id ASC
            """,
            (category_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def get_prompt(self, prompt_id: int) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM prompts WHERE id = ?", (prompt_id,)
        ).fetchone()
        return self._as_dict(row)

    def create_prompt(
        self,
        category_id: int,
        title: str,
        preview_filename: str = "",
        original_path: str = "",
        original_filename: str = "",
    ) -> int:
        """新建次目录：默认未置顶并追加到末尾，可同时写入图片元数据。"""
        clean_title = self._clean_text(title, "次目录标题")
        image_values = (preview_filename, original_path, original_filename)
        if not all(isinstance(value, str) for value in image_values):
            raise TypeError("图片元数据必须是文本")
        with self.conn:
            cursor = self.conn.execute(
                """
                INSERT INTO prompts (
                    category_id, title, preview_filename, original_path,
                    original_filename, is_pinned, sort_order
                )
                SELECT ?, ?, ?, ?, ?, 0, COALESCE(MAX(sort_order) + 1, 0)
                FROM prompts
                WHERE category_id = ?
                """,
                (category_id, clean_title, *image_values, category_id),
            )
        return int(cursor.lastrowid)

    def update_prompt_title(self, prompt_id: int, title: str) -> bool:
        clean_title = self._clean_text(title, "次目录标题")
        with self.conn:
            cursor = self.conn.execute(
                """
                UPDATE prompts
                SET title = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (clean_title, prompt_id),
            )
        return cursor.rowcount > 0

    def update_prompt_info(
        self,
        prompt_id: int,
        *,
        title: str | None = None,
        preview_filename: str | None = None,
        original_path: str | None = None,
        original_filename: str | None = None,
    ) -> bool:
        """原子更新标题和/或三项图片元数据，不碰正文、置顶与排序。

        图片三项要么同时提供，要么全部省略（None）；传空字符串表示清空。
        """
        fields: list[str] = []
        params: list[Any] = []
        if title is not None:
            fields.append("title = ?")
            params.append(self._clean_text(title, "次目录标题"))

        image_values = (preview_filename, original_path, original_filename)
        if any(value is not None for value in image_values):
            if any(value is None for value in image_values):
                raise ValueError("预览文件名、原路径和原文件名必须同时提供")
            if not all(isinstance(value, str) for value in image_values):
                raise TypeError("图片元数据必须是文本")
            fields.extend(
                [
                    "preview_filename = ?",
                    "original_path = ?",
                    "original_filename = ?",
                ]
            )
            params.extend(image_values)

        if not fields:
            return self.get_prompt(prompt_id) is not None

        fields.append("updated_at = CURRENT_TIMESTAMP")
        params.append(prompt_id)
        with self.conn:
            cursor = self.conn.execute(
                f"UPDATE prompts SET {', '.join(fields)} WHERE id = ?",
                params,
            )
        return cursor.rowcount > 0

    def update_prompt_image(
        self,
        prompt_id: int,
        preview_filename: str,
        original_path: str,
        original_filename: str,
    ) -> bool:
        """只替换三项图片元数据，保留标题与提示词正文。"""
        return self.update_prompt_info(
            prompt_id,
            preview_filename=preview_filename,
            original_path=original_path,
            original_filename=original_filename,
        )

    def update_prompt_text(self, prompt_id: int, prompt_text: str) -> bool:
        """手动保存提示词正文；只改正文与更新时间，不碰标题和图片字段。"""
        if not isinstance(prompt_text, str):
            raise TypeError("提示词内容必须是文本")
        with self.conn:
            cursor = self.conn.execute(
                """
                UPDATE prompts
                SET prompt_text = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (prompt_text, prompt_id),
            )
        return cursor.rowcount > 0

    def delete_prompt(self, prompt_id: int) -> DeleteReport:
        """硬删除一条次目录，返回需要清理的预览文件名。"""
        with self.conn:
            row = self.conn.execute(
                "SELECT preview_filename FROM prompts WHERE id = ?", (prompt_id,)
            ).fetchone()
            if row is None:
                return DeleteReport()
            self.conn.execute("DELETE FROM prompts WHERE id = ?", (prompt_id,))
        preview = row["preview_filename"]
        return DeleteReport(
            deleted_prompts=1,
            preview_filenames=(preview,) if preview else (),
        )

    def set_prompt_pinned(self, prompt_id: int, is_pinned: bool) -> bool:
        """次目录置顶/取消置顶，插入目标分区末尾并重排该主目录。"""
        desired = 1 if is_pinned else 0
        with self.conn:
            target = self.conn.execute(
                "SELECT id, category_id, is_pinned FROM prompts WHERE id = ?",
                (int(prompt_id),),
            ).fetchone()
            if target is None:
                return False
            if int(target["is_pinned"]) == desired:
                return True
            category_id = int(target["category_id"])
            rows = self.conn.execute(
                """
                SELECT id, is_pinned FROM prompts
                WHERE category_id = ?
                ORDER BY is_pinned DESC, sort_order ASC, id ASC
                """,
                (category_id,),
            ).fetchall()
            pinned_ids, normal_ids = self._split_partitions(rows)
            pinned_ids = [item for item in pinned_ids if item != int(prompt_id)]
            normal_ids = [item for item in normal_ids if item != int(prompt_id)]
            if desired:
                pinned_ids.append(int(prompt_id))
            else:
                normal_ids.append(int(prompt_id))
            self.conn.execute(
                "UPDATE prompts SET is_pinned = ? WHERE id = ?",
                (desired, int(prompt_id)),
            )
            self._renumber_prompts(pinned_ids + normal_ids)
        return True

    def reorder_prompts(
        self,
        category_id: int,
        is_pinned: bool,
        ordered_ids: Sequence[int],
    ) -> bool:
        """只在同一主目录的同一分区内重排，拒绝跨区、漏项或夹带他项。"""
        desired = self._distinct_ids(ordered_ids, "次目录")
        with self.conn:
            exists = self.conn.execute(
                "SELECT 1 FROM categories WHERE id = ?", (int(category_id),)
            ).fetchone()
            if exists is None:
                return False
            rows = self.conn.execute(
                """
                SELECT id, is_pinned FROM prompts
                WHERE category_id = ?
                ORDER BY is_pinned DESC, sort_order ASC, id ASC
                """,
                (int(category_id),),
            ).fetchall()
            pinned_ids, normal_ids = self._split_partitions(rows)
            expected = pinned_ids if is_pinned else normal_ids
            if len(desired) != len(expected) or set(desired) != set(expected):
                raise ValueError("只能在同一个分区内调整次目录顺序")
            ordered = (
                desired + normal_ids if is_pinned else pinned_ids + desired
            )
            self._renumber_prompts(ordered)
        return True

    def move_prompt(self, prompt_id: int, target_category_id: int) -> bool:
        """搬家：保持 is_pinned，按分区追加到目标主目录末尾并刷新源顺序。"""
        pid = int(prompt_id)
        target_id = int(target_category_id)
        with self.conn:
            row = self.conn.execute(
                "SELECT id, category_id, is_pinned FROM prompts WHERE id = ?",
                (pid,),
            ).fetchone()
            if row is None:
                return False
            source_id = int(row["category_id"])
            if source_id == target_id:
                raise ValueError("次目录已经在目标主目录中")
            target = self.conn.execute(
                "SELECT 1 FROM categories WHERE id = ?", (target_id,)
            ).fetchone()
            if target is None:
                raise ValueError("目标主目录不存在")

            source_rows = self.conn.execute(
                """
                SELECT id FROM prompts
                WHERE category_id = ?
                ORDER BY is_pinned DESC, sort_order ASC, id ASC
                """,
                (source_id,),
            ).fetchall()
            target_rows = self.conn.execute(
                """
                SELECT id, is_pinned FROM prompts
                WHERE category_id = ?
                ORDER BY is_pinned DESC, sort_order ASC, id ASC
                """,
                (target_id,),
            ).fetchall()
            target_pinned, target_normal = self._split_partitions(target_rows)
            if int(row["is_pinned"]):
                target_order = target_pinned + [pid] + target_normal
            else:
                target_order = target_pinned + target_normal + [pid]
            source_order = [
                int(item["id"]) for item in source_rows if int(item["id"]) != pid
            ]
            self.conn.execute(
                """
                UPDATE prompts
                SET category_id = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (target_id, pid),
            )
            self._renumber_prompts(source_order)
            self._renumber_prompts(target_order)
        return True
