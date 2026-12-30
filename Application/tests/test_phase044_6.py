"""Phase 044.6 heatmap export geometry and measurement label placement."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from rfatlas.floorplans.geometry import rect_vertices
from rfatlas.floorplans.models import Floor, FloorPlanDocument, Room
from rfatlas.surveys.heatmap.export import annotated_heatmap_image
from rfatlas.surveys.heatmap.raster import RasterResult
from rfatlas.surveys.models import PointStatus, SurveyDocument, SurveyMode, SurveyPoint, SurveyStatus
from rfatlas.surveys.models import FloorPlanSnapshot as SurveyPlanSnap
from rfatlas.surveys.models import new_survey_id
from rfatlas.testing.gui_harness import ensure_qapplication
from rfatlas.ui.site_survey.fit_bounds import export_map_pixel_size, floor_plan_scene_rect
from rfatlas.ui.site_survey.items import MeasurementLabelItem
from rfatlas.ui.site_survey.survey_map import SurveyMapWidget


def _content_bbox(image: QImage, *, bg: QColor, tol: int = 12) -> tuple[int, int, int, int] | None:
    min_x, min_y = image.width(), image.height()
    max_x, max_y = -1, -1
    for y in range(image.height()):
        for x in range(image.width()):
            c = image.pixelColor(x, y)
            if (
                abs(c.red() - bg.red()) > tol
                or abs(c.green() - bg.green()) > tol
                or abs(c.blue() - bg.blue()) > tol
            ):
                min_x = min(min_x, x)
                min_y = min(min_y, y)
                max_x = max(max_x, x)
                max_y = max(max_y, y)
    if max_x < 0:
        return None
    return min_x, min_y, max_x, max_y


def _plan(rooms: list[Room], plan_id: str = "plan_0446") -> FloorPlanDocument:
    return FloorPlanDocument(
        format_version=1,
        plan_id=plan_id,
        title="T",
        description="",
        created_at="t",
        updated_at="t",
        coordinate_unit="m",
        coordinate_axes="N/E",
        snap_m=0.25,
        floors=[Floor(floor_id="f1", name="L1", level_index=0, rooms=rooms)],
    )


class Phase0446ExportGeometryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapplication()

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_0446_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)

    def test_portrait_export_is_centred_and_taller_than_wide(self):
        widget = SurveyMapWidget()
        doc = _plan(
            [Room(room_id="r1", name="Hall", shape="rect", vertices=rect_vertices(0, 0, 6, 14))]
        )
        widget.load_plan(doc, "f1")
        QApplication.processEvents()
        image = widget.render_export_image()
        self.assertGreater(image.height(), image.width())
        bbox = _content_bbox(image, bg=QColor("#f8fafc"))
        self.assertIsNotNone(bbox)
        assert bbox is not None
        left, top, right, bottom = bbox
        self.assertLess(abs(left - (image.width() - 1 - right)), 8)
        self.assertLess(abs(top - (image.height() - 1 - bottom)), 8)
        self.assertGreater(left, 8)
        self.assertGreater(top, 8)
        widget.close()

    def test_landscape_export_is_wider_than_tall(self):
        widget = SurveyMapWidget()
        doc = _plan(
            [Room(room_id="r1", name="Loft", shape="rect", vertices=rect_vertices(0, 0, 16, 6))]
        )
        widget.load_plan(doc, "f1")
        image = widget.render_export_image()
        self.assertGreater(image.width(), image.height())
        bbox = _content_bbox(image, bg=QColor("#f8fafc"))
        self.assertIsNotNone(bbox)
        assert bbox is not None
        left, _top, right, _bottom = bbox
        self.assertLess(abs(left - (image.width() - 1 - right)), 8)
        widget.close()

    def test_multiroom_bounds_include_all_rooms(self):
        rooms = [
            Room(room_id="a", name="A", shape="rect", vertices=rect_vertices(0, 0, 4, 4)),
            Room(room_id="b", name="B", shape="rect", vertices=rect_vertices(6, 8, 10, 12)),
        ]
        floor = Floor(floor_id="f1", name="L1", level_index=0, rooms=rooms)
        rect = floor_plan_scene_rect(floor)
        self.assertIsNotNone(rect)
        assert rect is not None
        self.assertGreater(rect.width(), 9)
        self.assertGreater(rect.height(), 11)
        width, height, margin = export_map_pixel_size(rect)
        self.assertGreaterEqual(max(width, height), 1600)
        self.assertGreater(margin, 20)

    def test_explicit_size_still_centres_portrait_plan(self):
        widget = SurveyMapWidget()
        doc = _plan(
            [Room(room_id="r1", name="Hall", shape="rect", vertices=rect_vertices(0, 0, 5, 12))]
        )
        widget.load_plan(doc, "f1")
        image = widget.render_export_image(width=800, height=500)
        self.assertEqual(image.width(), 800)
        self.assertEqual(image.height(), 500)
        bbox = _content_bbox(image, bg=QColor("#f8fafc"))
        self.assertIsNotNone(bbox)
        assert bbox is not None
        left, _top, right, _bottom = bbox
        self.assertLess(abs(left - (image.width() - 1 - right)), 10)
        widget.close()

    def test_labels_are_device_items_and_toggle(self):
        widget = SurveyMapWidget()
        doc = _plan(
            [Room(room_id="r1", name="Lounge", shape="rect", vertices=rect_vertices(0, 0, 8, 6))]
        )
        widget.load_plan(doc, "f1")
        survey = SurveyDocument(
            format_version=1,
            survey_id=new_survey_id(),
            name="S",
            status=SurveyStatus.IN_PROGRESS.value,
            profile="quick",
            profile_config={},
            floor_plan=SurveyPlanSnap(plan_id="plan_0446", revision="t", title="T"),
            floor_id="f1",
            room_ids=["r1"],
            grid_spacing_m=1.5,
            created_at="",
            updated_at="",
            survey_mode=SurveyMode.MANUAL.value,
            points=[
                SurveyPoint(
                    point_id="p1",
                    floor_id="f1",
                    room_id="r1",
                    x_m=1.0,
                    y_m=1.0,
                    label="ST01 - Near",
                    status=PointStatus.COMPLETED.value,
                )
            ],
        )
        widget.sync_survey_points(survey)
        item = widget._point_items["p1"]
        self.assertIsInstance(item._tag, MeasurementLabelItem)
        self.assertTrue(item._tag.isVisible())
        widget.set_labels_visible(False)
        self.assertFalse(item._tag.isVisible())
        widget.set_labels_visible(True)
        self.assertTrue(item._tag.isVisible())
        widget.close()

    def test_annotated_export_keeps_identity_scale_and_notes(self):
        source = QImage(420, 640, QImage.Format.Format_ARGB32)
        source.fill(QColor("#dbeafe"))
        raster = RasterResult(
            image=source,
            xmin=0,
            ymin=0,
            xmax=1,
            ymax=1,
            vmin=20.24,
            vmax=21.2,
            units="relative PSD (arb.)",
            sample_count=9,
            insufficient=True,
            data_vmin=20.24,
            data_vmax=21.2,
            spread_warning="Measured spread is 0.9598 relative PSD (arb.). Automatic colour scaling can exaggerate small differences.",
            measured_cells=12,
            interpolated_cells=40,
            unmeasured_cells=8,
        )
        annotated = annotated_heatmap_image(
            source,
            raster=raster,
            survey_name="Garage Investigation - Baseline 01",
            survey_id="survey_c0c1297240f8",
            layer_label="Relative RF spectrum power",
            band="5ghz",
            channel=None,
            path=None,
            extra_lines=[
                "Sparse coverage: grey cells are inside rooms but outside the interpolation radius of measured points."
            ],
        )
        self.assertGreater(annotated.height(), source.height() + 120)
        self.assertGreaterEqual(annotated.width(), source.width())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "export.png"
            self.assertTrue(annotated.save(str(path)))
            loaded = QImage(str(path))
        self.assertFalse(loaded.isNull())
        dark = 0
        for y in range(min(100, loaded.height())):
            for x in range(loaded.width()):
                c = loaded.pixelColor(x, y)
                if c.red() < 80 and c.green() < 80 and c.blue() < 80:
                    dark += 1
        self.assertGreater(dark, 40)


if __name__ == "__main__":
    unittest.main()
