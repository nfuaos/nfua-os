"""The taskbar's geometry (contract shell notes: taskbar-geometry.md): where the free screen is
when the bar sits on any edge. Read when Alt+Tab / Task View opens (one small file, ~0.05 ms);
no watch, no polling. Through nfua_common.taskbar (it knows the file's place and its name before
the rename). No file (no taskbar) = None: the callers then do exactly what they did before."""

from nfua_common import taskbar


def path():
    return taskbar.geometry_file()


def geometry():
    try:
        g = taskbar.geometry()
    except Exception:                              # noqa: BLE001
        return None
    return g if isinstance(g, dict) else None


def workarea(geom=None, screen=None):
    """(x, y, w, h) screen px of the free screen from a geometry dict (default: read now), clipped
    to `screen` when given; None without a taskbar file or with a bad `workarea`."""
    g = geometry() if geom is None else geom
    try:
        x, y, w, h = (int(v) for v in g["workarea"])
    except (KeyError, TypeError, ValueError):
        return None
    if screen:
        sx, sy, sw, sh = screen
        x2, y2 = min(x + w, sx + sw), min(y + h, sy + sh)
        x, y = max(x, sx), max(y, sy)
        w, h = x2 - x, y2 - y
    return (x, y, w, h) if w > 0 and h > 0 else None
