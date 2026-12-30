"""Diagnostic survey reports: HTML, PNG heatmaps, CSV measurements."""

from __future__ import annotations

import base64
import csv
import html
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rfatlas.floorplans.models import Floor, FloorPlanDocument
from rfatlas.surveys.compare import (
    COMPARE_LAYERS,
    ComparisonResult,
    collect_layer_samples,
    coverage_info,
    measurement_stats,
    unique_completed_environment_captures,
)
from rfatlas.surveys.heatmap.export import annotated_heatmap_image
from rfatlas.surveys.heatmap.interpolate import interpolate_floor
from rfatlas.surveys.heatmap.layers import LAYER_CHOICES, RF_METHOD, value_extractor
from rfatlas.surveys.heatmap.raster import build_heatmap_raster, colour_legend_image
from rfatlas.surveys.heatmap.recover import associate_scan_records, restored_payload
from rfatlas.surveys.heatmap.samples import aggregate_band_scan_payloads
from rfatlas.surveys.models import PointKind, SurveyDocument
from rfatlas.surveys.persistence import load_capture_payload
from rfatlas.surveys.profiles import SURVEY_BAND_SCAN
from rfatlas.surveys.walk import POSITION_UNLOCATED

LIMITATIONS = (
    "RF values are relative / arbitrary units derived from recorded spectra. "
    "They are not calibrated dBm measurements.",
    RF_METHOD,
    "Missing measurements are omitted. They are not treated as zero.",
    "Unlocated walk captures are excluded from heatmaps and statistics.",
    "Estimated walk positions are approximate.",
    "Heatmaps use room-scoped interpolation and do not invent coverage outside measured areas.",
    "Environmental noise values are driver NHM-derived units and are not calibrated noise-floor measurements.",
    "Duplicate environmental records are preserved and excluded from unique-capture statistics.",
)


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _layer_label(layer_id: str) -> str:
    return next(l.label for l in LAYER_CHOICES if l.layer_id == layer_id)


def survey_heatmap_raster(
    survey: SurveyDocument,
    floor: Floor | None,
    *,
    layer_id: str = "rf_relative_power",
    band_filter: str | None = None,
    channel_filter: str | None = None,
    path_filter: int | None = None,
    vmin: float | None = None,
    vmax: float | None = None,
):
    samples = collect_layer_samples(
        survey,
        layer_id,
        band_filter=band_filter,
        channel_filter=channel_filter,
        path_filter=path_filter,
    )
    if not floor or not samples:
        return None, samples
    grid = interpolate_floor(floor, samples)
    layer = next(l for l in LAYER_CHOICES if l.layer_id == layer_id)
    raster = build_heatmap_raster(grid, units=layer.units, vmin=vmin, vmax=vmax)
    return raster, samples


def measurement_rows(survey: SurveyDocument) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    extractors = {lid: value_extractor(lid) for lid in COMPARE_LAYERS}
    extractors["rf_relative_power"] = value_extractor("rf_relative_power")
    recovered = associate_scan_records(survey)
    for pt in survey.points:
        for cap in pt.captures:
            quality = str((cap.config or {}).get("position_quality", ""))
            x_m = pt.x_m
            y_m = pt.y_m
            if pt.point_kind == PointKind.WALK_STREAM.value:
                cfg = cap.config or {}
                if cfg.get("position_x_m") is not None:
                    x_m = float(cfg["position_x_m"])
                if cfg.get("position_y_m") is not None:
                    y_m = float(cfg["position_y_m"])
                if not quality:
                    quality = POSITION_UNLOCATED
            payload: dict[str, Any] = {}
            meta: dict[str, Any] = {}
            recovered_rf: float | None = None
            if cap.engine == SURVEY_BAND_SCAN and cap.status == "completed":
                extracted = []
                for record in recovered.get(cap.capture_id) or []:
                    seg_payload, seg_meta = restored_payload(record)
                    if extractors["rf_relative_power"](seg_payload, seg_meta) is None:
                        continue
                    extracted.append(
                        (
                            str(seg_payload.get("band") or seg_meta.get("band") or ""),
                            str(seg_payload.get("channel") or seg_meta.get("channel") or ""),
                            int(
                                seg_payload.get("path")
                                if seg_payload.get("path") is not None
                                else seg_meta.get("path") or cap.path
                            ),
                            seg_payload,
                            seg_meta,
                        )
                    )
                recovered_rf, _band, _channel, _path = aggregate_band_scan_payloads(
                    extracted,
                    band_filter=None,
                    channel_filter=None,
                    path_filter=int(cap.path),
                )
            elif cap.payload_relpath and cap.status == "completed":
                try:
                    wrapped = load_capture_payload(survey.survey_id, cap.payload_relpath)
                    payload = wrapped.get("payload") or wrapped
                    meta = wrapped.get("metadata") or {}
                except OSError:
                    payload = {}
            row: dict[str, Any] = {
                "survey_id": survey.survey_id,
                "survey_name": survey.name,
                "point_id": pt.point_id,
                "point_kind": pt.point_kind,
                "label": pt.label,
                "x_m": x_m,
                "y_m": y_m,
                "position_quality": quality or (
                    "confirmed" if pt.user_confirmed_position else ""
                ),
                "capture_id": cap.capture_id,
                "engine": cap.engine,
                "path": cap.path,
                "band": cap.band,
                "channel": cap.channel,
                "timestamp": cap.ts,
                "status": cap.status,
            }
            for lid, fn in extractors.items():
                val = fn(payload, meta) if payload else None
                row[lid] = "" if val is None else val
            if recovered_rf is not None:
                row["rf_relative_power"] = recovered_rf
            rows.append(row)
    return rows


