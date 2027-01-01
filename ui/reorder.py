"""跟手拖动排序：把手抓鼠、悬浮本体、虚线占位槽、实时让位与安全取消。

这里只处理视图层的拖动会话；置顶分区、数据库事务与持久化仍由原调用链负责。
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QGridLayout,
    QLabel,
    QLayout,
    QScrollArea,
    QSizePolicy,
    QWidget,
)

class DragHandle(QLabel):
    """⋮⋮ 把手：直接处理鼠标事件并显式抓鼠，不启动原生 QDrag。"""

    drag_started = Signal(QPoint)
    drag_moved = Signal(QPoint)
    drag_finished = Signal(QPoint)
    drag_cancelled = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        overlay: bool = False,
    ) -> None:
        super().__init__("⋮⋮", parent)
        self._pressed = False
        self._active = False
        self._press_global = QPoint()
        self._filter_installed = False
        self.setObjectName("dragHandle")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedSize(34, 36)
        self.setToolTip("按住拖动调整顺序；拖动中可按 Esc 取消")
        self.setAccessibleName("拖动排序把手")
        font = self.font()
        font.setFamily("Segoe UI Symbol")
        font.setPointSize(16)
        font.setBold(True)
        self.setFont(font)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        if overlay:
            self.setStyleSheet(
                "QLabel#dragHandle { color: #f5f5f5; "
                "background-color: rgba(20, 20, 20, 220); border-radius: 6px; }"
            )
        else:
            self.setStyleSheet(
                "QLabel#dragHandle { color: palette(text); "
                "background-color: rgba(127, 127, 127, 48); border-radius: 6px; }"
                "QLabel#dragHandle:hover { "
                "background-color: rgba(127, 127, 127, 88); }"
            )

    @property
    def is_dragging(self) -> bool:
        return self._active

    # ---------- 鼠标抓取与取消 ----------

    def _grab_mouse(self) -> None:
        try:
            self.grabMouse()
        except RuntimeError:
            # 隐藏/销毁过程中无需再抓取；正常的鼠标隐式抓取仍然有效。
            pass

    def _release_mouse(self) -> None:
        try:
            if QWidget.mouseGrabber() is self:
                self.releaseMouse()
        except RuntimeError:
            pass

    def _install_drag_filter(self) -> None:
        app = QApplication.instance()
        if app is not None and not self._filter_installed:
            app.installEventFilter(self)
            self._filter_installed = True

    def _remove_drag_filter(self) -> None:
        app = QApplication.instance()
        if app is not None and self._filter_installed:
            app.removeEventFilter(self)
            self._filter_installed = False

    def cancel_drag(self) -> None:
        """Esc、窗口失焦或显式取消：不发出落位结果，只通知视图还原。"""
        if not self._pressed and not self._active:
            return
        was_active = self._active
        self._pressed = False
        self._active = False
        self._remove_drag_filter()
        self._release_mouse()
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        if was_active:
            self.drag_cancelled.emit()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt 命名
        if self._active:
            event_type = event.type()
            if (
                event_type == QEvent.Type.KeyPress
                and event.key() == Qt.Key.Key_Escape
            ):
                self.cancel_drag()
                return True
            if event_type in (
                QEvent.Type.WindowDeactivate,
                QEvent.Type.ApplicationDeactivate,
            ):
                self.cancel_drag()
        return super().eventFilter(watched, event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self._active = False
            self._press_global = event.globalPosition().toPoint()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self._grab_mouse()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._pressed and (event.buttons() & Qt.MouseButton.LeftButton):
            global_pos = event.globalPosition().toPoint()
            if not self._active:
                distance = (global_pos - self._press_global).manhattanLength()
                if distance >= QApplication.startDragDistance():
                    self._active = True
                    self._install_drag_filter()
                    self._grab_mouse()
                    self.drag_started.emit(self._press_global)
            if self._active:
                self.drag_moved.emit(global_pos)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._pressed and event.button() == Qt.MouseButton.LeftButton:
            was_active = self._active
            self._pressed = False
            self._active = False
            self._remove_drag_filter()
            self._release_mouse()
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            if was_active:
                self.drag_finished.emit(event.globalPosition().toPoint())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        if self._pressed or self._active:
            self.cancel_drag()
        super().hideEvent(event)


class DragPlaceholder(QWidget):
    """与拖动条目同尺寸的淡色虚线占位槽，随目标索引在布局里真实让位。"""

    def __init__(
        self,
        parent: QWidget,
        *,
        radius: float = 8.0,
        height: int = 60,
    ) -> None:
        super().__init__(parent)
        self._radius = radius
        self.setObjectName("dragPlaceholder")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.setFixedHeight(max(1, int(height)))

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect()
        path = QPainterPath()
        path.addRoundedRect(
            rect.x() + 1.5,
            rect.y() + 1.5,
            max(0.0, rect.width() - 3.0),
            max(0.0, rect.height() - 3.0),
            self._radius,
            self._radius,
        )
        pen = QPen(QColor(108, 170, 255, 155), 1.4)
        pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(QColor(88, 166, 255, 24))
        painter.drawPath(path)
        painter.end()


class ReorderSession:
    """一次拖动会话：从开始到松手/取消，只改动布局几何，不写数据库。"""

    def __init__(
        self,
        *,
        widget: QWidget,
        group: QWidget,
        layout: QLayout,
        rows: list[QWidget],
        press_global: QPoint,
        id_getter: Callable[[QWidget], int],
        columns: int | None = None,
        lock_x: bool = False,
        radius: float = 8.0,
    ) -> None:
        self.widget = widget
        self.group = group
        self.layout = layout
        self.rows = list(rows)
        self.columns = columns
        self.lock_x = lock_x
        self.id_getter = id_getter
        self.original_index = self.rows.index(widget)
        self.others = [item for item in self.rows if item is not widget]
        self.original_ids = [int(id_getter(item)) for item in self.rows]
        self.original_style = widget.styleSheet()
        self.original_geometry = QRect(widget.geometry())
        self.width = self.original_geometry.width()
        self.height = self.original_geometry.height()
        self.last_global = QPoint(press_global)
        self.current_index = self.original_index
        self.finished = False

        rects = [item.geometry() for item in self.rows]
        # 拖动期间不让分区容器因行高重新分配而缩小；边界始终以拖动前
        # 的同一容器范围为准，松手或取消时再恢复容器原本的最小高度。
        self._original_group_min_height = group.minimumHeight()
        group.setMinimumHeight(max(group.minimumHeight(), group.height()))
        original_rect_by_widget = {
            id(item): QRect(item.geometry()) for item in self.rows
        }
        # 目标索引始终相对“开始拖动时”各卡片的中心计算。
        # 这样实时让位改变周围卡片位置后，不会反过来抖动目标索引；
        # 到达容器边界时的中心重合则用拖动方向做稳定的半开区间判断。
        self.other_slots = [
            (item, original_rect_by_widget[id(item)]) for item in self.others
        ]
        self._last_center = QPoint(self.original_geometry.center())
        self._dir_x = 0
        self._dir_y = 0
        self.left_bound = min(rect.left() for rect in rects)
        self.top_bound = min(rect.top() for rect in rects)
        self.right_bound = max(rect.right() + 1 for rect in rects)
        self.bottom_bound = max(rect.bottom() + 1 for rect in rects)

        pointer_in_group = group.mapFromGlobal(press_global)
        self.grab_offset = pointer_in_group - self.original_geometry.topLeft()

        self.placeholder = DragPlaceholder(
            group, radius=radius, height=self.height
        )
        self.layout.removeWidget(widget)
        self._arrange(self._items_at(self.original_index))
        self.layout.activate()

        selector = (
            f"QFrame#{widget.objectName()}"
            if widget.objectName()
            else "QFrame"
        )
        self.widget.setStyleSheet(
            self.original_style
            + f"\n{selector} {{ border: 2px solid #58a6ff; "
            + f"border-radius: {int(radius)}px; "
            + "background-color: palette(midlight); }"
        )
        self.widget.setGeometry(self.original_geometry)
        self.widget.show()
        self.widget.raise_()
        self.update(press_global)

    def _items_at(self, placeholder_index: int) -> list[QWidget]:
        items = list(self.others)
        items.insert(placeholder_index, self.placeholder)
        return items

    def _arrange(self, items: list[QWidget]) -> None:
        while self.layout.count():
            self.layout.takeAt(0)
        if isinstance(self.layout, QGridLayout):
            columns = max(1, int(self.columns or 1))
            for index, item in enumerate(items):
                self.layout.addWidget(item, index // columns, index % columns)
        else:
            for item in items:
                self.layout.addWidget(item)
        self.layout.activate()

    def _target_index(self, center: QPoint) -> int:
        if not isinstance(self.layout, QGridLayout):
            # 纵向列表只看卡片中心在 Y 轴上越过了哪些同区卡片中心。
            passed = 0
            tie_pass = self._dir_y > 0
            for _other, rect in self.other_slots:
                other_center = rect.center()
                if center.y() > other_center.y() or (
                    center.y() == other_center.y() and tie_pass
                ):
                    passed += 1
                elif other_center.y() > center.y():
                    break
            return passed

        # 网格按原始可见行分组：先看中心落在哪一行，再比较同行 X 中心。
        target = len(self.other_slots)
        start = 0
        tie_pass = self._dir_x > 0 or self._dir_y > 0
        while start < len(self.other_slots):
            row_top = self.other_slots[start][1].top()
            end = start + 1
            while (
                end < len(self.other_slots)
                and abs(self.other_slots[end][1].top() - row_top) <= 2
            ):
                end += 1
            row_rects = [self.other_slots[i][1] for i in range(start, end)]
            top = min(rect.top() for rect in row_rects)
            bottom = max(rect.bottom() for rect in row_rects)
            if center.y() < top:
                target = start
                break
            if center.y() <= bottom:
                passed = 0
                for index in range(start, end):
                    other_x = self.other_slots[index][1].center().x()
                    if center.x() > other_x or (
                        center.x() == other_x and tie_pass
                    ):
                        passed += 1
                    else:
                        break
                target = start + passed
                break
            start = end
        return target

    def update(self, global_pos: QPoint) -> int:
        if self.finished:
            return self.current_index
        self.last_global = QPoint(global_pos)
        pointer = self.group.mapFromGlobal(global_pos)
        raw_x = pointer.x() - self.grab_offset.x()
        raw_y = pointer.y() - self.grab_offset.y()

        max_x = max(self.left_bound, self.right_bound - self.width)
        max_y = max(self.top_bound, self.bottom_bound - self.height)
        if self.lock_x:
            x = self.original_geometry.x()
        else:
            x = max(self.left_bound, min(max_x, raw_x))
        y = max(self.top_bound, min(max_y, raw_y))

        self.widget.setGeometry(x, y, self.width, self.height)
        self.widget.raise_()
        center = QPoint(self.widget.geometry().center())
        dx = center.x() - self._last_center.x()
        dy = center.y() - self._last_center.y()
        if dx:
            self._dir_x = 1 if dx > 0 else -1
        if dy:
            self._dir_y = 1 if dy > 0 else -1
        self._last_center = center

        # 目标索引变化时把占位槽移过去，周围卡片在布局里立即让位。
        target = self._target_index(center)
        if target != self.current_index:
            self.current_index = target
            self._arrange(self._items_at(target))
            self.widget.raise_()
        return self.current_index

    def _restore_local(self, final_rows: list[QWidget]) -> None:
        self.finished = True
        self.group.setMinimumHeight(self._original_group_min_height)
        self.widget.setStyleSheet(self.original_style)
        if self.placeholder.parentWidget() is not None:
            self.placeholder.hide()
        self._arrange(final_rows)
        self.placeholder.deleteLater()
        self.widget.show()
        self.widget.updateGeometry()
        self.layout.activate()

    def cancel(self) -> None:
        if self.finished:
            return
        self._restore_local(list(self.rows))

    def finish(self, global_pos: QPoint) -> tuple[list[QWidget], bool]:
        if self.finished:
            return list(self.rows), False
        self.update(global_pos)
        final_rows = self._items_at(self.current_index)
        final_rows = [self.widget if item is self.placeholder else item for item in final_rows]
        changed = self.current_index != self.original_index
        self._restore_local(final_rows)
        return final_rows, changed


def scroll_near_vertical_edges(
    scroll_area: QScrollArea,
    global_pos: QPoint,
    *,
    edge_margin: int = 56,
    max_step: int = 14,
) -> int:
    """光标贴近滚动视口上/下边缘时，返回温和的纵向滚动增量并应用。"""
    bar = scroll_area.verticalScrollBar()
    if bar.maximum() <= bar.minimum():
        return 0
    viewport = scroll_area.viewport()
    y = viewport.mapFromGlobal(global_pos).y()
    height = viewport.height()
    if y < edge_margin:
        depth = min(edge_margin - y, edge_margin)
        delta = -max(4, round(max_step * depth / edge_margin))
    elif y > height - edge_margin:
        depth = min(y - (height - edge_margin), edge_margin)
        delta = max(4, round(max_step * depth / edge_margin))
    else:
        return 0
    old_value = bar.value()
    bar.setValue(old_value + delta)
    return bar.value() - old_value
