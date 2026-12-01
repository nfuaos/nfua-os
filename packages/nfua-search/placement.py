"""Where the Win+S flyout opens: next to the taskbar, on whichever screen edge the bar sits.

Contract: notes/taskbar-geometry.md (owner: the taskbar chat), row "Search" in section 3:
the flyout opens at the bar's Search button / box the way the Start menu opens at Start; without a
`search` part, at Start:

    bottom bar: above it, left edges lined up        top bar: below it, left edges lined up
    left bar:   right of the bar, top edges lined up right bar: left of the bar, top edges lined up

The bar's file is the one the shared library names (`nfua_common.taskbar.geometry_file()`: the
override, else $XDG_RUNTIME_DIR/nfua/taskbar/geometry.json, the bar's old folder only while it is
used); without the library the same places are tried here.  Read only when the flyout opens,
never watched or polled. No file = no taskbar of ours = exactly the old placement (the caller's).

Plain Python, no Qt: `place()` is tested with stand-in dicts (tests/test_place.py). Qt's qRound and
the snapping to a reachable screen px are the library's (`nfua_common.qt.qround` / `qt.snap_logical`,
0.2.37; the copies here before Wave C gave the same answers).
"""
import json
import os

import libpath  # noqa: F401  (the shared library's folder, before its first import)
import nfua_common
nfua_common.require(1, "0.2.37")    # qt.qround / qt.snap_logical (this file's own copies until Wave C)
from nfua_common.qt import qround, snap_logical   # plain Python: no Qt is loaded

EDGES = ("bottom", "top", "left", "right")


def geometry_file():
    """The taskbar's geometry file: the library's answer, else the same places tried here."""
    try:
        from nfua_common import taskbar
        return taskbar.geometry_file()
    except Exception:                                    # noqa: BLE001 - no library on the path
        pass
    path = os.environ.get("NFUA_TASKBAR_GEOMETRY_FILE")
    if path:
        return path
    import others
    cands = others.candidates("taskbar", "runtime", "geometry.json")
    return next((p for p in cands if os.path.exists(p)), cands[0])


def geometry():
    """The taskbar's geometry dict, or None (no taskbar of ours, unreadable, an unknown version)."""
    try:
        with open(geometry_file(), encoding="utf-8") as f:
            g = json.load(f)
    except (OSError, ValueError):
        g = None
    if not isinstance(g, dict) or g.get("version", 1) != 1 or g.get("edge") not in EDGES:
        return None
    return g


def _rect(v):
    """[x, y, w, h] of numbers, or None."""
    if isinstance(v, (list, tuple)) and len(v) == 4 and all(isinstance(n, (int, float)) for n in v):
        return [float(n) for n in v]
    return None


def place(g, w, h, dpr=1.0):
    """Top-left corner (logical px, ints) for a flyout of w x h logical px next to the bar of `g`,
    or None when `g` says nothing usable (the caller keeps its old placement).

    `g` is in screen px; `dpr` is the screen's device pixel ratio (2 at 200 % with Qt scaling, 1.5 at
    150 %, 1 when the app draws 1:1). The result is kept inside the bar's monitor.
    Qt's mapping (measured 2026-11-26): a screen's logical top-left IS its screen px top-left (a
    second monitor at 3840,0 is at logical 3840,0 at any scale), and a window at logical L on it sits
    at screen px corner + qRound((L - corner) x dpr), qRound(size x dpr) big. So the wanted screen px
    corner is worked out first and then turned into the logical spot whose screen px reach it: flush
    against the bar at whole and fractional scales, never covering it (a 1 px gap at worst where no
    logical px reaches it). Before 2026-11-26 every number was divided by dpr and rounded: the flyout
    covered the bar's top px at 150 % and a second monitor's bar sent it to the wrong place."""
    if not g:
        return None
    edge = g.get("edge")
    bar = _rect(g.get("shown_rect")) or _rect(g.get("rect"))      # an auto-hidden bar: where it comes out
    mon = _rect(g.get("monitor"))
    if edge not in EDGES or bar is None:
        return None
    parts = g.get("parts") if isinstance(g.get("parts"), dict) else {}
    anchor = _rect(parts.get("search")) or _rect(parts.get("start")) or bar
    d = float(dpr) if dpr and dpr > 0 else 1.0
    nw, nh = qround(w * d), qround(h * d)                          # the window's real size in screen px
    bx, by, bw, bh = bar
    ax, ay = anchor[0], anchor[1]
    if edge == "bottom":
        x, y = ax, by - nh
    elif edge == "top":
        x, y = ax, by + bh
    elif edge == "left":
        x, y = bx + bw, ay
    else:
        x, y = bx - nw, ay
    ox, oy = (mon[0], mon[1]) if mon is not None else (0.0, 0.0)
    if mon is not None:                                  # never past the monitor (a part near the far end)
        mx, my, mw, mh = mon
        x = max(mx, min(x, mx + mw - nw))
        y = max(my, min(y, my + mh - nh))
    xmode = {"left": "ge", "right": "le"}.get(edge, "near")
    ymode = {"top": "ge", "bottom": "le"}.get(edge, "near")
    return int(ox) + snap_logical(x, ox, d, xmode), int(oy) + snap_logical(y, oy, d, ymode)


