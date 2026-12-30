"""Sessions — simplified recording, browser, and review workspace."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from rfatlas.hardware.channels import ChannelPlan
from rfatlas.sessions.models import SessionStatus
from rfatlas.sessions.recorder import SessionRecorder
from rfatlas.sessions.measurement_order import journal_engine_counts
from rfatlas.sessions.session_analytics import summarize_session
from rfatlas.sessions.session_labels import (
    band_label,
    engine_label,
    format_duration,
    format_local_time,
    path_label,
)
from rfatlas.connection.rf_analysis import rf_availability
from rfatlas.connection.store import ConnectionStore
from rfatlas.ui.session_review_panel import SessionReviewPanel
from rfatlas.sessions.session_export import (
    export_logic_analyser_raw,
    export_measurement_csv,
    export_measurement_json,
    export_session_archive,
    measurement_record,
    write_session_summary_report,
)

def _default_session_title() -> str:
    return datetime.now().strftime("Recording %Y-%m-%d %H:%M")


def _status_label(status: str) -> str:
    mapping = {
        SessionStatus.STOPPED.value: "Complete",
        SessionStatus.RECORDING.value: "Recording",
        SessionStatus.PAUSED.value: "Paused",
        SessionStatus.RECOVERED.value: "Recovered",
        SessionStatus.DRAFT.value: "Draft",
    }
    return mapping.get(status, status)


def _engines_short(engines: dict[str, int]) -> str:
    if not engines:
        return "—"
    return ", ".join(f"{k}×{v}" for k, v in sorted(engines.items()))


# Heuristic hide for sessions created by unit tests before path isolation fix.
_TEST_ARTIFACT_TITLES = frozenset(
    {"Garage baseline", "dup", "pause", "crash", "order"}
)

_STATUS_COLOR_RECOVERED = QColor("#d4a55a")
_STATUS_COLOR_ACTIVE = QColor("#8ec8ff")


def _is_test_artifact_title(title: str) -> bool:
    return title.strip() in _TEST_ARTIFACT_TITLES


_CONNECTION_DESCRIPTION = "Connection and dropout diagnostics"


def _is_connection_session(manifest) -> bool:
    description = getattr(manifest, "description", None)
    if description is None and isinstance(manifest, dict):
        description = manifest.get("description")
    return str(description or "") == _CONNECTION_DESCRIPTION


def _connection_index() -> dict[str, dict]:
    """Map linked Sessions IDs to Connection Diagnostics manifests. No data is copied."""
    index: dict[str, dict] = {}
    try:
        store = ConnectionStore()
    except OSError:
        return index
    for manifest in store.list_sessions():
        linked = manifest.get("linked_session_id")
        if linked:
            index[str(linked)] = manifest
    return index


def _connection_counts(conn_manifest: dict) -> dict[str, int | float | None]:
    store = ConnectionStore()
    session_id = str(conn_manifest.get("session_id") or "")
    samples = store.load_samples(session_id)
    rf_rows = store.load_rf(session_id)
    events = store.load_events(session_id)
    availability = rf_availability(rf_rows)
    env = sum(1 for row in rf_rows if row.engine == "environment" and not row.gap)
    psd = availability["complete"] + availability["partial"] + availability["metadata_only"]
    started = conn_manifest.get("started_at")
    ended = conn_manifest.get("ended_at")
    duration = None
    if started and ended:
        try:
            start = datetime.fromisoformat(str(started).replace("Z", "+00:00"))
            end = datetime.fromisoformat(str(ended).replace("Z", "+00:00"))
            duration = max(0.0, (end - start).total_seconds())
        except ValueError:
            duration = None
    return {
        "samples": len(samples),
        "psd": psd,
        "environment": env,
        "events": len(events),
        "duration": duration,
        "mode": (conn_manifest.get("config") or {}).get("mode"),
        "conn_id": session_id,
    }


class SessionsTab(QWidget):

    def __init__(
        self,
        recorder: SessionRecorder,
        *,
        playback_callback,
        channel_catalog: list[ChannelPlan] | None = None,
        playback_mode_callback=None,
        connection_review_callback=None,
        parent=None,
    ):
        super().__init__(parent)
        self.recorder = recorder
        self.store = recorder.store
        self.playback_callback = playback_callback
        self.channel_catalog = channel_catalog or []
        self.playback_mode_callback = playback_mode_callback
        self.connection_review_callback = connection_review_callback
        self._viewing_session_id: str | None = None
        self._records: list[dict] = []
        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(1000)
        self._elapsed_timer.timeout.connect(self._update_elapsed)
        self._suppress_selection_handler = False
        self._last_opened_session_id: str | None = None

        root = QVBoxLayout(self)

        # —— Simple recording strip ——
        rec = QFrame()
        rec.setFrameShape(QFrame.Shape.StyledPanel)
        rec_l = QVBoxLayout(rec)
        row1 = QHBoxLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Session name (auto-generated if empty)")
        row1.addWidget(self.name_edit, stretch=1)
        self.btn_record = QPushButton("● Start recording")
        self.btn_record.setStyleSheet("font-weight: bold;")
        self.btn_record.clicked.connect(self._start_new_recording)
        row1.addWidget(self.btn_record)
        self.btn_pause = QPushButton("Pause")
        self.btn_pause.clicked.connect(self._pause_recording)
        row1.addWidget(self.btn_pause)
        self.btn_resume = QPushButton("Resume")
        self.btn_resume.clicked.connect(self._resume_recording)
        row1.addWidget(self.btn_resume)
        self.btn_stop = QPushButton("Stop")
        self.btn_stop.clicked.connect(self._stop_recording)
        row1.addWidget(self.btn_stop)
        rec_l.addLayout(row1)
        self.record_status = QLabel("Not recording")
        rec_l.addWidget(self.record_status)

        adv_toggle = QToolButton()
        adv_toggle.setText("▸ Advanced details")
        adv_toggle.setCheckable(True)
        adv_toggle.toggled.connect(self._toggle_advanced)
        rec_l.addWidget(adv_toggle)
        self.advanced_box = QGroupBox()
        self.advanced_box.setVisible(False)
        adv_form = QFormLayout(self.advanced_box)
        self.desc_edit = QPlainTextEdit()
        self.desc_edit.setMaximumHeight(50)
        adv_form.addRow("Description", self.desc_edit)
        self.location_edit = QLineEdit()
        adv_form.addRow("Location", self.location_edit)
        self.room_edit = QLineEdit()
        adv_form.addRow("Room", self.room_edit)
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setMaximumHeight(45)
        adv_form.addRow("Notes", self.notes_edit)
        self.btn_marker = QPushButton("Drop event marker")
        self.btn_marker.clicked.connect(self._add_marker)
        adv_form.addRow(self.btn_marker)
        rec_l.addWidget(self.advanced_box)
        root.addWidget(rec)

        split = QSplitter(Qt.Orientation.Horizontal)
        # —— Browser ——
        browser = QWidget()
        bl = QVBoxLayout(browser)
        bl.addWidget(QLabel("Saved recordings"))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search by name or location…")
        self.search_edit.textChanged.connect(self.refresh_sessions)
        bl.addWidget(self.search_edit)
        self.sort_combo = QComboBox()
        self.sort_combo.addItems(["Newest first", "Oldest first", "Name A–Z"])
        self.sort_combo.currentIndexChanged.connect(self.refresh_sessions)
        bl.addWidget(self.sort_combo)
        self.hide_test_artifacts = QComboBox()
        self.hide_test_artifacts.addItems(
            ["Hide automated test artifacts", "Show all recordings"]
        )
        self.hide_test_artifacts.currentIndexChanged.connect(self.refresh_sessions)
        bl.addWidget(self.hide_test_artifacts)
        self.session_list = QListWidget()
        self.session_list.itemSelectionChanged.connect(self._on_session_selected)
        self.session_list.itemDoubleClicked.connect(self._open_selected_recording)
        bl.addWidget(self.session_list)
        open_row = QHBoxLayout()
        self.btn_open = QPushButton("Open recording")
        self.btn_open.setStyleSheet("font-weight: bold;")
        self.btn_open.setEnabled(False)
        self.btn_open.clicked.connect(self._open_selected_recording)
        open_row.addWidget(self.btn_open)
        self.open_status = QLabel("")
        self.open_status.setWordWrap(True)
        open_row.addWidget(self.open_status, stretch=1)
        bl.addLayout(open_row)
        sec = QHBoxLayout()
        self.btn_rename = QPushButton("Rename…")
        self.btn_rename.clicked.connect(self._rename_selected)
        sec.addWidget(self.btn_rename)
        self.btn_delete = QPushButton("Delete…")
        self.btn_delete.clicked.connect(self._delete_selected)
        sec.addWidget(self.btn_delete)
        self.btn_export_menu = QPushButton("Export ▾")
        self.btn_export_menu.clicked.connect(self._show_export_menu)
        sec.addWidget(self.btn_export_menu)
        self.btn_import_archive = QPushButton("Import archive…")
        self.btn_import_archive.clicked.connect(self._import_archive)
        sec.addWidget(self.btn_import_archive)
        bl.addLayout(sec)
        split.addWidget(browser)

        self.review_stack = QTabWidget()
        self.review_panel = SessionReviewPanel()
        self.review_panel.set_playback_callback(self.playback_callback)
        self.review_stack.addTab(self.review_panel, "Recording review")

        # Raw
        raw = QWidget()
        raw_l = QVBoxLayout(raw)
        self.measurement_table = QTableWidget(0, 5)
        self.measurement_table.setHorizontalHeaderLabels(
            ["#", "Local time", "Type", "Detail", "OK"]
        )
        self.measurement_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.measurement_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.measurement_table.itemSelectionChanged.connect(self._raw_selection_changed)
        raw_l.addWidget(self.measurement_table)
        self.raw_meta = QPlainTextEdit()
        self.raw_meta.setReadOnly(True)
        self.raw_meta.setPlaceholderText("Measurement JSON metadata…")
        self.raw_meta.setMaximumHeight(160)
        raw_l.addWidget(self.raw_meta)
        self.review_stack.addTab(raw, "Raw data")

        split.addWidget(self.review_stack)
        split.setSizes([320, 680])
        root.addWidget(split, stretch=1)

        self.recorder.on_state_changed(self._sync_record_controls)
        self.refresh_sessions()
        self._sync_record_controls()

    def _toggle_advanced(self, checked: bool) -> None:
        self.advanced_box.setVisible(checked)
        btn = self.sender()
        if isinstance(btn, QToolButton):
            btn.setText("▾ Advanced details" if checked else "▸ Advanced details")

    def _apply_details(self, sid: str) -> None:
        self.store.update_session_details(
            sid,
            title=self.name_edit.text(),
            description=self.desc_edit.toPlainText(),
            location=self.location_edit.text(),
            room=self.room_edit.text(),
            notes=self.notes_edit.toPlainText(),
        )

    def _start_new_recording(self) -> None:
        title = self.name_edit.text().strip() or _default_session_title()
        self.name_edit.setText(title)
        try:
            manifest = self.recorder.create_session(
                title=title,
                description=self.desc_edit.toPlainText(),
                location=self.location_edit.text(),
                room=self.room_edit.text(),
                notes=self.notes_edit.toPlainText(),
            )
            self.recorder.start(manifest.session_id)
        except Exception as exc:
            QMessageBox.warning(self, "Recording", str(exc))
            return
        self._elapsed_timer.start()
        self.refresh_sessions()
        self._sync_record_controls()

    def _pause_recording(self) -> None:
        try:
            self.recorder.pause()
        except Exception as exc:
            QMessageBox.warning(self, "Pause", str(exc))
        self._elapsed_timer.stop()
        self.refresh_sessions()
        self._sync_record_controls()

    def _resume_recording(self) -> None:
        try:
            self.recorder.resume()
        except Exception as exc:
            QMessageBox.warning(self, "Resume", str(exc))
        self._elapsed_timer.start()
        self.refresh_sessions()
        self._sync_record_controls()

    def _stop_recording(self) -> None:
        sid = self.recorder.active_session_id
        try:
            self.recorder.stop()
        except Exception as exc:
            QMessageBox.warning(self, "Stop", str(exc))
            return
        self._elapsed_timer.stop()
        self.refresh_sessions()
        self._sync_record_controls()
        if sid:
            self._select_session_in_list(sid)
            self._open_session(sid)

    def _add_marker(self) -> None:
        if not self.recorder.is_recording():
            return
        label = self.name_edit.text().strip() or "marker"
        try:
            self.recorder.add_marker(label, self.notes_edit.toPlainText()[:200])
        except Exception as exc:
            QMessageBox.warning(self, "Marker", str(exc))

    def _update_elapsed(self) -> None:
        self._sync_record_controls()

    def _recording_elapsed_seconds(self) -> int | None:
        manifest = self.recorder.active_manifest()
        if not manifest or not manifest.started_at:
            return None
        if manifest.status not in (
            SessionStatus.RECORDING.value,
            SessionStatus.PAUSED.value,
        ):
            return None
        start = datetime.fromisoformat(manifest.started_at)
        now = datetime.now(timezone.utc)
        return int((now - start).total_seconds())

    def _session_count_text(self, manifest) -> str:
        conn = _connection_index().get(manifest.session_id)
        if conn is None:
            if _is_connection_session(manifest):
                return "connection data missing"
            return f"{manifest.measurement_count} measurements"
        counts = _connection_counts(conn)
        duration = format_duration(
            counts["duration"] if counts["duration"] is not None else manifest.duration_seconds
        )
        return (
            f"{duration} · {counts['samples']} connection samples · "
            f"{counts['psd']} RF PSD · {counts['environment']} environment · "
            f"{counts['events']} events"
        )

    def _sync_record_controls(self) -> None:
        manifest = self.recorder.active_manifest()
        recording = self.recorder.is_recording()
        paused = manifest and manifest.status == SessionStatus.PAUSED.value
        elapsed = self._recording_elapsed_seconds()
        if manifest and manifest.status in (
            SessionStatus.RECORDING.value,
            SessionStatus.PAUSED.value,
        ):
            el = f"{elapsed}s" if elapsed is not None else "—"
            self.record_status.setText(
                f"{_status_label(manifest.status)} · {manifest.title} · "
                f"{manifest.measurement_count} measurements · elapsed {el}"
            )
        elif manifest:
            self.record_status.setText(
                f"{_status_label(manifest.status)} · {manifest.title} · "
                f"{self._session_count_text(manifest)}"
            )
        else:
            self.record_status.setText("Not recording — press Start to capture diagnostics")

        self.btn_record.setEnabled(not recording)
        self.btn_pause.setEnabled(recording)
        self.btn_resume.setEnabled(bool(paused))
        self.btn_stop.setEnabled(
            manifest is not None
            and manifest.status
            in (SessionStatus.RECORDING.value, SessionStatus.PAUSED.value)
        )
        self.btn_marker.setEnabled(recording)
        if recording and not self._elapsed_timer.isActive():
            self._elapsed_timer.start()

    def refresh_sessions(self) -> None:
        keep = self._selected_session_id()
        sessions = self.store.list_sessions()
        if self.hide_test_artifacts.currentIndex() == 0:
            sessions = [
                s for s in sessions if not _is_test_artifact_title(s.title)
            ]
        query = self.search_edit.text().strip().lower()
        if query:
            sessions = [
                s
                for s in sessions
                if query in s.title.lower()
                or query in (s.location or "").lower()
                or query in (s.room or "").lower()
            ]
        sort = self.sort_combo.currentIndex()
        if sort == 0:
            sessions.sort(key=lambda s: s.created_at, reverse=True)
        elif sort == 1:
            sessions.sort(key=lambda s: s.created_at)
        else:
            sessions.sort(key=lambda s: s.title.lower())

        self._suppress_selection_handler = True
        self.session_list.clear()
        select_row = -1
        connection_index = _connection_index()
        for row, manifest in enumerate(sessions):
            engines = self._session_engines_cache(manifest.session_id)
            date = format_local_time(manifest.started_at or manifest.created_at)[:10]
            loc = manifest.location or manifest.room or "—"
            conn = connection_index.get(manifest.session_id)
            if conn is not None:
                counts = _connection_counts(conn)
                dur = format_duration(counts["duration"] if counts["duration"] is not None else manifest.duration_seconds)
                detail = (
                    f"{counts['samples']} connection samples · "
                    f"{counts['psd']} RF PSD · {counts['environment']} environment · "
                    f"{counts['events']} events"
                )
                engines_text = f"Connection diagnostics · mode {counts['mode'] or 'Unavailable'}"
            elif _is_connection_session(manifest):
                dur = format_duration(manifest.duration_seconds)
                detail = "connection data missing"
                engines_text = "Connection diagnostics"
            else:
                dur = format_duration(manifest.duration_seconds)
                detail = f"{manifest.measurement_count} meas · {loc}"
                engines_text = _engines_short(engines)
            item = QListWidgetItem(
                f"{manifest.title}\n"
                f"{date} · {dur} · {_status_label(manifest.status)} · "
                f"{detail}\n"
                f"{engines_text}"
            )
            item.setData(Qt.ItemDataRole.UserRole, manifest.session_id)
            if manifest.status == SessionStatus.RECOVERED.value:
                item.setForeground(_STATUS_COLOR_RECOVERED)
            elif manifest.status not in (
                SessionStatus.STOPPED.value,
                SessionStatus.DRAFT.value,
            ):
                item.setForeground(_STATUS_COLOR_ACTIVE)
            self.session_list.addItem(item)
            if manifest.session_id == keep or manifest.session_id == (
                self._last_opened_session_id
            ):
                select_row = row
        self._suppress_selection_handler = False
        if select_row >= 0:
            self.session_list.setCurrentRow(select_row)
        self.btn_open.setEnabled(self._selected_session_id() is not None)

    def _session_engines_cache(self, session_id: str) -> dict[str, int]:
        return journal_engine_counts(session_id)

    def _selected_session_id(self) -> str | None:
        items = self.session_list.selectedItems()
        if not items:
            return None
        return items[0].data(Qt.ItemDataRole.UserRole)

    def _on_session_selected(self) -> None:
        if self._suppress_selection_handler:
            return
        sid = self._selected_session_id()
        self.btn_open.setEnabled(sid is not None)
        if not sid:
            return
        try:
            manifest = self.store.load_manifest(sid)
        except Exception as exc:
            self._show_open_error(str(exc))
            return
        self.name_edit.setText(manifest.title)
        self.desc_edit.setPlainText(manifest.description)
        self.location_edit.setText(manifest.location)
        self.room_edit.setText(manifest.room)
        self.notes_edit.setPlainText(manifest.notes)
        if not self.recorder.is_recording():
            self.recorder.set_active_session(sid)
            self._sync_record_controls()

    def _select_session_in_list(self, session_id: str) -> None:
        for row in range(self.session_list.count()):
            item = self.session_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == session_id:
                self.session_list.setCurrentRow(row)
                return

    def _open_selected_recording(self) -> None:
        sid = self._selected_session_id()
        if not sid:
            QMessageBox.information(
                self, "Open recording", "Select a recording from the list first."
            )
            return
        self._open_session(sid)

    def _show_open_error(self, message: str) -> None:
        self.open_status.setStyleSheet("color: #f5a6a6;")
        self.open_status.setText(f"Could not open recording: {message}")
        QMessageBox.warning(self, "Open recording", message)

    def _open_session(self, session_id: str) -> None:
        self.open_status.setStyleSheet("color: #a8d4a8;")
        self.open_status.setText("Loading…")
        conn = _connection_index().get(session_id)
        if conn is not None:
            counts = _connection_counts(conn)
            self._viewing_session_id = session_id
            self._last_opened_session_id = session_id
            self._records = []
            self.measurement_table.setRowCount(0)
            self.open_status.setText(
                f"Opened connection diagnostics “{conn.get('title')}” — "
                f"{counts['samples']} connection samples, {counts['psd']} RF PSD, "
                f"{counts['environment']} environment, {counts['events']} events"
            )
            if self.connection_review_callback is not None:
                self.connection_review_callback(str(counts["conn_id"]))
            return
        try:
            orphan = self.store.load_manifest(session_id)
        except Exception:
            orphan = None
        if orphan is not None and _is_connection_session(orphan):
            self._show_open_error(
                "This connection recording has no linked sample data. Import the connection archive again."
            )
            return
        try:
            manifest = self.store.load_manifest(session_id)
            self._records = self.store.list_measurements(session_id)
        except Exception as exc:
            self._show_open_error(str(exc))
            return

        self._viewing_session_id = session_id
        self._last_opened_session_id = session_id
        self.name_edit.setText(manifest.title)
        try:
            self._load_raw_table()
            self.review_panel.load_session(
                self.store,
                session_id,
                self.channel_catalog,
                self._records,
            )
        except Exception as exc:
            self._show_open_error(str(exc))
            return

        self.open_status.setText(
            f"Opened “{manifest.title}” — {len(self._records)} measurements"
        )
        self.review_stack.setCurrentIndex(0)
        self._sync_record_controls()

    def _load_raw_table(self) -> None:
        self.measurement_table.setRowCount(len(self._records))
        for row, record in enumerate(self._records):
            meta = record.get("metadata") or {}
            ctx = meta.get("context") or {}
            ts = format_local_time(record.get("recorded_at"))
            engine = engine_label(str(meta.get("engine", "")))
            detail = f"{band_label(str(meta.get('band')))} ch {meta.get('channel')}"
            if meta.get("path") is not None:
                detail = f"{path_label(int(meta['path']))} · {detail}"
            if ctx.get("scan_mode"):
                detail = (
                    f"All-band scan cycle {ctx.get('scan_cycle')} "
                    f"step {ctx.get('segment_index')} · {detail}"
                )
            ok = "yes" if meta.get("capture_complete", True) else "no"
            seq = meta.get("sequence", row + 1)
            self.measurement_table.setItem(row, 0, QTableWidgetItem(str(seq)))
            self.measurement_table.setItem(row, 1, QTableWidgetItem(ts))
            self.measurement_table.setItem(row, 2, QTableWidgetItem(engine))
            self.measurement_table.setItem(row, 3, QTableWidgetItem(detail))
            self.measurement_table.setItem(row, 4, QTableWidgetItem(ok))
            mid = str(record.get("measurement_id", ""))
            self.measurement_table.item(row, 0).setData(Qt.ItemDataRole.UserRole, mid)

    def _raw_selection_changed(self) -> None:
        items = self.measurement_table.selectedItems()
        if not items or not self._viewing_session_id:
            self.raw_meta.clear()
            return
        mid = items[0].data(Qt.ItemDataRole.UserRole)
        import json

        try:
            rec = self.store.load_measurement(self._viewing_session_id, mid)
            self.raw_meta.setPlainText(json.dumps(rec, indent=2)[:120_000])
        except Exception as exc:
            self.raw_meta.setPlainText(str(exc))

    def _rename_selected(self) -> None:
        sid = self._selected_session_id()
        if not sid:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Rename recording")
        form = QFormLayout(dlg)
        edit = QLineEdit(self.name_edit.text())
        form.addRow("Name", edit)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        title = edit.text().strip()
        if title:
            self.store.update_session_details(sid, title=title)
            self.name_edit.setText(title)
            self.refresh_sessions()

    def _delete_selected(self) -> None:
        sid = self._selected_session_id()
        if not sid:
            return
        manifest = self.store.load_manifest(sid)
        conn = _connection_index().get(sid)
        prompt = f"Delete “{manifest.title}” permanently?"
        if conn is not None:
            prompt = (
                f"Delete connection diagnostics “{manifest.title}” permanently?\n"
                "This removes the linked connection samples, RF captures and events."
            )
        if QMessageBox.question(self, "Delete", prompt) != QMessageBox.StandardButton.Yes:
            return
        try:
            if conn is not None:
                ConnectionStore().delete_session(str(conn.get("session_id")))
            else:
                self.store.delete_session(sid)
        except Exception as exc:
            QMessageBox.warning(self, "Delete", str(exc))
            return
        if self.recorder.active_session_id == sid:
            self.recorder.set_active_session(None)
        self._viewing_session_id = None
        self._records = []
        self.measurement_table.setRowCount(0)
        self.open_status.clear()
        self.refresh_sessions()

    def _show_export_menu(self) -> None:
        sid = self._selected_session_id() or self._viewing_session_id
        if not sid:
            QMessageBox.information(self, "Export", "Select a recording first.")
            return
        menu = QMenu(self)
        conn = _connection_index().get(sid)
        if conn is not None:
            menu.addAction("Connection CSV…", lambda: self._export_connection(sid, "csv"))
            menu.addAction("Connection HTML…", lambda: self._export_connection(sid, "html"))
            menu.addAction("Connection RF CSV…", lambda: self._export_connection(sid, "rf"))
        menu.addAction("Export archive…", lambda: self._export_zip(sid))
        menu.addAction("Session summary report…", lambda: self._export_summary(sid))
        menu.addAction("Selected measurement (JSON)…", self._export_meas_json)
        menu.addAction("Selected measurement (CSV)…", self._export_meas_csv)
        menu.addAction("Logic analyser raw words…", self._export_meas_la)
        menu.addAction("Export spectrum plot (PNG)…", self._export_overview_png)
        from rfatlas.ui.popup_guard import close_combo_popups, prepare_menu

        prepare_menu(menu)
        menu.exec(self.btn_export_menu.mapToGlobal(self.btn_export_menu.rect().bottomLeft()))
        close_combo_popups(self.window())

    def _export_connection(self, linked_session_id: str, kind: str) -> None:
        conn = _connection_index().get(linked_session_id)
        if conn is None:
            return
        from rfatlas.connection.reports import export_csv, export_html, export_rf_csv

        conn_id = str(conn.get("session_id"))
        suffix = {"csv": "csv", "html": "html", "rf": "csv"}[kind]
        from rfatlas.ui.file_dialogs import get_save_file_name

        path, _ = get_save_file_name(self, "Export connection diagnostics", f"{conn_id}.{suffix}")
        if not path:
            return
        try:
            if kind == "csv":
                export_csv(conn_id, Path(path))
            elif kind == "html":
                export_html(conn_id, Path(path))
            else:
                export_rf_csv(conn_id, Path(path))
        except Exception as exc:
            QMessageBox.warning(self, "Export", str(exc))

    def _export_zip(self, sid: str) -> None:
        from rfatlas.ui.file_dialogs import get_save_file_name

        conn = _connection_index().get(sid)
        suggested = f"{conn.get('session_id') if conn is not None else sid}.zip"
        path, _ = get_save_file_name(self, "Export archive", suggested, "Zip (*.zip)")
        if not path:
            return
        try:
            if conn is not None:
                ConnectionStore().export_archive(str(conn.get("session_id")), Path(path))
            else:
                manifest = self.store.load_manifest(sid)
                if _is_connection_session(manifest):
                    raise RuntimeError(
                        "This connection recording has no linked sample data to export."
                    )
                export_session_archive(self.store, sid, Path(path))
        except Exception as exc:
            QMessageBox.warning(self, "Export", str(exc))
            return
        QMessageBox.information(self, "Export", f"Saved {path}")

    def _import_archive(self) -> None:
        from rfatlas.archives import read_archive_kind
        from rfatlas.ui.file_dialogs import get_open_file_name

        path, _ = get_open_file_name(self, "Import archive", "", "Zip (*.zip)")
        if not path:
            return
        try:
            kind = read_archive_kind(Path(path))
            if kind == "connection":
                imported = ConnectionStore().import_archive(Path(path))
                imported_id = str(imported.get("linked_session_id") or imported.get("session_id"))
            else:
                manifest = self.store.import_archive(Path(path))
                imported_id = manifest.session_id
                if _is_connection_session(manifest) and _connection_index().get(imported_id) is None:
                    self.refresh_sessions()
                    QMessageBox.warning(
                        self,
                        "Import archive",
                        "Imported a connection session listing without sample data. "
                        "Import the connection archive to restore measurements.",
                    )
                    return
        except Exception as exc:
            QMessageBox.warning(self, "Import archive", str(exc))
            return
        self.refresh_sessions()
        QMessageBox.information(self, "Import archive", f"Imported {imported_id}")

    def _export_summary(self, sid: str) -> None:
        from rfatlas.ui.file_dialogs import get_save_file_name

        path, _ = get_save_file_name(self, "Summary report", f"{sid}.md")
        if not path:
            return
        summary = summarize_session(self.store, sid, self.channel_catalog)
        try:
            write_session_summary_report(self.store, sid, summary, Path(path))
        except Exception as exc:
            QMessageBox.warning(self, "Export", str(exc))

    def _selected_measurement_id(self) -> str | None:
        items = self.measurement_table.selectedItems()
        if not items:
            return None
        return items[0].data(Qt.ItemDataRole.UserRole)

    def _export_meas_json(self) -> None:
        if not self._viewing_session_id:
            return
        mid = self._selected_measurement_id()
        if not mid:
            QMessageBox.information(self, "Export", "Select a measurement in Raw tab.")
            return
        from rfatlas.ui.file_dialogs import get_save_file_name

        path, _ = get_save_file_name(self, "JSON", f"{mid}.json")
        if path:
            try:
                export_measurement_json(
                    self.store, self._viewing_session_id, mid, Path(path)
                )
            except Exception as exc:
                QMessageBox.warning(self, "Export", str(exc))

    def _export_meas_csv(self) -> None:
        if not self._viewing_session_id:
            return
        mid = self._selected_measurement_id()
        if not mid:
            return
        from rfatlas.ui.file_dialogs import get_save_file_name

        path, _ = get_save_file_name(self, "CSV", f"{mid}.csv")
        if path:
            rec = measurement_record(self.store, self._viewing_session_id, mid)
            try:
                export_measurement_csv(rec, Path(path))
            except Exception as exc:
                QMessageBox.warning(self, "Export", str(exc))

    def _export_meas_la(self) -> None:
        if not self._viewing_session_id:
            return
        mid = self._selected_measurement_id()
        if not mid:
            return
        rec = measurement_record(self.store, self._viewing_session_id, mid)
        if (rec.get("metadata") or {}).get("engine") != "logic_analyser":
            QMessageBox.information(self, "Export", "Select a logic analyser measurement.")
            return
        from rfatlas.ui.file_dialogs import get_save_file_name

        path, _ = get_save_file_name(self, "LA raw", f"{mid}.txt")
        if path:
            try:
                export_logic_analyser_raw(rec, Path(path))
            except Exception as exc:
                QMessageBox.warning(self, "Export", str(exc))

    def _export_overview_png(self) -> None:
        from rfatlas.ui.file_dialogs import get_save_file_name

        path, _ = get_save_file_name(self, "PNG", "overview.png")
        if path:
            try:
                from pyqtgraph.exporters import ImageExporter

                exporter = ImageExporter(self.review_panel.spectrum_plot.plotItem)
                exporter.export(path)
            except Exception as exc:
                QMessageBox.warning(self, "Export", str(exc))