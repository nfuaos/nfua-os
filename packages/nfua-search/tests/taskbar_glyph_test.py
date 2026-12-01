#!/usr/bin/env python3
"""The taskbar search button's magnifier (tools/make_icons.py): one hand-built file per size the
taskbar can ask for, white for the dark bar and black for the light bar, hard pixels only (alpha 0
or 255, no blur), the same shape in both inks, a ring of the stroke the size calls for, symmetric
about the handle's 45 degree line where the handle is an odd number of pixels wide, and the files
in the project are exactly what the generator draws. Standard library only, no screen."""
import os
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import make_icons  # noqa: E402

PASS, FAIL = 0, []


def ok(cond, what):
    global PASS
    if cond:
        PASS += 1
    else:
        FAIL.append(what)
        print("FAIL", what)


def read_png(path):
    """(width, height, rows of (r, g, b, a)) of an 8-bit RGBA, non-interlaced PNG."""
    data = open(path, "rb").read()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat = 8, b""
    w = h = 0
    while pos < len(data):
        n, t = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        if t == b"IHDR":
            w, h, depth, ctype = struct.unpack(">IIBB", body[:10])
            assert depth == 8 and ctype == 6, "RGBA 8-bit expected"
        elif t == b"IDAT":
            idat += body
        pos += 12 + n
    raw, rows, prev = zlib.decompress(idat), [], bytearray(w * 4)
    for y in range(h):
        f, line = raw[y * (w * 4 + 1)], bytearray(raw[y * (w * 4 + 1) + 1:(y + 1) * (w * 4 + 1)])
        for i in range(len(line)):
            a = line[i - 4] if i >= 4 else 0
            b = prev[i]
            c = prev[i - 4] if i >= 4 else 0
            if f == 1:
                line[i] = (line[i] + a) & 255
            elif f == 2:
                line[i] = (line[i] + b) & 255
            elif f == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append([tuple(line[i:i + 4]) for i in range(0, len(line), 4)])
        prev = line
    return w, h, rows


# every size the taskbar can ask for: 0.4 x the bar height (30 / 40 / 48 / 60) and the Win11 presets
# (16 / 20 / 24) at 100 / 150 / 200 %, plus the sizes the coordinator listed
needed = {12, 16, 18, 20, 24, 28, 30, 32, 36, 38, 40, 48, 64, 96}
ok(needed <= set(make_icons.SIZES), "every needed size is drawn")
for s in make_icons.SIZES:
    masks = {}
    for name, rgb in make_icons.INKS.items():
        path = os.path.join(ROOT, "icons", "%s_%d.png" % (name, s))
        if not os.path.exists(path):
            ok(False, "%s exists" % path)
            continue
        w, h, rows = read_png(path)
        ok((w, h) == (s, s), "%s is %dx%d" % (path, s, s))
        alphas = {px[3] for row in rows for px in row}
        ok(alphas <= {0, 255}, "%s: hard pixels only (alpha %s)" % (path, sorted(alphas)))
        ok(all(px[:3] == rgb for row in rows for px in row if px[3]), "%s: ink %s" % (path, rgb))
        masks[name] = {(x, y) for y, row in enumerate(rows) for x, px in enumerate(row) if px[3]}
    if len(masks) != 2:
        continue
    m = masks["search-taskbar"]
    ok(m == masks["search-taskbar-light"], "%d: same shape in both inks" % s)
    ok(m == make_icons.glyph(s), "%d: the file is what tools/make_icons.py draws" % s)
    w = make_icons.stroke(s)
    # the ring's left side at its middle row is exactly w pixels thick
    ys = sorted({y for (x, y) in m})
    xs = sorted({x for (x, y) in m})
    top = ys[0]
    left = xs[0]
    col = [y for (x, y) in m if x == left]
    mid = (min(col) + max(col)) // 2
    run = 0
    while (left + run, mid) in m:
        run += 1
    ok(run == w, "%d: ring stroke %d at 9 o'clock (got %d)" % (s, w, run))
    ok(0 < top and 0 < left and max(xs) < s - 1 and max(ys) < s - 1, "%d: a clear 1 px margin" % s)
    if (w + 1) % 2 == 1:      # odd-width handle: the whole glyph mirrors about the 45 degree line
        ok(m == {(y - top + left, x - left + top) for (x, y) in m}, "%d: symmetric about the handle's line" % s)
    # the ring is closed: the hole does not leak to the outside (flood fill from the corner)
    seen, todo = set(), [(0, 0)]
    while todo:
        x, y = todo.pop()
        if (x, y) in seen or (x, y) in m or not (0 <= x < s and 0 <= y < s):
            continue
        seen.add((x, y))
        todo += [(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)]
    ok(len(seen) + len(m) < s * s, "%d: the ring is closed" % s)

print("%d checks passed, %d failed" % (PASS, len(FAIL)))
sys.exit(1 if FAIL else 0)
