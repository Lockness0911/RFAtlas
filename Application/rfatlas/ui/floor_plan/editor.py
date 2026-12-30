"""Floor plan canvas + model sync (single interaction owner)."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QPixmap, QWheelEvent
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsScene,
    QGraphicsView,
    QWidget,
    QVBoxLayout,
)

from rfatlas.floorplans.coords import model_to_scene
from rfatlas.floorplans.geometry import rect_vertices, room_bounds, room_dimensions, snap_point
from rfatlas.floorplans.layout_builder import (
    MIN_ROOM_M,
    clamp_room_size,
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
from rfatlas.floorplans.undo import UndoStack
from rfatlas.ui.floor_plan.scene_items import (
    OID,
    AccessPointItem,
    KIND,
    OpeningItem,
    ResizeHandle,
    RoomItem,
    WallItem,
    room_scene_rect,
)


class FloorPlanScene(QGraphicsScene):
    pass


class FloorPlanView(QGraphicsView):
    def __init__(self, editor: "FloorPlanEditor"):
        super().__init__()
        self._editor = editor
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setBackgroundBrush(QColor("#f8fafc"))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def keyPressEvent(self, event) -> None:
        if self._editor.geometry_read_only or self._editor.survey_display_mode:
            super().keyPressEvent(event)
            return
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self._editor.delete_selected()
            return
        if event.key() == Qt.Key.Key_R:
            delta = -15 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 15
            self._editor.rotate_selection(delta)
            return
        super().keyPressEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.scale(factor, factor)
        self.viewport().update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.viewport().update()

    def mousePressEvent(self, event) -> None:
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        read_only = self._editor.geometry_read_only or self._editor.survey_display_mode
        if event.button() == Qt.MouseButton.MiddleButton:
            self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        elif read_only:
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
        elif self._editor.tool == "select":
            self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        else:
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
        if not read_only:
            self._editor.view_press(event)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        read_only = self._editor.geometry_read_only or self._editor.survey_display_mode
        if event.button() == Qt.MouseButton.MiddleButton:
            self.setDragMode(
                QGraphicsView.DragMode.NoDrag
                if read_only
                else (
                    QGraphicsView.DragMode.RubberBandDrag
                    if self._editor.tool == "select"
                    else QGraphicsView.DragMode.NoDrag
                )
            )
        if not read_only:
            self._editor.view_release(event)
        super().mouseReleaseEvent(event)


class FloorPlanEditor(QWidget):
    """Owns document state, scene rebuild, tools, undo."""

    document_changed = Signal()
    selection_changed = Signal(str, str)  # kind, id or empty
    status_message = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._doc: FloorPlanDocument | None = None
        self._floor_id: str | None = None
        self._undo = UndoStack()
        self._on_commit: Callable[[], None] | None = None
        self.tool = "select"
        self.snap_m = 0.25
        self.auto_walls = True
        self._rebuilding = False
        self._room_drag_origin: dict[str, tuple[float, float, float, float]] = {}
        self._pending_commit = False
        self._handles: list[ResizeHandle] = []
        self._owned_items: list = []
        self.room_labels_visible = True
        self.survey_display_mode = False
        self.geometry_read_only = False
        self.heatmap_occludes_room_fill = False
        self._last_selection: tuple[str, str] = ("", "")
        self._updating_handles = False
        self._in_handle_resize = False
        self.corner_resize_enabled = True
        self._handle_drag_active = False
        self._resizing_room_id: str | None = None
        self._resize_corner: str = ""
        self._resize_anchor: Point2D | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.scene = FloorPlanScene(self)
        self.view = FloorPlanView(self)
        self.view.setScene(self.scene)
        layout.addWidget(self.view)

    def set_commit_hook(self, hook: Callable[[], None]) -> None:
        self._on_commit = hook

    def _push_undo(self) -> None:
        if self._doc:
            self._undo.push(self._doc.deep_copy())
        if self._on_commit:
            self._on_commit()
        self.document_changed.emit()

    def load(
        self,
        doc: FloorPlanDocument | None,
        floor_id: str | None = None,
        *,
        fit_view: bool = True,
    ) -> None:
        self._doc = doc
        if doc and doc.floors and not floor_id:
            floor_id = doc.floors[0].floor_id
        self._floor_id = floor_id
        if doc:
            self.snap_m = doc.snap_m
        self.rebuild_scene()
        if doc:
            self._undo.seed(self._doc.deep_copy())
        if fit_view:
            self.fit()

    def current_floor(self) -> Floor | None:
        if not self._doc or not self._floor_id:
            return None
        return self._doc.active_floor(self._floor_id)

    def set_floor(self, floor_id: str) -> None:
        self._floor_id = floor_id
        self.rebuild_scene()
        self.fit()

    def set_tool(self, tool: str) -> None:
        self.tool = tool
        if self.survey_display_mode or self.geometry_read_only:
            self.view.setDragMode(QGraphicsView.DragMode.NoDrag)
        else:
            self.view.setDragMode(
                QGraphicsView.DragMode.RubberBandDrag
                if tool == "select"
                else QGraphicsView.DragMode.NoDrag
            )

    def rebuild_scene(self) -> None:
        self._rebuilding = True
        saved_transform = None
        saved_center = None
        try:
            saved_transform = self.view.transform()
            viewport = self.view.viewport()
            if viewport.width() >= 8 and viewport.height() >= 8:
                saved_center = self.view.mapToScene(viewport.rect().center())
            # WSLg/Wayland can abort if the scene is cleared while a fitted
            # transform from a pre-show plan load is still active.
            self.view.resetTransform()
        except RuntimeError:
            saved_transform = None
            saved_center = None
        # Keep Python wrappers alive until Qt has destroyed the scene items.
        old_handles = self._handles
        old_owned = self._owned_items
        self._handles = []
        self._owned_items = []
        self.scene.clear()
        del old_handles, old_owned
        fl = self.current_floor()
        if not fl:
            self._restore_view_after_rebuild(saved_transform, saved_center)
            self._rebuilding = False
            return
        if self.auto_walls:
            sync_auto_walls(fl, snap_m=min(self.snap_m, 0.1) or 0.05)
        step = self.snap_m
        if step > 0:
            extent = 24.0
            for i in range(-int(extent / step), int(extent / step) + 1):
                v = i * step
                sv = -v
                pen = QPen(QColor(203, 213, 225), 0.02)
                self.scene.addLine(-extent, sv, extent, sv, pen)
                self.scene.addLine(v, -extent, v, extent, pen)
        if fl.background and self._doc:
            self._draw_background(fl)
        for room in fl.rooms:
            item = RoomItem(room, self)
            self.scene.addItem(item)
            self._owned_items.append(item)
        wall_sel = (
            not self.auto_walls
            and not self.survey_display_mode
            and not self.geometry_read_only
        )
        for wall in fl.walls:
            item = WallItem(wall, selectable=wall_sel)
            self.scene.addItem(item)
            self._owned_items.append(item)
        for opening in fl.openings:
            item = OpeningItem(opening, self)
            self.scene.addItem(item)
            self._owned_items.append(item)
        for ap in fl.access_points:
            item = AccessPointItem(ap, self)
            self.scene.addItem(item)
            self._owned_items.append(item)
        self._restore_view_after_rebuild(saved_transform, saved_center)
        self._rebuilding = False
        if self.survey_display_mode:
            self._finalize_survey_display()
        elif self._last_selection[0] and self._last_selection[1]:
            self._reselect(*self._last_selection, emit_signal=True)
        else:
            self._refresh_handles()

    def _restore_view_after_rebuild(self, saved_transform, saved_center) -> None:
        if saved_transform is None:
            return
        try:
            self.view.setTransform(saved_transform)
            if saved_center is not None:
                self.view.centerOn(saved_center)
        except RuntimeError:
            pass

    def _finalize_survey_display(self) -> None:
        """Stable room fills/labels for Site Survey (no editor selection chrome)."""
        from rfatlas.ui.floor_plan.scene_items import RoomItem

        hide_fill = False
        for item in self.scene.items():
            if isinstance(item, RoomItem):
                item.setSelected(False)
                item.apply_survey_display(hide_fill=hide_fill)

    def set_heatmap_room_fill_occluded(self, occluded: bool) -> None:
        self.heatmap_occludes_room_fill = occluded
        if self.survey_display_mode:
            self._finalize_survey_display()

    def _clear_handles(self) -> None:
        retired = list(self._handles)
        self._handles = []
        for h in retired:
            try:
                scene = h.scene()
                if scene is self.scene:
                    self.scene.removeItem(h)
            except RuntimeError:
                pass
            if h in self._owned_items:
                self._owned_items.remove(h)
        del retired

    def _refresh_handles(self) -> None:
        if not self.corner_resize_enabled or self._in_handle_resize:
            return
        selected_rooms = [
            i
            for i in self.scene.selectedItems()
            if isinstance(i, RoomItem) and i.room.shape == "rect"
        ]
        if not selected_rooms:
            self._clear_handles()
            return
        if (
            self._handles
            and len(self._handles) == 4
            and {h.room_item for h in self._handles} == set(selected_rooms)
        ):
            self._updating_handles = True
            try:
                for h in self._handles:
                    h.refresh_position()
            finally:
                self._updating_handles = False
            return
        self._clear_handles()
        self._updating_handles = True
        try:
            for item in selected_rooms:
                for name in ("nw", "ne", "sw", "se"):
                    handle = ResizeHandle(item, name, self)
                    handle.refresh_position()
                    self.scene.addItem(handle)
                    self._handles.append(handle)
                    self._owned_items.append(handle)
        finally:
            self._updating_handles = False

    def _reselect(self, kind: str, obj_id: str, *, emit_signal: bool) -> None:
        self.scene.clearSelection()
        for item in self.scene.items():
            if item.data(KIND) == kind and item.data(OID) == obj_id:
                item.setSelected(True)
                break
        self._last_selection = (kind, obj_id)
        self._refresh_handles()
        if emit_signal:
            self.selection_changed.emit(kind, obj_id)

    def _corner_opposite_model(self, corner: str, x0: float, y0: float, x1: float, y1: float) -> Point2D:
        """Fixed anchor in model metres when dragging a handle corner."""
        if corner == "se":
            return Point2D(x0, y1)
        if corner == "sw":
            return Point2D(x1, y1)
        if corner == "ne":
            return Point2D(x0, y0)
        if corner == "nw":
            return Point2D(x1, y0)
        return Point2D(x0, y0)

    def _bounds_from_corner_drag(
        self, corner: str, anchor: Point2D, p: Point2D
    ) -> tuple[float, float, float, float]:
        """Map dragged corner + opposite anchor to xmin,ymin,xmax,ymax."""
        ax, ay = anchor.x, anchor.y
        px, py = p.x, p.y
        if corner == "se":
            return ax, py, px, ay
        if corner == "sw":
            return px, py, ax, ay
        if corner == "ne":
            return ax, ay, px, py
        if corner == "nw":
            return px, ay, ax, py
        return ax, ay, px, py

    def _set_room_movable(self, room_id: str | None, movable: bool) -> None:
        for item in self.scene.items():
            if isinstance(item, RoomItem) and (
                room_id is None or item.room.room_id == room_id
            ):
                item.setFlag(
                    QGraphicsItem.GraphicsItemFlag.ItemIsMovable,
                    movable,
                )

    def begin_resize_drag(self, room_id: str, corner: str) -> None:
        room = self._room(room_id)
        if not room or room.shape != "rect":
            return
        x0, y0, x1, y1 = room_bounds(room)
        self._resizing_room_id = room_id
        self._resize_corner = corner
        self._resize_anchor = self._corner_opposite_model(corner, x0, y0, x1, y1)
        self._last_selection = ("room", room_id)
        self._handle_drag_active = True
        self._set_room_movable(room_id, False)
        self.begin_room_drag(room_id)
        self.select_object("room", room_id)

    def resize_drag_to(self, room_id: str, corner: str, scene_pos: QPointF) -> None:
        from rfatlas.floorplans.coords import scene_to_model

        if not self._resize_anchor or self._resizing_room_id != room_id:
            return
        m = scene_to_model(scene_pos)
        p = snap_point(m.x, m.y, self.snap_m)
        x0, y0, x1, y1 = self._bounds_from_corner_drag(
            corner, self._resize_anchor, p
        )
        self._in_handle_resize = True
        try:
            if self._set_room_bounds_model(room_id, x0, y0, x1, y1):
                self.mark_dirty()
                self._refresh_room_graphics(room_id)
        finally:
            self._in_handle_resize = False

    def _set_room_bounds_model(
        self,
        room_id: str,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
    ) -> bool:
        xmin, xmax = sorted((x0, x1))
        ymin, ymax = sorted((y0, y1))
        if xmax - xmin < MIN_ROOM_M or ymax - ymin < MIN_ROOM_M:
            return False
        room = self._room(room_id)
        if not room or room.shape != "rect":
            return False
        room.vertices = rect_vertices(xmin, ymin, xmax, ymax)
        fl = self.current_floor()
        if fl and self.auto_walls:
            sync_auto_walls(fl, snap_m=min(self.snap_m, 0.1) or 0.05)
        elif fl:
            realign_openings(fl)
        return True

    def _refresh_room_graphics(self, room_id: str) -> None:
        self._rebuild_structure_items()
        for item in self.scene.items():
            if isinstance(item, RoomItem) and item.room.room_id == room_id:
                item.refresh()
        self._reselect("room", room_id, emit_signal=False)

    def set_room_dimensions(self, room_id: str, width_m: float, height_m: float) -> None:
        room = self._room(room_id)
        if not room or room.shape != "rect":
            return
        w, h = clamp_room_size(width_m, height_m)
        x0, y0, _, _ = room_bounds(room)
        if not self._set_room_bounds_model(room_id, x0, y0, x0 + w, y0 + h):
            return
        self._last_selection = ("room", room_id)
        self.rebuild_scene()
        self._push_undo()
        self.selection_changed.emit("room", room_id)

    def finish_resize_drag(self) -> None:
        """End corner-handle drag: one rebuild, undo step, keep room selected."""
        room_id = self._resizing_room_id or self._last_selection[1]
        self._resizing_room_id = None
        self._resize_anchor = None
        self._resize_corner = ""
        self._handle_drag_active = False
        if room_id:
            self._set_room_movable(room_id, True)
        if not self._pending_commit:
            self._room_drag_origin.clear()
            return
        fl = self.current_floor()
        if fl and room_id:
            room = self._room(room_id)
            if room:
                snap_room_to_neighbors(
                    room,
                    [r for r in fl.rooms if r.room_id != room_id],
                    step=self.snap_m or 0.25,
                )
            if self.auto_walls:
                sync_auto_walls(fl, snap_m=min(self.snap_m, 0.1) or 0.05)
        self._room_drag_origin.clear()
        had_commit = self._pending_commit
        self._pending_commit = False
        if room_id:
            self._last_selection = ("room", room_id)
        if had_commit:
            self._push_undo()
        # Defer rebuild so the handle mouse-release can finish first.
        self._schedule_rebuild_after_edit(room_id)

    def _schedule_rebuild_after_edit(self, room_id: str) -> None:
        self._deferred_room_id = room_id
        QTimer.singleShot(0, self._rebuild_after_edit)

    def _rebuild_after_edit(self) -> None:
        room_id = getattr(self, "_deferred_room_id", "")
        self._deferred_room_id = ""
        self.rebuild_scene()
        if room_id:
            self.selection_changed.emit("room", room_id)

    def _rebuild_structure_items(self) -> None:
        fl = self.current_floor()
        if not fl:
            return
        retired: list = []
        for item in list(self.scene.items()):
            if isinstance(item, (WallItem, OpeningItem)):
                self.scene.removeItem(item)
                if item in self._owned_items:
                    self._owned_items.remove(item)
                retired.append(item)
        for wall in fl.walls:
            item = WallItem(wall, selectable=not self.auto_walls)
            self.scene.addItem(item)
            self._owned_items.append(item)
        for opening in fl.openings:
            item = OpeningItem(opening, self)
            self.scene.addItem(item)
            self._owned_items.append(item)
        del retired

    def rotation_policy(self) -> tuple[bool, str]:
        """Return (allowed, user-facing hint)."""
        for item in self.scene.selectedItems():
            if isinstance(item, ResizeHandle):
                continue
            if isinstance(item, OpeningItem):
                if item.opening.wall_id:
                    label = "Door" if item.opening.kind == "door" else "Window"
                    return (
                        False,
                        f"{label} is locked to a wall and stays wall-aligned; "
                        "use Flip door for swing or drag to move along the wall.",
                    )
                return True, "Drag to move; rotate freely with R or Advanced rotation."
            if isinstance(item, AccessPointItem):
                return True, "Rotate router/Mesh AP with R or Advanced rotation."
        return False, ""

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
        item = self.scene.addPixmap(pix)
        scale = bg.width_m / max(pix.width(), 1)
        item.setScale(scale)
        item.setPos(model_to_scene(bg.origin))
        item.setOpacity(bg.opacity)
        item.setZValue(-5)

    def fit(self) -> None:
        rect = QRectF()
        floor = self.current_floor()
        if floor is not None:
            for room in floor.rooms:
                origin, w, h = room_scene_rect(room)
                room_rect = QRectF(origin, QPointF(origin.x() + w, origin.y() + h)).normalized()
                rect = room_rect if rect.isNull() else rect.united(room_rect)
        if rect.isNull():
            rect = self.scene.itemsBoundingRect()
        if rect.isNull():
            rect = QRectF(-6, -6, 12, 12)
        self.view.fitInView(rect.adjusted(-1.5, -1.5, 1.5, 1.5), Qt.AspectRatioMode.KeepAspectRatio)
        self.view.viewport().update()

    def add_room(self, room: Room) -> None:
        fl = self.current_floor()
        if not fl:
            return
        fl.rooms.append(room)
        if self.auto_walls:
            sync_auto_walls(fl, snap_m=min(self.snap_m, 0.1) or 0.05)
        self.rebuild_scene()
        self.fit()
        self.select_object("room", room.room_id)
        self._push_undo()
        self.status_message.emit(f"Added {room.name}")

    def add_room_sized(self, name: str, width_m: float, height_m: float) -> str | None:
        fl = self.current_floor()
        if not fl:
            return None
        room = create_rect_room(
            name=name, width_m=width_m, height_m=height_m, floor=fl
        )
        self.add_room(room)
        return room.room_id

    def begin_room_drag(self, room_id: str) -> None:
        room = self._room(room_id)
        if room:
            self._room_drag_origin[room_id] = room_bounds(room)

    def mark_dirty(self) -> None:
        self._pending_commit = True

    def finish_drag(self) -> None:
        if self.geometry_read_only or self.survey_display_mode:
            self._pending_commit = False
            self._room_drag_origin.clear()
            return
        if not self._pending_commit:
            self._room_drag_origin.clear()
            return
        fl = self.current_floor()
        if fl:
            for room_id in list(self._room_drag_origin):
                room = self._room(room_id)
                if room:
                    snap_room_to_neighbors(
                        room,
                        [r for r in fl.rooms if r.room_id != room_id],
                        step=self.snap_m or 0.25,
                    )
            if self.auto_walls:
                sync_auto_walls(fl, snap_m=min(self.snap_m, 0.1) or 0.05)
            else:
                realign_openings(fl)
        self._room_drag_origin.clear()
        self._pending_commit = False
        if self._last_selection[0] == "room" and self._last_selection[1]:
            room_id = self._last_selection[1]
        else:
            room_id = ""
        self._push_undo()
        self._schedule_rebuild_after_edit(room_id)

    def _room(self, room_id: str) -> Room | None:
        fl = self.current_floor()
        if not fl:
            return None
        return next((r for r in fl.rooms if r.room_id == room_id), None)

    def view_press(self, event) -> None:
        if self.geometry_read_only or self.survey_display_mode:
            return
        if not self.current_floor() or event.button() != Qt.MouseButton.LeftButton:
            return
        if self.tool == "select":
            return
        from rfatlas.floorplans.coords import scene_to_model

        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        m = scene_to_model(self.view.mapToScene(pos))
        pt = snap_point(m.x, m.y, self.snap_m)
        if self.tool == "door":
            self._place_opening("door", pt)
        elif self.tool == "window":
            self._place_opening("window", pt)
        elif self.tool == "router":
            self._place_ap("router", pt)
        elif self.tool == "mesh":
            self._place_ap("mesh", pt)
        self.set_tool("select")
        self.status_message.emit("Select tool")

    def view_release(self, event) -> None:
        if self.geometry_read_only or self.survey_display_mode:
            return
        if self._handle_drag_active or self._resizing_room_id:
            return
        if self.tool == "select":
            self._sync_selection()
        self.finish_drag()

    def _place_opening(self, kind: str, pt: Point2D) -> None:
        fl = self.current_floor()
        if not fl:
            return
        hit = pick_wall_hit(fl, pt)
        if hit:
            wall, position, angle = hit
            wall_id = wall.wall_id
        else:
            position, angle, wall_id = pt, 0.0, None
        opening = Opening(
            opening_id=new_id("open"),
            kind=kind,
            position=position,
            width_m=0.9 if kind == "door" else 1.2,
            angle_deg=angle,
            wall_id=wall_id,
        )
        fl.openings.append(opening)
        self.rebuild_scene()
        self.select_object(kind, opening.opening_id)
        self._push_undo()

    def _place_ap(self, kind: str, pt: Point2D) -> None:
        fl = self.current_floor()
        if not fl:
            return
        ap = AccessPoint(
            ap_id=new_id("ap"),
            kind=kind,
            position=pt,
            label="Router" if kind == "router" else "Mesh AP",
        )
        fl.access_points.append(ap)
        self.rebuild_scene()
        self.select_object(kind, ap.ap_id)
        self._push_undo()

    def select_object(self, kind: str, obj_id: str) -> None:
        self._reselect(kind, obj_id, emit_signal=True)

    def _sync_selection(self) -> None:
        for item in self.scene.selectedItems():
            if isinstance(item, ResizeHandle):
                continue
            k, oid = item.data(KIND), item.data(OID)
            if k and oid:
                self._last_selection = (str(k), str(oid))
                self._refresh_handles()
                self.selection_changed.emit(str(k), str(oid))
                return
        self._last_selection = ("", "")
        self._clear_handles()
        self.selection_changed.emit("", "")

    def delete_selection(self) -> None:
        """Compat alias."""
        self.delete_selected()

    def delete_selected(self) -> None:
        if self.geometry_read_only or self.survey_display_mode:
            return
        fl = self.current_floor()
        if not fl:
            return
        targets: list[tuple[str, str]] = []
        for item in self.scene.selectedItems():
            if isinstance(item, ResizeHandle):
                continue
            k, oid = item.data(KIND), item.data(OID)
            if k and oid:
                targets.append((str(k), str(oid)))
        if not targets:
            self.status_message.emit("Nothing selected")
            return
        for kind, oid in targets:
            if kind == "room":
                remove_room(fl, oid, snap_m=min(self.snap_m, 0.1) or 0.05)
            elif kind == "wall":
                fl.walls = [w for w in fl.walls if w.wall_id != oid]
                self.auto_walls = False
            elif kind in ("door", "window", "opening"):
                fl.openings = [o for o in fl.openings if o.opening_id != oid]
            elif kind in ("router", "mesh"):
                fl.access_points = [a for a in fl.access_points if a.ap_id != oid]
        self.rebuild_scene()
        self.selection_changed.emit("", "")
        self._push_undo()
        self.status_message.emit("Deleted")

    def undo(self) -> None:
        if not self._doc:
            return
        self._doc = self._undo.undo(self._doc)
        self.rebuild_scene()

    def redo(self) -> None:
        if not self._doc:
            return
        self._doc = self._undo.redo(self._doc)
        self.rebuild_scene()

    def can_undo(self) -> bool:
        return self._undo.can_undo()

    def can_redo(self) -> bool:
        return self._undo.can_redo()

    def rotate_selection(self, delta: float) -> None:
        allowed, hint = self.rotation_policy()
        if not allowed:
            if hint:
                self.status_message.emit(hint)
            return
        changed = False
        for item in self.scene.selectedItems():
            if isinstance(item, ResizeHandle):
                continue
            if isinstance(item, OpeningItem):
                if item.opening.wall_id:
                    continue
                item.opening.angle_deg = (item.opening.angle_deg + delta) % 360
                changed = True
            elif isinstance(item, AccessPointItem):
                item.ap.rotation_deg = (item.ap.rotation_deg + delta) % 360
                changed = True
        if not changed:
            return
        self.rebuild_scene()
        self._push_undo()

    def flip_door(self) -> None:
        for item in self.scene.selectedItems():
            if isinstance(item, OpeningItem) and item.opening.kind == "door":
                item.opening.swing_flip = not item.opening.swing_flip
        self.rebuild_scene()
        self._push_undo()

    def grab_screenshot(self, path: str) -> bool:
        pix = self.view.grab()
        return pix.save(path)

    def scene_point_for_model(self, p: Point2D) -> QPointF:
        return model_to_scene(p)

    def item_at_scene(self, scene_pt: QPointF) -> QGraphicsItem | None:
        return self.scene.itemAt(scene_pt, self.view.transform())