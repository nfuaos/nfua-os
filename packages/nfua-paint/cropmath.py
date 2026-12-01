"""Crop rectangle maths, independent of the UI (tested offscreen).

Rectangles are edges (x0, y0, x1, y1) in whole image pixels, x1/y1 exclusive, always
0 <= x0 < x1 <= W and 0 <= y0 < y1 <= H.  Handles: 'n', 's', 'e', 'w', 'ne', 'nw', 'se',
'sw'.  `aspect` is width / height or None for free."""

import math
import re

ASPECTS = [("Free", None), ("Original", "orig"), ("1:1", (1, 1)), ("4:3", (4, 3)), ("3:2", (3, 2)),
           ("16:9", (16, 9)), ("9:16", (9, 16))]


def parse_aspect(text):
    """'5:4', '5x4', '5/4', '1.85' -> width/height, None if invalid."""
    t = (text or "").strip().lower().replace(" ", "")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)[:x/×](\d+(?:\.\d+)?)", t)
    try:
        if m:
            a, b = float(m.group(1)), float(m.group(2))
            return a / b if a > 0 and b > 0 else None
        v = float(t)
        return v if v > 0 else None
    except ValueError:
        return None


def norm(r):
    x0, y0, x1, y1 = r
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def size(r):
    return r[2] - r[0], r[3] - r[1]


def clamp(r, W, H):
    """Inside the picture and at least 1x1."""
    x0, y0, x1, y1 = norm(r)
    x0 = max(0, min(W - 1, x0))
    y0 = max(0, min(H - 1, y0))
    x1 = max(x0 + 1, min(W, x1))
    y1 = max(y0 + 1, min(H, y1))
    return (x0, y0, x1, y1)


def handle_flags(h):
    """(moves_left, moves_top, moves_right, moves_bottom)."""
    return ("w" in h, "n" in h, "e" in h, "s" in h)


def flip_handle(h, flip_x, flip_y):
    t = {"n": "s", "s": "n"} if flip_y else {}
    if flip_x:
        t.update({"e": "w", "w": "e"})
    return "".join(t.get(c, c) for c in h)


def snap(v, targets, tol):
    """(value, target or None): v moved onto the nearest target within tol."""
    best, bt = tol + 1e-9, None
    for t in targets:
        d = abs(t - v)
        if d <= best:
            best, bt = d, t
    return (bt, bt) if bt is not None else (v, None)


def _fit_ratio(w, h, ratio, maxw, maxh):
    """Whole-pixel (w, h) closest to ratio, not above maxw x maxh, at least 1x1."""
    w = max(1e-9, w)
    h = max(1e-9, h)
    if w / h > ratio:
        h = w / ratio
    else:
        w = h * ratio
    if w > maxw:
        w, h = maxw, maxw / ratio
    if h > maxh:
        h, w = maxh, maxh * ratio
    wi = max(1, int(round(w)))
    hi = max(1, int(round(wi / ratio)))
    if hi > maxh:
        hi = max(1, int(maxh))
        wi = max(1, min(int(maxw), int(round(hi * ratio))))
    if wi > maxw:
        wi = max(1, int(maxw))
    return wi, hi


def _axis(a0, a1, move_lo, p, L):
    """One axis of a free drag: (lo, hi, flipped)."""
    stat = a1 if move_lo else a0
    m = int(round(p))
    if m == stat:
        m = stat - 1 if move_lo else stat + 1
    m = max(0, min(L, m))
    if m == stat:
        m = stat + 1 if stat == 0 else stat - 1
    flipped = (m > stat) if move_lo else (m < stat)
    return min(m, stat), max(m, stat), flipped


