"""Authoritative hardware + survey acquisition snapshot (main window → tabs)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AcquisitionRuntimeState:
    worker_busy: bool = False
    live_running: bool = False
    band_scan_active: bool = False
    survey_walk_live: bool = False
    survey_point_pending: bool = False
    survey_band_scan_pending: bool = False
    hardware_available: bool = True

    def hardware_busy(self) -> bool:
        return self.worker_busy or self.live_running or self.band_scan_active

    def survey_point_capture_active(self) -> bool:
        return self.survey_point_pending or self.survey_band_scan_pending

    def allows_walk_map_edits(self) -> bool:
        """Walk markers can be placed while live RF cycles between sweeps."""
        return self.survey_walk_live or not self.hardware_busy()


def snapshot_from_main(window) -> AcquisitionRuntimeState:
    band_scan = bool(getattr(window, "band_scan", None) and window.band_scan.active)
    return AcquisitionRuntimeState(
        worker_busy=bool(getattr(window, "_worker_busy", False)),
        live_running=bool(getattr(window, "live_running", False)),
        band_scan_active=band_scan,
        survey_walk_live=bool(getattr(window, "_survey_walk_live", False)),
        survey_point_pending=bool(getattr(window, "_survey_capture_pending", False)),
        survey_band_scan_pending=getattr(window, "_survey_band_scan_step", None)
        is not None,
        hardware_available=bool(
            getattr(getattr(window, "controller", None), "hardware_available", True)
        ),
    )