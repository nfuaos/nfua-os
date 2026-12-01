#!/usr/bin/env python3
"""Draw the taskbar search button's magnifier as hand-built pixel art, one file per size:
  icons/search-taskbar_<size>.png        white ink, for the dark bar
  icons/search-taskbar-light_<size>.png  black ink, for the light bar
Every size the taskbar can ask for (0.4 x bar height, Small/Medium/Large/taller presets at
100/150/200 %) is drawn at that exact size, never scaled: the system shows hard pixels.

The ring is a pixel-centre test against two circles (outer radius R, inner R - w) whose centre
sits on the pixel grid's symmetry point, so the ring is 8-way symmetric; the two radii are nudged
(within +/-0.35 px) to the pair whose stroke is most even all the way round, judged by the
distance transform of the ring. The handle is a 45 degree staircase of (w + 1)-pixel rows on whole
pixels that starts inside the ring's stroke, so the join has no notch. No anti-aliasing.
Standard library only (zlib PNG writer). Run once; the PNGs are kept in the project."""
import math
import os
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SIZES = list(range(12, 49)) + [56, 64, 72, 80, 96]
INKS = {"search-taskbar": (255, 255, 255), "search-taskbar-light": (0, 0, 0)}


def stroke(s):
    """Stroke width in px: 1 to 25, 2 to 43 (2 at 32 and 40), then about s / 16."""
    return 1 if s <= 25 else 2 if s <= 43 else 3 if s <= 59 else 4 if s <= 75 else 5 if s <= 91 else 6


def ring(d, ro, ri):
    """Pixels of a ring in a d x d box: centre (d/2, d/2), pixel centres with ri <= dist < ro."""
    c = d / 2.0
    out = set()
    for y in range(d):
        for x in range(d):
            r = math.hypot(x + 0.5 - c, y + 0.5 - c)
            if ri <= r < ro:
                out.add((x, y))
    return out


def widths(px, hole):
    """Local stroke width at every ring pixel: distance to the nearest hole pixel plus distance
    to the nearest outside pixel, less one (a straight w-pixel stroke gives exactly w)."""
    outside = lambda q: q not in px and q not in hole
    res = []
    for (x, y) in px:
        di = do = 99.0
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                q = (x + dx, y + dy)
                r = math.hypot(dx, dy)
                if q in hole:
                    di = min(di, r)
                elif q not in px:
                    do = min(do, r)
        res.append(di + do - 1)
    return res


def closed(px, hole, d):
    """True when the ring shuts the hole off from the outside (no 4-neighbour leak) and is one
    8-connected piece."""
    for (x, y) in hole:
        for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if q not in hole and q not in px:
                return False
    todo, seen = [next(iter(px))], set()
    while todo:
        x, y = todo.pop()
        if (x, y) in seen:
            continue
        seen.add((x, y))
        todo += [(x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if (x + dx, y + dy) in px]
    return len(seen) == len(px)


def evenness(px, d, w, ri):
    """How uneven the stroke is: the thickest spot (a lump) counts most, then the spread; a
    ring that is not w thick at 3 / 6 / 9 / 12 o'clock or has a thin break is ruled out."""
    c = d / 2.0
    hole = {(x, y) for y in range(d) for x in range(d)
            if (x, y) not in px and math.hypot(x + 0.5 - c, y + 0.5 - c) < ri}
    ws = widths(px, hole)
    left = 0
    for x in range(d):
        if (x, d // 2) in px:
            left += 1
        elif left:
            break
    if left != w or not closed(px, hole, d):
        return 1e9
    return max(ws) * 2 + (max(ws) - min(ws)) + sum(abs(v - w * 1.1) for v in ws) / len(ws)


def magnifier(s):
    w = stroke(s)
    d = int(round(s * 0.53))              # outer ring diameter: 17 at 32, 21 at 40, 8-9 at 16
    if d < 7:
        d = 7
    best = None
    for i in range(-8, 3):
        for j in range(-6, 7):
            ro, ri = d / 2.0 + i * 0.05, d / 2.0 - w + j * 0.05
            px = ring(d, ro, ri)
            if any(x in (0, d - 1) for (x, y) in px) and all(
                    (x, y) in px or (x, d - 1 - y) in px for (x, y) in px):
                score = evenness(px, d, w, ri)
                if best is None or score < best[0] - 1e-9:
                    best = (score, px, ri)
    px, ri = set(best[1]), best[2]
    # handle: 45 degrees to the bottom-right, rows of w + 1 pixels centred on the diagonal x = y,
    # from inside the stroke (where the diagonal meets the ring's middle) out to the protrusion
    run = w + 1
    c = d / 2.0
    k0 = int(math.floor(c + (c - w / 2.0) / math.sqrt(2)))  # diagonal pixel in the stroke's middle
    prot = max(2, int(round(s * 0.16)))   # how far the handle reaches past the ring's box
    end = d - 1 + prot                     # last row / column of the glyph
    lo = -(run // 2)
    for y in range(k0 - w // 2, end + 1):
        for dx in range(lo, lo + run):
            x = y + dx
            if x <= end and math.hypot(x + 0.5 - c, y + 0.5 - c) >= ri:
                px.add((x, y))
    # the join: fill a pixel squeezed between the ring and the handle (a notch one pixel wide
    # in the angle where they meet), on both sides of the handle, so they meet in a clean fillet
    for _ in range(2):
        for y in range(k0 - w, k0 + 2 * w + 2):
            for x in range(k0 - w, k0 + 2 * w + 2):
                if (x, y) in px or math.hypot(x + 0.5 - c, y + 0.5 - c) < ri:
                    continue
                if ((x - 1, y) in px and (x + 1, y) in px) or ((x, y - 1) in px and (x, y + 1) in px):
                    px.add((x, y))
    ext = end + 1
    return px, ext, w


def png(path, s, pixels, rgb):
    raw = bytearray()
    for y in range(s):
        raw.append(0)
        for x in range(s):
            raw += bytes(rgb) + (b"\xff" if (x, y) in pixels else b"\x00")
    def chunk(t, data):
        return struct.pack(">I", len(data)) + t + data + struct.pack(">I", zlib.crc32(t + data) & 0xffffffff)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", s, s, 8, 6, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def glyph(s):
    """The magnifier's pixels placed in the s x s box: its bounding box centred, any odd
    leftover pixel going to the top / left (the ring is the visual weight)."""
    px, ext, w = magnifier(s)
    off = (s - ext) // 2
    return {(x + off, y + off) for (x, y) in px if 0 <= x + off < s and 0 <= y + off < s}


def main():
    os.makedirs(os.path.join(HERE, "icons"), exist_ok=True)
    for s in SIZES:
        g = glyph(s)
        for name, rgb in INKS.items():
            png(os.path.join(HERE, "icons", "%s_%d.png" % (name, s)), s, g, rgb)
    print("icons written: %d sizes x %d inks" % (len(SIZES), len(INKS)))


if __name__ == "__main__":
    if "--ascii" in sys.argv:
        for s in [int(a) for a in sys.argv[2:]] or (16, 24, 32, 40):
            g = glyph(s)
            print(s)
            for y in range(s):
                print("".join("@@" if (x, y) in g else "  " for x in range(s)))
    else:
        main()
