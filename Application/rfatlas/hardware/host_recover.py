"""Coordinate USB reattach with the Windows launcher when RF Atlas is hosted in WSL."""

from __future__ import annotations

import os
import subprocess
from datetime import datetime
from pathlib import Path

from rfatlas.data_paths import env_value, logs_root, rfatlas_root
from rfatlas.hardware.errors import HardwareError

CMD_EXE = Path("/mnt/c/Windows/System32/cmd.exe")
POWERSHELL = Path("/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe")
WSLPATH = Path("/usr/bin/wslpath")
RECOVER_TIMEOUT_S = 120.0
WINDOWS_CWD = "/mnt/c"


def windows_launcher_active() -> bool:
    return env_value("RFATLAS_WINDOWS_LAUNCHER") == "1"


def _log_path() -> Path:
    path = logs_root() / "Diagnostics" / "recovery.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _append_log(text: str) -> None:
    try:
        with _log_path().open("a", encoding="utf-8") as handle:
            handle.write(text)
            if not text.endswith("\n"):
                handle.write("\n")
    except OSError:
        pass


def _looks_windows_path(value: str) -> bool:
    text = value.strip()
    if text.startswith("\\\\") or text.startswith("//"):
        return True
    return len(text) >= 3 and text[1] == ":" and text[2] in {"\\", "/"}


def _wslpath_windows(linux_path: str) -> str:
    if not WSLPATH.is_file():
        raise HardwareError("wslpath is not available to translate the launcher path")
    result = subprocess.run(
        [str(WSLPATH), "-a", "-w", linux_path],
        capture_output=True,
        text=True,
        check=False,
    )
    converted = (result.stdout or "").strip()
    if result.returncode != 0 or not converted:
        detail = (result.stderr or result.stdout or "wslpath failed").strip()
        raise HardwareError(f"Could not translate launcher path for Windows: {detail}")
    return converted


def resolve_launcher_exe() -> str:
    raw = env_value("RFATLAS_LAUNCHER_EXE").strip('"')
    if not raw:
        root = env_value("RFATLAS_ROOT") or str(rfatlas_root())
        raw = str(Path(root) / "Application" / "launcher" / "RFAtlas.exe")
    if _looks_windows_path(raw):
        return raw.replace("/", "\\") if not raw.startswith("\\\\") else raw
    linux = Path(raw)
    if not linux.is_file():
        linux = rfatlas_root() / "Application" / "launcher" / "RFAtlas.exe"
    if not linux.is_file():
        raise HardwareError("Windows launcher executable is not available for USB recovery")
    return _wslpath_windows(str(linux))


def recover_windows_usb() -> str:
    if not windows_launcher_active():
        return "native_linux"
    if not POWERSHELL.is_file():
        raise HardwareError("Windows PowerShell is not available for USB recovery")
    exe = resolve_launcher_exe()
    escaped = exe.replace("'", "''")
    command = f"& '{escaped}' --recover --recover-only"
    argv = [
        str(POWERSHELL),
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        command,
    ]
    cwd = WINDOWS_CWD if Path(WINDOWS_CWD).is_dir() else None
    started = datetime.now().isoformat(timespec="seconds")
    _append_log(
        f"\n--- recovery invoke {started} ---\n"
        f"launcher_exe_env={os.environ.get('RFATLAS_LAUNCHER_EXE', '')!r}\n"
        f"resolved_exe={exe!r}\n"
        f"argv={argv!r}\n"
        f"cwd={cwd!r}\n"
    )
    try:
        result = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=RECOVER_TIMEOUT_S,
            check=False,
            cwd=cwd,
        )
    except Exception as exc:
        _append_log(f"subprocess_exception={type(exc).__name__}: {exc}\n")
        raise HardwareError(f"Windows USB recovery failed: {exc}") from exc

    stdout = result.stdout or ""
    stderr = result.stderr or ""
    _append_log(
        f"exit={result.returncode}\n"
        f"stdout:\n{stdout}\n"
        f"stderr:\n{stderr}\n"
    )
    if result.returncode != 0:
        detail = (stderr or stdout).strip() or f"exit {result.returncode}"
        raise HardwareError(
            "Windows USB recovery failed: "
            + detail
            + f" (see {_log_path()})"
        )
    return (stdout or stderr).strip() or "windows_usb_recover_ok"
