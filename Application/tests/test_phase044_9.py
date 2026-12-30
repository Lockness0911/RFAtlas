"""Phase 044.9 connection diagnostics corrections."""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from rfatlas.connection.events import EventDetector
from rfatlas.connection.mock import MockConnectionBackend
from rfatlas.connection.models import MODE_COMBINED, MODE_CONNECTION, ConnectionConfig, ConnectionSample
from rfatlas.connection.monitor import ConnectionMonitor
from rfatlas.connection.reports import export_csv, export_html, export_json, export_rf_csv
from rfatlas.connection.rf_analysis import apply_derived_stats, classify_rf_row, derived_psd_stats, rf_availability
from rfatlas.connection.stats import session_stats
from rfatlas.connection.store import ConnectionStore
from rfatlas.analysis.spectrum import suppress_dc


def _sample(**kwargs) -> ConnectionSample:
    data = {
        "utc": kwargs.pop("utc", "2026-12-28T05:00:00+00:00"),
        "monotonic_s": kwargs.pop("monotonic_s", 10.0),
        "state": kwargs.pop("state", "connected"),
        "ssid": kwargs.pop("ssid", "LabNet"),
        "bssid": kwargs.pop("bssid", "aa:bb:cc:dd:ee:01"),
        "band": kwargs.pop("band", "5ghz"),
        "channel": kwargs.pop("channel", 36),
        "rssi_dbm": kwargs.pop("rssi_dbm", -42.0),
        "tx_mbps": kwargs.pop("tx_mbps", 600.0),
        "rx_mbps": kwargs.pop("rx_mbps", 865.0),
        "gateway_status": kwargs.pop("gateway_status", "ok"),
        "internet_status": kwargs.pop("internet_status", "ok"),
        "dns_status": kwargs.pop("dns_status", "ok"),
    }
    data.update(kwargs)
    return ConnectionSample(**data)


def _psd_payload(band="5ghz", channel=36, peak_centre=90.36):
    power = np.linspace(60.66, 78.31, 320, dtype=np.float64)
    power[160] = peak_centre
    return {
        "engine": "rf_psd",
        "power": power,
        "offset_mhz": (np.arange(320) - 160) * 0.125,
        "bins": 320,
        "band": band,
        "channel": channel,
        "verified_band": band,
        "verified_channel": channel,
        "channel_context": "confirmed",
        "timing": {"retune_s": 0.05, "measure_s": 0.2, "total_s": 0.25, "verify_s": 0.04},
    }


