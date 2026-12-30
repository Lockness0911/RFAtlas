"""Phase 044.7 connection diagnostics, mocked dropouts and reports."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from rfatlas.connection.events import EventDetector, correlate_samples, merge_event_windows
from rfatlas.connection.linux import LinuxConnectionBackend, _parse_iw_link
from rfatlas.connection.mock import MockConnectionBackend
from rfatlas.connection.models import (
    MODE_COMBINED,
    MODE_CONNECTION,
    ConnectionConfig,
    ConnectionSample,
)
from rfatlas.connection.monitor import ConnectionMonitor
from rfatlas.connection.platform import preferred_platform
from rfatlas.connection.reports import export_csv, export_html
from rfatlas.connection.store import ConnectionStore
from rfatlas.connection.windows import WindowsConnectionBackend


def _sample(**kwargs) -> ConnectionSample:
    data = {
        "utc": kwargs.pop("utc", "2026-12-28T05:00:00+00:00"),
        "monotonic_s": kwargs.pop("monotonic_s", 10.0),
        "state": kwargs.pop("state", "connected"),
        "ssid": kwargs.pop("ssid", "LabNet"),
        "bssid": kwargs.pop("bssid", "aa:bb:cc:dd:ee:01"),
        "band": kwargs.pop("band", "5ghz"),
        "channel": kwargs.pop("channel", 36),
        "rssi_dbm": kwargs.pop("rssi_dbm", -48.0),
        "tx_mbps": kwargs.pop("tx_mbps", 400.0),
        "rx_mbps": kwargs.pop("rx_mbps", 400.0),
        "gateway": kwargs.pop("gateway", "192.168.1.1"),
        "gateway_status": kwargs.pop("gateway_status", "ok"),
        "internet_status": kwargs.pop("internet_status", "ok"),
        "dns_status": kwargs.pop("dns_status", "ok"),
    }
    data.update(kwargs)
    return ConnectionSample(**data)


class Phase0447Tests(unittest.TestCase):
    def setUp(self):
        self._root = Path(tempfile.mkdtemp(prefix="rfatlas_0447_"))
        self._env = mock.patch.dict(os.environ, {"RFATLAS_ROOT": str(self._root)})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(lambda: __import__("shutil").rmtree(self._root, ignore_errors=True))

    def test_unavailable_values_stay_none(self):
        sample = ConnectionSample(utc="t", monotonic_s=1.0, state="unavailable")
        self.assertIsNone(sample.rssi_dbm)
        self.assertIsNone(sample.retry_count)
        self.assertIsNone(sample.gateway_latency_ms)
        self.assertNotEqual(sample.rssi_dbm, 0)

    def test_windows_quality_is_not_rssi(self):
        backend = WindowsConnectionBackend()
        backend._call = mock.Mock(  # type: ignore[method-assign]
            return_value={
                "state": "connected",
                "ssid": "LabNet",
                "rssi_dbm": None,
                "signal_quality_pct": 91,
                "channel": 44,
                "band": "5ghz",
            }
        )
        sample = backend.sample(None)
        self.assertIsNone(sample.rssi_dbm)
        self.assertEqual(sample.signal_quality_pct, 91)
        self.assertTrue(any("not measured dBm" in note for note in sample.notes))

    def test_wsl_prefers_windows_host(self):
        with mock.patch.dict(os.environ, {"RFATLAS_CONNECTION_PLATFORM": ""}, clear=False):
            os.environ.pop("RFATLAS_CONNECTION_PLATFORM", None)
            with mock.patch("rfatlas.connection.platform.is_wsl", return_value=True), mock.patch(
                "rfatlas.connection.platform.windows_interop_available", return_value=True
            ):
                self.assertEqual(preferred_platform(), "windows")

    def test_linux_parser_and_missing_stats(self):
        parsed = _parse_iw_link(
            "Connected to aa:bb:cc:dd:ee:01 (on wlan0)\n"
            "\tSSID: LabNet\n"
            "\tfreq: 5180\n"
            "\tsignal: -52 dBm\n"
            "\trx bitrate: 400.0 MBit/s\n"
            "\ttx bitrate: 360.0 MBit/s\n"
        )
        self.assertEqual(parsed["ssid"], "LabNet")
        self.assertEqual(parsed["rssi_dbm"], -52.0)
        backend = LinuxConnectionBackend()
        with mock.patch("rfatlas.connection.linux._wireless_interfaces", return_value=["wlan0"]), mock.patch(
            "rfatlas.connection.linux._run",
            side_effect=lambda command, timeout=3.0: {
                ("iw", "dev", "wlan0", "link"): "Connected to aa:bb:cc:dd:ee:01\n\tSSID: LabNet\n\tfreq: 5180\n\tsignal: -52 dBm\n",
                ("iw", "dev", "wlan0", "station", "dump"): "",
                ("ip", "route", "show", "default", "dev", "wlan0"): "default via 192.168.1.1 dev wlan0\n",
                ("ip", "route", "show", "default"): "default via 192.168.1.1 dev wlan0\n",
            }.get(tuple(command), ""),
        ), mock.patch("rfatlas.connection.linux._iface_mac", return_value="00:11:22:33:44:55"), mock.patch(
            "rfatlas.connection.linux._nmcli", return_value=""
        ):
            sample = backend.sample("wlan0")
        self.assertEqual(sample.ssid, "LabNet")
        self.assertIsNone(sample.retry_count)
        self.assertTrue(any("unavailable" in note.lower() for note in sample.notes))

    def test_disconnect_recovery_bssid_and_channel(self):
        detector = EventDetector(ConnectionConfig())
        first = detector.observe(_sample(monotonic_s=1.0, utc="2026-12-28T05:00:01+00:00"))
        self.assertEqual(first, [])
        lost = detector.observe(_sample(state="disconnected", monotonic_s=2.0, utc="2026-12-28T05:00:02+00:00", bssid=None))
        self.assertEqual(lost[0].kind, "association_loss")
        recovered = detector.observe(
            _sample(monotonic_s=5.0, utc="2026-12-28T05:00:05+00:00", bssid="aa:bb:cc:dd:ee:99", channel=40)
        )
        kinds = [event.kind for event in recovered]
        self.assertIn("connection_recovery", kinds)
        self.assertIn("bssid_change", kinds)
        self.assertIn("channel_change", kinds)
        self.assertGreaterEqual(lost[0].preceding_s, 300)
        related = correlate_samples(lost[0], [_sample(utc="2026-12-28T04:56:00+00:00"), _sample(utc="2026-12-28T05:00:02+00:00")])
        self.assertEqual(len(related), 2)

    def test_probe_failures_are_distinguished(self):
        detector = EventDetector(ConnectionConfig(consecutive_failures=3))
        detector.observe(_sample(monotonic_s=1.0))
        isolated = detector.observe(_sample(monotonic_s=2.0, gateway_status="failed", gateway_latency_ms=None))
        self.assertEqual(isolated[0].kind, "probe_failure")
        detector.observe(_sample(monotonic_s=3.0, gateway_status="failed"))
        failed = detector.observe(_sample(monotonic_s=4.0, gateway_status="failed"))
        self.assertTrue(any(event.kind == "gateway_failure" for event in failed))
        inet = EventDetector(ConnectionConfig(consecutive_failures=2))
        inet.observe(_sample())
        inet.observe(_sample(internet_status="failed"))
        events = inet.observe(_sample(internet_status="failed"))
        self.assertTrue(any(event.kind == "internet_failure" for event in events))
        dns = EventDetector(ConnectionConfig(consecutive_failures=2))
        dns.observe(_sample())
        dns.observe(_sample(dns_status="failed"))
        events = dns.observe(_sample(dns_status="failed"))
        self.assertTrue(any(event.kind == "dns_failure" for event in events))

    def test_merge_overlapping_windows(self):
        detector = EventDetector(ConnectionConfig())
        detector.observe(_sample(utc="2026-12-28T05:00:00+00:00", monotonic_s=1.0))
        first = detector.observe(_sample(state="disconnected", utc="2026-12-28T05:01:00+00:00", monotonic_s=2.0))[0]
        detector.observe(_sample(utc="2026-12-28T05:01:10+00:00", monotonic_s=3.0))
        second = detector.observe(
            _sample(bssid="aa:bb:cc:dd:ee:22", utc="2026-12-28T05:02:00+00:00", monotonic_s=4.0)
        )[0]
        merged = merge_event_windows([first, second])
        self.assertEqual(len(merged), 1)

    def test_connection_only_monitor_records_without_rf(self):
        script = [
            {"state": "connected", "ssid": "LabNet", "bssid": "aa:bb:cc:dd:ee:01", "band": "5ghz", "channel": 36, "rssi_dbm": -45.0},
            {"state": "disconnected", "ssid": None, "bssid": None, "band": None, "channel": None, "rssi_dbm": None},
            {"state": "connected", "ssid": "LabNet", "bssid": "aa:bb:cc:dd:ee:01", "band": "5ghz", "channel": 36, "rssi_dbm": -46.0},
        ]
        rf_calls = []
        monitor = ConnectionMonitor(
            MockConnectionBackend(script),
            rf_acquire=lambda band, channel, path: rf_calls.append((band, channel, path)) or {},
        )
        config = ConnectionConfig(
            mode=MODE_CONNECTION,
            sample_interval_s=0.2,
            probe_interval_s=0.2,
            dns_interval_s=2.0,
            duration_s=1.0,
            record=True,
            graph_limit=8,
        )
        monitor.start(config)
        deadline = time.monotonic() + 3.0
        while monitor.running and time.monotonic() < deadline:
            time.sleep(0.05)
        monitor.stop()
        self.assertEqual(rf_calls, [])
        self.assertIsNotNone(monitor.session_id)
        samples = ConnectionStore().load_samples(monitor.session_id)
        self.assertGreaterEqual(len(samples), 2)
        self.assertTrue(any(sample.rssi_dbm is None for sample in samples))
        events = ConnectionStore().load_events(monitor.session_id)
        self.assertTrue(any(event.kind == "association_loss" for event in events))

    def test_combined_rf_follows_channel_and_records_gaps(self):
        calls = []

        def acquire(band, channel, path):
            calls.append((band, channel, path, time.monotonic()))
            return {
                "band": band,
                "channel": channel,
                "verified_band": band,
                "verified_channel": channel,
                "power": [1.0, 2.5, 1.2],
                "channel_context": "confirmed",
            }

        script = [
            {"state": "connected", "band": "5ghz", "channel": 36, "bssid": "aa:bb:cc:dd:ee:01", "rssi_dbm": -40.0},
            {"state": "connected", "band": "5ghz", "channel": 44, "bssid": "aa:bb:cc:dd:ee:01", "rssi_dbm": -41.0},
        ]
        monitor = ConnectionMonitor(MockConnectionBackend(script), rf_acquire=acquire)
        config = ConnectionConfig(
            mode=MODE_COMBINED,
            sample_interval_s=0.2,
            probe_interval_s=0.2,
            dns_interval_s=5.0,
            rf_interval_s=0.5,
            duration_s=1.4,
            record=True,
            follow_channel=True,
        )
        monitor.start(config)
        deadline = time.monotonic() + 3.5
        while monitor.running and time.monotonic() < deadline:
            time.sleep(0.05)
        monitor.stop()
        self.assertGreaterEqual(len(calls), 1)
        channels = {item[1] for item in calls}
        self.assertTrue(channels <= {36, 44})
        rf_rows = ConnectionStore().load_rf(monitor.session_id)
        self.assertTrue(rf_rows)
        self.assertTrue(any(row.payload.get("units") == "relative PSD (arb.)" for row in rf_rows if not row.gap))

    def test_bounded_memory_and_recovery(self):
        monitor = ConnectionMonitor(MockConnectionBackend())
        config = ConnectionConfig(
            mode=MODE_CONNECTION,
            sample_interval_s=0.2,
            probe_interval_s=0.2,
            dns_interval_s=5.0,
            duration_s=1.2,
            record=True,
            graph_limit=3,
        )
        monitor.start(config)
        session_id = monitor.session_id
        deadline = time.monotonic() + 3.0
        while monitor.running and time.monotonic() < deadline:
            time.sleep(0.05)
        snap = monitor.snapshot()
        self.assertLessEqual(len(snap["samples"]), 3)
        monitor.stop()
        store = ConnectionStore()
        manifest = store.load_manifest(session_id)
        manifest["status"] = "recording"
        store.save_manifest(manifest)
        recovered = store.recover_interrupted()
        self.assertTrue(any(item["session_id"] == session_id for item in recovered))
        self.assertEqual(store.load_manifest(session_id)["status"], "recovered")

    def test_csv_html_anonymise_and_non_causation(self):
        store = ConnectionStore()
        manifest = store.create(ConnectionConfig(), title="Report test")
        session_id = manifest["session_id"]
        store.append_sample(session_id, _sample(rssi_dbm=-42.0))
        detector = EventDetector(ConnectionConfig())
        detector.observe(_sample())
        lost = detector.observe(_sample(state="disconnected", rssi_dbm=-42.0, monotonic_s=12.0))
        store.append_event(session_id, lost[0])
        store.finish(session_id)
        csv_path = self._root / "out.csv"
        html_path = self._root / "out.html"
        export_csv(session_id, csv_path, anonymise=True)
        export_html(session_id, html_path, anonymise=True)
        csv_text = csv_path.read_text(encoding="utf-8")
        html_text = html_path.read_text(encoding="utf-8")
        self.assertNotIn("LabNet", csv_text)
        self.assertNotIn("LabNet", html_text)
        self.assertIn("Correlation is not proof of causation", html_text)
        self.assertNotIn("password", html_text.lower())


if __name__ == "__main__":
    unittest.main()
