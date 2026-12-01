#!/usr/bin/env python3
"""NFUA Cursors: build both themes into the suite's own folder and check them, no screen.

  * sources: every shape has a light and a dark SVG, nothing extra, tools/draw.py --check;
  * names: every shape file, every alias a relative link to a shape, the standard names the
    toolkits ask for, the diagonal / edge names pointing the right way;
  * Xcursor files: header, one picture per size (nominal = width = height), hot spots inside
    the picture and on a solid pixel, the arrow's tip, animation frames (count, delay), whole-pixel
    outlines (crisp edges at every size), light / dark colours; the resize arrows symmetric about
    their hot spot with thin crisp stems (thinned 2026-11-19); the pointing hand's slimmer index
    finger (2026-11-20): its width, crisp edges, the hot spot in the middle of its tip, the
    folded fingers and the gap beside them as they were; the text beams (2026-11-20): one solid
    thin stroke with a thin rim, crisp, symmetric, narrower, and (same day) about 85 % as tall;
  * both busy styles: the grid (default: equal whole-pixel squares and gaps at every size and in
    every frame, the centre steady in the accent, the lit square going round clockwise from the
    top centre) and the ring (built with --busy-style ring: it turns);
  * libXcursor itself finds every name of both themes (XCURSOR_PATH = the build only);
  * the Python writer gives the same files as xcursorgen; --accent recolours the ring;
  * no personal details in the sources or the output.
Needs $NFUA_CURSORS_WORK (a folder of the suite). The Unlicense: see LICENSE.
"""
import ctypes
import ctypes.util
import json
import math
import os
import pwd
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import build  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

WORK = os.environ.get("NFUA_CURSORS_WORK", "")
DATA = build.load_data()
SIZES = DATA["sizes"]
NAMES_WANTED = """default left_ptr arrow pointer hand2 hand1 text xterm ibeam vertical-text wait watch progress
left_ptr_watch help question_arrow crosshair cross move fleur all-scroll not-allowed crossed_circle no-drop grab
openhand grabbing closedhand copy alias link context-menu cell zoom-in zoom-out col-resize sb_h_double_arrow
ew-resize row-resize sb_v_double_arrow ns-resize nwse-resize fd_double_arrow nesw-resize bd_double_arrow top_side
bottom_side left_side right_side top_left_corner top_right_corner bottom_left_corner bottom_right_corner pencil
dnd-copy dnd-link dnd-move dnd-none dnd-ask size_hor size_ver size_fdiag size_bdiag size_all split_h split_v
pointing_hand whats_this forbidden half-busy X_cursor
e29285e634086352946a0e7090d73106 08e8e1c95fe2fc01f976f1e063a24ccd 5c6cd98b3f3ebcb1f9c7f1c204630408
03b6e0fcb3499374a867c041f52298f0 00008160000006810000408080010102 028006030e0e7ebffc7f7070c0600140
c7088f0f3e6c8088236ef8e1e3e70000 fcf1c3c7cd4491d801f1e1c78f100000 1081e37283d90000800003c07f3ef6bf
3085a0e285430894940527032f8b26df 208530c400c041818281048008011002 5aca4d189052212118709018842178c0""".split()
# where a name must lead (the X / GTK convention: bd = backslash = top-left to bottom-right)
LEADS = {"top_side": "ns-resize", "bottom_side": "ns-resize", "left_side": "ew-resize", "right_side": "ew-resize",
         "top_left_corner": "nwse-resize", "bottom_right_corner": "nwse-resize", "top_right_corner": "nesw-resize",
         "bottom_left_corner": "nesw-resize", "bd_double_arrow": "nwse-resize", "fd_double_arrow": "nesw-resize",
         "size_fdiag": "nwse-resize", "size_bdiag": "nesw-resize", "col-resize": "ew-resize", "row-resize": "ns-resize",
         "hand2": "pointer", "hand1": "pointer", "fleur": "move", "watch": "wait", "left_ptr_watch": "progress",
         "left_ptr": "default", "xterm": "text", "openhand": "grab", "closedhand": "grabbing", "no-drop": "not-allowed"}

# the arrow's click point (the tip), per size: it must not move when the arrow's shape changes
ARROW_HOT = {"24": [1, 1], "30": [2, 2], "32": [2, 2], "36": [2, 3], "40": [2, 3], "42": [3, 3], "48": [2, 2],
             "56": [3, 3], "64": [3, 4], "72": [4, 5], "96": [5, 5]}
ARROW_SHAPES = ["default", "progress", "help", "copy", "alias", "context-menu"]
ARROW_SOURCES = ["default", "progress-grid", "progress-ring", "help", "copy", "alias", "context-menu"]

# the resize arrows (thinned 2026-11-19, the owner's request), per size: body pixels across a
# straight stem, solid pixels across a straight arrow's heads, body pixels per row across the
# diagonal stem; and before the thinning: solid pixels across the stem and across the heads
RESIZE_SHAPES = ["ew-resize", "ns-resize", "nwse-resize", "nesw-resize"]
RESIZE_PX = {24: (1, 9, 1), 30: (1, 11, 3), 32: (1, 11, 1), 36: (2, 12, 1), 40: (2, 12, 3), 42: (2, 12, 3),
             48: (2, 18, 3), 56: (2, 20, 3), 64: (3, 21, 3), 72: (3, 23, 5), 96: (4, 34, 7)}
RESIZE_BEFORE = {24: (4, 12), 32: (4, 14), 48: (8, 24), 64: (10, 30), 72: (10, 32), 96: (14, 46)}

# the pointing hand's index finger (slimmer since 2026-11-20, the owner's request), per size:
# body pixels across it, before the change, and what stays: its right edge (last body pixel),
# the hot spot's row (the top of the tip), the body pixels across a folded finger
FINGER_PX = {24: 2, 30: 3, 32: 3, 36: 3, 40: 4, 42: 4, 48: 5, 56: 5, 64: 6, 72: 7, 96: 9}
FINGER_BEFORE = {24: 3, 32: 4, 48: 6, 64: 8, 72: 9, 96: 12}
FINGER_RIGHT = {24: 10, 30: 13, 32: 14, 36: 15, 40: 17, 42: 18, 48: 21, 56: 25, 64: 28, 72: 32, 96: 43}
FINGER_TOP = {24: 2, 30: 3, 32: 3, 36: 4, 40: 4, 42: 4, 48: 4, 56: 5, 64: 6, 72: 7, 96: 9}
FOLDED_PX = {24: 2, 30: 3, 32: 3, 36: 3, 40: 3, 42: 4, 48: 4, 56: 5, 64: 5, 72: 6, 96: 8}

