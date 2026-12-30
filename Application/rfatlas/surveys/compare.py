"""Historical survey comparison from persisted measurements."""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from typing import Any

from rfatlas.floorplans.geometry import room_bounds
from rfatlas.floorplans.models import Floor, FloorPlanDocument
from rfatlas.surveys.heatmap.interpolate import InterpGrid, interpolate_floor
from rfatlas.surveys.heatmap.layers import LAYER_CHOICES, value_extractor
from rfatlas.surveys.heatmap.path_compare import collect_path_delta_samples
from rfatlas.surveys.heatmap.raster import (
    RasterResult,
    build_difference_raster,
    build_heatmap_raster,
)
from rfatlas.surveys.heatmap.recover import associate_scan_records, restored_payload
from rfatlas.surveys.heatmap.samples import SpatialSample, collect_spatial_samples
from rfatlas.surveys.models import PointKind, SurveyDocument
from rfatlas.surveys.profiles import SURVEY_BAND_SCAN
from rfatlas.surveys.walk import POSITION_ESTIMATED, POSITION_UNLOCATED

COMPARE_LAYERS = (
    "rf_relative_power",
    "env_noise",
    "channel_util",
)


@dataclass
class MeasurementStats:
    layer_id: str
    label: str
    units: str
    recorded: bool
    count: int = 0
    vmin: float | None = None
    vmax: float | None = None
    mean: float | None = None
    median: float | None = None


@dataclass
class CoverageInfo:
    located_samples: int = 0
    confirmed_samples: int = 0
    estimated_samples: int = 0
    unlocated_captures: int = 0
    marker_count: int = 0
    rooms_with_samples: int = 0


@dataclass
class CompatibilityResult:
    difference_allowed: bool
    warnings: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)


@dataclass
class SurveySide:
    survey: SurveyDocument
    floor: Floor | None
    samples: list[SpatialSample]
    grid: InterpGrid | None
    raster: RasterResult | None
    stats: list[MeasurementStats]
    coverage: CoverageInfo


@dataclass
class ComparisonResult:
    baseline: SurveySide
    comparison: SurveySide
    compatibility: CompatibilityResult
    difference_grid: InterpGrid | None
    difference_raster: RasterResult | None
    shared_vmin: float | None
    shared_vmax: float | None
    layer_id: str
    layer_label: str
    units: str
    band_filter: str | None
    channel_filter: str | None
    path_filter: int | None
    layer_deltas: list[dict[str, Any]]
    comparison_kind: str = "temporal"


def floor_extent(floor: Floor, *, pad: float = 0.25) -> tuple[float, float, float, float]:
    xs0: list[float] = []
    ys0: list[float] = []
    xs1: list[float] = []
    ys1: list[float] = []
    for room in floor.rooms:
        xmin, ymin, xmax, ymax = room_bounds(room)
        xs0.append(xmin)
        ys0.append(ymin)
        xs1.append(xmax)
        ys1.append(ymax)
    if not xs0:
        return (-1.0, -1.0, 1.0, 1.0)
    return (min(xs0) - pad, min(ys0) - pad, max(xs1) + pad, max(ys1) + pad)


def _layer_meta(layer_id: str):
    return next(l for l in LAYER_CHOICES if l.layer_id == layer_id)


def collect_layer_samples(
    survey: SurveyDocument,
    layer_id: str,
    *,
    band_filter: str | None = None,
    channel_filter: str | None = None,
    path_filter: int | None = None,
    channel_index: int = -1,
) -> list[SpatialSample]:
    layer = _layer_meta(layer_id)
    ext = value_extractor(layer.layer_id, channel_index=channel_index)
    if layer.layer_id == "path_compare":
        return collect_path_delta_samples(
            survey,
            ext,
            band_filter=band_filter,
            channel_filter=channel_filter,
        )
    return collect_spatial_samples(
        survey,
        ext,
        band_filter=band_filter if layer.needs_band or band_filter else band_filter,
        channel_filter=channel_filter,
        path_filter=path_filter,
    )


