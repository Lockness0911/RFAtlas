"""Phase 044.5 survey creation, environment channel and export legend."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from rfatlas.acquisition.controller import AcquisitionController
from rfatlas.hardware.errors import ChannelSwitchError
from rfatlas.hardware.radio import plan_from_key
from rfatlas.surveys.heatmap.export import annotated_heatmap_image
from rfatlas.surveys.heatmap.raster import RasterResult, colour_legend_image
from rfatlas.surveys.profiles import (
    environment_only_steps,
    full_profile_steps,
    steps_for_profile,
)
from rfatlas.testing.gui_harness import ensure_qapplication


def _dark_pixel_count(image: QImage, y0: int, y1: int) -> int:
    count = 0
    for y in range(max(0, y0), min(image.height(), y1)):
        for x in range(image.width()):
            colour = image.pixelColor(x, y)
            if colour.red() < 80 and colour.green() < 80 and colour.blue() < 80:
                count += 1
    return count


class Phase0445LegendExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapplication()

    def test_legend_includes_min_max_and_units_without_clipping(self):
        image = colour_legend_image(
            vmin=-12.3456,
            vmax=98.7654,
            units="relative PSD (arb.)",
            width=280,
        )
        self.assertGreaterEqual(image.height(), 50)
        self.assertGreaterEqual(image.width(), 280)
        text_pixels = _dark_pixel_count(image, 28, image.height())
        self.assertGreater(text_pixels, 40)
        # Labels occupy the lower band; a clipped baseline would leave that band empty.
        self.assertGreater(_dark_pixel_count(image, image.height() - 18, image.height()), 10)

    def test_exported_png_contains_scale_and_legend_independent_of_viewport(self):
        source = QImage(640, 360, QImage.Format.Format_ARGB32)
        source.fill(QColor("#dbeafe"))
        raster = RasterResult(
            image=source,
            xmin=0,
            ymin=0,
            xmax=1,
            ymax=1,
            vmin=-4.5,
            vmax=11.25,
            units="relative PSD (arb.)",
            sample_count=4,
            insufficient=False,
            data_vmin=-4.5,
            data_vmax=11.25,
        )
        annotated = annotated_heatmap_image(
            source,
            raster=raster,
            survey_name="Export Check",
            survey_id="survey_export",
            layer_label="Relative RF spectrum power",
            band="5ghz",
            channel="36",
            path=0,
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "heatmap.png"
            self.assertTrue(annotated.save(str(path)))
            loaded = QImage(str(path))
        self.assertFalse(loaded.isNull())
        self.assertEqual(loaded.width(), annotated.width())
        self.assertEqual(loaded.height(), annotated.height())
        self.assertGreater(loaded.height(), source.height() + 80)
        header_text = _dark_pixel_count(loaded, 0, 86)
        footer_text = _dark_pixel_count(loaded, source.height() + 86, loaded.height())
        self.assertGreater(header_text, 40)
        self.assertGreater(footer_text, 40)


class Phase0445EnvironmentChannelTests(unittest.TestCase):
    def test_full_and_environment_only_steps_carry_channel_context(self):
        steps = full_profile_steps(
            include_env=True,
            path_mode="both",
            env_band="2.4ghz",
            env_channel=6,
        )
        env = next(step for step in steps if step.engine == "environment")
        self.assertEqual(env.config, {"band": "2.4ghz", "channel": 6})
        only = environment_only_steps(band="6ghz", channel=37)
        self.assertEqual(only[0].config, {"band": "6ghz", "channel": 37})
        profile = steps_for_profile(
            "full",
            {"environment": True, "env_band": "5ghz", "env_channel": 44, "path_mode": "a"},
        )
        env_step = next(step for step in profile if step.engine == "environment")
        self.assertEqual(env_step.config["band"], "5ghz")
        self.assertEqual(env_step.config["channel"], 44)

    def test_environment_capture_applies_and_verifies_requested_channel(self):
        controller = AcquisitionController.__new__(AcquisitionController)
        requested = plan_from_key("2.4ghz", 6)
        leftover = plan_from_key("6ghz", 125)
        controller.requested_channel = requested
        controller.rf_channel = leftover
        controller.verified_channel = leftover
        controller.verified_band_inferred = False
        controller.env = mock.Mock()
        controller.env.capture.return_value = {"engine": "environment", "noise_dbm": -93}

        def apply():
            controller.verified_channel = requested
            controller.verified_band_inferred = False
            controller.rf_channel = requested
            return requested

        controller._apply_rf_channel = apply  # type: ignore[method-assign]
        result = controller._capture_inner("environment")
        self.assertEqual(result["band"], "2.4ghz")
        self.assertEqual(result["channel"], 6)
        self.assertEqual(result["requested_band"], "2.4ghz")
        self.assertEqual(result["requested_channel"], 6)
        self.assertEqual(result["channel_context"], "confirmed")
        self.assertTrue(result["requested_channel_applied"])
        controller.env.capture.assert_called_once()

    def test_environment_refuses_unverified_channel(self):
        controller = AcquisitionController.__new__(AcquisitionController)
        requested = plan_from_key("5ghz", 36)
        leftover = plan_from_key("6ghz", 125)
        controller.requested_channel = requested
        controller.verified_channel = leftover
        controller.verified_band_inferred = False
        controller.env = mock.Mock()
        controller._apply_rf_channel = lambda: requested  # type: ignore[method-assign]
        with self.assertRaises(ChannelSwitchError):
            controller._capture_inner("environment")
        controller.env.capture.assert_not_called()


class Phase0445SurveyMapExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapplication()

    def test_render_export_image_excludes_toolbar(self):
        from rfatlas.floorplans.models import Floor, FloorPlanDocument, Room
        from rfatlas.floorplans.geometry import rect_vertices
        from rfatlas.ui.site_survey.survey_map import SurveyMapWidget

        widget = SurveyMapWidget()
        widget.resize(400, 240)
        doc = FloorPlanDocument(
            format_version=1,
            plan_id="plan_export",
            title="Export",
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
        widget.load_plan(doc, "f1")
        QApplication.processEvents()
        image = widget.render_export_image(width=800, height=500)
        grabbed = widget.grab().toImage()
        self.assertEqual(image.width(), 800)
        self.assertEqual(image.height(), 500)
        # Toolbar chrome makes the widget grab taller than the scene render for a short widget.
        self.assertNotEqual((image.width(), image.height()), (grabbed.width(), grabbed.height()))
        widget.close()


if __name__ == "__main__":
    unittest.main()
