"""802.11 channel plans and Australian regulatory helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True, slots=True)
class ChannelPlan:
    band: str
    number: int
    centre_mhz: float
    label: str
    verified: bool = True

    @property
    def key(self) -> tuple[str, int]:
        return (self.band, self.number)

    @property
    def display_label(self) -> str:
        if self.verified:
            return self.label
        return f"{self.label} (unverified)"


def band_from_mhz(centre_mhz: float) -> str:
    if centre_mhz < 3000:
        return "2.4ghz"
    if centre_mhz < 5900:
        return "5ghz"
    return "6ghz"


def channel_to_centre_mhz(band: str, number: int) -> float:
    band = band.lower()
    if band == "2.4ghz":
        if number == 14:
            return 2484.0
        if 1 <= number <= 13:
            return 2407.0 + 5.0 * number
        raise ValueError(f"Invalid 2.4 GHz channel {number}")

    if band == "5ghz":
        if number in range(36, 177):
            return 5000.0 + 5.0 * number
        raise ValueError(f"Invalid 5 GHz channel {number}")

    if band == "6ghz":
        if 1 <= number <= 233:
            return 5950.0 + 5.0 * number
        raise ValueError(f"Invalid 6 GHz channel {number}")

    raise ValueError(f"Unknown band {band}")


def rf_axis_limits(centre_mhz: float) -> tuple[float, float]:
    from rfatlas.analysis.rf_constants import RF_BIN_WIDTH_MHZ, RF_BINS

    half = (RF_BINS // 2) * RF_BIN_WIDTH_MHZ
    return centre_mhz - half, centre_mhz + half - RF_BIN_WIDTH_MHZ


def offsets_mhz() -> list[float]:
    from rfatlas.analysis.rf_constants import RF_BIN_WIDTH_MHZ, RF_BINS

    indices = range(RF_BINS)
    return [(index - RF_BINS // 2) * RF_BIN_WIDTH_MHZ for index in indices]


def channel_label(number: int, centre_mhz: float) -> str:
    if abs(centre_mhz - round(centre_mhz)) < 0.01:
        freq_text = f"{centre_mhz:.0f}"
    else:
        freq_text = f"{centre_mhz:.1f}".rstrip("0").rstrip(".")
    return f"Ch {number} ({freq_text} MHz)"


# Enabled wiphy channels are prefixed with '*' in ``iw list``.
_IW_ENABLED_LINE = re.compile(
    r"^\s*\*\s*(\d+(?:\.\d+)?)\s+MHz\s+\[(\d+)\](?:\s+\(.*\))?\s*$",
    re.IGNORECASE,
)


def parse_iw_list(text: str) -> list[ChannelPlan]:
    plans: list[ChannelPlan] = []
    section_disabled = False

    for line in text.splitlines():
        stripped = line.strip()
        lower = stripped.lower()

        if lower.startswith("band ") and ":" in lower:
            section_disabled = False
            continue
        if "disabled" in lower and "mhz" not in lower:
            section_disabled = True
            continue
        if "(disabled)" in lower:
            continue

        match = _IW_ENABLED_LINE.match(stripped)
        if not match or section_disabled:
            continue

        centre = float(match.group(1))
        number = int(match.group(2))
        band = band_from_mhz(centre)
        plans.append(
            ChannelPlan(
                band,
                number,
                centre,
                channel_label(number, centre),
                verified=True,
            )
        )

    unique: dict[tuple[str, int], ChannelPlan] = {}
    for plan in plans:
        unique[plan.key] = plan

    return sorted(unique.values(), key=lambda item: (item.band, item.centre_mhz))


def channels_for_band(plans: Iterable[ChannelPlan], band: str) -> list[ChannelPlan]:
    band = band.lower()
    return [plan for plan in plans if plan.band == band]


def find_plan(
    plans: Iterable[ChannelPlan], band: str, number: int
) -> ChannelPlan | None:
    target = (band.lower(), number)
    for plan in plans:
        if plan.key == target:
            return plan
    return None


def iw_catalog_has_band(plans: Iterable[ChannelPlan], band: str) -> bool:
    band = band.lower()
    return any(plan.band == band for plan in plans)


def merge_channel_catalogs(
    iw_plans: list[ChannelPlan],
    driver_plans: list[ChannelPlan],
) -> list[ChannelPlan]:
    """Intersect wiphy and driver chplan entries (band+channel); prefer iw centre labels."""
    if not driver_plans and not iw_plans:
        return []

    driver_by_key = {plan.key: plan for plan in driver_plans}
    iw_by_key = {plan.key: plan for plan in iw_plans}

    if driver_plans and iw_plans:
        merged: list[ChannelPlan] = []
        for key in sorted(driver_by_key.keys() & iw_by_key.keys()):
            driver_entry = driver_by_key[key]
            iw_entry = iw_by_key[key]
            centre = iw_entry.centre_mhz
            merged.append(
                ChannelPlan(
                    driver_entry.band,
                    driver_entry.number,
                    centre,
                    channel_label(driver_entry.number, centre),
                    verified=True,
                )
            )
    elif driver_plans:
        merged = [
            ChannelPlan(
                plan.band,
                plan.number,
                plan.centre_mhz,
                plan.label,
                verified=False,
            )
            for plan in driver_plans
        ]
    else:
        merged = list(iw_plans)

    if driver_plans and iw_plans and not iw_catalog_has_band(iw_plans, "6ghz"):
        for plan in driver_plans:
            if plan.band != "6ghz" or plan.key in {item.key for item in merged}:
                continue
            merged.append(
                ChannelPlan(
                    plan.band,
                    plan.number,
                    plan.centre_mhz,
                    plan.label,
                    verified=False,
                )
            )

    return sorted(merged, key=lambda item: (item.band, item.centre_mhz))


def catalog_entries_for_channel(
    catalog: Iterable[ChannelPlan], channel: int
) -> list[ChannelPlan]:
    return [plan for plan in catalog if plan.number == channel]


def needs_proc_tune(
    proc_channel: int,
    proc_bandwidth: int,
    target: ChannelPlan,
    *,
    confirmed_band: str | None,
) -> bool:
    """True when proc must be written (never skip on channel number alone)."""
    if confirmed_band is None:
        return True
    if confirmed_band.lower() != target.band.lower():
        return True
    if proc_channel != target.number:
        return True
    if proc_bandwidth != 0:
        return True
    return False