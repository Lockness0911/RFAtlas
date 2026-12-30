"""Windows host connection backend accessed from WSL or native Windows."""

from __future__ import annotations

import json
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from rfatlas.connection.backend import ConnectionBackend
from rfatlas.connection.models import (
    AdapterInfo,
    ConnectionSample,
    DiagnosticEvent,
    ProbeResult,
    STATUS_DISCONNECTED,
    STATUS_FAILED,
    STATUS_OK,
    STATUS_UNAVAILABLE,
    utc_now_iso,
)
from rfatlas.connection.platform import powershell_exe
from rfatlas.hardware.channels import band_from_mhz, channel_to_centre_mhz


_WLAN_EVENT_KINDS = {
    8001: "connection_recovery",
    8003: "association_loss",
    11004: "association_loss",
    11005: "connection_recovery",
    11010: "association_loss",
}


def _windows_path(path: Path) -> str:
    resolved = path.resolve()
    text = str(resolved)
    if text.startswith("/mnt/") and len(text) > 6:
        drive = text[5].upper()
        rest = text[6:].replace("/", "\\")
        return f"{drive}:{rest}"
    try:
        converted = subprocess.run(
            ["wslpath", "-w", text],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if converted.returncode == 0 and converted.stdout.strip():
            return converted.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return text


class WindowsConnectionBackend(ConnectionBackend):
    platform = "windows"

    def __init__(self) -> None:
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        self._seen_records: set[int] = set()

    def _helper_path(self) -> Path:
        return Path(__file__).with_name("windows_wlan.ps1")

    def _ensure(self) -> subprocess.Popen[str]:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        exe = powershell_exe()
        if exe is None:
            raise RuntimeError("Windows PowerShell is not available from this environment.")
        script = _windows_path(self._helper_path())
        helper_cwd = None
        system_root = Path("/mnt/c/Windows/System32")
        if system_root.is_dir():
            helper_cwd = str(system_root)
        self._proc = subprocess.Popen(
            [exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            cwd=helper_cwd,
        )
        return self._proc

    def _call(self, payload: dict[str, Any], timeout_s: float = 8.0) -> dict[str, Any]:
        with self._lock:
            proc = self._ensure()
            assert proc.stdin is not None and proc.stdout is not None
            proc.stdin.write(json.dumps(payload) + "\n")
            proc.stdin.flush()
            deadline = time.monotonic() + timeout_s
            line = ""
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    err = proc.stderr.read() if proc.stderr else ""
                    raise RuntimeError(f"Windows WLAN helper exited: {err.strip()}")
                raw = proc.stdout.readline()
                if not raw:
                    continue
                text = raw.strip()
                if text.startswith("{") or text.startswith("["):
                    line = text
                    break
            if not line:
                raise TimeoutError("Windows WLAN helper timed out")
            data = json.loads(line)
            if isinstance(data, dict) and data.get("error"):
                raise RuntimeError(str(data["error"]))
            return data if isinstance(data, dict) else {"value": data}

    def warmup(self) -> None:
        with self._lock:
            self._ensure()

    def list_adapters(self) -> list[AdapterInfo]:
        try:
            data = self._call({"cmd": "list"})
        except Exception:
            return []
        adapters = []
        raw = data.get("adapters") or []
        if isinstance(raw, dict):
            raw = [raw]
        for item in raw:
            adapters.append(
                AdapterInfo(
                    adapter_id=str(item.get("adapter_id") or item.get("name") or ""),
                    name=str(item.get("name") or ""),
                    description=str(item.get("description") or item.get("name") or ""),
                    mac=item.get("mac") or None,
                    connected=item.get("connected"),
                    platform=self.platform,
                )
            )
        return adapters

    def sample(self, adapter_id: str | None) -> ConnectionSample:
        now = time.monotonic()
        try:
            data = self._call({"cmd": "sample", "adapter_id": adapter_id or ""})
        except Exception as exc:
            return ConnectionSample(
                utc=utc_now_iso(),
                monotonic_s=now,
                adapter_id=adapter_id,
                state=STATUS_UNAVAILABLE,
                notes=[str(exc)],
            )
        channel = data.get("channel")
        band = data.get("band")
        centre = data.get("centre_mhz")
        if channel is not None and band and centre is None:
            try:
                centre = channel_to_centre_mhz(str(band), int(channel))
            except ValueError:
                centre = None
        if centre is not None and not band:
            band = band_from_mhz(float(centre))
        state = str(data.get("state") or STATUS_UNAVAILABLE)
        if state not in {STATUS_OK, "connected", STATUS_DISCONNECTED, STATUS_UNAVAILABLE}:
            state = STATUS_UNAVAILABLE
        if state == "connected":
            state = "connected"
        rssi = data.get("rssi_dbm")
        quality = data.get("signal_quality_pct")
        notes = list(data.get("notes") or [])
        if quality is not None:
            notes.append("Windows signal quality is an OS percentage, not measured dBm.")
        return ConnectionSample(
            utc=utc_now_iso(),
            monotonic_s=now,
            adapter_id=data.get("adapter_id"),
            adapter_name=data.get("adapter_name"),
            adapter_description=data.get("adapter_description"),
            adapter_mac=data.get("adapter_mac"),
            state=state if state != STATUS_OK else "connected",
            ssid=data.get("ssid") or None,
            bssid=data.get("bssid") or None,
            band=band,
            channel=int(channel) if channel is not None else None,
            centre_mhz=float(centre) if centre is not None else None,
            rssi_dbm=float(rssi) if rssi is not None else None,
            signal_quality_pct=float(quality) if quality is not None else None,
            tx_mbps=float(data["tx_mbps"]) if data.get("tx_mbps") is not None else None,
            rx_mbps=float(data["rx_mbps"]) if data.get("rx_mbps") is not None else None,
            retry_count=int(data["retry_count"]) if data.get("retry_count") is not None else None,
            failed_count=int(data["failed_count"]) if data.get("failed_count") is not None else None,
            fcs_errors=int(data["fcs_errors"]) if data.get("fcs_errors") is not None else None,
            gateway=data.get("gateway") or None,
            disconnect_reason=data.get("disconnect_reason") or None,
            notes=notes,
        )

    def probe_gateway(self, gateway: str | None, timeout_s: float) -> ProbeResult:
        if not gateway:
            return ProbeResult(target="", status=STATUS_UNAVAILABLE, detail="Gateway unavailable")
        return self._probe("ping", {"target": gateway, "timeout_ms": int(timeout_s * 1000)}, gateway)

    def probe_internet(self, target: str, timeout_s: float) -> ProbeResult:
        return self._probe("ping", {"target": target, "timeout_ms": int(timeout_s * 1000)}, target)

    def probe_dns(self, name: str, timeout_s: float) -> ProbeResult:
        return self._probe("dns", {"name": name, "timeout_ms": int(timeout_s * 1000)}, name)

    def _probe(self, cmd: str, extra: dict[str, Any], target: str) -> ProbeResult:
        try:
            data = self._call({"cmd": cmd, **extra}, timeout_s=max(3.0, extra.get("timeout_ms", 1000) / 1000 + 2))
        except Exception as exc:
            return ProbeResult(target=target, status=STATUS_FAILED, detail=str(exc))
        status = str(data.get("status") or STATUS_FAILED)
        latency = data.get("latency_ms")
        return ProbeResult(
            target=target,
            status=status,
            latency_ms=float(latency) if latency is not None else None,
            detail=str(data.get("detail") or ""),
        )

    def prime_os_events(self) -> None:
        try:
            data = self._call({"cmd": "events"})
        except Exception:
            return
        raw = data.get("events") or []
        if isinstance(raw, dict):
            raw = [raw]
        for item in raw:
            record_id = item.get("record_id")
            if record_id is not None:
                self._seen_records.add(int(record_id))

    def recent_os_events(self) -> list[DiagnosticEvent]:
        try:
            data = self._call({"cmd": "events"})
        except Exception:
            return []
        events = []
        raw = data.get("events") or []
        if isinstance(raw, dict):
            raw = [raw]
        for item in raw:
            record_id = item.get("record_id")
            if record_id is not None:
                if int(record_id) in self._seen_records:
                    continue
                self._seen_records.add(int(record_id))
            event_id = int(item.get("event_id") or 0)
            kind = _WLAN_EVENT_KINDS.get(event_id, "os_wlan_event")
            reason = item.get("reason")
            events.append(
                DiagnosticEvent(
                    event_id=f"win-{record_id or event_id}-{item.get('utc')}",
                    kind=kind,
                    utc=str(item.get("utc") or utc_now_iso()),
                    monotonic_s=time.monotonic(),
                    summary=f"Windows WLAN AutoConfig event {event_id}",
                    evidence={
                        "os_event_id": event_id,
                        "disconnect_reason": reason,
                        "source": "Microsoft-Windows-WLAN-AutoConfig/Operational",
                    },
                )
            )
        return events

    def close(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.write(json.dumps({"cmd": "quit"}) + "\n")
                proc.stdin.flush()
        except OSError:
            pass
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
