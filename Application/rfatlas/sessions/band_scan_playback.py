"""Reconstruct full-band / tri-band spectra from recorded RF segments."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from rfatlas.analysis.band_scan import BandScanAccumulator, StitchedBandSpectrum
from rfatlas.hardware.channels import ChannelPlan, channels_for_band
from rfatlas.sessions.serialize import restore_measurement_record
from rfatlas.ui.band_scan_session import build_steps


@dataclass
class CyclePlayback:
    scan_cycle: int
    scan_mode: str
    path: int
    complete: bool
    expected_segments: int
    actual_segments: int
    spectra_by_band: dict[str, StitchedBandSpectrum] = field(default_factory=dict)


@dataclass
class BandScanPlaybackPlan:
    scan_mode: str
    path: int
    focus_cycle: int
    focus_complete: bool
    cycles: list[CyclePlayback]
    append_spectra: list[StitchedBandSpectrum]


def _scan_context(record: dict[str, Any]) -> dict[str, Any]:
    return (record.get("metadata") or {}).get("context") or {}


def _is_band_scan_record(record: dict[str, Any]) -> bool:
    meta = record.get("metadata") or {}
    if meta.get("engine") != "rf_psd":
        return False
    mode = _scan_context(record).get("scan_mode")
    return mode in ("full_band", "all_bands")


def _band_hint_for_mode(catalog: list[ChannelPlan], scan_mode: str, records: list[dict]) -> str:
    if scan_mode == "full_band" and records:
        ctx = _scan_context(records[0])
        band = ctx.get("segment_band")
        if band:
            return str(band)
        payload = record_payload(records[0])
        if payload.get("band"):
            return str(payload["band"])
    return "5ghz"


def record_payload(record: dict[str, Any]) -> dict[str, Any]:
    return restore_measurement_record(record)


def expected_segment_count(
    catalog: list[ChannelPlan],
    scan_mode: str,
    band_hint: str,
) -> int:
    return len(build_steps(catalog, scan_mode, band_hint))


def cycle_is_complete(
    catalog: list[ChannelPlan],
    scan_mode: str,
    band_hint: str,
    cycle_records: list[dict[str, Any]],
) -> tuple[bool, int, int]:
    expected = expected_segment_count(catalog, scan_mode, band_hint)
    actual = len(cycle_records)
    if expected == 0 and actual > 0:
        expected = max(
            int(_scan_context(r).get("segment_index") or 0) for r in cycle_records
        )
    if actual < expected:
        return False, expected, actual
    indices = sorted(
        int(_scan_context(r).get("segment_index") or 0) for r in cycle_records
    )
    if max(indices, default=0) < expected:
        return False, expected, actual
    return True, expected, actual


def _group_cycles(records: list[dict[str, Any]]) -> dict[tuple, list[dict]]:
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for record in records:
        if not _is_band_scan_record(record):
            continue
        ctx = _scan_context(record)
        key = (
            str(ctx.get("scan_mode")),
            int(ctx.get("scan_cycle") or 1),
            int((record.get("metadata") or {}).get("path") or 0),
        )
        groups[key].append(record)
    for key in groups:
        groups[key].sort(
            key=lambda r: int(_scan_context(r).get("segment_index") or 0)
        )
    return groups


def _stitch_cycle(
    catalog: list[ChannelPlan],
    cycle_records: list[dict[str, Any]],
    *,
    complete: bool,
) -> dict[str, StitchedBandSpectrum]:
    by_band: dict[str, list[dict]] = defaultdict(list)
    for record in cycle_records:
        ctx = _scan_context(record)
        band = str(ctx.get("segment_band") or record_payload(record).get("band"))
        by_band[band].append(record)

    spectra: dict[str, StitchedBandSpectrum] = {}
    for band, band_records in by_band.items():
        path = int((band_records[0].get("metadata") or {}).get("path") or 0)
        plans = channels_for_band(catalog, band)
        if not plans:
            plans = [
                ChannelPlan(
                    str(record_payload(r).get("band")),
                    int(record_payload(r).get("channel")),
                    float(record_payload(r).get("centre_mhz")),
                    f"Ch {record_payload(r).get('channel')}",
                )
                for r in band_records
            ]
        acc = BandScanAccumulator(band, path, plans)
        for record in band_records:
            acc.add_result(record_payload(record))
        stitched = acc.stitch()
        if not complete:
            stitched = StitchedBandSpectrum(
                band=stitched.band,
                path=stitched.path,
                freq_mhz=stitched.freq_mhz,
                power=stitched.power,
                coverage_mask=stitched.coverage_mask,
                merge_method=stitched.merge_method,
                segments=stitched.segments,
                elapsed_total=stitched.elapsed_total,
                timestamp=stitched.timestamp,
                limitations=stitched.limitations
                + " | INCOMPLETE SCAN CYCLE",
            )
        spectra[band] = stitched
    return spectra


def build_band_scan_playback(
    records: list[dict[str, Any]],
    catalog: list[ChannelPlan],
    *,
    focus_measurement_id: str,
) -> BandScanPlaybackPlan | None:
    scan_records = [r for r in records if _is_band_scan_record(r)]
    if not scan_records:
        return None

    focus_record = next(
        (r for r in scan_records if r.get("measurement_id") == focus_measurement_id),
        scan_records[0],
    )
    focus_ctx = _scan_context(focus_record)
    scan_mode = str(focus_ctx.get("scan_mode"))
    focus_cycle = int(focus_ctx.get("scan_cycle") or 1)
    path = int((focus_record.get("metadata") or {}).get("path") or 0)

    groups = _group_cycles(scan_records)
    cycle_keys = sorted(
        k for k in groups if k[0] == scan_mode and k[2] == path
    )
    if not cycle_keys:
        return None

    cycles_out: list[CyclePlayback] = []
    for _mode, cycle_num, _path in cycle_keys:
        cycle_records = groups[(_mode, cycle_num, _path)]
        band_hint = _band_hint_for_mode(catalog, scan_mode, cycle_records)
        complete, expected, actual = cycle_is_complete(
            catalog, scan_mode, band_hint, cycle_records
        )
        spectra = _stitch_cycle(catalog, cycle_records, complete=complete)
        cycles_out.append(
            CyclePlayback(
                scan_cycle=cycle_num,
                scan_mode=scan_mode,
                path=path,
                complete=complete,
                expected_segments=expected,
                actual_segments=actual,
                spectra_by_band=spectra,
            )
        )

    append_list: list[StitchedBandSpectrum] = []
    ordered = sorted(cycles_out, key=lambda c: c.scan_cycle)
    for cycle in ordered:
        if cycle.scan_cycle < focus_cycle and cycle.complete:
            for band in ("2.4ghz", "5ghz", "6ghz"):
                if band in cycle.spectra_by_band:
                    append_list.append(cycle.spectra_by_band[band])
    focus = next((c for c in ordered if c.scan_cycle == focus_cycle), ordered[-1])
    band_order = (
        ("2.4ghz", "5ghz", "6ghz")
        if scan_mode == "all_bands"
        else (next(iter(focus.spectra_by_band.keys()), "5ghz"),)
    )
    for band in band_order:
        if band in focus.spectra_by_band:
            append_list.append(focus.spectra_by_band[band])
    for cycle in ordered:
        if cycle.scan_cycle > focus_cycle and cycle.complete:
            for band in ("2.4ghz", "5ghz", "6ghz"):
                if band in cycle.spectra_by_band:
                    append_list.append(cycle.spectra_by_band[band])

    return BandScanPlaybackPlan(
        scan_mode=scan_mode,
        path=path,
        focus_cycle=focus_cycle,
        focus_complete=focus.complete,
        cycles=cycles_out,
        append_spectra=append_list,
    )


is_band_scan_record = _is_band_scan_record
scan_context = _scan_context
group_scan_cycles = _group_cycles
band_hint_for_mode = _band_hint_for_mode