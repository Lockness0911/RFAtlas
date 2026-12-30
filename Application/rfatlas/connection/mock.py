"""Deterministic connection backend for simulated dropout tests."""

from __future__ import annotations

import threading
import time
from typing import Any

from rfatlas.connection.backend import ConnectionBackend
from rfatlas.connection.models import (
    AdapterInfo,
    ConnectionSample,
    DiagnosticEvent,
    ProbeResult,
    STATUS_FAILED,
    STATUS_OK,
    utc_now_iso,
)


class MockConnectionBackend(ConnectionBackend):
    platform = "mock"

    def __init__(self, script: list[dict[str, Any]] | None = None) -> None:
        self.script = list(script or [])
        self.index = 0
        self.adapter_id = "mock-wifi"
        self.gateway_fail = False
        self.internet_fail = False
        self.dns_fail = False
        self.sample_delay_s = 0.0
        self.probe_delay_s = 0.0
        self.os_events: list[DiagnosticEvent] = []
        self._lock = threading.Lock()

    def list_adapters(self) -> list[AdapterInfo]:
        return [
            AdapterInfo(
                adapter_id=self.adapter_id,
                name="Mock Wi-Fi",
                description="Simulated adapter",
                mac="00:11:22:33:44:55",
                connected=True,
                platform=self.platform,
            )
        ]

    def _current(self) -> dict[str, Any]:
        if not self.script:
            return {
                "state": "connected",
                "ssid": "LabNet",
                "bssid": "aa:bb:cc:dd:ee:01",
                "band": "5ghz",
                "channel": 36,
                "centre_mhz": 5180.0,
                "rssi_dbm": -48.0,
                "tx_mbps": 400.0,
                "rx_mbps": 400.0,
                "gateway": "192.168.1.1",
            }
        item = self.script[min(self.index, len(self.script) - 1)]
        self.index += 1
        return item

    def sample(self, adapter_id: str | None) -> ConnectionSample:
        if self.sample_delay_s:
            time.sleep(self.sample_delay_s)
        with self._lock:
            data = self._current()
            self.gateway_fail = bool(data.get("gateway_fail"))
            self.internet_fail = bool(data.get("internet_fail"))
            self.dns_fail = bool(data.get("dns_fail"))
        return ConnectionSample(
            utc=utc_now_iso(),
            monotonic_s=time.monotonic(),
            adapter_id=adapter_id or self.adapter_id,
            adapter_name="Mock Wi-Fi",
            adapter_description="Simulated adapter",
            adapter_mac="00:11:22:33:44:55",
            state=str(data.get("state") or "connected"),
            ssid=data.get("ssid"),
            bssid=data.get("bssid"),
            band=data.get("band"),
            channel=data.get("channel"),
            centre_mhz=data.get("centre_mhz"),
            rssi_dbm=data.get("rssi_dbm"),
            tx_mbps=data.get("tx_mbps"),
            rx_mbps=data.get("rx_mbps"),
            retry_count=data.get("retry_count"),
            failed_count=data.get("failed_count"),
            gateway=data.get("gateway") or "192.168.1.1",
            disconnect_reason=data.get("disconnect_reason"),
            notes=list(data.get("notes") or []),
        )

    def probe_gateway(self, gateway: str | None, timeout_s: float) -> ProbeResult:
        if self.probe_delay_s:
            time.sleep(min(self.probe_delay_s, timeout_s))
        if self.gateway_fail:
            return ProbeResult(target=gateway or "", status=STATUS_FAILED, detail="simulated gateway failure")
        return ProbeResult(target=gateway or "", status=STATUS_OK, latency_ms=2.0)

    def probe_internet(self, target: str, timeout_s: float) -> ProbeResult:
        if self.probe_delay_s:
            time.sleep(min(self.probe_delay_s, timeout_s))
        if self.internet_fail:
            return ProbeResult(target=target, status=STATUS_FAILED, detail="simulated internet failure")
        return ProbeResult(target=target, status=STATUS_OK, latency_ms=12.0)

    def probe_dns(self, name: str, timeout_s: float) -> ProbeResult:
        if self.probe_delay_s:
            time.sleep(min(self.probe_delay_s, timeout_s))
        if self.dns_fail:
            return ProbeResult(target=name, status=STATUS_FAILED, detail="simulated DNS failure")
        return ProbeResult(target=name, status=STATUS_OK, latency_ms=8.0)

    def recent_os_events(self) -> list[DiagnosticEvent]:
        with self._lock:
            events = list(self.os_events)
            self.os_events = []
        return events
