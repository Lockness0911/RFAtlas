"""Survey map viewport and marker visibility (offscreen Qt)."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QTransform
from PySide6.QtWidgets import QApplication

from rfatlas.floorplans.geometry import rect_vertices
from rfatlas.floorplans.models import Floor, FloorPlanDocument, Room
from rfatlas.surveys.models import PointStatus, SurveyDocument, SurveyMode, SurveyPoint, SurveyStatus
from rfatlas.surveys.models import FloorPlanSnapshot as SurveyPlanSnap
from rfatlas.surveys.models import new_survey_id
from rfatlas.ui.site_survey.survey_map import SurveyMapWidget


def _app():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


class SurveyViewportTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _app()

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_vp_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.map = SurveyMapWidget()
        doc = FloorPlanDocument(
            format_version=1,
            plan_id="plan_vp",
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
                            name="Lab",
                            shape="rect",
                            vertices=rect_vertices(0, 0, 8, 6),
                        )
                    ],
                )
            ],
        )
        self.map.load_plan(doc, "f1")
        self.survey = SurveyDocument(
            format_version=1,
            survey_id=new_survey_id(),
            name="S",
            status=SurveyStatus.IN_PROGRESS.value,
            profile="quick",
            profile_config={},
            floor_plan=SurveyPlanSnap(plan_id="plan_vp", revision="t", title="T"),
            floor_id="f1",
            room_ids=["r1"],
            grid_spacing_m=1.5,
            survey_mode=SurveyMode.GUIDED_GRID.value,
            created_at="",
            updated_at="",
            points=[
                SurveyPoint(
                    point_id="p1",
                    floor_id="f1",
                    room_id="r1",
                    x_m=2,
                    y_m=2,
                    label="P1",
                    status=PointStatus.PENDING.value,
                ),
                SurveyPoint(
                    point_id="p2",
                    floor_id="f1",
                    room_id="r1",
                    x_m=4,
                    y_m=3,
                    label="P2",
                    status=PointStatus.PENDING.value,
                ),
            ],
        )

    def test_points_stay_visible_after_sync(self):
        self.map.sync_survey_points(self.survey)
        self.assertEqual(len(self.map._point_items), 2)
        view = self.map.editor.view
        view.setTransform(QTransform.fromScale(3.0, 3.0))
        self.map.sync_survey_points(self.survey)
        self.assertEqual(len(self.map._point_items), 2)

    def test_room_labels_on_survey_overlays(self):
        self.assertGreaterEqual(len(self.map._room_labels), 1)
        self.assertIn("Lab", self.map._room_labels[0]._label.text())

    def test_fit_uses_room_bounds(self):
        from rfatlas.ui.site_survey.fit_bounds import floor_rooms_scene_rect

        floor = self.map._floor
        rect = floor_rooms_scene_rect(floor)
        self.assertIsNotNone(rect)
        self.map.fit_to_plan()
        mapped = self.map.editor.view.mapToScene(
            self.map.editor.view.viewport().rect()
        ).boundingRect()
        self.assertTrue(rect.intersects(mapped))


if __name__ == "__main__":
    unittest.main()