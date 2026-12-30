"""Continuous walk capture positioning (plan markers only)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

POSITION_CONFIRMED = "confirmed"
POSITION_ESTIMATED = "estimated"
POSITION_UNLOCATED = "unlocated"


@dataclass(frozen=True)
class PositionMarker:
    point_id: str
    x_m: float
    y_m: float
    marked_at: str

    @classmethod
    def from_point(cls, point_id: str, x_m: float, y_m: float, marked_at: str) -> PositionMarker:
        return cls(point_id=point_id, x_m=x_m, y_m=y_m, marked_at=marked_at)


def _parse_ts(ts: str) -> float:
    if not ts:
        return 0.0
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def assign_position(
    markers: list[PositionMarker],
    capture_ts: str,
) -> dict[str, Any]:
    """Map a capture timestamp to plan coordinates and quality."""
    if not markers:
        return {
            "position_quality": POSITION_UNLOCATED,
            "position_x_m": None,
            "position_y_m": None,
            "position_point_id": None,
        }
    ordered = sorted(markers, key=lambda m: _parse_ts(m.marked_at))
    t_cap = _parse_ts(capture_ts)
    times = [_parse_ts(m.marked_at) for m in ordered]

    for m, t_m in zip(ordered, times):
        if abs(t_cap - t_m) < 0.25:
            return {
                "position_quality": POSITION_CONFIRMED,
                "position_x_m": m.x_m,
                "position_y_m": m.y_m,
                "position_point_id": m.point_id,
            }

    if t_cap < times[0]:
        m = ordered[0]
        return {
            "position_quality": POSITION_UNLOCATED,
            "position_x_m": None,
            "position_y_m": None,
            "position_point_id": None,
        }

    if t_cap >= times[-1]:
        m = ordered[-1]
        return {
            "position_quality": POSITION_ESTIMATED,
            "position_x_m": m.x_m,
            "position_y_m": m.y_m,
            "position_point_id": m.point_id,
        }

    for i in range(len(ordered) - 1):
        m0, m1 = ordered[i], ordered[i + 1]
        t0, t1 = times[i], times[i + 1]
        if t0 <= t_cap <= t1 and t1 > t0:
            ratio = (t_cap - t0) / (t1 - t0)
            x = m0.x_m + ratio * (m1.x_m - m0.x_m)
            y = m0.y_m + ratio * (m1.y_m - m0.y_m)
            return {
                "position_quality": POSITION_ESTIMATED,
                "position_x_m": x,
                "position_y_m": y,
                "position_point_id": None,
            }

    m = ordered[-1]
    return {
        "position_quality": POSITION_ESTIMATED,
        "position_x_m": m.x_m,
        "position_y_m": m.y_m,
        "position_point_id": m.point_id,
    }