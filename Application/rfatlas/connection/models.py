"""Connection diagnostic records. Unavailable values stay None."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


MODE_CONNECTION = "connection"
MODE_RF = "rf"
MODE_COMBINED = "combined"

STATUS_OK = "ok"
STATUS_UNAVAILABLE = "unavailable"
STATUS_UNMEASURED = "unmeasured"
STATUS_FAILED = "failed"
STATUS_DISCONNECTED = "disconnected"


def utc_now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


@dataclass
class AdapterInfo:
    adapter_id: str
    name: str
    description: str = ""
    mac: str | None = None
    connected: bool | None = None
    platform: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ProbeResult:
    target: str
    status: str
    latency_ms: float | None = None
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ConnectionSample:
    utc: str
    monotonic_s: float
    adapter_id: str | None = None
    adapter_name: str | None = None
    adapter_description: str | None = None
    adapter_mac: str | None = None
    state: str = STATUS_UNAVAILABLE
    ssid: str | None = None
    bssid: str | None = None
    band: str | None = None
    channel: int | None = None
    centre_mhz: float | None = None
    rssi_dbm: float | None = None
    signal_quality_pct: float | None = None
    tx_mbps: float | None = None
    rx_mbps: float | None = None
    retry_count: int | None = None
    failed_count: int | None = None
    fcs_errors: int | None = None
    gateway: str | None = None
    gateway_latency_ms: float | None = None
    gateway_status: str = STATUS_UNMEASURED
    internet_target: str | None = None
    internet_latency_ms: float | None = None
    internet_status: str = STATUS_UNMEASURED
    dns_name: str | None = None
    dns_latency_ms: float | None = None
    dns_status: str = STATUS_UNMEASURED
    disconnect_reason: str | None = None
    sample_delay_s: float | None = None
    missed_deadline: bool = False
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ConnectionSample":
        known = {k: data.get(k) for k in cls.__dataclass_fields__}
        known["notes"] = list(data.get("notes") or [])
        known["utc"] = str(data.get("utc") or "")
        known["monotonic_s"] = float(data.get("monotonic_s") or 0.0)
        known["state"] = str(data.get("state") or STATUS_UNAVAILABLE)
        known["missed_deadline"] = bool(data.get("missed_deadline"))
        return cls(**known)  # type: ignore[arg-type]


@dataclass
class DiagnosticEvent:
    event_id: str
    kind: str
    utc: str
    monotonic_s: float
    summary: str
    evidence: dict[str, Any] = field(default_factory=dict)
    duration_s: float | None = None
    recovered_utc: str | None = None
    window_start_utc: str | None = None
    window_end_utc: str | None = None
    preceding_s: float = 300.0
    subsequent_s: float = 300.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DiagnosticEvent":
        return cls(
            event_id=str(data.get("event_id") or ""),
            kind=str(data.get("kind") or ""),
            utc=str(data.get("utc") or ""),
            monotonic_s=float(data.get("monotonic_s") or 0.0),
            summary=str(data.get("summary") or ""),
            evidence=dict(data.get("evidence") or {}),
            duration_s=data.get("duration_s"),
            recovered_utc=data.get("recovered_utc"),
            window_start_utc=data.get("window_start_utc"),
            window_end_utc=data.get("window_end_utc"),
            preceding_s=float(data.get("preceding_s") or 300.0),
            subsequent_s=float(data.get("subsequent_s") or 300.0),
        )


@dataclass
class ConnectionConfig:
    mode: str = MODE_CONNECTION
    adapter_id: str | None = None
    sample_interval_s: float = 1.0
    probe_interval_s: float = 1.0
    dns_interval_s: float = 10.0
    duration_s: float | None = None
    internet_target: str = "1.1.1.1"
    dns_name: str = "dns.google"
    probe_timeout_s: float = 1.0
    record: bool = True
    rf_recording: bool = False
    environment: bool = False
    follow_channel: bool = True
    rf_path: int = 0
    rf_interval_s: float = 2.0
    consecutive_failures: int = 3
    rssi_change_db: float = 8.0
    rate_change_mbps: float = 50.0
    rate_degrade_mbps: float = 200.0
    rate_degrade_ratio: float = 0.35
    rate_persist_samples: int = 3
    rate_hysteresis_mbps: float = 40.0
    graph_limit: int = 1800
    rssi_scale_mode: str = "fixed"
    rssi_ymin: float = -100.0
    rssi_ymax: float = -20.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RfObservation:
    utc: str
    monotonic_s: float
    engine: str
    band: str | None
    channel: int | None
    path: int | None
    channel_context: str
    gap: bool = False
    detail: str = ""
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
