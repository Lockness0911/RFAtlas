"""Delete entire survey vs markers."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox

from rfatlas.floorplans.geometry import rect_vertices
from rfatlas.floorplans.models import Floor, FloorPlanDocument, Room
from rfatlas.floorplans.store import FloorPlanStore
from rfatlas.surveys.models import SurveyMode, SurveyStatus, new_survey_id
from rfatlas.surveys.models import FloorPlanSnapshot as SurveyPlanSnap
from rfatlas.surveys.models import SurveyDocument
from rfatlas.surveys.paths import survey_dir
from rfatlas.surveys.store import SurveyStore
from rfatlas.ui.acquisition_runtime import AcquisitionRuntimeState
from rfatlas.ui.site_survey.tab import SiteSurveyTab


class SurveyDeleteTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        if QApplication.instance() is None:
            QApplication(sys.argv)

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_sdel_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.plan = FloorPlanDocument(
            format_version=1,
            plan_id="plan_del",
            title="P",
            description="",
            created_at="t",
            updated_at="t",
            coordinate_unit="m",
            coordinate_axes="N/E",
            snap_m=0.1,
            floors=[
                Floor(
                    floor_id="f1",
                    name="L1",
                    level_index=0,
                    rooms=[
                        Room(
                            room_id="r1",
                            name="R",
                            shape="rect",
                            vertices=rect_vertices(0, 0, 4, 4),
                        )
                    ],
                )
            ],
        )
        FloorPlanStore().save(self.plan)
        self.survey = SurveyDocument(
            format_version=1,
            survey_id=new_survey_id(),
            name="To delete",
            status=SurveyStatus.PAUSED.value,
            profile="quick",
            profile_config={},
            floor_plan=SurveyPlanSnap(plan_id=self.plan.plan_id, revision="t", title="P"),
            floor_id="f1",
            room_ids=[],
            grid_spacing_m=1.5,
            survey_mode=SurveyMode.MANUAL.value,
            created_at="",
            updated_at="",
            points=[],
        )
        SurveyStore().create(self.survey)

    def test_store_delete_removes_survey_dir(self):
        sid = self.survey.survey_id
        SurveyStore().delete(sid)
        self.assertFalse(survey_dir(sid).exists())

    def test_delete_allowed_when_idle(self):
        tab = SiteSurveyTab()
        tab._survey = self.survey
        tab.apply_acquisition_runtime(AcquisitionRuntimeState())
        self.assertFalse(tab._acquisition_blocks_survey_delete())

    def test_delete_blocked_during_walk(self):
        tab = SiteSurveyTab()
        tab._survey = self.survey
        tab._walk_active = True
        with mock.patch("rfatlas.ui.site_survey.tab.QMessageBox.information") as info:
            tab._delete_survey()
            info.assert_called_once()
        self.assertTrue(survey_dir(self.survey.survey_id).exists())


if __name__ == "__main__":
    unittest.main()