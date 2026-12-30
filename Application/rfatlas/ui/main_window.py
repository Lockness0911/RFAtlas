"""RF Atlas graphical diagnostic interface."""

import time

import numpy as np
import pyqtgraph as pg

from PySide6.QtCore import QCoreApplication, QThread, QRectF, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QTabWidget,
    QStackedWidget,
    QLabel,
    QPushButton,
    QComboBox,
    QCheckBox,
    QPlainTextEdit,
)

from rfatlas.acquisition.controller import AcquisitionController
from rfatlas.acquisition.scope_display import raw_buffer_word_series
from rfatlas.acquisition.scope_mode import ScopeCapture
from rfatlas.acquisition.scope_profiles import scope_hardware_capture_enabled
from rfatlas.analysis.band_scan_history import BandScanHistoryStore, BandScanKey
from rfatlas.analysis.measurement_history import (
    HistoryKey,
    MeasurementHistoryStore,
)
from rfatlas.analysis.rf_constants import (
    DEFAULT_HISTORY_LIMIT,
    RF_BINS,
    RF_BIN_WIDTH_MHZ,
    RF_SPAN_MHZ,
    WATERFALL_ROWS,
)
from rfatlas.hardware.channels import (
    ChannelPlan,
    channels_for_band,
    find_plan,
    rf_axis_limits,
)
from rfatlas.hardware.compatibility import band_label, supported_bands
from rfatlas.hardware.radio import discover_channels, plan_from_key
from rfatlas.ui.band_scan_session import BandScanSession
from rfatlas.ui.live_schedule import (
    consume_pending_channel,
    consume_pending_path,
    live_rf_control_enabled,
)
from rfatlas.ui.floor_plan import FloorPlanTab
from rfatlas.ui.acquisition_runtime import snapshot_from_main
from rfatlas.ui.site_survey import SiteSurveyTab, SurveyCompareTab, SurveyHeatmapTab
from rfatlas.ui.sessions_tab import SessionsTab
from rfatlas.data_paths import branding_icon
from rfatlas.ui.worker import AcquisitionWorker
from rfatlas.sessions.band_scan_playback import build_band_scan_playback
from rfatlas.sessions.recorder import SessionRecorder
from rfatlas.sessions.serialize import restore_measurement_record