def resize(r0, handle, px, py, W, H, aspect=None, center=False, xt=(), yt=(), tol=0):
    """Drag `handle` of r0 so the moving edges follow image point (px, py).

    Returns (rect, handle, snapped) - the handle changes when the drag crosses the
    opposite edge (the rectangle flips), snapped = (x target or None, y target or None).
    xt / yt: snap targets for the moving vertical / horizontal edges, tol in image px."""
    x0, y0, x1, y1 = r0
    ml, mt, mr, mb = handle_flags(handle)
    sx = sy = None
    if ml or mr:
        px, sx = snap(px, xt, tol)
    if mt or mb:
        py, sy = snap(py, yt, tol)
    px = max(0.0, min(float(W), px))
    py = max(0.0, min(float(H), py))
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    if aspect is None:
        if center:
            if ml or mr:
                hw = min(max(0.5, abs(px - cx)), cx, W - cx)
                x0, x1 = int(round(cx - hw)), int(round(cx + hw))
                if x1 <= x0:
                    x1 = x0 + 1
            if mt or mb:
                hh = min(max(0.5, abs(py - cy)), cy, H - cy)
                y0, y1 = int(round(cy - hh)), int(round(cy + hh))
                if y1 <= y0:
                    y1 = y0 + 1
            return clamp((x0, y0, x1, y1), W, H), handle, (sx, sy)
        fx = fy = False
        if ml or mr:
            x0, x1, fx = _axis(x0, x1, ml, px, W)
        if mt or mb:
            y0, y1, fy = _axis(y0, y1, mt, py, H)
        return (x0, y0, x1, y1), flip_handle(handle, fx, fy), (sx, sy)

    # ---- aspect locked
    corner = (ml or mr) and (mt or mb)
    if corner:
        if center:
            ax, ay = cx, cy
            w = 2 * abs(px - ax)
            h = 2 * abs(py - ay)
            maxw, maxh = 2 * min(ax, W - ax), 2 * min(ay, H - ay)
            w, h = _fit_ratio(w, h, aspect, maxw, maxh)
            nx0 = int(round(ax - w / 2.0))
            ny0 = int(round(ay - h / 2.0))
            nx0 = max(0, min(W - w, nx0))
            ny0 = max(0, min(H - h, ny0))
            return (nx0, ny0, nx0 + w, ny0 + h), handle, (sx, sy)
        ax = x1 if ml else x0             # anchored corner
        ay = y1 if mt else y0
        right = px >= ax
        down = py >= ay
        maxw = (W - ax) if right else ax
        maxh = (H - ay) if down else ay
        if maxw < 1 or maxh < 1:          # crossing at the picture edge: stay on this side
            right = not right if maxw < 1 else right
            down = not down if maxh < 1 else down
            maxw = (W - ax) if right else ax
            maxh = (H - ay) if down else ay
        w, h = _fit_ratio(abs(px - ax), abs(py - ay), aspect, maxw, maxh)
        nx0 = ax if right else ax - w
        ny0 = ay if down else ay - h
        newh = ("n" if not down else "s") + ("w" if not right else "e")
        return (nx0, ny0, nx0 + w, ny0 + h), newh, (sx, sy)

    # edge handle: the other dimension follows, centred on the rectangle's middle
    if ml or mr:
        if center:
            w = 2 * abs(px - cx)
            maxw = 2 * min(cx, W - cx)
            ax = None
        else:
            ax = x1 if ml else x0
            right = px >= ax
            w = abs(px - ax)
            maxw = (W - ax) if right else ax
            if maxw < 1:
                right = not right
                maxw = (W - ax) if right else ax
        w, h = _fit_ratio(w, w / aspect, aspect, maxw, H)
        ny0 = int(round(cy - h / 2.0))
        ny0 = max(0, min(H - h, ny0))
        if center:
            nx0 = max(0, min(W - w, int(round(cx - w / 2.0))))
            return (nx0, ny0, nx0 + w, ny0 + h), handle, (sx, sy)
        nx0 = ax if right else ax - w
        return (nx0, ny0, nx0 + w, ny0 + h), ("e" if right else "w"), (sx, sy)
    if center:
        h = 2 * abs(py - cy)
        maxh = 2 * min(cy, H - cy)
        ay = None
    else:
        ay = y1 if mt else y0
        down = py >= ay
        h = abs(py - ay)
        maxh = (H - ay) if down else ay
        if maxh < 1:
            down = not down
            maxh = (H - ay) if down else ay
    w, h = _fit_ratio(h * aspect, h, aspect, W, maxh)
    nx0 = int(round(cx - w / 2.0))
    nx0 = max(0, min(W - w, nx0))
    if center:
        ny0 = max(0, min(H - h, int(round(cy - h / 2.0))))
        return (nx0, ny0, nx0 + w, ny0 + h), handle, (sx, sy)
    ny0 = ay if down else ay - h
    return (nx0, ny0, nx0 + w, ny0 + h), ("s" if down else "n"), (sx, sy)


