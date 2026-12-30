"""Historical survey comparison and diagnostic reports (Phase 043)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from rfatlas.floorplans.coords import model_to_scene
from rfatlas.floorplans.models import Point2D
from rfatlas.floorplans.store import FloorPlanStore
from rfatlas.surveys.compare import compare_surveys, survey_filter_choices
from rfatlas.surveys.heatmap.layers import LAYER_CHOICES
from rfatlas.surveys.reports import (
    build_html_report,
    export_html_report,
    export_measurements_csv,
    survey_heatmap_raster,
)
from rfatlas.surveys.store import SurveyStore
from rfatlas.ui.site_survey.survey_map import SurveyMapWidget


class SurveyCompareTab(QWidget):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.survey_store = SurveyStore()
        self.plan_store = FloorPlanStore()
        self._result = None
        self._baseline = None
        self._comparison = None
        self._baseline_plan = None
        self._comparison_plan = None
        self._baseline_raster = None
        self._stats_text = "Statistics: —"
        self._meta_text = ""

        root = QVBoxLayout(self)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Baseline"))
        self.baseline_combo = QComboBox()
        self.baseline_combo.currentIndexChanged.connect(self._selection_changed)
        bar.addWidget(self.baseline_combo, stretch=1)
        bar.addWidget(QLabel("Comparison"))
        self.comparison_combo = QComboBox()
        self.comparison_combo.currentIndexChanged.connect(self._selection_changed)
        bar.addWidget(self.comparison_combo, stretch=1)
        bar.addWidget(QLabel("Layer"))
        self.layer_combo = QComboBox()
        for layer in LAYER_CHOICES:
            self.layer_combo.addItem(layer.label, layer.layer_id)
        bar.addWidget(self.layer_combo)
        bar.addWidget(QLabel("Band"))
        self.band_combo = QComboBox()
        bar.addWidget(self.band_combo)
        bar.addWidget(QLabel("Channel"))
        self.channel_combo = QComboBox()
        bar.addWidget(self.channel_combo)
        bar.addWidget(QLabel("Path"))
        self.path_combo = QComboBox()
        bar.addWidget(self.path_combo)
        self.btn_compare = QPushButton("Compare")
        self.btn_compare.clicked.connect(self.run_compare)
        bar.addWidget(self.btn_compare)
        root.addLayout(bar)

        export_bar = QHBoxLayout()
        self.btn_export_html = QPushButton("Export HTML report…")
        self.btn_export_html.clicked.connect(self._export_html)
        self.btn_export_png = QPushButton("Export PNG images…")
        self.btn_export_png.clicked.connect(self._export_png)
        self.btn_export_csv = QPushButton("Export CSV…")
        self.btn_export_csv.clicked.connect(self._export_csv)
        export_bar.addWidget(self.btn_export_html)
        export_bar.addWidget(self.btn_export_png)
        export_bar.addWidget(self.btn_export_csv)
        export_bar.addStretch()
        root.addLayout(export_bar)

        self.info_panel = QPlainTextEdit()
        self.info_panel.setReadOnly(True)
        self.info_panel.setMaximumHeight(120)
        self.info_panel.setPlainText("Select two saved surveys and compare.")
        root.addWidget(self.info_panel)
        self.legend_label = QLabel()
        root.addWidget(self.legend_label)
        self.warnings_label = self.info_panel
        self.stats_label = self.info_panel
        self.meta_label = self.info_panel

        maps = QSplitter(Qt.Orientation.Horizontal)
        self.baseline_map = SurveyMapWidget(marker_editing=False)
        self.comparison_map = SurveyMapWidget(marker_editing=False)
        self.difference_map = SurveyMapWidget(marker_editing=False)
        maps.addWidget(self._titled("Baseline", self.baseline_map))
        maps.addWidget(self._titled("Comparison", self.comparison_map))
        maps.addWidget(self._titled("Difference", self.difference_map))
        root.addWidget(maps, stretch=1)

        self.refresh_surveys()

    def _set_info(self, warnings: str, stats: str, meta: str) -> None:
        parts = [warnings.strip(), stats.strip(), meta.strip()]
        self.info_panel.setPlainText("\n".join(p for p in parts if p))

    def _fit_maps(self) -> None:
        for widget in (self.baseline_map, self.comparison_map, self.difference_map):
            widget.fit_to_plan()

    def _titled(self, title: str, widget: QWidget) -> QWidget:
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel(title))
        layout.addWidget(widget, stretch=1)
        return box

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh_surveys()

    def refresh_surveys(self) -> None:
        base_id = self.baseline_combo.currentData()
        other_id = self.comparison_combo.currentData()
        docs = self.survey_store.list_surveys()
        self.baseline_combo.blockSignals(True)
        self.comparison_combo.blockSignals(True)
        self.baseline_combo.clear()
        self.comparison_combo.clear()
        self.comparison_combo.addItem("None", "")
        for doc in docs:
            label = f"{doc.name} ({doc.survey_id[-6:]})"
            self.baseline_combo.addItem(label, doc.survey_id)
            self.comparison_combo.addItem(label, doc.survey_id)
        self._restore_combo(self.baseline_combo, base_id)
        self._restore_combo(self.comparison_combo, other_id)
        self.baseline_combo.blockSignals(False)
        self.comparison_combo.blockSignals(False)
        self._reload_filters()

    def _restore_combo(self, combo: QComboBox, survey_id) -> None:
        if survey_id:
            idx = combo.findData(survey_id)
            if idx >= 0:
                combo.setCurrentIndex(idx)
                return
        if combo.count():
            combo.setCurrentIndex(0)

    def _selection_changed(self, _idx: int = 0) -> None:
        self._reload_filters()

    def _reload_filters(self) -> None:
        surveys = []
        for sid in (self.baseline_combo.currentData(), self.comparison_combo.currentData()):
            if not sid:
                continue
            try:
                surveys.append(self.survey_store.load(str(sid)))
            except (OSError, KeyError, TypeError, ValueError):
                continue
        bands: set[str] = set()
        channels: set[str] = set()
        paths: set[int] = set()
        for survey in surveys:
            choices = survey_filter_choices(survey)
            bands.update(choices["bands"])
            channels.update(choices["channels"])
            paths.update(choices["paths"])
        self._fill_combo(self.band_combo, [("Any", "")], [(b, b) for b in sorted(bands)])
        self._fill_combo(
            self.channel_combo,
            [("Any", "")],
            [(c, c) for c in sorted(channels, key=lambda v: (len(v), v))],
        )
        self._fill_combo(
            self.path_combo,
            [("Any", "")],
            [(str(p), p) for p in sorted(paths)],
        )

    def _fill_combo(self, combo: QComboBox, first, rest) -> None:
        current = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        for label, data in list(first) + list(rest):
            combo.addItem(label, data)
        idx = combo.findData(current)
        combo.setCurrentIndex(idx if idx >= 0 else 0)
        combo.blockSignals(False)

    def _filters(self):
        band = str(self.band_combo.currentData() or "") or None
        channel = str(self.channel_combo.currentData() or "") or None
        path_data = self.path_combo.currentData()
        path = int(path_data) if path_data != "" and path_data is not None else None
        layer_id = str(self.layer_combo.currentData() or "rf_relative_power")
        return layer_id, band, channel, path

    def _load_plan(self, survey):
        try:
            return self.plan_store.load(survey.floor_plan.plan_id)
        except (OSError, KeyError, TypeError, ValueError):
            return None

    def _show_raster(self, map_widget: SurveyMapWidget, survey, plan, raster) -> None:
        map_widget.clear_markers()
        map_widget.clear_heatmap()
        if plan is None or survey is None:
            return
        map_widget.load_plan(plan, survey.floor_id)
        map_widget.sync_survey_points(survey)
        if raster is None:
            return
        tl = model_to_scene(Point2D(raster.xmin, raster.ymax))
        br = model_to_scene(Point2D(raster.xmax, raster.ymin))
        map_widget.set_heatmap_raster(raster.image, QRectF(tl, br).normalized())
        map_widget.sync_survey_points(survey)
        if raster.vmin is not None and raster.vmax is not None:
            from PySide6.QtGui import QPixmap
            from rfatlas.surveys.heatmap.raster import colour_legend_image

            self.legend_label.setPixmap(
                QPixmap.fromImage(
                    colour_legend_image(vmin=raster.vmin, vmax=raster.vmax, units=raster.units)
                )
            )

    def run_compare(self) -> None:
        base_id = self.baseline_combo.currentData()
        other_id = self.comparison_combo.currentData()
        if not base_id:
            QMessageBox.information(self, "Compare", "Select a baseline survey.")
            return
        try:
            self._baseline = self.survey_store.load(str(base_id))
        except (OSError, KeyError, TypeError, ValueError) as exc:
            QMessageBox.warning(self, "Compare", str(exc))
            return
        self._baseline_plan = self._load_plan(self._baseline)
        base_floor = (
            self._baseline_plan.active_floor(self._baseline.floor_id)
            if self._baseline_plan
            else None
        )
        layer_id, band, channel, path = self._filters()
        self._result = None
        self._comparison = None
        self._comparison_plan = None
        self.comparison_map.clear_markers()
        self.comparison_map.clear_heatmap()
        self.difference_map.clear_markers()
        self.difference_map.clear_heatmap()

        if not other_id:
            raster, samples = survey_heatmap_raster(
                self._baseline,
                base_floor,
                layer_id=layer_id,
                band_filter=band,
                channel_filter=channel,
                path_filter=path,
            )
            self._baseline_raster = raster
            self._show_raster(self.baseline_map, self._baseline, self._baseline_plan, raster)
            self._fill_single_stats(samples, raster)
            self._fill_meta(self._baseline, None)
            self._set_info(
                "Single-survey view. Select a comparison survey to calculate differences.",
                self._stats_text,
                self._meta_text,
            )
            QTimer.singleShot(0, self._fit_maps)
            return

        try:
            self._comparison = self.survey_store.load(str(other_id))
        except (OSError, KeyError, TypeError, ValueError) as exc:
            QMessageBox.warning(self, "Compare", str(exc))
            return
        self._comparison_plan = self._load_plan(self._comparison)
        other_floor = (
            self._comparison_plan.active_floor(self._comparison.floor_id)
            if self._comparison_plan
            else None
        )
        result = compare_surveys(
            self._baseline,
            self._comparison,
            baseline_floor=base_floor,
            comparison_floor=other_floor,
            baseline_plan=self._baseline_plan,
            comparison_plan=self._comparison_plan,
            layer_id=layer_id,
            band_filter=band,
            channel_filter=channel,
            path_filter=path,
        )
        self._result = result
        self._baseline_raster = result.baseline.raster
        self._show_raster(
            self.baseline_map, self._baseline, self._baseline_plan, result.baseline.raster
        )
        self._show_raster(
            self.comparison_map,
            self._comparison,
            self._comparison_plan,
            result.comparison.raster,
        )
        self._show_raster(
            self.difference_map,
            self._baseline,
            self._baseline_plan,
            result.difference_raster,
        )
        notes = result.compatibility.blockers + result.compatibility.warnings
        self._fill_compare_stats(result)
        self._fill_meta(self._baseline, self._comparison)
        self._set_info(
            " ".join(notes) if notes else "Surveys are compatible for difference calculation.",
            self._stats_text,
            self._meta_text,
        )
        QTimer.singleShot(0, self._fit_maps)

    def _fill_single_stats(self, samples, raster) -> None:
        if not samples:
            self._stats_text = "Statistics: no recorded values for this layer."
            return
        vals = [s.value for s in samples]
        scale = "—"
        if raster and raster.vmin is not None and raster.vmax is not None:
            scale = f"{raster.vmin:.3g} – {raster.vmax:.3g} {raster.units}"
        self._stats_text = (
            f"Statistics: {len(vals)} samples, min {min(vals):.3g}, max {max(vals):.3g}, "
            f"mean {sum(vals)/len(vals):.3g}. Colour scale: {scale} (relative / not calibrated)."
        )

    def _fill_compare_stats(self, result) -> None:
        parts = []
        for side, tag in ((result.baseline, "Baseline"), (result.comparison, "Comparison")):
            rf = next(s for s in side.stats if s.layer_id == "rf_relative_power")
            if rf.recorded:
                parts.append(
                    f"{tag} RF n={rf.count} mean={rf.mean:.3g} {rf.units}"
                )
            else:
                parts.append(f"{tag} RF not recorded")
            for lid in ("env_noise", "channel_util"):
                st = next(s for s in side.stats if s.layer_id == lid)
                if st.recorded:
                    parts.append(f"{tag} {st.label} mean={st.mean:.3g} {st.units}")
                else:
                    parts.append(f"{tag} {st.label} not recorded")
        for delta in result.layer_deltas:
            if delta.get("mean_delta") is None:
                parts.append(f"{delta['label']}: change not calculated")
            else:
                parts.append(f"{delta['label']} Δmean={delta['mean_delta']:.3g} {delta['units']}")
        if result.shared_vmin is not None and result.shared_vmax is not None:
            parts.append(
                f"Shared colour scale: {result.shared_vmin:.3g} – {result.shared_vmax:.3g} {result.units}"
            )
        if result.difference_raster and result.difference_raster.vmin is not None:
            parts.append(
                f"Difference scale: {result.difference_raster.vmin:.3g} – "
                f"{result.difference_raster.vmax:.3g} {result.difference_raster.units}"
            )
        self._stats_text = "Statistics: " + " | ".join(parts)

    def _fill_meta(self, baseline, comparison) -> None:
        def _one(survey) -> str:
            cfg = survey.profile_config or {}
            return (
                f"{survey.name} [{survey.survey_id}] created {survey.created_at or '—'} "
                f"updated {survey.updated_at or '—'} profile {survey.profile} "
                f"band {cfg.get('band', '—')} ch {cfg.get('channel', '—')} path {cfg.get('path', '—')} "
                f"plan {survey.floor_plan.plan_id} rev {survey.floor_plan.revision or '—'}"
            )

        text = "Baseline: " + _one(baseline)
        if comparison is not None:
            text += "\nComparison: " + _one(comparison)
        self._meta_text = text

    def _export_html(self) -> None:
        if self._baseline is None:
            self.run_compare()
        if self._baseline is None:
            return
        from rfatlas.ui.file_dialogs import get_save_file_name

        path, _ = get_save_file_name(
            self, "Export HTML report", "survey_report.html", "HTML (*.html)"
        )
        if not path:
            return
        html_text = build_html_report(
            self._baseline,
            baseline_floor=(
                self._baseline_plan.active_floor(self._baseline.floor_id)
                if self._baseline_plan
                else None
            ),
            baseline_plan=self._baseline_plan,
            comparison=self._comparison,
            comparison_result=self._result,
            layer_id=self._filters()[0],
            band_filter=self._filters()[1],
            channel_filter=self._filters()[2],
            path_filter=self._filters()[3],
        )
        export_html_report(Path(path), html_text)

    def _export_png(self) -> None:
        if self._baseline is None:
            self.run_compare()
        from rfatlas.ui.file_dialogs import get_existing_directory

        directory = get_existing_directory(self, "Export PNG images")
        if not directory:
            return
        written = []
        skipped = []
        from rfatlas.surveys.heatmap.export import annotated_heatmap_image

        layer_id, band, channel, path_filter = self._filters()
        mapping = {
            "survey_baseline.png": (self.baseline_map, self._baseline, self._baseline_raster),
            "survey_comparison.png": (
                self.comparison_map,
                self._comparison,
                None if self._result is None else self._result.comparison.raster,
            ),
            "survey_difference.png": (
                self.difference_map,
                self._baseline,
                None if self._result is None else self._result.difference_raster,
            ),
        }
        for name, (widget, survey, raster) in mapping.items():
            if raster is None or raster.vmin is None or raster.vmax is None:
                skipped.append(name)
                continue
            path = Path(directory) / name
            image = annotated_heatmap_image(
                widget.render_export_image(),
                raster=raster,
                survey_name="" if survey is None else survey.name,
                survey_id="" if survey is None else survey.survey_id,
                layer_label=layer_id,
                band=band,
                channel=channel,
                path=path_filter,
            )
            if image.save(str(path)):
                written.append(path)
        if not written:
            QMessageBox.information(
                self,
                "Export",
                "No rendered heatmap images to export. Generate the selected comparison layers first.",
            )
        elif skipped:
            QMessageBox.information(
                self,
                "Export",
                "Exported rendered heatmaps. Unrendered layers were skipped: " + ", ".join(skipped),
            )

    def _export_csv(self) -> None:
        if self._baseline is None:
            self.run_compare()
        if self._baseline is None:
            return
        from rfatlas.ui.file_dialogs import get_save_file_name

        path, _ = get_save_file_name(
            self, "Export CSV", "survey_measurements.csv", "CSV (*.csv)"
        )
        if not path:
            return
        surveys = [self._baseline]
        if self._comparison is not None:
            surveys.append(self._comparison)
        export_measurements_csv(Path(path), surveys)