class MainWindow(QMainWindow):

    def __init__(self):
        super().__init__()

        self.controller = AcquisitionController()
        self._worker_busy = False
        self.live_running = False
        self.live_path = 0
        self._pending_path: int | None = None
        self._pending_channel: ChannelPlan | None = None
        self._alternate_paths = False
        self._alternate_last: int | None = None
        self._last_acquire_engine: str | None = None
        self._scope_plot_stale = True
        self.recorder = SessionRecorder()
        self.recorder.on_state_changed(self._update_recording_indicator)
        self._playback_scan_mode: str | None = None
        self._playback_scan_path: int | None = None
        self._playback_band_hint: str | None = None
        self._band_scan_last_complete: dict = {}
        self._survey_capture_pending = False
        self._survey_band_scan_step = None
        self._survey_band_scan_cancelled = False
        self._survey_walk_live = False

        try:
            if getattr(self.controller, "hardware_available", False) and self.controller.transport.interface:
                self._channel_catalog = discover_channels(
                    self.controller.transport.interface
                )
            else:
                self._channel_catalog = list(self.controller.channel_catalog or [])
        except Exception as exc:
            self._channel_catalog = []
            self.statusBar().showMessage(
                self._hardware_status_message(
                    str(exc), prefix="Channel catalog unavailable"
                )
            )
        self._selected_plan = find_plan(
            self._channel_catalog, "5ghz", 36
        ) or (self._channel_catalog[0] if self._channel_catalog else plan_from_key("5ghz", 36))
        self.controller.channel_catalog = self._channel_catalog
        self.controller.set_rf_channel(self._selected_plan)

        self.history = MeasurementHistoryStore(RF_BINS, DEFAULT_HISTORY_LIMIT)
        self.band_scan_history = BandScanHistoryStore(
            DEFAULT_HISTORY_LIMIT, WATERFALL_ROWS
        )
        self.band_scan = BandScanSession()
        self._band_scan_cycle_count = 0
        self._band_scan_started: float | None = None
        self._tri_band_panels: dict[str, dict] = {}
        self._active_key: HistoryKey | None = None
        self._active_band_key: BandScanKey | None = None
        self._centre_mhz = self._selected_plan.centre_mhz
        self._display = self.history.reprocess(
            self._active_key or HistoryKey(
                self._selected_plan.band,
                self._selected_plan.number,
                0,
            ),
            True,
            False,
        )

        self._last_elapsed = 0.0
        self._last_sweep_end: float | None = None
        self._rate_window: list[float] = []
        self.acq_thread: QThread | None = None
        self.worker = None

        self.setWindowTitle(
            "RF Atlas — Wireless & RF Diagnostics"
        )
        icon_path = branding_icon()
        if icon_path is not None:
            self.setWindowIcon(QIcon(str(icon_path)))
        self.resize(1280, 860)

        pg.setConfigOptions(
            background="#10151d",
            foreground="#d1d5db",
            antialias=True,
        )

        root = QWidget()
        layout = QVBoxLayout(root)

        header = QHBoxLayout()
        self.connection = QLabel(self._hardware_banner())
        header.addWidget(self.connection)
        self.recording_indicator = QLabel("")
        self.recording_indicator.setStyleSheet("color: #e74c3c; font-weight: bold;")
        header.addWidget(self.recording_indicator)
        self.playback_banner = QLabel("")
        self.playback_banner.setStyleSheet(
            "background:#4a3728;color:#f5e6d3;padding:4px 8px;font-weight:bold;"
        )
        self.playback_banner.setVisible(False)
        header.addWidget(self.playback_banner)
        header.addStretch()

        layout.addLayout(header)

        self.stop_live_button = QPushButton("Stop live acquisition")
        self.stop_live_button.setEnabled(False)
        self.stop_live_button.clicked.connect(self.stop_live)
        layout.addWidget(self.stop_live_button)

        self.tabs = QTabWidget()
        self.tabs.currentChanged.connect(self._on_main_tab_changed)
        from rfatlas.ui.popup_guard import ComboPopupGuard, close_combo_popups

        self._popup_guard = ComboPopupGuard(self)
        self._close_combo_popups = close_combo_popups
        layout.addWidget(self.tabs)

        self.build_rf_tab()
        self.build_bb_tab()
        self.build_la_tab()
        self.build_env_tab()
        try:
            self.build_sessions_tab()
            self.build_floor_plan_tab()
            self.build_site_survey_tab()

            self.setCentralWidget(root)
            self._refresh_controls()
            self._update_live_status(idle=True)
            self._update_recording_indicator()
            recovered = self.recorder.recover_interrupted_on_startup()
            if recovered:
                titles = ", ".join(m.title for m in recovered[:3])
                self.statusBar().showMessage(
                    f"Recovered {len(recovered)} interrupted session(s): {titles}"
                )
            else:
                self.statusBar().showMessage("Ready")
            self._apply_hardware_availability()
            self._start_acquisition_thread()
        except Exception:
            self.shutdown_acquisition(force=True)
            raise

    def _start_acquisition_thread(self):
        self.acq_thread = QThread(self)
        self.worker = AcquisitionWorker(self.controller)
        self.worker.moveToThread(self.acq_thread)

        self.worker.result.connect(self.handle_result)
        self.worker.error.connect(self.handle_error)
        self.worker.idle.connect(self._on_worker_idle)
        self.acq_thread.start()
        self.worker.request_startup()
        self._hardware_timer = QTimer(self)
        self._hardware_timer.setInterval(1500)
        self._hardware_timer.timeout.connect(self._poll_hardware_presence)
        self._hardware_timer.start()

    def make_plot(self, title, unit):
        plot = pg.PlotWidget(title=title)
        plot.setLabel("bottom", "Frequency", units="MHz")
        plot.getAxis("bottom").enableAutoSIPrefix(False)
        plot.setLabel("left", unit)
        plot.showGrid(x=True, y=True, alpha=0.2)
        plot.disableAutoRange(axis="x")
        return plot

    def build_rf_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        controls = QHBoxLayout()

        self.rf_scan_mode = QComboBox()
        self.rf_scan_mode.addItems(
            ["Single channel", "Full band", "All bands"]
        )
        self.rf_scan_mode.currentIndexChanged.connect(
            self._on_scan_mode_changed
        )

        self.rf_band = QComboBox()
        self._fill_band_combo(self.rf_band)
        self.rf_band.currentIndexChanged.connect(self._on_band_changed)

        self.rf_channel = QComboBox()
        self._populate_channel_combo()
        self.rf_channel.currentIndexChanged.connect(self._on_channel_changed)

        self.rf_path = QComboBox()
        self.rf_path.addItems(["Path A", "Path B"])
        self.rf_path.currentIndexChanged.connect(self._on_path_changed)

        self.dc = QCheckBox("Suppress centre artefact")
        self.dc.setChecked(True)
        self.dc.toggled.connect(self._reprocess_rf_display)

        self.relative = QCheckBox("Relative power")
        self.relative.toggled.connect(self._reprocess_rf_display)

        self._alternate = QCheckBox("Alternate A/B")
        self._alternate.toggled.connect(self._on_alternate_toggled)

        self._btn_rf_capture = QPushButton("Capture RF spectrum")
        self._btn_rf_capture.clicked.connect(self._capture_rf_once)

        controls.addWidget(QLabel("Scan"))
        controls.addWidget(self.rf_scan_mode)
        controls.addWidget(QLabel("Band"))
        controls.addWidget(self.rf_band)
        controls.addWidget(QLabel("Channel"))
        controls.addWidget(self.rf_channel)
        controls.addWidget(self.rf_path)
        controls.addWidget(self.dc)
        controls.addWidget(self.relative)
        controls.addWidget(self._alternate)
        controls.addWidget(self._btn_rf_capture)

        layout.addLayout(controls)

        live_controls = QHBoxLayout()

        self._btn_rf_live = QPushButton("Start live spectrum")
        self._btn_rf_live.clicked.connect(self.start_live)

        self._btn_band_scan_once = QPushButton("Scan band once")
        self._btn_band_scan_once.clicked.connect(
            lambda: self.start_band_scan(continuous=False)
        )

        self._btn_band_scan_live = QPushButton("Continuous band scan")
        self._btn_band_scan_live.clicked.connect(
            lambda: self.start_band_scan(continuous=True)
        )

        self.peak_enabled = QCheckBox("Peak hold")
        self.average_enabled = QCheckBox("Averaging")
        self.peak_enabled.setChecked(True)
        self.average_enabled.setChecked(True)
        self.peak_enabled.toggled.connect(self._reprocess_rf_display)
        self.average_enabled.toggled.connect(self._reprocess_rf_display)

        clear = QPushButton("Clear history")
        clear.clicked.connect(self.clear_history)

        live_controls.addWidget(self._btn_rf_live)
        live_controls.addWidget(self._btn_band_scan_once)
        live_controls.addWidget(self._btn_band_scan_live)
        live_controls.addWidget(self.peak_enabled)
        live_controls.addWidget(self.average_enabled)
        live_controls.addWidget(clear)

        self._btn_recover = QPushButton("Maintenance: recover adapter")
        self._btn_recover.clicked.connect(self.recover_hardware)
        live_controls.addWidget(self._btn_recover)

        layout.addLayout(live_controls)

        self.rf_status = QLabel("Idle")
        layout.addWidget(self.rf_status)

        self.rf_plot = self.make_plot(
            "RF Power Spectral Density", "Relative dB"
        )

        self.rf_curve = self.rf_plot.plot(
            pen=pg.mkPen("#38bdf8", width=1.5), name="Current"
        )
        self.peak_curve = self.rf_plot.plot(
            pen=pg.mkPen("#f59e0b", width=1), name="Peak hold"
        )
        self.average_curve = self.rf_plot.plot(
            pen=pg.mkPen("#22c55e", width=1.5), name="Averaging"
        )
        self.rf_plot.addLegend(offset=(8, 8))

        self.waterfall_plot = pg.PlotWidget(title="RF Waterfall")
        self.waterfall_plot.setLabel("bottom", "Frequency", units="MHz")
        self.waterfall_plot.getAxis("bottom").enableAutoSIPrefix(False)
        self.waterfall_plot.setLabel("left", "Sweep history")
        self.waterfall_plot.disableAutoRange(axis="x")
        self.waterfall_plot.disableAutoRange(axis="y")

        self.waterfall_image = pg.ImageItem(axisOrder="row-major")
        self._waterfall_colormap = pg.colormap.get("viridis")
        self.waterfall_image.setColorMap(self._waterfall_colormap)

        self.waterfall_plot.addItem(self.waterfall_image)

        self._waterfall_levels = (10.0, 65.0)
        self._waterfall_cbar = pg.ColorBarItem(
            values=self._waterfall_levels,
            colorMap=self._waterfall_colormap,
            label="dB",
        )
        self._waterfall_cbar.setImageItem(
            self.waterfall_image,
            insert_in=self.waterfall_plot.getPlotItem(),
        )

        self.waterfall_plot.setXLink(self.rf_plot)
        self.waterfall_plot.setYRange(0, WATERFALL_ROWS, padding=0)

        self.rf_single_page = QWidget()
        single_layout = QVBoxLayout(self.rf_single_page)
        single_layout.setContentsMargins(0, 0, 0, 0)
        single_layout.addWidget(self.rf_plot, 3)
        single_layout.addWidget(self.waterfall_plot, 2)

        self.rf_tri_band_tabs = QTabWidget()
        self.rf_plot_stack = QStackedWidget()
        self.rf_plot_stack.addWidget(self.rf_single_page)
        self.rf_plot_stack.addWidget(self.rf_tri_band_tabs)
        layout.addWidget(self.rf_plot_stack, 5)

        self._update_waterfall_geometry()
        self._apply_display()

        self.rf_info = QLabel("No capture")
        layout.addWidget(self.rf_info)

        self.tabs.addTab(tab, "RF Spectrum")

    def build_bb_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        self._btn_bb_capture = QPushButton(
            "Capture baseband spectrum - Path A"
        )
        self._btn_bb_capture.clicked.connect(
            lambda: self.acquire("bb_psd", 0)
        )

        layout.addWidget(self._btn_bb_capture)

        self.bb_plot = self.make_plot(
            "Baseband Power Spectral Density",
            "Raw power",
        )

        self.bb_curve = self.bb_plot.plot(
            pen=pg.mkPen("#a78bfa", width=1.5)
        )

        layout.addWidget(self.bb_plot)

        self.bb_info = QLabel("No capture")
        layout.addWidget(self.bb_info)

        self.tabs.addTab(tab, "Baseband Spectrum")

    def build_la_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        self._btn_la_capture = QPushButton("Capture logic analyser")
        self._btn_la_capture.clicked.connect(self._acquire_logic_analyser)
        layout.addWidget(self._btn_la_capture)

        self.la_info = QLabel("Logic analyser: not captured yet")
        layout.addWidget(self.la_info)

        self.la_output = QPlainTextEdit()
        self.la_output.setReadOnly(True)
        self.la_output.setMaximumHeight(180)
        layout.addWidget(self.la_output)

        scope_row = QHBoxLayout()
        scope_row.addWidget(QLabel("Scope profile:"))
        self.scope_profile_combo = QComboBox()
        for profile_id in ScopeCapture.profile_ids():
            self.scope_profile_combo.addItem(profile_id, profile_id)
        scope_row.addWidget(self.scope_profile_combo, stretch=1)
        self._btn_scope_capture = QPushButton("Validate scope capture")
        self._btn_scope_capture.clicked.connect(self._acquire_scope)
        scope_row.addWidget(self._btn_scope_capture)
        layout.addLayout(scope_row)

        scope_banner = (
            "Scope capture is not currently supported. Logic analyser capture remains available."
        )
        self.scope_info = QLabel(scope_banner)
        self.scope_info.setWordWrap(True)
        layout.addWidget(self.scope_info)

        self.scope_plot = pg.PlotWidget(
            title="No scope capture yet"
        )
        self.scope_plot.setLabel("bottom", "Sample index")
        self.scope_plot.setLabel("left", "Word value")
        self.scope_plot.showGrid(x=True, y=True, alpha=0.3)
        self.scope_plot_curve = self.scope_plot.plot(pen=pg.mkPen("#2ecc71"))
        layout.addWidget(self.scope_plot, stretch=1)

        self.tabs.addTab(tab, "Logic Analyser")

    def build_env_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)

        env_row = QHBoxLayout()
        env_row.addWidget(QLabel("Band"))
        self.env_band = QComboBox()
        self._fill_band_combo(self.env_band)
        self.env_band.currentIndexChanged.connect(self._populate_env_channel_combo)
        env_row.addWidget(self.env_band)
        env_row.addWidget(QLabel("Channel"))
        self.env_channel = QComboBox()
        env_row.addWidget(self.env_channel, stretch=1)
        self._btn_env_capture = QPushButton("Read environment")
        self._btn_env_capture.clicked.connect(self._acquire_environment)
        env_row.addWidget(self._btn_env_capture)
        layout.addLayout(env_row)
        self._populate_env_channel_combo()

        self.env_output = QPlainTextEdit()
        self.env_output.setReadOnly(True)
        layout.addWidget(self.env_output)

        self.tabs.addTab(tab, "Environment")

    def build_sessions_tab(self):
        self.sessions_tab = SessionsTab(
            self.recorder,
            playback_callback=self.display_recorded_measurement,
            channel_catalog=self._channel_catalog,
            playback_mode_callback=self.set_playback_mode,
            connection_review_callback=self._review_connection_session,
        )
        self.tabs.addTab(self.sessions_tab, "Sessions")

    def build_floor_plan_tab(self):
        self.floor_plan_tab = FloorPlanTab(self)
        self.tabs.addTab(self.floor_plan_tab, "Floor Plan")

    def build_site_survey_tab(self):
        self.site_survey_tab = SiteSurveyTab(self)
        self.site_survey_tab.bind_acquisition(
            self._survey_acquire_step,
            self._survey_blocks_survey_ui,
            self._survey_cancel_capture,
        )
        self.site_survey_tab.bind_recording(self.recorder, self._channel_catalog)
        self.site_survey_tab.bind_walk_live(
            self._survey_walk_start,
            self._survey_walk_stop,
        )
        self.tabs.addTab(self.site_survey_tab, "Site Survey")
        self.survey_heatmap_tab = SurveyHeatmapTab(self)
        self.tabs.addTab(self.survey_heatmap_tab, "Survey Heatmap")
        self.survey_compare_tab = SurveyCompareTab(self)
        self.tabs.addTab(self.survey_compare_tab, "Survey Compare")
        from rfatlas.ui.connection_tab import ConnectionDiagnosticsTab

        self.connection_tab = ConnectionDiagnosticsTab(
            self,
            rf_acquire=self._connection_rf_acquire,
            env_acquire=self._connection_env_acquire,
            channel_catalog=self._channel_catalog,
        )
        self.tabs.addTab(self.connection_tab, "Connection Diagnostics")
        self.connection_tab.set_rf_hardware_available(
            bool(getattr(self.controller, "hardware_available", False))
        )
        interrupted = self.site_survey_tab.recover_interrupted()
        if interrupted:
            self.statusBar().showMessage(
                f"Interrupted surveys: {', '.join(interrupted[:3])}"
            )

    def _review_connection_session(self, conn_session_id: str) -> None:
        if not hasattr(self, "connection_tab"):
            return
        index = self.tabs.indexOf(self.connection_tab)
        if index >= 0:
            self.tabs.setCurrentIndex(index)
        self.connection_tab.review_session(conn_session_id)

    def _on_main_tab_changed(self, index: int) -> None:
        closer = getattr(self, "_close_combo_popups", None)
        if callable(closer):
            closer(self)
        if hasattr(self, "site_survey_tab") and self.tabs.widget(index) is self.site_survey_tab:
            self.site_survey_tab.refresh_plans()
            self.site_survey_tab.refresh_survey_list()
        if hasattr(self, "survey_heatmap_tab") and self.tabs.widget(index) is self.survey_heatmap_tab:
            self.survey_heatmap_tab.refresh_surveys()
        if hasattr(self, "survey_compare_tab") and self.tabs.widget(index) is self.survey_compare_tab:
            self.survey_compare_tab.refresh_surveys()
        if hasattr(self, "sessions_tab") and self.tabs.widget(index) is self.sessions_tab:
            self.sessions_tab.refresh_sessions()
        if hasattr(self, "connection_tab") and self.tabs.widget(index) is self.connection_tab:
            if not self.connection_tab._adapters_loaded:
                self.connection_tab.refresh_adapters()
            self.connection_tab.refresh_sessions()

    def _plan_for_survey_step(self, step) -> ChannelPlan | None:
        cfg = step.config or {}
        band = str(cfg.get("band") or "")
        channel = int(cfg.get("channel") or 0)
        if not band or not channel:
            return None
        return find_plan(self._channel_catalog, band, channel)

    def _survey_blocks_survey_ui(self) -> bool:
        """Block point placement / capture except during survey walk live."""
        if self._survey_walk_live:
            return False
        return self._worker_busy or self.band_scan.active

    def _sync_survey_acquisition_ui(self) -> None:
        if not hasattr(self, "site_survey_tab"):
            return
        self.site_survey_tab.apply_acquisition_runtime(snapshot_from_main(self))

    def _end_survey_walk(self, *, save: bool = True, error: str = "") -> None:
        if not self._survey_walk_live and not (
            hasattr(self, "site_survey_tab") and self.site_survey_tab.walk_capture_active()
        ):
            return
        self._survey_walk_live = False
        if hasattr(self, "site_survey_tab"):
            self.site_survey_tab.on_walk_acquisition_ended(save=save, error=error)

    def _survey_acquire_step(self, step) -> bool:
        from rfatlas.surveys.profiles import SURVEY_BAND_SCAN

        if self.live_running:
            return False
        if step.engine == SURVEY_BAND_SCAN:
            if self._worker_busy or self.band_scan.active:
                return False
            self._survey_band_scan_step = step
            self._survey_band_scan_cancelled = False
            if step.config and step.config.get("scan_mode") == "all_bands":
                self._ensure_tri_band_tabs()
            self.band_scan.begin(
                catalog=self._channel_catalog,
                scan_mode="all_bands",
                band=self._supported_bands()[0],
                path=step.path,
                continuous=False,
            )
            self._band_scan_cycle_count = 0
            self._band_scan_last_complete.clear()
            if not self._prepare_band_scan_step():
                self.band_scan.finish()
                self._survey_band_scan_step = None
                return False
            self._refresh_controls()
            self.acquire("rf_psd", self.band_scan.path)
            return True
        if self._worker_busy or self.band_scan.active:
            return False
        if step.engine == "rf_psd":
            plan = self._plan_for_survey_step(step)
            if plan is not None:
                self._selected_plan = plan
                self.controller.set_rf_channel(plan)
        if step.engine == "environment":
            plan = self._plan_for_survey_step(step)
            if plan is None:
                cfg = step.config or {}
                band = str(cfg.get("band") or "")
                channel = int(cfg.get("channel") or 0)
                if band and channel:
                    plan = plan_from_key(band, channel, verified=False)
            if plan is None:
                return False
            self.controller.set_rf_channel(plan)
        self._survey_capture_pending = True
        self.acquire(step.engine, step.path)
        return True

    def _maybe_deliver_survey_band_scan(self, *, error: str = "") -> None:
        if not self._survey_band_scan_step or self.band_scan.active:
            return
        step = self._survey_band_scan_step
        self._survey_band_scan_step = None
        bands: dict = {}
        incomplete = bool(error)
        for band, acc in self.band_scan.accumulators.items():
            if acc.segments:
                stitched = acc.stitch()
                bands[band] = {
                    "segment_count": len(acc.segments),
                    "limitations": stitched.limitations,
                }
            else:
                incomplete = True
        if len(bands) < len(self._supported_bands()):
            incomplete = True
        result = {
            "engine": "survey_band_scan",
            "scan_mode": "all_bands",
            "path": step.path,
            "bands": bands,
            "segment_total": len(self.band_scan.steps),
            "incomplete": incomplete,
        }
        if incomplete and not error:
            error = "Tri-band scan incomplete"
        if hasattr(self, "site_survey_tab"):
            self.site_survey_tab.on_acquisition_result(result, error=error)
        self._refresh_controls()

    def _survey_walk_start(self, step) -> bool:
        if self._survey_walk_live:
            return False
        if self._worker_busy or self.live_running or self.band_scan.active:
            return False
        if step.engine == "rf_psd":
            plan = self._plan_for_survey_step(step)
            if plan is not None:
                self._selected_plan = plan
                self.controller.set_rf_channel(plan)
        self._survey_walk_live = True
        self.live_running = True
        self.live_path = 0
        self._alternate_last = None
        self._refresh_controls()
        self.acquire("rf_psd", self.live_path)
        return True

    def _survey_walk_stop(self) -> None:
        if self.live_running:
            self.stop_live()
        else:
            self._end_survey_walk(save=True)

    def _survey_cancel_capture(self) -> None:
        from rfatlas.acquisition.cancel import request_cancel

        request_cancel()
        if self._survey_band_scan_step:
            self._survey_band_scan_cancelled = True
            self.band_scan.request_stop()
            if not self._worker_busy:
                self._finalize_band_scan_cycle_if_partial(incomplete=True)
                self.band_scan.finish()
                self._maybe_deliver_survey_band_scan(error="Capture cancelled")
            else:
                self._refresh_controls()
        elif self._survey_capture_pending and not self._worker_busy:
            self._survey_capture_pending = False
            if hasattr(self, "site_survey_tab"):
                self.site_survey_tab.on_acquisition_result(
                    {"engine": self._last_acquire_engine or "unknown"},
                    error="Capture cancelled",
                )
            self._refresh_controls()

    def set_playback_mode(self, active: bool, detail: str = "") -> None:
        self.playback_banner.setVisible(active)
        if active:
            self.playback_banner.setText(
                detail or "PLAYBACK — recorded session (not live hardware)"
            )
        else:
            self._clear_playback_scan_mode()

    def display_recorded_measurement(
        self, session_id: str, measurement_id: str
    ) -> None:
        self.set_playback_mode(True)
        store = self.recorder.store
        record = store.load_measurement(session_id, measurement_id)
        meta = record.get("metadata") or {}
        records = store.list_measurements(session_id)
        plan = build_band_scan_playback(
            records,
            self._channel_catalog,
            focus_measurement_id=measurement_id,
        )
        if plan is not None:
            self._apply_band_scan_playback(plan)
            return
        payload = restore_measurement_record(record)
        self._clear_playback_scan_mode()
        self.handle_result(payload, playback=True)

    def _clear_playback_scan_mode(self) -> None:
        self._playback_scan_mode = None
        self._playback_scan_path = None
        self._playback_band_hint = None

    def _apply_band_scan_playback(self, plan) -> None:
        self._playback_scan_mode = plan.scan_mode
        self._playback_scan_path = plan.path
        if plan.scan_mode == "full_band" and plan.cycles:
            focus = next(
                (c for c in plan.cycles if c.scan_cycle == plan.focus_cycle),
                plan.cycles[0],
            )
            if focus.spectra_by_band:
                self._playback_band_hint = next(iter(focus.spectra_by_band.keys()))

        for key in self._band_scan_keys():
            self.band_scan_history.clear(key)

        for spectrum in plan.append_spectra:
            self.band_scan_history.append(spectrum, scan_mode=plan.scan_mode)

        self._band_scan_cycle_count = len(plan.cycles)
        if plan.scan_mode == "all_bands":
            self.rf_plot_stack.setCurrentIndex(1)
        else:
            self.rf_plot_stack.setCurrentIndex(0)

        self._reprocess_band_display()
        status = "complete" if plan.focus_complete else "INCOMPLETE"
        self.rf_info.setText(
            f"Playback band scan | mode {plan.scan_mode} | "
            f"cycle {plan.focus_cycle} ({status}) | "
            f"path {plan.path} | cycles in session: {len(plan.cycles)}"
        )
        self.tabs.setCurrentIndex(0)
        self.statusBar().showMessage(
            f"Playback: {plan.scan_mode} cycle {plan.focus_cycle} ({status})"
        )

    def _update_recording_indicator(self) -> None:
        manifest = self.recorder.active_manifest()
        if self.recorder.is_recording() and manifest:
            self.recording_indicator.setText(
                f"● REC {manifest.title} ({manifest.measurement_count})"
            )
        elif manifest and manifest.status == "paused":
            self.recording_indicator.setText(f"⏸ Paused — {manifest.title}")
        else:
            self.recording_indicator.setText("")

    def _apply_recording_context_for_capture(self, engine: str) -> None:
        self.recorder.clear_context()
        if not self.recorder.is_recording():
            return
        if hasattr(self, "site_survey_tab"):
            survey = getattr(self.site_survey_tab, "_survey", None)
            point_id = getattr(self.site_survey_tab, "_active_point_id", None)
            if survey is not None:
                self.recorder.set_context(survey_id=survey.survey_id)
            if point_id:
                self.recorder.set_context(survey_point_id=point_id)
        if engine == "rf_psd" and self.live_running:
            self.recorder.set_context(live_spectrum=True)
        elif engine == "rf_psd" and self.band_scan.active:
            step = self.band_scan.current_step()
            band = step[0] if step else None
            self.recorder.set_context(
                scan_mode=self.band_scan.scan_mode,
                scan_cycle=self._band_scan_cycle_count + 1,
                segment_index=self.band_scan.index + 1,
                segment_band=band,
                continuous_scan=self.band_scan.continuous,
            )

    def _maybe_record_result(self, result: dict) -> str | None:
        try:
            mid = self.recorder.try_record(result)
            if mid:
                self._update_recording_indicator()
                if hasattr(self, "sessions_tab"):
                    self.sessions_tab.refresh_sessions()
                if hasattr(self, "site_survey_tab"):
                    self.site_survey_tab.set_last_measurement_ref(
                        self.recorder.active_session_id, mid
                    )
                return mid
        except Exception as exc:
            self.statusBar().showMessage(f"Session recording failed: {exc}")
        return None

    def _supported_bands(self) -> list[str]:
        return supported_bands()

    def _fill_band_combo(self, combo: QComboBox) -> None:
        combo.blockSignals(True)
        combo.clear()
        bands = self._supported_bands()
        pick = 0
        for index, band in enumerate(bands):
            combo.addItem(band_label(band), band)
            if band == "5ghz":
                pick = index
        if combo.count():
            combo.setCurrentIndex(pick)
        combo.blockSignals(False)

    def _band_id(self) -> str:
        data = self.rf_band.currentData()
        if data:
            return str(data)
        bands = self._supported_bands()
        return bands[0] if bands else "5ghz"

    def _scan_mode_id(self) -> str:
        if self._playback_scan_mode:
            return self._playback_scan_mode
        return ("single", "full_band", "all_bands")[
            self.rf_scan_mode.currentIndex()
        ]

    def _on_scan_mode_changed(self, *_):
        single = self._scan_mode_id() == "single"
        self.rf_channel.setEnabled(single)
        if self._scan_mode_id() == "all_bands":
            self.rf_plot_stack.setCurrentIndex(1)
            self._ensure_tri_band_tabs()
        else:
            self.rf_plot_stack.setCurrentIndex(0)
        self._reprocess_rf_display()
        self._refresh_controls()

    def _ensure_tri_band_tabs(self):
        labels = {
            "2.4ghz": "2.4 GHz",
            "5ghz": "5 GHz",
            "6ghz": "6 GHz",
        }
        for band, title in labels.items():
            if band not in self._supported_bands():
                continue
            if band in self._tri_band_panels:
                continue
            page = QWidget()
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(0, 0, 0, 0)

            plot = self.make_plot(
                f"RF PSD — {title} (stitched)", "Relative dB"
            )
            curve = plot.plot(
                pen=pg.mkPen("#38bdf8", width=1.5), name="Current"
            )
            peak = plot.plot(
                pen=pg.mkPen("#f59e0b", width=1), name="Peak hold"
            )
            average = plot.plot(
                pen=pg.mkPen("#22c55e", width=1.5), name="Averaging"
            )
            plot.addLegend(offset=(8, 8))
            page_layout.addWidget(plot, 3)

            wf_plot = pg.PlotWidget(title=f"Waterfall — {title}")
            wf_plot.setLabel("bottom", "Frequency", units="MHz")
            wf_plot.getAxis("bottom").enableAutoSIPrefix(False)
            wf_plot.setLabel("left", "Cycle history")
            wf_plot.disableAutoRange(axis="x")
            wf_plot.disableAutoRange(axis="y")

            wf_image = pg.ImageItem(axisOrder="row-major")
            wf_image.setColorMap(self._waterfall_colormap)
            wf_plot.addItem(wf_image)
            wf_levels = (10.0, 65.0)
            wf_cbar = pg.ColorBarItem(
                values=wf_levels,
                colorMap=self._waterfall_colormap,
                label="dB",
            )
            wf_cbar.setImageItem(wf_image, insert_in=wf_plot.getPlotItem())
            wf_plot.setXLink(plot)
            wf_plot.setYRange(0, WATERFALL_ROWS, padding=0)
            page_layout.addWidget(wf_plot, 2)

            self._tri_band_panels[band] = {
                "plot": plot,
                "curve": curve,
                "peak": peak,
                "average": average,
                "waterfall_plot": wf_plot,
                "waterfall_image": wf_image,
                "waterfall_cbar": wf_cbar,
                "waterfall_levels": wf_levels,
            }
            self.rf_tri_band_tabs.addTab(page, title)

    def _populate_channel_combo(self):
        band = self._band_id()
        plans = channels_for_band(self._channel_catalog, band)

        self.rf_channel.blockSignals(True)
        self.rf_channel.clear()
        for plan in plans:
            self.rf_channel.addItem(plan.display_label, plan)
        index = 0
        for idx, plan in enumerate(plans):
            if plan.key == self._selected_plan.key:
                index = idx
                break
        self.rf_channel.setCurrentIndex(index)
        self.rf_channel.blockSignals(False)

    def _selected_channel_plan(self) -> ChannelPlan:
        data = self.rf_channel.currentData()
        if isinstance(data, ChannelPlan):
            return data
        return self._selected_plan

    def _on_band_changed(self):
        self._populate_channel_combo()
        self._on_channel_changed()

    def _on_channel_changed(self):
        plan = self._selected_channel_plan()
        if self.live_running:
            self._pending_channel = plan
            return

        self._selected_plan = plan
        self.controller.set_rf_channel(plan)
        self._switch_history_view()
        self._reprocess_rf_display()

    def _on_path_changed(self):
        if self.live_running:
            self._pending_path = self.rf_path.currentIndex()
            return

        self._switch_history_view()
        self._reprocess_rf_display()

    def _on_alternate_toggled(self, checked: bool):
        self._alternate_paths = checked
        self._alternate_last = None

    def _switch_history_view(self):
        path = self.rf_path.currentIndex()
        self._active_key = HistoryKey(
            self._selected_plan.band,
            self._selected_plan.number,
            path,
        )
        self._reprocess_display()

    def _capture_rf_once(self):
        self.acquire("rf_psd", self.rf_path.currentIndex())

    def _refresh_controls(self):
        busy = self._worker_busy
        live = self.live_running
        band_scan = self.band_scan.active
        scan_mode = self._scan_mode_id()
        single = scan_mode == "single"
        hw_locked = busy or live or band_scan
        rf_live = live_rf_control_enabled(
            worker_busy=busy,
            live_running=live,
            band_scan_running=band_scan,
        )

        self._btn_rf_capture.setEnabled(not hw_locked and single)
        self._btn_rf_live.setEnabled(not busy and not live and single)
        self._btn_band_scan_once.setEnabled(
            not hw_locked and not single and not band_scan
        )
        self._btn_band_scan_live.setEnabled(
            not busy and not band_scan and not single and not live
        )
        self.stop_live_button.setEnabled(rf_live["stop_live"])

        self.rf_scan_mode.setEnabled(not busy and not live and not band_scan)
        self.rf_band.setEnabled(
            rf_live["band"] and (single or scan_mode == "full_band")
        )
        self.rf_channel.setEnabled(rf_live["channel"] and single)
        self.rf_path.setEnabled(rf_live["path"])
        self._alternate.setEnabled(rf_live["alternate"])

        self._btn_bb_capture.setEnabled(not hw_locked)
        self._btn_la_capture.setEnabled(not hw_locked)
        scope_allowed = scope_hardware_capture_enabled() and not hw_locked
        self._btn_scope_capture.setEnabled(scope_allowed)
        self.scope_profile_combo.setEnabled(scope_allowed)
        self._btn_env_capture.setEnabled(not hw_locked)
        hardware_ready = bool(getattr(self.controller, "hardware_available", False))
        if not hardware_ready:
            self._btn_rf_capture.setEnabled(False)
            self._btn_rf_live.setEnabled(False)
            self._btn_band_scan_once.setEnabled(False)
            self._btn_band_scan_live.setEnabled(False)
            self.rf_scan_mode.setEnabled(False)
            self.rf_band.setEnabled(False)
            self.rf_channel.setEnabled(False)
            self.rf_path.setEnabled(False)
            self._alternate.setEnabled(False)
            self._btn_bb_capture.setEnabled(False)
            self._btn_la_capture.setEnabled(False)
            self._btn_scope_capture.setEnabled(False)
            self.scope_profile_combo.setEnabled(False)
            self._btn_env_capture.setEnabled(False)
        self._btn_recover.setEnabled(not busy and not live and not band_scan)
        self._sync_survey_acquisition_ui()

    def _populate_env_channel_combo(self) -> None:
        band = str(self.env_band.currentData() or self._band_id())
        if band not in self._supported_bands():
            band = self._supported_bands()[0]
        plans = channels_for_band(self._channel_catalog, band)
        if not plans:
            fallback = {"2.4ghz": 1, "5ghz": 36, "6ghz": 1}[band]
            plans = [plan_from_key(band, fallback, verified=False)]
        current = self.env_channel.currentData()
        current_key = current.key if isinstance(current, ChannelPlan) else None
        self.env_channel.blockSignals(True)
        self.env_channel.clear()
        pick = 0
        for i, plan in enumerate(plans):
            self.env_channel.addItem(plan.display_label, plan)
            if current_key is not None and plan.key == current_key:
                pick = i
            elif current_key is None and plan.band == "5ghz" and plan.number == 36:
                pick = i
        if self.env_channel.count():
            self.env_channel.setCurrentIndex(pick)
        self.env_channel.blockSignals(False)

    def _selected_env_plan(self) -> ChannelPlan:
        data = self.env_channel.currentData()
        if isinstance(data, ChannelPlan):
            return data
        band = str(self.env_band.currentData() or self._band_id())
        return plan_from_key(band, 36 if band == "5ghz" else 1, verified=False)

    def _acquire_environment(self) -> None:
        self.controller.set_rf_channel(self._selected_env_plan())
        self.acquire("environment")

    def _acquire_logic_analyser(self) -> None:
        self.controller.set_rf_channel(self._selected_plan)
        self.acquire("logic_analyser")

    def _clear_logic_analyser_display(self, info: str) -> None:
        self.la_info.setText(info)
        self.la_output.clear()

    def acquire(self, engine, path=0):
        self.set_playback_mode(False)
        self._apply_recording_context_for_capture(engine)
        if not getattr(self.controller, "hardware_available", False):
            self.statusBar().showMessage(self._hardware_banner())
            return
        if self._worker_busy:
            return

        if self.band_scan.active:
            if engine != "rf_psd" or path != self.band_scan.path:
                return

        if self.live_running:
            if engine != "rf_psd" or path != self.live_path:
                return

        self._worker_busy = True
        self._last_acquire_engine = engine
        if engine == "logic_analyser":
            self._clear_logic_analyser_display(
                "Logic analyser: acquiring…"
            )
        self._refresh_controls()
        self._update_live_status(acquiring=True)

        self.statusBar().showMessage(f"Acquiring {engine}...")
        self.worker.request_capture(engine, path)

    def _acquire_scope(self):
        if not scope_hardware_capture_enabled():
            self.scope_info.setText(
                "Scope capture is not currently supported. Logic analyser capture remains available."
            )
            return
        profile_idx = self.scope_profile_combo.currentIndex()
        self.acquire("scope", profile_idx)

    def _poll_hardware_presence(self) -> None:
        refresh = getattr(self.controller, "refresh_hardware_presence", None)
        if not callable(refresh):
            return
        if getattr(self, "_worker_busy", False):
            return
        if getattr(self.controller, "_driver_recovery_in_progress", False):
            return
        if not refresh():
            return
        if not getattr(self.controller, "hardware_available", False):
            if self.live_running:
                self.stop_live()
            if self.band_scan.active:
                self.band_scan.finish()
        self._apply_hardware_availability()

    def recover_hardware(self):
        if self._worker_busy or self.live_running:
            return

        self._worker_busy = True
        self._refresh_controls()
        self.statusBar().showMessage("Recovering adapter...")
        self.worker.request_recover()

    def _prepare_next_live_sweep(self):
        prior = self._selected_plan.key
        prior_path = self.live_path

        self.live_path, self._pending_path = consume_pending_path(
            self.live_path, self._pending_path
        )
        self._selected_plan, self._pending_channel = consume_pending_channel(
            self._selected_plan, self._pending_channel
        )
        self.controller.set_rf_channel(self._selected_plan)

        if (
            self._selected_plan.key != prior
            or self.live_path != prior_path
        ):
            self._switch_history_view()
            self._centre_mhz = self._selected_plan.centre_mhz
            self._reprocess_display()

        if self._alternate_paths:
            if self._alternate_last is None:
                self.live_path = self.rf_path.currentIndex()
            else:
                self.live_path = 1 - self._alternate_last
            self._alternate_last = self.live_path

    def _on_worker_idle(self):
        self._worker_busy = False
        self._refresh_controls()
        self._update_live_status(idle=True)

        if self.band_scan.active:
            self._continue_band_scan_after_idle()
            return

        if self.live_running:
            self._prepare_next_live_sweep()
            self._apply_recording_context_for_capture("rf_psd")
            self.worker.request_capture("rf_psd", self.live_path)
            self._worker_busy = True
            self._refresh_controls()
            self._update_live_status(acquiring=True)
            return

        if self._survey_band_scan_step:
            error = "Capture cancelled" if self._survey_band_scan_cancelled else ""
            self._survey_band_scan_cancelled = False
            self._maybe_deliver_survey_band_scan(error=error)
            self._refresh_controls()

    def handle_result(self, result, playback: bool = False):
        engine = result["engine"]

        if engine == "startup":
            self._apply_hardware_availability()
            self._sync_verified_channel()
            self._update_live_status(idle=True)
            return

        if engine == "rf_psd":
            self._sync_verified_channel(result)
            if self.band_scan.active and not playback:
                self._ingest_band_scan_segment(result)
            else:
                self._ingest_rf_sweep(result)
                self.rf_info.setText(
                    f'{result["bins"]} bins | '
                    f'{result["elapsed"]:.3f} s | '
                    f'{result["band"]} ch {result["channel"]} '
                    f'@ {result["centre_mhz"]:.0f} MHz'
                )

        elif engine == "bb_psd":
            centre = float(result["centre_mhz"])
            x = centre + result["offset_mhz"]

            self.bb_curve.setData(x, result["power"])
            xmin, xmax = rf_axis_limits(centre)
            self.bb_plot.setXRange(xmin, xmax, padding=0.02)

            self.bb_info.setText(
                f'{result["bins"]} bins | '
                f'{result["elapsed"]:.3f} seconds | '
                f'Ch {result["channel"]} | '
                f'Recovery: {result["recovery_completed"]}'
            )

        elif engine == "logic_analyser":
            retained = result["retained_samples"]
            expected = result["expected_samples"]
            method = result.get("extraction_method", "unknown")
            log_path = result.get("session_log", "")
            incomplete = ""
            if expected and retained != expected:
                incomplete = " | INCOMPLETE CAPTURE"

            channel_txt = ""
            if result.get("channel") is not None:
                channel_txt = (
                    f" | {result.get('band', '')} ch {result['channel']}"
                )
            self.la_info.setText(
                f"Retained: {retained}/{expected} | "
                f'Complete: {result["complete"]} | '
                f"Export: {method}{incomplete}{channel_txt}"
                + (f" | Log: {log_path}" if log_path else "")
            )

            preview = result["samples"][:200]
            body = "\n".join(preview)
            if len(result["samples"]) > len(preview):
                body += (
                    f"\n\n… {len(result['samples']) - len(preview)} "
                    f"more samples (full list retained in memory)"
                )
            self.la_output.setPlainText(body)

        elif engine == "scope":
            retained = result["retained_samples"]
            expected = result["expected_samples"]
            method = result.get("extraction_method", "unknown")
            profile = result.get("scope_profile", "n/a")
            log_path = result.get("session_log", "")
            incomplete = ""
            if expected and retained != expected:
                incomplete = " | INCOMPLETE"

            ok = bool(
                result.get("capture_confirmed")
                and result.get("complete")
                and retained
            )
            self._scope_plot_stale = not ok
            status = "CAPTURE OK" if ok else "CAPTURE INCOMPLETE"
            delivery = result.get("delivery", "la_ring")
            extra = ""
            if delivery == "usb_scope_rx":
                extra = (
                    f" | USB pkts: {result.get('scope_rx_pkts', 0)}"
                    f" | bytes: {result.get('scope_rx_bytes', 0)}"
                )
            self.scope_info.setText(
                f"{status} | Profile: {profile} | "
                f"Retained: {retained}/{expected} | "
                f"Complete: {result['complete']} | "
                f"Export: {method}{incomplete}{extra}"
                + (f" | Log: {log_path}" if log_path else "")
            )

            if ok:
                delivery = result.get("delivery", "la_ring")
                if delivery == "usb_scope_rx":
                    xs = []
                    ys = []
                    for idx, row in enumerate(result["samples"]):
                        if len(row) >= 2:
                            xs.append(idx)
                            ys.append(int(row[:2], 16))
                    self.scope_plot_curve.setData(xs, ys)
                    self.scope_plot.setTitle(
                        "Scope USB RX — first byte per 16-byte row (raw)"
                    )
                else:
                    xs, ys = raw_buffer_word_series(result["samples"])
                    self.scope_plot_curve.setData(xs, ys)
                    self.scope_plot.setTitle(
                        "Raw LA buffer words (64-bit, uninterpreted)"
                    )
            else:
                self.scope_plot.setTitle(
                    "Scope plot unchanged — last successful capture missing"
                )

        elif engine == "environment":
            lines = [
                f"{key}: {value}"
                for key, value in result.items()
                if key != "raw"
            ]

            lines.append("\nRaw diagnostic report:")
            lines.append(result["raw"])

            self.env_output.setPlainText("\n".join(lines))

        elif engine == "recover":
            if getattr(self.controller, "hardware_available", False) and self.controller.transport.interface:
                try:
                    self._channel_catalog = discover_channels(
                        self.controller.transport.interface
                    )
                except Exception:
                    self._channel_catalog = list(self.controller.channel_catalog or [])
                self.controller.channel_catalog = self._channel_catalog
                self._populate_channel_combo()
            self._apply_hardware_availability()
            self.connection.setText(
                f"{self._hardware_banner()} "
                f"| noise: {result.get('noise', 'n/a')}"
            )
            self._selected_plan = self.controller.verified_channel or (
                self._selected_plan
            )
            self.controller.set_rf_channel(self._selected_plan)
            self.statusBar().showMessage("Adapter recovery complete")
            return

        if not playback:
            refresh = getattr(self.controller, "refresh_hardware_presence", None)
            if callable(refresh):
                refresh()
            self._apply_hardware_availability()
            self._maybe_record_result(result)
            if self._survey_walk_live and engine == "rf_psd" and hasattr(self, "site_survey_tab"):
                self.site_survey_tab.on_walk_rf_capture(result)
            elif self._survey_capture_pending and hasattr(self, "site_survey_tab"):
                self._survey_capture_pending = False
                self.site_survey_tab.on_acquisition_result(result)
            elif self._survey_band_scan_step and engine == "rf_psd":
                pass

        if playback:
            self.statusBar().showMessage(
                f"Playback: {engine} from saved session"
            )
        else:
            self.statusBar().showMessage(
                f"{engine}: acquisition finished"
            )

    def _sync_verified_channel(self, result: dict | None = None):
        verified = self.controller.verified_channel
        if result and "verified_centre_mhz" in result:
            self._centre_mhz = float(result["verified_centre_mhz"])
        elif verified:
            self._centre_mhz = verified.centre_mhz

    def _ingest_rf_sweep(self, result):
        sweep = self.history.sweep_from_result(result)
        self._active_key = self.history.append(sweep)
        self._centre_mhz = float(result["centre_mhz"])
        self._last_elapsed = float(result["elapsed"])
        now = time.monotonic()
        if self._last_sweep_end is not None:
            interval = now - self._last_sweep_end
            self._rate_window.append(interval)
            if len(self._rate_window) > 20:
                self._rate_window.pop(0)
        self._last_sweep_end = now

        self._reprocess_display()

    def start_band_scan(self, *, continuous: bool):
        if not getattr(self.controller, "hardware_available", False):
            self.statusBar().showMessage(self._hardware_banner())
            return
        mode = self._scan_mode_id()
        if mode == "single" or self._worker_busy or self.live_running:
            return
        if self.band_scan.active:
            return

        path = self.rf_path.currentIndex()
        self.band_scan.begin(
            catalog=self._channel_catalog,
            scan_mode=mode,
            band=self._band_id(),
            path=path,
            continuous=continuous,
        )
        self._band_scan_cycle_count = 0
        self._band_scan_started = time.monotonic()
        self._alternate_last = None
        if mode == "all_bands":
            self._ensure_tri_band_tabs()
            self.rf_plot_stack.setCurrentIndex(1)
        if not continuous:
            self._band_scan_last_complete.clear()

        if not self._prepare_band_scan_step():
            self.band_scan.finish()
            self.statusBar().showMessage("No channels in band scan schedule")
            return

        self._refresh_controls()
        self.acquire("rf_psd", self.band_scan.path)

    def stop_band_scan(self):
        if not self.band_scan.active:
            return
        self.band_scan.request_stop()
        if not self._worker_busy:
            self.band_scan.finish()
            self._refresh_controls()
            self._update_live_status(idle=True)

    def _prepare_band_scan_step(self) -> bool:
        step = self.band_scan.current_step()
        if step is None:
            return False
        _band, plan = step
        self._selected_plan = plan
        self.controller.set_rf_channel(plan)
        return True

    def _ingest_band_scan_segment(self, result):
        step = self.band_scan.current_step()
        if step is None:
            return
        band, plan = step
        self._last_elapsed = float(result["elapsed"])
        self.band_scan.accumulators[band].add_result(result)
        self._update_progressive_band_scan_display()

        seg_total = len(self.band_scan.steps)
        seg_index = self.band_scan.index + 1
        self.rf_info.setText(
            f'Band scan segment {seg_index}/{seg_total} | '
            f'{result["band"]} ch {result["channel"]} '
            f'@ {result["centre_mhz"]:.0f} MHz | '
            f'{result["elapsed"]:.3f} s | cycle '
            f'{self._band_scan_cycle_count + 1}'
        )

        if self.band_scan.advance():
            if self.band_scan.stop_requested:
                self._finalize_band_scan_cycle_if_partial(incomplete=True)
                self.band_scan.finish()
            return

        self._finalize_band_scan_cycle(incomplete=False)
        if not self.band_scan.should_continue() or self.band_scan.stop_requested:
            self.band_scan.finish()

    def _expected_band_segments(self, band: str) -> int:
        return sum(1 for b, _ in self.band_scan.steps if b == band)

    def _finalize_band_scan_cycle_if_partial(self, *, incomplete: bool) -> None:
        if not any(acc.segments for acc in self.band_scan.accumulators.values()):
            return
        self._finalize_band_scan_cycle(incomplete=incomplete)

    def _finalize_band_scan_cycle(self, *, incomplete: bool = False):
        from rfatlas.analysis.band_scan import StitchedBandSpectrum

        scan_mode = self.band_scan.scan_mode
        for band, acc in self.band_scan.accumulators.items():
            if not acc.segments:
                continue
            stitched = acc.stitch()
            if incomplete:
                stitched = StitchedBandSpectrum(
                    band=stitched.band,
                    path=stitched.path,
                    freq_mhz=stitched.freq_mhz,
                    power=stitched.power,
                    coverage_mask=stitched.coverage_mask,
                    merge_method=stitched.merge_method,
                    segments=stitched.segments,
                    elapsed_total=stitched.elapsed_total,
                    timestamp=stitched.timestamp,
                    limitations=stitched.limitations
                    + " | INCOMPLETE SCAN CYCLE",
                )
            self.band_scan_history.append(stitched, scan_mode=scan_mode)
            self._band_scan_last_complete[band] = stitched
        self._band_scan_cycle_count += 1
        self._reprocess_band_display()
        self._update_live_status(idle=not self._worker_busy)

    def _update_progressive_band_scan_display(self) -> None:
        if self._scan_mode_id() in ("full_band", "all_bands"):
            self._reprocess_band_display(progressive=True)

    def _continue_band_scan_after_idle(self):
        if not self.band_scan.active:
            self._update_live_status(idle=True)
            return

        if self.band_scan.stop_requested:
            self._finalize_band_scan_cycle_if_partial(incomplete=True)
            self.band_scan.finish()
            self._update_live_status(idle=True)
            self._survey_band_scan_cancelled = True
            self._maybe_deliver_survey_band_scan(error="Capture cancelled")
            return

        if not self.band_scan.cycle_complete():
            if self._prepare_band_scan_step():
                self.acquire("rf_psd", self.band_scan.path)
                return

        if self.band_scan.should_continue():
            self._band_scan_prepare_next_cycle()
            if self._prepare_band_scan_step():
                self.acquire("rf_psd", self.band_scan.path)
                return

        cancelled = bool(self.band_scan.stop_requested)
        if self.band_scan.cycle_complete() or cancelled:
            if cancelled:
                self._finalize_band_scan_cycle_if_partial(incomplete=True)
            self.band_scan.finish()
        self._update_live_status(idle=True)
        if cancelled:
            self._survey_band_scan_cancelled = True
        self._maybe_deliver_survey_band_scan(
            error="Capture cancelled" if cancelled else ""
        )

    def _band_scan_prepare_next_cycle(self):
        self.band_scan.reset_cycle()
        if self._alternate_paths:
            if self._alternate_last is None:
                self.band_scan.path = self.rf_path.currentIndex()
            else:
                self.band_scan.path = 1 - self._alternate_last
            self._alternate_last = self.band_scan.path
        else:
            self.band_scan.path = self.rf_path.currentIndex()

    def _band_scan_keys(self) -> list[BandScanKey]:
        mode = self._scan_mode_id()
        path = (
            self._playback_scan_path
            if self._playback_scan_path is not None
            else self.rf_path.currentIndex()
        )
        if mode == "full_band":
            band = self._playback_band_hint or self._band_id()
            return [BandScanKey(mode, band, path)]
        if mode == "all_bands":
            return [
                BandScanKey(mode, band, path)
                for band in self._supported_bands()
            ]
        return []

    def _reprocess_rf_display(self, *_):
        if self._scan_mode_id() == "single":
            self._reprocess_display()
        else:
            self._reprocess_band_display()

    def _band_display_for_key(self, key: BandScanKey, *, progressive: bool):
        suppress = self.dc.isChecked()
        relative = self.relative.isChecked()
        if not progressive:
            return self.band_scan_history.reprocess(
                key, suppress_centre=suppress, relative=relative
            ), ""
        live = None
        fallback = None
        title = ""
        acc = self.band_scan.accumulators.get(key.band)
        if acc and acc.segments:
            live = acc.stitch()
            exp = self._expected_band_segments(key.band)
            have = len(acc.segments)
            if have < exp:
                title = f"PARTIAL · {have}/{exp} segments"
            else:
                title = f"Band complete · cycle in progress ({have}/{exp})"
        elif key.band in self._band_scan_last_complete:
            fallback = self._band_scan_last_complete[key.band]
            title = "Previous cycle (until updated)"
        display = self.band_scan_history.reprocess_with_live_spectrum(
            key,
            live,
            suppress_centre=suppress,
            relative=relative,
            fallback=fallback,
        )
        return display, title

    def _reprocess_band_display(self, *_, progressive: bool = False):
        keys = self._band_scan_keys()
        if not keys:
            return
        mode = self._scan_mode_id()
        progressive = progressive or self.band_scan.active
        if mode == "full_band":
            self._active_band_key = keys[0]
            self._band_display, progress = self._band_display_for_key(
                keys[0], progressive=progressive
            )
            self._apply_band_display(
                self._band_display,
                self.rf_plot,
                self.rf_curve,
                self.peak_curve,
                self.average_curve,
                self.waterfall_image,
                self._waterfall_cbar,
                progress_title=progress,
            )
        elif mode == "all_bands":
            self._ensure_tri_band_tabs()
            for key in keys:
                display, progress = self._band_display_for_key(
                    key, progressive=progressive
                )
                panel = self._tri_band_panels.get(key.band)
                if panel is None:
                    continue
                self._apply_band_display(
                    display,
                    panel["plot"],
                    panel["curve"],
                    panel["peak"],
                    panel["average"],
                    panel["waterfall_image"],
                    panel["waterfall_cbar"],
                    panel=panel,
                    progress_title=progress,
                )

    def _apply_band_display(
        self,
        display,
        plot,
        curve,
        peak_curve,
        average_curve,
        waterfall_image,
        waterfall_cbar,
        *,
        panel: dict | None = None,
        progress_title: str = "",
    ):
        if display.freq_mhz.size == 0:
            curve.clear()
            peak_curve.clear()
            average_curve.clear()
            waterfall_image.clear()
            if progress_title:
                plot.setTitle(progress_title)
            return

        x = display.freq_mhz
        xmin, xmax = float(x[0]), float(x[-1])

        if display.latest_power is not None:
            curve.setData(x, display.latest_power)
        else:
            curve.clear()

        if self.peak_enabled.isChecked() and display.peak is not None:
            peak_curve.setData(x, display.peak)
        else:
            peak_curve.clear()

        if self.average_enabled.isChecked() and display.average is not None:
            average_curve.setData(x, display.average)
        else:
            average_curve.clear()

        plot.setXRange(xmin, xmax, padding=0.02)
        if progress_title:
            plot.setTitle(progress_title)

        levels = (
            (-15.0, 50.0)
            if self.relative.isChecked()
            else (10.0, 65.0)
        )
        waterfall_image.setImage(
            display.waterfall,
            autoLevels=False,
            levels=levels,
        )
        waterfall_cbar.setLevels(levels)
        if panel is not None:
            panel["waterfall_levels"] = levels

        span = xmax - xmin + RF_BIN_WIDTH_MHZ
        rect = QRectF(xmin, 0.0, span, float(WATERFALL_ROWS))
        waterfall_image.setRect(rect)
        plot.setXRange(xmin, xmax, padding=0.02)

    def _reprocess_display(self, *_):
        if self._active_key is None:
            path = self.rf_path.currentIndex()
            self._active_key = HistoryKey(
                self._selected_plan.band,
                self._selected_plan.number,
                path,
            )

        self._display = self.history.reprocess(
            self._active_key,
            self.dc.isChecked(),
            self.relative.isChecked(),
        )
        self._centre_mhz = self._display.centre_mhz or self._selected_plan.centre_mhz
        self._apply_display()
        self._update_live_status(idle=not self._worker_busy)

    def _frequency_axis(self):
        offsets = (np.arange(RF_BINS) - RF_BINS // 2) * RF_BIN_WIDTH_MHZ
        return self._centre_mhz + offsets

    def redraw_rf(self, *_):
        self._reprocess_rf_display()

    def _apply_display(self):
        x = self._frequency_axis()
        xmin, xmax = rf_axis_limits(self._centre_mhz)

        if self._display.latest_power is not None:
            self.rf_curve.setData(x, self._display.latest_power)
        else:
            self.rf_curve.clear()

        if self.peak_enabled.isChecked() and self._display.peak is not None:
            self.peak_curve.setData(x, self._display.peak)
        else:
            self.peak_curve.clear()

        if (
            self.average_enabled.isChecked()
            and self._display.average is not None
        ):
            self.average_curve.setData(x, self._display.average)
        else:
            self.average_curve.clear()

        self.rf_plot.setXRange(xmin, xmax, padding=0)

        self._waterfall_levels = (
            (-15.0, 50.0)
            if self.relative.isChecked()
            else (10.0, 65.0)
        )
        self.waterfall_image.setImage(
            self._display.waterfall,
            autoLevels=False,
            levels=self._waterfall_levels,
        )
        self._waterfall_cbar.setLevels(self._waterfall_levels)
        self._update_waterfall_geometry()
        self.rf_plot.setXRange(xmin, xmax, padding=0)

    def _update_waterfall_geometry(self):
        xmin, _ = rf_axis_limits(self._centre_mhz)
        rect = QRectF(
            xmin,
            0.0,
            RF_SPAN_MHZ,
            float(WATERFALL_ROWS),
        )
        self.waterfall_image.setRect(rect)

    def start_live(self):
        if not getattr(self.controller, "hardware_available", False):
            self.statusBar().showMessage(self._hardware_banner())
            return
        if self._worker_busy or self.live_running:
            return

        self._selected_plan = self._selected_channel_plan()
        self.controller.set_rf_channel(self._selected_plan)
        self.live_path = self.rf_path.currentIndex()
        self._alternate_last = None
        self._pending_path = None
        self._pending_channel = None
        self.live_running = True
        self._rate_window.clear()
        self._last_sweep_end = None
        self._switch_history_view()
        self._refresh_controls()
        self.acquire("rf_psd", self.live_path)

    def stop_live(self):
        if self.band_scan.active:
            self.stop_band_scan()
            return
        was_survey_walk = self._survey_walk_live
        self.live_running = False
        self._alternate_last = None
        self._refresh_controls()
        self._update_live_status(idle=True)
        if was_survey_walk:
            self._end_survey_walk(save=True)

    def clear_history(self):
        if self._scan_mode_id() == "single":
            if self._active_key is not None:
                self.history.clear(self._active_key)
        else:
            for key in self._band_scan_keys():
                self.band_scan_history.clear(key)
        self._reprocess_rf_display()

    def _update_live_status(
        self, *, idle: bool = True, acquiring: bool = False
    ):
        if self.band_scan.active:
            scan_path = self.band_scan.path
        else:
            scan_path = self.live_path
        path_name = "A" if scan_path == 0 else "B"
        if self._alternate_paths and (self.live_running or self.band_scan.active):
            path_name = f"{path_name} (alt)"

        if acquiring:
            state = "Acquiring"
        elif self.band_scan.active and self.band_scan.continuous:
            state = "Band scan (continuous)"
        elif self.band_scan.active:
            state = "Band scan"
        elif self.live_running:
            state = "Live"
        elif self._worker_busy:
            state = "Busy"
        else:
            state = "Idle"

        rate = 0.0
        if self._rate_window:
            avg = sum(self._rate_window) / len(self._rate_window)
            if avg > 0:
                rate = 1.0 / avg

        if self._scan_mode_id() != "single":
            history_count = self.band_scan_history.count(
                self._band_scan_keys()[0]
            ) if self._band_scan_keys() else 0
            scan_progress = ""
            if self.band_scan.active:
                step = self.band_scan.current_step()
                if step and self._worker_busy:
                    band, plan = step
                    scan_progress = (
                        f" | Scan {self.band_scan.index + 1}/"
                        f"{len(self.band_scan.steps)} {band} ch "
                        f"{plan.number}"
                    )
                elapsed = ""
                if self._band_scan_started is not None:
                    elapsed = (
                        f" | Elapsed "
                        f"{time.monotonic() - self._band_scan_started:.0f}s"
                    )
                cycle_txt = f" | Cycles {self._band_scan_cycle_count}"
            else:
                scan_progress = ""
                elapsed = ""
                cycle_txt = f" | Cycles {self._band_scan_cycle_count}"
        else:
            history_count = (
                self.history.count(self._active_key)
                if self._active_key
                else 0
            )
            scan_progress = ""
            elapsed = ""
            cycle_txt = ""

        verified = self.controller.verified_channel
        band_tag = ""
        if verified and self.controller.verified_band_inferred:
            band_tag = ", band inferred"
        hw = (
            f"{verified.band} ch {verified.number} "
            f"({verified.centre_mhz:.0f} MHz, proc{band_tag})"
            if verified
            else "unknown"
        )
        active = self._selected_plan
        req = (
            f"{active.band} ch {active.number} "
            f"({active.centre_mhz:.0f} MHz)"
        )
        if (
            self.live_running
            and not self._worker_busy
            and self._pending_channel
            and self._pending_channel.key != active.key
        ):
            pending = self._pending_channel
            req = (
                f"{req} | Next {pending.band} ch {pending.number} "
                f"({pending.centre_mhz:.0f} MHz)"
            )
        unverified = ""
        if (
            self._selected_plan
            and self._band_id() == "6ghz"
            and not self._selected_plan.verified
        ):
            unverified = " | 6 GHz: unverified in catalog"

        sweep_count = (
            self._display.sweep_count
            if self._scan_mode_id() == "single"
            else self._band_scan_cycle_count
        )
        self.rf_status.setText(
            f"Mode {self._scan_mode_id()} | Req {req} | HW {hw} | "
            f"Band {self._selected_plan.band} | "
            f"Path {path_name} | "
            f"Last {self._last_elapsed:.2f} s | "
            f"Sweeps {sweep_count} | "
            f"{rate:.2f} sw/s | "
            f"State {state} | "
            f"History {history_count}/{DEFAULT_HISTORY_LIMIT}"
            f"{scan_progress}{cycle_txt}{elapsed}"
            f"{unverified}"
        )

    def _hardware_banner(self) -> str:
        if getattr(self.controller, "hardware_available", False):
            interface = getattr(self.controller.transport, "interface", "") or "unavailable"
            return f"RTL8852CU | {interface}"
        reason = getattr(self.controller, "hardware_error", "") or "RTL8852CU hardware unavailable"
        return f"RF hardware unavailable | {reason}"

    def _apply_hardware_availability(self) -> None:
        self.connection.setText(self._hardware_banner())
        if hasattr(self, "connection_tab"):
            self.connection_tab.set_rf_hardware_available(
                bool(getattr(self.controller, "hardware_available", False))
            )
            if hasattr(self.connection_tab, "monitor"):
                self.connection_tab.monitor.channel_catalog = self._channel_catalog
        if not getattr(self.controller, "hardware_available", False):
            self.statusBar().showMessage(
                f"{self._hardware_banner()}. Connection Diagnostics Only, historical recordings, floor plans, surveys, heatmaps and reports remain available."
            )
        self._refresh_controls()

    def _hardware_status_message(self, detail: str, *, prefix: str = "") -> str:
        text = (detail or "").strip()
        lowered = text.lower()
        if (
            "password is required" in lowered
            or lowered.startswith("sudo:")
            or "hardware helper" in lowered
            or "rfatlas-hw-helper" in lowered
        ):
            text = (
                "Hardware permission failed: restricted RF helper access is not "
                "available. Floor-plan and survey editing remain available."
            )
        if prefix:
            return f"{prefix}: {text}" if not prefix.endswith("]") else f"{prefix} {text}"
        return text

    def handle_error(self, message):
        if message.startswith("[channel]"):
            self._handle_channel_error(message[len("[channel] ") :])
            return

        if message.startswith("[startup]") or message.startswith("[recovery]"):
            tag, _, detail = message.partition("] ")
            shown = self._hardware_status_message(detail or message, prefix=f"{tag}]")
            refresh = getattr(self.controller, "refresh_hardware_presence", None)
            if callable(refresh):
                refresh()
            self._apply_hardware_availability()
            self.statusBar().showMessage(shown)
            self._sync_verified_channel()
            self._update_live_status(idle=True)
            return

        refresh = getattr(self.controller, "refresh_hardware_presence", None)
        if callable(refresh):
            refresh()
        was_survey_walk = self._survey_walk_live
        self.live_running = False
        self.band_scan.finish()
        self._alternate_last = None
        self._refresh_controls()
        self._update_live_status(idle=True)
        shown = message
        lowered = message.lower()
        if (
            "password is required" in lowered
            or "sudo:" in lowered
            or "hardware helper" in lowered
            or "rfatlas-hw-helper" in lowered
        ):
            shown = self._hardware_status_message(message)
        self.statusBar().showMessage(shown)
        if was_survey_walk:
            self._end_survey_walk(save=True, error=message)
        elif self._survey_band_scan_step:
            self._maybe_deliver_survey_band_scan(error=message)
        elif self._survey_capture_pending and hasattr(self, "site_survey_tab"):
            self._survey_capture_pending = False
            self.site_survey_tab.on_acquisition_result(
                {"engine": self._last_acquire_engine or "unknown"},
                error=message,
            )
        self._refresh_controls()
        from pathlib import Path as _Path

        from rfatlas.data_paths import logs_root

        rfatlas_logs = logs_root()
        if self._last_acquire_engine == "scope":
            self._scope_plot_stale = True
            scope_logs = sorted(
                rfatlas_logs.glob("Scope_Sessions/scope_session_*.log")
            )
            log_hint = (
                f" | Log: {scope_logs[-1]}" if scope_logs else ""
            )
            stale = (
                " (waveform below is from an earlier session, not this attempt)"
                if self.scope_plot_curve.xData is not None
                and len(self.scope_plot_curve.xData) > 0
                else ""
            )
            self.scope_plot.setTitle(
                f"Last scope capture failed{stale}"
            )
            self.scope_info.setText(
                message.replace("\n", " | ") + log_hint
            )
        elif self._last_acquire_engine == "logic_analyser":
            logs = sorted(rfatlas_logs.glob("LA_Sessions/la_session_*.log"))
            log_hint = f" | Log: {logs[-1]}" if logs else ""
            self._clear_logic_analyser_display(
                "Capture failed — previous samples cleared. "
                + message.replace("\n", " | ")
                + log_hint
            )
        elif "[recovery] OK" in message:
            self.scope_info.setText(message.replace("\n", " | "))
        elif "LA trigger timed out" in message or "[recovery] FAILED" in message:
            scope_logs = sorted(rfatlas_logs.glob("Scope_Sessions/scope_session_*.log"))
            if scope_logs:
                self.scope_info.setText(
                    f"Capture failed — see {scope_logs[-1]}"
                )
        if (
            self._last_acquire_engine != "logic_analyser"
            and "logic analyser" in message.lower()
        ):
            logs = sorted(rfatlas_logs.glob("LA_Sessions/la_session_*.log"))
            log_hint = f" | Log: {logs[-1]}" if logs else ""
            self._clear_logic_analyser_display(
                "Capture failed — previous samples cleared." + log_hint
            )

    def _handle_channel_error(self, detail: str):
        self._pending_channel = None
        self._sync_verified_channel()

        if self.controller.last_working_channel:
            self.controller.set_rf_channel(
                self.controller.last_working_channel
            )

        if self.band_scan.active:
            self.band_scan.finish()

        if self.live_running:
            self.statusBar().showMessage(
                f"Channel change failed; continuing on last working "
                f"channel. {detail.splitlines()[0]}"
            )
        else:
            self.statusBar().showMessage(
                f"Channel change failed: {detail.splitlines()[0]}"
            )

        self._reprocess_display()
        self._refresh_controls()

    def _connection_rf_acquire(self, band: str, channel: int, path: int) -> dict:
        if not getattr(self.controller, "hardware_available", False):
            raise RuntimeError("RTL8852CU hardware unavailable")
        if self.live_running or self._worker_busy or self.band_scan.active:
            raise RuntimeError("RF hardware is busy with another acquisition")
        plan = find_plan(self._channel_catalog, band, channel) or plan_from_key(band, channel)
        started = time.monotonic()
        self.controller.set_rf_channel(plan)
        apply = getattr(type(self.controller), "_apply_rf_channel", None)
        verified = getattr(self.controller, "verified_channel", None)
        last_error = ""
        for attempt in range(1, 4):
            try:
                if callable(apply):
                    apply(self.controller)
                    verified = getattr(self.controller, "verified_channel", None)
                else:
                    verified = getattr(self.controller, "verified_channel", None)
                if verified is None:
                    raise RuntimeError(
                        f"RF adapter channel was not verified. Requested {band} {channel}; actual channel unavailable."
                    )
                if verified.band != band or verified.number != channel:
                    raise RuntimeError(
                        f"RF adapter channel {verified.band} {verified.number} does not match connected channel {band} {channel}"
                    )
                last_error = ""
                break
            except Exception as exc:
                last_error = str(exc)
                if attempt == 3:
                    raise RuntimeError(last_error) from exc
                time.sleep(0.35)
        verify_s = time.monotonic() - started
        result = self.controller.capture("rf_psd", path)
        total_s = time.monotonic() - started
        if not isinstance(result, dict):
            raise RuntimeError("RF capture did not return a measurement record")
        verified = getattr(self.controller, "verified_channel", None)
        actual_band = None if verified is None else verified.band
        actual_channel = None if verified is None else verified.number
        if actual_band is None or actual_channel is None:
            actual_band = result.get("verified_band")
            actual_channel = result.get("verified_channel")
        if actual_band is None or actual_channel is None:
            raise RuntimeError(
                f"RF adapter channel was not verified after capture. Requested {band} {channel}; actual channel unavailable."
            )
        if str(actual_band) != str(band) or int(actual_channel) != int(channel):
            raise RuntimeError(
                f"RF adapter channel {actual_band} {actual_channel} does not match connected channel {band} {channel}"
            )
        result["verified_band"] = actual_band
        result["verified_channel"] = int(actual_channel)
        result["requested_band"] = band
        result["requested_channel"] = channel
        result["channel_context"] = "confirmed"
        timing = dict(result.get("timing") or {})
        timing["total_s"] = total_s
        timing["verify_s"] = verify_s if timing.get("verify_s") is None else timing.get("verify_s")
        if "retune_s" not in timing:
            timing["retune_s"] = None
        if "measure_s" not in timing:
            timing["measure_s"] = result.get("elapsed")
        result["timing"] = timing
        result["units"] = "relative PSD (arb.)"
        result["adapter"] = getattr(getattr(self.controller, "transport", None), "interface", None)
        return result

    def _connection_env_acquire(self) -> dict:
        if not getattr(self.controller, "hardware_available", False):
            raise RuntimeError("RTL8852CU hardware unavailable")
        if self.live_running or self._worker_busy or self.band_scan.active:
            raise RuntimeError("RF hardware is busy with another acquisition")
        started = time.monotonic()
        result = self.controller.capture("environment", 0)
        if isinstance(result, dict):
            result = dict(result)
            result["timing"] = {"measure_s": time.monotonic() - started, "total_s": time.monotonic() - started}
        return result

    def shutdown_acquisition(self, *, force: bool = False) -> bool:
        """Stop the acquisition worker thread; safe if startup never completed."""
        from rfatlas.acquisition.cancel import request_cancel

        if hasattr(self, "connection_tab"):
            try:
                self.connection_tab.shutdown()
            except Exception:
                pass

        timer = getattr(self, "_hardware_timer", None)
        if timer is not None:
            timer.stop()

        if self.acq_thread is None:
            from rfatlas.acquisition.cancel import clear_cancel

            clear_cancel()
            return True

        self.live_running = False
        self.band_scan.finish()
        request_cancel()

        deadline = time.monotonic() + (2.0 if force else 20.0)
        while self._worker_busy and time.monotonic() < deadline:
            QCoreApplication.processEvents()
            time.sleep(0.05)

        if self._worker_busy and force:
            self.acq_thread.terminate()
            self.acq_thread.wait(2000)
            self._worker_busy = False

        self.acq_thread.quit()
        ok = self.acq_thread.wait(3000)
        self.acq_thread = None
        self.worker = None
        from rfatlas.acquisition.cancel import clear_cancel

        clear_cancel()
        return ok

    def closeEvent(self, event):
        if not self.shutdown_acquisition():
            event.ignore()
            return
        guard = getattr(self, "_popup_guard", None)
        if guard is not None:
            guard.detach()
        try:
            if getattr(self, "recorder", None) and self.recorder.is_recording():
                self.recorder.pause()
        except RuntimeError:
            pass
        event.accept()