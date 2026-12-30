"""Shared subprocess helpers with timeouts."""

from __future__ import annotations

import subprocess
from typing import Sequence

from rfatlas.hardware.errors import HardwareError

DEFAULT_PROC_TIMEOUT_S = 30
DEFAULT_PSD_TIMEOUT_S = 180


def run_subprocess(
    command: Sequence[str],
    *,
    timeout: float = DEFAULT_PROC_TIMEOUT_S,
    input_text: str | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            list(command),
            capture_output=True,
            text=True,
            timeout=timeout,
            input=input_text,
            check=check,
        )
    except subprocess.TimeoutExpired as exc:
        raise HardwareError(
            f"Command timed out after {timeout}s: {' '.join(command)}"
        ) from exc
    except subprocess.CalledProcessError as exc:
        if check:
            detail = exc.stderr.strip() or exc.stdout.strip() or str(exc)
            raise HardwareError(detail) from exc
        return exc  # type: ignore[return-value]