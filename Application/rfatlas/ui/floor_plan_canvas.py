"""Floor plan canvas — interaction layer over stored metre geometry."""

from __future__ import annotations

import math
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
    QRubberBand,
)

from rfatlas.floorplans.coords import model_to_scene, scene_to_model
from rfatlas.floorplans.geometry import rect_vertices, room_bounds, snap_point, snap_value
from rfatlas.floorplans.layout_builder import (
    MIN_ROOM_M,
    create_rect_room,
    pick_wall_hit,
    realign_openings,
    remove_room,
    snap_room_to_neighbors,
    sync_auto_walls,
)
from rfatlas.floorplans.models import (
    AccessPoint,
    Floor,
    FloorPlanDocument,
    Opening,
    Point2D,
    Room,
    Wall,
    new_id,
)
from rfatlas.ui.floor_plan_items import (
    ID_KEY,
    KIND_KEY,
    PlanAccessPointItem,
    PlanRoomItem,
    PlanWallItem,
    ResizeHandle,
    _OpeningSymbolItem,
)

OBJ_KIND = KIND_KEY
OBJ_ID = ID_KEY


class FloorPlanCanvas(QGraphicsView):
    document_changed = Signal()
    selection_changed = Signal(object, object)
    tool_changed = Signal(str)

    TOOL_SELECT = "select"
    TOOL_RECT = "rect_room"
    TOOL_POLY = "poly_room"
    TOOL_WALL = "wall"
    TOOL_DOOR = "door"
    TOOL_WINDOW = "window"
    TOOL_OPENING = "opening"
    TOOL_ROUTER = "router"
    TOOL_MESH = "mesh"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setBackgroundBrush(QColor("#f1f5f9"))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._doc: FloorPlanDocument | None = None
        self._floor_id: str | None = None
        self._tool = self.TOOL_SELECT
        self._snap_m = 0.25
        self._grid_visible = True
        self._auto_walls = True
        self._poly_points: list[Point2D] = []
        self._wall_start: Point2D | None = None
        self._rubber_origin: QPointF | None = None
        self._rubber = QRubberBand(QRubberBand.Shape.Rectangle, self.viewport())
        self._preview_item: QGraphicsItem | None = None
        self._on_commit: Callable[[], None] | None = None
        self.rebuilding = False
        self._handles: list[ResizeHandle] = []
        self._room_drag_origin: dict[str, tuple[float, float, float, float]] = {}
        self._pending_move_commit = False

    def set_commit_callback(self, callback: Callable[[], None]) -> None:
        self._on_commit = callback

    def _commit(self) -> None:
        if self._on_commit:
            self._on_commit()
        self.document_changed.emit()

    def set_document(
        self,
        doc: FloorPlanDocument | None,
        floor_id: str | None = None,
        *,
        fit: bool = False,
        preserve_selection: tuple[str, str] | None = None,
    ) -> None:
        sel = preserve_selection
        self._doc = doc
        if doc and not floor_id and doc.floors:
            floor_id = doc.floors[0].floor_id
        self._floor_id = floor_id
        if doc:
            self._snap_m = doc.snap_m
        if self._auto_walls:
            fl = self.current_floor()
            if fl:
                sync_auto_walls(fl, snap_m=min(self._snap_m, 0.1) or 0.05)
        self._rebuild_scene()
        if sel:
            self._select_by_id(sel[0], sel[1])
        elif fit:
            self.fit_to_plan()

    def set_auto_walls(self, enabled: bool) -> None:
        self._auto_walls = enabled

    def set_tool(self, tool: str) -> None:
        self._tool = tool
        self._poly_points.clear()
        self._wall_start = None
        self._clear_preview()
        self.setDragMode(
            QGraphicsView.DragMode.RubberBandDrag
            if tool == self.TOOL_SELECT
            else QGraphicsView.DragMode.NoDrag
        )
        self.tool_changed.emit(tool)

    def activate_select_tool(self) -> None:
        if self._tool != self.TOOL_SELECT:
            self.set_tool(self.TOOL_SELECT)
            self.tool_changed.emit(self.TOOL_SELECT)

    def set_snap_grid(self, enabled: bool, step_m: float) -> None:
        self._grid_visible = enabled
        self._snap_m = step_m if enabled else 0.0
        if self._doc:
            self._doc.snap_m = step_m if enabled else 0.25
        self._rebuild_scene()

    def current_floor(self) -> Floor | None:
        if not self._doc or not self._floor_id:
            return None
        return self._doc.active_floor(self._floor_id)

    def fit_to_plan(self) -> None:
        rect = self._scene.itemsBoundingRect()
        if rect.isNull() or rect.width() < 0.01:
            rect = QRectF(-5, -5, 10, 10)
        margin = 1.5
        rect = rect.adjusted(-margin, -margin, margin, margin)
        self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)

    def _rebuild_scene(self) -> None:
        self.rebuilding = True
        self._clear_handles()
        self._scene.clear()
        self._preview_item = None
        fl = self.current_floor()
        if not fl:
            self.rebuilding = False
            return

        extent = max(20.0, self._content_extent(fl) + 5)
        if self._grid_visible and self._snap_m > 0:
            self._draw_grid(extent)
        if fl.background:
            self._draw_background(fl)

        for room in fl.rooms:
            self._scene.addItem(PlanRoomItem(room, self))
        for wall in fl.walls:
            self._scene.addItem(PlanWallItem(wall, selectable=not self._auto_walls))
        for opening in fl.openings:
            self._scene.addItem(_OpeningSymbolItem(opening, self, opening.kind))
        for ap in fl.access_points:
            self._scene.addItem(PlanAccessPointItem(ap, self))

        self.rebuilding = False
        self._refresh_handles()

    def _content_extent(self, fl: Floor) -> float:
        from rfatlas.floorplans.layout_builder import floor_content_bounds

        if not fl.rooms:
            return 12.0
        x0, y0, x1, y1 = floor_content_bounds(fl)
        return max(abs(x1 - x0), abs(y1 - y0), 4.0)

    def _draw_grid(self, extent: float) -> None:
        step = self._snap_m
        for i in range(int(-extent / step), int(extent / step) + 1):
            v = i * step
            sv = -v
            pen = QPen(QColor(203, 213, 225), 0.02)
            if i % 4 == 0:
                pen = QPen(QColor(148, 163, 184), 0.03)
            self._scene.addLine(-extent, sv, extent, sv, pen)
            self._scene.addLine(v, -extent, v, extent, pen)

    def _draw_background(self, fl: Floor) -> None:
        from rfatlas.floorplans.paths import plan_assets_dir

        bg = fl.background
        if not bg or not self._doc:
            return
        path = plan_assets_dir(self._doc.plan_id) / bg.filename
        if not path.is_file():
            return
        pix = QPixmap(str(path))
        if pix.isNull():
            return
        item = QGraphicsPixmapItem(pix)
        scale = bg.width_m / max(pix.width(), 1)
        item.setScale(scale)
        origin = model_to_scene(bg.origin)
        item.setPos(origin)
        item.setOpacity(bg.opacity)
        item.setZValue(-10)
        self._scene.addItem(item)

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            return
        factor = 1.12 if delta > 0 else 1 / 1.12
        self.scale(factor, factor)

    def _map_model(self, pos) -> Point2D:
        return snap_point(scene_to_model(self.mapToScene(pos)), self._snap_m)

    def _clear_preview(self) -> None:
        if self._preview_item:
            self._scene.removeItem(self._preview_item)
            self._preview_item = None
        self._rubber.hide()

    def add_room_from_wizard(self, room: Room) -> str:
        fl = self.current_floor()
        if not fl:
            return ""
        fl.rooms.append(room)
        if self._auto_walls:
            sync_auto_walls(fl, snap_m=min(self._snap_m, 0.1) or 0.05)
        self._rebuild_scene()
        self.fit_to_plan()
        self._commit()
        self._select_by_id("room", room.room_id)
        self.activate_select_tool()
        return room.room_id

    def begin_room_drag(self, room_id: str) -> None:
        room = self._room_model(room_id)
        if room:
            self._room_drag_origin[room_id] = room_bounds(room)

    def on_room_moved(self, room_id: str, scene_pos: QPointF) -> None:
        room = self._room_model(room_id)
        if not room:
            return
        if room_id not in self._room_drag_origin:
            self.begin_room_drag(room_id)
        x0, y0, x1, y1 = self._room_drag_origin[room_id]
        w, h = x1 - x0, y1 - y0
        origin = scene_to_model(scene_pos)
        room.vertices = rect_vertices(
            origin.x, origin.y, origin.x + w, origin.y + h
        )
        self._pending_move_commit = True

    def finish_interactive_moves(self) -> None:
        if not self._pending_move_commit:
            return
        fl = self.current_floor()
        if not fl:
            return
        for room_id, bounds in list(self._room_drag_origin.items()):
            room = self._room_model(room_id)
            if room:
                snap_room_to_neighbors(
                    room,
                    [r for r in fl.rooms if r.room_id != room_id],
                    step=self._snap_m or 0.25,
                )
        self._room_drag_origin.clear()
        if self._auto_walls:
            sync_auto_walls(fl, snap_m=min(self._snap_m, 0.1) or 0.05)
        else:
            realign_openings(fl)
        self._pending_move_commit = False
        self._rebuild_scene()
        self._commit()

    def on_opening_moved(self, opening_id: str, scene_pos: QPointF) -> None:
        opening = self._opening_model(opening_id)
        fl = self.current_floor()
        if not opening or not fl:
            return
        opening.position = scene_to_model(scene_pos)
        if self._auto_walls:
            realign_openings(fl)
        self._pending_move_commit = True

    def on_ap_moved(self, ap_id: str, scene_pos: QPointF) -> None:
        ap = self._ap_model(ap_id)
        if not ap:
            return
        ap.position = scene_to_model(scene_pos)
        self._pending_move_commit = True

    def on_resize_handle(self, room_id: str, corner: str, scene_pos: QPointF) -> None:
        room = self._room_model(room_id)
        if not room or room.shape != "rect":
            return
        x0, y0, x1, y1 = room_bounds(room)
        p = scene_to_model(scene_pos)
        if corner == "se":
            x1, y1 = p.x, p.y
        elif corner == "sw":
            x0, y1 = p.x, p.y
        elif corner == "ne":
            x1, y0 = p.x, p.y
        elif corner == "nw":
            x0, y0 = p.x, p.y
        if abs(x1 - x0) < MIN_ROOM_M or abs(y1 - y0) < MIN_ROOM_M:
            return
        room.vertices = rect_vertices(
            min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)
        )
        fl = self.current_floor()
        if fl and self._auto_walls:
            sync_auto_walls(fl, snap_m=min(self._snap_m, 0.1) or 0.05)
        self._pending_move_commit = True
        self._rebuild_scene()
        self._select_by_id("room", room_id)

    def mousePressEvent(self, event) -> None:
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        if not self._doc or not self.current_floor():
            return super().mousePressEvent(event)

        if event.button() == Qt.MouseButton.MiddleButton:
            self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
            return super().mousePressEvent(event)

        if self._tool == self.TOOL_SELECT:
            super().mousePressEvent(event)
            self._sync_selection()
            return

        if self._tool == self.TOOL_RECT and event.button() == Qt.MouseButton.LeftButton:
            self._rubber_origin = event.pos()
            self._rubber.setGeometry(event.pos().x(), event.pos().y(), 0, 0)
            self._rubber.show()
            return

        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)

        pt = self._map_model(event.pos())

        if self._tool == self.TOOL_POLY:
            self._poly_points.append(pt)
            return
        if self._tool == self.TOOL_WALL:
            if self._wall_start is None:
                self._wall_start = pt
            else:
                self._add_wall(self._wall_start, pt)
                self._wall_start = None
            return
        if self._tool in (self.TOOL_DOOR, self.TOOL_WINDOW, self.TOOL_OPENING):
            oid, kind = self._place_opening_on_wall(self._tool, pt)
            if oid:
                self._select_by_id(kind, oid)
            self.activate_select_tool()
            return
        if self._tool in (self.TOOL_ROUTER, self.TOOL_MESH):
            aid = self._add_ap(self._tool, pt)
            self._select_by_id("router" if self._tool == self.TOOL_ROUTER else "mesh", aid)
            self.activate_select_tool()
            return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._tool == self.TOOL_RECT and self._rubber_origin is not None:
            x0, y0 = self._rubber_origin.x(), self._rubber_origin.y()
            x1, y1 = event.pos().x(), event.pos().y()
            self._rubber.setGeometry(
                int(min(x0, x1)),
                int(min(y0, y1)),
                int(abs(x1 - x0)),
                int(abs(y1 - y0)),
            )
            self._show_rect_preview(self._map_model(self._rubber_origin), self._map_model(event.pos()))
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.MiddleButton:
            self.setDragMode(
                QGraphicsView.DragMode.RubberBandDrag
                if self._tool == self.TOOL_SELECT
                else QGraphicsView.DragMode.NoDrag
            )
        if self._tool == self.TOOL_RECT and self._rubber_origin is not None:
            p0 = self._map_model(self._rubber_origin)
            p1 = self._map_model(event.pos())
            self._rubber_origin = None
            self._rubber.hide()
            self._clear_preview()
            if abs(p1.x - p0.x) >= MIN_ROOM_M and abs(p1.y - p0.y) >= MIN_ROOM_M:
                rid = self._add_rect_room(p0, p1)
                self._select_by_id("room", rid)
            self.activate_select_tool()
            return
        self.finish_interactive_moves()
        super().mouseReleaseEvent(event)
        self._sync_selection()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selection()
            return
        if event.key() == Qt.Key.Key_R:
            delta = -15 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 15
            self.rotate_selection(delta)
            return
        super().keyPressEvent(event)

    def _show_rect_preview(self, p0: Point2D, p1: Point2D) -> None:
        self._clear_preview()
        poly = QPolygonF(
            [
                model_to_scene(Point2D(x, y))
                for x, y in (
                    (min(p0.x, p1.x), min(p0.y, p1.y)),
                    (max(p0.x, p1.x), min(p0.y, p1.y)),
                    (max(p0.x, p1.x), max(p0.y, p1.y)),
                    (min(p0.x, p1.x), max(p0.y, p1.y)),
                )
            ]
        )
        from PySide6.QtWidgets import QGraphicsPolygonItem

        self._preview_item = QGraphicsPolygonItem(poly)
        self._preview_item.setPen(QPen(QColor("#d97706"), 0.08, Qt.PenStyle.DashLine))
        self._preview_item.setBrush(QBrush(QColor(251, 191, 36, 60)))
        self._scene.addItem(self._preview_item)

    def _add_rect_room(self, p0: Point2D, p1: Point2D) -> str:
        fl = self.current_floor()
        if not fl:
            return ""
        w, h = abs(p1.x - p0.x), abs(p1.y - p0.y)
        room = create_rect_room(
            name=f"Room ({w:.1f}×{h:.1f} m)",
            width_m=w,
            height_m=h,
            origin=Point2D(min(p0.x, p1.x), min(p0.y, p1.y)),
            floor=fl,
        )
        fl.rooms.append(room)
        if self._auto_walls:
            sync_auto_walls(fl, snap_m=min(self._snap_m, 0.1) or 0.05)
        self._rebuild_scene()
        self._commit()
        return room.room_id

    def _add_wall(self, start: Point2D, end: Point2D) -> None:
        fl = self.current_floor()
        if not fl:
            return
        fl.walls.append(
            Wall(wall_id=new_id("wall"), start=start, end=end, thickness_m=0.14)
        )
        self._auto_walls = False
        self._rebuild_scene()
        self._commit()

    def _place_opening_on_wall(self, tool: str, pt: Point2D) -> tuple[str, str]:
        fl = self.current_floor()
        if not fl:
            return "", ""
        hit = pick_wall_hit(fl, pt)
        if hit:
            wall, position, angle = hit
        else:
            wall, position, angle = None, pt, 0.0
        kind_map = {
            self.TOOL_DOOR: "door",
            self.TOOL_WINDOW: "window",
            self.TOOL_OPENING: "opening",
        }
        opening = Opening(
            opening_id=new_id("open"),
            kind=kind_map[tool],
            position=position,
            width_m=0.9 if tool != self.TOOL_WINDOW else 1.2,
            angle_deg=angle,
            wall_id=wall.wall_id if wall else None,
        )
        fl.openings.append(opening)
        self._rebuild_scene()
        self._commit()
        return opening.opening_id, opening.kind

    def _add_ap(self, kind: str, pt: Point2D) -> str:
        fl = self.current_floor()
        if not fl:
            return ""
        ap_kind = "router" if kind == self.TOOL_ROUTER else "mesh"
        ap = AccessPoint(
            ap_id=new_id("ap"),
            kind=ap_kind,
            position=pt,
            label="Router" if ap_kind == "router" else "Mesh AP",
        )
        fl.access_points.append(ap)
        self._rebuild_scene()
        self._commit()
        return ap.ap_id

    def select_item(self, item: QGraphicsItem) -> None:
        self._scene.clearSelection()
        item.setSelected(True)
        self._sync_selection()

    def _select_by_id(self, kind: str, obj_id: str) -> None:
        for item in self._scene.items():
            if item.data(OBJ_ID) == obj_id and item.data(OBJ_KIND) == kind:
                self.select_item(item)
                return

    def _sync_selection(self) -> None:
        items = [i for i in self._scene.selectedItems() if i.data(OBJ_ID)]
        if not items:
            self._clear_handles()
            self.selection_changed.emit(None, None)
            return
        item = items[0]
        kind = str(item.data(OBJ_KIND))
        obj_id = str(item.data(OBJ_ID))
        self.selection_changed.emit(kind, obj_id)
        self._refresh_handles()

    def _clear_handles(self) -> None:
        for h in self._handles:
            self._scene.removeItem(h)
        self._handles.clear()

    def _refresh_handles(self) -> None:
        self._clear_handles()
        for item in self._scene.selectedItems():
            if isinstance(item, PlanRoomItem) and item.room.shape == "rect":
                x0, y0, x1, y1 = room_bounds(item.room)
                corners = {
                    "nw": model_to_scene(Point2D(x0, y1)),
                    "ne": model_to_scene(Point2D(x1, y1)),
                    "sw": model_to_scene(Point2D(x0, y0)),
                    "se": model_to_scene(Point2D(x1, y0)),
                }
                for name, pos in corners.items():
                    handle = ResizeHandle(item, name, self)
                    handle.setPos(pos)
                    self._scene.addItem(handle)
                    self._handles.append(handle)

    def delete_selection(self) -> None:
        fl = self.current_floor()
        if not fl:
            return
        targets: list[tuple[str, str]] = []
        from rfatlas.ui.floor_plan_items import ResizeHandle

        for item in self._scene.selectedItems():
            if isinstance(item, ResizeHandle):
                continue
            kind = item.data(OBJ_KIND)
            obj_id = item.data(OBJ_ID)
            if kind and obj_id:
                targets.append((str(kind), str(obj_id)))
        if not targets:
            return
        for kind, obj_id in targets:
            if kind == "room":
                remove_room(fl, obj_id, snap_m=min(self._snap_m, 0.1) or 0.05)
            elif kind == "wall":
                fl.walls = [w for w in fl.walls if w.wall_id != obj_id]
                self._auto_walls = False
            elif kind in ("door", "window", "opening"):
                fl.openings = [o for o in fl.openings if o.opening_id != obj_id]
            elif kind in ("router", "mesh"):
                fl.access_points = [a for a in fl.access_points if a.ap_id != obj_id]
        self._rebuild_scene()
        self.selection_changed.emit(None, None)
        self._commit()

    def rotate_selection(self, delta_deg: float) -> None:
        for item in self._scene.selectedItems():
            if isinstance(item, _OpeningSymbolItem):
                item.opening.angle_deg = (item.opening.angle_deg + delta_deg) % 360
                fl = self.current_floor()
                if fl:
                    realign_openings(fl)
            elif isinstance(item, PlanAccessPointItem):
                item.ap.rotation_deg = (item.ap.rotation_deg + delta_deg) % 360
        self._rebuild_scene()
        self._commit()
        self._sync_selection()

    def flip_door_swing(self) -> None:
        for item in self._scene.selectedItems():
            if isinstance(item, _OpeningSymbolItem) and item.opening.kind == "door":
                item.opening.swing_flip = not item.opening.swing_flip
        self._rebuild_scene()
        self._commit()

    def _room_model(self, room_id: str) -> Room | None:
        fl = self.current_floor()
        if not fl:
            return None
        return next((r for r in fl.rooms if r.room_id == room_id), None)

    def _opening_model(self, oid: str) -> Opening | None:
        fl = self.current_floor()
        if not fl:
            return None
        return next((o for o in fl.openings if o.opening_id == oid), None)

    def _ap_model(self, aid: str) -> AccessPoint | None:
        fl = self.current_floor()
        if not fl:
            return None
        return next((a for a in fl.access_points if a.ap_id == aid), None)

    def find_object(self, kind: str | None, obj_id: str | None):
        fl = self.current_floor()
        if not fl or not kind or not obj_id:
            return None, None
        if kind == "room":
            for r in fl.rooms:
                if r.room_id == obj_id:
                    return "room", r
        if kind == "wall":
            for w in fl.walls:
                if w.wall_id == obj_id:
                    return "wall", w
        for o in fl.openings:
            if o.opening_id == obj_id:
                return o.kind, o
        for a in fl.access_points:
            if a.ap_id == obj_id:
                return a.kind, a
        return None, None

    def apply_properties(self, kind: str | None, obj_id: str | None, **fields) -> None:
        _, obj = self.find_object(kind, obj_id)
        fl = self.current_floor()
        if not obj or not fl:
            return
        from rfatlas.floorplans.models import AccessPoint, Opening, Room

        if isinstance(obj, Room):
            if "name" in fields:
                obj.name = str(fields["name"])
            if "width_m" in fields and "height_m" in fields:
                w = max(MIN_ROOM_M, float(fields["width_m"]))
                h = max(MIN_ROOM_M, float(fields["height_m"]))
                xmin, ymin, _, _ = room_bounds(obj)
                obj.vertices = rect_vertices(xmin, ymin, xmin + w, ymin + h)
        elif isinstance(obj, Opening):
            if "width_m" in fields:
                obj.width_m = float(fields["width_m"])
            if "angle_deg" in fields:
                obj.angle_deg = float(fields["angle_deg"])
        elif isinstance(obj, AccessPoint):
            if "label" in fields:
                obj.label = str(fields["label"])
            if "rotation_deg" in fields:
                obj.rotation_deg = float(fields["rotation_deg"])
        if self._auto_walls:
            sync_auto_walls(fl, snap_m=min(self._snap_m, 0.1) or 0.05)
        else:
            realign_openings(fl)
        sel = (kind, obj_id)
        self._rebuild_scene()
        self._select_by_id(sel[0], sel[1])
        self._commit()

    def import_calibrated_background(
        self, filename: str, origin: Point2D, width_m: float, opacity: float = 0.55
    ) -> None:
        from rfatlas.floorplans.models import BackgroundImage

        fl = self.current_floor()
        if not fl:
            return
        fl.background = BackgroundImage(
            filename=filename,
            origin=origin,
            width_m=width_m,
            opacity=opacity,
        )
        self._rebuild_scene()
        self.fit_to_plan()
        self._commit()