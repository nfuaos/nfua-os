#!/usr/bin/env python3
"""The flyout's place next to the taskbar on each screen edge (placement.py), with stand-in geometry
dicts in the form of notes/taskbar-geometry.md. Screenless, no files of the user's.

    python3 tests/test_place.py
"""
import json
import os
import sys
import tempfile

TESTS = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, TESTS)
sys.path.insert(0, os.path.dirname(TESTS))
from harness import Check
import libpath  # noqa: F401  (the shared library: its taskbar reader when it has one)
from nfua_common import testing
import placement

check = Check()
W, H = 790, 646                     # the flyout, logical px
MON = [0, 0, 3840, 2160]            # screen px, scale 2


def bar(edge, search=True):
    """A stand-in of the taskbar's file for a 4K screen at 200 %: 92 screen px thick."""
    if edge == "bottom":
        rect, start, srch = [0, 2068, 3840, 92], [0, 2068, 104, 92], [104, 2068, 96, 92]
    elif edge == "top":
        rect, start, srch = [0, 0, 3840, 92], [0, 0, 104, 92], [104, 0, 96, 92]
    elif edge == "left":
        rect, start, srch = [0, 0, 124, 2160], [0, 0, 124, 92], [0, 92, 124, 92]
    else:
        rect, start, srch = [3716, 0, 124, 2160], [3716, 0, 124, 92], [3716, 92, 124, 92]
    parts = {"start": start}
    if search:
        parts["search"] = srch
    return {"version": 1, "scale": 2, "monitor": MON, "edge": edge, "rect": rect, "shown_rect": rect,
            "autohide": {"on": False, "shown": True}, "parts": parts}


def qt_px(v, k):
    """Qt's logical -> screen px (qRound, halves away from zero)."""
    return int(v * k + 0.5) if v >= 0 else -int(-v * k + 0.5)


def bar_at(edge, k):
    """The taskbar's file on a 4K screen at scale K: round(46 x K) px thick (69 at 150 %), Start round(52 x K)
    wide, Search next to it (the classic bar at the normal size, as the taskbar writes it)."""
    t, sb = int(round(46 * k)), int(round(52 * k))
    if edge == "bottom":
        rect, start, srch = [0, 2160 - t, 3840, t], [0, 2160 - t, sb, t], [sb, 2160 - t, sb, t]
    elif edge == "top":
        rect, start, srch = [0, 0, 3840, t], [0, 0, sb, t], [sb, 0, sb, t]
    elif edge == "left":
        rect, start, srch = [0, 0, t, 2160], [0, 0, t, sb], [0, sb, t, sb]
    else:
        rect, start, srch = [3840 - t, 0, t, 2160], [3840 - t, 0, t, sb], [3840 - t, sb, t, sb]
    return {"version": 1, "scale": k, "gtk_scale": int(k), "monitor": MON, "edge": edge, "rect": rect,
            "shown_rect": rect, "autohide": {"on": False, "shown": True}, "parts": {"start": start, "search": srch}}


