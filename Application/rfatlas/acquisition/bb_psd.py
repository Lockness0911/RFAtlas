"""RTL8852CU baseband spectrum acquisition."""

import re
import time
import numpy as np

from rfatlas.hardware.transport import HardwareError
from rfatlas.hardware.kernel_log import KernelLog


class BBPSD:

    def __init__(self, transport):
        self.transport = transport

    def capture(self, path=0, channel=36, band="5ghz"):
        if path not in (0, 1):
            raise ValueError("Invalid receiver path")

        if not 1 <= channel <= 233:
            raise ValueError("Invalid channel for baseband PSD")

        band = band.lower()
        if band not in ("2.4ghz", "5ghz", "6ghz"):
            raise ValueError(f"Invalid band for baseband PSD: {band}")

        started = time.monotonic()

        self.transport.command(
            f"bb psd 0 1 0 2 128 {path} 0 {channel} {channel} 0 1"
        )

        with KernelLog() as log:
            response = self.transport.command(
                "bb psd 2 1 0 127"
            )

        raw = log.text()

        if "PSD_finish" not in raw:
            raise HardwareError(
                "Baseband PSD completion not confirmed"
            )

        matches = re.findall(
            r"\[BB\]\[(\d+)\s*\]"
            r"\s*N_cali\s*=\s*\d+,\s*PSD\s*=\s*(\d+)",
            raw
        )

        if len(matches) != 128:
            raise HardwareError(
                f"Expected 128 bins, received {len(matches)}"
            )

        indices = np.array([
            int(index) for index, value in matches
        ])

        if len(set(indices)) != 128:
            raise HardwareError("Duplicate FFT indices")

        signed = (indices + 64) % 128 - 64

        values = np.array([
            int(value) for index, value in matches
        ])

        order = np.argsort(signed)

        return {
            "engine": "bb_psd",
            "timestamp": time.time(),
            "path": path,
            "band": band,
            "channel": channel,
            "offset_mhz": signed[order] * 0.3125,
            "power": values[order],
            "bins": len(values),
            "elapsed": time.monotonic() - started,
            "unit": "raw_power",
            "recovery_required": True,
            "raw": raw,
            "response": response,
        }
