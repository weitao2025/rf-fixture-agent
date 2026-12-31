"""Generate the application icon without third-party imaging libraries.

The icon is a 256x256 PNG embedded in an ICO container (supported by every
Windows version this tool targets).  It draws a blue rounded square with a
white RF signal mark: a source dot with three radiating arcs and a pad trace.
Run ``python scripts/make_icon.py`` to regenerate ``assets/app.ico``.
"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path


SIZE = 256
SUPERSAMPLE = 3


def _rounded_rect_alpha(x: float, y: float, inset: float, radius: float) -> float:
    half_w = SIZE / 2.0 - inset
    half_h = SIZE / 2.0 - inset
    qx = abs(x - SIZE / 2.0) - (half_w - radius)
    qy = abs(y - SIZE / 2.0) - (half_h - radius)
    outside = math.hypot(max(qx, 0.0), max(qy, 0.0))
    inside = min(max(qx, qy), 0.0)
    signed_distance = outside + inside - radius
    return max(0.0, min(1.0, 0.5 - signed_distance))


def _arc_distance(x: float, y: float, cx: float, cy: float, radius: float, half_angle_deg: float) -> float:
    dx, dy = x - cx, y - cy
    angle = math.degrees(math.atan2(dy, dx))
    if abs(angle) <= half_angle_deg:
        return abs(math.hypot(dx, dy) - radius)
    # Closest distance to the two rounded end caps.
    rad = math.radians(half_angle_deg)
    ex = cx + radius * math.cos(rad)
    ey = cy + radius * math.sin(rad)
    ey2 = cy - radius * math.sin(rad)
    return min(math.hypot(x - ex, y - ey), math.hypot(x - ex, y - ey2))


def _pixel(x: float, y: float) -> tuple[int, int, int, int]:
    # Background: rounded square in brand blue.
    bg_alpha = _rounded_rect_alpha(x, y, 10.0, 44.0)
    if bg_alpha <= 0.0:
        return (0, 0, 0, 0)
    r, g, b = 23, 92, 211

    mark_alpha = 0.0
    # Source dot
    dot = math.hypot(x - 74.0, y - 128.0)
    mark_alpha = max(mark_alpha, max(0.0, min(1.0, 20.0 - dot + 0.5)))
    # Radiating arcs (right side)
    for radius, stroke in ((54.0, 11.0), (92.0, 12.0), (130.0, 12.0)):
        distance = _arc_distance(x, y, 74.0, 128.0, radius, 52.0)
        mark_alpha = max(mark_alpha, max(0.0, min(1.0, stroke / 2.0 - distance + 0.5)))
    # Trace to a test pad on the right
    if 150.0 <= x <= 196.0 and abs(y - 128.0) <= 6.0:
        mark_alpha = max(mark_alpha, 1.0)
    pad = math.hypot(x - 206.0, y - 128.0)
    mark_alpha = max(mark_alpha, max(0.0, min(1.0, 22.0 - pad + 0.5)))

    if mark_alpha > 0.0:
        blend = mark_alpha
        r = int(round(r * (1 - blend) + 255 * blend))
        g = int(round(g * (1 - blend) + 255 * blend))
        b = int(round(b * (1 - blend) + 255 * blend))
    return (r, g, b, int(round(255 * bg_alpha)))


def _render_png(size: int) -> bytes:
    scale = SUPERSAMPLE
    raw = bytearray()
    for py in range(size):
        raw.append(0)
        for px in range(size):
            r = g = b = a = 0.0
            for sy in range(scale):
                for sx in range(scale):
                    x = px + (sx + 0.5) / scale
                    y = py + (sy + 0.5) / scale
                    pr, pg, pb, pa = _pixel(x, y)
                    r += pr * pa
                    g += pg * pa
                    b += pb * pa
                    a += pa
            count = scale * scale
            alpha = a / count
            if a > 0:
                r_out = int(round(r / a))
                g_out = int(round(g / a))
                b_out = int(round(b / a))
            else:
                r_out = g_out = b_out = 0
            raw.extend((r_out, g_out, b_out, int(round(alpha))))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


def _render_ico(png: bytes) -> bytes:
    # ICONDIR: reserved=0, type=1 (icon), count=1
    header = struct.pack("<HHH", 0, 1, 1)
    # ICONDIRENTRY: width=0 (256), height=0 (256), colors=0, reserved=0,
    # planes=1, bitcount=32, bytes=len(png), offset=6+16
    entry = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png), 22)
    return header + entry + png


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    output = root / "assets" / "app.ico"
    output.parent.mkdir(parents=True, exist_ok=True)
    png = _render_png(SIZE)
    output.write_bytes(_render_ico(png))
    print(f"icon written: {output} ({output.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
