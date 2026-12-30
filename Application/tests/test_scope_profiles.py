"""Scope profile registry tests."""

import unittest
from unittest import mock

from rfatlas.acquisition.scope_mode import ScopeCapture
from rfatlas.acquisition.scope_profiles import (
    DEFAULT_SCOPE_PROFILE,
    LA_MAC_TRIGGER,
    SCOPE_PROFILES,
    scope_hardware_capture_enabled,
)
from rfatlas.hardware.transport import HardwareError


class ScopeProfileTests(unittest.TestCase):

    def test_default_profile_is_phase038_usb(self):
        self.assertEqual(DEFAULT_SCOPE_PROFILE, "mac_la_scope_usb")
        profile = SCOPE_PROFILES[DEFAULT_SCOPE_PROFILE]
        self.assertTrue(profile.uses_usb_scope())

    def test_mac_trigger_on_usb_profile(self):
        profile = SCOPE_PROFILES["mac_la_scope_usb"]
        self.assertEqual(profile.trigger_cmd, LA_MAC_TRIGGER)

    def test_profile_ids_match_controller_index(self):
        self.assertEqual(
            ScopeCapture.profile_ids(),
            list(SCOPE_PROFILES.keys()),
        )

    def test_hardware_gate_disabled_by_default(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertFalse(scope_hardware_capture_enabled())

    def test_hardware_gate_when_experimental_and_phase038(self):
        with mock.patch.dict("os.environ", {"RFATLAS_SCOPE_EXPERIMENTAL": "1"}):
            with mock.patch(
                "rfatlas.acquisition.scope_profiles.active_profile",
                return_value="phase038",
            ):
                with mock.patch(
                    "rfatlas.hardware.driver_modules.PHASE038_KO"
                ) as ko:
                    ko.is_file.return_value = True
                    self.assertTrue(scope_hardware_capture_enabled())

    def test_capture_blocked_without_phase038(self):
        with mock.patch(
            "rfatlas.acquisition.scope_mode.scope_hardware_capture_enabled",
            return_value=False,
        ):
            with self.assertRaises(HardwareError):
                ScopeCapture(transport=object()).capture()


if __name__ == "__main__":
    unittest.main()