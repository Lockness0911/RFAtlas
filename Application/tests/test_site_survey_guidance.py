"""Guided vs manual survey UI (offscreen Qt)."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from rfatlas.floorplans.geometry import rect_vertices
from rfatlas.floorplans.models import Floor, FloorPlanDocument, Room
from rfatlas.floorplans.store import FloorPlanStore
from rfatlas.surveys.models import SurveyMode, SurveyStatus, new_survey_id
from rfatlas.surveys.models import FloorPlanSnapshot as SurveyPlanSnap
from rfatlas.surveys.models import SurveyDocument
from rfatlas.surveys.store import SurveyStore
from rfatlas.ui.site_survey.tab import SiteSurveyTab


def _app():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


class SiteSurveyGuidanceTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _app()

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_surv_guide_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.tab = SiteSurveyTab()
        plan = FloorPlanDocument(
            format_version=1,
            plan_id="plan_test",
            title="House",
            description="",
            created_at="t",
            updated_at="t",
            coordinate_unit="m",
            coordinate_axes="N/E",
            snap_m=0.1,
            floors=[
                Floor(
                    floor_id="f1",
                    name="Ground",
                    level_index=0,
                    rooms=[
                        Room(
                            room_id="rm1",
                            name="Lounge",
                            shape="rect",
                            vertices=rect_vertices(0, 0, 5, 5),
                        )
                    ],
                )
            ],
        )
        FloorPlanStore().save(plan)
        self.tab.refresh_plans()
        self.survey = SurveyDocument(
            format_version=1,
            survey_id=new_survey_id(),
            name="G",
            status=SurveyStatus.IN_PROGRESS.value,
            profile="quick",
            profile_config={},
            floor_plan=SurveyPlanSnap(plan_id=plan.plan_id, revision="t", title="House"),
            floor_id="f1",
            room_ids=["rm1"],
            grid_spacing_m=1.5,
            survey_mode=SurveyMode.GUIDED_GRID.value,
            created_at="",
            updated_at="",
            points=[],
        )
        SurveyStore().create(self.survey)
        self.tab._survey = self.survey
        self.tab._plan_doc = plan

    def test_mode_toggles_panels(self):
        gidx = self.tab.mode_combo.findData(SurveyMode.GUIDED_GRID.value)
        self.tab.mode_combo.setCurrentIndex(gidx)
        self.tab._apply_mode_ui()
        self.assertTrue(self.tab._is_guided())
        self.assertFalse(self.tab.grid_box.isHidden())
        widx = self.tab.mode_combo.findData(SurveyMode.CONTINUOUS_WALK.value)
        self.tab.mode_combo.setCurrentIndex(widx)
        self.tab._apply_mode_ui()
        self.assertTrue(self.tab._is_walk())
        self.assertFalse(self.tab.walk_box.isHidden())

    def test_guidance_shows_room_name(self):
        from rfatlas.surveys.grid import generate_grid_points

        gidx = self.tab.mode_combo.findData(SurveyMode.GUIDED_GRID.value)
        self.tab.mode_combo.setCurrentIndex(gidx)
        self.tab._apply_mode_ui()
        fl = self.tab._plan_doc.active_floor("f1")
        self.tab._survey.points = generate_grid_points(
            fl, room_ids=["rm1"], spacing_m=2.0
        )
        self.tab._select_active_point(self.tab._survey.points[0].point_id)
        self.tab._update_guidance()
        self.assertIn("Lounge", self.tab.guidance.text())