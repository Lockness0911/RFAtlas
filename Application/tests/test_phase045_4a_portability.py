"""Focused Phase 045.4a responsiveness, cadence and archive portability tests."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from rfatlas.connection.mock import MockConnectionBackend
from rfatlas.connection.models import MODE_CONNECTION, ConnectionConfig, ConnectionSample
from rfatlas.connection.monitor import ConnectionMonitor
from rfatlas.connection.store import ConnectionStore
from rfatlas.floorplans.store import FloorPlanStore
from rfatlas.sessions.paths import measurements_dir
from rfatlas.sessions.recorder import SessionRecorder
from rfatlas.sessions.store import SessionStore
from rfatlas.surveys.models import FloorPlanSnapshot, SurveyDocument, new_survey_id
from rfatlas.surveys.persistence import captures_dir
from rfatlas.surveys.store import SurveyStore
from rfatlas.ui.connection_tab import ConnectionDiagnosticsTab
from rfatlas.ui.floor_plan.tab import FloorPlanTab
from rfatlas.ui.sessions_tab import SessionsTab
from rfatlas.ui.site_survey.tab import SiteSurveyTab


def _app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def _utc() -> str:
    return datetime.now(timezone.utc).isoformat()


class ResponsivenessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _app()

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_resp_"))
        self._env = mock.patch.dict(
            os.environ,
            {"RFATLAS_ROOT": str(self._root), "RFATLAS_CONNECTION_PLATFORM": "mock"},
        )
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(lambda: __import__("shutil").rmtree(self._root, ignore_errors=True))

    def test_start_does_not_block_on_adapter_discovery(self):
        tab = ConnectionDiagnosticsTab()
        try:
            started = time.monotonic()
            tab.start_monitoring()
            elapsed = time.monotonic() - started
            self.assertTrue(tab.monitor.running)
            self.assertLess(elapsed, 0.5)
            tab.monitor.stop()
        finally:
            tab.shutdown()
            tab.close()

    def test_refresh_adapters_returns_immediately(self):
        tab = ConnectionDiagnosticsTab()
        try:
            started = time.monotonic()
            tab.refresh_adapters()
            elapsed = time.monotonic() - started
            self.assertLess(elapsed, 0.3)
            deadline = time.monotonic() + 3.0
            while tab._adapters_loading and time.monotonic() < deadline:
                QApplication.processEvents()
                time.sleep(0.02)
            self.assertTrue(tab._adapters_loaded)
        finally:
            tab.shutdown()
            tab.close()

    def test_live_pulse_updates_without_timer_delivery(self):
        tab = ConnectionDiagnosticsTab()
        try:
            tab.chk_record.setChecked(False)
            tab.start_monitoring()
            deadline = time.monotonic() + 2.0
            while tab.monitor.stats.get("samples", 0) < 1 and time.monotonic() < deadline:
                QApplication.processEvents()
                time.sleep(0.02)
            QApplication.processEvents()
            self.assertGreaterEqual(tab.monitor.stats.get("samples", 0), 1)
            self.assertGreaterEqual(tab._last_plotted_samples, 1)
            tab.monitor.stop()
        finally:
            tab.shutdown()
            tab.close()


class ArchivePortabilityTests(unittest.TestCase):
    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_port_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(lambda: __import__("shutil").rmtree(self._root, ignore_errors=True))

    def test_floor_plan_round_trip_and_duplicate(self):
        store = FloorPlanStore()
        doc = store.create(title="Portable plan")
        archive = self._root / "plan.zip"
        store.export_archive(doc.plan_id, archive)
        imported = store.import_archive(archive)
        self.assertEqual(imported.title, "Portable plan")
        self.assertNotEqual(imported.plan_id, doc.plan_id)
        again = store.import_archive(archive)
        self.assertNotEqual(again.plan_id, imported.plan_id)

    def test_survey_round_trip_includes_floor_plan_and_captures(self):
        plan = FloorPlanStore().create(title="Survey plan")
        survey = SurveyDocument(
            format_version=1,
            survey_id=new_survey_id(),
            name="Portable survey",
            status="paused",
            profile="quick",
            profile_config={},
            floor_plan=FloorPlanSnapshot(plan_id=plan.plan_id, revision=plan.updated_at, title=plan.title),
            floor_id=plan.floors[0].floor_id,
            room_ids=[],
            grid_spacing_m=1.5,
            created_at=_utc(),
            updated_at=_utc(),
        )
        store = SurveyStore()
        store.create(survey)
        captures = captures_dir(survey.survey_id)
        captures.mkdir(parents=True, exist_ok=True)
        (captures / "cap_test.json").write_text('{"engine":"rf_psd","ok":true}\n', encoding="utf-8")
        archive = self._root / "survey.zip"
        store.export_archive(survey.survey_id, archive)
        imported = store.import_archive(archive)
        self.assertEqual(imported.name, "Portable survey")
        self.assertNotEqual(imported.survey_id, survey.survey_id)
        self.assertNotEqual(imported.floor_plan.plan_id, plan.plan_id)
        imported_capture = captures_dir(imported.survey_id) / "cap_test.json"
        self.assertTrue(imported_capture.is_file())
        self.assertEqual(FloorPlanStore().load(imported.floor_plan.plan_id).title, "Survey plan")

    def test_session_round_trip_preserves_measurements(self):
        store = SessionStore()
        manifest = store.create_session(title="Portable session")
        measurement = {
            "measurement_id": "meas_rf_1",
            "engine": "rf_psd",
            "timestamp_utc": _utc(),
            "payload": {"power": [1.0, 2.0], "channel": 36},
        }
        path = measurements_dir(manifest.session_id) / "meas_rf_1.json"
        path.write_text(json.dumps(measurement) + "\n", encoding="utf-8")
        archive = self._root / "session.zip"
        store.export_session_zip(manifest.session_id, archive)
        imported = store.import_archive(archive)
        self.assertNotEqual(imported.session_id, manifest.session_id)
        loaded = store.load_measurement(imported.session_id, "meas_rf_1")
        self.assertEqual(loaded["engine"], "rf_psd")
        self.assertEqual(loaded["payload"]["channel"], 36)
        self.assertEqual(loaded["timestamp_utc"], measurement["timestamp_utc"])

    def test_connection_round_trip_preserves_samples(self):
        store = ConnectionStore()
        manifest = store.create(
            ConnectionConfig(mode=MODE_CONNECTION, record=True),
            title="Portable connection",
        )
        sample = ConnectionSample(
            utc=_utc(),
            monotonic_s=1.0,
            state="connected",
            ssid="LabNet",
            rssi_dbm=None,
            signal_quality_pct=88.0,
        )
        store.append_sample(manifest["session_id"], sample)
        store.finish(manifest["session_id"])
        archive = self._root / "conn.zip"
        store.export_archive(manifest["session_id"], archive)
        imported = store.import_archive(archive)
        self.assertNotEqual(imported["session_id"], manifest["session_id"])
        samples = store.load_samples(imported["session_id"])
        self.assertEqual(len(samples), 1)
        self.assertEqual(samples[0].ssid, "LabNet")
        self.assertIsNone(samples[0].rssi_dbm)
        self.assertEqual(samples[0].utc, sample.utc)

    def test_unsafe_and_malformed_archives_are_rejected(self):
        store = FloorPlanStore()
        slip = self._root / "slip.zip"
        with zipfile.ZipFile(slip, "w") as zf:
            zf.writestr("../escape/plan.json", "{}")
        with self.assertRaises(ValueError):
            store.import_archive(slip)
        bad = self._root / "bad.zip"
        bad.write_text("not a zip", encoding="utf-8")
        with self.assertRaises(ValueError):
            SessionStore().import_archive(bad)

    def test_ui_exposes_consistent_archive_labels(self):
        _app()
        floor = FloorPlanTab()
        survey = SiteSurveyTab()
        sessions = SessionsTab(SessionRecorder(), playback_callback=lambda *a, **k: None)
        connection = ConnectionDiagnosticsTab()
        try:
            self.assertEqual(floor.btn_export.text(), "Export archive…")
            self.assertEqual(floor.btn_import_archive.text(), "Import archive…")
            self.assertEqual(survey.btn_export_archive.text(), "Export archive…")
            self.assertEqual(survey.btn_import_archive.text(), "Import archive…")
            self.assertEqual(sessions.btn_import_archive.text(), "Import archive…")
            self.assertEqual(connection.btn_export_archive.text(), "Export archive…")
            self.assertEqual(connection.btn_import_archive.text(), "Import archive…")
        finally:
            floor.close()
            survey.close()
            sessions.close()
            connection.shutdown()
            connection.close()


class CadenceSmokeTests(unittest.TestCase):
    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_cadence_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(lambda: __import__("shutil").rmtree(self._root, ignore_errors=True))

    def test_mock_connection_cadence_matches_interval(self):
        monitor = ConnectionMonitor(MockConnectionBackend())
        config = ConnectionConfig(
            mode=MODE_CONNECTION,
            sample_interval_s=0.2,
            probe_interval_s=5.0,
            dns_interval_s=10.0,
            duration_s=1.2,
            record=True,
        )
        started = time.monotonic()
        monitor.start(config)
        self.assertLess(time.monotonic() - started, 0.3)
        deadline = time.monotonic() + 3.0
        while monitor.running and time.monotonic() < deadline:
            time.sleep(0.05)
        monitor.stop()
        samples = ConnectionStore().load_samples(monitor.session_id)
        self.assertGreaterEqual(len(samples), 4)
        gaps = [
            samples[i].monotonic_s - samples[i - 1].monotonic_s
            for i in range(1, len(samples))
        ]
        self.assertTrue(gaps)
        self.assertLess(sum(gaps) / len(gaps), 0.45)


if __name__ == "__main__":
    unittest.main()
