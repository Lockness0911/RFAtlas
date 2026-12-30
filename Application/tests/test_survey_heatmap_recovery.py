"""Recover Baseline 01 heatmaps from linked session RF without rewriting originals."""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rfatlas.floorplans.store import FloorPlanStore
from rfatlas.surveys.compare import survey_filter_choices
from rfatlas.surveys.heatmap.interpolate import interpolate_floor
from rfatlas.surveys.heatmap.layers import value_extractor
from rfatlas.surveys.heatmap.raster import build_heatmap_raster
from rfatlas.surveys.heatmap.recover import associate_scan_records, capture_has_raw_measurement
from rfatlas.surveys.heatmap.samples import collect_spatial_samples
from rfatlas.surveys.profiles import remaining_steps_with_raw, steps_for_profile
from rfatlas.surveys.reports import measurement_rows
from rfatlas.surveys.store import SurveyStore


USER_ROOT = Path(__file__).resolve().parents[2]
SURVEY_ID = "survey_c0c1297240f8"
SESSION_ID = "session_20261228_023109_dc6f2983"
PLAN_ID = "floorplan_01a59daac9b7"
EXPECTED_PLAN = "20119d274ab97e95a8f482be973a6cc0296ce58017eca3bf9744ca04f1d4c4f4"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class BaselineHeatmapRecoveryTests(unittest.TestCase):
    def setUp(self):
        self._survey_path = USER_ROOT / "Data" / "Surveys" / SURVEY_ID / "survey.json"
        self._plan_path = USER_ROOT / "Data" / "FloorPlans" / PLAN_ID / "plan.json"
        self._session_dir = USER_ROOT / "Data" / "Sessions" / SESSION_ID
        if not self._survey_path.is_file() or not self._session_dir.is_dir():
            self.skipTest("Baseline 01 survey/session not present")
        self._orig_survey = _digest(self._survey_path)
        self._orig_plan = _digest(self._plan_path)
        self._orig_manifest = _digest(self._session_dir / "manifest.json")
        self._orig_meas = len(list((self._session_dir / "measurements").glob("m_*.json")))
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_bl_"))
        shutil.copytree(
            USER_ROOT / "Data" / "Surveys" / SURVEY_ID,
            self._root / "Data" / "Surveys" / SURVEY_ID,
        )
        shutil.copytree(
            self._session_dir,
            self._root / "Data" / "Sessions" / SESSION_ID,
        )
        shutil.copytree(
            USER_ROOT / "Data" / "FloorPlans" / PLAN_ID,
            self._root / "Data" / "FloorPlans" / PLAN_ID,
        )
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(self._assert_originals_untouched)
        self.survey = SurveyStore().load(SURVEY_ID)

    def _assert_originals_untouched(self) -> None:
        self.assertEqual(EXPECTED_PLAN, self._orig_plan)
        self.assertEqual(self._orig_survey, _digest(self._survey_path))
        self.assertEqual(self._orig_plan, _digest(self._plan_path))
        self.assertEqual(self._orig_manifest, _digest(self._session_dir / "manifest.json"))
        meas = list((self._session_dir / "measurements").glob("m_*.json"))
        self.assertEqual(self._orig_meas, len(meas))
        self.assertEqual(9, len(self.survey.points))

    def test_remaining_steps_require_raw_path_a(self):
        steps = steps_for_profile("full", {"path_mode": "both", "path_b": True, "environment": True})
        st01 = self.survey.points[0]
        remaining = remaining_steps_with_raw(
            steps,
            st01.captures,
            has_raw=lambda cap: capture_has_raw_measurement(self.survey, cap),
        )
        self.assertFalse(any(s.engine == "survey_band_scan" and s.path == 0 for s in remaining))

        st03 = self.survey.points[1]
        remaining_st03 = remaining_steps_with_raw(
            steps,
            st03.captures,
            has_raw=lambda cap: capture_has_raw_measurement(self.survey, cap),
        )
        self.assertFalse(any(s.engine == "survey_band_scan" and s.path == 0 for s in remaining_st03))
        self.assertFalse(any(s.engine == "environment" for s in remaining_st03))
        self.assertFalse(any(s.engine == "survey_band_scan" and s.path == 1 for s in remaining_st03))

        hw03 = next(p for p in self.survey.points if p.label.startswith("HW03"))
        remaining_hw03 = remaining_steps_with_raw(
            steps,
            hw03.captures,
            has_raw=lambda cap: capture_has_raw_measurement(self.survey, cap),
        )
        self.assertFalse(any(s.engine == "survey_band_scan" and s.path == 0 for s in remaining_hw03))
        self.assertFalse(any(s.engine == "environment" for s in remaining_hw03))
        self.assertFalse(any(s.engine == "survey_band_scan" and s.path == 1 for s in remaining_hw03))

    def test_recovers_path_a_heatmaps_without_fabricating_st01(self):
        recovered = associate_scan_records(self.survey)
        st01 = self.survey.points[0]
        self.assertEqual(st01.label.split()[0], "ST01")
        st01_path_a_caps = [
            c for c in st01.captures if c.engine == "survey_band_scan" and c.path == 0
        ]
        self.assertFalse(recovered.get(st01_path_a_caps[0].capture_id))
        self.assertTrue(recovered.get(st01_path_a_caps[-1].capture_id))
        associated_ids = [id(r) for recs in recovered.values() for r in recs]
        self.assertEqual(len(associated_ids), len(set(associated_ids)))

        path_a_with_raw = [
            cap
            for pt in self.survey.points
            for cap in pt.captures
            if cap.engine == "survey_band_scan"
            and cap.path == 0
            and recovered.get(cap.capture_id)
        ]
        self.assertEqual(9, len(path_a_with_raw))
        self.assertTrue(all(len(recovered[c.capture_id]) == 60 for c in path_a_with_raw))

        path_b_with_raw = [
            cap
            for pt in self.survey.points
            for cap in pt.captures
            if cap.engine == "survey_band_scan"
            and cap.path == 1
            and recovered.get(cap.capture_id)
        ]
        self.assertEqual(9, len(path_b_with_raw))
        self.assertTrue(all(len(recovered[c.capture_id]) == 60 for c in path_b_with_raw))

        ext = value_extractor("rf_relative_power")
        plan = FloorPlanStore().load(PLAN_ID)
        floor = plan.active_floor(self.survey.floor_id)
        self.assertIsNotNone(floor)
        for band in ("2.4ghz", "5ghz", "6ghz"):
            samples = collect_spatial_samples(
                self.survey, ext, band_filter=band, path_filter=0
            )
            self.assertEqual(9, len(samples), band)
            self.assertTrue(all(s.path == 0 for s in samples))
            self.assertTrue(all(s.captured_at for s in samples))
            grid = interpolate_floor(floor, samples)
            raster = build_heatmap_raster(grid)
            self.assertGreater(raster.sample_count, 0, band)

        path_b_samples = collect_spatial_samples(self.survey, ext, path_filter=1)
        self.assertEqual(9, len(path_b_samples))
        path_any = collect_spatial_samples(self.survey, ext, path_filter=None)
        path_a = collect_spatial_samples(self.survey, ext, path_filter=0)
        self.assertEqual(9, len(path_any))
        self.assertNotEqual(
            [round(s.value, 6) for s in path_any],
            [round(s.value, 6) for s in path_a],
        )
        env_samples = collect_spatial_samples(self.survey, value_extractor("env_noise"))
        self.assertEqual(9, len(env_samples))

        choices = survey_filter_choices(self.survey)
        self.assertIn("2.4ghz", choices["bands"])
        self.assertIn(0, choices["paths"])
        self.assertIn(1, choices["paths"])

        rows = measurement_rows(self.survey)
        recovered_rows = [
            r
            for r in rows
            if r["engine"] == "survey_band_scan"
            and r["status"] == "completed"
            and r["rf_relative_power"] != ""
        ]
        self.assertEqual(18, len(recovered_rows))
        self.assertTrue(all(r["timestamp"] for r in recovered_rows))


if __name__ == "__main__":
    unittest.main()
