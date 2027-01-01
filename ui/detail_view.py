"""提示词详情页：左侧例图与出处，右侧标题栏、纯文本记事本和手动保存。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import (
    QCursor,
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

from .image_widgets import fit_pixmap, load_preview_pixmap
from .widgets import ElidedLabel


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


class DetailView(QWidget):
    """只保存 prompts.prompt_text；改标题/换图由主窗口在成功入库后局部刷新。"""

    save_requested = Signal()
    edit_info_requested = Signal()
    change_image_requested = Signal()
    move_requested = Signal()
    image_clicked = Signal()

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
        root.setContentsMargins(32, 22, 32, 26)
        root.setSpacing(12)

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
            "点击下方「选择图片」，为这个次目录配一张例图。"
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
        left_layout.addWidget(self.image_stack, 1)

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

        left_layout.addWidget(self.filename_label)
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

        self.save_shortcut = QShortcut(QKeySequence.StandardKey.Save, self)
        self.save_shortcut.setContext(
            Qt.ShortcutContext.WidgetWithChildrenShortcut
        )
        self.save_shortcut.activated.connect(self._save_from_shortcut)

        self.image_stack.setCurrentWidget(self.image_placeholder)
        self.filename_label.hide()
        self.path_label.hide()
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
                    "预览文件缺失或无法读取，请点击下方按钮重新选择图片。"
                )
            else:
                self.placeholder_title.setText("暂未设置例图")
                self.placeholder_hint.setText(
                    "点击下方「选择图片」，为这个次目录配一张例图。"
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

    def _on_image_clicked(self) -> None:
        if self._has_preview:
            self.image_clicked.emit()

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
