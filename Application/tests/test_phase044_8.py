"""Phase 044.8 connection diagnostics corrections."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from rfatlas.connection.events import EventDetector, merge_event_windows
from rfatlas.connection.mock import MockConnectionBackend
from rfatlas.connection.models import MODE_COMBINED, MODE_CONNECTION, ConnectionConfig, ConnectionSample
from rfatlas.connection.monitor import ConnectionMonitor
from rfatlas.connection.reports import export_csv, export_html, export_rf_csv
from rfatlas.connection.stats import counter_delta, session_stats
from rfatlas.connection.store import ConnectionStore


USER_ROOT = Path(__file__).resolve().parents[2]
CONN_ONLY = "conn_20261228_162012_c6551df2"
COMBINED = "conn_20261228_162338_66d5ee26"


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
        "gateway": kwargs.pop("gateway", "192.168.1.1"),
        "gateway_status": kwargs.pop("gateway_status", "ok"),
        "internet_status": kwargs.pop("internet_status", "ok"),
        "dns_status": kwargs.pop("dns_status", "ok"),
    }
    data.update(kwargs)
    return ConnectionSample(**data)


class Phase0448Tests(unittest.TestCase):
    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_0448_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(lambda: __import__("shutil").rmtree(self._root, ignore_errors=True))

    def test_0447_hardware_sessions_match_reported_baselines(self):
        only = USER_ROOT / "Data" / "ConnectionDiagnostics" / CONN_ONLY
        combined = USER_ROOT / "Data" / "ConnectionDiagnostics" / COMBINED
        if not only.is_dir() or not combined.is_dir():
            self.skipTest("Phase 044.7 hardware sessions not present")
        only_samples = [json.loads(line) for line in (only / "samples.jsonl").read_text().splitlines() if line.strip()]
        only_events = [json.loads(line) for line in (only / "events.jsonl").read_text().splitlines() if line.strip()]
        comb_samples = [json.loads(line) for line in (combined / "samples.jsonl").read_text().splitlines() if line.strip()]
        comb_events = [json.loads(line) for line in (combined / "events.jsonl").read_text().splitlines() if line.strip()]
        rf_rows = [json.loads(line) for line in (combined / "rf.jsonl").read_text().splitlines() if line.strip()]
        self.assertEqual(len(only_samples), 138)
        self.assertEqual(len(only_events), 23)
        self.assertTrue(all(event["kind"] == "link_rate_change" for event in only_events))
        self.assertEqual(len(comb_samples), 31)
        self.assertEqual(len(comb_events), 18)
        self.assertEqual(sum(1 for row in rf_rows if row["engine"] == "rf_psd"), 31)
        self.assertEqual(sum(1 for row in rf_rows if row["engine"] == "environment"), 31)
        self.assertTrue(all(row.get("channel") == 44 and row.get("channel_context") == "confirmed" for row in rf_rows if row["engine"] == "rf_psd"))
        self.assertFalse(any(isinstance((row.get("payload") or {}).get("power"), list) for row in rf_rows))

    def test_0447_sessions_remain_exportable(self):
        src = USER_ROOT / "Data" / "ConnectionDiagnostics" / COMBINED
        if not src.is_dir():
            self.skipTest("Phase 044.7 hardware sessions not present")
        dest = self._root / "Data" / "ConnectionDiagnostics" / COMBINED
        dest.parent.mkdir(parents=True, exist_ok=True)
        __import__("shutil").copytree(src, dest)
        html_path = self._root / "legacy.html"
        csv_path = self._root / "legacy.csv"
        export_html(COMBINED, html_path)
        export_csv(COMBINED, csv_path)
        html = html_path.read_text(encoding="utf-8")
        self.assertIn("Correlation is not proof of causation", html)
        self.assertIn("without raw PSD bins", html)
        self.assertIn("31", html)
        digest = hashlib.sha256(src.joinpath("rf.jsonl").read_bytes()).hexdigest()
        self.assertEqual(digest, "db81322f0691aad8d5832445209b4d5daabd93dc79ff91923a8f7234453dd602")

    def test_ordinary_rate_adaptation_is_not_an_event(self):
        detector = EventDetector(ConnectionConfig())
        detector.observe(_sample(rx_mbps=865.0, monotonic_s=1.0))
        events = detector.observe(_sample(rx_mbps=961.0, monotonic_s=2.0, utc="2026-12-28T05:00:02+00:00"))
        self.assertFalse(any(event.kind in {"link_rate_change", "link_degradation"} for event in events))
        lost = detector.observe(_sample(state="disconnected", rx_mbps=None, monotonic_s=3.0, utc="2026-12-28T05:00:03+00:00"))
        self.assertEqual(lost[0].kind, "association_loss")

    def test_persistent_link_degradation_and_hysteresis(self):
        detector = EventDetector(ConnectionConfig(rate_degrade_mbps=200.0, rate_persist_samples=3, rate_degrade_ratio=0.35))
        detector.observe(_sample(rx_mbps=900.0, monotonic_s=1.0))
        detector.observe(_sample(rx_mbps=500.0, monotonic_s=2.0))
        detector.observe(_sample(rx_mbps=480.0, monotonic_s=3.0))
        events = detector.observe(_sample(rx_mbps=460.0, monotonic_s=4.0, utc="2026-12-28T05:00:04+00:00"))
        self.assertTrue(any(event.kind == "link_degradation" for event in events))
        recovered = detector.observe(_sample(rx_mbps=880.0, monotonic_s=5.0, utc="2026-12-28T05:00:05+00:00"))
        self.assertTrue(any(event.kind == "link_rate_recovery" for event in recovered))
        merged = merge_event_windows(events)
        self.assertEqual(merged, [])

    def test_slow_rf_does_not_block_connection_sampling(self):
        def slow_rf(band, channel, path):
            time.sleep(0.8)
            return {
                "band": band,
                "channel": channel,
                "verified_band": band,
                "verified_channel": channel,
                "power": [1.0, 2.0, 1.5],
                "channel_context": "confirmed",
                "timing": {"retune_s": 0.0, "measure_s": 0.8, "total_s": 0.8, "verify_s": None},
            }

        monitor = ConnectionMonitor(MockConnectionBackend(), rf_acquire=slow_rf)
        config = ConnectionConfig(
            mode=MODE_COMBINED,
            sample_interval_s=0.2,
            probe_interval_s=0.2,
            dns_interval_s=2.0,
            rf_interval_s=0.5,
            duration_s=2.0,
            record=True,
            environment=False,
        )
        monitor.start(config)
        deadline = time.monotonic() + 4.0
        while monitor.running and time.monotonic() < deadline:
            time.sleep(0.05)
        monitor.stop()
        samples = ConnectionStore().load_samples(monitor.session_id)
        rf_rows = [row for row in ConnectionStore().load_rf(monitor.session_id) if row.engine == "rf_psd" and not row.gap]
        self.assertGreaterEqual(len(samples), 6)
        self.assertGreaterEqual(len(rf_rows), 1)
        self.assertTrue(any(isinstance(row.payload.get("power"), list) for row in rf_rows))
        gaps = [b.monotonic_s - a.monotonic_s for a, b in zip(samples, samples[1:])]
        self.assertLess(max(gaps), 0.7)

    def test_independent_probe_timeouts_and_disconnect_recovery(self):
        backend = MockConnectionBackend(
            [
                {"state": "connected", "gateway_fail": True, "rssi_dbm": -42.0, "rx_mbps": 800.0},
                {"state": "connected", "internet_fail": True, "rssi_dbm": -42.0, "rx_mbps": 800.0},
                {"state": "connected", "dns_fail": True, "rssi_dbm": -42.0, "rx_mbps": 800.0},
                {"state": "disconnected", "rssi_dbm": None, "rx_mbps": None, "bssid": None},
                {"state": "disconnected", "rssi_dbm": None, "rx_mbps": None, "bssid": None},
                {"state": "connected", "bssid": "aa:bb:cc:dd:ee:99", "channel": 40, "rssi_dbm": -50.0, "rx_mbps": 700.0},
            ]
        )
        monitor = ConnectionMonitor(backend)
        config = ConnectionConfig(
            mode=MODE_CONNECTION,
            sample_interval_s=0.2,
            probe_interval_s=0.2,
            dns_interval_s=0.2,
            consecutive_failures=1,
            duration_s=1.6,
            record=True,
        )
        monitor.start(config)
        deadline = time.monotonic() + 3.5
        while monitor.running and time.monotonic() < deadline:
            time.sleep(0.05)
        monitor.stop()
        events = ConnectionStore().load_events(monitor.session_id)
        kinds = {event.kind for event in events}
        self.assertIn("association_loss", kinds)
        self.assertTrue({"gateway_failure", "internet_failure", "dns_failure"} & kinds)
        samples = ConnectionStore().load_samples(monitor.session_id)
        self.assertTrue(any(sample.rssi_dbm is None for sample in samples))

    def test_counter_reset_and_reports(self):
        delta = counter_delta([10, 12, 3, 5])
        self.assertEqual(delta["resets"], 1)
        self.assertEqual(delta["delta"], 7)
        store = ConnectionStore()
        manifest = store.create(ConnectionConfig(), title="Report")
        session_id = manifest["session_id"]
        store.append_sample(session_id, _sample(retry_count=10, failed_count=1, monotonic_s=1.0, utc="2026-12-28T05:00:01+00:00"))
        store.append_sample(session_id, _sample(retry_count=14, failed_count=1, monotonic_s=2.1, utc="2026-12-28T05:00:02+00:00"))
        store.finish(session_id)
        html_path = self._root / "report.html"
        csv_path = self._root / "report.csv"
        rf_path = self._root / "rf.csv"
        export_html(session_id, html_path, anonymise=True)
        export_csv(session_id, csv_path, anonymise=True)
        export_rf_csv(session_id, rf_path)
        html = html_path.read_text(encoding="utf-8")
        csv_text = csv_path.read_text(encoding="utf-8")
        self.assertIn("achieved", html)
        self.assertIn("Elapsed time (s)", html)
        self.assertIn("1 s", html)
        self.assertIn("Retry percentages are omitted", html)
        self.assertNotIn("LabNet", html)
        self.assertNotIn("LabNet", csv_text)
        stats = session_stats(store.load_manifest(session_id), store.load_samples(session_id), [], [])
        self.assertEqual(stats["rssi"]["min"], -42.0)
        self.assertIsNone(stats["rf_psd_peak"]["avg"])

    def test_connection_only_and_combined_sampling_are_comparable(self):
        def slow_rf(band, channel, path):
            time.sleep(0.6)
            return {
                "band": band,
                "channel": channel,
                "verified_band": band,
                "verified_channel": channel,
                "power": [1.0, 3.0, 2.0],
                "channel_context": "confirmed",
                "timing": {"retune_s": 0.0, "measure_s": 0.6, "total_s": 0.6, "verify_s": None, "queue_wait_s": 0.0},
            }

        def run(mode, rf=None):
            monitor = ConnectionMonitor(MockConnectionBackend(), rf_acquire=rf)
            config = ConnectionConfig(
                mode=mode,
                sample_interval_s=0.25,
                probe_interval_s=0.25,
                dns_interval_s=2.0,
                rf_interval_s=0.5,
                duration_s=2.0,
                record=True,
                environment=False,
            )
            monitor.start(config)
            deadline = time.monotonic() + 4.0
            while monitor.running and time.monotonic() < deadline:
                time.sleep(0.05)
            monitor.stop()
            samples = ConnectionStore().load_samples(monitor.session_id)
            gaps = [b.monotonic_s - a.monotonic_s for a, b in zip(samples, samples[1:])]
            return samples, gaps

        only_samples, only_gaps = run(MODE_CONNECTION)
        comb_samples, comb_gaps = run(MODE_COMBINED, slow_rf)
        self.assertGreaterEqual(len(only_samples), 6)
        self.assertGreaterEqual(len(comb_samples), 6)
        self.assertLess(abs(len(only_samples) - len(comb_samples)), 3)
        self.assertLess(max(only_gaps), 0.7)
        self.assertLess(max(comb_gaps), 0.7)

    def test_graph_memory_stays_bounded(self):
        monitor = ConnectionMonitor(MockConnectionBackend())
        config = ConnectionConfig(mode=MODE_CONNECTION, sample_interval_s=0.2, duration_s=1.4, record=True, graph_limit=3)
        monitor.start(config)
        deadline = time.monotonic() + 3.0
        while monitor.running and time.monotonic() < deadline:
            time.sleep(0.05)
        monitor.stop()
        snap = monitor.snapshot()
        self.assertLessEqual(len(snap["samples"]), 3)
        stored = ConnectionStore().load_samples(monitor.session_id)
        self.assertGreater(len(stored), 3)
        self.assertGreaterEqual(snap["stats"]["dropped_samples"], 1)

    def test_unavailable_rssi_is_not_zero(self):
        sample = ConnectionSample(utc="t", monotonic_s=1.0, state="disconnected")
        self.assertIsNone(sample.rssi_dbm)
        self.assertNotEqual(sample.rssi_dbm, 0)


if __name__ == "__main__":
    unittest.main()
