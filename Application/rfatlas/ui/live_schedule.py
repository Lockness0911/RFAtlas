"""Live acquisition scheduling helpers (unit-testable)."""

from __future__ import annotations

from rfatlas.hardware.channels import ChannelPlan


def resolve_live_path(
    fixed_path: int,
    alternate: bool,
    last_alternate_path: int | None,
) -> int:
    if not alternate:
        return fixed_path
    if last_alternate_path is None:
        return fixed_path
    return 1 - last_alternate_path


def consume_pending_path(
    live_path: int, pending_path: int | None
) -> tuple[int, int | None]:
    if pending_path is None:
        return live_path, None
    return pending_path, None


def consume_pending_channel(
    current: ChannelPlan,
    pending: ChannelPlan | None,
) -> tuple[ChannelPlan, ChannelPlan | None]:
    if pending is None:
        return current, None
    return pending, None


def live_rf_control_enabled(
    *,
    worker_busy: bool,
    live_running: bool,
    band_scan_running: bool = False,
) -> dict[str, bool]:
    """Which RF live controls stay interactive while acquisition runs."""
    streaming = live_running or band_scan_running
    return {
        "band": (not worker_busy) or streaming,
        "channel": ((not worker_busy) or live_running) and not band_scan_running,
        "path": (not worker_busy) or streaming,
        "alternate": streaming or (not worker_busy),
        "stop_live": streaming,
    }