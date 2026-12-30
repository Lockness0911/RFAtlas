"""Floor-plan-derived positioning guidance (not device-localisation)."""

from __future__ import annotations

import math
from dataclasses import dataclass

from rfatlas.floorplans.geometry import distance_m, room_bounds, room_dimensions
from rfatlas.floorplans.models import Point2D, Room


@dataclass(frozen=True)
class WallDistances:
    """Metres from point to axis-aligned room edges (+Y north)."""

    south_m: float
    north_m: float
    west_m: float
    east_m: float

    def summary(self) -> str:
        return (
            f"{self.south_m:.2f} m to south wall, {self.north_m:.2f} m to north wall, "
            f"{self.west_m:.2f} m to west wall, {self.east_m:.2f} m to east wall"
        )


@dataclass(frozen=True)
class MovementHint:
    bearing: str
    distance_m: float

    def summary(self) -> str:
        if self.distance_m < 0.15:
            return "You are at the previous measurement spot (plan geometry)."
        return f"Move about {self.distance_m:.2f} m {self.bearing} from your last completed point."


@dataclass(frozen=True)
class PointGuidance:
    room_name: str
    point_label: str
    room_width_m: float
    room_length_m: float
    walls: WallDistances | None
    movement: MovementHint | None
    scale_note: str = "Plan scale: 1 unit = 1 metre on the floor plan."

    def instruction_lines(self) -> list[str]:
        return [self.short_summary()]

    def short_summary(self) -> str:
        parts = [f"{self.point_label} in {self.room_name}."]
        if self.movement and self.movement.distance_m >= 0.15:
            parts.append(
                f"About {self.movement.distance_m:.1f} m {self.movement.bearing} "
                f"from your last point."
            )
        if self.walls:
            w = self.walls
            parts.append(
                f"Near centre: ~{w.south_m:.1f} m south, ~{w.north_m:.1f} m north wall."
            )
        parts.append("Tap I'm here, then Capture.")
        return " ".join(parts)


MANUAL_NAME_PRESETS = (
    "Centre of room",
    "Doorway",
    "Desk",
    "Router",
    "Window",
)


def wall_distances_rect(room: Room, x_m: float, y_m: float) -> WallDistances | None:
    if not room.vertices:
        return None
    xmin, ymin, xmax, ymax = room_bounds(room)
    if x_m < xmin - 0.01 or x_m > xmax + 0.01 or y_m < ymin - 0.01 or y_m > ymax + 0.01:
        return None
    return WallDistances(
        south_m=max(0.0, y_m - ymin),
        north_m=max(0.0, ymax - y_m),
        west_m=max(0.0, x_m - xmin),
        east_m=max(0.0, xmax - x_m),
    )


def compass_bearing(from_p: Point2D, to_p: Point2D) -> str:
    dx = to_p.x - from_p.x
    dy = to_p.y - from_p.y
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        return "here"
    angle = math.degrees(math.atan2(dy, dx))
    # 0° = east; convert to compass with north = +Y
    compass = (90 - angle) % 360
    dirs = [
        "north",
        "north-east",
        "east",
        "south-east",
        "south",
        "south-west",
        "west",
        "north-west",
    ]
    idx = int(round(compass / 45.0)) % 8
    return dirs[idx]


def movement_hint(
    from_p: Point2D | None,
    to_p: Point2D,
) -> MovementHint | None:
    if from_p is None:
        return None
    dist = distance_m(from_p, to_p)
    return MovementHint(bearing=compass_bearing(from_p, to_p), distance_m=dist)


def guide_segments_rect(
    room: Room, x_m: float, y_m: float
) -> list[tuple[Point2D, Point2D]]:
    """Line segments from point to each wall (metre space)."""
    walls = wall_distances_rect(room, x_m, y_m)
    if walls is None:
        return []
    xmin, ymin, xmax, ymax = room_bounds(room)
    p = Point2D(x_m, y_m)
    return [
        (p, Point2D(x_m, ymin)),
        (p, Point2D(x_m, ymax)),
        (p, Point2D(xmin, y_m)),
        (p, Point2D(xmax, y_m)),
    ]


def build_point_guidance(
    *,
    room: Room | None,
    room_name: str,
    point_label: str,
    x_m: float,
    y_m: float,
    reference: Point2D | None,
) -> PointGuidance:
    width, length = (0.0, 0.0)
    walls = None
    if room:
        width, length = room_dimensions(room)
        walls = wall_distances_rect(room, x_m, y_m)
    move = movement_hint(reference, Point2D(x_m, y_m)) if reference else None
    return PointGuidance(
        room_name=room_name or "Floor",
        point_label=point_label,
        room_width_m=width,
        room_length_m=length,
        walls=walls,
        movement=move,
    )