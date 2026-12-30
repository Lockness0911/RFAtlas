"""Filesystem layout for RF Atlas floor plan data."""

from __future__ import annotations

from pathlib import Path

from rfatlas.data_paths import user_data_root

FORMAT_VERSION = 1


def floorplans_root() -> Path:
    return user_data_root() / "FloorPlans"


def ensure_floorplans_root() -> Path:
    root = floorplans_root()
    root.mkdir(parents=True, exist_ok=True)
    return root


def plan_dir(plan_id: str) -> Path:
    return ensure_floorplans_root() / plan_id


def plan_json_path(plan_id: str) -> Path:
    return plan_dir(plan_id) / "plan.json"


def plan_assets_dir(plan_id: str) -> Path:
    return plan_dir(plan_id) / "assets"