"""Heatmap raster aligned to floor-plan scene coordinates (metre space)."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QColor
from PySide6.QtWidgets import QGraphicsPixmapItem


class HeatmapLayerItem(QGraphicsPixmapItem):
    """Semi-transparent heatmap; sits above grid, below walls/labels (z≈3)."""

    def __init__(self):
        super().__init__()
        self.setZValue(3)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setOpacity(0.72)

    def set_raster(self, image: QImage, scene_rect: QRectF) -> None:
        from PySide6.QtGui import QPixmap

        pix = QPixmap.fromImage(image)
        self.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.setPixmap(pix)
        self.setOffset(0, 0)
        self.setPos(scene_rect.left(), scene_rect.top())
        sx = scene_rect.width() / max(pix.width(), 1)
        sy = scene_rect.height() / max(pix.height(), 1)
        from PySide6.QtGui import QTransform

        self.setTransformOriginPoint(0, 0)
        self.setTransform(QTransform.fromScale(sx, sy))

    def clear_layer(self) -> None:
        from PySide6.QtGui import QPixmap

        self.setPixmap(QPixmap())


def blank_heatmap_image(w: int, h: int) -> QImage:
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    return img


def fill_test_gradient(image: QImage) -> None:
    """Synthetic gradient for UI tests (not real RF data)."""
    w, h = image.width(), image.height()
    painter = QPainter(image)
    for y in range(h):
        for x in range(w):
            t = (x / max(w - 1, 1) + y / max(h - 1, 1)) / 2
            painter.setPen(QColor(int(255 * t), 80, int(255 * (1 - t)), 180))
            painter.drawPoint(x, y)
    painter.end()