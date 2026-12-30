"""Band scan session playback reconstruction tests."""

import unittest

import numpy as np

from rfatlas.hardware.channels import ChannelPlan
from rfatlas.sessions.band_scan_playback import build_band_scan_playback
from rfatlas.ui.band_scan_session import build_steps


def _rf_record(
    *,
    mid: str,
    cycle: int,
    seg: int,
    band: str,
    ch: int,
    centre: float,
    scan_mode: str = "all_bands",
):
    offsets = (np.arange(320) - 160) * 0.125
    return {
        "measurement_id": mid,
        "recorded_at": f"2026-01-01T00:00:{seg:02d}+00:00",
        "metadata": {
            "engine": "rf_psd",
            "sequence": seg,
            "path": 0,
            "context": {
                "scan_mode": scan_mode,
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
            "channel": ch,
            "centre_mhz": centre,
            "offset_mhz": offsets.tolist(),
            "power": np.ones(320).tolist(),
            "bins": 320,
            "elapsed": 0.1,
            "raw": "PSD restore",
        },
    }


class BandScanPlaybackTests(unittest.TestCase):

    def setUp(self):
        self.catalog = [
            ChannelPlan("2.4ghz", 6, 2437.0, "Ch 6"),
            ChannelPlan("5ghz", 36, 5180.0, "Ch 36"),
            ChannelPlan("6ghz", 1, 5955.0, "Ch 1"),
        ]

    def test_reconstruct_all_bands_cycle(self):
        steps = build_steps(self.catalog, "all_bands", "5ghz")
        records = []
        for idx, (band, plan) in enumerate(steps, start=1):
            records.append(
                _rf_record(
                    mid=f"m_{idx}",
                    cycle=1,
                    seg=idx,
                    band=band,
                    ch=plan.number,
                    centre=plan.centre_mhz,
                )
            )
        plan = build_band_scan_playback(
            records, self.catalog, focus_measurement_id="m_2"
        )
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.scan_mode, "all_bands")
        self.assertTrue(plan.focus_complete)
        self.assertEqual(len(plan.cycles[0].spectra_by_band), 3)
        self.assertGreaterEqual(len(plan.append_spectra), 3)

    def test_incomplete_cycle_flagged(self):
        steps = build_steps(self.catalog, "all_bands", "5ghz")
        self.assertGreater(len(steps), 1)
        band, plan = steps[0]
        records = [
            _rf_record(
                mid="m_1",
                cycle=1,
                seg=1,
                band=band,
                ch=plan.number,
                centre=plan.centre_mhz,
            )
        ]
        plan = build_band_scan_playback(
            records, self.catalog, focus_measurement_id="m_1"
        )
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertFalse(plan.focus_complete)


if __name__ == "__main__":
    unittest.main()