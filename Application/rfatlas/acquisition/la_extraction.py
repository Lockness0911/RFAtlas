"""Logic analyser sample parsing and chunked proc extraction."""

from __future__ import annotations

import re
from dataclasses import dataclass

# os_dep/linux/rtw_proc.c — PHYDM_MSG_LEN
PHYDM_PROC_MSG_LEN = 80 * 24 * 4

# Typical line: "%08x%08x\n" plus dump framing in proc CNSL buffer.
LA_HEX_SAMPLE_LINE = re.compile(r"^[0-9a-fA-F]{16}\s*$")
LA_KERNEL_SAMPLE = re.compile(
    r"\[BB\]([0-9a-fA-F]{16})\s*$",
    re.MULTILINE,
)
SMP_NUM_RE = re.compile(r"smp_num=\((\d+)\)|smp_number\s*=\s*(\d+)", re.I)
LA_QUERY_OK_RE = re.compile(r"LA Query OK", re.I)
SLICE_HEADER_RE = re.compile(
    r"\[LA slice\]\s*(\d+)\.\.(\d+)\s+of\s+(\d+)",
    re.I,
)


@dataclass(frozen=True, slots=True)
class LaDumpParse:
    samples: list[str]
    dump_started: bool
    dump_ended: bool
    slice_start: int | None
    slice_end: int | None
    expected_in_slice: int | None


def capture_confirmed(text: str) -> bool:
    return LA_QUERY_OK_RE.search(text) is not None


def parse_smp_number(text: str) -> int | None:
    best: int | None = None
    for match in SMP_NUM_RE.finditer(text):
        value = match.group(1) or match.group(2)
        if value:
            candidate = int(value)
            if best is None or candidate > best:
                best = candidate
    return best


def _parse_dump_body(text: str) -> LaDumpParse:
    dump_started = "Dump_Start" in text
    dump_ended = "Dump_End" in text
    slice_start = None
    slice_end = None
    expected_in_slice = None
    slice_match = SLICE_HEADER_RE.search(text)
    if slice_match:
        slice_start = int(slice_match.group(1))
        slice_end = int(slice_match.group(2))
        expected_in_slice = slice_end - slice_start

    samples: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if LA_HEX_SAMPLE_LINE.fullmatch(stripped):
            samples.append(stripped.lower())

    return LaDumpParse(
        samples=samples,
        dump_started=dump_started,
        dump_ended=dump_ended,
        slice_start=slice_start,
        slice_end=slice_end,
        expected_in_slice=expected_in_slice,
    )


def parse_proc_dump(text: str) -> LaDumpParse:
    return _parse_dump_body(text)


def parse_kernel_dump(text: str) -> LaDumpParse:
    dump_started = "Dump_Start" in text
    dump_ended = "Dump_End" in text
    samples = [
        match.group(1).lower()
        for match in LA_KERNEL_SAMPLE.finditer(text)
    ]
    return LaDumpParse(
        samples=samples,
        dump_started=dump_started,
        dump_ended=dump_ended,
        slice_start=None,
        slice_end=None,
        expected_in_slice=None,
    )


def chunk_size_for_proc() -> int:
    """Samples per slice that fit in PHYDM proc CNSL buffer."""
    budget = PHYDM_PROC_MSG_LEN - 900
    per_line = 17
    return max(64, budget // per_line)


def merge_chunk_samples(chunks: list[list[str]]) -> list[str]:
    merged: list[str] = []
    for chunk in chunks:
        merged.extend(chunk)
    return merged


def capture_complete(
    *,
    retained: int,
    expected: int | None,
    dump_started: bool,
    dump_ended: bool,
) -> bool:
    if expected is None or expected <= 0:
        return False
    if not dump_started or not dump_ended:
        return False
    return retained == expected


def slice_export_supported(text: str) -> bool:
    return "[LA slice]" in text


def validate_chunk(
    parsed: LaDumpParse,
    *,
    offset: int,
    requested: int,
) -> None:
    if not parsed.dump_started or not parsed.dump_ended:
        raise ValueError("Logic analyser chunk missing Dump_Start/Dump_End")
    if parsed.slice_start is not None and parsed.slice_start != offset:
        raise ValueError(
            f"Slice offset mismatch: expected {offset}, got {parsed.slice_start}"
        )
    expected_count = min(requested, parsed.expected_in_slice or requested)
    if parsed.slice_end is not None and parsed.slice_start is not None:
        expected_count = parsed.slice_end - parsed.slice_start
    if len(parsed.samples) != expected_count:
        raise ValueError(
            f"Slice sample count mismatch: got {len(parsed.samples)}, "
            f"expected {expected_count}"
        )