class Phase0449Tests(unittest.TestCase):
    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_0449_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(lambda: __import__("shutil").rmtree(self._root, ignore_errors=True))

    def test_centre_bin_exclusion_does_not_change_raw_bins(self):
        payload = _psd_payload()
        original = payload["power"].copy()
        stats = derived_psd_stats(payload["power"])
        self.assertTrue(stats["derived_excludes_centre_bin"])
        self.assertEqual(stats["centre_bin_index"], 160)
        self.assertAlmostEqual(stats["peak_relative_including_centre_bin"], 90.36)
        self.assertLess(stats["peak_relative"], 80.0)
        self.assertGreaterEqual(stats["peak_relative"], 60.66)
        stored = apply_derived_stats({"power": original.tolist()})
        self.assertEqual(stored["power"][160], 90.36)
        self.assertEqual(len(stored["power"]), 320)
        suppressed = suppress_dc(original)
        self.assertAlmostEqual(float(suppressed[160]), (original[159] + original[161]) / 2)
        malformed = derived_psd_stats([1.0, None, float("nan"), 4.0, 2.0])
        self.assertIsNotNone(malformed["peak_relative"])
        empty = derived_psd_stats(None)
        self.assertIsNone(empty["peak_relative"])

    def test_availability_does_not_mark_complete_session_metadata_only(self):
        rows = [
            {"engine": "rf_psd", "gap": True, "channel_context": "unavailable", "detail": "Connected channel unavailable; RF capture skipped.", "payload": {}},
            {"engine": "rf_psd", "gap": True, "channel_context": "failed", "detail": "RF adapter channel 5ghz 36 does not match connected channel 5ghz 44", "payload": {}},
            {"engine": "rf_psd", "gap": False, "channel_context": "confirmed", "detail": "ok", "payload": {"power": list(range(320)), "power_shape": [320]}},
        ]
        assessment = rf_availability(rows)
        self.assertEqual(assessment["skipped"], 1)
        self.assertEqual(assessment["failed"], 1)
        self.assertEqual(assessment["complete"], 1)
        self.assertTrue(assessment["rf_arrays_present"])
        self.assertFalse(assessment["metadata_only_session"])
        legacy = [{"engine": "rf_psd", "gap": False, "channel_context": "confirmed", "payload": {"peak_relative": 12.0}}]
        self.assertEqual(classify_rf_row(legacy[0]), "metadata_only")
        self.assertTrue(rf_availability(legacy)["metadata_only_session"])

    def test_html_complete_session_is_not_labelled_metadata_only(self):
        captures = {"n": 0}

        def rf_acquire(band, channel, path):
            captures["n"] += 1
            time.sleep(0.05)
            return _psd_payload(band, channel)

        def env_acquire():
            time.sleep(0.08)
            return {"noise_dbm": -90, "cca_primary": 1, "idle_percent": 99, "nhm_percent": 1, "raw": "nhm"}

        monitor = ConnectionMonitor(MockConnectionBackend(), rf_acquire=rf_acquire, env_acquire=env_acquire)
        config = ConnectionConfig(
            mode=MODE_COMBINED,
            sample_interval_s=0.2,
            probe_interval_s=0.2,
            rf_interval_s=0.5,
            duration_s=1.8,
            record=True,
            environment=True,
        )
        monitor.start(config)
        deadline = time.monotonic() + 4.0
        while monitor.running and time.monotonic() < deadline:
            time.sleep(0.05)
        monitor.stop()
        store = ConnectionStore()
        rf_rows = store.load_rf(monitor.session_id)
        psd = [row for row in rf_rows if row.engine == "rf_psd" and not row.gap]
        self.assertGreaterEqual(len(psd), 2)
        self.assertEqual(len(psd[0].payload["power"]), 320)
        self.assertEqual(psd[0].payload["power"][160], 90.36)
        self.assertTrue(psd[0].payload["derived_excludes_centre_bin"])
        self.assertLess(psd[0].payload["peak_relative"], 80.0)
        html_path = self._root / "complete.html"
        json_path = self._root / "complete.json"
        rf_path = self._root / "complete_rf.csv"
        export_html(monitor.session_id, html_path)
        export_json(monitor.session_id, json_path)
        export_rf_csv(monitor.session_id, rf_path)
        html = html_path.read_text(encoding="utf-8")
        report = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertNotIn("without raw PSD bins", html)
        self.assertIn("complete", html)
        self.assertIn("centre-bin", html)
        self.assertTrue(report["stats"]["rf_arrays_present"])
        self.assertEqual(report["stats"]["rf_availability"]["complete"], len(psd))
        self.assertTrue(report["stats"]["rf_derived_excludes_centre_bin"])
        self.assertIsNotNone(report["stats"]["achieved_psd_interval_s"])
        self.assertGreater(report["stats"]["achieved_psd_interval_s"], report["stats"]["rf_operation_duration"]["avg"])
        rf_csv = rf_path.read_text(encoding="utf-8")
        self.assertIn("90.36", rf_csv)
        stats = session_stats(store.load_manifest(monitor.session_id), store.load_samples(monitor.session_id), store.load_events(monitor.session_id), rf_rows, store.load_probes(monitor.session_id))
        reloaded = session_stats(store.load_manifest(monitor.session_id), store.load_samples(monitor.session_id), store.load_events(monitor.session_id), store.load_rf(monitor.session_id), store.load_probes(monitor.session_id))
        self.assertEqual(stats["rf_psd_peak"]["max"], reloaded["rf_psd_peak"]["max"])
        self.assertEqual(stats["sample_count"], reloaded["sample_count"])

    def test_startup_waits_for_channel_and_does_not_count_failure(self):
        script = [
            {"state": "connected", "band": None, "channel": None, "bssid": "aa:bb:cc:dd:ee:01", "rssi_dbm": -40.0},
            {"state": "connected", "band": None, "channel": None, "bssid": "aa:bb:cc:dd:ee:01", "rssi_dbm": -40.0},
            {"state": "connected", "band": "5ghz", "channel": 44, "bssid": "aa:bb:cc:dd:ee:01", "rssi_dbm": -41.0},
        ]
        calls = []

        def acquire(band, channel, path):
            calls.append((band, channel))
            return _psd_payload(band, channel, peak_centre=70.0)

        monitor = ConnectionMonitor(MockConnectionBackend(script), rf_acquire=acquire)
        config = ConnectionConfig(
            mode=MODE_COMBINED,
            sample_interval_s=0.15,
            probe_interval_s=0.2,
            rf_interval_s=0.5,
            duration_s=1.4,
            record=True,
            environment=False,
        )
        monitor.start(config)
        time.sleep(0.25)
        self.assertEqual(monitor.rf_status["state"], "waiting_for_channel")
        deadline = time.monotonic() + 3.5
        while monitor.running and time.monotonic() < deadline:
            time.sleep(0.05)
        monitor.stop()
        self.assertGreaterEqual(monitor.stats["rf_waiting"], 1)
        self.assertEqual(monitor.stats["rf_failed"], 0)
        self.assertTrue(calls)
        self.assertTrue(all(channel == 44 for _band, channel in calls))
        rf_rows = ConnectionStore().load_rf(monitor.session_id)
        self.assertFalse(any("unavailable" in (row.detail or "").lower() and row.gap for row in rf_rows if row.engine == "rf_psd"))

    def test_channel_mismatch_is_not_stored_as_valid(self):
        def acquire(band, channel, path):
            payload = _psd_payload(band, channel)
            payload["verified_band"] = "5ghz"
            payload["verified_channel"] = 36
            return payload

        monitor = ConnectionMonitor(
            MockConnectionBackend([{"state": "connected", "band": "5ghz", "channel": 44, "bssid": "aa:bb:cc:dd:ee:01", "rssi_dbm": -40.0}]),
            rf_acquire=acquire,
        )
        config = ConnectionConfig(
            mode=MODE_COMBINED,
            sample_interval_s=0.2,
            probe_interval_s=0.2,
            rf_interval_s=0.5,
            duration_s=1.6,
            record=True,
            environment=False,
        )
        monitor.start(config)
        deadline = time.monotonic() + 5.0
        while monitor.running and time.monotonic() < deadline:
            time.sleep(0.05)
        monitor.stop()
        rf_rows = [row for row in ConnectionStore().load_rf(monitor.session_id) if row.engine == "rf_psd"]
        self.assertTrue(rf_rows)
        self.assertTrue(all(row.gap for row in rf_rows))
        self.assertFalse(any(isinstance((row.payload or {}).get("power"), list) for row in rf_rows))
        self.assertGreaterEqual(monitor.stats["rf_failed"], 1)
        self.assertEqual(monitor.stats["rf_success"], 0)

    def test_disconnect_and_probe_failures_are_distinguished(self):
        detector = EventDetector(ConnectionConfig(consecutive_failures=3))
        detector.observe(_sample())
        lost = detector.observe(_sample(state="disconnected", ssid=None, bssid=None, band=None, channel=None, rssi_dbm=None, monotonic_s=11.0, utc="2026-12-28T05:00:01+00:00"))
        self.assertTrue(any(event.kind == "association_loss" for event in lost))
        detector = EventDetector(ConnectionConfig(consecutive_failures=3))
        detector.observe(_sample(gateway_status="failed"))
        events = detector.observe(_sample(gateway_status="failed", monotonic_s=11.0, utc="2026-12-28T05:00:01+00:00"))
        self.assertFalse(any(event.kind == "association_loss" for event in events))
        bssid = EventDetector(ConnectionConfig())
        bssid.observe(_sample())
        changed = bssid.observe(_sample(bssid="aa:bb:cc:dd:ee:99", monotonic_s=11.0, utc="2026-12-28T05:00:01+00:00"))
        self.assertTrue(any(event.kind == "bssid_change" for event in changed))
        self.assertFalse(any(event.kind == "association_loss" for event in changed))

    def test_anonymised_html_redacts_bssid_in_events(self):
        store = ConnectionStore()
        manifest = store.create(ConnectionConfig(mode=MODE_CONNECTION), title="Anon")
        session_id = manifest["session_id"]
        store.append_sample(session_id, _sample())
        from rfatlas.connection.models import DiagnosticEvent

        store.append_event(
            session_id,
            DiagnosticEvent(
                event_id="evt_1",
                kind="bssid_change",
                utc="2026-12-28T05:00:00+00:00",
                monotonic_s=10.0,
                summary="BSSID changed from aa:bb:cc:dd:ee:01 to aa:bb:cc:dd:ee:99",
            ),
        )
        store.finish(session_id)
        html_path = self._root / "anon.html"
        export_html(session_id, html_path, anonymise=True)
        html = html_path.read_text(encoding="utf-8")
        self.assertNotIn("aa:bb:cc:dd:ee:01", html)
        self.assertNotIn("LabNet", html)
        csv_path = self._root / "anon.csv"
        export_csv(session_id, csv_path, anonymise=True)
        self.assertNotIn("LabNet", csv_path.read_text(encoding="utf-8"))

    def test_interrupted_session_recovery_and_isolated_delete(self):
        store = ConnectionStore()
        first = store.create(ConnectionConfig(), title="Keep")
        interrupted = store.create(ConnectionConfig(), title="Crash")
        recovered = store.recover_interrupted()
        self.assertTrue(any(item["session_id"] == interrupted["session_id"] for item in recovered))
        self.assertEqual(store.load_manifest(interrupted["session_id"])["status"], "recovered")
        store.finish(first["session_id"])
        store.delete_session(interrupted["session_id"])
        self.assertTrue(store.folder(first["session_id"]).is_dir())
        active = store.create(ConnectionConfig(), title="Active")
        with self.assertRaises(RuntimeError):
            store.delete_session(active["session_id"])
        store.finish(active["session_id"])

    def test_legacy_metadata_only_session_remains_compatible(self):
        src = Path("/tmp/rfatlas_0448_legacy_oUkE/Data/ConnectionDiagnostics/conn_20261228_162338_66d5ee26")
        if not src.is_dir():
            self.skipTest("Recovered Phase 044.7 combined session copy not present")
        dest = self._root / "Data" / "ConnectionDiagnostics" / src.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        __import__("shutil").copytree(src, dest)
        html_path = self._root / "legacy.html"
        json_path = self._root / "legacy.json"
        export_html(src.name, html_path)
        export_json(src.name, json_path)
        html = html_path.read_text(encoding="utf-8")
        report = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertIn("without raw PSD bins", html)
        self.assertTrue(report["stats"]["rf_availability"]["metadata_only_session"])
        self.assertFalse(report["stats"]["rf_arrays_present"])
        digest = __import__("hashlib").sha256((dest / "rf.jsonl").read_bytes()).hexdigest()
        self.assertEqual(digest, "db81322f0691aad8d5832445209b4d5daabd93dc79ff91923a8f7234453dd602")

    def test_connection_only_sampling_continues(self):
        monitor = ConnectionMonitor(MockConnectionBackend())
        config = ConnectionConfig(mode=MODE_CONNECTION, sample_interval_s=0.2, probe_interval_s=0.2, duration_s=1.0, record=True)
        monitor.start(config)
        deadline = time.monotonic() + 3.0
        while monitor.running and time.monotonic() < deadline:
            time.sleep(0.05)
        monitor.stop()
        samples = ConnectionStore().load_samples(monitor.session_id)
        self.assertGreaterEqual(len(samples), 3)
        gaps = [b.monotonic_s - a.monotonic_s for a, b in zip(samples, samples[1:])]
        self.assertLess(max(gaps), 0.7)


if __name__ == "__main__":
    unittest.main()
