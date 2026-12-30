"""Shared LA buffer setup, trigger capture, and chunked extraction."""

from __future__ import annotations

import time
from dataclasses import dataclass

from rfatlas.acquisition.cancel import cancelled, clear_cancel
from rfatlas.acquisition.la_diagnostic_log import LaSessionLog
from rfatlas.acquisition.la_extraction import (
    capture_complete,
    capture_confirmed,
    chunk_size_for_proc,
    merge_chunk_samples,
    parse_kernel_dump,
    parse_proc_dump,
    parse_smp_number,
    slice_export_supported,
    validate_chunk,
)
from rfatlas.hardware.kernel_log import KernelLog
from rfatlas.hardware.privilege import privileged_argv
from rfatlas.hardware.subprocess_util import run_subprocess
from rfatlas.hardware.transport import HardwareError

LA_TRIGGER_TIMEOUT_S = 90.0
LA_CHUNK_TIMEOUT_S = 45.0
LA_SETUP_TIMEOUT_S = 60.0
LA_CLEANUP_TIMEOUT_S = 20.0

LA_MAC_TRIGGER_CMD = "bb lamode 1 1 0 1 195 0 0 0 7 0"
# BB And0 trigger, 400 us post-trigger window. Independent of MAC CRC OK.
# 195 us fires before the 256 KiB buffer wraps (~205 us at 160 MHz) and
# returns fewer than 32768 samples. 400 us lets the buffer wrap.
LA_BB_TRIGGER_CMD = "bb lamode 1 0 0 1 400 0 0 0 7 0"
LA_EXPECTED_SAMPLES = 32768


@dataclass(frozen=True, slots=True)
class LaCaptureParams:
    engine: str
    scope_opt_mode: bool
    trigger_cmd: str | None = None
    rtl_test_case: int | None = None
    not_stop_trig: bool = False
    log_subdir: str = "LA_Sessions"
    log_prefix: str = "la_session"
    profile_id: str | None = None


