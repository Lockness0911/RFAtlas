"""Dropout detection and timestamp correlation."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from rfatlas.connection.models import ConnectionConfig, ConnectionSample, DiagnosticEvent


def _parse_utc(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _shift(utc: str, seconds: float) -> str:
    stamp = _parse_utc(utc)
    if stamp is None:
        return utc
    return (stamp + timedelta(seconds=seconds)).isoformat()


class EventDetector:
    def __init__(self, config: ConnectionConfig):
        self.config = config
        self._prev: ConnectionSample | None = None
        self._last_bssid: str | None = None
        self._rate_baseline: float | None = None
        self._rate_low_count = 0
        self._rate_degraded = False
        self._gw_fail = 0
        self._inet_fail = 0
        self._dns_fail = 0
        self._open: dict[str, DiagnosticEvent] = {}

    def observe(self, sample: ConnectionSample) -> list[DiagnosticEvent]:
        events: list[DiagnosticEvent] = []
        prev = self._prev
        if prev is not None:
            if prev.state == "connected" and sample.state != "connected":
                events.append(self._open_event("association_loss", sample, "Wireless association lost"))
            if prev.state != "connected" and sample.state == "connected":
                events.append(self._close_event("association_loss", sample, "connection_recovery", "Wireless association recovered"))
            previous_bssid = prev.bssid or self._last_bssid
            if previous_bssid and sample.bssid and previous_bssid != sample.bssid:
                events.append(
                    self._instant(
                        "bssid_change",
                        sample,
                        f"BSSID changed from {previous_bssid} to {sample.bssid}",
                        {"from": previous_bssid, "to": sample.bssid},
                    )
                )
            if (prev.channel and sample.channel and prev.channel != sample.channel) or (
                prev.band and sample.band and prev.band != sample.band
            ):
                events.append(
                    self._instant(
                        "channel_change",
                        sample,
                        f"Channel or band changed to {sample.band} {sample.channel}",
                        {"from_band": prev.band, "from_channel": prev.channel, "to_band": sample.band, "to_channel": sample.channel},
                    )
                )
            if prev.adapter_id and sample.adapter_id and prev.adapter_id != sample.adapter_id:
                events.append(self._instant("adapter_reset", sample, "Connected adapter identity changed", {"from": prev.adapter_id, "to": sample.adapter_id}))
            if (
                prev.rssi_dbm is not None
                and sample.rssi_dbm is not None
                and abs(sample.rssi_dbm - prev.rssi_dbm) >= self.config.rssi_change_db
            ):
                events.append(
                    self._instant(
                        "signal_change",
                        sample,
                        f"RSSI changed from {prev.rssi_dbm:.1f} dBm to {sample.rssi_dbm:.1f} dBm",
                        {"from_dbm": prev.rssi_dbm, "to_dbm": sample.rssi_dbm},
                    )
                )
            rate = sample.rx_mbps if sample.rx_mbps is not None else sample.tx_mbps
            events.extend(self._rate_events(sample, rate))
        events.extend(self._probe_events(sample))
        if sample.bssid:
            self._last_bssid = sample.bssid
        rate = sample.rx_mbps if sample.rx_mbps is not None else sample.tx_mbps
        if self._prev is None and rate is not None:
            self._rate_baseline = rate
        self._prev = sample
        return [event for event in events if event is not None]

    def _rate_events(self, sample: ConnectionSample, rate: float | None) -> list[DiagnosticEvent]:
        if rate is None:
            return []
        if self._rate_baseline is None:
            self._rate_baseline = rate
            return []
        drop = self._rate_baseline - rate
        magnitude = max(self.config.rate_degrade_mbps, self._rate_baseline * self.config.rate_degrade_ratio)
        persist = max(1, self.config.rate_persist_samples)
        events: list[DiagnosticEvent] = []
        if not self._rate_degraded:
            if drop >= magnitude:
                self._rate_low_count += 1
            else:
                self._rate_low_count = 0
                if rate > self._rate_baseline:
                    self._rate_baseline = rate
            if self._rate_low_count >= persist:
                self._rate_degraded = True
                event = self._instant(
                    "link_degradation",
                    sample,
                    f"Link rate stayed {drop:.0f} Mbps below {self._rate_baseline:.0f} Mbps",
                    {
                        "baseline_mbps": self._rate_baseline,
                        "rate_mbps": rate,
                        "drop_mbps": drop,
                        "persist_samples": persist,
                    },
                )
                events.append(event)
        else:
            recover_level = self._rate_baseline - magnitude + self.config.rate_hysteresis_mbps
            if rate >= recover_level:
                self._rate_degraded = False
                self._rate_low_count = 0
                events.append(
                    self._instant(
                        "link_rate_recovery",
                        sample,
                        f"Link rate recovered to {rate:.0f} Mbps",
                        {"baseline_mbps": self._rate_baseline, "rate_mbps": rate},
                    )
                )
                self._rate_baseline = max(self._rate_baseline, rate)
        return events

    def _probe_events(self, sample: ConnectionSample) -> list[DiagnosticEvent]:
        events: list[DiagnosticEvent] = []
        self._gw_fail = self._gw_fail + 1 if sample.gateway_status == "failed" else 0
        self._inet_fail = self._inet_fail + 1 if sample.internet_status == "failed" else 0
        self._dns_fail = self._dns_fail + 1 if sample.dns_status == "failed" else 0
        need = max(1, self.config.consecutive_failures)
        if sample.gateway_status == "failed" and self._gw_fail == 1:
            events.append(self._instant("probe_failure", sample, "Isolated gateway probe failure", {"probe": "gateway"}))
        if sample.internet_status == "failed" and self._inet_fail == 1:
            events.append(self._instant("probe_failure", sample, "Isolated internet probe failure", {"probe": "internet"}))
        if sample.dns_status == "failed" and self._dns_fail == 1:
            events.append(self._instant("probe_failure", sample, "Isolated DNS probe failure", {"probe": "dns"}))
        if self._gw_fail == need:
            events.append(self._open_event("gateway_failure", sample, "Gateway connectivity failed on consecutive probes"))
        if self._inet_fail == need:
            events.append(self._open_event("internet_failure", sample, "External connectivity failed on consecutive probes"))
        if self._dns_fail == need:
            events.append(self._open_event("dns_failure", sample, "DNS resolution failed on consecutive checks"))
        if sample.gateway_status == "ok" and "gateway_failure" in self._open:
            events.append(self._close_event("gateway_failure", sample, "connection_recovery", "Gateway connectivity recovered"))
        if sample.internet_status == "ok" and "internet_failure" in self._open:
            events.append(self._close_event("internet_failure", sample, "connection_recovery", "External connectivity recovered"))
        if sample.dns_status == "ok" and "dns_failure" in self._open:
            events.append(self._close_event("dns_failure", sample, "connection_recovery", "DNS resolution recovered"))
        return events

    def _instant(self, kind: str, sample: ConnectionSample, summary: str, evidence: dict) -> DiagnosticEvent:
        event = DiagnosticEvent(
            event_id=f"evt_{uuid.uuid4().hex[:10]}",
            kind=kind,
            utc=sample.utc,
            monotonic_s=sample.monotonic_s,
            summary=summary,
            evidence=evidence,
        )
        self._attach_window(event)
        return event

    def _open_event(self, kind: str, sample: ConnectionSample, summary: str) -> DiagnosticEvent:
        event = DiagnosticEvent(
            event_id=f"evt_{uuid.uuid4().hex[:10]}",
            kind=kind,
            utc=sample.utc,
            monotonic_s=sample.monotonic_s,
            summary=summary,
            evidence={"state": sample.state, "bssid": sample.bssid, "channel": sample.channel},
        )
        self._attach_window(event)
        self._open[kind] = event
        return event

    def _close_event(self, open_kind: str, sample: ConnectionSample, kind: str, summary: str) -> DiagnosticEvent:
        opened = self._open.pop(open_kind, None)
        duration = None
        if opened is not None:
            duration = max(0.0, sample.monotonic_s - opened.monotonic_s)
            opened.duration_s = duration
            opened.recovered_utc = sample.utc
            opened.window_end_utc = _shift(sample.utc, opened.subsequent_s)
        event = DiagnosticEvent(
            event_id=f"evt_{uuid.uuid4().hex[:10]}",
            kind=kind,
            utc=sample.utc,
            monotonic_s=sample.monotonic_s,
            summary=summary,
            evidence={"recovered_from": open_kind, "duration_s": duration},
            duration_s=duration,
        )
        self._attach_window(event)
        return event

    def _attach_window(self, event: DiagnosticEvent) -> None:
        event.window_start_utc = _shift(event.utc, -event.preceding_s)
        end = event.recovered_utc or event.utc
        event.window_end_utc = _shift(end, event.subsequent_s)


def merge_event_windows(events: list[DiagnosticEvent]) -> list[tuple[str, str, list[str]]]:
    windows = []
    for event in events:
        if event.kind in {
            "probe_failure",
            "signal_change",
            "link_rate_change",
            "link_degradation",
            "link_rate_recovery",
            "os_wlan_event",
        }:
            continue
        start = event.window_start_utc or event.utc
        end = event.window_end_utc or event.utc
        windows.append([start, end, [event.event_id]])
    windows.sort(key=lambda item: item[0])
    merged: list[tuple[str, str, list[str]]] = []
    for start, end, ids in windows:
        if not merged:
            merged.append((start, end, ids))
            continue
        last_start, last_end, last_ids = merged[-1]
        if start <= last_end:
            merged[-1] = (last_start, max(last_end, end), last_ids + ids)
        else:
            merged.append((start, end, ids))
    return merged


def correlate_samples(event: DiagnosticEvent, samples: list[ConnectionSample]) -> list[ConnectionSample]:
    start = event.window_start_utc or event.utc
    end = event.window_end_utc or event.utc
    return [sample for sample in samples if start <= sample.utc <= end]
