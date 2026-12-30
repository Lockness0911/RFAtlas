"""Graphics items — scene coords (+Y down), model stored with +Y north."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import QGraphicsItem, QGraphicsObject, QGraphicsRectItem, QGraphicsSimpleTextItem

from rfatlas.floorplans.coords import model_to_scene, scene_to_model
from rfatlas.floorplans.geometry import room_bounds, room_dimensions
from rfatlas.floorplans.layout_builder import room_label_text
from rfatlas.floorplans.models import AccessPoint, Opening, Point2D, Room, Wall

KIND = 0
OID = 1


def room_scene_rect(room: Room) -> tuple[QPointF, float, float]:
    x0, y0, x1, y1 = room_bounds(room)
    w, h = x1 - x0, y1 - y0
    return QPointF(x0, -y1), w, h


def room_from_scene_rect(pos: QPointF, w: float, h: float) -> list[Point2D]:
    from rfatlas.floorplans.geometry import rect_vertices

    xmin, ymax_scene = pos.x(), pos.y()
    ymax_model = -ymax_scene
    ymin_model = ymax_model - h
    return rect_vertices(xmin, ymin_model, xmin + w, ymax_model)


class _EditorRef:
    """Typing shim; real editor passed at runtime."""

    def select_room(self, room_id: str) -> None: ...
    def finish_drag(self) -> None: ...
    def begin_room_drag(self, room_id: str) -> None: ...


def _device_map(painter, item: QGraphicsItem, point: QPointF) -> QPointF:
    return painter.transform().map(item.mapFromScene(item.mapToScene(point)))


def floor_plan_label_layout(host: QGraphicsItem, scene, painter) -> dict[str, QRectF]:
    """Place floor-plan room names in device space without overlapping."""
    if scene is None:
        return {}

    def to_device(item: QGraphicsItem, local: QPointF) -> QPointF:
        return painter.transform().map(host.mapFromScene(item.mapToScene(local)))

    font = QFont("Sans Serif", 9)
    font.setBold(True)
    painter.save()
    painter.setFont(font)
    metrics = painter.fontMetrics()
    painter.restore()
    rooms = [item for item in scene.items() if isinstance(item, RoomItem)]
    rooms.sort(key=lambda item: item.room.room_id or "")
    placed: dict[str, QRectF] = {}
    occupied: list[QRectF] = []
    equipment_font = QFont("Sans Serif", 8)
    painter.save()
    painter.setFont(equipment_font)
    equipment_metrics = painter.fontMetrics()
    painter.restore()
    for item in scene.items():
        if not isinstance(item, AccessPointItem):
            continue
        centre = to_device(item, QPointF(0, 0))
        edge = to_device(item, QPointF(0.36, 0))
        radius = max(12.0, math.hypot(edge.x() - centre.x(), edge.y() - centre.y()) + 4)
        label = item.ap.label or ("Router" if item.ap.kind == "router" else "Mesh AP")
        br = equipment_metrics.boundingRect(label)
        occupied.append(
            QRectF(centre.x() + radius, centre.y() - br.height() / 2 - 2, br.width() + 8, br.height() + 4)
        )
        occupied.append(QRectF(centre.x() - radius, centre.y() - radius, radius * 2, radius * 2))

    def _fits(rect: QRectF) -> bool:
        padded = rect.adjusted(-3, -3, 3, 3)
        return not any(padded.intersects(other) for other in occupied)

    for room in rooms:
        text = room.room.name or "Room"
        br = metrics.boundingRect(text)
        centre = to_device(room, room.rect().center())
        width = br.width() + 4
        height = br.height() + 2
        origin = QRectF(centre.x() - width / 2, centre.y() - height / 2, width, height)
        candidates = [origin]
        for step in range(1, 8):
            dy = step * (height + 3)
            dx = step * (width * 0.35 + 8)
            candidates.extend(
                [
                    origin.translated(0, dy),
                    origin.translated(0, -dy),
                    origin.translated(dx, 0),
                    origin.translated(-dx, 0),
                    origin.translated(dx, dy),
                    origin.translated(-dx, dy),
                ]
            )
        chosen = origin
        for candidate in candidates:
            if _fits(candidate):
                chosen = candidate
                break
        placed[room.room.room_id] = chosen
        occupied.append(chosen)
    return placed


class RoomItem(QGraphicsRectItem):
    _SURVEY_FILL = QColor(254, 249, 195, 220)
    _SURVEY_STROKE = QColor("#57534e")

    def __init__(self, room: Room, editor):
        self.room = room
        self.editor = editor
        origin, w, h = room_scene_rect(room)
        super().__init__(0, 0, w, h)
        self.setPos(origin)
        self.setBrush(QBrush(self._SURVEY_FILL))
        self.setPen(QPen(self._SURVEY_STROKE, 0.1))
        self._paint_fill = True
        survey = getattr(editor, "survey_display_mode", False) or getattr(
            editor, "geometry_read_only", False
        )
        if survey:
            self.setFlags(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
            self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        else:
            self.setFlags(
                QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
                | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
                | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
            )
        self.setZValue(2)
        self.setData(KIND, "room")
        self.setData(OID, room.room_id)
        self._label = QGraphicsSimpleTextItem(room_label_text(room), self)
        self._label.setBrush(QBrush(QColor("#1c1917")))
        self._label.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
        self._label.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        # Pixel-sized text cannot be centred with metre-space offsets.
        # Room names are painted in device coordinates instead.
        self._label.setVisible(False)
        self._center_label()
        if survey:
            self.apply_survey_display(
                hide_fill=getattr(editor, "heatmap_occludes_room_fill", False)
            )

    def apply_survey_display(self, *, hide_fill: bool = False) -> None:
        """Site Survey: fixed fill; optional hide when heatmap is shown."""
        self._paint_fill = not hide_fill
        if not hide_fill:
            self.setBrush(QBrush(self._SURVEY_FILL))
        self.setPen(QPen(self._SURVEY_STROKE, 0.1))
        self.setSelected(False)
        self.update()

    def boundingRect(self) -> QRectF:
        # Device-space room names can extend beyond the metre rectangle.
        return super().boundingRect().adjusted(-3.2, -3.2, 3.2, 3.2)

    def paint(self, painter, option, widget=None) -> None:
        painter.setPen(self.pen())
        if self._paint_fill:
            painter.setBrush(self.brush())
        else:
            painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(self.rect())
        if not getattr(self.editor, "room_labels_visible", True):
            return
        text = self.room.name or "Room"
        layout = floor_plan_label_layout(self, self.scene(), painter)
        device_pos = painter.transform().map(self.rect().center())
        painter.save()
        painter.setTransform(QTransform())
        font = QFont("Sans Serif", 9)
        font.setBold(True)
        painter.setFont(font)
        placed = layout.get(self.room.room_id)
        if placed is None:
            metrics = painter.fontMetrics()
            br = metrics.boundingRect(text)
            placed = QRectF(
                device_pos.x() - br.width() / 2,
                device_pos.y() - br.height() / 2,
                br.width(),
                br.height(),
            )
        painter.setPen(QPen(QColor("#1c1917")))
        painter.drawText(placed, int(Qt.AlignmentFlag.AlignCenter), text)
        painter.restore()

    def _center_label(self) -> None:
        r = self.rect()
        center = QPointF(r.width() / 2, r.height() / 2)
        br = self._label.boundingRect()
        self._label.setPos(center.x() - br.width() / 2, center.y() - br.height() / 2)

    def itemChange(self, change, value):
        if (
            change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged
            and not self.editor._rebuilding
        ):
            pos = self.pos()
            w, h = self.rect().width(), self.rect().height()
            self.room.vertices = room_from_scene_rect(pos, w, h)
            self._center_label()
            self.editor.mark_dirty()
        return super().itemChange(change, value)

    def mousePressEvent(self, event) -> None:
        if getattr(self.editor, "geometry_read_only", False) or getattr(
            self.editor, "survey_display_mode", False
        ):
            event.ignore()
            return
        if self.editor._resizing_room_id:
            event.ignore()
            return
        self.editor.begin_room_drag(self.room.room_id)
        self.editor.select_object("room", self.room.room_id)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if getattr(self.editor, "geometry_read_only", False) or getattr(
            self.editor, "survey_display_mode", False
        ):
            event.ignore()
            return
        if self.editor._resizing_room_id:
            event.ignore()
            return
        super().mouseReleaseEvent(event)
        self.editor.finish_drag()

    def refresh(self) -> None:
        self.editor._rebuilding = True
        try:
            origin, w, h = room_scene_rect(self.room)
            self.setRect(0, 0, w, h)
            self.setPos(origin)
            self._label.setText(room_label_text(self.room))
            self._center_label()
        finally:
            self.editor._rebuilding = False


class ResizeHandle(QGraphicsRectItem):
    """Metre-space corner grip; scales with zoom like the plan."""

    _CURSORS = {
        "nw": Qt.CursorShape.SizeBDiagCursor,
        "se": Qt.CursorShape.SizeFDiagCursor,
        "ne": Qt.CursorShape.SizeFDiagCursor,
        "sw": Qt.CursorShape.SizeBDiagCursor,
    }

    def __init__(self, room_item: RoomItem, corner: str, editor):
        super().__init__(-0.1, -0.1, 0.2, 0.2)
        self.room_item = room_item
        self.corner = corner
        self.editor = editor
        self.setBrush(QBrush(QColor("#ca8a04")))
        self.setPen(QPen(QColor("#fef3c7"), 0.02))
        self.setZValue(25)
        self.setAcceptHoverEvents(True)
        self.setAcceptedMouseButtons(Qt.MouseButton.LeftButton)
        self.setCursor(self._CURSORS.get(corner, Qt.CursorShape.SizeFDiagCursor))

    def hoverEnterEvent(self, event) -> None:
        self.setCursor(self._CURSORS.get(self.corner, Qt.CursorShape.SizeFDiagCursor))
        super().hoverEnterEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            event.ignore()
            return
        event.accept()
        self.editor.begin_resize_drag(self.room_item.room.room_id, self.corner)

    def mouseMoveEvent(self, event) -> None:
        if self.editor._resizing_room_id != self.room_item.room.room_id:
            return
        event.accept()
        self.editor.resize_drag_to(
            self.room_item.room.room_id,
            self.corner,
            event.scenePos(),
        )

    def mouseReleaseEvent(self, event) -> None:
        if not self.editor._resizing_room_id:
            return
        event.accept()
        self.editor.finish_resize_drag()

    def refresh_position(self) -> None:
        x0, y0, x1, y1 = room_bounds(self.room_item.room)
        corners = {
            "nw": model_to_scene(Point2D(x0, y1)),
            "ne": model_to_scene(Point2D(x1, y1)),
            "sw": model_to_scene(Point2D(x0, y0)),
            "se": model_to_scene(Point2D(x1, y0)),
        }
        self.setPos(corners[self.corner])


class WallItem(QGraphicsObject):
    def __init__(self, wall: Wall, *, selectable: bool):
        super().__init__()
        self.wall = wall
        self.setZValue(5)
        self.setData(KIND, "wall")
        self.setData(OID, wall.wall_id)
        if selectable:
            self.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        else:
            self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)

    def boundingRect(self) -> QRectF:
        p1 = model_to_scene(self.wall.start)
        p2 = model_to_scene(self.wall.end)
        return QRectF(p1, p2).normalized().adjusted(-0.15, -0.15, 0.15, 0.15)

    def paint(self, painter, option, widget=None) -> None:
        p1 = model_to_scene(self.wall.start)
        p2 = model_to_scene(self.wall.end)
        pen = QPen(QColor("#1e293b"), max(self.wall.thickness_m, 0.14))
        if self.isSelected():
            pen.setColor(QColor("#b45309"))
        painter.setPen(pen)
        painter.drawLine(p1, p2)

    def refresh(self) -> None:
        self.prepareGeometryChange()
        self.update()


class OpeningItem(QGraphicsObject):
    def __init__(self, opening: Opening, editor):
        super().__init__()
        self.opening = opening
        self.editor = editor
        read_only = getattr(editor, "geometry_read_only", False) or getattr(
            editor, "survey_display_mode", False
        )
        if read_only:
            self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        else:
            self.setFlags(
                QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
                | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
                | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
            )
        self.setZValue(8)
        self.setData(KIND, opening.kind)
        self.setData(OID, opening.opening_id)
        self._apply_pose()

    def _apply_pose(self) -> None:
        self.setPos(model_to_scene(self.opening.position))
        self.setRotation(-self.opening.angle_deg)

    def boundingRect(self) -> QRectF:
        w = self.opening.width_m
        return QRectF(-w / 2 - 0.4, -0.7, w + 0.8, 1.4)

    def paint(self, painter, option, widget=None) -> None:
        w = self.opening.width_m
        sel = self.isSelected()
        if self.opening.kind == "door":
            painter.setPen(QPen(QColor("#b45309" if sel else "#1e293b"), 0.1))
            painter.drawLine(QPointF(-w / 2, 0), QPointF(w / 2, 0))
            swing = -90 if self.opening.swing_flip else 90
            painter.setPen(QPen(QColor("#d97706"), 0.05))
            painter.drawArc(QRectF(-w / 2, -w / 2, w, w), 0, swing * 16)
        elif self.opening.kind == "window":
            painter.setPen(QPen(QColor("#2563eb" if sel else "#1e3a8a"), 0.08))
            painter.drawRect(QRectF(-w / 2, -0.12, w, 0.24))
            painter.drawLine(QPointF(-w / 2, -0.06), QPointF(w / 2, -0.06))
            painter.drawLine(QPointF(-w / 2, 0.06), QPointF(w / 2, 0.06))
        else:
            painter.setPen(QPen(QColor("#7c3aed"), 0.08, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(-w / 2, 0), QPointF(w / 2, 0))

    def itemChange(self, change, value):
        if (
            change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged
            and not self.editor._rebuilding
        ):
            self.opening.position = scene_to_model(self.pos())
            self.editor.mark_dirty()
        return super().itemChange(change, value)

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        self.editor.finish_drag()

    def refresh(self) -> None:
        self.prepareGeometryChange()
        self._apply_pose()
        self.update()


class AccessPointItem(QGraphicsObject):
    def __init__(self, ap: AccessPoint, editor):
        super().__init__()
        self.ap = ap
        self.editor = editor
        read_only = getattr(editor, "geometry_read_only", False) or getattr(
            editor, "survey_display_mode", False
        )
        if read_only:
            self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        else:
            self.setFlags(
                QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
                | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
                | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
            )
        self.setZValue(10)
        self.setData(KIND, ap.kind)
        self.setData(OID, ap.ap_id)
        self._label = QGraphicsSimpleTextItem(
            ap.label or ("Router" if ap.kind == "router" else "Mesh AP"), self
        )
        self._label.setVisible(False)
        self._label.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self._apply_pose()

    def _apply_pose(self) -> None:
        self.setPos(model_to_scene(self.ap.position))
        self.setRotation(-self.ap.rotation_deg)
        self._label.setText(self.ap.label or ("Router" if self.ap.kind == "router" else "Mesh AP"))

    def boundingRect(self) -> QRectF:
        return QRectF(-2.4, -2.4, 4.8, 4.8)

    def paint(self, painter, option, widget=None) -> None:
        color = QColor("#16a34a" if self.ap.kind == "router" else "#0d9488")
        if self.isSelected():
            color = QColor("#ca8a04")
        painter.setBrush(QBrush(color))
        painter.setPen(QPen(QColor("#14532d"), 0.05))
        painter.drawEllipse(QRectF(-0.32, -0.32, 0.64, 0.64))
        text = self.ap.label or ("Router" if self.ap.kind == "router" else "Mesh AP")
        painter.save()
        device_pos = painter.transform().map(QPointF(0, 0))
        edge = painter.transform().map(QPointF(0.36, 0))
        radius = max(
            12.0,
            math.hypot(edge.x() - device_pos.x(), edge.y() - device_pos.y()) + 4,
        )
        painter.setTransform(QTransform())
        font = QFont("Sans Serif", 8)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        br = metrics.boundingRect(text)
        tx = int(device_pos.x() + radius + 2)
        ty = int(device_pos.y() - br.height() / 2)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(255, 255, 255, 200)))
        painter.drawRoundedRect(QRectF(tx - 2, ty - 1, br.width() + 6, br.height() + 3), 3, 3)
        painter.setPen(QPen(QColor("#14532d")))
        painter.drawText(tx, int(device_pos.y() + br.height() / 3), text)
        painter.restore()

    def itemChange(self, change, value):
        if (
            change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged
            and not self.editor._rebuilding
        ):
            self.ap.position = scene_to_model(self.pos())
            self._apply_pose()
            self.editor.mark_dirty()
        return super().itemChange(change, value)

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        self.editor.finish_drag()