"""Native proc channel helper tests."""

import unittest
from unittest import mock

from rfatlas.acquisition.controller import AcquisitionController
from rfatlas.acquisition.rf_psd import parse_rf_psd_metadata
from rfatlas.hardware.channels import ChannelPlan, merge_channel_catalogs
from rfatlas.hardware.errors import AcquisitionError, ChannelSwitchError
from rfatlas.hardware.proc_radio import (
    ProcChanState,
    format_proc_tune_line,
    parse_driver_chan_plan,
    parse_proc_chan,
    resolve_hw_channel,
)


def _mock_controller() -> AcquisitionController:
    with mock.patch(
        "rfatlas.acquisition.controller.discover_channels", return_value=[]
    ), mock.patch("rfatlas.acquisition.controller.RealtekTransport") as transport:
        transport.return_value.interface = "wlan0"
        controller = AcquisitionController()
    controller._startup_complete = True
    return controller


class ProcChanParseTests(unittest.TestCase):

    def test_format_proc_tune_line_matches_manual(self):
        self.assertEqual(format_proc_tune_line("2.4ghz", 6), "0 6 0 0\n")
        self.assertEqual(format_proc_tune_line("5ghz", 44), "1 44 0 0\n")

    def test_parse_proc_chan(self):
        text = (
            "ch=44, ch_offset=0, bw=0\n"
            "PHL rlink 0 ch=44\n"
        )
        state = parse_proc_chan(text)
        self.assertEqual(state.channel, 44)
        self.assertEqual(state.phl_channel, 44)
        self.assertEqual(state.bandwidth, 0)

    def test_parse_driver_chan_plan(self):
        text = """
alpha2:AU
ch  freq bhint nocp flags
  6 2437     0    0
 36 5180     0    0
  1 5955     0    0
total ch number:3
"""
        plans = parse_driver_chan_plan(text)
        keys = {plan.key for plan in plans}
        self.assertIn(("2.4ghz", 6), keys)
        self.assertIn(("5ghz", 36), keys)
        self.assertIn(("6ghz", 1), keys)

    def test_resolve_unique_channel_number(self):
        catalog = [
            ChannelPlan("2.4ghz", 6, 2437.0, "Ch 6"),
            ChannelPlan("5ghz", 44, 5220.0, "Ch 44"),
        ]
        state = ProcChanState(channel=44, offset=0, bandwidth=0, phl_channel=44)
        resolved = resolve_hw_channel(state, catalog=catalog)
        self.assertEqual(resolved.plan.band, "5ghz")
        self.assertFalse(resolved.band_inferred)

    def test_resolve_ambiguous_channel_requires_confirmed_band(self):
        catalog = [
            ChannelPlan("2.4ghz", 1, 2412.0, "Ch 1"),
            ChannelPlan("6ghz", 1, 5955.0, "Ch 1"),
        ]
        state = ProcChanState(channel=1, offset=0, bandwidth=0, phl_channel=1)
        with self.assertRaises(Exception):
            resolve_hw_channel(state, catalog=catalog)
        resolved = resolve_hw_channel(
            state, catalog=catalog, confirmed_band="6ghz"
        )
        self.assertEqual(resolved.plan.band, "6ghz")
        self.assertTrue(resolved.band_inferred)

    def test_cross_band_resolution_after_tune(self):
        catalog = [
            ChannelPlan("2.4ghz", 6, 2437.0, "Ch 6"),
            ChannelPlan("5ghz", 44, 5220.0, "Ch 44"),
        ]
        state = ProcChanState(channel=6, offset=0, bandwidth=0, phl_channel=6)
        resolved = resolve_hw_channel(state, catalog=catalog)
        self.assertEqual(resolved.plan.key, ("2.4ghz", 6))

    def test_merge_marks_6ghz_unverified_without_iw(self):
        iw = [
            ChannelPlan("2.4ghz", 6, 2437.0, "Ch 6"),
            ChannelPlan("5ghz", 36, 5180.0, "Ch 36"),
        ]
        driver = iw + [
            ChannelPlan("6ghz", 1, 5955.0, "Ch 1 (5955 MHz)"),
        ]
        merged = merge_channel_catalogs(iw, driver)
        six = next(p for p in merged if p.band == "6ghz")
        self.assertFalse(six.verified)

    def test_rf_psd_metadata_from_response(self):
        raw = " PSD BW=0, Chennel=6\n1.23\nPSD restore\n"
        meta = parse_rf_psd_metadata(raw)
        self.assertIsNotNone(meta)
        assert meta is not None
        self.assertEqual(meta.channel, 6)
        self.assertEqual(meta.bandwidth, 0)


class BoundedRecoveryTests(unittest.TestCase):

    def test_channel_metadata_error_does_not_auto_recover(self):
        controller = _mock_controller()
        plan = controller.requested_channel
        result = {"response": "no metadata here", "raw": ""}
        with self.assertRaises(ChannelSwitchError):
            controller._verify_rf_psd_metadata(result, plan)
        self.assertFalse(controller._should_auto_recover(ChannelSwitchError("x")))

    @mock.patch.object(AcquisitionController, "_capture_inner")
    @mock.patch.object(AcquisitionController, "_recover_driver")
    @mock.patch.object(AcquisitionController, "ensure_startup_ready")
    def test_capture_auto_recover_at_most_once(
        self, _ready, recover, capture_inner
    ):
        controller = _mock_controller()
        capture_inner.side_effect = [
            RuntimeError("expected 320 bins"),
            RuntimeError("expected 320 bins"),
        ]

        cm = mock.MagicMock()
        cm.__enter__.return_value = None
        cm.__exit__.return_value = None
        with mock.patch.object(controller, "_transaction", return_value=cm):
            with self.assertRaises(AcquisitionError):
                controller.capture("rf_psd", 0)

        recover.assert_called_once()


if __name__ == "__main__":
    unittest.main()