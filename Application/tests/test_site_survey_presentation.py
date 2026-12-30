"""Phase 041.5 layout: dominant map, hidden acquisition settings, walk stats."""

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


class SurveyPresentationTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _app()

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_pres_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.out_dir = Path(__file__).resolve().parent / "artifacts" / "survey_modes"
        self.out_dir.mkdir(parents=True, exist_ok=True)
        plan = FloorPlanDocument(
            format_version=1,
            plan_id="plan_pres",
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
            name="Pres",
            status=SurveyStatus.DRAFT.value,
            profile="quick",
            profile_config={"band": "2.4ghz", "channel": 6},
            floor_plan=SurveyPlanSnap(plan_id=plan.plan_id, revision="t", title="Demo"),
            floor_id="f1",
            room_ids=["r1"],
            grid_spacing_m=1.5,
            survey_mode=SurveyMode.CONTINUOUS_WALK.value,
            created_at="",
            updated_at="",
            points=[],
        )
        SurveyStore().create(self.survey)
        self.tab._survey = self.survey
        self.tab._plan_doc = plan
        idx = self.tab.mode_combo.findData(SurveyMode.CONTINUOUS_WALK.value)
        self.tab.mode_combo.setCurrentIndex(idx)
        self.tab._apply_mode_ui()
        self.tab.map.load_plan(plan, "f1")
        self.tab._refresh_map(fit=True)

    def test_acquisition_panel_not_in_tab_layout(self):
        self.assertIs(self.tab._acq_panel.parent(), self.tab._acq_dialog)

    def _assert_map_dominant(self):
        QApplication.processEvents()
        tab_h = self.tab.height()
        map_h = self.tab.map.height()
        self.assertGreater(map_h, tab_h * 0.45)

    def _shot(self, size: tuple[int, int], name: str) -> None:
        self.tab.resize(*size)
        self._assert_map_dominant()
        path = self.out_dir / name
        self.tab.grab().save(str(path))
        self.assertGreater(path.stat().st_size, 2000)

    def test_resolutions_and_walk_active_buttons(self):
        for w, h, tag in (
            (1024, 768, "1024x768"),
            (1280, 1024, "1280x1024"),
            (1920, 1080, "1920x1080"),
        ):
            self._shot((w, h), f"presentation_walk_idle_{tag}.png")
        self.tab._walk_active = True
        self.tab._sync_walk_ui()
        self.assertTrue(self.tab.btn_walk_stop.isEnabled())
        self.assertFalse(self.tab.btn_walk_start.isEnabled())
        self._shot((1280, 1024), "presentation_walk_active_1280x1024.png")


if __name__ == "__main__":
    unittest.main()