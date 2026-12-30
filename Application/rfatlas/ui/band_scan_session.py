"""UI-agnostic full-band / tri-band scan stepping."""

from __future__ import annotations

from dataclasses import dataclass, field

from rfatlas.analysis.band_scan import (
    BandScanAccumulator,
    build_band_schedule,
    build_catalog_schedules,
)
from rfatlas.hardware.channels import ChannelPlan, channels_for_band


@dataclass
class BandScanSession:
    active: bool = False
    continuous: bool = False
    scan_mode: str = "full_band"
    steps: list[tuple[str, ChannelPlan]] = field(default_factory=list)
    index: int = 0
    accumulators: dict[str, BandScanAccumulator] = field(default_factory=dict)
    cycle: int = 0
    path: int = 0
    stop_requested: bool = False

    def begin(
        self,
        *,
        catalog: list[ChannelPlan],
        scan_mode: str,
        band: str,
        path: int,
        continuous: bool,
    ) -> None:
        self.active = True
        self.continuous = continuous
        self.scan_mode = scan_mode
        self.path = path
        self.stop_requested = False
        self.cycle = 0
        self.steps = build_steps(catalog, scan_mode, band)
        self.reset_cycle()

    def reset_cycle(self) -> None:
        self.index = 0
        self.accumulators = {}
        for band, _plan in self.steps:
            if band not in self.accumulators:
                band_plans = [p for b, p in self.steps if b == band]
                unique = {p.key: p for p in band_plans}
                self.accumulators[band] = BandScanAccumulator(
                    band,
                    self.path,
                    sorted(unique.values(), key=lambda x: x.centre_mhz),
                )

    def current_step(self) -> tuple[str, ChannelPlan] | None:
        if self.index >= len(self.steps):
            return None
        return self.steps[self.index]

    def advance(self) -> bool:
        self.index += 1
        return self.index < len(self.steps)

    def cycle_complete(self) -> bool:
        return self.index >= len(self.steps)

    def request_stop(self) -> None:
        self.stop_requested = True

    def finish(self) -> None:
        self.active = False
        self.continuous = False
        self.stop_requested = False

    def should_continue(self) -> bool:
        return self.continuous and not self.stop_requested


def build_steps(
    catalog: list[ChannelPlan],
    scan_mode: str,
    band: str,
) -> list[tuple[str, ChannelPlan]]:
    if scan_mode == "full_band":
        schedule = build_band_schedule(channels_for_band(catalog, band))
        return [(band, plan) for plan in schedule]

    if scan_mode == "all_bands":
        schedules = build_catalog_schedules(catalog)
        steps: list[tuple[str, ChannelPlan]] = []
        from rfatlas.hardware.compatibility import supported_bands

        for band_name in supported_bands():
            for plan in schedules.get(band_name, []):
                steps.append((band_name, plan))
        return steps

    return []