# the text beams (one solid thin stroke with a thin rim since 2026-11-20, the owner's request;
# shorter the same day, "a bit too tall", "10-20 %": about 85 % of the height),
# per size: ink pixels across the stem and the serifs' thickness, rim pixels, ink across the
# serifs, ink from top to bottom; before: the first beam's outline across the serifs, top to
# bottom; TALL_BEFORE: the ink height of the thin beam before it was made shorter
BEAM_PX = {24: 1, 30: 1, 32: 1, 36: 1, 40: 1, 42: 1, 48: 2, 56: 2, 64: 2, 72: 2, 96: 3}
BEAM_RIM = {24: 1, 30: 1, 32: 1, 36: 1, 40: 1, 42: 1, 48: 1, 56: 1, 64: 1, 72: 1, 96: 2}
BEAM_SERIF = {24: 5, 30: 5, 32: 7, 36: 7, 40: 7, 42: 7, 48: 10, 56: 10, 64: 12, 72: 14, 96: 19}
BEAM_TALL = {24: 15, 30: 19, 32: 19, 36: 23, 40: 25, 42: 25, 48: 30, 56: 34, 64: 40, 72: 44, 96: 59}
BEAM_TALL_BEFORE = {24: 17, 32: 23, 48: 36, 64: 46, 72: 52, 96: 71}
BEAM_BEFORE = {24: (7, 18), 32: (9, 24), 48: (14, 36), 64: (17, 46), 72: (19, 52), 96: (26, 70)}

t = Checks("nfua-cursors build")


