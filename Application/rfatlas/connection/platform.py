"""Platform detection for connection diagnostics."""

from __future__ import annotations

import os
from pathlib import Path


def is_wsl() -> bool:
    try:
        text = Path("/proc/version").read_text(encoding="utf-8", errors="ignore").lower()
    except OSError:
        return False
    return "microsoft" in text or "wsl" in text


def windows_interop_available() -> bool:
    candidates = (
        Path("/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"),
        Path("/mnt/c/Windows/System32/netsh.exe"),
    )
    return any(path.is_file() for path in candidates)


def powershell_exe() -> str | None:
    path = Path("/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe")
    if path.is_file():
        return str(path)
    if os.name == "nt":
        native = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        if native.is_file():
            return str(native)
        return "powershell.exe"
    return None


def preferred_platform() -> str:
    forced = os.environ.get("RFATLAS_CONNECTION_PLATFORM", "").strip().lower()
    if forced in {"windows", "linux", "mock"}:
        return forced
    if is_wsl() and windows_interop_available():
        return "windows"
    return "linux"