def measurement_stats(layer_id: str, samples: list[SpatialSample]) -> MeasurementStats:
    layer = _layer_meta(layer_id)
    if not samples:
        return MeasurementStats(
            layer_id=layer.layer_id,
            label=layer.label,
            units=layer.units,
            recorded=False,
        )
    vals = [s.value for s in samples]
    return MeasurementStats(
        layer_id=layer.layer_id,
        label=layer.label,
        units=layer.units,
        recorded=True,
        count=len(vals),
        vmin=min(vals),
        vmax=max(vals),
        mean=sum(vals) / len(vals),
        median=float(statistics.median(vals)),
    )


def coverage_info(survey: SurveyDocument, samples: list[SpatialSample], floor: Floor | None) -> CoverageInfo:
    from rfatlas.floorplans.models import Point2D
    from rfatlas.surveys.grid import point_in_room

    unlocated = 0
    estimated = 0
    confirmed = 0
    for pt in survey.points:
        for cap in pt.captures:
            if cap.status != "completed":
                continue
            quality = str((cap.config or {}).get("position_quality", "confirmed"))
            if pt.point_kind == PointKind.WALK_STREAM.value:
                if quality == POSITION_UNLOCATED or (cap.config or {}).get("position_x_m") is None:
                    unlocated += 1
                elif quality == POSITION_ESTIMATED:
                    estimated += 1
                else:
                    confirmed += 1
            else:
                confirmed += 1
    rooms = 0
    if floor:
        for room in floor.rooms:
            if any(point_in_room(room, Point2D(s.x_m, s.y_m)) for s in samples):
                rooms += 1
    markers = sum(1 for p in survey.points if p.point_kind != PointKind.WALK_STREAM.value)
    return CoverageInfo(
        located_samples=len(samples),
        confirmed_samples=confirmed,
        estimated_samples=estimated,
        unlocated_captures=unlocated,
        marker_count=markers,
        rooms_with_samples=rooms,
    )


def survey_filter_choices(survey: SurveyDocument) -> dict[str, list]:
    bands: set[str] = set()
    channels: set[str] = set()
    paths: set[int] = set()
    recovered = associate_scan_records(survey)
    for pt in survey.points:
        for cap in pt.captures:
            if cap.band:
                bands.add(str(cap.band))
            if cap.channel:
                channels.add(str(cap.channel))
            paths.add(int(cap.path))
            if cap.engine == SURVEY_BAND_SCAN:
                for record in recovered.get(cap.capture_id) or []:
                    payload, meta = restored_payload(record)
                    band = str(payload.get("band") or meta.get("band") or "")
                    channel = payload.get("channel", meta.get("channel"))
                    path = payload.get("path", meta.get("path"))
                    if band:
                        bands.add(band)
                    if channel not in (None, ""):
                        channels.add(str(channel))
                    if path is not None:
                        paths.add(int(path))
    return {
        "bands": sorted(bands),
        "channels": sorted(channels, key=lambda c: (len(c), c)),
        "paths": sorted(paths),
    }


def unique_completed_environment_captures(survey: SurveyDocument) -> list:
    """Latest completed environment capture per point; originals are not deleted."""
    chosen = []
    for pt in survey.points:
        latest = None
        for cap in pt.captures:
            if cap.engine != "environment" or cap.status != "completed":
                continue
            if latest is None or (cap.ts or "") >= (latest.ts or ""):
                latest = cap
        if latest is not None:
            chosen.append(latest)
    return chosen


