"""Historical survey comparison and report export."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rfatlas.floorplans.geometry import rect_vertices
from rfatlas.floorplans.models import Floor, FloorPlanDocument, Room
from rfatlas.floorplans.store import FloorPlanStore
from rfatlas.surveys.compare import assess_compatibility, compare_surveys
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
from rfatlas.surveys.reports import (
    build_html_report,
    export_html_report,
    export_measurements_csv,
    export_report_pngs,
)
from rfatlas.surveys.store import SurveyStore


def _plan() -> FloorPlanDocument:
    return FloorPlanDocument(
        format_version=1,
        plan_id="plan_cmp",
        title="Compare House",
        description="",
        created_at="t0",
        updated_at="t0",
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


def _survey(name: str, *, plan_id: str = "plan_cmp", revision: str = "t0") -> SurveyDocument:
    return SurveyDocument(
        format_version=1,
        survey_id=new_survey_id(),
        name=name,
        status=SurveyStatus.PAUSED.value,
        profile="quick",
        profile_config={"band": "2.4ghz", "channel": 6, "path": 0},
        floor_plan=FloorPlanSnapshot(plan_id=plan_id, revision=revision, title="Compare House"),
        floor_id="f1",
        room_ids=["r1"],
        grid_spacing_m=1.5,
        survey_mode="manual",
        created_at="2026-01-01T00:00:00+00:00",
        updated_at="2026-01-01T01:00:00+00:00",
        points=[],
    )


def _add_capture(survey: SurveyDocument, *, x: float, y: float, power: list[float], cap_id: str, quality: str = "confirmed"):
    rel = save_capture_payload(
        survey.survey_id,
        cap_id,
        {"engine": "rf_psd", "band": "2.4ghz", "channel": 6, "power": power},
    )
    survey.points.append(
        SurveyPoint(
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
                    path=0,
                    band="2.4ghz",
                    channel="6",
                    ts="t",
                    status="completed",
                    payload_relpath=rel,
                    config={"position_quality": quality},
                )
            ],
        )
    )


class SurveyCompareTests(unittest.TestCase):

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_cmp_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(self._cleanup)
        self.plan = _plan()
        FloorPlanStore().save(self.plan)
        self.base = _survey("Baseline")
        self.other = _survey("Later")
        SurveyStore().create(self.base)
        SurveyStore().create(self.other)
        _add_capture(self.base, x=2, y=2, power=[1.0, 2.0, 3.0], cap_id="b1")
        _add_capture(self.base, x=6, y=4, power=[2.0, 2.0, 2.0], cap_id="b2")
        _add_capture(self.other, x=2, y=2, power=[3.0, 6.0, 9.0], cap_id="c1")
        _add_capture(self.other, x=6, y=4, power=[4.0, 4.0, 4.0], cap_id="c2")
        SurveyStore().save(self.base)
        SurveyStore().save(self.other)
        self.floor = self.plan.floors[0]

    def _cleanup(self):
        import shutil

        shutil.rmtree(self._root, ignore_errors=True)

    def test_shared_scale_and_difference(self):
        result = compare_surveys(
            self.base,
            self.other,
            baseline_floor=self.floor,
            comparison_floor=self.floor,
            baseline_plan=self.plan,
            comparison_plan=self.plan,
        )
        self.assertTrue(result.compatibility.difference_allowed)
        self.assertIsNotNone(result.shared_vmin)
        self.assertEqual(result.baseline.raster.vmin, result.shared_vmin)
        self.assertEqual(result.comparison.raster.vmax, result.shared_vmax)
        self.assertIsNotNone(result.difference_raster)
        self.assertGreater(result.baseline.stats[0].count, 0)
        env = next(s for s in result.baseline.stats if s.layer_id == "env_noise")
        self.assertFalse(env.recorded)
        delta = next(d for d in result.layer_deltas if d["layer_id"] == "env_noise")
        self.assertIsNone(delta["mean_delta"])
        rf_delta = next(d for d in result.layer_deltas if d["layer_id"] == "rf_relative_power")
        self.assertIsNotNone(rf_delta["mean_delta"])

    def test_different_plans_block_difference(self):
        other = _survey("Other plan", plan_id="plan_other")
        compat = assess_compatibility(
            self.base,
            other,
            baseline_floor=self.floor,
            comparison_floor=self.floor,
        )
        self.assertFalse(compat.difference_allowed)
        self.assertTrue(compat.blockers)

    def test_revision_and_config_warnings(self):
        other = _survey("Rev", revision="t1")
        other.profile_config = {"band": "5ghz", "channel": 36, "path": 0}
        compat = assess_compatibility(
            self.base,
            other,
            baseline_floor=self.floor,
            comparison_floor=self.floor,
        )
        joined = " ".join(compat.warnings)
        self.assertIn("revision", joined.lower())
        self.assertIn("configuration", joined.lower())

    def test_reports_omit_missing_values(self):
        result = compare_surveys(
            self.base,
            self.other,
            baseline_floor=self.floor,
            comparison_floor=self.floor,
        )
        html = build_html_report(
            self.base,
            baseline_floor=self.floor,
            baseline_plan=self.plan,
            comparison=self.other,
            comparison_result=result,
        )
        self.assertIn("not calibrated", html.lower())
        self.assertIn("Not recorded", html)
        self.assertIn("Lounge", html)
        out = self._root / "report.html"
        export_html_report(out, html)
        self.assertGreater(out.stat().st_size, 200)
        csv_path = self._root / "meas.csv"
        export_measurements_csv(csv_path, [self.base, self.other])
        text = csv_path.read_text(encoding="utf-8")
        self.assertIn("rf_relative_power", text)
        self.assertIn("env_noise", text)
        pngs = export_report_pngs(
            self._root / "png",
            baseline_raster=result.baseline.raster,
            comparison_raster=result.comparison.raster,
            difference_raster=result.difference_raster,
        )
        self.assertEqual(3, len(pngs))
        for path in pngs:
            self.assertGreater(path.stat().st_size, 50)


if __name__ == "__main__":
    unittest.main()
