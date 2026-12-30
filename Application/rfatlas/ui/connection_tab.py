"""Connection Diagnostics tab."""

from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path

import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from rfatlas.connection.factory import create_backend
from rfatlas.connection.models import MODE_COMBINED, MODE_CONNECTION, MODE_RF, ConnectionConfig
from rfatlas.connection.monitor import ConnectionMonitor
from rfatlas.connection.reports import export_csv, export_html, export_rf_csv
from rfatlas.connection.rf_analysis import apply_derived_stats, rf_availability
from rfatlas.connection.stats import session_stats
from rfatlas.connection.store import ConnectionStore


def _show(value, *, unit: str = "", missing: str = "Unavailable") -> str:
    if value is None or value == "":
        return missing
    return f"{value}{unit}"


def _status_text(status: str | None, latency: float | None) -> str:
    label = status or "unmeasured"
    if latency is None:
        return label
    return f"{label} {latency:.1f} ms"


def _local_stamp(utc: str | None) -> str:
    if not utc:
        return ""
    try:
        stamp = datetime.fromisoformat(utc.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return utc
    return stamp.strftime("%H:%M:%S")


def _finite_plot(xs: list[float], ys: list[float]) -> tuple[list[float], list[float]]:
    if not xs or all(value != value for value in ys):
        return [], []
    return xs, ys


def _elapsed_axis(samples: list[dict], start_monotonic: float | None) -> tuple[list[float], str]:
    if not samples:
        return [], "Elapsed time (s)"
    origin = start_monotonic if start_monotonic is not None else float(samples[0].get("monotonic_s") or 0.0)
    xs = [float(sample.get("monotonic_s") or origin) - origin for sample in samples]
    span = xs[-1] if xs else 0.0
    if span >= 7200:
        return [x / 3600.0 for x in xs], "Elapsed time (h)"
    if span >= 180:
        return [x / 60.0 for x in xs], "Elapsed time (min)"
    return xs, "Elapsed time (s)"


class ConnectionDiagnosticsTab(QWidget):
    _adapters_ready = Signal(object, str)
    _live_pulse = Signal()
    _stop_finished = Signal()

    def __init__(self, parent=None, *, rf_acquire=None, env_acquire=None, channel_catalog=None):
        super().__init__(parent)
        self._rf_acquire = rf_acquire
        self._env_acquire = env_acquire
        self._channel_catalog = channel_catalog or []
        self._rf_hardware_available = True
        self.monitor = ConnectionMonitor(
            rf_acquire=rf_acquire,
            env_acquire=env_acquire,
            channel_catalog=self._channel_catalog,
        )
        self.store = ConnectionStore()
        self._shared_backend = None
        self._shared_backend_lock = threading.Lock()
        self._adapters_loaded = False
        self._adapters_loading = False
        self._stopping = False
        self._loaded_events = []
        self._playback_start = None
        self._playback = False
        self._idle_display = True
        self._loaded_session_id: str | None = None
        self._last_plotted_samples = -1
        self._build()
        self._adapters_ready.connect(self._apply_adapters, Qt.ConnectionType.QueuedConnection)
        self._live_pulse.connect(self._refresh_live, Qt.ConnectionType.QueuedConnection)
        self._stop_finished.connect(self._on_stop_finished, Qt.ConnectionType.QueuedConnection)
        self._bind_monitor(self.monitor)
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._refresh_live)
        self._timer.start()
        recovered = self.store.recover_interrupted()
        if recovered:
            self.status_label.setText(f"Recovered {len(recovered)} interrupted connection session(s).")
        self.refresh_sessions()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._adapters_loaded:
            self.refresh_adapters()
        self._refresh_live()
        self._force_repaint()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        form = QFormLayout()
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Connection Diagnostics Only", MODE_CONNECTION)
        self.mode_combo.addItem("RF Diagnostics Only", MODE_RF)
        self.mode_combo.addItem("Combined Connection and RF Diagnostics", MODE_COMBINED)
        self.mode_combo.currentIndexChanged.connect(self._mode_changed)
        self.adapter_combo = QComboBox()
        self.sample_spin = QDoubleSpinBox()
        self.sample_spin.setRange(0.5, 60.0)
        self.sample_spin.setValue(1.0)
        self.sample_spin.setSuffix(" s")
        self.probe_spin = QDoubleSpinBox()
        self.probe_spin.setRange(0.5, 60.0)
        self.probe_spin.setValue(1.0)
        self.probe_spin.setSuffix(" s")
        self.dns_spin = QDoubleSpinBox()
        self.dns_spin.setRange(2.0, 300.0)
        self.dns_spin.setValue(10.0)
        self.dns_spin.setSuffix(" s")
        self.rf_spin = QDoubleSpinBox()
        self.rf_spin.setRange(0.5, 60.0)
        self.rf_spin.setValue(2.0)
        self.rf_spin.setSuffix(" s")
        self.fail_spin = QSpinBox()
        self.fail_spin.setRange(1, 20)
        self.fail_spin.setValue(3)
        self.rate_spin = QDoubleSpinBox()
        self.rate_spin.setRange(20.0, 2000.0)
        self.rate_spin.setValue(200.0)
        self.rate_spin.setSuffix(" Mbps")
        self.persist_spin = QSpinBox()
        self.persist_spin.setRange(1, 20)
        self.persist_spin.setValue(3)
        self.duration_spin = QSpinBox()
        self.duration_spin.setRange(0, 24 * 3600)
        self.duration_spin.setValue(0)
        self.duration_spin.setSpecialValueText("Unlimited")
        self.duration_spin.setSuffix(" s")
        self.internet_edit = QLineEdit("1.1.1.1")
        self.dns_edit = QLineEdit("dns.google")
        self.rssi_mode = QComboBox()
        self.rssi_mode.addItem("Fixed RSSI scale", "fixed")
        self.rssi_mode.addItem("Automatic RSSI scale", "auto")
        self.rssi_min = QDoubleSpinBox()
        self.rssi_min.setRange(-120.0, 0.0)
        self.rssi_min.setValue(-100.0)
        self.rssi_min.setSuffix(" dBm")
        self.rssi_max = QDoubleSpinBox()
        self.rssi_max.setRange(-120.0, 0.0)
        self.rssi_max.setValue(-20.0)
        self.rssi_max.setSuffix(" dBm")
        self.chk_record = QCheckBox("Record session")
        self.chk_record.setChecked(True)
        self.chk_rf = QCheckBox("Optional RF recording")
        self.chk_env = QCheckBox("Optional environmental measurements")
        self.chk_follow = QCheckBox("Follow verified connection channel")
        self.chk_follow.setChecked(True)
        form.addRow("Mode", self.mode_combo)
        form.addRow("Connected adapter", self.adapter_combo)
        form.addRow("Connection sampling", self.sample_spin)
        form.addRow("Gateway / internet probes", self.probe_spin)
        form.addRow("DNS checks", self.dns_spin)
        form.addRow("RF acquisition", self.rf_spin)
        form.addRow("Consecutive probe failures", self.fail_spin)
        form.addRow("Link degradation threshold", self.rate_spin)
        form.addRow("Link degradation persistence", self.persist_spin)
        form.addRow("Session duration", self.duration_spin)
        form.addRow("Internet probe target", self.internet_edit)
        form.addRow("DNS name", self.dns_edit)
        form.addRow("RSSI scale", self.rssi_mode)
        rssi_limits = QHBoxLayout()
        rssi_limits.addWidget(self.rssi_min)
        rssi_limits.addWidget(self.rssi_max)
        form.addRow("RSSI limits", rssi_limits)
        root.addLayout(form)
        flags = QHBoxLayout()
        flags.addWidget(self.chk_record)
        flags.addWidget(self.chk_rf)
        flags.addWidget(self.chk_env)
        flags.addWidget(self.chk_follow)
        flags.addStretch()
        root.addLayout(flags)

        buttons = QHBoxLayout()
        self.btn_refresh = QPushButton("Refresh adapters")
        self.btn_refresh.clicked.connect(self.refresh_adapters)
        self.btn_start = QPushButton("Start")
        self.btn_start.clicked.connect(self.start_monitoring)
        self.btn_stop = QPushButton("Stop")
        self.btn_stop.clicked.connect(self.stop_monitoring)
        self.btn_stop.setEnabled(False)
        buttons.addWidget(self.btn_refresh)
        buttons.addWidget(self.btn_start)
        buttons.addWidget(self.btn_stop)
        buttons.addStretch()
        root.addLayout(buttons)

        self.status_label = QLabel("Idle")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)
        self.detail_label = QLabel("No sample yet. Values remain unmeasured until a session starts.")
        self.detail_label.setWordWrap(True)
        root.addWidget(self.detail_label)
        self.rf_status_label = QLabel("RF: disabled")
        self.rf_status_label.setWordWrap(True)
        root.addWidget(self.rf_status_label)
        self.inspect_label = QLabel("")
        self.inspect_label.setWordWrap(True)
        root.addWidget(self.inspect_label)

        split = QSplitter()
        graphs = QWidget()
        graph_layout = QVBoxLayout(graphs)
        graph_layout.setContentsMargins(0, 0, 0, 0)
        self.rssi_plot = pg.PlotWidget(title="RSSI (dBm)")
        self.latency_plot = pg.PlotWidget(title="Gateway latency (ms)")
        self.rf_plot = pg.PlotWidget(title="RF PSD peak (derived, centre-bin excluded)")
        for plot in (self.rssi_plot, self.latency_plot, self.rf_plot):
            plot.setMinimumHeight(110)
        for plot, left in (
            (self.rssi_plot, "RSSI (dBm)"),
            (self.latency_plot, "Latency (ms)"),
            (self.rf_plot, "PSD peak (relative PSD, arb.)"),
        ):
            plot.setLabel("left", left)
            plot.setLabel("bottom", "Elapsed time (s)")
            plot.getAxis("bottom").enableAutoSIPrefix(False)
            plot.getAxis("left").enableAutoSIPrefix(False)
            plot.showGrid(x=True, y=True, alpha=0.25)
        self.rssi_plot.enableAutoRange(axis="y", enable=False)
        self.rssi_plot.setYRange(-100, -20, padding=0)
        self.rssi_curve = self.rssi_plot.plot(pen="y", connect="finite", symbol="o", symbolSize=4)
        self.latency_curve = self.latency_plot.plot(pen="c", connect="finite", symbol="o", symbolSize=4)
        self.rf_curve = self.rf_plot.plot(pen="m", connect="finite", symbol="o", symbolSize=4)
        graph_layout.addWidget(self.rssi_plot)
        graph_layout.addWidget(self.latency_plot)
        graph_layout.addWidget(self.rf_plot)
        split.addWidget(graphs)
        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.addWidget(QLabel("Event timeline"))
        self.event_list = QListWidget()
        self.event_list.currentRowChanged.connect(self._inspect_event)
        side_layout.addWidget(self.event_list)
        side_layout.addWidget(QLabel("Recorded sessions"))
        self.session_combo = QComboBox()
        side_layout.addWidget(self.session_combo)
        play = QHBoxLayout()
        self.btn_load = QPushButton("Load session")
        self.btn_load.clicked.connect(self.load_selected_session)
        self.btn_csv = QPushButton("Export CSV")
        self.btn_csv.clicked.connect(self.export_selected_csv)
        self.btn_html = QPushButton("Export HTML")
        self.btn_html.clicked.connect(self.export_selected_html)
        self.btn_rf_csv = QPushButton("Export RF CSV")
        self.btn_rf_csv.clicked.connect(self.export_selected_rf_csv)
        self.btn_export_archive = QPushButton("Export archive…")
        self.btn_export_archive.clicked.connect(self.export_selected_archive)
        self.btn_import_archive = QPushButton("Import archive…")
        self.btn_import_archive.clicked.connect(self.import_archive)
        self.btn_delete = QPushButton("Delete session")
        self.btn_delete.clicked.connect(self.delete_selected_session)
        self.chk_anon = QCheckBox("Anonymise shared report")
        play.addWidget(self.btn_load)
        play.addWidget(self.btn_csv)
        play.addWidget(self.btn_html)
        play.addWidget(self.btn_rf_csv)
        play.addWidget(self.btn_export_archive)
        play.addWidget(self.btn_import_archive)
        play.addWidget(self.btn_delete)
        side_layout.addLayout(play)
        side_layout.addWidget(self.chk_anon)
        split.addWidget(side)
        root.addWidget(split, stretch=1)
        self._mode_changed()

    def set_rf_hardware_available(self, available: bool) -> None:
        self._rf_hardware_available = bool(available)
        rf_index = self.mode_combo.findData(MODE_RF)
        combined_index = self.mode_combo.findData(MODE_COMBINED)
        for index in (rf_index, combined_index):
            if index >= 0:
                item = self.mode_combo.model().item(index)
                if item is not None:
                    item.setEnabled(self._rf_hardware_available)
        if not self._rf_hardware_available:
            connection_index = self.mode_combo.findData(MODE_CONNECTION)
            if connection_index >= 0:
                self.mode_combo.setCurrentIndex(connection_index)
            self.chk_rf.setChecked(False)
            self.chk_env.setChecked(False)
        self._mode_changed()

    def _mode_changed(self) -> None:
        mode = str(self.mode_combo.currentData() or MODE_CONNECTION)
        connection = mode != MODE_RF
        rf = mode != MODE_CONNECTION and self._rf_hardware_available
        self.adapter_combo.setEnabled(connection)
        self.probe_spin.setEnabled(connection)
        self.dns_spin.setEnabled(connection)
        self.internet_edit.setEnabled(connection)
        self.dns_edit.setEnabled(connection)
        self.rf_spin.setEnabled(rf)
        self.chk_rf.setEnabled(rf)
        self.chk_env.setEnabled(rf)
        self.chk_follow.setEnabled(mode == MODE_COMBINED and self._rf_hardware_available)
        if mode == MODE_CONNECTION:
            self.chk_rf.setChecked(False)
            if not self._playback:
                self.rf_status_label.setText("RF: disabled")
        elif not self._rf_hardware_available and not self._playback:
            self.rf_status_label.setText("RF: hardware unavailable")

    def _ensure_shared_backend(self):
        with self._shared_backend_lock:
            if self._shared_backend is None:
                self._shared_backend = create_backend()
            return self._shared_backend

    def refresh_adapters(self) -> None:
        if self._adapters_loading:
            return
        self._adapters_loading = True
        if not self.monitor.running:
            self.status_label.setText("Loading adapters…")

        def work() -> None:
            adapters = []
            error = ""
            try:
                adapters = self._ensure_shared_backend().list_adapters()
            except Exception as exc:
                error = str(exc)
            self._adapters_ready.emit(adapters, error)

        threading.Thread(target=work, name="rfatlas-adapter-list", daemon=True).start()

    def _apply_adapters(self, adapters, error: str) -> None:
        current = self.adapter_combo.currentData()
        self.adapter_combo.clear()
        self._adapters_loading = False
        self._adapters_loaded = True
        if error:
            self.status_label.setText(f"Adapter list unavailable: {error}")
        elif not self.monitor.running and not self._stopping:
            self.status_label.setText("Idle")
        if not adapters:
            self.adapter_combo.addItem("No connected adapter found", "")
            return
        selected = 0
        for index, adapter in enumerate(adapters):
            label = adapter.name or adapter.adapter_id
            if adapter.connected:
                label += " (connected)"
            elif adapter.connected is False:
                label += " (disconnected)"
            self.adapter_combo.addItem(label, adapter.adapter_id)
            if current and adapter.adapter_id == current:
                selected = index
            elif not current and adapter.connected:
                selected = index
        self.adapter_combo.setCurrentIndex(selected)

    def _bind_monitor(self, monitor: ConnectionMonitor) -> None:
        monitor.on_update(self._live_pulse.emit)

    def _force_repaint(self) -> None:
        for plot in (self.rssi_plot, self.latency_plot, self.rf_plot):
            plot.update()
            viewport = getattr(plot, "viewport", None)
            if callable(viewport):
                view = plot.viewport()
                if view is not None:
                    view.update()
        self.status_label.update()
        self.detail_label.update()
        self.update()

    def _config(self) -> ConnectionConfig:
        mode = str(self.mode_combo.currentData() or MODE_CONNECTION)
        duration = int(self.duration_spin.value())
        rf = mode in {MODE_RF, MODE_COMBINED} or self.chk_rf.isChecked()
        if mode == MODE_CONNECTION or not self._rf_hardware_available:
            rf = False
        ymin = float(self.rssi_min.value())
        ymax = float(self.rssi_max.value())
        if ymax <= ymin:
            ymax = ymin + 10.0
        return ConnectionConfig(
            mode=mode,
            adapter_id=str(self.adapter_combo.currentData() or "") or None,
            sample_interval_s=float(self.sample_spin.value()),
            probe_interval_s=float(self.probe_spin.value()),
            dns_interval_s=float(self.dns_spin.value()),
            duration_s=None if duration <= 0 else float(duration),
            internet_target=self.internet_edit.text().strip() or "1.1.1.1",
            dns_name=self.dns_edit.text().strip() or "dns.google",
            record=self.chk_record.isChecked(),
            rf_recording=rf,
            environment=self.chk_env.isChecked() and rf,
            follow_channel=self.chk_follow.isChecked(),
            rf_interval_s=float(self.rf_spin.value()),
            consecutive_failures=int(self.fail_spin.value()),
            rate_degrade_mbps=float(self.rate_spin.value()),
            rate_persist_samples=int(self.persist_spin.value()),
            rssi_scale_mode=str(self.rssi_mode.currentData() or "fixed"),
            rssi_ymin=ymin,
            rssi_ymax=ymax,
        )

    def start_monitoring(self) -> None:
        if self.monitor.running or self._stopping:
            return
        if not self._adapters_loaded and not self._adapters_loading:
            self.refresh_adapters()
        config = self._config()
        if config.mode != MODE_CONNECTION and not self._rf_hardware_available:
            self.status_label.setText(
                "RF hardware is unavailable. Connection Diagnostics Only remains available."
            )
            return
        self.monitor = ConnectionMonitor(
            backend=self._ensure_shared_backend(),
            rf_acquire=self._rf_acquire if config.rf_recording else None,
            env_acquire=self._env_acquire if config.environment else None,
            channel_catalog=self._channel_catalog,
        )
        self._bind_monitor(self.monitor)
        self._playback = False
        self._idle_display = False
        self._loaded_session_id = None
        self._last_plotted_samples = -1
        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.status_label.setText("Initializing connection sampling…")
        self.detail_label.setText(
            "Starting the connection helper. Elapsed time begins with the first sample."
        )
        self._force_repaint()
        self.monitor.start(config)
        if config.rf_recording:
            self.rf_status_label.setText("RF: starting")
        else:
            self.rf_status_label.setText("RF: disabled")
        self._refresh_live()
        self._force_repaint()

    def stop_monitoring(self) -> None:
        if self._stopping:
            return
        if not (self.monitor.running or self.monitor.session_id):
            self.btn_start.setEnabled(True)
            self.btn_stop.setEnabled(False)
            return
        self._stopping = True
        self.btn_stop.setEnabled(False)
        self.status_label.setText("Stopping…")
        monitor = self.monitor

        def work() -> None:
            try:
                monitor.stop()
            finally:
                self._stop_finished.emit()

        threading.Thread(target=work, name="rfatlas-connection-ui-stop", daemon=True).start()

    def _on_stop_finished(self) -> None:
        self._stopping = False
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.refresh_sessions()
        self.status_label.setText("Stopped")
        self._force_repaint()

    def shutdown(self) -> None:
        self._timer.stop()
        if self.monitor.running or self.monitor.session_id:
            self.monitor.stop()
        self._stopping = False
        backend = self._shared_backend
        self._shared_backend = None
        if backend is not None:
            try:
                backend.close()
            except Exception:
                pass

    def _apply_rssi_scale(self, values: list[float | None]) -> None:
        mode = str(self.rssi_mode.currentData() or "fixed")
        if mode == "auto":
            measured = [value for value in values if value is not None]
            if measured:
                low = min(-100.0, min(measured) - 5.0)
                high = max(-20.0, max(measured) + 5.0)
                self.rssi_plot.setYRange(low, high, padding=0)
                return
        self.rssi_plot.setYRange(float(self.rssi_min.value()), float(self.rssi_max.value()), padding=0)

    def _set_elapsed_labels(self, xlabel: str) -> None:
        for plot in (self.rssi_plot, self.latency_plot, self.rf_plot):
            plot.setLabel("bottom", xlabel)
            plot.getAxis("bottom").enableAutoSIPrefix(False)

    def _set_elapsed_range(self, xs: list[float], extra: list[float] | None = None) -> None:
        values = list(xs)
        if extra:
            values.extend(extra)
        if not values:
            return
        right = max(values[-1] if xs else 0.0, max(values), 1.0)
        for plot in (self.rssi_plot, self.latency_plot, self.rf_plot):
            plot.setXRange(0.0, right, padding=0.02)

    def _plot_samples(self, samples: list[dict], rf_rows: list[dict], start_monotonic: float | None) -> None:
        xs, xlabel = _elapsed_axis(samples, start_monotonic)
        rssi_y = [s.get("rssi_dbm") if s.get("rssi_dbm") is not None else float("nan") for s in samples]
        lat_y = [s.get("gateway_latency_ms") if s.get("gateway_latency_ms") is not None else float("nan") for s in samples]
        self.rssi_curve.setData(*_finite_plot(xs, rssi_y))
        self.latency_curve.setData(*_finite_plot(xs, lat_y))
        self._apply_rssi_scale([s.get("rssi_dbm") for s in samples])
        self._set_elapsed_labels(xlabel)
        origin = start_monotonic
        if origin is None and samples:
            origin = float(samples[0].get("monotonic_s") or 0.0)
        rf_x = []
        rf_y = []
        scale = 3600.0 if xlabel.endswith("(h)") else 60.0 if xlabel.endswith("(min)") else 1.0
        for row in rf_rows:
            if row.get("engine") != "rf_psd":
                continue
            rf_x.append((float(row.get("monotonic_s") or 0.0) - float(origin or 0.0)) / scale)
            derived = apply_derived_stats(row.get("payload") or {})
            peak = derived.get("peak_relative")
            rf_y.append(float("nan") if peak is None or row.get("gap") else float(peak))
        plotted = _finite_plot(rf_x, rf_y)
        self.rf_curve.setData(*plotted)
        finite_peaks = [value for value in rf_y if value == value]
        if finite_peaks:
            low = min(finite_peaks)
            high = max(finite_peaks)
            pad = max(1.0, (high - low) * 0.15)
            self.rf_plot.setYRange(low - pad, high + pad, padding=0)
        self._set_elapsed_range(xs, rf_x)

    def _refresh_live(self) -> None:
        snap = self.monitor.snapshot()
        if self._playback and not snap.get("running"):
            return
        if self._idle_display and not snap.get("running"):
            return
        latest = snap.get("latest") or {}
        stats = snap.get("stats") or {}
        if snap.get("running") and snap.get("initializing"):
            self.status_label.setText("Initializing connection sampling…")
            if not latest:
                self.detail_label.setText(
                    "Starting the connection helper. Elapsed time begins with the first sample."
                )
        elif snap.get("running"):
            self.status_label.setText(
                f"{'Recording' if self.monitor.session_id else 'Monitoring'} · "
                f"{snap['elapsed_s']:.0f}s · samples {stats.get('samples', 0)} · "
                f"dropouts {snap['dropout_count']} · downtime {snap['downtime_s']:.1f}s"
            )
        if latest:
            rssi = latest.get("rssi_dbm")
            quality = latest.get("signal_quality_pct")
            rssi_text = "Unavailable" if rssi is None else f"{rssi:.1f} dBm"
            quality_text = ""
            if quality is not None:
                quality_text = f" · OS quality {quality:.0f}%"
            state = latest.get("state") or "Unavailable"
            self.detail_label.setText(
                f"{state} · {_show(latest.get('adapter_name'))} · "
                f"{_show(latest.get('ssid'), missing=state)} · "
                f"{_show(latest.get('band'))} ch {_show(latest.get('channel'))} · "
                f"RSSI {rssi_text}{quality_text} · "
                f"TX/RX {_show(latest.get('tx_mbps'), unit=' Mbps')}/{_show(latest.get('rx_mbps'), unit=' Mbps')} · "
                f"GW {_status_text(latest.get('gateway_status'), latest.get('gateway_latency_ms'))} · "
                f"Net {_status_text(latest.get('internet_status'), latest.get('internet_latency_ms'))} · "
                f"DNS {_status_text(latest.get('dns_status'), latest.get('dns_latency_ms'))}"
            )
        rf_status = snap.get("rf_status") or {}
        if (rf_status.get("state") or "disabled") == "disabled":
            self.rf_status_label.setText("RF: disabled")
        elif rf_status:
            last_ok = _local_stamp(rf_status.get("last_success_utc")) or "Unavailable"
            state = rf_status.get("state") or "disabled"
            if state == "waiting_for_channel":
                state = "waiting for connected channel"
            self.rf_status_label.setText(
                f"RF: {state} · "
                f"adapter {_show(rf_status.get('adapter'))} · "
                f"requested {_show(rf_status.get('requested_band'))} ch {_show(rf_status.get('requested_channel'))} · "
                f"verified {_show(rf_status.get('verified_band'))} ch {_show(rf_status.get('verified_channel'))} · "
                f"{rf_status.get('channel_context') or 'unmeasured'}\n"
                f"PSD acquired {rf_status.get('rf_success') or 0} · PSD saved {rf_status.get('rf_persisted') or 0} · "
                f"environment acquired {rf_status.get('env_success') or 0} · environment saved {rf_status.get('env_persisted') or 0} · "
                f"acquisition failed {stats.get('rf_failed') or 0} · persist failed {rf_status.get('persist_failed') or 0} · "
                f"startup waits {stats.get('rf_waiting') or 0}\n"
                f"last success {last_ok} · "
                f"configured RF interval {_show(None if rf_status.get('configured_interval_s') is None else round(float(rf_status['configured_interval_s']), 2), unit=' s')} · "
                f"achieved PSD cadence {_show(None if rf_status.get('cadence_s') is None else round(float(rf_status['cadence_s']), 2), unit=' s')} · "
                f"retune {_show(None if rf_status.get('retune_s') is None else round(float(rf_status['retune_s']), 2), unit=' s')} · "
                f"measure {_show(None if rf_status.get('measure_s') is None else round(float(rf_status['measure_s']), 2), unit=' s')} · "
                f"operation {_show(None if rf_status.get('total_s') is None else round(float(rf_status['total_s']), 2), unit=' s')}"
                + (f"\n{rf_status.get('summary')}" if rf_status.get("summary") else "")
                + (f"\n{rf_status.get('error')}" if rf_status.get("error") else "")
            )
        samples = snap.get("samples") or []
        sample_count = len(samples)
        if sample_count != self._last_plotted_samples or snap.get("rf"):
            self._plot_samples(samples, snap.get("rf") or [], snap.get("started_monotonic"))
            self._last_plotted_samples = sample_count
            self._force_repaint()
        if snap.get("running"):
            self.event_list.clear()
            self._loaded_events = snap.get("events") or []
            for event in self._loaded_events:
                self.event_list.addItem(
                    f"{_local_stamp(event.get('utc'))}  {event.get('kind')}  {event.get('summary')}"
                )
        if snap.get("error"):
            self.status_label.setText(f"Monitor error: {snap['error']}")
        if snap.get("running"):
            self._force_repaint()
        if not snap.get("running") and self.btn_stop.isEnabled() and not self._stopping:
            self.stop_monitoring()

    def refresh_sessions(self) -> None:
        current = self.session_combo.currentData()
        self.session_combo.clear()
        for manifest in self.store.list_sessions():
            self.session_combo.addItem(
                f"{manifest.get('title')} [{manifest.get('session_id')}]",
                manifest.get("session_id"),
            )
        if current:
            idx = self.session_combo.findData(current)
            if idx >= 0:
                self.session_combo.setCurrentIndex(idx)
        if self._loaded_session_id and self.session_combo.findData(self._loaded_session_id) < 0:
            self._clear_loaded_session()

    def load_selected_session(self) -> None:
        session_id = self.session_combo.currentData()
        if not session_id:
            return
        samples = self.store.load_samples(str(session_id))
        events = self.store.load_events(str(session_id))
        rf_rows = self.store.load_rf(str(session_id))
        sample_dicts = [sample.to_dict() for sample in samples]
        start = samples[0].monotonic_s if samples else None
        self._playback = True
        self._playback_start = start
        self._loaded_session_id = str(session_id)
        self._plot_samples(sample_dicts, [row.to_dict() for row in rf_rows], start)
        self.event_list.clear()
        self._loaded_events = [event.to_dict() for event in events]
        for event in events:
            self.event_list.addItem(f"{_local_stamp(event.utc)}  {event.kind}  {event.summary}")
        manifest = self.store.load_manifest(str(session_id))
        stats = session_stats(manifest, samples, events, rf_rows, self.store.load_probes(str(session_id)))
        availability = stats.get("rf_availability") or rf_availability(rf_rows)
        peak = (stats.get("rf_psd_peak") or {}).get("avg")
        config = dict(manifest.get("config") or {})
        mode = str(config.get("mode") or "Unavailable")
        duration = stats.get("duration_s")
        env_count = stats.get("environment_count") or 0
        psd_count = availability.get("complete", 0) + availability.get("partial", 0) + availability.get("metadata_only", 0)
        last = samples[-1] if samples else None
        channel_bits = []
        for row in rf_rows:
            if row.engine == "rf_psd" and row.band and row.channel and not row.gap:
                channel_bits.append(f"{row.band} ch {row.channel}")
        recorded_channel = channel_bits[-1] if channel_bits else (
            f"{last.band} ch {last.channel}" if last and last.band and last.channel else "Unavailable"
        )
        self.status_label.setText(
            f"Historical recording {session_id} · not live · mode {mode} · "
            f"duration {_show(None if duration is None else round(float(duration), 1), unit=' s')} · "
            f"connection samples {len(samples)} · RF PSD {psd_count} · "
            f"environment {env_count} · events {len(events)}"
        )
        if last is None:
            self.detail_label.setText(
                "Historical recording · no connection samples were stored. Live monitoring is idle."
            )
        else:
            rssi = last.rssi_dbm
            rssi_text = "Unavailable" if rssi is None else f"{rssi:.1f} dBm"
            self.detail_label.setText(
                f"Historical connection · {last.state or 'Unavailable'} · "
                f"{_show(last.adapter_name)} · {_show(last.ssid, missing=last.state or 'Unavailable')} · "
                f"{_show(last.band)} ch {_show(last.channel)} · RSSI {rssi_text} · "
                f"recorded channel {recorded_channel}"
            )
        self.rf_status_label.setText(
            f"Historical RF · not live · class {availability.get('session_class')} · "
            f"recorded channel {recorded_channel} · "
            f"complete {availability.get('complete')} · partial {availability.get('partial')} · "
            f"metadata-only {availability.get('metadata_only')} · skipped {availability.get('skipped')} · "
            f"failed {availability.get('failed')} · "
            f"derived peak avg {_show(None if peak is None else round(float(peak), 3))} · "
            f"configured RF interval {_show(stats.get('configured_rf_interval_s'), unit=' s')} · "
            f"achieved PSD cadence {_show(None if stats.get('achieved_psd_interval_s') is None else round(float(stats['achieved_psd_interval_s']), 3), unit=' s')}"
        )
        if events:
            self.event_list.setCurrentRow(0)

    def review_session(self, session_id: str) -> None:
        self.refresh_sessions()
        idx = self.session_combo.findData(session_id)
        if idx >= 0:
            self.session_combo.setCurrentIndex(idx)
        self.load_selected_session()

    def _inspect_event(self, row: int) -> None:
        if row < 0 or row >= len(self._loaded_events):
            self.inspect_label.setText("")
            return
        event = self._loaded_events[row]
        window = ""
        if event.get("kind") in {"association_loss", "gateway_failure", "internet_failure", "dns_failure"}:
            window = f" · window {_local_stamp(event.get('window_start_utc'))}–{_local_stamp(event.get('window_end_utc'))}"
        self.inspect_label.setText(
            f"{event.get('kind')}: {event.get('summary')}{window}"
        )

    def _clear_loaded_session(self) -> None:
        self._playback = False
        self._idle_display = True
        self._playback_start = None
        self._loaded_session_id = None
        self._loaded_events = []
        self.event_list.clear()
        self.inspect_label.setText("")
        self.rssi_curve.setData([], [])
        self.latency_curve.setData([], [])
        self.rf_curve.setData([], [])
        self.status_label.setText("Idle")
        self.detail_label.setText("No sample yet. Values remain unmeasured until a session starts.")
        mode = str(self.mode_combo.currentData() or MODE_CONNECTION)
        self.rf_status_label.setText("RF: disabled" if mode == MODE_CONNECTION else "RF: idle")

    def _session_duration_text(self, manifest: dict) -> str:
        started = manifest.get("started_at")
        ended = manifest.get("ended_at")
        if not started or not ended:
            return "Unavailable"
        try:
            start = datetime.fromisoformat(str(started).replace("Z", "+00:00"))
            end = datetime.fromisoformat(str(ended).replace("Z", "+00:00"))
        except ValueError:
            return "Unavailable"
        seconds = max(0.0, (end - start).total_seconds())
        return f"{seconds:.1f} s"

    def delete_selected_session(self) -> None:
        session_id = self.session_combo.currentData()
        if not session_id:
            return
        session_id = str(session_id)
        if self.monitor.running and self.monitor.session_id == session_id:
            QMessageBox.warning(self, "Delete session", "Stop the active recording before deleting this session.")
            return
        try:
            manifest = self.store.load_manifest(session_id)
        except (OSError, FileNotFoundError, ValueError) as exc:
            QMessageBox.warning(self, "Delete session", f"Session metadata is unavailable: {exc}")
            self.refresh_sessions()
            return
        if manifest.get("status") == "recording":
            QMessageBox.warning(self, "Delete session", "Cannot delete an active recording session.")
            return
        title = str(manifest.get("title") or session_id)
        date = str(manifest.get("started_at") or manifest.get("created_at") or "Unavailable")
        duration = self._session_duration_text(manifest)
        answer = QMessageBox.question(
            self,
            "Delete session",
            (
                f"Delete “{title}”?\n"
                f"Session: {session_id}\n"
                f"Date: {date}\n"
                f"Duration: {duration}\n\n"
                "This removes connection samples, RF measurements, environmental data and events "
                "that belong only to this recording."
            ),
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.store.delete_session(
                session_id,
                active_session_id=self.monitor.session_id if self.monitor.running else None,
            )
        except Exception as exc:
            QMessageBox.warning(self, "Delete session", str(exc))
            self.refresh_sessions()
            return
        if self._loaded_session_id == session_id:
            self._clear_loaded_session()
            self.status_label.setText("Deleted session")
            self.detail_label.setText("No sample yet. Values remain unmeasured until a session starts.")
        self.refresh_sessions()

    def export_selected_csv(self) -> None:
        session_id = self.session_combo.currentData() or self.monitor.session_id
        if not session_id:
            return
        suggested = "connection_anonymised.csv" if self.chk_anon.isChecked() else "connection.csv"
        from rfatlas.ui.file_dialogs import get_save_file_name

        path, _ = get_save_file_name(self, "Export CSV", suggested, "CSV (*.csv)")
        if path:
            export_csv(str(session_id), Path(path), anonymise=self.chk_anon.isChecked())

    def export_selected_html(self) -> None:
        session_id = self.session_combo.currentData() or self.monitor.session_id
        if not session_id:
            return
        suggested = "connection_anonymised.html" if self.chk_anon.isChecked() else "connection.html"
        from rfatlas.ui.file_dialogs import get_save_file_name

        path, _ = get_save_file_name(self, "Export HTML", suggested, "HTML (*.html)")
        if path:
            export_html(str(session_id), Path(path), anonymise=self.chk_anon.isChecked())

    def export_selected_rf_csv(self) -> None:
        session_id = self.session_combo.currentData() or self.monitor.session_id
        if not session_id:
            return
        suggested = "connection_rf_anonymised.csv" if self.chk_anon.isChecked() else "connection_rf.csv"
        from rfatlas.ui.file_dialogs import get_save_file_name

        path, _ = get_save_file_name(self, "Export RF CSV", suggested, "CSV (*.csv)")
        if path:
            export_rf_csv(str(session_id), Path(path), anonymise=self.chk_anon.isChecked())

    def export_selected_archive(self) -> None:
        session_id = self.session_combo.currentData() or self.monitor.session_id
        if not session_id:
            QMessageBox.information(self, "Export archive", "Select a connection session first.")
            return
        from rfatlas.ui.file_dialogs import get_save_file_name

        path, _ = get_save_file_name(
            self, "Export archive", f"{session_id}.zip", "Zip (*.zip)"
        )
        if not path:
            return
        try:
            self.store.export_archive(str(session_id), Path(path))
        except Exception as exc:
            QMessageBox.warning(self, "Export archive", str(exc))
            return
        QMessageBox.information(self, "Export archive", f"Saved {path}")

    def import_archive(self) -> None:
        from rfatlas.ui.file_dialogs import get_open_file_name

        path, _ = get_open_file_name(self, "Import archive", "", "Zip (*.zip)")
        if not path:
            return
        try:
            manifest = self.store.import_archive(Path(path))
        except Exception as exc:
            QMessageBox.warning(self, "Import archive", str(exc))
            return
        self.refresh_sessions()
        self.review_session(str(manifest.get("session_id")))
        QMessageBox.information(
            self, "Import archive", f"Imported {manifest.get('session_id')}"
        )
