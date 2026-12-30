"""Uninterpreted scope buffer plotting helpers (not IQ)."""

from __future__ import annotations


def raw_buffer_word_series(
    samples: list[str],
) -> tuple[list[int], list[int]]:
    """Sample index vs 64-bit hex word as integer (no IQ decode)."""
    ys = [int(word, 16) for word in samples]
    xs = list(range(len(ys)))
    return xs, ys