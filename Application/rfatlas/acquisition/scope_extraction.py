"""Parse Phase038 bb lamode scope * proc responses."""

from __future__ import annotations

import re
from dataclasses import dataclass

_SCOPE_STAT = re.compile(
    r"\[Scope RX\]\s+bytes=(\d+)\s+pkts=(\d+)\s+truncated=(\d+)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class ScopeRxStat:
    bytes: int
    pkts: int
    truncated: int


def parse_scope_stat(text: str) -> ScopeRxStat | None:
    match = _SCOPE_STAT.search(text or "")
    if not match:
        return None
    return ScopeRxStat(
        bytes=int(match.group(1)),
        pkts=int(match.group(2)),
        truncated=int(match.group(3)),
    )


def parse_scope_slice_hex(text: str) -> bytes:
    if "ScopeDump_Start" not in text:
        return b""
    body = text.split("ScopeDump_Start", 1)[-1]
    if "ScopeDump_End" in body:
        body = body.split("ScopeDump_End", 1)[0]
    hex_chars = re.sub(r"[^0-9a-fA-F]", "", body)
    if len(hex_chars) % 2:
        hex_chars = hex_chars[:-1]
    if not hex_chars:
        return b""
    return bytes.fromhex(hex_chars)


def scope_slice_supported(probe_text: str) -> bool:
    return "[Scope slice]" in (probe_text or "") or "[Scope RX]" in (
        probe_text or ""
    )