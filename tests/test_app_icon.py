from __future__ import annotations

import os
import struct
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

import main as app_main
from database import get_base_dir, get_default_db_path, get_resource_path
from image_utils import get_previews_dir
from tests.support import make_scratch_dir, remove_scratch_dir

APP = QApplication.instance() or QApplication([])
APP.setQuitOnLastWindowClosed(False)
ROOT = Path(__file__).resolve().parents[1]
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)


class AppIconAssetTests(unittest.TestCase):
    def test_pillow_ico_contains_exactly_seven_rgba_sizes(self) -> None:
        ico_path = ROOT / "assets" / "app.ico"
        data = ico_path.read_bytes()
        reserved, image_type, count = struct.unpack_from("<HHH", data, 0)
        self.assertEqual((reserved, image_type, count), (0, 1, 7))
        entries = []
        for index in range(count):
            width, height, _colors, _reserved, planes, bpp, size, offset = (
                struct.unpack_from("<BBBBHHII", data, 6 + 16 * index)
            )
            width = 256 if width == 0 else width
            height = 256 if height == 0 else height
            entries.append((width, height, planes, bpp, size))
            self.assertEqual(data[offset : offset + 8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual([entry[0] for entry in entries], list(ICON_SIZES))
        self.assertTrue(all(width == height for width, height, *_ in entries))
        self.assertTrue(all(bpp == 32 for _w, _h, _planes, bpp, _size in entries))

        with Image.open(ico_path) as icon:
            self.assertEqual(icon.format, "ICO")
            self.assertEqual(icon.ico.sizes(), {(size, size) for size in ICON_SIZES})
            for size in ICON_SIZES:
                frame = icon.ico.getimage((size, size)).convert("RGBA")
                self.assertEqual(frame.size, (size, size))
                alpha = frame.getchannel("A")
                self.assertEqual(alpha.getextrema(), (0, 255))
                self.assertIsNotNone(alpha.getbbox())

        with Image.open(ROOT / "assets" / "icon.png") as source:
            self.assertEqual(source.size[0], source.size[1])
            self.assertGreaterEqual(source.size[0], 256)
            self.assertEqual(source.mode, "RGBA")
        icon_size = (ROOT / "assets" / "icon.png").stat().st_size
        self.assertGreater(icon_size, 0)
        self.assertLess(icon_size, 1024 * 1024)

    def test_qt_can_load_both_png_and_ico_as_window_icons(self) -> None:
        for name in ("icon.png", "app.ico"):
            icon = QIcon(str(get_resource_path(f"assets/{name}")))
            self.assertFalse(icon.isNull(), name)
            self.assertTrue(icon.availableSizes(), name)
            self.assertGreaterEqual(len(icon.availableSizes()), 1, name)
            self.assertFalse(icon.pixmap(32, 32).isNull(), name)
        ico = QIcon(str(get_resource_path("assets/app.ico")))
        self.assertEqual(
            {(size.width(), size.height()) for size in ico.availableSizes()},
            {(size, size) for size in ICON_SIZES},
        )


class ResourcePathTests(unittest.TestCase):
    def test_source_mode_reads_project_assets_and_keeps_data_at_project_root(self) -> None:
        self.assertFalse(getattr(sys, "frozen", False))
        self.assertEqual(get_base_dir(), ROOT)
        self.assertEqual(get_resource_path("assets/icon.png"), ROOT / "assets" / "icon.png")
        self.assertTrue(get_resource_path("assets/icon.png").is_file())
        self.assertEqual(get_default_db_path(), ROOT / "data" / "prompts.db")
        self.assertEqual(get_previews_dir(), ROOT / "data" / "previews")

    def test_frozen_mode_prefers_existing_meipass_asset_but_data_stays_beside_exe(self) -> None:
        root = make_scratch_dir()
        self.addCleanup(remove_scratch_dir, root)
        exe_dir = root / "ProgramFolder"
        bundle = exe_dir / "_internal"
        (bundle / "assets").mkdir(parents=True)
        (bundle / "assets" / "icon.png").write_bytes(b"bundled-icon-placeholder")
        bundle_ico = bundle / "assets" / "app.ico"
        bundle_ico.write_bytes(b"bundled-ico-placeholder")
        exe_path = exe_dir / "PromptBook.exe"
        exe_path.write_bytes(b"fake-exe")

        with patch.object(sys, "frozen", True, create=True), patch.object(
            sys, "executable", str(exe_path)
        ), patch.object(sys, "_MEIPASS", str(bundle), create=True):
            self.assertEqual(get_base_dir(), exe_dir.resolve())
            self.assertEqual(get_resource_path("assets/icon.png"), bundle / "assets" / "icon.png")
            self.assertEqual(get_resource_path("assets/app.ico"), bundle_ico)
            self.assertEqual(get_resource_path("assets/icon.png").read_bytes(), b"bundled-icon-placeholder")
            # _MEIPASS 下不存在的资源回退到 exe 同级目录，不抛异常。
            self.assertEqual(
                get_resource_path("assets/not-bundled.png"),
                exe_dir.resolve() / "assets" / "not-bundled.png",
            )

            # 用户数据绝不跟随 _MEIPASS，始终在 exe 同级 data。
            self.assertEqual(get_default_db_path(), exe_dir.resolve() / "data" / "prompts.db")
            self.assertEqual(get_previews_dir(), exe_dir.resolve() / "data" / "previews")
            self.assertFalse(str(get_default_db_path()).startswith(str(bundle)))
            self.assertFalse(str(get_previews_dir()).startswith(str(bundle)))

    def test_frozen_mode_without_meipass_attribute_falls_back_to_exe_directory(self) -> None:
        root = make_scratch_dir()
        self.addCleanup(remove_scratch_dir, root)
        exe_dir = root / "Portable"
        exe_dir.mkdir()
        exe_path = exe_dir / "PromptBook.exe"
        exe_path.write_bytes(b"fake")
        with patch.object(sys, "frozen", True, create=True), patch.object(
            sys, "executable", str(exe_path)
        ), patch.object(sys, "_MEIPASS", None, create=True):
            self.assertEqual(get_resource_path("assets/icon.png"), exe_dir.resolve() / "assets" / "icon.png")
            self.assertEqual(get_base_dir(), exe_dir.resolve())


class MainEntryIconTests(unittest.TestCase):
    def _run_main(self, platform_name: str, icon_names: list[str] | None = None):
        events: list[object] = []
        fake_app = MagicMock()
        fake_app.exec.return_value = 0
        fake_window = MagicMock()
        fake_window.start_maximized = False
        fake_database = MagicMock()

        def make_app(argv):
            events.append("QApplication")
            return fake_app

        shell = MagicMock()
        shell.SetCurrentProcessExplicitAppUserModelID.side_effect = (
            lambda value: events.append(("AppUserModelID", value))
        )
        windll = SimpleNamespace(shell32=shell)
        icon_calls = []

        def icon_factory(path):
            icon_calls.append(path)
            return QIcon(path)

        original_resource = app_main.get_resource_path
        resource_state = [0, 1] if icon_names and len(icon_names) > 1 else [0]

        def resource(rel_path):
            if icon_names is not None and str(rel_path).startswith("assets/"):
                return original_resource(icon_names[resource_state.pop(0)])
            return original_resource(rel_path)

        with patch.object(app_main.sys, "platform", platform_name), patch.object(
            app_main.ctypes, "windll", windll, create=True
        ), patch.object(app_main, "QApplication", side_effect=make_app), patch.object(
            app_main, "QIcon", side_effect=icon_factory
        ), patch.object(app_main, "QTranslator", MagicMock()), patch.object(
            app_main, "QLibraryInfo", MagicMock()
        ), patch.object(app_main, "Database", return_value=fake_database), patch.object(
            app_main, "MainWindow", return_value=fake_window
        ), patch.object(app_main, "get_resource_path", side_effect=resource):
            result = app_main.main(["PromptBook.exe"])
        return result, events, fake_app, fake_window, fake_database, shell, icon_calls

    def test_windows_calls_app_model_id_before_qapplication_and_sets_window_icon(self) -> None:
        result, events, fake_app, window, database, shell, icons = self._run_main("win32")
        self.assertEqual(result, 0)
        shell.SetCurrentProcessExplicitAppUserModelID.assert_called_once_with(
            "PromptBook.DesktopApp"
        )
        self.assertEqual(events[:2], [("AppUserModelID", "PromptBook.DesktopApp"), "QApplication"])
        fake_app.setApplicationName.assert_called_once_with("PromptBook")
        fake_app.setApplicationDisplayName.assert_called_once_with("喵鲸魔导书")
        fake_app.setWindowIcon.assert_called_once()
        icon = fake_app.setWindowIcon.call_args.args[0]
        self.assertIsInstance(icon, QIcon)
        self.assertFalse(icon.isNull())
        self.assertTrue(icon.availableSizes())
        self.assertTrue(icons and icons[0].endswith("assets\\app.ico"))
        fake_app.exec.assert_called_once()
        window.show.assert_called_once()
        database.close.assert_called_once()

    def test_non_windows_skips_app_model_id_but_still_sets_icon(self) -> None:
        result, events, fake_app, _window, _database, shell, icons = self._run_main("linux")
        self.assertEqual(result, 0)
        shell.SetCurrentProcessExplicitAppUserModelID.assert_not_called()
        self.assertEqual(events, ["QApplication"])
        fake_app.setWindowIcon.assert_called_once()
        self.assertFalse(fake_app.setWindowIcon.call_args.args[0].isNull())
        self.assertTrue(icons and icons[0].endswith("assets\\app.ico"))

    def test_packaged_icon_falls_back_to_icon_png_when_ico_not_found(self) -> None:
        result, events, fake_app, _window, _database, _shell, icons = self._run_main(
            "win32", ["assets/missing.ico", "assets/icon.png"]
        )
        self.assertEqual(result, 0)
        fake_app.setWindowIcon.assert_called_once()
        self.assertFalse(fake_app.setWindowIcon.call_args.args[0].isNull())
        self.assertTrue(any(path.endswith("assets\\icon.png") for path in icons))


if __name__ == "__main__":
    unittest.main()
