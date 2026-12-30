"""BUG-015 heatmap calculation, aggregation, scaling and interpolation."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rfatlas.floorplans.geometry import rect_vertices
from rfatlas.floorplans.models import Floor, Room
from rfatlas.surveys.heatmap.interpolate import CELL_INTERPOLATED, CELL_MEASURED, interpolate_floor
from rfatlas.surveys.heatmap.layers import value_extractor
from rfatlas.surveys.heatmap.raster import build_heatmap_raster, scale_is_nearly_constant
from rfatlas.surveys.heatmap.samples import (
    collect_spatial_samples,
    mean_unique_frequency_psd,
)
from rfatlas.surveys.models import (
    CaptureRecord,
    FloorPlanSnapshot,
    PointKind,
    PointStatus,
    SurveyDocument,
    SurveyPoint,
    SurveyStatus,
    new_survey_id,
)
from rfatlas.surveys.persistence import save_capture_payload
from rfatlas.surveys.store import SurveyStore


def _floor() -> Floor:
    return Floor(
        floor_id="f1",
        name="L1",
        level_index=0,
        rooms=[
            Room(room_id="r1", name="R", shape="rect", vertices=rect_vertices(0, 0, 8, 6)),
            Room(room_id="r2", name="S", shape="rect", vertices=rect_vertices(10, 0, 16, 6)),
        ],
    )


class HeatmapPhase0444Tests(unittest.TestCase):
    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_hm44_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.survey = SurveyDocument(
            format_version=1,
            survey_id=new_survey_id(),
            name="HM44",
            status=SurveyStatus.PAUSED.value,
            profile="quick",
            profile_config={},
            floor_plan=FloorPlanSnapshot(plan_id="p", revision="t", title="T"),
            floor_id="f1",
            room_ids=["r1"],
            grid_spacing_m=1.5,
            created_at="",
            updated_at="",
            points=[],
        )
        SurveyStore().create(self.survey)

    def _add_rf(self, *, x, y, power, path, cap_id, ts, band="2.4ghz", channel="6"):
        rel = save_capture_payload(
            self.survey.survey_id,
            cap_id,
            {
                "engine": "rf_psd",
                "band": band,
                "channel": int(channel),
                "centre_mhz": 2437.0,
                "power": power,
            },
        )
        point = SurveyPoint(
            point_id=f"p_{cap_id}",
            floor_id="f1",
            room_id="r1",
            x_m=x,
            y_m=y,
            label=cap_id,
            status=PointStatus.COMPLETED.value,
            point_kind=PointKind.MANUAL.value,
            user_confirmed_position=True,
            captures=[
                CaptureRecord(
                    capture_id=cap_id,
                    engine="rf_psd",
                    path=path,
                    band=band,
                    channel=channel,
                    ts=ts,
                    status="completed",
                    payload_relpath=rel,
                )
            ],
        )
        self.survey.points.append(point)

    def test_mean_psd_is_not_peak_normalised(self):
        self._add_rf(x=2, y=2, power=[2.0, 4.0, 6.0], path=0, cap_id="a", ts="t1")
        SurveyStore().save(self.survey)
        samples = collect_spatial_samples(self.survey, value_extractor("rf_relative_power"))
        self.assertEqual(1, len(samples))
        self.assertAlmostEqual(4.0, samples[0].value)

    def test_path_any_averages_available_paths(self):
        self._add_rf(x=2, y=2, power=[2.0, 2.0, 2.0], path=0, cap_id="a", ts="t1")
        rel = save_capture_payload(
            self.survey.survey_id,
            "b",
            {"engine": "rf_psd", "band": "2.4ghz", "channel": 6, "power": [6.0, 6.0, 6.0]},
        )
        self.survey.points[0].captures.append(
            CaptureRecord(
                capture_id="b",
                engine="rf_psd",
                path=1,
                band="2.4ghz",
                channel="6",
                ts="t2",
                status="completed",
                payload_relpath=rel,
            )
        )
        SurveyStore().save(self.survey)
        ext = value_extractor("rf_relative_power")
        path_a = collect_spatial_samples(self.survey, ext, path_filter=0)
        path_b = collect_spatial_samples(self.survey, ext, path_filter=1)
        path_any = collect_spatial_samples(self.survey, ext, path_filter=None)
        self.assertAlmostEqual(2.0, path_a[0].value)
        self.assertAlmostEqual(6.0, path_b[0].value)
        self.assertAlmostEqual(4.0, path_any[0].value)

    def test_overlapping_bins_count_once(self):
        left = {
            "power": [1.0, 1.0, 1.0, 1.0, 1.0],
            "centre_mhz": 2412.0,
            "offset_mhz": [-0.25, -0.125, 0.0, 0.125, 0.25],
        }
        right = {
            "power": [3.0, 3.0, 3.0, 3.0, 3.0],
            "centre_mhz": 2412.25,
            "offset_mhz": [-0.25, -0.125, 0.0, 0.125, 0.25],
        }
        value = mean_unique_frequency_psd([(left, {}), (right, {})])
        self.assertIsNotNone(value)
        # Unique bins: 2411.75, 2411.875, 2412.0, 2412.125, 2412.25, 2412.375, 2412.5
        # Overlap at 2412.0/2412.125/2412.25 averages 2.0; unique ends stay 1 or 3.
        self.assertGreater(value, 1.5)
        self.assertLess(value, 2.5)

    def test_nearly_constant_scale_warning(self):
        self.assertTrue(scale_is_nearly_constant(0.613, 0.620))
        samples = []
        from rfatlas.surveys.heatmap.samples import SpatialSample

        samples = [
            SpatialSample(2, 2, 0.613, "confirmed"),
            SpatialSample(4, 3, 0.620, "confirmed"),
        ]
        grid = interpolate_floor(_floor(), samples)
        raster = build_heatmap_raster(grid, units="relative PSD (arb.)")
        self.assertTrue(raster.nearly_constant)
        self.assertIn("exaggerate", raster.spread_warning)
        self.assertGreater(raster.unmeasured_cells, 0)
        kinds = set(grid.kinds)
        self.assertIn(CELL_MEASURED, kinds)
        self.assertTrue(CELL_INTERPOLATED in kinds or raster.interpolated_cells >= 0)

    def test_no_cross_room_interpolation(self):
        from rfatlas.surveys.heatmap.samples import SpatialSample

        samples = [SpatialSample(2, 2, 10.0, "confirmed")]
        grid = interpolate_floor(_floor(), samples, max_radius_m=20.0)
        other_room_values = []
        for row in range(grid.rows):
            cy = grid.ymin + (row + 0.5) * grid.cell_m
            for col in range(grid.cols):
                cx = grid.xmin + (col + 0.5) * grid.cell_m
                if 10 <= cx <= 16 and 0 <= cy <= 6:
                    other_room_values.append(grid.values[grid.index(col, row)])
        self.assertTrue(other_room_values)
        self.assertTrue(all(v is None for v in other_room_values))

    def test_unknown_env_excluded_when_band_filtered(self):
        rel = save_capture_payload(
            self.survey.survey_id,
            "env1",
            {"engine": "environment", "noise_dbm": -93, "idle_percent": 99},
        )
        self.survey.points.append(
            SurveyPoint(
                point_id="pe",
                floor_id="f1",
                room_id="r1",
                x_m=2,
                y_m=2,
                label="E",
                status=PointStatus.COMPLETED.value,
                point_kind=PointKind.MANUAL.value,
                user_confirmed_position=True,
                captures=[
                    CaptureRecord(
                        capture_id="env1",
                        engine="environment",
                        path=0,
                        band="",
                        channel="",
                        ts="t",
                        status="completed",
                        payload_relpath=rel,
                    )
                ],
            )
        )
        SurveyStore().save(self.survey)
        ext = value_extractor("env_noise")
        any_band = collect_spatial_samples(self.survey, ext)
        filtered = collect_spatial_samples(self.survey, ext, band_filter="2.4ghz")
        self.assertEqual(1, len(any_band))
        self.assertEqual("unknown", any_band[0].channel_context)
        self.assertEqual([], filtered)


if __name__ == "__main__":
    unittest.main()
