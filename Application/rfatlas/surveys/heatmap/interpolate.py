"""Room-scoped IDW interpolation (no cross-room bleed)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from rfatlas.floorplans.models import Floor, Point2D, Room
from rfatlas.surveys.grid import point_in_room
from rfatlas.surveys.heatmap.samples import SpatialSample
from rfatlas.surveys.walk import POSITION_UNLOCATED

CELL_MEASURED = "measured"
CELL_INTERPOLATED = "interpolated"
CELL_UNMEASURED = "unmeasured"


@dataclass
class InterpGrid:
    xmin: float
    ymin: float
    cell_m: float
    cols: int
    rows: int
    values: list[float | None]
    density: list[int]
    mask: list[bool]
    kinds: list[str] = field(default_factory=list)

    def index(self, col: int, row: int) -> int:
        return row * self.cols + col


def _idw(
    x: float,
    y: float,
    samples: list[SpatialSample],
    *,
    power: float = 2.0,
    max_radius_m: float = 3.0,
) -> tuple[float | None, int, bool]:
    weights: list[tuple[float, float]] = []
    used = 0
    measured = False
    for s in samples:
        d = math.hypot(s.x_m - x, s.y_m - y)
        if d > max_radius_m:
            continue
        used += 1
        if d < 1e-4:
            return s.value, used, True
        if d <= 0.35:
            measured = True
        w = 1.0 / (d**power)
        weights.append((s.value, w))
    if not weights:
        return None, 0, False
    total = sum(w for _, w in weights)
    return sum(v * w for v, w in weights) / total, used, measured


def interpolate_floor(
    floor: Floor,
    samples: list[SpatialSample],
    *,
    cell_m: float = 0.12,
    max_radius_m: float = 3.0,
    min_samples: int = 1,
    extent: tuple[float, float, float, float] | None = None,
) -> InterpGrid:
    usable = [s for s in samples if s.quality != POSITION_UNLOCATED]
    if not floor.rooms or not usable:
        return InterpGrid(0, 0, cell_m, 0, 0, [], [], [], [])

    if extent is not None:
        xmin, ymin, xmax, ymax = extent
    else:
        xs = [s.x_m for s in usable]
        ys = [s.y_m for s in usable]
        pad = max_radius_m
        xmin = min(xs) - pad
        xmax = max(xs) + pad
        ymin = min(ys) - pad
        ymax = max(ys) + pad

    cols = max(1, int(math.ceil((xmax - xmin) / cell_m)))
    rows = max(1, int(math.ceil((ymax - ymin) / cell_m)))
    values: list[float | None] = [None] * (cols * rows)
    density: list[int] = [0] * (cols * rows)
    mask: list[bool] = [False] * (cols * rows)
    kinds: list[str] = [CELL_UNMEASURED] * (cols * rows)

    for row in range(rows):
        cy = ymin + (row + 0.5) * cell_m
        for col in range(cols):
            cx = xmin + (col + 0.5) * cell_m
            p = Point2D(cx, cy)
            containing: Room | None = None
            for room in floor.rooms:
                if point_in_room(room, p):
                    containing = room
                    break
            if containing is None:
                continue
            room_samples = [
                s
                for s in usable
                if point_in_room(containing, Point2D(s.x_m, s.y_m))
            ]
            val, count, measured = _idw(cx, cy, room_samples, max_radius_m=max_radius_m)
            idx = row * cols + col
            mask[idx] = True
            density[idx] = count
            if count >= min_samples and val is not None:
                values[idx] = val
                kinds[idx] = CELL_MEASURED if measured else CELL_INTERPOLATED
            else:
                kinds[idx] = CELL_UNMEASURED

    return InterpGrid(xmin, ymin, cell_m, cols, rows, values, density, mask, kinds)
