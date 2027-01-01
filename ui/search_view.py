"""全局搜索结果页：只读、分区展示，不提供任何拖动排序入口。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, Signal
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

from .image_widgets import cover_pixmap, load_preview_pixmap
from .widgets import ElidedLabel

_THUMBNAIL_SIZE = QSize(112, 84)


class SearchCategoryRow(QFrame):
    def __init__(
        self,
        category: dict[str, Any],
        on_open: Any,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.category_id = int(category["id"])
        self.setObjectName("searchCategoryRow")
        self.setMinimumHeight(54)
        self.setAutoFillBackground(True)
        palette = self.palette()
        palette.setColor(
            QPalette.ColorRole.Window,
            palette.color(QPalette.ColorRole.AlternateBase),
        )
        self.setPalette(palette)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 10, 14, 10)
        layout.setSpacing(12)

        self.name_label = ElidedLabel(category["name"])
        font = self.name_label.font()
        font.setPointSize(12)
        font.setBold(True)
        self.name_label.setFont(font)

        self.count_label = QLabel(
            f"{int(category.get('subdirectory_count', 0))} 个次目录"
        )
        self.open_button = QPushButton("进入主目录")
        self.open_button.setMinimumHeight(34)
        self.open_button.setMinimumWidth(104)
        self.open_button.setToolTip("打开这个主目录的次目录页")
        self.open_button.clicked.connect(lambda: on_open(self.category_id))

        layout.addWidget(self.name_label, 1)
        layout.addWidget(self.count_label, 0)
        layout.addWidget(self.open_button, 0)


class SearchPromptRow(QFrame):
    def __init__(
        self,
        prompt: dict[str, Any],
        on_open: Any,
        previews_dir: str | Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.prompt_id = int(prompt["id"])
        self.setObjectName("searchPromptRow")
        self.setMinimumHeight(112)
        self.setAutoFillBackground(True)
        palette = self.palette()
        palette.setColor(
            QPalette.ColorRole.Window,
            palette.color(QPalette.ColorRole.AlternateBase),
        )
        self.setPalette(palette)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 10, 14, 10)
        layout.setSpacing(14)

        self.thumbnail_label = QLabel()
        self.thumbnail_label.setObjectName("searchThumbnail")
        self.thumbnail_label.setFixedSize(_THUMBNAIL_SIZE)
        self.thumbnail_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumbnail_label.setWordWrap(True)
        self.thumbnail_label.setFrameShape(QFrame.Shape.StyledPanel)
        self.thumbnail_label.setAutoFillBackground(True)
        thumb_palette = self.thumbnail_label.palette()
        thumb_palette.setColor(
            QPalette.ColorRole.Window,
            thumb_palette.color(QPalette.ColorRole.Base),
        )
        self.thumbnail_label.setPalette(thumb_palette)
        thumb_font = self.thumbnail_label.font()
        thumb_font.setPointSize(9)
        self.thumbnail_label.setFont(thumb_font)

        pixmap = load_preview_pixmap(
            prompt.get("preview_filename", ""), previews_dir
        )
        if pixmap is not None:
            self.thumbnail_label.setPixmap(
                cover_pixmap(
                    pixmap,
                    _THUMBNAIL_SIZE,
                    self.thumbnail_label.devicePixelRatioF(),
                )
            )
            self.thumbnail_label.setToolTip(
                prompt.get("original_filename") or "例图缩略图"
            )
        else:
            self.thumbnail_label.setText(
                "预览缺失" if prompt.get("preview_filename") else "未配图"
            )

        middle = QVBoxLayout()
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(4)
        self.title_label = ElidedLabel(prompt["title"])
        title_font = self.title_label.font()
        title_font.setPointSize(12)
        title_font.setBold(True)
        self.title_label.setFont(title_font)

        self.category_label = ElidedLabel(
            f"所属主目录：{prompt.get('category_name') or ''}"
        )
        self.category_label.setObjectName("searchCategoryName")
        self.filename_label = ElidedLabel(
            prompt.get("original_filename") or "未设置原图"
        )
        self.filename_label.setObjectName("searchOriginalFilename")
        filename_font = self.filename_label.font()
        filename_font.setPointSizeF(9.5)
        self.filename_label.setFont(filename_font)

        middle.addWidget(self.title_label)
        middle.addWidget(self.category_label)
        middle.addWidget(self.filename_label)
        middle.addStretch(1)

        self.open_button = QPushButton("进入详情")
        self.open_button.setMinimumHeight(34)
        self.open_button.setMinimumWidth(88)
        self.open_button.setToolTip("打开这条次目录的提示词详情")
        self.open_button.clicked.connect(lambda: on_open(self.prompt_id))

        layout.addWidget(self.thumbnail_label)
        layout.addLayout(middle, 1)
        layout.addWidget(self.open_button, 0)


class SearchView(QWidget):
    category_activated = Signal(int)
    prompt_activated = Signal(int)

    def __init__(
        self,
        previews_dir: str | Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.previews_dir = previews_dir
        self.categories: list[dict[str, Any]] = []
        self.prompts: list[dict[str, Any]] = []
        self.query = ""
        self.category_rows: list[SearchCategoryRow] = []
        self.prompt_rows: list[SearchPromptRow] = []
        self.empty_label: QLabel | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 28)
        root.setSpacing(12)

        self.heading = QLabel("搜索结果")
        heading_font = self.heading.font()
        heading_font.setPointSize(20)
        heading_font.setBold(True)
        self.heading.setFont(heading_font)
        root.addWidget(self.heading)

        self.summary = QLabel("输入关键词开始搜索。")
        self.summary.setObjectName("searchSummary")
        self.summary.setWordWrap(True)
        root.addWidget(self.summary)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.container = QWidget()
        self.results_layout = QVBoxLayout(self.container)
        self.results_layout.setContentsMargins(0, 0, 0, 0)
        self.results_layout.setSpacing(10)
        self.scroll_area.setWidget(self.container)
        root.addWidget(self.scroll_area, 1)
        self.clear_results()

    def _clear_layout(self) -> None:
        while self.results_layout.count():
            item = self.results_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.category_rows = []
        self.prompt_rows = []

    def clear_results(self) -> None:
        self.query = ""
        self.categories = []
        self.prompts = []
        self.empty_label = None
        self._clear_layout()
        self.summary.setText("输入关键词开始搜索。")
        self.results_layout.addStretch(1)

    def _section_title(self, text: str) -> None:
        label = QLabel(text)
        font = label.font()
        font.setPointSize(12)
        font.setBold(True)
        label.setFont(font)
        self.results_layout.addWidget(label)

    def _empty_section(self, text: str) -> None:
        label = QLabel(text)
        label.setObjectName("searchEmptySection")
        label.setContentsMargins(16, 8, 16, 8)
        self.results_layout.addWidget(label)

    def set_results(
        self,
        query: str,
        categories: list[dict[str, Any]],
        prompts: list[dict[str, Any]],
    ) -> None:
        self.query = query
        self.categories = list(categories)
        self.prompts = list(prompts)
        self.empty_label = None
        self._clear_layout()
        self.summary.setText(
            f"关键词「{query}」 · 命中主目录 {len(categories)} 个 · "
            f"命中次目录 {len(prompts)} 条"
        )

        if not categories and not prompts:
            empty = QLabel(
                "没有找到匹配的内容\n"
                "换个更短的关键词试试，或者检查有没有多打空格。\n"
                "搜索范围只包括主目录名、次目录标题和原图片文件名，不搜索提示词正文。"
            )
            empty.setObjectName("searchEmptyState")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setWordWrap(True)
            empty.setMinimumHeight(220)
            self.empty_label = empty
            self.results_layout.addWidget(empty)
            self.results_layout.addStretch(1)
            return

        self._section_title(f"主目录（{len(categories)}）")
        if categories:
            for category in categories:
                row = SearchCategoryRow(
                    category, on_open=self.category_activated.emit
                )
                self.category_rows.append(row)
                self.results_layout.addWidget(row)
        else:
            self._empty_section("没有命中的主目录。")

        self.results_layout.addSpacing(4)
        self._section_title(f"次目录（{len(prompts)}）")
        if prompts:
            for prompt in prompts:
                row = SearchPromptRow(
                    prompt,
                    on_open=self.prompt_activated.emit,
                    previews_dir=self.previews_dir,
                )
                self.prompt_rows.append(row)
                self.results_layout.addWidget(row)
        else:
            self._empty_section("没有命中的次目录。")
        self.results_layout.addStretch(1)
