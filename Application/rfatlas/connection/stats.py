"""Session statistics for connection diagnostic reports."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from statistics import mean
from typing import Any

from rfatlas.connection.models import ConnectionSample, DiagnosticEvent, RfObservation
from rfatlas.connection.rf_analysis import apply_derived_stats, rf_availability

DROPOUT_KINDS = frozenset({"association_loss", "gateway_failure", "internet_failure", "dns_failure"})
INCIDENT_SKEW_S = 2.0
_OPEN_END = datetime.max.replace(tzinfo=timezone.utc)


def _parse(utc: str) -> datetime | None:
    if not utc:
        return None
    text = utc.replace("Z", "+00:00")
    if "." in text:
        head, rest = text.split(".", 1)
        digits = ""
        tz = rest
        for index, char in enumerate(rest):
            if char.isdigit():
                digits += char
            else:
                tz = rest[index:]
                break
        else:
            tz = ""
        text = f"{head}.{digits[:6]}{tz}" if digits else f"{head}{tz}"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _gaps(samples: list[ConnectionSample]) -> list[float]:
    gaps = []
    for prev, sample in zip(samples, samples[1:]):
        start = _parse(prev.utc)
        end = _parse(sample.utc)
        if start is None or end is None:
            continue
        gaps.append((end - start).total_seconds())
    return gaps


def _values(samples: list[ConnectionSample], attr: str) -> list[float]:
    out = []
    for sample in samples:
        value = getattr(sample, attr)
        if isinstance(value, (int, float)):
            out.append(float(value))
    return out


def _summary(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"min": None, "max": None, "avg": None}
    return {"min": min(values), "max": max(values), "avg": mean(values)}


def counter_delta(values: list[int | None]) -> dict[str, Any]:
    usable = [value for value in values if value is not None]
    if len(usable) < 2:
        return {"delta": None, "resets": 0, "available": False}
    delta = 0
    resets = 0
    prev = usable[0]
    for value in usable[1:]:
        if value >= prev:
            delta += value - prev
        else:
            resets += 1
            delta += value
        prev = value
    return {"delta": delta, "resets": resets, "available": True}


def probe_stats(samples: list[ConnectionSample], probes: list[dict[str, Any]], kind: str) -> dict[str, Any]:
    if probes:
        rows = [row for row in probes if row.get("kind") == kind]
        attempts = len(rows)
        successes = sum(1 for row in rows if row.get("status") == "ok")
        failures = sum(1 for row in rows if row.get("status") == "failed")
        unavailable = sum(1 for row in rows if row.get("status") not in {"ok", "failed"})
        latencies = [float(row["latency_ms"]) for row in rows if row.get("latency_ms") is not None]
    else:
        status_attr = {"gateway": "gateway_status", "internet": "internet_status", "dns": "dns_status"}[kind]
        latency_attr = {"gateway": "gateway_latency_ms", "internet": "internet_latency_ms", "dns": "dns_latency_ms"}[kind]
        measured = [sample for sample in samples if getattr(sample, status_attr) not in {None, "unmeasured"}]
        attempts = len(measured)
        successes = sum(1 for sample in measured if getattr(sample, status_attr) == "ok")
        failures = sum(1 for sample in measured if getattr(sample, status_attr) == "failed")
        unavailable = sum(1 for sample in measured if getattr(sample, status_attr) not in {"ok", "failed"})
        latencies = _values(measured, latency_attr)
    decided = successes + failures
    loss = None if decided == 0 else failures / decided
    return {
        "attempts": attempts,
        "successes": successes,
        "failures": failures,
        "unavailable": unavailable,
        "packet_loss": loss,
        "latency": _summary(latencies),
    }


def _row_times(rows: list[RfObservation]) -> list[float]:
    times = []
    for row in rows:
        started = _parse(str((row.payload or {}).get("started_utc") or row.utc or ""))
        if started is not None:
            times.append(started.timestamp())
        else:
            times.append(float(row.monotonic_s))
    return times


def _intervals(times: list[float]) -> list[float]:
    return [later - earlier for earlier, later in zip(times, times[1:]) if later >= earlier]


def _event_time(event: DiagnosticEvent) -> datetime | None:
    parsed = _parse(event.utc)
    if parsed is not None:
        return parsed
    return None


def _recovery_end(event: DiagnosticEvent, events: list[DiagnosticEvent], start: datetime) -> datetime:
    if event.recovered_utc:
        recovered = _parse(event.recovered_utc)
        if recovered is not None:
            return recovered
    if event.duration_s is not None:
        return start + timedelta(seconds=max(0.0, float(event.duration_s)))
    if (event.evidence or {}).get("os_event_id") is not None:
        return start
    for other in events:
        if other.kind != "connection_recovery":
            continue
        recovered_from = (other.evidence or {}).get("recovered_from")
        if recovered_from != event.kind:
            continue
        recovered = _event_time(other)
        if recovered is not None and recovered >= start:
            return recovered
    return start


def _detector_event_open(event: DiagnosticEvent, events: list[DiagnosticEvent], start: datetime) -> bool:
    if (event.evidence or {}).get("os_event_id") is not None:
        return False
    if event.recovered_utc or event.duration_s is not None:
        return False
    for other in events:
        if other.kind != "connection_recovery":
            continue
        if (other.evidence or {}).get("recovered_from") != event.kind:
            continue
        recovered = _event_time(other)
        if recovered is not None and recovered >= start:
            return False
    return True


def _merge_end(event: DiagnosticEvent, events: list[DiagnosticEvent], start: datetime) -> datetime:
    if _detector_event_open(event, events, start):
        return _OPEN_END
    return _recovery_end(event, events, start)


def dropout_incidents(events: list[DiagnosticEvent], *, skew_s: float = INCIDENT_SKEW_S) -> list[dict[str, Any]]:
    """Merge overlapping dropout notifications into distinct outage incidents."""
    windows: list[tuple[datetime, datetime, DiagnosticEvent]] = []
    for event in events:
        if event.kind not in DROPOUT_KINDS:
            continue
        start = _event_time(event)
        if start is None:
            continue
        windows.append((start, _merge_end(event, events, start), event))
    windows.sort(key=lambda item: (item[0], item[1]))
    merged: list[dict[str, Any]] = []
    skew = timedelta(seconds=max(0.0, skew_s))
    for start, end, event in windows:
        limit = merged[-1]["end"] if merged else None
        if limit is not None and limit < _OPEN_END:
            limit = limit + skew
        if merged and limit is not None and start <= limit:
            current = merged[-1]
            current["end"] = max(current["end"], end)
            current["events"].append(event)
            current["event_ids"].append(event.event_id)
            continue
        merged.append(
            {
                "start": start,
                "end": end,
                "events": [event],
                "event_ids": [event.event_id],
            }
        )
    incidents = []
    for item in merged:
        windows = []
        for event in item["events"]:
            start = _event_time(event)
            if start is None:
                continue
            windows.append((start, _recovery_end(event, events, start)))
        duration = _union_duration(windows)
        incidents.append(
            {
                "start_utc": item["start"].isoformat(),
                "end_utc": item["end"].isoformat(),
                "duration_s": duration,
                "event_ids": list(item["event_ids"]),
                "kinds": [event.kind for event in item["events"]],
            }
        )
    return incidents


def _union_duration(windows: list[tuple[datetime | None, datetime | None]]) -> float:
    spans = sorted((start, end) for start, end in windows if start is not None and end is not None and end >= start)
    if not spans:
        return 0.0
    total = 0.0
    current_start, current_end = spans[0]
    for start, end in spans[1:]:
        if start <= current_end:
            current_end = max(current_end, end)
            continue
        total += (current_end - current_start).total_seconds()
        current_start, current_end = start, end
    total += (current_end - current_start).total_seconds()
    return total


def session_stats(
    manifest: dict[str, Any],
    samples: list[ConnectionSample],
    events: list[DiagnosticEvent],
    rf_rows: list[RfObservation],
    probes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    probes = probes or []
    gaps = _gaps(samples)
    started = _parse(str(manifest.get("started_at") or ""))
    ended = _parse(str(manifest.get("ended_at") or ""))
    duration = None
    if started and ended:
        duration = (ended - started).total_seconds()
    elif samples:
        first = _parse(samples[0].utc)
        last = _parse(samples[-1].utc)
        if first and last:
            duration = (last - first).total_seconds()
    config = dict(manifest.get("config") or {})
    delayed_samples = sum(1 for sample in samples if (sample.sample_delay_s or 0) > 0.25)
    missed_deadlines = sum(1 for sample in samples if sample.missed_deadline)
    delayed = sum(1 for sample in samples if sample.missed_deadline or (sample.sample_delay_s or 0) > 0.25)
    startup_delay = None if not samples else samples[0].sample_delay_s
    availability = rf_availability(rf_rows)
    rf_psd = [row for row in rf_rows if row.engine == "rf_psd" and not row.gap]
    env = [row for row in rf_rows if row.engine == "environment" and not row.gap]
    derived_payloads = [apply_derived_stats(row.payload) for row in rf_psd]
    rf_peaks = [payload.get("peak_relative") for payload in derived_payloads if payload.get("peak_relative") is not None]
    rf_means = [payload.get("mean_relative") for payload in derived_payloads if payload.get("mean_relative") is not None]
    raw_peaks = [
        payload.get("peak_relative_including_centre_bin")
        for payload in derived_payloads
        if payload.get("peak_relative_including_centre_bin") is not None
    ]
    excludes = any(payload.get("derived_excludes_centre_bin") for payload in derived_payloads)
    noise = [row.payload.get("noise_dbm") for row in env if row.payload.get("noise_dbm") is not None]
    cca = [row.payload.get("cca_primary") for row in env if row.payload.get("cca_primary") is not None]
    idle = [row.payload.get("idle_percent") for row in env if row.payload.get("idle_percent") is not None]
    nhm = [row.payload.get("nhm_percent") for row in env if row.payload.get("nhm_percent") is not None]
    psd_intervals = _intervals(_row_times(rf_psd))
    env_intervals = _intervals(_row_times(env))
    operation_durations = [
        float((row.payload or {}).get("timing", {}).get("total_s"))
        for row in rf_psd
        if (row.payload or {}).get("timing", {}).get("total_s") is not None
    ]
    bssid_changes = sum(1 for event in events if event.kind == "bssid_change")
    channel_changes = sum(1 for event in events if event.kind == "channel_change")
    incidents = dropout_incidents(events)
    downtime = sum(incident["duration_s"] for incident in incidents)
    return {
        "duration_s": duration,
        "sample_count": len(samples),
        "event_count": len(events),
        "configured_sample_interval_s": config.get("sample_interval_s"),
        "achieved_sample_interval_s": None if not gaps else mean(gaps),
        "gap_min_s": None if not gaps else min(gaps),
        "gap_max_s": None if not gaps else max(gaps),
        "gap_avg_s": None if not gaps else mean(gaps),
        "startup_delay_s": startup_delay,
        "delayed_samples": delayed_samples,
        "missed_deadline_samples": missed_deadlines,
        "delayed_or_missed_samples": delayed,
        "rssi": _summary(_values(samples, "rssi_dbm")),
        "tx_mbps": _summary(_values(samples, "tx_mbps")),
        "rx_mbps": _summary(_values(samples, "rx_mbps")),
        "gateway": probe_stats(samples, probes, "gateway"),
        "internet": probe_stats(samples, probes, "internet"),
        "dns": probe_stats(samples, probes, "dns"),
        "bssid_changes": bssid_changes,
        "channel_changes": channel_changes,
        "retry": counter_delta([sample.retry_count for sample in samples]),
        "failed": counter_delta([sample.failed_count for sample in samples]),
        "dropout_count": len(incidents),
        "downtime_s": downtime,
        "rf_psd_count": availability["complete"] + availability["partial"] + availability["metadata_only"],
        "rf_availability": availability,
        "rf_psd_peak": _summary([float(v) for v in rf_peaks]),
        "rf_psd_mean": _summary([float(v) for v in rf_means]),
        "rf_psd_peak_including_centre_bin": _summary([float(v) for v in raw_peaks]),
        "rf_derived_excludes_centre_bin": excludes,
        "rf_arrays_present": availability["rf_arrays_present"],
        "configured_rf_interval_s": config.get("rf_interval_s"),
        "achieved_psd_interval_s": None if not psd_intervals else mean(psd_intervals),
        "psd_interval_min_s": None if not psd_intervals else min(psd_intervals),
        "psd_interval_max_s": None if not psd_intervals else max(psd_intervals),
        "achieved_environment_interval_s": None if not env_intervals else mean(env_intervals),
        "rf_operation_duration": _summary(operation_durations),
        "environment_count": len(env),
        "environment_noise": _summary([float(v) for v in noise]),
        "environment_cca": _summary([float(v) for v in cca]),
        "environment_idle": _summary([float(v) for v in idle]),
        "environment_nhm": _summary([float(v) for v in nhm]),
        "environment_raw_present": any(row.payload.get("raw") for row in env),
    }
