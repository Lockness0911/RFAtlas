"""Live acquisition scheduling tests."""

import unittest

from rfatlas.hardware.radio import plan_from_key
from rfatlas.ui.live_schedule import (
    consume_pending_channel,
    consume_pending_path,
    live_rf_control_enabled,
    resolve_live_path,
)


class LiveSchedulingTests(unittest.TestCase):

    def test_pending_path_applies_once(self):
        path, pending = consume_pending_path(0, 1)
        self.assertEqual(path, 1)
        self.assertIsNone(pending)

    def test_pending_channel_applies_once(self):
        current = plan_from_key("5ghz", 36)
        pending = plan_from_key("5ghz", 40)
        plan, leftover = consume_pending_channel(current, pending)
        self.assertEqual(plan.number, 40)
        self.assertIsNone(leftover)

    def test_alternate_paths_toggle(self):
        first = resolve_live_path(0, True, None)
        self.assertEqual(first, 0)
        second = resolve_live_path(0, True, first)
        self.assertEqual(second, 1)
        third = resolve_live_path(0, True, second)
        self.assertEqual(third, 0)

    def test_live_band_channel_enabled_while_busy(self):
        flags = live_rf_control_enabled(worker_busy=True, live_running=True)
        self.assertTrue(flags["band"])
        self.assertTrue(flags["channel"])
        self.assertTrue(flags["path"])
        self.assertTrue(flags["alternate"])
        self.assertTrue(flags["stop_live"])

    def test_live_controls_disabled_when_idle_and_busy(self):
        flags = live_rf_control_enabled(worker_busy=True, live_running=False)
        self.assertFalse(flags["band"])
        self.assertFalse(flags["channel"])

    def test_band_scan_keeps_channel_disabled_while_busy(self):
        flags = live_rf_control_enabled(
            worker_busy=True, live_running=False, band_scan_running=True
        )
        self.assertTrue(flags["band"])
        self.assertFalse(flags["channel"])
        self.assertTrue(flags["stop_live"])


if __name__ == "__main__":
    unittest.main()