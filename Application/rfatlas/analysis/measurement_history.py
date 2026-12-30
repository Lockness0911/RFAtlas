"""Bounded raw RF measurement history with display reprocessing."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any

import numpy as np

from rfatlas.analysis.rf_constants import DEFAULT_HISTORY_LIMIT, WATERFALL_ROWS
from rfatlas.analysis.spectrum import relative_power, suppress_dc


@dataclass(frozen=True, slots=True)
class HistoryKey:
    band: str
    channel: int
    path: int


@dataclass
class RawSweep:
    timestamp: float
    path: int
    band: str
    channel: int
    centre_mhz: float
    power: np.ndarray
    elapsed: float
    metadata: dict[str, Any]


@dataclass
class DisplayState:
    centre_mhz: float
    latest_power: np.ndarray | None
    peak: np.ndarray | None
    average: np.ndarray | None
    waterfall: np.ndarray
    sweep_count: int
    history_count: int


class MeasurementHistoryStore:
    def __init__(
        self,
        bins: int,
        max_sweeps: int = DEFAULT_HISTORY_LIMIT,
        waterfall_rows: int = WATERFALL_ROWS,
    ):
        self.bins = bins
        self.max_sweeps = max_sweeps
        self.waterfall_rows = waterfall_rows
        self._data: dict[HistoryKey, deque[RawSweep]] = {}

    def _bucket(self, key: HistoryKey) -> deque[RawSweep]:
        if key not in self._data:
            self._data[key] = deque(maxlen=self.max_sweeps)
        return self._data[key]

    def append(self, sweep: RawSweep) -> HistoryKey:
        key = HistoryKey(sweep.band, sweep.channel, sweep.path)
        bucket = self._bucket(key)
        bucket.append(sweep)
        return key

    def clear(self, key: HistoryKey) -> None:
        if key in self._data:
            self._data[key].clear()

    def count(self, key: HistoryKey) -> int:
        return len(self._data.get(key, ()))

    def reprocess(
        self,
        key: HistoryKey,
        suppress_centre: bool,
        relative: bool,
    ) -> DisplayState:
        bucket = self._data.get(key)
        empty_waterfall = np.full(
            (self.waterfall_rows, self.bins), np.nan, dtype=np.float64
        )

        if not bucket:
            return DisplayState(
                centre_mhz=0.0,
                latest_power=None,
                peak=None,
                average=None,
                waterfall=empty_waterfall,
                sweep_count=0,
                history_count=0,
            )

        centre = bucket[-1].centre_mhz
        history_count = len(bucket)
        display_rows = [
            self._transform(sweep.power, suppress_centre, relative)
            for sweep in bucket
        ]

        latest = display_rows[-1]
        peak = display_rows[0].copy()
        average = display_rows[0].copy()
        for row in display_rows[1:]:
            peak = np.maximum(peak, row)
            average = 0.8 * average + 0.2 * row

        tail = display_rows[-self.waterfall_rows :]
        waterfall = empty_waterfall.copy()
        start = self.waterfall_rows - len(tail)
        for index, row in enumerate(tail):
            waterfall[start + index] = row

        return DisplayState(
            centre_mhz=centre,
            latest_power=latest,
            peak=peak,
            average=average,
            waterfall=waterfall,
            sweep_count=history_count,
            history_count=history_count,
        )

    @staticmethod
    def _transform(
        raw: np.ndarray, suppress_centre: bool, relative: bool
    ) -> np.ndarray:
        power = np.asarray(raw, dtype=np.float64).copy()
        if suppress_centre:
            power = suppress_dc(power)
        if relative:
            power = relative_power(power)
        return power

    def sweep_from_result(self, result: dict) -> RawSweep:
        power = np.asarray(result["power"], dtype=np.float64)
        return RawSweep(
            timestamp=float(result["timestamp"]),
            path=int(result["path"]),
            band=str(result["band"]),
            channel=int(result["channel"]),
            centre_mhz=float(result["centre_mhz"]),
            power=power.copy(),
            elapsed=float(result["elapsed"]),
            metadata={
                key: value
                for key, value in result.items()
                if key not in {"power", "raw"}
            },
        )