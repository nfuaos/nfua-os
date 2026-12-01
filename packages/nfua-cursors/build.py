#!/usr/bin/env python3
"""Build NFUA Cursors: render every SVG source at every size and write two Xcursor themes.

    python3 build.py                         both themes into build/ (+ the preview sheet)
    python3 build.py --accent '#e81123'      another colour for the busy ring
    python3 build.py --variant dark --sizes 24,48 --out /tmp/x --writer python --no-preview
    python3 build.py --busy-style ring       the turning ring instead of the 3 x 3 squares

Output (per variant): <out>/<Theme>/index.theme, <out>/<Theme>/LICENSE, <out>/<Theme>/cursors/
(one Xcursor file per shape + a relative symlink per alias name), and <out>/build-info.json
(what was built: sizes, frames, hot spots, busy style). The preview sheets and the animations of
the busy cursors (GIF and APNG): <out>/preview/.

Busy style: `wait` and `progress` come in two styles (cursors.json "styles", default
"busy_style"): "grid" = the NFUA 3 x 3 squares, the centre in the accent and a short comet of lit
squares going round; "ring" = a turning ring with an accent head.

How a picture is made (see tools/draw.py for the conventions of the sources): the source's
24-unit grid is scaled to the size; straight edges of shapes are moved onto whole pixels
("snapped"), the outline width is a whole number of pixels for each size (cursors.json
"outline"), and the result is rendered by librsvg through GdkPixbuf. Xcursor files are written
by xcursorgen when it is installed (--writer auto), else by the small writer below.

Needs: Python 3, PyGObject with GdkPixbuf 2 and its SVG loader (librsvg); optional: xcursorgen,
Pillow (preview sheet only). The Unlicense: see LICENSE.
"""
import argparse
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.realpath(__file__))
# the SVG sources (NFUA art, CC0 1.0): artwork/<variant>/<shape>.svg (src/ until 2026-11-27; the
# release licence check classes pictures under artwork/ as NFUA art)
SOURCES = "artwork"
SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)
PASSES = ("sil", "halo", "body", "mark", "ink", "accent")
XCURSOR_IMAGE = 0xFFFD0002
ALPHA_SOLID = 128            # a pixel at least half covered counts as part of the picture


class BuildError(Exception):
    pass


# ---------------------------------------------------------------------------- data
def load_data(path=None):
    with open(path or os.path.join(HERE, "cursors.json"), encoding="utf-8") as f:
        data = json.load(f)
    return data


def outline_px(data, size):
    table = data.get("outline", {})
    if str(size) in table:
        return int(table[str(size)])
    return max(1, int(math.floor(size / 32.0 + 0.5)))


def styles_of(data):
    """The busy styles the data knows (from the shapes that have "styles")."""
    out = []
    for e in data["cursors"].values():
        for st in e.get("styles", {}):
            if st not in out:
                out.append(st)
    return out


def entry_for(data, name, style=None):
    """(the entry of a shape for this busy style, its source name). A shape without "styles"
    is its own source."""
    entry = dict(data["cursors"][name])
    styles = entry.pop("styles", None)
    if not styles:
        return entry, name
    st = dict(styles[style or data.get("busy_style") or next(iter(styles))])
    source = st.pop("source")
    entry.update(st)
    return entry, source


def sources_of(data):
    """Every source file name the data refers to (all styles)."""
    out = []
    for name, e in data["cursors"].items():
        if e.get("styles"):
            out += [st["source"] for st in e["styles"].values()]
        else:
            out.append(name)
    return out


def frames_of(entry):
    fr = entry.get("frames")
    return (int(fr["count"]), int(fr["delay"])) if fr else (1, 0)


def alias_map(data):
    """{name: shape} for every alias; errors when a name is used twice or shadows a shape."""
    shapes = set(data["cursors"])
    out = {}
    for shape, entry in data["cursors"].items():
        for a in entry.get("aliases", []):
            if a in shapes:
                raise BuildError("alias %r of %r is itself a shape" % (a, shape))
            if a in out:
                raise BuildError("alias %r used by %r and %r" % (a, out[a], shape))
            if "/" in a or a.startswith("."):
                raise BuildError("bad alias name %r" % a)
            out[a] = shape
    return out


