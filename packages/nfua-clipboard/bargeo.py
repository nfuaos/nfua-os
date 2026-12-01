"""Where the taskbar is (contract: notes/taskbar-geometry.md, section 3).

Pure functions over the geometry dict (screen px; "scale" = px per logical px) plus a guarded
reader: nfua_common.taskbar.geometry() when the library has it, else the file itself (read once
per call, no watching).  No file / unreadable = None = the code path of before, unchanged."""
import json
import os

from PyQt6.QtCore import QRect, QPoint


def geometry():
    try:
        from nfua_common import taskbar as _tb
        return _tb.geometry()
    except Exception:
        pass
    try:
        from nfua_common import legacy
        env_path = legacy.getenv("NFUA_TASKBAR_GEOMETRY_FILE")
    except Exception:
        env_path = os.environ.get("NFUA_TASKBAR_GEOMETRY_FILE")
    path = env_path or os.path.join(
        os.environ.get("XDG_RUNTIME_DIR", "/run/user/%d" % os.getuid()), "nfua", "taskbar", "geometry.json")
    try:
        with open(path) as f:
            g = json.load(f)
        return g if isinstance(g, dict) and g.get("edge") in ("bottom", "top", "left", "right") else None
    except (OSError, ValueError):
        return None


def _rect(r, s):
    return QRect(round(r[0] / s), round(r[1] / s), round(r[2] / s), round(r[3] / s))


def _scale(g):
    s = g.get("scale")
    return s if isinstance(s, (int, float)) and s > 0 else 1


def on_bar_screen(g, screen_rect):
    """True when `screen_rect` (logical) is the monitor the bar sits on."""
    try:
        return _rect(g["monitor"], _scale(g)).intersects(screen_rect)
    except (KeyError, TypeError, IndexError):
        return False


def work_area(g, screen_rect, qt_area):
    """The free part of the screen (logical).  Only the bar's own monitor is cut."""
    if not g or not on_bar_screen(g, screen_rect):
        return qt_area
    try:
        wa = _rect(g["workarea"], _scale(g))
    except (KeyError, TypeError, IndexError):
        return qt_area
    return wa if wa.width() > 0 and wa.height() > 0 else qt_area


def tray_point(g):
    """Logical centre of the tray part (else the clock) on the bar, or None."""
    if not g:
        return None
    for k in ("tray", "network", "clock", "solarclock"):
        p = (g.get("parts") or {}).get(k)
        if p and p[2] > 0 and p[3] > 0:
            return _rect(p, _scale(g)).center()
    return None


def flyout_pos(g, area, w, h, tray):
    """Top-left of a flyout of w x h (logical) opened from the tray at `tray`, flush against the
    bar on its side of `area`.  No geometry: the old rule (bottom bar above, else top)."""
    way = (g or {}).get("popups_open")
    if way == "right":                       # left bar: beside it, bottom edge near the tray
        x = area.left()
        y = tray.y() - h // 2
    elif way == "left":
        x = area.right() + 1 - w
        y = tray.y() - h // 2
    elif way == "down":
        x = tray.x() - w // 2
        y = area.top()
    else:
        x = tray.x() - w // 2
        y = area.bottom() + 1 - h if tray.y() >= area.center().y() or g else area.top()
    return QPoint(x, y)