class LaCaptureEngine:

    def __init__(self, transport):
        self.transport = transport

    def run(self, params: LaCaptureParams) -> dict:
        started = time.monotonic()
        command = self.transport.command
        clear_cancel()

        with LaSessionLog(
            log_subdir=params.log_subdir,
            file_prefix=params.log_prefix,
        ) as session:
            session.log_line(f"engine={params.engine}")
            session.log_line(f"scope_opt_mode={int(params.scope_opt_mode)}")
            if params.profile_id:
                session.log_line(f"profile_id={params.profile_id}")
            if params.rtl_test_case is not None:
                session.log_line(f"rtl_test_case={params.rtl_test_case}")
            elif params.trigger_cmd:
                session.log_line(f"trigger_cmd={params.trigger_cmd}")
            session.log_line(
                f"not_stop_trig={int(params.not_stop_trig)}"
            )

            try:
                self._setup_hardware(command, session, params)
                capture_status, expected = self._run_hardware_capture(
                    command,
                    session,
                    params,
                )
                samples, extraction_method, raw_dump = self._extract_samples(
                    command,
                    session,
                    expected,
                )

                if cancelled():
                    raise HardwareError("LA extraction cancelled")

                if not samples or not any(
                    int(sample, 16) for sample in samples
                ):
                    raise HardwareError("No valid LA sample data")

                complete = capture_complete(
                    retained=len(samples),
                    expected=expected,
                    dump_started="Dump_Start" in raw_dump,
                    dump_ended="Dump_End" in raw_dump,
                )

                session.log_line(
                    f"capture_ok expected={expected} retained={len(samples)} "
                    f"complete={complete} method={extraction_method}"
                )

                return {
                    "engine": params.engine,
                    "timestamp": time.time(),
                    "sampling_mhz": 160,
                    "sample_width": 64,
                    "expected_samples": expected,
                    "retained_samples": len(samples),
                    "complete": complete,
                    "capture_confirmed": True,
                    "extraction_method": extraction_method,
                    "samples": samples,
                    "elapsed": time.monotonic() - started,
                    "status": capture_status,
                    "raw": raw_dump,
                    "session_log": str(session.path),
                    "scope_profile": params.profile_id,
                    "scope_opt_mode": params.scope_opt_mode,
                }

            finally:
                self._cleanup_hardware(command, session, params)

    def _log_command(self, session, label, response: str) -> None:
        session.log_block(label, response or "")

    def _setup_hardware(
        self,
        command,
        session,
        params: LaCaptureParams,
    ):
        if cancelled():
            raise HardwareError("LA setup cancelled")
        self._log_command(
            session,
            "lamode_reset",
            command("bb lamode reset", timeout=LA_SETUP_TIMEOUT_S),
        )
        allocation = command("bb lamode buf 3", timeout=LA_SETUP_TIMEOUT_S)
        self._log_command(session, "lamode_buf", allocation)
        if "MAC_BUF_alloc_success=1" not in allocation:
            raise HardwareError("LA buffer allocation failed")

        fake_trig = "bb lamode set 1 1" if params.not_stop_trig else "bb lamode set 1 0"
        opt = int(params.scope_opt_mode)
        for label, cmd in (
            ("opt_mode", f"bb lamode opt_mode {opt}"),
            ("set_fake_trig", fake_trig),
            ("set_auto_print", "bb lamode set 2 0"),
            ("poll", "bb lamode poll 50"),
            ("print_buff_capture", "bb lamode print buff 0"),
        ):
            if cancelled():
                raise HardwareError("LA setup cancelled")
            self._log_command(
                session, label, command(cmd, timeout=LA_SETUP_TIMEOUT_S)
            )

    def _run_hardware_capture(
        self,
        command,
        session,
        params: LaCaptureParams,
    ):
        if cancelled():
            raise HardwareError("LA capture cancelled")

        with KernelLog() as capture_log:
            if params.rtl_test_case is not None:
                command(
                    f"bb lamode rtl_test {params.rtl_test_case}",
                    timeout=LA_TRIGGER_TIMEOUT_S,
                )
            else:
                if not params.trigger_cmd:
                    raise HardwareError("LA trigger command missing")
                command(
                    params.trigger_cmd,
                    timeout=LA_TRIGGER_TIMEOUT_S,
                )

        capture_status = capture_log.text()
        self._log_command(session, "trigger_kernel", capture_status)

        if "Polling Fail" in capture_status:
            raise HardwareError("LA trigger timed out")

        if not capture_confirmed(capture_status):
            dmesg = run_subprocess(
                privileged_argv("dmesg"),
                timeout=20,
                check=False,
            )
            tail = dmesg.stdout or ""
            self._log_command(session, "dmesg_after_trigger", tail[-8000:])
            merged = f"{capture_status}\n{tail}"
            if not capture_confirmed(merged):
                raise HardwareError(
                    "LA completion not confirmed "
                    f"(see {session.path})"
                )
            capture_status = merged

        expected = parse_smp_number(capture_status)
        session.log_line(f"expected_samples={expected}")
        return capture_status, expected

    def _extract_samples(self, command, session, expected: int | None):
        if cancelled():
            raise HardwareError("LA extraction cancelled")

        self._log_command(
            session,
            "print_buff_extract",
            command("bb lamode print buff 1", timeout=LA_SETUP_TIMEOUT_S),
        )

        chunk_size = chunk_size_for_proc()
        if expected and expected > 0:
            try:
                return self._extract_proc_slices(
                    command,
                    session,
                    expected,
                    chunk_size,
                )
            except (HardwareError, ValueError) as exc:
                session.log_line(f"slice_extract_failed={exc}")

        proc_text = command(
            "bb lamode print all",
            timeout=LA_CHUNK_TIMEOUT_S,
        )
        self._log_command(session, "proc_print_all", proc_text)
        parsed = parse_proc_dump(proc_text)
        if parsed.samples and expected and len(parsed.samples) == expected:
            return parsed.samples, "proc_cnsl_all", proc_text

        return self._extract_kernel_fallback(command, session)

    def _extract_proc_slices(
        self,
        command,
        session,
        expected: int,
        chunk_size: int,
    ):
        chunks: list[list[str]] = []
        raw_parts: list[str] = []
        offset = 0

        probe = command(
            f"bb lamode print slice 0 {min(chunk_size, expected)}",
            timeout=LA_CHUNK_TIMEOUT_S,
        )
        self._log_command(session, "slice_probe", probe)
        if not slice_export_supported(probe):
            raise HardwareError(
                "Driver does not support bb lamode print slice"
            )

        parsed_probe = parse_proc_dump(probe)
        validate_chunk(
            parsed_probe,
            offset=0,
            requested=min(chunk_size, expected),
        )
        chunks.append(parsed_probe.samples)
        raw_parts.append(probe)
        offset += len(parsed_probe.samples)
        session.log_line(f"extract_progress={offset}/{expected}")

        while offset < expected:
            if cancelled():
                raise HardwareError("LA slice extraction cancelled")
            count = min(chunk_size, expected - offset)
            text = command(
                f"bb lamode print slice {offset} {count}",
                timeout=LA_CHUNK_TIMEOUT_S,
            )
            label = f"slice_{offset}_{count}"
            self._log_command(
                session,
                label,
                text[:500] + ("…" if len(text) > 500 else ""),
            )
            parsed = parse_proc_dump(text)
            validate_chunk(parsed, offset=offset, requested=count)
            if not parsed.samples:
                break
            chunks.append(parsed.samples)
            raw_parts.append(text)
            offset += len(parsed.samples)
            session.log_line(f"extract_progress={offset}/{expected}")

        merged = merge_chunk_samples(chunks)
        if len(merged) != expected:
            raise ValueError(
                f"Incomplete slice merge: {len(merged)} of {expected}"
            )

        return merged, "proc_cnsl_slice", "\n".join(raw_parts)

    def _extract_kernel_fallback(self, command, session):
        run_subprocess(
            privileged_argv("dmesg", "-C"),
            timeout=20,
            check=False,
        )
        command("bb lamode print buff 0", timeout=LA_SETUP_TIMEOUT_S)
        with KernelLog() as sample_log:
            command("bb lamode print all", timeout=LA_CHUNK_TIMEOUT_S)
        raw = sample_log.text()
        self._log_command(session, "kernel_fallback", raw[:2000])
        parsed = parse_kernel_dump(raw)
        if not parsed.samples:
            dmesg = run_subprocess(
                privileged_argv("dmesg"),
                timeout=20,
                check=False,
            )
            raw = dmesg.stdout or raw
            parsed = parse_kernel_dump(raw)
        return parsed.samples, "kernel_log_legacy", raw

    def _cleanup_hardware(
        self,
        command,
        session,
        params: LaCaptureParams,
    ):
        for label, cmd in (
            ("cleanup_not_stop", "bb lamode set 1 0"),
            ("cleanup_opt_mode", "bb lamode opt_mode 0"),
            ("cleanup_reset", "bb lamode reset"),
        ):
            try:
                self._log_command(
                    session,
                    label,
                    command(cmd, timeout=LA_CLEANUP_TIMEOUT_S),
                )
            except Exception as exc:
                session.log_line(f"cleanup_error_{label}={exc!r}")