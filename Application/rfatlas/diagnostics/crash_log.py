"""Persistent crash diagnostics for GUI stability."""

from __future__ import annotations

import faulthandler
import sys
import traceback
from pathlib import Path
from typing import TextIO

from rfatlas.data_paths import logs_root

_HANDLE: TextIO | None = None
_PREV_HOOK = sys.excepthook


def _log_unhandled(exc_type, exc, tb) -> None:
    if _HANDLE is not None:
        try:
            _HANDLE.write("\n--- unhandled exception ---\n")
            traceback.print_exception(exc_type, exc, tb, file=_HANDLE)
            _HANDLE.flush()
        except OSError:
            pass
    _PREV_HOOK(exc_type, exc, tb)


def enable_crash_diagnostics() -> Path:
    global _HANDLE
    log_dir = logs_root() / "Diagnostics"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "crash.log"
    if _HANDLE is not None:
        try:
            _HANDLE.close()
        except OSError:
            pass
    _HANDLE = log_path.open("a", encoding="utf-8")
    _HANDLE.write("\n--- session start ---\n")
    _HANDLE.flush()
    faulthandler.enable(file=_HANDLE, all_threads=True)
    sys.excepthook = _log_unhandled
    return log_path
