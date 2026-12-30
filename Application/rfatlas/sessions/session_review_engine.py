"""Rebuild recorded RF spectra for in-Sessions review (no RF tab required)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from rfatlas.analysis.band_scan import StitchedBandSpectrum
from rfatlas.analysis.band_scan_history import BandDisplayState, BandScanHistoryStore, BandScanKey
from rfatlas.analysis.rf_constants import RF_BIN_WIDTH_MHZ, WATERFALL_ROWS
from rfatlas.analysis.spectrum import relative_power, suppress_dc
from rfatlas.hardware.channels import ChannelPlan
from rfatlas.sessions.band_scan_playback import (
    build_band_scan_playback,
    group_scan_cycles,
    is_band_scan_record,
    scan_context,
    band_hint_for_mode,
    cycle_is_complete,
    _stitch_cycle,
)
from rfatlas.sessions.serialize import restore_measurement_record


@dataclass
class SessionRfReview:
    scan_mode: str
    path: int
    cycle: int
    cycle_complete: bool
    bands_available: list[str]
    spectrum: StitchedBandSpectrum | None
    history: BandScanHistoryStore
    key: BandScanKey | None
    empty_reason: str | None = None


def _cycles_from_records(
    records: list[dict[str, Any]],
    catalog: list[ChannelPlan],
) -> list[tuple[int, int, str, bool, dict[str, StitchedBandSpectrum]]]:
    """(cycle_num, path, scan_mode, complete, spectra_by_band)."""
    scan_records = [r for r in records if is_band_scan_record(r)]
    if not scan_records:
        return []
    groups = group_scan_cycles(scan_records)
    out = []
    for (mode, cycle_num, path), cycle_records in sorted(groups.items()):
        hint = band_hint_for_mode(catalog, mode, cycle_records)
        complete, expected, actual = cycle_is_complete(
            catalog, mode, hint, cycle_records
        )
        if expected == 0 and actual > 0:
            expected = max(
                int(scan_context(r).get("segment_index") or 0) for r in cycle_records
            )
            complete = actual >= expected
        spectra = _stitch_cycle(catalog, cycle_records, complete=complete)
        out.append((cycle_num, path, mode, complete, spectra))
    return out


def build_rf_review(
    records: list[dict[str, Any]],
    catalog: list[ChannelPlan],
    *,
    band: str,
    cycle: int | None = None,
    path: int | None = None,
    relative: bool = False,
    suppress_centre: bool = True,
) -> SessionRfReview:
    cycles = _cycles_from_records(records, catalog)
    if not cycles:
        return SessionRfReview(
            scan_mode="",
            path=0,
            cycle=1,
            cycle_complete=False,
            bands_available=[],
            spectrum=None,
            history=BandScanHistoryStore(),
            key=None,
            empty_reason=(
                "No RF Spectrum measurements in this recording. "
                "If you expected a band scan, check Raw data for stored captures."
            ),
        )

    if cycle is None:
        cycle = cycles[-1][0]
    if path is None:
        path = next(c[1] for c in cycles if c[0] == cycle)

    match = next((c for c in cycles if c[0] == cycle and c[1] == path), cycles[-1])
    cycle_num, path_val, scan_mode, complete, spectra = match
    bands = sorted(spectra.keys())
    band_key = band.lower()
    if band_key not in spectra:
        band_key = bands[0] if bands else band

    spectrum = spectra.get(band_key)
    if spectrum is None:
        return SessionRfReview(
            scan_mode=scan_mode,
            path=path_val,
            cycle=cycle_num,
            cycle_complete=complete,
            bands_available=bands,
            spectrum=None,
            history=BandScanHistoryStore(),
            key=None,
            empty_reason=f"No data for {band_key} in scan cycle {cycle_num}.",
        )

    history = BandScanHistoryStore()
    key = BandScanKey(scan_mode, band_key, path_val)
    for cnum, p, mode, cok, specmap in cycles:
        if p != path_val or mode != scan_mode:
            continue
        if cnum <= cycle_num and cok and band_key in specmap:
            history.append(specmap[band_key], scan_mode=scan_mode)

    if history.count(key) == 0:
        history.append(spectrum, scan_mode=scan_mode)

    covered = int(np.sum(spectrum.coverage_mask)) if spectrum.coverage_mask is not None else 0
    if covered == 0:
        reason = "Spectrum stitch produced no frequency coverage."
    elif not complete:
        reason = (
            f"Scan cycle {cycle_num} is incomplete — unmeasured frequencies are blank."
        )
    else:
        reason = None

    return SessionRfReview(
        scan_mode=scan_mode,
        path=path_val,
        cycle=cycle_num,
        cycle_complete=complete,
        bands_available=bands,
        spectrum=spectrum,
        history=history,
        key=key,
        empty_reason=reason,
    )


def display_to_curves(
    review: SessionRfReview,
    *,
    relative: bool,
    suppress_centre: bool,
) -> BandDisplayState:
    if review.key is None:
        empty = np.array([], dtype=np.float64)
        return BandDisplayState(
            freq_mhz=empty,
            latest_power=None,
            peak=None,
            average=None,
            waterfall=np.zeros((WATERFALL_ROWS, 0)),
            coverage_mask=None,
            cycle_count=0,
        )
    return review.history.reprocess(
        review.key,
        suppress_centre=suppress_centre,
        relative=relative,
    )


def non_rf_measurement_summary(record: dict[str, Any]) -> str:
    meta = record.get("metadata") or {}
    eng = str(meta.get("engine", ""))
    payload = restore_measurement_record(record)
    if eng == "logic_analyser":
        return (
            f"Logic analyser capture: "
            f"{payload.get('retained_samples', 0)}/"
            f"{payload.get('expected_samples', 0)} samples. "
            "Open Raw data for 64-bit words."
        )
    if eng == "environment":
        parts = [
            f"{k}: {payload.get(k)}"
            for k in (
                "noise_dbm",
                "idle_percent",
                "tx_percent",
                "nhm_percent",
            )
            if payload.get(k) is not None
        ]
        return "Environment: " + ", ".join(parts) if parts else "Environment capture."
    if eng == "bb_psd":
        return (
            f"Baseband spectrum — channel {payload.get('channel')} "
            f"({payload.get('centre_mhz')} MHz). "
            "Full numeric data is in Raw data."
        )
    return engine_label(eng) if eng else "Measurement"


def engine_label(engine: str) -> str:
    from rfatlas.sessions.session_labels import engine_label as el

    return el(engine)


def focus_cycle_from_measurement(
    records: list[dict[str, Any]],
    measurement_id: str,
) -> tuple[int | None, int | None, str | None]:
    for record in records:
        if record.get("measurement_id") != measurement_id:
            continue
        ctx = scan_context(record)
        if ctx.get("scan_mode"):
            return (
                int(ctx.get("scan_cycle") or 1),
                int((record.get("metadata") or {}).get("path") or 0),
                str(ctx.get("segment_band") or (record.get("metadata") or {}).get("band")),
            )
        break
    return None, None, None