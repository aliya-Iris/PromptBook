"""提示词详情页：左侧例图与出处，右侧标题栏、纯文本记事本和手动保存。"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import (
    QCursor,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QFont,
    QKeySequence,
    QMouseEvent,
    QPalette,
    QPixmap,
    QResizeEvent,
    QShortcut,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from database import get_base_dir

from .dialogs import show_warning
from .image_widgets import (
    fit_pixmap,
    inspect_dropped_image_urls,
    load_preview_pixmap,
)
from .widgets import ElidedLabel


_COINIT_APARTMENTTHREADED = 0x2
_RPC_E_CHANGED_MODE = -2147417850
_POLLUTED_ENV_KEYS = (
    "PYTHONHOME",
    "PYTHONPATH",
    "QT_PLUGIN_PATH",
    "QT_QPA_PLATFORM_PLUGIN_PATH",
    "QML2_IMPORT_PATH",
    "QT_QPA_PLATFORM",
)


def _clean_subprocess_env() -> dict[str, str]:
    """剔除 PyInstaller/Qt 运行时路径与环境变量，避免污染外部系统进程。"""
    env = dict(os.environ)
    for key in _POLLUTED_ENV_KEYS:
        env.pop(key, None)

    path_key = next((k for k in env if k.upper() == "PATH"), None)
    if path_key is None:
        return env

    blocked_roots: list[str] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        blocked_roots.append(os.path.normcase(os.path.normpath(str(meipass))))
    base_dir = get_base_dir()
    blocked_roots.append(os.path.normcase(os.path.normpath(str(base_dir))))

    cleaned_entries: list[str] = []
    for raw in env[path_key].split(os.pathsep):
        entry = raw.strip()
        if not entry:
            continue
        norm = os.path.normcase(os.path.normpath(entry.strip('"')))
        parts = [part.lower() for part in norm.split(os.sep) if part]
        is_blocked = "_internal" in parts or any(
            norm == root or norm.startswith(root + os.sep)
            for root in blocked_roots
        )
        if not is_blocked:
            cleaned_entries.append(raw)
    env[path_key] = os.pathsep.join(cleaned_entries)
    return env


@contextmanager
def _clean_process_environment() -> Iterator[None]:
    """在调用系统 Shell API 期间临时净化当前进程的 PATH 与 DLL 搜索目录。"""
    cleaned = _clean_subprocess_env()
    path_key = next((k for k in os.environ if k.upper() == "PATH"), None)
    saved_env: dict[str, str | None] = {}

    if path_key is not None:
        saved_env[path_key] = os.environ.get(path_key)
        os.environ[path_key] = cleaned.get(path_key, "")

    for key in _POLLUTED_ENV_KEYS:
        if key in os.environ:
            saved_env[key] = os.environ.pop(key)

    old_dll_dir: str | None = None
    kernel32 = None
    if os.name == "nt":
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetDllDirectoryW.argtypes = [ctypes.c_uint32, ctypes.c_wchar_p]
        kernel32.GetDllDirectoryW.restype = ctypes.c_uint32
        kernel32.SetDllDirectoryW.argtypes = [ctypes.c_wchar_p]
        kernel32.SetDllDirectoryW.restype = ctypes.c_int

        buf = ctypes.create_unicode_buffer(1024)
        length = int(kernel32.GetDllDirectoryW(len(buf), buf))
        if length > 0 and length < len(buf):
            old_dll_dir = buf.value
            kernel32.SetDllDirectoryW(None)
        elif length >= len(buf):
            larger = ctypes.create_unicode_buffer(length + 1)
            actual = int(kernel32.GetDllDirectoryW(len(larger), larger))
            if actual > 0:
                old_dll_dir = larger.value
                kernel32.SetDllDirectoryW(None)

    try:
        yield
    finally:
        if kernel32 is not None and old_dll_dir is not None:
            kernel32.SetDllDirectoryW(old_dll_dir)
        for key, value in saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _reveal_via_windows_shell(normalized_path: str) -> bool:
    """通过 Windows 原生 Shell API（两段式 PIDL）在现有桌面壳中定位文件。"""
    try:
        ole32 = ctypes.WinDLL("ole32")
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        ole32.CoInitializeEx.restype = ctypes.c_long
        ole32.CoUninitialize.argtypes = []
        ole32.CoUninitialize.restype = None

        shell32 = ctypes.WinDLL("shell32")
        shell32.ILCreateFromPathW.argtypes = [ctypes.c_wchar_p]
        shell32.ILCreateFromPathW.restype = ctypes.c_void_p
        shell32.ILFindLastID.argtypes = [ctypes.c_void_p]
        shell32.ILFindLastID.restype = ctypes.c_void_p
        shell32.SHOpenFolderAndSelectItems.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
        ]
        shell32.SHOpenFolderAndSelectItems.restype = ctypes.c_long
        shell32.ILFree.argtypes = [ctypes.c_void_p]
        shell32.ILFree.restype = None

        parent_dir = str(Path(normalized_path).parent)
        with _clean_process_environment():
            co_hr = int(ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED))
            should_uninit = co_hr in (0, 1)
            if co_hr not in (0, 1, _RPC_E_CHANGED_MODE):
                return False

            folder_pidl = None
            file_pidl = None
            try:
                folder_pidl = shell32.ILCreateFromPathW(parent_dir)
                file_pidl = shell32.ILCreateFromPathW(normalized_path)
                if not folder_pidl or not file_pidl:
                    return False
                child_pidl = shell32.ILFindLastID(file_pidl)
                if not child_pidl:
                    return False
                child_arr = (ctypes.c_void_p * 1)(child_pidl)
                hr = int(
                    shell32.SHOpenFolderAndSelectItems(folder_pidl, 1, child_arr, 0)
                )
                return hr == 0
            finally:
                if file_pidl:
                    shell32.ILFree(file_pidl)
                if folder_pidl:
                    shell32.ILFree(folder_pidl)
                if should_uninit:
                    ole32.CoUninitialize()
    except OSError:
        return False


def _shell_execute_explorer(explorer_exe: str, normalized_path: str, parent_dir: str) -> int:
    """在净化环境中通过 ShellExecuteW 调用系统 explorer.exe 选中文件。"""
    shell32 = ctypes.WinDLL("shell32")
    shell32.ShellExecuteW.argtypes = [
        ctypes.c_void_p,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_int,
    ]
    shell32.ShellExecuteW.restype = ctypes.c_void_p
    result = shell32.ShellExecuteW(
        None,
        "open",
        explorer_exe,
        f'/select,"{normalized_path}"',
        parent_dir,
        1,
    )
    return int(result or 0)


def _reveal_via_explorer_fallback(normalized_path: str) -> None:
    """Shell API 返回失败时的回退：优先 ShellExecuteW，仍失败再独立拉起 explorer.exe。"""
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    explorer_exe = str(Path(system_root) / "explorer.exe")
    parent_dir = str(Path(normalized_path).parent)
    with _clean_process_environment():
        if _shell_execute_explorer(explorer_exe, normalized_path, parent_dir) > 32:
            return
        creationflags = 0
        if os.name == "nt":
            creationflags = (
                getattr(subprocess, "DETACHED_PROCESS", 0)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            )
        subprocess.Popen(
            f'"{explorer_exe}" /select,"{normalized_path}"',
            cwd=parent_dir,
            env=_clean_subprocess_env(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=creationflags,
        )


def reveal_in_file_manager(path: Path) -> None:
    """在系统文件管理器中定位原图；仅用户主动打开位置时调用。"""
    normalized = os.path.normpath(str(path))
    if os.name == "nt":
        if not _reveal_via_windows_shell(normalized):
            _reveal_via_explorer_fallback(normalized)
        return
    subprocess.Popen(["xdg-open", str(path.parent)])


class FitImageLabel(QLabel):
    """等比完整显示预览大图的 QLabel；图片存在时支持点击。"""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._source_pixmap = QPixmap()
        self._clickable = False
        self.setObjectName("detailImage")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )
        self.setMinimumSize(260, 240)
        self.setAutoFillBackground(True)
        palette = self.palette()
        palette.setColor(
            QPalette.ColorRole.Window,
            palette.color(QPalette.ColorRole.AlternateBase),
        )
        self.setPalette(palette)

    def set_source_pixmap(self, pixmap: QPixmap) -> None:
        self._source_pixmap = QPixmap(pixmap)
        self._clickable = not self._source_pixmap.isNull()
        if self._clickable:
            self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            self.setToolTip("点击全屏查看大图")
        else:
            self.unsetCursor()
            self.setToolTip("")
        self._update_scaled_pixmap()

    def clear_source(self) -> None:
        self._source_pixmap = QPixmap()
        self._clickable = False
        self.unsetCursor()
        self.setToolTip("")
        self.clear()

    def _update_scaled_pixmap(self) -> None:
        if self._source_pixmap.isNull():
            return
        box = self.contentsRect().size()
        if box.width() <= 0 or box.height() <= 0:
            return
        self.setPixmap(
            fit_pixmap(self._source_pixmap, box, self.devicePixelRatioF())
        )

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_scaled_pixmap()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._clickable
            and self.rect().contains(event.position().toPoint())
        ):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class ImageDropZone(QFrame):
    """详情页左栏外部图片拖放容器；不影响现有点击查看大图。"""

    image_dropped = Signal(str)

    def __init__(
        self,
        can_accept_drop: Callable[[], bool],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._can_accept_drop = can_accept_drop
        self._drop_active = False
        self.setObjectName("imageDropZone")
        self.setAcceptDrops(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setProperty("dropActive", False)

    def _set_drop_active(self, active: bool) -> None:
        if self._drop_active == active:
            return
        self._drop_active = active
        self.setProperty("dropActive", active)
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if not self._can_accept_drop():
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
        if not self._can_accept_drop():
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
        if not self._can_accept_drop():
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
        if not self._can_accept_drop():
            return
        if status == "ok":
            self.image_dropped.emit(dropped_path)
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


class DetailView(QWidget):
    """只保存 prompts.prompt_text；改标题/换图由主窗口在成功入库后局部刷新。"""

    save_requested = Signal()
    edit_info_requested = Signal()
    change_image_requested = Signal()
    move_requested = Signal()
    image_clicked = Signal()
    previous_requested = Signal()
    next_requested = Signal()
    image_file_dropped = Signal(str)

    def __init__(
        self,
        previews_dir: str | Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._previews_dir = previews_dir
        self._prompt_id: int | None = None
        self._saved_text = ""
        self._preview_filename = ""
        self._original_path = ""
        self._original_filename = ""
        self._has_preview = False

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 16, 32, 26)
        root.setSpacing(10)

        nav_bar = QHBoxLayout()
        nav_bar.setContentsMargins(0, 0, 0, 0)
        nav_bar.setSpacing(10)

        self.prev_button = QPushButton("← 上一条")
        self.prev_button.setObjectName("detailPrevButton")
        self.prev_button.setMinimumHeight(30)
        self.prev_button.setMinimumWidth(92)
        self.prev_button.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.prev_button.setToolTip("查看上一条次目录 (Alt+←)")
        self.prev_button.clicked.connect(self.previous_requested.emit)

        self.position_label = QLabel("")
        self.position_label.setObjectName("detailPositionLabel")
        self.position_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.next_button = QPushButton("下一条 →")
        self.next_button.setObjectName("detailNextButton")
        self.next_button.setMinimumHeight(30)
        self.next_button.setMinimumWidth(92)
        self.next_button.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.next_button.setToolTip("查看下一条次目录 (Alt+→)")
        self.next_button.clicked.connect(self.next_requested.emit)

        nav_bar.addWidget(self.prev_button)
        nav_bar.addStretch(1)
        nav_bar.addWidget(self.position_label)
        nav_bar.addStretch(1)
        nav_bar.addWidget(self.next_button)
        root.addLayout(nav_bar)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(16)

        # ---------- 左栏：例图 + 原文件名 + 原路径 ----------
        left = QWidget()
        left.setMinimumWidth(300)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(8)

        self.image_stack = QStackedWidget()
        self.image_stack.setMinimumHeight(240)

        self.image_display = FitImageLabel()
        self.image_display.clicked.connect(self._on_image_clicked)

        self.image_placeholder = QFrame()
        self.image_placeholder.setObjectName("imagePlaceholder")
        self.image_placeholder.setFrameShape(QFrame.Shape.StyledPanel)
        self.image_placeholder.setAutoFillBackground(True)
        placeholder_palette = self.image_placeholder.palette()
        placeholder_palette.setColor(
            QPalette.ColorRole.Window,
            placeholder_palette.color(QPalette.ColorRole.AlternateBase),
        )
        self.image_placeholder.setPalette(placeholder_palette)

        placeholder_layout = QVBoxLayout(self.image_placeholder)
        placeholder_layout.setContentsMargins(24, 24, 24, 24)
        placeholder_layout.setSpacing(8)

        self.placeholder_title = QLabel("暂未设置例图")
        placeholder_font = self.placeholder_title.font()
        placeholder_font.setPointSize(15)
        placeholder_font.setBold(True)
        self.placeholder_title.setFont(placeholder_font)
        self.placeholder_title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.placeholder_hint = QLabel(
            "点击下方「选择图片」，或直接将图片文件拖到这里，为这个次目录配一张例图。"
        )
        self.placeholder_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder_hint.setWordWrap(True)

        self.choose_image_button = QPushButton("选择图片")
        self.choose_image_button.setObjectName("chooseImageButton")
        self.choose_image_button.setMinimumHeight(36)
        self.choose_image_button.setMinimumWidth(124)
        self.choose_image_button.setCursor(
            QCursor(Qt.CursorShape.PointingHandCursor)
        )
        self.choose_image_button.clicked.connect(
            self.change_image_requested.emit
        )

        placeholder_layout.addStretch(1)
        placeholder_layout.addWidget(self.placeholder_title)
        placeholder_layout.addWidget(self.placeholder_hint)
        placeholder_layout.addSpacing(6)
        placeholder_layout.addWidget(
            self.choose_image_button, 0, Qt.AlignmentFlag.AlignHCenter
        )
        placeholder_layout.addStretch(1)

        self.image_stack.addWidget(self.image_display)
        self.image_stack.addWidget(self.image_placeholder)
        self.image_drop_zone = ImageDropZone(
            lambda: self._prompt_id is not None, left
        )
        drop_zone_layout = QVBoxLayout(self.image_drop_zone)
        drop_zone_layout.setContentsMargins(0, 0, 0, 0)
        drop_zone_layout.setSpacing(0)
        drop_zone_layout.addWidget(self.image_stack, 1)
        self.image_drop_zone.image_dropped.connect(self.image_file_dropped.emit)
        left_layout.addWidget(self.image_drop_zone, 1)

        self.filename_label = ElidedLabel("")
        self.filename_label.setObjectName("originalFilename")
        self.filename_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.filename_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        filename_font = self.filename_label.font()
        filename_font.setPointSize(11)
        filename_font.setBold(True)
        self.filename_label.setFont(filename_font)

        self.path_label = QLabel("")
        self.path_label.setObjectName("originalPath")
        self.path_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.path_label.setWordWrap(True)
        self.path_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        path_font = self.path_label.font()
        path_font.setPointSizeF(9.0)
        self.path_label.setFont(path_font)

        file_actions_row = QHBoxLayout()
        file_actions_row.setContentsMargins(0, 0, 0, 0)
        file_actions_row.setSpacing(8)
        self.copy_filename_button = QPushButton("复制文件名")
        self.copy_filename_button.setObjectName("copyFilenameButton")
        self.copy_filename_button.setMinimumHeight(28)
        self.copy_filename_button.setMinimumWidth(96)
        self.copy_filename_button.setCursor(
            QCursor(Qt.CursorShape.PointingHandCursor)
        )
        self.copy_filename_button.setToolTip("复制原图片文件名到系统剪贴板")
        self.copy_filename_button.clicked.connect(self._copy_filename)
        self.locate_original_button = QPushButton("打开所在位置")
        self.locate_original_button.setObjectName("locateOriginalButton")
        self.locate_original_button.setMinimumHeight(28)
        self.locate_original_button.setMinimumWidth(112)
        self.locate_original_button.setCursor(
            QCursor(Qt.CursorShape.PointingHandCursor)
        )
        self.locate_original_button.setToolTip(
            "在资源管理器中打开原图所在文件夹并选中原图"
        )
        self.locate_original_button.clicked.connect(self._locate_original_file)
        file_actions_row.addStretch(1)
        file_actions_row.addWidget(self.copy_filename_button)
        file_actions_row.addWidget(self.locate_original_button)
        file_actions_row.addStretch(1)

        left_layout.addWidget(self.filename_label)
        left_layout.addLayout(file_actions_row)
        left_layout.addWidget(self.path_label)

        # ---------- 右栏：标题栏（编辑信息 / 换图）+ 记事本 + 手动保存 ----------
        right = QWidget()
        right.setMinimumWidth(380)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(10)

        title_bar = QHBoxLayout()
        title_bar.setSpacing(10)
        self.title_label = ElidedLabel("提示词详情")
        title_font = self.title_label.font()
        title_font.setPointSize(18)
        title_font.setBold(True)
        self.title_label.setFont(title_font)
        self.title_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )

        self.edit_info_button = QPushButton("编辑信息")
        self.edit_info_button.setObjectName("editInfoButton")
        self.edit_info_button.setToolTip("修改标题，也可以更换例图")
        self.change_image_button = QPushButton("换图")
        self.change_image_button.setObjectName("changeImageButton")
        self.change_image_button.setToolTip("选择一张新图片替换当前例图")
        self.move_button = QPushButton("搬家")
        self.move_button.setObjectName("movePromptButton")
        self.move_button.setToolTip("把这条次目录搬到另一个主目录，正文和图片保持不动")
        for button, width in (
            (self.edit_info_button, 92),
            (self.change_image_button, 72),
            (self.move_button, 68),
        ):
            button.setMinimumHeight(34)
            button.setMinimumWidth(width)
            button.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))

        title_bar.addWidget(self.title_label, 1)
        title_bar.addWidget(self.edit_info_button, 0, Qt.AlignmentFlag.AlignTop)
        title_bar.addWidget(self.change_image_button, 0, Qt.AlignmentFlag.AlignTop)
        title_bar.addWidget(self.move_button, 0, Qt.AlignmentFlag.AlignTop)
        right_layout.addLayout(title_bar)

        editor_header = QHBoxLayout()
        editor_header.setSpacing(12)
        self.editor_label = QLabel("提示词内容")
        editor_label_font = self.editor_label.font()
        editor_label_font.setPointSize(12)
        editor_label_font.setBold(True)
        self.editor_label.setFont(editor_label_font)
        self.status_label = QLabel("已保存")
        self.status_label.setObjectName("saveStatus")
        self.status_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.copy_button = QPushButton("复制提示词")
        self.copy_button.setObjectName("copyPromptButton")
        self.copy_button.setToolTip("把记事本里的当前全文复制到系统剪贴板")
        self.copy_button.setMinimumHeight(32)
        self.copy_button.setMinimumWidth(110)
        self.copy_button.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.copy_button.clicked.connect(self._copy_prompt)
        editor_header.addWidget(self.editor_label)
        editor_header.addStretch(1)
        editor_header.addWidget(self.status_label)
        editor_header.addWidget(self.copy_button)

        self.editor = QTextEdit()
        self.editor.setObjectName("promptEditor")
        self.editor.setAcceptRichText(False)
        self.editor.setPlaceholderText("在这里输入或粘贴提示词……")
        self.editor.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        self.editor.setFont(QFont("Microsoft YaHei UI", 11))
        self.editor.setMinimumHeight(300)
        self.editor.textChanged.connect(self._on_text_changed)

        save_row = QHBoxLayout()
        save_row.setSpacing(12)
        self.save_hint = QLabel("修改只在点击「保存」后写入。")
        self.save_hint.setObjectName("saveHint")
        self.save_hint.setWordWrap(True)
        self.save_button = QPushButton("保存")
        self.save_button.setObjectName("saveButton")
        self.save_button.setMinimumHeight(38)
        self.save_button.setMinimumWidth(108)
        self.save_button.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        save_font = self.save_button.font()
        save_font.setBold(True)
        self.save_button.setFont(save_font)
        self.save_button.clicked.connect(self.save_requested.emit)
        save_row.addWidget(self.save_hint, 1)
        save_row.addWidget(self.save_button, 0, Qt.AlignmentFlag.AlignRight)

        right_layout.addLayout(editor_header)
        right_layout.addWidget(self.editor, 1)
        right_layout.addLayout(save_row)

        self.splitter.addWidget(left)
        self.splitter.addWidget(right)
        self.splitter.setStretchFactor(0, 42)
        self.splitter.setStretchFactor(1, 58)
        self.splitter.setSizes([500, 690])
        root.addWidget(self.splitter, 1)

        self.edit_info_button.clicked.connect(self.edit_info_requested.emit)
        self.change_image_button.clicked.connect(self.change_image_requested.emit)
        self.move_button.clicked.connect(self.move_requested.emit)

        self._copy_reset_timer = QTimer(self)
        self._copy_reset_timer.setSingleShot(True)
        self._copy_reset_timer.setInterval(1500)
        self._copy_reset_timer.timeout.connect(self._reset_copy_button)
        self._copy_filename_reset_timer = QTimer(self)
        self._copy_filename_reset_timer.setSingleShot(True)
        self._copy_filename_reset_timer.setInterval(1500)
        self._copy_filename_reset_timer.timeout.connect(
            self._reset_copy_filename_button
        )

        self.save_shortcut = QShortcut(QKeySequence.StandardKey.Save, self)
        self.save_shortcut.setContext(
            Qt.ShortcutContext.WidgetWithChildrenShortcut
        )
        self.save_shortcut.activated.connect(self._save_from_shortcut)

        self.prev_shortcut = QShortcut(QKeySequence("Alt+Left"), self)
        self.prev_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self.prev_shortcut.activated.connect(self._trigger_previous_shortcut)

        self.next_shortcut = QShortcut(QKeySequence("Alt+Right"), self)
        self.next_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self.next_shortcut.activated.connect(self._trigger_next_shortcut)

        self.set_navigation_state(
            index=None, total=0, has_previous=False, has_next=False
        )

        self.image_stack.setCurrentWidget(self.image_placeholder)
        self.filename_label.hide()
        self.path_label.hide()
        self.copy_filename_button.hide()
        self.copy_filename_button.setEnabled(False)
        self.locate_original_button.hide()
        self.locate_original_button.setEnabled(False)
        self.editor.setEnabled(False)
        self.save_button.setEnabled(False)
        self.edit_info_button.setEnabled(False)
        self.change_image_button.setEnabled(False)
        self.move_button.setEnabled(False)
        self.choose_image_button.setEnabled(False)
        self.copy_button.setEnabled(False)
        self._refresh_status()

    @property
    def prompt_id(self) -> int | None:
        return self._prompt_id

    @property
    def preview_filename(self) -> str:
        return self._preview_filename

    @property
    def has_preview(self) -> bool:
        return self._has_preview

    def load_prompt(self, prompt: dict[str, Any]) -> None:
        """载入 prompts 行的标题、正文与图片元数据。"""
        self._prompt_id = int(prompt["id"])
        self._saved_text = prompt.get("prompt_text") or ""
        self.title_label.setText(prompt["title"])
        self._preview_filename = prompt.get("preview_filename") or ""
        self._original_path = prompt.get("original_path") or ""
        self._original_filename = prompt.get("original_filename") or ""
        self._refresh_prompt_image()
        self._reset_copy_button()
        self._reset_copy_filename_button()

        self.editor.blockSignals(True)
        self.editor.setPlainText(self._saved_text)
        self.editor.blockSignals(False)
        cursor = self.editor.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.Start)
        self.editor.setTextCursor(cursor)
        for widget in (
            self.editor,
            self.edit_info_button,
            self.change_image_button,
            self.move_button,
            self.choose_image_button,
            self.copy_button,
        ):
            widget.setEnabled(True)
        self._refresh_status()

    def update_prompt_info(
        self,
        *,
        title: str | None = None,
        preview_filename: str | None = None,
        original_path: str | None = None,
        original_filename: str | None = None,
    ) -> None:
        """数据库写入成功后只刷新标题与图片区，绝不碰编辑框与保存基线。"""
        if self._prompt_id is None:
            return
        if title is not None:
            self.title_label.setText(title)
        if preview_filename is not None:
            self._preview_filename = preview_filename
            self._original_path = original_path or ""
            self._original_filename = original_filename or ""
            self._refresh_prompt_image()
            self._reset_copy_filename_button()

    def _refresh_prompt_image(self) -> None:
        pixmap = load_preview_pixmap(
            self._preview_filename, self._previews_dir
        )
        if pixmap is not None:
            self._has_preview = True
            self.image_display.set_source_pixmap(pixmap)
            self.image_stack.setCurrentWidget(self.image_display)
        else:
            self._has_preview = False
            self.image_display.clear_source()
            if self._preview_filename:
                self.placeholder_title.setText("预览图文件缺失")
                self.placeholder_hint.setText(
                    "预览文件缺失或无法读取，请点击下方按钮或将图片拖到这里重新选择。"
                )
            else:
                self.placeholder_title.setText("暂未设置例图")
                self.placeholder_hint.setText(
                    "点击下方「选择图片」，或直接将图片文件拖到这里，为这个次目录配一张例图。"
                )
            self.image_stack.setCurrentWidget(self.image_placeholder)
        self._refresh_metadata_labels()

    def _refresh_metadata_labels(self) -> None:
        has_image_record = self._has_preview or bool(self._preview_filename)
        show_filename = has_image_record and bool(self._original_filename)
        show_path = has_image_record and bool(self._original_path)
        self.filename_label.setText(self._original_filename)
        self.filename_label.setToolTip(self._original_filename)
        self.filename_label.setVisible(show_filename)
        self.path_label.setText(self._original_path)
        self.path_label.setToolTip(self._original_path)
        self.path_label.setVisible(show_path)
        self.copy_filename_button.setVisible(show_filename)
        self.copy_filename_button.setEnabled(show_filename)
        self.locate_original_button.setVisible(show_path)
        self.locate_original_button.setEnabled(show_path)

    def _on_image_clicked(self) -> None:
        if self._has_preview:
            self.image_clicked.emit()

    def _copy_filename(self) -> None:
        """复制原图片文件名；不触碰正文、保存基线或未保存状态。"""
        if self._prompt_id is None or not self._original_filename:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._original_filename)
        self.copy_filename_button.setText("已复制 ✓")
        self.copy_filename_button.setProperty("copied", True)
        self._repolish(self.copy_filename_button)
        self._copy_filename_reset_timer.start()

    def _reset_copy_filename_button(self) -> None:
        self._copy_filename_reset_timer.stop()
        self.copy_filename_button.setText("复制文件名")
        self.copy_filename_button.setProperty("copied", False)
        self._repolish(self.copy_filename_button)

    def _locate_original_file(self) -> None:
        if self._prompt_id is None or not self._original_path:
            return
        target = Path(self._original_path)
        if not target.is_file():
            show_warning(
                self,
                "原图不存在",
                f"原图文件已移动或被删除，无法定位：\n{self._original_path}",
            )
            return
        try:
            reveal_in_file_manager(target)
        except OSError as exc:
            show_warning(
                self,
                "打开失败",
                f"无法打开资源管理器定位原图：\n{exc}",
            )

    def _copy_prompt(self) -> None:
        """复制编辑器当前全文（包括未保存修改），不改变脏状态。"""
        if self._prompt_id is None:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self.editor.toPlainText())
        self.copy_button.setText("已复制 ✓")
        self.copy_button.setProperty("copied", True)
        self._repolish(self.copy_button)
        self._copy_reset_timer.start()

    def _reset_copy_button(self) -> None:
        self._copy_reset_timer.stop()
        self.copy_button.setText("复制提示词")
        self.copy_button.setProperty("copied", False)
        self._repolish(self.copy_button)

    def set_navigation_state(
        self,
        *,
        index: int | None,
        total: int,
        has_previous: bool,
        has_next: bool,
    ) -> None:
        """更新详情页顶部的上一条 / 下一条翻页状态。"""
        self.prev_button.setEnabled(bool(has_previous))
        self.next_button.setEnabled(bool(has_next))
        if index is not None and total > 0:
            self.position_label.setText(f"{index} / {total}")
        else:
            self.position_label.setText("")

    def _trigger_previous_shortcut(self) -> None:
        if self.isVisible() and self.prev_button.isEnabled():
            self.previous_requested.emit()

    def _trigger_next_shortcut(self) -> None:
        if self.isVisible() and self.next_button.isEnabled():
            self.next_requested.emit()

    def _save_from_shortcut(self) -> None:
        if self._prompt_id is not None and self.save_button.isEnabled():
            self.save_requested.emit()

    @staticmethod
    def _repolish(widget: QWidget) -> None:
        style = widget.style()
        style.unpolish(widget)
        style.polish(widget)
        widget.update()

    def prompt_text(self) -> str:
        return self.editor.toPlainText()

    def has_unsaved_changes(self) -> bool:
        if self._prompt_id is None:
            return False
        return self.editor.toPlainText() != self._saved_text

    def mark_saved(self, saved_text: str) -> None:
        """由主窗口在数据库写入成功之后调用。"""
        self._saved_text = saved_text
        self._refresh_status()

    def discard_changes(self) -> None:
        """丢弃编辑框里的改动，恢复到上次保存的内容。"""
        self.editor.blockSignals(True)
        self.editor.setPlainText(self._saved_text)
        self.editor.blockSignals(False)
        cursor = self.editor.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.editor.setTextCursor(cursor)
        self._refresh_status()

    def clear_prompt(self) -> None:
        """清空当前载入的条目与草稿状态（用于数据恢复热重载）。"""
        self._prompt_id = None
        self._saved_text = ""
        self._preview_filename = ""
        self._original_path = ""
        self._original_filename = ""
        self._reset_copy_button()
        self._reset_copy_filename_button()
        self.title_label.setText("")
        self.editor.blockSignals(True)
        self.editor.clear()
        self.editor.blockSignals(False)
        self._refresh_prompt_image()
        self.set_navigation_state(
            index=None, total=0, has_previous=False, has_next=False
        )
        self.editor.setEnabled(False)
        self.edit_info_button.setEnabled(False)
        self.change_image_button.setEnabled(False)
        self.move_button.setEnabled(False)
        self.choose_image_button.setEnabled(False)
        self.copy_button.setEnabled(False)
        self._refresh_status()

    def _on_text_changed(self) -> None:
        self._refresh_status()

    def _refresh_status(self) -> None:
        dirty = self.has_unsaved_changes()
        self.status_label.setText("● 未保存" if dirty else "已保存")
        self.status_label.setProperty("dirty", dirty)
        self.save_button.setProperty("dirty", dirty)
        self.save_button.setEnabled(self._prompt_id is not None and dirty)
        self._repolish(self.status_label)
        self._repolish(self.save_button)
