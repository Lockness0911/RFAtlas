#!/usr/bin/env python3
"""Generate original RF Atlas waveform branding assets."""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIZES = (16, 24, 32, 48, 64, 128, 256)


def _png(width: int, height: int, rgba: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + rgba[y * width * 4 : (y + 1) * width * 4] for y in range(height))
    return b"".join(
        [
            b"\x89PNG\r\n\x1a\n",
            chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)),
            chunk(b"IDAT", zlib.compress(raw, 9)),
            chunk(b"IEND", b""),
        ]
    )


def _draw(size: int) -> bytes:
    pixels = bytearray(size * size * 4)
    radius = max(2, size // 8)
    cx = (size - 1) / 2.0
    cy = (size - 1) / 2.0

    def put(x: int, y: int, r: int, g: int, b: int, a: int = 255) -> None:
        if 0 <= x < size and 0 <= y < size:
            i = (y * size + x) * 4
            pixels[i : i + 4] = bytes((r, g, b, a))

    def blend(x: int, y: int, r: int, g: int, b: int, a: float) -> None:
        if not (0 <= x < size and 0 <= y < size) or a <= 0:
            return
        i = (y * size + x) * 4
        src_a = max(0.0, min(1.0, a))
        dst_a = pixels[i + 3] / 255.0
        out_a = src_a + dst_a * (1.0 - src_a)
        if out_a <= 0:
            return
        for c, src in enumerate((r, g, b)):
            dst = pixels[i + c]
            pixels[i + c] = int((src * src_a + dst * dst_a * (1.0 - src_a)) / out_a)
        pixels[i + 3] = int(out_a * 255)

    for y in range(size):
        for x in range(size):
            dx = min(x, size - 1 - x)
            dy = min(y, size - 1 - y)
            inside = dx >= radius or dy >= radius or (radius - dx) ** 2 + (radius - dy) ** 2 <= radius ** 2
            if not inside:
                continue
            shade = 18 + int(10 * (y / max(1, size - 1)))
            put(x, y, 8, 22 + shade // 3, 36 + shade // 2, 255)

    # Spectrum bars behind the waveform.
    bars = 7 if size >= 32 else 5
    margin = max(2, size // 8)
    usable = size - 2 * margin
    bar_w = max(1, usable // (bars * 2))
    for i in range(bars):
        height = int((0.22 + 0.38 * abs(math.sin(i * 0.9 + 0.4))) * size)
        x0 = margin + i * (usable // bars) + bar_w // 2
        y0 = size - margin - height
        for y in range(y0, size - margin):
            for x in range(x0, min(size - margin, x0 + bar_w)):
                blend(x, y, 36, 168, 196, 0.35)

    # Primary RF waveform.
    thickness = max(1, size // 28)
    amp = size * 0.18
    mid = cy + size * 0.02
    prev = None
    for x in range(margin, size - margin):
        t = (x - margin) / max(1, size - 2 * margin)
        y = mid + math.sin(t * math.pi * 3.0) * amp * (0.72 + 0.28 * math.cos(t * math.pi))
        if prev is not None:
            x1, y1 = prev
            steps = max(1, int(abs(x - x1) + abs(y - y1)))
            for s in range(steps + 1):
                px = int(round(x1 + (x - x1) * s / steps))
                py = int(round(y1 + (y - y1) * s / steps))
                for oy in range(-thickness, thickness + 1):
                    for ox in range(-thickness, thickness + 1):
                        if ox * ox + oy * oy <= thickness * thickness:
                            blend(px + ox, py + oy, 92, 232, 255, 0.95)
        prev = (x, y)

    # Small carrier pip.
    pip_r = max(1, size // 18)
    pip_x = int(size * 0.78)
    pip_y = int(size * 0.28)
    for y in range(pip_y - pip_r, pip_y + pip_r + 1):
        for x in range(pip_x - pip_r, pip_x + pip_r + 1):
            if (x - pip_x) ** 2 + (y - pip_y) ** 2 <= pip_r ** 2:
                blend(x, y, 124, 255, 178, 0.95)
    return bytes(pixels)


def _ico(images: list[tuple[int, bytes]]) -> bytes:
    count = len(images)
    offset = 6 + 16 * count
    entries = []
    payloads = []
    for size, png in images:
        entries.append(
            struct.pack(
                "<BBBBHHII",
                0 if size >= 256 else size,
                0 if size >= 256 else size,
                0,
                0,
                1,
                32,
                len(png),
                offset,
            )
        )
        payloads.append(png)
        offset += len(png)
    return b"".join([struct.pack("<HHH", 0, 1, count), *entries, *payloads])


def main() -> None:
    HERE.mkdir(parents=True, exist_ok=True)
    images = []
    for size in SIZES:
        rgba = _draw(size)
        png = _png(size, size, rgba)
        (HERE / f"rfatlas-{size}.png").write_bytes(png)
        images.append((size, png))
    (HERE / "rfatlas.ico").write_bytes(_ico(images))
    (HERE / "rfatlas.png").write_bytes((HERE / "rfatlas-256.png").read_bytes())
    print(f"wrote {HERE / 'rfatlas.ico'}")


if __name__ == "__main__":
    main()
