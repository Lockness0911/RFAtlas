"""Phase 044.9 GUI corrections for connection diagnostics and heatmap labels."""

from __future__ import annotations

import hashlib
import shutil
import time
from pathlib import Path
from unittest import mock

import numpy as np

from rfatlas.connection.models import MODE_COMBINED
from rfatlas.hardware.radio import plan_from_key
from rfatlas.testing.gui_harness import GuiTestCase


USER_ROOT = Path(__file__).resolve().parents[2]
SURVEY_ID = "survey_c0c1297240f8"
SESSION_ID = "session_20261228_023109_dc6f2983"
PLAN_ID = "floorplan_01a59daac9b7"
TABS = [
    "RF Spectrum",
    "Baseband Spectrum",
    "Logic Analyser",
    "Environment",
    "Sessions",
    "Floor Plan",
    "Site Survey",
    "Survey Heatmap",
    "Survey Compare",
    "Connection Diagnostics",
]


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Phase0449GuiTests(GuiTestCase):
    def setUp(self):
        super().setUp()
        self._orig = {}
        survey = USER_ROOT / "Data" / "Surveys" / SURVEY_ID / "survey.json"
        if survey.is_file():
            self._orig["survey"] = _digest(survey)
            self._orig["plan"] = _digest(USER_ROOT / "Data" / "FloorPlans" / PLAN_ID / "plan.json")
            self._orig["manifest"] = _digest(USER_ROOT / "Data" / "Sessions" / SESSION_ID / "manifest.json")
        self.addCleanup(self._untouched)

    def _untouched(self) -> None:
        if not self._orig:
            return
        self.assertEqual(self._orig["survey"], _digest(USER_ROOT / "Data" / "Surveys" / SURVEY_ID / "survey.json"))
        self.assertEqual(self._orig["plan"], _digest(USER_ROOT / "Data" / "FloorPlans" / PLAN_ID / "plan.json"))
        self.assertEqual(self._orig["manifest"], _digest(USER_ROOT / "Data" / "Sessions" / SESSION_ID / "manifest.json"))

    def test_existing_tabs_open(self):
        self.harness.launch_main_window()
        for title in TABS:
            widget = self.harness.select_tab(title)
            self.assertIsNotNone(widget)
            self.harness.pump(50)
        self.harness.screenshot("0449_tabs_connection")

    def test_combined_rf_status_export_and_heatmap(self):
        window = self.harness.launch_main_window()
        tab = self.harness.select_tab("Connection Diagnostics")
        plan = plan_from_key("5ghz", 36)
        window.controller.verified_channel = plan
        window.controller.set_rf_channel = mock.Mock()

        def capture(engine, path=0):
            if engine == "environment":
                time.sleep(0.05)
                return {
                    "engine": "environment",
                    "noise_dbm": np.int64(-93),
                    "cca_primary": np.int64(2),
                    "idle_percent": np.int64(98),
                    "nhm_percent": np.int64(2),
                    "raw": "nhm",
                    "channel_context": "recorded",
                }
            power = np.linspace(60.66, 78.31, 320, dtype=np.float64)
            power[160] = 90.36
            time.sleep(0.04)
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
        deadline = time.monotonic() + 4.5
        while time.monotonic() < deadline and tab.monitor.stats.get("rf_persisted", 0) < 2:
            self.harness.pump(100)
        self.harness.pump(300)
        self.assertGreaterEqual(tab.monitor.stats.get("rf_success", 0), 2)
        self.assertIn("PSD acquired", tab.rf_status_label.text())
        self.assertIn("centre-bin excluded", tab.rf_status_label.text())
        xs, ys = tab.rf_curve.getData()
        self.assertGreaterEqual(len(xs), 2)
        self.assertTrue(all(value < 85 for value in ys if value == value))
        self.harness.screenshot("0449_combined_rf")
        session_id = tab.monitor.session_id
        self.harness.click(tab.btn_stop, wait_ms=200)
        html_path = Path(self.harness.rfatlas_root) / "0449.html"
        from rfatlas.connection.reports import export_html, export_json, export_rf_csv

        export_html(session_id, html_path)
        export_json(session_id, html_path.with_suffix(".json"))
        export_rf_csv(session_id, Path(self.harness.rfatlas_root) / "0449_rf.csv")
        html = html_path.read_text(encoding="utf-8")
        self.assertNotIn("without raw PSD bins", html)
        self.assertIn("complete", html)
        rf_csv = (Path(self.harness.rfatlas_root) / "0449_rf.csv").read_text(encoding="utf-8")
        self.assertIn("90.36", rf_csv)

    def test_baseline_heatmap_onscreen_labels(self):
        survey_path = USER_ROOT / "Data" / "Surveys" / SURVEY_ID / "survey.json"
        if not survey_path.is_file():
            self.skipTest("Baseline 01 not present")
        root = self.harness.rfatlas_root
        shutil.copytree(USER_ROOT / "Data" / "Surveys" / SURVEY_ID, root / "Data" / "Surveys" / SURVEY_ID)
        shutil.copytree(USER_ROOT / "Data" / "Sessions" / SESSION_ID, root / "Data" / "Sessions" / SESSION_ID)
        shutil.copytree(USER_ROOT / "Data" / "FloorPlans" / PLAN_ID, root / "Data" / "FloorPlans" / PLAN_ID)
        window = self.harness.launch_main_window()
        self.harness.select_tab("Survey Heatmap")
        tab = window.survey_heatmap_tab
        self.harness.pump(80)
        idx = tab.survey_combo.findData(SURVEY_ID)
        self.assertGreaterEqual(idx, 0)
        tab.survey_combo.setCurrentIndex(idx)
        tab._render()
        self.harness.pump(200)
        self.harness.screenshot("0449_heatmap")
        image = tab.map.render_export_image()
        self.assertGreater(image.height(), image.width())
