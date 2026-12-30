"""Persistent logic analyser session logs."""

from __future__ import annotations

import time
from pathlib import Path

class LaSessionLog:

    def __init__(
        self,
        *,
        log_subdir: str = "LA_Sessions",
        file_prefix: str = "la_session",
        log_root: Path | None = None,
    ):
        if log_root is None:
            from rfatlas.data_paths import logs_root

            root = logs_root() / log_subdir
        else:
            root = log_root
        root.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        self.path = root / f"{file_prefix}_{stamp}.log"
        self._fh = self.path.open("w", encoding="utf-8")
        self.log_line(f"session_start ts={time.time():.3f}")

    def log_line(self, message: str) -> None:
        self._fh.write(message.rstrip() + "\n")
        self._fh.flush()

    def log_block(self, label: str, text: str) -> None:
        self.log_line(f"--- {label} ---")
        self.log_line(text if text else "(empty)")
        self.log_line(f"--- end {label} ---")

    def close(self) -> None:
        if not self._fh.closed:
            self.log_line("session_end")
            self._fh.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is not None:
            self.log_line(f"session_error={exc_type.__name__}: {exc}")
        self.close()