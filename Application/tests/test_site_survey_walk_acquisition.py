"""Continuous walk acquisition UI ↔ main-window runtime sync."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from rfatlas.surveys.models import SurveyMode, SurveyStatus, new_survey_id
from rfatlas.surveys.models import FloorPlanSnapshot as SurveyPlanSnap
from rfatlas.surveys.models import SurveyDocument
from rfatlas.ui.acquisition_runtime import AcquisitionRuntimeState
from rfatlas.ui.site_survey.tab import SiteSurveyTab


def _app():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


class WalkAcquisitionUiTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _app()

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_walk_acq_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.tab = SiteSurveyTab()
        idx = self.tab.mode_combo.findData(SurveyMode.CONTINUOUS_WALK.value)
        if idx >= 0:
            self.tab.mode_combo.setCurrentIndex(idx)
            self.tab._apply_mode_ui()

    def test_stop_enabled_while_walk_active_even_if_worker_busy(self):
        self.tab._survey = SurveyDocument(
            format_version=1,
            survey_id=new_survey_id(),
            name="W",
            status=SurveyStatus.DRAFT.value,
            profile="quick",
            profile_config={},
            floor_plan=SurveyPlanSnap(plan_id="p", revision="t", title="T"),
            floor_id="f1",
            room_ids=[],
            grid_spacing_m=1.5,
            survey_mode=SurveyMode.CONTINUOUS_WALK.value,
            created_at="",
            updated_at="",
            points=[],
        )
        self.tab._walk_active = True
        self.tab.apply_acquisition_runtime(
            AcquisitionRuntimeState(
                worker_busy=True,
                live_running=True,
                survey_walk_live=True,
            )
        )
        self.assertTrue(self.tab.btn_walk_stop.isEnabled())
        self.assertFalse(self.tab.btn_walk_start.isEnabled())

    def test_external_stop_ends_walk_and_saves(self):
        self.tab._survey = SurveyDocument(
            format_version=1,
            survey_id=new_survey_id(),
            name="W",
            status=SurveyStatus.IN_PROGRESS.value,
            profile="quick",
            profile_config={},
            floor_plan=SurveyPlanSnap(plan_id="p", revision="t", title="T"),
            floor_id="f1",
            room_ids=[],
            grid_spacing_m=1.5,
            survey_mode=SurveyMode.CONTINUOUS_WALK.value,
            created_at="",
            updated_at="",
            points=[],
        )
        self.tab._walk_active = True
        self.tab._walk_stream_point_id = None
        with mock.patch.object(self.tab.survey_store, "save") as save:
            self.tab.on_walk_acquisition_ended(save=True)
        save.assert_called()
        self.assertFalse(self.tab._walk_active)
        self.assertFalse(self.tab.btn_walk_stop.isEnabled())
        self.assertTrue(self.tab.btn_walk_start.isEnabled())

    def test_start_idle_after_runtime_idle(self):
        self.tab._survey = SurveyDocument(
            format_version=1,
            survey_id=new_survey_id(),
            name="W",
            status=SurveyStatus.DRAFT.value,
            profile="quick",
            profile_config={},
            floor_plan=SurveyPlanSnap(plan_id="p", revision="t", title="T"),
            floor_id="f1",
            room_ids=[],
            grid_spacing_m=1.5,
            survey_mode=SurveyMode.CONTINUOUS_WALK.value,
            created_at="",
            updated_at="",
            points=[],
        )
        self.tab.apply_acquisition_runtime(AcquisitionRuntimeState())
        self.tab._sync_walk_ui()
        self.assertTrue(self.tab.btn_walk_start.isEnabled())
        self.assertFalse(self.tab.btn_walk_stop.isEnabled())


if __name__ == "__main__":
    unittest.main()