def main():
    check.section("each edge, at the Search part")
    want = {"bottom": (52, 1034 - H), "top": (52, 46), "left": (62, 46), "right": (1858 - W, 46)}
    for e, xy in want.items():
        got = placement.place(bar(e), W, H, 2.0)
        check(got == xy, "%s bar: the flyout at %s" % (e, xy), got)

    check.section("without a Search part: at Start")
    want = {"bottom": (0, 1034 - H), "top": (0, 46), "left": (62, 0), "right": (1858 - W, 0)}
    for e, xy in want.items():
        got = placement.place(bar(e, search=False), W, H, 2.0)
        check(got == xy, "%s bar: at Start %s" % (e, xy), got)

    check.section("the bar's own rules")
    g = bar("bottom")
    g["rect"] = [0, 2158, 3840, 2]                       # auto-hidden: the 2 px line; shown_rect wins
    check(placement.place(g, W, H, 2.0) == (52, 1034 - H), "an auto-hidden bar: placed by shown_rect")
    g = bar("bottom")
    g["parts"]["search"] = [3700, 2068, 96, 92]           # far right: kept inside the monitor
    check(placement.place(g, W, H, 2.0) == (1920 - W, 1034 - H), "kept inside the monitor",
          placement.place(g, W, H, 2.0))
    g = bar("left")
    g["parts"]["search"] = [0, 2000, 124, 92]
    check(placement.place(g, W, H, 2.0) == (62, 1080 - H), "kept inside the monitor (left bar, low part)")
    g = bar("bottom")
    g["monitor"], g["rect"], g["shown_rect"] = [3840, 0, 3840, 2160], [3840, 2068, 3840, 92], [3840, 2068, 3840, 92]
    g["parts"] = {"start": [3840, 2068, 104, 92]}
    # Qt keeps a screen's screen px top-left as its logical top-left (measured 2026-11-26 on a private screen
    # with two monitors at 150 % and 200 %: the right one at 1920,0 was logical 1920,0); until 2026-11-26 this
    # expected 1920 (= 3840 / 2), a spot on the FIRST monitor
    check(placement.place(g, W, H, 2.0) == (3840, 1034 - H),
          "a second monitor on the right: on that monitor (logical x = its screen px corner 3840)",
          placement.place(g, W, H, 2.0))
    for k in (1.25, 1.5, 1.75):
        got = placement.place(g, W, H, k)
        check(got is not None and got[0] == 3840 and 3840 + qt_px(got[0] - 3840, k) == 3840,
              "a second monitor at %g: lined up with its Start at screen px 3840" % k, got)
    check(placement.place(bar("bottom"), W, H, 1.0) == (104, 2068 - H), "an app that draws 1:1 (dpr 1)")

    check.section("fractional scales (Wave B): where Qt really puts the window")
    for k in (1.25, 1.5, 1.75, 2.0):
        for e in ("bottom", "top", "left", "right"):
            g = bar_at(e, k)
            got = placement.place(g, W, H, k)
            if got is None:
                check(False, "%g, %s bar: placed" % (k, e))
                continue
            x, y = qt_px(got[0], k), qt_px(got[1], k)            # the window's screen px, as Qt maps it
            nw, nh = qt_px(W, k), qt_px(H, k)
            bx, by, bw, bh = g["rect"]
            gap = {"bottom": by - (y + nh), "top": y - (by + bh), "left": x - (bx + bw), "right": bx - (x + nw)}[e]
            corner = {"bottom": by - nh, "top": by + bh, "left": bx + bw, "right": bx - nw}[e]
            reach = corner in {qt_px(n, k) for n in range(0, int(3840 / k) + 2)}
            check(gap == (0 if reach else 1), "%g, %s bar: flush, never covering the bar (gap %d px, %s)"
                  % (k, e, gap, "exact" if reach else "that px is not reachable: 1 px gap at most"), (got, x, y, g["rect"]))
            sx, sy = g["parts"]["search"][:2]
            along = x - sx if e in ("bottom", "top") else y - sy
            check(abs(along) <= 1, "%g, %s bar: at the Search button (%+d px)" % (k, e, along), (got, x, y))
    # this PC (200 %): the same spots as before 2026-11-26
    for e, xy in {"bottom": (52, 1034 - H), "top": (52, 46), "left": (62, 46), "right": (1858 - W, 46)}.items():
        check(placement.place(bar(e), W, H, 2.0) == xy, "2.0, %s bar: the same spot as before (%s)" % (e, xy))

    check.section("nothing usable: the caller keeps the old place")
    for g, what in ((None, "no file"), ({}, "empty"), (dict(bar("bottom"), edge="middle"), "unknown edge"),
                    (dict(bar("bottom"), rect=None, shown_rect=None), "no rect"),
                    (dict(bar("bottom"), rect="x", shown_rect=[1, 2]), "broken rects")):
        check(placement.place(g, W, H, 2.0) is None, "%s -> None" % what)

    check.section("reading the file")
    with tempfile.TemporaryDirectory(prefix="w10s-place-") as d:
        f = os.path.join(d, "geometry.json")
        os.environ["NFUA_TASKBAR_GEOMETRY_FILE"] = f
        try:
            from nfua_common import taskbar   # noqa: F401
            lib = True
        except ImportError:
            lib = False
        print("   reader: %s" % ("nfua_common.taskbar" if lib else "placement.py (the library has no taskbar module)"))
        check(placement.geometry() is None, "no file -> None")
        with open(f, "w") as fh:
            json.dump(bar("left"), fh)
        g = placement.geometry()
        check(g is not None and g["edge"] == "left", "a stand-in file is read", g and g.get("edge"))
        with open(f, "w") as fh:
            fh.write("{not json")
        check(placement.geometry() is None, "a broken file -> None")
        with open(f, "w") as fh:
            json.dump(dict(bar("left"), version=2), fh)
        check(placement.geometry() is None, "an incompatible version -> None")
    library_helpers(check)
    layouts(check)
    # first-run size of the settings window: kept when it fits in 90 % of the work area, else shrunk
    for area, exp in (((1920, 1032), (760, 800)),          # 4K at 200 % (logical): as before
                      ((1366, 728), (622, 655)),            # a laptop at 100 %
                      ((1280, 770), (658, 693))):
        got = placement.fit((760, 800), area)
        check(got == exp, "first-run size on a %dx%d work area: %s" % (area + (exp,)), got)
    check(placement.fit((760, 800), (300, 200), (400, 300)) == (400, 300),
          "a work area below the window's minimum: the minimum wins")
    return check.done()


