"""Viewport fitting to floor-plan geometry (metre model → Qt scene)."""

from __future__ import annotations

from PySide6.QtCore import QRectF

from rfatlas.floorplans.coords import model_to_scene
from rfatlas.floorplans.geometry import room_bounds
from rfatlas.floorplans.models import Floor, Point2D


def _include_point(xs: list[float], ys: list[float], x: float, y: float) -> None:
    xs.append(x)
    ys.append(y)


def floor_plan_model_bounds(
    floor: Floor | None,
    *,
    extra_points: list[tuple[float, float]] | None = None,
) -> tuple[float, float, float, float] | None:
    """Axis-aligned model bounds covering rooms, walls, doors, equipment and extras."""
    if floor is None:
        return None
    xs: list[float] = []
    ys: list[float] = []
    for room in floor.rooms:
        if not room.vertices:
            continue
        x0, y0, x1, y1 = room_bounds(room)
        _include_point(xs, ys, x0, y0)
        _include_point(xs, ys, x1, y1)
    for wall in floor.walls:
        _include_point(xs, ys, wall.start.x, wall.start.y)
        _include_point(xs, ys, wall.end.x, wall.end.y)
        pad = max(wall.thickness_m, 0.14) / 2
        _include_point(xs, ys, wall.start.x - pad, wall.start.y - pad)
        _include_point(xs, ys, wall.end.x + pad, wall.end.y + pad)
    for opening in floor.openings:
        reach = max(opening.width_m, 0.9) + 0.45
        _include_point(xs, ys, opening.position.x - reach, opening.position.y - reach)
        _include_point(xs, ys, opening.position.x + reach, opening.position.y + reach)
    for ap in floor.access_points:
        _include_point(xs, ys, ap.position.x - 0.7, ap.position.y - 0.7)
        _include_point(xs, ys, ap.position.x + 0.7, ap.position.y + 0.7)
    for x_m, y_m in extra_points or []:
        _include_point(xs, ys, x_m - 0.25, y_m - 0.25)
        _include_point(xs, ys, x_m + 0.25, y_m + 0.25)
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def model_bounds_to_scene_rect(
    bounds: tuple[float, float, float, float],
    *,
    padding_m: float = 0.7,
) -> QRectF:
    xmin, ymin, xmax, ymax = bounds
    xmin -= padding_m
    ymin -= padding_m
    xmax += padding_m
    ymax += padding_m
    corners = [
        model_to_scene(Point2D(xmin, ymin)),
        model_to_scene(Point2D(xmax, ymin)),
        model_to_scene(Point2D(xmin, ymax)),
        model_to_scene(Point2D(xmax, ymax)),
    ]
    xs = [c.x() for c in corners]
    ys = [c.y() for c in corners]
    left, right = min(xs), max(xs)
    top, bottom = min(ys), max(ys)
    return QRectF(left, top, right - left, bottom - top)


def floor_rooms_scene_rect(floor: Floor | None, *, padding_m: float = 0.35) -> QRectF | None:
    """Axis-aligned bounds of all rooms in scene coordinates."""
    if not floor or not floor.rooms:
        return None
    bounds = floor_plan_model_bounds(floor)
    if bounds is None:
        return None
    return model_bounds_to_scene_rect(bounds, padding_m=padding_m)


def floor_plan_scene_rect(
    floor: Floor | None,
    *,
    padding_m: float = 0.7,
    extra_points: list[tuple[float, float]] | None = None,
) -> QRectF | None:
    bounds = floor_plan_model_bounds(floor, extra_points=extra_points)
    if bounds is None:
        return None
    return model_bounds_to_scene_rect(bounds, padding_m=padding_m)


def export_map_pixel_size(
    scene_rect: QRectF,
    *,
    long_side: int = 1600,
    margin_px: int = 56,
) -> tuple[int, int, int]:
    """Return width, height and margin for a high-resolution map of this scene rect."""
    width_m = max(scene_rect.width(), 1e-6)
    height_m = max(scene_rect.height(), 1e-6)
    if width_m >= height_m:
        inner_w = long_side
        inner_h = max(240, int(round(long_side * height_m / width_m)))
    else:
        inner_h = long_side
        inner_w = max(240, int(round(long_side * width_m / height_m)))
    return inner_w + 2 * margin_px, inner_h + 2 * margin_px, margin_px
