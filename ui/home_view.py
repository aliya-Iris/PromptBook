"""主目录页：置顶/普通分区、置顶操作与只在同一分区内生效的手动拖动排序。"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .reorder import (
    DragHandle,
    ReorderSession,
    scroll_near_vertical_edges,
)
from .widgets import ElidedLabel


class CategoryRow(QFrame):
    """一个主目录的纯文字行，含把手、置顶状态和操作按钮。"""

    def __init__(
        self,
        category: dict[str, Any],
        on_open: Any,
        on_edit: Any,
        on_delete: Any,
        on_pin: Any,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.category_id = int(category["id"])
        self.is_pinned = bool(int(category["is_pinned"]))
        self.setObjectName("categoryRow")
        self.setMinimumHeight(58)
        self.setAutoFillBackground(True)
        palette = self.palette()
        palette.setColor(
            QPalette.ColorRole.Window,
            palette.color(QPalette.ColorRole.AlternateBase),
        )
        self.setPalette(palette)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 14, 8)
        layout.setSpacing(10)

        self.handle = DragHandle(self)
        self.handle.setToolTip("按住 ⋮⋮ 在主目录的同一分区内拖动排序")

        self.name_label = ElidedLabel(category["name"])
        name_font = self.name_label.font()
        name_font.setPointSize(12)
        name_font.setBold(True)
        self.name_label.setFont(name_font)

        self.pin_badge = QLabel("置顶")
        self.pin_badge.setObjectName("pinBadge")
        self.pin_badge.setToolTip("这个主目录已置顶")
        self.pin_badge.setVisible(self.is_pinned)

        count = int(category.get("subdirectory_count", 0))
        self.count_label = QLabel(f"{count} 个次目录")
        self.count_label.setObjectName("subdirectoryCount")
        count_font = self.count_label.font()
        count_font.setPointSize(10)
        self.count_label.setFont(count_font)

        self.open_button = QPushButton("进入")
        self.pin_button = QPushButton("取消置顶" if self.is_pinned else "置顶")
        self.edit_button = QPushButton("编辑")
        self.delete_button = QPushButton("删除")
        self.open_button.setToolTip("打开这个主目录，查看其中的次目录")
        self.pin_button.setToolTip(
            "取消置顶后移到普通区末尾" if self.is_pinned else "置顶后移到置顶区末尾"
        )
        self.edit_button.setToolTip("修改这个主目录的名称")
        self.delete_button.setToolTip("彻底删除这个主目录")

        for button in (
            self.open_button,
            self.pin_button,
            self.edit_button,
            self.delete_button,
        ):
            button.setMinimumHeight(34)
            button.setMinimumWidth(64)
        self.pin_button.setMinimumWidth(86)

        self.open_button.clicked.connect(lambda: on_open(self.category_id))
        self.pin_button.clicked.connect(
            lambda: on_pin(self.category_id, not self.is_pinned)
        )
        self.edit_button.clicked.connect(lambda: on_edit(self.category_id))
        self.delete_button.clicked.connect(lambda: on_delete(self.category_id))

        layout.addWidget(self.handle)
        layout.addWidget(self.name_label, 1)
        layout.addWidget(self.pin_badge, 0)
        layout.addWidget(self.count_label, 0)
        layout.addSpacing(4)
        layout.addWidget(self.open_button)
        layout.addWidget(self.pin_button)
        layout.addWidget(self.edit_button)
        layout.addWidget(self.delete_button)


class HomeView(QWidget):
    """主目录列表页，只负责显示、拖动落点与把动作发给主窗口。"""

    create_requested = Signal()
    open_requested = Signal(int)
    edit_requested = Signal(int)
    delete_requested = Signal(int)
    pin_requested = Signal(int, bool)
    reorder_requested = Signal(bool, list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.rows: list[CategoryRow] = []
        self._groups: dict[bool, QWidget | None] = {True: None, False: None}
        self._group_rows: dict[bool, list[CategoryRow]] = {True: [], False: []}
        self._drag_session: ReorderSession | None = None
        self._drag_pinned: bool | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 28)
        root.setSpacing(16)

        header = QHBoxLayout()
        header.setSpacing(16)
        titles = QVBoxLayout()
        titles.setSpacing(4)

        self.heading = QLabel("主目录")
        heading_font = self.heading.font()
        heading_font.setPointSize(20)
        heading_font.setBold(True)
        self.heading.setFont(heading_font)

        self.subtitle = QLabel(
            "按服装大类整理提示词；按住条目左侧的拖动把手，可在置顶区或普通区内调整顺序。"
        )
        self.subtitle.setObjectName("pageSubtitle")
        self.subtitle.setWordWrap(True)

        titles.addWidget(self.heading)
        titles.addWidget(self.subtitle)

        self.new_button = QPushButton("+ 新建主目录")
        self.new_button.setObjectName("homeNewButton")
        self.new_button.setMinimumHeight(40)
        self.new_button.setMinimumWidth(150)
        button_font = self.new_button.font()
        button_font.setBold(True)
        self.new_button.setFont(button_font)
        self.new_button.clicked.connect(self.create_requested.emit)

        header.addLayout(titles, 1)
        header.addWidget(self.new_button, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(header)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )

        self.container = QWidget()
        self.rows_layout = QVBoxLayout(self.container)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(10)
        self.scroll_area.setWidget(self.container)
        root.addWidget(self.scroll_area, 1)

        self._auto_scroll_timer = QTimer(self)
        self._auto_scroll_timer.setInterval(30)
        self._auto_scroll_timer.timeout.connect(self._auto_scroll_tick)
        self.refresh([])

    @staticmethod
    def _clear_layout(layout: QVBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _add_section(self, is_pinned: bool, title: str, categories: list[dict]) -> None:
        section_title = QLabel(title)
        title_font = section_title.font()
        title_font.setPointSize(11)
        title_font.setBold(True)
        section_title.setFont(title_font)
        self.rows_layout.addWidget(section_title)

        group = QWidget(self.container)
        group.setObjectName("pinnedCategoryGroup" if is_pinned else "normalCategoryGroup")
        group_layout = QVBoxLayout(group)
        group_layout.setContentsMargins(0, 0, 0, 0)
        group_layout.setSpacing(10)

        rows: list[CategoryRow] = []
        for category in categories:
            row = CategoryRow(
                category,
                on_open=self.open_requested.emit,
                on_edit=self.edit_requested.emit,
                on_delete=self.delete_requested.emit,
                on_pin=self.pin_requested.emit,
            )
            row.handle.drag_started.connect(
                lambda press_global, p=is_pinned, cid=row.category_id: self._drag_started(
                    p, cid, press_global
                )
            )
            row.handle.drag_moved.connect(self._drag_moved)
            row.handle.drag_finished.connect(self._drag_finished)
            row.handle.drag_cancelled.connect(self._drag_cancelled)
            group_layout.addWidget(row)
            rows.append(row)
            self.rows.append(row)

        self.rows_layout.addWidget(group)
        self._groups[is_pinned] = group
        self._group_rows[is_pinned] = rows

    def refresh(self, categories: list[dict[str, Any]]) -> None:
        self._auto_scroll_timer.stop()
        if self._drag_session is not None:
            self._drag_session.cancel()
        self._drag_session = None
        self._drag_pinned = None
        self._clear_layout(self.rows_layout)
        self.rows = []
        self._groups = {True: None, False: None}
        self._group_rows = {True: [], False: []}
        if not categories:
            self.empty_label = QLabel(
                "还没有主目录\n"
                "点击右上角「+ 新建主目录」，创建第一个服装大类。\n"
                "整理好后，还能给每条次目录配上例图、写下一整段提示词。"
            )
            self.empty_label.setObjectName("homeEmptyState")
            self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.empty_label.setWordWrap(True)
            self.empty_label.setMinimumHeight(220)
            self.rows_layout.addWidget(self.empty_label)
            self.rows_layout.addStretch(1)
            return

        pinned = [row for row in categories if int(row["is_pinned"])]
        normal = [row for row in categories if not int(row["is_pinned"])]
        if pinned:
            self._add_section(True, "置顶", pinned)
        if normal:
            self._add_section(False, "其他主目录" if pinned else "主目录列表", normal)
        self.rows_layout.addStretch(1)

    # ---------- 跟手拖动：悬浮本体 + 虚线占位槽 + 实时让位，严格锁定 X 与分区边界 ----------

    def _drag_started(
        self, is_pinned: bool, category_id: int, press_global: QPoint
    ) -> None:
        if self._drag_session is not None:
            return
        rows = self._group_rows.get(is_pinned, [])
        group = self._groups.get(is_pinned)
        if group is None or group.layout() is None:
            return
        source = next(
            (row for row in rows if row.category_id == category_id), None
        )
        if source is None:
            return
        self._drag_session = ReorderSession(
            widget=source,
            group=group,
            layout=group.layout(),
            rows=rows,
            press_global=press_global,
            id_getter=lambda row: int(row.category_id),
            columns=None,
            lock_x=True,
            radius=8.0,
        )
        self._drag_pinned = is_pinned
        self._auto_scroll_timer.start()

    def _drag_moved(self, global_pos: QPoint) -> None:
        if self._drag_session is not None:
            self._drag_session.update(global_pos)

    def _auto_scroll_tick(self) -> None:
        session = self._drag_session
        if session is None:
            self._auto_scroll_timer.stop()
            return
        moved = scroll_near_vertical_edges(
            self.scroll_area, session.last_global
        )
        if moved:
            session.update(session.last_global)

    def _drag_finished(self, global_pos: QPoint) -> None:
        session = self._drag_session
        pinned = self._drag_pinned
        self._auto_scroll_timer.stop()
        self._drag_session = None
        self._drag_pinned = None
        if session is None or pinned is None:
            return
        final_rows, changed = session.finish(global_pos)
        self._group_rows[pinned] = final_rows
        self.rows = self._group_rows[True] + self._group_rows[False]
        if changed:
            self.reorder_requested.emit(
                pinned, [int(row.category_id) for row in final_rows]
            )

    def _drag_cancelled(self) -> None:
        session = self._drag_session
        self._auto_scroll_timer.stop()
        self._drag_session = None
        self._drag_pinned = None
        if session is not None:
            session.cancel()
