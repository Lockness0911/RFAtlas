"""Measurement chronological ordering tests."""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rfatlas.sessions.measurement_order import (
    journal_measurement_order,
    sort_measurement_records,
)
from rfatlas.sessions.paths import journal_path, measurements_dir
from rfatlas.sessions.store import SessionStore


class MeasurementOrderTests(unittest.TestCase):

    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_test_order_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(lambda: shutil.rmtree(self._root, ignore_errors=True))
        self.store = SessionStore()

    def test_journal_order_fallback(self):
        manifest = self.store.create_session(title="order")
        sid = manifest.session_id
        jpath = journal_path(sid)
        with jpath.open("w", encoding="utf-8") as handle:
            handle.write(
                json.dumps({"type": "measurement", "id": "m_bbb"}) + "\n"
            )
            handle.write(
                json.dumps({"type": "measurement", "id": "m_aaa"}) + "\n"
            )
        order = journal_measurement_order(sid)
        self.assertEqual(order["m_bbb"], 0)
        self.assertEqual(order["m_aaa"], 1)

    def test_sort_by_sequence_and_time(self):
        records = [
            {
                "measurement_id": "m_z",
                "recorded_at": "2026-01-01T00:00:02+00:00",
                "metadata": {"sequence": 2},
            },
            {
                "measurement_id": "m_a",
                "recorded_at": "2026-01-01T00:00:01+00:00",
                "metadata": {"sequence": 1},
            },
        ]
        ordered = sort_measurement_records(records, {})
        self.assertEqual(ordered[0]["measurement_id"], "m_a")


if __name__ == "__main__":
    unittest.main()