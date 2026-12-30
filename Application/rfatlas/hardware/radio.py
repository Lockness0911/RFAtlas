"""Regulatory checks and native Realtek proc channel control."""

from __future__ import annotations

import re
from dataclasses import dataclass

from rfatlas.hardware.channels import (
    ChannelPlan,
    channel_to_centre_mhz,
    merge_channel_catalogs,
    needs_proc_tune,
    parse_iw_list,
)
from rfatlas.hardware.errors import ChannelSwitchError, HardwareError
from rfatlas.hardware.proc_radio import (
    DEFAULT_BANDWIDTH,
    ResolvedHwChannel,
    _read_proc_file,
    driver_regulatory_alpha2,
    parse_driver_chan_plan,
    proc_chan_plan_path,
    read_proc_chan_state,
    read_resolved_hw_channel,
    set_native_channel,
)
from rfatlas.hardware.subprocess_util import DEFAULT_PROC_TIMEOUT_S, run_subprocess


@dataclass
class InterfaceState:
    plan: ChannelPlan
    iftype: str
    proc_bandwidth: int | None = None
    proc_offset: int | None = None
    band_inferred: bool = False


def _run_iw(*args: str) -> str:
    from rfatlas.hardware.privilege import privileged_argv

    command = privileged_argv("iw", *args)
    result = run_subprocess(command, timeout=DEFAULT_PROC_TIMEOUT_S, check=True)
    return result.stdout


_TYPE_LINE = re.compile(r"type\s+(\S+)", re.IGNORECASE)


def discover_channels(interface: str) -> list[ChannelPlan]:
    driver_plans: list[ChannelPlan] = []
    iw_plans: list[ChannelPlan] = []

    try:
        driver_text = _read_proc_file(proc_chan_plan_path(interface))
        driver_plans = parse_driver_chan_plan(driver_text)
        alpha2 = driver_regulatory_alpha2(driver_text)
        if alpha2 and alpha2 != "AU":
            raise HardwareError(
                f"Driver chan_plan reports alpha2 {alpha2}, expected AU"
            )
    except HardwareError:
        driver_plans = []

    try:
        iw_plans = parse_iw_list(_run_iw("list"))
    except HardwareError:
        iw_plans = []

    catalog = merge_channel_catalogs(iw_plans, driver_plans)
    if not catalog:
        raise HardwareError(
            "No permitted channels from iw list or driver chan_plan"
        )
    return catalog


def verify_regulatory_au() -> None:
    regulatory = _run_iw("reg", "get")
    if "country AU:" not in regulatory:
        raise HardwareError("Australian regulatory configuration missing")


def ensure_regulatory_au() -> None:
    try:
        verify_regulatory_au()
        return
    except HardwareError:
        pass
    from rfatlas.hardware.privilege import privileged_argv

    result = run_subprocess(
        privileged_argv("regulatory-au"),
        timeout=20,
        check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise HardwareError(detail or "Australian regulatory configuration missing")
    verify_regulatory_au()


def read_interface_state(
    interface: str,
    *,
    catalog: list[ChannelPlan] | None = None,
    confirmed_band: str | None = None,
) -> InterfaceState:
    info = _run_iw("dev", interface, "info")
    type_match = _TYPE_LINE.search(info)
    iftype = type_match.group(1).lower() if type_match else "unknown"

    resolved = read_resolved_hw_channel(
        interface,
        catalog=catalog,
        confirmed_band=confirmed_band,
    )

    return InterfaceState(
        plan=resolved.plan,
        iftype=iftype,
        proc_bandwidth=resolved.proc.bandwidth,
        proc_offset=resolved.proc.offset,
        band_inferred=resolved.band_inferred,
    )


def read_hardware_channel(
    interface: str,
    *,
    catalog: list[ChannelPlan] | None = None,
    confirmed_band: str | None = None,
) -> ResolvedHwChannel:
    """Independent proc+catalog readback (band inferred unless uniquely resolved)."""
    return read_resolved_hw_channel(
        interface, catalog=catalog, confirmed_band=confirmed_band
    )


def read_interface_channel(
    interface: str,
    *,
    catalog: list[ChannelPlan] | None = None,
    confirmed_band: str | None = None,
) -> ChannelPlan:
    return read_interface_state(
        interface, catalog=catalog, confirmed_band=confirmed_band
    ).plan


def set_interface_channel(
    interface: str,
    plan: ChannelPlan,
    *,
    catalog: list[ChannelPlan] | None = None,
    confirmed_band: str | None = None,
    width_mhz: int = 20,
) -> ResolvedHwChannel:
    if width_mhz != 20:
        raise ChannelSwitchError(
            f"Only 20 MHz tuning is supported (requested {width_mhz} MHz)",
            requested=plan,
        )

    verify_regulatory_au()

    proc = read_proc_chan_state(interface)
    if not needs_proc_tune(
        proc.channel,
        proc.bandwidth,
        plan,
        confirmed_band=confirmed_band,
    ):
        try:
            return read_resolved_hw_channel(
                interface,
                catalog=catalog,
                confirmed_band=plan.band,
            )
        except HardwareError:
            pass

    try:
        return set_native_channel(interface, plan, catalog=catalog)
    except ChannelSwitchError:
        raise
    except HardwareError as exc:
        verified = None
        try:
            verified = read_resolved_hw_channel(
                interface, catalog=catalog, confirmed_band=confirmed_band
            ).plan
        except HardwareError:
            pass
        raise ChannelSwitchError(
            f"Failed to tune adapter to {plan.display_label}",
            stderr=str(exc),
            requested=plan,
            verified=verified,
        ) from exc


def plan_from_key(band: str, number: int, *, verified: bool = True) -> ChannelPlan:
    centre = channel_to_centre_mhz(band, number)
    from rfatlas.hardware.channels import channel_label

    return ChannelPlan(band, number, centre, channel_label(number, centre), verified=verified)