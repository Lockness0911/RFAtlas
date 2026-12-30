"""Scope failure must not retry capture or latch recovery on success."""

import unittest
from contextlib import contextmanager
from unittest import mock

from rfatlas.acquisition.controller import AcquisitionController
from rfatlas.hardware.errors import AcquisitionError, HardwareError
from rfatlas.hardware.transport import HardwareError as TransportHardwareError


@contextmanager
def _null_transaction():
    yield


class ScopeRecoveryTests(unittest.TestCase):

    def _bare_controller(self):
        controller = AcquisitionController.__new__(AcquisitionController)
        controller.recovery_required = False
        controller._driver_recovery_in_progress = False
        controller._startup_complete = True
        controller.hardware_available = True
        controller.hardware_error = ""
        controller.refresh_hardware_presence = mock.Mock(return_value=False)
        controller.ensure_startup_ready = mock.Mock()
        controller._transaction = _null_transaction
        return controller

    def test_scope_failure_does_not_retry_capture(self):
        controller = self._bare_controller()
        controller._capture_inner = mock.Mock(
            side_effect=TransportHardwareError("LA trigger timed out")
        )
        controller._recover_driver = mock.Mock()

        with self.assertRaises(AcquisitionError) as ctx:
            controller.capture("scope", path=0)

        controller._capture_inner.assert_called_once()
        controller._recover_driver.assert_called_once_with(
            apply_requested=True
        )
        self.assertFalse(controller.recovery_required)
        err = ctx.exception
        self.assertEqual(str(err), "LA trigger timed out")
        self.assertTrue(err.recovery_attempted)
        self.assertTrue(err.recovery_succeeded)
        self.assertIn("not retried", err.user_message())

    def test_logic_analyser_timeout_does_not_retry_or_latch(self):
        controller = self._bare_controller()
        controller._capture_inner = mock.Mock(
            side_effect=TransportHardwareError("LA trigger timed out")
        )
        controller._recover_driver = mock.Mock()

        with self.assertRaises(AcquisitionError) as ctx:
            controller.capture("logic_analyser", path=0)

        controller._capture_inner.assert_called_once()
        controller._recover_driver.assert_called_once_with(
            apply_requested=True
        )
        self.assertFalse(controller.recovery_required)
        err = ctx.exception
        self.assertEqual(str(err), "LA trigger timed out")
        self.assertTrue(err.recovery_attempted)
        self.assertTrue(err.recovery_succeeded)
        self.assertIn("not retried", err.user_message())
        self.assertNotIn("Automatic recovery failed", err.user_message())

        controller._capture_inner = mock.Mock(
            return_value={"engine": "environment"}
        )
        result = controller.capture("environment", path=0)
        self.assertEqual(result["engine"], "environment")
        self.assertFalse(controller.recovery_required)

    def test_logic_analyser_applies_requested_channel(self):
        from rfatlas.hardware.radio import plan_from_key

        controller = self._bare_controller()
        requested = plan_from_key("2.4ghz", 1)
        leftover = plan_from_key("5ghz", 36)
        controller.requested_channel = requested
        controller.verified_channel = leftover
        controller.verified_band_inferred = False
        controller.rf_channel = leftover
        controller.la = mock.Mock()
        controller.la.capture.return_value = {
            "engine": "logic_analyser",
            "retained_samples": 32768,
            "expected_samples": 32768,
            "complete": True,
        }

        def apply():
            controller.verified_channel = requested
            controller.verified_band_inferred = False
            controller.rf_channel = requested
            return requested

        controller._apply_rf_channel = apply
        result = controller._capture_inner("logic_analyser")
        self.assertEqual(result["band"], "2.4ghz")
        self.assertEqual(result["channel"], 1)
        self.assertTrue(result["requested_channel_applied"])
        controller.la.capture.assert_called_once()

    def test_logic_analyser_timeout_latches_when_driver_reload_fails(self):
        controller = self._bare_controller()
        controller._capture_inner = mock.Mock(
            side_effect=TransportHardwareError("LA trigger timed out")
        )
        controller._recover_driver = mock.Mock(
            side_effect=HardwareError(
                "Recovery requires an unassociated adapter"
            )
        )

        with self.assertRaises(AcquisitionError) as ctx:
            controller.capture("logic_analyser", path=0)

        self.assertTrue(controller.recovery_required)
        err = ctx.exception
        self.assertFalse(err.recovery_succeeded)
        self.assertIn("unassociated", err.recovery_detail)
        self.assertIn("[recovery] FAILED", err.user_message())

    def test_scope_failure_latches_when_driver_reload_fails(self):
        controller = self._bare_controller()
        controller._capture_inner = mock.Mock(
            side_effect=TransportHardwareError("LA trigger timed out")
        )
        controller._recover_driver = mock.Mock(
            side_effect=HardwareError(
                "Recovery requires an unassociated adapter"
            )
        )

        with self.assertRaises(AcquisitionError) as ctx:
            controller.capture("scope", path=0)

        self.assertTrue(controller.recovery_required)
        err = ctx.exception
        self.assertFalse(err.recovery_succeeded)
        self.assertIn("unassociated", err.recovery_detail)
        self.assertIn("[recovery] FAILED", err.user_message())

    def test_logic_analyser_uses_bb_trigger_and_requires_32768(self):
        from rfatlas.acquisition.la_capture_engine import (
            LA_BB_TRIGGER_CMD,
            LA_EXPECTED_SAMPLES,
        )
        from rfatlas.acquisition.logic_analyser import LogicAnalyser

        analyser = LogicAnalyser(transport=mock.Mock())
        analyser._engine = mock.Mock()
        analyser._engine.run.return_value = {
            "engine": "logic_analyser",
            "expected_samples": LA_EXPECTED_SAMPLES,
            "retained_samples": LA_EXPECTED_SAMPLES,
            "complete": True,
            "samples": ["1"] * LA_EXPECTED_SAMPLES,
        }
        result = analyser.capture()
        params = analyser._engine.run.call_args.args[0]
        self.assertEqual(params.trigger_cmd, LA_BB_TRIGGER_CMD)
        self.assertEqual(result["retained_samples"], 32768)

        analyser._engine.run.return_value = {
            "engine": "logic_analyser",
            "expected_samples": 31121,
            "retained_samples": 31121,
            "complete": True,
            "samples": ["1"] * 31121,
        }
        with self.assertRaises(TransportHardwareError) as ctx:
            analyser.capture()
        self.assertIn("Incomplete logic analyser capture", str(ctx.exception))
        self.assertIn("32768", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()