def assess_filter_comparability(
    baseline: SurveyDocument,
    comparison: SurveyDocument,
    *,
    band_filter: str | None,
    channel_filter: str | None,
    path_filter: int | None,
    layer_id: str,
) -> tuple[list[str], list[str]]:
    warnings: list[str] = []
    blockers: list[str] = []
    base = survey_filter_choices(baseline)
    other = survey_filter_choices(comparison)
    if layer_id.startswith("rf_") or layer_id == "path_compare":
        if band_filter is None and set(base["bands"]) != set(other["bands"]):
            blockers.append(
                "Band Any is not comparable because the surveys contain different recorded bands."
            )
        if channel_filter is None and band_filter and set(base["channels"]) != set(other["channels"]):
            warnings.append(
                "Channel Any averages differ if the surveys recorded different channel sets."
            )
        if path_filter is None and set(base["paths"]) != set(other["paths"]):
            blockers.append(
                "Path Any is not comparable because the surveys contain different receiver paths."
            )
        if band_filter and band_filter not in base["bands"]:
            blockers.append(f"Baseline has no recorded measurements for band {band_filter}.")
        if band_filter and band_filter not in other["bands"]:
            blockers.append(f"Comparison has no recorded measurements for band {band_filter}.")
        if path_filter is not None and path_filter not in base["paths"]:
            blockers.append(f"Baseline has no recorded Path {path_filter} measurements.")
        if path_filter is not None and path_filter not in other["paths"]:
            blockers.append(f"Comparison has no recorded Path {path_filter} measurements.")
    if layer_id in {"env_noise", "channel_util", "edcca_cca"}:
        warnings.append(
            "Environmental captures with unknown channel context are excluded when a band or channel filter is selected."
        )
    base_units = _layer_meta(layer_id).units
    other_units = _layer_meta(layer_id).units
    if base_units != other_units:
        blockers.append("Measurement units differ; a difference heatmap is not calculated.")
    return blockers, warnings


def assess_compatibility(
    baseline: SurveyDocument,
    comparison: SurveyDocument,
    *,
    baseline_floor: Floor | None,
    comparison_floor: Floor | None,
    baseline_plan: FloorPlanDocument | None = None,
    comparison_plan: FloorPlanDocument | None = None,
) -> CompatibilityResult:
    warnings: list[str] = []
    blockers: list[str] = []
    if baseline.floor_plan.plan_id != comparison.floor_plan.plan_id:
        blockers.append(
            "Surveys use different floor plans; a difference heatmap is not calculated."
        )
    elif baseline.floor_plan.revision != comparison.floor_plan.revision:
        warnings.append(
            "Floor plan revisions differ "
            f"({baseline.floor_plan.revision or 'unknown'} vs "
            f"{comparison.floor_plan.revision or 'unknown'})."
        )
    if baseline.floor_id != comparison.floor_id:
        blockers.append("Surveys are on different floors; a difference heatmap is not calculated.")
    if baseline_floor is None or comparison_floor is None:
        blockers.append("A floor plan could not be loaded for one or both surveys.")
    if baseline_plan and comparison_plan and baseline_plan.updated_at != comparison_plan.updated_at:
        if baseline.floor_plan.plan_id == comparison.floor_plan.plan_id:
            warnings.append(
                "The stored floor plan has been updated since at least one survey was recorded."
            )
    cfg_keys = ("band", "channel", "path", "sweep_count", "environment", "path_b")
    diffs = []
    for key in cfg_keys:
        a = baseline.profile_config.get(key)
        b = comparison.profile_config.get(key)
        if a != b:
            diffs.append(f"{key}: {a!r} vs {b!r}")
    if baseline.profile != comparison.profile:
        diffs.append(f"profile: {baseline.profile!r} vs {comparison.profile!r}")
    if baseline.survey_mode != comparison.survey_mode:
        diffs.append(f"mode: {baseline.survey_mode!r} vs {comparison.survey_mode!r}")
    if diffs:
        warnings.append("Acquisition configuration differs (" + "; ".join(diffs) + ").")
    return CompatibilityResult(
        difference_allowed=not blockers,
        warnings=warnings,
        blockers=blockers,
    )


