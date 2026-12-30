"""Semi-automatic room layout: walls, placement, snapping."""

from __future__ import annotations

import math
from typing import Iterable

from rfatlas.floorplans.geometry import (
    angle_for_wall,
    rect_vertices,
    room_bounds,
    room_dimensions,
    snap_value,
)
from rfatlas.floorplans.models import Floor, Point2D, Room, Wall, new_id

MIN_ROOM_M = 0.5
PLACEMENT_GAP_M = 0.25
SNAP_EDGE_M = 0.2

ROOM_TEMPLATES: dict[str, tuple[str, float, float]] = {
    "Living room": ("Living room", 5.0, 4.0),
    "Bedroom": ("Bedroom", 4.0, 3.5),
    "Kitchen": ("Kitchen", 3.5, 3.0),
    "Bathroom": ("Bathroom", 2.5, 2.0),
    "Hallway": ("Hallway", 1.5, 5.0),
    "Garage": ("Garage", 6.0, 5.0),
    "Custom": ("Room", 4.0, 3.0),
}


def clamp_room_size(width_m: float, height_m: float) -> tuple[float, float]:
    w = max(MIN_ROOM_M, float(width_m))
    h = max(MIN_ROOM_M, float(height_m))
    return w, h


def floor_content_bounds(floor: Floor) -> tuple[float, float, float, float]:
    if not floor.rooms:
        return 0.0, 0.0, 8.0, 6.0
    xmin = ymin = float("inf")
    xmax = ymax = float("-inf")
    for room in floor.rooms:
        rx0, ry0, rx1, ry1 = room_bounds(room)
        xmin = min(xmin, rx0)
        ymin = min(ymin, ry0)
        xmax = max(xmax, rx1)
        ymax = max(ymax, ry1)
    return xmin, ymin, xmax, ymax


def suggest_room_origin(floor: Floor, width_m: float, height_m: float) -> Point2D:
    w, h = clamp_room_size(width_m, height_m)
    if not floor.rooms:
        return Point2D(-w / 2, -h / 2)
    xmin, ymin, xmax, ymax = floor_content_bounds(floor)
    return Point2D(xmax + PLACEMENT_GAP_M, ymin)


def create_rect_room(
    *,
    name: str,
    width_m: float,
    height_m: float,
    origin: Point2D | None = None,
    floor: Floor | None = None,
) -> Room:
    w, h = clamp_room_size(width_m, height_m)
    if origin is None:
        origin = suggest_room_origin(floor or Floor("", "", 0), w, h)
    verts = rect_vertices(origin.x, origin.y, origin.x + w, origin.y + h)
    return Room(
        room_id=new_id("room"),
        name=name.strip() or f"Room ({w:.1f}×{h:.1f} m)",
        shape="rect",
        vertices=verts,
    )


def room_label_text(room: Room) -> str:
    w, h = room_dimensions(room)
    return f"{room.name}\n{w:.1f} m × {h:.1f} m"


def _segment_key(p1: Point2D, p2: Point2D, step: float) -> tuple[float, float, float, float]:
    a = (snap_value(p1.x, step), snap_value(p1.y, step))
    b = (snap_value(p2.x, step), snap_value(p2.y, step))
    if a > b:
        a, b = b, a
    return (a[0], a[1], b[0], b[1])


def _rect_edges(room: Room) -> Iterable[tuple[Point2D, Point2D]]:
    if len(room.vertices) < 4:
        return
    v = room.vertices
    for i in range(4):
        yield v[i], v[(i + 1) % 4]


def sync_auto_walls(floor: Floor, *, snap_m: float = 0.05) -> None:
    segments: dict[tuple[float, float, float, float], tuple[Point2D, Point2D]] = {}
    for room in floor.rooms:
        if room.shape != "rect":
            continue
        for p1, p2 in _rect_edges(room):
            if distance_points(p1, p2) < MIN_ROOM_M / 2:
                continue
            key = _segment_key(p1, p2, snap_m)
            segments[key] = (Point2D(key[0], key[1]), Point2D(key[2], key[3]))
    floor.walls = [
        Wall(wall_id=new_id("wall"), start=p1, end=p2, thickness_m=0.14)
        for p1, p2 in segments.values()
    ]
    realign_openings(floor)


def opening_inside_room(opening_pos: Point2D, room: Room, *, margin: float = 0.25) -> bool:
    x0, y0, x1, y1 = room_bounds(room)
    x0 -= margin
    y0 -= margin
    x1 += margin
    y1 += margin
    return x0 <= opening_pos.x <= x1 and y0 <= opening_pos.y <= y1


