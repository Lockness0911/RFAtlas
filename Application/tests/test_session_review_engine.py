"""Session review spectra reconstruction."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from rfatlas.sessions.session_review_engine import build_rf_review, display_to_curves
from rfatlas.sessions.store import SessionStore


def _scan_record(mid: str, seg: int, band: str, cycle: int = 1):
    offsets = (np.arange(320) - 160) * 0.125
    return {
        "measurement_id": mid,
        "recorded_at": f"2026-01-01T00:00:{seg:02d}+00:00",
        "metadata": {
            "engine": "rf_psd",
            "sequence": seg,
            "path": 0,
            "context": {
                "scan_mode": "all_bands",
                "scan_cycle": cycle,
                "segment_index": seg,
                "segment_band": band,
            },
        },
        "payload": {
            "engine": "rf_psd",
            "timestamp": float(seg),
            "path": 0,
            "band": band,
            "channel": 36,
            "centre_mhz": 5180.0 if band == "5ghz" else 2437.0,
            "offset_mhz": offsets.tolist(),
            "power": np.ones(320).tolist(),
            "bins": 320,
            "elapsed": 0.1,
            "raw": "PSD restore",
        },
    }


class SessionReviewEngineTests(unittest.TestCase):

    def test_tri_band_stitch_has_coverage(self):
        records = [
            _scan_record(f"m_{i}", i, band)
            for i, band in enumerate(
                ["2.4ghz"] * 2 + ["5ghz"] * 2 + ["6ghz"] * 2, start=1
            )
        ]
        review = build_rf_review(records, [], band="5ghz", cycle=1, path=0)
        self.assertIsNotNone(review.spectrum)
        assert review.spectrum is not None
        self.assertGreater(int(np.sum(review.spectrum.coverage_mask)), 0)
        display = display_to_curves(review, relative=False, suppress_centre=True)
        self.assertIsNotNone(display.latest_power)

    def test_real_session_if_present(self):
        rfatlas = Path(os.environ.get("RFATLAS_ROOT") or os.environ.get("WRDT_ROOT") or Path(__file__).resolve().parents[2])
        sid = "session_20261227_194959_e4e86361"
        if not (rfatlas / "Data/Sessions" / sid / "manifest.json").is_file():
            self.skipTest("Hardware session fixture not present")
        with mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(rfatlas)}):
            store = SessionStore()
            recs = store.list_measurements(sid)
            self.assertEqual(len(recs), 60)
            review = build_rf_review(recs, [], band="6ghz", cycle=1, path=0)
            self.assertIsNotNone(review.spectrum)
            assert review.spectrum is not None
            self.assertGreater(int(np.sum(review.spectrum.coverage_mask)), 100)


if __name__ == "__main__":
    unittest.main()