def _old_qround(v):
    return int(v + 0.5) if v >= 0 else -int(-v + 0.5)


def _old_snap(native, base, d, mode):
    """placement.snap as it was before Wave C (the reference for the library's snap_logical)."""
    import math
    want = native - base
    t = want / d
    cands = range(math.floor(t) - 1, math.ceil(t) + 2)
    px = {n: _old_qround(n * d) for n in cands}
    exact = [n for n in cands if px[n] == want]
    if exact:
        return min(exact, key=lambda n: abs(n - t))
    if mode == "le":
        return max(n for n in cands if px[n] <= want)
    if mode == "ge":
        return min(n for n in cands if px[n] >= want)
    return min(cands, key=lambda n: (abs(px[n] - want), n))


def library_helpers(check):
    """Wave C: qRound and the snapping are nfua_common 0.2.37's (qt.qround / qt.snap_logical); this
    app has no copies left, asks for 0.2.37, and every answer is the old copy's."""
    import ast
    from nfua_common import qt as nqt
    check.section("library helpers (nfua_common 0.2.37)")
    src = open(placement.__file__, encoding="utf-8").read()
    tree = ast.parse(src)
    defs = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    check(not (defs & {"qround", "snap"}), "placement.py defines no qround / snap of its own", defs & {"qround", "snap"})
    check(placement.qround is nqt.qround and placement.snap_logical is nqt.snap_logical,
          "placement uses nfua_common.qt.qround / snap_logical")
    req = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "require"
           and getattr(getattr(n.func, "value", None), "id", "") == "nfua_common"]
    check(any(len(c.args) == 2 and getattr(c.args[1], "value", "") == "0.2.37" for c in req),
          "placement.py asks for nfua_common 0.2.37 (nfua_common.require)")
    bad, n = [], 0
    for d in (1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5, 3.0):
        for mode in ("le", "ge", "near"):
            for base in (0.0, 3840.0, 1920.0, -1920.0):
                for off in range(0, 300, 7):
                    native = base + off
                    n += 1
                    a, b = nqt.snap_logical(native, base, d, mode), _old_snap(native, base, d, mode)
                    if a != b:
                        bad.append((native, base, d, mode, a, b))
    check(not bad, "snap_logical = the old placement.snap in all %d cases (8 scales, 3 modes, 4 monitor corners)" % n, bad[:4])
    for v in (22.5, -1.25, -1.5, 0.49999, 3.5, 1581.0, -0.5):
        check(nqt.qround(v) == _old_qround(v), "qround(%g) as the old copy" % v)


