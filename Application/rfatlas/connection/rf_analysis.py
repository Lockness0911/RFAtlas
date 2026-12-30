"""Shared RF capture classification and derived PSD statistics.

Raw PSD bins are never modified. Derived peak, mean and percentile values reuse
the heatmap centre-bin suppression. That suppression is artefact handling, not
hardware calibration.
"""

from __future__ import annotations

import math
from typing import Any

from rfatlas.analysis.spectrum import suppress_dc
from rfatlas.connection.serialize import json_safe

CENTRE_BIN_NOTE = (
    "Derived RF peak, mean and percentile statistics exclude the suspected centre-bin "
    "artefact by replacing the centre bin with the average of its neighbours, matching "
    "heatmap analysis. This is not hardware calibration. Every original raw PSD bin is unchanged."
)

EXPECTED_PSD_BINS = 320


def power_bins(power: Any) -> list[Any] | None:
    converted = json_safe(power)
    if not isinstance(converted, list) or not converted:
        return None
    return converted


def finite_bins(power: Any) -> list[float]:
    bins = power_bins(power)
    if bins is None:
        return []
    values = []
    for item in bins:
        if isinstance(item, (int, float)) and math.isfinite(float(item)):
            values.append(float(item))
    return values


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    index = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * fraction))))
    return ordered[index]


def _numeric_series(power: Any) -> list[float] | None:
    bins = power_bins(power)
    if bins is None:
        return None
    series = []
    for item in bins:
        if isinstance(item, (int, float)):
            series.append(float(item))
        else:
            series.append(float("nan"))
    return series


def derived_psd_stats(power: Any) -> dict[str, Any]:
    """Return derived PSD statistics without altering the original bins."""
    raw_finite = finite_bins(power)
    series = _numeric_series(power)
    result = {
        "peak_relative": None,
        "mean_relative": None,
        "percentile_10": None,
        "percentile_50": None,
        "percentile_90": None,
        "peak_relative_including_centre_bin": None if not raw_finite else max(raw_finite),
        "mean_relative_including_centre_bin": None if not raw_finite else sum(raw_finite) / len(raw_finite),
        "derived_excludes_centre_bin": False,
        "centre_bin_index": None,
        "finite_bin_count": len(raw_finite),
        "bin_count": 0 if series is None else len(series),
        "centre_bin_note": CENTRE_BIN_NOTE,
    }
    if series is None or len(series) < 3:
        if raw_finite:
            result["peak_relative"] = max(raw_finite)
            result["mean_relative"] = sum(raw_finite) / len(raw_finite)
            result["percentile_10"] = _percentile(raw_finite, 0.10)
            result["percentile_50"] = _percentile(raw_finite, 0.50)
            result["percentile_90"] = _percentile(raw_finite, 0.90)
        return result
    cleaned = suppress_dc(series)
    derived = [float(value) for value in cleaned if math.isfinite(float(value))]
    result["derived_excludes_centre_bin"] = True
    result["centre_bin_index"] = len(series) // 2
    if derived:
        result["peak_relative"] = max(derived)
        result["mean_relative"] = sum(derived) / len(derived)
        result["percentile_10"] = _percentile(derived, 0.10)
        result["percentile_50"] = _percentile(derived, 0.50)
        result["percentile_90"] = _percentile(derived, 0.90)
    return result


def apply_derived_stats(payload: dict[str, Any] | None) -> dict[str, Any]:
    stored = dict(payload or {})
    power = stored.get("power")
    if power_bins(power) is None:
        stored.setdefault("derived_excludes_centre_bin", False)
        return stored
    stats = derived_psd_stats(power)
    stored["peak_relative"] = stats["peak_relative"]
    stored["mean_relative"] = stats["mean_relative"]
    stored["percentile_10"] = stats["percentile_10"]
    stored["percentile_50"] = stats["percentile_50"]
    stored["percentile_90"] = stats["percentile_90"]
    stored["peak_relative_including_centre_bin"] = stats["peak_relative_including_centre_bin"]
    stored["mean_relative_including_centre_bin"] = stats["mean_relative_including_centre_bin"]
    stored["derived_excludes_centre_bin"] = stats["derived_excludes_centre_bin"]
    stored["centre_bin_index"] = stats["centre_bin_index"]
    stored["centre_bin_note"] = CENTRE_BIN_NOTE
    return stored


