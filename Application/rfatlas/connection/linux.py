"""Native Linux connection backend using ip, iw and optional NetworkManager."""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path

from rfatlas.connection.backend import ConnectionBackend
from rfatlas.connection.models import (
    AdapterInfo,
    ConnectionSample,
    ProbeResult,
    STATUS_DISCONNECTED,
    STATUS_FAILED,
    STATUS_OK,
    STATUS_UNAVAILABLE,
    utc_now_iso,
)
from rfatlas.hardware.channels import band_from_mhz


def _run(command: list[str], timeout: float = 3.0) -> str:
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    try:
        proc = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return proc.stdout or ""


def _wireless_interfaces() -> list[str]:
    names = []
    net = Path("/sys/class/net")
    if not net.is_dir():
        return names
    for child in sorted(net.iterdir()):
        if (child / "wireless").exists() or (child / "phy80211").exists():
            names.append(child.name)
    return names


def _default_route(iface: str | None = None) -> tuple[str | None, str | None]:
    command = ["ip", "route", "show", "default"]
    if iface:
        command.extend(["dev", iface])
    text = _run(command)
    gateway = None
    found = None
    match = re.search(r"default via (\S+) dev (\S+)", text)
    if match:
        gateway, found = match.group(1), match.group(2)
    elif iface:
        return _default_route(None)
    return gateway, found


_NMCLI_AVAILABLE: bool | None = None


def _nmcli(args: list[str]) -> str:
    global _NMCLI_AVAILABLE
    if _NMCLI_AVAILABLE is None:
        _NMCLI_AVAILABLE = shutil.which("nmcli") is not None
    if not _NMCLI_AVAILABLE:
        return ""
    return _run(["nmcli", "-t", *args], timeout=3.0)


def _iface_mac(name: str) -> str | None:
    path = Path("/sys/class/net") / name / "address"
    try:
        return path.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def _parse_iw_link(text: str) -> dict[str, object]:
    info: dict[str, object] = {}
    if "Not connected." in text:
        info["state"] = STATUS_DISCONNECTED
        return info
    if "Connected to" in text:
        info["state"] = "connected"
        match = re.search(r"Connected to ([0-9a-f:]{17})", text, re.I)
        if match:
            info["bssid"] = match.group(1).lower()
    ssid = re.search(r"SSID: (.+)", text)
    if ssid:
        info["ssid"] = ssid.group(1).strip()
    freq = re.search(r"freq: ([0-9.]+)", text)
    if freq:
        mhz = float(freq.group(1))
        info["centre_mhz"] = mhz
        info["band"] = band_from_mhz(mhz)
    signal = re.search(r"signal: (-?[0-9.]+) dBm", text)
    if signal:
        info["rssi_dbm"] = float(signal.group(1))
    rx = re.search(r"rx bitrate: ([0-9.]+)", text)
    if rx:
        info["rx_mbps"] = float(rx.group(1))
    tx = re.search(r"tx bitrate: ([0-9.]+)", text)
    if tx:
        info["tx_mbps"] = float(tx.group(1))
    return info


def _channel_from_mhz(mhz: float | None, band: str | None) -> int | None:
    if mhz is None:
        return None
    if band == "2.4ghz":
        if abs(mhz - 2484) < 1:
            return 14
        return int(round((mhz - 2407) / 5))
    if band == "5ghz":
        return int(round((mhz - 5000) / 5))
    if band == "6ghz":
        return int(round((mhz - 5950) / 5))
    return None


