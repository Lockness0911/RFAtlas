"""Device-space placement for survey measurement labels."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF


_DIRECTIONS = (
    (1.0, -1.0),
    (1.0, 0.0),
    (1.0, 1.0),
    (0.0, -1.0),
    (0.0, 1.0),
    (-1.0, -1.0),
    (-1.0, 0.0),
    (-1.0, 1.0),
)


@dataclass
class PlacedLabel:
    text: str
    marker: QPointF
    rect: QRectF
    connector: bool


def _overlap(a: QRectF, b: QRectF, pad: float = 3.0) -> bool:
    return a.adjusted(-pad, -pad, pad, pad).intersects(b)


def _segment_hits_rect(p1: QPointF, p2: QPointF, rect: QRectF, samples: int = 8) -> bool:
    for i in range(samples + 1):
        t = i / samples
        x = p1.x() + (p2.x() - p1.x()) * t
        y = p1.y() + (p2.y() - p1.y()) * t
        if rect.contains(QPointF(x, y)):
            return True
    return False


def _clamp_rect(rect: QRectF, bounds: QRectF) -> QRectF:
    inner = bounds.adjusted(2, 2, -2, -2)
    if inner.width() < rect.width() or inner.height() < rect.height():
        return rect
    x = min(max(rect.x(), inner.x()), inner.right() - rect.width())
    y = min(max(rect.y(), inner.y()), inner.bottom() - rect.height())
    return QRectF(x, y, rect.width(), rect.height())


def _room_for_marker(marker: QPointF, rooms: list[QRectF]) -> QRectF | None:
    for room in rooms:
        if room.adjusted(-2, -2, 2, 2).contains(marker):
            return room
    return None


def place_measurement_labels(
    labels: list[tuple[str, QPointF, float, float]],
    obstacles: list[QRectF],
    walls: list[tuple[QPointF, QPointF]],
    bounds: QRectF | None = None,
    rooms: list[QRectF] | None = None,
) -> list[PlacedLabel]:
    """Place labels around markers in device pixels.

    Each label tuple is (text, marker_device_pos, text_width, text_height).
    """
    placed: list[PlacedLabel] = []
    occupied = list(obstacles)
    rooms = rooms or []
    for text, marker, tw, th in labels:
        home = _room_for_marker(marker, rooms)
        best: PlacedLabel | None = None
        best_score = 1e18
        for radius in (14.0, 18.0, 24.0, 30.0, 38.0):
            for dx, dy in _DIRECTIONS:
                cx = marker.x() + dx * (radius + tw / 2)
                cy = marker.y() + dy * (radius + th / 2)
                rect = QRectF(cx - tw / 2, cy - th / 2, tw, th)
                if bounds is not None:
                    rect = _clamp_rect(rect, bounds)
                score = radius
                if bounds is not None and not bounds.adjusted(2, 2, -2, -2).contains(rect):
                    score += 80
                for other in occupied:
                    if _overlap(rect, other):
                        score += 200
                for a, b in walls:
                    if _segment_hits_rect(a, b, rect.adjusted(-2, -2, 2, 2)):
                        score += 50
                if home is not None:
                    room_fits = home.width() > tw + 18 and home.height() > th + 18
                    pad = 8 if room_fits else 16
                    if not home.adjusted(-pad, -pad, pad, pad).contains(rect.center()):
                        score += 140 if room_fits else 40
                dist = (
                    abs(rect.center().x() - marker.x()) + abs(rect.center().y() - marker.y())
                )
                score += dist * 0.12
                if dist > 52:
                    score += 160
                if score < best_score:
                    best_score = score
                    best = PlacedLabel(
                        text=text,
                        marker=marker,
                        rect=rect,
                        connector=dist > 36.0,
                    )
            if best is not None and best_score < 70:
                break
        if best is None:
            rect = QRectF(marker.x() + 12, marker.y() - th - 8, tw, th)
            if bounds is not None:
                rect = _clamp_rect(rect, bounds)
            best = PlacedLabel(text=text, marker=marker, rect=rect, connector=False)
        occupied.append(best.rect)
        placed.append(best)
    return placed