def classify_rf_row(row: Any) -> str:
    engine = getattr(row, "engine", None) or (row.get("engine") if isinstance(row, dict) else None)
    if engine != "rf_psd":
        return "not_psd"
    gap = bool(getattr(row, "gap", False) if not isinstance(row, dict) else row.get("gap"))
    context = str(
        getattr(row, "channel_context", "") if not isinstance(row, dict) else row.get("channel_context") or ""
    )
    detail = str(getattr(row, "detail", "") if not isinstance(row, dict) else row.get("detail") or "").lower()
    payload = getattr(row, "payload", None) if not isinstance(row, dict) else row.get("payload")
    payload = payload or {}
    bins = power_bins(payload.get("power") if isinstance(payload, dict) else None)
    waiting_tokens = ("unavailable", "waiting", "unmeasured", "skipped")
    if gap or context in {"unavailable", "unmeasured", "waiting", "mismatch", "failed"}:
        if context in {"failed", "mismatch"} or "fail" in detail or "does not match" in detail:
            return "failed"
        if context in waiting_tokens or "unavailable" in detail or "skipped" in detail or "waiting" in detail:
            return "skipped"
        if bins is None:
            return "failed" if gap else "metadata_only"
    if bins is None:
        return "metadata_only"
    expected = payload.get("power_shape") if isinstance(payload, dict) else None
    expected_len = None
    if isinstance(expected, list) and expected:
        expected_len = int(expected[0])
    elif isinstance(payload, dict) and payload.get("bins") is not None:
        try:
            expected_len = int(payload.get("bins"))
        except (TypeError, ValueError):
            expected_len = None
    finite = finite_bins(bins)
    if not finite:
        return "partial"
    if expected_len is not None and len(bins) != expected_len:
        return "partial"
    if expected_len is None and len(bins) not in {EXPECTED_PSD_BINS, len(bins)}:
        return "partial"
    if len(finite) < len(bins):
        return "partial"
    return "complete"


def rf_availability(rows: list[Any]) -> dict[str, Any]:
    counts = {
        "complete": 0,
        "partial": 0,
        "metadata_only": 0,
        "skipped": 0,
        "failed": 0,
        "psd_rows": 0,
    }
    for row in rows:
        kind = classify_rf_row(row)
        if kind == "not_psd":
            continue
        counts["psd_rows"] += 1
        counts[kind] += 1
    arrays_present = counts["complete"] + counts["partial"] > 0
    session_class = "none"
    if counts["psd_rows"] == 0:
        session_class = "none"
    elif arrays_present and counts["metadata_only"] == 0 and counts["partial"] == 0:
        session_class = "complete"
    elif arrays_present:
        session_class = "partial"
    elif counts["metadata_only"] > 0:
        session_class = "metadata_only"
    elif counts["failed"] > 0:
        session_class = "failed"
    elif counts["skipped"] > 0:
        session_class = "skipped"
    return {
        **counts,
        "rf_arrays_present": arrays_present,
        "session_class": session_class,
        "metadata_only_session": session_class == "metadata_only",
    }


def availability_note(assessment: dict[str, Any]) -> str:
    if assessment.get("psd_rows", 0) == 0:
        return ""
    counts = (
        f"RF captures: complete {assessment['complete']}, partial {assessment['partial']}, "
        f"metadata-only {assessment['metadata_only']}, skipped {assessment['skipped']}, "
        f"failed {assessment['failed']}."
    )
    if assessment.get("metadata_only_session"):
        return (
            counts
            + " This recording stored RF acquisition metadata without raw PSD bins. "
            "Later sessions persist the measurement arrays."
        )
    if assessment.get("rf_arrays_present"):
        extra = ""
        if assessment.get("skipped") or assessment.get("failed") or assessment.get("metadata_only"):
            extra = " Startup or unsuccessful attempts without arrays do not make the whole session metadata-only."
        return counts + extra
    return counts
