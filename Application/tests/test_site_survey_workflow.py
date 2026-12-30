"""Survey selection and controls via real combo workflow (no internal _survey hacks)."""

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
from rfatlas.surveys.models import SurveyMode, SurveyStatus, new_survey_id
from rfatlas.surveys.models import FloorPlanSnapshot as SurveyPlanSnap
from rfatlas.surveys.models import SurveyDocument
from rfatlas.surveys.store import SurveyStore
from rfatlas.ui.acquisition_runtime import AcquisitionRuntimeState
from rfatlas.ui.site_survey.tab import SiteSurveyTab


def _app():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


class SurveyWorkflowTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _app()

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_wf_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        plan = FloorPlanDocument(
            format_version=1,
            plan_id="plan_wf",
            title="Home",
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
                            name="Lounge",
                            shape="rect",
                            vertices=rect_vertices(0, 0, 8, 6),
                        )
                    ],
                )
            ],
        )
        FloorPlanStore().save(plan)
        SurveyStore().create(
            SurveyDocument(
                format_version=1,
                survey_id=new_survey_id(),
                name="Test 2",
                status=SurveyStatus.PAUSED.value,
                profile="quick",
                profile_config={"band": "2.4ghz", "channel": 6},
                floor_plan=SurveyPlanSnap(
                    plan_id=plan.plan_id, revision="t", title="Home"
                ),
                floor_id="f1",
                room_ids=["r1"],
                grid_spacing_m=1.5,
                survey_mode=SurveyMode.CONTINUOUS_WALK.value,
                created_at="",
                updated_at="",
                points=[],
            )
        )
        self.tab = SiteSurveyTab()
        self.tab.apply_acquisition_runtime(AcquisitionRuntimeState())
        self.tab.resize(1024, 768)
        QApplication.processEvents()
        QTimer.singleShot(0, lambda: None)
        QApplication.processEvents()

    def test_combo_loads_survey_and_enables_start(self):
        idx = self.tab.survey_combo.findText("Test 2")
        self.assertGreaterEqual(idx, 0)
        self.tab.survey_combo.setCurrentIndex(idx)
        QApplication.processEvents()
        self.assertIsNotNone(self.tab._survey)
        self.assertEqual(self.tab._survey.name, "Test 2")
        self.assertIn("Test 2", self.tab.status.text())
        self.assertNotIn("Select or create", self.tab.status.text())
        self.tab.apply_acquisition_runtime(AcquisitionRuntimeState())
        self.assertTrue(self.tab.btn_walk_start.isEnabled())

    def test_map_fit_covers_viewport(self):
        self.tab.survey_combo.setCurrentIndex(0)
        QApplication.processEvents()
        view = self.tab.map.editor.view
        scene_rect = view.mapToScene(view.viewport().rect()).boundingRect()
        from rfatlas.ui.site_survey.fit_bounds import floor_rooms_scene_rect

        rooms = floor_rooms_scene_rect(self.tab.map._floor)
        self.assertIsNotNone(rooms)
        inter = scene_rect.intersected(rooms)
        self.assertGreater(inter.width(), rooms.width() * 0.35)

    def test_room_name_overlay_visible(self):
        self.tab.survey_combo.setCurrentIndex(0)
        QApplication.processEvents()
        self.assertGreaterEqual(len(self.tab.map._room_labels), 1)
        self.assertIn("Lounge", self.tab.map._room_labels[0]._label.text())


if __name__ == "__main__":
    unittest.main()