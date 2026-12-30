"""Spatial RF site survey models (metre coordinates, floor-plan snapshots)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from rfatlas.floorplans.models import new_id
from rfatlas.surveys.paths import FORMAT_VERSION


class PointStatus(str, Enum):
    PENDING = "pending"
    ACQUIRING = "acquiring"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"


class SurveyStatus(str, Enum):
    DRAFT = "draft"
    IN_PROGRESS = "in_progress"
    PAUSED = "paused"
    COMPLETED = "completed"


class SurveyMode(str, Enum):
    MANUAL = "manual"
    GUIDED_GRID = "guided_grid"
    CONTINUOUS_WALK = "continuous_walk"


class PointKind(str, Enum):
    GRID = "grid"
    MANUAL = "manual"
    WALK_MARKER = "walk_marker"
    WALK_STREAM = "walk_stream"


@dataclass
class FloorPlanSnapshot:
    plan_id: str
    revision: str  # plan updated_at at survey start
    title: str

    def to_dict(self) -> dict[str, Any]:
        return {"plan_id": self.plan_id, "revision": self.revision, "title": self.title}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FloorPlanSnapshot:
        return cls(
            plan_id=str(data["plan_id"]),
            revision=str(data.get("revision", "")),
            title=str(data.get("title", "")),
        )


@dataclass
class CaptureRecord:
    capture_id: str
    engine: str
    path: int
    band: str
    channel: str
    ts: str
    status: str
    session_id: str | None = None
    measurement_id: str | None = None
    payload_relpath: str = ""
    config: dict[str, Any] = field(default_factory=dict)
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "capture_id": self.capture_id,
            "engine": self.engine,
            "path": self.path,
            "band": self.band,
            "channel": self.channel,
            "ts": self.ts,
            "status": self.status,
            "session_id": self.session_id,
            "measurement_id": self.measurement_id,
            "payload_relpath": self.payload_relpath,
            "config": dict(self.config),
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CaptureRecord:
        return cls(
            capture_id=str(data["capture_id"]),
            engine=str(data["engine"]),
            path=int(data.get("path", 0)),
            band=str(data.get("band", "")),
            channel=str(data.get("channel", "")),
            ts=str(data.get("ts", "")),
            status=str(data.get("status", "completed")),
            session_id=data.get("session_id"),
            measurement_id=data.get("measurement_id"),
            payload_relpath=str(data.get("payload_relpath", "")),
            config=dict(data.get("config") or {}),
            error=str(data.get("error", "")),
        )


@dataclass
class SurveyPoint:
    point_id: str
    floor_id: str
    room_id: str
    x_m: float
    y_m: float
    label: str = ""
    status: str = PointStatus.PENDING.value
    point_kind: str = PointKind.GRID.value
    marked_at: str = ""
    user_confirmed_position: bool = False
    captures: list[CaptureRecord] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "point_id": self.point_id,
            "floor_id": self.floor_id,
            "room_id": self.room_id,
            "x_m": self.x_m,
            "y_m": self.y_m,
            "label": self.label,
            "status": self.status,
            "point_kind": self.point_kind,
            "marked_at": self.marked_at,
            "user_confirmed_position": self.user_confirmed_position,
            "captures": [c.to_dict() for c in self.captures],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SurveyPoint:
        return cls(
            point_id=str(data["point_id"]),
            floor_id=str(data["floor_id"]),
            room_id=str(data.get("room_id", "")),
            x_m=float(data["x_m"]),
            y_m=float(data["y_m"]),
            label=str(data.get("label", "")),
            status=str(data.get("status", PointStatus.PENDING.value)),
            point_kind=str(data.get("point_kind", PointKind.GRID.value)),
            marked_at=str(data.get("marked_at", "")),
            user_confirmed_position=bool(data.get("user_confirmed_position")),
            captures=[CaptureRecord.from_dict(c) for c in data.get("captures") or []],
        )


@dataclass
class SurveyDocument:
    format_version: int
    survey_id: str
    name: str
    status: str
    profile: str
    profile_config: dict[str, Any]
    floor_plan: FloorPlanSnapshot
    floor_id: str
  # scope: room ids or empty = whole floor
    room_ids: list[str]
    grid_spacing_m: float
    created_at: str
    updated_at: str
    survey_mode: str = SurveyMode.GUIDED_GRID.value
    current_point_id: str | None = None
    user_position: dict[str, float] | None = None
    points: list[SurveyPoint] = field(default_factory=list)
    linked_session_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "format_version": self.format_version,
            "survey_id": self.survey_id,
            "name": self.name,
            "status": self.status,
            "profile": self.profile,
            "profile_config": dict(self.profile_config),
            "floor_plan": self.floor_plan.to_dict(),
            "floor_id": self.floor_id,
            "room_ids": list(self.room_ids),
            "grid_spacing_m": self.grid_spacing_m,
            "survey_mode": self.survey_mode,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "current_point_id": self.current_point_id,
            "user_position": self.user_position,
            "points": [p.to_dict() for p in self.points],
            "linked_session_id": self.linked_session_id,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SurveyDocument:
        return cls(
            format_version=int(data.get("format_version", FORMAT_VERSION)),
            survey_id=str(data["survey_id"]),
            name=str(data.get("name", "")),
            status=str(data.get("status", SurveyStatus.DRAFT.value)),
            profile=str(data.get("profile", "quick")),
            profile_config=dict(data.get("profile_config") or {}),
            floor_plan=FloorPlanSnapshot.from_dict(data["floor_plan"]),
            floor_id=str(data["floor_id"]),
            room_ids=[str(r) for r in data.get("room_ids") or []],
            grid_spacing_m=float(data.get("grid_spacing_m", 1.0)),
            survey_mode=str(
                data.get("survey_mode", SurveyMode.GUIDED_GRID.value)
            ),
            created_at=str(data.get("created_at", "")),
            updated_at=str(data.get("updated_at", "")),
            current_point_id=data.get("current_point_id"),
            user_position=data.get("user_position"),
            points=[SurveyPoint.from_dict(p) for p in data.get("points") or []],
            linked_session_id=data.get("linked_session_id"),
        )


def new_survey_id() -> str:
    return new_id("survey")