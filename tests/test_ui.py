from __future__ import annotations

import os
import sqlite3
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton

from database import Database
from tests.support import make_scratch_dir, remove_scratch_dir
from ui.detail_view import DetailView
from ui.dialogs import (
    DeleteCategoryDecision,
    DeleteCategoryDialog,
    NameDialog,
    PromptEditResult,
    build_empty_category_delete_box,
    build_prompt_delete_box,
    build_unsaved_box,
)
from ui.home_view import HomeView
from ui.main_window import MainWindow
from ui.search_view import SearchView
from ui.sub_view import SubView


APP = QApplication.instance() or QApplication([])
APP.setQuitOnLastWindowClosed(False)


def _process_events() -> None:
    APP.processEvents()


def _breadcrumb_widgets(window: MainWindow) -> list:
    layout = window.breadcrumb_layout
    widgets = [layout.itemAt(index).widget() for index in range(layout.count())]
    return [widget for widget in widgets if widget is not None]


def _breadcrumb_texts(window: MainWindow) -> list[str]:
    return [widget.text() for widget in _breadcrumb_widgets(window)]


class MainWindowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_scratch_dir()
        self.addCleanup(remove_scratch_dir, self.root)
        self.db = Database(self.root / "data" / "prompts.db")
        self.addCleanup(self.db.close)
        self.previews_dir = self.root / "previews"
        self.win = MainWindow(self.db, previews_dir=self.previews_dir)
        self.addCleanup(self._dispose_window)

    def _dispose_window(self) -> None:
        # 测试清理只隐藏并销毁窗口，不触发真实的“是否保存”模态框。
        self.win.hide()
        self.win.deleteLater()
        _process_events()

    def test_initial_window_geometry_title_and_page_stack(self) -> None:
        self.assertEqual(self.win.windowTitle(), "喵鲸魔导书")
        self.assertEqual((self.win.width(), self.win.height()), (1180, 760))
        self.assertEqual((self.win.minimumWidth(), self.win.minimumHeight()), (900, 600))
        self.assertEqual(self.win.current_page, "home")
        self.assertEqual(self.win.stack.count(), 4)
        self.assertIsInstance(self.win.stack.widget(0), HomeView)
        self.assertIsInstance(self.win.stack.widget(1), SubView)
        self.assertIsInstance(self.win.stack.widget(2), DetailView)
        self.assertIsInstance(self.win.stack.widget(3), SearchView)
        self.assertEqual(self.win.home_view.new_button.text(), "+ 新建主目录")
        self.assertEqual(self.win.sub_view.new_button.text(), "+ 新建次目录")
        self.assertEqual(self.win.detail_view.save_button.text(), "保存")
        self.assertEqual(self.win.detail_view.placeholder_title.text(), "暂未设置例图")
        self.assertFalse(self.win.detail_view.editor.acceptRichText())
        self.assertTrue(self.win.search_edit.isClearButtonEnabled())
        self.assertIn("原文件名", self.win.search_edit.placeholderText())
        self.assertFalse(self.win.back_button.isEnabled())
        self.assertEqual(_breadcrumb_texts(self.win), ["主目录"])
        self.assertEqual(self.win.home_view.rows, [])

    def test_category_create_rename_and_confirmed_cascade_delete(self) -> None:
        with patch("ui.main_window.ask_for_name", return_value="连衣裙") as ask:
            self.win.home_view.new_button.click()
            _process_events()
        ask.assert_called_once()
        self.assertEqual([row["name"] for row in self.db.list_categories()], ["连衣裙"])
        first = self.db.list_categories()[0]
        self.assertEqual((first["is_pinned"], first["sort_order"]), (0, 0))
        self.assertEqual(len(self.win.home_view.rows), 1)
        self.assertEqual(self.win.home_view.rows[0].count_label.text(), "0 个次目录")

        with patch("ui.main_window.ask_for_name", return_value="上衣"):
            self.win.home_view.new_button.click()
            _process_events()
        self.assertEqual([row["name"] for row in self.db.list_categories()], ["连衣裙", "上衣"])
        self.assertEqual([row["sort_order"] for row in self.db.list_categories()], [0, 1])

        dress_id = self.db.list_categories()[0]["id"]
        self.db.create_prompt(dress_id, "法式碎花")
        self.db.create_prompt(dress_id, "白色蕾丝")
        self.win.home_view.refresh(self.db.list_categories())
        self.assertEqual(self.win.home_view.rows[0].count_label.text(), "2 个次目录")

        with patch("ui.main_window.ask_for_name", return_value="改良连衣裙") as ask:
            self.win.home_view.rows[0].edit_button.click()
            _process_events()
        ask.assert_called_once()
        self.assertEqual(self.db.get_category(dress_id)["name"], "改良连衣裙")
        self.assertEqual(self.db.get_category(dress_id)["sort_order"], 0)
        self.assertEqual(self.win.home_view.rows[0].name_label.text(), "改良连衣裙")

        with patch(
            "ui.main_window.ask_delete_category",
            return_value=DeleteCategoryDecision(action="cancel"),
        ) as ask_delete:
            self.win.home_view.rows[0].delete_button.click()
            _process_events()
        self.assertEqual(ask_delete.call_args.args[:3], (self.win, "改良连衣裙", 2))
        self.assertEqual(
            [row["name"] for row in ask_delete.call_args.args[3]], ["上衣"]
        )
        self.assertIsNotNone(self.db.get_category(dress_id))
        self.assertEqual(self.db.count_prompts(dress_id), 2)
        self.assertEqual(self.win.current_page, "home")

        with patch(
            "ui.main_window.ask_delete_category",
            return_value=DeleteCategoryDecision(action="delete"),
        ) as ask_delete:
            self.win.home_view.rows[0].delete_button.click()
            _process_events()
        self.assertEqual(ask_delete.call_args.args[:3], (self.win, "改良连衣裙", 2))
        self.assertIsNone(self.db.get_category(dress_id))
        self.assertEqual(self.db.list_prompts(dress_id), [])
        self.assertEqual([row["name"] for row in self.db.list_categories()], ["上衣"])
        self.assertEqual(
            [row.name_label.text() for row in self.win.home_view.rows], ["上衣"]
        )
        self.assertEqual(self.win.home_view.rows[0].count_label.text(), "0 个次目录")

    def test_subdirectory_create_rename_open_and_manual_save(self) -> None:
        category_id = self.db.create_category("连衣裙")
        self.win.home_view.refresh(self.db.list_categories())
        self.win.home_view.rows[0].open_button.click()
        _process_events()
        self.assertEqual(self.win.current_page, "sub")
        self.assertTrue(self.win.back_button.isEnabled())
        self.assertEqual(_breadcrumb_texts(self.win), ["主目录", "/", "连衣裙"])
        self.assertEqual(self.win.sub_view.heading.text(), "连衣裙")

        with patch(
            "ui.main_window.ask_for_prompt",
            return_value=PromptEditResult(title="场景一"),
        ) as ask:
            self.win.sub_view.new_button.click()
            _process_events()
        ask.assert_called_once()
        prompts = self.db.list_prompts(category_id)
        self.assertEqual([row["title"] for row in prompts], ["场景一"])
        self.assertEqual((prompts[0]["is_pinned"], prompts[0]["sort_order"]), (0, 0))
        self.assertEqual(prompts[0]["prompt_text"], "")
        self.assertEqual([row.title_label.text() for row in self.win.sub_view.rows], ["场景一"])

        with patch(
            "ui.main_window.ask_for_prompt",
            return_value=PromptEditResult(title="场景二"),
        ):
            self.win.sub_view.new_button.click()
            _process_events()
        prompts = self.db.list_prompts(category_id)
        self.assertEqual([row["title"] for row in prompts], ["场景一", "场景二"])
        self.assertEqual([row["sort_order"] for row in prompts], [0, 1])
        self.assertEqual(
            self.win.sub_view.subtitle.text(),
            "次目录 · 共 2 个",
        )

        prompt_id = prompts[0]["id"]
        with patch(
            "ui.main_window.ask_for_prompt",
            return_value=PromptEditResult(title="场景一·改"),
        ) as ask:
            self.win.sub_view.rows[0].edit_button.click()
            _process_events()
        ask.assert_called_once()
        self.assertEqual(self.db.get_prompt(prompt_id)["title"], "场景一·改")
        self.assertEqual(self.db.get_prompt(prompt_id)["prompt_text"], "")
        self.assertEqual(self.db.get_prompt(prompt_id)["sort_order"], 0)
        self.assertEqual(
            [row.title_label.text() for row in self.win.sub_view.rows],
            ["场景一·改", "场景二"],
        )

        self.win.sub_view.rows[0].open_button.click()
        _process_events()
        detail = self.win.detail_view
        self.assertEqual(self.win.current_page, "detail")
        self.assertEqual(
            _breadcrumb_texts(self.win), ["主目录", "/", "连衣裙", "/", "场景一·改"]
        )
        self.assertEqual(detail.prompt_id, prompt_id)
        self.assertEqual(detail.title_label.text(), "场景一·改")
        self.assertEqual(detail.editor.toPlainText(), "")
        self.assertFalse(detail.has_unsaved_changes())
        self.assertEqual(detail.status_label.text(), "已保存")
        self.assertEqual(self.db.count_prompts(category_id), 2)

        detail.editor.setPlainText("第一版提示词")
        _process_events()
        self.assertTrue(detail.has_unsaved_changes())
        self.assertEqual(detail.status_label.text(), "● 未保存")
        self.assertEqual(self.db.get_prompt(prompt_id)["prompt_text"], "")
        detail.save_button.click()
        _process_events()
        self.assertEqual(self.db.get_prompt(prompt_id)["prompt_text"], "第一版提示词")
        self.assertFalse(detail.has_unsaved_changes())
        self.assertEqual(detail.status_label.text(), "已保存")

        saved_text = "第一行，保留空格  \n  第二行缩进\n\n最后一行"
        detail.editor.setPlainText(saved_text)
        _process_events()
        self.assertTrue(detail.has_unsaved_changes())
        self.assertEqual(self.db.get_prompt(prompt_id)["prompt_text"], "第一版提示词")
        detail.save_button.click()
        _process_events()
        stored = self.db.get_prompt(prompt_id)
        self.assertEqual(stored["prompt_text"], saved_text)
        self.assertEqual(stored["title"], "场景一·改")
        self.assertEqual(stored["category_id"], category_id)
        self.assertEqual(detail.status_label.text(), "已保存")
        self.assertFalse(detail.has_unsaved_changes())

        # 改回“上次保存的内容”就不算脏；改回更早的版本仍应算未保存。
        detail.editor.setPlainText("第一版提示词")
        _process_events()
        self.assertTrue(detail.has_unsaved_changes())
        detail.editor.setPlainText(saved_text)
        _process_events()
        self.assertFalse(detail.has_unsaved_changes())
        self.assertEqual(detail.status_label.text(), "已保存")

    def test_unsaved_guard_blocks_back_and_breadcrumb_until_decision(self) -> None:
        category_id = self.db.create_category("连衣裙")
        prompt_id = self.db.create_prompt(category_id, "法式碎花")
        self.db.update_prompt_text(prompt_id, "原始正文")
        self.assertTrue(self.win.open_prompt(prompt_id))
        detail = self.win.detail_view
        detail.editor.setPlainText("修改后正文")
        _process_events()
        self.assertTrue(detail.has_unsaved_changes())

        with patch("ui.main_window.ask_unsaved_action", return_value="cancel") as ask:
            self.win.back_button.click()
            _process_events()
        ask.assert_called_once_with(self.win, "法式碎花")
        self.assertEqual(self.win.current_page, "detail")
        self.assertTrue(detail.has_unsaved_changes())
        self.assertEqual(self.db.get_prompt(prompt_id)["prompt_text"], "原始正文")

        # 面包屑的“主目录”同样先拦下来；选“不保存直接离开”才丢弃改动。
        home_crumb = _breadcrumb_widgets(self.win)[0]
        self.assertIsInstance(home_crumb, QPushButton)
        with patch("ui.main_window.ask_unsaved_action", return_value="cancel") as ask:
            home_crumb.click()
            _process_events()
        ask.assert_called_once_with(self.win, "法式碎花")
        self.assertEqual(self.win.current_page, "detail")
        self.assertTrue(detail.has_unsaved_changes())

        # 点面包屑里的当前主目录，也是切走，必须走同一个拦截接口。
        category_crumb = _breadcrumb_widgets(self.win)[2]
        self.assertIsInstance(category_crumb, QPushButton)
        with patch("ui.main_window.ask_unsaved_action", return_value="discard") as ask:
            category_crumb.click()
            _process_events()
        ask.assert_called_once_with(self.win, "法式碎花")
        self.assertEqual(self.win.current_page, "sub")
        self.assertEqual(self.db.get_prompt(prompt_id)["prompt_text"], "原始正文")
        self.assertFalse(detail.has_unsaved_changes())
        self.assertEqual(detail.editor.toPlainText(), "原始正文")

        self.win.open_prompt(prompt_id)
        detail.editor.setPlainText("这次保存再离开")
        _process_events()
        with patch("ui.main_window.ask_unsaved_action", return_value="save") as ask:
            self.win.back_button.click()
            _process_events()
        ask.assert_called_once_with(self.win, "法式碎花")
        self.assertEqual(self.win.current_page, "sub")
        self.assertEqual(self.db.get_prompt(prompt_id)["prompt_text"], "这次保存再离开")
        self.assertFalse(detail.has_unsaved_changes())

    def test_unsaved_guard_on_window_close_cancel_save_and_discard(self) -> None:
        category_id = self.db.create_category("连衣裙")
        prompt_id = self.db.create_prompt(category_id, "法式碎花")
        self.db.update_prompt_text(prompt_id, "已保存正文")
        self.win.show()
        _process_events()
        self.assertTrue(self.win.isVisible())
        self.assertTrue(self.win.open_prompt(prompt_id))
        detail = self.win.detail_view
        detail.editor.setPlainText("关闭前未保存")
        _process_events()

        with patch("ui.main_window.ask_unsaved_action", return_value="cancel") as ask:
            self.win.close()
            _process_events()
        ask.assert_called_once_with(self.win, "法式碎花")
        self.assertTrue(self.win.isVisible())
        self.assertEqual(self.win.current_page, "detail")
        self.assertTrue(detail.has_unsaved_changes())
        self.assertEqual(self.db.get_prompt(prompt_id)["prompt_text"], "已保存正文")

        detail.editor.setPlainText("关闭时要保存")
        _process_events()
        with patch("ui.main_window.ask_unsaved_action", return_value="save") as ask:
            self.win.close()
            _process_events()
        ask.assert_called_once_with(self.win, "法式碎花")
        self.assertFalse(self.win.isVisible())
        self.assertEqual(self.db.get_prompt(prompt_id)["prompt_text"], "关闭时要保存")
        self.assertFalse(detail.has_unsaved_changes())

        self.win.show()
        _process_events()
        self.win.open_prompt(prompt_id)
        detail.editor.setPlainText("关闭时丢弃")
        _process_events()
        with patch("ui.main_window.ask_unsaved_action", return_value="discard") as ask:
            self.win.close()
            _process_events()
        ask.assert_called_once_with(self.win, "法式碎花")
        self.assertFalse(self.win.isVisible())
        self.assertEqual(self.db.get_prompt(prompt_id)["prompt_text"], "关闭时要保存")
        self.assertFalse(detail.has_unsaved_changes())

    def test_save_failure_keeps_edit_dirty_and_warns(self) -> None:
        category_id = self.db.create_category("连衣裙")
        prompt_id = self.db.create_prompt(category_id, "法式碎花")
        self.win.open_prompt(prompt_id)
        detail = self.win.detail_view
        detail.editor.setPlainText("这段不能丢")
        _process_events()
        with patch.object(
            self.db,
            "update_prompt_text",
            side_effect=sqlite3.OperationalError("磁盘只读"),
        ), patch("ui.main_window.show_warning") as warning:
            detail.save_button.click()
            _process_events()
        warning.assert_called_once()
        self.assertEqual(warning.call_args.args[1], "保存失败")
        self.assertTrue(detail.has_unsaved_changes())
        self.assertEqual(detail.status_label.text(), "● 未保存")
        self.assertEqual(detail.editor.toPlainText(), "这段不能丢")
        self.assertEqual(self.db.get_prompt(prompt_id)["prompt_text"], "")
        with patch("ui.main_window.ask_unsaved_action", return_value="cancel"):
            self.assertFalse(self.win.go_back())
        self.assertEqual(self.win.current_page, "detail")

    def test_prompt_delete_requires_confirmation_then_removes_row(self) -> None:
        category_id = self.db.create_category("连衣裙")
        first_id = self.db.create_prompt(category_id, "要删的")
        second_id = self.db.create_prompt(category_id, "保留的")
        self.win.open_category(category_id)
        self.assertEqual(len(self.win.sub_view.rows), 2)

        with patch("ui.main_window.confirm_delete_prompt", return_value=False) as confirm:
            self.win.sub_view.rows[0].delete_button.click()
            _process_events()
        confirm.assert_called_once_with(self.win, "要删的")
        self.assertIsNotNone(self.db.get_prompt(first_id))
        self.assertEqual(self.win.current_page, "sub")

        with patch("ui.main_window.confirm_delete_prompt", return_value=True) as confirm:
            self.win.sub_view.rows[0].delete_button.click()
            _process_events()
        confirm.assert_called_once_with(self.win, "要删的")
        self.assertIsNone(self.db.get_prompt(first_id))
        self.assertIsNotNone(self.db.get_prompt(second_id))
        self.assertEqual(
            [row.title_label.text() for row in self.win.sub_view.rows], ["保留的"]
        )
        self.assertEqual(self.win.sub_view.subtitle.text(), "次目录 · 共 1 个")
        self.assertEqual(self.db.get_category(category_id)["subdirectory_count"], 1)

    def test_back_moves_detail_to_sub_then_home(self) -> None:
        category_id = self.db.create_category("连衣裙")
        prompt_id = self.db.create_prompt(category_id, "法式碎花")
        self.win.open_prompt(prompt_id)
        self.assertEqual(self.win.current_page, "detail")
        self.assertTrue(self.win.go_back())
        _process_events()
        self.assertEqual(self.win.current_page, "sub")
        self.assertEqual(_breadcrumb_texts(self.win), ["主目录", "/", "连衣裙"])
        self.assertTrue(self.win.go_back())
        _process_events()
        self.assertEqual(self.win.current_page, "home")
        self.assertEqual(_breadcrumb_texts(self.win), ["主目录"])
        self.assertFalse(self.win.back_button.isEnabled())

    def test_breadcrumb_items_stay_compact_on_the_left(self) -> None:
        category_id = self.db.create_category("连衣裙")
        prompt_id = self.db.create_prompt(category_id, "法式碎花")
        self.win.show()
        self.win.open_prompt(prompt_id)
        _process_events()
        widgets = _breadcrumb_widgets(self.win)
        texts = [widget.text() for widget in widgets]
        self.assertEqual(texts, ["主目录", "/", "连衣裙", "/", "法式碎花"])
        self.assertLessEqual(widgets[0].x(), 8)
        for previous, following in zip(widgets, widgets[1:]):
            gap = following.x() - (previous.x() + previous.width())
            self.assertGreaterEqual(gap, 0)
            self.assertLessEqual(gap, 14)
        self.assertLess(
            widgets[-1].x() + widgets[-1].width(),
            self.win.breadcrumb_host.width() // 2,
        )


class DialogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_scratch_dir()
        self.addCleanup(remove_scratch_dir, self.root)
        self.db = Database(self.root / "prompts.db")
        self.addCleanup(self.db.close)
        self.previews_dir = self.root / "previews"
        self.win = MainWindow(self.db, previews_dir=self.previews_dir)
        self.addCleanup(self._dispose)

    def _dispose(self) -> None:
        self.win.hide()
        self.win.deleteLater()
        _process_events()

    def test_name_dialog_rejects_blank_and_trims_value(self) -> None:
        dialog = NameDialog(self.win, "新建主目录", "主目录名称：")
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.ok_button.text(), "确定")
        self.assertEqual(dialog.cancel_button.text(), "取消")
        dialog.show()
        _process_events()
        dialog.name_edit.setText("   \t ")
        dialog.accept()
        _process_events()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
        self.assertEqual(dialog.value(), "")
        self.assertFalse(dialog.error_label.isHidden())
        self.assertIn("不能为空", dialog.error_label.text())
        self.assertTrue(dialog.isVisible())

        dialog.name_edit.setText("  连衣裙  ")
        _process_events()
        self.assertTrue(dialog.error_label.isHidden())
        dialog.accept()
        _process_events()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(dialog.value(), "连衣裙")

    def test_category_delete_dialog_shows_count_and_explicit_choices(self) -> None:
        dialog = DeleteCategoryDialog(
            self.win,
            "连衣裙",
            3,
            [
                {"id": 2, "name": "上衣"},
                {"id": 3, "name": "汉服"},
            ],
        )
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.windowTitle(), "删除主目录")
        self.assertEqual(dialog.banner_label.text(), "当前包含 3 条次目录")
        self.assertIn("连衣裙", dialog.intro_label.text())
        self.assertIn("提示词", dialog.delete_info_label.text())
        self.assertIn("预览图", dialog.delete_info_label.text())
        self.assertEqual(
            dialog.direct_delete_button.text(),
            "连同次目录一起彻底删除（同步清理预览图）",
        )
        self.assertEqual(dialog.migrate_button.text(), "迁移至其他主目录后删除")
        self.assertEqual(dialog.cancel_button.text(), "取消")
        self.assertFalse(dialog.migrate_button.isEnabled())
        self.assertEqual(dialog.target_combo.count(), 3)
        self.assertEqual(
            [dialog.target_combo.itemText(i) for i in range(1, 3)],
            ["上衣", "汉服"],
        )
        dialog.target_combo.setCurrentIndex(1)
        self.assertTrue(dialog.migrate_button.isEnabled())
        dialog.cancel_button.click()
        self.assertEqual(dialog.decision.action, "cancel")

        no_target = DeleteCategoryDialog(self.win, "连衣裙", 3, [])
        self.addCleanup(no_target.deleteLater)
        self.assertFalse(no_target.migrate_button.isEnabled())
        self.assertFalse(no_target.target_combo.isEnabled())
        self.assertIn("没有其他主目录", no_target.migrate_button.toolTip())

        empty_box, empty_delete, _empty_cancel = build_empty_category_delete_box(
            self.win, "空目录"
        )
        self.addCleanup(empty_box.deleteLater)
        self.assertIn("空目录", empty_box.text())
        self.assertEqual(empty_delete.text(), "彻底删除")
        self.assertIn("没有次目录", empty_box.informativeText())

    def test_prompt_delete_dialog_is_explicit(self) -> None:
        box, delete_button, cancel_button = build_prompt_delete_box(
            self.win, "法式碎花"
        )
        self.addCleanup(box.deleteLater)
        self.assertEqual(box.windowTitle(), "删除次目录")
        self.assertIn("法式碎花", box.text())
        self.assertIn("彻底删除", box.text())
        self.assertIn("提示词", box.informativeText())
        self.assertIn("预览图", box.informativeText())
        self.assertEqual(delete_button.text(), "彻底删除")
        self.assertEqual(cancel_button.text(), "取消")
        self.assertIs(box.defaultButton(), cancel_button)
        self.assertIs(box.escapeButton(), cancel_button)

    def test_unsaved_dialog_offers_three_named_actions(self) -> None:
        box, save_button, discard_button, cancel_button = build_unsaved_box(
            self.win, "法式碎花"
        )
        self.addCleanup(box.deleteLater)
        self.assertEqual(box.windowTitle(), "未保存的修改")
        self.assertEqual(box.text(), "当前提示词有未保存的修改")
        self.assertIn("法式碎花", box.informativeText())
        self.assertEqual(save_button.text(), "保存并离开")
        self.assertEqual(discard_button.text(), "不保存直接离开")
        self.assertEqual(cancel_button.text(), "取消")
        self.assertIs(box.defaultButton(), save_button)
        self.assertIs(box.escapeButton(), cancel_button)
        self.assertEqual(
            {button.text() for button in box.buttons()},
            {"保存并离开", "不保存直接离开", "取消"},
        )


if __name__ == "__main__":
    unittest.main()
