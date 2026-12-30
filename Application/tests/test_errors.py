"""Hardware error typing tests."""

import unittest

from rfatlas.hardware.errors import ChannelSwitchError


class ErrorDetailTests(unittest.TestCase):

    def test_channel_error_preserves_stderr(self):
        exc = ChannelSwitchError(
            "tune failed",
            stderr="command failed: Invalid argument (-22)",
            exit_code=237,
            command="sudo -n iw dev wlan0 set freq 2412 20MHz",
        )
        self.assertIn("Invalid argument", exc.detail())
        self.assertIn("Exit status: 237", exc.detail())


if __name__ == "__main__":
    unittest.main()