def fit(size, area, minimum=(0, 0), frac=0.9):
    """A first-run window size: SIZE (w, h) when it fits in FRAC of AREA (the screen's available
    w, h), else shrunk to it keeping the aspect; never below MINIMUM (which wins on a screen smaller
    than it). Plain numbers; the settings window passes its screen. (A library helper will replace it.)"""
    w, h = size
    f = min(1.0, area[0] * frac / w, area[1] * frac / h)
    return max(int(w * f), minimum[0]), max(int(h * f), minimum[1])


# ------------------------------------------------------------------ Full / Compact layout (flyout.layout)
LAYOUTS = ("auto", "full", "compact")
COMPACT_BELOW = (1280, 800)     # auto: Compact when the logical work area is narrower OR lower than this
COMPACT_W = 440                 # the Compact list (logical px)
COMPACT_MAX_H = 0.78            # Compact: at most this part of the work area's height
PANE_MIN_W = 300                # the preview pane next to an expanded Compact list, at least


def work_area(avail, bar=None):
    """The logical work area (x, y, w, h) of a screen: AVAIL = Qt's availableGeometry (x, y, w, h),
    with the taskbar of geometry dict BAR cut off when AVAIL still covers it (no window manager /
    no strut: Qt then reports the whole screen).  A bar on another monitor, or one the strut already
    keeps out, changes nothing.  BAR is in screen px; its monitor's screen px top-left is its logical
    top-left (see place()), and its 'scale' turns the rest into logical px."""
    x, y, w, h = (float(n) for n in avail)
    r = _rect((bar or {}).get("shown_rect")) or _rect((bar or {}).get("rect"))
    mon = _rect((bar or {}).get("monitor"))
    edge = (bar or {}).get("edge")
    try:
        d = float((bar or {}).get("scale") or 1.0)
    except (TypeError, ValueError):
        d = 1.0
    if r is None or edge not in EDGES or d <= 0:
        return int(x), int(y), int(w), int(h)
    ox, oy = (mon[0], mon[1]) if mon is not None else (0.0, 0.0)
    bl, bt = ox + (r[0] - ox) / d, oy + (r[1] - oy) / d
    br, bb = bl + r[2] / d, bt + r[3] / d
    if bl >= x + w or br <= x or bt >= y + h or bb <= y:
        return int(x), int(y), int(w), int(h)          # not on this area (another monitor / outside the strut)
    if edge == "bottom":
        h = min(h, bt - y)
    elif edge == "top":
        h, y = h - max(0.0, bb - y), max(y, bb)
    elif edge == "left":
        w, x = w - max(0.0, br - x), max(x, br)
    else:
        w = min(w, bl - x)
    return int(round(x)), int(round(y)), max(0, int(w)), max(0, int(h))


def layout_mode(setting, work):
    """'full' or 'compact' for the flyout.layout SETTING ('auto' / 'full' / 'compact'; anything else =
    auto) on the logical work area WORK (x, y, w, h).  auto: Compact below 1280 x 800 (narrower OR
    lower), else Full."""
    if setting in ("full", "compact"):
        return setting
    ww, wh = work[2], work[3]
    return "compact" if ww < COMPACT_BELOW[0] or wh < COMPACT_BELOW[1] else "full"


def compact_size(work, full=(790, 646), expanded=False):
    """(window w, h, list w) of the Compact flyout on the logical work area WORK (x, y, w, h).
    Height: the Full height, at most 78 % of the work area's height.  Collapsed: the list alone,
    COMPACT_W wide (never wider than the work area).  Expanded (the preview pane shown): as wide as
    Full, never wider than the work area; the list keeps COMPACT_W unless the pane would get less
    than PANE_MIN_W."""
    ww, wh = int(work[2]), int(work[3])
    h = max(1, min(int(full[1]), int(wh * COMPACT_MAX_H)))
    lw = max(1, min(COMPACT_W, ww))
    if not expanded:
        return lw, h, lw
    w = max(lw, min(int(full[0]), ww))
    if w - lw < PANE_MIN_W:
        lw = max(min(lw, 240), w - PANE_MIN_W)
    return w, h, lw
