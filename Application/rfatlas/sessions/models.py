"""Session manifest and journal record types."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any


class SessionStatus(str, Enum):
    DRAFT = "draft"
    RECORDING = "recording"
    PAUSED = "paused"
    STOPPED = "stopped"
    RECOVERED = "recovered"


@dataclass
class SessionManifest:
    format_version: int
    session_id: str
    title: str
    description: str = ""
    location: str = ""
    room: str = ""
    notes: str = ""
    status: str = SessionStatus.DRAFT.value
    created_at: str = ""
    started_at: str | None = None
    ended_at: str | None = None
    measurement_count: int = 0
    marker_count: int = 0
    driver_profile: str = ""
    regulatory_region: str = "AU"
    duration_seconds: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SessionManifest:
        return cls(
            format_version=int(data.get("format_version", 1)),
            session_id=str(data["session_id"]),
            title=str(data.get("title", "")),
            description=str(data.get("description", "")),
            location=str(data.get("location", "")),
            room=str(data.get("room", "")),
            notes=str(data.get("notes", "")),
            status=str(data.get("status", SessionStatus.DRAFT.value)),
            created_at=str(data.get("created_at", "")),
            started_at=data.get("started_at"),
            ended_at=data.get("ended_at"),
            measurement_count=int(data.get("measurement_count", 0)),
            marker_count=int(data.get("marker_count", 0)),
            driver_profile=str(data.get("driver_profile", "")),
            regulatory_region=str(data.get("regulatory_region", "AU")),
            duration_seconds=data.get("duration_seconds"),
        )


@dataclass
class RecordingContext:
    """Optional tags attached to the next measurement(s)."""

    scan_mode: str | None = None
    scan_cycle: int | None = None
    segment_index: int | None = None
    segment_band: str | None = None
    live_spectrum: bool = False
    continuous_scan: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.scan_mode is not None:
            out["scan_mode"] = self.scan_mode
        if self.scan_cycle is not None:
            out["scan_cycle"] = self.scan_cycle
        if self.segment_index is not None:
            out["segment_index"] = self.segment_index
        if self.segment_band is not None:
            out["segment_band"] = self.segment_band
        if self.live_spectrum:
            out["live_spectrum"] = True
        if self.continuous_scan:
            out["continuous_scan"] = True
        if self.extra:
            out.update(self.extra)
        return out