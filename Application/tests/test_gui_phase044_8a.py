"""Phase 044.8a GUI RF graph persistence and session deletion."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from unittest import mock

import numpy as np
from PySide6.QtWidgets import QFileDialog, QMessageBox

from rfatlas.connection.models import MODE_COMBINED
from rfatlas.hardware.radio import plan_from_key
from rfatlas.testing.gui_harness import GuiTestCase


USER_ROOT = Path(__file__).resolve().parents[2]
SURVEY_ID = "survey_c0c1297240f8"
SESSION_ID = "session_20261228_023109_dc6f2983"
PLAN_ID = "floorplan_01a59daac9b7"
FAILED = USER_ROOT / "Data" / "ConnectionDiagnostics" / "conn_20261228_165236_156bc222"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Phase0448aGuiTests(GuiTestCase):
    def setUp(self):
        super().setUp()
        self._orig = {}
        survey = USER_ROOT / "Data" / "Surveys" / SURVEY_ID / "survey.json"
        if survey.is_file():
            self._orig["survey"] = _digest(survey)
            self._orig["plan"] = _digest(USER_ROOT / "Data" / "FloorPlans" / PLAN_ID / "plan.json")
            self._orig["manifest"] = _digest(USER_ROOT / "Data" / "Sessions" / SESSION_ID / "manifest.json")
        if FAILED.is_dir():
            self._orig["failed_rf"] = _digest(FAILED / "rf.jsonl")
        self.addCleanup(self._untouched)

    def _untouched(self) -> None:
        if "survey" in self._orig:
            self.assertEqual(self._orig["survey"], _digest(USER_ROOT / "Data" / "Surveys" / SURVEY_ID / "survey.json"))
            self.assertEqual(self._orig["plan"], _digest(USER_ROOT / "Data" / "FloorPlans" / PLAN_ID / "plan.json"))
            self.assertEqual(self._orig["manifest"], _digest(USER_ROOT / "Data" / "Sessions" / SESSION_ID / "manifest.json"))
        if "failed_rf" in self._orig:
            self.assertEqual(self._orig["failed_rf"], _digest(FAILED / "rf.jsonl"))

    def test_combined_numpy_rf_graph_export_and_delete(self):
        window = self.harness.launch_main_window()
        tab = self.harness.select_tab("Connection Diagnostics")
        plan = plan_from_key("5ghz", 36)
        window.controller.verified_channel = plan
        window.controller.set_rf_channel = mock.Mock()

        def capture(engine, path=0):
            if engine == "environment":
                return {
                    "engine": "environment",
                    "noise_dbm": np.int64(-93),
                    "cca_primary": np.int64(2),
                    "idle_percent": np.int64(98),
                    "nhm_percent": np.int64(2),
                    "raw": "nhm",
                    "channel_context": "recorded",
                }
            power = np.linspace(1.5, 6.5, 320, dtype=np.float64)
            return {
                "engine": "rf_psd",
                "power": power,
                "offset_mhz": (np.arange(320) - 160) * 0.125,
                "bins": 320,
                "path": path,
                "band": "5ghz",
                "channel": 36,
                "verified_band": "5ghz",
                "verified_channel": 36,
                "channel_context": "confirmed",
                "elapsed": 0.2,
                "timing": {"retune_s": 0.0, "measure_s": 0.2, "total_s": 0.2, "verify_s": None},
            }

        window.controller.capture.side_effect = capture
        tab.mode_combo.setCurrentIndex(tab.mode_combo.findData(MODE_COMBINED))
        tab.duration_spin.setValue(3)
        tab.sample_spin.setValue(0.5)
        tab.probe_spin.setValue(0.5)
        tab.rf_spin.setValue(0.5)
        tab.chk_env.setChecked(True)
        self.harness.click(tab.btn_start, wait_ms=200)
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline and tab.monitor.stats.get("rf_persisted", 0) < 2:
            self.harness.pump(100)
        self.harness.pump(300)
        self.assertGreaterEqual(tab.monitor.stats.get("rf_success", 0), 2)
        self.assertGreaterEqual(tab.monitor.stats.get("rf_persisted", 0), 2)
        xs, ys = tab.rf_curve.getData()
        self.assertGreaterEqual(len(xs), 2)
        self.assertTrue(any(value == value for value in ys))
        self.assertIn("PSD peak", tab.rf_status_label.text())
        self.assertIn("saved", tab.rf_status_label.text())
        self.harness.screenshot("0448a_combined_rf", tab)
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline and tab.btn_stop.isEnabled():
            self.harness.pump(100)
        if tab.btn_stop.isEnabled():
            self.harness.click(tab.btn_stop, wait_ms=200)
        tab.refresh_sessions()
        tab.session_combo.setCurrentIndex(0)
        session_id = str(tab.session_combo.currentData())
        tab.load_selected_session()
        rf_path = Path(self.harness.rfatlas_root) / "rf.csv"
        html_path = Path(self.harness.rfatlas_root) / "connection.html"
        csv_path = Path(self.harness.rfatlas_root) / "connection.csv"
        with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(str(rf_path), "CSV")):
            tab.export_selected_rf_csv()
        with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(str(html_path), "HTML")):
            tab.export_selected_html()
        with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(str(csv_path), "CSV")):
            tab.export_selected_csv()
        self.assertTrue(rf_path.is_file())
        self.assertIn("[", rf_path.read_text(encoding="utf-8"))
        self.assertTrue(html_path.is_file())
        self.assertTrue(csv_path.is_file())
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            tab.delete_selected_session()
        self.assertEqual(tab.session_combo.findData(session_id), -1)
        self.assertFalse((Path(self.harness.rfatlas_root) / "Data" / "ConnectionDiagnostics" / session_id).exists())
        xs, _ys = tab.rf_curve.getData()
        self.assertTrue(xs is None or len(xs) == 0)
        self.harness.screenshot("0448a_after_delete", tab)
