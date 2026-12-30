"""Phase 039 session storage regression tests."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rfatlas.sessions.paths import manifest_path, measurements_dir
from rfatlas.sessions.serialize import (
    build_measurement_record,
    recordable_engine,
    restore_measurement_record,
)
from rfatlas.sessions.store import SessionStore


class SessionStoreTests(unittest.TestCase):

    def setUp(self):
        self._tmp = Path(os.environ["TEST_TMPDIR"]) if "TEST_TMPDIR" in os.environ else None
        self._tmpdir = unittest.mock.MagicMock()
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_test_store_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(self._cleanup_root)
        self.store = SessionStore()

    def _cleanup_root(self):
        import shutil

        if self._root.is_dir():
            shutil.rmtree(self._root, ignore_errors=True)

    def test_create_and_append_measurement(self):
        manifest = self.store.create_session(title="Garage baseline")
        self.store.start_recording(manifest.session_id)
        result = {
            "engine": "rf_psd",
            "timestamp": 1.0,
            "path": 0,
            "band": "5ghz",
            "channel": 36,
            "centre_mhz": 5180.0,
            "offset_mhz": [0.0, 0.0, 0.0, 0.0],
            "power": [1.0, 1.0, 1.0, 1.0],
            "bins": 4,
            "elapsed": 0.1,
            "raw": "PSD restore\n1.0\n1.0\n1.0\n1.0",
        }
        mid = self.store.append_measurement(manifest.session_id, result)
        self.assertTrue(mid.startswith("m_"))
        updated = self.store.load_manifest(manifest.session_id)
        self.assertEqual(updated.measurement_count, 1)
        payload = self.store.playback_payload(manifest.session_id, mid)
        self.assertEqual(payload["engine"], "rf_psd")
        self.assertEqual(len(payload["power"]), 4)

    def test_no_overwrite_measurement_file(self):
        manifest = self.store.create_session(title="dup")
        self.store.start_recording(manifest.session_id)
        result = {
            "engine": "environment",
            "timestamp": 1.0,
            "noise_dbm": -90,
            "raw": "noise=-90",
        }
        mid = self.store.append_measurement(manifest.session_id, result)
        mpath = measurements_dir(manifest.session_id) / f"{mid}.json"
        with self.assertRaises(FileExistsError):
            mpath.write_text("{}", encoding="utf-8")
            self.store.export_measurement_json(
                manifest.session_id, mid, mpath
            )

    def test_pause_skips_recording_in_recorder(self):
        from rfatlas.sessions.recorder import SessionRecorder

        manifest = self.store.create_session(title="pause")
        rec = SessionRecorder(self.store)
        rec.set_active_session(manifest.session_id)
        rec.start()
        rec.pause()
        out = rec.try_record(
            {"engine": "environment", "timestamp": 0, "raw": "x"}
        )
        self.assertIsNone(out)
        self.assertEqual(
            self.store.load_manifest(manifest.session_id).measurement_count,
            0,
        )

    def test_interrupted_recovery(self):
        manifest = self.store.create_session(title="crash")
        self.store.start_recording(manifest.session_id)
        data = json.loads(manifest_path(manifest.session_id).read_text())
        data["status"] = "recording"
        manifest_path(manifest.session_id).write_text(json.dumps(data))
        found = self.store.find_interrupted_sessions()
        self.assertTrue(any(m.session_id == manifest.session_id for m in found))
        self.store.recover_interrupted(manifest.session_id)
        self.assertEqual(
            self.store.load_manifest(manifest.session_id).status,
            "recovered",
        )

    def test_paused_session_is_not_interrupted(self):
        manifest = self.store.create_session(title="paused survey")
        self.store.start_recording(manifest.session_id)
        self.store.pause_recording(manifest.session_id)
        found = self.store.find_interrupted_sessions()
        self.assertFalse(any(m.session_id == manifest.session_id for m in found))
        recovered = self.store.recover_interrupted(manifest.session_id)
        self.assertEqual(recovered.status, "paused")

    def test_logic_analyser_words_preserved(self):
        record = build_measurement_record(
            {
                "engine": "logic_analyser",
                "timestamp": 1.0,
                "samples": ["abcd" * 4, "ef01" * 4],
                "expected_samples": 2,
                "retained_samples": 2,
                "complete": True,
            }
        )
        restored = restore_measurement_record(record)
        self.assertEqual(len(restored["samples"]), 2)
        self.assertTrue(recordable_engine("logic_analyser"))
        self.assertFalse(recordable_engine("scope"))


if __name__ == "__main__":
    unittest.main()