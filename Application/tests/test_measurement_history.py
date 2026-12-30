"""Measurement history retention and reprocessing tests."""

import unittest

import numpy as np

from rfatlas.analysis.measurement_history import (
    HistoryKey,
    MeasurementHistoryStore,
    RawSweep,
)


class MeasurementHistoryTests(unittest.TestCase):

    def _sweep(self, path, channel, value, band="5ghz"):
        power = np.full(320, value, dtype=float)
        return RawSweep(
            timestamp=1.0,
            path=path,
            band=band,
            channel=channel,
            centre_mhz=5180.0,
            power=power,
            elapsed=1.2,
            metadata={},
        )

    def test_paths_are_isolated(self):
        store = MeasurementHistoryStore(320, max_sweeps=10)
        store.append(self._sweep(0, 36, 10))
        store.append(self._sweep(1, 36, 20))

        key_a = HistoryKey("5ghz", 36, 0)
        key_b = HistoryKey("5ghz", 36, 1)

        display_a = store.reprocess(key_a, False, False)
        display_b = store.reprocess(key_b, False, False)

        self.assertEqual(float(display_a.latest_power[0]), 10.0)
        self.assertEqual(float(display_b.latest_power[0]), 20.0)

    def test_display_toggle_preserves_raw_history(self):
        store = MeasurementHistoryStore(320, max_sweeps=10)
        key = HistoryKey("5ghz", 36, 0)
        store.append(self._sweep(0, 36, 30))

        absolute = store.reprocess(key, True, False)
        relative = store.reprocess(key, True, True)

        self.assertNotAlmostEqual(
            float(absolute.latest_power[0]),
            float(relative.latest_power[0]),
        )
        self.assertEqual(store.count(key), 1)

    def test_retention_limit(self):
        store = MeasurementHistoryStore(320, max_sweeps=3)
        key = HistoryKey("5ghz", 36, 0)
        for value in (1, 2, 3, 4):
            store.append(self._sweep(0, 36, value))

        display = store.reprocess(key, False, False)
        self.assertEqual(store.count(key), 3)
        self.assertEqual(float(display.latest_power[0]), 4.0)

    def test_peak_tracks_all_retained_sweeps(self):
        store = MeasurementHistoryStore(320, max_sweeps=5)
        key = HistoryKey("5ghz", 36, 0)
        store.append(self._sweep(0, 36, 5))
        store.append(self._sweep(0, 36, 9))

        display = store.reprocess(key, False, False)
        self.assertEqual(float(display.peak[0]), 9.0)


if __name__ == "__main__":
    unittest.main()