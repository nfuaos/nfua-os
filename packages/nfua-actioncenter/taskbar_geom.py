"""Where the panel and the toasts go, by the taskbar's position (contract:
<notes>/taskbar-geometry.md, section 3, Action Center row; 2026-11-16).

    panel   down the right side of the work area, full work-area height (left of a right-hand
            bar, below a top bar, above a bottom one)
    toasts  the work area's corner nearest the clock: bottom right for a bottom or right bar,
            top right for a top bar, bottom left for a left bar

The bar is read through `nfua_common.taskbar.geometry()` when the library has it; with an older
library the file is read here, once per placement (when the panel opens, when a toast is placed:
no polling, no inotify of our own). Live updates while something is shown come from the
library's `watch()` only. No file (no taskbar, or a taskbar without the file) = exactly the old
placement: Qt's available geometry of the screen.

Everything below `geometry()` is a pure function over the dict, so the tests feed stand-in dicts
and a stand-in file (NFUA_TASKBAR_GEOMETRY_FILE).

Several monitors (audit H-24, 2026-11-26): the panel and the toasts go on the monitor the taskbar
is on (the file's `monitor`; the taskbar sits on the primary monitor, where the notification area
is, as in the classic layout). `screen_for()` finds that Qt screen; screen px become logical px
around THAT screen's origin (Qt keeps a screen's native top-left as its logical top-left and
divides only the distance from it), so a monitor that does not start at 0,0 is not halved into
its neighbour. Without a file: the panel opens on the pointer's screen, the toasts on the
primary screen (callers decide; see panel.open / toasts._place)."""

import json
import os

EDGES = ("bottom", "top", "left", "right")


def _path():
    """The taskbar's geometry file: the library's geometry_file() (new name first, the taskbar's
    old runtime folder only as its fallback); an older library: the same rule by hand."""
    try:
        from nfua_common import taskbar
        if hasattr(taskbar, "geometry_file"):
            return taskbar.geometry_file()
    except Exception:
        pass
    if os.environ.get("NFUA_TASKBAR_GEOMETRY_FILE"):
        return os.environ["NFUA_TASKBAR_GEOMETRY_FILE"]
    rt = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return os.path.join(rt, "nfua", "taskbar", "geometry.json")


def _lib():
    try:
        from nfua_common import taskbar
        return taskbar if hasattr(taskbar, "geometry") else None
    except Exception:
        return None


def geometry():
    """The taskbar's geometry dict, or None (no file, unreadable, unknown version)."""
    lib = _lib()
    try:
        g = lib.geometry() if lib else json.load(open(_path()))
    except (OSError, ValueError):
        return None
    return g if valid(g) else None


def valid(g):
    try:
        return (isinstance(g, dict) and int(g.get("version", 0)) == 1 and g.get("edge") in EDGES
                and len(g["workarea"]) == 4 and g["workarea"][2] > 0 and g["workarea"][3] > 0)
    except (KeyError, TypeError, ValueError):
        return False


def watch(callback):
    """The library's watch (callback(geometry_or_None)); None with an older library."""
    lib = _lib()
    if lib is None or not hasattr(lib, "watch"):
        return None
    try:
        return lib.watch(lambda g: callback(g if valid(g) else None))
    except Exception:
        return None


def _native(scr):
    """(x, y, w, h) of a Qt screen in screen px: Qt keeps the native top-left as the logical one
    and divides only the size by the device pixel ratio."""
    geo, d = scr.geometry(), scr.devicePixelRatio() or 1.0
    return (geo.x(), geo.y(), round(geo.width() * d), round(geo.height() * d))


def screen_for(g, screens):
    """The Qt screen (of `screens`) the taskbar is on: the one holding the centre of the file's
    `monitor` (else of its `workarea`), else the one overlapping it most; None without a file
    or a match."""
    if not g:
        return None
    rect = g.get("monitor") if isinstance(g.get("monitor"), (list, tuple)) and len(g.get("monitor")) == 4 else g["workarea"]
    try:
        mx, my, mw, mh = (int(v) for v in rect)
    except (TypeError, ValueError):
        return None
    cx, cy = mx + mw // 2, my + mh // 2
    best, best_area = None, 0
    for scr in screens:
        x, y, w, h = _native(scr)
        if x <= cx < x + w and y <= cy < y + h:
            return scr
        ow = min(mx + mw, x + w) - max(mx, x)
        oh = min(my + mh, y + h) - max(my, y)
        if ow > 0 and oh > 0 and ow * oh > best_area:
            best, best_area = scr, ow * oh
    return best


def workarea(g, dpr, origin=(0, 0)):
    """The work area in Qt's logical px, (x, y, w, h); the file is in screen px. `origin` is the
    top-left of the screen it is on (screen px = logical px there, see the module text)."""
    d = dpr or 1.0
    ox, oy = origin
    x, y, w, h = g["workarea"]
    return (ox + round((x - ox) / d), oy + round((y - oy) / d), round(w / d), round(h / d))


def screen_scale(scr):
    """(dpr, origin) of a Qt screen for workarea() / panel_rect() / toast_spots(); (1.0, (0, 0))
    for None."""
    if scr is None:
        return 1.0, (0, 0)
    geo = scr.geometry()
    return scr.devicePixelRatio() or 1.0, (geo.x(), geo.y())


def panel_rect(g, avail, width, dpr, origin=(0, 0)):
    """(x, y, w, h) of the panel. avail = (x, y, w, h) of Qt's available geometry, used when g is
    None (the old placement, unchanged)."""
    x, y, w, h = workarea(g, dpr, origin) if g else avail
    return (x + w - width, y, width, h)


def toast_corner(g):
    """'br', 'tr' or 'bl': the work area's corner nearest the clock."""
    edge = g.get("edge") if g else "bottom"
    return {"top": "tr", "left": "bl"}.get(edge, "br")


def toast_spots(g, avail, dpr, heights, width, margin, gap, corner=None, origin=(0, 0)):
    """Top-left (x, y) of each toast, heights in the order shown (oldest first). The newest sits
    in the corner; older ones stack away from it (up from a bottom corner, down from a top one).
    `corner` ("br", "tr", "bl", "tl") overrides the one nearest the clock (look key toast_corner)."""
    x, y, w, h = workarea(g, dpr, origin) if g else avail
    corner = corner or toast_corner(g)
    tx = x + margin if corner in ("bl", "tl") else x + w - margin - width
    out = [None] * len(heights)
    if corner in ("tr", "tl"):
        cy = y + margin
        for i in reversed(range(len(heights))):
            out[i] = (tx, cy)
            cy += heights[i] + gap
    else:
        cy = y + h - margin
        for i in reversed(range(len(heights))):
            cy -= heights[i]
            out[i] = (tx, cy)
            cy -= gap
    return out
