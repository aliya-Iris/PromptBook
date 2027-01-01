"""只从预览目录加载与缩放图片的界面小工具。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from PySide6.QtCore import QMimeData, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from image_utils import SUPPORTED_EXTENSIONS, get_previews_dir, preview_path


@dataclass(frozen=True)
class DroppedImageCheck:
    """外部拖入文件 URL 的校验结果。"""

    status: Literal["ok", "ignore", "multiple", "unsupported"]
    path: str = ""


def inspect_dropped_image_urls(
    mime_data: QMimeData | None,
) -> DroppedImageCheck:
    """检查拖放数据是否为单张受支持的本地图片文件。"""
    if mime_data is None or not mime_data.hasUrls():
        return DroppedImageCheck("ignore")
    local_paths = [
        url.toLocalFile() for url in mime_data.urls() if url.isLocalFile()
    ]
    if not local_paths:
        return DroppedImageCheck("ignore")
    if len(local_paths) > 1:
        return DroppedImageCheck("multiple")
    candidate = Path(local_paths[0])
    if (
        candidate.is_file()
        and candidate.suffix.lower() in SUPPORTED_EXTENSIONS
    ):
        return DroppedImageCheck("ok", str(candidate))
    return DroppedImageCheck("unsupported")


def load_preview_pixmap(
    preview_filename: str,
    previews_dir: str | Path | None = None,
) -> QPixmap | None:
    """只从 data/previews 读取预览图；缺失、损坏或文件名不合法返回 None。"""
    if not preview_filename:
        return None
    base = previews_dir if previews_dir is not None else get_previews_dir()
    try:
        path = preview_path(preview_filename, base)
    except ValueError:
        return None
    if not path.is_file():
        return None
    pixmap = QPixmap(str(path))
    if pixmap.isNull():
        return None
    return pixmap


def _target_size(box: QSize, dpr: float) -> QSize:
    return QSize(
        max(1, round(box.width() * dpr)),
        max(1, round(box.height() * dpr)),
    )


def fit_pixmap(pixmap: QPixmap, box: QSize, dpr: float = 1.0) -> QPixmap:
    """等比完整缩放到框内，不裁切、不拉伸。"""
    if pixmap.isNull() or box.width() <= 0 or box.height() <= 0:
        return QPixmap()
    scaled = pixmap.scaled(
        _target_size(box, dpr),
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    scaled.setDevicePixelRatio(dpr)
    return scaled


def cover_pixmap(pixmap: QPixmap, box: QSize, dpr: float = 1.0) -> QPixmap:
    """等比铺满目标框后居中裁剪，用于列表缩略图，不拉伸。"""
    if pixmap.isNull() or box.width() <= 0 or box.height() <= 0:
        return QPixmap()
    target = _target_size(box, dpr)
    scaled = pixmap.scaled(
        target,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    x_offset = max(0, (scaled.width() - target.width()) // 2)
    y_offset = max(0, (scaled.height() - target.height()) // 2)
    cropped = scaled.copy(
        QRect(x_offset, y_offset, target.width(), target.height())
    )
    cropped.setDevicePixelRatio(dpr)
    return cropped


class RoundedCoverLabel(QWidget):
    """卡片圆角缩略图：等比铺满后居中裁切，不拉伸、不读原图路径。"""

    clicked = Signal()

    def __init__(
        self,
        pixmap: QPixmap | None = None,
        placeholder_text: str = "未配图",
        parent: QWidget | None = None,
        *,
        radius: float = 12.0,
        height: int = 186,
    ) -> None:
        super().__init__(parent)
        self._pixmap = QPixmap(pixmap) if pixmap is not None else QPixmap()
        self._placeholder_text = placeholder_text
        self._radius = radius
        self.setObjectName("cardThumbnail")
        self.setFixedHeight(height)
        self.setMinimumWidth(180)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("点击进入详情")

    @property
    def has_pixmap(self) -> bool:
        return not self._pixmap.isNull()

    def set_pixmap(self, pixmap: QPixmap | None) -> None:
        self._pixmap = QPixmap(pixmap) if pixmap is not None else QPixmap()
        self.update()

    def pixmap(self) -> QPixmap:
        return self._pixmap

    def set_placeholder_text(self, text: str) -> None:
        self._placeholder_text = text
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        bounds = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(bounds, self._radius, self._radius)
        painter.save()
        painter.setClipPath(path)
        if self._pixmap.isNull():
            painter.fillRect(self.rect(), self.palette().color(self.backgroundRole()))
            painter.setPen(self.palette().color(self.foregroundRole()))
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                self._placeholder_text,
            )
        else:
            source = QRectF(self._pixmap.rect())
            target_ratio = self.width() / max(1, self.height())
            source_ratio = source.width() / max(1.0, source.height())
            if source_ratio > target_ratio:
                crop_width = source.height() * target_ratio
                source.setLeft(source.left() + (source.width() - crop_width) / 2)
                source.setWidth(crop_width)
            elif source_ratio < target_ratio:
                crop_height = source.width() / target_ratio
                source.setTop(source.top() + (source.height() - crop_height) / 2)
                source.setHeight(crop_height)
            painter.drawPixmap(bounds, self._pixmap, source)
        painter.restore()
        painter.setPen(QPen(QColor(128, 128, 128, 72), 1))
        painter.drawPath(path)
        painter.end()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self.rect().contains(event.position().toPoint())
        ):
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)
