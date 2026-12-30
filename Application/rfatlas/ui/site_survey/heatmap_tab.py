"""Survey heatmap view (Phase 042 / 044.4)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from rfatlas.floorplans.coords import model_to_scene
from rfatlas.floorplans.models import Point2D
from rfatlas.floorplans.store import FloorPlanStore
from rfatlas.surveys.heatmap.export import annotated_heatmap_image
from rfatlas.surveys.heatmap.interpolate import interpolate_floor
from rfatlas.surveys.heatmap.layers import LAYER_CHOICES, RF_METHOD, value_extractor
from rfatlas.surveys.heatmap.path_compare import collect_path_delta_samples
from rfatlas.surveys.heatmap.raster import build_heatmap_raster, colour_legend_image
from rfatlas.surveys.compare import survey_filter_choices
from rfatlas.surveys.heatmap.samples import collect_spatial_samples
from rfatlas.surveys.store import SurveyStore
from rfatlas.ui.site_survey.survey_map import SurveyMapWidget


class SurveyHeatmapTab(QWidget):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.survey_store = SurveyStore()
        self.plan_store = FloorPlanStore()
        self._survey = None
        self._plan_doc = None
        self._raster_meta = None
        self._last_samples = []

        root = QVBoxLayout(self)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Survey"))
        self.survey_combo = QComboBox()
        self.survey_combo.currentIndexChanged.connect(self._load_survey)
        bar.addWidget(self.survey_combo, stretch=1)
        bar.addWidget(QLabel("Layer"))
        self.layer_combo = QComboBox()
        for layer in LAYER_CHOICES:
            self.layer_combo.addItem(layer.label, layer.layer_id)
        bar.addWidget(self.layer_combo)
        bar.addWidget(QLabel("Band"))
        self.band_combo = QComboBox()
        self.band_combo.addItem("Any", "")
        for b in ("2.4ghz", "5ghz", "6ghz"):
            self.band_combo.addItem(b, b)
        bar.addWidget(self.band_combo)
        bar.addWidget(QLabel("Channel"))
        self.channel_combo = QComboBox()
        self.channel_combo.addItem("Any", "")
        self.channel_combo.addItem("Centre bin", -1)
        bar.addWidget(self.channel_combo)
        bar.addWidget(QLabel("Path"))
        self.path_combo = QComboBox()
        self.path_combo.addItem("Any", "")
        self.path_combo.addItem("Path A", 0)
        self.path_combo.addItem("Path B", 1)
        bar.addWidget(self.path_combo)
        self.btn_render = QPushButton("Show heatmap")
        self.btn_render.clicked.connect(self._render)
        bar.addWidget(self.btn_render)
        root.addLayout(bar)

        ctrl = QHBoxLayout()
        ctrl.addWidget(QLabel("Opacity"))
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(20, 100)
        self.opacity.setValue(72)
        self.opacity.valueChanged.connect(self._opacity_changed)
        ctrl.addWidget(self.opacity)
        self.chk_markers = QCheckBox("Show markers")
        self.chk_markers.setChecked(True)
        self.chk_markers.toggled.connect(self._toggle_markers)
        ctrl.addWidget(self.chk_markers)
        self.chk_labels = QCheckBox("Show names")
        self.chk_labels.setChecked(True)
        self.chk_labels.toggled.connect(self._toggle_labels)
        ctrl.addWidget(self.chk_labels)
        ctrl.addWidget(QLabel("Scale"))
        self.scale_combo = QComboBox()
        self.scale_combo.addItem("Automatic", "auto")
        self.scale_combo.addItem("Fixed", "fixed")
        self.scale_combo.currentIndexChanged.connect(self._scale_mode_changed)
        ctrl.addWidget(self.scale_combo)
        self.scale_min = QDoubleSpinBox()
        self.scale_min.setRange(-1e6, 1e6)
        self.scale_min.setDecimals(3)
        self.scale_min.setEnabled(False)
        ctrl.addWidget(self.scale_min)
        self.scale_max = QDoubleSpinBox()
        self.scale_max.setRange(-1e6, 1e6)
        self.scale_max.setDecimals(3)
        self.scale_max.setValue(1.0)
        self.scale_max.setEnabled(False)
        ctrl.addWidget(self.scale_max)
        self.btn_export = QPushButton("Export image…")
        self.btn_export.clicked.connect(self._export)
        ctrl.addWidget(self.btn_export)
        ctrl.addStretch()
        root.addLayout(ctrl)

        legend_row = QHBoxLayout()
        self.legend_label = QLabel()
        self.legend_label.setMinimumHeight(56)
        legend_row.addWidget(self.legend_label)
        self.scale_label = QLabel("Colour scale: —")
        self.scale_label.setWordWrap(True)
        legend_row.addWidget(self.scale_label, stretch=1)
        root.addLayout(legend_row)

        self.map = SurveyMapWidget(marker_editing=False)
        root.addWidget(self.map, stretch=1)

        self.refresh_surveys()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh_surveys()

    def refresh_surveys(self) -> None:
        cur = self._survey.survey_id if self._survey else None
        self.survey_combo.blockSignals(True)
        self.survey_combo.clear()
        pick = -1
        for doc in self.survey_store.list_surveys():
            self.survey_combo.addItem(doc.name, doc.survey_id)
            if doc.survey_id == cur:
                pick = self.survey_combo.count() - 1
        if pick >= 0:
            self.survey_combo.setCurrentIndex(pick)
        elif self.survey_combo.count():
            self.survey_combo.setCurrentIndex(0)
        self.survey_combo.blockSignals(False)
        if self.survey_combo.count():
            self._load_survey()
        else:
            self._survey = None
            self._plan_doc = None
            self.map.clear_markers()
            self.map.clear_heatmap()
            self.scale_label.setText("Colour scale: —")
            self.legend_label.clear()

    def _layer(self):
        lid = self.layer_combo.currentData()
        return next(l for l in LAYER_CHOICES if l.layer_id == lid)

    def _load_survey(self, _idx: int = 0) -> None:
        sid = self.survey_combo.currentData()
        self.map.clear_markers()
        self.map.clear_heatmap()
        self.scale_label.setText("Colour scale: —")
        self.legend_label.clear()
        if not sid:
            self._survey = None
            self._plan_doc = None
            return
        try:
            self._survey = self.survey_store.load(str(sid))
            self._plan_doc = self.plan_store.load(self._survey.floor_plan.plan_id)
        except (OSError, KeyError, TypeError, ValueError) as exc:
            self._survey = None
            self._plan_doc = None
            QMessageBox.warning(self, "Heatmap", str(exc))
            return
        self.map.load_plan(self._plan_doc, self._survey.floor_id)
        self.map.sync_survey_points(self._survey)
        self.map.clear_heatmap()
        self.scale_label.setText("Colour scale: —")
        self._reload_channel_choices()

    def _reload_channel_choices(self) -> None:
        current = self.channel_combo.currentData()
        self.channel_combo.blockSignals(True)
        self.channel_combo.clear()
        self.channel_combo.addItem("Any", "")
        self.channel_combo.addItem("Centre bin", -1)
        if self._survey:
            for ch in survey_filter_choices(self._survey)["channels"]:
                self.channel_combo.addItem(str(ch), str(ch))
        idx = self.channel_combo.findData(current)
        self.channel_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.channel_combo.blockSignals(False)

    def _scale_mode_changed(self, _idx: int = 0) -> None:
        fixed = self.scale_combo.currentData() == "fixed"
        self.scale_min.setEnabled(fixed)
        self.scale_max.setEnabled(fixed)

    def _filters(self):
        band = str(self.band_combo.currentData() or "") or None
        ch_data = self.channel_combo.currentData()
        ch_idx = int(ch_data) if ch_data == -1 else -1
        channel_filter = str(ch_data) if ch_data not in ("", None, -1) else None
        path_data = self.path_combo.currentData()
        path_filter = int(path_data) if path_data != "" and path_data is not None else None
        return band, channel_filter, path_filter, ch_idx

    def _render(self) -> None:
        if self.survey_combo.currentData():
            try:
                self._survey = self.survey_store.load(str(self.survey_combo.currentData()))
            except (OSError, KeyError, TypeError, ValueError):
                pass
        if not self._survey or not self._plan_doc:
            return
        layer = self._layer()
        band, channel_filter, path_filter, ch_idx = self._filters()
        ext = value_extractor(layer.layer_id, channel_index=ch_idx)
        if layer.layer_id == "path_compare":
            samples = collect_path_delta_samples(
                self._survey,
                ext,
                band_filter=band,
                channel_filter=channel_filter,
            )
        else:
            samples = collect_spatial_samples(
                self._survey,
                ext,
                band_filter=band,
                channel_filter=channel_filter,
                path_filter=path_filter,
            )
        self._last_samples = samples
        floor = self._plan_doc.active_floor(self._survey.floor_id)
        if not floor:
            return
        grid = interpolate_floor(floor, samples)
        scale_mode = str(self.scale_combo.currentData() or "auto")
        vmin = vmax = None
        if scale_mode == "fixed":
            vmin = float(self.scale_min.value())
            vmax = float(self.scale_max.value())
            if vmax <= vmin:
                QMessageBox.information(self, "Heatmap", "Fixed scale maximum must be greater than minimum.")
                return
        raster = build_heatmap_raster(
            grid,
            units=layer.units,
            vmin=vmin,
            vmax=vmax,
            scale_mode=scale_mode,
        )
        self._raster_meta = raster
        if raster.sample_count == 0:
            QMessageBox.information(
                self,
                "Heatmap",
                "No measured values for this layer (missing data is not plotted as zero).",
            )
            self.map.clear_heatmap()
            return
        tl = model_to_scene(Point2D(raster.xmin, raster.ymax))
        br = model_to_scene(Point2D(raster.xmax, raster.ymin))
        from PySide6.QtCore import QRectF

        rect = QRectF(tl, br).normalized()
        self.map.set_heatmap_raster(raster.image, rect)
        if self.map._heatmap_item:
            self.map._heatmap_item.setOpacity(self.opacity.value() / 100.0)
        legend = colour_legend_image(vmin=raster.vmin, vmax=raster.vmax, units=layer.units)
        self.legend_label.setPixmap(QPixmap.fromImage(legend))
        if raster.vmin is not None and raster.vmax is not None:
            notes = []
            if raster.insufficient:
                notes.append(
                    "sparse coverage: grey cells are inside rooms but outside the interpolation radius of measured points"
                )
            notes.append(
                f"measured cells {raster.measured_cells}, interpolated {raster.interpolated_cells}, unmeasured {raster.unmeasured_cells}"
            )
            times = sorted({s.captured_at for s in samples if s.captured_at})
            time_note = ""
            if times:
                time_note = (
                    f" | captured {times[0]}"
                    if times[0] == times[-1]
                    else f" | captured {times[0]} – {times[-1]} (not simultaneous)"
                )
            unknown_env = [
                s for s in samples if s.channel_context == "unknown"
            ]
            env_note = ""
            if unknown_env:
                env_note = " | environmental channel context unknown"
            partial_note = ""
            if any(s.point_status == "partial" for s in samples) or any(
                cap.status in {"partial", "failed"} and cap.engine == "survey_band_scan"
                for pt in self._survey.points
                for cap in pt.captures
            ):
                partial_note = (
                    " | partial coverage: incomplete acquisition is included; "
                    "missing channels are not plotted as zero"
                )
            spread = ""
            if raster.data_vmin is not None and raster.data_vmax is not None:
                spread = f" | measured spread {raster.data_vmin:.4g} – {raster.data_vmax:.4g}"
            warn = f" | {raster.spread_warning}" if raster.spread_warning else ""
            method = f" | {RF_METHOD}" if layer.units.startswith("relative PSD") or layer.layer_id.startswith("rf_") else ""
            self.scale_label.setText(
                f"Colour scale: {raster.vmin:.4g} – {raster.vmax:.4g} {layer.units}"
                f"{spread} | {len(samples)} samples{time_note}{env_note}{partial_note} | "
                + "; ".join(notes)
                + warn
            )
            self.scale_label.setToolTip(RF_METHOD if method else layer.units)
        if scale_mode == "auto" and raster.data_vmin is not None and raster.data_vmax is not None:
            self.scale_min.blockSignals(True)
            self.scale_max.blockSignals(True)
            self.scale_min.setValue(raster.data_vmin)
            self.scale_max.setValue(raster.data_vmax)
            self.scale_min.blockSignals(False)
            self.scale_max.blockSignals(False)
        self.map.sync_survey_points(self._survey)
        self.map.fit_to_plan()
        self._toggle_markers(self.chk_markers.isChecked())
        self._toggle_labels(self.chk_labels.isChecked())

    def _opacity_changed(self, value: int) -> None:
        if self.map._heatmap_alive():
            self.map._heatmap_item.setOpacity(value / 100.0)  # type: ignore[union-attr]

    def _toggle_markers(self, show: bool) -> None:
        if not self._survey:
            return
        for item in self.map._point_items.values():
            item.setVisible(show)
        if self.map._user_item:
            self.map._user_item.setVisible(show)
        if show:
            self._toggle_labels(self.chk_labels.isChecked())

    def _toggle_labels(self, show: bool) -> None:
        self.map.set_labels_visible(show and self.chk_markers.isChecked())

    def _export(self) -> None:
        from rfatlas.ui.file_dialogs import get_save_file_name

        path, _ = get_save_file_name(
            self,
            "Export heatmap",
            "survey_heatmap.png",
            "PNG image (*.png)",
        )
        if not path:
            return
        if self._survey is None:
            return
        if self._raster_meta is None or self._raster_meta.vmin is None or self._raster_meta.vmax is None:
            self._render()
        if self._raster_meta is None or self._raster_meta.vmin is None or self._raster_meta.vmax is None:
            QMessageBox.warning(
                self,
                "Export heatmap",
                "Generate the selected heatmap layer before export. The colour scale is empty until the layer has been rendered.",
            )
            return
        band, channel_filter, path_filter, _ch_idx = self._filters()
        extra = []
        if self._raster_meta is not None and self._raster_meta.insufficient:
            extra.append(
                "Sparse coverage: grey cells are inside rooms but outside the interpolation radius of measured points."
            )
        if self._raster_meta is not None:
            extra.append(
                f"Measured cells {self._raster_meta.measured_cells}, interpolated {self._raster_meta.interpolated_cells}, unmeasured {self._raster_meta.unmeasured_cells}."
            )
        unknown_env = [s for s in self._last_samples if getattr(s, "channel_context", "") == "unknown"]
        if unknown_env:
            extra.append("Environmental channel context unknown.")
        times = sorted({s.captured_at for s in self._last_samples if s.captured_at})
        if times:
            extra.append(
                f"Captured {times[0]}"
                if times[0] == times[-1]
                else f"Captured {times[0]} – {times[-1]} (not simultaneous)."
            )
        image = annotated_heatmap_image(
            self.map.render_export_image(),
            raster=self._raster_meta,
            survey_name=self._survey.name,
            survey_id=self._survey.survey_id,
            layer_label=self._layer().label,
            band=band,
            channel=channel_filter,
            path=path_filter,
            extra_lines=extra,
        )
        image.save(path)
