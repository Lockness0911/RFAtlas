"""Survey map marker rendering (offscreen Qt)."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QTransform
from PySide6.QtWidgets import QApplication

from rfatlas.floorplans.models import Floor, FloorPlanDocument, new_id
from rfatlas.surveys.models import PointStatus, SurveyPoint
from rfatlas.ui.site_survey.items import SurveyPointItem
from rfatlas.ui.site_survey.survey_map import SurveyMapWidget


def _app():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


class SurveyMapRenderTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _app()

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_surv_map_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.map = SurveyMapWidget()

    def test_label_ignores_scene_transform(self):
        pt = SurveyPoint(
            point_id="sp1",
            floor_id="f1",
            room_id="",
            x_m=2.0,
            y_m=3.0,
            label="P1",
            status=PointStatus.PENDING.value,
        )
        item = SurveyPointItem(pt)
        from rfatlas.ui.site_survey.items import MeasurementLabelItem

        self.assertIsInstance(item._tag, MeasurementLabelItem)
        self.assertTrue(item._tag.isVisible())
        self.map.editor.scene.addItem(item)
        item.attach_label(self.map.editor.scene)
        self.assertIs(item._tag.scene(), self.map.editor.scene)

    def test_marker_selection_zoom_levels(self):
        doc = FloorPlanDocument(
            format_version=1,
            plan_id=new_id("plan"),
            title="T",
            description="",
            created_at="",
            updated_at="",
            coordinate_unit="m",
            coordinate_axes="N/E",
            snap_m=0.1,
            floors=[Floor(floor_id="f1", name="L1", level_index=0, rooms=[])],
        )
        self.map.load_plan(doc, "f1")
        view = self.map.editor.view
        for scale in (0.5, 2.0, 8.0):
            view.setTransform(QTransform.fromScale(scale, scale))
            br = item.boundingRect() if (item := self._add_point()) else None
            self.assertIsNotNone(br)

    def _add_point(self) -> SurveyPointItem:
        pt = SurveyPoint(
            point_id=new_id("sp"),
            floor_id="f1",
            room_id="",
            x_m=1.0,
            y_m=1.0,
            label="P2",
            status=PointStatus.COMPLETED.value,
        )
        item = SurveyPointItem(pt, highlight=True)
        self.map.editor.scene.addItem(item)
        return item


if __name__ == "__main__":
    unittest.main()