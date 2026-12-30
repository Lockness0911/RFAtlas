"""Phase 044.1 GUI stability workflow on a copy of the user's floor plan."""

from __future__ import annotations

import hashlib
import shutil
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from rfatlas.diagnostics.crash_log import enable_crash_diagnostics
from rfatlas.floorplans.coords import model_to_scene
from rfatlas.floorplans.geometry import room_bounds
from rfatlas.floorplans.models import Point2D
from rfatlas.floorplans.store import FloorPlanStore
from rfatlas.hardware.errors import HardwareError
from rfatlas.surveys.models import PointStatus, SurveyMode
from rfatlas.surveys.profiles import SURVEY_BAND_SCAN, steps_for_profile
from rfatlas.surveys.store import SurveyStore
from rfatlas.testing.gui_harness import GuiTestCase
from rfatlas.ui.floor_plan.scene_items import ResizeHandle, RoomItem
from rfatlas.ui.main_window import MainWindow


USER_ROOT = Path(__file__).resolve().parents[2]
USER_PLAN_ID = "floorplan_01a59daac9b7"
USER_PLAN_DIR = USER_ROOT / "Data" / "FloorPlans" / USER_PLAN_ID
USER_SURVEY = USER_ROOT / "Data" / "Surveys" / "survey_c0c1297240f8" / "survey.json"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Phase0441GuiRepairTests(GuiTestCase):
    def setUp(self):
        super().setUp()
        self._orig_plan = _digest(USER_PLAN_DIR / "plan.json")
        self._orig_survey = _digest(USER_SURVEY) if USER_SURVEY.is_file() else ""
        dest = self.harness.rfatlas_root / "Data" / "FloorPlans" / USER_PLAN_ID
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(USER_PLAN_DIR, dest)
        enable_crash_diagnostics()
        self.addCleanup(self._assert_originals_untouched)

    def _assert_originals_untouched(self) -> None:
        self.assertEqual(self._orig_plan, _digest(USER_PLAN_DIR / "plan.json"))
        if self._orig_survey:
            self.assertEqual(self._orig_survey, _digest(USER_SURVEY))

    def _open_copied_plan(self, window) -> None:
        self.harness.select_tab("Floor Plan")
        fp = window.floor_plan_tab
        self.assertGreaterEqual(fp.plan_list.count(), 1)
        item = fp.plan_list.item(0)
        rect = fp.plan_list.visualItemRect(item)
        QTest.mouseClick(
            fp.plan_list.viewport(),
            Qt.MouseButton.LeftButton,
            pos=rect.center(),
        )
        self.harness.pump(80)
        if fp._doc is None:
            fp._open_selected_plan(item, None)
            self.harness.pump(40)
        self.assertIsNotNone(fp._doc)
        self.assertEqual(fp._doc.plan_id, USER_PLAN_ID)
        self.assertEqual(len(fp.editor.current_floor().rooms), 5)

    def _room_item(self, editor, name: str) -> RoomItem:
        for item in editor.scene.items():
            if isinstance(item, RoomItem) and item.room.name == name:
                return item
        raise AssertionError(f"room {name} missing")

    def _drag_room(self, editor, name: str, delta: QPoint) -> None:
        room = self._room_item(editor, name)
        x0, y0, x1, y1 = room_bounds(room.room)
        center = model_to_scene(Point2D((x0 + x1) / 2, (y0 + y1) / 2))
        view = editor.view
        vp = view.mapFromScene(center)
        QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=vp)
        QTest.mouseMove(view.viewport(), pos=vp + delta)
        QTest.mouseRelease(
            view.viewport(), Qt.MouseButton.LeftButton, pos=vp + delta
        )
        self.harness.pump(40)

    def _resize_room(self, editor, name: str, delta: QPoint) -> None:
        editor.select_object("room", self._room_item(editor, name).room.room_id)
        self.harness.pump(40)
        handle = next(
            i
            for i in editor.scene.items()
            if isinstance(i, ResizeHandle) and i.corner == "se"
        )
        view = editor.view
        hp = view.mapFromScene(handle.scenePos())
        QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=hp)
        QTest.mouseMove(view.viewport(), pos=hp + delta)
        QTest.mouseRelease(
            view.viewport(), Qt.MouseButton.LeftButton, pos=hp + delta
        )
        self.harness.pump(40)

    def _close_acq_dialog(self, tab) -> None:
        close_btn = tab._acq_dialog.save_and_close_button()
        self.assertIsNotNone(close_btn)
        self.harness.click(close_btn, wait_ms=80)
        self.harness.pump(80)
        self.assertFalse(tab._acq_dialog.isVisible())

    def _stub_survey_capture(self, window, recorded: list) -> None:
        tab = window.site_survey_tab

        def acquire(step):
            recorded.append(step)
            if step.engine == SURVEY_BAND_SCAN:
                tab.on_acquisition_result(
                    {
                        "engine": SURVEY_BAND_SCAN,
                        "scan_mode": "all_bands",
                        "path": step.path,
                        "bands": {
                            "2.4ghz": {"segment_count": 1},
                            "5ghz": {"segment_count": 1},
                            "6ghz": {"segment_count": 1},
                        },
                        "incomplete": False,
                    }
                )
                return True
            tab.on_acquisition_result({"engine": step.engine, "path": step.path})
            return True

        tab.bind_acquisition(acquire, lambda: False, lambda: None)

    def test_phase044_1_full_workflow(self):
        window = self.harness.launch_main_window()
        self._open_copied_plan(window)
        fp = window.floor_plan_tab
        editor = fp.editor
        self.harness.screenshot("0441_plan_opened", fp)

        garage_before = room_bounds(self._room_item(editor, "Garage").room)
        for i in range(4):
            self._drag_room(editor, "Garage", QPoint(18 + i, 0))
            self._resize_room(editor, "Office", QPoint(12, 10))
        self.assertEqual(len(editor.current_floor().rooms), 5)
        garage_after = room_bounds(self._room_item(editor, "Garage").room)
        self.assertNotEqual(garage_before, garage_after)
        self.harness.screenshot("0441_after_move_resize", fp)

        self.harness.click(fp.btn_save_plan)
        saved = FloorPlanStore().load(USER_PLAN_ID)
        self.assertEqual(len(saved.floors[0].rooms), 5)
        self._open_copied_plan(window)
        self.assertEqual(len(window.floor_plan_tab.editor.current_floor().rooms), 5)
        self.harness.screenshot("0441_plan_reopened", window.floor_plan_tab)

        tab = window.site_survey_tab
        self.harness.select_tab("Site Survey")
        self.harness.pump(80)
        pidx = tab.plan_combo.findData(USER_PLAN_ID)
        self.assertGreaterEqual(pidx, 0)
        tab.plan_combo.setCurrentIndex(pidx)
        self.harness.pump(40)
        mode_idx = tab.mode_combo.findData(SurveyMode.MANUAL.value)
        tab.mode_combo.setCurrentIndex(mode_idx)
        self.harness.pump()

        with mock.patch(
            "PySide6.QtWidgets.QInputDialog.getText",
            return_value=("044.1 Manual Repair", True),
        ):
            new_btn = next(
                b
                for b in tab.findChildren(type(tab.btn_delete_survey))
                if b.text() == "New…"
            )
            self.harness.click(new_btn)
        self.assertIsNotNone(tab._survey)
        sid = tab._survey.survey_id
        self.assertEqual(tab._survey.status, "draft")
        self.harness.screenshot("0441_survey_created", tab)

        self.harness.click(
            next(
                b
                for b in tab.findChildren(type(tab.btn_delete_survey))
                if b.text() == "Acquisition…"
            )
        )
        self.harness.pump(40)
        self.assertTrue(tab._acq_dialog.isVisible())
        tab.profile_combo.setCurrentIndex(tab.profile_combo.findText("Full"))
        self.harness.pump()
        self.assertFalse(tab.quick_band.isVisible())
        self.assertFalse(tab.quick_channel.isVisible())
        self.assertFalse(tab.sweep_spin.isVisible())
        self.assertTrue(tab.chk_path_b.isEnabled())
        tab.chk_path_b.setChecked(True)
        tab.chk_env.setChecked(True)
        self.harness.screenshot("0441_acq_full", tab._acq_dialog)
        self._close_acq_dialog(tab)

        saved_survey = SurveyStore().load(sid)
        self.assertEqual(saved_survey.profile, "full")
        self.assertTrue(saved_survey.profile_config.get("path_b"))
        self.assertTrue(saved_survey.profile_config.get("environment"))

        self.harness.click(
            next(
                b
                for b in tab.findChildren(type(tab.btn_delete_survey))
                if b.text() == "Acquisition…"
            )
        )
        self.harness.pump(40)
        self.assertEqual(tab.profile_combo.currentText(), "Full")
        self.assertTrue(tab.chk_path_b.isChecked())
        self.assertTrue(tab.chk_env.isChecked())
        self.assertFalse(tab.quick_band.isVisible())
        self._close_acq_dialog(tab)

        window = self.harness.restart_main_window()
        tab = window.site_survey_tab
        self.harness.select_tab("Site Survey")
        idx = tab.survey_combo.findData(sid)
        self.assertGreaterEqual(idx, 0)
        tab.survey_combo.setCurrentIndex(idx)
        self.harness.pump(80)
        self.assertEqual(tab.profile_combo.currentText(), "Full")
        self.assertTrue(tab.chk_path_b.isChecked())
        self.assertTrue(tab.chk_env.isChecked())
        self.assertFalse(tab.quick_band.isVisible())

        tab.mode_combo.setCurrentIndex(tab.mode_combo.findData(SurveyMode.MANUAL.value))
        self.harness.pump()
        self.assertFalse(tab.btn_start.isVisible())
        self.harness.click(tab.map.btn_add)
        with mock.patch.object(QMessageBox, "information") as info:
            self.harness.click_model(tab.map.editor.view, -4.4, -6.2)
            for call in info.call_args_list:
                self.assertNotIn("Start the survey before adding points.", str(call))
        self.assertEqual(len(tab._survey.points), 1)
        self.assertEqual(tab._survey.status, "draft")
        self.harness.screenshot("0441_manual_point", tab)

        recorded: list = []
        self._stub_survey_capture(window, recorded)
        self.harness.click(tab.btn_capture_manual)
        self.harness.pump(80)
        self.assertGreaterEqual(len(recorded), 3)
        self.assertEqual(recorded[0].engine, SURVEY_BAND_SCAN)
        self.assertEqual(recorded[0].path, 0)
        self.assertEqual((recorded[0].config or {}).get("scan_mode"), "all_bands")
        self.assertTrue(any(s.engine == "environment" for s in recorded))
        self.assertTrue(any(s.engine == SURVEY_BAND_SCAN and s.path == 1 for s in recorded))
        pt = tab._survey.points[0]
        self.assertEqual(pt.status, PointStatus.COMPLETED.value)
        self.assertGreaterEqual(len(pt.captures), 3)

        self.harness.click(
            next(b for b in tab.findChildren(type(tab.btn_delete_survey)) if b.text() == "Save")
        )
        reloaded = SurveyStore().load(sid)
        self.assertEqual(reloaded.points[0].status, PointStatus.COMPLETED.value)
        tab._point_click(reloaded.points[0].point_id)
        self.harness.pump()
        self.assertIn("survey_band_scan", tab.review.text())
        self.harness.screenshot("0441_review", tab)

        steps = steps_for_profile("full", reloaded.profile_config)
        bands_steps = [s for s in steps if s.engine == SURVEY_BAND_SCAN]
        self.assertEqual({s.path for s in bands_steps}, {0, 1})
        self.assertTrue(all((s.config or {}).get("scan_mode") == "all_bands" for s in bands_steps))
        self.assertTrue(any(s.engine == "environment" for s in steps))

        crash_log = self.harness.rfatlas_root / "Data" / "Diagnostics" / "crash.log"
        self.assertTrue(crash_log.is_file())
        text = crash_log.read_text(encoding="utf-8")
        self.assertNotIn("Fatal Python error", text)
        self.assertNotIn("Segmentation fault", text)

    def test_hardware_permission_failure_keeps_editing(self):
        catalog_error = HardwareError("sudo: a password is required")
        ctrl = mock.MagicMock()
        ctrl.transport.interface = "wlan0"
        ctrl.verified_channel = None
        with (
            mock.patch(
                "rfatlas.ui.main_window.discover_channels",
                side_effect=catalog_error,
            ),
            mock.patch(
                "rfatlas.ui.main_window.AcquisitionController",
                return_value=ctrl,
            ),
            mock.patch("rfatlas.ui.main_window.AcquisitionWorker"),
        ):
            window = MainWindow()
        self.addCleanup(lambda: window.shutdown_acquisition(force=True))
        window.show()
        self.harness.pump(40)
        window.handle_error("[startup] sudo: a password is required")
        msg = window.statusBar().currentMessage()
        self.assertIn("Hardware permission failed", msg)
        self.assertIn("editing remain available", msg)
        titles = [window.tabs.tabText(i) for i in range(window.tabs.count())]
        self.assertIn("Floor Plan", titles)
        self.assertIn("Site Survey", titles)
        self.assertTrue(window.floor_plan_tab.isEnabled())
        self.assertTrue(window.site_survey_tab.isEnabled())
        self.harness.window = window


if __name__ == "__main__":
    unittest.main()
