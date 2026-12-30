"""Site Survey tab — spatial RF surveys on floor plans."""

from __future__ import annotations

import copy
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from rfatlas.floorplans.models import Point2D
from rfatlas.floorplans.store import FloorPlanStore
from rfatlas.surveys.grid import generate_grid_points, next_pending_point, point_in_room
from rfatlas.surveys.models import (
    CaptureRecord,
    PointKind,
    PointStatus,
    SurveyDocument,
    SurveyMode,
    SurveyPoint,
    SurveyStatus,
    new_survey_id,
)
from rfatlas.surveys.walk import PositionMarker, assign_position
from rfatlas.surveys.positioning import (
    MANUAL_NAME_PRESETS,
    build_point_guidance,
)
from rfatlas.surveys.models import FloorPlanSnapshot as SurveyPlanSnap
from rfatlas.hardware.channels import ChannelPlan, channels_for_band
from rfatlas.hardware.compatibility import band_label, supported_bands
from rfatlas.sessions.recorder import SessionRecorder
from rfatlas.surveys.persistence import (
    detach_recorder_if_survey_session,
    ensure_survey_recording,
    load_capture_payload,
    release_survey_recording,
    save_capture_payload,
)
from rfatlas.surveys.acq_settings import load_acquisition_settings, save_acquisition_settings
from rfatlas.surveys.heatmap.recover import capture_has_raw_measurement
from rfatlas.surveys.profiles import (
    SURVEY_BAND_SCAN,
    CaptureStep,
    environment_only_steps,
    remaining_steps_with_raw,
    steps_for_profile,
)
from rfatlas.surveys.store import SurveyStore
from rfatlas.ui.acquisition_runtime import AcquisitionRuntimeState
from rfatlas.ui.site_survey.acquisition_dialog import AcquisitionSettingsDialog
from rfatlas.ui.site_survey.map_tools import ADD_POINT, SELECT
from rfatlas.ui.site_survey.survey_map import SurveyMapWidget
from pathlib import Path

from rfatlas.floorplans.models import new_id


@dataclass
class _MarkerUndo:
    action: str
    point: SurveyPoint
    index: int


