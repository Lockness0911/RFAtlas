"""Stable chronological ordering for session measurements."""

from __future__ import annotations

import json
from typing import Any

from collections import Counter

from rfatlas.sessions.paths import journal_path


def journal_measurement_order(session_id: str) -> dict[str, int]:
    """Map measurement_id → append index from journal (format v1 compatible)."""
    order: dict[str, int] = {}
    jpath = journal_path(session_id)
    if not jpath.is_file():
        return order
    index = 0
    with jpath.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if entry.get("type") == "measurement" and entry.get("id"):
                order[str(entry["id"])] = index
                index += 1
    return order


def measurement_sort_key(
    record: dict[str, Any],
    journal_order: dict[str, int] | None = None,
) -> tuple:
    meta = record.get("metadata") or {}
    recorded_at = str(record.get("recorded_at") or meta.get("timestamp") or "")
    mid = str(record.get("measurement_id") or "")
    sequence = meta.get("sequence")
    if sequence is None and journal_order is not None:
        sequence = journal_order.get(mid)
    if sequence is None:
        ctx = meta.get("context") or {}
        cycle = ctx.get("scan_cycle") or 0
        seg = ctx.get("segment_index") or 0
        sequence = int(cycle) * 10_000 + int(seg)
    return (recorded_at, int(sequence), mid)


def journal_engine_counts(session_id: str) -> dict[str, int]:
    counts: Counter[str] = Counter()
    jpath = journal_path(session_id)
    if not jpath.is_file():
        return {}
    with jpath.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if entry.get("type") == "measurement":
                eng = str(entry.get("engine") or "unknown")
                counts[eng] += 1
    return dict(counts)


def sort_measurement_records(
    records: list[dict[str, Any]],
    journal_order: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    return sorted(
        records,
        key=lambda r: measurement_sort_key(r, journal_order),
    )