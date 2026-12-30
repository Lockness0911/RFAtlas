"""Metre-space geometry helpers for floor plans."""

from __future__ import annotations

import math

from rfatlas.floorplans.models import Point2D, Room


def snap_value(value: float, step: float) -> float:
    if step <= 0:
        return float(value)
    return round(value / step) * step


def snap_point(x: float, y: float, step: float) -> Point2D:
    return Point2D(snap_value(x, step), snap_value(y, step))


def rect_vertices(x0: float, y0: float, x1: float, y1: float) -> list[Point2D]:
    xmin, xmax = sorted((x0, x1))
    ymin, ymax = sorted((y0, y1))
    return [
        Point2D(xmin, ymin),
        Point2D(xmax, ymin),
        Point2D(xmax, ymax),
        Point2D(xmin, ymax),
    ]


def room_bounds(room: Room) -> tuple[float, float, float, float]:
    if not room.vertices:
        return 0.0, 0.0, 0.0, 0.0
    xs = [v.x for v in room.vertices]
    ys = [v.y for v in room.vertices]
    return min(xs), min(ys), max(xs), max(ys)


def room_dimensions(room: Room) -> tuple[float, float]:
    xmin, ymin, xmax, ymax = room_bounds(room)
    return xmax - xmin, ymax - ymin


def normalise_rect_room(room: Room) -> None:
    """Keep rectangular rooms axis-aligned with four corners."""
    if room.shape != "rect" or len(room.vertices) < 2:
        return
    xs = [v.x for v in room.vertices]
    ys = [v.y for v in room.vertices]
    room.vertices = rect_vertices(min(xs), min(ys), max(xs), max(ys))


def distance_m(a: Point2D, b: Point2D) -> float:
    return math.hypot(a.x - b.x, a.y - b.y)


def angle_for_wall(start: Point2D, end: Point2D) -> float:
    return math.degrees(math.atan2(end.y - start.y, end.x - start.x))