"""Versioned floor plan document model (coordinates in metres)."""

from __future__ import annotations

import copy
import uuid
from dataclasses import dataclass, field
from typing import Any

from rfatlas.floorplans.paths import FORMAT_VERSION


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


@dataclass
class Point2D:
    x: float
    y: float

    def to_dict(self) -> dict[str, float]:
        return {"x": float(self.x), "y": float(self.y)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Point2D:
        return cls(float(data["x"]), float(data["y"]))


@dataclass
class Room:
    room_id: str
    name: str
    shape: str  # rect | polygon
    vertices: list[Point2D]

    def to_dict(self) -> dict[str, Any]:
        return {
            "room_id": self.room_id,
            "name": self.name,
            "shape": self.shape,
            "vertices": [v.to_dict() for v in self.vertices],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Room:
        return cls(
            room_id=str(data["room_id"]),
            name=str(data.get("name", "Room")),
            shape=str(data.get("shape", "polygon")),
            vertices=[Point2D.from_dict(v) for v in data.get("vertices") or []],
        )


@dataclass
class Wall:
    wall_id: str
    start: Point2D
    end: Point2D
    thickness_m: float = 0.15

    def to_dict(self) -> dict[str, Any]:
        return {
            "wall_id": self.wall_id,
            "start": self.start.to_dict(),
            "end": self.end.to_dict(),
            "thickness_m": float(self.thickness_m),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Wall:
        return cls(
            wall_id=str(data["wall_id"]),
            start=Point2D.from_dict(data["start"]),
            end=Point2D.from_dict(data["end"]),
            thickness_m=float(data.get("thickness_m", 0.15)),
        )


@dataclass
class Opening:
    opening_id: str
    kind: str  # door | window | opening
    position: Point2D
    width_m: float
    angle_deg: float
    wall_id: str | None = None
    swing_flip: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "opening_id": self.opening_id,
            "kind": self.kind,
            "position": self.position.to_dict(),
            "width_m": float(self.width_m),
            "angle_deg": float(self.angle_deg),
            "wall_id": self.wall_id,
            "swing_flip": bool(self.swing_flip),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Opening:
        return cls(
            opening_id=str(data["opening_id"]),
            kind=str(data.get("kind", "door")),
            position=Point2D.from_dict(data["position"]),
            width_m=float(data.get("width_m", 0.9)),
            angle_deg=float(data.get("angle_deg", 0.0)),
            wall_id=data.get("wall_id"),
            swing_flip=bool(data.get("swing_flip", False)),
        )


@dataclass
class AccessPoint:
    ap_id: str
    kind: str  # router | mesh
    position: Point2D
    label: str = ""
    rotation_deg: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "ap_id": self.ap_id,
            "kind": self.kind,
            "position": self.position.to_dict(),
            "label": self.label,
            "rotation_deg": float(self.rotation_deg),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AccessPoint:
        return cls(
            ap_id=str(data["ap_id"]),
            kind=str(data.get("kind", "router")),
            position=Point2D.from_dict(data["position"]),
            label=str(data.get("label", "")),
            rotation_deg=float(data.get("rotation_deg", 0.0)),
        )


@dataclass
class BackgroundImage:
    filename: str
    origin: Point2D
    width_m: float
    opacity: float = 0.55

    def to_dict(self) -> dict[str, Any]:
        return {
            "filename": self.filename,
            "origin": self.origin.to_dict(),
            "width_m": float(self.width_m),
            "opacity": float(self.opacity),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BackgroundImage:
        return cls(
            filename=str(data["filename"]),
            origin=Point2D.from_dict(data["origin"]),
            width_m=float(data["width_m"]),
            opacity=float(data.get("opacity", 0.55)),
        )


@dataclass
class Floor:
    floor_id: str
    name: str
    level_index: int
    rooms: list[Room] = field(default_factory=list)
    walls: list[Wall] = field(default_factory=list)
    openings: list[Opening] = field(default_factory=list)
    access_points: list[AccessPoint] = field(default_factory=list)
    background: BackgroundImage | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "floor_id": self.floor_id,
            "name": self.name,
            "level_index": int(self.level_index),
            "rooms": [r.to_dict() for r in self.rooms],
            "walls": [w.to_dict() for w in self.walls],
            "openings": [o.to_dict() for o in self.openings],
            "access_points": [a.to_dict() for a in self.access_points],
            "background": self.background.to_dict() if self.background else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Floor:
        bg = data.get("background")
        return cls(
            floor_id=str(data["floor_id"]),
            name=str(data.get("name", "Floor")),
            level_index=int(data.get("level_index", 0)),
            rooms=[Room.from_dict(r) for r in data.get("rooms") or []],
            walls=[Wall.from_dict(w) for w in data.get("walls") or []],
            openings=[Opening.from_dict(o) for o in data.get("openings") or []],
            access_points=[
                AccessPoint.from_dict(a) for a in data.get("access_points") or []
            ],
            background=BackgroundImage.from_dict(bg) if bg else None,
        )


@dataclass
class FloorPlanDocument:
    format_version: int
    plan_id: str
    title: str
    description: str
    created_at: str
    updated_at: str
    coordinate_unit: str
    coordinate_axes: str
    snap_m: float
    floors: list[Floor]

    def active_floor(self, floor_id: str | None = None) -> Floor:
        if floor_id:
            for fl in self.floors:
                if fl.floor_id == floor_id:
                    return fl
        return self.floors[0] if self.floors else _blank_floor("Ground", 0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "format_version": self.format_version,
            "plan_id": self.plan_id,
            "title": self.title,
            "description": self.description,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "coordinate_unit": self.coordinate_unit,
            "coordinate_axes": self.coordinate_axes,
            "snap_m": float(self.snap_m),
            "floors": [f.to_dict() for f in self.floors],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FloorPlanDocument:
        return cls(
            format_version=int(data.get("format_version", FORMAT_VERSION)),
            plan_id=str(data["plan_id"]),
            title=str(data.get("title", "Untitled")),
            description=str(data.get("description", "")),
            created_at=str(data["created_at"]),
            updated_at=str(data["updated_at"]),
            coordinate_unit=str(data.get("coordinate_unit", "metre")),
            coordinate_axes=str(data.get("coordinate_axes", "xy_ground")),
            snap_m=float(data.get("snap_m", 0.25)),
            floors=[Floor.from_dict(f) for f in data.get("floors") or []],
        )

    def deep_copy(self) -> FloorPlanDocument:
        return FloorPlanDocument.from_dict(copy.deepcopy(self.to_dict()))


def _blank_floor(name: str, level: int) -> Floor:
    return Floor(
        floor_id=new_id("floor"),
        name=name,
        level_index=level,
    )


def new_document(*, title: str = "New property") -> FloorPlanDocument:
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc).isoformat()
    plan_id = new_id("floorplan")
    return FloorPlanDocument(
        format_version=FORMAT_VERSION,
        plan_id=plan_id,
        title=title.strip() or "New property",
        description="",
        created_at=now,
        updated_at=now,
        coordinate_unit="metre",
        coordinate_axes="xy_ground",
        snap_m=0.25,
        floors=[_blank_floor("Ground floor", 0)],
    )