def run(*args):
    r = subprocess.run([sys.executable, os.path.join(HERE, "build.py")] + list(args), capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def solid(px, size, x, y):
    return px[(y * size + x) * 4 + 3] >= build.ALPHA_SOLID


def rgba(px, size, x, y):
    b, g, r, a = px[(y * size + x) * 4:(y * size + x) * 4 + 4]
    return r, g, b, a


def by_size(images):
    out = {}
    for im in images:
        out.setdefault(im[0], []).append(im)
    return out


# ---------------------------------------------------------------------------- sources
def sources():
    for v in ("light", "dark"):
        folder = os.path.join(HERE, build.SOURCES, v)
        have = sorted(n[:-4] for n in os.listdir(folder) if n.endswith(".svg"))
        t.eq(have, sorted(build.sources_of(DATA)), "artwork/%s holds one SVG per shape and busy style, nothing else" % v)
    r = subprocess.run([sys.executable, os.path.join(HERE, "tools", "draw.py"), "--check"], capture_output=True, text=True)
    t.ok(r.returncode == 0, "the sources are what tools/draw.py draws", r.stdout.strip()[-300:])
    try:
        amap = build.alias_map(DATA)
        t.ok(True, "cursors.json: %d shapes, %d aliases, no name twice" % (len(DATA["cursors"]), len(amap)))
    except build.BuildError as e:
        t.ok(False, "cursors.json: no name twice", e)


# ---------------------------------------------------------------------------- one theme
def theme_checks(out, variant, info, style, names=None):
    tdir = os.path.join(out, DATA["themes"][variant]["dir"])
    cdir = os.path.join(tdir, "cursors")
    tag = DATA["themes"][variant]["dir"]
    with open(os.path.join(tdir, "index.theme"), encoding="utf-8") as f:
        idx = f.read()
    t.ok(idx.startswith("[Icon Theme]\n") and "\nName=%s\n" % DATA["themes"][variant]["name"] in idx,
         "%s: index.theme names the theme" % tag, idx[:120])
    t.ok(os.path.isfile(os.path.join(tdir, "LICENSE")), "%s: the licence travels with the theme" % tag)
    entries = sorted(os.listdir(cdir))
    shapes = [e for e in entries if not os.path.islink(os.path.join(cdir, e))]
    if names:                              # a partial build (--only): just its shapes
        t.eq(sorted(shapes), sorted(names), "%s (%s): only the shapes asked for" % (tag, style))
        return shape_checks(cdir, tag, info, style, names)
    links = [e for e in entries if os.path.islink(os.path.join(cdir, e))]
    t.eq(sorted(shapes), sorted(DATA["cursors"]), "%s: one Xcursor file per shape" % tag)
    amap = build.alias_map(DATA)
    t.eq(sorted(links), sorted(amap), "%s: one link per alias" % tag)
    bad = [a for a in links if os.readlink(os.path.join(cdir, a)) != amap[a]
           or not os.path.isfile(os.path.join(cdir, a))]
    t.ok(not bad, "%s: every alias is a relative link to its shape" % tag, bad[:5])
    missing = [n for n in NAMES_WANTED if not os.path.isfile(os.path.join(cdir, n))]
    t.ok(not missing, "%s: all %d standard names resolve" % (tag, len(NAMES_WANTED)), missing)
    wrong = [n for n, s in LEADS.items() if os.path.realpath(os.path.join(cdir, n)) != os.path.realpath(os.path.join(cdir, s))]
    t.ok(not wrong, "%s: edge, corner, diagonal and old X names lead to the right shape" % tag, wrong)

    shape_checks(cdir, tag, info, style, list(DATA["cursors"]))


def shape_checks(cdir, tag, info, style, names):
    for name in names:
        entry = build.entry_for(DATA, name, style)[0]
        images = build.read_xcursor(os.path.join(cdir, name))
        count, delay = build.frames_of(entry)
        groups = by_size(images)
        t.eq(sorted(groups), sorted(SIZES), "%s %s: pictures at %s px" % (tag, name, ",".join(map(str, SIZES))))
        probs = []
        for size, ims in groups.items():
            if len(ims) != count:
                probs.append("%d: %d frames, wanted %d" % (size, len(ims), count))
            hots = {(im[3], im[4]) for im in ims}
            if len(hots) != 1:
                probs.append("%d: hot spot moves between frames" % size)
            for im in ims:
                nominal, w, h, xh, yh, dl, px = im
                if (w, h) != (size, size):
                    probs.append("%d: picture %dx%d" % (size, w, h))
                if not (0 <= xh < w and 0 <= yh < h):
                    probs.append("%d: hot spot %d,%d outside" % (size, xh, yh))
                if dl != (delay if count > 1 else 0):
                    probs.append("%d: delay %d" % (size, dl))
            nominal, w, h, xh, yh, dl, px = ims[0]
            if [xh, yh] != info[name]["hotspot"][str(size)]:
                probs.append("%d: hot spot differs from build-info.json" % size)
            if not entry.get("hotspot_clear") and not solid(px, size, xh, yh):
                probs.append("%d: hot spot %d,%d on a see-through pixel" % (size, xh, yh))
            if entry.get("hotspot") == "tip":
                above = any(solid(px, size, x, y) for y in range(yh) for x in range(size))
                left = any(solid(px, size, x, yh) for x in range(xh))
                if above or left:
                    probs.append("%d: something solid above or left of the tip" % size)
        t.ok(not probs, "%s %s: %d frame%s per size%s, hot spots inside and on the picture"
             % (tag, name, count, "s" if count > 1 else "", " (%s, %d ms)" % (style, delay) if count > 1 else ""),
             "; ".join(probs[:4]))


def crisp_checks(out, variant):
    """Outlines are whole pixels: the arrow's left edge and the text beam's stem are made of
    fully see-through, fully outline-coloured and fully fill-coloured pixels at every size."""
    tag = DATA["themes"][variant]["dir"]
    cdir = os.path.join(out, tag, "cursors")
    line, body = ((0, 0, 0), (255, 255, 255)) if variant == "light" else ((255, 255, 255), (0, 0, 0))
    arrows, beams = [], []
    for nominal, w, h, xh, yh, dl, px in build.read_xcursor(os.path.join(cdir, "default")):
        ow = build.outline_px(DATA, w)
        y = yh + w // 3
        row = [rgba(px, w, x, y) for x in range(w)]
        x0 = next(x for x in range(w) if row[x][3])
        ok = (x0 == xh and all(row[x][:3] == line and row[x][3] == 255 for x in range(x0, x0 + ow))
              and row[x0 + ow][:3] == body and row[x0 + ow][3] == 255)
        if not ok:
            arrows.append("%d: %s" % (w, row[x0:x0 + ow + 2]))
    t.ok(not arrows, "%s: the arrow's left edge is a crisp %s outline of whole pixels at every size"
         % (tag, "black" if variant == "light" else "white"), arrows[:3])
    for nominal, w, h, xh, yh, dl, px in build.read_xcursor(os.path.join(cdir, "text")):
        row = [rgba(px, w, x, yh)[3] for x in range(w)]
        if any(0 < a < 255 for a in row) or row[xh] != 255:
            beams.append("%d: %s" % (w, [a for a in row if a]))
    t.ok(not beams, "%s: the text beam's stem has no half-covered pixels at any size" % tag, beams[:3])


def ring_checks(out, variant):
    """The ring style: every frame differs, the accent head turns 15 degrees per frame."""
    tag = DATA["themes"][variant]["dir"]
    for name in [n for n, e in DATA["cursors"].items() if build.frames_of(e)[0] > 1]:
        count, _delay = build.frames_of(DATA["cursors"][name])
        groups = by_size(build.read_xcursor(os.path.join(out, tag, "cursors", name)))
        for size in (48, 96):
            ims = groups[size]
            distinct = len({im[6] for im in ims})
            t.eq(distinct, count, "%s %s %d px: every frame is a different picture" % (tag, name, size))
            steps = []
            heads = []
            for im in ims:
                px, pts = im[6], []
                for y in range(size):
                    for x in range(size):
                        r, g, b, a = rgba(px, size, x, y)
                        if a == 255 and b > 150 and b - r > 120:
                            pts.append((x + 0.5, y + 0.5))
                heads.append(pts)
            ok = all(heads)
            t.ok(ok, "%s %s %d px: the accent head shows in every frame" % (tag, name, size))
            if not ok:
                continue
            # the ring's centre = the middle of all accent pixels over a full turn
            allpts = [p for h in heads for p in h]
            mx = sum(p[0] for p in allpts) / len(allpts)
            my = sum(p[1] for p in allpts) / len(allpts)
            ang = []
            for pts in heads:
                hx = sum(p[0] for p in pts) / len(pts) - mx
                hy = sum(p[1] for p in pts) / len(pts) - my
                ang.append(math.degrees(math.atan2(hy, hx)))
            for i in range(len(ang)):
                dlt = (ang[(i + 1) % len(ang)] - ang[i]) % 360.0
                steps.append(dlt)
            want = 360.0 / count
            t.ok(all(abs(s - want) < 6.0 for s in steps),
                 "%s %s %d px: the ring turns %.0f degrees clockwise per frame, a full circle in %d frames"
                 % (tag, name, size, want, count), ["%.1f" % s for s in steps])


RING_ORDER = [1, 2, 5, 8, 7, 6, 3, 0]


def runs(px, size, x, y, dx, dy, line, limit=6):
    """Run lengths of pixel kinds from (x, y) in direction (dx, dy): 'line' (the outline colour,
    solid), 'cell' (any other solid colour), 'clear' (see-through), 'part' (half covered)."""
    out = []
    while 0 <= x < size and 0 <= y < size and len(out) <= limit:
        r, g, b, a = rgba(px, size, x, y)
        kind = "clear" if a == 0 else "part" if a < 255 else "line" if (r, g, b) == line else "cell"
        if out and out[-1][0] == kind:
            out[-1][1] += 1
        else:
            out.append([kind, 1])
        x, y = x + dx, y + dy
    return out


def grid_checks(out, variant):
    """The grid style at every size and in every frame: equal whole-pixel squares and gaps, the
    frame as wide as the outline, the centre steady in the accent, the head going round."""
    tag = DATA["themes"][variant]["dir"]
    line = (0, 0, 0) if variant == "light" else (255, 255, 255)
    body = (255, 255, 255) if variant == "light" else (0, 0, 0)
    accent = (0x00, 0x78, 0xd7)
    for name in ("wait", "progress"):
        count = build.frames_of(build.entry_for(DATA, name, "grid")[0])[0]
        groups = by_size(build.read_xcursor(os.path.join(out, tag, "cursors", name)))
        geo_probs, order_probs = [], []
        for size in SIZES:
            ims = groups[size]
            ow = build.outline_px(DATA, size)
            px1 = ims[1][6]                    # frame 1: no outer square is fully lit
            acc = [(x, y) for y in range(size) for x in range(size) if rgba(px1, size, x, y) == accent + (255,)]
            if not acc:
                geo_probs.append("%d: no centre square" % size)
                continue
            x0, x1 = min(p[0] for p in acc), max(p[0] for p in acc)
            y0, y1 = min(p[1] for p in acc), max(p[1] for p in acc)
            c = x1 - x0 + 1
            if y1 - y0 + 1 != c or len(acc) != c * c:
                geo_probs.append("%d: the centre is not a whole square (%dx%d, %d px)" % (size, c, y1 - y0 + 1, len(acc)))
                continue
            mx, my = (x0 + x1) // 2, (y0 + y1) // 2
            arms = {"right": runs(px1, size, x1 + 1, my, 1, 0, line), "down": runs(px1, size, mx, y1 + 1, 0, 1, line),
                    "up": runs(px1, size, mx, y0 - 1, 0, -1, line), "left": runs(px1, size, x0 - 1, my, -1, 0, line)}
            gaps = {k: v[0] for k, v in arms.items()}
            cells = {k: v[1] for k, v in arms.items()}
            gp = gaps["right"][1]
            bad = [k for k in arms if gaps[k] != ["line", gp] or cells[k] != ["cell", c]]
            for k in ("right", "down", "up") + (("left",) if name == "wait" else ()):
                tail = arms[k][2:4]
                if tail[:1] != [["line", ow]] or (len(tail) > 1 and tail[1][0] != "clear"):
                    bad.append(k + " frame")
            if bad:
                geo_probs.append("%d: %s %s" % (size, bad, arms["right"][:4]))
                continue
            n = 3 * c + 2 * gp
            bx0, by0 = x0 - c - gp - ow, y0 - c - gp - ow
            box = [(x, y) for y in range(by0, by0 + n + 2 * ow) for x in range(bx0, bx0 + n + 2 * ow)]
            masks = set()
            for im in ims:
                px = im[6]
                if any(rgba(px, size, x, y)[3] != 255 for x, y in box):
                    geo_probs.append("%d: a pixel of the grid is not solid" % size)
                    break
                masks.add(tuple(rgba(px, size, x, y)[:3] == line for x, y in box))
                if any(rgba(px, size, x, y) != accent + (255,) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)):
                    geo_probs.append("%d: the centre square changes" % size)
                    break
            if len(masks) != 1:
                geo_probs.append("%d: the lines move between frames" % size)
            # the head: in frame 3j the square RING_ORDER[j] is fully lit, the one behind it less,
            # the squares further round plain
            step = c + gp
            for j in range(8):
                px = ims[(3 * j) % count][6]
                state = []
                for k, cell in enumerate(RING_ORDER):
                    col, row = cell % 3, cell // 3
                    state.append(rgba(px, size, mx + (col - 1) * step, my + (row - 1) * step)[:3])
                head, behind, further = state[j], state[(j - 1) % 8], state[(j + 3) % 8]
                if head != accent or behind in (accent, body) or further != body or state.count(accent) != 1:
                    order_probs.append("%d frame %d: %s" % (size, 3 * j, state))
                    break
        t.ok(not geo_probs, "%s %s (grid): equal whole-pixel squares and gaps, the frame as wide as the outline, "
             "the same lines in every frame, at every size" % (tag, name), geo_probs[:3])
        t.ok(not order_probs, "%s %s (grid): the lit square goes round clockwise from the top centre, "
             "one square every 3 frames, the centre steady in the accent" % (tag, name), order_probs[:3])


