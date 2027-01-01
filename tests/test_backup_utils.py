from __future__ import annotations

import sqlite3
import unittest
import zipfile
from datetime import datetime
from unittest.mock import patch

from PIL import Image

from backup_utils import BackupError, create_data_backup, default_backup_filename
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


if __name__ == "__main__":
    unittest.main()
