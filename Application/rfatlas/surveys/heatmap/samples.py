"""Measured values with plan coordinates and positioning quality."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Callable

import math

from rfatlas.analysis.rf_constants import RF_BIN_WIDTH_MHZ
from rfatlas.analysis.spectrum import suppress_dc
from rfatlas.surveys.heatmap.layers import _as_float_list, _power_stats
from rfatlas.surveys.heatmap.recover import associate_scan_records, restored_payload
from rfatlas.surveys.models import PointKind, SurveyDocument, SurveyPoint
from rfatlas.surveys.persistence import load_capture_payload
from rfatlas.surveys.profiles import SURVEY_BAND_SCAN
from rfatlas.surveys.walk import POSITION_UNLOCATED


@dataclass(frozen=True)
class SpatialSample:
    x_m: float
    y_m: float
    value: float
    quality: str
    measured: bool = True
    path: int | None = None
    band: str = ""
    channel: str = ""
    point_status: str = ""
    captured_at: str = ""
    collapse_latest: bool = True
    channel_context: str = ""


def _point_xy(pt: SurveyPoint) -> tuple[float, float]:
    return float(pt.x_m), float(pt.y_m)


def _quality_for_point(pt: SurveyPoint, cfg: dict[str, Any]) -> str:
    quality = str(cfg.get("position_quality", "confirmed"))
    if pt.user_confirmed_position or pt.point_kind in (
        PointKind.GRID.value,
        PointKind.MANUAL.value,
        PointKind.WALK_MARKER.value,
    ):
        return "confirmed"
    return quality


def _matches_filters(
    *,
    band: str,
    channel: str,
    path: int,
    band_filter: str | None,
    channel_filter: str | None,
    path_filter: int | None,
) -> bool:
    if band_filter:
        if not band or band != band_filter:
            return False
    if channel_filter:
        if not channel or str(channel) != str(channel_filter):
            return False
    if path_filter is not None and int(path) != path_filter:
        return False
    return True


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def _segment_frequency_bins(
    payload: dict[str, Any],
    meta: dict[str, Any],
) -> list[tuple[int, float]] | None:
    values = _as_float_list(payload.get("power"))
    if values is None:
        return None
    cleaned = suppress_dc(values)
    centre = payload.get("centre_mhz", meta.get("centre_mhz"))
    if centre is None:
        return None
    offsets = payload.get("offset_mhz")
    if hasattr(offsets, "tolist"):
        offsets = offsets.tolist()
    bins: list[tuple[int, float]] = []
    n = len(cleaned)
    for i, raw in enumerate(cleaned):
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(value):
            continue
        if isinstance(offsets, (list, tuple)) and i < len(offsets):
            freq = float(centre) + float(offsets[i])
        else:
            freq = float(centre) + (i - n // 2) * RF_BIN_WIDTH_MHZ
        bins.append((int(round(freq / RF_BIN_WIDTH_MHZ)), value))
    return bins or None


def mean_unique_frequency_psd(
    records: list[tuple[dict[str, Any], dict[str, Any]]],
) -> float | None:
    """Average unique 0.125 MHz bins so overlapping PSD segments count once."""
    buckets: dict[int, list[float]] = defaultdict(list)
    fallback: list[float] = []
    for payload, meta in records:
        bins = _segment_frequency_bins(payload, meta)
        if bins is None:
            value = _power_stats(payload.get("power"))
            if value is not None:
                fallback.append(value)
            continue
        for key, value in bins:
            buckets[key].append(value)
    if buckets:
        return _mean([_mean(values) for values in buckets.values()])
    if fallback:
        return _mean(fallback)
    return None


def aggregate_band_scan_payloads(
    records: list[tuple[str, str, int, dict[str, Any], dict[str, Any]]],
    *,
    band_filter: str | None,
    channel_filter: str | None,
    path_filter: int | None,
) -> tuple[float | None, str, str, int | None]:
    grouped: dict[tuple[str, int], list[tuple[dict[str, Any], dict[str, Any]]]] = defaultdict(list)
    sample_band = band_filter or ""
    sample_channel = channel_filter or ""
    for band, channel, path, payload, meta in records:
        grouped[(band, path)].append((payload, meta))
        if not sample_band:
            sample_band = band
    if not grouped:
        return None, sample_band, sample_channel, path_filter

    path_band_values: dict[int, list[float]] = defaultdict(list)
    for (band, path), items in grouped.items():
        if channel_filter:
            values = [
                value
                for payload, _meta in items
                if (value := _power_stats(payload.get("power"))) is not None
            ]
            band_value = _mean(values) if values else None
        else:
            band_value = mean_unique_frequency_psd(items)
        if band_value is None:
            continue
        path_band_values[path].append(band_value)

    path_values = [_mean(values) for values in path_band_values.values() if values]
    if not path_values:
        return None, sample_band, sample_channel, path_filter
    sample_path = path_filter
    if path_filter is None and len(path_band_values) == 1:
        sample_path = next(iter(path_band_values))
    return _mean(path_values), sample_band, sample_channel, sample_path


def aggregate_segment_values(
    records: list[tuple[str, str, int, float]],
    *,
    band_filter: str | None,
    channel_filter: str | None,
    path_filter: int | None,
) -> tuple[float | None, str, str, int | None]:
    """Equal-weight channels, then bands, then paths. Do not weight by segment count."""
    grouped: dict[tuple[str, str, int], list[float]] = defaultdict(list)
    for band, channel, path, value in records:
        grouped[(band, channel, path)].append(value)
    if not grouped:
        return None, "", "", path_filter

    channel_means: dict[tuple[str, int], list[float]] = defaultdict(list)
    for (band, channel, path), values in grouped.items():
        channel_means[(band, path)].append(_mean(values))

    band_means: dict[int, list[float]] = defaultdict(list)
    sample_band = band_filter or ""
    sample_channel = channel_filter or ""
    for (band, path), values in channel_means.items():
        band_means[path].append(_mean(values))
        if not sample_band:
            sample_band = band
        if channel_filter:
            sample_channel = channel_filter

    path_values = [_mean(values) for values in band_means.values() if values]
    if not path_values:
        return None, sample_band, sample_channel, path_filter
    sample_path = path_filter
    if path_filter is None and len(band_means) == 1:
        sample_path = next(iter(band_means))
    return _mean(path_values), sample_band, sample_channel, sample_path


def collect_spatial_samples(
    survey: SurveyDocument,
    value_fn: Callable[[dict[str, Any], dict[str, Any]], float | None],
    *,
    band_filter: str | None = None,
    channel_filter: str | None = None,
    path_filter: int | None = None,
) -> list[SpatialSample]:
    out: list[SpatialSample] = []
    recovered = associate_scan_records(survey)
    for pt in survey.points:
        for cap in pt.captures:
            if cap.engine == SURVEY_BAND_SCAN:
                if cap.status not in {"completed", "partial", "failed"}:
                    continue
            elif cap.status != "completed":
                continue
            cfg = cap.config or {}
            quality = str(cfg.get("position_quality", "confirmed"))
            collapse_latest = pt.point_kind != PointKind.WALK_STREAM.value
            if pt.point_kind == PointKind.WALK_STREAM.value:
                x = cfg.get("position_x_m")
                y = cfg.get("position_y_m")
                quality = str(cfg.get("position_quality", POSITION_UNLOCATED))
                if x is None or y is None or quality == POSITION_UNLOCATED:
                    continue
                x_m, y_m = float(x), float(y)
            else:
                x_m, y_m = _point_xy(pt)
                quality = _quality_for_point(pt, cfg)

            if cap.engine == SURVEY_BAND_SCAN:
                records = recovered.get(cap.capture_id) or []
                extracted: list[tuple[str, str, int, dict[str, Any], dict[str, Any]]] = []
                captured_at = cap.ts
                for record in records:
                    payload, meta = restored_payload(record)
                    band = str(payload.get("band") or meta.get("band") or "")
                    channel = str(payload.get("channel") or meta.get("channel") or "")
                    path = int(payload.get("path") if payload.get("path") is not None else meta.get("path") or cap.path)
                    if not _matches_filters(
                        band=band,
                        channel=channel,
                        path=path,
                        band_filter=band_filter,
                        channel_filter=channel_filter,
                        path_filter=path_filter,
                    ):
                        continue
                    if value_fn(payload, meta) is None:
                        continue
                    extracted.append((band, channel, path, payload, meta))
                value, sample_band, sample_channel, sample_path = aggregate_band_scan_payloads(
                    extracted,
                    band_filter=band_filter,
                    channel_filter=channel_filter,
                    path_filter=path_filter,
                )
                if value is None:
                    continue
                out.append(
                    SpatialSample(
                        x_m=x_m,
                        y_m=y_m,
                        value=value,
                        quality=quality,
                        path=sample_path if sample_path is not None else int(cap.path),
                        band=band_filter or sample_band,
                        channel=sample_channel if channel_filter else "",
                        point_status=pt.status,
                        captured_at=captured_at,
                        collapse_latest=collapse_latest,
                    )
                )
                continue

            if not cap.payload_relpath:
                continue
            try:
                wrapped = load_capture_payload(survey.survey_id, cap.payload_relpath)
            except OSError:
                continue
            payload = wrapped.get("payload") or wrapped
            meta = wrapped.get("metadata") or {}
            band = str(cap.band or payload.get("band") or meta.get("band") or "")
            channel = str(cap.channel or payload.get("channel") or meta.get("channel") or "")
            path = int(cap.path)
            channel_context = str(
                payload.get("channel_context") or meta.get("channel_context") or ""
            )
            if cap.engine == "environment" and not channel_context:
                channel_context = "unknown" if not band or not channel else "recorded"
            if not _matches_filters(
                band=band,
                channel=channel,
                path=path,
                band_filter=band_filter,
                channel_filter=channel_filter,
                path_filter=path_filter if cap.engine != "environment" else None,
            ):
                continue
            val = value_fn(payload, meta)
            if val is None:
                continue
            out.append(
                SpatialSample(
                    x_m=x_m,
                    y_m=y_m,
                    value=float(val),
                    quality=quality,
                    path=path,
                    band=band,
                    channel=channel,
                    point_status=pt.status,
                    captured_at=cap.ts,
                    collapse_latest=collapse_latest,
                    channel_context=channel_context,
                )
            )
    return _latest_stationary_samples(out, path_filter=path_filter)


def _latest_stationary_samples(
    samples: list[SpatialSample],
    *,
    path_filter: int | None,
) -> list[SpatialSample]:
    latest: dict[tuple, SpatialSample] = {}
    passthrough: list[SpatialSample] = []
    for sample in samples:
        if not sample.collapse_latest:
            passthrough.append(sample)
            continue
        key = (
            round(sample.x_m, 3),
            round(sample.y_m, 3),
            sample.path,
            sample.band,
            sample.channel,
        )
        prev = latest.get(key)
        if prev is None or (sample.captured_at or "") >= (prev.captured_at or ""):
            latest[key] = sample
    chosen = list(latest.values())
    if path_filter is None:
        by_loc: dict[tuple, list[SpatialSample]] = {}
        for sample in chosen:
            loc = (round(sample.x_m, 3), round(sample.y_m, 3), sample.band, sample.channel)
            by_loc.setdefault(loc, []).append(sample)
        chosen = []
        for group in by_loc.values():
            paths = {s.path for s in group}
            if len(paths) <= 1:
                chosen.extend(group)
                continue
            chosen.append(
                SpatialSample(
                    x_m=group[0].x_m,
                    y_m=group[0].y_m,
                    value=_mean([s.value for s in group]),
                    quality=group[0].quality,
                    path=None,
                    band=group[0].band,
                    channel=group[0].channel,
                    point_status=group[0].point_status,
                    captured_at=max(s.captured_at or "" for s in group),
                    collapse_latest=True,
                    channel_context=group[0].channel_context,
                )
            )
    return passthrough + chosen
