"""次目录页：卡片网格 / 横向列表、置顶分区、搬家与同分区手动排序。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QPalette,
)
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .dialogs import show_warning
from .image_widgets import (
    RoundedCoverLabel,
    cover_pixmap,
    inspect_dropped_image_urls,
    load_preview_pixmap,
)
from .reorder import (
    DragHandle,
    ReorderSession,
    scroll_near_vertical_edges,
)
from .widgets import ElidedLabel

THUMBNAIL_SIZE = QSize(112, 84)
GRID_MAX_COLUMNS = 4
GRID_SPACING = 18


def _make_pin_badge(pinned: bool) -> QLabel:
    badge = QLabel("置顶")
    badge.setObjectName("pinBadge")
    badge.setToolTip("这个次目录已置顶")
    badge.setVisible(pinned)
    return badge


def _thumbnail_pixmap(
    prompt: dict[str, Any], previews_dir: str | Path | None
) -> tuple[Any, str]:
    pixmap = load_preview_pixmap(prompt.get("preview_filename", ""), previews_dir)
    if pixmap is not None:
        return pixmap, ""
    placeholder = "预览缺失" if prompt.get("preview_filename") else "未配图"
    return None, placeholder


class PromptRow(QFrame):
    """横向列表行：左把手+缩略图，中标题+原文件名，右操作按钮组。"""

    def __init__(
        self,
        prompt: dict[str, Any],
        on_open: Any,
        on_edit: Any,
        on_delete: Any,
        on_move: Any,
        on_pin: Any,
        previews_dir: str | Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.prompt_id = int(prompt["id"])
        self.is_pinned = bool(int(prompt["is_pinned"]))
        self.setObjectName("promptRow")
        self.setMinimumHeight(106)
        self.setAutoFillBackground(True)
        palette = self.palette()
        palette.setColor(
            QPalette.ColorRole.Window,
            palette.color(QPalette.ColorRole.AlternateBase),
        )
        self.setPalette(palette)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 10, 14, 10)
        layout.setSpacing(10)

        self.handle = DragHandle(self)
        self.handle.setToolTip("按住 ⋮⋮ 在次目录的同一分区内拖动排序")

        self.thumbnail_label = QLabel()
        self.thumbnail_label.setObjectName("promptThumbnail")
        self.thumbnail_label.setFixedSize(THUMBNAIL_SIZE)
        self.thumbnail_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumbnail_label.setWordWrap(True)
        self.thumbnail_label.setFrameShape(QFrame.Shape.StyledPanel)
        self.thumbnail_label.setAutoFillBackground(True)
        thumbnail_palette = self.thumbnail_label.palette()
        thumbnail_palette.setColor(
            QPalette.ColorRole.Window,
            thumbnail_palette.color(QPalette.ColorRole.Base),
        )
        self.thumbnail_label.setPalette(thumbnail_palette)
        thumbnail_font = self.thumbnail_label.font()
        thumbnail_font.setPointSize(9)
        self.thumbnail_label.setFont(thumbnail_font)

        pixmap, placeholder = _thumbnail_pixmap(prompt, previews_dir)
        if pixmap is not None:
            self.thumbnail_label.setPixmap(
                cover_pixmap(
                    pixmap,
                    THUMBNAIL_SIZE,
                    self.thumbnail_label.devicePixelRatioF(),
                )
            )
            self.thumbnail_label.setToolTip(
                prompt.get("original_filename") or "例图缩略图"
            )
        else:
            self.thumbnail_label.setText(placeholder)
            self.thumbnail_label.setToolTip(
                "预览图文件缺失或无法读取"
                if prompt.get("preview_filename")
                else "这个次目录还没有设置例图"
            )

        middle = QVBoxLayout()
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(5)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(8)

        self.title_label = ElidedLabel(prompt["title"])
        title_font = self.title_label.font()
        title_font.setPointSize(12)
        self.title_label.setFont(title_font)
        self.pin_badge = _make_pin_badge(self.is_pinned)

        self.filename_label = ElidedLabel(
            prompt.get("original_filename") or "未设置原图"
        )
        self.filename_label.setObjectName("promptOriginalFilename")
        filename_font = self.filename_label.font()
        filename_font.setPointSizeF(9.5)
        self.filename_label.setFont(filename_font)

        title_row.addWidget(self.title_label, 1)
        title_row.addWidget(self.pin_badge, 0, Qt.AlignmentFlag.AlignTop)
        middle.addLayout(title_row)
        middle.addWidget(self.filename_label)
        middle.addStretch(1)

        self.open_button = QPushButton("进入")
        self.pin_button = QPushButton("取消置顶" if self.is_pinned else "置顶")
        self.move_button = QPushButton("搬家")
        self.edit_button = QPushButton("编辑")
        self.delete_button = QPushButton("删除")
        self.open_button.setToolTip("打开这条次目录的提示词详情")
        self.pin_button.setToolTip(
            "取消置顶后移到普通区末尾" if self.is_pinned else "置顶后移到置顶区末尾"
        )
        self.move_button.setToolTip("把这条次目录搬移到另一个主目录")
        self.edit_button.setToolTip("修改标题或更换例图")
        self.delete_button.setToolTip("彻底删除这条次目录")
        for button, width in (
            (self.open_button, 56),
            (self.pin_button, 84),
            (self.move_button, 56),
            (self.edit_button, 56),
            (self.delete_button, 56),
        ):
            button.setMinimumHeight(34)
            button.setMinimumWidth(width)

        self.open_button.clicked.connect(lambda: on_open(self.prompt_id))
        self.pin_button.clicked.connect(
            lambda: on_pin(self.prompt_id, not self.is_pinned)
        )
        self.move_button.clicked.connect(lambda: on_move(self.prompt_id))
        self.edit_button.clicked.connect(lambda: on_edit(self.prompt_id))
        self.delete_button.clicked.connect(lambda: on_delete(self.prompt_id))

        layout.addWidget(self.handle)
        layout.addWidget(self.thumbnail_label)
        layout.addLayout(middle, 1)
        layout.addWidget(self.open_button)
        layout.addWidget(self.pin_button)
        layout.addWidget(self.move_button)
        layout.addWidget(self.edit_button)
        layout.addWidget(self.delete_button)


class PromptCard(QFrame):
    """网格卡片：圆角缩略图 + 标题 + 置顶徽标 + 操作入口。"""

    def __init__(
        self,
        prompt: dict[str, Any],
        on_open: Any,
        on_edit: Any,
        on_delete: Any,
        on_move: Any,
        on_pin: Any,
        previews_dir: str | Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.prompt_id = int(prompt["id"])
        self.is_pinned = bool(int(prompt["is_pinned"]))
        self.setObjectName("promptCard")
        self.setMinimumWidth(220)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred,
        )
        self.setAutoFillBackground(True)
        palette = self.palette()
        palette.setColor(
            QPalette.ColorRole.Window,
            palette.color(QPalette.ColorRole.AlternateBase),
        )
        self.setPalette(palette)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(9)

        pixmap, placeholder = _thumbnail_pixmap(prompt, previews_dir)
        self.thumbnail_label = RoundedCoverLabel(
            pixmap,
            placeholder,
            self,
            radius=12.0,
            height=186,
        )
        self.thumbnail_label.clicked.connect(lambda: on_open(self.prompt_id))
        if pixmap is not None:
            self.thumbnail_label.setToolTip(
                f"点击进入详情 · {prompt.get('original_filename') or '例图'}"
            )
        else:
            self.thumbnail_label.setToolTip(
                "预览图文件缺失或无法读取"
                if prompt.get("preview_filename")
                else "点击进入详情（尚未配图）"
            )

        self.handle = DragHandle(self.thumbnail_label, overlay=True)
        self.handle.move(8, 8)
        self.handle.raise_()
        self.handle.setToolTip("按住 ⋮⋮ 在次目录的同一分区内拖动排序")

        title_row = QHBoxLayout()
        title_row.setContentsMargins(2, 0, 2, 0)
        title_row.setSpacing(8)
        self.title_label = ElidedLabel(prompt["title"])
        title_font = self.title_label.font()
        title_font.setPointSize(12)
        title_font.setBold(True)
        self.title_label.setFont(title_font)
        self.pin_badge = _make_pin_badge(self.is_pinned)
        title_row.addWidget(self.title_label, 1)
        title_row.addWidget(self.pin_badge, 0, Qt.AlignmentFlag.AlignTop)

        actions_row = QHBoxLayout()
        actions_row.setContentsMargins(2, 0, 2, 0)
        self.filename_label = ElidedLabel(prompt.get("original_filename") or "未设置原图")
        self.filename_label.setObjectName("promptOriginalFilename")
        filename_font = self.filename_label.font()
        filename_font.setPointSizeF(9.0)
        self.filename_label.setFont(filename_font)
        self.more_button = QPushButton("操作")
        self.more_button.setObjectName("promptMoreButton")
        self.more_button.setMinimumHeight(32)
        self.more_button.setMinimumWidth(68)
        self.more_button.setToolTip("进入详情、编辑、置顶、搬家或删除")
        self.more_button.clicked.connect(self._show_actions)
        actions_row.addWidget(self.filename_label, 1)
        actions_row.addWidget(self.more_button, 0)

        layout.addWidget(self.thumbnail_label)
        layout.addLayout(title_row)
        layout.addLayout(actions_row)

        self.menu = QMenu(self)
        self.open_action = self.menu.addAction("进入详情")
        self.edit_action = self.menu.addAction("编辑信息")
        self.pin_action = self.menu.addAction(
            "取消置顶" if self.is_pinned else "置顶"
        )
        self.move_action = self.menu.addAction("搬家")
        self.menu.addSeparator()
        self.delete_action = self.menu.addAction("删除")

        self.open_action.triggered.connect(lambda _checked=False: on_open(self.prompt_id))
        self.edit_action.triggered.connect(lambda _checked=False: on_edit(self.prompt_id))
        self.pin_action.triggered.connect(
            lambda _checked=False: on_pin(self.prompt_id, not self.is_pinned)
        )
        self.move_action.triggered.connect(lambda _checked=False: on_move(self.prompt_id))
        self.delete_action.triggered.connect(
            lambda _checked=False: on_delete(self.prompt_id)
        )

    def _show_actions(self) -> None:
        self.menu.popup(
            self.more_button.mapToGlobal(QPoint(0, self.more_button.height()))
        )


class SubView(QWidget):
    """当前主目录下的次目录：两种视图共享同一组数据和拖动排序规则。"""

    create_requested = Signal()
    open_requested = Signal(int)
    edit_requested = Signal(int)
    delete_requested = Signal(int)
    pin_requested = Signal(int, bool)
    move_requested = Signal(int)
    reorder_requested = Signal(int, bool, list)
    view_mode_change_requested = Signal(str)
    image_file_dropped = Signal(str)

    def __init__(
        self,
        previews_dir: str | Path | None = None,
        view_mode: str = "list",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.previews_dir = previews_dir
        self.view_mode = view_mode if view_mode in ("list", "grid") else "list"
        self.rows: list[QWidget] = []
        self._category: dict[str, Any] | None = None
        self._prompts: list[dict[str, Any]] = []
        self._groups: dict[bool, QWidget | None] = {True: None, False: None}
        self._group_rows: dict[bool, list[QWidget]] = {True: [], False: []}
        self._grid_layouts: dict[bool, QGridLayout | None] = {
            True: None,
            False: None,
        }
        self._columns = 3
        self._drag_session: ReorderSession | None = None
        self._drag_pinned: bool | None = None
        self._drop_active = False
        self.setAcceptDrops(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 28)
        root.setSpacing(16)

        header = QHBoxLayout()
        header.setSpacing(16)
        titles = QVBoxLayout()
        titles.setSpacing(4)

        self.heading = ElidedLabel("次目录")
        heading_font = self.heading.font()
        heading_font.setPointSize(20)
        heading_font.setBold(True)
        self.heading.setFont(heading_font)

        self.subtitle = QLabel("共 0 个次目录")
        self.subtitle.setObjectName("pageSubtitle")
        self.subtitle.setWordWrap(True)
        titles.addWidget(self.heading)
        titles.addWidget(self.subtitle)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.grid_button = QPushButton("卡片网格")
        self.grid_button.setObjectName("gridViewButton")
        self.grid_button.setCheckable(True)
        self.list_button = QPushButton("横向列表")
        self.list_button.setObjectName("listViewButton")
        self.list_button.setCheckable(True)
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_group.addButton(self.grid_button)
        self.mode_group.addButton(self.list_button)
        for button in (self.grid_button, self.list_button):
            button.setMinimumHeight(38)
            button.setMinimumWidth(88)
        self.grid_button.setToolTip("用卡片网格展示次目录")
        self.list_button.setToolTip("用横向列表展示次目录")
        self.grid_button.clicked.connect(lambda: self._request_mode("grid"))
        self.list_button.clicked.connect(lambda: self._request_mode("list"))

        self.new_button = QPushButton("+ 新建次目录")
        self.new_button.setObjectName("subNewButton")
        self.new_button.setMinimumHeight(40)
        self.new_button.setMinimumWidth(142)
        button_font = self.new_button.font()
        button_font.setBold(True)
        self.new_button.setFont(button_font)
        self.new_button.clicked.connect(self.create_requested.emit)

        actions.addWidget(self.grid_button)
        actions.addWidget(self.list_button)
        actions.addSpacing(6)
        actions.addWidget(self.new_button)
        header.addLayout(titles, 1)
        header.addLayout(actions)
        root.addLayout(header)

        self.scroll_area = QScrollArea()
        self.scroll_area.setObjectName("subScrollArea")
        self.scroll_area.setProperty("dropActive", False)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )

        self.container = QWidget()
        self.rows_layout = QVBoxLayout(self.container)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(12)
        self.scroll_area.setWidget(self.container)
        root.addWidget(self.scroll_area, 1)

        self._auto_scroll_timer = QTimer(self)
        self._auto_scroll_timer.setInterval(30)
        self._auto_scroll_timer.timeout.connect(self._auto_scroll_tick)
        self._sync_mode_buttons()
        self.refresh(None, [])

    @property
    def category_id(self) -> int | None:
        return int(self._category["id"]) if self._category is not None else None

    def _request_mode(self, mode: str) -> None:
        if mode not in ("list", "grid") or mode == self.view_mode:
            self._sync_mode_buttons()
            return
        self.view_mode_change_requested.emit(mode)

    def _sync_mode_buttons(self) -> None:
        self.grid_button.setChecked(self.view_mode == "grid")
        self.list_button.setChecked(self.view_mode == "list")

    def set_view_mode(self, mode: str) -> None:
        if mode not in ("list", "grid"):
            mode = "list"
        changed = mode != self.view_mode
        self.view_mode = mode
        self._sync_mode_buttons()
        if changed:
            self._render()

    def _clear_layout(self, layout: QVBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _clear_sections(self) -> None:
        self._auto_scroll_timer.stop()
        if self._drag_session is not None:
            self._drag_session.cancel()
        self._drag_session = None
        self._drag_pinned = None
        self._clear_layout(self.rows_layout)
        self.rows = []
        self._groups = {True: None, False: None}
        self._group_rows = {True: [], False: []}
        self._grid_layouts = {True: None, False: None}

    def _calculate_columns(self) -> int:
        available = self.scroll_area.viewport().width()
        if available < 200:
            available = max(1, self.width() - 64)
        return max(1, min(GRID_MAX_COLUMNS, available // 270))

    def _place_cards(
        self, layout: QGridLayout, cards: list[QWidget], columns: int
    ) -> None:
        while layout.count():
            layout.takeAt(0)
        for column in range(GRID_MAX_COLUMNS):
            layout.setColumnStretch(column, 0)
        for column in range(min(columns, GRID_MAX_COLUMNS)):
            layout.setColumnStretch(column, 1)
        for index, card in enumerate(cards):
            layout.addWidget(card, index // columns, index % columns)

    def _add_section(self, is_pinned: bool, title: str, prompts: list[dict]) -> None:
        if title:
            section_title = QLabel(title)
            title_font = section_title.font()
            title_font.setPointSize(11)
            title_font.setBold(True)
            section_title.setFont(title_font)
            self.rows_layout.addWidget(section_title)

        group = QWidget(self.container)
        group.setObjectName("pinnedPromptGroup" if is_pinned else "normalPromptGroup")
        callbacks = dict(
            on_open=self.open_requested.emit,
            on_edit=self.edit_requested.emit,
            on_delete=self.delete_requested.emit,
            on_move=self.move_requested.emit,
            on_pin=self.pin_requested.emit,
            previews_dir=self.previews_dir,
        )
        widgets: list[QWidget] = []
        if self.view_mode == "grid":
            layout = QGridLayout(group)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setHorizontalSpacing(GRID_SPACING)
            layout.setVerticalSpacing(GRID_SPACING)
            for prompt in prompts:
                card = PromptCard(prompt, **callbacks)
                widgets.append(card)
                self.rows.append(card)
            columns = self._calculate_columns()
            self._columns = columns
            self._place_cards(layout, widgets, columns)
            self._grid_layouts[is_pinned] = layout
        else:
            layout = QVBoxLayout(group)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(10)
            for prompt in prompts:
                row = PromptRow(prompt, **callbacks)
                widgets.append(row)
                self.rows.append(row)
                layout.addWidget(row)
            self._grid_layouts[is_pinned] = None

        for widget in widgets:
            widget.handle.drag_started.connect(
                lambda press_global, p=is_pinned, pid=widget.prompt_id: self._drag_started(
                    p, pid, press_global
                )
            )
            widget.handle.drag_moved.connect(self._drag_moved)
            widget.handle.drag_finished.connect(self._drag_finished)
            widget.handle.drag_cancelled.connect(self._drag_cancelled)

        self.rows_layout.addWidget(group)
        self._groups[is_pinned] = group
        self._group_rows[is_pinned] = widgets

    def refresh(
        self,
        category: dict[str, Any] | None,
        prompts: list[dict[str, Any]],
    ) -> None:
        self._category = dict(category) if category is not None else None
        self._prompts = [dict(prompt) for prompt in prompts]
        name = category["name"] if category is not None else "次目录"
        self.heading.setText(name)
        self.heading.setToolTip(name if category is not None else "")
        self.subtitle.setText(f"次目录 · 共 {len(prompts)} 个")
        self._render()

    def _render(self) -> None:
        self._clear_sections()
        if not self._prompts:
            self.empty_label = QLabel(
                "这个主目录里还没有次目录\n"
                "点击右上角「+ 新建次目录」，记下第一套服装的提示词。\n"
                "每条次目录都可以配一张例图，并保存一整段专属提示词。"
            )
            self.empty_label.setObjectName("subEmptyState")
            self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.empty_label.setWordWrap(True)
            self.empty_label.setMinimumHeight(220)
            self.rows_layout.addWidget(self.empty_label)
            self.rows_layout.addStretch(1)
            return

        pinned = [row for row in self._prompts if int(row["is_pinned"])]
        normal = [row for row in self._prompts if not int(row["is_pinned"])]
        if pinned:
            self._add_section(True, "置顶", pinned)
        if normal:
            self._add_section(False, "其他次目录" if pinned else "", normal)
        self.rows_layout.addStretch(1)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if (
            self.view_mode != "grid"
            or not self._prompts
            or self._drag_session is not None
        ):
            return
        columns = self._calculate_columns()
        if columns == self._columns:
            return
        self._columns = columns
        for is_pinned in (True, False):
            layout = self._grid_layouts.get(is_pinned)
            if layout is not None:
                self._place_cards(layout, self._group_rows[is_pinned], columns)

    # ---------- 跟手拖动：悬浮本体 + 虚线占位槽 + 实时让位；列表锁 X，网格双向但均 clamp ----------

    def _drag_started(
        self, is_pinned: bool, prompt_id: int, press_global: QPoint
    ) -> None:
        if self._drag_session is not None:
            return
        rows = self._group_rows.get(is_pinned, [])
        group = self._groups.get(is_pinned)
        if group is None or group.layout() is None:
            return
        source = next(
            (row for row in rows if int(row.prompt_id) == int(prompt_id)), None
        )
        if source is None:
            return
        is_grid = self.view_mode == "grid"
        self._drag_session = ReorderSession(
            widget=source,
            group=group,
            layout=group.layout(),
            rows=rows,
            press_global=press_global,
            id_getter=lambda row: int(row.prompt_id),
            columns=self._columns if is_grid else None,
            lock_x=not is_grid,
            radius=12.0 if is_grid else 8.0,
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
        category_id = self.category_id
        if changed and category_id is not None:
            self.reorder_requested.emit(
                category_id,
                pinned,
                [int(row.prompt_id) for row in final_rows],
            )

    def _drag_cancelled(self) -> None:
        session = self._drag_session
        self._auto_scroll_timer.stop()
        self._drag_session = None
        self._drag_pinned = None
        if session is not None:
            session.cancel()

    # ---------- 外部图片拖入新建（不干扰现有卡片排序拖拽） ----------

    def _set_drop_active(self, active: bool) -> None:
        if self._drop_active == active:
            return
        self._drop_active = active
        self.scroll_area.setProperty("dropActive", active)
        style = self.scroll_area.style()
        style.unpolish(self.scroll_area)
        style.polish(self.scroll_area)
        self.scroll_area.update()

    def _can_accept_external_drop(self) -> bool:
        return self._category is not None and self._drag_session is None

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if not self._can_accept_external_drop():
            self._set_drop_active(False)
            event.ignore()
            return
        check = inspect_dropped_image_urls(event.mimeData())
        if check.status == "ignore":
            self._set_drop_active(False)
            event.ignore()
            return
        self._set_drop_active(check.status == "ok")
        event.acceptProposedAction()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if not self._can_accept_external_drop():
            self._set_drop_active(False)
            event.ignore()
            return
        check = inspect_dropped_image_urls(event.mimeData())
        if check.status == "ignore":
            self._set_drop_active(False)
            event.ignore()
            return
        self._set_drop_active(check.status == "ok")
        event.acceptProposedAction()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self._set_drop_active(False)
        event.accept()

    def dropEvent(self, event: QDropEvent) -> None:
        self._set_drop_active(False)
        if not self._can_accept_external_drop():
            event.ignore()
            return
        check = inspect_dropped_image_urls(event.mimeData())
        if check.status == "ignore":
            event.ignore()
            return
        event.acceptProposedAction()
        # 延迟到当前 OLE 拖放返回后再发射信号/弹窗，避免阻塞 Windows 资源管理器。
        status = check.status
        dropped_path = check.path
        QTimer.singleShot(
            0,
            self,
            lambda s=status, p=dropped_path: self._handle_drop_result(s, p),
        )

    def _handle_drop_result(self, status: str, dropped_path: str) -> None:
        if not self._can_accept_external_drop():
            return
        if status == "ok":
            self.image_file_dropped.emit(dropped_path)
        elif status == "multiple":
            show_warning(
                self,
                "无法导入多张图片",
                "一次只支持拖入 1 张图片，请单张拖入。",
            )
        else:
            show_warning(
                self,
                "不支持的文件格式",
                "仅支持 PNG、JPG、JPEG、WEBP 或 BMP 图片文件。",
            )
