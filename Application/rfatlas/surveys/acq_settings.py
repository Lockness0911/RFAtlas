"""Persist last-used survey acquisition settings."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from rfatlas.data_paths import settings_root


def settings_path() -> Path:
    return settings_root() / "acquisition_settings.json"


def load_acquisition_settings() -> dict[str, Any]:
    path = settings_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_acquisition_settings(data: dict[str, Any]) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
