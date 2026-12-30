"""Driver profile selection tests."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rfatlas.hardware import driver_modules as dm


class DriverModuleTests(unittest.TestCase):

    def test_default_baseline_profile(self):
        with mock.patch.object(dm, "ACTIVE_SELECTOR", Path("/nonexistent")):
            with mock.patch.dict("os.environ", {}, clear=True):
                self.assertEqual(dm.active_profile(), "baseline")

    def test_active_profile_from_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            selector = Path(tmp) / "DRIVER_ACTIVE"
            selector.write_text("phase037\n", encoding="utf-8")
            with mock.patch.object(dm, "ACTIVE_SELECTOR", selector):
                self.assertEqual(dm.active_profile(), "phase037")


if __name__ == "__main__":
    unittest.main()