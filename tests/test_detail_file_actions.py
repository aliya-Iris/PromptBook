from __future__ import annotations

import ctypes
import os
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.support import make_scratch_dir, remove_scratch_dir
from ui.detail_view import (
    DetailView,
    _clean_process_environment,
    _clean_subprocess_env,
    reveal_in_file_manager,
)

APP = QApplication.instance() or QApplication([])
APP.setQuitOnLastWindowClosed(False)


def _events(wait: int = 0) -> None:
    if wait:
        QTest.qWait(wait)
    APP.processEvents()


class DetailFileActionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_scratch_dir()
        self.addCleanup(remove_scratch_dir, self.root)
        self.previews_dir = self.root / "data" / "previews"
        self.view = DetailView(previews_dir=self.previews_dir)
        self.addCleanup(self._dispose_view)
        self.view.show()
        _events(60)

    def _dispose_view(self) -> None:
        self.view.hide()
        self.view.deleteLater()
        _events()

    def _make_preview(self, filename: str) -> str:
        self.previews_dir.mkdir(parents=True, exist_ok=True)
        target = self.previews_dir / filename
        Image.new("RGB", (96, 72), (198, 153, 132)).save(target, format="JPEG")
        return filename

    def _make_original(self, *parts: str) -> Path:
        target = self.root.joinpath(*parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"placeholder original image")
        return target

    @staticmethod
    def _prompt(
        *,
        prompt_id: int = 1,
        title: str = "带图条目",
        prompt_text: str = "数据库里保存的正文",
        preview_filename: str = "",
        original_path: str = "",
        original_filename: str = "",
    ) -> dict:
        return {
            "id": prompt_id,
            "title": title,
            "prompt_text": prompt_text,
            "preview_filename": preview_filename,
            "original_path": original_path,
            "original_filename": original_filename,
        }

    def test_record_without_image_hides_and_disables_both_file_buttons(self) -> None:
        self.view.load_prompt(
            self._prompt(title="还没有例图", prompt_text="只有正文，没有图片记录")
        )
        _events(60)

        for button in (
            self.view.copy_filename_button,
            self.view.locate_original_button,
        ):
            self.assertTrue(button.isHidden())
            self.assertFalse(button.isEnabled())
        self.assertEqual(self.view.copy_filename_button.text(), "复制文件名")
        self.assertEqual(self.view.locate_original_button.text(), "打开所在位置")

    def test_record_with_image_shows_and_enables_both_file_buttons(self) -> None:
        preview_filename = self._make_preview("preview-with-file.jpg")
        original = self._make_original("原始素材 文件夹", "奶油白 长裙 参考.png")
        self.view.load_prompt(
            self._prompt(
                title="带图条目",
                preview_filename=preview_filename,
                original_path=str(original),
                original_filename=original.name,
            )
        )
        _events(80)

        for button in (
            self.view.copy_filename_button,
            self.view.locate_original_button,
        ):
            self.assertFalse(button.isHidden())
            self.assertTrue(button.isEnabled())
        self.assertEqual(self.view.copy_filename_button.text(), "复制文件名")
        self.assertEqual(self.view.locate_original_button.text(), "打开所在位置")
        self.assertFalse(self.view.copy_filename_button.property("copied"))
        self.assertTrue(self.view.has_preview)

    def test_copy_filename_keeps_unsaved_draft_and_resets_after_timer(self) -> None:
        preview_filename = self._make_preview("copy-preview.jpg")
        original = self._make_original("来源目录", "原图 名称（最终版）.png")
        saved_text = "数据库里的保存基线"
        self.view.load_prompt(
            self._prompt(
                prompt_text=saved_text,
                preview_filename=preview_filename,
                original_path=str(original),
                original_filename=original.name,
            )
        )
        draft = "编辑器里还没保存的草稿\n复制文件名绝不能覆盖这里。"
        self.view.editor.setPlainText(draft)
        _events(60)
        self.assertTrue(self.view.has_unsaved_changes())
        clipboard = QApplication.clipboard()
        self.addCleanup(clipboard.clear)
        clipboard.setText("旧剪贴板内容")

        self.view.copy_filename_button.click()
        _events(40)
        self.assertEqual(clipboard.text(), original.name)
        self.assertEqual(self.view.copy_filename_button.text(), "已复制 ✓")
        self.assertTrue(self.view.copy_filename_button.property("copied"))
        self.assertEqual(self.view.editor.toPlainText(), draft)
        self.assertTrue(self.view.has_unsaved_changes())
        self.assertEqual(self.view._saved_text, saved_text)
        self.assertEqual(self.view.status_label.text(), "● 未保存")
        timer = self.view._copy_filename_reset_timer
        self.assertIsNot(timer, self.view._copy_reset_timer)
        self.assertTrue(timer.isSingleShot())
        self.assertEqual(timer.interval(), 1500)
        self.assertTrue(timer.isActive())

        # 等真实单次定时器触发：按钮复位，但草稿和脏状态原封不动。
        QTest.qWait(1650)
        _events()
        self.assertEqual(self.view.copy_filename_button.text(), "复制文件名")
        self.assertFalse(self.view.copy_filename_button.property("copied"))
        self.assertFalse(timer.isActive())
        self.assertEqual(self.view.editor.toPlainText(), draft)
        self.assertTrue(self.view.has_unsaved_changes())
        self.assertEqual(self.view._saved_text, saved_text)
        self.assertEqual(clipboard.text(), original.name)

    def test_locate_existing_original_prefers_windows_shell_api(self) -> None:
        preview_filename = self._make_preview("locate-preview.jpg")
        original = self._make_original("带空格 的素材目录", "要定位 的原图 参考.png")
        normalized = os.path.normpath(str(original))
        self.view.load_prompt(
            self._prompt(
                preview_filename=preview_filename,
                original_path=str(original),
                original_filename=original.name,
            )
        )
        _events(60)
        if os.name == "nt":
            with patch(
                "ui.detail_view._reveal_via_windows_shell", return_value=True
            ) as shell_reveal, patch(
                "ui.detail_view.subprocess.Popen"
            ) as popen, patch("ui.detail_view.show_warning") as warning:
                self.view.locate_original_button.click()
                _events(60)

            shell_reveal.assert_called_once_with(normalized)
            popen.assert_not_called()
            warning.assert_not_called()
        else:
            with patch("ui.detail_view.subprocess.Popen") as popen, patch(
                "ui.detail_view.show_warning"
            ) as warning:
                self.view.locate_original_button.click()
                _events(60)
            popen.assert_called_once_with(["xdg-open", str(original.parent)])
            warning.assert_not_called()

    def test_reveal_fallback_uses_clean_env_and_system_explorer(self) -> None:
        if os.name != "nt":
            self.skipTest("仅在 Windows 上验证 explorer.exe 回退")
        original = self._make_original("带空格 的目录", "回退测试.png")
        normalized = os.path.normpath(str(original))
        fake_meipass = str(self.root / "fake_bundle")
        fake_internal = str(self.root / "dist" / "PromptBook" / "_internal")
        fake_pyside = str(
            self.root / "dist" / "PromptBook" / "_internal" / "PySide6"
        )
        system_bin = os.path.join(
            os.environ.get("SystemRoot", r"C:\Windows"), "System32"
        )
        fake_env = {
            "SystemRoot": os.environ.get("SystemRoot", r"C:\Windows"),
            "PATH": os.pathsep.join(
                [fake_meipass, fake_internal, fake_pyside, system_bin]
            ),
            "QT_PLUGIN_PATH": fake_pyside,
            "PYTHONPATH": fake_meipass,
        }
        with patch.dict(os.environ, fake_env, clear=True), patch(
            "ui.detail_view.sys._MEIPASS", fake_meipass, create=True
        ), patch(
            "ui.detail_view._reveal_via_windows_shell", return_value=False
        ) as shell_reveal, patch(
            "ui.detail_view._shell_execute_explorer", return_value=42
        ) as shell_exec, patch("ui.detail_view.subprocess.Popen") as popen:
            cleaned = _clean_subprocess_env()
            self.assertNotIn(fake_meipass, cleaned["PATH"])
            self.assertNotIn(fake_internal, cleaned["PATH"])
            self.assertNotIn(fake_pyside, cleaned["PATH"])
            self.assertIn(system_bin, cleaned["PATH"])
            self.assertNotIn("QT_PLUGIN_PATH", cleaned)
            self.assertNotIn("PYTHONPATH", cleaned)

            with _clean_process_environment():
                self.assertNotIn(fake_meipass, os.environ["PATH"])
                self.assertNotIn(fake_internal, os.environ["PATH"])
                self.assertNotIn("QT_PLUGIN_PATH", os.environ)
                self.assertNotIn("PYTHONPATH", os.environ)
            self.assertIn(fake_meipass, os.environ["PATH"])
            self.assertEqual(os.environ["QT_PLUGIN_PATH"], fake_pyside)

            reveal_in_file_manager(original)

        shell_reveal.assert_called_once_with(normalized)
        expected_explorer = str(
            Path(os.environ.get("SystemRoot", r"C:\Windows")) / "explorer.exe"
        )
        shell_exec.assert_called_once_with(
            expected_explorer, normalized, str(Path(normalized).parent)
        )
        popen.assert_not_called()

        with patch.dict(os.environ, fake_env, clear=True), patch(
            "ui.detail_view.sys._MEIPASS", fake_meipass, create=True
        ), patch(
            "ui.detail_view._reveal_via_windows_shell", return_value=False
        ), patch(
            "ui.detail_view._shell_execute_explorer", return_value=5
        ), patch("ui.detail_view.subprocess.Popen") as popen_fallback:
            reveal_in_file_manager(original)

        popen_fallback.assert_called_once()
        cmd = popen_fallback.call_args.args[0]
        kwargs = popen_fallback.call_args.kwargs
        self.assertEqual(cmd, f'"{expected_explorer}" /select,"{normalized}"')
        self.assertEqual(kwargs["cwd"], str(Path(normalized).parent))
        self.assertIs(kwargs["stdin"], subprocess.DEVNULL)
        self.assertIs(kwargs["stdout"], subprocess.DEVNULL)
        self.assertIs(kwargs["stderr"], subprocess.DEVNULL)
        self.assertTrue(kwargs["close_fds"])
        self.assertNotIn(fake_internal, kwargs["env"]["PATH"])

    def test_windows_shell_oserror_falls_back_to_explorer(self) -> None:
        if os.name != "nt":
            self.skipTest("仅在 Windows 上验证 Shell API OSError 回退")
        original = self._make_original("shell 异常目录", "异常回退.png")
        normalized = os.path.normpath(str(original))
        with patch(
            "ui.detail_view.ctypes.WinDLL", side_effect=OSError("mock shell error")
        ), patch("ui.detail_view._reveal_via_explorer_fallback") as fallback:
            reveal_in_file_manager(original)
        fallback.assert_called_once_with(normalized)

    def test_windows_shell_pidl_smoke_without_opening_window(self) -> None:
        if os.name != "nt":
            self.skipTest("仅在 Windows 上验证两段式 PIDL 64 位签名")
        original = self._make_original("pidl 目录", "冒烟测试.png")
        normalized = os.path.normpath(str(original))
        parent_dir = str(Path(normalized).parent)
        shell32 = ctypes.WinDLL("shell32")
        shell32.ILCreateFromPathW.argtypes = [ctypes.c_wchar_p]
        shell32.ILCreateFromPathW.restype = ctypes.c_void_p
        shell32.ILFindLastID.argtypes = [ctypes.c_void_p]
        shell32.ILFindLastID.restype = ctypes.c_void_p
        shell32.ILFree.argtypes = [ctypes.c_void_p]
        shell32.ILFree.restype = None

        folder_pidl = shell32.ILCreateFromPathW(parent_dir)
        file_pidl = shell32.ILCreateFromPathW(normalized)
        try:
            self.assertTrue(bool(folder_pidl))
            self.assertTrue(bool(file_pidl))
            child_pidl = shell32.ILFindLastID(file_pidl)
            self.assertTrue(bool(child_pidl))
            child_arr = (ctypes.c_void_p * 1)(child_pidl)
            self.assertEqual(len(child_arr), 1)
        finally:
            if file_pidl:
                shell32.ILFree(file_pidl)
            if folder_pidl:
                shell32.ILFree(folder_pidl)

    def test_locate_missing_original_warns_without_opening_and_keeps_dirty_draft(self) -> None:
        preview_filename = self._make_preview("missing-preview.jpg")
        missing = self.root / "已经被移动 的素材" / "不存在 的原图.png"
        self.view.load_prompt(
            self._prompt(
                prompt_text="原始保存正文",
                preview_filename=preview_filename,
                original_path=str(missing),
                original_filename=missing.name,
            )
        )
        draft = "还没保存的正文：定位失败也不能丢掉这一段。"
        self.view.editor.setPlainText(draft)
        _events(60)
        self.assertTrue(self.view.has_unsaved_changes())
        self.assertFalse(missing.exists())

        with patch("ui.detail_view.subprocess.Popen") as popen, patch(
            "ui.detail_view.show_warning"
        ) as warning:
            self.view.locate_original_button.click()
            _events(60)

        popen.assert_not_called()
        warning.assert_called_once()
        args = warning.call_args.args
        self.assertIs(args[0], self.view)
        self.assertEqual(args[1], "原图不存在")
        self.assertIn(str(missing), args[2])
        self.assertEqual(self.view.editor.toPlainText(), draft)
        self.assertTrue(self.view.has_unsaved_changes())
        self.assertEqual(self.view.status_label.text(), "● 未保存")
        self.assertEqual(self.view._saved_text, "原始保存正文")

    def test_replacing_image_info_resets_feedback_and_keeps_unsaved_text(self) -> None:
        old_preview = self._make_preview("old-preview.jpg")
        old_original = self._make_original("旧目录", "旧文件名.png")
        new_preview = self._make_preview("new-preview.jpg")
        new_original = self._make_original("新目录 带空格", "换图后 的新文件名.png")
        saved_text = "保存基线正文"
        self.view.load_prompt(
            self._prompt(
                prompt_text=saved_text,
                preview_filename=old_preview,
                original_path=str(old_original),
                original_filename=old_original.name,
            )
        )
        draft = "换了例图信息，也不许覆盖这段未保存正文。"
        self.view.editor.setPlainText(draft)
        _events(60)
        clipboard = QApplication.clipboard()
        self.addCleanup(clipboard.clear)
        clipboard.setText("复制前")
        self.view.copy_filename_button.click()
        _events(40)
        self.assertEqual(clipboard.text(), old_original.name)
        self.assertEqual(self.view.copy_filename_button.text(), "已复制 ✓")
        self.assertTrue(self.view._copy_filename_reset_timer.isActive())

        self.view.update_prompt_info(
            preview_filename=new_preview,
            original_path=str(new_original),
            original_filename=new_original.name,
        )
        _events(80)
        self.assertEqual(self.view.copy_filename_button.text(), "复制文件名")
        self.assertFalse(self.view.copy_filename_button.property("copied"))
        self.assertFalse(self.view._copy_filename_reset_timer.isActive())
        self.assertEqual(self.view.editor.toPlainText(), draft)
        self.assertTrue(self.view.has_unsaved_changes())
        self.assertEqual(self.view._saved_text, saved_text)
        self.assertEqual(self.view.status_label.text(), "● 未保存")
        self.assertEqual(self.view._original_filename, new_original.name)
        self.assertEqual(self.view.filename_label.text(), new_original.name)
        self.assertTrue(self.view.locate_original_button.isEnabled())

        clipboard.setText("复制前")
        self.view.copy_filename_button.click()
        _events(40)
        self.assertEqual(clipboard.text(), new_original.name)
        self.assertEqual(self.view.copy_filename_button.text(), "已复制 ✓")
        self.assertTrue(self.view.copy_filename_button.property("copied"))
        self.assertEqual(self.view.editor.toPlainText(), draft)
        self.assertTrue(self.view.has_unsaved_changes())


if __name__ == "__main__":
    unittest.main()
