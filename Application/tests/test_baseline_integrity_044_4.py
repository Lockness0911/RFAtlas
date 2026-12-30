"""Read-only integrity audit of Garage Investigation - Baseline 01."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from rfatlas.surveys.compare import unique_completed_environment_captures
from rfatlas.surveys.heatmap.recover import associate_scan_records, restored_payload
from rfatlas.surveys.store import SurveyStore


USER_ROOT = Path(__file__).resolve().parents[2]
SURVEY_ID = "survey_c0c1297240f8"
SESSION_ID = "session_20261228_023109_dc6f2983"
PLAN_ID = "floorplan_01a59daac9b7"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class BaselineIntegrity0444Tests(unittest.TestCase):
    def setUp(self):
        self.survey_path = USER_ROOT / "Data" / "Surveys" / SURVEY_ID / "survey.json"
        self.plan_path = USER_ROOT / "Data" / "FloorPlans" / PLAN_ID / "plan.json"
        self.session_dir = USER_ROOT / "Data" / "Sessions" / SESSION_ID
        if not self.survey_path.is_file() or not self.session_dir.is_dir():
            self.skipTest("Baseline 01 not present")
        self.orig_survey = _digest(self.survey_path)
        self.orig_plan = _digest(self.plan_path)
        self.orig_manifest = _digest(self.session_dir / "manifest.json")
        self.orig_meas = len(list((self.session_dir / "measurements").glob("m_*.json")))
        self.root = Path(tempfile.mkdtemp(prefix="rfatlas_aud_"))
        shutil.copytree(USER_ROOT / "Data" / "Surveys" / SURVEY_ID, self.root / "Data" / "Surveys" / SURVEY_ID)
        shutil.copytree(self.session_dir, self.root / "Data" / "Sessions" / SESSION_ID)
        shutil.copytree(USER_ROOT / "Data" / "FloorPlans" / PLAN_ID, self.root / "Data" / "FloorPlans" / PLAN_ID)
        self.env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self.root)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(self._untouched)

    def _untouched(self) -> None:
        self.assertEqual(self.orig_survey, _digest(self.survey_path))
        self.assertEqual(self.orig_plan, _digest(self.plan_path))
        self.assertEqual(self.orig_manifest, _digest(self.session_dir / "manifest.json"))
        self.assertEqual(
            self.orig_meas,
            len(list((self.session_dir / "measurements").glob("m_*.json"))),
        )

    def test_baseline_counts_and_associations(self):
        survey = SurveyStore().load(SURVEY_ID)
        self.assertEqual(9, len(survey.points))
        self.assertTrue(all(p.status == "completed" for p in survey.points))
        recovered = associate_scan_records(survey)
        path_counts = Counter()
        bins = 0
        bands = Counter()
        associated_ids = []
        raw_captures = Counter()
        for pt in survey.points:
            paths = {
                cap.path
                for cap in pt.captures
                if cap.engine == "survey_band_scan" and cap.status == "completed"
            }
            self.assertEqual({0, 1}, paths, pt.label)
            for cap in pt.captures:
                if cap.engine != "survey_band_scan" or cap.status != "completed":
                    continue
                records = recovered.get(cap.capture_id) or []
                if not records:
                    continue
                self.assertEqual(60, len(records), cap.capture_id)
                raw_captures[cap.path] += 1
                path_counts[cap.path] += len(records)
                for record in records:
                    associated_ids.append(id(record))
                    payload, meta = restored_payload(record)
                    power = payload.get("power")
                    if power is None:
                        power = []
                    elif hasattr(power, "tolist"):
                        power = power.tolist()
                    bins += len(power)
                    bands[str(payload.get("band") or meta.get("band") or "")] += 1
                    self.assertIsNotNone(payload.get("centre_mhz") or meta.get("centre_mhz"))
                    self.assertTrue(cap.ts)
        self.assertEqual(len(associated_ids), len(set(associated_ids)))
        self.assertEqual(9, raw_captures[0])
        self.assertEqual(9, raw_captures[1])
        self.assertEqual(540, path_counts[0])
        self.assertEqual(540, path_counts[1])
        self.assertEqual(1080, path_counts[0] + path_counts[1])
        self.assertEqual(345600, bins)
        env_records = [
            cap
            for pt in survey.points
            for cap in pt.captures
            if cap.engine == "environment"
        ]
        unique_env = unique_completed_environment_captures(survey)
        self.assertEqual(9, len(unique_env))
        self.assertGreaterEqual(len(env_records), 9)
        session_meas = list((self.root / "Data" / "Sessions" / SESSION_ID / "measurements").glob("m_*.json"))
        self.assertEqual(1092, len(session_meas))
        manifest = json.loads((self.root / "Data" / "Sessions" / SESSION_ID / "manifest.json").read_text())
        self.assertEqual(SESSION_ID, manifest["session_id"])
        self.assertEqual(survey.linked_session_id, SESSION_ID)


if __name__ == "__main__":
    unittest.main()
