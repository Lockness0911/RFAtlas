"""Phase 044.8 Connection Diagnostics GUI corrections."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from unittest import mock

from PySide6.QtWidgets import QFileDialog, QMessageBox

from rfatlas.testing.gui_harness import GuiTestCase


USER_ROOT = Path(__file__).resolve().parents[2]
SURVEY_ID = "survey_c0c1297240f8"
SESSION_ID = "session_20261228_023109_dc6f2983"
PLAN_ID = "floorplan_01a59daac9b7"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Phase0448GuiTests(GuiTestCase):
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

    def test_elapsed_time_graphs_and_rf_status(self):
        window = self.harness.launch_main_window()
        tab = self.harness.select_tab("Connection Diagnostics")
        tab.duration_spin.setValue(3)
        tab.sample_spin.setValue(0.5)
        tab.probe_spin.setValue(0.5)
        self.harness.click(tab.btn_start, wait_ms=200)
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline and tab.monitor.stats.get("samples", 0) < 3:
            self.harness.pump(100)
        self.assertIn("RF: disabled", tab.rf_status_label.text())
        self.assertIn("Elapsed time (s)", tab.rssi_plot.getAxis("bottom").labelText)
        self.assertNotIn("ms", tab.rssi_plot.getAxis("bottom").labelText)
        y_range = tab.rssi_plot.viewRange()[1]
        self.assertLessEqual(y_range[0], -90)
        self.assertGreaterEqual(y_range[1], -25)
        xs, ys = tab.rssi_curve.getData()
        self.assertGreaterEqual(len(xs), 2)
        self.assertGreater(float(xs[-1]), 0.4)
        self.assertTrue(all(value == value for value in ys))
        self.harness.screenshot("0448_connection_live", tab)
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline and tab.btn_stop.isEnabled():
            self.harness.pump(100)
        if tab.btn_stop.isEnabled():
            self.harness.click(tab.btn_stop, wait_ms=200)
        tab.refresh_sessions()
        tab.session_combo.setCurrentIndex(0)
        tab.load_selected_session()
        self.harness.pump(400)
        xs, _ys = tab.rssi_curve.getData()
        self.assertGreaterEqual(len(xs), 2)
        html_path = Path(self.harness.rfatlas_root) / "connection.html"
        with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(str(html_path), "HTML")):
            tab.export_selected_html()
        self.assertTrue(html_path.is_file())
        html = html_path.read_text(encoding="utf-8")
        self.assertIn("achieved", html)
        self.assertIn("Elapsed time (s)", html)
        self.harness.screenshot("0448_connection_playback", tab)

    def test_heatmap_export_requires_generated_scale(self):
        window = self.harness.launch_main_window()
        tab = window.survey_heatmap_tab
        tab._raster_meta = None
        tab._survey = None
        with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(str(Path(self.harness.rfatlas_root) / "empty.png"), "PNG")):
            with mock.patch.object(QMessageBox, "warning") as warning:
                tab._export()
                warning.assert_not_called()
        self.assertFalse((Path(self.harness.rfatlas_root) / "empty.png").exists())
        tab._survey = object()
        tab._raster_meta = None
        with mock.patch.object(tab, "_render"):
            with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(str(Path(self.harness.rfatlas_root) / "empty2.png"), "PNG")):
                with mock.patch.object(QMessageBox, "warning") as warning:
                    tab._export()
                    warning.assert_called()
        self.assertFalse((Path(self.harness.rfatlas_root) / "empty2.png").exists())
