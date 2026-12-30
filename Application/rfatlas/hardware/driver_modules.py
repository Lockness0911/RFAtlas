"""RF Atlas RTL8852CU module paths and active driver selection."""

from __future__ import annotations

import os
from pathlib import Path

from rfatlas.data_paths import env_value, rfatlas_root

RFATLAS_ROOT = rfatlas_root()

BASELINE_KO = RFATLAS_ROOT / "Builds" / "Baseline" / "8852cu.ko"
PHASE037_KO = RFATLAS_ROOT / "Builds" / "Phase037" / "8852cu.ko"
PHASE038_KO = RFATLAS_ROOT / "Builds" / "Phase038" / "8852cu.ko"
ACTIVE_SELECTOR = RFATLAS_ROOT / "Builds" / "DRIVER_ACTIVE"

_PROFILES = {
    "baseline": BASELINE_KO,
    "phase037": PHASE037_KO,
    "phase038": PHASE038_KO,
}


def active_profile() -> str:
    profile = env_value("RFATLAS_DRIVER_PROFILE")
    if profile:
        return profile.lower()
    if ACTIVE_SELECTOR.is_file():
        return ACTIVE_SELECTOR.read_text(encoding="utf-8").strip().lower()
    if PHASE037_KO.is_file() and not BASELINE_KO.is_file():
        return "phase037"
    return "baseline"


def active_module_path() -> Path:
    override = env_value("RFATLAS_DRIVER_KO")
    if override:
        return Path(override).expanduser().resolve()
    profile = active_profile()
    path = _PROFILES.get(profile, BASELINE_KO)
    if path.is_file():
        return path
    if profile != "baseline" and BASELINE_KO.is_file():
        return BASELINE_KO
    return path


def set_active_profile(profile: str) -> Path:
    key = profile.strip().lower()
    if key not in _PROFILES:
        raise ValueError(f"Unknown driver profile: {profile}")
    target = _PROFILES[key]
    if not target.is_file():
        raise FileNotFoundError(f"Module missing: {target}")
    ACTIVE_SELECTOR.parent.mkdir(parents=True, exist_ok=True)
    ACTIVE_SELECTOR.write_text(f"{key}\n", encoding="utf-8")
    return target