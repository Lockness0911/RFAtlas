"""Map stored plan coordinates (+Y north) to Qt scene (+Y down)."""

from __future__ import annotations

from PySide6.QtCore import QPointF

from rfatlas.floorplans.models import Point2D


def model_to_scene(p: Point2D) -> QPointF:
    return QPointF(p.x, -p.y)


def scene_to_model(q: QPointF) -> Point2D:
    return Point2D(q.x(), -q.y())


def model_y_to_scene(y: float) -> float:
    return -y