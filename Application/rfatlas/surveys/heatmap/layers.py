"""Heatmap layer definitions and value extraction."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

import math

from rfatlas.analysis.spectrum import suppress_dc

RF_UNITS = "relative PSD (arb.)"
RF_METHOD = (
    "Mean of centre-bin-suppressed RF PSD bins in driver arbitrary units. "
    "Each capture is not peak-normalised. This is not RSSI, coverage, or calibrated dBm."
)


@dataclass(frozen=True)
class HeatmapLayer:
    layer_id: str
    label: str
    units: str
    needs_band: bool = False
    needs_channel: bool = False
    needs_path: bool = False


LAYER_CHOICES: tuple[HeatmapLayer, ...] = (
    HeatmapLayer(
        "rf_relative_power",
        "Relative RF spectrum power",
        RF_UNITS,
    ),
    HeatmapLayer(
        "rf_frequency",
        "Frequency-specific RF",
        RF_UNITS,
        needs_channel=True,
    ),
    HeatmapLayer(
        "rf_band",
        "Band-specific RF",
        RF_UNITS,
        needs_band=True,
    ),
    HeatmapLayer(
        "env_noise",
        "Environmental noise",
        "driver NHM-derived units",
    ),
    HeatmapLayer(
        "channel_util",
        "Channel utilization",
        "%",
    ),
    HeatmapLayer(
        "edcca_cca",
        "EDCCA / CCA",
        "%",
    ),
    HeatmapLayer(
        "path_compare",
        "Receiver Path A vs B",
        f"Δ {RF_UNITS}",
        needs_path=False,
    ),
)


def _as_float_list(power: list | Any) -> list[float] | None:
    if power is None:
        return None
    if hasattr(power, "tolist"):
        power = power.tolist()
    if not isinstance(power, (list, tuple)) or not power:
        return None
    return [float(v) for v in power]


def _power_stats(power: list | Any) -> float | None:
    values = _as_float_list(power)
    if values is None:
        return None
    cleaned = suppress_dc(values)
    vals = [float(v) for v in cleaned if v is not None and math.isfinite(float(v))]
    if not vals:
        return None
    return sum(vals) / len(vals)


def value_extractor(layer_id: str, *, channel_index: int | None = None) -> Callable:
    if layer_id == "rf_relative_power":

        def _fn(payload: dict, _meta: dict) -> float | None:
            return _power_stats(payload.get("power"))

        return _fn

    if layer_id == "rf_frequency":

        def _fn(payload: dict, _meta: dict) -> float | None:
            values = _as_float_list(payload.get("power"))
            if values is None:
                return None
            cleaned = suppress_dc(values).tolist()
            idx = channel_index if channel_index is not None else len(cleaned) // 2
            idx = max(0, min(len(cleaned) - 1, idx))
            try:
                v = float(cleaned[idx])
            except (TypeError, ValueError):
                return None
            return v if math.isfinite(v) else None

        return _fn

    if layer_id == "rf_band":

        def _fn(payload: dict, _meta: dict) -> float | None:
            return _power_stats(payload.get("power"))

        return _fn

    if layer_id == "env_noise":

        def _fn(payload: dict, _meta: dict) -> float | None:
            if payload.get("engine") == "environment" or "noise_dbm" in payload:
                v = payload.get("noise_dbm")
                return float(v) if v is not None else None
            return None

        return _fn

    if layer_id == "channel_util":

        def _fn(payload: dict, _meta: dict) -> float | None:
            for key in ("cca_primary", "cca_secondary", "clm_percent"):
                if payload.get(key) is not None:
                    return float(payload[key])
            return None

        return _fn

    if layer_id == "edcca_cca":

        def _fn(payload: dict, _meta: dict) -> float | None:
            for key in ("edcca_primary", "edcca_excluding_cca"):
                if payload.get(key) is not None:
                    return float(payload[key])
            return None

        return _fn

    if layer_id == "path_compare":

        def _fn(_payload: dict, _meta: dict) -> float | None:
            return None

        return _fn

    def _none(_payload: dict, _meta: dict) -> float | None:
        return None

    return _none
