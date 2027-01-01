from __future__ import annotations

import sqlite3
import unittest
import zipfile
from datetime import datetime
from unittest.mock import patch

from PIL import Image

from backup_utils import (
    BackupError,
    RestoreError,
    create_data_backup,
    default_backup_filename,
    inspect_backup_archive,
    restore_data_backup,
)
from database import Database
from tests.support import make_scratch_dir, remove_scratch_dir


class BackupUtilsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_scratch_dir()
        self.addCleanup(remove_scratch_dir, self.root)
        self.db = Database(self.root / "data" / "prompts.db")
        self.addCleanup(self.db.close)
        self.previews_dir = self.root / "data" / "previews"

    def _make_preview(self, name: str, color: tuple[int, int, int]) -> str:
        self.previews_dir.mkdir(parents=True, exist_ok=True)
        path = self.previews_dir / name
        Image.new("RGB", (64, 48), color).save(path, format="JPEG")
        return name

    def test_default_backup_filename_format(self) -> None:
        stamp = datetime(2027, 1, 1, 13, 45, 59)
        self.assertEqual(
            default_backup_filename(stamp),
            "PromptBook_backup_20270101_134559.zip",
        )

    def test_create_backup_contains_consistent_sqlite_and_all_previews(self) -> None:
        cid = self.db.create_category("洛丽塔")
        p1 = self._make_preview("a.jpg", (220, 180, 190))
        p2 = self._make_preview("b.jpg", (120, 160, 210))
        pid = self.db.create_prompt(cid, "茶会裙", p1, "D:/art/a.png", "a.png")
        self.db.update_prompt_text(pid, "white lace dress, tea party")
        self.db.create_prompt(cid, "备用配色", p2, "D:/art/b.png", "b.png")

        dest = self.root / "backups" / "manual.zip"
        report = create_data_backup(self.db, self.previews_dir, dest)

        self.assertEqual(report.archive_path, dest.resolve())
        self.assertEqual(report.preview_count, 2)
        self.assertGreater(report.db_bytes, 0)
        self.assertGreater(report.total_bytes, 0)
        self.assertTrue(dest.is_file())

        extract_dir = self.root / "extracted"
        with zipfile.ZipFile(dest, "r") as archive:
            names = sorted(archive.namelist())
            self.assertEqual(
                names,
                [
                    "data/previews/a.jpg",
                    "data/previews/b.jpg",
                    "data/prompts.db",
                ],
            )
            archive.extractall(extract_dir)

        restored_conn = sqlite3.connect(str(extract_dir / "data" / "prompts.db"))
        try:
            row = restored_conn.execute(
                "SELECT title, prompt_text, preview_filename FROM prompts WHERE id = ?",
                (pid,),
            ).fetchone()
            self.assertEqual(row, ("茶会裙", "white lace dress, tea party", p1))
        finally:
            restored_conn.close()

        self.assertEqual(
            (extract_dir / "data" / "previews" / "a.jpg").read_bytes(),
            (self.previews_dir / "a.jpg").read_bytes(),
        )
        self.assertEqual(
            (extract_dir / "data" / "previews" / "b.jpg").read_bytes(),
            (self.previews_dir / "b.jpg").read_bytes(),
        )

    def test_create_backup_appends_zip_suffix_and_handles_missing_previews_dir(
        self,
    ) -> None:
        self.db.create_category("常服")
        dest_no_ext = self.root / "exports" / "my_backup"
        report = create_data_backup(
            self.db, self.root / "not_exist_previews", dest_no_ext
        )

        self.assertEqual(report.archive_path.suffix, ".zip")
        self.assertEqual(report.preview_count, 0)
        self.assertTrue(report.archive_path.is_file())
        with zipfile.ZipFile(report.archive_path, "r") as archive:
            self.assertEqual(archive.namelist(), ["data/prompts.db"])

    def test_create_backup_skips_system_and_temp_files_in_previews(self) -> None:
        cid = self.db.create_category("过滤测试")
        p1 = self._make_preview("a.jpg", (200, 170, 160))
        self.db.create_prompt(cid, "保留图片", p1, "D:/art/a.png", "a.png")
        for ignored_name in ("Thumbs.db", "desktop.ini", "draft.tmp", "CACHE.TMP"):
            (self.previews_dir / ignored_name).write_bytes(b"ignored junk")

        dest = self.root / "backups" / "filtered.zip"
        report = create_data_backup(self.db, self.previews_dir, dest)

        self.assertEqual(report.preview_count, 1)
        with zipfile.ZipFile(dest, "r") as archive:
            self.assertEqual(
                sorted(archive.namelist()),
                ["data/previews/a.jpg", "data/prompts.db"],
            )

    def test_create_backup_failure_leaves_no_temp_file(self) -> None:
        out_dir = self.root / "broken"
        out_dir.mkdir(parents=True, exist_ok=True)
        dest = out_dir / "failed.zip"

        with patch("backup_utils.zipfile.ZipFile", side_effect=OSError("disk full")):
            with self.assertRaises(BackupError):
                create_data_backup(self.db, self.previews_dir, dest)

        self.assertFalse(dest.exists())
        self.assertEqual(list(out_dir.iterdir()), [])

    def test_inspect_and_restore_backup_roundtrip_creates_rollback_and_replaces_previews(
        self,
    ) -> None:
        cid = self.db.create_category("洛丽塔")
        p1 = self._make_preview("old_a.jpg", (220, 180, 190))
        pid = self.db.create_prompt(cid, "茶会裙", p1, "D:/art/old_a.png", "old_a.png")
        self.db.update_prompt_text(pid, "原始保存文本")
        old_bytes = (self.previews_dir / p1).read_bytes()

        archive_path = self.root / "backups" / "snapshot.zip"
        create_data_backup(self.db, self.previews_dir, archive_path)

        # 模拟后续改数据与新增预览图，随后再恢复到 snapshot.zip
        self.db.update_prompt_text(pid, "修改后的最新文本")
        cid2 = self.db.create_category("新增分类")
        p2 = self._make_preview("extra_b.jpg", (40, 80, 120))
        self.db.create_prompt(cid2, "新条目", p2, "D:/art/extra_b.png", "extra_b.png")

        summary = inspect_backup_archive(archive_path)
        self.assertEqual(summary.category_count, 1)
        self.assertEqual(summary.prompt_count, 1)
        self.assertEqual(summary.preview_count, 1)
        self.assertEqual(summary.missing_preview_count, 0)

        rollback_dir = self.root / "auto_rollbacks"
        report = restore_data_backup(
            self.db,
            self.previews_dir,
            archive_path,
            rollback_dir=rollback_dir,
        )

        self.assertEqual(report.category_count, 1)
        self.assertEqual(report.prompt_count, 1)
        self.assertEqual(report.preview_count, 1)
        self.assertEqual(report.missing_preview_count, 0)
        self.assertTrue(report.rollback_archive_path.is_file())
        self.assertEqual(report.rollback_archive_path.parent, rollback_dir.resolve())

        # 当前库和预览图目录应完全恢复，且多出的 extra_b.jpg 已被清掉
        self.assertEqual(len(self.db.list_categories()), 1)
        self.assertEqual(self.db.get_prompt(pid)["prompt_text"], "原始保存文本")
        self.assertTrue((self.previews_dir / p1).is_file())
        self.assertEqual((self.previews_dir / p1).read_bytes(), old_bytes)
        self.assertFalse((self.previews_dir / p2).exists())
        # 自定义 pb_casefold 搜索函数应继续正常
        search_res = self.db.search("茶会")
        self.assertEqual(len(search_res["prompts"]), 1)

        # 自动回滚快照应保存着覆盖前的最新状态
        rb_summary = inspect_backup_archive(report.rollback_archive_path)
        self.assertEqual(rb_summary.category_count, 2)
        self.assertEqual(rb_summary.prompt_count, 2)
        self.assertEqual(rb_summary.preview_count, 2)

    def test_inspect_backup_rejects_path_traversal_and_unexpected_files(self) -> None:
        # 1. 非 ZIP 文件
        not_zip = self.root / "bad.zip"
        not_zip.write_bytes(b"definitely not a zip file")
        with self.assertRaises(RestoreError):
            inspect_backup_archive(not_zip)

        # 准备一份合法 SQLite 字节用于构造异常 ZIP
        base_zip = self.root / "base.zip"
        create_data_backup(self.db, self.previews_dir, base_zip)
        with zipfile.ZipFile(base_zip, "r") as zf:
            db_bytes = zf.read("data/prompts.db")

        cases = {
            "missing_db.zip": [("data/previews/a.jpg", b"jpg")],
            "traversal.zip": [("data/prompts.db", db_bytes), ("../evil.txt", b"x")],
            "nested_preview.zip": [
                ("data/prompts.db", db_bytes),
                ("data/previews/sub/a.jpg", b"x"),
            ],
            "bad_ext.zip": [
                ("data/prompts.db", db_bytes),
                ("data/previews/evil.exe", b"mz"),
            ],
            "extra_file.zip": [
                ("data/prompts.db", db_bytes),
                ("notes.txt", b"hello"),
            ],
        }
        for filename, entries in cases.items():
            target = self.root / filename
            with zipfile.ZipFile(target, "w") as zf:
                for arcname, payload in entries:
                    zf.writestr(arcname, payload)
            with self.subTest(case=filename), self.assertRaises(RestoreError):
                inspect_backup_archive(target)

    def test_inspect_backup_rejects_corrupt_or_incomplete_sqlite(self) -> None:
        # 1. 损坏数据库内容
        corrupt_zip = self.root / "corrupt_db.zip"
        with zipfile.ZipFile(corrupt_zip, "w") as zf:
            zf.writestr("data/prompts.db", b"corrupt sqlite bytes")
        with self.assertRaises(RestoreError):
            inspect_backup_archive(corrupt_zip)

        # 2. 缺少必需数据表 prompts
        incomplete_db = self.root / "incomplete.db"
        conn = sqlite3.connect(str(incomplete_db))
        try:
            conn.execute("CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT)")
            conn.commit()
        finally:
            conn.close()
        incomplete_zip = self.root / "incomplete_db.zip"
        with zipfile.ZipFile(incomplete_zip, "w") as zf:
            zf.write(incomplete_db, arcname="data/prompts.db")
        with self.assertRaises(RestoreError):
            inspect_backup_archive(incomplete_zip)

    def test_restore_failure_rolls_back_database_and_previews(self) -> None:
        cid = self.db.create_category("源分类")
        p1 = self._make_preview("src.jpg", (200, 120, 100))
        pid = self.db.create_prompt(cid, "源条目", p1, "D:/art/src.png", "src.png")
        self.db.update_prompt_text(pid, "源文本")
        archive_path = self.root / "source.zip"
        create_data_backup(self.db, self.previews_dir, archive_path)

        # 修改当前库与预览图作为“当前应被保留”的状态
        self.db.update_prompt_text(pid, "当前不能丢失的文本")
        current_extra = self._make_preview("keep_me.jpg", (10, 20, 30))
        rollback_dir = self.root / "rb_on_fail"

        with patch(
            "backup_utils._restore_sqlite_from_file",
            side_effect=[sqlite3.OperationalError("simulated failure"), None],
        ):
            with self.assertRaises(RestoreError):
                restore_data_backup(
                    self.db,
                    self.previews_dir,
                    archive_path,
                    rollback_dir=rollback_dir,
                )

        self.assertEqual(self.db.get_prompt(pid)["prompt_text"], "当前不能丢失的文本")
        self.assertTrue((self.previews_dir / current_extra).is_file())
        self.assertEqual(len(list(rollback_dir.glob("*.zip"))), 1)

    def test_stream_zip_entry_enforces_actual_byte_limit(self) -> None:
        self.db.create_category("上限测试")
        archive_path = self.root / "limit.zip"
        create_data_backup(self.db, self.previews_dir, archive_path)

        with patch("backup_utils._MAX_RESTORE_UNCOMPRESSED_BYTES", 512):
            with self.assertRaises(RestoreError) as ctx:
                inspect_backup_archive(archive_path)
        self.assertIn("安全上限", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
