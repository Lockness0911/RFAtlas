"""Unit tests for spectrum display helpers."""

import unittest

import numpy as np

from rfatlas.analysis.spectrum import relative_power, suppress_dc


class SpectrumProcessingTests(unittest.TestCase):

    def test_suppress_dc_interpolates_centre(self):
        power = np.array([1.0, 2.0, 99.0, 4.0, 5.0])
        result = suppress_dc(power)
        self.assertEqual(result[2], 3.0)
        self.assertEqual(result[0], 1.0)
        self.assertEqual(result[4], 5.0)

    def test_relative_power_is_median_zeroed(self):
        power = np.array([10.0, 20.0, 30.0, 40.0])
        result = relative_power(power)
        self.assertAlmostEqual(float(np.median(result)), 0.0)


if __name__ == "__main__":
    unittest.main()