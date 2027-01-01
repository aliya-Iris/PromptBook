"""全屏深色图片查看器：滚轮按光标缩放、左键拖拽平移、适应窗口重置。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QKeySequence,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPixmap,
    QResizeEvent,
    QShowEvent,
    QShortcut,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class ZoomableView(QGraphicsView):
    """直接保存预览 QPixmap，缩放只改变视图矩阵，不修改图片本身。"""

    zoom_changed = Signal(float)

    def __init__(self, pixmap: QPixmap, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self._item = QGraphicsPixmapItem(pixmap)
        self._item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self._scene.addItem(self._item)
        image_rect = self._item.boundingRect()
        # 给场景留出空白余量，让 QGraphicsView 的滚动范围不会在图片刚大于
        # 视口时立刻把光标锚点钳回中心；仍然只影响视图，不改图片像素。
        self._scene.setSceneRect(
            image_rect.adjusted(
                -image_rect.width() / 2,
                -image_rect.height() / 2,
                image_rect.width() / 2,
                image_rect.height() / 2,
            )
        )
        self.setScene(self._scene)

        self._min_zoom = 0.02
        self._max_zoom = 40.0
        self._zoom = 1.0
        self._fit_mode = True

        self.setObjectName("imageGraphicsView")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setRenderHints(
            QPainter.RenderHint.SmoothPixmapTransform
            | QPainter.RenderHint.Antialiasing
        )
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        # 以显式算出的光标锚点为准，避免再叠加一次自动锚定。
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setInteractive(True)
        self.setBackgroundBrush(QColor("#101010"))

    @property
    def zoom_factor(self) -> float:
        return self._zoom

    @property
    def fit_mode(self) -> bool:
        return self._fit_mode

    def pixmap_item(self) -> QGraphicsPixmapItem:
        return self._item

    def reset_fit(self) -> None:
        """双击 / 按钮 / 初次打开：完整显示并居中，允许小图放大到充满窗口。"""
        self._fit_mode = True
        self.resetTransform()
        self.fitInView(self._item, Qt.AspectRatioMode.KeepAspectRatio)
        self.centerOn(self._item)
        self._zoom = self.transform().m11()
        self.zoom_changed.emit(self._zoom)

    def zoom_at(self, factor: float, viewport_pos: QPointF) -> None:
        """以 viewport_pos 对应的场景点为锚点缩放。"""
        if factor <= 0:
            return
        old_zoom = self.transform().m11()
        if old_zoom <= 0:
            return
        target_zoom = max(self._min_zoom, min(self._max_zoom, old_zoom * factor))
        applied = target_zoom / old_zoom
        if abs(applied - 1.0) < 1e-12:
            return
        anchor = viewport_pos.toPoint()
        scene_before = self.mapToScene(anchor)
        self.scale(applied, applied)
        scene_after = self.mapToScene(anchor)
        delta = scene_after - scene_before
        self.translate(delta.x(), delta.y())
        self._fit_mode = False
        self._zoom = self.transform().m11()
        self.zoom_changed.emit(self._zoom)

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            event.ignore()
            return
        factor = 1.18 ** (delta / 120.0)
        self.zoom_at(factor, event.position())
        event.accept()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.reset_fit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if self._fit_mode:
            self.reset_fit()


class ImageViewerDialog(QDialog):
    """无边框、深色、全屏的只读大图查看弹窗。"""

    def __init__(
        self,
        preview_path: str | Path,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("imageViewer")
        self.setWindowTitle("查看例图")
        self.setWindowFlags(
            Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint
        )
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setStyleSheet(
            """
            QDialog#imageViewer { background-color: #101010; }
            QFrame#viewerBar { background-color: #181818; }
            QGraphicsView#imageGraphicsView {
                background-color: #101010;
                border: none;
            }
            QLabel#viewerHint { color: #e2e2e2; }
            QLabel#viewerZoom { color: #bdbdbd; }
            QPushButton#viewerResetButton, QPushButton#viewerCloseButton {
                color: #f2f2f2;
                background-color: #2a2a2a;
                border: 1px solid #555555;
                border-radius: 4px;
                padding: 6px 16px;
                min-height: 20px;
            }
            QPushButton#viewerResetButton:hover,
            QPushButton#viewerCloseButton:hover {
                background-color: #3a3a3a;
            }
            """
        )

        self._source_path = Path(preview_path)
        self._source_pixmap = QPixmap(str(self._source_path))

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        bar = QFrame()
        bar.setObjectName("viewerBar")
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(20, 10, 20, 10)
        bar_layout.setSpacing(12)

        self.hint_label = QLabel("滚轮缩放 · 按住左键拖动 · 双击画面或按 Esc 退出")
        self.hint_label.setObjectName("viewerHint")
        self.hint_label.setWordWrap(True)

        self.zoom_label = QLabel("适应窗口")
        self.zoom_label.setObjectName("viewerZoom")
        self.zoom_label.setMinimumWidth(128)
        self.zoom_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )

        self.reset_button = QPushButton("适应窗口")
        self.reset_button.setObjectName("viewerResetButton")
        self.close_button = QPushButton("关闭")
        self.close_button.setObjectName("viewerCloseButton")
        self.reset_button.clicked.connect(self.reset_view)
        self.close_button.clicked.connect(self.close)

        bar_layout.addWidget(self.hint_label, 1)
        bar_layout.addWidget(self.zoom_label, 0)
        bar_layout.addWidget(self.reset_button, 0)
        bar_layout.addWidget(self.close_button, 0)

        self.view = ZoomableView(self._source_pixmap)
        self.view.zoom_changed.connect(self._update_zoom_label)
        self._escape_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self._escape_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self._escape_shortcut.activated.connect(self.close)
        root.addWidget(bar)
        root.addWidget(self.view, 1)

    @property
    def source_path(self) -> Path:
        return self._source_path

    @property
    def has_pixmap(self) -> bool:
        return not self._source_pixmap.isNull()

    def reset_view(self) -> None:
        self.view.reset_fit()

    def _update_zoom_label(self, zoom: float) -> None:
        percent = round(zoom * 100)
        if self.view.fit_mode:
            self.zoom_label.setText(f"适应窗口 · {percent}%")
        else:
            self.zoom_label.setText(f"缩放 · {percent}%")

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.view.reset_fit()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            event.accept()
            self.close()
            return
        super().keyPressEvent(event)
