"""Phase038 scope capture via USB BB-scope RX (not LA ring completion)."""

from __future__ import annotations

import time

from rfatlas.acquisition.cancel import cancelled, clear_cancel
from rfatlas.acquisition.la_capture_engine import (
    LA_CHUNK_TIMEOUT_S,
    LA_CLEANUP_TIMEOUT_S,
    LA_SETUP_TIMEOUT_S,
    LA_TRIGGER_TIMEOUT_S,
    LA_MAC_TRIGGER_CMD,
)
from rfatlas.acquisition.la_diagnostic_log import LaSessionLog
from rfatlas.acquisition.scope_extraction import (
    parse_scope_slice_hex,
    parse_scope_stat,
    scope_slice_supported,
)
from rfatlas.hardware.kernel_log import KernelLog
from rfatlas.hardware.transport import HardwareError

SCOPE_SLICE_CHUNK = 4096


class ScopeUsbCapture:

    def __init__(self, transport):
        self.transport = transport

    def capture(self, profile_id: str) -> dict:
        started = time.monotonic()
        command = self.transport.command
        clear_cancel()

        with LaSessionLog(
            log_subdir="Scope_Sessions",
            file_prefix="scope_session",
        ) as session:
            session.log_line("engine=scope")
            session.log_line("delivery=usb_scope_rx")
            session.log_line(f"profile_id={profile_id}")
            session.log_line(f"trigger_cmd={LA_MAC_TRIGGER_CMD}")

            try:
                self._setup(command, session)
                kernel_text = self._trigger(command, session)
                stat = self._scope_stat(command, session)
                if not stat or stat.bytes == 0:
                    raise HardwareError(
                        "Scope USB RX empty (see scope stat in session log)"
                    )

                raw, dump_text = self._extract_scope_bytes(
                    command, session, stat.bytes
                )
                samples = [raw[i : i + 16].hex() for i in range(0, len(raw), 16)]

                session.log_line(
                    f"scope_ok bytes={stat.bytes} pkts={stat.pkts} "
                    f"trunc={stat.truncated} retained={len(raw)}"
                )

                return {
                    "engine": "scope",
                    "timestamp": time.time(),
                    "delivery": "usb_scope_rx",
                    "scope_profile": profile_id,
                    "scope_opt_mode": True,
                    "expected_samples": stat.bytes,
                    "retained_samples": len(raw),
                    "complete": len(raw) == stat.bytes,
                    "capture_confirmed": True,
                    "extraction_method": "proc_scope_slice",
                    "samples": samples,
                    "scope_rx_bytes": stat.bytes,
                    "scope_rx_pkts": stat.pkts,
                    "elapsed": time.monotonic() - started,
                    "status": kernel_text,
                    "raw": dump_text,
                    "session_log": str(session.path),
                }
            finally:
                self._cleanup(command, session)

    def _log(self, session, label: str, text: str) -> None:
        session.log_block(label, text or "")

    def _setup(self, command, session) -> None:
        for label, cmd in (
            ("lamode_reset", "bb lamode reset"),
            ("scope_reset", "bb lamode scope reset"),
            ("lamode_buf", "bb lamode buf 3"),
            ("opt_mode", "bb lamode opt_mode 1"),
            ("scope_stat_armed", "bb lamode scope stat"),
            ("set_fake_trig", "bb lamode set 1 0"),
            ("set_auto_print", "bb lamode set 2 0"),
            ("poll", "bb lamode poll 50"),
        ):
            if cancelled():
                raise HardwareError("Scope setup cancelled")
            self._log(session, label, command(cmd, timeout=LA_SETUP_TIMEOUT_S))

    def _trigger(self, command, session) -> str:
        if cancelled():
            raise HardwareError("Scope capture cancelled")
        with KernelLog() as capture_log:
            command(LA_MAC_TRIGGER_CMD, timeout=LA_TRIGGER_TIMEOUT_S)
        text = capture_log.text()
        self._log(session, "trigger_kernel", text)
        return text

    def _scope_stat(self, command, session):
        text = command("bb lamode scope stat", timeout=LA_SETUP_TIMEOUT_S)
        self._log(session, "scope_stat", text)
        return parse_scope_stat(text)

    def _extract_scope_bytes(self, command, session, total: int):
        probe = command(
            f"bb lamode scope slice 0 {min(SCOPE_SLICE_CHUNK, total)}",
            timeout=LA_CHUNK_TIMEOUT_S,
        )
        self._log(session, "scope_slice_probe", probe[:800])
        if not scope_slice_supported(probe):
            raise HardwareError("Driver missing bb lamode scope slice")

        chunks: list[bytes] = []
        raw_parts: list[str] = [probe]
        offset = 0
        chunks.append(parse_scope_slice_hex(probe))
        offset += len(chunks[-1])

        while offset < total:
            if cancelled():
                raise HardwareError("Scope slice extraction cancelled")
            count = min(SCOPE_SLICE_CHUNK, total - offset)
            text = command(
                f"bb lamode scope slice {offset} {count}",
                timeout=LA_CHUNK_TIMEOUT_S,
            )
            self._log(session, f"scope_slice_{offset}_{count}", text[:500])
            part = parse_scope_slice_hex(text)
            if not part:
                break
            chunks.append(part)
            raw_parts.append(text)
            offset += len(part)

        merged = b"".join(chunks)
        if len(merged) < total:
            session.log_line(
                f"scope_slice_short merged={len(merged)} expected={total}"
            )
        return merged, "\n".join(raw_parts)

    def _cleanup(self, command, session) -> None:
        for label, cmd in (
            ("cleanup_opt_mode", "bb lamode opt_mode 0"),
            ("cleanup_reset", "bb lamode reset"),
        ):
            try:
                self._log(
                    session,
                    label,
                    command(cmd, timeout=LA_CLEANUP_TIMEOUT_S),
                )
            except Exception as exc:
                session.log_line(f"cleanup_error_{label}={exc!r}")