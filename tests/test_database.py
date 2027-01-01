from __future__ import annotations

import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

import database as database_module
from database import Database, get_base_dir, get_default_db_path
from tests.support import make_scratch_dir, remove_scratch_dir


class DatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_scratch_dir()
        self.addCleanup(remove_scratch_dir, self.root)
        self.db_path = self.root / "data" / "prompts.db"
        self.db = Database(self.db_path)
        self.addCleanup(self.db.close)

    def _set(self, sql: str, params: tuple = ()) -> None:
        with self.db.conn:
            self.db.conn.execute(sql, params)

    def test_init_creates_parent_directory_file_and_exact_three_tables(self) -> None:
        self.assertTrue(self.db_path.is_file())
        table_names = {
            row[0]
            for row in self.db.conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        self.assertEqual(table_names, {"categories", "prompts", "settings"})
        expected_columns = {
            "categories": ["id", "name", "is_pinned", "sort_order", "created_at"],
            "prompts": [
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
            ],
            "settings": ["key", "value"],
        }
        for table, expected in expected_columns.items():
            actual = [
                row["name"]
                for row in self.db.conn.execute(f"PRAGMA table_info({table})")
            ]
            self.assertEqual(actual, expected)
        defaults = {
            row["name"]: row["dflt_value"]
            for row in self.db.conn.execute("PRAGMA table_info(prompts)")
        }
        self.assertEqual(defaults["prompt_text"], "''")
        self.assertEqual(defaults["preview_filename"], "''")
        self.assertEqual(defaults["original_path"], "''")
        self.assertEqual(defaults["original_filename"], "''")
        self.assertEqual(defaults["is_pinned"], "0")
        self.assertEqual(defaults["sort_order"], "0")
        self.assertIsNotNone(defaults["created_at"])
        self.assertIsNotNone(defaults["updated_at"])

    def test_get_base_dir_source_and_frozen_locations(self) -> None:
        expected_source = Path(database_module.__file__).resolve().parent
        self.assertEqual(get_base_dir(), expected_source)
        self.assertEqual(
            get_default_db_path(), expected_source / "data" / "prompts.db"
        )

        fake_exe = self.root / "frozen_app" / "PromptBook.exe"
        fake_exe.parent.mkdir()
        fake_exe.write_bytes(b"")
        with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(
            sys, "executable", str(fake_exe)
        ):
            self.assertEqual(get_base_dir(), fake_exe.parent.resolve())

    def test_new_categories_are_unpinned_and_appended(self) -> None:
        first = self.db.create_category("  连衣裙  ")
        second = self.db.create_category("上衣")
        third = self.db.create_category("汉服")
        rows = self.db.list_categories()
        self.assertEqual([row["name"] for row in rows], ["连衣裙", "上衣", "汉服"])
        self.assertEqual([row["id"] for row in rows], [first, second, third])
        self.assertEqual([row["sort_order"] for row in rows], [0, 1, 2])
        self.assertTrue(all(row["is_pinned"] == 0 for row in rows))
        self.assertTrue(all(row["created_at"] for row in rows))
        self.assertTrue(all(row["subdirectory_count"] == 0 for row in rows))

    def test_category_default_order_and_new_item_uses_max_plus_one(self) -> None:
        a = self.db.create_category("甲")
        b = self.db.create_category("乙")
        c = self.db.create_category("丙")
        self._set(
            "UPDATE categories SET is_pinned = 1, sort_order = 50 WHERE id = ?",
            (a,),
        )
        self._set("UPDATE categories SET sort_order = 0 WHERE id = ?", (c,))
        d = self.db.create_category("丁")
        rows = self.db.list_categories()
        self.assertEqual([row["id"] for row in rows], [a, c, b, d])
        new_row = self.db.get_category(d)
        self.assertEqual(new_row["is_pinned"], 0)
        self.assertEqual(new_row["sort_order"], 51)
        self.assertEqual(self.db.get_category(b)["sort_order"], 1)

    def test_category_name_is_trimmed_unique_and_editable(self) -> None:
        first = self.db.create_category("连衣裙")
        second = self.db.create_category("上衣")
        original = self.db.get_category(first)
        with self.assertRaises(ValueError):
            self.db.create_category("   \t ")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.create_category("连衣裙")
        with self.assertRaises(ValueError):
            self.db.rename_category(first, "  ")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.rename_category(first, "上衣")

        self.assertTrue(self.db.rename_category(first, "  改良汉服  "))
        updated = self.db.get_category(first)
        self.assertEqual(updated["name"], "改良汉服")
        for field in ("is_pinned", "sort_order", "created_at", "id"):
            self.assertEqual(updated[field], original[field])
        self.assertEqual(self.db.get_category(second)["name"], "上衣")
        self.assertFalse(self.db.rename_category(999_999, "不存在"))

    def test_new_prompts_are_unpinned_and_appended_within_their_category(self) -> None:
        dress = self.db.create_category("连衣裙")
        top = self.db.create_category("上衣")
        p1 = self.db.create_prompt(dress, "  法式碎花  ")
        p2 = self.db.create_prompt(dress, "白色蕾丝")
        q1 = self.db.create_prompt(top, "通勤衬衫")
        rows = self.db.list_prompts(dress)
        self.assertEqual([row["id"] for row in rows], [p1, p2])
        self.assertEqual([row["sort_order"] for row in rows], [0, 1])
        first = self.db.get_prompt(p1)
        self.assertEqual(first["title"], "法式碎花")
        self.assertEqual(first["category_id"], dress)
        self.assertEqual(first["is_pinned"], 0)
        for field in (
            "prompt_text",
            "preview_filename",
            "original_path",
            "original_filename",
        ):
            self.assertEqual(first[field], "")
        self.assertTrue(first["created_at"])
        self.assertTrue(first["updated_at"])
        self.assertEqual(self.db.get_prompt(q1)["sort_order"], 0)
        self.assertEqual(self.db.count_prompts(dress), 2)
        self.assertEqual(self.db.get_category(dress)["subdirectory_count"], 2)

    def test_prompt_default_order_and_new_item_uses_max_plus_one(self) -> None:
        category = self.db.create_category("连衣裙")
        a = self.db.create_prompt(category, "甲")
        b = self.db.create_prompt(category, "乙")
        c = self.db.create_prompt(category, "丙")
        self._set(
            "UPDATE prompts SET is_pinned = 1, sort_order = 40 WHERE id = ?", (a,)
        )
        self._set("UPDATE prompts SET sort_order = 0 WHERE id = ?", (c,))
        d = self.db.create_prompt(category, "丁")
        rows = self.db.list_prompts(category)
        self.assertEqual([row["id"] for row in rows], [a, c, b, d])
        self.assertEqual(self.db.get_prompt(d)["is_pinned"], 0)
        self.assertEqual(self.db.get_prompt(d)["sort_order"], 41)
        self.assertEqual(self.db.get_prompt(b)["sort_order"], 1)

    def test_prompt_validation_and_foreign_key(self) -> None:
        category = self.db.create_category("连衣裙")
        with self.assertRaises(ValueError):
            self.db.create_prompt(category, "  \n ")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.create_prompt(999_999, "孤儿条目")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.conn.execute(
                "INSERT INTO prompts (category_id, title) VALUES (?, ?)",
                (999_999, "绕过接口也不行"),
            )

    def test_prompt_title_and_text_update_only_their_own_fields(self) -> None:
        category = self.db.create_category("连衣裙")
        prompt_id = self.db.create_prompt(category, "旧标题")
        other_id = self.db.create_prompt(category, "不要动我")
        self._set(
            "UPDATE prompts SET updated_at = '2000-01-01 00:00:00' WHERE id = ?",
            (prompt_id,),
        )
        text = "第一行\n  第二行缩进\n\n结尾保留两个空格  "
        self.assertTrue(self.db.update_prompt_text(prompt_id, text))
        saved = self.db.get_prompt(prompt_id)
        self.assertEqual(saved["prompt_text"], text)
        self.assertEqual(saved["title"], "旧标题")
        self.assertNotEqual(saved["updated_at"], "2000-01-01 00:00:00")
        self.assertEqual(self.db.get_prompt(other_id)["prompt_text"], "")

        self.assertTrue(self.db.update_prompt_title(prompt_id, "  新标题  "))
        renamed = self.db.get_prompt(prompt_id)
        self.assertEqual(renamed["title"], "新标题")
        self.assertEqual(renamed["prompt_text"], text)
        self.assertEqual(renamed["sort_order"], saved["sort_order"])
        self.assertEqual(renamed["is_pinned"], saved["is_pinned"])

        self.assertFalse(self.db.update_prompt_text(999_999, "不存在"))
        self.assertFalse(self.db.update_prompt_title(999_999, "不存在"))
        with self.assertRaises(ValueError):
            self.db.update_prompt_title(prompt_id, "   ")
        with self.assertRaises(TypeError):
            self.db.update_prompt_text(prompt_id, None)  # type: ignore[arg-type]

    def test_delete_prompt_is_hard_delete_and_reports_preview(self) -> None:
        category = self.db.create_category("连衣裙")
        prompt_id = self.db.create_prompt(category, "要删的")
        keep_id = self.db.create_prompt(category, "保留的")
        self._set(
            "UPDATE prompts SET preview_filename = 'abc.jpg' WHERE id = ?",
            (prompt_id,),
        )
        report = self.db.delete_prompt(prompt_id)
        self.assertEqual(report.deleted_prompts, 1)
        self.assertEqual(report.preview_filenames, ("abc.jpg",))
        self.assertIsNone(self.db.get_prompt(prompt_id))
        self.assertEqual([row["id"] for row in self.db.list_prompts(category)], [keep_id])
        self.assertEqual(self.db.delete_prompt(prompt_id).deleted_prompts, 0)

    def test_delete_category_hard_deletes_its_prompts_only_and_keeps_settings(self) -> None:
        dress = self.db.create_category("连衣裙")
        top = self.db.create_category("上衣")
        p1 = self.db.create_prompt(dress, "碎了")
        p2 = self.db.create_prompt(dress, "也碎了")
        keep = self.db.create_prompt(top, "还在")
        self._set(
            "UPDATE prompts SET preview_filename = 'one.jpg' WHERE id = ?", (p1,)
        )
        self._set(
            "UPDATE prompts SET preview_filename = 'two.jpg' WHERE id = ?", (p2,)
        )
        self._set("INSERT INTO settings (key, value) VALUES ('theme', 'light')")

        report = self.db.delete_category(dress)
        self.assertEqual(report.deleted_prompts, 2)
        self.assertEqual(report.preview_filenames, ("one.jpg", "two.jpg"))
        self.assertIsNone(self.db.get_category(dress))
        self.assertEqual(self.db.list_prompts(dress), [])
        self.assertIsNone(self.db.get_prompt(p1))
        self.assertIsNone(self.db.get_prompt(p2))
        self.assertEqual(self.db.get_prompt(keep)["category_id"], top)
        setting = self.db.conn.execute(
            "SELECT value FROM settings WHERE key = 'theme'"
        ).fetchone()
        self.assertEqual(setting["value"], "light")
        self.assertEqual(self.db.delete_category(dress).deleted_prompts, 0)

    def test_reopen_existing_database_keeps_data(self) -> None:
        category = self.db.create_category("连衣裙")
        prompt_id = self.db.create_prompt(category, "示例")
        self.db.update_prompt_text(prompt_id, "持久化正文")
        self.db.close()
        reopened = Database(self.db_path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.get_category(category)["name"], "连衣裙")
        self.assertEqual(reopened.get_prompt(prompt_id)["prompt_text"], "持久化正文")

    def test_create_prompt_can_store_image_metadata_without_changing_defaults(self) -> None:
        category = self.db.create_category("连衣裙")
        prompt_id = self.db.create_prompt(
            category,
            "  带图条目  ",
            "11111111-1111-4111-8111-111111111111.jpg",
            r"C:\原图\碎花裙.png",
            "碎花裙.png",
        )
        row = self.db.get_prompt(prompt_id)
        self.assertEqual(row["title"], "带图条目")
        self.assertEqual(
            row["preview_filename"],
            "11111111-1111-4111-8111-111111111111.jpg",
        )
        self.assertEqual(row["original_path"], r"C:\原图\碎花裙.png")
        self.assertEqual(row["original_filename"], "碎花裙.png")
        self.assertEqual(row["prompt_text"], "")
        self.assertEqual(row["is_pinned"], 0)
        self.assertEqual(row["sort_order"], 0)
        self.assertEqual(self.db.get_category(category)["subdirectory_count"], 1)

    def test_update_prompt_info_and_image_keep_text_pin_and_order(self) -> None:
        category = self.db.create_category("连衣裙")
        prompt_id = self.db.create_prompt(
            category, "旧标题", "old.jpg", r"C:\old.png", "old.png"
        )
        other_id = self.db.create_prompt(category, "不要动我")
        self.db.update_prompt_text(prompt_id, "手动保存的正文")
        self._set(
            "UPDATE prompts SET is_pinned = 1, sort_order = 7, "
            "updated_at = '2000-01-01 00:00:00' WHERE id = ?",
            (prompt_id,),
        )
        original_created_at = self.db.get_prompt(prompt_id)["created_at"]

        self.assertTrue(
            self.db.update_prompt_info(
                prompt_id,
                title="  新标题  ",
                preview_filename="new.jpg",
                original_path=r"D:\新图\新图.webp",
                original_filename="新图.webp",
            )
        )
        updated = self.db.get_prompt(prompt_id)
        self.assertEqual(updated["title"], "新标题")
        self.assertEqual(updated["preview_filename"], "new.jpg")
        self.assertEqual(updated["original_path"], r"D:\新图\新图.webp")
        self.assertEqual(updated["original_filename"], "新图.webp")
        self.assertEqual(updated["prompt_text"], "手动保存的正文")
        self.assertEqual(updated["is_pinned"], 1)
        self.assertEqual(updated["sort_order"], 7)
        self.assertEqual(updated["created_at"], original_created_at)
        self.assertNotEqual(updated["updated_at"], "2000-01-01 00:00:00")

        # 只换图片：标题与正文不动。
        self.assertTrue(
            self.db.update_prompt_image(
                prompt_id, "newer.jpg", r"E:\另一张.bmp", "另一张.bmp"
            )
        )
        newer = self.db.get_prompt(prompt_id)
        self.assertEqual(newer["title"], "新标题")
        self.assertEqual(newer["prompt_text"], "手动保存的正文")
        self.assertEqual(newer["preview_filename"], "newer.jpg")
        self.assertEqual(newer["original_filename"], "另一张.bmp")
        self.assertEqual(newer["sort_order"], 7)

        # 只改标题：图片与正文不动。
        self.assertTrue(self.db.update_prompt_info(prompt_id, title="只改标题"))
        title_only = self.db.get_prompt(prompt_id)
        self.assertEqual(title_only["title"], "只改标题")
        self.assertEqual(title_only["preview_filename"], "newer.jpg")
        self.assertEqual(title_only["original_path"], r"E:\另一张.bmp")
        self.assertEqual(title_only["original_filename"], "另一张.bmp")
        self.assertEqual(title_only["prompt_text"], "手动保存的正文")

        untouched = self.db.get_prompt(other_id)
        self.assertEqual(untouched["title"], "不要动我")
        self.assertEqual(untouched["preview_filename"], "")

    def test_update_prompt_info_validates_partial_image_bundle(self) -> None:
        category = self.db.create_category("连衣裙")
        prompt_id = self.db.create_prompt(
            category, "原标题", "old.jpg", r"C:\old.png", "old.png"
        )
        before = self.db.get_prompt(prompt_id)
        with self.assertRaises(ValueError):
            self.db.update_prompt_info(prompt_id, preview_filename="half.jpg")
        with self.assertRaises(ValueError):
            self.db.update_prompt_info(
                prompt_id,
                preview_filename="half.jpg",
                original_path="",
                original_filename=None,
            )
        with self.assertRaises(ValueError):
            self.db.update_prompt_info(prompt_id, title="   ")
        with self.assertRaises(ValueError):
            self.db.update_prompt_image(
                prompt_id,
                None,  # type: ignore[arg-type]
                r"C:\x.png",
                "x.png",
            )
        after = self.db.get_prompt(prompt_id)
        for field in (
            "title",
            "preview_filename",
            "original_path",
            "original_filename",
            "updated_at",
        ):
            self.assertEqual(after[field], before[field])

        self.assertTrue(self.db.update_prompt_info(prompt_id))
        self.assertFalse(self.db.update_prompt_info(999_999, title="不存在"))
        self.assertFalse(self.db.update_prompt_image(999_999, "x.jpg", "", ""))

    def test_order_index_user_version_and_casefold_registered_once(self) -> None:
        # 索引存在
        indexes = {
            row["name"]
            for row in self.db.conn.execute("PRAGMA index_list('prompts')").fetchall()
        }
        self.assertIn("idx_prompts_category_order", indexes)
        index_cols = [
            row["name"]
            for row in self.db.conn.execute(
                "PRAGMA index_info('idx_prompts_category_order')"
            ).fetchall()
        ]
        self.assertEqual(
            index_cols, ["category_id", "is_pinned", "sort_order", "id"]
        )

        # 新库 user_version 为 1
        version = self.db.conn.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(version, 1)

        # 已有非零 user_version 打开时不覆盖
        with self.db.conn:
            self.db.conn.execute("PRAGMA user_version = 2")
        reopened = Database(self.db.db_path)
        try:
            self.assertEqual(
                reopened.conn.execute("PRAGMA user_version").fetchone()[0], 2
            )
            cat_id = reopened.create_category("Élégant裙")
            reopened.create_prompt(cat_id, "WHITE Lace")
            # 确认 search 不再重复注册自定义函数（使用代理避免 C 扩展只读属性限制）
            real_conn = reopened.conn
            create_calls: list[str] = []

            class ConnProxy:
                def create_function(self, name, *args, **kwargs):
                    create_calls.append(name)
                    return real_conn.create_function(name, *args, **kwargs)

                def __getattr__(self, item):
                    return getattr(real_conn, item)

            reopened.conn = ConnProxy()  # type: ignore[assignment]
            try:
                res1 = reopened.search("élégant")
                res2 = reopened.search("white")
            finally:
                reopened.conn = real_conn
            self.assertEqual(create_calls, [])
            self.assertEqual(len(res1["categories"]), 1)
            self.assertEqual(len(res2["prompts"]), 1)
        finally:
            reopened.close()


if __name__ == "__main__":
    unittest.main()
