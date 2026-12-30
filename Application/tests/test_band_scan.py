"""Band scan schedule and stitch tests."""

import unittest
import numpy as np

from rfatlas.analysis.band_scan import (
    MERGE_METHOD,
    BandScanAccumulator,
    build_band_schedule,
    segment_from_rf_result,
)
from rfatlas.hardware.channels import ChannelPlan
from rfatlas.ui.band_scan_session import build_steps


class BandScheduleTests(unittest.TestCase):

    def test_schedule_covers_band_with_overlap(self):
        plans = [
            ChannelPlan("5ghz", ch, 5000 + 5 * ch, f"Ch {ch}")
            for ch in (36, 40, 44, 48)
        ]
        schedule = build_band_schedule(plans)
        self.assertGreaterEqual(len(schedule), 2)
        self.assertEqual(schedule[0].number, 36)

    def test_build_steps_all_bands(self):
        catalog = [
            ChannelPlan("2.4ghz", 6, 2437.0, "Ch 6"),
            ChannelPlan("5ghz", 36, 5180.0, "Ch 36"),
            ChannelPlan("6ghz", 1, 5955.0, "Ch 1"),
        ]
        steps = build_steps(catalog, "all_bands", "5ghz")
        bands = {band for band, _ in steps}
        self.assertEqual(bands, {"2.4ghz", "5ghz", "6ghz"})

    def test_stitch_max_merge(self):
        plans = [
            ChannelPlan("5ghz", 36, 5180.0, "Ch 36"),
            ChannelPlan("5ghz", 44, 5220.0, "Ch 44"),
        ]
        acc = BandScanAccumulator("5ghz", 0, plans)
        offsets = (np.arange(320) - 160) * 0.125
        acc.add_result(
            {
                "band": "5ghz",
                "channel": 36,
                "centre_mhz": 5180.0,
                "path": 0,
                "offset_mhz": offsets,
                "power": np.ones(320) * 10.0,
                "elapsed": 1.0,
                "timestamp": 1.0,
            }
        )
        acc.add_result(
            {
                "band": "5ghz",
                "channel": 44,
                "centre_mhz": 5220.0,
                "path": 0,
                "offset_mhz": offsets,
                "power": np.ones(320) * 20.0,
                "elapsed": 1.0,
                "timestamp": 2.0,
            }
        )
        stitched = acc.stitch()
        self.assertEqual(stitched.merge_method, MERGE_METHOD)
        overlap = stitched.power[~(np.isnan(stitched.power))]
        self.assertTrue(np.any(overlap >= 20.0))

    def test_segment_from_rf_result(self):
        offsets = (np.arange(320) - 160) * 0.125
        seg = segment_from_rf_result(
            {
                "band": "5ghz",
                "channel": 36,
                "centre_mhz": 5180.0,
                "path": 0,
                "offset_mhz": offsets,
                "power": np.zeros(320),
                "elapsed": 0.5,
                "timestamp": 3.0,
                "verified_band_inferred": True,
            }
        )
        self.assertEqual(seg.channel, 36)
        self.assertTrue(seg.metadata.get("verified_band_inferred"))


if __name__ == "__main__":
    unittest.main()