def remove_room(floor: Floor, room_id: str, *, snap_m: float = 0.05) -> None:
    target = next((r for r in floor.rooms if r.room_id == room_id), None)
    if not target:
        return
    floor.rooms = [r for r in floor.rooms if r.room_id != room_id]
    floor.openings = [
        o
        for o in floor.openings
        if not opening_inside_room(o.position, target)
    ]
    sync_auto_walls(floor, snap_m=snap_m)


def realign_openings(floor: Floor, *, max_dist: float = 0.45) -> None:
    for opening in floor.openings:
        best_wall = None
        best_proj = None
        best_ang = opening.angle_deg
        best_d = max_dist
        for wall in floor.walls:
            proj = _project_on_segment(opening.position, wall.start, wall.end)
            d = distance_points(opening.position, proj)
            if d < best_d:
                best_d = d
                best_wall = wall
                best_proj = proj
                best_ang = angle_for_wall(wall.start, wall.end)
        if best_wall and best_proj:
            opening.position = best_proj
            opening.angle_deg = best_ang
            opening.wall_id = best_wall.wall_id


def pick_wall_hit(
    floor: Floor, pt: Point2D, *, max_dist: float = 0.35
) -> tuple[Wall, Point2D, float] | None:
    best = None
    best_d = max_dist
    for wall in floor.walls:
        proj = _project_on_segment(pt, wall.start, wall.end)
        d = distance_points(pt, proj)
        if d < best_d:
            best_d = d
            best = (wall, proj, angle_for_wall(wall.start, wall.end))
    return best


def distance_points(a: Point2D, b: Point2D) -> float:
    return math.hypot(a.x - b.x, a.y - b.y)


def translate_room(room: Room, dx: float, dy: float, step: float) -> None:
    room.vertices = [
        Point2D(snap_value(v.x + dx, step), snap_value(v.y + dy, step))
        for v in room.vertices
    ]


def snap_room_to_neighbors(
    room: Room, others: list[Room], *, tolerance: float = SNAP_EDGE_M, step: float = 0.25
) -> None:
    if room.shape != "rect":
        return
    rx0, ry0, rx1, ry1 = room_bounds(room)
    best_dx = best_dy = 0.0
    best_dist = tolerance
    for other in others:
        if other.room_id == room.room_id or other.shape != "rect":
            continue
        ox0, oy0, ox1, oy1 = room_bounds(other)
        pairs = (
            (rx0, ox1, "x", ox1 - rx0),
            (rx1, ox0, "x", ox0 - rx1),
            (ry0, oy1, "y", oy1 - ry0),
            (ry1, oy0, "y", oy0 - ry1),
        )
        for edge, target, axis, delta in pairs:
            if abs(edge - target) <= tolerance and abs(delta) < abs(best_dist):
                best_dist = delta
                if axis == "x":
                    best_dx = delta
                else:
                    best_dy = delta
    if best_dx or best_dy:
        translate_room(room, best_dx, best_dy, step)


def nearest_room_edge_point(
    floor: Floor, pt: Point2D
) -> tuple[Point2D, float, float] | None:
    best = None
    best_d = 1e9
    for room in floor.rooms:
        if room.shape != "rect" or len(room.vertices) < 4:
            continue
        x0, y0, x1, y1 = room_bounds(room)
        edges = (
            (Point2D(x0, y0), Point2D(x1, y0), 0.0),
            (Point2D(x1, y0), Point2D(x1, y1), 90.0),
            (Point2D(x1, y1), Point2D(x0, y1), 180.0),
            (Point2D(x0, y1), Point2D(x0, y0), 270.0),
        )
        for p1, p2, ang in edges:
            proj = _project_on_segment(pt, p1, p2)
            d = distance_points(pt, proj)
            if d < best_d:
                best_d = d
                best = (proj, ang, d)
    return best


def _project_on_segment(pt: Point2D, p1: Point2D, p2: Point2D) -> Point2D:
    dx, dy = p2.x - p1.x, p2.y - p1.y
    len2 = dx * dx + dy * dy
    if len2 < 1e-9:
        return p1
    t = max(0.0, min(1.0, ((pt.x - p1.x) * dx + (pt.y - p1.y) * dy) / len2))
    return Point2D(p1.x + t * dx, p1.y + t * dy)