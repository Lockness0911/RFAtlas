"""Annotated heatmap image export with legend, units and survey identity."""

from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QImage, QPainter, QPixmap

from rfatlas.surveys.heatmap.raster import RasterResult, colour_legend_image


def _blit(dest: QImage, src: QImage, dx: int, dy: int) -> None:
    painter = QPainter(dest)
    painter.drawImage(dx, dy, src)
    painter.end()


def _wrap_lines(text: str, metrics: QFontMetrics, width: int) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        trial = f"{current} {word}"
        if metrics.horizontalAdvance(trial) <= width:
            current = trial
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def annotated_heatmap_image(
    source: QImage | QPixmap,
    *,
    raster: RasterResult | None,
    survey_name: str,
    survey_id: str,
    layer_label: str,
    band: str | None,
    channel: str | None,
    path: int | None,
    extra_lines: list[str] | None = None,
) -> QImage:
    if isinstance(source, QPixmap):
        base = source.toImage()
    else:
        base = source
    legend = colour_legend_image(
        vmin=None if raster is None else raster.vmin,
        vmax=None if raster is None else raster.vmax,
        units="" if raster is None else raster.units,
        width=max(280, min(max(base.width() - 48, 1), 560)),
    )
    notes = list(extra_lines or [])
    notes.append("Relative spectrum power is not RSSI, coverage, or calibrated dBm.")
    note_font = QFont("Sans Serif", 8)
    note_metrics = QFontMetrics(note_font) if QGuiApplication.instance() is not None else None
    wrapped: list[str] = []
    content_w = max(base.width(), legend.width(), 320)
    if note_metrics is not None:
        for line in notes:
            wrapped.extend(_wrap_lines(line, note_metrics, content_w - 32))
    else:
        wrapped = notes
    header_h = 108 if raster is not None and raster.spread_warning else 96
    footer_h = legend.height() + 28 + max(1, len(wrapped)) * 16
    margin = 16
    out = QImage(
        max(base.width() + 2 * margin, legend.width() + 2 * margin, content_w + 2 * margin),
        base.height() + header_h + footer_h,
        QImage.Format.Format_ARGB32,
    )
    out.fill(QColor("#ffffff"))
    map_x = (out.width() - base.width()) // 2
    _blit(out, base, map_x, header_h)
    legend_x = (out.width() - legend.width()) // 2
    legend_y = header_h + base.height() + 12
    _blit(out, legend, legend_x, legend_y)
    if QGuiApplication.instance() is not None:
        painter = QPainter(out)
        painter.setPen(QColor("#0f172a"))
        painter.setFont(QFont("Sans Serif", 11))
        path_label = "Any" if path is None else ("Path A" if path == 0 else "Path B")
        painter.drawText(
            QRect(margin, 8, out.width() - 2 * margin, 20),
            int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter),
            f"{survey_name} [{survey_id}]",
        )
        painter.setFont(QFont("Sans Serif", 10))
        painter.drawText(
            QRect(margin, 28, out.width() - 2 * margin, 18),
            int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter),
            f"{layer_label} | band {band or 'Any'} | channel {channel or 'Any'} | {path_label}",
        )
        spread = "—"
        scale = "—"
        units = "" if raster is None else raster.units
        if raster is not None and raster.vmin is not None and raster.vmax is not None:
            scale = f"{raster.vmin:.4g} – {raster.vmax:.4g} {units}".strip()
        if raster is not None and raster.data_vmin is not None and raster.data_vmax is not None:
            spread = f"{raster.data_vmin:.4g} – {raster.data_vmax:.4g} {raster.units}"
        painter.drawText(
            QRect(margin, 46, out.width() - 2 * margin, 18),
            int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter),
            f"Colour scale: {scale}",
        )
        painter.drawText(
            QRect(margin, 64, out.width() - 2 * margin, 18),
            int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter),
            f"Measured range: {spread}",
        )
        if raster is not None and raster.spread_warning:
            painter.drawText(
                QRect(margin, 82, out.width() - 2 * margin, 20),
                int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter),
                raster.spread_warning,
            )
        painter.setFont(note_font)
        note_y = legend_y + legend.height() + 8
        for line in wrapped:
            painter.drawText(
                QRect(margin, note_y, out.width() - 2 * margin, 16),
                int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter),
                line,
            )
            note_y += 16
        painter.end()
    return out
