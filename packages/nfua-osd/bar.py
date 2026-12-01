"""Where the taskbar is (contract: the shell notes, taskbar-geometry.md), for placing the panel.

    geometry()                     the taskbar's geometry dict, or None (no taskbar / no file /
                                   unreadable / incompatible version / writer gone)
    workarea(geo, fallback)        (x, y, w, h) of the work area from the file, else `fallback`
    place(pos, size, area, margin) (x, y) of the panel: `pos` corner of `area` with `margin`
    screen_for(geo, screens)       the Qt screen the taskbar is on (several monitors), or None

Read through `nfua_common.taskbar` when the library has it, else the file itself
($NFUA_TASKBAR_GEOMETRY_FILE, else $XDG_RUNTIME_DIR/nfua/taskbar/geometry.json). No file means
exactly the old placement (Qt's available geometry = _NET_WORKAREA). The panel reads it each
time it is placed (every show): no watch, no polling, no wake-up while hidden; while shown a
library watch (if there is one) moves it at once."""

import json
import os

try:                                    # newer library: its reader (fallbacks, watch)
    from nfua_common import taskbar as _lib
except ImportError:
    _lib = None

POSITIONS = ("top-left", "top-center", "top-right", "bottom-left", "bottom-right")


def path():
    p = os.environ.get("NFUA_TASKBAR_GEOMETRY_FILE")
    if p:
        return p
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "nfua", "taskbar", "geometry.json")


def _alive(pid):
    try:
        os.kill(int(pid), 0)
    except PermissionError:
        return True
    except (OSError, ValueError, TypeError, OverflowError):
        return False
    return True


def _own_read():
    try:
        with open(path()) as f:
            geo = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(geo, dict) or geo.get("version") != 1:
        return None
    if "pid" in geo and not _alive(geo["pid"]):      # the taskbar died without removing it
        return None
    return geo


def geometry():
    # The test variable is the contract's; an older library may not know it, so it goes first.
    if _lib is not None and hasattr(_lib, "geometry") and not os.environ.get("NFUA_TASKBAR_GEOMETRY_FILE"):
        try:
            geo = _lib.geometry()
            return geo if isinstance(geo, dict) else None
        except Exception:
            pass
    return _own_read()


def _rect(v):
    if not isinstance(v, (list, tuple)) or len(v) != 4:
        return None
    try:
        x, y, w, h = (int(n) for n in v)
    except (TypeError, ValueError):
        return None
    return (x, y, w, h) if w > 0 and h > 0 else None


def workarea(geo, fallback):
    """The file's work area; with auto-hide on that is the whole monitor (the classic rule)."""
    if not isinstance(geo, dict):
        return fallback
    return _rect(geo.get("workarea")) or fallback


def place(pos, size, area, margin):
    """`pos` corner of `area` (x, y, w, h), `margin` (mx, my) in, for a panel of `size` (w, h).
    A top / left bar moves the top-left panel below / right of it; a bottom / right bar does
    not move it (the work area starts at the screen corner)."""
    w, h = size
    ax, ay, aw, ah = area
    mx, my = margin
    if pos not in POSITIONS:
        pos = "top-left"
    if pos.endswith("right"):
        x = ax + aw - mx - w
    elif pos == "top-center":
        x = ax + (aw - w) // 2
    else:
        x = ax + mx
    y = ay + my if pos.startswith("top") else ay + ah - my - h
    return x, y


def screen_for(geo, screens):
    """The Qt screen the taskbar is on (the centre of the file's `monitor`, else of its
    `workarea`, in screen px; the panel runs with Qt's scaling off, so a screen's geometry is in
    screen px too), else None (no file, no match). Several monitors: audit H-24."""
    if not isinstance(geo, dict):
        return None
    r = _rect(geo.get("monitor")) or _rect(geo.get("workarea"))
    if not r:
        return None
    cx, cy = r[0] + r[2] // 2, r[1] + r[3] // 2
    for scr in screens:
        g = scr.geometry()
        if g.x() <= cx < g.x() + g.width() and g.y() <= cy < g.y() + g.height():
            return scr
    return None


def watch(callback):
    """The library's watch when it has one (inotify, re-armed), else None: then the panel just
    reads the file on each show."""
    if _lib is None or not hasattr(_lib, "watch") or os.environ.get("NFUA_TASKBAR_GEOMETRY_FILE"):
        return None
    try:
        return _lib.watch(callback)
    except Exception:
        return None
