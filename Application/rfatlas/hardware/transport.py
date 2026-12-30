"""Realtek RTL8852CU diagnostic transport."""

import fcntl
import subprocess
import threading
from pathlib import Path

from rfatlas.hardware.errors import HardwareError  # noqa: F401
from rfatlas.hardware.privilege import privileged_argv
from rfatlas.hardware.subprocess_util import DEFAULT_PSD_TIMEOUT_S, run_subprocess


class UnavailableTransport:
    """Stand-in used when the RTL8852CU adapter or driver is not present."""

    available = False

    def __init__(self, reason: str):
        self.interface = ""
        self.reason = reason or "RTL8852CU hardware unavailable"

    def command(self, command, *, timeout: float | None = None):
        raise HardwareError(self.reason)

    def noise(self):
        raise HardwareError(self.reason)

    def profile(self):
        raise HardwareError(self.reason)


class RealtekTransport:

    _lock = threading.RLock()
    available = True

    def __init__(self, interface=None):
        self.interface = interface or self.detect_interface()

        self.endpoint = (
            Path("/proc/net/rtl8852cu")
            / self.interface
            / "odm/phl_cmd"
        )

        if not self.endpoint.exists():
            raise HardwareError(
                f"Diagnostic endpoint missing: {self.endpoint}"
            )

    @staticmethod
    def detect_interface():
        root = Path("/proc/net/rtl8852cu")

        if not root.exists():
            raise HardwareError("RTL8852CU driver not loaded")

        interfaces = [
            p.name for p in root.iterdir()
            if (p / "odm/phl_cmd").exists()
        ]

        if len(interfaces) != 1:
            raise HardwareError(
                f"Expected one adapter, found: {interfaces}"
            )

        return interfaces[0]

    def command(self, command, *, timeout: float | None = None):
        if not command or "\n" in command:
            raise ValueError("Invalid diagnostic command")

        command_timeout = timeout if timeout is not None else DEFAULT_PSD_TIMEOUT_S

        with self._lock:
            with open("/tmp/rfatlas-rtl8852cu.lock", "a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)

                try:
                    run_subprocess(
                        privileged_argv("tee", str(self.endpoint)),
                        input_text=command + "\n",
                        timeout=command_timeout,
                        check=True,
                    )

                    result = run_subprocess(
                        privileged_argv("cat", str(self.endpoint)),
                        timeout=command_timeout,
                        check=True,
                    )

                    return result.stdout

                except HardwareError:
                    raise

                finally:
                    fcntl.flock(lock, fcntl.LOCK_UN)

    def noise(self):
        return self.command("bb env_mntr noise")

    def profile(self):
        return self.command("bb profile")
