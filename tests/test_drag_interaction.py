from __future__ import annotations

import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from database import Database
from tests.support import make_scratch_dir, remove_scratch_dir
from ui.main_window import MainWindow
from ui.reorder import DragPlaceholder, ReorderSession


APP = QApplication.instance() or QApplication([])
APP.setQuitOnLastWindowClosed(False)


def _events(wait: int = 20) -> None:
    if wait:
        QTest.qWait(wait)
    APP.processEvents()


class DragInteractionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_scratch_dir()
        self.addCleanup(remove_scratch_dir, self.root)
        self.previews = self.root / "data" / "previews"
        self.db = Database(self.root / "data" / "prompts.db")
        self.addCleanup(self.db.close)
        self.win = MainWindow(self.db, previews_dir=self.previews)
        self.addCleanup(self._dispose)
        self.win.show()
        _events(30)

    def _dispose(self) -> None:
        self.win.hide()
        self.win.deleteLater()
        _events()

    @staticmethod
    def _grab_offset(handle, widget: QWidget) -> QPoint:
        press_global = handle.mapToGlobal(handle.rect().center())
        return press_global - widget.mapToGlobal(QPoint(0, 0))

    @staticmethod
    def _pointer_for_widget_center(
        widget: QWidget, grab_offset: QPoint, center_global: QPoint
    ) -> QPoint:
        return (
            center_global
            - QPoint(widget.width() // 2, widget.height() // 2)
            + grab_offset
        )

    @staticmethod
    def _press(handle) -> QPoint:
        local = handle.rect().center()
        QTest.mousePress(
            handle,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            local,
        )
        _events(0)
        return handle.mapToGlobal(local)

    @staticmethod
    def _move(handle, global_pos: QPoint) -> None:
        # 把手是悬浮卡片的子控件，会随卡片一起移动，所以每次都按当前全局位置换算。
        QTest.mouseMove(handle, handle.mapFromGlobal(global_pos), 16)
        _events(0)

    @staticmethod
    def _release(handle, global_pos: QPoint) -> None:
        QTest.mouseRelease(
            handle,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            handle.mapFromGlobal(global_pos),
        )
        _events(30)

    def _home_row(self, category_id: int):
        return next(row for row in self.win.home_view.rows if row.category_id == category_id)

    def _sub_row(self, prompt_id: int):
        return next(row for row in self.win.sub_view.rows if row.prompt_id == prompt_id)

    # ---------- 主目录纵向列表 ----------

    def test_home_list_floats_original_locks_x_and_reflows_placeholder_live(self) -> None:
        ids = [self.db.create_category(name) for name in ("甲", "乙", "丙", "丁")]
        self.win._show_home()
        _events(50)
        view = self.win.home_view
        rows = list(view.rows)
        dragged = rows[3]
        group = view._groups[False]
        original = {row.category_id: row.geometry().getRect() for row in rows}
        original_center = {row.category_id: row.mapToGlobal(row.rect().center()) for row in rows}
        grab_offset = self._grab_offset(dragged.handle, dragged)
        opened: list[int] = []
        view.open_requested.connect(opened.append)
        start_global = self._press(dragged.handle)
        self.assertIs(QWidget.mouseGrabber(), dragged.handle)

        # 斜向移动：X 必须严格锁死，Y 跟手，被拖的仍是原卡片且已浮到最上层。
        self._move(dragged.handle, start_global + QPoint(120, -16))
        session = view._drag_session
        self.assertIsInstance(session, ReorderSession)
        self.assertIs(session.widget, dragged)
        self.assertEqual(dragged.geometry().x(), original[dragged.category_id][0])
        self.assertEqual(dragged.geometry().y(), original[dragged.category_id][1] - 16)
        self.assertEqual(dragged.parentWidget(), group)
        self.assertIn("2px solid #58a6ff", dragged.styleSheet())
        self.assertEqual(view._group_rows[False], rows)
        self.assertEqual(group.layout().indexOf(dragged), -1)
        placeholder = session.placeholder
        self.assertIsInstance(placeholder, DragPlaceholder)
        self.assertTrue(placeholder.isVisible())
        self.assertEqual(placeholder.height(), dragged.height())
        self.assertGreaterEqual(group.layout().indexOf(placeholder), 0)
        self.assertGreater(
            group.children().index(dragged), group.children().index(rows[0])
        )
        self.assertEqual(
            [row["id"] for row in self.db.list_categories()], ids
        )
        self.assertEqual(opened, [])

        # 把卡片中心移到第一张卡片中心：占位槽实时到 0，其余三张当场依次让位。
        pointer = self._pointer_for_widget_center(
            dragged, grab_offset, original_center[ids[0]]
        )
        self._move(dragged.handle, pointer)
        self.assertEqual(session.current_index, 0)
        self.assertEqual(dragged.geometry().x(), original[dragged.category_id][0])
        self.assertEqual(group.layout().indexOf(placeholder), 0)
        self.assertEqual(placeholder.geometry().top(), original[ids[0]][1])
        for index, other in enumerate(rows[:3]):
            self.assertEqual(other.geometry().top(), original[ids[index + 1]][1])
            self.assertGreater(other.geometry().top(), original[ids[index]][1])
        # 松手前数据库尚未改变，普通点击/进入从未被触发。
        self.assertEqual(
            [row["id"] for row in self.db.list_categories()], ids
        )
        self.assertEqual(opened, [])

        self._release(dragged.handle, pointer)
        self.assertIsNone(view._drag_session)
        self.assertEqual(view.findChildren(DragPlaceholder), [])
        self.assertEqual(
            [row["id"] for row in self.db.list_categories()],
            [ids[3], ids[0], ids[1], ids[2]],
        )
        self.assertEqual(
            [row.category_id for row in view.rows],
            [ids[3], ids[0], ids[1], ids[2]],
        )
        self.assertEqual(opened, [])
        self.assertEqual(self.win.current_page, "home")

    def test_home_list_boundaries_clamp_and_unchanged_drop_writes_nothing(self) -> None:
        ids = [self.db.create_category(name) for name in ("甲", "乙", "丙")]
        self.win._show_home()
        _events(40)
        view = self.win.home_view
        dragged = self._home_row(ids[1])
        original_geometry = dragged.geometry().getRect()
        start_global = self._press(dragged.handle)
        self._move(dragged.handle, start_global + QPoint(800, -3000))
        session = view._drag_session
        self.assertIsNotNone(session)
        self.assertEqual(dragged.geometry().x(), original_geometry[0])
        self.assertEqual(dragged.geometry().top(), session.top_bound)
        self.assertGreaterEqual(dragged.geometry().top(), session.top_bound)
        self.assertLessEqual(dragged.geometry().bottom() + 1, session.bottom_bound)
        self.assertTrue(session.group.rect().contains(dragged.geometry()))

        self._move(dragged.handle, start_global + QPoint(-900, 3000))
        self.assertEqual(dragged.geometry().x(), original_geometry[0])
        self.assertEqual(dragged.geometry().bottom() + 1, session.bottom_bound)
        self.assertGreaterEqual(dragged.geometry().top(), session.top_bound)
        self.assertLessEqual(dragged.geometry().right() + 1, session.right_bound)
        self.assertTrue(session.group.rect().contains(dragged.geometry()))
        self.assertEqual([row["id"] for row in self.db.list_categories()], ids)

        # 回到原位松手：没有跨过任何中心，不调用重排、不写数据库。
        with patch.object(
            self.db, "reorder_categories", wraps=self.db.reorder_categories
        ) as reorder:
            self._move(dragged.handle, start_global)
            self.assertEqual(view._drag_session.current_index, 1)
            self._release(dragged.handle, start_global)
        reorder.assert_not_called()
        self.assertIsNone(view._drag_session)
        self.assertEqual(view.findChildren(DragPlaceholder), [])
        self.assertEqual([row["id"] for row in self.db.list_categories()], ids)
        self.assertEqual(dragged.geometry().getRect(), original_geometry)
        self.assertEqual(dragged.styleSheet(), "")

    # ---------- 次目录网格 ----------

    def test_grid_card_follows_xy_clamps_and_reflows_live_with_placeholder(self) -> None:
        category_id = self.db.create_category("连衣裙")
        ids = [self.db.create_prompt(category_id, name) for name in ("一", "二", "三", "四", "五", "六")]
        self.db.set_setting("sub_view_mode", "grid")
        self.win.sub_view.set_view_mode("grid")
        self.win.open_category(category_id)
        _events(80)
        view = self.win.sub_view
        rows = list(view.rows)
        self.assertTrue(len({row.geometry().top() for row in rows}) >= 2)
        self.assertTrue(len({row.geometry().left() for row in rows}) >= 2)
        # 选一张不在最右列、也不在最底行的卡片，确保 +X/+Y 都能真实跟随而未被 clamp。
        group = view._groups[False]
        original = {row.prompt_id: row.geometry().getRect() for row in rows}
        source_index = next(
            index
            for index, row in enumerate(rows)
            if index > 0
            and original[row.prompt_id][0] + 95
            <= group.width() - row.width()
            and original[row.prompt_id][1] + 25
            <= group.height() - row.height()
        )
        dragged = rows[source_index]
        first = rows[0]
        first_center = first.mapToGlobal(first.rect().center())
        grab_offset = self._grab_offset(dragged.handle, dragged)
        opened: list[int] = []
        view.open_requested.connect(opened.append)
        start_global = self._press(dragged.handle)
        self._move(dragged.handle, start_global + QPoint(95, 25))
        session = view._drag_session
        self.assertIsInstance(session, ReorderSession)
        self.assertFalse(session.lock_x)
        self.assertEqual(dragged.geometry().x(), original[dragged.prompt_id][0] + 95)
        self.assertEqual(dragged.geometry().y(), original[dragged.prompt_id][1] + 25)
        self.assertIn("2px solid #58a6ff", dragged.styleSheet())
        self.assertIsInstance(session.placeholder, DragPlaceholder)
        self.assertTrue(session.placeholder.isVisible())
        self.assertEqual(session.placeholder.height(), dragged.height())
        self.assertEqual(group.layout().indexOf(dragged), -1)
        self.assertEqual([row["id"] for row in self.db.list_prompts(category_id)], ids)
        self.assertEqual(opened, [])

        # 左上极限：X/Y 同时 clamp 到分区容器边界。
        self._move(dragged.handle, start_global + QPoint(-5000, -5000))
        self.assertEqual(dragged.geometry().x(), session.left_bound)
        self.assertEqual(dragged.geometry().y(), session.top_bound)
        self.assertLessEqual(dragged.geometry().right() + 1, session.right_bound)
        self.assertLessEqual(dragged.geometry().bottom() + 1, session.bottom_bound)
        self.assertTrue(session.group.rect().contains(dragged.geometry()))

        # 右下极限：X/Y 同时 clamp，绝不出容器。
        self._move(dragged.handle, start_global + QPoint(5000, 5000))
        self.assertEqual(dragged.geometry().right() + 1, session.right_bound)
        self.assertEqual(dragged.geometry().bottom() + 1, session.bottom_bound)
        self.assertGreaterEqual(dragged.geometry().left(), session.left_bound)
        self.assertGreaterEqual(dragged.geometry().top(), session.top_bound)
        self.assertTrue(session.group.rect().contains(dragged.geometry()))
        self.assertEqual([row["id"] for row in self.db.list_prompts(category_id)], ids)

        # 把中心移到第一张卡片中心略偏左：占位槽实时到 0，其他卡片立即让位。
        pointer = self._pointer_for_widget_center(
            dragged, grab_offset, first_center - QPoint(14, 0)
        )
        self._move(dragged.handle, pointer)
        self.assertEqual(session.current_index, 0)
        self.assertEqual(group.layout().indexOf(session.placeholder), 0)
        self.assertEqual(session.placeholder.geometry().top(), original[ids[0]][1])
        self.assertEqual(session.placeholder.geometry().left(), original[ids[0]][0])
        self.assertGreater(
            rows[0].geometry().left(), session.placeholder.geometry().left()
        )
        self.assertEqual([row["id"] for row in self.db.list_prompts(category_id)], ids)
        self.assertEqual(opened, [])

        self._release(dragged.handle, pointer)
        self.assertIsNone(view._drag_session)
        self.assertEqual(view.findChildren(DragPlaceholder), [])
        self.assertEqual(
            [row["id"] for row in self.db.list_prompts(category_id)],
            [ids[source_index]] + ids[:source_index] + ids[source_index + 1 :],
        )
        self.assertEqual(
            [row.prompt_id for row in view.rows],
            [ids[source_index]] + ids[:source_index] + ids[source_index + 1 :],
        )
        self.assertEqual(self.win.current_page, "sub")
        self.assertEqual(opened, [])

    # ---------- Esc / 失焦安全取消 ----------

    def test_escape_cancels_home_list_and_grid_drag_without_database_write(self) -> None:
        ids = [self.db.create_category(name) for name in ("甲", "乙", "丙")]
        self.win._show_home()
        _events(40)
        view = self.win.home_view
        dragged = self._home_row(ids[2])
        original = dragged.geometry().getRect()
        grab_offset = self._grab_offset(dragged.handle, dragged)
        start_global = self._press(dragged.handle)
        target_center = self._home_row(ids[0]).mapToGlobal(
            self._home_row(ids[0]).rect().center()
        )
        pointer = self._pointer_for_widget_center(
            dragged, grab_offset, target_center
        )
        self._move(dragged.handle, pointer)
        self.assertIsNotNone(view._drag_session)
        self.assertEqual(view._drag_session.current_index, 0)
        QTest.keyClick(dragged.handle, Qt.Key.Key_Escape)
        _events(40)
        self.assertIsNone(view._drag_session)
        self.assertEqual(view.findChildren(DragPlaceholder), [])
        self.assertEqual([row["id"] for row in self.db.list_categories()], ids)
        self.assertEqual(dragged.geometry().getRect(), original)
        self.assertEqual(dragged.styleSheet(), "")
        self.assertFalse(dragged.handle.is_dragging)
        self.assertEqual(
            [row.category_id for row in view.rows], ids
        )
        self._release(dragged.handle, pointer)
        self.assertEqual([row["id"] for row in self.db.list_categories()], ids)

        # 网格同样可 Esc 取消，保持原顺序并恢复原几何位置。
        category_id = self.db.create_category("连衣裙")
        prompt_ids = [self.db.create_prompt(category_id, f"款{i}") for i in range(4)]
        self.db.set_setting("sub_view_mode", "grid")
        self.win.sub_view.set_view_mode("grid")
        self.win.open_category(category_id)
        _events(80)
        sub = self.win.sub_view
        dragged_card = sub.rows[-1]
        first_card = sub.rows[0]
        original_card_geo = {
            row.prompt_id: row.geometry().getRect() for row in sub.rows
        }
        grab_offset = self._grab_offset(dragged_card.handle, dragged_card)
        start_global = self._press(dragged_card.handle)
        pointer = self._pointer_for_widget_center(
            dragged_card,
            grab_offset,
            first_card.mapToGlobal(first_card.rect().center()) - QPoint(14, 0),
        )
        self._move(dragged_card.handle, pointer)
        self.assertEqual(sub._drag_session.current_index, 0)
        QTest.keyClick(dragged_card.handle, Qt.Key.Key_Escape)
        _events(50)
        self.assertIsNone(sub._drag_session)
        self.assertEqual(sub.findChildren(DragPlaceholder), [])
        self.assertEqual(
            [row["id"] for row in self.db.list_prompts(category_id)], prompt_ids
        )
        for row in sub.rows:
            self.assertEqual(row.geometry().getRect(), original_card_geo[row.prompt_id])
            self.assertEqual(row.styleSheet(), "")
        self._release(dragged_card.handle, pointer)

    def test_application_deactivate_cancels_drag_and_restores_original(self) -> None:
        ids = [self.db.create_category(name) for name in ("甲", "乙", "丙")]
        self.win._show_home()
        _events(40)
        view = self.win.home_view
        dragged = self._home_row(ids[2])
        original = dragged.geometry().getRect()
        grab_offset = self._grab_offset(dragged.handle, dragged)
        start_global = self._press(dragged.handle)
        target = self._home_row(ids[0])
        pointer = self._pointer_for_widget_center(
            dragged, grab_offset, target.mapToGlobal(target.rect().center())
        )
        self._move(dragged.handle, pointer)
        self.assertIsNotNone(view._drag_session)
        self.assertNotEqual(dragged.geometry().getRect(), original)

        QCoreApplication.sendEvent(
            APP, QEvent(QEvent.Type.ApplicationDeactivate)
        )
        _events(40)
        self.assertIsNone(view._drag_session)
        self.assertEqual(view.findChildren(DragPlaceholder), [])
        self.assertEqual([row["id"] for row in self.db.list_categories()], ids)
        self.assertEqual(dragged.geometry().getRect(), original)
        self.assertEqual(dragged.styleSheet(), "")
        self.assertFalse(dragged.handle.is_dragging)
        self._release(dragged.handle, pointer)
        self.assertEqual([row["id"] for row in self.db.list_categories()], ids)

    # ---------- 自动温和滚动 ----------

    def test_dragging_near_scroll_view_edges_auto_scrolls_and_escape_restores_order(self) -> None:
        ids = [self.db.create_category(f"分类{i:02d}") for i in range(20)]
        self.win._show_home()
        _events(60)
        view = self.win.home_view
        viewport = view.scroll_area.viewport()
        bar = view.scroll_area.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        self.assertEqual(bar.value(), 0)
        dragged = self._home_row(ids[0])
        start_global = self._press(dragged.handle)
        bottom_edge_global = viewport.mapToGlobal(
            QPoint(viewport.width() // 2, viewport.height() - 12)
        )
        self._move(dragged.handle, bottom_edge_global)
        session = view._drag_session
        self.assertIsNotNone(session)
        self.assertTrue(view._auto_scroll_timer.isActive())
        QTest.qWait(360)
        APP.processEvents()
        scrolled = bar.value()
        self.assertGreater(scrolled, 0)
        self.assertLess(scrolled, bar.maximum())
        # 滚动时悬浮卡片仍贴着指针并留在分区容器内。
        self.assertTrue(session.group.rect().contains(dragged.geometry()))
        self.assertEqual([row["id"] for row in self.db.list_categories()], ids)

        QTest.keyClick(dragged.handle, Qt.Key.Key_Escape)
        _events(40)
        self.assertIsNone(view._drag_session)
        self.assertFalse(view._auto_scroll_timer.isActive())
        self.assertEqual([row["id"] for row in self.db.list_categories()], ids)
        self._release(dragged.handle, bottom_edge_global)
        bar.setValue(0)
        _events(30)

        # 反过来，滚到底后把底部条目拖到可见区域顶部边缘，应温和向上滚动。
        bar.setValue(bar.maximum())
        _events(60)
        top_drag = view.rows[-1]
        top_start = self._press(top_drag.handle)
        top_edge_global = viewport.mapToGlobal(
            QPoint(viewport.width() // 2, 10)
        )
        self._move(top_drag.handle, top_edge_global)
        self.assertIsNotNone(view._drag_session)
        max_before = bar.maximum()
        QTest.qWait(300)
        APP.processEvents()
        self.assertGreater(bar.value(), 0)
        self.assertLess(bar.value(), max_before)
        self.assertEqual([row["id"] for row in self.db.list_categories()], ids)
        QTest.keyClick(top_drag.handle, Qt.Key.Key_Escape)
        _events(40)
        self.assertIsNone(view._drag_session)
        self._release(top_drag.handle, top_edge_global)
        self.assertEqual([row["id"] for row in self.db.list_categories()], ids)
        bar.setValue(0)
        _events(30)

        # 次目录横向列表同样接入滚动计时器。
        category_id = self.db.create_category("长列表")
        prompt_ids = [self.db.create_prompt(category_id, f"条目{i:02d}") for i in range(18)]
        self.win.sub_view.set_view_mode("list")
        self.win.open_category(category_id)
        _events(80)
        sub = self.win.sub_view
        sub_bar = sub.scroll_area.verticalScrollBar()
        sub_viewport = sub.scroll_area.viewport()
        self.assertGreater(sub_bar.maximum(), 0)
        self.assertEqual(sub_bar.value(), 0)
        sub_drag = sub.rows[0]
        self._press(sub_drag.handle)
        sub_edge = sub_viewport.mapToGlobal(
            QPoint(sub_viewport.width() // 2, sub_viewport.height() - 10)
        )
        self._move(sub_drag.handle, sub_edge)
        self.assertIsNotNone(sub._drag_session)
        QTest.qWait(300)
        APP.processEvents()
        self.assertGreater(sub_bar.value(), 0)
        self.assertEqual([row["id"] for row in self.db.list_prompts(category_id)], prompt_ids)
        QTest.keyClick(sub_drag.handle, Qt.Key.Key_Escape)
        _events(40)
        self.assertIsNone(sub._drag_session)
        self._release(sub_drag.handle, sub_edge)
        self.assertEqual([row["id"] for row in self.db.list_prompts(category_id)], prompt_ids)

    def test_handle_hide_and_view_refresh_cancel_active_drag(self) -> None:
        ids = [self.db.create_category(f"大类{i}") for i in range(3)]
        self.win._show_home()
        _events(60)
        home = self.win.home_view
        handle = home.rows[0].handle
        start = self._press(handle)
        self._move(handle, start + QPoint(0, 40))
        self.assertTrue(handle.is_dragging)
        self.assertTrue(handle._filter_installed)
        self.assertIsNotNone(home._drag_session)

        # 拖拽中隐藏把手应自动取消并清理事件过滤器与抓鼠
        handle.hide()
        _events(30)
        self.assertFalse(handle.is_dragging)
        self.assertFalse(handle._pressed)
        self.assertFalse(handle._filter_installed)
        self.assertIsNone(QWidget.mouseGrabber())
        self.assertIsNone(home._drag_session)
        handle.show()
        _events(30)

        # HomeView.refresh() 置空前应先 cancel 活跃会话
        session_a = home.rows[0]
        start_a = self._press(session_a.handle)
        self._move(session_a.handle, start_a + QPoint(0, 40))
        active_home_session = home._drag_session
        self.assertIsNotNone(active_home_session)
        with patch.object(active_home_session, "cancel", wraps=active_home_session.cancel) as spy_cancel:
            home.refresh(self.db.list_categories())
            spy_cancel.assert_called_once()
        self.assertIsNone(home._drag_session)
        session_a.handle.cancel_drag()

        # SubView._clear_sections() 置空前应先 cancel 活跃会话
        cat_id = ids[0]
        for i in range(3):
            self.db.create_prompt(cat_id, f"子项{i}")
        self.win.open_category(cat_id)
        _events(60)
        sub = self.win.sub_view
        sub_row = sub.rows[0]
        start_b = self._press(sub_row.handle)
        self._move(sub_row.handle, start_b + QPoint(0, 40))
        active_sub_session = sub._drag_session
        self.assertIsNotNone(active_sub_session)
        with patch.object(active_sub_session, "cancel", wraps=active_sub_session.cancel) as spy_sub_cancel:
            sub._clear_sections()
            spy_sub_cancel.assert_called_once()
        self.assertIsNone(sub._drag_session)
        sub_row.handle.cancel_drag()


if __name__ == "__main__":
    unittest.main()
