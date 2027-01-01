"""主窗口：顶部返回与面包屑、三页切换栈、增删改协调与未保存拦截。"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QCursor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from backup_utils import (
    BackupError,
    RestoreError,
    create_data_backup,
    default_backup_filename,
    inspect_backup_archive,
    restore_data_backup,
)
from database import Database
from image_utils import (
    ImageImportError,
    delete_preview,
    delete_previews,
    get_previews_dir,
    import_image,
    preview_path,
)
from .detail_view import DetailView
from .dialogs import (
    IMAGE_FILE_FILTER,
    PromptEditResult,
    ask_backup_unsaved_action,
    ask_for_name,
    ask_delete_category,
    ask_for_prompt,
    ask_move_target,
    ask_restore_unsaved_action,
    ask_unsaved_action,
    confirm_delete_prompt,
    confirm_restore_backup,
    show_info,
    show_warning,
)
from .home_view import HomeView
from .image_viewer import ImageViewerDialog
from .search_view import SearchView
from .sub_view import SubView
from .theme import (
    DEFAULT_THEME,
    apply_theme,
    normalize_theme,
    theme_toggle_text,
)

APP_TITLE = "喵鲸魔导书"
SEARCH_DEBOUNCE_MS = 150


class MainWindow(QMainWindow):
    def __init__(
        self,
        database: Database,
        parent: QWidget | None = None,
        *,
        previews_dir: str | Path | None = None,
    ) -> None:
        super().__init__(parent)
        self.db = database
        self.previews_dir = (
            Path(previews_dir) if previews_dir is not None else get_previews_dir()
        )
        self._image_viewer: ImageViewerDialog | None = None
        self._search_origin_widget: QWidget | None = None
        self._search_transition_guard = False
        self._search_debounce_timer = QTimer(self)
        self._search_debounce_timer.setSingleShot(True)
        self._search_debounce_timer.setInterval(SEARCH_DEBOUNCE_MS)
        self._search_debounce_timer.timeout.connect(self._apply_debounced_search)

        self._theme = normalize_theme(
            self.db.get_setting("theme", DEFAULT_THEME)
        )
        app = QApplication.instance()
        if app is not None:
            self._theme = apply_theme(app, self._theme)

        saved_mode = self.db.get_setting("sub_view_mode", "list") or "list"
        self._sub_view_mode = saved_mode if saved_mode in ("list", "grid") else "list"

        self._current_category_id: int | None = None
        self._current_category_name = ""
        self._current_prompt_id: int | None = None
        self._current_prompt_title = ""
        self._detail_prev_prompt_id: int | None = None
        self._detail_next_prompt_id: int | None = None

        self.setWindowTitle(APP_TITLE)
        self.setMinimumSize(900, 600)
        self.resize(1180, 760)
        self.start_maximized = self._restore_window_state()
        self.statusBar().setSizeGripEnabled(False)

        self._build_ui()
        self._connect_signals()
        self._show_home()

    # ---------- 界面搭建 ----------

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        navigation = QWidget()
        navigation.setObjectName("topNavigation")
        navigation.setMinimumHeight(56)
        navigation_layout = QHBoxLayout(navigation)
        navigation_layout.setContentsMargins(24, 10, 24, 8)
        navigation_layout.setSpacing(10)

        self.back_button = QPushButton("← 返回")
        self.back_button.setObjectName("backButton")
        self.back_button.setMinimumSize(88, 36)
        self.back_button.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.back_button.setToolTip("返回上一级")
        navigation_layout.addWidget(self.back_button)

        self.breadcrumb_host = QWidget()
        self.breadcrumb_layout = QHBoxLayout(self.breadcrumb_host)
        self.breadcrumb_layout.setContentsMargins(4, 0, 0, 0)
        self.breadcrumb_layout.setSpacing(4)
        navigation_layout.addWidget(self.breadcrumb_host, 1)

        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("globalSearchEdit")
        self.search_edit.setPlaceholderText("搜索主目录、次目录或原文件名…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setFixedWidth(280)
        self.search_edit.setMinimumHeight(36)
        self.search_edit.setToolTip(
            "只搜索主目录名、次目录标题和原图片文件名，不搜索提示词正文。"
        )
        navigation_layout.addWidget(
            self.search_edit, 0, Qt.AlignmentFlag.AlignVCenter
        )
        self.backup_menu_button = QPushButton("备份 ▾")
        self.backup_menu_button.setObjectName("backupButton")
        self.backup_menu_button.setMinimumHeight(36)
        self.backup_menu_button.setMinimumWidth(84)
        self.backup_menu_button.setCursor(
            QCursor(Qt.CursorShape.PointingHandCursor)
        )
        self.backup_menu_button.setToolTip("导出数据备份包或从备份包安全恢复")
        self.backup_menu = QMenu(self.backup_menu_button)
        self.backup_export_action = QAction("导出数据备份…", self.backup_menu)
        self.backup_restore_action = QAction("从备份包恢复…", self.backup_menu)
        self.backup_menu.addAction(self.backup_export_action)
        self.backup_menu.addAction(self.backup_restore_action)
        self.backup_menu_button.setMenu(self.backup_menu)
        navigation_layout.addWidget(
            self.backup_menu_button, 0, Qt.AlignmentFlag.AlignVCenter
        )
        self.theme_button = QPushButton(theme_toggle_text(self._theme))
        self.theme_button.setObjectName("themeToggleButton")
        self.theme_button.setMinimumHeight(36)
        self.theme_button.setMinimumWidth(88)
        self.theme_button.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        navigation_layout.addWidget(
            self.theme_button, 0, Qt.AlignmentFlag.AlignVCenter
        )
        self._update_theme_button()
        outer.addWidget(navigation)

        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFrameShadow(QFrame.Shadow.Sunken)
        outer.addWidget(separator)

        self.stack = QStackedWidget()
        self.home_view = HomeView()
        self.sub_view = SubView(self.previews_dir, view_mode=self._sub_view_mode)
        self.detail_view = DetailView(self.previews_dir)
        self.search_view = SearchView(self.previews_dir)
        self.stack.addWidget(self.home_view)
        self.stack.addWidget(self.sub_view)
        self.stack.addWidget(self.detail_view)
        self.stack.addWidget(self.search_view)
        outer.addWidget(self.stack, 1)

        self._search_escape_shortcut = QShortcut(
            QKeySequence(Qt.Key.Key_Escape), self
        )
        self._search_escape_shortcut.setContext(
            Qt.ShortcutContext.WindowShortcut
        )
        self._search_escape_shortcut.setEnabled(False)

    def _connect_signals(self) -> None:
        self.back_button.clicked.connect(self.go_back)
        self.home_view.create_requested.connect(self._create_category)
        self.home_view.open_requested.connect(self.open_category)
        self.home_view.edit_requested.connect(self._edit_category)
        self.home_view.delete_requested.connect(self._delete_category)
        self.home_view.pin_requested.connect(self._set_category_pinned)
        self.home_view.reorder_requested.connect(self._reorder_categories)
        self.sub_view.create_requested.connect(self._create_prompt)
        self.sub_view.open_requested.connect(self.open_prompt)
        self.sub_view.edit_requested.connect(self._edit_prompt)
        self.sub_view.delete_requested.connect(self._delete_prompt)
        self.sub_view.pin_requested.connect(self._set_prompt_pinned)
        self.sub_view.move_requested.connect(self._move_prompt_from_list)
        self.sub_view.reorder_requested.connect(self._reorder_prompts)
        self.sub_view.view_mode_change_requested.connect(self._set_sub_view_mode)
        self.sub_view.image_file_dropped.connect(
            self._create_prompt_from_dropped_image
        )
        self.detail_view.save_requested.connect(self._save_current_prompt)
        self.detail_view.edit_info_requested.connect(self._edit_current_prompt_info)
        self.detail_view.change_image_requested.connect(
            self._change_current_prompt_image
        )
        self.detail_view.image_file_dropped.connect(
            self._replace_current_prompt_image
        )
        self.detail_view.image_clicked.connect(self._open_image_viewer)
        self.detail_view.move_requested.connect(self._move_current_prompt)
        self.detail_view.previous_requested.connect(self.open_previous_prompt)
        self.detail_view.next_requested.connect(self.open_next_prompt)
        self.search_edit.textChanged.connect(self._on_search_text_changed)
        self.search_view.category_activated.connect(self.open_category)
        self.search_view.prompt_activated.connect(self.open_prompt)
        self._search_escape_shortcut.activated.connect(self._exit_search)
        self.backup_export_action.triggered.connect(self._backup_data)
        self.backup_restore_action.triggered.connect(self._restore_data)
        self.theme_button.clicked.connect(self._toggle_theme)

    # ---------- 主题与窗口状态 ----------

    def _restore_window_state(self) -> bool:
        """读取上次普通宽高与最大化标记；非法尺寸回退到 1180×760。"""
        try:
            saved_size = (self.db.get_setting("window_size", "") or "").strip()
            match = re.fullmatch(r"(\d{1,5})x(\d{1,5})", saved_size)
            if match:
                width = max(self.minimumWidth(), min(12000, int(match.group(1))))
                height = max(self.minimumHeight(), min(12000, int(match.group(2))))
                self.resize(width, height)
            return (self.db.get_setting("window_maximized", "0") or "0") == "1"
        except sqlite3.Error:
            return False

    def _save_window_state(self) -> None:
        """只在窗口真正关闭时写入；最大化时保存可恢复的普通尺寸。"""
        try:
            if self.isMaximized() or self.isFullScreen() or self.isMinimized():
                normal = self.normalGeometry()
            else:
                normal = self.geometry()
            if normal.width() < self.minimumWidth() or normal.height() < self.minimumHeight():
                normal = self.geometry()
            width = max(self.minimumWidth(), min(12000, normal.width()))
            height = max(self.minimumHeight(), min(12000, normal.height()))
            self.db.set_setting("window_size", f"{width}x{height}")
            self.db.set_setting("window_maximized", "1" if self.isMaximized() else "0")
        except sqlite3.Error:
            # 关闭阶段不因窗口状态写入失败阻断用户退出。
            pass

    def _update_theme_button(self) -> None:
        self.theme_button.setText(theme_toggle_text(self._theme))
        if self._theme == "dark":
            self.theme_button.setToolTip("当前为深色炭灰主题，点击切换到浅色日间主题")
            self.theme_button.setAccessibleName("切换到日间模式")
        else:
            self.theme_button.setToolTip("当前为浅色暖纸主题，点击切换到深色夜间主题")
            self.theme_button.setAccessibleName("切换到夜间模式")

    def _refresh_themed_views(self) -> None:
        """主题切换后只重建依赖调色板的列表视图，不重载详情编辑框。"""
        home_bar = self.home_view.scroll_area.verticalScrollBar()
        home_value = home_bar.value()
        self.home_view.refresh(self.db.list_categories())
        home_bar.setValue(home_value)

        if self.sub_view.category_id is not None:
            sub_bar = self.sub_view.scroll_area.verticalScrollBar()
            sub_value = sub_bar.value()
            self.sub_view.refresh(self.sub_view._category, self.sub_view._prompts)
            sub_bar.setValue(sub_value)

        if self.current_page == "search" and self.search_view.query:
            self.search_view.set_results(
                self.search_view.query,
                self.search_view.categories,
                self.search_view.prompts,
            )

    def _set_theme(
        self, theme: str, *, persist: bool = True, refresh_views: bool = True
    ) -> str:
        normalized = normalize_theme(theme)
        app = QApplication.instance()
        if app is not None:
            self._theme = apply_theme(app, normalized)
        else:
            self._theme = normalized
        self._update_theme_button()
        if refresh_views:
            self._refresh_themed_views()
        if persist:
            try:
                self.db.set_setting("theme", self._theme)
            except sqlite3.Error as exc:
                show_warning(
                    self,
                    "主题设置未保存",
                    f"主题已经切换，但未能写入设置：\n{exc}",
                )
        return self._theme

    def _toggle_theme(self) -> None:
        self._set_theme("light" if self._theme == "dark" else "dark")

    # ---------- 面包屑与切换 ----------

    @property
    def current_page(self) -> str:
        current = self.stack.currentWidget()
        if current is self.search_view:
            return "search"
        if current is self.sub_view:
            return "sub"
        if current is self.detail_view:
            return "detail"
        return "home"

    @staticmethod
    def _clear_layout(layout: Any) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _elided(self, text: str, max_width: int = 120) -> str:
        return self.fontMetrics().elidedText(
            text, Qt.TextElideMode.ElideRight, max_width
        )

    def _crumb_button(self, text: str, slot: Callable[[], object]) -> QPushButton:
        button = QPushButton(self._elided(text))
        button.setObjectName("breadcrumbLink")
        button.setFlat(True)
        button.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        button.setToolTip(text)
        button.clicked.connect(slot)
        return button

    def _crumb_label(self, text: str, current: bool = True) -> QLabel:
        label = QLabel(self._elided(text))
        label.setToolTip(text)
        if current:
            font = label.font()
            font.setBold(True)
            label.setFont(font)
        return label

    @staticmethod
    def _crumb_separator() -> QLabel:
        return QLabel("/")

    def _update_navigation(self) -> None:
        self._clear_layout(self.breadcrumb_layout)
        page = self.current_page
        self.back_button.setEnabled(page != "home")

        if page == "home":
            self.breadcrumb_layout.addWidget(self._crumb_label("主目录"))
            self.breadcrumb_layout.addStretch(1)
            return

        if page == "search":
            self.breadcrumb_layout.addWidget(
                self._crumb_button("主目录", self.go_home)
            )
            self.breadcrumb_layout.addWidget(self._crumb_separator())
            self.breadcrumb_layout.addWidget(self._crumb_label("搜索结果"))
            self.breadcrumb_layout.addStretch(1)
            return

        self.breadcrumb_layout.addWidget(
            self._crumb_button("主目录", self.go_home)
        )
        self.breadcrumb_layout.addWidget(self._crumb_separator())

        if page == "sub":
            self.breadcrumb_layout.addWidget(
                self._crumb_label(self._current_category_name)
            )
            self.breadcrumb_layout.addStretch(1)
            return

        category_id = self._current_category_id

        def return_to_category() -> None:
            if category_id is not None:
                self.open_category(category_id)

        self.breadcrumb_layout.addWidget(
            self._crumb_button(self._current_category_name, return_to_category)
        )
        self.breadcrumb_layout.addWidget(self._crumb_separator())
        self.breadcrumb_layout.addWidget(
            self._crumb_label(self._current_prompt_title)
        )
        self.breadcrumb_layout.addStretch(1)

    def _show_home(self) -> None:
        """直接回主目录页；仅用于无需未保存检查的内部刷新。"""
        if self.current_page == "search":
            self._deactivate_search()
            self.search_view.clear_results()
        elif self.search_edit.text():
            self._set_search_text_silently("")
        self._current_category_id = None
        self._current_category_name = ""
        self._current_prompt_id = None
        self._current_prompt_title = ""
        self.home_view.refresh(self.db.list_categories())
        self.stack.setCurrentWidget(self.home_view)
        self._update_navigation()

    def _load_sub_page(self, category_id: int) -> bool:
        """直接加载并显示次目录页；调用前必须已处理未保存改动。"""
        category = self.db.get_category(category_id)
        if category is None:
            show_warning(self, "主目录不存在", "这个主目录可能已经被删除，已返回主目录页。")
            self._show_home()
            return False
        prompts = self.db.list_prompts(category_id)
        self._current_category_id = int(category["id"])
        self._current_category_name = category["name"]
        self._current_prompt_id = None
        self._current_prompt_title = ""
        self.sub_view.refresh(category, prompts)
        self.stack.setCurrentWidget(self.sub_view)
        self._update_navigation()
        return True

    def go_home(self) -> bool:
        if self.current_page == "search":
            self._prepare_search_result_navigation()
        if not self._confirm_leave_detail():
            return False
        self._show_home()
        return True

    def go_back(self) -> bool:
        page = self.current_page
        if page == "search":
            return self._exit_search()
        if page == "detail" and self._current_category_id is not None:
            return self.open_category(self._current_category_id)
        if page == "sub":
            return self.go_home()
        return True

    def open_category(self, category_id: int) -> bool:
        if self.current_page == "search":
            self._prepare_search_result_navigation()
        if not self._confirm_leave_detail():
            return False
        return self._load_sub_page(category_id)

    def open_prompt(self, prompt_id: int) -> bool:
        if self.current_page == "search":
            self._prepare_search_result_navigation()
        if not self._confirm_leave_detail():
            return False
        prompt = self.db.get_prompt(prompt_id)
        if prompt is None:
            show_warning(self, "次目录不存在", "这条次目录可能已经被删除。")
            if self._current_category_id is not None:
                self._load_sub_page(self._current_category_id)
            else:
                self._show_home()
            return False
        category = self.db.get_category(prompt["category_id"])
        if category is None:
            show_warning(self, "主目录不存在", "这条次目录所属的主目录可能已经被删除。")
            self._show_home()
            return False

        self._current_category_id = int(category["id"])
        self._current_category_name = category["name"]
        self._current_prompt_id = int(prompt["id"])
        self._current_prompt_title = prompt["title"]
        self.detail_view.load_prompt(prompt)
        self._refresh_detail_navigation()
        self.stack.setCurrentWidget(self.detail_view)
        self._update_navigation()
        return True

    def _refresh_detail_navigation(self) -> None:
        """按当前所属主目录的实时顺序更新上一条 / 下一条导航状态。"""
        if self._current_category_id is None or self._current_prompt_id is None:
            self._detail_prev_prompt_id = None
            self._detail_next_prompt_id = None
            self.detail_view.set_navigation_state(
                index=None, total=0, has_previous=False, has_next=False
            )
            return
        ordered = self.db.list_prompts(self._current_category_id)
        ids = [int(row["id"]) for row in ordered]
        if self._current_prompt_id not in ids:
            self._detail_prev_prompt_id = None
            self._detail_next_prompt_id = None
            self.detail_view.set_navigation_state(
                index=None, total=len(ids), has_previous=False, has_next=False
            )
            return
        pos = ids.index(self._current_prompt_id)
        self._detail_prev_prompt_id = ids[pos - 1] if pos > 0 else None
        self._detail_next_prompt_id = (
            ids[pos + 1] if pos + 1 < len(ids) else None
        )
        self.detail_view.set_navigation_state(
            index=pos + 1,
            total=len(ids),
            has_previous=self._detail_prev_prompt_id is not None,
            has_next=self._detail_next_prompt_id is not None,
        )

    def open_previous_prompt(self) -> bool:
        if self.current_page != "detail" or self._detail_prev_prompt_id is None:
            return False
        return self.open_prompt(self._detail_prev_prompt_id)

    def open_next_prompt(self) -> bool:
        if self.current_page != "detail" or self._detail_next_prompt_id is None:
            return False
        return self.open_prompt(self._detail_next_prompt_id)

    # ---------- 全局搜索：只切换结果页，不改写任何用户数据 ----------

    def _set_search_text_silently(self, text: str) -> None:
        self.search_edit.blockSignals(True)
        self.search_edit.setText(text)
        self.search_edit.blockSignals(False)

    def _deactivate_search(self) -> None:
        self._search_debounce_timer.stop()
        self._search_origin_widget = None
        self._search_escape_shortcut.setEnabled(False)
        self._set_search_text_silently("")

    def _exit_search(self) -> bool:
        """清空/Esc/返回：回到发起搜索前的页面，保留其原本状态。"""
        if self.current_page != "search":
            return False
        origin = self._search_origin_widget or self.home_view
        self._deactivate_search()
        self.search_view.clear_results()
        self.stack.setCurrentWidget(origin)
        self._update_navigation()
        return True

    def _prepare_search_result_navigation(self) -> None:
        """点击结果前先退出搜索态，再让常规导航加载目标页面。"""
        if self.current_page != "search":
            return
        self._deactivate_search()
        self.search_view.clear_results()

    def _on_search_text_changed(self, text: str) -> None:
        if self._search_transition_guard:
            return
        query = text.strip()
        if self.current_page == "search":
            if not query:
                self._search_debounce_timer.stop()
                self._exit_search()
                return
            self._search_debounce_timer.start()
            return

        if not query:
            return
        # 从有未保存正文的详情页开始搜索也算离开详情，必须先走保存拦截。
        # 一次输入事件只询问一次；弹窗期间的重入事件直接忽略。
        self._search_transition_guard = True
        try:
            can_leave = self._confirm_leave_detail()
        finally:
            self._search_transition_guard = False
        if not can_leave:
            self._set_search_text_silently("")
            return

        origin = self.stack.currentWidget()
        results = self.db.search(query)
        self._search_origin_widget = origin
        self._search_escape_shortcut.setEnabled(True)
        self.search_view.set_results(
            query, results["categories"], results["prompts"]
        )
        self.stack.setCurrentWidget(self.search_view)
        self._update_navigation()

    def _apply_debounced_search(self) -> None:
        if self.current_page != "search":
            return
        query = self.search_edit.text().strip()
        if not query:
            self._exit_search()
            return
        results = self.db.search(query)
        self.search_view.set_results(
            query, results["categories"], results["prompts"]
        )

    # ---------- 未保存检测 ----------

    def _confirm_leave_detail(self) -> bool:
        """任何离开详情页的路径都先经过这里：保存 / 不保存 / 取消。"""
        if self.stack.currentWidget() is not self.detail_view:
            return True
        if not self.detail_view.has_unsaved_changes():
            return True

        action = ask_unsaved_action(self, self._current_prompt_title)
        if action == "save":
            return self._save_current_prompt()
        if action == "discard":
            self.detail_view.discard_changes()
            return True
        return False

    def _save_current_prompt(self) -> bool:
        """手动保存当前行的 prompt_text；数据库成功后才更新基线。"""
        if self._current_prompt_id is None:
            return False
        if self.stack.currentWidget() is not self.detail_view:
            return False

        text = self.detail_view.prompt_text()
        try:
            updated = self.db.update_prompt_text(self._current_prompt_id, text)
        except sqlite3.Error as exc:
            show_warning(self, "保存失败", f"写入数据库失败，修改仍保留在编辑框中。\n{exc}")
            return False
        if not updated:
            show_warning(
                self,
                "保存失败",
                "这条次目录可能已经被删除，修改没有写入，仍保留在编辑框中。",
            )
            return False

        self.detail_view.mark_saved(text)
        return True

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._confirm_leave_detail():
            self._search_debounce_timer.stop()
            self._save_window_state()
            event.accept()
        else:
            event.ignore()

    # ---------- 主目录增删改 ----------

    def _create_category(self) -> None:
        initial = ""
        while True:
            name = ask_for_name(self, "新建主目录", "主目录名称：", initial)
            if name is None:
                return
            try:
                self.db.create_category(name)
            except ValueError as exc:
                show_warning(self, "无法新建主目录", str(exc))
                initial = name
                continue
            except sqlite3.IntegrityError:
                clean_name = name.strip()
                show_warning(
                    self,
                    "主目录名称重复",
                    f"已经存在名为「{clean_name}」的主目录，请换一个名称。",
                )
                initial = name
                continue
            except sqlite3.Error as exc:
                show_warning(self, "新建失败", f"写入数据库失败：\n{exc}")
                return
            self._show_home()
            return

    def _edit_category(self, category_id: int) -> None:
        category = self.db.get_category(category_id)
        if category is None:
            show_warning(self, "主目录不存在", "这个主目录可能已经被删除。")
            self._show_home()
            return

        original_name = category["name"]
        initial = original_name
        while True:
            new_name = ask_for_name(
                self, "编辑主目录", "新的主目录名称：", initial
            )
            if new_name is None:
                return
            try:
                if new_name.strip() == original_name:
                    return
                updated = self.db.rename_category(category_id, new_name)
            except ValueError as exc:
                show_warning(self, "无法修改主目录", str(exc))
                initial = new_name
                continue
            except sqlite3.IntegrityError:
                show_warning(
                    self,
                    "主目录名称重复",
                    f"已经存在名为「{new_name.strip()}」的主目录，请换一个名称。",
                )
                initial = new_name
                continue
            except sqlite3.Error as exc:
                show_warning(self, "修改失败", f"写入数据库失败：\n{exc}")
                return
            if not updated:
                show_warning(self, "修改失败", "这个主目录可能已经被删除。")
            self._show_home()
            return

    def _delete_category(self, category_id: int) -> None:
        category = self.db.get_category(category_id)
        if category is None:
            show_warning(self, "主目录不存在", "这个主目录可能已经被删除。")
            self._show_home()
            return
        count = int(category["subdirectory_count"])
        other_categories = [
            row for row in self.db.list_categories() if int(row["id"]) != int(category_id)
        ]
        decision = ask_delete_category(
            self, category["name"], count, other_categories
        )
        if decision.action == "cancel":
            return
        try:
            if decision.action == "migrate":
                target_id = decision.target_category_id
                if target_id is None:
                    show_warning(self, "删除失败", "还没有选择要迁移到的目标主目录。")
                    return
                migrated = self.db.migrate_prompts_and_delete_category(
                    category_id, target_id
                )
                if not migrated:
                    show_warning(self, "删除失败", "这个主目录可能已经被删除。")
                else:
                    target = self.db.get_category(target_id)
                    self.statusBar().showMessage(
                        f"已迁移 {count} 条次目录至「{target['name'] if target else '目标主目录'}」并删除原主目录",
                        5000,
                    )
            else:
                report = self.db.delete_category(category_id)
                self._cleanup_deleted_previews(report.preview_filenames)
        except (ValueError, sqlite3.Error) as exc:
            show_warning(self, "删除失败", f"操作未完成，原有数据未被删除：\n{exc}")
            self._show_home()
            return
        self._show_home()

    def _set_category_pinned(self, category_id: int, pinned: bool) -> None:
        try:
            self.db.set_category_pinned(category_id, pinned)
        except sqlite3.Error as exc:
            show_warning(self, "操作失败", f"更新置顶状态失败：\n{exc}")
        self._show_home()

    def _reorder_categories(self, pinned: bool, ordered_ids: list[int]) -> None:
        try:
            self.db.reorder_categories(pinned, ordered_ids)
        except (ValueError, sqlite3.Error) as exc:
            show_warning(self, "排序失败", f"主目录顺序没有保存：\n{exc}")
        self._show_home()

    # ---------- 次目录增删改 ----------

    def _cleanup_deleted_previews(self, filenames: tuple[str, ...]) -> bool:
        failed = delete_previews(filenames, self.previews_dir)
        if failed:
            show_warning(
                self,
                "预览图清理失败",
                "数据库记录已经删除，但以下预览图文件未能从硬盘清理：\n"
                + "\n".join(failed),
            )
            return False
        return True

    def _discard_new_preview(self, new_image: tuple[str, str, str] | None) -> None:
        if new_image is not None:
            delete_preview(new_image[0], self.previews_dir)

    def _cleanup_replaced_preview(
        self, old_preview: str, new_preview: str
    ) -> None:
        """只有数据库确认使用新预览之后，才允许清理旧预览文件。"""
        if not old_preview or old_preview == new_preview:
            return
        if not delete_preview(old_preview, self.previews_dir):
            show_warning(
                self,
                "旧预览图清理失败",
                "新图片已经写入数据库，但旧预览图未能从硬盘清理：\n"
                + old_preview,
            )

    def _save_new_prompt_result(
        self, category_id: int, result: PromptEditResult
    ) -> bool:
        new_image = result.new_image
        preview_filename, original_path, original_filename = (
            new_image if new_image is not None else ("", "", "")
        )
        try:
            self.db.create_prompt(
                category_id,
                result.title,
                preview_filename,
                original_path,
                original_filename,
            )
        except (ValueError, TypeError) as exc:
            self._discard_new_preview(new_image)
            show_warning(self, "无法新建次目录", str(exc))
            return False
        except sqlite3.IntegrityError:
            self._discard_new_preview(new_image)
            show_warning(
                self, "新建失败", "所属主目录可能已经被删除，已返回主目录页。"
            )
            self._show_home()
            return False
        except sqlite3.Error as exc:
            self._discard_new_preview(new_image)
            show_warning(
                self, "新建失败", f"写入数据库失败，新预览图已回滚：\n{exc}"
            )
            return False
        self._load_sub_page(category_id)
        return True

    def _create_prompt(self) -> None:
        category_id = self._current_category_id
        if category_id is None:
            return

        result = ask_for_prompt(
            self,
            mode="create",
            previews_dir=self.previews_dir,
        )
        if result is None:
            return
        self._save_new_prompt_result(category_id, result)

    def _create_prompt_from_dropped_image(self, source_path: str) -> bool:
        if self.current_page != "sub" or self._current_category_id is None:
            return False
        category_id = self._current_category_id
        try:
            new_image = import_image(source_path, self.previews_dir)
        except ImageImportError as exc:
            show_warning(self, "图片无法使用", str(exc))
            return False

        default_title = Path(source_path).stem.strip()
        result = ask_for_prompt(
            self,
            mode="create",
            previews_dir=self.previews_dir,
            initial_title=default_title,
            initial_pending_image=new_image,
        )
        if result is None:
            return False
        return self._save_new_prompt_result(category_id, result)

    def _edit_prompt(self, prompt_id: int) -> None:
        prompt = self.db.get_prompt(prompt_id)
        if prompt is None:
            show_warning(self, "次目录不存在", "这条次目录可能已经被删除。")
            if self._current_category_id is not None:
                self._load_sub_page(self._current_category_id)
            else:
                self._show_home()
            return

        category_id = int(prompt["category_id"])
        result = ask_for_prompt(
            self,
            mode="edit",
            previews_dir=self.previews_dir,
            initial_title=prompt["title"],
            current_preview=prompt.get("preview_filename") or "",
            current_original_path=prompt.get("original_path") or "",
            current_original_filename=prompt.get("original_filename") or "",
        )
        if result is None:
            return

        new_image = result.new_image
        if new_image is None and result.title == prompt["title"]:
            return

        old_preview = prompt.get("preview_filename") or ""
        try:
            if new_image is not None:
                updated = self.db.update_prompt_info(
                    prompt_id,
                    title=result.title,
                    preview_filename=new_image[0],
                    original_path=new_image[1],
                    original_filename=new_image[2],
                )
            else:
                updated = self.db.update_prompt_info(prompt_id, title=result.title)
        except (ValueError, TypeError, sqlite3.Error) as exc:
            self._discard_new_preview(new_image)
            show_warning(
                self,
                "修改失败",
                f"写入数据库失败，原记录保持不变：\n{exc}",
            )
            return
        if not updated:
            self._discard_new_preview(new_image)
            show_warning(self, "修改失败", "这条次目录可能已经被删除。")
            self._load_sub_page(category_id)
            return
        if new_image is not None:
            self._cleanup_replaced_preview(old_preview, new_image[0])
        self._load_sub_page(category_id)

    def _delete_prompt(self, prompt_id: int) -> None:
        prompt = self.db.get_prompt(prompt_id)
        if prompt is None:
            show_warning(self, "次目录不存在", "这条次目录可能已经被删除。")
            if self._current_category_id is not None:
                self._load_sub_page(self._current_category_id)
            else:
                self._show_home()
            return
        if not confirm_delete_prompt(self, prompt["title"]):
            return
        try:
            report = self.db.delete_prompt(prompt_id)
        except sqlite3.Error as exc:
            show_warning(self, "删除失败", f"写入数据库失败：\n{exc}")
            return
        self._cleanup_deleted_previews(report.preview_filenames)
        if self._current_category_id is not None:
            self._load_sub_page(self._current_category_id)
        else:
            self._show_home()

    # ---------- 次目录置顶 / 重排 / 视图模式 ----------

    def _set_prompt_pinned(self, prompt_id: int, pinned: bool) -> None:
        if self._current_category_id is None:
            return
        try:
            self.db.set_prompt_pinned(prompt_id, pinned)
        except sqlite3.Error as exc:
            show_warning(self, "操作失败", f"更新置顶状态失败：\n{exc}")
        self._load_sub_page(self._current_category_id)

    def _reorder_prompts(
        self,
        category_id: int,
        pinned: bool,
        ordered_ids: list[int],
    ) -> None:
        try:
            self.db.reorder_prompts(category_id, pinned, ordered_ids)
        except (ValueError, sqlite3.Error) as exc:
            show_warning(self, "排序失败", f"次目录顺序没有保存：\n{exc}")
        if self._current_category_id is not None:
            self._load_sub_page(self._current_category_id)

    def _set_sub_view_mode(self, mode: str) -> None:
        if mode not in ("list", "grid"):
            return
        try:
            self.db.set_setting("sub_view_mode", mode)
        except sqlite3.Error as exc:
            show_warning(self, "切换失败", f"视图模式没有保存：\n{exc}")
            self.sub_view.set_view_mode(self._sub_view_mode)
            return
        self._sub_view_mode = mode
        self.sub_view.set_view_mode(mode)

    def _move_prompt_from_list(self, prompt_id: int) -> bool:
        if self.current_page != "sub" or self._current_category_id is None:
            return False
        prompt = self.db.get_prompt(prompt_id)
        if prompt is None:
            show_warning(self, "次目录不存在", "这条次目录可能已经被删除。")
            self._load_sub_page(self._current_category_id)
            return False
        source_category_id = int(prompt["category_id"])
        targets = [
            row
            for row in self.db.list_categories()
            if int(row["id"]) != source_category_id
        ]
        if not targets:
            show_warning(
                self,
                "无法搬家",
                "还没有其他主目录。请先新建一个主目录，再回来搬家。",
            )
            return False
        target_id = ask_move_target(self, prompt["title"], targets)
        if target_id is None:
            return False
        target = self.db.get_category(target_id)
        if target is None:
            show_warning(self, "搬家失败", "目标主目录可能已经被删除。")
            return False
        try:
            moved = self.db.move_prompt(prompt_id, target_id)
        except (ValueError, sqlite3.Error) as exc:
            show_warning(self, "搬家失败", f"没有搬移，原记录保持不变：\n{exc}")
            return False
        if not moved:
            show_warning(self, "搬家失败", "这条次目录可能已经被删除。")
            self._load_sub_page(source_category_id)
            return False
        self.home_view.refresh(self.db.list_categories())
        self._load_sub_page(source_category_id)
        self.statusBar().showMessage(f"已搬移至「{target['name']}」", 5000)
        return True

    # ---------- 详情页搬家：留在当前页，只更新所属关系与轻量提示 ----------

    def _move_current_prompt(self) -> bool:
        if self.current_page != "detail" or self._current_prompt_id is None:
            return False
        prompt_id = self._current_prompt_id
        prompt = self.db.get_prompt(prompt_id)
        if prompt is None:
            show_warning(self, "次目录不存在", "这条次目录可能已经被删除。")
            return False
        current_category_id = int(prompt["category_id"])
        targets = [
            row
            for row in self.db.list_categories()
            if int(row["id"]) != current_category_id
        ]
        if not targets:
            show_warning(
                self,
                "无法搬家",
                "还没有其他主目录。请先新建一个主目录，再回来搬家。",
            )
            return False
        target_id = ask_move_target(
            self, self._current_prompt_title or prompt["title"], targets
        )
        if target_id is None:
            return False
        target = self.db.get_category(target_id)
        if target is None:
            show_warning(self, "搬家失败", "目标主目录可能已经被删除。")
            return False
        try:
            moved = self.db.move_prompt(prompt_id, target_id)
        except (ValueError, sqlite3.Error) as exc:
            show_warning(self, "搬家失败", f"没有搬移，原记录保持不变：\n{exc}")
            return False
        if not moved:
            show_warning(self, "搬家失败", "这条次目录可能已经被删除。")
            return False

        # 不调用 detail_view.load_prompt，编辑框、光标与保存基线完全不动。
        self._current_category_id = int(target["id"])
        self._current_category_name = target["name"]
        self.home_view.refresh(self.db.list_categories())
        self._refresh_detail_navigation()
        self._update_navigation()
        self.statusBar().showMessage(f"已搬移至「{target['name']}」", 5000)
        return True

    # ---------- 详情页标题 / 例图快捷操作 ----------

    def _edit_current_prompt_info(self) -> None:
        """编辑当前详情记录；只局部刷新标题/图片，不覆盖未保存的正文。"""
        if self.current_page != "detail" or self._current_prompt_id is None:
            return
        prompt_id = self._current_prompt_id
        prompt = self.db.get_prompt(prompt_id)
        if prompt is None:
            show_warning(self, "次目录不存在", "这条次目录可能已经被删除。")
            return

        result = ask_for_prompt(
            self,
            mode="edit",
            previews_dir=self.previews_dir,
            initial_title=prompt["title"],
            current_preview=prompt.get("preview_filename") or "",
            current_original_path=prompt.get("original_path") or "",
            current_original_filename=prompt.get("original_filename") or "",
        )
        if result is None:
            return

        new_image = result.new_image
        if new_image is None and result.title == prompt["title"]:
            return

        old_preview = prompt.get("preview_filename") or ""
        try:
            if new_image is not None:
                updated = self.db.update_prompt_info(
                    prompt_id,
                    title=result.title,
                    preview_filename=new_image[0],
                    original_path=new_image[1],
                    original_filename=new_image[2],
                )
            else:
                updated = self.db.update_prompt_info(prompt_id, title=result.title)
        except (ValueError, TypeError, sqlite3.Error) as exc:
            self._discard_new_preview(new_image)
            show_warning(
                self,
                "修改失败",
                f"写入数据库失败，原有标题、图片和编辑框内容都保持不变：\n{exc}",
            )
            return
        if not updated:
            self._discard_new_preview(new_image)
            show_warning(self, "修改失败", "这条次目录可能已经被删除。")
            return

        if new_image is not None:
            self.detail_view.update_prompt_info(
                title=result.title,
                preview_filename=new_image[0],
                original_path=new_image[1],
                original_filename=new_image[2],
            )
        else:
            self.detail_view.update_prompt_info(title=result.title)
        self._current_prompt_title = result.title
        self._update_navigation()
        if new_image is not None:
            self._cleanup_replaced_preview(old_preview, new_image[0])

    def _change_current_prompt_image(self) -> bool:
        """标题栏「换图」与占位区「选择图片」共用的快捷换图入口。"""
        if self.current_page != "detail" or self._current_prompt_id is None:
            return False
        selected, _selected_filter = QFileDialog.getOpenFileName(
            self, "选择图片", "", IMAGE_FILE_FILTER
        )
        if not selected:
            return False
        return self._replace_current_prompt_image(selected)

    def _replace_current_prompt_image(self, source_path: str) -> bool:
        """先成功生成新预览并写入数据库，再清理旧预览；任何失败保持原图。"""
        if self.current_page != "detail" or self._current_prompt_id is None:
            return False
        prompt_id = self._current_prompt_id
        prompt = self.db.get_prompt(prompt_id)
        if prompt is None:
            show_warning(self, "次目录不存在", "这条次目录可能已经被删除。")
            return False
        old_preview = prompt.get("preview_filename") or ""

        try:
            new_image = import_image(source_path, self.previews_dir)
        except ImageImportError as exc:
            show_warning(self, "图片无法使用", str(exc))
            return False

        try:
            updated = self.db.update_prompt_image(
                prompt_id, new_image[0], new_image[1], new_image[2]
            )
        except sqlite3.Error as exc:
            self._discard_new_preview(new_image)
            show_warning(
                self,
                "换图失败",
                f"写入数据库失败，原图和编辑框内容都保持不变：\n{exc}",
            )
            return False
        if not updated:
            self._discard_new_preview(new_image)
            show_warning(
                self, "换图失败", "这条次目录可能已经被删除，原图保持不变。"
            )
            return False

        # 只刷新图片区、原文件名与原路径；不调用 load_prompt，不碰正文。
        self.detail_view.update_prompt_info(
            preview_filename=new_image[0],
            original_path=new_image[1],
            original_filename=new_image[2],
        )
        self._cleanup_replaced_preview(old_preview, new_image[0])
        return True

    def _open_image_viewer(self) -> None:
        if self.current_page != "detail" or not self.detail_view.has_preview:
            return
        preview_filename = self.detail_view.preview_filename
        try:
            path = preview_path(preview_filename, self.previews_dir)
        except ValueError:
            show_warning(self, "无法查看图片", "预览图文件名不合法。")
            return
        if not path.is_file():
            show_warning(self, "无法查看图片", "预览图文件缺失或无法读取。")
            return

        viewer = ImageViewerDialog(path, self)
        if not viewer.has_pixmap:
            viewer.deleteLater()
            show_warning(self, "无法查看图片", "预览图文件损坏或无法读取。")
            return
        if self._image_viewer is not None:
            self._image_viewer.close()
            self._image_viewer.deleteLater()
        self._image_viewer = viewer
        viewer.showFullScreen()

    # ---------- 一键安全热备 ----------

    def _backup_data(self) -> bool:
        """在线热备数据库与本地预览图，导出为标准 data/ 结构 ZIP。"""
        if (
            self.current_page == "detail"
            and self.detail_view.has_unsaved_changes()
        ):
            action = ask_backup_unsaved_action(
                self, self._current_prompt_title
            )
            if action == "cancel":
                return False
            if action == "save" and not self._save_current_prompt():
                return False

        default_name = default_backup_filename()
        selected, _selected_filter = QFileDialog.getSaveFileName(
            self,
            "导出数据备份",
            default_name,
            "ZIP 备份包 (*.zip)",
        )
        if not selected:
            return False

        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                report = create_data_backup(self.db, self.previews_dir, selected)
            finally:
                QApplication.restoreOverrideCursor()
        except BackupError as exc:
            show_warning(self, "备份失败", str(exc))
            return False

        size_mb = report.total_bytes / (1024 * 1024)
        self.statusBar().showMessage(
            f"备份已完成：{report.archive_path.name}（预览图 {report.preview_count} 张）",
            6000,
        )
        show_info(
            self,
            "备份完成",
            "数据备份包已安全生成。\n\n"
            f"保存位置：{report.archive_path}\n"
            f"数据库大小：{report.db_bytes / 1024:.1f} KB\n"
            f"预览图数量：{report.preview_count} 张\n"
            f"压缩包大小：{size_mb:.2f} MB",
        )
        return True

    def _reload_after_restore(self) -> None:
        """数据热恢复完成后清空旧缓存并按恢复后的数据库重载全部界面与偏好。"""
        if self._image_viewer is not None:
            self._image_viewer.close()
            self._image_viewer.deleteLater()
            self._image_viewer = None
        self._deactivate_search()
        self.search_view.clear_results()
        self.detail_view.clear_prompt()
        self.sub_view.refresh(None, [])
        self._current_category_id = None
        self._current_category_name = ""
        self._current_prompt_id = None
        self._current_prompt_title = ""
        self._detail_prev_prompt_id = None
        self._detail_next_prompt_id = None

        saved_mode = self.db.get_setting("sub_view_mode", "list") or "list"
        self._sub_view_mode = saved_mode if saved_mode in ("list", "grid") else "list"
        self.sub_view.set_view_mode(self._sub_view_mode)

        restored_theme = self.db.get_setting("theme", DEFAULT_THEME) or DEFAULT_THEME
        self._set_theme(restored_theme, persist=False, refresh_views=False)
        self._show_home()

    def _restore_data(self) -> bool:
        """从 ZIP 备份包校验、自动存回滚快照并安全热恢复全部数据。"""
        if (
            self.current_page == "detail"
            and self.detail_view.has_unsaved_changes()
        ):
            action = ask_restore_unsaved_action(
                self, self._current_prompt_title
            )
            if action == "cancel":
                return False
            if action == "save" and not self._save_current_prompt():
                return False

        selected, _selected_filter = QFileDialog.getOpenFileName(
            self,
            "选择数据备份包",
            "",
            "ZIP 备份包 (*.zip)",
        )
        if not selected:
            return False

        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                summary = inspect_backup_archive(selected)
            finally:
                QApplication.restoreOverrideCursor()
        except RestoreError as exc:
            show_warning(self, "备份包无效", str(exc))
            return False

        if not confirm_restore_backup(self, summary):
            return False

        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                report = restore_data_backup(
                    self.db, self.previews_dir, selected
                )
            finally:
                QApplication.restoreOverrideCursor()
        except RestoreError as exc:
            show_warning(self, "恢复失败", str(exc))
            return False

        self._reload_after_restore()
        self.statusBar().showMessage(
            f"已恢复备份：{report.archive_path.name}（提示词 {report.prompt_count} 条，预览图 {report.preview_count} 张）",
            8000,
        )
        missing_note = (
            f"\n注意：有 {report.missing_preview_count} 条记录引用的预览图未在备份包中找到。"
            if report.missing_preview_count > 0
            else ""
        )
        show_info(
            self,
            "恢复完成",
            "备份数据已安全恢复并生效。\n\n"
            f"已恢复主目录：{report.category_count} 个\n"
            f"已恢复提示词：{report.prompt_count} 条\n"
            f"已恢复预览图：{report.preview_count} 张"
            f"{missing_note}\n\n"
            f"覆盖前自动回滚备份：{report.rollback_archive_path}",
        )
        return True
