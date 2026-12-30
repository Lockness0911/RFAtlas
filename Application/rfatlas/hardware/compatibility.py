"""Phase037 USB compatibility table and adapter band presentation."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from rfatlas.data_paths import rfatlas_root

BAND_LABELS = {
    "2.4ghz": "2.4 GHz",
    "5ghz": "5 GHz",
    "6ghz": "6 GHz",
}
DEFAULT_BANDS = ("2.4ghz", "5ghz", "6ghz")


def compatibility_table_path() -> Path:
    return rfatlas_root() / "Application" / "launcher" / "hardware_compatibility.json"


def load_adapters() -> list[dict]:
    path = compatibility_table_path()
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return list(data.get("adapters") or [])


def _normalize_vid_pid(vid: str, pid: str) -> str:
    return f"{vid.strip().lower()}:{pid.strip().lower()}"


def detect_attached_vid_pid() -> str | None:
    try:
        result = subprocess.run(
            ["lsusb"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = (result.stdout or "").lower()
    matches = []
    for row in load_adapters():
        vid_pid = _normalize_vid_pid(str(row.get("vid", "")), str(row.get("pid", "")))
        if vid_pid != ":" and vid_pid in text:
            matches.append(vid_pid)
    if len(matches) == 1:
        return matches[0]
    return matches[0] if len(matches) == 1 else (matches[0] if matches else None)


def adapter_record(vid_pid: str | None = None) -> dict | None:
    want = (vid_pid or detect_attached_vid_pid() or "").strip().lower()
    if not want:
        return None
    for row in load_adapters():
        if _normalize_vid_pid(str(row.get("vid", "")), str(row.get("pid", ""))) == want:
            return row
    return None


def supported_bands(vid_pid: str | None = None) -> list[str]:
    row = adapter_record(vid_pid)
    if row is None:
        return list(DEFAULT_BANDS)
    bands = [str(band).strip().lower() for band in (row.get("supported_bands") or [])]
    allowed = [band for band in DEFAULT_BANDS if band in bands]
    return allowed or list(DEFAULT_BANDS)


def band_label(band: str) -> str:
    return BAND_LABELS.get(band, band)
