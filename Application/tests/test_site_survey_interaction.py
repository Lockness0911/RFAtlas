"""Survey map select / add / delete interactions (offscreen Qt)."""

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
from rfatlas.hardware.channels import ChannelPlan
from rfatlas.sessions.recorder import SessionRecorder
from rfatlas.sessions.store import SessionStore
from rfatlas.surveys.models import (
    PointKind,
    PointStatus,
    SurveyDocument,
    SurveyMode,
    SurveyPoint,
    SurveyStatus,
    new_survey_id,
)
from rfatlas.surveys.models import FloorPlanSnapshot as SurveyPlanSnap
from rfatlas.surveys.store import SurveyStore
from rfatlas.ui.site_survey.map_tools import ADD_POINT, SELECT
from rfatlas.ui.site_survey.tab import SiteSurveyTab


def _app():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


class SurveyMapInteractionTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _app()

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_mapix_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.tab = SiteSurveyTab()
        self.tab.bind_recording(SessionRecorder(SessionStore()), [
            ChannelPlan("2.4ghz", 6, 2437.0, "Ch 6", True),
        ])
        self.tab.bind_walk_live(lambda _s: True, lambda: None)
        plan = FloorPlanDocument(
            format_version=1,
            plan_id="plan_ix",
            title="T",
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
                            name="Room",
                            shape="rect",
                            vertices=rect_vertices(0, 0, 10, 10),
                        )
                    ],
                )
            ],
        )
        self.tab._plan_doc = plan
        self.survey = SurveyDocument(
            format_version=1,
            survey_id=new_survey_id(),
            name="IX",
            status=SurveyStatus.IN_PROGRESS.value,
            profile="quick",
            profile_config={"band": "2.4ghz", "channel": 6},
            floor_plan=SurveyPlanSnap(plan_id="plan_ix", revision="t", title="T"),
            floor_id="f1",
            room_ids=[],
            grid_spacing_m=1.5,
            survey_mode=SurveyMode.MANUAL.value,
            created_at="",
            updated_at="",
            points=[
                SurveyPoint(
                    point_id="existing",
                    floor_id="f1",
                    room_id="r1",
                    x_m=2.0,
                    y_m=2.0,
                    label="Keep",
                    status=PointStatus.PENDING.value,
                    point_kind=PointKind.MANUAL.value,
                )
            ],
        )
        SurveyStore().create(self.survey)
        self.tab._survey = self.survey
        self.tab.map.load_plan(plan, "f1")
        self.tab._refresh_map()
        midx = self.tab.mode_combo.findData(SurveyMode.MANUAL.value)
        self.tab.mode_combo.setCurrentIndex(midx)
        self.tab._apply_mode_ui()

    def test_select_empty_does_not_add_point(self):
        n0 = len(self.tab._survey.points)
        self.tab.map.set_map_tool(SELECT)
        self.tab._on_map_empty(5.0, 5.0)
        self.assertEqual(len(self.tab._survey.points), n0)
        self.assertIsNone(self.tab._active_point_id)

    def test_add_tool_creates_one_point(self):
        n0 = len(self.tab._survey.points)
        self.tab.map.set_map_tool(ADD_POINT)
        self.tab._on_map_add(4.0, 4.0)
        self.assertEqual(len(self.tab._survey.points), n0 + 1)
        self.assertEqual(self.tab.map.map_tool(), SELECT)

    def test_click_marker_selects_without_add(self):
        n0 = len(self.tab._survey.points)
        self.tab._point_click("existing")
        self.assertEqual(len(self.tab._survey.points), n0)
        self.assertEqual(self.tab._active_point_id, "existing")

    def test_delete_selected_removes_marker(self):
        self.tab._point_click("existing")
        self.tab._delete_point()
        self.assertEqual(len(self.tab._survey.points), 0)

    def test_undo_restores_deleted_marker(self):
        self.tab._point_click("existing")
        self.tab._delete_point()
        self.assertEqual(len(self.tab._undo_stack), 1)
        self.assertEqual(self.tab._undo_stack[-1].action, "delete")
        self.tab._undo_marker()
        self.assertEqual(len(self.tab._survey.points), 1)
        self.assertEqual(self.tab._survey.points[0].point_id, "existing")

    def test_walk_map_empty_does_not_create_marker(self):
        widx = self.tab.mode_combo.findData(SurveyMode.CONTINUOUS_WALK.value)
        self.tab.mode_combo.setCurrentIndex(widx)
        self.tab._apply_mode_ui()
        n0 = len(self.tab._survey.points)
        self.tab._on_map_empty(3.0, 3.0)
        self.assertEqual(len(self.tab._survey.points), n0)


if __name__ == "__main__":
    unittest.main()