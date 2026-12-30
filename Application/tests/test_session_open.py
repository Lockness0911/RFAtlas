"""Regression: opening a saved session loads measurements."""

import os
import tempfile
import unittest
from unittest import mock

from rfatlas.sessions.store import SessionStore


class SessionOpenTests(unittest.TestCase):

    def setUp(self):
        self._tmpdir = tempfile.mkdtemp(prefix="rfatlas_sess_open_")
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": self._tmpdir})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(self._rmtree)

    def _rmtree(self):
        import shutil

        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def test_list_measurements_after_stop(self):
        store = SessionStore()
        manifest = store.create_session(title="HW tri-band test")
        store.start_recording(manifest.session_id)
        store.append_measurement(
            manifest.session_id,
            {
                "engine": "rf_psd",
                "timestamp": 1.0,
                "path": 0,
                "band": "5ghz",
                "channel": 36,
                "centre_mhz": 5180.0,
                "offset_mhz": [0.0],
                "power": [1.0],
                "bins": 1,
                "elapsed": 0.1,
                "raw": "x",
            },
        )
        store.stop_recording(manifest.session_id)
        loaded = store.list_measurements(manifest.session_id)
        self.assertEqual(len(loaded), 1)
        opened = store.load_manifest(manifest.session_id)
        self.assertEqual(opened.status, "stopped")
        self.assertEqual(opened.measurement_count, 1)


if __name__ == "__main__":
    unittest.main()