#!/usr/bin/env python3
"""Generate the app icon PNGs (no dependencies). Usage: make_icon.py OUTDIR"""
import math
import os
import struct
import sys
import zlib

SIZES = [86, 108, 128, 172]


def png(path, w, h, rgba):
    raw = b"".join(b"\x00" + bytes(rgba[y * w * 4:(y + 1) * w * 4]) for y in range(h))

    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.write(chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)))
        f.write(chunk(b"IDAT", zlib.compress(raw, 9)))
        f.write(chunk(b"IEND", b""))


def rounded_box(px, py, cx, cy, hw, hh, r):
    dx = abs(px - cx) - (hw - r)
    dy = abs(py - cy) - (hh - r)
    out = math.hypot(max(dx, 0), max(dy, 0))
    return out + min(max(dx, dy), 0) - r            # signed distance


def blend(dst, src, a):
    return [d * (1 - a) + s * a for d, s in zip(dst, src)]


def shade(u, v):
    """Colour at normalised coords u, v in [0, 1]. Returns (r, g, b, a)."""
    col = [0, 0, 0]
    alpha = 0.0
    # background circle (teal)
    dc = math.hypot(u - 0.5, v - 0.5) - 0.48
    if dc < 0:
        t = v
        col = [10 + 20 * t, 90 + 40 * t, 100 + 40 * t]
        alpha = 1.0
    # back card (offset, darker)
    if rounded_box(u, v, 0.52, 0.47, 0.28, 0.17, 0.04) < 0:
        col = [200, 205, 215]
    # front card
    if rounded_box(u, v, 0.44, 0.56, 0.28, 0.17, 0.04) < 0:
        t = (u + v) / 2
        col = [240 - 30 * t, 180 - 40 * t, 60 - 20 * t]
        if rounded_box(u, v, 0.29, 0.53, 0.055, 0.042, 0.012) < 0:      # chip
            col = [235, 225, 200]
        for x0 in (0.21, 0.33, 0.45):                                     # number
            if rounded_box(u, v, x0 + 0.045, 0.64, 0.045, 0.011, 0.01) < 0:
                col = [110, 70, 20]
    # padlock, bottom right
    if rounded_box(u, v, 0.70, 0.70, 0.11, 0.09, 0.02) < 0.012:
        col = [255, 255, 255]
        alpha = 1.0
        if rounded_box(u, v, 0.70, 0.70, 0.11, 0.09, 0.02) < 0:
            col = [30, 120, 125]
            if math.hypot(u - 0.70, v - 0.69) < 0.022 or (abs(u - 0.70) < 0.009 and 0.69 < v < 0.74):
                col = [255, 255, 255]
    ring = math.hypot(u - 0.70, v - 0.60)
    if abs(ring - 0.065) < 0.016 and v < 0.61:
        col = [255, 255, 255]
        alpha = 1.0
    return col, alpha


def render(size):
    ss = 4
    out = bytearray(size * size * 4)
    for y in range(size):
        for x in range(size):
            acc = [0.0, 0.0, 0.0]
            a_acc = 0.0
            for sy in range(ss):
                for sx in range(ss):
                    u = (x + (sx + 0.5) / ss) / size
                    v = (y + (sy + 0.5) / ss) / size
                    c, a = shade(u, v)
                    acc = [p + q * a for p, q in zip(acc, c)]
                    a_acc += a
            n = ss * ss
            i = (y * size + x) * 4
            if a_acc > 0:
                out[i:i + 3] = bytes(int(min(255, c / a_acc)) for c in acc)
            out[i + 3] = int(255 * a_acc / n)
    return out


def main():
    outdir = sys.argv[1] if len(sys.argv) > 1 else "icons"
    for s in SIZES:
        d = os.path.join(outdir, "%dx%d" % (s, s))
        os.makedirs(d, exist_ok=True)
        png(os.path.join(d, "harbour-cardwallet.png"), s, s, render(s))


if __name__ == "__main__":
    main()
