"""Selectable floor plan graphics items (metres stored, scene +Y down)."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QTransform,
)
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsObject,
    QGraphicsRectItem,
    QGraphicsSimpleTextItem,
)

from rfatlas.floorplans.coords import model_to_scene, scene_to_model
from rfatlas.floorplans.geometry import room_bounds, room_dimensions, snap_value
from rfatlas.floorplans.layout_builder import room_label_text
from rfatlas.floorplans.models import AccessPoint, Opening, Point2D, Room, Wall

KIND_KEY = 0
ID_KEY = 1
PARENT_ROOM_KEY = 2


class UprightLabel(QGraphicsSimpleTextItem):
    """Screen-upright label; clicks select the parent plan item."""

    def __init__(self, text: str, owner: QGraphicsObject):
        super().__init__(text, owner)
        self._owner = owner
        self.setBrush(QBrush(QColor("#1e293b")))
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)
        self.setAcceptedMouseButtons(Qt.MouseButton.LeftButton)

    def mousePressEvent(self, event) -> None:
        owner = self._owner
        if hasattr(owner, "canvas"):
            if isinstance(owner, PlanRoomItem):
                owner.canvas.begin_room_drag(owner.room.room_id)
            owner.canvas.activate_select_tool()
            owner.canvas.select_item(owner)
        event.accept()

    def reposition(self, scene_anchor: QRectF) -> None:
        self.setPos(scene_anchor.center().x() - self.boundingRect().width() / 2, scene_anchor.center().y())


class PlanRoomItem(QGraphicsObject):
    kind = "room"

    def __init__(self, room: Room, canvas):
        super().__init__()
        self.room = room
        self.canvas = canvas
        self._origin = QPointF()
        self._poly_scene = QPolygonF()
        self._label = UprightLabel(room_label_text(room), self)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.setZValue(2)
        self.setData(KIND_KEY, "room")
        self.setData(ID_KEY, room.room_id)
        self._sync_from_model()

    def object_id(self) -> str:
        return self.room.room_id

    def _sync_from_model(self) -> None:
        xmin, ymin, xmax, ymax = room_bounds(self.room)
        self._origin = model_to_scene(Point2D(xmin, ymin))
        self._poly_scene = QPolygonF(
            [model_to_scene(v) for v in self.room.vertices]
        )
        self.setPos(self._origin)
        local = QPolygonF()
        for i in range(self._poly_scene.count()):
            pt = self._poly_scene.at(i)
            local.append(pt - self._origin)
        self._poly_local = local
        self._label.setText(room_label_text(self.room))
        w, h = room_dimensions(self.room)
        rect = QRectF(
            self._origin.x(),
            self._origin.y() - h,
            w,
            h,
        )
        self._label.reposition(rect)
        self.prepareGeometryChange()

    def boundingRect(self) -> QRectF:
        return self._poly_local.boundingRect().adjusted(-0.15, -0.15, 0.15, 0.15)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addPolygon(self._poly_local)
        path.closeSubpath()
        return path

    def paint(self, painter: QPainter, option, widget=None) -> None:
        sel = self.isSelected()
        fill = QColor(254, 243, 199, 200 if not sel else 230)
        border = QColor("#ca8a04" if sel else "#78716c")
        w = 0.14 if sel else 0.1
        painter.setBrush(QBrush(fill))
        painter.setPen(QPen(border, w))
        painter.drawPolygon(self._poly_local)

    def itemChange(self, change, value):
        if (
            change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged
            and not self.canvas.rebuilding
        ):
            self.canvas.on_room_moved(self.room.room_id, self.pos())
        return super().itemChange(change, value)

    def mousePressEvent(self, event) -> None:
        self.canvas.begin_room_drag(self.room.room_id)
        self.canvas.activate_select_tool()
        self.canvas.select_item(self)
        super().mousePressEvent(event)

    def apply_model(self, room: Room) -> None:
        self.room = room
        self._sync_from_model()


class PlanWallItem(QGraphicsObject):
    kind = "wall"

    def __init__(self, wall: Wall, *, selectable: bool):
        super().__init__()
        self.wall = wall
        self.setZValue(5)
        self.setData(KIND_KEY, "wall")
        self.setData(ID_KEY, wall.wall_id)
        if selectable:
            self.setFlags(
                QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
                | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            )

    def object_id(self) -> str:
        return self.wall.wall_id

    def boundingRect(self) -> QRectF:
        p1 = model_to_scene(self.wall.start)
        p2 = model_to_scene(self.wall.end)
        return QRectF(p1, p2).normalized().adjusted(-0.2, -0.2, 0.2, 0.2)

    def shape(self) -> QPainterPath:
        p1 = model_to_scene(self.wall.start)
        p2 = model_to_scene(self.wall.end)
        path = QPainterPath()
        path.addRect(self.boundingRect())
        return path

    def paint(self, painter, option, widget=None) -> None:
        p1 = model_to_scene(self.wall.start)
        p2 = model_to_scene(self.wall.end)
        t = max(self.wall.thickness_m, 0.12)
        pen = QPen(QColor("#334155"), t)
        if self.isSelected():
            pen.setColor(QColor("#ca8a04"))
            pen.setWidthF(t + 0.04)
        painter.setPen(pen)
        painter.drawLine(p1, p2)


class _OpeningSymbolItem(QGraphicsObject):
    def __init__(self, opening: Opening, canvas, kind: str):
        super().__init__()
        self.opening = opening
        self.canvas = canvas
        self.symbol_kind = kind
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.setZValue(8)
        self.setData(KIND_KEY, kind)
        self.setData(ID_KEY, opening.opening_id)
        self._sync_pose()

    def object_id(self) -> str:
        return self.opening.opening_id

    def _sync_pose(self) -> None:
        self.setPos(model_to_scene(self.opening.position))
        self.setRotation(-float(self.opening.angle_deg))

    def boundingRect(self) -> QRectF:
        w = self.opening.width_m
        return QRectF(-w / 2 - 0.5, -0.8, w + 1.0, 1.6)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addRect(self.boundingRect())
        return path

    def paint(self, painter, option, widget=None) -> None:
        w = self.opening.width_m
        sel = self.isSelected()
        wall_pen = QPen(QColor("#ca8a04" if sel else "#1e293b"), 0.12)
        painter.setPen(wall_pen)
        if self.symbol_kind == "door":
            painter.drawLine(QPointF(-w / 2, 0), QPointF(w / 2, 0))
            swing = -90 if self.opening.swing_flip else 90
            painter.setPen(QPen(QColor("#b45309" if sel else "#d97706"), 0.05))
            painter.drawArc(
                QRectF(-w / 2, -w / 2, w, w),
                0 if swing > 0 else -90 * 16,
                swing * 16,
            )
            painter.setPen(QPen(QColor("#92400e"), 0.06))
            painter.drawLine(QPointF(-w / 2, 0), QPointF(-w / 2, 0))
        elif self.symbol_kind == "window":
            painter.drawLine(QPointF(-w / 2, -0.08), QPointF(w / 2, -0.08))
            painter.drawLine(QPointF(-w / 2, 0.08), QPointF(w / 2, 0.08))
            painter.drawRect(QRectF(-w / 2, -0.12, w, 0.24))
        else:
            pen = QPen(QColor("#7c3aed"), 0.1, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawLine(QPointF(-w / 2, 0), QPointF(w / 2, 0))

    def itemChange(self, change, value):
        if (
            change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged
            and not self.canvas.rebuilding
        ):
            self.canvas.on_opening_moved(self.opening.opening_id, self.pos())
        return super().itemChange(change, value)

    def mousePressEvent(self, event) -> None:
        self.canvas.activate_select_tool()
        self.canvas.select_item(self)
        super().mousePressEvent(event)


class PlanAccessPointItem(QGraphicsObject):
    kind = "ap"

    def __init__(self, ap: AccessPoint, canvas):
        super().__init__()
        self.ap = ap
        self.canvas = canvas
        self._label = UprightLabel(ap.label or ("Router" if ap.kind == "router" else "Mesh AP"), self)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.setZValue(10)
        kind = ap.kind
        self.setData(KIND_KEY, kind)
        self.setData(ID_KEY, ap.ap_id)
        self._sync_pose()

    def object_id(self) -> str:
        return self.ap.ap_id

    def _sync_pose(self) -> None:
        self.setPos(model_to_scene(self.ap.position))
        self.setRotation(-self.ap.rotation_deg)
        rect = QRectF(self.pos().x() - 0.4, self.pos().y() - 0.4, 0.8, 0.8)
        self._label.setText(self.ap.label or ("Router" if self.ap.kind == "router" else "Mesh AP"))
        self._label.reposition(rect)

    def boundingRect(self) -> QRectF:
        return QRectF(-0.55, -0.55, 1.1, 1.1)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addEllipse(self.boundingRect())
        return path

    def paint(self, painter, option, widget=None) -> None:
        sel = self.isSelected()
        color = QColor("#16a34a" if self.ap.kind == "router" else "#0d9488")
        if sel:
            color = QColor("#ca8a04")
        painter.setBrush(QBrush(color))
        painter.setPen(QPen(QColor("#14532d"), 0.05))
        painter.drawEllipse(QRectF(-0.35, -0.35, 0.7, 0.7))
        painter.setPen(QPen(Qt.GlobalColor.white, 0.04))
        for ang in (0, 45, 90, 135):
            painter.drawArc(
                QRectF(-0.45, -0.45, 0.9, 0.9),
                ang * 16,
                60 * 16,
            )

    def itemChange(self, change, value):
        if (
            change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged
            and not self.canvas.rebuilding
        ):
            self.canvas.on_ap_moved(self.ap.ap_id, self.pos())
        return super().itemChange(change, value)

    def mousePressEvent(self, event) -> None:
        self.canvas.activate_select_tool()
        self.canvas.select_item(self)
        super().mousePressEvent(event)


class ResizeHandle(QGraphicsRectItem):
    def __init__(self, room_item: PlanRoomItem, corner: str, canvas):
        super().__init__(-0.12, -0.12, 0.24, 0.24)
        self.room_item = room_item
        self.corner = corner
        self.canvas = canvas
        self.setBrush(QBrush(QColor("#ca8a04")))
        self.setPen(QPen(QColor("#fef3c7"), 0.03))
        self.setZValue(20)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.setAcceptHoverEvents(True)

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            self.canvas.on_resize_handle(self.room_item.room.room_id, self.corner, self.pos())
        return super().itemChange(change, value)


from PySide6.QtCore import QPointF