"""History for stitched full-band / tri-band scan cycles."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np

from rfatlas.analysis.band_scan import StitchedBandSpectrum
from rfatlas.analysis.rf_constants import (
    DEFAULT_HISTORY_LIMIT,
    RF_BIN_WIDTH_MHZ,
    WATERFALL_ROWS,
)
from rfatlas.analysis.spectrum import relative_power, suppress_dc


@dataclass(frozen=True, slots=True)
class BandScanKey:
    scan_mode: str
    band: str
    path: int


@dataclass
class BandDisplayState:
    freq_mhz: np.ndarray
    latest_power: np.ndarray | None
    peak: np.ndarray | None
    average: np.ndarray | None
    waterfall: np.ndarray
    coverage_mask: np.ndarray | None
    cycle_count: int


class BandScanHistoryStore:
    def __init__(
        self,
        max_cycles: int = DEFAULT_HISTORY_LIMIT,
        waterfall_rows: int = WATERFALL_ROWS,
    ):
        self.max_cycles = max_cycles
        self.waterfall_rows = waterfall_rows
        self._cycles: dict[BandScanKey, deque[StitchedBandSpectrum]] = {}

    def _bucket(self, key: BandScanKey) -> deque[StitchedBandSpectrum]:
        if key not in self._cycles:
            self._cycles[key] = deque(maxlen=self.max_cycles)
        return self._cycles[key]

    def append(self, spectrum: StitchedBandSpectrum, *, scan_mode: str) -> BandScanKey:
        key = BandScanKey(scan_mode, spectrum.band, spectrum.path)
        self._bucket(key).append(spectrum)
        return key

    def clear(self, key: BandScanKey) -> None:
        if key in self._cycles:
            self._cycles[key].clear()

    def count(self, key: BandScanKey) -> int:
        return len(self._cycles.get(key, ()))

    def reprocess(
        self,
        key: BandScanKey,
        *,
        suppress_centre: bool,
        relative: bool,
    ) -> BandDisplayState:
        bucket = self._cycles.get(key)
        if not bucket:
            empty = np.array([], dtype=np.float64)
            empty_wf = np.zeros((self.waterfall_rows, 0), dtype=np.float64)
            return BandDisplayState(
                freq_mhz=empty,
                latest_power=None,
                peak=None,
                average=None,
                waterfall=empty_wf,
                coverage_mask=None,
                cycle_count=0,
            )

        freqs = bucket[-1].freq_mhz
        width = len(freqs)
        empty_wf = np.full((self.waterfall_rows, width), np.nan, dtype=np.float64)

        rows = [
            self._transform_cycle(cycle, suppress_centre, relative)
            for cycle in bucket
        ]
        latest = rows[-1]
        peak = rows[0].copy()
        average = rows[0].copy()
        for row in rows[1:]:
            valid = ~(np.isnan(row) | np.isnan(peak))
            peak[valid] = np.maximum(peak[valid], row[valid])
            valid = ~(np.isnan(row) | np.isnan(average))
            average[valid] = 0.8 * average[valid] + 0.2 * row[valid]

        tail = rows[-self.waterfall_rows :]
        waterfall = empty_wf.copy()
        start = self.waterfall_rows - len(tail)
        for index, row in enumerate(tail):
            waterfall[start + index] = row

        return BandDisplayState(
            freq_mhz=freqs,
            latest_power=latest,
            peak=peak,
            average=average,
            waterfall=waterfall,
            coverage_mask=bucket[-1].coverage_mask,
            cycle_count=len(bucket),
        )

    def reprocess_with_live_spectrum(
        self,
        key: BandScanKey,
        live: StitchedBandSpectrum | None,
        *,
        suppress_centre: bool,
        relative: bool,
        fallback: StitchedBandSpectrum | None = None,
    ) -> BandDisplayState:
        """Waterfall/peak from committed cycles; latest curve from in-progress stitch."""
        base = self.reprocess(key, suppress_centre=suppress_centre, relative=relative)
        spectrum = live or fallback
        if spectrum is None or spectrum.freq_mhz.size == 0:
            return base
        live_row = self._transform_cycle(spectrum, suppress_centre, relative)
        freqs = spectrum.freq_mhz
        if base.freq_mhz.size == 0:
            wf = np.full((self.waterfall_rows, len(freqs)), np.nan, dtype=np.float64)
            return BandDisplayState(
                freq_mhz=freqs,
                latest_power=live_row,
                peak=live_row.copy(),
                average=live_row.copy(),
                waterfall=wf,
                coverage_mask=spectrum.coverage_mask,
                cycle_count=base.cycle_count,
            )
        peak = base.peak.copy() if base.peak is not None else live_row.copy()
        valid = ~(np.isnan(live_row) | np.isnan(peak))
        peak[valid] = np.maximum(peak[valid], live_row[valid])
        return BandDisplayState(
            freq_mhz=freqs,
            latest_power=live_row,
            peak=peak,
            average=live_row.copy(),
            waterfall=base.waterfall,
            coverage_mask=spectrum.coverage_mask,
            cycle_count=base.cycle_count,
        )

    def _transform_cycle(
        self,
        spectrum: StitchedBandSpectrum,
        suppress_centre: bool,
        relative: bool,
    ) -> np.ndarray:
        power = spectrum.power.copy()
        if suppress_centre:
            for seg in spectrum.segments:
                idx = int(
                    round(
                        (seg.centre_mhz - spectrum.freq_mhz[0])
                        / RF_BIN_WIDTH_MHZ
                    )
                )
                if 0 < idx < len(power) - 1 and not np.isnan(power[idx]):
                    power[idx] = (power[idx - 1] + power[idx + 1]) / 2.0
        if relative:
            valid = ~np.isnan(power)
            if np.any(valid):
                power = power.copy()
                power[valid] = relative_power(power[valid])
        return power