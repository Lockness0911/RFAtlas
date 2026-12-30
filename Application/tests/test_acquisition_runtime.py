"""Acquisition runtime snapshot helpers."""

import unittest
from types import SimpleNamespace

from rfatlas.ui.acquisition_runtime import snapshot_from_main


class AcquisitionRuntimeSnapshotTests(unittest.TestCase):

    def test_snapshot_reflects_walk_and_worker(self):
        window = SimpleNamespace(
            _worker_busy=True,
            live_running=True,
            band_scan=SimpleNamespace(active=False),
            _survey_walk_live=True,
            _survey_capture_pending=False,
            _survey_band_scan_step=None,
        )
        state = snapshot_from_main(window)
        self.assertTrue(state.survey_walk_live)
        self.assertTrue(state.hardware_busy())
        self.assertTrue(state.allows_walk_map_edits())


if __name__ == "__main__":
    unittest.main()