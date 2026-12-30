"""Read-only floor plan view with survey markers."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from rfatlas.floorplans.coords import scene_to_model
from rfatlas.floorplans.models import Floor, FloorPlanDocument, Room
from rfatlas.surveys.models import PointKind, SurveyDocument, SurveyPoint
from rfatlas.ui.floor_plan.editor import FloorPlanEditor
from rfatlas.ui.site_survey.items import KIND, PID, SurveyPointItem, UserPositionItem
from rfatlas.ui.site_survey.map_tools import ADD_POINT, SELECT
from rfatlas.ui.site_survey.fit_bounds import (
    export_map_pixel_size,
    floor_plan_scene_rect,
    floor_rooms_scene_rect,
)
from rfatlas.ui.site_survey.heatmap_layer import HeatmapLayerItem
from rfatlas.ui.site_survey.overlay import RoomNameOverlay, WallGuideOverlay, sync_room_labels


class SurveyMapWidget(QWidget):
    """Floor plan canvas for surveys (geometry is never editable)."""

    point_clicked = Signal(str)
    map_empty_clicked = Signal(float, float)
    map_add_clicked = Signal(float, float)
    delete_requested = Signal()
    undo_requested = Signal()

    def __init__(self, parent=None, *, marker_editing: bool = True):
        super().__init__(parent)
        self._marker_editing = marker_editing
        self.editor = FloorPlanEditor()
        self.editor.corner_resize_enabled = False
        self.editor.room_labels_visible = False
        self.editor.survey_display_mode = True
        self.editor.geometry_read_only = True
        self.editor.setEnabled(True)
        self._heatmap_item: HeatmapLayerItem | None = None
        self._map_tool = SELECT
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        toolbar = QHBoxLayout()
        self._tool_group = QButtonGroup(self)
        self.btn_select = QPushButton("Select")
        self.btn_select.setCheckable(True)
        self.btn_select.setChecked(True)
        self.btn_select.setToolTip("Select markers (default)")
        self.btn_add = QPushButton("Add")
        self.btn_add.setCheckable(True)
        self.btn_add.setToolTip("Click the map to place a new marker")
        self.btn_delete = QPushButton("Delete")
        self.btn_delete.setToolTip("Delete selected marker (Del)")
        self.btn_delete.clicked.connect(self.delete_requested.emit)
        self.btn_undo = QPushButton("Undo")
        self.btn_undo.setToolTip("Undo marker change (Ctrl+Z)")
        self.btn_undo.clicked.connect(self.undo_requested.emit)
        self._tool_group.addButton(self.btn_select)
        self._tool_group.addButton(self.btn_add)
        self.btn_select.clicked.connect(lambda: self.set_map_tool(SELECT))
        self.btn_add.clicked.connect(lambda: self.set_map_tool(ADD_POINT))
        toolbar.addWidget(self.btn_select)
        toolbar.addWidget(self.btn_add)
        toolbar.addWidget(self.btn_delete)
        toolbar.addWidget(self.btn_undo)
        self.btn_fit = QPushButton("Fit")
        self.btn_fit.setToolTip("Fit rooms to view")
        self.btn_fit.clicked.connect(self.fit_to_plan)
        toolbar.addWidget(self.btn_fit)
        toolbar.addStretch()
        layout.addLayout(toolbar)
        layout.addWidget(self.editor, stretch=1)
        if not marker_editing:
            self.btn_select.hide()
            self.btn_add.hide()
            self.btn_delete.hide()
            self.btn_undo.hide()
        self._point_items: dict[str, SurveyPointItem] = {}
        self._user_item: UserPositionItem | None = None
        self._highlight_id: str | None = None
        self._guides = WallGuideOverlay()
        self._floor: Floor | None = None
        self._fitted_plan_id: str | None = None
        self._room_labels: list[RoomNameOverlay] = []
        self._fit_pending = False
        orig_press = self.editor.view.mousePressEvent

        def press(event: QMouseEvent) -> None:
            if (
                event.button() == event.button().LeftButton
                and self.editor.tool == "select"
            ):
                sp = self.editor.view.mapToScene(
                    event.position().toPoint()
                    if hasattr(event, "position")
                    else event.pos()
                )
                pid = self._hit_survey_point(sp)
                if pid:
                    self.point_clicked.emit(pid)
                    event.accept()
                    return
                m = scene_to_model(sp)
                if self._marker_editing and self._map_tool == ADD_POINT:
                    self.map_add_clicked.emit(m.x, m.y)
                elif self._marker_editing:
                    self.map_empty_clicked.emit(m.x, m.y)
                event.accept()
                return
            orig_press(event)

        self.editor.view.mousePressEvent = press  # type: ignore[method-assign]

    def set_map_tool(self, tool: str) -> None:
        if not self._marker_editing:
            tool = SELECT
        self._map_tool = tool
        self.btn_select.setChecked(tool == SELECT)
        self.btn_add.setChecked(tool == ADD_POINT)

    def map_tool(self) -> str:
        return self._map_tool

    def _hit_survey_point(self, scene_pos) -> str | None:
        hit = self.editor.scene.itemAt(scene_pos, self.editor.view.transform())
        while hit is not None:
            if hit.data(KIND) == "survey_point" and hit.data(PID):
                return str(hit.data(PID))
            if hit.data(KIND) == "survey_label" and hit.data(PID):
                return str(hit.data(PID))
            hit = hit.parentItem()
        nearest_id = None
        nearest_d2 = 0.35 * 0.35
        for pid, item in self._point_items.items():
            try:
                dx = float(item.scenePos().x()) - float(scene_pos.x())
                dy = float(item.scenePos().y()) - float(scene_pos.y())
            except RuntimeError:
                continue
            dist2 = dx * dx + dy * dy
            if dist2 <= nearest_d2:
                nearest_d2 = dist2
                nearest_id = pid
        return nearest_id

    def fit_to_plan(self) -> None:
        view = self.editor.view
        try:
            viewport = view.viewport()
        except RuntimeError:
            return
        if viewport.width() < 8 or viewport.height() < 8:
            self._fit_pending = True
            return
        rect = self._geometry_scene_rect()
        if rect and rect.width() > 1e-6 and rect.height() > 1e-6:
            view.resetTransform()
            view.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
            view.viewport().update()
            self._fit_pending = False
            return
        self.editor.fit()

    def _geometry_scene_rect(self):
        extras = []
        for item in self._point_items.values():
            extras.append((item.point.x_m, item.point.y_m))
        return floor_plan_scene_rect(self._floor, extra_points=extras) or floor_rooms_scene_rect(
            self._floor
        )

    def _schedule_fit(self) -> None:
        self._fit_pending = True
        QTimer.singleShot(0, self._apply_pending_fit)

    def _apply_pending_fit(self) -> None:
        if self._fit_pending and self._floor:
            self.fit_to_plan()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._fit_pending and self._floor:
            self._apply_pending_fit()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._fit_pending and self._floor:
            self._apply_pending_fit()

    def _heatmap_alive(self) -> bool:
        item = self._heatmap_item
        if item is None:
            return False
        try:
            item.scene()
            return True
        except RuntimeError:
            self._heatmap_item = None
            return False

    def _drop_heatmap_item(self) -> None:
        if self._heatmap_alive():
            try:
                self.editor.scene.removeItem(self._heatmap_item)
            except RuntimeError:
                pass
        self._heatmap_item = None

    def load_plan(self, doc: FloorPlanDocument | None, floor_id: str | None) -> None:
        plan_key = f"{doc.plan_id}:{floor_id}" if doc and floor_id else None
        needs_fit = plan_key != self._fitted_plan_id
        self._drop_heatmap_item()
        self._clear_survey_items()
        # Detach overlays before the scene rebuild so Python wrappers stay valid.
        self._room_labels = sync_room_labels(self.editor.scene, None, self._room_labels)
        self.editor.load(doc, floor_id, fit_view=False)
        self._floor = doc.active_floor(str(floor_id)) if doc and floor_id else None
        self._room_labels = sync_room_labels(self.editor.scene, self._floor, [])
        self.editor._finalize_survey_display()
        if doc:
            self.editor.set_tool("select")
            self.set_map_tool(SELECT)
            self._schedule_fit()
            if needs_fit:
                self._fitted_plan_id = plan_key

    def set_heatmap_visible(self, visible: bool) -> None:
        self.editor.set_heatmap_room_fill_occluded(False)
        if self._heatmap_alive():
            self._heatmap_item.setVisible(visible)  # type: ignore[union-attr]

    def set_heatmap_raster(self, image, scene_rect) -> None:
        if not self._heatmap_alive():
            self._heatmap_item = HeatmapLayerItem()
            self.editor.scene.addItem(self._heatmap_item)
        self._heatmap_item.set_raster(image, scene_rect)  # type: ignore[union-attr]
        self.set_heatmap_visible(True)
        self.stabilize_room_appearance()
        for item in self._point_items.values():
            item._tag.update()

    def clear_heatmap(self) -> None:
        if self._heatmap_alive():
            self._heatmap_item.clear_layer()  # type: ignore[union-attr]
            self._heatmap_item.setVisible(False)  # type: ignore[union-attr]
        else:
            self._heatmap_item = None
        self.editor.set_heatmap_room_fill_occluded(False)
        self.stabilize_room_appearance()

    def stabilize_room_appearance(self) -> None:
        """Keep fills/labels consistent after marker sync or mode changes."""
        self.editor._finalize_survey_display()
        for label in self._room_labels:
            try:
                label._place()
                label.setVisible(True)
            except RuntimeError:
                pass

    def _clear_survey_items(self) -> None:
        self._guides.clear(self.editor.scene)
        for item in list(self._point_items.values()):
            try:
                if item._tag.scene() is self.editor.scene and item._tag.parentItem() is None:
                    self.editor.scene.removeItem(item._tag)
            except RuntimeError:
                pass
            try:
                if item.scene() is self.editor.scene:
                    self.editor.scene.removeItem(item)
            except RuntimeError:
                pass
        self._point_items.clear()
        if self._user_item:
            try:
                if self._user_item.scene() is self.editor.scene:
                    self.editor.scene.removeItem(self._user_item)
            except RuntimeError:
                pass
            self._user_item = None

    def clear_markers(self) -> None:
        self._clear_survey_items()

    def show_guides(self, room: Room | None, x_m: float, y_m: float, *, enabled: bool = True) -> None:
        if not enabled:
            self._guides.clear(self.editor.scene)
            return
        self._guides.show_for_point(self.editor.scene, room, x_m, y_m)

    def sync_survey_points(self, survey: SurveyDocument | None) -> None:
        """Refresh markers without resetting viewport."""
        self._clear_survey_items()
        if not survey:
            self.stabilize_room_appearance()
            return
        self._highlight_id = survey.current_point_id
        placed: list[tuple[float, float]] = []
        for pt in survey.points:
            if pt.point_kind == PointKind.WALK_STREAM.value:
                continue
            item = SurveyPointItem(pt, highlight=pt.point_id == self._highlight_id)
            dx = dy = 0.0
            nearby = 0
            for px, py in placed:
                if abs(pt.x_m - px) < 1.6 and abs(pt.y_m - py) < 1.6:
                    nearby += 1
            if nearby:
                dy -= 1.35 * nearby
                dx += 0.85 if nearby % 2 else -0.35
            item.set_label_offset(dx, dy)
            placed.append((pt.x_m, pt.y_m))
            self.editor.scene.addItem(item)
            item.attach_label(self.editor.scene)
            self._point_items[pt.point_id] = item
        if survey.user_position:
            x = float(survey.user_position.get("x_m", 0))
            y = float(survey.user_position.get("y_m", 0))
            self.set_user_position(x, y)
        self.stabilize_room_appearance()

    def show_survey(self, survey: SurveyDocument | None, *, fit: bool = False) -> None:
        self.sync_survey_points(survey)
        if fit:
            self.fit_to_plan()

    def set_user_position(self, x_m: float, y_m: float) -> None:
        if self._user_item:
            try:
                self.editor.scene.removeItem(self._user_item)
            except RuntimeError:
                pass
        self._user_item = UserPositionItem(x_m, y_m)
        self.editor.scene.addItem(self._user_item)

    def refresh_point(self, pt: SurveyPoint) -> None:
        if pt.point_kind == PointKind.WALK_STREAM.value:
            return
        item = self._point_items.get(pt.point_id)
        if item:
            item.point = pt
            item.refresh(highlight=pt.point_id == self._highlight_id)
        else:
            item = SurveyPointItem(pt, highlight=pt.point_id == self._highlight_id)
            self.editor.scene.addItem(item)
            item.attach_label(self.editor.scene)
            self._point_items[pt.point_id] = item

    def set_labels_visible(self, visible: bool) -> None:
        for item in self._point_items.values():
            item.set_label_visible(visible)

    def set_highlight(self, point_id: str | None) -> None:
        self._highlight_id = point_id
        for pid, item in self._point_items.items():
            item.refresh(highlight=pid == point_id)

    def render_export_image(
        self,
        *,
        width: int | None = None,
        height: int | None = None,
    ) -> QImage:
        """Render the floor plan scene without toolbar, buttons or scrollbars."""
        rect = self._geometry_scene_rect()
        if rect is None or rect.width() < 1e-6 or rect.height() < 1e-6:
            rect = QRectF(-6, -6, 12, 12)
        auto_w, auto_h, margin = export_map_pixel_size(rect)
        image_w = int(width) if width else auto_w
        image_h = int(height) if height else auto_h
        image_w = max(image_w, 320)
        image_h = max(image_h, 240)
        margin = min(margin, max(16, image_w // 14), max(16, image_h // 14))
        inner = QRectF(
            margin,
            margin,
            max(1, image_w - 2 * margin),
            max(1, image_h - 2 * margin),
        )
        scale = min(inner.width() / rect.width(), inner.height() / rect.height())
        draw_w = max(1, int(round(rect.width() * scale)))
        draw_h = max(1, int(round(rect.height() * scale)))
        map_image = QImage(draw_w, draw_h, QImage.Format.Format_ARGB32)
        map_image.fill(QColor("#f8fafc"))
        map_painter = QPainter(map_image)
        map_painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        map_painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        scene = self.editor.scene
        scene.setProperty("rfatlas_export_render", True)
        try:
            scene.render(
                map_painter,
                QRectF(0, 0, draw_w, draw_h),
                rect,
                Qt.AspectRatioMode.IgnoreAspectRatio,
            )
        finally:
            scene.setProperty("rfatlas_export_render", False)
        map_painter.end()
        image = QImage(image_w, image_h, QImage.Format.Format_ARGB32)
        image.fill(QColor("#f8fafc"))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.drawImage(
            int(round(inner.x() + (inner.width() - draw_w) / 2)),
            int(round(inner.y() + (inner.height() - draw_h) / 2)),
            map_image,
        )
        painter.end()
        return image
