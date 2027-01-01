from __future__ import annotations

import os
import sqlite3
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import (
    QDragEnterEvent,
    QDragLeaveEvent,
    QDropEvent,
    QKeySequence,
)
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from database import Database
from tests.support import make_scratch_dir, remove_scratch_dir
from ui.dialogs import PromptEditDialog
from ui.main_window import MainWindow
from ui.theme import build_stylesheet

APP = QApplication.instance() or QApplication([])
APP.setQuitOnLastWindowClosed(False)


def _events(wait: int = 0) -> None:
    if wait:
        QTest.qWait(wait)
    APP.processEvents()


def _make_url_mime(paths: list[Path]) -> QMimeData:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
    return mime


def _send_drop(widget, paths: list[Path]) -> tuple[QDragEnterEvent, QDropEvent]:
    mime = _make_url_mime(paths)
    pos = QPointF(widget.width() / 2 or 20, widget.height() / 2 or 20)
    enter = QDragEnterEvent(
        pos.toPoint(),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    widget.dragEnterEvent(enter)
    drop = QDropEvent(
        pos,
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    widget.dropEvent(drop)
    return enter, drop


class V2Batch1UITests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_scratch_dir()
        self.addCleanup(remove_scratch_dir, self.root)
        self.db = Database(self.root / "data" / "prompts.db")
        self.addCleanup(self.db.close)
        self.previews_dir = self.root / "data" / "previews"
        self.src_dir = self.root / "src_images"
        self.src_dir.mkdir(parents=True, exist_ok=True)
        self.cat_a = self.db.create_category("主类A")
        self.cat_b = self.db.create_category("主类B")
        self.win = MainWindow(self.db, previews_dir=self.previews_dir)
        self.addCleanup(self._dispose_window)
        self.win.show()
        _events(60)

    def _dispose_window(self) -> None:
        try:
            self.win.hide()
            self.win.deleteLater()
        except RuntimeError:
            pass
        _events()

    def _make_source_image(
        self, name: str, color: tuple[int, int, int] = (180, 140, 210)
    ) -> Path:
        path = self.src_dir / name
        Image.new("RGB", (120, 90), color).save(path)
        return path

    # ---------- 1. 详情页拖入图片换图 ----------

    def test_detail_drop_valid_image_replaces_preview_and_keeps_unsaved_draft(
        self,
    ) -> None:
        img1 = self._make_source_image("first.png", (100, 150, 200))
        img2 = self._make_source_image("second.webp", (210, 120, 100))
        pid = self.db.create_prompt(self.cat_a, "测试换图")
        self.db.update_prompt_text(pid, "原始正文")

        self.assertTrue(self.win.open_prompt(pid))
        _events(40)
        self.assertTrue(self.win._replace_current_prompt_image(str(img1)))
        old_preview = self.db.get_prompt(pid)["preview_filename"]
        self.assertTrue((self.previews_dir / old_preview).is_file())

        draft = "未保存的新草稿，拖图换图不能覆盖"
        self.win.detail_view.editor.setPlainText(draft)
        _events(20)

        enter, drop = _send_drop(self.win.detail_view.image_drop_zone, [img2])
        _events(40)
        self.assertTrue(enter.isAccepted())
        self.assertTrue(drop.isAccepted())
        self.assertFalse(
            self.win.detail_view.image_drop_zone.property("dropActive")
        )

        row = self.db.get_prompt(pid)
        self.assertNotEqual(row["preview_filename"], old_preview)
        self.assertEqual(row["original_filename"], "second.webp")
        self.assertTrue((self.previews_dir / row["preview_filename"]).is_file())
        self.assertFalse((self.previews_dir / old_preview).exists())
        self.assertEqual(self.win.detail_view.editor.toPlainText(), draft)
        self.assertTrue(self.win.detail_view.has_unsaved_changes())

    def test_detail_drop_active_state_toggles_and_resets_on_leave(self) -> None:
        img = self._make_source_image("hover.png")
        pid = self.db.create_prompt(self.cat_a, "悬停高亮")
        self.assertTrue(self.win.open_prompt(pid))
        _events(30)
        zone = self.win.detail_view.image_drop_zone
        mime = _make_url_mime([img])

        enter = QDragEnterEvent(
            zone.rect().center(),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        zone.dragEnterEvent(enter)
        self.assertTrue(zone.property("dropActive"))
        leave = QDragLeaveEvent()
        zone.dragLeaveEvent(leave)
        self.assertFalse(zone.property("dropActive"))

    def test_detail_drop_multiple_or_unsupported_warns_without_changing_image(
        self,
    ) -> None:
        img1 = self._make_source_image("one.png")
        img2 = self._make_source_image("two.png")
        txt = self.src_dir / "notes.txt"
        txt.write_text("not an image", encoding="utf-8")
        pid = self.db.create_prompt(self.cat_a, "异常拖放")
        self.assertTrue(self.win.open_prompt(pid))
        _events(30)

        with patch("ui.detail_view.show_warning") as warning:
            _send_drop(self.win.detail_view.image_drop_zone, [img1, img2])
            self.assertFalse(warning.called)
            _events(20)
            self.assertEqual(warning.call_args.args[1], "无法导入多张图片")

            warning.reset_mock()
            _send_drop(self.win.detail_view.image_drop_zone, [txt])
            self.assertFalse(warning.called)
            _events(20)
            self.assertEqual(warning.call_args.args[1], "不支持的文件格式")

        self.assertEqual(self.db.get_prompt(pid)["preview_filename"], "")

    # ---------- 2. 次目录页拖入图片新建 ----------

    def test_sub_view_drop_single_image_prefills_dialog_and_creates_prompt(
        self,
    ) -> None:
        img = self._make_source_image("赛博jk立绘.png")
        self.assertTrue(self.win.open_category(self.cat_a))
        _events(40)

        captured: dict = {}

        def fake_exec(dialog: PromptEditDialog) -> int:
            captured["title"] = dialog.title_edit.text()
            captured["pending"] = dialog._pending_image
            dialog.accept()
            return int(PromptEditDialog.DialogCode.Accepted)

        with patch.object(PromptEditDialog, "exec", fake_exec):
            enter, drop = _send_drop(self.win.sub_view, [img])
            _events(40)

        self.assertTrue(enter.isAccepted())
        self.assertTrue(drop.isAccepted())
        self.assertEqual(captured["title"], "赛博jk立绘")
        self.assertIsNotNone(captured["pending"])
        prompts = self.db.list_prompts(self.cat_a)
        self.assertEqual(len(prompts), 1)
        self.assertEqual(prompts[0]["title"], "赛博jk立绘")
        self.assertEqual(prompts[0]["original_filename"], "赛博jk立绘.png")
        self.assertTrue(
            (self.previews_dir / prompts[0]["preview_filename"]).is_file()
        )

    def test_sub_view_drop_cancel_cleans_temp_preview(self) -> None:
        img = self._make_source_image("取消测试.png")
        self.assertTrue(self.win.open_category(self.cat_a))
        _events(40)

        captured_preview: list[str] = []

        def fake_exec(dialog: PromptEditDialog) -> int:
            self.assertIsNotNone(dialog._pending_image)
            captured_preview.append(dialog._pending_image[0])
            dialog.reject()
            return int(PromptEditDialog.DialogCode.Rejected)

        with patch.object(PromptEditDialog, "exec", fake_exec):
            _send_drop(self.win.sub_view, [img])
            _events(40)

        self.assertEqual(len(captured_preview), 1)
        self.assertFalse((self.previews_dir / captured_preview[0]).exists())
        self.assertEqual(self.db.list_prompts(self.cat_a), [])

    def test_sub_view_drop_multiple_or_unsupported_or_dragging_ignored(
        self,
    ) -> None:
        img1 = self._make_source_image("a.png")
        img2 = self._make_source_image("b.png")
        bad = self.src_dir / "bad.gif"
        bad.write_bytes(b"GIF89a")
        self.assertTrue(self.win.open_category(self.cat_a))
        _events(30)

        with patch("ui.sub_view.show_warning") as warning:
            _send_drop(self.win.sub_view, [img1, img2])
            self.assertFalse(warning.called)
            _events(20)
            self.assertEqual(warning.call_args.args[1], "无法导入多张图片")

            warning.reset_mock()
            _send_drop(self.win.sub_view, [bad])
            self.assertFalse(warning.called)
            _events(20)
            self.assertEqual(warning.call_args.args[1], "不支持的文件格式")

        # 正在卡片拖拽排序时必须忽略外部文件拖放
        self.win.sub_view._drag_session = object()  # type: ignore[assignment]
        enter, drop = _send_drop(self.win.sub_view, [img1])
        self.win.sub_view._drag_session = None
        self.assertFalse(enter.isAccepted())
        self.assertFalse(drop.isAccepted())

    # ---------- 3. 详情页上一条 / 下一条翻页 ----------

    def test_detail_prev_next_respects_pinned_order_and_unsaved_guard(
        self,
    ) -> None:
        p1 = self.db.create_prompt(self.cat_a, "普通1")
        p2 = self.db.create_prompt(self.cat_a, "置顶2")
        p3 = self.db.create_prompt(self.cat_a, "普通3")
        self.db.set_prompt_pinned(p2, True)
        self.db.update_prompt_text(p2, "p2保存内容")
        self.db.update_prompt_text(p1, "p1保存内容")
        # 实时顺序应为：[p2(置顶), p1, p3]

        self.assertTrue(self.win.open_prompt(p2))
        _events(30)
        self.assertEqual(self.win.detail_view.position_label.text(), "1 / 3")
        self.assertFalse(self.win.detail_view.prev_button.isEnabled())
        self.assertTrue(self.win.detail_view.next_button.isEnabled())
        self.assertEqual(
            self.win.detail_view.prev_shortcut.key(),
            QKeySequence("Alt+Left"),
        )
        self.assertEqual(
            self.win.detail_view.next_shortcut.key(),
            QKeySequence("Alt+Right"),
        )

        # 未保存时点下一条 → 取消 → 停留在 p2 且保留草稿
        self.win.detail_view.editor.setPlainText("p2草稿")
        with patch("ui.main_window.ask_unsaved_action", return_value="cancel"):
            self.win.detail_view.next_button.click()
            _events(30)
        self.assertEqual(self.win._current_prompt_id, p2)
        self.assertEqual(self.win.detail_view.editor.toPlainText(), "p2草稿")

        # 未保存时点下一条 → 保存并离开 → 保存 p2 并切到 p1
        with patch("ui.main_window.ask_unsaved_action", return_value="save"):
            self.win.detail_view.next_button.click()
            _events(30)
        self.assertEqual(self.db.get_prompt(p2)["prompt_text"], "p2草稿")
        self.assertEqual(self.win._current_prompt_id, p1)
        self.assertEqual(self.win.detail_view.position_label.text(), "2 / 3")
        self.assertTrue(self.win.detail_view.prev_button.isEnabled())
        self.assertTrue(self.win.detail_view.next_button.isEnabled())

        # 未保存时点下一条 → 不保存离开 → 切到 p3（末尾禁用下一条）
        self.win.detail_view.editor.setPlainText("p1临时改动")
        with patch("ui.main_window.ask_unsaved_action", return_value="discard"):
            self.win.detail_view.next_button.click()
            _events(30)
        self.assertEqual(self.db.get_prompt(p1)["prompt_text"], "p1保存内容")
        self.assertEqual(self.win._current_prompt_id, p3)
        self.assertEqual(self.win.detail_view.position_label.text(), "3 / 3")
        self.assertTrue(self.win.detail_view.prev_button.isEnabled())
        self.assertFalse(self.win.detail_view.next_button.isEnabled())

        # 触发上一条快捷键槽函数回到 p1
        self.win.detail_view._trigger_previous_shortcut()
        _events(20)
        self.assertEqual(self.win._current_prompt_id, p1)

    def test_detail_move_refreshes_prev_next_navigation(self) -> None:
        self.db.create_prompt(self.cat_a, "A1")
        p_move = self.db.create_prompt(self.cat_a, "将被搬走")
        b1 = self.db.create_prompt(self.cat_b, "B1")

        self.assertTrue(self.win.open_prompt(p_move))
        _events(20)
        self.assertEqual(self.win.detail_view.position_label.text(), "2 / 2")

        with patch("ui.main_window.ask_move_target", return_value=self.cat_b):
            self.assertTrue(self.win._move_current_prompt())
            _events(20)

        # 搬到 cat_b 后顺序为 [b1, p_move]
        self.assertEqual(self.win.detail_view.position_label.text(), "2 / 2")
        self.assertTrue(self.win.detail_view.prev_button.isEnabled())
        self.assertFalse(self.win.detail_view.next_button.isEnabled())
        self.win.open_previous_prompt()
        self.assertEqual(self.win._current_prompt_id, b1)

    def test_new_action_buttons_have_disabled_stylesheet_rules(self) -> None:
        for theme in ("dark", "light"):
            qss = build_stylesheet(theme)
            self.assertIn(
                "QPushButton#backupButton:disabled, "
                "QPushButton#detailPrevButton:disabled, "
                "QPushButton#detailNextButton:disabled",
                qss,
            )
            self.assertIn("QPushButton#backupButton::menu-indicator", qss)
            self.assertIn(
                "QPushButton#copyFilenameButton:disabled, "
                "QPushButton#locateOriginalButton:disabled",
                qss,
            )

    def test_detail_prev_next_shortcuts_work_outside_detail_focus_and_ignore_when_hidden(
        self,
    ) -> None:
        p1 = self.db.create_prompt(self.cat_a, "第1条")
        p2 = self.db.create_prompt(self.cat_a, "第2条")
        self.assertTrue(self.win.open_prompt(p1))
        _events(30)

        self.assertEqual(
            self.win.detail_view.prev_shortcut.context(),
            Qt.ShortcutContext.WindowShortcut,
        )
        self.assertEqual(
            self.win.detail_view.next_shortcut.context(),
            Qt.ShortcutContext.WindowShortcut,
        )

        # 点到第 2 条（此时 next_button 禁用），将焦点切到顶栏按钮后再按 Alt+Left / Alt+Right
        self.win.detail_view.next_button.click()
        _events(30)
        self.assertEqual(self.win._current_prompt_id, p2)
        self.assertFalse(self.win.detail_view.next_button.isEnabled())

        self.win.theme_button.setFocus()
        _events(20)
        QTest.keyClick(
            self.win.theme_button,
            Qt.Key.Key_Left,
            Qt.KeyboardModifier.AltModifier,
        )
        _events(30)
        self.assertEqual(self.win._current_prompt_id, p1)

        self.win.theme_button.setFocus()
        _events(20)
        QTest.keyClick(
            self.win.theme_button,
            Qt.Key.Key_Right,
            Qt.KeyboardModifier.AltModifier,
        )
        _events(30)
        self.assertEqual(self.win._current_prompt_id, p2)

        # 返回次目录页后详情页不可见，快捷键和槽函数均不得误触发
        self.assertTrue(self.win.open_category(self.cat_a))
        _events(30)
        self.assertFalse(self.win.detail_view.isVisible())
        triggered: list[str] = []
        self.win.detail_view.previous_requested.connect(
            lambda: triggered.append("prev")
        )
        self.win.detail_view._trigger_previous_shortcut()
        QTest.keyClick(
            self.win.sub_view,
            Qt.Key.Key_Left,
            Qt.KeyboardModifier.AltModifier,
        )
        _events(30)
        self.assertEqual(triggered, [])
        self.assertEqual(self.win.current_page, "sub")
        self.assertIsNone(self.win._current_prompt_id)

    # ---------- 4. 主窗口顶栏一键备份 ----------

    def test_backup_button_clean_and_unsaved_paths(self) -> None:
        pid = self.db.create_prompt(self.cat_a, "备份样本")
        self.db.update_prompt_text(pid, "已保存内容")
        self.assertTrue(self.win.open_prompt(pid))
        _events(20)

        # 干净状态通过「备份 ▾ -> 导出数据备份…」直接备份
        self.assertEqual(self.win.backup_menu_button.text(), "备份 ▾")
        self.assertEqual(
            [action.text() for action in self.win.backup_menu.actions()],
            ["导出数据备份…", "从备份包恢复…"],
        )
        clean_zip = self.root / "out" / "clean.zip"
        with patch(
            "ui.main_window.QFileDialog.getSaveFileName",
            return_value=(str(clean_zip), "ZIP 备份包 (*.zip)"),
        ), patch("ui.main_window.show_info") as info:
            self.win.backup_export_action.trigger()
            _events(20)
        self.assertTrue(clean_zip.is_file())
        info.assert_called_once()

        # 未保存草稿 → 取消
        self.win.detail_view.editor.setPlainText("草稿1")
        with patch(
            "ui.main_window.ask_backup_unsaved_action", return_value="cancel"
        ), patch("ui.main_window.QFileDialog.getSaveFileName") as file_dlg:
            self.assertFalse(self.win._backup_data())
        file_dlg.assert_not_called()

        # 未保存草稿 → 直接备份已保存内容（不覆盖数据库）
        skip_zip = self.root / "out" / "skip.zip"
        with patch(
            "ui.main_window.ask_backup_unsaved_action", return_value="skip"
        ), patch(
            "ui.main_window.QFileDialog.getSaveFileName",
            return_value=(str(skip_zip), "ZIP 备份包 (*.zip)"),
        ), patch("ui.main_window.show_info"):
            self.assertTrue(self.win._backup_data())
        self.assertEqual(self._read_backed_up_text(skip_zip, pid), "已保存内容")
        self.assertEqual(self.win.detail_view.editor.toPlainText(), "草稿1")
        self.assertTrue(self.win.detail_view.has_unsaved_changes())

        # 未保存草稿 → 保存并备份
        save_zip = self.root / "out" / "save.zip"
        with patch(
            "ui.main_window.ask_backup_unsaved_action", return_value="save"
        ), patch(
            "ui.main_window.QFileDialog.getSaveFileName",
            return_value=(str(save_zip), "ZIP 备份包 (*.zip)"),
        ), patch("ui.main_window.show_info"):
            self.assertTrue(self.win._backup_data())
        self.assertEqual(self._read_backed_up_text(save_zip, pid), "草稿1")
        self.assertFalse(self.win.detail_view.has_unsaved_changes())

    def test_restore_button_full_flow_reloads_ui_theme_and_handles_cancel_and_unsaved(
        self,
    ) -> None:
        # 1. 准备待恢复的目标快照（浅色主题 + grid 视图 + 1 个主类 + 1 条带预览图记录）
        self.win._set_theme("light")
        self.win._set_sub_view_mode("grid")
        p_orig = self.db.create_prompt(self.cat_a, "快照条目")
        img = self._make_source_image("snap.png", (150, 190, 210))
        self.assertTrue(self.win.open_prompt(p_orig))
        self.assertTrue(self.win._replace_current_prompt_image(str(img)))
        self.db.update_prompt_text(p_orig, "快照里的正文")
        snap_zip = self.root / "out" / "snap.zip"
        with patch(
            "ui.main_window.QFileDialog.getSaveFileName",
            return_value=(str(snap_zip), "ZIP 备份包 (*.zip)"),
        ), patch("ui.main_window.show_info"):
            self.assertTrue(self.win._backup_data())

        # 2. 切换为深色主题 + list 视图，改数据并制造详情页未保存草稿
        self.win._set_theme("dark")
        self.win._set_sub_view_mode("list")
        self.db.create_category("恢复后应消失的新分类")
        self.win.detail_view.editor.setPlainText("恢复前未保存的草稿")
        _events(20)
        self.assertTrue(self.win.detail_view.has_unsaved_changes())

        # 2a. 未保存草稿 -> 取消 -> 不弹文件选择框
        with patch(
            "ui.main_window.ask_restore_unsaved_action", return_value="cancel"
        ), patch("ui.main_window.QFileDialog.getOpenFileName") as open_dlg:
            self.assertFalse(self.win._restore_data())
        open_dlg.assert_not_called()

        # 2b. 选择无效 ZIP -> 弹警告且不覆盖数据
        bad_zip = self.root / "out" / "invalid.zip"
        bad_zip.write_bytes(b"not a zip")
        with patch(
            "ui.main_window.ask_restore_unsaved_action", return_value="discard"
        ), patch(
            "ui.main_window.QFileDialog.getOpenFileName",
            return_value=(str(bad_zip), "ZIP 备份包 (*.zip)"),
        ), patch("ui.main_window.show_warning") as warning:
            self.assertFalse(self.win._restore_data())
        self.assertEqual(warning.call_args.args[1], "备份包无效")
        self.assertEqual(len(self.db.list_categories()), 3)

        # 2c. 选择有效 ZIP -> 二次确认点取消 -> 数据不变
        with patch(
            "ui.main_window.ask_restore_unsaved_action", return_value="discard"
        ), patch(
            "ui.main_window.QFileDialog.getOpenFileName",
            return_value=(str(snap_zip), "ZIP 备份包 (*.zip)"),
        ), patch(
            "ui.main_window.confirm_restore_backup", return_value=False
        ):
            self.assertFalse(self.win._restore_data())
        self.assertEqual(len(self.db.list_categories()), 3)

        # 2d. 通过菜单动作触发恢复 -> 保存草稿并确认恢复 -> 界面热重载 + 回滚包含草稿
        captured_info: list[str] = []
        with patch(
            "ui.main_window.ask_restore_unsaved_action", return_value="save"
        ), patch(
            "ui.main_window.QFileDialog.getOpenFileName",
            return_value=(str(snap_zip), "ZIP 备份包 (*.zip)"),
        ), patch(
            "ui.main_window.confirm_restore_backup", return_value=True
        ), patch(
            "ui.main_window.show_info",
            side_effect=lambda _p, _t, text: captured_info.append(text),
        ):
            self.win.backup_restore_action.trigger()
            _events(20)
        _events(30)

        self.assertEqual(self.win.current_page, "home")
        self.assertEqual(self.win._theme, "light")
        self.assertEqual(self.win._sub_view_mode, "grid")
        self.assertEqual(self.win.sub_view.view_mode, "grid")
        self.assertFalse(self.win.detail_view.has_unsaved_changes())
        self.assertFalse(self.win.detail_view.editor.isEnabled())
        self.assertFalse(self.win.detail_view.edit_info_button.isEnabled())
        self.assertFalse(self.win.detail_view.copy_button.isEnabled())
        self.assertEqual(len(self.db.list_categories()), 2)
        self.assertEqual(self.db.get_prompt(p_orig)["prompt_text"], "快照里的正文")
        self.assertTrue(captured_info and "自动回滚备份" in captured_info[0])

        rb_zips = list((self.root / "backups").glob("PromptBook_pre_restore_*.zip"))
        self.assertEqual(len(rb_zips), 1)
        self.assertEqual(
            self._read_backed_up_text(rb_zips[0], p_orig), "恢复前未保存的草稿"
        )

    def _read_backed_up_text(self, archive_path: Path, prompt_id: int) -> str:
        extract_dir = self.root / f"extract_{archive_path.stem}"
        with zipfile.ZipFile(archive_path, "r") as archive:
            archive.extract("data/prompts.db", extract_dir)
        conn = sqlite3.connect(str(extract_dir / "data" / "prompts.db"))
        try:
            row = conn.execute(
                "SELECT prompt_text FROM prompts WHERE id = ?", (prompt_id,)
            ).fetchone()
            return row[0] if row else ""
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
