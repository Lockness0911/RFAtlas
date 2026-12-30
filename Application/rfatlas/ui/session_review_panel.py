"""Embedded RF spectrum review for saved recordings."""

from __future__ import annotations

from PySide6.QtCore import Qt, QRectF
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

import pyqtgraph as pg

from rfatlas.analysis.rf_constants import RF_BIN_WIDTH_MHZ, WATERFALL_ROWS
from rfatlas.hardware.channels import ChannelPlan
from rfatlas.sessions.session_labels import (
    band_label,
    engine_label,
    format_duration,
    format_local_time,
    path_label,
)
from rfatlas.sessions.session_review_engine import (
    build_rf_review,
    display_to_curves,
    focus_cycle_from_measurement,
    non_rf_measurement_summary,
)
from rfatlas.sessions.session_analytics import summarize_session
from rfatlas.sessions.store import SessionStore


class SessionReviewPanel(QWidget):

    def __init__(self, parent=None):
        super().__init__(parent)
        self._records: list[dict] = []
        self._session_id: str | None = None
        self._catalog: list[ChannelPlan] = []
        self._store: SessionStore | None = None
        self._play_index = 0
        self._play_ids: list[str] = []

        layout = QVBoxLayout(self)
        self.summary = QLabel("Open a recording to review captured data.")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

        sel = QHBoxLayout()
        sel.addWidget(QLabel("Frequency band"))
        self.band_combo = QComboBox()
        self.band_combo.currentIndexChanged.connect(self._refresh_rf_plots)
        sel.addWidget(self.band_combo)
        sel.addWidget(QLabel("Scan cycle"))
        self.cycle_combo = QComboBox()
        self.cycle_combo.currentIndexChanged.connect(self._refresh_rf_plots)
        sel.addWidget(self.cycle_combo)
        self.relative = QCheckBox("Relative display")
        self.relative.toggled.connect(self._refresh_rf_plots)
        sel.addWidget(self.relative)
        layout.addLayout(sel)

        self.plot_note = QLabel("")
        self.plot_note.setWordWrap(True)
        layout.addWidget(self.plot_note)

        self.spectrum_plot = pg.PlotWidget(title="Recorded RF Spectrum (uncalibrated)")
        self.spectrum_plot.setLabel("bottom", "Frequency", units="MHz")
        self.spectrum_plot.getAxis("bottom").enableAutoSIPrefix(False)
        self.spectrum_plot.setLabel("left", "Relative")
        self.current_curve = self.spectrum_plot.plot(
            pen=pg.mkPen("#38bdf8", width=1.5), name="Recorded"
        )
        self.peak_curve = self.spectrum_plot.plot(
            pen=pg.mkPen("#f59e0b", width=1), name="Peak"
        )
        self.avg_curve = self.spectrum_plot.plot(
            pen=pg.mkPen("#22c55e", width=1.2), name="Average"
        )
        self.spectrum_plot.addLegend(offset=(8, 8))
        layout.addWidget(self.spectrum_plot, stretch=2)

        self.waterfall_plot = pg.PlotWidget(title="Waterfall (completed cycles)")
        self.waterfall_plot.setLabel("bottom", "Frequency", units="MHz")
        self.waterfall_plot.getAxis("bottom").enableAutoSIPrefix(False)
        self.waterfall_plot.setLabel("left", "Cycle history")
        self.waterfall_image = pg.ImageItem(axisOrder="row-major")
        self.waterfall_image.setColorMap(pg.colormap.get("viridis"))
        self.waterfall_plot.addItem(self.waterfall_image)
        self.waterfall_plot.setYRange(0, WATERFALL_ROWS, padding=0)
        layout.addWidget(self.waterfall_plot, stretch=1)

        self.non_rf_note = QLabel("")
        self.non_rf_note.setWordWrap(True)
        layout.addWidget(self.non_rf_note)

        transport = QHBoxLayout()
        self.btn_prev = QPushButton("Previous")
        self.btn_prev.clicked.connect(self._step_prev)
        transport.addWidget(self.btn_prev)
        self.btn_next = QPushButton("Next")
        self.btn_next.clicked.connect(self._step_next)
        transport.addWidget(self.btn_next)
        self.timeline = QSlider(Qt.Orientation.Horizontal)
        self.timeline.valueChanged.connect(self._seek)
        transport.addWidget(self.timeline, stretch=1)
        self.step_label = QLabel("")
        transport.addWidget(self.step_label)
        layout.addLayout(transport)

        self._playback_callback = None

    def set_playback_callback(self, callback) -> None:
        self._playback_callback = callback

    def load_session(
        self,
        store: SessionStore,
        session_id: str,
        catalog: list[ChannelPlan],
        records: list[dict],
    ) -> None:
        self._store = store
        self._session_id = session_id
        self._catalog = catalog
        self._records = records
        manifest = store.load_manifest(session_id)
        summary = summarize_session(store, session_id, catalog)

        eng_parts = [
            f"{engine_label(k)} ×{v}" for k, v in sorted(summary.engines.items())
        ]
        self.summary.setText(
            f"<b>{manifest.title}</b><br>"
            f"Recorded {format_local_time(manifest.started_at)} · "
            f"Duration {format_duration(summary.duration_seconds)} · "
            f"{summary.measurement_count} measurements<br>"
            f"{', '.join(eng_parts) if eng_parts else 'No measurements'}<br>"
            f"<i>{summary.limitations}</i>"
        )

        self._play_ids = [
            str(r.get("measurement_id", "")) for r in records if r.get("measurement_id")
        ]
        self._play_index = 0
        self.timeline.setMaximum(max(0, len(self._play_ids) - 1))

        self._populate_cycle_band_combos()
        self._refresh_rf_plots()
        if self._play_ids:
            self._show_measurement_index(0)

    def _populate_cycle_band_combos(self) -> None:
        from rfatlas.sessions.session_review_engine import _cycles_from_records

        cycles = _cycles_from_records(self._records, self._catalog)
        self.cycle_combo.blockSignals(True)
        self.cycle_combo.clear()
        for cnum, path, mode, complete, specmap in cycles:
            flag = "complete" if complete else "incomplete"
            self.cycle_combo.addItem(
                f"Cycle {cnum} · {path_label(path)} · {flag}",
                (cnum, path),
            )
        self.cycle_combo.blockSignals(False)

        bands = set()
        for *_rest, specmap in cycles:
            bands.update(specmap.keys())
        if not bands:
            for r in self._records:
                b = (r.get("metadata") or {}).get("band")
                if b:
                    bands.add(str(b))
        ordered = [b for b in ("2.4ghz", "5ghz", "6ghz") if b in bands] + sorted(
            bands - {"2.4ghz", "5ghz", "6ghz"}
        )
        self.band_combo.blockSignals(True)
        self.band_combo.clear()
        for b in ordered:
            self.band_combo.addItem(band_label(b), b)
        self.band_combo.blockSignals(False)

    def _selected_cycle_path(self) -> tuple[int | None, int | None]:
        data = self.cycle_combo.currentData()
        if data:
            return int(data[0]), int(data[1])
        return None, None

    def _selected_band(self) -> str:
        b = self.band_combo.currentData()
        return str(b) if b else "5ghz"

    def _refresh_rf_plots(self) -> None:
        if not self._records:
            self.plot_note.setText("")
            self.current_curve.clear()
            self.peak_curve.clear()
            self.avg_curve.clear()
            self.waterfall_image.clear()
            return

        cycle, path = self._selected_cycle_path()
        band = self._selected_band()
        review = build_rf_review(
            self._records,
            self._catalog,
            band=band,
            cycle=cycle,
            path=path,
            relative=self.relative.isChecked(),
        )
        display = display_to_curves(
            review,
            relative=self.relative.isChecked(),
            suppress_centre=True,
        )

        notes = []
        if review.empty_reason:
            notes.append(review.empty_reason)
        if review.scan_mode:
            notes.append(
                f"Tri-band / full-band scan · {path_label(review.path)} · "
                f"cycle {review.cycle} "
                f"({'complete' if review.cycle_complete else 'incomplete'})"
            )
        self.plot_note.setText(" ".join(notes))

        if display.freq_mhz.size == 0 or display.latest_power is None:
            self.current_curve.clear()
            self.peak_curve.clear()
            self.avg_curve.clear()
            self.waterfall_image.clear()
            if not notes:
                self.plot_note.setText(
                    "No plottable RF Spectrum for this band. "
                    "Select another band or check Raw data."
                )
            return

        x = display.freq_mhz
        self.current_curve.setData(x, display.latest_power)
        if display.peak is not None:
            self.peak_curve.setData(x, display.peak)
        if display.average is not None:
            self.avg_curve.setData(x, display.average)

        xmin, xmax = float(x[0]), float(x[-1])
        self.spectrum_plot.setXRange(xmin, xmax, padding=0.02)

        levels = (-15.0, 50.0) if self.relative.isChecked() else (10.0, 65.0)
        self.waterfall_image.setImage(
            display.waterfall, autoLevels=False, levels=levels
        )
        span = xmax - xmin + RF_BIN_WIDTH_MHZ
        self.waterfall_image.setRect(QRectF(xmin, 0.0, span, float(WATERFALL_ROWS)))

    def _show_measurement_index(self, index: int) -> None:
        if not self._play_ids or not self._session_id:
            return
        index = max(0, min(index, len(self._play_ids) - 1))
        self._play_index = index
        self.timeline.blockSignals(True)
        self.timeline.setValue(index)
        self.timeline.blockSignals(False)

        mid = self._play_ids[index]
        record = self._records[index]
        meta = record.get("metadata") or {}
        eng = str(meta.get("engine", ""))
        ts = format_local_time(record.get("recorded_at"))
        self.step_label.setText(
            f"{index + 1}/{len(self._play_ids)} · {engine_label(eng)} · "
            f"{ts} · {path_label(meta.get('path'))}"
        )

        if eng == "rf_psd":
            cyc, path, band = focus_cycle_from_measurement(self._records, mid)
            if cyc is not None:
                for i in range(self.cycle_combo.count()):
                    if self.cycle_combo.itemData(i) == (cyc, path):
                        self.cycle_combo.setCurrentIndex(i)
                        break
            if band:
                for i in range(self.band_combo.count()):
                    if self.band_combo.itemData(i) == str(band).lower():
                        self.band_combo.setCurrentIndex(i)
                        break
            self.non_rf_note.setText("")
            self._refresh_rf_plots()
        else:
            self.non_rf_note.setText(non_rf_measurement_summary(record))
            if self._playback_callback:
                self._playback_callback(self._session_id, mid)

    def _step_prev(self) -> None:
        self._show_measurement_index(self._play_index - 1)

    def _step_next(self) -> None:
        self._show_measurement_index(self._play_index + 1)

    def _seek(self, value: int) -> None:
        self._show_measurement_index(value)