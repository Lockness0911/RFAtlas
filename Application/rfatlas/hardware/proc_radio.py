"""Native Realtek /proc channel control for RTL8852CU."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from rfatlas.hardware.channels import (
    ChannelPlan,
    band_from_mhz,
    find_plan,
)
from rfatlas.hardware.errors import ChannelSwitchError, HardwareError
from rfatlas.hardware.privilege import privileged_argv
from rfatlas.hardware.subprocess_util import DEFAULT_PROC_TIMEOUT_S, run_subprocess

DEFAULT_BANDWIDTH = 0  # CHANNEL_WIDTH_20
DEFAULT_OFFSET = 0

_DRIVER_BAND = {
    "2.4ghz": 0,
    "5ghz": 1,
    "6ghz": 2,
}

_PROC_CHAN_LINE = re.compile(
    r"ch=(\d+),\s*ch_offset=(\d+),\s*bw=(\d+)",
    re.IGNORECASE,
)
_PROC_PHL_LINE = re.compile(
    r"PHL rlink\s+\d+\s+ch=(\d+)",
    re.IGNORECASE,
)
_CHPLAN_ROW = re.compile(r"^\s*(\d+)\s+(\d+)\s+")
_CHPLAN_ALPHA = re.compile(r"^alpha2:([A-Z]{2})", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class ProcChanState:
    channel: int
    offset: int
    bandwidth: int
    phl_channel: int


@dataclass(frozen=True, slots=True)
class ResolvedHwChannel:
    """Hardware channel from proc readback plus catalog resolution."""

    plan: ChannelPlan
    proc: ProcChanState
    band_inferred: bool


def proc_root(interface: str) -> Path:
    return Path("/proc/net/rtl8852cu") / interface


def proc_chan_path(interface: str) -> Path:
    path = proc_root(interface) / "chan"
    if not path.exists():
        raise HardwareError(f"Driver channel proc missing: {path}")
    return path


def proc_chan_plan_path(interface: str) -> Path:
    path = proc_root(interface) / "chan_plan"
    if not path.exists():
        raise HardwareError(f"Driver channel plan proc missing: {path}")
    return path


def driver_band_index(band: str) -> int:
    try:
        return _DRIVER_BAND[band.lower()]
    except KeyError as exc:
        raise ValueError(f"Unknown band {band}") from exc


def format_proc_tune_line(
    band: str,
    channel: int,
    *,
    offset: int = DEFAULT_OFFSET,
    bandwidth: int = DEFAULT_BANDWIDTH,
) -> str:
    """Exact bytes written to /proc/.../chan (matches manual ``echo "b ch off bw"``)."""
    return f"{driver_band_index(band)} {channel} {offset} {bandwidth}\n"


def parse_proc_chan(text: str) -> ProcChanState:
    ch_match = _PROC_CHAN_LINE.search(text)
    if not ch_match:
        raise HardwareError("Could not parse operational channel from proc chan")

    phl_match = _PROC_PHL_LINE.search(text)
    if not phl_match:
        raise HardwareError("Could not parse PHL rlink channel from proc chan")

    return ProcChanState(
        channel=int(ch_match.group(1)),
        offset=int(ch_match.group(2)),
        bandwidth=int(ch_match.group(3)),
        phl_channel=int(phl_match.group(1)),
    )


def parse_driver_chan_plan(text: str) -> list[ChannelPlan]:
    """Parse dump_chinfos lines from /proc/.../chan_plan (freq disambiguates band)."""
    plans: list[ChannelPlan] = []
    in_table = False

    for line in text.splitlines():
        if line.strip().startswith("ch ") and "freq" in line:
            in_table = True
            continue
        if line.strip().startswith("total ch number:"):
            break
        if not in_table:
            continue

        match = _CHPLAN_ROW.match(line)
        if not match:
            continue

        number = int(match.group(1))
        centre = float(match.group(2))
        band = band_from_mhz(centre)
        label = f"Ch {number} ({centre:.0f} MHz)"
        plans.append(ChannelPlan(band, number, centre, label, verified=True))

    if not plans:
        raise HardwareError("No enabled channels in driver chan_plan")

    unique: dict[tuple[str, int], ChannelPlan] = {}
    for plan in plans:
        unique[plan.key] = plan
    return sorted(unique.values(), key=lambda item: (item.band, item.centre_mhz))


def driver_regulatory_alpha2(text: str) -> str | None:
    match = _CHPLAN_ALPHA.search(text)
    return match.group(1) if match else None


def _read_proc_file(path: Path) -> str:
    result = run_subprocess(
        privileged_argv("cat", str(path)),
        timeout=DEFAULT_PROC_TIMEOUT_S,
        check=True,
    )
    return result.stdout


def _write_proc_file(path: Path, payload: str) -> None:
    try:
        run_subprocess(
            privileged_argv("tee", str(path)),
            input_text=payload,
            timeout=DEFAULT_PROC_TIMEOUT_S,
            check=True,
        )
    except HardwareError as exc:
        raise ChannelSwitchError(
            f"Could not write {path}",
            stderr=str(exc),
            command=f"tee {path}",
        ) from exc


def read_proc_chan_state(interface: str) -> ProcChanState:
    return parse_proc_chan(_read_proc_file(proc_chan_path(interface)))


def write_proc_channel(
    interface: str,
    band: str,
    channel: int,
    *,
    offset: int = DEFAULT_OFFSET,
    bandwidth: int = DEFAULT_BANDWIDTH,
) -> str:
    line = format_proc_tune_line(
        band, channel, offset=offset, bandwidth=bandwidth
    )
    _write_proc_file(proc_chan_path(interface), line)
    return line.strip()


def _plan_for_catalog_entry(
    state: ProcChanState, entry: ChannelPlan
) -> ChannelPlan:
    return ChannelPlan(
        entry.band,
        entry.number,
        entry.centre_mhz,
        entry.label,
        verified=entry.verified,
    )


def resolve_hw_channel(
    state: ProcChanState,
    *,
    catalog: list[ChannelPlan] | None = None,
    confirmed_band: str | None = None,
) -> ResolvedHwChannel:
    """Resolve band+channel from proc + catalog. Band is inferred unless unique."""
    if catalog:
        matches = [p for p in catalog if p.number == state.channel]
        if not matches:
            raise HardwareError(
                f"Proc channel {state.channel} is not in the driver catalog"
            )
        if len(matches) == 1:
            return ResolvedHwChannel(
                plan=_plan_for_catalog_entry(state, matches[0]),
                proc=state,
                band_inferred=False,
            )

        if confirmed_band:
            confirmed = [
                p for p in matches if p.band == confirmed_band.lower()
            ]
            if len(confirmed) == 1:
                return ResolvedHwChannel(
                    plan=_plan_for_catalog_entry(state, confirmed[0]),
                    proc=state,
                    band_inferred=True,
                )

        bands = ", ".join(sorted({p.band for p in matches}))
        raise HardwareError(
            f"Proc channel {state.channel} is ambiguous across bands: {bands}"
        )

    raise HardwareError(
        "Cannot resolve hardware band without channel catalog"
    )


def read_resolved_hw_channel(
    interface: str,
    *,
    catalog: list[ChannelPlan] | None = None,
    confirmed_band: str | None = None,
) -> ResolvedHwChannel:
    state = read_proc_chan_state(interface)
    return resolve_hw_channel(
        state, catalog=catalog, confirmed_band=confirmed_band
    )


def verify_proc_tune(
    interface: str,
    plan: ChannelPlan,
    *,
    bandwidth: int = DEFAULT_BANDWIDTH,
    offset: int = DEFAULT_OFFSET,
) -> ProcChanState:
    state = read_proc_chan_state(interface)
    if state.channel != plan.number:
        raise ChannelSwitchError(
            "Operational channel mismatch after proc tune",
            stderr=(
                f"requested ch {plan.number}, read ch={state.channel}"
            ),
            requested=plan,
        )
    if state.phl_channel != plan.number:
        raise ChannelSwitchError(
            "PHL rlink channel mismatch after proc tune",
            stderr=(
                f"requested ch {plan.number}, PHL ch={state.phl_channel}"
            ),
            requested=plan,
        )
    if state.bandwidth != bandwidth:
        raise ChannelSwitchError(
            "Bandwidth mismatch after proc tune",
            stderr=(
                f"requested bw {bandwidth}, read bw={state.bandwidth}"
            ),
            requested=plan,
        )
    if state.offset != offset:
        raise ChannelSwitchError(
            "Channel offset mismatch after proc tune",
            stderr=(
                f"requested offset {offset}, read offset={state.offset}"
            ),
            requested=plan,
        )
    return state


def read_driver_channel_catalog(interface: str) -> list[ChannelPlan]:
    return parse_driver_chan_plan(_read_proc_file(proc_chan_plan_path(interface)))


def set_native_channel(
    interface: str,
    plan: ChannelPlan,
    catalog: list[ChannelPlan] | None = None,
) -> ResolvedHwChannel:
    if catalog and find_plan(catalog, plan.band, plan.number) is None:
        raise ChannelSwitchError(
            f"Channel {plan.label} is not in the permitted catalog",
            requested=plan,
        )

    cmd_line = write_proc_channel(
        interface,
        plan.band,
        plan.number,
        offset=DEFAULT_OFFSET,
        bandwidth=DEFAULT_BANDWIDTH,
    )
    verify_proc_tune(interface, plan)
    resolved = read_resolved_hw_channel(
        interface, catalog=catalog, confirmed_band=plan.band
    )
    if resolved.plan.key != plan.key:
        raise ChannelSwitchError(
            "Catalog readback does not match requested band/channel after proc tune",
            stderr=(
                f"command={cmd_line!r}, requested={plan.key}, "
                f"resolved={resolved.plan.key}"
            ),
            requested=plan,
            verified=resolved.plan,
        )
    return resolved


def read_native_channel(
    interface: str,
    *,
    confirmed_band: str | None = None,
    catalog: list[ChannelPlan] | None = None,
) -> ChannelPlan:
    return read_resolved_hw_channel(
        interface, catalog=catalog, confirmed_band=confirmed_band
    ).plan