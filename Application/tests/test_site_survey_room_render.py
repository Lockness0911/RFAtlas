"""Site Survey room fill, walls, labels, and heatmap layering."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication

from rfatlas.floorplans.geometry import rect_vertices
from rfatlas.floorplans.models import Floor, FloorPlanDocument, Room
from rfatlas.floorplans.store import FloorPlanStore
from rfatlas.surveys.models import SurveyMode, SurveyStatus, new_survey_id
from rfatlas.surveys.models import FloorPlanSnapshot as SurveyPlanSnap
from rfatlas.surveys.models import SurveyDocument
from rfatlas.surveys.store import SurveyStore
from rfatlas.ui.floor_plan.scene_items import RoomItem
from rfatlas.ui.site_survey.heatmap_layer import blank_heatmap_image, fill_test_gradient
from rfatlas.ui.site_survey.survey_map import SurveyMapWidget
from rfatlas.ui.site_survey.fit_bounds import floor_rooms_scene_rect


def _app():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


class SurveyRoomRenderTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _app()

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_room_r_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.doc = FloorPlanDocument(
            format_version=1,
            plan_id="plan_rr",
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
                            name="Office",
                            shape="rect",
                            vertices=rect_vertices(0, 0, 8, 6),
                        )
                    ],
                )
            ],
        )
        self.map = SurveyMapWidget()
        self.map.resize(800, 600)
        self.map.load_plan(self.doc, "f1")
        QApplication.processEvents()

    def _rooms(self) -> list[RoomItem]:
        return [i for i in self.map.editor.scene.items() if isinstance(i, RoomItem)]

    def test_room_fill_stable_when_marked_selected(self):
        rooms = self._rooms()
        self.assertEqual(1, len(rooms))
        room = rooms[0]
        room.setSelected(True)
        room.apply_survey_display(hide_fill=False)
        self.assertTrue(room._paint_fill)
        brush = room.brush()
        self.assertGreater(brush.color().alpha(), 100)

    def test_heatmap_keeps_fill_walls_and_label(self):
        rooms = self._rooms()
        room = rooms[0]
        rect = floor_rooms_scene_rect(self.map._floor)
        assert rect is not None
        img = blank_heatmap_image(64, 48)
        fill_test_gradient(img)
        self.map.set_heatmap_raster(img, rect)
        QApplication.processEvents()
        self.assertTrue(room._paint_fill)
        self.assertGreaterEqual(len(self.map._room_labels), 1)
        self.assertIn("Office", self.map._room_labels[0]._label.text())
        walls = [i for i in self.map.editor.scene.items() if i.data(0) == "wall"]
        self.assertGreaterEqual(len(walls), 1)
        self.map.clear_heatmap()
        room.apply_survey_display(hide_fill=False)
        self.assertTrue(room._paint_fill)

    def test_mode_switch_preserves_fill(self):
        survey = SurveyDocument(
            format_version=1,
            survey_id=new_survey_id(),
            name="S",
            status=SurveyStatus.DRAFT.value,
            profile="quick",
            profile_config={},
            floor_plan=SurveyPlanSnap(plan_id="plan_rr", revision="t", title="T"),
            floor_id="f1",
            room_ids=["r1"],
            grid_spacing_m=1.5,
            survey_mode=SurveyMode.MANUAL.value,
            created_at="",
            updated_at="",
            points=[],
        )
        FloorPlanStore().save(self.doc)
        SurveyStore().create(survey)
        from rfatlas.ui.site_survey.tab import SiteSurveyTab

        tab = SiteSurveyTab()
        tab.resize(900, 700)
        tab.refresh_plans()
        QApplication.processEvents()
        tab.survey_combo.setCurrentIndex(0)
        QApplication.processEvents()
        for mode in (
            SurveyMode.MANUAL.value,
            SurveyMode.GUIDED_GRID.value,
            SurveyMode.CONTINUOUS_WALK.value,
        ):
            idx = tab.mode_combo.findData(mode)
            tab.mode_combo.setCurrentIndex(idx)
            QApplication.processEvents()
            rooms = [
                i for i in tab.map.editor.scene.items() if isinstance(i, RoomItem)
            ]
            self.assertTrue(rooms[0]._paint_fill)


if __name__ == "__main__":
    unittest.main()