class LinuxConnectionBackend(ConnectionBackend):
    platform = "linux"

    def list_adapters(self) -> list[AdapterInfo]:
        adapters = []
        gateway, default_iface = _default_route()
        nm_state = {}
        nm_text = _nmcli(["-f", "DEVICE,TYPE,STATE", "device"])
        for line in nm_text.splitlines():
            parts = line.split(":")
            if len(parts) >= 3:
                nm_state[parts[0]] = parts[2]
        for name in _wireless_interfaces():
            link = _parse_iw_link(_run(["iw", "dev", name, "link"]))
            connected = link.get("state") == "connected"
            if name in nm_state and nm_state[name] == "connected":
                connected = True
            adapters.append(
                AdapterInfo(
                    adapter_id=name,
                    name=name,
                    description=name,
                    mac=_iface_mac(name),
                    connected=connected,
                    platform=self.platform,
                )
            )
        if not adapters and default_iface:
            adapters.append(
                AdapterInfo(
                    adapter_id=default_iface,
                    name=default_iface,
                    description="Default route interface (not identified as wireless)",
                    mac=_iface_mac(default_iface),
                    connected=True,
                    platform=self.platform,
                )
            )
        return adapters

    def _pick(self, adapter_id: str | None) -> str | None:
        names = _wireless_interfaces()
        if adapter_id and adapter_id in names:
            return adapter_id
        _gateway, default_iface = _default_route()
        if default_iface in names:
            return default_iface
        for name in names:
            link = _parse_iw_link(_run(["iw", "dev", name, "link"]))
            if link.get("state") == "connected":
                return name
        return names[0] if names else default_iface

    def sample(self, adapter_id: str | None) -> ConnectionSample:
        now = time.monotonic()
        name = self._pick(adapter_id)
        gateway, _iface = _default_route(name)
        if not name:
            return ConnectionSample(
                utc=utc_now_iso(),
                monotonic_s=now,
                state=STATUS_UNAVAILABLE,
                gateway=gateway,
                notes=["No Linux wireless interface was found."],
            )
        link = _parse_iw_link(_run(["iw", "dev", name, "link"]))
        notes = []
        if name not in _wireless_interfaces():
            notes.append("Selected interface is not identified as wireless.")
        stats = _run(["iw", "dev", name, "station", "dump"])
        retry = failed = fcs = None
        retry_m = re.search(r"tx retries:\s+(\d+)", stats)
        fail_m = re.search(r"tx failed:\s+(\d+)", stats)
        fcs_m = re.search(r"rx drop(?: misc)?:\s+(\d+)", stats)
        if retry_m:
            retry = int(retry_m.group(1))
        if fail_m:
            failed = int(fail_m.group(1))
        if fcs_m:
            fcs = int(fcs_m.group(1))
        if not stats.strip():
            notes.append("Adapter retry and failure statistics are unavailable.")
        nm = _nmcli(["-f", "GENERAL.CONNECTION,GENERAL.STATE,IP4.GATEWAY", "device", "show", name])
        if nm.strip():
            notes.append("NetworkManager device information was available.")
            gw_m = re.search(r"IP4.GATEWAY:(\S+)", nm)
            if gw_m and gw_m.group(1) not in {"", "--"}:
                gateway = gw_m.group(1)
        centre = link.get("centre_mhz")
        band = link.get("band")
        channel = _channel_from_mhz(float(centre) if centre is not None else None, str(band) if band else None)
        state = str(link.get("state") or STATUS_UNAVAILABLE)
        return ConnectionSample(
            utc=utc_now_iso(),
            monotonic_s=now,
            adapter_id=name,
            adapter_name=name,
            adapter_description=name,
            adapter_mac=_iface_mac(name),
            state=state,
            ssid=str(link["ssid"]) if link.get("ssid") else None,
            bssid=str(link["bssid"]) if link.get("bssid") else None,
            band=str(band) if band else None,
            channel=channel,
            centre_mhz=float(centre) if centre is not None else None,
            rssi_dbm=float(link["rssi_dbm"]) if link.get("rssi_dbm") is not None else None,
            tx_mbps=float(link["tx_mbps"]) if link.get("tx_mbps") is not None else None,
            rx_mbps=float(link["rx_mbps"]) if link.get("rx_mbps") is not None else None,
            retry_count=retry,
            failed_count=failed,
            fcs_errors=fcs,
            gateway=gateway,
            notes=notes,
        )

    def probe_gateway(self, gateway: str | None, timeout_s: float) -> ProbeResult:
        if not gateway:
            return ProbeResult(target="", status=STATUS_UNAVAILABLE, detail="Gateway unavailable")
        return _ping(gateway, timeout_s)

    def probe_internet(self, target: str, timeout_s: float) -> ProbeResult:
        return _ping(target, timeout_s)

    def probe_dns(self, name: str, timeout_s: float) -> ProbeResult:
        start = time.monotonic()
        try:
            socket.setdefaulttimeout(timeout_s)
            socket.getaddrinfo(name, None)
            elapsed = (time.monotonic() - start) * 1000.0
            return ProbeResult(target=name, status=STATUS_OK, latency_ms=elapsed)
        except OSError as exc:
            return ProbeResult(target=name, status=STATUS_FAILED, detail=str(exc))
        finally:
            socket.setdefaulttimeout(None)


def _ping(target: str, timeout_s: float) -> ProbeResult:
    timeout = max(1, int(round(timeout_s)))
    text = _run(["ping", "-n", "-c", "1", "-W", str(timeout), target], timeout=timeout + 1.5)
    if not text:
        return ProbeResult(target=target, status=STATUS_FAILED, detail="ping unavailable")
    match = re.search(r"time[=<]([0-9.]+)\s*ms", text)
    if "1 received" in text or "1 packets received" in text:
        latency = float(match.group(1)) if match else None
        return ProbeResult(target=target, status=STATUS_OK, latency_ms=latency)
    return ProbeResult(target=target, status=STATUS_FAILED, detail="no reply")
