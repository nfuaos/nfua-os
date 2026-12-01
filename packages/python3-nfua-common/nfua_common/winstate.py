"""Window place and size memory without a toolkit: the arithmetic and the stored form.

Stored form (one JSON value under a key such as "geometry"):

    {"x": 100, "y": 80, "w": 900, "h": 600, "max": false}      # logical or device pixels:
                                                               # the app says which and keeps to it
`[x, y, w, h]` lists (Calculator, Explorer) are read too.

    g = winstate.parse(cfg.get("geometry"))
    x, y, w, h = winstate.fit(g, screens, min_size=(240, 320), default=(900, 600))

`screens` = [(x, y, w, h), ...] work areas, primary first. A window that was on a screen that is
gone (or mostly outside every screen) comes back fully inside the nearest one, never off-screen.

Model: nfua-calc/app.py `restore_state` (`screenAt` test) + `keep_on_screen`.
"""


def parse(value):
    """dict / list form -> {"x","y","w","h","max"} or None."""
    if isinstance(value, dict):
        if any(isinstance(value.get(k), bool) for k in ("x", "y", "w", "h")):
            return None
        try:
            g = {k: int(value[k]) for k in ("x", "y", "w", "h")}
        except (KeyError, TypeError, ValueError):
            return None
        g["max"] = bool(value.get("max", False))
    elif isinstance(value, (list, tuple)) and len(value) >= 4:
        try:
            x, y, w, h = (int(v) for v in value[:4])
        except (TypeError, ValueError):
            return None
        g = {"x": x, "y": y, "w": w, "h": h, "max": bool(value[4]) if len(value) > 4 else False}
    else:
        return None
    return g if g["w"] > 0 and g["h"] > 0 else None


def pack(x, y, w, h, maximized=False):
    return {"x": int(x), "y": int(y), "w": int(w), "h": int(h), "max": bool(maximized)}


def to_list(g):
    """The stored dict as the older `[x, y, w, h]` list (Calculator, Explorer files)."""
    return [g["x"], g["y"], g["w"], g["h"]]


def _overlap(a, b):
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return max(0, w) * max(0, h)


def _distance2(rect, screen):
    cx, cy = rect[0] + rect[2] / 2, rect[1] + rect[3] / 2
    dx = max(screen[0] - cx, 0, cx - (screen[0] + screen[2]))
    dy = max(screen[1] - cy, 0, cy - (screen[1] + screen[3]))
    return dx * dx + dy * dy


def pick_screen(rect, screens):
    """The work area a window belongs to: the one it overlaps most, else the nearest."""
    if not screens:
        return None
    best = max(screens, key=lambda s: _overlap(rect, s))
    if _overlap(rect, best) > 0:
        return best
    return min(screens, key=lambda s: _distance2(rect, s))


def clamp(rect, screen):
    """`rect` moved (and shrunk only when larger than the screen) to lie inside `screen`."""
    x, y, w, h = rect
    sx, sy, sw, sh = screen
    w, h = min(w, sw), min(h, sh)
    x = max(sx, min(x, sx + sw - w))
    y = max(sy, min(y, sy + sh - h))
    return x, y, w, h


def fit(geometry, screens, min_size=(1, 1), default=None, title_grip=(40, 20)):
    """(x, y, w, h) to show a window at, from a stored geometry (may be None).

    The stored place is kept as it is when the point `title_grip` inside its top-left corner
    (where the user would grab the title bar) is on some screen; otherwise the window is moved
    fully inside the nearest work area. Without a stored geometry: `default` size centred on
    the first screen (None when no default was given)."""
    g = parse(geometry)
    if g is None:
        if default is None or not screens:
            return None
        w, h = max(default[0], min_size[0]), max(default[1], min_size[1])
        sx, sy, sw, sh = screens[0]
        return clamp((sx + (sw - w) // 2, sy + (sh - h) // 2, w, h), screens[0])
    rect = (g["x"], g["y"], max(g["w"], min_size[0]), max(g["h"], min_size[1]))
    if not screens:
        return rect
    gx, gy = rect[0] + title_grip[0], rect[1] + title_grip[1]
    if any(s[0] <= gx < s[0] + s[2] and s[1] <= gy < s[1] + s[3] for s in screens):
        return rect
    return clamp(rect, pick_screen(rect, screens))
