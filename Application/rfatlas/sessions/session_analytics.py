"""Session summaries for overview (bounded, no absolute dBm claims)."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from rfatlas.hardware.channels import ChannelPlan
from rfatlas.sessions.band_scan_playback import (
    band_hint_for_mode,
    build_band_scan_playback,
    cycle_is_complete,
    group_scan_cycles,
    is_band_scan_record,
    scan_context,
)
from rfatlas.sessions.serialize import restore_measurement_record
from rfatlas.sessions.store import SessionStore

@dataclass
class ScanCycleSummary:
    scan_mode: str
    scan_cycle: int
    path: int
    complete: bool
    expected_segments: int
    actual_segments: int


@dataclass
class SessionSummary:
    measurement_count: int
    engines: dict[str, int]
    bands: list[str]
    channels: list[tuple[str, int]]
    paths: list[int]
    scan_cycles: list[ScanCycleSummary] = field(default_factory=list)
    environment_count: int = 0
    logic_analyser_samples: int = 0
    duration_seconds: float | None = None
    location: str = ""
    status: str = ""
    limitations: str = field(
        default=(
            "Spectra are relative (uncalibrated) device units — not absolute dBm. "
            "No automatic interference identification."
        )
    )


def _meta(record: dict[str, Any]) -> dict[str, Any]:
    return record.get("metadata") or {}


def summarize_session(
    store: SessionStore,
    session_id: str,
    catalog: list[ChannelPlan],
) -> SessionSummary:
    manifest = store.load_manifest(session_id)
    records = store.list_measurements(session_id)
    engines: Counter[str] = Counter()
    bands: set[str] = set()
    channels: set[tuple[str, int]] = set()
    paths: set[int] = set()
    la_samples = 0
    env_count = 0

    for record in records:
        meta = _meta(record)
        eng = str(meta.get("engine") or "unknown")
        engines[eng] += 1
        if meta.get("band"):
            bands.add(str(meta["band"]))
        if meta.get("band") and meta.get("channel") is not None:
            channels.add((str(meta["band"]), int(meta["channel"])))
        if meta.get("path") is not None:
            paths.add(int(meta["path"]))
        if eng == "environment":
            env_count += 1
        if eng == "logic_analyser":
            payload = record.get("payload") or {}
            la_samples += int(payload.get("retained_samples") or 0)

    scan_cycles: list[ScanCycleSummary] = []
    groups = group_scan_cycles([r for r in records if is_band_scan_record(r)])
    for (mode, cycle_num, path), cycle_records in sorted(groups.items()):
        hint = band_hint_for_mode(catalog, mode, cycle_records)
        complete, expected, actual = cycle_is_complete(
            catalog, mode, hint, cycle_records
        )
        scan_cycles.append(
            ScanCycleSummary(
                scan_mode=mode,
                scan_cycle=cycle_num,
                path=path,
                complete=complete,
                expected_segments=expected,
                actual_segments=actual,
            )
        )

    return SessionSummary(
        measurement_count=len(records),
        engines=dict(engines),
        bands=sorted(bands),
        channels=sorted(channels),
        paths=sorted(paths),
        scan_cycles=scan_cycles,
        environment_count=env_count,
        logic_analyser_samples=la_samples,
        duration_seconds=manifest.duration_seconds,
        location=manifest.location or manifest.room or "",
        status=manifest.status,
        limitations=(
            "Spectra are relative (uncalibrated) device units — not absolute dBm. "
            "No automatic interference identification."
        ),
    )


def latest_band_scan_playback(
    store: SessionStore,
    session_id: str,
    catalog: list[ChannelPlan],
):
    """Last band-scan measurement playback plan for overview plots."""
    records = store.list_measurements(session_id)
    scan = [r for r in records if is_band_scan_record(r)]
    if not scan:
        return None
    last = scan[-1]
    mid = str(last.get("measurement_id"))
    return build_band_scan_playback(records, catalog, focus_measurement_id=mid)


def relative_rf_aggregate(
    records: list[dict[str, Any]],
    *,
    max_sweeps: int = 64,
) -> tuple[list[float], list[float]] | None:
    """Return (freq_mhz, relative_avg) for up to max_sweeps single RF captures."""
    xs: list[float] = []
    ys: list[float] = []
    count = 0
    for record in reversed(records):
        if _meta(record).get("engine") != "rf_psd":
            continue
        ctx = scan_context(record)
        if ctx.get("scan_mode") in ("full_band", "all_bands"):
            continue
        payload = restore_measurement_record(record)
        power = payload.get("power")
        offsets = payload.get("offset_mhz")
        centre = payload.get("centre_mhz")
        if power is None or offsets is None or centre is None:
            continue
        import numpy as np

        p = np.asarray(power, dtype=np.float64)
        off = np.asarray(offsets, dtype=np.float64)
        freqs = float(centre) + off
        if not xs:
            xs = freqs.tolist()
            ys = [0.0] * len(p)
        if len(p) != len(ys):
            continue
        ys = [a + b for a, b in zip(ys, p.tolist())]
        count += 1
        if count >= max_sweeps:
            break
    if not xs or count == 0:
        return None
    ys = [v / count for v in ys]
    return xs, ys