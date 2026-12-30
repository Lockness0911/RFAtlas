"""Centralized session export helpers (format v1 compatible)."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from rfatlas.sessions.serialize import restore_measurement_record
from rfatlas.sessions.session_analytics import SessionSummary, summarize_session
from rfatlas.sessions.store import SessionStore


def export_session_archive(store: SessionStore, session_id: str, dest: Path) -> Path:
    return store.export_session_zip(session_id, dest)


def export_measurement_json(
    store: SessionStore, session_id: str, measurement_id: str, dest: Path
) -> Path:
    return store.export_measurement_json(session_id, measurement_id, dest)


def export_measurement_csv(record: dict[str, Any], dest: Path) -> Path:
    if dest.exists():
        raise FileExistsError(dest)
    payload = restore_measurement_record(record)
    engine = payload.get("engine")
    with dest.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        if engine == "rf_psd":
            writer.writerow(["freq_mhz", "relative_power"])
            centre = float(payload["centre_mhz"])
            for off, val in zip(payload["offset_mhz"], payload["power"]):
                writer.writerow([centre + float(off), float(val)])
        elif engine == "bb_psd":
            writer.writerow(["freq_mhz", "relative_power"])
            centre = float(payload["centre_mhz"])
            for off, val in zip(payload["offset_mhz"], payload["power"]):
                writer.writerow([centre + float(off), float(val)])
        elif engine == "environment":
            writer.writerow(["key", "value"])
            for key, value in sorted(payload.items()):
                if key != "raw":
                    writer.writerow([key, value])
        else:
            writer.writerow(["note"])
            writer.writerow(["CSV export not defined for engine", engine])
    return dest


def export_logic_analyser_raw(record: dict[str, Any], dest: Path) -> Path:
    if dest.exists():
        raise FileExistsError(dest)
    payload = restore_measurement_record(record)
    samples = payload.get("samples") or []
    dest.write_text("\n".join(str(s) for s in samples) + "\n", encoding="utf-8")
    return dest


def write_session_summary_report(
    store: SessionStore,
    session_id: str,
    summary: SessionSummary,
    dest: Path,
) -> Path:
    if dest.exists():
        raise FileExistsError(dest)
    manifest = store.load_manifest(session_id)
    lines = [
        f"# RF Atlas session summary — {manifest.title}",
        "",
        f"Session ID: {manifest.session_id}",
        f"Status: {manifest.status}",
        f"Created: {manifest.created_at}",
        f"Duration (s): {summary.duration_seconds}",
        f"Location: {summary.location or manifest.location}",
        f"Measurements: {summary.measurement_count}",
        "",
        "## Engines",
    ]
    for eng, cnt in sorted(summary.engines.items()):
        lines.append(f"- {eng}: {cnt}")
    lines.extend(
        [
            "",
            "## Bands / channels",
            f"Bands: {', '.join(summary.bands) or '—'}",
            f"Channels: {len(summary.channels)}",
            "",
            "## Scan cycles",
        ]
    )
    if summary.scan_cycles:
        for c in summary.scan_cycles:
            flag = "complete" if c.complete else "INCOMPLETE"
            lines.append(
                f"- {c.scan_mode} cycle {c.scan_cycle} path {c.path}: "
                f"{c.actual_segments}/{c.expected_segments} ({flag})"
            )
    else:
        lines.append("- (none)")
    lines.extend(
        [
            "",
            "## Notes",
            summary.limitations,
            "",
            manifest.description or "",
            manifest.notes or "",
        ]
    )
    dest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dest


def measurement_record(store: SessionStore, session_id: str, mid: str) -> dict:
    return store.load_measurement(session_id, mid)