def move(r0, dx, dy, W, H, xt=(), yt=(), tol=0):
    """Shift r0 by (dx, dy) image px (rounded), kept inside; edges snap to targets.
    Returns (rect, (x target or None, y target or None))."""
    x0, y0, x1, y1 = r0
    w, h = x1 - x0, y1 - y0
    nx = x0 + dx
    ny = y0 + dy
    sx = sy = None
    if tol > 0:
        best = tol + 1e-9
        for edge_off in (0, w):
            v = nx + edge_off
            s, t = snap(v, xt, tol)
            if t is not None and abs(s - v) < best:
                best, sx, nx_s = abs(s - v), t, s - edge_off
        if sx is not None:
            nx = nx_s
        best = tol + 1e-9
        for edge_off in (0, h):
            v = ny + edge_off
            s, t = snap(v, yt, tol)
            if t is not None and abs(s - v) < best:
                best, sy, ny_s = abs(s - v), t, s - edge_off
        if sy is not None:
            ny = ny_s
    nx = int(round(nx))
    ny = int(round(ny))
    nx = max(0, min(W - w, nx))
    ny = max(0, min(H - h, ny))
    return (nx, ny, nx + w, ny + h), (sx, sy)


def fit_aspect(r, aspect, W, H):
    """Largest rectangle of `aspect` inside r, centred on it."""
    if aspect is None:
        return clamp(r, W, H)
    x0, y0, x1, y1 = clamp(r, W, H)
    w, h = x1 - x0, y1 - y0
    if w / h > aspect:
        nh = h
        nw = max(1, min(w, int(round(h * aspect))))
    else:
        nw = w
        nh = max(1, min(h, int(round(w / aspect))))
    nx0 = x0 + (w - nw) // 2
    ny0 = y0 + (h - nh) // 2
    return (nx0, ny0, nx0 + nw, ny0 + nh)


def set_field(r, field, value, W, H, aspect=None):
    """Exact numbers typed into W / H / X / Y.  Size changes keep the top-left corner
    (moving it back only when the picture edge is in the way); with an aspect the other
    size follows."""
    x0, y0, x1, y1 = r
    w, h = x1 - x0, y1 - y0
    v = int(value)
    if field == "x":
        x0 = max(0, min(W - w, v))
        return (x0, y0, x0 + w, y1)
    if field == "y":
        y0 = max(0, min(H - h, v))
        return (x0, y0, x1, y0 + h)
    if field == "w":
        w = max(1, min(W, v))
        if aspect is not None:
            h = max(1, int(round(w / aspect)))
            if h > H:
                h = H
                w = max(1, min(W, int(round(h * aspect))))
    elif field == "h":
        h = max(1, min(H, v))
        if aspect is not None:
            w = max(1, int(round(h * aspect)))
            if w > W:
                w = W
                h = max(1, min(H, int(round(w / aspect))))
    x0 = min(x0, W - w)
    y0 = min(y0, H - h)
    return (x0, y0, x0 + w, y0 + h)


def key_resize(r, edge, delta, W, H, aspect=None):
    """Alt+arrow: move one edge ('n', 's', 'e', 'w') by delta px (positive = right/down)."""
    x0, y0, x1, y1 = r
    pos = {"w": x0, "e": x1, "n": y0, "s": y1}[edge] + delta
    # never flip with the keyboard: stop at 1 px
    if edge == "e":
        pos = max(x0 + 1, pos)
    elif edge == "w":
        pos = min(x1 - 1, pos)
    elif edge == "s":
        pos = max(y0 + 1, pos)
    else:
        pos = min(y1 - 1, pos)
    if edge in "we":
        nr, _h, _s = resize(r, edge, pos, (y0 + y1) / 2.0, W, H, aspect)
    else:
        nr, _h, _s = resize(r, edge, (x0 + x1) / 2.0, pos, W, H, aspect)
    return nr


def thirds(r):
    """Image x and y positions of the rule-of-thirds lines (floats)."""
    x0, y0, x1, y1 = r
    w, h = x1 - x0, y1 - y0
    return [x0 + w / 3.0, x0 + 2 * w / 3.0], [y0 + h / 3.0, y0 + 2 * h / 3.0]


def ratio_label(w, h):
    g = math.gcd(int(w), int(h)) or 1
    a, b = w // g, h // g
    if a <= 32 and b <= 32:
        return f"{a}:{b}"
    return f"{w / h:.3f}"
