"""Survey point markers on floor plan scene (metre space + pixel labels)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsItem,
)

from rfatlas.floorplans.coords import model_to_scene
from rfatlas.floorplans.models import Point2D, Room
from rfatlas.surveys.models import PointKind, PointStatus, SurveyPoint
from rfatlas.ui.site_survey.label_layout import PlacedLabel, place_measurement_labels

KIND = 9
PID = 10

_STATUS_COLORS = {
    PointStatus.PENDING.value: QColor("#94a3b8"),
    PointStatus.ACQUIRING.value: QColor("#f59e0b"),
    PointStatus.COMPLETED.value: QColor("#16a34a"),
    PointStatus.PARTIAL.value: QColor("#d97706"),
    PointStatus.FAILED.value: QColor("#dc2626"),
}
_CONFIRMED_COLOR = QColor("#0d9488")


def _marker_label(point: SurveyPoint) -> str:
    text = point.label or point.point_id[-6:]
    if " - " in text:
        return text.split(" - ", 1)[0]
    return text


def _scene_to_device(item: QGraphicsItem, painter, scene_pt: QPointF) -> QPointF:
    return painter.transform().map(item.mapFromScene(scene_pt))


def _label_font(painter) -> QFont:
    size = 9
    device = painter.device()
    if device is not None:
        short = min(max(device.width(), 1), max(device.height(), 1))
        if short < 520:
            size = 7
        elif short < 760:
            size = 8
        else:
            size = max(9, min(16, int(round(9 * short / 720.0))))
    font = QFont("Sans Serif", size)
    font.setBold(True)
    return font


class MeasurementLabelItem(QGraphicsItem):
    """Measurement name anchored to its marker in device pixels."""

    def __init__(self, marker: "SurveyPointItem"):
        super().__init__()
        self.marker = marker
        self._visible = True
        self.setZValue(34)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemHasNoContents, False)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)
        self.setData(KIND, "survey_label")
        self.setData(PID, marker.point.point_id)

    def boundingRect(self) -> QRectF:
        # Device-space text can extend well beyond the marker in scene units.
        return QRectF(-8.0, -8.0, 16.0, 16.0)

    def shape(self) -> QPainterPath:
        # Labels must not steal marker hit-testing after selection changes.
        return QPainterPath()

    def isVisible(self) -> bool:  # noqa: N802 - Qt API plus test compatibility
        return self._visible and super().isVisible()

    def set_label_visible(self, visible: bool) -> None:
        self._visible = visible
        self.setVisible(visible)
        self.update()

    def paint(self, painter, option, widget=None) -> None:
        if not self._visible:
            return
        scene = self.scene()
        if scene is None:
            return
        labels = [
            item
            for item in scene.items()
            if isinstance(item, MeasurementLabelItem) and item._visible
        ]
        labels.sort(key=lambda item: item.marker.point.point_id)
        if not labels:
            return
        font = _label_font(painter)
        painter.save()
        painter.setFont(font)
        metrics = painter.fontMetrics()
        requests = []
        for item in labels:
            text = _marker_label(item.marker.point)
            br = metrics.boundingRect(text)
            tw = br.width() + 10
            th = br.height() + 6
            marker_dev = _scene_to_device(self, painter, item.marker.scenePos())
            requests.append((text, marker_dev, tw, th))
        obstacles = _device_obstacles(self, scene, painter)
        walls = _device_walls(self, scene, painter)
        rooms = _device_rooms(self, scene, painter)
        bounds = None
        device = painter.device()
        if device is not None:
            bounds = QRectF(0, 0, device.width(), device.height())
        placed = place_measurement_labels(requests, obstacles, walls, bounds, rooms)
        if not bool(scene.property("rfatlas_export_render")):
            room_rects = _room_name_paint_rects(self, scene, painter)
            equipment_rects = _equipment_label_rects(self, scene, painter)
            placed = _nudge_onscreen_overlaps(
                placed,
                bounds,
                obstacles + room_rects + equipment_rects,
            )
        painter.setTransform(QTransform())
        for item, layout in zip(labels, placed):
            if item is not self:
                continue
            if layout.connector:
                painter.setPen(QPen(QColor("#334155"), 1.2))
                painter.drawLine(layout.marker, layout.rect.center())
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor(255, 255, 255, 210)))
            painter.drawRoundedRect(layout.rect, 3, 3)
            painter.setPen(QPen(QColor("#0f172a")))
            painter.drawText(layout.rect, int(Qt.AlignmentFlag.AlignCenter), layout.text)
        painter.restore()


def _device_obstacles(host: QGraphicsItem, scene, painter) -> list[QRectF]:
    obstacles: list[QRectF] = []
    from rfatlas.ui.floor_plan.scene_items import AccessPointItem
    from rfatlas.ui.site_survey.overlay import RoomNameOverlay

    room_size = 10
    device = painter.device()
    if device is not None and min(device.width(), device.height()) < 520:
        room_size = 8
    room_font = QFont("Sans Serif", room_size)
    room_font.setBold(True)
    painter.save()
    painter.setFont(room_font)
    room_metrics = painter.fontMetrics()
    painter.restore()
    ap_font = QFont("Sans Serif", 8)
    painter.save()
    painter.setFont(ap_font)
    ap_metrics = painter.fontMetrics()
    painter.restore()

    for item in scene.items():
        if isinstance(item, RoomNameOverlay):
            room: Room = item._room
            text = room.name or "Room"
            br = room_metrics.boundingRect(text)
            centre = _scene_to_device(host, painter, item.scenePos())
            shift = 0.0
            for other in scene.items():
                if isinstance(other, SurveyPointItem):
                    dx = other.scenePos().x() - item.scenePos().x()
                    dy = other.scenePos().y() - item.scenePos().y()
                    if (dx * dx + dy * dy) ** 0.5 < 0.7:
                        shift = 16.0
                        break
            obstacles.append(
                QRectF(
                    centre.x() - br.width() / 2 - 6,
                    centre.y() - br.height() / 2 - 4 + shift,
                    br.width() + 12,
                    br.height() + 10,
                )
            )
        elif isinstance(item, AccessPointItem):
            centre = _scene_to_device(host, painter, item.scenePos())
            edge = _scene_to_device(host, painter, item.scenePos() + QPointF(0.36, 0))
            radius = max(
                12.0,
                ((edge.x() - centre.x()) ** 2 + (edge.y() - centre.y()) ** 2) ** 0.5 + 4,
            )
            obstacles.append(
                QRectF(centre.x() - radius, centre.y() - radius, radius * 2, radius * 2)
            )
            label = item.ap.label or ("Router" if item.ap.kind == "router" else "Mesh AP")
            br = ap_metrics.boundingRect(label)
            obstacles.append(
                QRectF(
                    centre.x() + radius + 2,
                    centre.y() - br.height() - 2,
                    br.width() + 6,
                    br.height() + 4,
                )
            )
        elif isinstance(item, SurveyPointItem):
            centre = _scene_to_device(host, painter, item.scenePos())
            obstacles.append(QRectF(centre.x() - 8, centre.y() - 8, 16, 16))
    return obstacles


def _equipment_label_rects(host: QGraphicsItem, scene, painter) -> list[QRectF]:
    """Match AccessPointItem.paint so measurement labels avoid equipment names."""
    from rfatlas.ui.floor_plan.scene_items import AccessPointItem

    rects: list[QRectF] = []
    font = QFont("Sans Serif", 8)
    painter.save()
    painter.setFont(font)
    metrics = painter.fontMetrics()
    painter.restore()
    for item in scene.items():
        if not isinstance(item, AccessPointItem):
            continue
        centre = _scene_to_device(host, painter, item.scenePos())
        edge = _scene_to_device(host, painter, item.scenePos() + QPointF(0.36, 0))
        radius = max(
            12.0,
            ((edge.x() - centre.x()) ** 2 + (edge.y() - centre.y()) ** 2) ** 0.5 + 4,
        )
        label = item.ap.label or ("Router" if item.ap.kind == "router" else "Mesh AP")
        br = metrics.boundingRect(label)
        tx = centre.x() + radius + 2
        ty = centre.y() - br.height() / 2
        rects.append(QRectF(tx - 4, ty - 3, br.width() + 10, br.height() + 8))
    return rects


def _room_name_paint_rects(host: QGraphicsItem, scene, painter) -> list[QRectF]:
    """Match RoomNameOverlay.paint so on-screen labels can avoid the drawn room name."""
    from rfatlas.ui.site_survey.overlay import RoomNameOverlay

    rects: list[QRectF] = []
    size = 10
    device = painter.device()
    if device is not None and min(device.width(), device.height()) < 520:
        size = 8
    font = QFont("Sans Serif", size)
    font.setBold(True)
    painter.save()
    painter.setFont(font)
    metrics = painter.fontMetrics()
    painter.restore()
    for item in scene.items():
        if not isinstance(item, RoomNameOverlay):
            continue
        text = item._room.name or "Room"
        br = metrics.boundingRect(text)
        centre = _scene_to_device(host, painter, item.scenePos())
        shift = 0.0
        for other in scene.items():
            if isinstance(other, SurveyPointItem):
                dx = other.scenePos().x() - item.scenePos().x()
                dy = other.scenePos().y() - item.scenePos().y()
                if (dx * dx + dy * dy) ** 0.5 < 0.7:
                    shift = 16.0
                    break
        baseline = centre.y() + br.height() / 3 + shift
        rects.append(
            QRectF(
                centre.x() - br.width() / 2 - 8,
                baseline - br.height() - 8,
                br.width() + 16,
                br.height() + 14,
            )
        )
    return rects


def _device_rooms(host: QGraphicsItem, scene, painter) -> list[QRectF]:
    from rfatlas.ui.site_survey.overlay import RoomNameOverlay
    from rfatlas.floorplans.geometry import room_bounds

    rooms: list[QRectF] = []
    for item in scene.items():
        if not isinstance(item, RoomNameOverlay):
            continue
        xmin, ymin, xmax, ymax = room_bounds(item._room)
        corners = [
            _scene_to_device(host, painter, model_to_scene(Point2D(xmin, ymin))),
            _scene_to_device(host, painter, model_to_scene(Point2D(xmax, ymin))),
            _scene_to_device(host, painter, model_to_scene(Point2D(xmin, ymax))),
            _scene_to_device(host, painter, model_to_scene(Point2D(xmax, ymax))),
        ]
        xs = [c.x() for c in corners]
        ys = [c.y() for c in corners]
        rooms.append(QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)))
    return rooms


def _nudge_onscreen_overlaps(
    placed: list[PlacedLabel],
    bounds: QRectF | None,
    obstacles: list[QRectF] | None = None,
) -> list[PlacedLabel]:
    """Separate remaining on-screen label overlaps without changing export layout."""
    adjusted = [
        PlacedLabel(item.text, item.marker, QRectF(item.rect), item.connector) for item in placed
    ]
    blockers = list(obstacles or [])
    pad = 4.0

    def _clamp(rect: QRectF) -> None:
        if bounds is None:
            return
        if rect.bottom() > bounds.bottom() - 2:
            rect.moveBottom(bounds.bottom() - 2)
        if rect.top() < bounds.top() + 2:
            rect.moveTop(bounds.top() + 2)
        if rect.right() > bounds.right() - 2:
            rect.moveRight(bounds.right() - 2)
        if rect.left() < bounds.left() + 2:
            rect.moveLeft(bounds.left() + 2)

    def _hits(rect: QRectF, other: QRectF) -> bool:
        return rect.adjusted(-pad, -pad, pad, pad).intersects(other)

    def _occupied(rect: QRectF, skip: PlacedLabel | None = None) -> bool:
        for other in blockers:
            if _hits(rect, other):
                return True
        for item in adjusted:
            if item is skip:
                continue
            if _hits(rect, item.rect):
                return True
        return False

    def _try_place(item: PlacedLabel, obstacle: QRectF) -> QRectF | None:
        gap = 8.0
        offsets = (
            (0.0, obstacle.bottom() - item.rect.top() + gap),
            (0.0, obstacle.top() - item.rect.bottom() - gap),
            (obstacle.right() - item.rect.left() + gap, 0.0),
            (obstacle.left() - item.rect.right() - gap, 0.0),
            (obstacle.right() - item.rect.left() + gap, obstacle.bottom() - item.rect.top() + gap),
            (obstacle.left() - item.rect.right() - gap, obstacle.bottom() - item.rect.top() + gap),
            (obstacle.right() - item.rect.left() + gap, obstacle.top() - item.rect.bottom() - gap),
            (obstacle.left() - item.rect.right() - gap, obstacle.top() - item.rect.bottom() - gap),
        )
        best = None
        best_score = 1e18
        for dx, dy in offsets:
            trial = QRectF(item.rect)
            trial.translate(dx, dy)
            _clamp(trial)
            if trial.intersects(obstacle) or _occupied(trial, skip=item):
                continue
            dist = abs(trial.center().x() - item.marker.x()) + abs(
                trial.center().y() - item.marker.y()
            )
            if dist > 64:
                continue
            score = abs(dx) + abs(dy) + dist * 0.15
            if score < best_score:
                best_score = score
                best = trial
        if best is not None:
            return best
        for radius in (12.0, 18.0, 24.0, 32.0, 40.0, 48.0):
            for dx, dy in (
                (1.0, 0.0),
                (-1.0, 0.0),
                (0.0, 1.0),
                (0.0, -1.0),
                (1.0, 1.0),
                (-1.0, 1.0),
                (1.0, -1.0),
                (-1.0, -1.0),
            ):
                trial = QRectF(item.rect)
                trial.moveCenter(
                    QPointF(
                        item.marker.x() + dx * (radius + trial.width() / 2),
                        item.marker.y() + dy * (radius + trial.height() / 2),
                    )
                )
                _clamp(trial)
                if trial.intersects(obstacle) or _occupied(trial, skip=item):
                    continue
                dist = abs(trial.center().x() - item.marker.x()) + abs(
                    trial.center().y() - item.marker.y()
                )
                if dist > 64:
                    continue
                return trial
        return None

    for _ in range(12):
        moved = False
        for i, left in enumerate(adjusted):
            for right in adjusted[i + 1 :]:
                if not _hits(left.rect, right.rect):
                    continue
                replacement = _try_place(right, left.rect)
                if replacement is None:
                    replacement = _try_place(left, right.rect)
                    if replacement is not None:
                        left.rect = replacement
                        left.connector = True
                        moved = True
                    continue
                right.rect = replacement
                right.connector = True
                moved = True
        for item in adjusted:
            for obstacle in blockers:
                if not _hits(item.rect, obstacle):
                    continue
                replacement = _try_place(item, obstacle)
                if replacement is None:
                    continue
                item.rect = replacement
                item.connector = True
                moved = True
        if not moved:
            break
    return adjusted


def _device_walls(host: QGraphicsItem, scene, painter) -> list[tuple[QPointF, QPointF]]:
    from rfatlas.ui.floor_plan.scene_items import WallItem

    walls: list[tuple[QPointF, QPointF]] = []
    for item in scene.items():
        if isinstance(item, WallItem):
            p1 = _scene_to_device(host, painter, model_to_scene(item.wall.start))
            p2 = _scene_to_device(host, painter, model_to_scene(item.wall.end))
            walls.append((p1, p2))
    return walls


class SurveyPointItem(QGraphicsEllipseItem):
    """Marker in metre space; label uses device-pixel placement."""

    def __init__(
        self,
        point: SurveyPoint,
        *,
        highlight: bool = False,
        show_confirmed: bool = True,
    ):
        super().__init__(-0.12, -0.12, 0.24, 0.24)
        self.point = point
        self._highlight = highlight
        self._show_confirmed = show_confirmed
        self.setPos(model_to_scene(Point2D(point.x_m, point.y_m)))
        self._apply_style()
        self.setZValue(30)
        self.setData(KIND, "survey_point")
        self.setData(PID, point.point_id)
        self._tag = MeasurementLabelItem(self)
        self._tag_visible = True
        self._ring: QGraphicsEllipseItem | None = None
        self._sync_ring()

    def _apply_style(self) -> None:
        st = self.point.status
        kind = self.point.point_kind
        if kind == PointKind.WALK_MARKER.value:
            color = QColor("#7c3aed")
        else:
            color = _STATUS_COLORS.get(st, QColor("#64748b"))
        if self._highlight:
            color = QColor("#2563eb")
        elif (
            self._show_confirmed
            and st == PointStatus.PENDING.value
            and self.point.user_confirmed_position
        ):
            color = _CONFIRMED_COLOR
        self.setBrush(QBrush(color))
        w = 0.055 if self._highlight else 0.025
        pen = QColor("#0f172a")
        if (
            self._show_confirmed
            and self.point.user_confirmed_position
            and st == PointStatus.PENDING.value
        ):
            pen = QColor("#0f766e")
            w = 0.04
        self.setPen(QPen(pen, w))

    def _sync_ring(self) -> None:
        if self._ring:
            self._ring.setParentItem(None)
            if self.scene():
                self.scene().removeItem(self._ring)
            self._ring = None
        if not self._highlight:
            return
        self._ring = QGraphicsEllipseItem(-0.22, -0.22, 0.44, 0.44, self)
        self._ring.setPen(QPen(QColor("#2563eb"), 0.04))
        self._ring.setBrush(QBrush(QColor(37, 99, 235, 50)))
        self._ring.setZValue(-1)
        self._ring.setAcceptedMouseButtons(Qt.MouseButton.NoButton)

    def attach_label(self, scene) -> None:
        if self._tag.parentItem() is not self:
            self._tag.setParentItem(self)
        self._tag.setPos(0.0, 0.0)
        if self._tag.scene() is not scene and self.scene() is scene:
            # Parenting keeps the label in the marker scene without a second addItem.
            pass
        self._tag.set_label_visible(self._tag_visible)

    def refresh(self, *, highlight: bool = False, show_confirmed: bool = True) -> None:
        self._highlight = highlight
        self._show_confirmed = show_confirmed
        self.setPos(model_to_scene(Point2D(self.point.x_m, self.point.y_m)))
        self._apply_style()
        self._tag.setPos(0.0, 0.0)
        self._tag.update()
        self._sync_ring()

    def set_label_visible(self, visible: bool) -> None:
        self._tag_visible = visible
        self._tag.set_label_visible(visible)

    def set_label_offset(self, dx: float, dy: float) -> None:
        # Placement is automatic; keep the hook for existing callers.
        self._tag.update()


class UserPositionItem(QGraphicsEllipseItem):
    def __init__(self, x_m: float, y_m: float):
        super().__init__(-0.18, -0.18, 0.36, 0.36)
        self.setPos(model_to_scene(Point2D(x_m, y_m)))
        self.setBrush(QBrush(QColor(37, 99, 235, 160)))
        self.setPen(QPen(QColor("#1d4ed8"), 0.06))
        self.setZValue(35)
        self.setData(KIND, "user_position")