class SiteSurveyTab(QWidget):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.plan_store = FloorPlanStore()
        self.survey_store = SurveyStore()
        self._survey: SurveyDocument | None = None
        self._plan_doc = None
        self._active_point_id: str | None = None
        self._position_confirmed = False
        self._capture_cancel_requested = False
        self._capture_steps: list[CaptureStep] = []
        self._capture_step_index = 0
        self._acquire_fn: Callable[[CaptureStep], bool] | None = None
        self._busy_fn: Callable[[], bool] | None = None
        self._cancel_fn: Callable[[], None] | None = None
        self._recorder: SessionRecorder | None = None
        self._channel_catalog: list[ChannelPlan] = []
        self._last_recording_ids: tuple[str | None, str | None] = (None, None)
        self._last_completed_point_id: str | None = None
        self._walk_stream_point_id: str | None = None
        self._walk_active = False
        self._walk_start_fn: Callable[[CaptureStep], bool] | None = None
        self._walk_stop_fn: Callable[[], None] | None = None
        self._undo_stack: list[_MarkerUndo] = []
        self._walk_started_mono: float | None = None
        self._walk_timer = QTimer(self)
        self._walk_timer.setInterval(1000)
        self._walk_timer.timeout.connect(self._tick_walk_clock)
        self._runtime = AcquisitionRuntimeState()

        self._acq_panel = QWidget()
        acq_f = QFormLayout(self._acq_panel)
        self._acq_form = acq_f
        self.profile_combo = QComboBox()
        self.profile_combo.addItems(["Quick", "Full", "Advanced"])
        self.profile_combo.currentIndexChanged.connect(self._apply_profile_ui)
        acq_f.addRow("Profile", self.profile_combo)
        self.sweep_spin = QSpinBox()
        self.sweep_spin.setRange(1, 20)
        self.sweep_spin.setValue(1)
        acq_f.addRow("Quick sweeps", self.sweep_spin)
        self.quick_band = QComboBox()
        self._fill_band_combo(self.quick_band)
        self.quick_band.currentIndexChanged.connect(self._refresh_quick_channels)
        acq_f.addRow("Band", self.quick_band)
        self.quick_channel = QComboBox()
        acq_f.addRow("Channel", self.quick_channel)
        self.chk_path_b = QCheckBox("Path B (full only)")
        self.chk_path_b.hide()
        self.path_mode_combo = QComboBox()
        self.path_mode_combo.addItem("Path A only", "a")
        self.path_mode_combo.addItem("Path B only", "b")
        self.path_mode_combo.addItem("Both paths", "both")
        self.path_mode_combo.currentIndexChanged.connect(self._sync_path_checkbox)
        self.chk_path_b.toggled.connect(self._sync_path_mode_from_checkbox)
        acq_f.addRow("Receiver path", self.path_mode_combo)
        self.chk_bb = QCheckBox("BB PSD")
        self.chk_la = QCheckBox("Logic analyser")
        self.chk_env = QCheckBox("Environment")
        self.chk_scope = QCheckBox("Scope")
        acq_f.addRow(self.chk_bb)
        acq_f.addRow(self.chk_la)
        acq_f.addRow(self.chk_env)
        self.env_band = QComboBox()
        self._fill_band_combo(self.env_band)
        self.env_band.currentIndexChanged.connect(self._refresh_env_channels)
        acq_f.addRow("Environment band", self.env_band)
        self.env_channel = QComboBox()
        acq_f.addRow("Environment channel", self.env_channel)
        acq_f.addRow(self.chk_scope)
        self._acq_dialog = AcquisitionSettingsDialog(self.window())
        self._acq_dialog.set_content(self._acq_panel)
        self._acq_dialog.finished.connect(self._on_acquisition_settings_finished)
        self._acq_settings_persisting = False
        self._restore_acquisition_settings(load_acquisition_settings())
        if self.env_channel.count() == 0:
            self._refresh_env_channels()
        self._apply_profile_ui()

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        header = QHBoxLayout()
        header.addWidget(QLabel("Property"))
        self.plan_combo = QComboBox()
        self.plan_combo.setMinimumWidth(120)
        self.plan_combo.currentIndexChanged.connect(self._plan_changed)
        header.addWidget(self.plan_combo, stretch=1)
        header.addWidget(QLabel("Floor"))
        self.floor_combo = QComboBox()
        self.floor_combo.setMinimumWidth(90)
        self.floor_combo.currentIndexChanged.connect(self._floor_changed)
        header.addWidget(self.floor_combo)
        header.addWidget(QLabel("Survey"))
        self.survey_combo = QComboBox()
        self.survey_combo.setMinimumWidth(140)
        self.survey_combo.currentIndexChanged.connect(self._open_survey_from_combo)
        header.addWidget(self.survey_combo, stretch=1)
        header.addWidget(QLabel("Mode"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Manual", SurveyMode.MANUAL.value)
        self.mode_combo.addItem("Guided grid", SurveyMode.GUIDED_GRID.value)
        self.mode_combo.addItem("Continuous walk", SurveyMode.CONTINUOUS_WALK.value)
        self.mode_combo.currentIndexChanged.connect(self._apply_mode_ui)
        header.addWidget(self.mode_combo)
        header.addWidget(QPushButton("New…", clicked=self._new_survey))
        header.addWidget(QPushButton("Save", clicked=self._save_survey))
        self.btn_delete_survey = QPushButton("Delete survey…")
        self.btn_delete_survey.setToolTip(
            "Remove the entire saved survey and its capture files (not map markers)"
        )
        self.btn_delete_survey.clicked.connect(self._delete_survey)
        header.addWidget(self.btn_delete_survey)
        header.addWidget(QPushButton("Acquisition…", clicked=self._show_acquisition_settings))
        self.btn_export_archive = QPushButton("Export archive…")
        self.btn_export_archive.clicked.connect(self._export_archive)
        header.addWidget(self.btn_export_archive)
        self.btn_import_archive = QPushButton("Import archive…")
        self.btn_import_archive.clicked.connect(self._import_archive)
        header.addWidget(self.btn_import_archive)
        root.addLayout(header)

        self.map = SurveyMapWidget()
        self.map.point_clicked.connect(self._point_click)
        self.map.map_empty_clicked.connect(self._on_map_empty)
        self.map.map_add_clicked.connect(self._on_map_add)
        self.map.delete_requested.connect(self._delete_point)
        self.map.undo_requested.connect(self._undo_marker)
        root.addWidget(self.map, stretch=1)

        self.status = QLabel("Select or create a survey.")
        self.status.setWordWrap(True)
        root.addWidget(self.status)

        self.guidance = QLabel("Select a survey and start measuring.")
        self.guidance.setWordWrap(True)
        root.addWidget(self.guidance)

        self.guided_bar = QWidget()
        guided_row = QHBoxLayout(self.guided_bar)
        guided_row.setContentsMargins(0, 0, 0, 0)
        self.room_list = QListWidget()
        self.room_list.setSelectionMode(QListWidget.SelectionMode.MultiSelection)
        self.room_list.setMaximumHeight(72)
        self.room_list.setMinimumWidth(120)
        self.room_list.setToolTip("Rooms for grid (empty = whole floor)")
        guided_row.addWidget(self.room_list)
        self.spacing_spin = QDoubleSpinBox()
        self.spacing_spin.setRange(0.5, 10.0)
        self.spacing_spin.setValue(1.5)
        self.spacing_spin.setSuffix(" m")
        guided_row.addWidget(QLabel("Spacing"))
        guided_row.addWidget(self.spacing_spin)
        self.btn_generate = QPushButton("Generate grid", clicked=self._generate_grid)
        guided_row.addWidget(self.btn_generate)
        self.btn_start = QPushButton("Start survey")
        self.btn_start.clicked.connect(self._start_survey)
        guided_row.addWidget(self.btn_start)
        self.btn_pause = QPushButton("Pause")
        self.btn_pause.clicked.connect(self._pause_survey)
        guided_row.addWidget(self.btn_pause)
        self.btn_clear_pts = QPushButton("Clear points…")
        self.btn_clear_pts.clicked.connect(self._clear_points)
        guided_row.addWidget(self.btn_clear_pts)
        self.btn_confirm = QPushButton("I'm here")
        self.btn_confirm.clicked.connect(self._confirm_position)
        guided_row.addWidget(self.btn_confirm)
        self.btn_capture = QPushButton("Capture")
        self.btn_capture.clicked.connect(self._capture_position)
        guided_row.addWidget(self.btn_capture)
        self.btn_env_guided = QPushButton("Capture environment")
        self.btn_env_guided.clicked.connect(self._capture_environment_only)
        guided_row.addWidget(self.btn_env_guided)
        self.btn_cancel_cap = QPushButton("Cancel capture")
        self.btn_cancel_cap.clicked.connect(self._cancel_capture)
        guided_row.addWidget(self.btn_cancel_cap)
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(160)
        guided_row.addWidget(self.progress)
        self.progress_label = QLabel("0 / 0 (0%)")
        guided_row.addWidget(self.progress_label)
        guided_row.addStretch()
        root.addWidget(self.guided_bar)

        self.manual_bar = QWidget()
        manual_row = QHBoxLayout(self.manual_bar)
        manual_row.setContentsMargins(0, 0, 0, 0)
        self.manual_name = QComboBox()
        self.manual_name.setEditable(True)
        for preset in MANUAL_NAME_PRESETS:
            self.manual_name.addItem(preset)
        manual_row.addWidget(QLabel("Point name"))
        manual_row.addWidget(self.manual_name)
        self.btn_confirm_manual = QPushButton("I'm here")
        self.btn_confirm_manual.clicked.connect(self._confirm_position)
        manual_row.addWidget(self.btn_confirm_manual)
        self.btn_capture_manual = QPushButton("Capture")
        self.btn_capture_manual.clicked.connect(self._capture_position)
        manual_row.addWidget(self.btn_capture_manual)
        self.btn_env_manual = QPushButton("Capture environment")
        self.btn_env_manual.clicked.connect(self._capture_environment_only)
        manual_row.addWidget(self.btn_env_manual)
        self.btn_cancel_cap_manual = QPushButton("Cancel capture")
        self.btn_cancel_cap_manual.clicked.connect(self._cancel_capture)
        manual_row.addWidget(self.btn_cancel_cap_manual)
        manual_row.addStretch()
        root.addWidget(self.manual_bar)

        self.walk_bar = QWidget()
        walk_row = QHBoxLayout(self.walk_bar)
        walk_row.setContentsMargins(0, 0, 0, 0)
        self.btn_walk_start = QPushButton("Start capture")
        self.btn_walk_start.clicked.connect(self._start_walk_capture)
        walk_row.addWidget(self.btn_walk_start)
        self.btn_walk_mark = QPushButton("Mark position")
        self.btn_walk_mark.setToolTip("Mark at the blue pin (Select mode on map)")
        self.btn_walk_mark.clicked.connect(self._walk_mark_position)
        walk_row.addWidget(self.btn_walk_mark)
        self.chk_walk_place = QCheckBox("Place on map")
        self.chk_walk_place.setToolTip("Arm one click to drop a walk marker")
        self.chk_walk_place.toggled.connect(self._on_walk_place_toggled)
        walk_row.addWidget(self.chk_walk_place)
        self.btn_walk_stop = QPushButton("Stop and save")
        self.btn_walk_stop.clicked.connect(self._stop_walk_capture)
        walk_row.addWidget(self.btn_walk_stop)
        self.walk_stats = QLabel("0 measurements · 0 positions")
        walk_row.addWidget(self.walk_stats)
        walk_row.addStretch()
        root.addWidget(self.walk_bar)

        self.review = QLabel("")
        self.review.setWordWrap(True)
        self.review.setMaximumHeight(40)
        root.addWidget(self.review)

        self.grid_box = self.guided_bar
        self.manual_box = self.manual_bar
        self.walk_box = self.walk_bar

        QShortcut(QKeySequence.StandardKey.Delete, self, self._delete_point)
        QShortcut(QKeySequence.StandardKey.Undo, self, self._undo_marker)

        self.refresh_plans()
        self.refresh_survey_list()
        self._apply_mode_ui()
        self._sync_walk_ui()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh_plans()
        self.refresh_survey_list()

    def walk_capture_active(self) -> bool:
        return self._walk_active

    def apply_acquisition_runtime(self, state: AcquisitionRuntimeState) -> None:
        self._runtime = state
        if self._is_walk() and state.survey_walk_live and not self._walk_active:
            self._walk_active = True
            if self._walk_started_mono is None:
                self._walk_started_mono = time.monotonic()
                self._walk_timer.start()
        if self._is_walk():
            self._sync_walk_ui()
        self._sync_point_capture_ui(state)

    def on_walk_acquisition_ended(self, *, save: bool = True, error: str = "") -> None:
        was_active = self._walk_active
        self._walk_timer.stop()
        self._walk_started_mono = None
        self._walk_active = False
        if self._survey and (was_active or error):
            self._survey.status = SurveyStatus.PAUSED.value
            if self._recorder:
                release_survey_recording(self._recorder, self._survey, finalize=True)
            if save:
                self.survey_store.save(self._survey)
                self._update_survey_chrome()
                self._notify_heatmap_tab()
        if not was_active and not error:
            self._sync_walk_ui()
            return
        if error:
            self.status.setText(f"Walk stopped: {error}")
        else:
            self.status.setText("Walk capture stopped and saved.")
        self._sync_progress_walk()
        self._sync_walk_ui()
        self._update_guidance()

    def _sync_point_capture_ui(self, state: AcquisitionRuntimeState) -> None:
        busy_point = (
            state.survey_point_capture_active()
            or state.band_scan_active
            or (state.worker_busy and not state.survey_walk_live)
        )
        cap_busy = busy_point and not self._walk_active
        hardware_ready = bool(getattr(state, "hardware_available", True))
        for btn in (
            self.btn_capture,
            self.btn_capture_manual,
            self.btn_confirm,
            self.btn_confirm_manual,
            self.btn_env_manual,
            self.btn_env_guided,
        ):
            if btn is not None:
                btn.setEnabled(hardware_ready and not cap_busy)
        for btn in (self.btn_cancel_cap, self.btn_cancel_cap_manual):
            if btn is not None:
                btn.setEnabled(cap_busy)

    def _tick_walk_clock(self) -> None:
        self._sync_progress_walk()

    def _show_acquisition_settings(self) -> None:
        if self._survey:
            self._restore_acquisition_settings(
                {"profile": self._survey.profile, **(self._survey.profile_config or {})}
            )
        self._apply_profile_ui()
        if self._acq_dialog.isVisible():
            self._acq_dialog.raise_()
            self._acq_dialog.activateWindow()
            return
        self._acq_dialog.open()

    def _on_acquisition_settings_finished(self, _result: int = 0) -> None:
        self._persist_acquisition_settings()

    def _persist_acquisition_settings(self) -> None:
        if self._acq_settings_persisting:
            return
        self._acq_settings_persisting = True
        try:
            payload = {"profile": self.profile_combo.currentText().lower(), **self._profile_config()}
            save_acquisition_settings(payload)
            if not self._survey:
                return
            self._survey.profile = payload["profile"]
            self._survey.profile_config = self._profile_config()
            self.survey_store.save(self._survey)
        finally:
            self._acq_settings_persisting = False

    def _set_form_row_visible(self, field: QWidget, visible: bool) -> None:
        field.setVisible(visible)
        label = self._acq_form.labelForField(field)
        if label is not None:
            label.setVisible(visible)

    def _apply_profile_ui(self, _index: int = 0) -> None:
        profile = self.profile_combo.currentText().lower()
        full = profile == "full"
        quick = profile == "quick"
        self._set_form_row_visible(self.sweep_spin, quick)
        self._set_form_row_visible(self.quick_band, quick)
        self._set_form_row_visible(self.quick_channel, quick)
        self.sweep_spin.setEnabled(quick)
        self.quick_band.setEnabled(quick)
        self.quick_channel.setEnabled(quick)
        self._set_form_row_visible(self.path_mode_combo, full)
        self.path_mode_combo.setEnabled(full)
        self._sync_path_checkbox()

    def _sync_path_checkbox(self, _index: int = 0) -> None:
        self.chk_path_b.blockSignals(True)
        self.chk_path_b.setChecked(self.path_mode_combo.currentData() in ("b", "both"))
        self.chk_path_b.blockSignals(False)

    def _sync_path_mode_from_checkbox(self, checked: bool) -> None:
        target = "both" if checked else "a"
        if self.path_mode_combo.currentData() == "b" and checked:
            return
        idx = self.path_mode_combo.findData(target)
        if idx >= 0:
            self.path_mode_combo.blockSignals(True)
            self.path_mode_combo.setCurrentIndex(idx)
            self.path_mode_combo.blockSignals(False)

    def _restore_acquisition_settings(self, data: dict[str, Any]) -> None:
        if not data:
            return
        profile = str(data.get("profile", "")).lower()
        names = {"quick": "Quick", "full": "Full", "advanced": "Advanced"}
        if profile in names:
            idx = self.profile_combo.findText(names[profile])
            if idx >= 0:
                self.profile_combo.blockSignals(True)
                self.profile_combo.setCurrentIndex(idx)
                self.profile_combo.blockSignals(False)
        if "sweep_count" in data:
            self.sweep_spin.setValue(max(1, int(data.get("sweep_count") or 1)))
        band = str(data.get("band", "")).lower()
        band_idx = self.quick_band.findData(band)
        if band_idx >= 0:
            self.quick_band.blockSignals(True)
            self.quick_band.setCurrentIndex(band_idx)
            self.quick_band.blockSignals(False)
            self._refresh_quick_channels()
        channel = int(data.get("channel") or 0)
        if channel:
            for i in range(self.quick_channel.count()):
                plan = self.quick_channel.itemData(i)
                if isinstance(plan, ChannelPlan) and int(plan.number) == channel:
                    self.quick_channel.setCurrentIndex(i)
                    break
        from rfatlas.surveys.profiles import resolve_path_mode

        mode = resolve_path_mode(data)
        midx = self.path_mode_combo.findData(mode)
        if midx >= 0:
            self.path_mode_combo.setCurrentIndex(midx)
        self.chk_path_b.setChecked(mode in ("b", "both"))
        self.chk_bb.setChecked(bool(data.get("bb_psd")))
        self.chk_la.setChecked(bool(data.get("logic_analyser")))
        env = data.get("environment_adv")
        if env is None:
            env = data.get("environment", False)
        self.chk_env.setChecked(bool(env))
        self.chk_scope.setChecked(bool(data.get("scope")))
        env_band = str(data.get("env_band") or data.get("band") or "5ghz").lower()
        env_band_idx = self.env_band.findData(env_band)
        if env_band_idx < 0:
            env_band_idx = self.env_band.findData("5ghz")
        if env_band_idx < 0:
            env_band_idx = 0
        self.env_band.blockSignals(True)
        self.env_band.setCurrentIndex(env_band_idx)
        self.env_band.blockSignals(False)
        self._refresh_env_channels()
        env_channel = int(data.get("env_channel") or data.get("channel") or 36)
        if env_channel:
            for i in range(self.env_channel.count()):
                plan = self.env_channel.itemData(i)
                if isinstance(plan, ChannelPlan) and int(plan.number) == env_channel:
                    self.env_channel.setCurrentIndex(i)
                    break
        self._apply_profile_ui()

    def bind_acquisition(
        self,
        acquire: Callable[[CaptureStep], bool],
        busy: Callable[[], bool],
        cancel: Callable[[], None] | None = None,
    ) -> None:
        self._acquire_fn = acquire
        self._busy_fn = busy
        self._cancel_fn = cancel

    def bind_recording(
        self,
        recorder: SessionRecorder,
        channel_catalog: list[ChannelPlan],
    ) -> None:
        self._recorder = recorder
        self._channel_catalog = list(channel_catalog)
        self._refresh_quick_channels()
        self._refresh_env_channels()
        if self._survey:
            cfg = dict(self._survey.profile_config or {})
            cfg["profile"] = self._survey.profile
            self._restore_acquisition_settings(cfg)
        else:
            saved = load_acquisition_settings()
            if saved:
                self._restore_acquisition_settings(saved)
        self._apply_profile_ui()

    def bind_walk_live(
        self,
        start: Callable[[CaptureStep], bool],
        stop: Callable[[], None],
    ) -> None:
        self._walk_start_fn = start
        self._walk_stop_fn = stop

    def set_last_measurement_ref(self, session_id: str | None, measurement_id: str | None) -> None:
        self._last_recording_ids = (session_id, measurement_id)

    def on_acquisition_result(self, result: dict[str, Any], *, error: str = "") -> None:
        if not self._survey or not self._active_point_id:
            return
        pt = self._point(self._active_point_id)
        if not pt:
            return
        if self._capture_step_index >= len(self._capture_steps):
            return
        step = self._capture_steps[self._capture_step_index]
        if step.engine == SURVEY_BAND_SCAN and result.get("engine") != SURVEY_BAND_SCAN:
            result = {**result, "engine": SURVEY_BAND_SCAN}
        bands = result.get("bands") or {}
        partial_segments = 0
        if step.engine == SURVEY_BAND_SCAN:
            partial_segments = sum(
                int((bands.get(band) or {}).get("segment_count") or 0) for band in bands
            )
            if not error:
                if len(bands) < len(supported_bands()):
                    error = "Band scan incomplete"
                elif result.get("incomplete"):
                    error = "Tri-band scan incomplete"
        cancelled = self._capture_cancel_requested or error == "Capture cancelled"
        keep_partial = (
            step.engine == SURVEY_BAND_SCAN
            and partial_segments > 0
            and bool(error or result.get("incomplete") or cancelled)
        )
        sid, mid = self._last_recording_ids
        if (
            step.engine == SURVEY_BAND_SCAN
            and not keep_partial
            and bool(error or result.get("incomplete") or cancelled)
            and mid
        ):
            keep_partial = True
        cap_id = new_id("cap")
        rel_path = ""
        if not error or keep_partial:
            try:
                rel_path = save_capture_payload(self._survey.survey_id, cap_id, result)
            except OSError as exc:
                error = f"Could not save capture: {exc}"
                keep_partial = False
        if self._recorder and (not error or keep_partial):
            ensure_survey_recording(self._recorder, self._survey)
            if not mid:
                recorded_mid = self._recorder.try_record(result)
                if recorded_mid:
                    mid = recorded_mid
                    sid = self._recorder.active_session_id
        capture_status = "completed"
        if keep_partial:
            capture_status = "partial"
        elif error:
            capture_status = "failed"
        rec = CaptureRecord(
            capture_id=cap_id,
            engine=step.engine,
            path=step.path,
            band=str(result.get("band", "")),
            channel=str(result.get("channel", result.get("channel_number", ""))),
            ts=datetime.now(timezone.utc).isoformat(),
            status=capture_status,
            session_id=sid,
            measurement_id=mid,
            payload_relpath=rel_path,
            config=dict(step.config or {}),
            error=error,
        )
        if step.engine == "environment" and not error:
            rec.config["channel_context"] = result.get("channel_context") or "unknown"
            rec.config["bandwidth_mhz"] = result.get("bandwidth_mhz")
            rec.config["centre_mhz"] = result.get("centre_mhz")
            rec.config["measurement_mode"] = result.get("measurement_mode")
            rec.config["mntr_time_ms"] = result.get("mntr_time_ms")
        pt.captures.append(rec)
        if error:
            more_steps = self._capture_step_index + 1 < len(self._capture_steps)
            if step.engine == "environment" and more_steps and not cancelled:
                self.status.setText(f"Environment failed: {error}")
                self._capture_step_index += 1
                self._save_survey()
                self._run_next_capture_step()
                return
            has_success = any(c.status in {"completed", "partial"} for c in pt.captures)
            partial_message = ""
            if keep_partial or has_success:
                pt.status = PointStatus.PARTIAL.value
                if cancelled:
                    partial_message = (
                        "Capture cancelled. Partial measurements retained; coverage is incomplete."
                    )
                else:
                    partial_message = (
                        f"{error}. Partial measurements retained; coverage is incomplete."
                    )
            elif cancelled:
                pt.status = PointStatus.PENDING.value
                partial_message = "Capture cancelled."
            else:
                pt.status = PointStatus.FAILED.value
            self._survey.status = SurveyStatus.PAUSED.value
            self._finalize_stationary_recording()
            self._finish_capture_ui()
            self._refresh_map()
            self._sync_progress()
            self._save_survey()
            self._sync_point_capture_ui(self._runtime)
            if partial_message:
                self.status.setText(partial_message)
            return
        self._capture_step_index += 1
        if self._capture_step_index < len(self._capture_steps):
            self._run_next_capture_step()
            return
        pt.status = self._completion_status(pt)
        if pt.status == PointStatus.COMPLETED.value:
            self._last_completed_point_id = pt.point_id
            self._advance_to_next_point()
        else:
            self._refresh_map()
            self._sync_progress()
        self._survey.status = SurveyStatus.PAUSED.value
        self._finalize_stationary_recording()
        self._finish_capture_ui()
        self._save_survey()
        self._update_guidance()
        self._sync_point_capture_ui(self._runtime)

    def _survey_profile_steps(self) -> list[CaptureStep]:
        if not self._survey:
            return []
        prof = self._survey.profile
        if prof == "advanced":
            cfg = dict(self._survey.profile_config)
            cfg["environment"] = cfg.get("environment_adv", False)
            return steps_for_profile("advanced", cfg)
        return steps_for_profile(prof, self._survey.profile_config)

    def _remaining_steps_for_point(
        self,
        pt: SurveyPoint,
        steps: list[CaptureStep] | None = None,
    ) -> list[CaptureStep]:
        if not self._survey:
            return []
        wanted = steps if steps is not None else self._survey_profile_steps()
        return remaining_steps_with_raw(
            wanted,
            pt.captures,
            has_raw=lambda cap: cap.status == "completed"
            and capture_has_raw_measurement(self._survey, cap),
        )

    def _completion_status(self, pt: SurveyPoint) -> str:
        if any(cap.status == "partial" or (cap.error and cap.status != "completed") for cap in pt.captures):
            if any(
                cap.status in {"completed", "partial"}
                or capture_has_raw_measurement(self._survey, cap)
                for cap in pt.captures
            ):
                return PointStatus.PARTIAL.value
        if not self._survey or self._survey.profile != "full":
            if any(cap.status == "partial" for cap in pt.captures):
                return PointStatus.PARTIAL.value
            return PointStatus.COMPLETED.value
        remaining = self._remaining_steps_for_point(pt)
        if remaining:
            return PointStatus.PARTIAL.value
        return PointStatus.COMPLETED.value

    def _finalize_stationary_recording(self) -> None:
        if not self._recorder or not self._survey:
            return
        if self._is_walk():
            return
        release_survey_recording(self._recorder, self._survey, finalize=True)

    def refresh_plans(self) -> None:
        current = self.plan_combo.currentData()
        if self._survey is not None:
            current = self._survey.floor_plan.plan_id
        self.plan_combo.blockSignals(True)
        self.plan_combo.clear()
        selected = -1
        for doc in self.plan_store.list_plans():
            self.plan_combo.addItem(doc.title, doc.plan_id)
            if current and doc.plan_id == current:
                selected = self.plan_combo.count() - 1
        if selected >= 0:
            self.plan_combo.setCurrentIndex(selected)
        elif self.plan_combo.count() > 0:
            self.plan_combo.setCurrentIndex(0)
        self.plan_combo.blockSignals(False)
        self._plan_changed()

    def refresh_survey_list(self) -> None:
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
        elif self.survey_combo.count() > 0:
            self.survey_combo.setCurrentIndex(0)
        self.survey_combo.blockSignals(False)
        if self.survey_combo.count() == 0:
            self._survey = None
            self.map.clear_markers()
            self.map.clear_heatmap()
            self.status.setText("Select or create a survey.")
            self._sync_walk_ui()
        else:
            self._sync_survey_from_combo()

    def _sync_survey_from_combo(self) -> None:
        if self.survey_combo.count() == 0:
            if not self._survey:
                self.status.setText("Select or create a survey.")
                self.guidance.setText("Select a survey and start measuring.")
                self._sync_walk_ui()
            return
        sid = self.survey_combo.currentData()
        if not sid:
            return
        if self._survey and str(self._survey.survey_id) == str(sid):
            self._update_survey_chrome()
            self._refresh_map()
            return
        self._load_survey(str(sid))

    def _update_survey_chrome(self) -> None:
        if not self._survey:
            return
        self.status.setText(f'Survey "{self._survey.name}" — {self._survey.status}')
        self._update_guidance()
        self._sync_walk_ui()
        self._sync_point_capture_ui(self._runtime)

    def _plan_changed(self) -> None:
        pid = self.plan_combo.currentData()
        self._plan_doc = None
        self.floor_combo.blockSignals(True)
        self.floor_combo.clear()
        self.floor_combo.blockSignals(False)
        self.room_list.clear()
        if not pid:
            self.map.load_plan(None, None)
            return
        try:
            self._plan_doc = self.plan_store.load(str(pid))
        except (OSError, KeyError, TypeError, ValueError) as exc:
            self.map.load_plan(None, None)
            self.status.setText(f"Could not open property: {exc}")
            return
        self.floor_combo.blockSignals(True)
        try:
            for fl in sorted(self._plan_doc.floors, key=lambda f: f.level_index):
                self.floor_combo.addItem(fl.name, fl.floor_id)
            self._populate_rooms()
            fid = self.floor_combo.currentData()
            self.map.load_plan(self._plan_doc, str(fid) if fid else None)
        finally:
            self.floor_combo.blockSignals(False)
        if self._survey:
            self._refresh_map()

    def _floor_changed(self, _index: int = 0) -> None:
        self._populate_rooms()
        if not self._plan_doc:
            self.map.load_plan(None, None)
            return
        fid = self.floor_combo.currentData()
        self.map.load_plan(self._plan_doc, str(fid) if fid else None)
        if self._survey:
            self._refresh_map()

    def _populate_rooms(self) -> None:
        self.room_list.clear()
        if not self._plan_doc:
            return
        fid = self.floor_combo.currentData()
        fl = self._plan_doc.active_floor(str(fid)) if fid else None
        if not fl:
            return
        for room in fl.rooms:
            item = QListWidgetItem(room.name)
            item.setData(Qt.ItemDataRole.UserRole, room.room_id)
            self.room_list.addItem(item)

    def _selected_room_ids(self) -> list[str]:
        return [
            str(i.data(Qt.ItemDataRole.UserRole))
            for i in self.room_list.selectedItems()
        ]

    def _new_survey(self) -> None:
        if not self._plan_doc:
            QMessageBox.information(self, "Survey", "Select a property first.")
            return
        fid = self.floor_combo.currentData()
        if not fid:
            QMessageBox.information(self, "Survey", "Select a floor.")
            return
        from PySide6.QtWidgets import QInputDialog

        name, ok = QInputDialog.getText(self, "New survey", "Survey name:")
        if not ok or not name.strip():
            return
        snap = SurveyPlanSnap(
            plan_id=self._plan_doc.plan_id,
            revision=self._plan_doc.updated_at,
            title=self._plan_doc.title,
        )
        self._survey = SurveyDocument(
            format_version=1,
            survey_id=new_survey_id(),
            name=name.strip(),
            status=SurveyStatus.DRAFT.value,
            profile=self.profile_combo.currentText().lower(),
            profile_config=self._profile_config(),
            floor_plan=snap,
            floor_id=str(fid),
            room_ids=self._selected_room_ids(),
            grid_spacing_m=self.spacing_spin.value(),
            survey_mode=str(self.mode_combo.currentData()),
            created_at="",
            updated_at="",
            points=[],
        )
        self.survey_store.create(self._survey)
        self.map.load_plan(self._plan_doc, str(fid))
        self.refresh_survey_list()
        self._update_survey_chrome()
        self._notify_heatmap_tab()

    def _profile_config(self) -> dict[str, Any]:
        band = str(self.quick_band.currentData() or "5ghz")
        plan = self.quick_channel.currentData()
        channel = int(plan.number) if isinstance(plan, ChannelPlan) else 0
        env_band = str(self.env_band.currentData() or "5ghz")
        env_plan = self.env_channel.currentData()
        env_channel = int(env_plan.number) if isinstance(env_plan, ChannelPlan) else 36
        return {
            "sweep_count": self.sweep_spin.value(),
            "path": 0,
            "band": band,
            "channel": channel,
            "env_band": env_band,
            "env_channel": env_channel,
            "environment": self.chk_env.isChecked(),
            "path_mode": str(self.path_mode_combo.currentData() or "a"),
            "path_b": str(self.path_mode_combo.currentData() or "a") in ("b", "both")
            and self.profile_combo.currentText().lower() == "full",
            "bb_psd": self.chk_bb.isChecked(),
            "logic_analyser": self.chk_la.isChecked(),
            "environment_adv": self.chk_env.isChecked(),
            "scope": self.chk_scope.isChecked(),
        }

    def _fill_band_combo(self, combo: QComboBox) -> None:
        combo.blockSignals(True)
        combo.clear()
        pick = 0
        for index, band in enumerate(supported_bands()):
            combo.addItem(band_label(band), band)
            if band == "5ghz":
                pick = index
        if combo.count():
            combo.setCurrentIndex(pick)
        combo.blockSignals(False)

    def _refresh_quick_channels(self) -> None:
        self.quick_channel.blockSignals(True)
        self.quick_channel.clear()
        band = str(self.quick_band.currentData() or "5ghz")
        for plan in channels_for_band(self._channel_catalog, band):
            self.quick_channel.addItem(plan.display_label, plan)
        self.quick_channel.blockSignals(False)

    def _refresh_env_channels(self) -> None:
        current = self.env_channel.currentData()
        current_number = int(current.number) if isinstance(current, ChannelPlan) else 0
        self.env_channel.blockSignals(True)
        self.env_channel.clear()
        band = str(self.env_band.currentData() or "5ghz")
        plans = channels_for_band(self._channel_catalog, band)
        if not plans:
            from rfatlas.hardware.radio import plan_from_key

            fallback = {"2.4ghz": 1, "5ghz": 36, "6ghz": 1}[band]
            plans = [plan_from_key(band, fallback, verified=False)]
        pick = 0
        for i, plan in enumerate(plans):
            self.env_channel.addItem(plan.display_label, plan)
            if current_number and int(plan.number) == current_number:
                pick = i
            elif not current_number and band == "5ghz" and int(plan.number) == 36:
                pick = i
        if self.env_channel.count():
            self.env_channel.setCurrentIndex(pick)
        self.env_channel.blockSignals(False)

    def _environment_channel_config(self) -> dict[str, int | str]:
        cfg = self._profile_config()
        return {
            "band": str(cfg.get("env_band") or "5ghz"),
            "channel": int(cfg.get("env_channel") or 36),
        }

    def _open_survey_from_combo(self, _index: int) -> None:
        self._sync_survey_from_combo()

    def _load_survey(self, sid: str) -> None:
        try:
            self._survey = self.survey_store.load(sid)
        except OSError as exc:
            QMessageBox.warning(self, "Open", str(exc))
            return
        self._walk_active = False
        self._walk_timer.stop()
        self._walk_started_mono = None
        try:
            self._plan_doc = self.plan_store.load(self._survey.floor_plan.plan_id)
        except OSError:
            self._plan_doc = None
        self.plan_combo.blockSignals(True)
        self.floor_combo.blockSignals(True)
        try:
            pidx = self.plan_combo.findData(self._survey.floor_plan.plan_id)
            if pidx >= 0:
                self.plan_combo.setCurrentIndex(pidx)
            self.floor_combo.clear()
            self.room_list.clear()
            if self._plan_doc:
                for fl in sorted(self._plan_doc.floors, key=lambda f: f.level_index):
                    self.floor_combo.addItem(fl.name, fl.floor_id)
                self._populate_rooms()
                fidx = self.floor_combo.findData(self._survey.floor_id)
                if fidx >= 0:
                    self.floor_combo.setCurrentIndex(fidx)
            self.map.load_plan(self._plan_doc, self._survey.floor_id)
        finally:
            self.floor_combo.blockSignals(False)
            self.plan_combo.blockSignals(False)
        self._refresh_map(fit=True)
        cfg = dict(self._survey.profile_config or {})
        cfg["profile"] = self._survey.profile
        self._restore_acquisition_settings(cfg)
        midx = self.mode_combo.findData(self._survey.survey_mode)
        if midx >= 0:
            self.mode_combo.setCurrentIndex(midx)
        self._apply_mode_ui()
        self._last_completed_point_id = self._find_last_completed_id()
        for p in self._survey.points:
            if p.point_kind == PointKind.WALK_STREAM.value:
                self._walk_stream_point_id = p.point_id
                break
        if self._is_walk():
            self._sync_progress_walk()
        else:
            self._sync_progress()
        if self._survey.status == SurveyStatus.IN_PROGRESS.value and self._is_walk():
            self._survey.status = SurveyStatus.PAUSED.value
            self.survey_store.save(self._survey)
        self._update_survey_chrome()

    def _save_survey(self) -> None:
        if not self._survey:
            return
        self._persist_acquisition_settings()
        self._survey.profile = self.profile_combo.currentText().lower()
        self._survey.profile_config = self._profile_config()
        self._survey.grid_spacing_m = self.spacing_spin.value()
        self._survey.survey_mode = str(self.mode_combo.currentData())
        self.survey_store.save(self._survey)
        self.refresh_survey_list()
        self._update_survey_chrome()
        self._notify_heatmap_tab()

    def _export_archive(self) -> None:
        if not self._survey:
            QMessageBox.information(self, "Export archive", "Select or create a survey first.")
            return
        self._save_survey()
        from rfatlas.ui.file_dialogs import get_save_file_name

        path, _ = get_save_file_name(
            self, "Export archive", f"{self._survey.survey_id}.zip", "Zip (*.zip)"
        )
        if not path:
            return
        try:
            self.survey_store.export_archive(self._survey.survey_id, Path(path))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Export archive", str(exc))
            return
        self.status.setText(f"Exported survey archive to {path}")

    def _import_archive(self) -> None:
        from rfatlas.ui.file_dialogs import get_open_file_name

        path, _ = get_open_file_name(self, "Import archive", "", "Zip (*.zip)")
        if not path:
            return
        try:
            doc = self.survey_store.import_archive(Path(path))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Import archive", str(exc))
            return
        self.refresh_plans()
        self.refresh_survey_list()
        index = self.survey_combo.findData(doc.survey_id)
        if index >= 0:
            self.survey_combo.setCurrentIndex(index)
        self.status.setText(f"Imported survey “{doc.name}”.")

    def _notify_heatmap_tab(self) -> None:
        mw = self.window()
        from rfatlas.ui.main_window import MainWindow

        if isinstance(mw, MainWindow) and hasattr(mw, "survey_heatmap_tab"):
            mw.survey_heatmap_tab.refresh_surveys()
        if isinstance(mw, MainWindow) and hasattr(mw, "survey_compare_tab"):
            mw.survey_compare_tab.refresh_surveys()

    def _acquisition_blocks_survey_delete(self) -> bool:
        if self._walk_active or self._runtime.survey_walk_live:
            return True
        if self._runtime.survey_point_capture_active() or self._runtime.survey_band_scan_pending:
            return True
        if self._busy_fn and self._busy_fn():
            return True
        return False

    def _delete_survey(self) -> None:
        if not self._survey:
            QMessageBox.information(
                self,
                "Delete survey",
                "Select a survey to delete. Use map Delete for individual markers.",
            )
            return
        if self._acquisition_blocks_survey_delete():
            QMessageBox.information(
                self,
                "Delete survey",
                "Stop acquisition and save before deleting a survey.",
            )
            return
        name = self._survey.name
        ans = QMessageBox.warning(
            self,
            "Delete survey",
            f"Permanently delete survey “{name}” and all stored capture files?\n\n"
            "Session recordings in the Sessions tab are kept.\n"
            "This does not delete individual map markers on another survey.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        sid = self._survey.survey_id
        linked = self._survey.linked_session_id
        if self._recorder:
            detach_recorder_if_survey_session(self._recorder, sid, linked)
        self._walk_active = False
        self._walk_timer.stop()
        self._active_point_id = None
        self.survey_store.delete(sid)
        self.survey_combo.blockSignals(True)
        cidx = self.survey_combo.findData(sid)
        if cidx >= 0:
            self.survey_combo.removeItem(cidx)
        self.survey_combo.blockSignals(False)
        self._survey = None
        self.map.clear_markers()
        self.map.clear_heatmap()
        if self.survey_combo.count() == 0:
            self.status.setText("Survey deleted. Select or create a survey.")
            self.guidance.setText("Select a survey and start measuring.")
            self._sync_walk_ui()
        else:
            self.survey_combo.setCurrentIndex(0)
            self._sync_survey_from_combo()
        mw = self.window()
        from rfatlas.ui.main_window import MainWindow

        if isinstance(mw, MainWindow):
            mw.survey_heatmap_tab.refresh_surveys()
            if hasattr(mw, "survey_compare_tab"):
                mw.survey_compare_tab.refresh_surveys()

    def _floor(self):
        if not self._plan_doc or not self._survey:
            return None
        return self._plan_doc.active_floor(self._survey.floor_id)

    def _generate_grid(self) -> None:
        if not self._survey or not self._plan_doc:
            QMessageBox.information(self, "Grid", "Create or open a survey first.")
            return
        fl = self._floor()
        if not fl:
            return
        room_ids = self._selected_room_ids() or self._survey.room_ids
        pts = generate_grid_points(
            fl,
            room_ids=room_ids,
            spacing_m=self.spacing_spin.value(),
        )
        self._survey.points = pts
        self._survey.room_ids = room_ids
        nxt = next_pending_point(pts)
        self._survey.current_point_id = nxt.point_id if nxt else None
        self._select_active_point(self._survey.current_point_id)
        self._refresh_map()
        self._save_survey()
        self.status.setText(f"Generated {len(pts)} survey points.")
        self._update_guidance()

    def _start_survey(self) -> None:
        if not self._survey:
            return
        if self._is_guided() and not self._survey.points:
            self._generate_grid()
        if self._is_walk():
            if not self._walk_markers():
                QMessageBox.information(
                    self,
                    "Walk survey",
                    "Tap your starting position on the map first.",
                )
                return
        elif self._is_manual() and not self._survey.points:
            pass
        self._survey.status = SurveyStatus.IN_PROGRESS.value
        self._survey.survey_mode = str(self.mode_combo.currentData())
        self._survey.profile_config = self._profile_config()
        if self._recorder:
            ensure_survey_recording(self._recorder, self._survey)
        nxt = next_pending_point(self._survey.points)
        if nxt and self._is_guided():
            self._select_active_point(nxt.point_id)
        else:
            self._select_active_point(None)
        self._refresh_map()
        self._sync_progress()
        self._save_survey()
        if self._is_guided():
            self.status.setText("Follow the instructions below, stand at the marker, confirm, then capture.")
        elif self._is_walk():
            self.status.setText("Ready to walk — start continuous capture when positioned.")
        else:
            self.status.setText("Add point tool to place markers; Capture when ready.")
        self._update_guidance()

    def _pause_survey(self) -> None:
        if self._survey:
            self._survey.status = SurveyStatus.PAUSED.value
            self._finalize_stationary_recording()
            self._save_survey()

    def _on_map_empty(self, x_m: float, y_m: float) -> None:
        if not self._survey:
            return
        self.map.set_map_tool(SELECT)
        self._select_for_review(None)
        if self._is_walk():
            self._survey.user_position = {"x_m": x_m, "y_m": y_m}
            self.map.set_user_position(x_m, y_m)
            self.status.setText("Pin set. Use Mark position or arm Place walk marker.")

    def _on_map_add(self, x_m: float, y_m: float) -> None:
        if not self._survey:
            return
        if self._busy_fn and self._busy_fn():
            QMessageBox.information(self, "Survey", "Wait for the current capture to finish.")
            return
        if self._is_walk():
            if not self.chk_walk_place.isChecked():
                QMessageBox.information(
                    self,
                    "Walk",
                    "Enable “Place walk marker on map” or use Mark position at the blue pin.",
                )
                self.map.set_map_tool(SELECT)
                return
            self._walk_place_marker(x_m, y_m, first=not self._walk_markers())
            self.chk_walk_place.setChecked(False)
            self.map.set_map_tool(SELECT)
            return
        if not self._placement_allowed():
            QMessageBox.information(self, "Survey", "Start the survey before adding points.")
            self.map.set_map_tool(SELECT)
            return
        self._place_marker_at(x_m, y_m)

    def _placement_allowed(self) -> bool:
        assert self._survey
        status = self._survey.status
        if status == SurveyStatus.IN_PROGRESS.value:
            return True
        idle = status in (SurveyStatus.DRAFT.value, SurveyStatus.PAUSED.value)
        if idle and (self._is_walk() or self._is_manual()):
            return True
        return False

    def _point_click(self, point_id: str) -> None:
        if not self._survey:
            return
        pt = self._point(point_id)
        if not pt or pt.point_kind == PointKind.WALK_STREAM.value:
            return
        self.map.set_map_tool(SELECT)
        if self._is_guided() and pt.status == PointStatus.PENDING.value:
            self._select_active_point(point_id)
        else:
            self._select_for_review(point_id)
            if self._is_manual() or pt.status != PointStatus.PENDING.value:
                self._active_point_id = point_id
                if self._survey:
                    self._survey.current_point_id = point_id
        self._show_point_review(pt)

    def _select_for_review(self, point_id: str | None) -> None:
        self._active_point_id = point_id
        if self._survey and not self._is_guided():
            self._survey.current_point_id = point_id
        self.map.set_highlight(point_id)
        if not point_id:
            self.review.setText("")
            self._position_confirmed = False

    def _show_point_review(self, pt: SurveyPoint) -> None:
        if pt.status == PointStatus.COMPLETED.value or pt.captures:
            lines: list[str] = []
            for c in pt.captures:
                summary = f"{c.engine} path {c.path} — {c.status} @ {c.ts}"
                if c.payload_relpath and self._survey:
                    try:
                        payload = load_capture_payload(self._survey.survey_id, c.payload_relpath)
                        eng = payload.get("engine", c.engine)
                        extra = ""
                        if eng == SURVEY_BAND_SCAN:
                            bands = payload.get("bands") or {}
                            extra = f" | bands: {', '.join(sorted(bands))}"
                        elif eng == "rf_psd":
                            extra = (
                                f" | {payload.get('band')} ch {payload.get('channel')}"
                                f" @ {payload.get('centre_mhz')} MHz"
                            )
                        summary += extra
                    except OSError:
                        summary += " | (payload missing)"
                lines.append(summary)
            self.review.setText("\n".join(lines) or "No captures recorded.")
        else:
            self.review.setText(f"Point {pt.label} — {pt.status}")

    def _confirm_position(self) -> None:
        if not self._survey or not self._active_point_id:
            QMessageBox.information(self, "Position", "Select a survey point first.")
            return
        pt = self._point(self._active_point_id)
        if not pt:
            return
        pt.user_confirmed_position = True
        self._position_confirmed = True
        self.map.refresh_point(pt)
        self._update_guidance()
        self.status.setText("Position confirmed on the plan. Tap “Capture measurement”.")

    def _capture_position(self) -> None:
        if not self._survey or not self._active_point_id:
            return
        if not self._position_confirmed:
            QMessageBox.warning(self, "Capture", "Confirm your physical position before capturing.")
            return
        if self._busy_fn and self._busy_fn():
            QMessageBox.information(self, "Capture", "Hardware is busy.")
            return
        pt = self._point(self._active_point_id)
        if not pt:
            return
        self._persist_acquisition_settings()
        prof = self._survey.profile
        if prof == "advanced":
            cfg = dict(self._survey.profile_config)
            cfg["environment"] = cfg.get("environment_adv", False)
            steps = steps_for_profile("advanced", cfg)
        else:
            steps = steps_for_profile(prof, self._survey.profile_config)
        steps = self._remaining_steps_for_point(pt, steps)
        if not steps:
            QMessageBox.information(
                self,
                "Capture",
                "Selected measurements are already recorded for this point.",
            )
            return
        self._begin_point_capture(pt, steps)

    def _capture_environment_only(self) -> None:
        if not self._survey or not self._active_point_id:
            QMessageBox.information(self, "Capture", "Select a survey point first.")
            return
        if not self._position_confirmed:
            QMessageBox.warning(self, "Capture", "Confirm your physical position before capturing.")
            return
        if self._busy_fn and self._busy_fn():
            QMessageBox.information(self, "Capture", "Hardware is busy.")
            return
        pt = self._point(self._active_point_id)
        if not pt:
            return
        env_cfg = self._environment_channel_config()
        self._begin_point_capture(
            pt,
            environment_only_steps(
                band=str(env_cfg["band"]),
                channel=int(env_cfg["channel"]),
            ),
        )

    def _begin_point_capture(self, pt: SurveyPoint, steps: list[CaptureStep]) -> None:
        assert self._survey
        pt.status = PointStatus.ACQUIRING.value
        self.map.refresh_point(pt)
        if self._recorder:
            ensure_survey_recording(self._recorder, self._survey)
            self._recorder.set_context(
                survey_id=self._survey.survey_id,
                survey_point_id=pt.point_id,
            )
        self._last_recording_ids = (None, None)
        self._capture_steps = steps
        self._capture_step_index = 0
        self._capture_cancel_requested = False
        self._survey.status = SurveyStatus.IN_PROGRESS.value
        self._run_next_capture_step()

    def _run_next_capture_step(self) -> None:
        if not self._acquire_fn:
            self.on_acquisition_result({"engine": "rf_psd"}, error="Acquisition not available")
            return
        if self._capture_step_index >= len(self._capture_steps):
            return
        step = self._capture_steps[self._capture_step_index]
        self.status.setText(f"Capturing: {step.label or step.engine}…")
        if self._recorder and self._survey and self._active_point_id:
            self._recorder.set_context(
                survey_id=self._survey.survey_id,
                survey_point_id=self._active_point_id,
            )
        ok = self._acquire_fn(step)
        if not ok:
            if self._busy_fn and self._busy_fn():
                QTimer.singleShot(40, self._run_next_capture_step)
                return
            self.on_acquisition_result({"engine": step.engine}, error="Could not start acquisition")

    def _cancel_capture(self) -> None:
        self._capture_cancel_requested = True
        if self._cancel_fn:
            self._cancel_fn()
        self.status.setText("Cancelling capture…")

    def _finish_capture_ui(self) -> None:
        self._capture_steps = []
        self._capture_step_index = 0
        self._position_confirmed = False

    def _advance_to_next_point(self) -> None:
        assert self._survey
        if self._is_manual():
            self._select_active_point(None)
            self._survey.user_position = None
            self._refresh_map()
            self._sync_progress()
            return
        nxt = next_pending_point(self._survey.points)
        self._select_active_point(nxt.point_id if nxt else None)
        self._refresh_map()
        self._sync_progress()

    def _point(self, point_id: str) -> SurveyPoint | None:
        if not self._survey:
            return None
        return next((p for p in self._survey.points if p.point_id == point_id), None)

    def _add_point_here(self) -> None:
        if not self._survey or not self._survey.user_position:
            QMessageBox.information(self, "Point", "Click the map for a location first.")
            return
        fl = self._floor()
        x = float(self._survey.user_position["x_m"])
        y = float(self._survey.user_position["y_m"])
        room_id = ""
        if fl:
            for room in fl.rooms:
                if point_in_room(room, Point2D(x, y)):
                    room_id = room.room_id
                    break
        pt = SurveyPoint(
            point_id=new_id("sp"),
            floor_id=self._survey.floor_id,
            room_id=room_id,
            x_m=x,
            y_m=y,
            label=f"M{len(self._survey.points) + 1}",
        )
        self._survey.points.append(pt)
        self._active_point_id = pt.point_id
        self._refresh_map()
        self._save_survey()

    def _delete_point(self) -> None:
        if not self._survey or not self._active_point_id:
            return
        pt = self._point(self._active_point_id)
        if not pt:
            return
        if pt.point_kind in (PointKind.WALK_STREAM.value,):
            QMessageBox.information(self, "Delete", "This marker cannot be removed.")
            return
        if self._walk_active and pt.point_kind == PointKind.WALK_MARKER.value:
            QMessageBox.information(self, "Delete", "Stop the walk before deleting markers.")
            return
        if pt.captures:
            ans = QMessageBox.warning(
                self,
                "Delete recorded measurements?",
                f"“{pt.label}” has {len(pt.captures)} saved measurement(s). "
                "Delete the point and its survey captures?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        idx = next(
            i for i, p in enumerate(self._survey.points) if p.point_id == pt.point_id
        )
        self._push_undo(_MarkerUndo("delete", copy.deepcopy(pt), idx))
        self._survey.points.pop(idx)
        self._select_for_review(None)
        if self._is_guided():
            nxt = next_pending_point(self._survey.points)
            self._select_active_point(nxt.point_id if nxt else None)
        self._refresh_map()
        self._save_survey()

    def _sync_progress(self) -> None:
        if not self._survey or not self._survey.points:
            self.progress.setValue(0)
            self.progress_label.setText("0 / 0 (0%)")
            return
        total = len(self._survey.points)
        done = sum(1 for p in self._survey.points if p.status == PointStatus.COMPLETED.value)
        failed = sum(1 for p in self._survey.points if p.status == PointStatus.FAILED.value)
        partial = sum(1 for p in self._survey.points if p.status == PointStatus.PARTIAL.value)
        pct = int(round(100.0 * done / total)) if total else 0
        self.progress.setMaximum(total)
        self.progress.setValue(done)
        fail_note = f", {failed} failed" if failed else ""
        partial_note = f", {partial} partial" if partial else ""
        self.progress_label.setText(f"{done} / {total} ({pct}%){fail_note}{partial_note}")

    def recover_interrupted(self) -> list[str]:
        names = []
        for doc in self.survey_store.find_interrupted():
            names.append(doc.name)
        return names

    def _is_guided(self) -> bool:
        return str(self.mode_combo.currentData()) == SurveyMode.GUIDED_GRID.value

    def _is_manual(self) -> bool:
        return str(self.mode_combo.currentData()) == SurveyMode.MANUAL.value

    def _is_walk(self) -> bool:
        return str(self.mode_combo.currentData()) == SurveyMode.CONTINUOUS_WALK.value

    def _apply_mode_ui(self) -> None:
        guided = self._is_guided()
        manual = self._is_manual()
        walk = self._is_walk()
        self.guided_bar.setVisible(guided)
        self.manual_bar.setVisible(manual)
        self.walk_bar.setVisible(walk)
        self.progress.setVisible(guided)
        self.progress_label.setVisible(guided)
        self.walk_stats.setVisible(walk)
        if walk:
            idx = self.profile_combo.findText("Quick")
            if idx >= 0:
                self.profile_combo.setCurrentIndex(idx)
            self.profile_combo.setEnabled(False)
        else:
            self.profile_combo.setEnabled(True)
        if self._survey:
            self._survey.survey_mode = str(self.mode_combo.currentData())
        self._update_guidance()
        self._sync_walk_ui()
        self.map.stabilize_room_appearance()

    def _sync_walk_ui(self) -> None:
        has_survey = self._survey is not None
        active = self._walk_active
        foreign_busy = False
        if not active and not self._runtime.survey_walk_live:
            if self._busy_fn is not None:
                foreign_busy = self._busy_fn()
            elif self._runtime.hardware_busy():
                foreign_busy = True
        hardware_ready = bool(getattr(self._runtime, "hardware_available", True))
        self.btn_walk_start.setEnabled(
            hardware_ready and has_survey and not active and not foreign_busy
        )
        self.btn_walk_stop.setEnabled(active)
        self.btn_walk_mark.setEnabled(has_survey and (active or not foreign_busy))
        self.chk_walk_place.setEnabled(has_survey and (active or not foreign_busy))

    def _room_for_point(self, pt: SurveyPoint):
        fl = self._floor()
        if not fl or not pt.room_id:
            return None, "Floor"
        for room in fl.rooms:
            if room.room_id == pt.room_id:
                return room, room.name or "Room"
        return None, "Floor"

    def _reference_point_xy(self) -> Point2D | None:
        if not self._survey or not self._last_completed_point_id:
            return None
        pt = self._point(self._last_completed_point_id)
        if pt and pt.status == PointStatus.COMPLETED.value:
            return Point2D(pt.x_m, pt.y_m)
        return None

    def _find_last_completed_id(self) -> str | None:
        if not self._survey:
            return None
        for pt in reversed(self._survey.points):
            if pt.status == PointStatus.COMPLETED.value:
                return pt.point_id
        return None

    def _select_active_point(self, point_id: str | None) -> None:
        if point_id != self._active_point_id:
            self._position_confirmed = False
            if self._active_point_id and self._survey:
                prev = self._point(self._active_point_id)
                if prev and prev.status == PointStatus.PENDING.value:
                    prev.user_confirmed_position = False
                    self.map.refresh_point(prev)
        self._active_point_id = point_id
        if self._survey:
            self._survey.current_point_id = point_id
        self.map.set_highlight(point_id)
        self._refresh_guides()
        self._update_guidance()
        if point_id:
            pt = self._point(point_id)
            if pt:
                self._show_point_review(pt)

    def _refresh_guides(self) -> None:
        if not self._is_guided() or not self._survey or not self._active_point_id:
            self.map.show_guides(None, 0.0, 0.0, enabled=False)
            return
        pt = self._point(self._active_point_id)
        if not pt:
            self.map.show_guides(None, 0.0, 0.0, enabled=False)
            return
        room, _ = self._room_for_point(pt)
        self.map.show_guides(room, pt.x_m, pt.y_m, enabled=True)

    def _refresh_map(self, *, fit: bool = False) -> None:
        if self._survey:
            self.map.sync_survey_points(self._survey)
            self._refresh_guides()
        if fit:
            self.map.fit_to_plan()

    def _update_guidance(self) -> None:
        if not self._survey:
            self.guidance.setText("Select or create a survey.")
            return
        if self._is_manual():
            self.guidance.setText(
                "Select markers to review. Add point tool places markers; Capture runs only when you press Capture."
            )
            return
        if self._is_walk():
            n = len(self._walk_markers())
            if self._walk_active:
                self.guidance.setText(
                    f"Capturing — tap the map for your pin, then Mark position ({n} position(s) so far)."
                )
            else:
                self.guidance.setText(
                    "Start capture, move through the space, tap the map and Mark position as you go, then Stop and save."
                )
            return
        pt = self._point(self._active_point_id) if self._active_point_id else None
        if not pt:
            self.guidance.setText("Generate grid → Start survey.")
            return
        room, room_name = self._room_for_point(pt)
        guide = build_point_guidance(
            room=room,
            room_name=room_name,
            point_label=pt.label or "Point",
            x_m=pt.x_m,
            y_m=pt.y_m,
            reference=self._reference_point_xy(),
        )
        self.guidance.setText(guide.short_summary())

    def _on_walk_place_toggled(self, armed: bool) -> None:
        if armed:
            self.map.set_map_tool(ADD_POINT)
        else:
            self.map.set_map_tool(SELECT)

    def _place_marker_at(self, x_m: float, y_m: float) -> None:
        assert self._survey
        fl = self._floor()
        room_id = ""
        if fl:
            for room in fl.rooms:
                if point_in_room(room, Point2D(x_m, y_m)):
                    room_id = room.room_id
                    break
        if self._is_manual():
            label = self.manual_name.currentText().strip() or f"M{len(self._survey.points) + 1}"
            kind = PointKind.MANUAL.value
            status = PointStatus.PENDING.value
        else:
            label = f"P{len([p for p in self._survey.points if p.point_kind == PointKind.GRID.value]) + 1}"
            kind = PointKind.GRID.value
            status = PointStatus.PENDING.value
        pt = SurveyPoint(
            point_id=new_id("sp"),
            floor_id=self._survey.floor_id,
            room_id=room_id,
            x_m=x_m,
            y_m=y_m,
            label=label,
            status=status,
            point_kind=kind,
            user_confirmed_position=True,
        )
        idx = len(self._survey.points)
        self._survey.points.append(pt)
        self._push_undo(_MarkerUndo("add", copy.deepcopy(pt), idx))
        self.map.set_map_tool(SELECT)
        if self._is_guided():
            self._select_active_point(pt.point_id)
        else:
            self._select_for_review(pt.point_id)
            self._position_confirmed = True
        self._show_point_review(pt)
        self._refresh_map()
        self._save_survey()
        self._sync_progress()

    def _push_undo(self, entry: _MarkerUndo) -> None:
        self._undo_stack.append(entry)
        if len(self._undo_stack) > 40:
            self._undo_stack.pop(0)

    def _undo_marker(self) -> None:
        if not self._survey or not self._undo_stack:
            return
        op = self._undo_stack.pop()
        if op.action == "add":
            self._survey.points = [
                p for p in self._survey.points if p.point_id != op.point.point_id
            ]
        elif op.action == "delete":
            if not any(p.point_id == op.point.point_id for p in self._survey.points):
                insert_at = min(max(op.index, 0), len(self._survey.points))
                self._survey.points.insert(insert_at, op.point)
        self._select_for_review(None)
        self._refresh_map()
        self._save_survey()
        self._sync_progress()

    def _clear_points(self) -> None:
        if not self._survey:
            return
        protected = [
            p
            for p in self._survey.points
            if p.captures
            or p.point_kind == PointKind.WALK_STREAM.value
        ]
        removable = [
            p
            for p in self._survey.points
            if p not in protected
        ]
        if not removable:
            QMessageBox.information(
                self,
                "Clear points",
                "No empty markers to remove. Points with recordings are protected.",
            )
            return
        msg = f"Remove {len(removable)} marker(s) that have no recordings?"
        if protected:
            msg += f" {len(protected)} marker(s) with data will be kept."
        if (
            QMessageBox.question(self, "Clear points", msg)
            != QMessageBox.StandardButton.Yes
        ):
            return
        remove_ids = {p.point_id for p in removable}
        for pt in reversed(removable):
            idx = next(
                i for i, p in enumerate(self._survey.points) if p.point_id == pt.point_id
            )
            self._push_undo(_MarkerUndo("delete", copy.deepcopy(pt), idx))
        self._survey.points = [
            p for p in self._survey.points if p.point_id not in remove_ids
        ]
        self._select_for_review(None)
        self._refresh_map()
        self._save_survey()
        self._sync_progress()

    def _walk_markers(self) -> list[SurveyPoint]:
        if not self._survey:
            return []
        return [
            p
            for p in self._survey.points
            if p.point_kind == PointKind.WALK_MARKER.value
        ]

    def _walk_position_markers(self) -> list[PositionMarker]:
        return [
            PositionMarker.from_point(p.point_id, p.x_m, p.y_m, p.marked_at or "")
            for p in self._walk_markers()
            if p.marked_at
        ]

    def _ensure_walk_stream(self) -> SurveyPoint:
        assert self._survey
        if self._walk_stream_point_id:
            pt = self._point(self._walk_stream_point_id)
            if pt:
                return pt
        pt = SurveyPoint(
            point_id=new_id("sp"),
            floor_id=self._survey.floor_id,
            room_id=self._walk_room_id() or "",
            x_m=0.0,
            y_m=0.0,
            label="Walk captures",
            status=PointStatus.COMPLETED.value,
            point_kind=PointKind.WALK_STREAM.value,
        )
        self._survey.points.append(pt)
        self._walk_stream_point_id = pt.point_id
        return pt

    def _walk_room_id(self) -> str | None:
        ids = self._selected_room_ids()
        if ids:
            return ids[0]
        return self._survey.room_ids[0] if self._survey and self._survey.room_ids else None

    def _walk_place_marker(self, x_m: float, y_m: float, *, first: bool = False) -> None:
        assert self._survey
        fl = self._floor()
        room_id = self._walk_room_id() or ""
        if fl and room_id:
            room = next((r for r in fl.rooms if r.room_id == room_id), None)
            if room and not point_in_room(room, Point2D(x_m, y_m)):
                QMessageBox.warning(self, "Walk", "Stay inside the selected room on the plan.")
                return
        elif fl:
            for r in fl.rooms:
                if point_in_room(r, Point2D(x_m, y_m)):
                    room_id = r.room_id
                    break
        n = len(self._walk_markers()) + 1
        ts = datetime.now(timezone.utc).isoformat()
        pt = SurveyPoint(
            point_id=new_id("sp"),
            floor_id=self._survey.floor_id,
            room_id=room_id,
            x_m=x_m,
            y_m=y_m,
            label="Start" if first else f"Mark {n}",
            status=PointStatus.COMPLETED.value,
            point_kind=PointKind.WALK_MARKER.value,
            marked_at=ts,
            user_confirmed_position=True,
        )
        idx = len(self._survey.points)
        self._survey.points.append(pt)
        self._push_undo(_MarkerUndo("add", copy.deepcopy(pt), idx))
        self._survey.user_position = {"x_m": x_m, "y_m": y_m}
        self._ensure_walk_stream()
        if not self._survey.room_ids and room_id:
            self._survey.room_ids = [room_id]
        self.map.set_user_position(x_m, y_m)
        self._refresh_map()
        self._save_survey()
        self._update_guidance()

    def _walk_mark_position(self) -> None:
        if not self._survey or not self._survey.user_position:
            QMessageBox.information(self, "Walk", "Tap the map at your current location.")
            return
        x = float(self._survey.user_position["x_m"])
        y = float(self._survey.user_position["y_m"])
        self._walk_place_marker(x, y, first=False)

    def _start_walk_capture(self) -> None:
        if not self._survey:
            return
        if self._walk_active:
            return
        if self._busy_fn and self._busy_fn():
            QMessageBox.information(self, "Walk", "Hardware is busy with another acquisition.")
            return
        if self._recorder:
            ensure_survey_recording(self._recorder, self._survey)
        self._survey.status = SurveyStatus.IN_PROGRESS.value
        self._survey.profile_config = self._profile_config()
        self._ensure_walk_stream()
        step = CaptureStep(
            engine="rf_psd",
            path=0,
            config={
                "band": self._profile_config().get("band"),
                "channel": self._profile_config().get("channel"),
            },
        )
        if not self._walk_start_fn or not self._walk_start_fn(step):
            QMessageBox.warning(self, "Walk", "Could not start live capture.")
            return
        self._walk_active = True
        self._walk_started_mono = time.monotonic()
        self._walk_timer.start()
        self._save_survey()
        self._sync_walk_ui()
        self._update_guidance()
        self.status.setText("Continuous RF capture running…")

    def _stop_walk_capture(self) -> None:
        if not self._walk_active:
            return
        if self._walk_stop_fn:
            self._walk_stop_fn()
        else:
            self.on_walk_acquisition_ended(save=True)

    def on_walk_rf_capture(self, result: dict[str, Any]) -> None:
        if not self._survey or not self._walk_active:
            return
        stream = self._ensure_walk_stream()
        ts = datetime.now(timezone.utc).isoformat()
        pos = assign_position(self._walk_position_markers(), ts)
        cfg = dict(pos)
        cap_id = new_id("cap")
        rel_path = ""
        try:
            payload = {**result, "survey_walk": True, "position": cfg}
            rel_path = save_capture_payload(self._survey.survey_id, cap_id, payload)
        except OSError:
            rel_path = ""
        sid, mid = self._last_recording_ids
        rec = CaptureRecord(
            capture_id=cap_id,
            engine="rf_psd",
            path=int(result.get("path", 0)),
            band=str(result.get("band", "")),
            channel=str(result.get("channel", "")),
            ts=ts,
            status="completed",
            session_id=sid,
            measurement_id=mid,
            payload_relpath=rel_path,
            config=cfg,
        )
        stream.captures.append(rec)
        self._sync_progress_walk()
        if len(stream.captures) % 5 == 0:
            self._save_survey()

    def _sync_progress_walk(self) -> None:
        if not self._survey:
            return
        stream = self._point(self._walk_stream_point_id) if self._walk_stream_point_id else None
        n_cap = len(stream.captures) if stream else 0
        n_marks = len(self._walk_markers())
        elapsed = ""
        if self._walk_active and self._walk_started_mono is not None:
            secs = int(time.monotonic() - self._walk_started_mono)
            mins, sec = divmod(secs, 60)
            elapsed = f"{mins}:{sec:02d} · "
        self.walk_stats.setText(f"{elapsed}{n_cap} measurements · {n_marks} positions")