# ---------------------------------------------------------------------------- hinting
TOKEN = re.compile(r"[MLHVCQAZmlhvcqaz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "Q": 4, "A": 7, "Z": 0}


def round_half_up(v):
    return int(math.floor(v + 0.5))


def snap(v, off):
    """The nearest value of the form n + off (off 0: pixel edges, 0.5: pixel centres)."""
    return math.floor(v - off + 0.5) + off


def fmt(v):
    s = ("%.4f" % v).rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def sym_snapper(cx, cy, stem, k, stroke=False):
    """Snapping for a "sym" group (a figure symmetric about the point cx, cy, like the resize
    arrows): (snap x, snap y). Its stem, `stem` units wide, gets t = round(stem * k) whole pixels.
    When t is odd the centre goes onto the middle of a pixel, when even onto a pixel corner;
    every other coordinate goes onto a whole pixel at a whole number of pixels from the stem's
    edge, measured from the centre outwards, so the figure stays exactly symmetric about its
    centre at every size (plain rounding shifts one side by a pixel at 32 / 64 / 72 px).
    stroke: the points are the centre line of a stroke `stem` units thick (the text beam): they
    go a whole number of pixels from the centre, so they keep its kind of place (pixel middles
    when t is odd, corners when even) and every part of the stroke is t pixels thick, crisp."""
    t = max(1, round_half_up(stem * k))
    odd = t % 2

    def axis(c):
        a = math.floor(c * k + 1e-9) + (0.5 if odd else 0.0)

        def f(v):
            dv = v - c * k
            if abs(dv) < 1e-9:
                return a
            m = abs(dv)
            if stroke:
                g = round_half_up(m)
            else:
                g = (math.floor(m + 1e-9) + 0.5) if odd else max(1, round_half_up(m))
            return a + (g if dv > 0 else -g)
        return f
    return axis(cx), axis(cy)


def finger_row(spec, k):
    """A row of equal fingers beside the index finger (data-row "<index right> <index width> <gap>
    <width> <count>", units; index width 0: the first value is the first finger's left edge, the
    open and closed hands), laid out per size as a whole: (centre x of each finger, the row's
    right edge) in pixels. The index finger's right edge R is where its stroke lands (its centre
    line snapped as any stroke of that width); each finger is round(width k) pixels, each gap
    round(pitch k - finger) (at least 1), so all gaps (the dark lines, also the one beside the
    index finger) are equal."""
    right, index, gap, width, count = (float(v) for v in spec.split())
    t = max(1, round_half_up(width * k))
    g = max(1, round_half_up((gap + width) * k - t))
    if index > 0:
        ti = max(1, round_half_up(index * k))
        R = snap((right - index / 2.0) * k, 0.5 if ti % 2 else 0.0) + ti / 2.0
    else:                                   # no index finger: RIGHT is the first finger's left edge
        R = snap(right * k, 0.0) - g
    centres = [R + g + j * (t + g) + t / 2.0 for j in range(int(count))]
    return centres, R + int(count) * (g + t)


def rim_px(el, k, w):
    """The width of a silhouette / halo pass: the outline w, or data-rim units (at least one
    pixel; the text beam's thin rim)."""
    rim = el.get("data-rim")
    return w if rim is None else max(1, round_half_up(float(rim) * k))


KEEP_DEGREES = 0.3          # data-keep: an edge turned by more than this is put back on its drawn direction


def hint_path(text, k, off, free, meet=(), sym=None, keep=()):
    """Scale path data by k and move its points onto the grid n + off (not when free).
    Absolute commands only (tools/draw.py writes nothing else).
    meet: indices of M / L points (0 = the first) that are not snapped themselves but put where
    the line from the point before (in its drawn direction) crosses the line to the point after:
    a corner between two slanted edges then keeps both slopes when its neighbours were moved.
    keep: indices of M / L points that are snapped like any other, except where snapping turns
    the edge from the point before by more than KEEP_DEGREES: there they are placed as a meet
    corner (the arrow's tail end at 36 px, where its two edges would otherwise not be parallel;
    at every size where snapping keeps the direction nothing changes).
    sym: (snap x, snap y) from sym_snapper, used instead of the grid n + off."""
    toks = TOKEN.findall(text)
    out, i, cmd = [], 0, None
    verts = []                  # [out index, command, scaled point, snapped point] of M / L points
    raw = (0.0, 0.0)            # scaled, not snapped
    cur = (0.0, 0.0)            # snapped
    start_raw = start_cur = (0.0, 0.0)

    def SX(v):
        return v if free else (sym[0](v) if sym else snap(v, off))

    def SY(v):
        return v if free else (sym[1](v) if sym else snap(v, off))

    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            if t.islower():
                raise BuildError("relative path commands are not supported: %r" % t)
            cmd = t
            i += 1
            if cmd == "Z":
                out.append("Z")
                raw, cur = start_raw, start_cur
                continue
        elif cmd is None:
            raise BuildError("path data does not start with a command")
        n = ARGS[cmd]
        vals = [float(v) for v in toks[i:i + n]]
        if len(vals) != n:
            raise BuildError("path data ends early after %s" % cmd)
        i += n
        if cmd in "ML":
            r = (vals[0] * k, vals[1] * k)
            c = (SX(r[0]), SY(r[1]))
            out.append("%s %s %s" % (cmd, fmt(c[0]), fmt(c[1])))
            verts.append([len(out) - 1, cmd, r, c])
            if cmd == "M":
                start_raw, start_cur = r, c
                cmd = "L"                     # implicit lines after a move
        elif cmd == "H":
            r = (vals[0] * k, raw[1])
            c = (SX(r[0]), cur[1])
            out.append("H %s" % fmt(c[0]))
        elif cmd == "V":
            r = (raw[0], vals[0] * k)
            c = (cur[0], SY(r[1]))
            out.append("V %s" % fmt(c[1]))
        elif cmd == "C":
            r = (vals[4] * k, vals[5] * k)
            c = (SX(r[0]), SY(r[1]))
            d0 = (cur[0] - raw[0], cur[1] - raw[1])
            d1 = (c[0] - r[0], c[1] - r[1])
            out.append("C %s %s %s %s %s %s" % (fmt(vals[0] * k + d0[0]), fmt(vals[1] * k + d0[1]),
                                                fmt(vals[2] * k + d1[0]), fmt(vals[3] * k + d1[1]),
                                                fmt(c[0]), fmt(c[1])))
        elif cmd == "Q":
            r = (vals[2] * k, vals[3] * k)
            c = (SX(r[0]), SY(r[1]))
            dm = ((cur[0] - raw[0] + c[0] - r[0]) / 2, (cur[1] - raw[1] + c[1] - r[1]) / 2)
            out.append("Q %s %s %s %s" % (fmt(vals[0] * k + dm[0]), fmt(vals[1] * k + dm[1]), fmt(c[0]), fmt(c[1])))
        elif cmd == "A":
            r = (vals[5] * k, vals[6] * k)
            c = (SX(r[0]), SY(r[1]))
            chord_raw = math.hypot(r[0] - raw[0], r[1] - raw[1])
            chord = math.hypot(c[0] - cur[0], c[1] - cur[1])
            ratio = chord / chord_raw if chord_raw > 1e-9 else 1.0
            out.append("A %s %s %s %d %d %s %s" % (fmt(vals[0] * k * ratio), fmt(vals[1] * k * ratio), fmt(vals[2]),
                                                   int(vals[3]), int(vals[4]), fmt(c[0]), fmt(c[1])))
        raw, cur = r, c
    for m in ([] if free else keep):
        if not 0 <= m < len(verts) or len(verts) < 3:
            raise BuildError("data-keep %d: no such corner" % m)
        _ia, _ca, ra, ca = verts[(m - 1) % len(verts)]
        _iv, _cv, rv, sv = verts[m]
        drawn = math.atan2(rv[1] - ra[1], rv[0] - ra[0])
        got = math.atan2(sv[1] - ca[1], sv[0] - ca[0])
        turn = abs((got - drawn + math.pi) % (2 * math.pi) - math.pi)
        if math.degrees(turn) > KEEP_DEGREES and m not in meet:
            meet = list(meet) + [m]
    for m in ([] if free else meet):
        if not 0 <= m < len(verts) or len(verts) < 3:
            raise BuildError("data-meet %d: no such corner" % m)
        _ia, _ca, ra, ca = verts[(m - 1) % len(verts)]
        iv, cv, rv, _sv = verts[m]
        _ib, _cb, rb, cb = verts[(m + 1) % len(verts)]
        d1 = (rv[0] - ra[0], rv[1] - ra[1])
        d2 = (rb[0] - rv[0], rb[1] - rv[1])
        det = d2[0] * d1[1] - d1[0] * d2[1]
        if abs(det) < 1e-9:
            continue                                   # parallel edges: keep the snapped point
        ex, ey = cb[0] - ca[0], cb[1] - ca[1]
        tt = (d2[0] * ey - d2[1] * ex) / det
        out[iv] = "%s %s %s" % (cv, fmt(ca[0] + tt * d1[0]), fmt(ca[1] + tt * d1[1]))
    return " ".join(out)


def _classes(el):
    return (el.get("class") or "").split()


def grid_geometry(el, size, w, grid=24):
    """Place of a 3 x 3 grid group at this size: (x0, y0, cell, gap) in whole pixels. Every
    square gets the same size and every gap the same width; the group stays inside the picture
    together with its outline."""
    k = size / float(grid)
    cell = max(1, round_half_up(float(el.get("data-cell")) * k))
    gap = max(1, round_half_up(float(el.get("data-gap")) * k))
    n = 3 * cell + 2 * gap
    x0 = round_half_up(float(el.get("data-cx")) * k - n / 2.0)
    y0 = round_half_up(float(el.get("data-cy")) * k - n / 2.0)
    x0 = min(max(x0, w), size - w - n)
    y0 = min(max(y0, w), size - w - n)
    return x0, y0, cell, gap


def step_opacity(step, steps, frame, count, trail, lead):
    """How lit square `step` (0..steps-1 on the way round) is in this frame: the head goes round
    once in `count` frames; behind it the trail values (linear between whole squares); the square
    in front fades in over the last `lead` squares before the head reaches it."""
    p = steps * float(frame) / count
    d = (p - step) % steps
    if d < len(trail):
        lo = int(math.floor(d))
        hi = trail[lo + 1] if lo + 1 < len(trail) else 0.0
        return trail[lo] + (hi - trail[lo]) * (d - lo)
    if lead and d > steps - lead:
        return trail[0] * (d - (steps - lead)) / lead
    return 0.0


def hint_tree(root, size, w, accent, frame=0, count=1, grid=24):
    """The source tree turned into the picture for one size and frame (in place)."""
    k = size / float(grid)
    angle = 360.0 * frame / count if count > 1 else 0.0

    def place_grid(g):
        x0, y0, cell, gap = grid_geometry(g, size, w, grid)
        n = 3 * cell + 2 * gap
        trail = [float(v) for v in (g.get("data-trail") or "1").split()]
        lead = float(g.get("data-lead") or 0)
        for r in g:
            if r.tag.split("}")[-1] != "rect":
                continue
            if r.get("data-frame"):
                x, y, wd = x0, y0, n
            else:
                x = x0 + int(r.get("data-col")) * (cell + gap)
                y = y0 + int(r.get("data-row")) * (cell + gap)
                wd = cell
            for a, v in (("x", x), ("y", y), ("width", wd), ("height", wd)):
                r.set(a, str(v))
            if "step" in _classes(r):
                op = step_opacity(int(r.get("data-step")), 8, frame, count if count > 1 else 1, trail, lead)
                r.set("fill-opacity", fmt(op))

    def walk(el, free, sym=None):
        tag = el.tag.split("}")[-1]
        cls = _classes(el)
        free = free or "free" in cls or "spin" in cls
        if tag == "g" and "sym" in cls:
            sym = (float(el.get("data-cx")), float(el.get("data-cy")), float(el.get("data-stem")))
        if tag == "g" and "spin" in cls:
            cx, cy = float(el.get("data-cx")) * k, float(el.get("data-cy")) * k
            if angle:
                el.set("transform", "rotate(%s %s %s)" % (fmt(angle), fmt(cx), fmt(cy)))
        if tag == "g" and "grid" in cls:
            place_grid(el)
            for r in el:
                kind = next((c for c in _classes(r) if c in PASSES), None)
                if kind in ("sil", "halo"):
                    r.set("stroke-width", str(2 * w))
            return
        if tag in ("path", "circle"):
            kind = next((c for c in cls if c in PASSES), None)
            thick = el.get("data-thick")
            width = None
            rim = rim_px(el, k, w)
            if thick is not None:
                t = max(1, round_half_up(float(thick) * k))
                width = t + 2 * rim if kind in ("sil", "halo") else t
                off = 0.5 if t % 2 else 0.0
            elif kind == "ink":
                width, off = w, (0.5 if w % 2 else 0.0)
            else:
                width = 2 * rim if kind in ("sil", "halo") else None
                off = 0.0
            if width is not None:
                el.set("stroke-width", str(width))
            snapper = None
            if sym and not free:            # a stroke in a sym group snaps its centre line (its own thickness)
                cx, cy, stem = sym
                snapper = sym_snapper(cx, cy, float(thick) if thick is not None else stem, k, stroke=thick is not None)
            elif el.get("data-row") and not free:     # a finger of a row, or the palm under it
                centres, row_right = finger_row(el.get("data-row"), k)
                if el.get("data-row-i") is not None:
                    cx_px = centres[int(el.get("data-row-i"))]
                    snapper = (lambda v, c=cx_px: c, lambda v, o=off: snap(v, o))
                else:
                    edge = float(el.get("data-row-right")) * k
                    snapper = (lambda v, o=off, e=edge, r=row_right: r if abs(v - e) < 1e-9 else snap(v, o),
                               lambda v, o=off: snap(v, o))
            if tag == "path":
                meet = [int(v) for v in (el.get("data-meet") or "").split()]
                keep = [int(v) for v in (el.get("data-keep") or "").split()]
                el.set("d", hint_path(el.get("d"), k, off, free, meet, snapper, keep))
            elif sym and not free:
                raise BuildError("a circle inside a sym group is not supported")
            else:
                cx, cy, r = (float(el.get(a)) for a in ("cx", "cy", "r"))
                if free:
                    cx, cy, r = cx * k, cy * k, r * k
                else:
                    left, right = snap((cx - r) * k, off), snap((cx + r) * k, off)
                    r = (right - left) / 2.0
                    top = snap(cy * k - r, off)
                    cx, cy = (left + right) / 2.0, top + r
                el.set("cx", fmt(cx))
                el.set("cy", fmt(cy))
                el.set("r", fmt(r))
        for child in list(el):
            walk(child, free, sym)

    for child in list(root):
        if child.tag.split("}")[-1] in ("title", "desc"):
            root.remove(child)
    walk(root, False)
    root.set("width", str(size))
    root.set("height", str(size))
    root.set("viewBox", "0 0 %d %d" % (size, size))
    style = ET.Element("{%s}style" % SVG_NS)
    style.text = ".accent{fill:%s}" % accent
    root.insert(0, style)
    return root


# ---------------------------------------------------------------------------- rendering
_GDK = None


def gdk():
    global _GDK
    if _GDK is None:
        try:
            import gi
            gi.require_version("GdkPixbuf", "2.0")
            from gi.repository import GdkPixbuf
        except (ImportError, ValueError) as e:
            raise BuildError("GdkPixbuf 2 (python3-gi, gir1.2-gdkpixbuf-2.0) is needed: %s" % e)
        if not any("svg" in f.get_name() for f in GdkPixbuf.Pixbuf.get_formats()):
            raise BuildError("GdkPixbuf has no SVG loader (librsvg2-common is needed)")
        _GDK = GdkPixbuf
    return _GDK


def render_svg(svg_bytes, size):
    """RGBA bytes (straight alpha, rows of size * 4) and the pixbuf."""
    G = gdk()
    loader = G.PixbufLoader.new_with_type("svg")
    loader.write(svg_bytes)
    loader.close()
    pb = loader.get_pixbuf()
    if pb.get_width() != size or pb.get_height() != size:
        raise BuildError("rendered %dx%d, wanted %d" % (pb.get_width(), pb.get_height(), size))
    if not pb.get_has_alpha() or pb.get_n_channels() != 4:
        pb = pb.add_alpha(False, 0, 0, 0)
    px, rs = pb.get_pixels(), pb.get_rowstride()
    rows = [bytes(px[y * rs:y * rs + size * 4]) for y in range(size)]
    return b"".join(rows), pb


def picture(src_path, size, w, accent, frame=0, count=1, grid=24):
    tree = ET.parse(src_path)
    root = hint_tree(tree.getroot(), size, w, accent, frame, count, grid)
    return render_svg(ET.tostring(root), size)


def solid_rows(rgba, size):
    """[(y, [x...])] of rows that hold solid pixels."""
    out = []
    for y in range(size):
        xs = [x for x in range(size) if rgba[(y * size + x) * 4 + 3] >= ALPHA_SOLID]
        if xs:
            out.append((y, xs))
    return out


def hotspot(entry, rgba, size, grid=24):
    spec = entry.get("hotspot", "tip")
    rows = solid_rows(rgba, size)
    if not rows:
        raise BuildError("empty picture")
    if spec == "tip":
        y, xs = rows[0]
        return xs[0], y
    if spec == "top":
        y, xs = rows[0]
        return (xs[0] + xs[-1]) // 2, y
    if spec == "bottom-left":
        y, xs = rows[-1]
        return xs[0], y
    x, y = spec
    k = size / float(grid)
    return min(size - 1, max(0, int(math.floor(x * k)))), min(size - 1, max(0, int(math.floor(y * k))))


# ---------------------------------------------------------------------------- Xcursor
def div255(x):
    return (x + 0x80 + ((x + 0x80) >> 8)) >> 8


def argb_premultiplied(rgba):
    """Straight RGBA bytes -> Xcursor pixels: premultiplied ARGB, 32-bit little endian."""
    out = bytearray(len(rgba))
    for i in range(0, len(rgba), 4):
        r, g, b, a = rgba[i], rgba[i + 1], rgba[i + 2], rgba[i + 3]
        if a == 255:
            out[i:i + 4] = bytes((b, g, r, 255))
        elif a:
            out[i:i + 4] = bytes((div255(b * a), div255(g * a), div255(r * a), a))
    return bytes(out)


def xcursor_bytes(images):
    """images: [(nominal, width, height, xhot, yhot, delay, rgba)] in file order."""
    n = len(images)
    head = struct.pack("<4sIII", b"Xcur", 16, 0x10000, n)
    pos = 16 + 12 * n
    toc, chunks = [], []
    for nominal, wdt, hgt, xh, yh, delay, rgba in images:
        toc.append(struct.pack("<III", XCURSOR_IMAGE, nominal, pos))
        chunk = struct.pack("<9I", 36, XCURSOR_IMAGE, nominal, 1, wdt, hgt, xh, yh, delay) + argb_premultiplied(rgba)
        chunks.append(chunk)
        pos += len(chunk)
    return head + b"".join(toc) + b"".join(chunks)


def read_xcursor(path):
    """[(nominal, width, height, xhot, yhot, delay, argb bytes)] (used by the tests too)."""
    with open(path, "rb") as f:
        data = f.read()
    magic, hsize, version, ntoc = struct.unpack_from("<4sIII", data, 0)
    if magic != b"Xcur" or hsize < 16:
        raise BuildError("%s: not an Xcursor file" % path)
    out = []
    for t in range(ntoc):
        typ, sub, pos = struct.unpack_from("<III", data, hsize + 12 * t)
        if typ != XCURSOR_IMAGE:
            continue
        csize, ctype, csub, cver, wdt, hgt, xh, yh, delay = struct.unpack_from("<9I", data, pos)
        if ctype != XCURSOR_IMAGE or csub != sub or csize != 36:
            raise BuildError("%s: bad image chunk at %d" % (path, pos))
        px = data[pos + 36:pos + 36 + wdt * hgt * 4]
        if len(px) != wdt * hgt * 4:
            raise BuildError("%s: image at %d is cut short" % (path, pos))
        out.append((sub, wdt, hgt, xh, yh, delay, px))
    return out


def find_xcursorgen():
    return shutil.which("xcursorgen")


# ---------------------------------------------------------------------------- the build
def source_stamp():
    """sha256 over everything a build is made from (cursors.json, build.py, LICENSE, artwork/): kept
    in build-info.json, so install.py can tell a build that is older than the sources."""
    import hashlib
    h = hashlib.sha256()
    files = [os.path.join(HERE, n) for n in ("cursors.json", "build.py", "LICENSE")]
    for v in sorted(os.listdir(os.path.join(HERE, SOURCES))):
        folder = os.path.join(HERE, SOURCES, v)
        files += [os.path.join(folder, n) for n in sorted(os.listdir(folder))]
    for path in files:
        h.update(os.path.relpath(path, HERE).encode() + b"\0")
        if os.path.isfile(path):
            with open(path, "rb") as f:
                h.update(f.read())
        h.update(b"\0")
    return h.hexdigest()


def theme_dir(out, data, variant):
    return os.path.join(out, data["themes"][variant]["dir"])


def index_theme(data, variant):
    t = data["themes"][variant]
    return ("[Icon Theme]\nName=%s\nComment=%s\nExample=default\n" % (t["name"], t["comment"]))


def build_variant(data, variant, out, sizes, accent, writer, work, only=None, log=print, style=None):
    src_dir = os.path.join(HERE, SOURCES, variant)
    tdir = theme_dir(out, data, variant)
    cdir = os.path.join(tdir, "cursors")
    if os.path.isdir(tdir):
        if not os.path.isfile(os.path.join(tdir, "index.theme")):
            raise BuildError("%s exists and is not a theme this build made: left alone" % tdir)
        shutil.rmtree(tdir)
    os.makedirs(cdir)
    grid = int(data.get("grid", 24))
    info = {}
    names = [n for n in data["cursors"] if not only or n in only]
    for name in names:
        entry, source = entry_for(data, name, style)
        src = os.path.join(src_dir, source + ".svg")
        if not os.path.isfile(src):
            raise BuildError("missing source %s" % os.path.relpath(src, HERE))
        count, delay = frames_of(entry)
        images, spots = [], {}
        for size in sizes:
            w = outline_px(data, size)
            hot = None
            for fr in range(count):
                rgba, pb = picture(src, size, w, accent, fr, count, grid)
                if hot is None:
                    hot = hotspot(entry, rgba, size, grid)
                images.append((size, size, size, hot[0], hot[1], delay if count > 1 else 0, rgba, pb))
            spots[str(size)] = list(hot)
        target = os.path.join(cdir, name)
        if writer == "xcursorgen":
            wd = tempfile.mkdtemp(prefix="%s-" % name, dir=work)
            lines = []
            for i, (nominal, _w, _h, xh, yh, dl, _rgba, pb) in enumerate(images):
                png = os.path.join(wd, "%d-%03d.png" % (nominal, i))
                pb.savev(png, "png", [], [])
                # the delay always written: without it xcursorgen puts 50 ms on still pictures too
                lines.append("%d %d %d %s %d" % (nominal, xh, yh, os.path.basename(png), dl))
            cfg = os.path.join(wd, "config")
            with open(cfg, "w") as f:
                f.write("\n".join(lines) + "\n")
            r = subprocess.run(["xcursorgen", "-p", wd, cfg, target], capture_output=True, text=True)
            if r.returncode != 0 or not os.path.isfile(target):
                raise BuildError("xcursorgen failed for %s: %s" % (name, r.stderr.strip()))
            shutil.rmtree(wd)
        else:
            with open(target, "wb") as f:
                f.write(xcursor_bytes([im[:7] for im in images]))
        info[name] = {"hotspot": spots, "frames": count, "delay": delay, "source": source}
    for alias, shape in sorted(alias_map(data).items()):
        if shape in info:
            os.symlink(shape, os.path.join(cdir, alias))
    with open(os.path.join(tdir, "index.theme"), "w", encoding="utf-8") as f:
        f.write(index_theme(data, variant))
    lic = os.path.join(HERE, "LICENSE")
    if os.path.isfile(lic):
        shutil.copyfile(lic, os.path.join(tdir, "LICENSE"))
    log("built %s: %d shapes, %d names, sizes %s" % (os.path.basename(tdir), len(info),
                                                     len(os.listdir(cdir)), ",".join(map(str, sizes))))
    return info


def parse_args(argv):
    ap = argparse.ArgumentParser(description="Build the NFUA Cursors themes.")
    ap.add_argument("--accent", default=None, help="busy ring colour, #rrggbb (default: cursors.json)")
    ap.add_argument("--variant", choices=("light", "dark", "both"), default="both")
    ap.add_argument("--sizes", default=None, help="comma list (default: cursors.json)")
    ap.add_argument("--out", default=os.path.join(HERE, "build"))
    ap.add_argument("--writer", choices=("auto", "xcursorgen", "python"), default="auto")
    ap.add_argument("--busy-style", default=None, help="wait / progress look: grid or ring (default: cursors.json)")
    ap.add_argument("--only", default=None, help="comma list of shapes (quick look; aliases of others are left out)")
    ap.add_argument("--no-preview", action="store_true")
    return ap.parse_args(argv)


def main(argv=None):
    a = parse_args(sys.argv[1:] if argv is None else argv)
    data = load_data()
    accent = a.accent or data["accent"]
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
        print("build: --accent wants #rrggbb, got %r" % accent, file=sys.stderr)
        return 2
    accent = accent.lower()
    try:
        sizes = sorted({int(s) for s in (a.sizes.split(",") if a.sizes else data["sizes"])})
    except ValueError:
        print("build: --sizes wants numbers", file=sys.stderr)
        return 2
    if not sizes or sizes[0] < 8 or sizes[-1] > 512:
        print("build: sizes must be 8..512", file=sys.stderr)
        return 2
    writer = a.writer
    if writer == "auto":
        writer = "xcursorgen" if find_xcursorgen() else "python"
    elif writer == "xcursorgen" and not find_xcursorgen():
        print("build: xcursorgen is not installed (use --writer python)", file=sys.stderr)
        return 2
    only = set(a.only.split(",")) if a.only else None
    if only and only - set(data["cursors"]):
        print("build: unknown shapes: %s" % ", ".join(sorted(only - set(data["cursors"]))), file=sys.stderr)
        return 2
    style = a.busy_style or data.get("busy_style")
    if style not in styles_of(data):
        print("build: --busy-style wants one of %s, got %r" % (", ".join(styles_of(data)), style), file=sys.stderr)
        return 2
    variants = ("light", "dark") if a.variant == "both" else (a.variant,)
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    work = tempfile.mkdtemp(prefix=".work-", dir=out)
    try:
        info = {"accent": accent, "sizes": sizes, "writer": writer, "busy_style": style, "themes": {},
                "sources": source_stamp(), "only": sorted(only) if only else None,
                "sizes_chosen": bool(a.sizes)}      # --sizes given (a rebuild keeps them), else cursors.json's
        for v in variants:
            info["themes"][v] = {"dir": data["themes"][v]["dir"],
                                 "cursors": build_variant(data, v, out, sizes, accent, writer, work, only, style=style)}
        with open(os.path.join(out, "build-info.json"), "w", encoding="utf-8") as f:
            json.dump(info, f, indent=1, sort_keys=True)
        if not a.no_preview:
            sys.path.insert(0, os.path.join(HERE, "tools"))
            import preview
            path = preview.sheet(out, data, info)
            print("preview:", path if path else "skipped (Pillow is not installed)")
            for path in preview.busy(out, data, info) or []:
                print("preview:", path)
    except BuildError as e:
        print("build: %s" % e, file=sys.stderr)
        return 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
