"""Full-band RF PSD schedule and non-interpolating stitch."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from rfatlas.analysis.rf_constants import RF_BIN_WIDTH_MHZ, RF_BINS, RF_SPAN_MHZ
from rfatlas.hardware.channels import ChannelPlan, channels_for_band

# Each capture is 20 MHz hardware BW with nominal ±20 MHz PSD extent (40 MHz).
HALF_SPAN_MHZ = RF_SPAN_MHZ / 2.0

# Overlapping captures are merged by per-frequency maximum (documented max-hold stitch).
MERGE_METHOD = "max_per_bin"


@dataclass(frozen=True, slots=True)
class StitchedSegment:
    band: str
    channel: int
    centre_mhz: float
    path: int
    power: np.ndarray
    offset_mhz: np.ndarray
    elapsed: float
    timestamp: float
    metadata: dict[str, Any]


@dataclass
class StitchedBandSpectrum:
    band: str
    path: int
    freq_mhz: np.ndarray
    power: np.ndarray
    coverage_mask: np.ndarray
    merge_method: str
    segments: list[StitchedSegment]
    elapsed_total: float
    timestamp: float
    limitations: str = (
        "Stitched from discrete 20 MHz proc tunings; no interpolation across "
        "regulatory gaps; amplitude not absolutely calibrated."
    )


def band_frequency_grid(plans: list[ChannelPlan]) -> np.ndarray:
    if not plans:
        return np.array([], dtype=np.float64)
    ordered = sorted(plans, key=lambda p: p.centre_mhz)
    low = ordered[0].centre_mhz - HALF_SPAN_MHZ
    high = ordered[-1].centre_mhz + HALF_SPAN_MHZ - RF_BIN_WIDTH_MHZ
    count = int(round((high - low) / RF_BIN_WIDTH_MHZ)) + 1
    return low + np.arange(count, dtype=np.float64) * RF_BIN_WIDTH_MHZ


def build_band_schedule(plans: list[ChannelPlan]) -> list[ChannelPlan]:
    """Greedy tune schedule: catalog channels overlapping by ~20 MHz steps."""
    if not plans:
        return []
    ordered = sorted(plans, key=lambda p: p.centre_mhz)
    targets: list[float] = []
    target = ordered[0].centre_mhz
    last_centre = ordered[-1].centre_mhz
    while target <= last_centre + 1e-6:
        targets.append(target)
        target += HALF_SPAN_MHZ

    schedule: list[ChannelPlan] = []
    for desired in targets:
        best = min(ordered, key=lambda p: abs(p.centre_mhz - desired))
        if not schedule or schedule[-1].key != best.key:
            schedule.append(best)
    return schedule


def build_catalog_schedules(
    catalog: list[ChannelPlan],
) -> dict[str, list[ChannelPlan]]:
    bands = ("2.4ghz", "5ghz", "6ghz")
    return {
        band: build_band_schedule(channels_for_band(catalog, band))
        for band in bands
        if channels_for_band(catalog, band)
    }


def segment_from_rf_result(result: dict) -> StitchedSegment:
    offsets = np.asarray(result["offset_mhz"], dtype=np.float64)
    power = np.asarray(result["power"], dtype=np.float64)
    if len(offsets) != RF_BINS or len(power) != RF_BINS:
        raise ValueError("RF PSD segment must contain 320 bins")
    meta = {
        key: value
        for key, value in result.items()
        if key not in {"power", "offset_mhz", "raw", "response"}
    }
    return StitchedSegment(
        band=str(result["band"]),
        channel=int(result["channel"]),
        centre_mhz=float(result["centre_mhz"]),
        path=int(result["path"]),
        power=power,
        offset_mhz=offsets,
        elapsed=float(result["elapsed"]),
        timestamp=float(result["timestamp"]),
        metadata=meta,
    )


@dataclass
class BandScanAccumulator:
    band: str
    path: int
    catalog_plans: list[ChannelPlan]
    segments: list[StitchedSegment] = field(default_factory=list)

    def add_result(self, result: dict) -> None:
        self.segments.append(segment_from_rf_result(result))

    def stitch(self) -> StitchedBandSpectrum:
        freqs = band_frequency_grid(self.catalog_plans)
        power = np.full(freqs.shape, np.nan, dtype=np.float64)
        coverage = np.zeros(freqs.shape, dtype=bool)

        for seg in self.segments:
            for offset, value in zip(seg.offset_mhz, seg.power):
                freq = seg.centre_mhz + offset
                index = int(round((freq - freqs[0]) / RF_BIN_WIDTH_MHZ))
                if index < 0 or index >= len(freqs):
                    continue
                if not coverage[index]:
                    power[index] = float(value)
                else:
                    power[index] = max(power[index], float(value))
                coverage[index] = True

        elapsed = sum(seg.elapsed for seg in self.segments)
        timestamp = self.segments[-1].timestamp if self.segments else 0.0
        return StitchedBandSpectrum(
            band=self.band,
            path=self.path,
            freq_mhz=freqs,
            power=power,
            coverage_mask=coverage,
            merge_method=MERGE_METHOD,
            segments=list(self.segments),
            elapsed_total=elapsed,
            timestamp=timestamp,
        )