def _coverage_warnings(base: CoverageInfo, other: CoverageInfo) -> list[str]:
    notes: list[str] = []
    if base.estimated_samples or other.estimated_samples:
        notes.append(
            "One or both surveys include estimated walk positions; "
            "differences at those locations are approximate."
        )
    if base.unlocated_captures or other.unlocated_captures:
        notes.append(
            "Unlocated walk captures are excluded from heatmaps and statistics "
            f"(baseline {base.unlocated_captures}, comparison {other.unlocated_captures})."
        )
    if base.located_samples != other.located_samples:
        notes.append(
            "Located sample counts differ "
            f"(baseline {base.located_samples}, comparison {other.located_samples})."
        )
    if base.rooms_with_samples != other.rooms_with_samples:
        notes.append(
            "Room coverage differs "
            f"(baseline {base.rooms_with_samples} rooms, comparison {other.rooms_with_samples})."
        )
    return notes


def _shared_scale(a: list[SpatialSample], b: list[SpatialSample]) -> tuple[float | None, float | None]:
    vals = [s.value for s in a] + [s.value for s in b]
    if not vals:
        return None, None
    return min(vals), max(vals)


def difference_grid(base: InterpGrid, other: InterpGrid) -> InterpGrid | None:
    if (
        base.cols != other.cols
        or base.rows != other.rows
        or not math.isclose(base.xmin, other.xmin)
        or not math.isclose(base.ymin, other.ymin)
        or not math.isclose(base.cell_m, other.cell_m)
    ):
        return None
    values: list[float | None] = []
    density: list[int] = []
    mask: list[bool] = []
    kinds: list[str] = []
    for i in range(base.cols * base.rows):
        mask.append(base.mask[i] or other.mask[i])
        if base.values[i] is None or other.values[i] is None:
            values.append(None)
            density.append(0)
            kinds.append("unmeasured")
        else:
            values.append(other.values[i] - base.values[i])  # type: ignore[operator]
            density.append(min(base.density[i], other.density[i]))
            kinds.append("interpolated")
    return InterpGrid(
        base.xmin,
        base.ymin,
        base.cell_m,
        base.cols,
        base.rows,
        values,
        density,
        mask,
        kinds,
    )


def _side(
    survey: SurveyDocument,
    floor: Floor | None,
    layer_id: str,
    *,
    band_filter: str | None,
    channel_filter: str | None,
    path_filter: int | None,
    extent: tuple[float, float, float, float] | None,
    vmin: float | None,
    vmax: float | None,
) -> SurveySide:
    samples = collect_layer_samples(
        survey,
        layer_id,
        band_filter=band_filter,
        channel_filter=channel_filter,
        path_filter=path_filter,
    )
    stats = [
        measurement_stats(
            lid,
            collect_layer_samples(
                survey,
                lid,
                band_filter=band_filter,
                channel_filter=channel_filter,
                path_filter=path_filter,
            ),
        )
        for lid in COMPARE_LAYERS
    ]
    coverage = coverage_info(survey, samples, floor)
    grid = None
    raster = None
    layer = _layer_meta(layer_id)
    if floor and samples:
        grid = interpolate_floor(floor, samples, extent=extent)
        raster = build_heatmap_raster(grid, units=layer.units, vmin=vmin, vmax=vmax)
    return SurveySide(survey, floor, samples, grid, raster, stats, coverage)


