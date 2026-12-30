"""Phase 044.9a GUI corrections."""

from __future__ import annotations

import hashlib
import shutil
import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QComboBox

from rfatlas.connection.models import MODE_COMBINED, ConnectionConfig
from rfatlas.connection.monitor import ConnectionMonitor
from rfatlas.connection.mock import MockConnectionBackend
from rfatlas.testing.gui_harness import GuiTestCase
from rfatlas.ui.floor_plan.scene_items import RoomItem
from rfatlas.ui.popup_guard import close_combo_popups


USER_ROOT = Path(__file__).resolve().parents[2]
SURVEY_ID = "survey_c0c1297240f8"
SESSION_ID = "session_20261228_023109_dc6f2983"
PLAN_ID = "floorplan_01a59daac9b7"
CONN_ID = "conn_20261228_180413_c6092534"
LINKED_ID = "session_20261228_180413_f554d39a"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Phase0449aGuiTests(GuiTestCase):
    def setUp(self):
        super().setUp()
        self._orig = {}
        survey = USER_ROOT / "Data" / "Surveys" / SURVEY_ID / "survey.json"
        if survey.is_file():
            self._orig["survey"] = _digest(survey)
            self._orig["plan"] = _digest(USER_ROOT / "Data" / "FloorPlans" / PLAN_ID / "plan.json")
            self._orig["manifest"] = _digest(USER_ROOT / "Data" / "Sessions" / SESSION_ID / "manifest.json")
        conn = USER_ROOT / "Data" / "ConnectionDiagnostics" / CONN_ID / "manifest.json"
        if conn.is_file():
            self._orig["conn"] = _digest(conn)
            self._orig["linked"] = _digest(USER_ROOT / "Data" / "Sessions" / LINKED_ID / "manifest.json")
        self.addCleanup(self._untouched)

    def _untouched(self) -> None:
        if "survey" in self._orig:
            self.assertEqual(self._orig["survey"], _digest(USER_ROOT / "Data" / "Surveys" / SURVEY_ID / "survey.json"))
            self.assertEqual(self._orig["plan"], _digest(USER_ROOT / "Data" / "FloorPlans" / PLAN_ID / "plan.json"))
            self.assertEqual(self._orig["manifest"], _digest(USER_ROOT / "Data" / "Sessions" / SESSION_ID / "manifest.json"))
        if "conn" in self._orig:
            self.assertEqual(
                self._orig["conn"],
                _digest(USER_ROOT / "Data" / "ConnectionDiagnostics" / CONN_ID / "manifest.json"),
            )
            self.assertEqual(
                self._orig["linked"],
                _digest(USER_ROOT / "Data" / "Sessions" / LINKED_ID / "manifest.json"),
            )

    def _copy_hardware_recording(self) -> None:
        src = USER_ROOT / "Data" / "ConnectionDiagnostics" / CONN_ID
        linked = USER_ROOT / "Data" / "Sessions" / LINKED_ID
        if not src.is_dir() or not linked.is_dir():
            self.skipTest("Hardware combined recording not present")
        dest = self.harness.rfatlas_root / "Data" / "ConnectionDiagnostics" / CONN_ID
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dest)
        shutil.copytree(linked, self.harness.rfatlas_root / "Data" / "Sessions" / LINKED_ID)

    def test_historical_status_survives_idle_refresh(self):
        self._copy_hardware_recording()
        window = self.harness.launch_main_window()
        tab = self.harness.select_tab("Connection Diagnostics")
        live_mode = tab.mode_combo.currentData()
        live_interval = tab.sample_spin.value()
        tab.refresh_sessions()
        idx = tab.session_combo.findData(CONN_ID)
        self.assertGreaterEqual(idx, 0)
        tab.session_combo.setCurrentIndex(idx)
        tab.load_selected_session()
        self.harness.pump(400)
        self.assertIn("Historical recording", tab.status_label.text())
        self.assertIn("not live", tab.status_label.text())
        self.assertIn("connection samples 493", tab.status_label.text())
        self.assertIn("RF PSD 109", tab.status_label.text())
        self.assertIn("environment 109", tab.status_label.text())
        self.assertNotIn("No sample yet", tab.detail_label.text())
        self.assertNotEqual(tab.rf_status_label.text(), "RF: disabled")
        self.assertIn("Historical RF", tab.rf_status_label.text())
        self.assertIn("5ghz ch 44", tab.rf_status_label.text())
        self.assertEqual(tab.mode_combo.currentData(), live_mode)
        self.assertEqual(tab.sample_spin.value(), live_interval)
        self.harness.screenshot("0449a_historical_status")

        tab.duration_spin.setValue(2)
        tab.sample_spin.setValue(0.5)
        tab.probe_spin.setValue(0.5)
        tab.mode_combo.setCurrentIndex(tab.mode_combo.findData("connection"))
        self.harness.click(tab.btn_start, wait_ms=200)
        self.harness.pump(300)
        self.assertNotIn("Historical recording", tab.status_label.text())
        self.assertNotIn("No sample yet", tab.detail_label.text())
        if tab.btn_stop.isEnabled():
            self.harness.click(tab.btn_stop, wait_ms=200)

        tab.refresh_sessions()
        idx = tab.session_combo.findData(CONN_ID)
        self.assertGreaterEqual(idx, 0)
        tab.session_combo.setCurrentIndex(idx)
        tab.load_selected_session()
        self.harness.pump(200)
        self.assertIn("Historical recording", tab.status_label.text())
        from rfatlas.connection.store import ConnectionStore

        ConnectionStore().delete_session(CONN_ID)
        tab.refresh_sessions()
        self.harness.pump(80)
        self.assertNotIn("Historical recording", tab.status_label.text())
        self.assertIn("No sample yet", tab.detail_label.text())

    def test_sessions_tab_lists_connection_counts(self):
        self._copy_hardware_recording()
        window = self.harness.launch_main_window()
        sessions = self.harness.select_tab("Sessions")
        sessions.refresh_sessions()
        found = None
        for row in range(sessions.session_list.count()):
            item = sessions.session_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == LINKED_ID:
                found = item.text()
                break
        self.assertIsNotNone(found)
        self.assertIn("493 connection samples", found)
        self.assertIn("109 RF PSD", found)
        self.assertIn("109 environment", found)
        self.assertNotIn("0 meas", found)
        for row in range(sessions.session_list.count()):
            item = sessions.session_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == LINKED_ID:
                sessions.session_list.setCurrentRow(row)
                break
        self.harness.pump(80)
        self.assertIn("493 connection samples", sessions.record_status.text())
        self.assertIn("109 RF PSD", sessions.record_status.text())
        self.assertNotIn("0 measurements", sessions.record_status.text())
        self.harness.screenshot("0449a_sessions_connection")

    def test_floor_plan_room_names_are_on_rooms(self):
        plan = USER_ROOT / "Data" / "FloorPlans" / PLAN_ID
        if not plan.is_dir():
            self.skipTest("Baseline floor plan not present")
        shutil.copytree(plan, self.harness.rfatlas_root / "Data" / "FloorPlans" / PLAN_ID)
        window = self.harness.launch_main_window()
        tab = self.harness.select_tab("Floor Plan")
        self.harness.pump(200)
        if tab.plan_list.count():
            tab.plan_list.setCurrentRow(0)
        self.harness.pump(200)
        tab.editor.fit()
        self.harness.pump(100)
        self.assertGreaterEqual(tab.floor_combo.count(), 1)
        self.assertTrue(tab.floor_combo.currentText())
        rooms = [item for item in tab.editor.scene.items() if isinstance(item, RoomItem)]
        self.assertGreaterEqual(len(rooms), 5)
        view = tab.editor.view
        for room in rooms:
            centre = view.mapFromScene(room.mapToScene(room.rect().center()))
            self.assertGreater(centre.x(), 40)
            self.assertGreater(centre.y(), 20)
            self.assertFalse(room._label.isVisible())
        image = view.grab().toImage()
        # Room names are dark text; the previous defect clustered them at the origin.
        dark_near_origin = 0
        for y in range(0, min(40, image.height())):
            for x in range(0, min(40, image.width())):
                color = image.pixelColor(x, y)
                if color.red() < 80 and color.green() < 80 and color.blue() < 80:
                    dark_near_origin += 1
        self.assertLess(dark_near_origin, 20)
        self.harness.screenshot("0449a_floor_plan")

    def test_combo_popups_close_after_selection_and_tab_change(self):
        window = self.harness.launch_main_window()
        self.harness.select_tab("RF Spectrum")
        combo = window.rf_scan_mode
        combo.showPopup()
        self.harness.pump(50)
        combo.setCurrentIndex(min(1, combo.count() - 1))
        combo.hidePopup()
        close_combo_popups(window)
        self.harness.pump(50)
        self.assertFalse(combo.view().isVisible())
        self.harness.select_tab("Survey Heatmap")
        heat = window.survey_heatmap_tab.survey_combo
        heat.showPopup()
        self.harness.pump(50)
        self.harness.select_tab("Survey Compare")
        close_combo_popups(window)
        self.harness.pump(50)
        visible = [
            widget
            for widget in QApplication.instance().topLevelWidgets()
            if widget.isVisible() and widget.windowType() == Qt.WindowType.Popup
        ]
        self.assertEqual(visible, [])
        self.assertIsInstance(window.rf_channel, QComboBox)

    def test_heatmap_labels_and_export_layout(self):
        survey = USER_ROOT / "Data" / "Surveys" / SURVEY_ID / "survey.json"
        if not survey.is_file():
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
        tab.map.editor.view.scale(1.15, 1.15)
        tab.map.editor.view.viewport().update()
        self.harness.pump(80)
        self.harness.screenshot("0449a_heatmap")
        image = tab.map.render_export_image()
        self.assertGreater(image.height(), image.width())
