"""RTL8852CU environmental monitoring."""

from __future__ import annotations

import re
import time
from typing import Any

from rfatlas.acquisition.cancel import cancelled
from rfatlas.hardware.transport import HardwareError

TRIGGER_COMMAND = "bb env_mntr 1"
RESULT_COMMAND = "bb env_mntr 100"
NOISE_COMMAND_NOTE = (
    "Driver noise is nhm_pwr - 110 from the NHM report. "
    "It is not a calibrated noise-floor measurement."
)
DEFAULT_MNTR_TIME_MS = 1900
RESULT_WAIT_S = 2.2


def _int_or_none(match: re.Match[str] | None, group: int = 1) -> int | None:
    if match is None:
        return None
    try:
        return int(match.group(group))
    except (TypeError, ValueError):
        return None


def _float_or_none(match: re.Match[str] | None, group: int = 1) -> float | None:
    if match is None:
        return None
    try:
        return float(match.group(group))
    except (TypeError, ValueError):
        return None


def parse_environment_report(report: str) -> dict[str, Any]:
    """Parse driver env_mntr text. Missing fields stay None; zeros are kept only when reported."""
    occupancy = re.search(
        r"\{Tx, CCA_sec, EDCCA_p20, EDCCA_exclu_CCA\}"
        r"\s*=\s*\{(\d+),\s*(\d+),\s*(\d+),\s*(\d+)\}",
        report,
    )
    idle = re.search(
        r"\{Tx, Idle, CCA_p20\}\s*=\s*"
        r"\{(\d+),\s*(\d+),\s*(\d+)\}",
        report,
    )
    fa = re.search(
        r"FA\{CCK, OFDM\}=\{(\d+),\s*(\d+)\}",
        report,
    )
    fahm = re.search(
        r"\{FA, CRC_err\}\s*=\s*\{(\d+),\s*(\d+)\}",
        report,
    )
    parsed = {
        "ccx_rpt_stamp": _int_or_none(re.search(r"ccx_rpt_stamp\s*=\s*(\d+)", report)),
        "fahm_rpt_stamp": _int_or_none(re.search(r"fahm_rpt_stamp\s*=\s*(\d+)", report)),
        "tx_percent": int(occupancy.group(1)) if occupancy else None,
        "clm_percent": int(occupancy.group(2)) if occupancy else None,
        "cca_secondary": int(occupancy.group(2)) if occupancy else None,
        "edcca_primary": int(occupancy.group(3)) if occupancy else None,
        "edcca_excluding_cca": int(occupancy.group(4)) if occupancy else None,
        "fa_cck_percent": int(fa.group(1)) if fa else None,
        "fa_ofdm_percent": int(fa.group(2)) if fa else None,
        "ifs_total_count": _int_or_none(re.search(r"total cnt\s*=\s*(\d+)", report)),
        "nhm_percent": _int_or_none(re.search(r"nhm_ratio\s*=\s*(\d+)", report)),
        "nhm_tx_percent": int(idle.group(1)) if idle else None,
        "idle_percent": int(idle.group(2)) if idle else None,
        "cca_primary": int(idle.group(3)) if idle else None,
        "nhm_pwr": _float_or_none(re.search(r"\[NHM\]\s+\(pwr:([0-9.]+)\)", report)),
        "fahm_pwr": _float_or_none(re.search(r"\[FAHM\]\s+\(pwr:([0-9.]+)\)", report)),
        "fahm_fa_percent": int(fahm.group(1)) if fahm else None,
        "fahm_crc_err_percent": int(fahm.group(2)) if fahm else None,
        "ccx_get_failed": "Get CCX_rpt all Fail" in report,
        "nhm_get_failed": "Get NHM_rpt Fail" in report,
        "fahm_get_failed": "Get FAHM_rpt Fail" in report,
    }
    return parsed


def parse_noise_dbm(noise_raw: str) -> int | None:
    match = re.search(r"noise=(-?\d+)", noise_raw or "")
    return int(match.group(1)) if match else None


class EnvironmentMonitor:
    def __init__(self, transport):
        self.transport = transport

    def _wait_for_report(self, seconds: float) -> None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if cancelled():
                raise HardwareError("Environment capture cancelled")
            time.sleep(0.05)

    def capture(self):
        from rfatlas.acquisition.cancel import clear_cancel

        clear_cancel()
        started = time.time()
        trigger_raw = self.transport.command(TRIGGER_COMMAND)
        trigger_ok = re.search(r"Set Result=0x([0-9a-fA-F]+)", trigger_raw or "")
        self._wait_for_report(RESULT_WAIT_S)
        report = self.transport.command(RESULT_COMMAND)
        noise_raw = self.transport.noise()
        parsed = parse_environment_report(report or "")
        noise_dbm = parse_noise_dbm(noise_raw)
        if parsed["ccx_get_failed"] and parsed["nhm_get_failed"]:
            raise HardwareError("Environment report was not ready after trigger")
        if (
            parsed["idle_percent"] is None
            and parsed["nhm_percent"] is None
            and parsed["clm_percent"] is None
            and noise_dbm is None
        ):
            raise HardwareError("Environment measurement missing")

        result = {
            "engine": "environment",
            "timestamp": started,
            "completed_at": time.time(),
            "measurement_mode": "triggered",
            "trigger_command": TRIGGER_COMMAND,
            "result_command": RESULT_COMMAND,
            "mntr_time_ms": DEFAULT_MNTR_TIME_MS,
            "measurement_config": {
                "trigger_command": TRIGGER_COMMAND,
                "result_command": RESULT_COMMAND,
                "mntr_time_ms": DEFAULT_MNTR_TIME_MS,
                "wait_s": RESULT_WAIT_S,
            },
            "trigger_set_result": trigger_ok.group(1) if trigger_ok else None,
            "noise_dbm": noise_dbm,
            "noise_source": "driver_nhm_pwr_minus_110",
            "noise_calibrated": False,
            "noise_note": NOISE_COMMAND_NOTE,
            "raw": report,
            "trigger_raw": trigger_raw,
            "noise_raw": noise_raw,
        }
        result.update(parsed)
        return result
