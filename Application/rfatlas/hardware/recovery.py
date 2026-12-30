"""Restore the RTL8852CU driver state using the trusted Phase037 module."""

from __future__ import annotations

import time
from pathlib import Path

from rfatlas.hardware.driver_modules import BASELINE_KO, active_profile
from rfatlas.hardware.errors import HardwareError
from rfatlas.hardware.presence import hardware_present, interface_ready, list_interfaces
from rfatlas.hardware.privilege import privileged_argv
from rfatlas.hardware.subprocess_util import DEFAULT_PROC_TIMEOUT_S, run_subprocess
from rfatlas.hardware.transport import RealtekTransport
from rfatlas.hardware.trusted_modules import require_trusted_phase037


def run_command(*args):
    result = run_subprocess(
        privileged_argv(*map(str, args)),
        timeout=DEFAULT_PROC_TIMEOUT_S,
        check=True,
    )
    return result.stdout


def module_loaded() -> bool:
    try:
        text = Path("/proc/modules").read_text(encoding="utf-8")
    except OSError:
        return False
    return any(line.startswith("8852cu ") for line in text.splitlines())


def _kernel_compatible(module: Path) -> bool:
    try:
        release = Path("/proc/sys/kernel/osrelease").read_text(encoding="utf-8").strip()
        vermagic = run_subprocess(
            ["/usr/sbin/modinfo", "-F", "vermagic", str(module)],
            timeout=DEFAULT_PROC_TIMEOUT_S,
            check=False,
        ).stdout.split()
        return bool(vermagic) and vermagic[0] == release
    except OSError:
        return False


def ensure_phase037_driver() -> str:
    module = require_trusted_phase037()
    if not _kernel_compatible(module):
        raise HardwareError(
            "The Phase037 driver is incompatible with this kernel. "
            "RF Atlas will continue in connection-only mode."
        )
    interfaces = list_interfaces()
    if len(interfaces) == 1 and interface_ready(interfaces[0]):
        run_command("ip", "link", "set", interfaces[0], "up")
        return interfaces[0]

    if module_loaded():
        run_command("rmmod", "8852cu")
    run_command("insmod", module)
    run_command("udevadm", "settle")

    deadline = time.monotonic() + 8.0
    iface = ""
    while time.monotonic() < deadline:
        interfaces = list_interfaces()
        if len(interfaces) == 1:
            iface = interfaces[0]
            break
        time.sleep(0.4)
    if not iface:
        raise HardwareError("RTL8852CU interface was not rediscovered after driver initialization")
    run_command("ip", "link", "set", iface, "up")
    return iface


def recover_adapter(transport):
    module = require_trusted_phase037()
    if not _kernel_compatible(module):
        raise HardwareError(
            "The Phase037 driver is incompatible with this kernel. "
            "RF Atlas will continue in connection-only mode."
        )
    iface = getattr(transport, "interface", "") or ""
    if interface_ready(iface):
        link = run_command("iw", "dev", iface, "link")
        if "Not connected." not in link:
            raise HardwareError("Recovery requires an unassociated adapter")
        run_command("ip", "link", "set", iface, "down")

    if module_loaded():
        run_command("rmmod", "8852cu")
    run_command("insmod", module)
    run_command("udevadm", "settle")

    deadline = time.monotonic() + 8.0
    restored = None
    last_error = "RTL8852CU interface was not rediscovered"
    while time.monotonic() < deadline:
        try:
            restored = RealtekTransport()
            break
        except HardwareError as exc:
            last_error = str(exc)
            time.sleep(0.4)
    if restored is None:
        raise HardwareError(last_error)
    run_command("ip", "link", "set", restored.interface, "up")
    time.sleep(5)

    from rfatlas.hardware.radio import ensure_regulatory_au

    ensure_regulatory_au()
    return restored


def rollback_baseline_path():
    """Known-good module for explicit rollback (baseline profile)."""
    return BASELINE_KO


def recovery_module_label() -> str:
    if hardware_present():
        return "phase037"
    profile = active_profile()
    if profile in {"baseline", "phase037", "phase038"}:
        return "phase037"
    return "phase037"
