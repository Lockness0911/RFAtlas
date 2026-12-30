"""JSON-safe conversion for connection-diagnostic RF and environmental payloads."""

from __future__ import annotations

import math
from typing import Any

try:
    import numpy as np
except ImportError:  # pragma: no cover
    np = None  # type: ignore[assignment]

from rfatlas.sessions.serialize import _json_value


def _nonfinite_to_none(value: float) -> float | None:
    if math.isnan(value) or math.isinf(value):
        return None
    return value


def json_safe(value: Any) -> Any:
    """Convert NumPy arrays and scalars without truncating measurement bins."""
    if np is not None:
        if isinstance(value, np.ndarray):
            return json_safe(value.tolist())
        if isinstance(value, np.generic):
            return json_safe(value.item())
    if isinstance(value, float):
        return _nonfinite_to_none(value)
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    if isinstance(value, (str, int, bool)) or value is None:
        return value
    return _json_value(value)


def array_metadata(value: Any) -> dict[str, Any]:
    if np is None or not isinstance(value, np.ndarray):
        return {}
    nonfinite = 0
    if value.size and np.issubdtype(value.dtype, np.number):
        nonfinite = int(np.size(value) - np.count_nonzero(np.isfinite(value)))
    return {
        "shape": [int(dim) for dim in value.shape],
        "dtype": str(value.dtype),
        "nonfinite": nonfinite,
    }


def prepare_payload(payload: dict[str, Any] | None) -> dict[str, Any]:
    original = dict(payload or {})
    stored = json_safe(original)
    arrays = {}
    for key in ("power", "offset_mhz", "bins_mhz"):
        meta = array_metadata(original.get(key))
        if meta:
            arrays[key] = meta
    if arrays:
        stored["array_metadata"] = arrays
        if "power" in arrays:
            stored["power_shape"] = arrays["power"]["shape"]
            stored["power_dtype"] = arrays["power"]["dtype"]
            stored["power_nonfinite"] = arrays["power"]["nonfinite"]
    return stored
