"""Phase 044.8a RF NumPy serialization and session deletion."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from rfatlas.connection.mock import MockConnectionBackend
from rfatlas.connection.models import MODE_COMBINED, MODE_CONNECTION, ConnectionConfig
from rfatlas.connection.monitor import ConnectionMonitor
from rfatlas.connection.reports import export_csv, export_html, export_rf_csv
from rfatlas.connection.serialize import json_safe, prepare_payload
from rfatlas.connection.store import ConnectionStore


USER_ROOT = Path(__file__).resolve().parents[2]
FAILED = "conn_20261228_165236_156bc222"
FAILED_HASHES = {
    "manifest.json": "85af9eee05f048b951999ac25dc8e0111c4f703db9ff0b98a4b9062cde308552",
    "samples.jsonl": "9903f6c54a9bef8200844645e17fa895267c531e736edbe9a09e5f56b0d6c6c8",
    "rf.jsonl": "a0ec50040bc3a68f4e9ec452ba7048cad7b80a9b0b9f3297e7ec02f0c5a7377c",
    "probes.jsonl": "58f11df25a1db8db31072120223018c370cad59fc765f06a83bc65ad18e2f977",
}


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _phase037_rf_payload(path: int = 0) -> dict:
    power = np.linspace(1.25, 8.5, 320, dtype=np.float64)
    power[7] = np.nan
    offsets = (np.arange(320) - 160) * 0.125
    return {
        "engine": "rf_psd",
        "timestamp": time.time(),
        "path": path,
        "offset_mhz": offsets,
        "power": power,
        "bins": np.int64(320),
        "elapsed": np.float64(2.24),
        "unit": "relative_dB",
        "raw": "psd",
        "band": "5ghz",
        "channel": 36,
        "verified_band": "5ghz",
        "verified_channel": 36,
        "channel_context": "confirmed",
        "centre_mhz": np.float64(5180.0),
        "timing": {
            "retune_s": np.float64(0.07),
            "measure_s": np.float64(2.24),
            "total_s": np.float64(2.31),
            "verify_s": None,
        },
    }


def _env_payload() -> dict:
    return {
        "engine": "environment",
        "noise_dbm": np.int64(-93),
        "cca_primary": np.int64(2),
        "idle_percent": np.int64(98),
        "nhm_percent": np.int64(2),
        "nhm_pwr": np.float64(17.0),
        "raw": "nhm",
        "channel_context": "recorded",
    }


class Phase0448aTests(unittest.TestCase):
    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_0448a_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(lambda: __import__("shutil").rmtree(self._root, ignore_errors=True))

    def test_failed_hardware_session_is_preserved(self):
        folder = USER_ROOT / "Data" / "ConnectionDiagnostics" / FAILED
        if not folder.is_dir():
            self.skipTest("Failed combined hardware session not present")
        for name, expected in FAILED_HASHES.items():
            self.assertEqual(_digest(folder / name), expected)
        rf_rows = [json.loads(line) for line in (folder / "rf.jsonl").read_text().splitlines() if line.strip()]
        self.assertEqual(len(rf_rows), 4)
        self.assertFalse(any(isinstance((row.get("payload") or {}).get("power"), list) for row in rf_rows))

    def test_numpy_payload_serializes_without_losing_bins(self):
        payload = _phase037_rf_payload()
        stored = prepare_payload(payload)
        self.assertEqual(len(stored["power"]), 320)
        self.assertIsNone(stored["power"][7])
        self.assertEqual(stored["power_shape"], [320])
        self.assertEqual(stored["power_dtype"], "float64")
        self.assertEqual(stored["power_nonfinite"], 1)
        self.assertEqual(len(stored["offset_mhz"]), 320)
        self.assertIsInstance(stored["bins"], int)
        json.dumps(stored, allow_nan=False)
        self.assertIsNone(json_safe(float("inf")))
        self.assertTrue(math.isnan(payload["power"][7]))

    def test_consecutive_numpy_captures_persist_reload_and_export(self):
        captures = {"n": 0}

        def rf_acquire(band, channel, path):
            captures["n"] += 1
            payload = _phase037_rf_payload(path)
            payload["band"] = band
            payload["channel"] = channel
            payload["verified_band"] = band
            payload["verified_channel"] = channel
            payload["power"] = np.linspace(1.0 + captures["n"], 5.0 + captures["n"], 320)
            return payload

        monitor = ConnectionMonitor(
            MockConnectionBackend(),
            rf_acquire=rf_acquire,
            env_acquire=_env_payload,
        )
        config = ConnectionConfig(
            mode=MODE_COMBINED,
            sample_interval_s=0.2,
            probe_interval_s=0.2,
            dns_interval_s=2.0,
            rf_interval_s=0.5,
            duration_s=1.8,
            record=True,
            environment=True,
            rf_recording=True,
        )
        monitor.start(config)
        deadline = time.monotonic() + 4.0
        while monitor.running and time.monotonic() < deadline:
            time.sleep(0.05)
        monitor.stop()
        store = ConnectionStore()
        samples = store.load_samples(monitor.session_id)
        rf_rows = store.load_rf(monitor.session_id)
        psd = [row for row in rf_rows if row.engine == "rf_psd" and not row.gap]
        env = [row for row in rf_rows if row.engine == "environment" and not row.gap]
        self.assertGreaterEqual(len(samples), 6)
        gaps = [b.monotonic_s - a.monotonic_s for a, b in zip(samples, samples[1:])]
        self.assertLess(max(gaps), 0.7)
        self.assertGreaterEqual(len(psd), 2)
        self.assertGreaterEqual(len(env), 2)
        self.assertEqual(len(psd[0].payload["power"]), 320)
        self.assertEqual(psd[0].payload["power_shape"], [320])
        self.assertIsNotNone(psd[0].payload.get("peak_relative"))
        self.assertEqual(env[0].payload.get("noise_dbm"), -93)
        snap = monitor.snapshot()
        live = [row for row in snap["rf"] if row["engine"] == "rf_psd" and not row.get("gap")]
        self.assertTrue(live)
        self.assertIsNotNone((live[-1].get("payload") or {}).get("peak_relative"))
        self.assertGreaterEqual(monitor.stats["rf_success"], 2)
        self.assertEqual(monitor.stats["rf_success"], monitor.stats["rf_persisted"])
        html_path = self._root / "combined.html"
        csv_path = self._root / "combined.csv"
        rf_path = self._root / "combined_rf.csv"
        export_html(monitor.session_id, html_path)
        export_csv(monitor.session_id, csv_path)
        export_rf_csv(monitor.session_id, rf_path)
        html = html_path.read_text(encoding="utf-8")
        rf_csv = rf_path.read_text(encoding="utf-8")
        self.assertIn("achieved", html)
        self.assertNotIn("without raw PSD bins", html)
        with rf_path.open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        psd_export = [row for row in rows if row["engine"] == "rf_psd"]
        self.assertGreaterEqual(len(psd_export), 2)
        self.assertEqual(len(json.loads(psd_export[0]["power_json"])), 320)
        self.assertGreater(len(csv_path.read_text(encoding="utf-8").splitlines()), 6)

    def test_persist_failure_does_not_stop_rf_or_connection_sampling(self):
        monitor = ConnectionMonitor(
            MockConnectionBackend(),
            rf_acquire=lambda band, channel, path: _phase037_rf_payload(path),
            env_acquire=_env_payload,
        )
        original = monitor.store.append_rf
        calls = {"n": 0}

        def flaky(session_id, observation):
            calls["n"] += 1
            if calls["n"] == 1:
                raise TypeError("Object of type ndarray is not JSON serializable")
            return original(session_id, observation)

        config = ConnectionConfig(
            mode=MODE_COMBINED,
            sample_interval_s=0.2,
            probe_interval_s=0.2,
            rf_interval_s=0.5,
            duration_s=1.6,
            record=True,
            environment=False,
            rf_recording=True,
        )
        with mock.patch.object(monitor.store, "append_rf", side_effect=flaky):
            monitor.start(config)
            deadline = time.monotonic() + 4.0
            while monitor.running and time.monotonic() < deadline:
                time.sleep(0.05)
            monitor.stop()
        samples = ConnectionStore().load_samples(monitor.session_id)
        self.assertGreaterEqual(len(samples), 5)
        self.assertGreaterEqual(monitor.stats["rf_success"], 2)
        self.assertGreaterEqual(monitor.stats["persist_failed"], 1)
        self.assertGreaterEqual(monitor.stats["rf_persisted"], 1)
        self.assertTrue(monitor.session_id)
        manifest = ConnectionStore().load_manifest(monitor.session_id)
        self.assertEqual(manifest["status"], "stopped")

    def test_delete_isolated_session_only(self):
        store = ConnectionStore()
        first = store.create(ConnectionConfig(mode=MODE_CONNECTION), title="Keep")
        second = store.create(ConnectionConfig(mode=MODE_COMBINED), title="Delete me")
        store.finish(first["session_id"])
        store.finish(second["session_id"])
        survey = self._root / "Data" / "Surveys" / "survey_keep"
        survey.mkdir(parents=True)
        (survey / "survey.json").write_text("{}", encoding="utf-8")
        plan = self._root / "Data" / "FloorPlans" / "plan_keep"
        plan.mkdir(parents=True)
        (plan / "plan.json").write_text("{}", encoding="utf-8")
        store.delete_session(second["session_id"])
        self.assertFalse(store.folder(second["session_id"]).exists())
        self.assertTrue(store.folder(first["session_id"]).is_dir())
        self.assertTrue((survey / "survey.json").is_file())
        self.assertTrue((plan / "plan.json").is_file())
        linked = second.get("linked_session_id")
        if linked:
            self.assertFalse((self._root / "Data" / "Sessions" / str(linked)).exists())
        with self.assertRaises(RuntimeError):
            recording = store.create(ConnectionConfig(), title="Active")
            store.delete_session(recording["session_id"])
        store.finish(recording["session_id"])
        with self.assertRaises(ValueError):
            store.delete_session("survey_c0c1297240f8")
        missing = "conn_20261228_000000_deadbeef"
        store.delete_session(missing)


if __name__ == "__main__":
    unittest.main()
