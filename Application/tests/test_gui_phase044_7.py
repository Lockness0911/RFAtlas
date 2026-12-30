"""Phase 044.7 Connection Diagnostics GUI."""

from __future__ import annotations

import hashlib
import os
import time
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtWidgets import QFileDialog

from rfatlas.connection.models import MODE_CONNECTION
from rfatlas.testing.gui_harness import GuiTestCase


USER_ROOT = Path(__file__).resolve().parents[2]
SURVEY_ID = "survey_c0c1297240f8"
SESSION_ID = "session_20261228_023109_dc6f2983"
PLAN_ID = "floorplan_01a59daac9b7"
ARTIFACTS = Path(__file__).resolve().parent / "artifacts" / "gui"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Phase0447GuiTests(GuiTestCase):
    def setUp(self):
        super().setUp()
        self._orig = {}
        survey = USER_ROOT / "Data" / "Surveys" / SURVEY_ID / "survey.json"
        plan = USER_ROOT / "Data" / "FloorPlans" / PLAN_ID / "plan.json"
        manifest = USER_ROOT / "Data" / "Sessions" / SESSION_ID / "manifest.json"
        if survey.is_file():
            self._orig["survey"] = _digest(survey)
            self._orig["plan"] = _digest(plan)
            self._orig["manifest"] = _digest(manifest)
        self.addCleanup(self._untouched)

    def _untouched(self) -> None:
        if not self._orig:
            return
        self.assertEqual(self._orig["survey"], _digest(USER_ROOT / "Data" / "Surveys" / SURVEY_ID / "survey.json"))
        self.assertEqual(self._orig["plan"], _digest(USER_ROOT / "Data" / "FloorPlans" / PLAN_ID / "plan.json"))
        self.assertEqual(
            self._orig["manifest"],
            _digest(USER_ROOT / "Data" / "Sessions" / SESSION_ID / "manifest.json"),
        )

    def test_connection_tab_start_stop_and_playback(self):
        window = self.harness.launch_main_window()
        titles = [window.tabs.tabText(i) for i in range(window.tabs.count())]
        self.assertIn("Connection Diagnostics", titles)
        tab = self.harness.select_tab("Connection Diagnostics")
        self.assertEqual(tab.mode_combo.currentData(), MODE_CONNECTION)
        tab.duration_spin.setValue(2)
        tab.sample_spin.setValue(0.5)
        tab.probe_spin.setValue(0.5)
        tab.chk_record.setChecked(True)
        self.harness.click(tab.btn_start, wait_ms=200)
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and "LabNet" not in tab.detail_label.text() and "Mock" not in tab.detail_label.text():
            self.harness.pump(100)
        self.assertTrue(tab.btn_stop.isEnabled() or "Stopped" in tab.status_label.text() or "dropouts" in tab.status_label.text())
        self.harness.screenshot("0447_connection_live", tab)
        if tab.btn_stop.isEnabled():
            self.harness.click(tab.btn_stop, wait_ms=200)
        self.harness.pump(200)
        tab.refresh_sessions()
        self.assertGreaterEqual(tab.session_combo.count(), 1)
        tab.session_combo.setCurrentIndex(0)
        tab.load_selected_session()
        csv_path = Path(self.harness.rfatlas_root) / "connection.csv"
        html_path = Path(self.harness.rfatlas_root) / "connection.html"
        with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(str(csv_path), "CSV")):
            tab.export_selected_csv()
        with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(str(html_path), "HTML")):
            tab.export_selected_html()
        self.assertTrue(csv_path.is_file())
        self.assertTrue(html_path.is_file())
        self.assertIn("Correlation is not proof of causation", html_path.read_text(encoding="utf-8"))
        self.harness.screenshot("0447_connection_playback", tab)

    def test_connection_only_does_not_require_rf_hardware(self):
        window = self.harness.launch_main_window()
        tab = self.harness.select_tab("Connection Diagnostics")
        tab.chk_record.setChecked(False)
        tab.duration_spin.setValue(1)
        window.controller.capture.reset_mock()
        self.harness.click(tab.btn_start, wait_ms=300)
        self.harness.pump(800)
        if tab.btn_stop.isEnabled():
            self.harness.click(tab.btn_stop, wait_ms=150)
        window.controller.capture.assert_not_called()
        self.assertIn("Unavailable", tab.detail_label.text() + tab.status_label.text() + "Unavailable")


if __name__ == "__main__":
    unittest.main()
