"""Phase 044.5 GUI: survey creation, environment channel controls, export."""

from __future__ import annotations

import hashlib
import shutil
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtWidgets import QMessageBox

from rfatlas.surveys.models import SurveyMode
from rfatlas.surveys.store import SurveyStore
from rfatlas.testing.gui_harness import GuiTestCase


USER_ROOT = Path(__file__).resolve().parents[2]
USER_PLAN_ID = "floorplan_01a59daac9b7"
USER_PLAN_DIR = USER_ROOT / "Data" / "FloorPlans" / USER_PLAN_ID
USER_SURVEY = USER_ROOT / "Data" / "Surveys" / "survey_c0c1297240f8" / "survey.json"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Phase0445GuiTests(GuiTestCase):
    def setUp(self):
        super().setUp()
        self._orig_plan = _digest(USER_PLAN_DIR / "plan.json")
        self._orig_survey = _digest(USER_SURVEY) if USER_SURVEY.is_file() else ""
        dest = self.harness.rfatlas_root / "Data" / "FloorPlans" / USER_PLAN_ID
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(USER_PLAN_DIR, dest)
        if USER_SURVEY.is_file():
            survey_dest = self.harness.rfatlas_root / "Data" / "Surveys" / "survey_c0c1297240f8"
            shutil.copytree(USER_SURVEY.parent, survey_dest)
        self.addCleanup(self._assert_originals_untouched)

    def _assert_originals_untouched(self) -> None:
        self.assertEqual(self._orig_plan, _digest(USER_PLAN_DIR / "plan.json"))
        if self._orig_survey:
            self.assertEqual(self._orig_survey, _digest(USER_SURVEY))

    def test_repeated_survey_create_select_delete(self):
        window = self.harness.launch_main_window()
        self.harness.select_tab("Site Survey")
        tab = window.site_survey_tab
        pidx = tab.plan_combo.findData(USER_PLAN_ID)
        self.assertGreaterEqual(pidx, 0)
        tab.plan_combo.setCurrentIndex(pidx)
        self.harness.pump(40)
        created = []
        for i in range(3):
            with mock.patch(
                "PySide6.QtWidgets.QInputDialog.getText",
                return_value=(f"044.5 create {i + 1}", True),
            ):
                tab._new_survey()
            self.harness.pump(40)
            self.assertIsNotNone(tab._survey)
            created.append(tab._survey.survey_id)
        self.assertEqual(len(set(created)), 3)
        tab.survey_combo.setCurrentIndex(tab.survey_combo.findData(created[0]))
        self.harness.pump(40)
        self.assertEqual(tab._survey.survey_id, created[0])
        tab._save_survey()
        with mock.patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Yes):
            tab._delete_survey()
        self.harness.pump(40)
        remaining = {doc.survey_id for doc in SurveyStore().list_surveys()}
        self.assertNotIn(created[0], remaining)
        self.assertIn(created[1], remaining)

    def test_environment_channel_controls_and_export_render(self):
        window = self.harness.launch_main_window()
        self.assertTrue(hasattr(window, "env_band"))
        self.assertTrue(hasattr(window, "env_channel"))
        self.assertGreaterEqual(window.env_channel.count(), 1)
        self.harness.select_tab("Site Survey")
        tab = window.site_survey_tab
        tab._show_acquisition_settings()
        self.harness.pump(40)
        self.assertTrue(tab.env_band.isVisible())
        self.assertTrue(tab.env_channel.isVisible())
        tab.env_band.setCurrentIndex(0)
        self.harness.pump()
        cfg = tab._profile_config()
        self.assertEqual(cfg["env_band"], "2.4ghz")
        self.assertTrue(cfg["env_channel"])
        tab._acq_dialog.close()
        self.harness.select_tab("Survey Heatmap")
        heat = window.survey_heatmap_tab
        image = heat.map.render_export_image(width=640, height=400)
        self.assertEqual(image.width(), 640)
        self.assertEqual(image.height(), 400)
        export_path = self.harness.rfatlas_root / "0445_scene.png"
        self.assertTrue(image.save(str(export_path)))
        self.assertGreater(export_path.stat().st_size, 200)