CSV_FIELDS = [
    "survey_id",
    "survey_name",
    "point_id",
    "point_kind",
    "label",
    "x_m",
    "y_m",
    "position_quality",
    "capture_id",
    "engine",
    "path",
    "band",
    "channel",
    "timestamp",
    "status",
    "rf_relative_power",
    "env_noise",
    "channel_util",
]


def export_measurements_csv(path: Path, surveys: list[SurveyDocument]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for survey in surveys:
            for row in measurement_rows(survey):
                writer.writerow(row)
    return path


def _png_data_uri(image) -> str:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice

    raw = QByteArray()
    buf = QBuffer(raw)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    encoded = base64.b64encode(bytes(raw)).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def save_raster_png(
    path: Path,
    raster,
    *,
    survey_name: str = "",
    survey_id: str = "",
    layer_label: str = "",
    band_filter: str | None = None,
    channel_filter: str | None = None,
    path_filter: int | None = None,
) -> Path | None:
    if raster is None:
        return None
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    image = annotated_heatmap_image(
        raster.image,
        raster=raster,
        survey_name=survey_name or "survey",
        survey_id=survey_id,
        layer_label=layer_label or "heatmap",
        band=band_filter,
        channel=channel_filter,
        path=path_filter,
    )
    image.save(str(path), "PNG")
    return path


def _stats_html(stats) -> str:
    rows = []
    for st in stats:
        if not st.recorded:
            rows.append(
                f"<tr><td>{html.escape(st.label)}</td><td colspan='5'>Not recorded</td></tr>"
            )
            continue
        rows.append(
            "<tr>"
            f"<td>{html.escape(st.label)}</td>"
            f"<td>{st.count}</td>"
            f"<td>{st.vmin:.4g}</td>"
            f"<td>{st.vmax:.4g}</td>"
            f"<td>{st.mean:.4g}</td>"
            f"<td>{st.median:.4g}</td>"
            f"<td>{html.escape(st.units)}</td>"
            "</tr>"
        )
    return (
        "<table><thead><tr><th>Layer</th><th>Count</th><th>Min</th><th>Max</th>"
        "<th>Mean</th><th>Median</th><th>Units</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table>"
    )


def _survey_section(
    survey: SurveyDocument,
    floor: Floor | None,
    plan: FloorPlanDocument | None,
    raster,
    samples,
) -> str:
    stats = [
        measurement_stats(lid, collect_layer_samples(survey, lid))
        for lid in COMPARE_LAYERS
    ]
    cov = coverage_info(survey, samples, floor)
    rooms = ""
    if floor:
        rooms = ", ".join(html.escape(r.name or r.room_id) for r in floor.rooms)
    loc_rows = []
    for pt in survey.points:
        if pt.point_kind == PointKind.WALK_STREAM.value:
            continue
        loc_rows.append(
            "<tr>"
            f"<td>{html.escape(pt.label or pt.point_id)}</td>"
            f"<td>{html.escape(pt.point_kind)}</td>"
            f"<td>{pt.x_m:.3f}</td>"
            f"<td>{pt.y_m:.3f}</td>"
            f"<td>{len(pt.captures)}</td>"
            "</tr>"
        )
    heatmap = "<p>No located measurements for this layer.</p>"
    unique_env = unique_completed_environment_captures(survey)
    env_total = sum(
        1
        for pt in survey.points
        for cap in pt.captures
        if cap.engine == "environment"
    )
    if raster is not None:
        legend = colour_legend_image(vmin=raster.vmin, vmax=raster.vmax, units=raster.units)
        heatmap = (
            f'<p><img alt="heatmap" src="{_png_data_uri(raster.image)}"></p>'
            f'<p><img alt="colour legend" src="{_png_data_uri(legend)}"></p>'
        )
        if raster.vmin is not None and raster.vmax is not None:
            heatmap += (
                f"<p>Colour scale: {raster.vmin:.4g} – {raster.vmax:.4g} "
                f"{html.escape(raster.units)} (relative / not calibrated).</p>"
            )
        if raster.data_vmin is not None and raster.data_vmax is not None:
            heatmap += (
                f"<p>Measured spread: {raster.data_vmin:.4g} – {raster.data_vmax:.4g} "
                f"{html.escape(raster.units)}.</p>"
            )
        if raster.spread_warning:
            heatmap += f"<p>{html.escape(raster.spread_warning)}</p>"
        heatmap += (
            f"<p>Measured cells: {raster.measured_cells}; interpolated: {raster.interpolated_cells}; "
            f"unmeasured: {raster.unmeasured_cells}.</p>"
        )
    cfg = html.escape(str(survey.profile_config))
    plan_title = html.escape(plan.title if plan else survey.floor_plan.title)
    return f"""
<section>
<h2>{html.escape(survey.name)}</h2>
<ul>
<li>Survey ID: {html.escape(survey.survey_id)}</li>
<li>Status: {html.escape(survey.status)}</li>
<li>Created: {html.escape(survey.created_at or "—")}</li>
<li>Updated: {html.escape(survey.updated_at or "—")}</li>
<li>Mode: {html.escape(survey.survey_mode)}</li>
<li>Profile: {html.escape(survey.profile)}</li>
<li>Acquisition configuration: {cfg}</li>
<li>Floor plan: {plan_title} ({html.escape(survey.floor_plan.plan_id)})</li>
<li>Floor plan revision at survey start: {html.escape(survey.floor_plan.revision or "—")}</li>
<li>Rooms: {rooms or "—"}</li>
<li>Markers: {cov.marker_count}; located samples: {cov.located_samples}; estimated: {cov.estimated_samples}; unlocated captures excluded: {cov.unlocated_captures}</li>
<li>Environmental records: {env_total}; unique completed captures used in statistics: {len(unique_env)}</li>
</ul>
<h3>Measurement locations</h3>
<table><thead><tr><th>Label</th><th>Kind</th><th>X (m)</th><th>Y (m)</th><th>Captures</th></tr></thead>
<tbody>{''.join(loc_rows) or '<tr><td colspan="5">None</td></tr>'}</tbody></table>
<h3>Heatmap</h3>
{heatmap}
<h3>Recorded measurement statistics</h3>
{_stats_html(stats)}
</section>
"""


def _comparison_section(result: ComparisonResult) -> str:
    warn = "".join(f"<li>{html.escape(w)}</li>" for w in result.compatibility.warnings)
    block = "".join(f"<li>{html.escape(b)}</li>" for b in result.compatibility.blockers)
    delta_rows = []
    for item in result.layer_deltas:
        if item.get("mean_delta") is None:
            change = html.escape(str(item.get("note") or "Not calculated"))
        else:
            change = f"{item['mean_delta']:.4g} {html.escape(item['units'])}"
        delta_rows.append(
            f"<tr><td>{html.escape(item['label'])}</td><td>{change}</td></tr>"
        )
    diff = "<p>Difference heatmap was not calculated.</p>"
    if result.difference_raster is not None:
        diff = (
            f'<p><img alt="difference heatmap" src="{_png_data_uri(result.difference_raster.image)}"></p>'
            f"<p>Difference colour scale: {result.difference_raster.vmin:.4g} – "
            f"{result.difference_raster.vmax:.4g} {html.escape(result.difference_raster.units)} "
            "(comparison minus baseline; relative units).</p>"
        )
    scale = "—"
    if result.shared_vmin is not None and result.shared_vmax is not None:
        scale = (
            f"{result.shared_vmin:.4g} – {result.shared_vmax:.4g} {html.escape(result.units)}"
        )
    return f"""
<section>
<h2>Historical comparison</h2>
<p>Comparison kind: {html.escape(result.comparison_kind)}. Layer: {html.escape(result.layer_label)}. Shared colour scale: {scale}.</p>
<p>Filters: band={html.escape(result.band_filter or "Any")},
channel={html.escape(result.channel_filter or "Any")},
path={html.escape(str(result.path_filter) if result.path_filter is not None else "Any")}.</p>
<h3>Compatibility</h3>
<ul>{block}{warn or "<li>No compatibility warnings.</li>"}</ul>
<h3>Mean changes where recorded</h3>
<table><thead><tr><th>Layer</th><th>Comparison − baseline</th></tr></thead>
<tbody>{''.join(delta_rows)}</tbody></table>
<h3>Difference heatmap</h3>
{diff}
</section>
"""


def build_html_report(
    baseline: SurveyDocument,
    *,
    baseline_floor: Floor | None,
    baseline_plan: FloorPlanDocument | None,
    comparison: SurveyDocument | None = None,
    comparison_result: ComparisonResult | None = None,
    layer_id: str = "rf_relative_power",
    band_filter: str | None = None,
    channel_filter: str | None = None,
    path_filter: int | None = None,
) -> str:
    vmin = vmax = None
    if comparison_result is not None:
        vmin = comparison_result.shared_vmin
        vmax = comparison_result.shared_vmax
        base_raster = comparison_result.baseline.raster
        base_samples = comparison_result.baseline.samples
    else:
        base_raster, base_samples = survey_heatmap_raster(
            baseline,
            baseline_floor,
            layer_id=layer_id,
            band_filter=band_filter,
            channel_filter=channel_filter,
            path_filter=path_filter,
        )
    body = _survey_section(baseline, baseline_floor, baseline_plan, base_raster, base_samples)
    if comparison is not None and comparison_result is not None:
        body += _survey_section(
            comparison,
            comparison_result.comparison.floor,
            None,
            comparison_result.comparison.raster,
            comparison_result.comparison.samples,
        )
        body += _comparison_section(comparison_result)
    limits = "".join(f"<li>{html.escape(item)}</li>" for item in LIMITATIONS)
    title = html.escape(baseline.name)
    if comparison is not None:
        title += " vs " + html.escape(comparison.name)
    filter_line = (
        f"Filters: band={html.escape(band_filter or 'Any')}, "
        f"channel={html.escape(channel_filter or 'Any')}, "
        f"path={html.escape(str(path_filter) if path_filter is not None else 'Any')}."
    )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>RF Atlas survey report — {title}</title>
<style>
body {{ font-family: sans-serif; margin: 1.5rem; color: #1e293b; }}
table {{ border-collapse: collapse; margin: 0.5rem 0 1rem; }}
th, td {{ border: 1px solid #cbd5e1; padding: 0.3rem 0.5rem; text-align: left; }}
img {{ max-width: 480px; image-rendering: pixelated; border: 1px solid #94a3b8; }}
section {{ margin-bottom: 2rem; }}
</style></head><body>
<h1>RF Atlas diagnostic survey report</h1>
<p>Generated {_utc_stamp()}. Survey: {html.escape(baseline.name)} [{html.escape(baseline.survey_id)}]. Layer: {html.escape(_layer_label(layer_id))}. {filter_line}</p>
{body}
<section>
<h2>Measurement limitations and coverage</h2>
<ul>{limits}</ul>
</section>
</body></html>
"""


def export_html_report(path: Path, html_text: str) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html_text, encoding="utf-8")
    return path


def export_report_pngs(
    directory: Path,
    *,
    baseline_raster=None,
    comparison_raster=None,
    difference_raster=None,
    prefix: str = "survey",
    survey_name: str = "",
    survey_id: str = "",
    layer_label: str = "",
    band_filter: str | None = None,
    channel_filter: str | None = None,
    path_filter: int | None = None,
) -> list[Path]:
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    mapping = {
        f"{prefix}_baseline.png": baseline_raster,
        f"{prefix}_comparison.png": comparison_raster,
        f"{prefix}_difference.png": difference_raster,
    }
    for name, raster in mapping.items():
        saved = save_raster_png(
            directory / name,
            raster,
            survey_name=survey_name,
            survey_id=survey_id,
            layer_label=layer_label,
            band_filter=band_filter,
            channel_filter=channel_filter,
            path_filter=path_filter,
        )
        if saved is not None:
            written.append(saved)
    return written
