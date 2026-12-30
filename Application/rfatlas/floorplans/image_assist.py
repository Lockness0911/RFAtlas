"""Optional assisted room hints from imported floor plan images (numpy only)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass
class SuggestedRoom:
    name: str
    x_norm: float
    y_norm: float
    w_norm: float
    h_norm: float


def suggest_rooms_from_image(
    path: Path,
    *,
    max_suggestions: int = 8,
    min_area_ratio: float = 0.02,
) -> list[SuggestedRoom]:
    """Heuristic: find large bright regions (typical paper floor plans).

    Returns normalised 0–1 rectangles in image space. Empty if unreliable.
    """
    try:
        from PySide6.QtGui import QImage
    except ImportError:
        return []

    img = QImage(str(path))
    if img.isNull():
        return []
    img = img.convertToFormat(QImage.Format.Format_Grayscale8)
    w, h = img.width(), img.height()
    if w < 32 or h < 32:
        return []

    ptr = img.bits()
    arr = np.frombuffer(ptr, dtype=np.uint8, count=w * h).reshape((h, w))
    # Downsample for speed
    step = max(1, min(w, h) // 200)
    small = arr[::step, ::step]
    sh, sw = small.shape
    # Bright areas ≈ room interiors on many plans
    mask = small > 200
    if mask.mean() < 0.05 or mask.mean() > 0.95:
        return []

    labels = np.zeros((sh, sw), dtype=np.int32)
    current = 0
    min_cells = int(min_area_ratio * sh * sw)
    components: list[tuple[int, int, int, int, int]] = []

    for y in range(sh):
        for x in range(sw):
            if not mask[y, x] or labels[y, x]:
                continue
            current += 1
            stack = [(y, x)]
            labels[y, x] = current
            ymin = ymax = y
            xmin = xmax = x
            count = 0
            while stack:
                cy, cx = stack.pop()
                count += 1
                ymin = min(ymin, cy)
                ymax = max(ymax, cy)
                xmin = min(xmin, cx)
                xmax = max(xmax, cx)
                for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                    if 0 <= ny < sh and 0 <= nx < sw and mask[ny, nx] and not labels[ny, nx]:
                        labels[ny, nx] = current
                        stack.append((ny, nx))
            if count >= min_cells:
                components.append((xmin, ymin, xmax, ymax, count))

    if not components:
        return []

    components.sort(key=lambda c: c[4], reverse=True)
    out: list[SuggestedRoom] = []
    for i, (x0, y0, x1, y1, _) in enumerate(components[:max_suggestions]):
        out.append(
            SuggestedRoom(
                name=f"Suggested room {i + 1}",
                x_norm=(x0 * step) / w,
                y_norm=(y0 * step) / h,
                w_norm=max(((x1 - x0 + 1) * step) / w, 0.05),
                h_norm=max(((y1 - y0 + 1) * step) / h, 0.05),
            )
        )
    return out