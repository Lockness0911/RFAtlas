"""Convert interpolated grid to ARGB image in scene-metre bounds."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QColor, QImage, QPainter, QFont

from rfatlas.surveys.heatmap.interpolate import (
    CELL_INTERPOLATED,
    CELL_MEASURED,
    CELL_UNMEASURED,
    InterpGrid,
)

NEARLY_CONSTANT_FRACTION = 0.02
NEARLY_CONSTANT_ABS = 1e-6


@dataclass
class RasterResult:
    image: QImage
    xmin: float
    ymin: float
    xmax: float
    ymax: float
    vmin: float | None
    vmax: float | None
    units: str
    sample_count: int
    insufficient: bool
    data_vmin: float | None = None
    data_vmax: float | None = None
    scale_mode: str = "auto"
    nearly_constant: bool = False
    spread_warning: str = ""
    measured_cells: int = 0
    interpolated_cells: int = 0
    unmeasured_cells: int = 0


def _colorize(t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    if t < 0.25:
        return QColor(0, int(80 + 700 * t), 255, 200)
    if t < 0.5:
        u = (t - 0.25) / 0.25
        return QColor(0, int(200 + 55 * u), int(255 * (1 - u)), 200)
    if t < 0.75:
        u = (t - 0.5) / 0.25
        return QColor(int(255 * u), 255, 0, 200)
    u = (t - 0.75) / 0.25
    return QColor(255, int(255 * (1 - u)), 0, 200)


def scale_is_nearly_constant(vmin: float | None, vmax: float | None) -> bool:
    if vmin is None or vmax is None:
        return False
    spread = abs(vmax - vmin)
    scale = max(abs(vmin), abs(vmax), 1.0)
    return spread <= NEARLY_CONSTANT_ABS or (spread / scale) < NEARLY_CONSTANT_FRACTION


def spread_warning_text(
    data_vmin: float | None,
    data_vmax: float | None,
    *,
    units: str,
    scale_mode: str,
) -> str:
    if data_vmin is None or data_vmax is None:
        return ""
    spread = data_vmax - data_vmin
    if scale_is_nearly_constant(data_vmin, data_vmax):
        return (
            f"Measured spread is {spread:.4g} {units}. "
            "Automatic colour scaling can exaggerate small differences."
        )
    if scale_mode == "auto" and spread / max(abs(data_vmin), abs(data_vmax), 1.0) < 0.08:
        return (
            f"Measured spread is {spread:.4g} {units}. "
            "Automatic scaling stretches this narrow range across the full colour scale."
        )
    return ""


def build_heatmap_raster(
    grid: InterpGrid,
    *,
    units: str = "",
    vmin: float | None = None,
    vmax: float | None = None,
    scale_mode: str = "auto",
) -> RasterResult:
    w, h = grid.cols, grid.rows
    img = QImage(max(w, 1), max(h, 1), QImage.Format.Format_ARGB32)
    img.fill(QColor(0, 0, 0, 0))
    vals = [v for v in grid.values if v is not None]
    data_vmin = min(vals) if vals else None
    data_vmax = max(vals) if vals else None
    if vmin is None:
        vmin = data_vmin
    if vmax is None:
        vmax = data_vmax
    nearly = scale_is_nearly_constant(data_vmin, data_vmax)
    kinds = grid.kinds or [CELL_INTERPOLATED] * len(grid.values)
    measured_cells = interpolated_cells = unmeasured_cells = 0
    insufficient_cells = 0
    for row in range(h):
        for col in range(w):
            idx = grid.index(col, row)
            if not grid.mask[idx]:
                continue
            kind = kinds[idx] if idx < len(kinds) else CELL_UNMEASURED
            if grid.density[idx] < 1 or grid.values[idx] is None:
                insufficient_cells += 1
                unmeasured_cells += 1
                img.setPixelColor(col, h - 1 - row, QColor(148, 163, 184, 70))
                continue
            v = grid.values[idx]
            if nearly or vmin is None or vmax is None or vmax <= vmin:
                t = 0.5
            else:
                t = (v - vmin) / (vmax - vmin)
            colour = _colorize(t)
            if kind == CELL_INTERPOLATED:
                colour.setAlpha(140)
                interpolated_cells += 1
            else:
                measured_cells += 1
            img.setPixelColor(col, h - 1 - row, colour)
    xmax = grid.xmin + grid.cols * grid.cell_m
    ymax = grid.ymin + grid.rows * grid.cell_m
    return RasterResult(
        image=img,
        xmin=grid.xmin,
        ymin=grid.ymin,
        xmax=xmax,
        ymax=ymax,
        vmin=vmin,
        vmax=vmax,
        units=units,
        sample_count=len(vals),
        insufficient=insufficient_cells > 0,
        data_vmin=data_vmin,
        data_vmax=data_vmax,
        scale_mode=scale_mode,
        nearly_constant=nearly,
        spread_warning=spread_warning_text(
            data_vmin, data_vmax, units=units, scale_mode=scale_mode
        ),
        measured_cells=measured_cells,
        interpolated_cells=interpolated_cells,
        unmeasured_cells=unmeasured_cells,
    )


def _diverge(t: float) -> QColor:
    """Blue (negative) → neutral → red (positive). t in [-1, 1]."""
    t = max(-1.0, min(1.0, t))
    if abs(t) < 0.04:
        return QColor(148, 163, 184, 190)
    if t < 0:
        u = -t
        return QColor(int(255 * (1 - u)), int(255 * (1 - u)), 255, 200)
    u = t
    return QColor(255, int(255 * (1 - u)), int(255 * (1 - u)), 200)


def build_difference_raster(
    grid: InterpGrid,
    *,
    units: str = "",
    limit: float | None = None,
) -> RasterResult:
    w, h = grid.cols, grid.rows
    img = QImage(max(w, 1), max(h, 1), QImage.Format.Format_ARGB32)
    img.fill(QColor(0, 0, 0, 0))
    vals = [v for v in grid.values if v is not None]
    data_peak = max((abs(v) for v in vals), default=0.0)
    if limit is None:
        limit = data_peak if data_peak > 0 else 1.0
    insufficient_cells = 0
    for row in range(h):
        for col in range(w):
            idx = grid.index(col, row)
            if not grid.mask[idx]:
                continue
            v = grid.values[idx]
            if v is None or grid.density[idx] < 1:
                insufficient_cells += 1
                img.setPixelColor(col, h - 1 - row, QColor(148, 163, 184, 90))
                continue
            img.setPixelColor(col, h - 1 - row, _diverge(v / limit))
    xmax = grid.xmin + grid.cols * grid.cell_m
    ymax = grid.ymin + grid.rows * grid.cell_m
    return RasterResult(
        image=img,
        xmin=grid.xmin,
        ymin=grid.ymin,
        xmax=xmax,
        ymax=ymax,
        vmin=-limit if vals else None,
        vmax=limit if vals else None,
        units=units,
        sample_count=len(vals),
        insufficient=insufficient_cells > 0,
        data_vmin=min(vals) if vals else None,
        data_vmax=max(vals) if vals else None,
        nearly_constant=scale_is_nearly_constant(
            min(vals) if vals else None, max(vals) if vals else None
        ),
    )


def colour_legend_image(
    *,
    vmin: float | None,
    vmax: float | None,
    units: str,
    width: int = 280,
    height: int = 28,
) -> QImage:
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QFontMetrics, QGuiApplication

    unit_text = (units or "").strip()
    left_value = "—" if vmin is None else f"{vmin:.4g}"
    right_value = "—" if vmax is None else f"{vmax:.4g}"
    left = f"{left_value} {unit_text}".strip()
    right = f"{right_value} {unit_text}".strip()
    font = QFont("Sans Serif", 9)
    text_h = 22
    pad = 8
    img_w = max(int(width), 280)
    if QGuiApplication.instance() is not None:
        metrics = QFontMetrics(font)
        needed = metrics.horizontalAdvance(left) + metrics.horizontalAdvance(right) + 36
        img_w = max(img_w, needed)
        text_h = max(text_h, metrics.height() + 6)
    img = QImage(img_w, height + text_h + pad, QImage.Format.Format_ARGB32)
    img.fill(QColor(255, 255, 255, 255))
    for x in range(img_w):
        colour = _colorize(x / max(img_w - 1, 1))
        colour.setAlpha(255)
        for y in range(height):
            img.setPixelColor(x, y, colour)
    if QGuiApplication.instance() is not None:
        painter = QPainter(img)
        painter.setPen(QColor("#0f172a"))
        painter.setFont(font)
        painter.drawText(
            QRect(4, height + 2, img_w // 2 - 8, text_h),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            left,
        )
        painter.drawText(
            QRect(img_w // 2, height + 2, img_w // 2 - 4, text_h),
            int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            right,
        )
        painter.end()
    return img
