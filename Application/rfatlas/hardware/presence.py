"""Detect whether the RTL8852CU interface is currently usable."""

from __future__ import annotations

from pathlib import Path

PROC_ROOT = Path("/proc/net/rtl8852cu")


def list_interfaces() -> list[str]:
    if not PROC_ROOT.is_dir():
        return []
    names = []
    for entry in PROC_ROOT.iterdir():
        if entry.is_dir() and (entry / "odm" / "phl_cmd").exists() and (entry / "chan").exists():
            names.append(entry.name)
    return sorted(names)


def interface_ready(name: str | None) -> bool:
    if not name:
        return False
    root = PROC_ROOT / name
    return root.is_dir() and (root / "odm" / "phl_cmd").exists() and (root / "chan").exists()


def hardware_present() -> bool:
    return len(list_interfaces()) == 1
