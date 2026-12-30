"""Heatmap sampling and interpolation."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rfatlas.floorplans.geometry import rect_vertices
from rfatlas.floorplans.models import Floor, Room
from rfatlas.surveys.heatmap.interpolate import interpolate_floor
from rfatlas.surveys.heatmap.layers import value_extractor
from rfatlas.surveys.heatmap.raster import build_heatmap_raster
from rfatlas.surveys.heatmap.path_compare import collect_path_delta_samples
from rfatlas.surveys.heatmap.samples import collect_spatial_samples
from rfatlas.surveys.models import CaptureRecord, PointKind, PointStatus, SurveyPoint
from rfatlas.surveys.models import SurveyDocument, SurveyStatus, new_survey_id
from rfatlas.surveys.models import FloorPlanSnapshot as SurveyPlanSnap
from rfatlas.surveys.persistence import save_capture_payload
from rfatlas.surveys.store import SurveyStore
from rfatlas.surveys.walk import POSITION_CONFIRMED


class SurveyHeatmapTests(unittest.TestCase):

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_hm_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.survey = SurveyDocument(
            format_version=1,
            survey_id=new_survey_id(),
            name="HM",
            status=SurveyStatus.PAUSED.value,
            profile="quick",
            profile_config={},
            floor_plan=SurveyPlanSnap(plan_id="p", revision="t", title="T"),
            floor_id="f1",
            room_ids=["r1"],
            grid_spacing_m=1.5,
            created_at="",
            updated_at="",
            points=[
                SurveyPoint(
                    point_id="p1",
                    floor_id="f1",
                    room_id="r1",
                    x_m=2,
                    y_m=2,
                    label="A",
                    status=PointStatus.COMPLETED.value,
                    point_kind=PointKind.MANUAL.value,
                    user_confirmed_position=True,
                    captures=[],
                ),
            ],
        )
        SurveyStore().create(self.survey)
        rel = save_capture_payload(
            self.survey.survey_id,
            "cap1",
            {"engine": "rf_psd", "band": "2.4ghz", "channel": 6, "power": [1.0, 2.0, 3.0]},
        )
        self.survey.points[0].captures.append(
            CaptureRecord(
                capture_id="cap1",
                engine="rf_psd",
                path=0,
                band="2.4ghz",
                channel="6",
                ts="t",
                status="completed",
                payload_relpath=rel,
            )
        )
        SurveyStore().save(self.survey)

    def test_collect_and_interpolate(self):
        ext = value_extractor("rf_relative_power")
        samples = collect_spatial_samples(self.survey, ext)
        self.assertEqual(1, len(samples))
        floor = Floor(
            floor_id="f1",
            name="L1",
            level_index=0,
            rooms=[
                Room(
                    room_id="r1",
                    name="R",
                    shape="rect",
                    vertices=rect_vertices(0, 0, 6, 5),
                )
            ],
        )
        grid = interpolate_floor(floor, samples)
        raster = build_heatmap_raster(grid)
        self.assertGreater(raster.sample_count, 0)

    def test_unlocated_walk_skipped(self):
        stream = SurveyPoint(
            point_id="ws",
            floor_id="f1",
            room_id="",
            x_m=0,
            y_m=0,
            label="stream",
            point_kind=PointKind.WALK_STREAM.value,
            captures=[
                CaptureRecord(
                    capture_id="c2",
                    engine="rf_psd",
                    path=0,
                    band="2.4ghz",
                    channel="6",
                    ts="t",
                    status="completed",
                    payload_relpath=save_capture_payload(
                        self.survey.survey_id,
                        "cap2",
                        {"engine": "rf_psd", "power": [1, 1, 1]},
                    ),
                    config={
                        "position_quality": "unlocated",
                        "position_x_m": None,
                        "position_y_m": None,
                    },
                )
            ],
        )
        self.survey.points.append(stream)
        ext = value_extractor("rf_relative_power")
        samples = collect_spatial_samples(self.survey, ext)
        self.assertEqual(1, len(samples))

    def test_latest_capture_kept_and_distant_paths_not_paired(self):
        rel_old = save_capture_payload(
            self.survey.survey_id,
            "cap_old",
            {"engine": "rf_psd", "band": "2.4ghz", "channel": 6, "power": [1.0, 2.0, 3.0]},
        )
        rel_new = save_capture_payload(
            self.survey.survey_id,
            "cap_new",
            {"engine": "rf_psd", "band": "2.4ghz", "channel": 6, "power": [4.0, 5.0, 6.0]},
        )
        rel_b = save_capture_payload(
            self.survey.survey_id,
            "cap_b",
            {"engine": "rf_psd", "band": "2.4ghz", "channel": 6, "power": [2.0, 2.0, 2.0]},
        )
        pt = self.survey.points[0]
        pt.captures[0].ts = "2026-12-27T14:00:00+00:00"
        pt.captures.extend(
            [
                CaptureRecord(
                    capture_id="cap_old",
                    engine="rf_psd",
                    path=0,
                    band="2.4ghz",
                    channel="6",
                    ts="2026-12-27T15:00:00+00:00",
                    status="completed",
                    payload_relpath=rel_old,
                ),
                CaptureRecord(
                    capture_id="cap_new",
                    engine="rf_psd",
                    path=0,
                    band="2.4ghz",
                    channel="6",
                    ts="2026-12-27T18:00:00+00:00",
                    status="completed",
                    payload_relpath=rel_new,
                ),
                CaptureRecord(
                    capture_id="cap_b",
                    engine="rf_psd",
                    path=1,
                    band="2.4ghz",
                    channel="6",
                    ts="2026-12-27T18:05:00+00:00",
                    status="completed",
                    payload_relpath=rel_b,
                ),
            ]
        )
        ext = value_extractor("rf_relative_power")
        path_a = collect_spatial_samples(self.survey, ext, path_filter=0)
        self.assertEqual(1, len(path_a))
        self.assertEqual("2026-12-27T18:00:00+00:00", path_a[0].captured_at)
        deltas = collect_path_delta_samples(self.survey, ext)
        self.assertEqual(1, len(deltas))
        pt.captures[-1].ts = "2026-12-28T03:00:00+00:00"
        self.assertEqual([], collect_path_delta_samples(self.survey, ext))


if __name__ == "__main__":
    unittest.main()