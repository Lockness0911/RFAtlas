"""Channel plan and frequency mapping tests."""

import unittest

from rfatlas.hardware.channels import (
    ChannelPlan,
    channel_to_centre_mhz,
    rf_axis_limits,
    band_from_mhz,
    merge_channel_catalogs,
    needs_proc_tune,
    parse_iw_list,
)


class ChannelMappingTests(unittest.TestCase):

    def test_2g_centre(self):
        self.assertEqual(channel_to_centre_mhz("2.4ghz", 6), 2437.0)

    def test_5g_centre(self):
        self.assertEqual(channel_to_centre_mhz("5ghz", 36), 5180.0)

    def test_6g_centre(self):
        self.assertEqual(channel_to_centre_mhz("6ghz", 1), 5955.0)

    def test_axis_span(self):
        low, high = rf_axis_limits(5180.0)
        self.assertAlmostEqual(high - low + 0.125, 40.0)

    def test_band_detection(self):
        self.assertEqual(band_from_mhz(2437), "2.4ghz")
        self.assertEqual(band_from_mhz(5180), "5ghz")
        self.assertEqual(band_from_mhz(5955), "6ghz")

    def test_iw_decimal_frequency(self):
        text = """
Band 1:
    Frequencies:
        * 2412 MHz [1]
Band 2:
    Frequencies:
        * 5955.0 MHz [1] (23.0 dBm)
          5975.0 MHz [5] (disabled)
"""
        plans = parse_iw_list(text)
        keys = {p.key for p in plans}
        self.assertIn(("2.4ghz", 1), keys)
        self.assertIn(("6ghz", 1), keys)
        self.assertNotIn(("6ghz", 5), keys)
        six = next(p for p in plans if p.key == ("6ghz", 1))
        self.assertAlmostEqual(six.centre_mhz, 5955.0)

    def test_merge_6ghz_verified_when_iw_lists(self):
        iw = [
            ChannelPlan("6ghz", 1, 5955.0, "Ch 1 (5955 MHz)", verified=True),
        ]
        driver = [
            ChannelPlan("6ghz", 1, 5955.0, "Ch 1", verified=True),
        ]
        merged = merge_channel_catalogs(iw, driver)
        self.assertTrue(merged[0].verified)

    def test_needs_proc_tune_same_number_different_band(self):
        target = ChannelPlan("2.4ghz", 1, 2412.0, "Ch 1")
        self.assertTrue(
            needs_proc_tune(1, 0, target, confirmed_band="6ghz")
        )
        self.assertFalse(
            needs_proc_tune(1, 0, target, confirmed_band="2.4ghz")
        )

    def test_needs_proc_tune_without_confirmed_band(self):
        target = ChannelPlan("5ghz", 36, 5180.0, "Ch 36")
        self.assertTrue(needs_proc_tune(36, 0, target, confirmed_band=None))

    def test_display_label_unverified(self):
        plan = ChannelPlan(
            "6ghz", 1, 5955.0, "Ch 1 (5955 MHz)", verified=False
        )
        self.assertIn("unverified", plan.display_label)

    def test_merge_intersection(self):
        iw = [
            ChannelPlan("5ghz", 36, 5180.0, "Ch 36"),
            ChannelPlan("5ghz", 40, 5200.0, "Ch 40"),
        ]
        driver = [
            ChannelPlan("5ghz", 36, 5180.0, "Ch 36"),
        ]
        merged = merge_channel_catalogs(iw, driver)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].number, 36)


if __name__ == "__main__":
    unittest.main()