def arrow_checks(info):
    """Every cursor built on the arrow has the same arrow (the tail chosen 2026-11-19), and at
    every size the tail's two edges stay parallel, the shoulder stays at 45 degrees, the tip and
    so the hot spot stay put."""
    import xml.etree.ElementTree as ET
    ns = "{http://www.w3.org/2000/svg}"
    first = {}
    for v in ("light", "dark"):
        for src in ARROW_SOURCES:
            el = ET.parse(os.path.join(HERE, build.SOURCES, v, src + ".svg")).getroot().find(ns + "path")
            first[(v, src)] = (el.get("d"), el.get("data-meet"), el.get("data-keep"))
    want = first[("light", "default")]
    t.ok(all(x == want for x in first.values()), "all %d arrow sources (both variants) have the same arrow and tail"
         % len(first), sorted(k for k, x in first.items() if x != want)[:4])
    d, meet, keep = want
    probs = []
    for size in SIZES:
        h = build.hint_path(d, size / 24.0, 0, False, [int(m) for m in (meet or "").split()], None,
                            [int(m) for m in (keep or "").split()])
        pts = [tuple(map(float, m)) for m in re.findall(r"[ML] ([-\d.]+) ([-\d.]+)", h)]
        tip, wing, ledge, s2, s1, attach, foot = pts
        right = (s2[1] - ledge[1]) / (s2[0] - ledge[0])
        left = (s1[1] - attach[1]) / (s1[0] - attach[0])
        shoulder = (foot[1] - attach[1]) / (foot[0] - attach[0])
        if abs(right - left) > 0.02 or abs(shoulder + 1) > 0.002 or ledge[1] != wing[1] or not ledge[0].is_integer():
            probs.append("%d: tail %.3f / %.3f, shoulder %.3f, ledge %s" % (size, left, right, shoulder, ledge))
    t.ok(not probs, "the tail's edges stay parallel, the shoulder at 45 degrees and the ledge on whole pixels at "
         "every size", probs[:3])
    moved = [(v, n, z, info["themes"][v]["cursors"][n]["hotspot"][z]) for v in ("light", "dark") for n in ARROW_SHAPES
             for z in ARROW_HOT if info["themes"][v]["cursors"][n]["hotspot"][z] != ARROW_HOT[z]]
    t.ok(not moved, "the arrow's hot spot stays where it was in all %d arrow cursors (64 px: 3,4)" % len(ARROW_SHAPES),
         moved[:4])


