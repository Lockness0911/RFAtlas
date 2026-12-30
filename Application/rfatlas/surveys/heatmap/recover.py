"""Recover stationary RF segments from linked session recordings."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from rfatlas.sessions.serialize import restore_measurement_record
from rfatlas.sessions.store import SessionStore
from rfatlas.surveys.models import SurveyDocument
from rfatlas.surveys.profiles import SURVEY_BAND_SCAN

_SCAN_MODES = frozenset({"all_bands", "full_band"})
_USABLE_SCAN_STATUSES = frozenset({"completed", "partial", "failed"})


def _parse_iso(ts: str) -> float | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _meta(record: dict[str, Any]) -> dict[str, Any]:
    return dict(record.get("metadata") or {})


def _context(record: dict[str, Any]) -> dict[str, Any]:
    return dict(_meta(record).get("context") or {})


def _is_scan_rf(record: dict[str, Any]) -> bool:
    meta = _meta(record)
    if meta.get("engine") != "rf_psd":
        return False
    mode = str(_context(record).get("scan_mode") or "")
    return mode in _SCAN_MODES


def load_session_rf_records(session_id: str) -> list[dict[str, Any]]:
    if not session_id:
        return []
    try:
        records = SessionStore().list_measurements(session_id)
    except OSError:
        return []
    return [r for r in records if _is_scan_rf(r)]


def group_scan_cycles(records: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    cycles: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    prev_path: int | None = None
    for record in records:
        ctx = _context(record)
        path = int(_meta(record).get("path") or 0)
        idx = ctx.get("segment_index")
        new_cycle = False
        if current and idx == 1:
            new_cycle = True
        elif current and prev_path is not None and path != prev_path:
            new_cycle = True
        if new_cycle:
            cycles.append(current)
            current = []
        current.append(record)
        prev_path = path
    if current:
        cycles.append(current)
    return cycles


def _cycle_path(cycle: list[dict[str, Any]]) -> int:
    return int(_meta(cycle[0]).get("path") or 0)


def _cycle_point(cycle: list[dict[str, Any]]) -> str:
    return str(_context(cycle[0]).get("survey_point_id") or "")


def _cycle_capture(cycle: list[dict[str, Any]]) -> str:
    return str(_context(cycle[0]).get("survey_capture_id") or "")


def _cycle_distance(cap_ts: float, cycle: list[dict[str, Any]]) -> float:
    start = float(_meta(cycle[0]).get("timestamp") or 0.0)
    end = float(_meta(cycle[-1]).get("timestamp") or 0.0)
    return min(abs(cap_ts - start), abs(cap_ts - end))


def associate_scan_records(
    survey: SurveyDocument,
) -> dict[str, list[dict[str, Any]]]:
    """Map survey capture_id -> recovered RF session records.

    Each scan cycle is assigned to at most one capture. A later supplementary
    capture at the same point does not inherit an earlier capture's records.
    """
    session_id = survey.linked_session_id or ""
    records = load_session_rf_records(session_id)
    cycles = group_scan_cycles(records)
    scans: list[tuple[str, str, int, str]] = []
    for pt in survey.points:
        for cap in pt.captures:
            if cap.engine != SURVEY_BAND_SCAN or cap.status not in _USABLE_SCAN_STATUSES:
                continue
            scans.append((pt.point_id, cap.capture_id, int(cap.path), cap.ts))

    by_capture: dict[str, list[dict[str, Any]]] = {}
    used_cycles: set[int] = set()
    used_caps: set[str] = set()

    for idx, cycle in enumerate(cycles):
        cap_id = _cycle_capture(cycle)
        if cap_id and any(scan[1] == cap_id for scan in scans):
            by_capture[cap_id] = cycle
            used_cycles.add(idx)
            used_caps.add(cap_id)

    candidates: list[tuple[float, int, str]] = []
    for point_id, cap_id, path, ts in scans:
        if cap_id in used_caps:
            continue
        cap_ts = _parse_iso(ts)
        if cap_ts is None:
            continue
        for idx, cycle in enumerate(cycles):
            if idx in used_cycles or _cycle_path(cycle) != path:
                continue
            tagged_point = _cycle_point(cycle)
            if tagged_point and tagged_point != point_id:
                continue
            dist = _cycle_distance(cap_ts, cycle)
            if dist > 900:
                continue
            candidates.append((dist, idx, cap_id))
    candidates.sort()
    for _dist, idx, cap_id in candidates:
        if idx in used_cycles or cap_id in used_caps:
            continue
        by_capture[cap_id] = cycles[idx]
        used_cycles.add(idx)
        used_caps.add(cap_id)
    return by_capture


def restored_payload(record: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    meta = _meta(record)
    payload = restore_measurement_record(record)
    return payload, meta


def scan_raw_segment_count(survey: SurveyDocument, capture_id: str) -> int:
    return len(associate_scan_records(survey).get(capture_id) or [])


def capture_has_raw_measurement(survey: SurveyDocument, cap: Any) -> bool:
    status = getattr(cap, "status", None) or (cap.get("status") if isinstance(cap, dict) else "")
    if status not in _USABLE_SCAN_STATUSES:
        return False
    engine = getattr(cap, "engine", None) or (cap.get("engine") if isinstance(cap, dict) else "")
    capture_id = getattr(cap, "capture_id", None) or (
        cap.get("capture_id") if isinstance(cap, dict) else ""
    )
    payload = getattr(cap, "payload_relpath", None)
    if payload is None and isinstance(cap, dict):
        payload = cap.get("payload_relpath", "")
    if engine == SURVEY_BAND_SCAN:
        if scan_raw_segment_count(survey, str(capture_id or "")) > 0:
            return True
        session_id = survey.linked_session_id or ""
        if session_id and load_session_rf_records(session_id):
            return False
        return bool(payload)
    if status != "completed":
        return False
    return bool(payload)