def compare_surveys(
    baseline: SurveyDocument,
    comparison: SurveyDocument,
    *,
    baseline_floor: Floor | None,
    comparison_floor: Floor | None,
    baseline_plan: FloorPlanDocument | None = None,
    comparison_plan: FloorPlanDocument | None = None,
    layer_id: str = "rf_relative_power",
    band_filter: str | None = None,
    channel_filter: str | None = None,
    path_filter: int | None = None,
) -> ComparisonResult:
    compat = assess_compatibility(
        baseline,
        comparison,
        baseline_floor=baseline_floor,
        comparison_floor=comparison_floor,
        baseline_plan=baseline_plan,
        comparison_plan=comparison_plan,
    )
    filter_blockers, filter_warnings = assess_filter_comparability(
        baseline,
        comparison,
        band_filter=band_filter,
        channel_filter=channel_filter,
        path_filter=path_filter,
        layer_id=layer_id,
    )
    compat.blockers.extend(filter_blockers)
    compat.warnings.extend(filter_warnings)
    if filter_blockers:
        compat.difference_allowed = False
    compat.warnings.append(
        "This is a temporal comparison of surveys captured at different times. "
        "Receiver-path differences are a separate comparison and are not treated as simultaneous."
    )
    base_samples = collect_layer_samples(
        baseline,
        layer_id,
        band_filter=band_filter,
        channel_filter=channel_filter,
        path_filter=path_filter,
    )
    other_samples = collect_layer_samples(
        comparison,
        layer_id,
        band_filter=band_filter,
        channel_filter=channel_filter,
        path_filter=path_filter,
    )
    shared_vmin, shared_vmax = _shared_scale(base_samples, other_samples)
    extent = None
    if compat.difference_allowed and baseline_floor is not None:
        extent = floor_extent(baseline_floor)
    base_side = _side(
        baseline,
        baseline_floor,
        layer_id,
        band_filter=band_filter,
        channel_filter=channel_filter,
        path_filter=path_filter,
        extent=extent if compat.difference_allowed else None,
        vmin=shared_vmin,
        vmax=shared_vmax,
    )
    other_side = _side(
        comparison,
        comparison_floor,
        layer_id,
        band_filter=band_filter,
        channel_filter=channel_filter,
        path_filter=path_filter,
        extent=extent if compat.difference_allowed else None,
        vmin=shared_vmin,
        vmax=shared_vmax,
    )
    compat.warnings.extend(_coverage_warnings(base_side.coverage, other_side.coverage))
    if not base_side.samples:
        compat.warnings.append(
            f"Baseline has no recorded values for {_layer_meta(layer_id).label} with the current filters."
        )
    if not other_side.samples:
        compat.warnings.append(
            f"Comparison has no recorded values for {_layer_meta(layer_id).label} with the current filters."
        )

    diff_grid = None
    diff_raster = None
    layer = _layer_meta(layer_id)
    if (
        compat.difference_allowed
        and base_side.grid
        and other_side.grid
        and base_side.samples
        and other_side.samples
    ):
        diff_grid = difference_grid(base_side.grid, other_side.grid)
        if diff_grid is not None:
            diff_raster = build_difference_raster(
                diff_grid,
                units=f"Δ {layer.units}",
            )
        else:
            compat.warnings.append("Interpolated grids could not be aligned for a difference heatmap.")
            compat.difference_allowed = False

    deltas: list[dict[str, Any]] = []
    for lid in COMPARE_LAYERS:
        bstat = next(s for s in base_side.stats if s.layer_id == lid)
        ostat = next(s for s in other_side.stats if s.layer_id == lid)
        entry: dict[str, Any] = {
            "layer_id": lid,
            "label": bstat.label,
            "units": bstat.units,
            "baseline_recorded": bstat.recorded,
            "comparison_recorded": ostat.recorded,
        }
        if bstat.recorded and ostat.recorded and bstat.mean is not None and ostat.mean is not None:
            entry["mean_delta"] = ostat.mean - bstat.mean
        else:
            entry["mean_delta"] = None
            if not bstat.recorded or not ostat.recorded:
                entry["note"] = "Not recorded on one or both surveys; no change is calculated."
        deltas.append(entry)

    return ComparisonResult(
        baseline=base_side,
        comparison=other_side,
        compatibility=compat,
        difference_grid=diff_grid,
        difference_raster=diff_raster,
        shared_vmin=shared_vmin,
        shared_vmax=shared_vmax,
        layer_id=layer.layer_id,
        layer_label=layer.label,
        units=layer.units,
        band_filter=band_filter,
        channel_filter=channel_filter,
        path_filter=path_filter,
        layer_deltas=deltas,
        comparison_kind="temporal",
    )
