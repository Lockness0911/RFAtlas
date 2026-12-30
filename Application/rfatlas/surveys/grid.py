"""Automatic survey point grids inside floor-plan rooms."""

from __future__ import annotations

from rfatlas.floorplans.geometry import room_bounds
from rfatlas.floorplans.models import Floor, Point2D, Room, new_id
from rfatlas.surveys.models import SurveyPoint, PointStatus


def point_in_room(room: Room, p: Point2D) -> bool:
    if not room.vertices:
        return False
    if room.shape == "rect":
        x0, y0, x1, y1 = room_bounds(room)
        return x0 - 1e-6 <= p.x <= x1 + 1e-6 and y0 - 1e-6 <= p.y <= y1 + 1e-6
    x, y = p.x, p.y
    verts = room.vertices
    inside = False
    n = len(verts)
    j = n - 1
    for i in range(n):
        xi, yi = verts[i].x, verts[i].y
        xj, yj = verts[j].x, verts[j].y
        if ((yi > y) != (yj > y)) and (
            x < (xj - xi) * (y - yi) / (yj - yi + 1e-12) + xi
        ):
            inside = not inside
        j = i
    return inside


def generate_grid_points(
    floor: Floor,
    *,
    room_ids: list[str],
    spacing_m: float,
    margin_m: float = 0.35,
) -> list[SurveyPoint]:
    if spacing_m <= 0:
        spacing_m = 1.0
    rooms: list[Room] = []
    if room_ids:
        wanted = set(room_ids)
        rooms = [r for r in floor.rooms if r.room_id in wanted]
    else:
        rooms = list(floor.rooms)
    points: list[SurveyPoint] = []
    idx = 1
    for room in rooms:
        x0, y0, x1, y1 = room_bounds(room)
        x0 += margin_m
        y0 += margin_m
        x1 -= margin_m
        y1 -= margin_m
        if x1 - x0 < spacing_m or y1 - y0 < spacing_m:
            continue
        y = y0
        while y <= y1 + 1e-9:
            x = x0
            while x <= x1 + 1e-9:
                p = Point2D(x, y)
                if point_in_room(room, p):
                    points.append(
                        SurveyPoint(
                            point_id=new_id("sp"),
                            floor_id=floor.floor_id,
                            room_id=room.room_id,
                            x_m=x,
                            y_m=y,
                            label=f"P{idx}",
                            status=PointStatus.PENDING.value,
                        )
                    )
                    idx += 1
                x += spacing_m
            y += spacing_m
    return points


def next_pending_point(survey_points: list[SurveyPoint]) -> SurveyPoint | None:
    for pt in survey_points:
        if pt.status == PointStatus.PENDING.value:
            return pt
    return None