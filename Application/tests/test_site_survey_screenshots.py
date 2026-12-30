"""Render survey modes for visual inspection (offscreen)."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from rfatlas.floorplans.geometry import rect_vertices
from rfatlas.floorplans.models import Floor, FloorPlanDocument, Room
from rfatlas.floorplans.store import FloorPlanStore
from rfatlas.hardware.channels import ChannelPlan
from rfatlas.sessions.recorder import SessionRecorder
from rfatlas.sessions.store import SessionStore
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


class SurveyScreenshotTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _app()

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_shot_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.out_dir = Path(__file__).resolve().parent / "artifacts" / "survey_modes"
        self.out_dir.mkdir(parents=True, exist_ok=True)
        plan = FloorPlanDocument(
            format_version=1,
            plan_id="plan_shot",
            title="Demo",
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
                            room_id="r1",
                            name="Office",
                            shape="rect",
                            vertices=rect_vertices(0, 0, 6, 5),
                        )
                    ],
                )
            ],
        )
        FloorPlanStore().save(plan)
        self.tab = SiteSurveyTab()
        self.tab.bind_recording(SessionRecorder(SessionStore()), [
            ChannelPlan("2.4ghz", 6, 2437.0, "Ch 6", True),
        ])
        self.tab.bind_walk_live(lambda _s: True, lambda: None)
        self.tab.refresh_plans()
        self.survey = SurveyDocument(
            format_version=1,
            survey_id=new_survey_id(),
            name="Shot",
            status=SurveyStatus.DRAFT.value,
            profile="quick",
            profile_config={"band": "2.4ghz", "channel": 6},
            floor_plan=SurveyPlanSnap(plan_id=plan.plan_id, revision="t", title="Demo"),
            floor_id="f1",
            room_ids=["r1"],
            grid_spacing_m=1.5,
            survey_mode=SurveyMode.GUIDED_GRID.value,
            created_at="",
            updated_at="",
            points=[],
        )
        SurveyStore().create(self.survey)
        self.tab._survey = self.survey
        self.tab._plan_doc = plan

    def _shot(self, mode: str, name: str) -> Path:
        idx = self.tab.mode_combo.findData(mode)
        self.tab.mode_combo.setCurrentIndex(idx)
        self.tab._apply_mode_ui()
        self.tab._survey.survey_mode = mode
        self.tab.map.load_plan(self.tab._plan_doc, "f1")
        self.tab._refresh_map(fit=True)
        self.tab.resize(1024, 768)
        QApplication.processEvents()
        path = self.out_dir / f"{name}_1024x768.png"
        self.tab.grab().save(str(path))
        self.assertTrue(path.is_file())
        self.assertGreater(path.stat().st_size, 1000)
        return path

    def test_screenshots_per_mode(self):
        self._shot(SurveyMode.MANUAL.value, "manual")
        self._shot(SurveyMode.GUIDED_GRID.value, "guided_grid")
        self._shot(SurveyMode.CONTINUOUS_WALK.value, "continuous_walk")


if __name__ == "__main__":
    unittest.main()