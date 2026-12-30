"""RTL8852CU triggered logic analyser acquisition (logic mode only)."""

from rfatlas.acquisition.la_capture_engine import (
    LA_BB_TRIGGER_CMD,
    LA_EXPECTED_SAMPLES,
    LaCaptureEngine,
    LaCaptureParams,
)
from rfatlas.hardware.transport import HardwareError


class LogicAnalyser:

    def __init__(self, transport):
        self.transport = transport
        self._engine = LaCaptureEngine(transport)

    def capture(self):
        params = LaCaptureParams(
            engine="logic_analyser",
            scope_opt_mode=False,
            trigger_cmd=LA_BB_TRIGGER_CMD,
        )
        result = self._engine.run(params)
        expected = result.get("expected_samples")
        retained = result.get("retained_samples")
        if (
            expected != LA_EXPECTED_SAMPLES
            or retained != LA_EXPECTED_SAMPLES
            or not result.get("complete")
        ):
            raise HardwareError(
                "Incomplete logic analyser capture: "
                f"retained {retained}/{expected}, "
                f"required {LA_EXPECTED_SAMPLES}/{LA_EXPECTED_SAMPLES}"
            )
        return result
