"""RTL8852CU RF spectrum acquisition."""

import re
import time
import numpy as np

from dataclasses import dataclass

from rfatlas.hardware.transport import HardwareError

_PSD_META = re.compile(
    r"PSD\s+BW=(\d+),\s*Chennel=(\d+)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class RfpsdMetadata:
    bandwidth: int
    channel: int


def parse_rf_psd_metadata(raw: str) -> RfpsdMetadata | None:
    match = _PSD_META.search(raw)
    if not match:
        return None
    return RfpsdMetadata(
        bandwidth=int(match.group(1)),
        channel=int(match.group(2)),
    )


class RFPSD:

    def __init__(self, transport):
        self.transport = transport

    def capture(self, path=0):
        if path not in (0, 1):
            raise ValueError("Receiver path must be 0 or 1")

        started = time.monotonic()

        response = self.transport.command(
            f"rf psd get_all {path}"
        )

        elapsed = time.monotonic() - started

        if "PSD restore" not in response:
            raise HardwareError("RF PSD restoration not confirmed")

        values = np.array([
            float(line.strip())
            for line in response.splitlines()
            if re.fullmatch(r"\d+\.\d+", line.strip())
        ])

        if len(values) != 320:
            raise HardwareError(
                f"Expected 320 bins, received {len(values)}"
            )

        offsets = (np.arange(320) - 160) * 0.125

        return {
            "engine": "rf_psd",
            "timestamp": time.time(),
            "path": path,
            "offset_mhz": offsets,
            "power": values,
            "bins": len(values),
            "elapsed": elapsed,
            "unit": "relative_dB",
            "raw": response,
            "response": response,
        }
