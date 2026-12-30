"""Path A vs B deltas at coincident survey positions."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Callable

from rfatlas.surveys.heatmap.layers import _power_stats
from rfatlas.surveys.heatmap.samples import SpatialSample, collect_spatial_samples
from rfatlas.surveys.models import SurveyDocument


def collect_path_delta_samples(
    survey: SurveyDocument,
    value_fn: Callable[[dict[str, Any], dict[str, Any]], float | None] | None = None,
    *,
    band_filter: str | None = None,
    channel_filter: str | None = None,
) -> list[SpatialSample]:
    if value_fn is None:
        value_fn = lambda p, _m: _power_stats(p.get("power"))  # noqa: E731

    path0 = collect_spatial_samples(
        survey, value_fn, band_filter=band_filter, channel_filter=channel_filter, path_filter=0
    )
    path1 = collect_spatial_samples(
        survey, value_fn, band_filter=band_filter, channel_filter=channel_filter, path_filter=1
    )
    out: list[SpatialSample] = []
    for a in path0:
        for b in path1:
            if math.hypot(a.x_m - b.x_m, a.y_m - b.y_m) > 0.35:
                continue
            if a.band and b.band and a.band != b.band:
                continue
            if not _same_visit_sequential(a.captured_at, b.captured_at):
                continue
            out.append(
                SpatialSample(
                    x_m=a.x_m,
                    y_m=a.y_m,
                    value=a.value - b.value,
                    quality=a.quality,
                    path=None,
                    band=a.band,
                    channel=a.channel,
                    captured_at=max(a.captured_at, b.captured_at),
                )
            )
            break
    return out


def _same_visit_sequential(a: str, b: str, *, max_delta_s: float = 1200.0) -> bool:
    """Path A and Path B at one location are sequential captures, not simultaneous."""
    if not a or not b:
        return False
    try:
        ta = datetime.fromisoformat(a.replace("Z", "+00:00")).timestamp()
        tb = datetime.fromisoformat(b.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return False
    return abs(ta - tb) <= max_delta_s