def layouts(check):
    """Wave A item 5 (2026-11-27): flyout.layout auto / full / compact.  The logical work area = Qt's
    available area minus the taskbar (when no strut keeps it out already); auto = Compact below 1280 x
    800; Compact = 440 px list, <= 78 % of the work area high, the Full width when expanded."""
    check.section("Full / Compact layout (flyout.layout)")

    def screen(sw, sh, k, thick, strut=False):
        """(Qt's logical available area, the stand-in bar dict) for a SW x SH px screen at scale K with a
        bottom bar THICK px high; STRUT: a window manager already keeps the bar out of the area."""
        lw, lh = int(round(sw / k)), int(round(sh / k))          # Qt: 1366 / 1.25 = 1092.8 -> 1093
        g = {"version": 1, "scale": k, "monitor": [0, 0, sw, sh], "edge": "bottom", "rect": [0, sh - thick, sw, thick],
             "shown_rect": [0, sh - thick, sw, thick], "parts": {}}
        return ((0, 0, lw, lh - (int(round(thick / k)) if strut else 0)), g)

    cases = [  # name, screen w, h, scale, bar px, the work area, the layout auto picks
        ("1366 x 768 at 125 % (logical 1093 x 614)", 1366, 768, 1.25, 58, (0, 0, 1093, 568), "compact"),
        ("1920 x 1200 at 175 % (logical 1097 x 686)", 1920, 1200, 1.75, 80, (0, 0, 1097, 640), "compact"),
        ("1920 x 1080 at 100 %", 1920, 1080, 1.0, 46, (0, 0, 1920, 1034), "full"),
        ("this PC: 3840 x 2160 at 200 %", 3840, 2160, 2.0, 92, (0, 0, 1920, 1034), "full"),
        ("a 566 px high work area", 1280, 612, 1.0, 46, (0, 0, 1280, 566), "compact"),
    ]
    for name, sw, sh, k, thick, work, want in cases:
        for strut in (False, True):
            avail, g = screen(sw, sh, k, thick, strut)
            got = placement.work_area(avail, g)
            # Qt's own area is whole logical px (614.4 -> 614); the cut at a fractional bar top rounds down
            check(got[2] == work[2] and abs(got[3] - work[3]) <= 1, "%s%s: work area %s" % (
                name, " (strut)" if strut else "", work), got)
            check(placement.layout_mode("auto", got) == want, "%s%s: auto = %s" % (name, " (strut)" if strut else "", want))
        check(placement.layout_mode("full", work) == "full" and placement.layout_mode("compact", work) == "compact",
              "%s: full / compact are taken as they are" % name)
    check(placement.layout_mode("bogus", (0, 0, 1000, 600)) == "compact" and placement.layout_mode(None, (0, 0, 1920, 1034))
          == "full", "an unknown value counts as auto")
    for ww, wh, want in ((1279, 1034, "compact"), (1280, 800, "full"), (1920, 799, "compact"), (1280, 799, "compact")):
        check(placement.layout_mode("auto", (0, 0, ww, wh)) == want, "auto at the threshold: %d x %d = %s" % (ww, wh, want))
    # sizes
    for work, coll, exp in (((0, 0, 1093, 568), (440, 443, 440), (790, 443, 440)),
                            ((0, 0, 1097, 640), (440, 499, 440), (790, 499, 440)),
                            ((0, 0, 1280, 566), (440, 441, 440), (790, 441, 440)),
                            ((0, 0, 1920, 1034), (440, 646, 440), (790, 646, 440)),   # forced compact on this PC
                            ((0, 0, 700, 500), (440, 390, 440), (700, 390, 400)),     # narrow: the pane keeps 300
                            ((0, 0, 400, 300), (400, 234, 400), (400, 234, 240))):  # tiny: list 240, pane 160
        got_c, got_e = placement.compact_size(work), placement.compact_size(work, expanded=True)
        check(got_c == coll and got_e == exp, "compact on %d x %d: %s collapsed, %s expanded" % (work[2], work[3], coll, exp),
              (got_c, got_e))
        check(got_c[1] <= work[3] * 0.78, "compact on %d x %d: at most 78 %% of the work area high" % work[2:])
    check(placement.compact_size((0, 0, 1093, 568), (700, 400)) == (440, 400, 440),
          "a smaller Full height in config.json caps the Compact height too")
    # the bar elsewhere: nothing cut
    avail, g = screen(3840, 2160, 2.0, 92)
    g2 = dict(g, monitor=[3840, 0, 3840, 2160], rect=[3840, 2068, 3840, 92], shown_rect=[3840, 2068, 3840, 92])
    check(placement.work_area(avail, g2) == (0, 0, 1920, 1080), "a bar on the other monitor: the area as Qt says")
    check(placement.work_area(avail, None) == (0, 0, 1920, 1080), "no taskbar file: the area as Qt says")
    for edge, rect, exp in (("top", [0, 0, 3840, 92], (0, 46, 1920, 1034)), ("left", [0, 0, 124, 2160], (62, 0, 1858, 1080)),
                            ("right", [3716, 0, 124, 2160], (0, 0, 1858, 1080))):
        g3 = dict(g, edge=edge, rect=rect, shown_rect=rect)
        check(placement.work_area(avail, g3) == exp, "a %s bar: work area %s" % (edge, exp), placement.work_area(avail, g3))
    check(placement.layout_mode("auto", placement.work_area(avail, dict(g, edge="left", rect=[0, 0, 124, 2160],
                                                                        shown_rect=[0, 0, 124, 2160]))) == "full",
          "this PC with the bar on the left: still Full")
    # config
    import config as C
    check(C.DEFAULTS["flyout"]["layout"] == "auto" and C.LAYOUT_CHOICES == placement.LAYOUTS == ("auto", "full", "compact"),
          "config.py: flyout.layout, default auto, choices auto / full / compact")
    check(C.DEFAULTS["flyout"]["width"] == 790 and C.DEFAULTS["flyout"]["height"] == 646, "the Full size is still 790 x 646")


if __name__ == "__main__":
    testing.qt_exit(main())