def resize_checks(out, variant):
    """The four resize arrows: exactly symmetric about the hot spot (turned half round, and
    mirrored along their own axis), a crisp stem of RESIZE_PX body pixels with the outline either
    side, heads RESIZE_PX across, about two thirds of the arrows before the thinning."""
    tag = DATA["themes"][variant]["dir"]
    line, body = ((0, 0, 0), (255, 255, 255)) if variant == "light" else ((255, 255, 255), (0, 0, 0))
    asym, stems, heads, bands, ratio = [], [], [], [], []
    for name in RESIZE_SHAPES:
        for nominal, w, h, xh, yh, dl, px in build.read_xcursor(os.path.join(out, tag, "cursors", name)):
            stem, across, band = RESIZE_PX[w]
            ow = build.outline_px(DATA, w)
            c2x, c2y = (2 * xh, 2 * yh) if stem % 2 else (2 * xh - 1, 2 * yh - 1)   # twice the centre

            def at(x, y):
                return rgba(px, w, x, y) if 0 <= x < w and 0 <= y < w else (0, 0, 0, 0)
            mirror = {"ew-resize": lambda x, y: (x, c2y - y), "ns-resize": lambda x, y: (c2x - x, y),
                      "nwse-resize": lambda x, y: (y, x), "nesw-resize": lambda x, y: (c2y - y, c2x - x)}[name]
            worst = 0
            for y in range(w):
                for x in range(w):
                    a = at(x, y)
                    for b in (at(c2x - x, c2y - y), at(*mirror(x, y))):
                        worst = max(worst, max(abs(a[i] - b[i]) for i in range(4)))
            if worst > 24:              # a pixel off would differ by 255; anti-aliasing of 45 degree edges by < 20
                asym.append("%s %d: %d" % (name, w, worst))
            sol = [(x, y) for y in range(w) for x in range(w) if at(x, y)[3] >= build.ALPHA_SOLID]
            if name in ("ew-resize", "ns-resize"):
                horiz = name == "ew-resize"
                cut = [at(xh + w // 6, y) if horiz else at(y, yh + w // 6) for y in range(w)]
                inked = [c for c in cut if c[3]]
                want = [line] * ow + [body] * stem + [line] * ow
                if [c[:3] for c in inked] != want or any(c[3] != 255 for c in inked):
                    stems.append("%s %d: %s" % (name, w, inked))
                spread = [p[1] if horiz else p[0] for p in sol]
                got = max(spread) - min(spread) + 1
                if got != across:
                    heads.append("%s %d: %d, want %d" % (name, w, got, across))
                before = RESIZE_BEFORE.get(w)          # sizes built before the thinning only (0.2.40 sizes came later)
                r = ((stem + 2 * ow) / float(before[0]), got / float(before[1])) if before else (0.7, 0.7)
                if not all(0.6 <= v <= 0.8 for v in r):
                    ratio.append("%s %d: stem %.2f, heads %.2f" % (name, w, r[0], r[1]))
            else:
                y = yh + w // 6
                row = [at(x, y) for x in range(w)]
                full = [x for x in range(w) if row[x][3] == 255 and row[x][:3] == body]
                if len(full) != band or (full and full[-1] - full[0] + 1 != band):
                    bands.append("%s %d: %s" % (name, w, full))
    t.ok(not asym, "%s: all 4 resize arrows are exactly symmetric about their hot spot at every size" % tag, asym[:4])
    t.ok(not stems, "%s: the straight resize stems are crisp: round(k) body pixels at every size (1 at 24, 4 at 96), "
         "the outline either side" % tag, stems[:3])
    t.ok(not heads, "%s: the straight resize heads are RESIZE_PX across at every size (9 at 24 ... 34 at 96)" % tag, heads[:3])
    t.ok(not bands, "%s: the diagonal resize stems are RESIZE_PX body pixels per row at every size" % tag, bands[:3])
    t.ok(not ratio, "%s: stems and heads are 60 to 80 %% of the arrows before the thinning (its sizes)" % tag, ratio[:3])


def pointer_checks(out, variant):
    """The pointing hand at every size: the index finger FINGER_PX body pixels across with a crisp
    outline either side, its right edge, the gap beside it and the folded fingers as before the
    slimming, the hot spot on the top row and in the middle of the fingertip."""
    tag = DATA["themes"][variant]["dir"]
    line, body = ((0, 0, 0), (255, 255, 255)) if variant == "light" else ((255, 255, 255), (0, 0, 0))
    fingers, hots, hand, ratio = [], [], [], []
    for nominal, w, h, xh, yh, dl, px in build.read_xcursor(os.path.join(out, tag, "cursors", "pointer")):
        ow = build.outline_px(DATA, w)
        y = yh + w // 6                                       # across the finger, above the folded ones
        inked = [rgba(px, w, x, y) for x in range(w) if rgba(px, w, x, y)[3]]
        want = [line] * ow + [body] * FINGER_PX[w] + [line] * ow
        x0 = next(x for x in range(w) if rgba(px, w, x, y)[3]) + ow
        if [c[:3] for c in inked] != want or any(c[3] != 255 for c in inked) or x0 + FINGER_PX[w] - 1 != FINGER_RIGHT[w]:
            fingers.append("%d: from %d %s" % (w, x0, inked))
        if yh != FINGER_TOP[w] or xh != x0 + (FINGER_PX[w] - 1) // 2:
            hots.append("%d: %d,%d (finger body from x %d)" % (w, xh, yh, x0))
        y = int(13 * w / 24.0)                                 # across all four fingers, above the palm
        cut = [rgba(px, w, x, y) for x in range(w)]
        kinds = "".join("b" if c[3] == 255 and c[:3] == body else "l" if c[3] == 255 and c[:3] == line else "."
                        for c in cut)
        runs_b = [(m.start(), len(m.group())) for m in re.finditer("b+", kinds)][-4:]
        gaps = [runs_b[i + 1][0] - runs_b[i][0] - runs_b[i][1] for i in range(len(runs_b) - 1)]
        if (len(runs_b) != 4 or runs_b[0][1] != FINGER_PX[w] or any(r[1] != FOLDED_PX[w] for r in runs_b[1:])
                or len(set(gaps)) != 1 or kinds[runs_b[0][0] + runs_b[0][1]:runs_b[1][0]] != "l" * gaps[0]):
            hand.append("%d: %s" % (w, kinds.strip(".")))
        r = FINGER_PX[w] / float(FINGER_BEFORE[w]) if w in FINGER_BEFORE else 0.75    # sizes of the slimming only
        if not 0.65 <= r <= 0.85:
            ratio.append("%d: %.2f" % (w, r))
    t.ok(not fingers, "%s: the index finger is FINGER_PX body pixels at every size (2 at 24 ... 9 at 96), crisp, the "
         "outline either side, its right edge where it was" % tag, fingers[:3])
    t.ok(not hots, "%s: the pointer's hot spot is on the top row of the fingertip, in its middle" % tag, hots[:3])
    t.ok(not hand, "%s: the folded fingers are FOLDED_PX (2 at 24 ... 8 at 96, as they were), one outline line between "
         "every two fingers, all three lines equal" % tag, hand[:3])
    t.ok(not ratio, "%s: the index finger is 65 to 85 %% as wide as before" % tag, ratio)


def beam_checks(out, variant):
    """The text beams (text, and vertical-text turned a quarter round) at every size: one solid
    stroke in the outline colour with a thin rim of the fill colour, no half-covered pixel, the
    stem and the serifs BEAM_PX thick, the hot spot on the stem's middle, exactly symmetric,
    about 85 % as tall as before (2026-11-20), the serifs narrower."""
    tag = DATA["themes"][variant]["dir"]
    line, body = ((0, 0, 0), (255, 255, 255)) if variant == "light" else ((255, 255, 255), (0, 0, 0))
    crisp, stems, serifs, hots, sym, size_ = [], [], [], [], [], []
    for name in ("text", "vertical-text"):
        turn = name == "vertical-text"
        for nominal, w, h, xh, yh, dl, px in build.read_xcursor(os.path.join(out, tag, "cursors", name)):
            def at(x, y):                         # the picture, turned so that the stem stands upright
                if not (0 <= x < w and 0 <= y < w):
                    return (0, 0, 0, 0)
                return rgba(px, w, y, x) if turn else rgba(px, w, x, y)
            hx, hy = (yh, xh) if turn else (xh, yh)
            cells = [at(x, y) for y in range(w) for x in range(w)]
            if any(c[3] not in (0, 255) or (c[3] and c[:3] not in (line, body)) for c in cells):
                crisp.append("%s %d" % (name, w))
            t_, rim = BEAM_PX[w], BEAM_RIM[w]
            row = [at(x, hy) for x in range(w)]
            inked = [c[:3] for c in row if c[3]]
            x0 = next((x for x in range(w) if row[x][3]), 0) + rim
            if inked != [body] * rim + [line] * t_ + [body] * rim or hx != x0 + t_ // 2:
                stems.append("%s %d: %s, hot %d,%d" % (name, w, inked, xh, yh))
                continue
            ink = [(x, y) for y in range(w) for x in range(w) if at(x, y)[3] and at(x, y)[:3] == line]
            top = min(y for _x, y in ink)
            top_rows = [y for y in range(top, w) if sum(1 for x in range(w) if at(x, y)[3] and at(x, y)[:3] == line) > t_]
            across = max(x for x, _y in ink) - min(x for x, _y in ink) + 1
            tall = max(y for _x, y in ink) - top + 1
            if across != BEAM_SERIF[w] or len(top_rows) != 2 * t_ or top_rows[t_ - 1] != top + t_ - 1:
                serifs.append("%s %d: %d across, serif rows %s" % (name, w, across, top_rows))
            c2x = 2 * hx if t_ % 2 else 2 * hx - 1
            c2y = 2 * hy if t_ % 2 else 2 * hy - 1
            if any(at(x, y) != at(c2x - x, y) or at(x, y) != at(x, c2y - y) for y in range(w) for x in range(w)):
                sym.append("%s %d" % (name, w))
            before = BEAM_BEFORE.get(w)                # the sizes of the 2026-11-20 redraws only
            if tall != BEAM_TALL[w] or (before and (not 0.8 <= tall / BEAM_TALL_BEFORE[w] <= 0.9 or across >= before[0]
                                                    or (w >= 48 and across > 0.8 * before[0]))):
                size_.append("%s %d: %d x %d, before %d x %d" % (name, w, across, tall, before[0], before[1]))
            if not (at(hx, hy)[3] == 255 and at(hx, hy)[:3] == line):
                hots.append("%s %d: %d,%d" % (name, w, xh, yh))
    t.ok(not crisp, "%s: the text beams have no half-covered pixel and only the two colours at any size" % tag, crisp[:3])
    t.ok(not stems, "%s: the text beams' stem: rim, BEAM_PX ink pixels at every size (1 at 24 ... 3 at 96), rim (1 px, 2 at 96); "
         "the hot spot in its middle" % tag, stems[:3])
    t.ok(not hots, "%s: the text beams' hot spot is on the ink" % tag, hots[:3])
    t.ok(not serifs, "%s: the serifs are as thick as the stem and BEAM_SERIF ink pixels across (5 at 24 ... 19 at 96)" % tag,
         serifs[:3])
    t.ok(not sym, "%s: the text beams are exactly symmetric about the hot spot (left-right and top-bottom)" % tag, sym[:3])
    t.ok(not size_, "%s: the text beams are BEAM_TALL px tall (15 at 24 ... 59 at 96; 80 ... 90 %% of before) and narrower "
         "(at most 80 %% from 48 px)" % tag,
         size_[:3])


def sym_checks():
    """The snapping of a sym group keeps every point's mirror image a mirror image at every size."""
    import random
    rnd = random.Random(7)
    bad = []
    for size in sorted(set(SIZES + [28, 44, 80, 128])):
        k = size / 24.0
        fx, fy = build.sym_snapper(12, 12, 1, k)
        t_px = max(1, build.round_half_up(k))
        a = fx(12 * k)
        for _ in range(300):
            p = rnd.uniform(0, 24)
            q, r = fx(p * k), fx((24 - p) * k)
            if abs(q + r - 2 * a) > 1e-9 or (abs(p - 12) > 1e-6 and not float(q).is_integer()):
                bad.append((size, p, q, r))
        if fx(11.5 * k) != a - t_px / 2.0 or fx(12.5 * k) != a + t_px / 2.0 or fy(12 * k) != a:
            bad.append((size, "stem", fx(11.5 * k), fx(12.5 * k)))
        for stem in (0.75, 1, 1.5):                    # strokes (the text beam): the centre line's points
            sx, _sy = build.sym_snapper(11.5, 12, stem, k, stroke=True)
            c = sx(11.5 * k)
            for _ in range(100):
                p = rnd.uniform(0, 12)
                q, r = sx((11.5 - p) * k), sx((11.5 + p) * k)
                if abs(q + r - 2 * c) > 1e-9 or not float(q - c).is_integer():
                    bad.append((size, "stroke", stem, p, q, r))
    t.ok(not bad, "sym groups: every point lands on a whole pixel, mirrored about the centre, the stem "
         "round(k) pixels wide; a stroke's centre line a whole number of pixels from the centre (also at "
         "sizes the theme does not ship)", bad[:3])


def colour_checks(out, light_info, accent_out):
    """Light = white arrow with a black outline, dark = the reverse; the accent colour option."""
    for variant, body in (("light", (255, 255, 255)), ("dark", (0, 0, 0))):
        tag = DATA["themes"][variant]["dir"]
        nominal, w, h, xh, yh, dl, px = [im for im in build.read_xcursor(os.path.join(out, tag, "cursors", "default"))
                                         if im[0] == 48][0]
        inside = rgba(px, w, xh + 6, yh + 18)
        t.eq(inside, body + (255,), "%s: the arrow's inside is %s" % (tag, "white" if variant == "light" else "black"))

    def has(path, colour):
        for im in build.read_xcursor(path):
            px = im[6]
            for i in range(0, len(px), 4):
                if px[i + 3] == 255 and (px[i + 2], px[i + 1], px[i]) == colour:
                    return True
        return False
    default_ring = os.path.join(out, DATA["themes"]["light"]["dir"], "cursors", "wait")
    t.ok(has(default_ring, (0x00, 0x78, 0xd7)), "the busy ring uses the default accent #0078d7")
    red = os.path.join(accent_out, DATA["themes"]["dark"]["dir"], "cursors", "wait")
    t.ok(has(red, (0xe8, 0x11, 0x23)) and not has(red, (0x00, 0x78, 0xd7)), "--accent '#e81123' recolours the ring")
    rc, text = run("--accent", "blue", "--out", os.path.join(WORK, "bad"), "--no-preview")
    t.eq(rc, 2, "a bad --accent is refused", text.strip()[-120:])


def libxcursor_checks(out, info):
    """The real libXcursor finds every name in both themes (no display needed)."""
    path = ctypes.util.find_library("Xcursor")
    if not path:
        t.ok(False, "libXcursor is installed")
        return
    os.environ["XCURSOR_PATH"] = out           # read once, at the first lookup below
    lib = ctypes.CDLL(path)

    class Image(ctypes.Structure):
        _fields_ = [("version", ctypes.c_uint), ("size", ctypes.c_uint), ("width", ctypes.c_uint),
                    ("height", ctypes.c_uint), ("xhot", ctypes.c_uint), ("yhot", ctypes.c_uint),
                    ("delay", ctypes.c_uint), ("pixels", ctypes.c_void_p)]

    class Images(ctypes.Structure):
        _fields_ = [("nimage", ctypes.c_int), ("images", ctypes.POINTER(ctypes.POINTER(Image))),
                    ("name", ctypes.c_char_p)]
    lib.XcursorLibraryLoadImages.restype = ctypes.POINTER(Images)
    lib.XcursorLibraryLoadImages.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]
    lib.XcursorImagesDestroy.argtypes = [ctypes.POINTER(Images)]
    amap = build.alias_map(DATA)
    for variant in ("light", "dark"):
        theme = DATA["themes"][variant]["dir"]
        probs, n = [], 0
        for name in sorted(list(DATA["cursors"]) + list(amap)):
            shape = amap.get(name, name)
            count = build.frames_of(DATA["cursors"][shape])[0]
            for size in (24, 48, 96):
                p = lib.XcursorLibraryLoadImages(name.encode(), theme.encode(), size)
                n += 1
                if not p:
                    probs.append("%s@%d not found" % (name, size))
                    continue
                imgs = p.contents
                first = imgs.images[0].contents
                hot = info["themes"][variant]["cursors"][shape]["hotspot"][str(size)]
                if imgs.nimage != count or first.width != size or [first.xhot, first.yhot] != hot:
                    probs.append("%s@%d: %d images, %d px, hot %d,%d" % (name, size, imgs.nimage, first.width,
                                                                          first.xhot, first.yhot))
                lib.XcursorImagesDestroy(p)
        t.ok(not probs, "%s: libXcursor loads all %d name x size lookups with the right frames, size and hot spot"
             % (theme, n), probs[:5])
    none = lib.XcursorLibraryLoadImages(b"no-such-cursor-name", DATA["themes"]["light"]["dir"].encode(), 48)
    t.ok(not none, "an unknown name is not found (the lookup is real)")


def writer_checks(out):
    if not build.find_xcursorgen():
        t.ok(True, "xcursorgen is not installed: the build used the Python writer (checked above)")
        return
    py = os.path.join(WORK, "python-writer")
    rc, text = run("--writer", "python", "--out", py, "--no-preview")
    t.eq(rc, 0, "the build with the Python writer runs", text.strip()[-200:])
    diff = []
    for variant in ("light", "dark"):
        tag = DATA["themes"][variant]["dir"]
        for name in DATA["cursors"]:
            a = build.read_xcursor(os.path.join(out, tag, "cursors", name))
            b = build.read_xcursor(os.path.join(py, tag, "cursors", name))
            if a != b:
                diff.append("%s/%s" % (tag, name))
    t.ok(not diff, "the Python writer and xcursorgen write the same pictures, hot spots and delays", diff[:5])


def personal_checks():
    """No user name, home path or host name of this machine in the sources or the built themes."""
    pw = pwd.getpwuid(os.getuid())
    host = os.uname().nodename
    words = [w.encode() for w in {pw.pw_name, pw.pw_dir, host} if w and len(w) > 3]
    hits = []
    roots = [HERE, os.path.join(WORK, "build")]
    for root in roots:
        for top, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
            for f in files:
                p = os.path.join(top, f)
                if os.path.islink(p) or not os.path.isfile(p) or f == ".git":   # a worktree's pointer to its repo
                    continue
                with open(p, "rb") as fh:
                    blob = fh.read()
                for w in words:
                    if w in blob:
                        hits.append(os.path.relpath(p, root))
    t.ok(not hits, "no user name, home folder or host name of this machine in the repo or the themes", hits[:5])


# 2026-11-26 (library 0.2.40, the sign-in snaps the cursor size to what the theme ships): the exact
# sizes of every scale step, 32 x 0.75 ... 3 and the classic 24 / 30 / 36 / 42 / 72 / 96
WANTED_SIZES = [24, 30, 32, 36, 40, 42, 48, 56, 64, 72, 96]
OLD_SIZES = [24, 32, 48, 64, 72, 96]           # the sizes before: their pictures did not change


def size_checks(out):
    """Every size is in every cursor file of both themes (also through every alias), each picture
    rendered at its own size: the outline is the size's own whole-pixel width, not a neighbour's
    picture scaled."""
    t.eq(SIZES, WANTED_SIZES, "cursors.json ships 24, 30, 32, 36, 40, 42, 48, 56, 64, 72 and 96 px")
    t.eq(sorted(int(k) for k in DATA["outline"]), WANTED_SIZES, "every size has its own outline width")
    t.eq([build.outline_px(DATA, z) for z in WANTED_SIZES], [1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 3],
         "outline widths: 1 px up to 42, 2 from 48 to 72, 3 at 96")
    for variant in ("light", "dark"):
        tag = DATA["themes"][variant]["dir"]
        cdir = os.path.join(out, tag, "cursors")
        bad = []
        for n in sorted(os.listdir(cdir)):
            got = sorted({im[0] for im in build.read_xcursor(os.path.join(cdir, n))})
            if got != WANTED_SIZES:
                bad.append("%s: %s" % (n, got))
        t.ok(not bad, "%s: all %d cursor files (shapes and aliases) hold every size" % (tag, len(os.listdir(cdir))), bad[:3])
        line = (0, 0, 0) if variant == "light" else (255, 255, 255)
        own = []
        for nominal, w, h, xh, yh, dl, px in build.read_xcursor(os.path.join(cdir, "default")):
            ow = build.outline_px(DATA, w)
            y = yh + w // 3
            row = [rgba(px, w, x, y) for x in range(w)]
            x0 = next(x for x in range(w) if row[x][3])
            n_line = 0
            while x0 + n_line < w and row[x0 + n_line][:3] == line and row[x0 + n_line][3] == 255:
                n_line += 1
            if n_line != ow:
                own.append("%d: %d outline px, wanted %d" % (w, n_line, ow))
        t.ok(not own, "%s: each size has its own outline width (rendered at that size, not scaled from another)" % tag,
             own[:3])


def hot_scale_checks(info):
    """The click point scales with the size: every shape's hot spot at size s is the 24 px one times
    s / 24, within the snapping (at most 1 px + s / 48)."""
    bad = []
    for v in ("light", "dark"):
        for name, e in info["themes"][v]["cursors"].items():
            h24 = e["hotspot"]["24"]
            for z in SIZES:
                hx, hy = e["hotspot"][str(z)]
                tol = 1 + z / 48.0
                if abs(hx - (h24[0] + 0.5) * z / 24.0 + 0.5) > tol or abs(hy - (h24[1] + 0.5) * z / 24.0 + 0.5) > tol:
                    bad.append("%s %s %d: %d,%d (24 px: %d,%d)" % (v, name, z, hx, hy, h24[0], h24[1]))
    t.ok(not bad, "every hot spot scales with the size (24 px x s / 24, within 1 px + s / 48)", bad[:4])


def row_checks(out, variant):
    """The open and closed hands at every size: four equal fingers with equal dark lines between
    them (laid out as a row; at 30 / 36 / 42 px plain snapping ran two fingers together or left
    uneven gaps), the palm's right edge under the last finger. The row reproduces plain snapping
    at the sizes that existed before."""
    tag = DATA["themes"][variant]["dir"]
    line, body = ((0, 0, 0), (255, 255, 255)) if variant == "light" else ((255, 255, 255), (0, 0, 0))
    bad = []
    for name, top, low in (("grab", 6, 12), ("grabbing", 8, 10)):
        for nominal, w, h, xh, yh, dl, px in build.read_xcursor(os.path.join(out, tag, "cursors", name)):
            k = w / 24.0
            best = None                       # the row across the four fingers where they are widest
            for y in range(int(top * k), int(low * k) + 1):
                # opaque pixels by which colour they are nearer to (the knuckles are round: their
                # edge pixels are blends of the two colours)
                kinds = "".join("." if c[3] != 255 else "b" if abs(c[0] - body[0]) < 128 else "l"
                                for c in [rgba(px, w, x, y) for x in range(w)])
                runs_b = [(m.start(), len(m.group())) for m in re.finditer("b+", kinds) if m.start() >= 6 * k]
                if len(runs_b) == 4 and (best is None or sum(r[1] for r in runs_b) >= best[0]):    # ties: the lower row
                    best = (sum(r[1] for r in runs_b), runs_b, kinds)
            if best is None:
                bad.append("%s %d: no row shows four fingers" % (name, w))
                continue
            _n, runs_b, kinds = best
            gaps = [runs_b[i + 1][0] - runs_b[i][0] - runs_b[i][1] for i in range(3)]
            if (len({r[1] for r in runs_b}) != 1 or len(set(gaps)) != 1
                    or any(kinds[runs_b[i][0] + runs_b[i][1]:runs_b[i + 1][0]] != "l" * gaps[i] for i in range(3))):
                bad.append("%s %d: %s" % (name, w, kinds.strip(".")))
    t.ok(not bad, "%s: the open and closed hands have four equal fingers and equal dark lines at every size" % tag,
         bad[:3])


def row_identity_checks():
    """finger_row() puts the fingers exactly where plain snapping of each stroke put them at the
    sizes built before 2026-11-26 (so those pictures are unchanged), and the palm's edge too."""
    bad = []
    for z in OLD_SIZES:
        k = z / 24.0
        t_ = max(1, build.round_half_up(2 * k))
        off = 0.5 if t_ % 2 else 0.0
        for spec, xs, palm in (("11 2.25 1 2 3", (13, 16, 19), 20), ("7 0 1 2 4", (8, 11, 14, 17), 18)):
            centres, right = build.finger_row(spec, k)
            plain = [build.snap(x * k, off) for x in xs]
            if centres != plain or right != build.snap(palm * k, 0.0):
                bad.append("%d %s: %s vs %s, edge %s vs %s" % (z, spec, centres, plain, right, build.snap(palm * k, 0.0)))
    t.ok(not bad, "finger rows = plain snapping at 24 / 32 / 48 / 64 / 72 / 96 px (those pictures did not change)", bad)
    k = 30 / 24.0
    centres, right = build.finger_row("11 2.25 1 2 3", k)
    t.eq((centres, right), ([16.5, 20.5, 24.5], 26.0), "30 px: three 3 px fingers 1 px apart from the index finger")


def main():
    if not WORK or not os.path.isdir(WORK):
        t.ok(False, "the suite gives a work folder ($NFUA_CURSORS_WORK)")
        return t.finish()
    out = os.path.join(WORK, "build")
    t.section(sources, "sources")
    rc, text = run("--out", out)
    t.eq(rc, 0, "build.py builds both themes and the preview sheet", text.strip()[-300:])
    if rc:
        return t.finish()
    with open(os.path.join(out, "build-info.json"), encoding="utf-8") as f:
        info = json.load(f)
    t.ok(os.path.getsize(os.path.join(out, "preview", "nfua-cursors-preview.png")) > 10000, "the preview sheet is written")
    for v in ("light", "dark"):
        t.section(lambda v=v: theme_checks(out, v, info["themes"][v]["cursors"], info["busy_style"]), "theme %s" % v)
        t.section(lambda v=v: crisp_checks(out, v), "crisp %s" % v)
        t.section(lambda v=v: grid_checks(out, v), "grid %s" % v)
        t.section(lambda v=v: resize_checks(out, v), "resize %s" % v)
        t.section(lambda v=v: pointer_checks(out, v), "pointer %s" % v)
        t.section(lambda v=v: beam_checks(out, v), "beam %s" % v)
        t.section(lambda v=v: row_checks(out, v), "hands %s" % v)
    t.section(sym_checks, "sym")
    t.section(lambda: size_checks(out), "sizes")
    t.section(lambda: hot_scale_checks(info), "hot spots scale")
    t.section(row_identity_checks, "rows")
    t.eq(info["busy_style"], "grid", "the busy cursors are the 3 x 3 squares by default")
    ring = os.path.join(WORK, "ring")
    rc, text = run("--busy-style", "ring", "--only", "wait,progress", "--out", ring, "--no-preview")
    t.eq(rc, 0, "build.py --busy-style ring builds the ring instead", text.strip()[-200:])
    if rc == 0:
        with open(os.path.join(ring, "build-info.json"), encoding="utf-8") as f:
            rinfo = json.load(f)
        t.eq(rinfo["busy_style"], "ring", "build-info.json says which busy style was built")
        for v in ("light", "dark"):
            t.section(lambda v=v: theme_checks(ring, v, rinfo["themes"][v]["cursors"], "ring", ["wait", "progress"]),
                      "ring theme %s" % v)
            t.section(lambda v=v: ring_checks(ring, v), "ring %s" % v)
    rc, text = run("--busy-style", "cube", "--out", os.path.join(WORK, "bad"), "--no-preview")
    t.eq(rc, 2, "an unknown busy style is refused", text.strip()[-120:])
    prev = os.path.join(out, "preview")
    t.ok(all(os.path.getsize(os.path.join(prev, n)) > 10000 for n in
             ("nfua-cursors-busy.png", "nfua-cursors-busy.gif", "nfua-cursors-busy-apng.png")),
         "the busy sheet and its animations (GIF, APNG) are written")
    try:
        from PIL import Image
        with Image.open(os.path.join(prev, "nfua-cursors-busy.gif")) as g:
            t.eq(getattr(g, "n_frames", 1), 24, "the GIF shows all 24 frames")
    except ImportError:
        t.ok(True, "Pillow is not installed: the animations were skipped")
    same = {n: e["hotspot"] for n, e in info["themes"]["light"]["cursors"].items()} == \
        {n: e["hotspot"] for n, e in info["themes"]["dark"]["cursors"].items()}
    t.ok(same, "light and dark have the same shapes and hot spots")
    acc = os.path.join(WORK, "accent")
    rc, text = run("--accent", "#E81123", "--variant", "dark", "--sizes", "48", "--only", "wait,progress",
                   "--writer", "python", "--out", acc, "--no-preview")
    t.eq(rc, 0, "a quick build with another accent, one variant, one size", text.strip()[-200:])
    t.section(lambda: arrow_checks(info), "arrow")
    t.section(lambda: colour_checks(out, info, acc), "colours")
    t.section(lambda: libxcursor_checks(out, info), "libXcursor")
    t.section(lambda: writer_checks(out), "writers")
    t.section(personal_checks, "personal")
    return t.finish()


if __name__ == "__main__":
    sys.exit(main())
