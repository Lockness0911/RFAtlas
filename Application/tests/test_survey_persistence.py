"""Survey capture file persistence."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rfatlas.surveys.persistence import load_capture_payload, save_capture_payload
from rfatlas.surveys.paths import survey_dir


class SurveyPersistenceTests(unittest.TestCase):

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_surv_persist_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)

    def test_round_trip_rf_capture(self):
        sid = "survey_test_1"
        survey_dir(sid).mkdir(parents=True)
        payload = {"engine": "rf_psd", "band": "2.4ghz", "channel": 6, "power": [1, 2]}
        rel = save_capture_payload(sid, "cap1", payload)
        loaded = load_capture_payload(sid, rel)
        self.assertEqual(loaded["metadata"]["engine"], "rf_psd")
        self.assertEqual(loaded["payload"]["band"], "2.4ghz")
        path = survey_dir(sid) / rel
        self.assertTrue(path.is_file())


if __name__ == "__main__":
    unittest.main()