#!/usr/bin/env python3
"""Draw the Odicoin app icon as a 1024x1024 PNG using only the stdlib."""
import math
import struct
import sys
import zlib

SIZE = 1024


def clamp(v, lo=0.0, hi=1.0):
    return lo if v < lo else hi if v > hi else v


def rounded_rect_alpha(x, y, half, radius):
    dx = abs(x + 0.5 - SIZE / 2) - (half - radius)
    dy = abs(y + 0.5 - SIZE / 2) - (half - radius)
    outside = math.hypot(max(dx, 0.0), max(dy, 0.0))
    dist = outside + min(max(dx, dy), 0.0) - radius
    return clamp(0.5 - dist)


def pixel(x, y):
    half = SIZE * 0.40
    radius = SIZE * 0.19
    bg_a = rounded_rect_alpha(x, y, half, radius)
    if bg_a <= 0:
        return (0, 0, 0, 0)

    # Warm orange gradient.
    t = clamp(y / (SIZE - 1))
    r = 250 - 24 * t
    g = 172 - 52 * t
    b = 60 - 38 * t

    # White ring ("O") with a soft shadow underneath.
    cx, cy = SIZE / 2, SIZE / 2
    d = math.hypot(x + 0.5 - cx, y + 0.5 - cy)
    ring_outer = SIZE * 0.245
    ring_inner = SIZE * 0.155
    ring_dist = abs(d - (ring_outer + ring_inner) / 2) - (ring_outer - ring_inner) / 2
    ring_a = clamp(0.5 - ring_dist)
    if ring_a > 0:
        sr = 124
        sg = 62
        sb = 14
        r = r * (1 - ring_a) + sr * ring_a
        g = g * (1 - ring_a) + sg * ring_a
        b = b * (1 - ring_a) + sb * ring_a

    # Top highlight inside the ring.
    if d < ring_inner - 2:
        hl = clamp(1.0 - abs((x + 0.5 - cx) / (SIZE * 0.002)) ** 2 - ((y + 0.5 - (cy - SIZE * 0.045)) / (SIZE * 0.055)) ** 2)
        if hl > 0:
            a = hl * 0.22
            r = r * (1 - a) + 255 * a
            g = g * (1 - a) + 255 * a
            b = b * (1 - a) + 255 * a

    return (int(clamp(r, 0, 255)), int(clamp(g, 0, 255)), int(clamp(b, 0, 255)), int(bg_a * 255))


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "icon_1024x1024.png"
    raw = bytearray()
    for y in range(SIZE):
        raw.append(0)  # filter type: None
        for x in range(SIZE):
            raw.extend(pixel(x, y))

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    with open(out, "wb") as f:
        f.write(png)
    print("wrote %s" % out)


if __name__ == "__main__":
    main()
