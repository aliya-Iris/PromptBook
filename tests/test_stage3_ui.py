from __future__ import annotations

import os
import sqlite3
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLabel

from database import Database
from image_utils import import_image
from tests.support import make_scratch_dir, remove_scratch_dir
from ui.detail_view import DetailView
from ui.dialogs import (
    DeleteCategoryDecision,
    DeleteCategoryDialog,
    MovePromptDialog,
)
from ui.home_view import HomeView
from ui.main_window import MainWindow
from ui.reorder import DragHandle
from ui.search_view import SearchView
from ui.sub_view import PromptCard, PromptRow, SubView


APP = QApplication.instance() or QApplication([])
APP.setQuitOnLastWindowClosed(False)


def _events(delay_ms: int = 25) -> None:
    QTest.qWait(delay_ms)
    APP.processEvents()


def _breadcrumb_texts(window: MainWindow) -> list[str]:
    layout = window.breadcrumb_layout
    widgets = [layout.itemAt(i).widget() for i in range(layout.count())]
    return [widget.text() for widget in widgets if widget is not None]


class Stage3UITests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_scratch_dir()
        self.addCleanup(remove_scratch_dir, self.root)
        self.sources = self.root / "sources"
        self.sources.mkdir()
        self.previews = self.root / "data" / "previews"
        self.db = Database(self.root / "data" / "prompts.db")
        self.addCleanup(self.db.close)
        self.win = MainWindow(self.db, previews_dir=self.previews)
        self.addCleanup(self._dispose_window)
        self.win.show()
        _events()

    def _dispose_window(self) -> None:
        viewer = getattr(self.win, "_image_viewer", None)
        if viewer is not None:
            viewer.close()
            viewer.deleteLater()
        self.win.hide()
        self.win.deleteLater()
        _events()

    def _restart_window(self) -> None:
        self.win.hide()
        self.win.deleteLater()
        _events()
        self.win = MainWindow(self.db, previews_dir=self.previews)
        self.win.show()
        _events()

    def _source(self, filename: str, color=(190, 110, 80)):
        path = self.sources / filename
        Image.new("RGB", (320, 200), color).save(path, format="PNG")
        return path

    def _add_prompt(
        self,
        category_id: int,
        title: str,
        source=None,
        prompt_text: str = "",
    ) -> int:
        if source is not None:
            info = import_image(source, self.previews)
            prompt_id = self.db.create_prompt(category_id, title, *info)
        else:
            prompt_id = self.db.create_prompt(category_id, title)
        if prompt_text:
            self.db.update_prompt_text(prompt_id, prompt_text)
        return prompt_id

    def _titles(self, category_id: int) -> list[str]:
        return [row["title"] for row in self.db.list_prompts(category_id)]

    def _row_by_prompt(self, prompt_id: int):
        return next(row for row in self.win.sub_view.rows if row.prompt_id == prompt_id)

    def _home_row(self, category_id: int):
        return next(row for row in self.win.home_view.rows if row.category_id == category_id)

    def _drag_handle_to(self, handle: DragHandle, global_target: QPoint) -> None:
        center = handle.rect().center()
        start_global = handle.mapToGlobal(center)
        QTest.mousePress(
            handle,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            center,
        )
        mid = handle.mapFromGlobal(start_global + QPoint(0, -22))
        QTest.mouseMove(handle, mid, 20)
        # 悬浮卡片会在第一次 move 后移动，把手也随之移动；
        # 因此第二次的本地坐标必须在当前位置重新按“目标全局点”换算。
        QTest.mouseMove(handle, handle.mapFromGlobal(global_target), 30)
        end = handle.mapFromGlobal(global_target)
        QTest.mouseRelease(
            handle,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            end,
        )
        _events()

    def _drag_widget_center_to(
        self, handle: DragHandle, widget: QWidget, center_global: QPoint
    ) -> None:
        """按“被拖卡片中心”定位：把指针目标换算成保持抓取偏移的位置。"""
        press_center = handle.rect().center()
        press_global = handle.mapToGlobal(press_center)
        widget_origin = widget.mapToGlobal(QPoint(0, 0))
        grab_offset = press_global - widget_origin
        pointer_target = (
            center_global
            - QPoint(widget.width() // 2, widget.height() // 2)
            + grab_offset
        )
        self._drag_handle_to(handle, pointer_target)

    # ---------- 视图切换与持久化 ----------

    def test_sub_view_mode_switch_persists_and_both_views_show_required_content(self) -> None:
        category_id = self.db.create_category("连衣裙")
        source = self._source("原图.png")
        with_image = self._add_prompt(category_id, "带图条目", source)
        pinned = self._add_prompt(category_id, "置顶条目")
        self.db.set_prompt_pinned(pinned, True)
        self.win.open_category(category_id)
        _events()
        view = self.win.sub_view

        # 默认横向列表，保持第 2 阶段的样子。
        self.assertEqual(view.view_mode, "list")
        self.assertFalse(view.grid_button.isChecked())
        self.assertTrue(view.list_button.isChecked())
        self.assertTrue(all(isinstance(row, PromptRow) for row in view.rows))
        self.assertEqual([row.prompt_id for row in view.rows], [pinned, with_image])
        pinned_row = self._row_by_prompt(pinned)
        image_row = self._row_by_prompt(with_image)
        self.assertFalse(pinned_row.pin_badge.isHidden())
        self.assertEqual(pinned_row.pin_button.text(), "取消置顶")
        self.assertTrue(image_row.pin_badge.isHidden())
        self.assertEqual(image_row.pin_button.text(), "置顶")
        self.assertEqual(image_row.filename_label.text(), "原图.png")
        self.assertEqual(image_row.handle.text(), "⋮⋮")
        self.assertEqual(
            [
                image_row.open_button.text(),
                image_row.pin_button.text(),
                image_row.move_button.text(),
                image_row.edit_button.text(),
                image_row.delete_button.text(),
            ],
            ["进入", "置顶", "搬家", "编辑", "删除"],
        )
        self.assertFalse(image_row.thumbnail_label.pixmap().isNull())
        self.assertEqual(image_row.filename_label.font().pointSizeF(), 9.5)

        view.grid_button.click()
        _events()
        self.assertEqual(self.db.get_setting("sub_view_mode"), "grid")
        self.assertEqual(view.view_mode, "grid")
        self.assertTrue(view.grid_button.isChecked())
        self.assertFalse(view.list_button.isChecked())
        self.assertTrue(all(isinstance(card, PromptCard) for card in view.rows))
        self.assertTrue(all(layout is not None for layout in view._grid_layouts.values()))
        self.assertEqual([row.prompt_id for row in view.rows], [pinned, with_image])
        pinned_card = self._row_by_prompt(pinned)
        image_card = self._row_by_prompt(with_image)
        self.assertFalse(pinned_card.pin_badge.isHidden())
        self.assertEqual(pinned_card.pin_action.text(), "取消置顶")
        self.assertTrue(image_card.pin_badge.isHidden())
        self.assertTrue(image_card.thumbnail_label.has_pixmap)
        self.assertTrue(image_card.thumbnail_label.isVisible())
        self.assertIs(image_card.handle.parentWidget(), image_card.thumbnail_label)
        self.assertEqual(image_card.handle.text(), "⋮⋮")
        self.assertEqual(image_card.more_button.text(), "操作")
        self.assertEqual(
            [
                action.text()
                for action in image_card.menu.actions()
                if not action.isSeparator()
            ],
            ["进入详情", "编辑信息", "置顶", "搬家", "删除"],
        )
        self.assertEqual(
            pinned_card.pin_action.text(),
            "取消置顶",
        )

        # 卡片操作菜单进入详情；返回后仍保持网格模式。
        image_card.open_action.trigger()
        _events()
        self.assertEqual(self.win.current_page, "detail")
        self.assertEqual(self.win.detail_view.prompt_id, with_image)
        self.assertTrue(self.win.go_back())
        _events()
        self.assertEqual(self.win.current_page, "sub")
        self.assertEqual(view.view_mode, "grid")
        self.assertTrue(all(isinstance(card, PromptCard) for card in view.rows))

        # 重启后直接从 settings 记住 grid。
        self._restart_window()
        self.assertEqual(self.win.sub_view.view_mode, "grid")
        self.assertTrue(self.win.sub_view.grid_button.isChecked())
        self.win.open_category(category_id)
        _events()
        self.assertTrue(all(isinstance(card, PromptCard) for card in self.win.sub_view.rows))

        self.win.sub_view.list_button.click()
        _events()
        self.assertEqual(self.db.get_setting("sub_view_mode"), "list")
        self._restart_window()
        self.assertEqual(self.win.sub_view.view_mode, "list")
        self.assertTrue(self.win.sub_view.list_button.isChecked())
        self.win.open_category(category_id)
        _events()
        self.assertTrue(all(isinstance(row, PromptRow) for row in self.win.sub_view.rows))
        no_image_row = next(row for row in self.win.sub_view.rows if row.prompt_id == pinned)
        self.assertEqual(no_image_row.filename_label.text(), "未设置原图")

    # ---------- 置顶操作 ----------

    def test_home_pin_unpin_moves_between_sections_and_new_category_stays_last_normal(self) -> None:
        a = self.db.create_category("甲")
        b = self.db.create_category("乙")
        c = self.db.create_category("丙")
        self.win._show_home()
        _events()

        self._home_row(b).pin_button.click()
        _events()
        self.assertEqual([row["id"] for row in self.db.list_categories()], [b, a, c])
        self.assertEqual(
            [row.category_id for row in self.win.home_view.rows], [b, a, c]
        )
        pinned_row = self._home_row(b)
        self.assertTrue(pinned_row.is_pinned)
        self.assertFalse(pinned_row.pin_badge.isHidden())
        self.assertEqual(pinned_row.pin_button.text(), "取消置顶")
        self.assertIsNotNone(self.win.home_view._groups[True])
        self.assertEqual(
            [row["sort_order"] for row in self.db.list_categories()], [0, 1, 2]
        )

        pinned_row.pin_button.click()
        _events()
        self.assertEqual([row["id"] for row in self.db.list_categories()], [a, c, b])
        self.assertEqual(
            [row.category_id for row in self.win.home_view.rows], [a, c, b]
        )
        unpinned_row = self._home_row(b)
        self.assertFalse(unpinned_row.is_pinned)
        self.assertTrue(unpinned_row.pin_badge.isHidden())
        self.assertEqual(unpinned_row.pin_button.text(), "置顶")
        self.assertIsNone(self.win.home_view._groups[True])

        with patch("ui.main_window.ask_for_name", return_value="丁"):
            self.win.home_view.new_button.click()
            _events()
        ordered = self.db.list_categories()
        self.assertEqual([row["name"] for row in ordered], ["甲", "丙", "乙", "丁"])
        self.assertEqual(ordered[-1]["is_pinned"], 0)
        self.assertEqual(ordered[-1]["sort_order"], 3)
        self.assertEqual(self.win.home_view.rows[-1].name_label.text(), "丁")

    def test_prompt_pin_and_unpin_work_in_list_and_grid_and_respect_target_end(self) -> None:
        category_id = self.db.create_category("连衣裙")
        p1 = self._add_prompt(category_id, "一")
        p2 = self._add_prompt(category_id, "二")
        p3 = self._add_prompt(category_id, "三")
        self.win.open_category(category_id)
        _events()
        self._row_by_prompt(p2).pin_button.click()
        _events()
        self.assertEqual([row["id"] for row in self.db.list_prompts(category_id)], [p2, p1, p3])
        self.assertEqual([row.prompt_id for row in self.win.sub_view.rows], [p2, p1, p3])
        pinned = self._row_by_prompt(p2)
        self.assertTrue(pinned.is_pinned)
        self.assertFalse(pinned.pin_badge.isHidden())
        self.assertEqual(pinned.pin_button.text(), "取消置顶")
        self.assertIsNotNone(self.win.sub_view._groups[True])

        self.win.sub_view.grid_button.click()
        _events()
        card = self._row_by_prompt(p2)
        self.assertIsInstance(card, PromptCard)
        self.assertEqual(card.pin_action.text(), "取消置顶")
        card.pin_action.trigger()
        _events()
        self.assertEqual([row["id"] for row in self.db.list_prompts(category_id)], [p1, p3, p2])
        self.assertEqual([row.prompt_id for row in self.win.sub_view.rows], [p1, p3, p2])
        unpinned = self._row_by_prompt(p2)
        self.assertFalse(unpinned.is_pinned)
        self.assertTrue(unpinned.pin_badge.isHidden())
        self.assertEqual(unpinned.pin_action.text(), "置顶")
        self.assertIsNone(self.win.sub_view._groups[True])
        self.assertEqual(
            [row["sort_order"] for row in self.db.list_prompts(category_id)], [0, 1, 2]
        )

    # ---------- 手动拖动排序 ----------

    def test_category_handle_drag_reorders_only_same_partition_and_persists(self) -> None:
        a = self.db.create_category("甲")
        b = self.db.create_category("乙")
        c = self.db.create_category("丙")
        p1 = self.db.create_category("置顶一")
        p2 = self.db.create_category("置顶二")
        self.db.set_category_pinned(p1, True)
        self.db.set_category_pinned(p2, True)
        self.win._show_home()
        _events()
        self.assertEqual(
            [row["id"] for row in self.db.list_categories()], [p1, p2, a, b, c]
        )

        # 普通区：把丙拖到甲上半部 → 插入甲之前。
        row_c = self._home_row(c)
        row_a = self._home_row(a)
        target = row_a.mapToGlobal(QPoint(row_a.width() // 2, row_a.height() // 4))
        self._drag_handle_to(row_c.handle, target)
        self.assertEqual(
            [row["id"] for row in self.db.list_categories()], [p1, p2, c, a, b]
        )
        self.assertEqual(
            [row.category_id for row in self.win.home_view.rows], [p1, p2, c, a, b]
        )
        self.assertEqual(
            [(row["is_pinned"], row["sort_order"]) for row in self.db.list_categories()],
            [(1, 0), (1, 1), (0, 2), (0, 3), (0, 4)],
        )

        # 置顶区：把置顶二拖到置顶一之前。
        row_p2 = self._home_row(p2)
        row_p1 = self._home_row(p1)
        target = row_p1.mapToGlobal(QPoint(row_p1.width() // 2, row_p1.height() // 4))
        self._drag_handle_to(row_p2.handle, target)
        self.assertEqual(
            [row["id"] for row in self.db.list_categories()], [p2, p1, c, a, b]
        )
        self.assertEqual(
            [(row["is_pinned"], row["sort_order"]) for row in self.db.list_categories()],
            [(1, 0), (1, 1), (0, 2), (0, 3), (0, 4)],
        )

        # 普通区向上拖到置顶区：卡片被 clamp 在普通区顶部，只会在普通区内让位，
        # 置顶/普通标记与分区归属绝不改变。置顶区向下拖同理。
        row_a = self._home_row(a)
        row_p2 = self._home_row(p2)
        target_pinned = row_p2.mapToGlobal(QPoint(row_p2.width() // 2, row_p2.height() // 2))
        self._drag_handle_to(row_a.handle, target_pinned)
        self.assertEqual(
            [row["id"] for row in self.db.list_categories()], [p2, p1, a, c, b]
        )
        self.assertEqual(
            [row["is_pinned"] for row in self.db.list_categories()],
            [1, 1, 0, 0, 0],
        )
        row_p2 = self._home_row(p2)
        row_b = self._home_row(b)
        target_normal = row_b.mapToGlobal(QPoint(row_b.width() // 2, row_b.height() // 2))
        self._drag_handle_to(row_p2.handle, target_normal)
        self.assertEqual(
            [row["id"] for row in self.db.list_categories()], [p1, p2, a, c, b]
        )
        self.assertEqual(
            [row["is_pinned"] for row in self.db.list_categories()],
            [1, 1, 0, 0, 0],
        )
        self.assertEqual(
            [row.category_id for row in self.win.home_view.rows], [p1, p2, a, c, b]
        )
        self.assertEqual(
            [row.category_id for row in self.win.home_view._group_rows[True]],
            [p1, p2],
        )
        self.assertEqual(
            [row.category_id for row in self.win.home_view._group_rows[False]],
            [a, c, b],
        )

        # 重启窗口仍按数据库新顺序显示。
        self._restart_window()
        self.assertEqual(
            [row.category_id for row in self.win.home_view.rows], [p1, p2, a, c, b]
        )

    def test_prompt_handle_drag_reorders_list_and_grid_and_rejects_other_partition(self) -> None:
        category_id = self.db.create_category("连衣裙")
        pinned = self._add_prompt(category_id, "置顶")
        p1 = self._add_prompt(category_id, "一")
        p2 = self._add_prompt(category_id, "二")
        p3 = self._add_prompt(category_id, "三")
        p4 = self._add_prompt(category_id, "四")
        self.db.set_prompt_pinned(pinned, True)
        self.win.open_category(category_id)
        _events()
        self.assertEqual(
            [row["id"] for row in self.db.list_prompts(category_id)],
            [pinned, p1, p2, p3, p4],
        )

        row4 = self._row_by_prompt(p4)
        # 只点把手不拖动：不打开详情、不改顺序。
        QTest.mouseClick(
            row4.handle,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            row4.handle.rect().center(),
        )
        _events()
        self.assertEqual(self.win.current_page, "sub")
        self.assertEqual(
            [row["id"] for row in self.db.list_prompts(category_id)],
            [pinned, p1, p2, p3, p4],
        )

        # 横向列表：把“四”拖到“一”之前。
        row1 = self._row_by_prompt(p1)
        target = row1.mapToGlobal(QPoint(row1.width() // 2, row1.height() // 4))
        self._drag_handle_to(row4.handle, target)
        self.assertEqual(
            [row["id"] for row in self.db.list_prompts(category_id)],
            [pinned, p4, p1, p2, p3],
        )
        self.assertEqual(
            [row.prompt_id for row in self.win.sub_view.rows],
            [pinned, p4, p1, p2, p3],
        )
        self.assertEqual(
            [(row["is_pinned"], row["sort_order"]) for row in self.db.list_prompts(category_id)],
            [(1, 0), (0, 1), (0, 2), (0, 3), (0, 4)],
        )

        # 普通拖到置顶区上方：clamp 在普通区顶部，只重排普通区，绝不改 is_pinned。
        row1 = self._row_by_prompt(p1)
        row_pin = self._row_by_prompt(pinned)
        target_pin = row_pin.mapToGlobal(QPoint(row_pin.width() // 2, row_pin.height() // 2))
        self._drag_handle_to(row1.handle, target_pin)
        self.assertEqual(
            [row["id"] for row in self.db.list_prompts(category_id)],
            [pinned, p1, p4, p2, p3],
        )
        self.assertEqual(
            [row["is_pinned"] for row in self.db.list_prompts(category_id)],
            [1, 0, 0, 0, 0],
        )

        # 网格：把“三”拖到“四”左半边 → 插入“四”之前。
        self.win.sub_view.grid_button.click()
        _events()
        self.assertTrue(all(isinstance(row, PromptCard) for row in self.win.sub_view.rows))
        card3 = self._row_by_prompt(p3)
        card4 = self._row_by_prompt(p4)
        QTest.mouseClick(
            card4.handle,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            card4.handle.rect().center(),
        )
        _events()
        self.assertEqual(self.win.current_page, "sub")
        target4_center = card4.mapToGlobal(
            QPoint(card4.width() // 2 - 30, card4.height() // 2)
        )
        self._drag_widget_center_to(card3.handle, card3, target4_center)
        self.assertEqual(
            [row["id"] for row in self.db.list_prompts(category_id)],
            [pinned, p1, p3, p4, p2],
        )
        self.assertEqual(
            [row.prompt_id for row in self.win.sub_view.rows],
            [pinned, p1, p3, p4, p2],
        )

        # 重启窗口仍是网格模式，并保持新的分区顺序。
        self._restart_window()
        self.assertEqual(self.win.sub_view.view_mode, "grid")
        self.win.open_category(category_id)
        _events()
        self.assertEqual(
            [row.prompt_id for row in self.win.sub_view.rows],
            [pinned, p1, p3, p4, p2],
        )

    # ---------- 搬家：详情页与列表 ----------

    def _move_fixture(self):
        source = self.db.create_category("来源")
        target = self.db.create_category("目标")
        third = self.db.create_category("第三")
        image = self._source("来源图.png", color=(180, 120, 90))
        moving = self._add_prompt(source, "旅行裙", image, prompt_text="数据库已保存")
        keep = self._add_prompt(source, "留下")
        target_pin = self._add_prompt(target, "目标置顶")
        target_normal = self._add_prompt(target, "目标普通")
        self.db.set_prompt_pinned(moving, True)
        self.db.set_prompt_pinned(target_pin, True)
        self.win._show_home()
        _events()
        return dict(
            source=source, target=target, third=third, moving=moving,
            keep=keep, target_pin=target_pin, target_normal=target_normal,
            image=image,
        )

    def test_move_from_detail_stays_with_dirty_text_breadcrumb_status_and_new_targets(self) -> None:
        f = self._move_fixture()
        old = self.db.get_prompt(f["moving"])
        self.win.open_prompt(f["moving"])
        _events()
        detail = self.win.detail_view
        detail.editor.setPlainText("还没保存的正文")
        _events()
        self.assertTrue(detail.has_unsaved_changes())

        with patch("ui.main_window.ask_move_target", return_value=f["target"]) as ask:
            detail.move_button.click()
            _events()
        self.assertEqual(ask.call_args.args[0], self.win)
        self.assertEqual(ask.call_args.args[1], "旅行裙")
        self.assertEqual(
            [cat["name"] for cat in ask.call_args.args[2]], ["目标", "第三"]
        )
        moved = self.db.get_prompt(f["moving"])
        self.assertEqual(moved["category_id"], f["target"])
        self.assertEqual(moved["is_pinned"], 1)
        self.assertEqual(moved["sort_order"], 1)
        self.assertEqual(moved["prompt_text"], "数据库已保存")
        self.assertEqual(moved["preview_filename"], old["preview_filename"])
        self.assertEqual(moved["original_filename"], old["original_filename"])
        self.assertEqual(
            [row["id"] for row in self.db.list_prompts(f["target"])],
            [f["target_pin"], f["moving"], f["target_normal"]],
        )
        self.assertEqual([row["id"] for row in self.db.list_prompts(f["source"])], [f["keep"]])
        self.assertEqual(self.db.get_category(f["source"])["subdirectory_count"], 1)
        self.assertEqual(self.db.get_category(f["target"])["subdirectory_count"], 3)

        # 页面不跳转；标题、图片、正文、光标、脏状态全部保留。
        self.assertEqual(self.win.current_page, "detail")
        self.assertEqual(detail.prompt_id, f["moving"])
        self.assertEqual(detail.title_label.text(), "旅行裙")
        self.assertEqual(detail.editor.toPlainText(), "还没保存的正文")
        self.assertTrue(detail.has_unsaved_changes())
        self.assertEqual(detail.status_label.text(), "● 未保存")
        self.assertEqual(detail.filename_label.text(), "来源图.png")
        self.assertEqual(
            _breadcrumb_texts(self.win), ["主目录", "/", "目标", "/", "旅行裙"]
        )
        self.assertEqual(self.win._current_category_id, f["target"])
        self.assertEqual(self.win._current_category_name, "目标")
        self.assertEqual(self.win.statusBar().currentMessage(), "已搬移至「目标」")
        home_counts = {
            row.category_id: row.count_label.text() for row in self.win.home_view.rows
        }
        self.assertEqual(home_counts[f["source"]], "1 个次目录")
        self.assertEqual(home_counts[f["target"]], "3 个次目录")

        # 再次点搬家时，目标列表不能再出现刚搬入的“目标”。
        with patch("ui.main_window.ask_move_target", return_value=None) as second:
            detail.move_button.click()
            _events()
        self.assertEqual(
            [cat["name"] for cat in second.call_args.args[2]], ["来源", "第三"]
        )
        self.assertEqual(self.db.get_prompt(f["moving"])["category_id"], f["target"])

        # 返回时走未保存拦截；丢弃后回到新主目录的次目录页，顺序正确。
        with patch("ui.main_window.ask_unsaved_action", return_value="discard") as guard:
            self.win.back_button.click()
            _events()
        guard.assert_called_once_with(self.win, "旅行裙")
        self.assertEqual(self.win.current_page, "sub")
        self.assertEqual(self.win.sub_view.heading.text(), "目标")
        self.assertEqual(
            [row.prompt_id for row in self.win.sub_view.rows],
            [f["target_pin"], f["moving"], f["target_normal"]],
        )
        self.assertFalse(detail.has_unsaved_changes())
        self.assertEqual(detail.editor.toPlainText(), "数据库已保存")

        self.assertTrue(self.win.go_home())
        _events()
        final_counts = {
            row.category_id: row.count_label.text() for row in self.win.home_view.rows
        }
        self.assertEqual(final_counts[f["source"]], "1 个次目录")
        self.assertEqual(final_counts[f["target"]], "3 个次目录")

    def test_move_from_detail_no_targets_or_db_failure_changes_nothing(self) -> None:
        only = self.db.create_category("唯一主目录")
        prompt_id = self._add_prompt(only, "法式碎花", prompt_text="已保存正文")
        self.win.open_prompt(prompt_id)
        _events()
        detail = self.win.detail_view
        detail.editor.setPlainText("未保存内容")
        _events()
        before = self.db.get_prompt(prompt_id)

        with patch("ui.main_window.ask_move_target") as ask, patch(
            "ui.main_window.show_warning"
        ) as warning:
            detail.move_button.click()
            _events()
        ask.assert_not_called()
        warning.assert_called_once()
        self.assertEqual(warning.call_args.args[1], "无法搬家")
        self.assertIn("还没有其他主目录", warning.call_args.args[2])
        self.assertEqual(self.win.current_page, "detail")
        self.assertEqual(self.db.get_prompt(prompt_id), before)
        self.assertEqual(detail.editor.toPlainText(), "未保存内容")
        self.assertTrue(detail.has_unsaved_changes())

        target = self.db.create_category("目标")
        with patch("ui.main_window.ask_move_target", return_value=target), patch.object(
            self.db, "move_prompt", side_effect=sqlite3.OperationalError("写不进去")
        ), patch("ui.main_window.show_warning") as warning:
            detail.move_button.click()
            _events()
        warning.assert_called_once()
        self.assertEqual(warning.call_args.args[1], "搬家失败")
        self.assertEqual(self.db.get_prompt(prompt_id), before)
        self.assertEqual(self.win._current_category_id, only)
        self.assertEqual(_breadcrumb_texts(self.win), ["主目录", "/", "唯一主目录", "/", "法式碎花"])
        self.assertEqual(detail.editor.toPlainText(), "未保存内容")
        self.assertTrue(detail.has_unsaved_changes())
        self.assertEqual(self.win.statusBar().currentMessage(), "")

    def test_move_from_list_and_grid_removes_row_immediately_and_refreshes_counts(self) -> None:
        f = self._move_fixture()
        self.win.open_category(f["source"])
        _events()
        with patch("ui.main_window.ask_move_target", return_value=f["target"]) as ask:
            self._row_by_prompt(f["moving"]).move_button.click()
            _events()
        self.assertEqual(ask.call_args.args[1], "旅行裙")
        self.assertEqual(
            [row["id"] for row in self.db.list_prompts(f["target"])],
            [f["target_pin"], f["moving"], f["target_normal"]],
        )
        self.assertEqual([row.prompt_id for row in self.win.sub_view.rows], [f["keep"]])
        self.assertEqual(self.db.get_category(f["source"])["subdirectory_count"], 1)
        self.assertEqual(self.db.get_category(f["target"])["subdirectory_count"], 3)
        cached_counts = {
            row.category_id: row.count_label.text() for row in self.win.home_view.rows
        }
        self.assertEqual(cached_counts[f["source"]], "1 个次目录")
        self.assertEqual(cached_counts[f["target"]], "3 个次目录")
        self.assertEqual(self.win.statusBar().currentMessage(), "已搬移至「目标」")
        self.assertEqual(self.win.current_page, "sub")
        self.assertEqual(self.win._current_category_id, f["source"])

        # 网格卡片操作菜单走同一个搬家流程：普通条目追加目标普通区末尾。
        self.win.sub_view.grid_button.click()
        _events()
        card = self._row_by_prompt(f["keep"])
        self.assertIsInstance(card, PromptCard)
        with patch("ui.main_window.ask_move_target", return_value=f["target"]) as ask:
            card.move_action.trigger()
            _events()
        self.assertEqual(ask.call_args.args[1], "留下")
        self.assertEqual(
            [row["id"] for row in self.db.list_prompts(f["target"])],
            [f["target_pin"], f["moving"], f["target_normal"], f["keep"]],
        )
        self.assertEqual(self.win.sub_view.rows, [])
        self.assertTrue(self.win.sub_view.empty_label.isVisible())
        self.assertEqual(self.db.get_category(f["source"])["subdirectory_count"], 0)
        self.assertEqual(self.db.get_category(f["target"])["subdirectory_count"], 4)
        cached_counts = {
            row.category_id: row.count_label.text() for row in self.win.home_view.rows
        }
        self.assertEqual(cached_counts[f["source"]], "0 个次目录")
        self.assertEqual(cached_counts[f["target"]], "4 个次目录")
        self.assertEqual(self.win.sub_view.view_mode, "grid")

    # ---------- 删除主目录与迁移 ----------

    def test_delete_category_migration_moves_all_prompts_and_keeps_preview_files(self) -> None:
        source = self.db.create_category("待删主目录")
        target = self.db.create_category("接收主目录")
        s_pin = self._add_prompt(source, "迁移置顶", self._source("sp.png", (190, 90, 70)))
        s_normal = self._add_prompt(source, "迁移普通", self._source("sn.png", (90, 160, 100)))
        t_pin = self._add_prompt(target, "原有置顶")
        t_normal = self._add_prompt(target, "原有普通")
        self.db.set_prompt_pinned(s_pin, True)
        self.db.set_prompt_pinned(t_pin, True)
        names = {
            self.db.get_prompt(s_pin)["preview_filename"],
            self.db.get_prompt(s_normal)["preview_filename"],
        }
        self.win._show_home()
        _events()
        row = self._home_row(source)
        with patch(
            "ui.main_window.ask_delete_category",
            return_value=DeleteCategoryDecision(
                action="migrate", target_category_id=target
            ),
        ) as ask:
            row.delete_button.click()
            _events()
        self.assertEqual(ask.call_args.args[1:3], ("待删主目录", 2))
        self.assertEqual([cat["name"] for cat in ask.call_args.args[3]], ["接收主目录"])
        self.assertIsNone(self.db.get_category(source))
        self.assertEqual(
            [row["id"] for row in self.db.list_prompts(target)],
            [t_pin, s_pin, t_normal, s_normal],
        )
        self.assertEqual(self.db.get_prompt(s_pin)["is_pinned"], 1)
        self.assertEqual(self.db.get_prompt(s_normal)["is_pinned"], 0)
        self.assertEqual(self.db.get_category(target)["subdirectory_count"], 4)
        self.assertEqual(
            {child.name for child in self.previews.glob("*.jpg")}, names
        )
        self.assertEqual(
            [row.name_label.text() for row in self.win.home_view.rows],
            ["接收主目录"],
        )
        self.assertEqual(self.win.home_view.rows[0].count_label.text(), "4 个次目录")
        self.assertIn("已迁移 2 条次目录", self.win.statusBar().currentMessage())

    # ---------- 搜索 ----------

    def _search_fixture(self):
        summer = self.db.create_category("Summer Dress")
        hanfu = self.db.create_category("Élégant 汉服")
        other = self.db.create_category("Other")
        first = self._add_prompt(
            summer, "白色蕾丝长裙", self._source("Lookbook_WHITE.PNG"),
            prompt_text="forbidden_body_token_ABC 只存在于正文",
        )
        second = self._add_prompt(
            hanfu, "月白齐胸襦裙", self._source("White_Moon.PNG", (80, 140, 200)),
            prompt_text="forbidden_body_token_ABC 也只在正文",
        )
        third = self._add_prompt(other, "通勤 white shirt")
        self.win._show_home()
        _events()
        return summer, hanfu, other, first, second, third

    def test_global_search_shows_only_three_fields_in_two_sections_with_navigation(self) -> None:
        summer, hanfu, other, first, second, third = self._search_fixture()
        self.assertTrue(self.win.search_edit.isVisible())
        self.assertTrue(self.win.search_edit.isClearButtonEnabled())
        self.win.search_edit.setText("WHITE")
        _events()
        self.assertEqual(self.win.current_page, "search")
        self.assertIs(self.win.stack.currentWidget(), self.win.search_view)
        self.assertTrue(self.win.back_button.isEnabled())
        view = self.win.search_view
        self.assertEqual(view.query, "WHITE")
        self.assertEqual(view.category_rows, [])
        self.assertEqual([row.prompt_id for row in view.prompt_rows], [first, second, third])
        self.assertIn("主目录 0 个", view.summary.text())
        self.assertIn("次目录 3 条", view.summary.text())
        first_row = view.prompt_rows[0]
        self.assertEqual(first_row.title_label.text(), "白色蕾丝长裙")
        self.assertIn("Summer Dress", first_row.category_label.text())
        self.assertEqual(first_row.filename_label.text(), "Lookbook_WHITE.PNG")
        self.assertFalse(first_row.thumbnail_label.pixmap().isNull())
        self.assertEqual(view.findChildren(DragHandle), [])
        self.assertEqual(_breadcrumb_texts(self.win), ["主目录", "/", "搜索结果"])

        # 主目录名命中：只列主目录，不把其下不匹配正文的次目录自动带出来。
        self.win.search_edit.setText("dReSs")
        _events(220)
        self.assertEqual([row.category_id for row in view.category_rows], [summer])
        self.assertEqual(view.prompt_rows, [])
        self.assertEqual(
            [label.text() for label in view.findChildren(QLabel) if "没有命中的次目录" in label.text()],
            ["没有命中的次目录。"],
        )
        view.category_rows[0].open_button.click()
        _events()
        self.assertEqual(self.win.current_page, "sub")
        self.assertEqual(self.win.sub_view.heading.text(), "Summer Dress")
        self.assertEqual(self.win.search_edit.text(), "")
        self.assertEqual(view.query, "")

        self.assertTrue(self.win.go_home())
        self.win.search_edit.setText("lookbook_white")
        _events()
        self.assertEqual([row.prompt_id for row in view.prompt_rows], [first])
        view.prompt_rows[0].open_button.click()
        _events()
        self.assertEqual(self.win.current_page, "detail")
        self.assertEqual(self.win.detail_view.prompt_id, first)
        self.assertEqual(self.win.search_edit.text(), "")

        self.assertTrue(self.win.go_back())
        self.assertTrue(self.win.go_home())
        self.win.search_edit.setText("ÉLÉGANT")
        _events()
        self.assertEqual([row.category_id for row in view.category_rows], [hanfu])
        self.assertEqual(view.prompt_rows, [])

        # prompt_text 里的唯一口令严禁命中。
        self.win.search_edit.setText("forbidden_body_token_ABC")
        _events(220)
        self.assertEqual(view.category_rows, [])
        self.assertEqual(view.prompt_rows, [])
        empty_labels = [
            label.text()
            for label in view.findChildren(QLabel)
            if label.objectName() == "searchEmptyState"
        ]
        self.assertEqual(len(empty_labels), 1)
        self.assertIn("不搜索提示词正文", empty_labels[0])
        self.assertIn("主目录 0 个", view.summary.text())
        self.assertIn("次目录 0 条", view.summary.text())

    def test_search_escape_clear_and_back_restore_origin_page(self) -> None:
        category_id = self.db.create_category("连衣裙")
        prompt_id = self._add_prompt(category_id, "法式碎花")
        self.win.open_category(category_id)
        _events()
        search = self.win.search_edit
        self.assertTrue(search.isVisible())

        search.setFocus()
        search.setText("碎花")
        _events()
        self.assertEqual(self.win.current_page, "search")
        self.assertTrue(self.win._search_escape_shortcut.isEnabled())
        QTest.keyClick(search, Qt.Key.Key_Escape)
        _events()
        self.assertEqual(self.win.current_page, "sub")
        self.assertEqual(self.win.sub_view.heading.text(), "连衣裙")
        self.assertEqual(search.text(), "")
        self.assertFalse(self.win._search_escape_shortcut.isEnabled())
        self.assertEqual(self.win.search_view.query, "")

        search.setText("碎花")
        _events()
        self.assertEqual(self.win.current_page, "search")
        self.win.back_button.click()
        _events()
        self.assertEqual(self.win.current_page, "sub")
        self.assertEqual(search.text(), "")

        search.setText("碎花")
        _events()
        self.assertEqual(self.win.current_page, "search")
        search.clear()
        _events()
        self.assertEqual(self.win.current_page, "sub")
        self.assertEqual(search.text(), "")
        self.assertEqual(self.win.search_view.prompt_rows, [])

        search.setText("碎花")
        _events()
        search.setText("不存在的词")
        _events(220)
        self.assertEqual(self.win.current_page, "search")
        self.assertEqual(self.win.search_view.query, "不存在的词")
        QTest.keyClick(search, Qt.Key.Key_Escape)
        _events()
        self.assertEqual(self.win.current_page, "sub")

        # 详情页作为原页面：无脏改动时 Esc 回到同一条详情。
        self.assertTrue(self.win.open_prompt(prompt_id))
        _events()
        self.assertTrue(search.isVisible())
        search.setText("碎花")
        _events()
        self.assertEqual(self.win.current_page, "search")
        QTest.keyClick(search, Qt.Key.Key_Escape)
        _events()
        self.assertEqual(self.win.current_page, "detail")
        self.assertEqual(self.win.detail_view.prompt_id, prompt_id)
        self.assertEqual(search.text(), "")

        self.assertTrue(self.win.go_home())
        search.setText("碎花")
        _events()
        self.assertEqual(self.win.current_page, "search")
        search.clear()
        _events()
        self.assertEqual(self.win.current_page, "home")

    def test_search_debounces_repeated_typing_and_clears_immediately(self) -> None:
        self._search_fixture()
        calls: list[str] = []
        original_search = self.db.search

        def spying_search(query: str):
            calls.append(query)
            return original_search(query)

        with patch.object(self.db, "search", side_effect=spying_search):
            # 首次进入搜索页立即执行
            self.win.search_edit.setText("w")
            _events(15)
            self.assertEqual(self.win.current_page, "search")
            self.assertEqual(calls, ["w"])

            # 搜索页内连续快速输入，防抖合并成最终一次查询
            self.win.search_edit.setText("wh")
            self.win.search_edit.setText("whi")
            self.win.search_edit.setText("WHITE")
            _events(30)
            self.assertEqual(calls, ["w"])
            _events(220)
            self.assertEqual(calls, ["w", "WHITE"])
            self.assertEqual(self.win.search_view.query, "WHITE")

            # 清空搜索框时立即取消防抖并退出搜索页（不延迟）
            self.win.search_edit.setText("dReSs")
            self.assertTrue(self.win._search_debounce_timer.isActive())
            self.win.search_edit.clear()
            APP.processEvents()
            self.assertFalse(self.win._search_debounce_timer.isActive())
            self.assertEqual(self.win.current_page, "home")
            _events(220)
            self.assertEqual(calls, ["w", "WHITE"])

    def test_search_from_dirty_detail_uses_unsaved_guard_and_cancel_restores_input(self) -> None:
        category_id = self.db.create_category("连衣裙")
        prompt_id = self._add_prompt(
            category_id, "法式碎花", prompt_text="原始正文"
        )
        self.win.open_prompt(prompt_id)
        _events()
        detail = self.win.detail_view
        detail.editor.setPlainText("未保存草稿")
        _events()
        self.assertTrue(detail.has_unsaved_changes())
        search = self.win.search_edit

        # 取消：撤回搜索字，正文保持不变。
        with patch("ui.main_window.ask_unsaved_action", return_value="cancel") as guard:
            search.setFocus()
            search.setText("草稿")
            _events()
        guard.assert_called_once_with(self.win, "法式碎花")
        self.assertEqual(self.win.current_page, "detail")
        self.assertEqual(search.text(), "")
        self.assertFalse(self.win._search_escape_shortcut.isEnabled())
        self.assertIsNone(self.win._search_origin_widget)
        self.assertEqual(detail.editor.toPlainText(), "未保存草稿")
        self.assertTrue(detail.has_unsaved_changes())
        self.assertEqual(self.db.get_prompt(prompt_id)["prompt_text"], "原始正文")

        # 不保存离开：丢弃正文改动，进入搜索；Esc 回到详情时已是丢弃后的文本。
        with patch("ui.main_window.ask_unsaved_action", return_value="discard") as guard:
            search.setText("法式")
            _events()
        guard.assert_called_once_with(self.win, "法式碎花")
        self.assertEqual(self.win.current_page, "search")
        self.assertEqual(detail.editor.toPlainText(), "原始正文")
        self.assertFalse(detail.has_unsaved_changes())
        self.assertEqual(self.db.get_prompt(prompt_id)["prompt_text"], "原始正文")
        self.assertEqual(len(self.win.search_view.prompt_rows), 1)
        QTest.keyClick(search, Qt.Key.Key_Escape)
        _events()
        self.assertEqual(self.win.current_page, "detail")
        self.assertEqual(detail.editor.toPlainText(), "原始正文")
        self.assertFalse(detail.has_unsaved_changes())

        # 保存并离开：只把提示词正文写入，然后进入搜索。
        detail.editor.setPlainText("要保存的草稿")
        _events()
        with patch("ui.main_window.ask_unsaved_action", return_value="save") as guard:
            search.setText("长裙")
            _events()
        guard.assert_called_once_with(self.win, "法式碎花")
        self.assertEqual(self.win.current_page, "search")
        self.assertEqual(self.db.get_prompt(prompt_id)["prompt_text"], "要保存的草稿")
        self.assertFalse(detail.has_unsaved_changes())
        self.assertEqual(detail.editor.toPlainText(), "要保存的草稿")
        QTest.keyClick(search, Qt.Key.Key_Escape)
        _events()
        self.assertEqual(self.win.current_page, "detail")
        self.assertEqual(detail.status_label.text(), "已保存")
        self.assertEqual(detail.editor.toPlainText(), "要保存的草稿")


class Stage3DialogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_scratch_dir()
        self.addCleanup(remove_scratch_dir, self.root)
        self.db = Database(self.root / "data" / "prompts.db")
        self.addCleanup(self.db.close)
        self.win = MainWindow(self.db, previews_dir=self.root / "previews")
        self.addCleanup(self._dispose)

    def _dispose(self) -> None:
        self.win.hide()
        self.win.deleteLater()
        _events()

    def test_move_dialog_requires_explicit_target_and_exposes_id(self) -> None:
        targets = [
            {"id": 2, "name": "上衣"},
            {"id": 3, "name": "汉服"},
        ]
        dialog = MovePromptDialog(self.win, "法式碎花", targets)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.windowTitle(), "搬家")
        self.assertIn("法式碎花", dialog.intro_label.text())
        self.assertEqual(
            [dialog.target_list.item(i).text() for i in range(dialog.target_list.count())],
            ["上衣", "汉服"],
        )
        self.assertIsNone(dialog.selected_category_id)
        self.assertFalse(dialog.ok_button.isEnabled())
        self.assertEqual(dialog.ok_button.text(), "确认搬家")
        dialog.target_list.setCurrentRow(1)
        self.assertEqual(dialog.selected_category_id, 3)
        self.assertTrue(dialog.ok_button.isEnabled())
        dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)

    def test_delete_category_dialog_decision_paths_and_disabled_migration(self) -> None:
        targets = [
            {"id": 2, "name": "上衣"},
            {"id": 3, "name": "汉服"},
        ]
        dialog = DeleteCategoryDialog(self.win, "连衣裙", 4, targets)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.banner_label.text(), "当前包含 4 条次目录")
        self.assertEqual(
            dialog.direct_delete_button.text(),
            "连同次目录一起彻底删除（同步清理预览图）",
        )
        self.assertEqual(dialog.migrate_button.text(), "迁移至其他主目录后删除")
        self.assertEqual(dialog.cancel_button.text(), "取消")
        self.assertFalse(dialog.migrate_button.isEnabled())
        dialog.target_combo.setCurrentIndex(2)
        self.assertTrue(dialog.migrate_button.isEnabled())
        dialog.migrate_button.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(
            dialog.decision,
            DeleteCategoryDecision(action="migrate", target_category_id=3),
        )

        direct = DeleteCategoryDialog(self.win, "连衣裙", 4, targets)
        self.addCleanup(direct.deleteLater)
        direct.direct_delete_button.click()
        self.assertEqual(direct.decision, DeleteCategoryDecision(action="delete"))

        empty_other = DeleteCategoryDialog(self.win, "连衣裙", 4, [])
        self.addCleanup(empty_other.deleteLater)
        self.assertFalse(empty_other.target_combo.isEnabled())
        self.assertFalse(empty_other.migrate_button.isEnabled())
        self.assertIn("没有其他主目录", empty_other.migrate_button.toolTip())
        self.assertTrue(empty_other.direct_delete_button.isEnabled())
        empty_other.cancel_button.click()
        self.assertEqual(empty_other.decision, DeleteCategoryDecision(action="cancel"))


if __name__ == "__main__":
    unittest.main()
