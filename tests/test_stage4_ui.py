from __future__ import annotations

import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from database import Database
from tests.support import make_scratch_dir, remove_scratch_dir
from ui.dialogs import PromptEditDialog, build_unsaved_box
from ui.main_window import MainWindow
from ui.theme import (
    DEFAULT_THEME,
    THEMES,
    build_stylesheet,
    normalize_theme,
)


APP = QApplication.instance() or QApplication([])
APP.setQuitOnLastWindowClosed(False)


def _events(wait: int = 0) -> None:
    if wait:
        QTest.qWait(wait)
    APP.processEvents()


def _contrast(foreground: str, background: str) -> float:
    def luminance(color: str) -> float:
        color = color.lstrip("#")
        channels = [int(color[index : index + 2], 16) / 255 for index in (0, 2, 4)]
        linear = [
            value / 12.92
            if value <= 0.04045
            else ((value + 0.055) / 1.055) ** 2.4
            for value in channels
        ]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    light, dark = sorted((luminance(foreground), luminance(background)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


class Stage4TestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_scratch_dir()
        self.addCleanup(remove_scratch_dir, self.root)
        self.db = Database(self.root / "data" / "prompts.db")
        self.addCleanup(self.db.close)
        self.previews_dir = self.root / "previews"
        self.category_id = self.db.create_category("连衣裙")
        self.prompt_id = self.db.create_prompt(self.category_id, "法式碎花茶歇裙")
        self.saved_text = "奶油白底小雏菊碎花茶歇裙。\n\n柔和侧逆光，胶片颗粒。"
        self.db.update_prompt_text(self.prompt_id, self.saved_text)
        self.other_pid = self.db.create_prompt(self.category_id, "白色蕾丝长裙")
        self.db.update_prompt_text(self.other_pid, "傍晚海边，白色蕾丝长裙。")
        self.windows: list[MainWindow] = []
        self.win = self._new_window()

    def _new_window(self) -> MainWindow:
        window = MainWindow(self.db, previews_dir=self.previews_dir)
        self.windows.append(window)
        return window

    def tearDown(self) -> None:
        for window in reversed(self.windows):
            try:
                window.hide()
                window.deleteLater()
            except RuntimeError:
                pass
        _events()

    def _show(self, window: MainWindow | None = None) -> MainWindow:
        window = window or self.win
        window.show()
        window.activateWindow()
        _events(120)
        return window

    def _open_dirty(self, text: str = "还没保存的新草稿") -> MainWindow:
        window = self._show()
        self.assertTrue(window.open_prompt(self.prompt_id))
        _events(80)
        window.detail_view.editor.setPlainText(text)
        _events(40)
        return window


class ThemeTests(Stage4TestCase):
    def test_first_launch_defaults_to_dark_then_toggle_persists_and_restarts_light(
        self,
    ) -> None:
        window = self._show()
        self.assertEqual(DEFAULT_THEME, "dark")
        self.assertIsNone(self.db.get_setting("theme"))
        self.assertEqual(window._theme, "dark")
        self.assertEqual(window.theme_button.text(), "☀ 日间")
        self.assertIn("切换到浅色日间主题", window.theme_button.toolTip())
        self.assertEqual(
            APP.palette().color(QPalette.ColorRole.Window).name().lower(),
            THEMES["dark"].bg.lower(),
        )
        self.assertEqual(APP.styleSheet(), build_stylesheet("dark"))

        window.theme_button.click()
        _events(120)
        self.assertEqual(window._theme, "light")
        self.assertEqual(self.db.get_setting("theme"), "light")
        self.assertEqual(window.theme_button.text(), "☾ 夜间")
        self.assertEqual(
            APP.palette().color(QPalette.ColorRole.Window).name().lower(),
            THEMES["light"].bg.lower(),
        )
        self.assertEqual(APP.styleSheet(), build_stylesheet("light"))

        self.assertTrue(window.close())
        _events(80)
        restarted = self._show(self._new_window())
        self.assertEqual(restarted._theme, "light")
        self.assertEqual(restarted.theme_button.text(), "☾ 夜间")
        self.assertEqual(APP.styleSheet(), build_stylesheet("light"))
        self.assertEqual(
            APP.palette().color(QPalette.ColorRole.Window).name().lower(),
            THEMES["light"].bg.lower(),
        )

        restarted.theme_button.click()
        _events(100)
        self.assertEqual(restarted._theme, "dark")
        self.assertEqual(self.db.get_setting("theme"), "dark")
        self.assertEqual(APP.styleSheet(), build_stylesheet("dark"))
        restarted.close()

    def test_theme_palettes_have_readable_contrast_and_full_qss_coverage(self) -> None:
        self.assertEqual(normalize_theme("unknown"), "dark")
        self.assertEqual(normalize_theme(None), "dark")
        required_qss = (
            "QMainWindow, QDialog",
            "QLineEdit#globalSearchEdit",
            "QTextEdit#promptEditor",
            "QPushButton#themeToggleButton",
            "QPushButton#copyPromptButton",
            'QPushButton#saveButton[dirty="true"]',
            "QPushButton#breadcrumbLink",
            "QLabel#pinBadge",
            "QFrame#categoryRow",
            "QFrame#promptCard",
            "QComboBox::drop-down",
            "QListWidget::item:selected",
            "QScrollBar:vertical",
            "QScrollBar::handle:horizontal",
            "QMenu::item:selected",
            "QMessageBox QLabel",
            "QStatusBar",
            "QLabel#homeEmptyState",
            "QSplitter::handle",
        )
        for theme_name in ("dark", "light"):
            spec = THEMES[theme_name]
            stylesheet = build_stylesheet(theme_name)
            for token in required_qss:
                self.assertIn(token, stylesheet, f"{theme_name}: {token}")
            self.assertNotIn("$", stylesheet)
            pairs = (
                ("正文/窗口", spec.text, spec.bg),
                ("正文/卡片", spec.text, spec.panel),
                ("正文/输入框", spec.text, spec.input_bg),
                ("次要文字/窗口", spec.muted, spec.bg),
                ("次要文字/卡片", spec.muted, spec.panel),
                ("强调文字/窗口", spec.accent, spec.bg),
                ("主按钮文字/主按钮", spec.accent_text, spec.accent),
                ("主按钮悬停", spec.accent_text, spec.accent_hover),
                ("危险操作/卡片", spec.danger, spec.panel),
                ("未保存状态/卡片", spec.warning, spec.panel),
                ("置顶徽标/卡片", spec.pin_text, spec.panel),
            )
            for label, foreground, background in pairs:
                self.assertGreaterEqual(
                    _contrast(foreground, background),
                    4.5,
                    f"{theme_name} {label}",
                )

    def test_toggling_theme_keeps_dirty_text_cursor_and_save_state(self) -> None:
        window = self._show()
        window.open_prompt(self.prompt_id)
        _events(80)
        detail = window.detail_view
        draft = "未保存的草稿第一行\n未保存的第二行——换主题也不能丢"
        detail.editor.setPlainText(draft)
        cursor = detail.editor.textCursor()
        cursor.setPosition(len("未保存的草稿第一行") + 2)
        detail.editor.setTextCursor(cursor)
        expected_position = detail.editor.textCursor().position()
        _events(60)
        self.assertEqual(detail.status_label.text(), "● 未保存")
        self.assertTrue(detail.save_button.isEnabled())

        window.theme_button.click()
        _events(150)
        self.assertEqual(window._theme, "light")
        self.assertEqual(window.current_page, "detail")
        self.assertEqual(window._current_prompt_id, self.prompt_id)
        self.assertEqual(detail.editor.toPlainText(), draft)
        self.assertEqual(detail.editor.textCursor().position(), expected_position)
        self.assertTrue(detail.has_unsaved_changes())
        self.assertEqual(detail.status_label.text(), "● 未保存")
        self.assertTrue(detail.save_button.isEnabled())
        self.assertTrue(detail.save_button.property("dirty"))
        self.assertEqual(self.db.get_prompt(self.prompt_id)["prompt_text"], self.saved_text)
        self.assertTrue(detail.title_label.isVisible())
        self.assertTrue(detail.editor.isEnabled())

        window.theme_button.click()
        _events(150)
        self.assertEqual(window._theme, "dark")
        self.assertEqual(detail.editor.toPlainText(), draft)
        self.assertEqual(detail.editor.textCursor().position(), expected_position)
        self.assertEqual(detail.status_label.text(), "● 未保存")
        self.assertTrue(detail.save_button.isEnabled())
        self.assertEqual(self.db.get_prompt(self.prompt_id)["prompt_text"], self.saved_text)

    def test_search_query_and_results_survive_theme_switch(self) -> None:
        window = self._show()
        window.search_edit.setText("裙")
        _events(100)
        self.assertEqual(window.current_page, "search")
        before_categories = [row["id"] for row in window.search_view.categories]
        before_prompts = [row["id"] for row in window.search_view.prompts]
        self.assertEqual(len(window.search_view.category_rows), len(before_categories))
        self.assertEqual(len(window.search_view.prompt_rows), len(before_prompts))

        window.theme_button.click()
        _events(150)
        self.assertEqual(window._theme, "light")
        self.assertEqual(window.current_page, "search")
        self.assertEqual(window.search_edit.text(), "裙")
        self.assertEqual(window.search_view.query, "裙")
        self.assertEqual(
            [row["id"] for row in window.search_view.categories], before_categories
        )
        self.assertEqual(
            [row["id"] for row in window.search_view.prompts], before_prompts
        )
        self.assertEqual(len(window.search_view.prompt_rows), len(before_prompts))
        self.assertEqual(window.search_view.summary.text()[:6], "关键词「裙」")


class SaveCopyAndGuardTests(Stage4TestCase):
    def test_snapshot_dirty_state_button_and_ctrl_s_shortcut(self) -> None:
        window = self._show()
        window.open_prompt(self.prompt_id)
        _events(100)
        detail = window.detail_view
        self.assertEqual(detail.status_label.text(), "已保存")
        self.assertFalse(detail.save_button.isEnabled())
        self.assertFalse(detail.save_button.property("dirty"))
        self.assertTrue(detail.editor.isEnabled())
        self.assertTrue(detail.copy_button.isEnabled())
        self.assertEqual(detail.copy_button.text(), "复制提示词")

        detail.editor.setPlainText(self.saved_text + " ")
        _events(50)
        self.assertEqual(detail.status_label.text(), "● 未保存")
        self.assertTrue(detail.save_button.isEnabled())
        self.assertTrue(detail.save_button.property("dirty"))
        self.assertTrue(detail.status_label.property("dirty"))

        # 改回与快照完全一致：重新成为干净状态，保存按钮自动禁用。
        detail.editor.setPlainText(self.saved_text)
        _events(50)
        self.assertEqual(detail.status_label.text(), "已保存")
        self.assertFalse(detail.save_button.isEnabled())
        self.assertFalse(detail.save_button.property("dirty"))
        self.assertFalse(detail.has_unsaved_changes())

        # 干净时 Ctrl+S 不做无意义写库。
        detail.editor.setFocus()
        _events(30)
        with patch.object(
            self.db, "update_prompt_text", wraps=self.db.update_prompt_text
        ) as update:
            QTest.keyClick(
                detail.editor, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier
            )
            _events(80)
        update.assert_not_called()
        self.assertEqual(detail.status_label.text(), "已保存")

        # 变脏后按钮高亮，Ctrl+S 走与保存按钮相同的保存路径。
        draft = self.saved_text + "\n\n这是 Ctrl+S 保存的追加段落。"
        detail.editor.setPlainText(draft)
        _events(60)
        self.assertTrue(detail.save_button.isEnabled())
        detail.editor.setFocus()
        _events(30)
        with patch.object(
            self.db, "update_prompt_text", wraps=self.db.update_prompt_text
        ) as update:
            QTest.keyClick(
                detail.editor, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier
            )
            _events(120)
        update.assert_called_once_with(self.prompt_id, draft)
        self.assertEqual(self.db.get_prompt(self.prompt_id)["prompt_text"], draft)
        self.assertEqual(detail.editor.toPlainText(), draft)
        self.assertEqual(detail.status_label.text(), "已保存")
        self.assertFalse(detail.save_button.isEnabled())
        self.assertFalse(detail.save_button.property("dirty"))

        # Ctrl+S 只在详情页可见时生效；回到主目录后不会误保存旧编辑框。
        self.assertTrue(window.go_home())
        _events(80)
        self.assertEqual(window.current_page, "home")
        with patch.object(
            self.db, "update_prompt_text", wraps=self.db.update_prompt_text
        ) as update:
            QTest.keyClick(
                window.search_edit, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier
            )
            _events(60)
        update.assert_not_called()

    def test_unsaved_box_uses_exact_wording_and_three_buttons(self) -> None:
        box, save_button, discard_button, cancel_button = build_unsaved_box(
            self.win, "法式碎花茶歇裙"
        )
        self.addCleanup(box.deleteLater)
        self.assertEqual(box.text(), "当前提示词有未保存的修改")
        self.assertIn("法式碎花茶歇裙", box.informativeText())
        self.assertEqual(save_button.text(), "保存并离开")
        self.assertEqual(discard_button.text(), "不保存直接离开")
        self.assertEqual(cancel_button.text(), "取消")
        self.assertIs(box.defaultButton(), save_button)
        self.assertIs(box.escapeButton(), cancel_button)

    def test_search_guard_is_reentrant_safe_cancel_clears_and_next_attempt_works(
        self,
    ) -> None:
        window = self._open_dirty()
        calls: list[str] = []

        def answer_and_try_to_race(parent, title):
            calls.append(title)
            # 弹窗期间模拟又有键盘输入/程序重入：防重入锁应直接忽略，不能再弹第二个框。
            window.search_edit.setText("第二次输入")
            _events()
            return "cancel"

        with patch(
            "ui.main_window.ask_unsaved_action", side_effect=answer_and_try_to_race
        ) as ask:
            window.search_edit.setText("第一次输入")
            _events(80)
        self.assertEqual(len(calls), 1)
        ask.assert_called_once()
        self.assertEqual(window.current_page, "detail")
        self.assertEqual(window._current_prompt_id, self.prompt_id)
        self.assertEqual(window.search_edit.text(), "")
        self.assertEqual(window.detail_view.editor.toPlainText(), "还没保存的新草稿")
        self.assertTrue(window.detail_view.has_unsaved_changes())
        self.assertEqual(window.detail_view.status_label.text(), "● 未保存")
        self.assertIsNone(window._search_origin_widget)
        self.assertEqual(self.db.get_prompt(self.prompt_id)["prompt_text"], self.saved_text)

        # 取消后搜索框已干净回退，下一次重新输入可正常进入搜索；选择不保存离开。
        with patch("ui.main_window.ask_unsaved_action", return_value="discard") as ask:
            window.search_edit.setText("裙")
            _events(120)
        ask.assert_called_once()
        self.assertEqual(window.current_page, "search")
        self.assertEqual(window.search_edit.text(), "裙")
        self.assertEqual(window.search_view.query, "裙")
        self.assertIn(self.prompt_id, [row["id"] for row in window.search_view.prompts])
        self.assertFalse(window.detail_view.has_unsaved_changes())
        self.assertEqual(self.db.get_prompt(self.prompt_id)["prompt_text"], self.saved_text)

    def test_dirty_move_from_detail_stays_in_place_without_unsaved_prompt(self) -> None:
        target = self.db.create_category("上衣")
        window = self._open_dirty("搬家时仍然保留的未保存正文")
        detail = window.detail_view
        with patch("ui.main_window.ask_unsaved_action") as unsaved, patch(
            "ui.main_window.ask_move_target", return_value=target
        ) as ask_move:
            detail.move_button.click()
            _events(120)
        ask_move.assert_called_once()
        unsaved.assert_not_called()
        moved = self.db.get_prompt(self.prompt_id)
        self.assertEqual(moved["category_id"], target)
        self.assertEqual(moved["prompt_text"], self.saved_text)
        self.assertEqual(window.current_page, "detail")
        self.assertEqual(detail.editor.toPlainText(), "搬家时仍然保留的未保存正文")
        self.assertTrue(detail.has_unsaved_changes())
        self.assertEqual(detail.status_label.text(), "● 未保存")
        self.assertTrue(detail.save_button.isEnabled())
        self.assertEqual(window._current_category_id, target)
        self.assertEqual(
            window.statusBar().currentMessage(), "已搬移至「上衣」"
        )
        breadcrumb_texts = [
            window.breadcrumb_layout.itemAt(index).widget().text()
            for index in range(window.breadcrumb_layout.count())
            if window.breadcrumb_layout.itemAt(index).widget() is not None
        ]
        self.assertIn("上衣", breadcrumb_texts)

    def test_copy_uses_current_unsaved_full_text_and_feedback_restores(self) -> None:
        window = self._open_dirty()
        detail = window.detail_view
        draft = "未保存草稿第一行\n第二行：橙色长裙，海边逆光。\n\n最后一行。"
        detail.editor.setPlainText(draft)
        _events(60)
        clipboard = QApplication.clipboard()
        clipboard.setText("旧剪贴板")
        detail.copy_button.click()
        _events(50)
        self.assertEqual(clipboard.text(), draft)
        self.assertEqual(detail.editor.toPlainText(), draft)
        self.assertEqual(detail.copy_button.text(), "已复制 ✓")
        self.assertTrue(detail.copy_button.property("copied"))
        self.assertTrue(detail.has_unsaved_changes())
        self.assertEqual(detail.status_label.text(), "● 未保存")
        self.assertEqual(self.db.get_prompt(self.prompt_id)["prompt_text"], self.saved_text)

        # 约 1.5 秒内保持确认，之后自动恢复；复制不改变脏状态与正文。
        QTest.qWait(950)
        _events()
        self.assertEqual(detail.copy_button.text(), "已复制 ✓")
        QTest.qWait(720)
        _events()
        self.assertEqual(detail.copy_button.text(), "复制提示词")
        self.assertFalse(detail.copy_button.property("copied"))
        self.assertEqual(detail.editor.toPlainText(), draft)
        self.assertTrue(detail.has_unsaved_changes())

        # 连续点击会重新计时；切换到另一条次目录时应立即复位，不带走旧提示。
        detail.copy_button.click()
        _events(30)
        self.assertEqual(detail.copy_button.text(), "已复制 ✓")
        QTest.qWait(850)
        _events()
        detail.copy_button.click()
        _events(30)
        QTest.qWait(800)
        _events()
        self.assertEqual(detail.copy_button.text(), "已复制 ✓")
        detail.discard_changes()
        self.assertTrue(window.open_prompt(self.other_pid))
        _events(80)
        self.assertEqual(detail.copy_button.text(), "复制提示词")
        self.assertFalse(detail.copy_button.property("copied"))
        self.assertFalse(detail._copy_reset_timer.isActive())
        clipboard.clear()


class WindowAndBoundaryTests(Stage4TestCase):
    def test_normal_window_size_and_maximized_state_are_remembered(self) -> None:
        window = self._show()
        window.resize(1016, 668)
        _events(100)
        self.assertTrue(window.close())
        _events(100)
        self.assertEqual(self.db.get_setting("window_size"), "1016x668")
        self.assertEqual(self.db.get_setting("window_maximized"), "0")

        restored = self._show(self._new_window())
        self.assertEqual((restored.width(), restored.height()), (1016, 668))
        self.assertFalse(restored.start_maximized)
        restored.resize(1024, 684)
        _events(80)
        restored.showMaximized()
        _events(160)
        self.assertTrue(restored.isMaximized())
        self.assertTrue(restored.close())
        _events(120)
        self.assertEqual(self.db.get_setting("window_maximized"), "1")
        normal_size = self.db.get_setting("window_size")
        self.assertRegex(normal_size or "", r"^\d+x\d+$")
        normal_w, normal_h = (int(part) for part in normal_size.split("x"))
        self.assertGreaterEqual(normal_w, 900)
        self.assertGreaterEqual(normal_h, 600)

        maximized_next = self._new_window()
        self.assertTrue(maximized_next.start_maximized)
        self.assertEqual((maximized_next.width(), maximized_next.height()), (normal_w, normal_h))
        maximized_next.showMaximized()
        _events(120)
        self.assertTrue(maximized_next.isMaximized())
        self.assertFalse(maximized_next.isMinimized())
        self.assertTrue(maximized_next.close())
        _events(100)
        self.assertEqual(self.db.get_setting("window_maximized"), "1")

    def test_invalid_window_settings_fall_back_and_cancelled_close_saves_nothing(
        self,
    ) -> None:
        self.db.set_setting("window_size", "not-a-size")
        self.db.set_setting("window_maximized", "0")
        invalid = self._new_window()
        self.assertEqual((invalid.width(), invalid.height()), (1180, 760))

        self.db.set_setting("window_size", "120x90")
        tiny = self._new_window()
        self.assertEqual(
            (tiny.width(), tiny.height()), (tiny.minimumWidth(), tiny.minimumHeight())
        )
        self.assertEqual((tiny.width(), tiny.height()), (900, 600))

        # 关闭时被未保存弹窗取消：窗口不能真的关闭，也不能覆盖上次窗口状态。
        self.db.set_setting("window_size", "1111x711")
        dirty = self._open_dirty()
        dirty.resize(1004, 652)
        _events(80)
        with patch("ui.main_window.ask_unsaved_action", return_value="cancel") as ask:
            self.assertFalse(dirty.close())
            _events(80)
        ask.assert_called_once()
        self.assertTrue(dirty.isVisible())
        self.assertEqual(dirty.current_page, "detail")
        self.assertEqual(self.db.get_setting("window_size"), "1111x711")
        self.assertEqual(self.db.get_setting("window_maximized"), "0")
        dirty.detail_view.discard_changes()

    def test_long_titles_and_filenames_elide_with_full_tooltips_in_all_views(
        self,
    ) -> None:
        long_category = "超长主目录名称：" + "洛可可宫廷风茶歇礼服与配饰灵感" * 3
        long_title = "超长次目录标题：" + "暮色花园里的层叠薄纱与缎面蝴蝶结" * 4
        long_filename = "超长原图片文件名_" + "奶油白蕾丝刺绣细节参考" * 8 + ".png"
        long_category_id = self.db.create_category(long_category)
        long_prompt_id = self.db.create_prompt(
            long_category_id,
            long_title,
            "不存在的预览文件.jpg",
            r"C:\很长的来源路径",
            long_filename,
        )
        window = self._show()
        window.home_view.refresh(self.db.list_categories())
        _events(130)
        home = window.home_view
        category_row = next(
            row for row in home.rows if row.category_id == long_category_id
        )
        self.assertEqual(category_row.name_label.full_text(), long_category)
        self.assertTrue(category_row.name_label.text().endswith("…"))
        self.assertNotEqual(category_row.name_label.text(), long_category)
        self.assertEqual(category_row.name_label.toolTip(), long_category)
        self.assertLessEqual(category_row.width(), home.scroll_area.viewport().width())
        self.assertLessEqual(category_row.height(), 120)

        window.open_category(long_category_id)
        _events(150)
        sub = window.sub_view
        self.assertEqual(sub.heading.full_text(), long_category)
        self.assertTrue(sub.heading.text().endswith("…"))
        self.assertNotEqual(sub.heading.text(), long_category)
        self.assertEqual(sub.heading.toolTip(), long_category)
        list_row = next(row for row in sub.rows if row.prompt_id == long_prompt_id)
        self.assertEqual(list_row.title_label.full_text(), long_title)
        self.assertTrue(list_row.title_label.text().endswith("…"))
        self.assertEqual(list_row.title_label.toolTip(), long_title)
        self.assertEqual(list_row.filename_label.full_text(), long_filename)
        self.assertTrue(list_row.filename_label.text().endswith("…"))
        self.assertEqual(list_row.filename_label.toolTip(), long_filename)
        self.assertLessEqual(list_row.width(), sub.scroll_area.viewport().width())
        self.assertLessEqual(list_row.height(), 140)

        sub.grid_button.click()
        _events(220)
        card = next(row for row in sub.rows if row.prompt_id == long_prompt_id)
        self.assertEqual(card.title_label.full_text(), long_title)
        self.assertTrue(card.title_label.text().endswith("…"))
        self.assertEqual(card.title_label.toolTip(), long_title)
        self.assertEqual(card.filename_label.full_text(), long_filename)
        self.assertTrue(card.filename_label.text().endswith("…"))
        self.assertEqual(card.filename_label.toolTip(), long_filename)
        self.assertLessEqual(card.width(), sub.scroll_area.viewport().width())
        self.assertLessEqual(card.height(), 380)

        # 搜索结果同样单行省略。
        window._show_home()
        _events(80)
        window.search_edit.setText(long_title[:12])
        _events(180)
        self.assertEqual(window.current_page, "search")
        search_row = next(
            row for row in window.search_view.prompt_rows if row.prompt_id == long_prompt_id
        )
        self.assertEqual(search_row.title_label.full_text(), long_title)
        self.assertTrue(search_row.title_label.text().endswith("…"))
        self.assertEqual(search_row.title_label.toolTip(), long_title)
        self.assertEqual(search_row.filename_label.full_text(), long_filename)
        self.assertTrue(search_row.filename_label.text().endswith("…"))
        self.assertLessEqual(
            search_row.width(), window.search_view.scroll_area.viewport().width()
        )
        window.search_edit.clear()
        _events(100)

        # 详情页大标题与原文件名也保持单行；操作按钮不被长文字挤走。
        self.assertTrue(window.open_prompt(long_prompt_id))
        _events(180)
        detail = window.detail_view
        self.assertEqual(detail.title_label.full_text(), long_title)
        self.assertTrue(detail.title_label.text().endswith("…"))
        self.assertEqual(detail.title_label.toolTip(), long_title)
        self.assertEqual(detail.filename_label.full_text(), long_filename)
        self.assertTrue(detail.filename_label.text().endswith("…"))
        self.assertEqual(detail.filename_label.toolTip(), long_filename)
        self.assertLessEqual(
            detail.title_label.geometry().right(), detail.edit_info_button.geometry().left()
        )
        self.assertTrue(detail.edit_info_button.isVisible())
        self.assertLessEqual(detail.filename_label.width(), detail.image_stack.width())

        edit_dialog = PromptEditDialog(
            window,
            mode="edit",
            previews_dir=self.previews_dir,
            initial_title=long_title,
            current_preview="不存在的预览文件.jpg",
            current_original_path=r"C:\很长的来源路径",
            current_original_filename=long_filename,
        )
        edit_dialog.show()
        _events(120)
        try:
            self.assertEqual(edit_dialog.filename_label.full_text(), long_filename)
            self.assertTrue(edit_dialog.filename_label.text().endswith("…"))
            self.assertEqual(edit_dialog.filename_label.toolTip(), long_filename)
            self.assertLessEqual(edit_dialog.filename_label.width(), edit_dialog.width())
        finally:
            edit_dialog.close()
            edit_dialog.deleteLater()
            _events(50)

    def test_friendly_empty_states_for_home_sub_and_no_result_search(self) -> None:
        empty_root = make_scratch_dir()
        self.addCleanup(remove_scratch_dir, empty_root)
        empty_db = Database(empty_root / "data" / "prompts.db")
        self.addCleanup(empty_db.close)
        empty = self._show(
            MainWindow(empty_db, previews_dir=empty_root / "previews")
        )
        self.assertEqual(empty._theme, "dark")
        empty_state = empty.home_view.empty_label
        self.assertEqual(empty_state.objectName(), "homeEmptyState")
        self.assertIn("还没有主目录", empty_state.text())
        self.assertIn("新建主目录", empty_state.text())
        self.assertIn("例图", empty_state.text())

        empty_category = empty_db.create_category("空的主目录")
        empty.open_category(empty_category)
        _events(120)
        sub_empty = empty.sub_view.empty_label
        self.assertEqual(sub_empty.objectName(), "subEmptyState")
        self.assertIn("还没有次目录", sub_empty.text())
        self.assertIn("新建次目录", sub_empty.text())
        self.assertIn("提示词", sub_empty.text())

        empty.search_edit.setText("肯定找不到的任何词xyz")
        _events(140)
        search_empty = empty.search_view.empty_label
        self.assertEqual(search_empty.objectName(), "searchEmptyState")
        self.assertIn("没有找到匹配的内容", search_empty.text())
        self.assertIn("更短的关键词", search_empty.text())
        self.assertIn("不搜索提示词正文", search_empty.text())
        empty.search_edit.clear()
        _events(80)
        empty.close()


if __name__ == "__main__":
    unittest.main()
