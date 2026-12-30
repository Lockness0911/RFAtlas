"""Convert acquisition results to/from JSON-safe recording payloads."""

from __future__ import annotations

from typing import Any

try:
    import numpy as np
except ImportError:  # pragma: no cover - dev/test without venv
    np = None  # type: ignore[assignment]

from rfatlas.hardware.driver_modules import active_profile

_RECORDABLE_ENGINES = frozenset(
    {
        "rf_psd",
        "bb_psd",
        "logic_analyser",
        "environment",
    }
)


def recordable_engine(engine: str) -> bool:
    return engine in _RECORDABLE_ENGINES


def _json_value(value: Any) -> Any:
    if np is not None:
        if isinstance(value, np.ndarray):
            return value.tolist()
        if isinstance(value, (np.floating, np.integer)):
            return value.item()
    if isinstance(value, dict):
        return {str(k): _json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def build_measurement_record(
    result: dict,
    *,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    engine = str(result.get("engine", ""))
    if not recordable_engine(engine):
        raise ValueError(f"Engine not recordable: {engine}")

    payload = _json_value(dict(result))
    complete = bool(result.get("complete", True))
    if engine == "logic_analyser":
        expected = int(result.get("expected_samples") or 0)
        retained = int(result.get("retained_samples") or 0)
        if expected and retained != expected:
            complete = False

    meta = {
        "engine": engine,
        "driver_profile": active_profile(),
        "regulatory_region": "AU",
        "capture_complete": complete,
        "band": result.get("band"),
        "channel": result.get("channel"),
        "centre_mhz": result.get("centre_mhz"),
        "path": result.get("path"),
        "bandwidth_mhz": result.get("bandwidth_mhz", result.get("rf_psd_bw")),
        "channel_context": result.get("channel_context"),
        "verified_band_inferred": result.get("verified_band_inferred"),
        "timestamp": result.get("timestamp"),
        "elapsed": result.get("elapsed"),
        "context": context or {},
    }

    return {
        "format_version": 1,
        "metadata": meta,
        "payload": payload,
    }


def restore_measurement_record(record: dict[str, Any]) -> dict[str, Any]:
    """Rebuild in-memory result dict for UI playback."""
    payload = dict(record.get("payload") or {})
    engine = payload.get("engine") or record.get("metadata", {}).get("engine")

    if np is not None:
        if engine == "rf_psd" and "power" in payload:
            payload["power"] = np.asarray(payload["power"], dtype=np.float64)
            if "offset_mhz" in payload:
                payload["offset_mhz"] = np.asarray(
                    payload["offset_mhz"], dtype=np.float64
                )
        elif engine == "bb_psd":
            if "power" in payload:
                payload["power"] = np.asarray(payload["power"], dtype=np.float64)
            if "offset_mhz" in payload:
                payload["offset_mhz"] = np.asarray(
                    payload["offset_mhz"], dtype=np.float64
                )

    return payload