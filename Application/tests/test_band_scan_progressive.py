"""Progressive band display: live spectrum + committed waterfall."""

import unittest

import numpy as np

from rfatlas.analysis.band_scan import BandScanAccumulator, StitchedBandSpectrum
from rfatlas.analysis.band_scan_history import BandScanHistoryStore, BandScanKey
from rfatlas.hardware.channels import ChannelPlan


class ProgressiveBandDisplayTests(unittest.TestCase):

    def test_live_spectrum_without_waterfall_row(self):
        plans = [ChannelPlan("5ghz", 36, 5180.0, "Ch 36")]
        acc = BandScanAccumulator("5ghz", 0, plans)
        offsets = (np.arange(320) - 160) * 0.125
        acc.add_result(
            {
                "band": "5ghz",
                "channel": 36,
                "centre_mhz": 5180.0,
                "path": 0,
                "offset_mhz": offsets,
                "power": np.ones(320) * 5.0,
                "elapsed": 1.0,
                "timestamp": 1.0,
            }
        )
        live = acc.stitch()
        store = BandScanHistoryStore(waterfall_rows=8)
        key = BandScanKey("full_band", "5ghz", 0)
        display = store.reprocess_with_live_spectrum(
            key, live, suppress_centre=False, relative=False
        )
        self.assertIsNotNone(display.latest_power)
        self.assertEqual(len(display.latest_power), len(live.freq_mhz))
        self.assertTrue(np.all(np.isnan(display.waterfall)))


if __name__ == "__main__":
    unittest.main()