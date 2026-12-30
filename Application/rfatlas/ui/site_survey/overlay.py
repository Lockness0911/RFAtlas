"""Survey map overlays — room names, wall guide lines."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPen, QTransform
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsLineItem,
    QGraphicsSimpleTextItem,
)

from rfatlas.floorplans.coords import model_to_scene
from rfatlas.floorplans.geometry import room_bounds
from rfatlas.floorplans.models import Floor, Point2D, Room
from rfatlas.surveys.positioning import guide_segments_rect


class RoomNameOverlay(QGraphicsItem):
    """Room label anchored in metre scene space; text stays readable (040.4b)."""

    def __init__(self, room: Room):
        super().__init__()
        self._room = room
        self.setZValue(15)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self._label = QGraphicsSimpleTextItem(room.name or "Room", self)
        self._label.setVisible(False)
        self._label.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self._place()

    def _place(self) -> None:
        xmin, ymin, xmax, ymax = room_bounds(self._room)
        cx = (xmin + xmax) / 2
        cy = (ymin + ymax) / 2
        self.prepareGeometryChange()
        self.setPos(model_to_scene(Point2D(cx, cy)))
        self._label.setText(self._room.name or "Room")

    def boundingRect(self):
        xmin, ymin, xmax, ymax = room_bounds(self._room)
        w = max(3.2, (xmax - xmin) * 0.8)
        h = max(1.6, (ymax - ymin) * 0.5)
        return QRectF(-w / 2, -h / 2, w, h)

    def paint(self, painter, option, widget=None):
        text = self._room.name or "Room"
        painter.save()
        device_pos = painter.transform().map(QPointF(0, 0))
        shift = 0.0
        scene = self.scene()
        if scene is not None:
            from rfatlas.ui.site_survey.items import SurveyPointItem

            for item in scene.items():
                if isinstance(item, SurveyPointItem):
                    dx = item.scenePos().x() - self.scenePos().x()
                    dy = item.scenePos().y() - self.scenePos().y()
                    if (dx * dx + dy * dy) ** 0.5 < 0.7:
                        shift = 16.0
                        break
        painter.setTransform(QTransform())
        font = QFont()
        size = 10
        device = painter.device()
        if device is not None and min(device.width(), device.height()) < 520:
            size = 8
        font.setPointSize(size)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QPen(QColor("#1e293b")))
        metrics = painter.fontMetrics()
        br = metrics.boundingRect(text)
        painter.drawText(
            int(device_pos.x() - br.width() / 2),
            int(device_pos.y() + br.height() / 3 + shift),
            text,
        )
        painter.restore()

    def refresh(self, room: Room) -> None:
        self._room = room
        self._place()
        self.update()


class WallGuideOverlay:
    """Dashed metre-space lines from active point to room walls."""

    def __init__(self):
        self._lines: list[QGraphicsLineItem] = []

    def clear(self, scene) -> None:
        for line in self._lines:
            scene.removeItem(line)
        self._lines.clear()

    def show_for_point(self, scene, room: Room | None, x_m: float, y_m: float) -> None:
        self.clear(scene)
        if not room:
            return
        pen = QPen(QColor("#2563eb"), 0.03, Qt.PenStyle.DashLine)
        for a, b in guide_segments_rect(room, x_m, y_m):
            item = QGraphicsLineItem(
                model_to_scene(a).x(),
                model_to_scene(a).y(),
                model_to_scene(b).x(),
                model_to_scene(b).y(),
            )
            item.setPen(pen)
            item.setZValue(28)
            item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            scene.addItem(item)
            self._lines.append(item)


def sync_room_labels(scene, floor: Floor | None, items: list[RoomNameOverlay]) -> list[RoomNameOverlay]:
    for item in list(items):
        try:
            item_scene = item.scene()
            if item_scene is not None:
                item_scene.removeItem(item)
        except RuntimeError:
            pass
    items.clear()
    if not floor:
        return items
    for room in floor.rooms:
        label = RoomNameOverlay(room)
        scene.addItem(label)
        items.append(label)
    return items