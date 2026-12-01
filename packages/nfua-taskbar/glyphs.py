"""The bar's small system glyphs drawn in code (pycairo, no picture files), aligned to a single 16 px logical
optical spec across 100 / 125 / 150 / 175 / 200 %: the ^ of the notification area, the network icon, the
speaker, the Action Center bubble, and the Search magnifier. The battery icon (batteryicon.py) follows the
same optical spec.

    height(scale)                     the one visible height of the network, speaker, bubble and magnifier
                                      glyphs for a screen scale (1, 1.25 ... 2): 14 / 18 / 21 / 25 / 28 px
    volume(px, state, light, h)       state "mute" | "0" | "1" | "2" | "3"
    network(px, kind, light, h)       kind "wired" | "wired-warn" | "disconnected" | "airplane" |
                                      "wifi-<0..4>[-lock | -warn]"
    bubble(px, count, light, h)       the Action Center: an outline bubble, with the unread count inside (1..9,
                                      more = "9+") in a pixel figure
    chevron(w, h, direction, light)   the ^ (up / down / left / right)
    magnifier(px, light, h)           the Search glyph, centred in its box
    Each returns PNG bytes of a px x px picture (chevron: w x h); surface_*() the cairo surfaces (tests).

Shared spec (M-124): 16 px logical box centred to the pixel, shared 1.0 px logical stroke weight (2 px @ 200%,
1 px @ 100%, matching crisp Ethernet), snapped H/V walls with cairo.ANTIALIAS_BEST on curves and
45-degree diagonals, subtle rounded joins and caps, #FFFFFF ink on the dark bar and #1A1A1A on the light one
(40 % alpha on inactive bars/waves; status badges only in amber / red). No GTK."""
import io
import math

import cairo

INK = {"dark": (1.0, 1.0, 1.0), "light": (0x1a / 255.0, 0x1a / 255.0, 0x1a / 255.0)}
DIM = 0.4                     # alpha of the parts that are off
WARN = {"dark": (0xf7 / 255.0, 0xc9 / 255.0, 0x48 / 255.0), "light": (0x9a / 255.0, 0x6b / 255.0, 0.0)}
OFF = {"dark": (0xff / 255.0, 0x5a / 255.0, 0x4f / 255.0), "light": (0xc4 / 255.0, 0x23 / 255.0, 0x1a / 255.0)}

# a 3 x 5 pixel figure per digit (rows top to bottom), for the bubble's count
DIGITS = {
    "0": ("###", "#.#", "#.#", "#.#", "###"), "1": (".#.", "##.", ".#.", ".#.", "###"),
    "2": ("###", "..#", "###", "#..", "###"), "3": ("###", "..#", "###", "..#", "###"),
    "4": ("#.#", "#.#", "###", "..#", "..#"), "5": ("###", "#..", "###", "..#", "###"),
    "6": ("###", "#..", "###", "#.#", "###"), "7": ("###", "..#", ".#.", ".#.", ".#."),
    "8": ("###", "#.#", "###", "#.#", "###"), "9": ("###", "#.#", "###", "..#", "###"),
    "+": ("...", ".#.", "###", ".#.", "..."),
}


def _r(v):
    return int(math.floor(v + 0.5))


def height(scale):
    """The visible height in device px of the 16 px logical glyphs at a screen scale: 7/8 of
    a 16 px icon slot (14 at 1x, 18 at 1.25x, 21 at 1.5x, 25 at 1.75x, 28 at 2x)."""
    return max(8, _r(16 * float(scale) * 7 / 8.0))


def stroke_f(h):
    """Shared 1.0 px logical stroke weight in device px for a glyph of height h (scale = h / 14)."""
    return max(1.0, 1.0 * (float(h) / 14.0))


def stroke(h):
    """Snapped integer line width for axis-aligned H/V glyph walls (1.0 px logical rounded)."""
    return max(1, _r(stroke_f(h)))


def _surface(w, h=None):
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(w), int(h or w))
    cr = cairo.Context(s)
    cr.set_antialias(cairo.ANTIALIAS_BEST)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    return s, cr


def _png(s):
    s.flush()
    out = io.BytesIO()
    s.write_to_png(out)
    return out.getvalue()


def _ink(light):
    return INK["light" if light else "dark"]


def _rect(cr, x, y, w, h):
    cr.rectangle(int(x), int(y), int(w), int(h))


def _frame(cr, x, y, w, h, t):
    """An outline box with whole-pixel edges (even-odd: the inside cut out)."""
    cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
    _rect(cr, x, y, w, h)
    _rect(cr, x + t, y + t, w - 2 * t, h - 2 * t)
    cr.fill()
    cr.set_fill_rule(cairo.FILL_RULE_WINDING)


def _rounded_frame(cr, x, y, w, h, t, r):
    """A snapped H/V box outline with subtle rounded corners: walls sit on whole pixels (x..x+t etc.)."""
    if r <= 0.4 or w <= 2 * t + 2 or h <= 2 * t + 2:
        _frame(cr, x, y, w, h, t)
        return
    inset = t / 2.0
    rx, ry = x + inset, y + inset
    rw, rh = w - t, h - t
    r = min(float(r), rw / 2.0, rh / 2.0)
    cr.new_path()
    cr.arc(rx + rw - r, ry + r, r, -math.pi / 2, 0)
    cr.arc(rx + rw - r, ry + rh - r, r, 0, math.pi / 2)
    cr.arc(rx + r, ry + rh - r, r, math.pi / 2, math.pi)
    cr.arc(rx + r, ry + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()
    cr.set_line_width(t)
    cr.stroke()


def _arc_band(cr, cx, cy, r, t, a0, a1):
    """A ring segment t px thick (outer radius r) from angle a0 to a1, filled (no stroke rounding)."""
    cr.new_path()
    cr.arc(cx, cy, r, a0, a1)
    cr.arc_negative(cx, cy, max(0.5, r - t), a1, a0)
    cr.close_path()
    cr.fill()


# ---------------------------------------------------------------- speaker
def volume_geometry(px, h):
    """Boxes of the speaker for a px box and an h px glyph: body, cone and the three waves' radii."""
    h = min(int(h), int(px))
    t = stroke(h)
    wave_w = _r(h * 0.62)                          # the waves' share of the width
    spk_w = _r(h * 0.46)
    total = spk_w + wave_w
    x0 = (px - total) // 2
    y0 = (px - h) // 2
    body_h = _r(h * 0.36) | 1 if h % 2 else _r(h * 0.36) // 2 * 2   # same parity as h: centred exactly
    body_w = max(2 * t + 1, _r(spk_w * 0.38))
    cy = y0 + h / 2.0
    return {"t": t, "x0": x0, "y0": y0, "h": h, "spk_w": spk_w, "wave_w": wave_w, "cy": cy,
            "body": (x0, _r(cy - body_h / 2.0), body_w, body_h), "cone_x": x0 + body_w - t,
            "radii": [_r(wave_w * f) for f in (0.38, 0.68, 0.98)]}


def surface_volume(px, state="3", light=False, h=None):
    h = h or height(px / 16.0)
    g = volume_geometry(px, h)
    s, cr = _surface(px)
    ink = _ink(light)
    t, x0, y0, cy = g["t"], g["x0"], g["y0"], g["cy"]
    lw = stroke_f(h)
    cr.set_source_rgb(*ink)
    bx, by, bw, bh = g["body"]
    _frame(cr, bx, by, bw, bh, t)
    # the cone: snapped mouth height h, smooth diagonal edges with ANTIALIAS_BEST
    cx0, cx1 = g["cone_x"], x0 + g["spk_w"]
    top, bot = y0, y0 + h
    cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
    cr.move_to(cx0, by)
    cr.line_to(cx1, top)
    cr.line_to(cx1, bot)
    cr.line_to(cx0, by + bh)
    cr.close_path()
    cr.move_to(cx0 + t, by + t)
    cr.line_to(cx1 - t, top + 2 * t)
    cr.line_to(cx1 - t, bot - 2 * t)
    cr.line_to(cx0 + t, by + bh - t)
    cr.close_path()
    cr.fill()
    cr.set_fill_rule(cairo.FILL_RULE_WINDING)
    _rect(cr, cx1 - t, top, t, h)                  # the cone's mouth: a straight edge the glyph's full height
    cr.fill()
    wx = x0 + g["spk_w"] + max(1, t)               # the waves' centre: just right of the cone
    if state == "mute":
        d = max(3.0, g["wave_w"] * 0.48)
        mx, my = x0 + g["spk_w"] + g["wave_w"] * 0.55, cy
        cr.set_line_width(lw)
        cr.move_to(mx - d / 2.0, my - d / 2.0)
        cr.line_to(mx + d / 2.0, my + d / 2.0)
        cr.move_to(mx + d / 2.0, my - d / 2.0)
        cr.line_to(mx - d / 2.0, my + d / 2.0)
        cr.stroke()
    else:
        lit = {"0": 0, "1": 1, "2": 2, "3": 3}.get(str(state), 3)
        a = math.radians(44)
        cr.set_line_width(lw)
        for i, r in enumerate(g["radii"]):
            cr.set_source_rgba(ink[0], ink[1], ink[2], 1.0 if i < lit else DIM)
            rad = max(1.0, min(r - lw / 2.0, (h / 2.0 - lw / 2.0) / max(0.2, math.sin(a))))
            cr.new_path()
            cr.arc(wx - r * 0.45, cy, rad, -a, a)
            cr.stroke()
    return _centred(s)


def volume(px, state="3", light=False, h=None):
    return _png(surface_volume(px, state, light, h))


def _centred(s):
    """The same picture moved by whole pixels so that what is painted sits in the middle of the box."""
    b = bounds(s)
    if b is None:
        return s
    w, h = s.get_width(), s.get_height()
    dx, dy = (w - b[2]) // 2 - b[0], (h - b[3]) // 2 - b[1]
    if not dx and not dy:
        return s
    out = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    cr = cairo.Context(out)
    cr.set_source_surface(s, dx, dy)
    cr.paint()
    return out


# ---------------------------------------------------------------- network
def surface_network(px, kind="wired", light=False, h=None):
    h = min(int(h or height(px / 16.0)), px)
    s, cr = _surface(px)
    ink = _ink(light)
    look = "light" if light else "dark"
    t = stroke(h)
    lw = stroke_f(h)
    x0, y0 = (px - h) // 2, (px - h) // 2
    badge = None
    if kind.startswith("wifi"):
        parts = kind.split("-")
        level = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 4
        badge = parts[2] if len(parts) > 2 else None
        cx = px / 2.0
        dot_r = max(1.35, lw * 0.78)
        base = y0 + h - dot_r
        r_max = max(3.0, base - (y0 + lw / 2.0))
        cr.set_source_rgba(ink[0], ink[1], ink[2], 1.0)
        cr.new_path()
        cr.arc(cx, base, dot_r, 0, 2 * math.pi)
        cr.fill()
        cr.set_line_width(lw)
        for i in range(1, 4):
            r = r_max * i / 3.0
            cr.set_source_rgba(ink[0], ink[1], ink[2], 1.0 if i < max(1, level) else DIM)
            cr.new_path()
            cr.arc(cx, base, r, math.radians(225), math.radians(315))
            cr.stroke()
    elif kind == "airplane":
        cr.set_source_rgb(*ink)
        cx = x0 + h / 2.0
        fw = max(1.5, lw * 0.95)
        cr.move_to(cx, y0 + 0.5)
        cr.line_to(cx + fw / 2.0, y0 + h * 0.30)
        cr.line_to(x0 + h - 0.5, y0 + h * 0.56)
        cr.line_to(x0 + h - 0.5, y0 + h * 0.68)
        cr.line_to(cx + fw / 2.0, y0 + h * 0.54)
        cr.line_to(cx + fw / 2.0, y0 + h * 0.80)
        cr.line_to(cx + h * 0.22, y0 + h * 0.94)
        cr.line_to(cx + h * 0.22, y0 + h)
        cr.line_to(cx, y0 + h * 0.92)
        cr.line_to(cx - h * 0.22, y0 + h)
        cr.line_to(cx - h * 0.22, y0 + h * 0.94)
        cr.line_to(cx - fw / 2.0, y0 + h * 0.80)
        cr.line_to(cx - fw / 2.0, y0 + h * 0.54)
        cr.line_to(x0 + 0.5, y0 + h * 0.68)
        cr.line_to(x0 + 0.5, y0 + h * 0.56)
        cr.line_to(cx - fw / 2.0, y0 + h * 0.30)
        cr.close_path()
        cr.fill()
    else:
        # wired: a snapped monitor frame with subtle rounded outer corners, neck and foot
        badge = "warn" if kind == "wired-warn" else "x" if kind == "disconnected" else None
        cr.set_source_rgb(*ink)
        mw, mh = h, _r(h * 0.70)
        _rounded_frame(cr, x0, y0, mw, mh, t, min(2.0, lw * 0.6))
        neck_x = x0 + mw // 2 - t // 2
        _rect(cr, neck_x, y0 + mh, t, h - t - mh)
        foot_w = _r(h * 0.44)
        _rect(cr, x0 + mw // 2 - foot_w // 2, y0 + h - t, foot_w, t)
        cr.fill()
    if badge in ("warn", "x", "lock"):
        bs = max(5, _r(h * (0.36 if badge == "lock" else 0.45))) // 2 * 2 + 1      # odd: a centre column
        bx, by = x0 + h - bs, y0 + h - bs
        cr.set_operator(cairo.OPERATOR_CLEAR)           # a gap round the badge
        _rect(cr, bx - t, by - t, bs + 2 * t, bs + 2 * t)
        cr.fill()
        cr.set_operator(cairo.OPERATOR_OVER)
        if badge == "warn":
            cr.set_source_rgb(*WARN[look])
            cr.move_to(bx + bs / 2.0, by)
            cr.line_to(bx + bs, by + bs)
            cr.line_to(bx, by + bs)
            cr.close_path()
            cr.fill()
            cr.set_source_rgb(0, 0, 0)
            m = bx + bs // 2
            _rect(cr, m, by + bs // 3, 1, max(1, bs // 3))
            _rect(cr, m, by + bs - 2, 1, 1)
            cr.fill()
        elif badge == "x":
            cr.set_source_rgb(*OFF[look])             # a red X, no box round it
            cr.set_line_width(max(1.2, lw * 0.75))
            pad = max(1.0, lw * 0.4)
            cr.move_to(bx + pad, by + pad)
            cr.line_to(bx + bs - pad, by + bs - pad)
            cr.move_to(bx + bs - pad, by + pad)
            cr.line_to(bx + pad, by + bs - pad)
            cr.stroke()
        else:
            cr.set_source_rgb(*ink)
            sh = bs - bs // 2                                                          # the lock's body
            _frame(cr, bx, by + bs - sh, bs, sh, 1)
            k = max(1, bs // 4)                                                        # its shackle
            _rect(cr, bx + k, by, bs - 2 * k, 1)
            _rect(cr, bx + k, by, 1, bs - sh)
            _rect(cr, bx + bs - k - 1, by, 1, bs - sh)
            cr.fill()
    return s


def network(px, kind="wired", light=False, h=None):
    return _png(surface_network(px, kind, light, h))


# ---------------------------------------------------------------- the Action Center bubble
def surface_bubble(px, count=0, light=False, h=None):
    h = min(int(h or height(px / 16.0)), px)
    s, cr = _surface(px)
    ink = _ink(light)
    t = stroke(h)
    lw = stroke_f(h)
    w = h + (h % 2)
    x0, y0 = (px - w) // 2, (px - h) // 2
    body_h = _r(h * 0.78)
    cr.set_source_rgb(*ink)
    _rounded_frame(cr, x0, y0, w, body_h, t, min(2.0, lw * 0.65))
    # the tail: down from the bubble's lower right part
    tx = x0 + w - _r(w * 0.28)
    tail = h - body_h + t
    cr.move_to(tx - tail - t, y0 + body_h - t)
    cr.line_to(tx, y0 + body_h - t)
    cr.line_to(tx, y0 + h)
    cr.close_path()
    cr.fill()
    cr.set_operator(cairo.OPERATOR_CLEAR)
    cr.move_to(tx - tail + t, y0 + body_h - t)
    cr.line_to(tx - t, y0 + body_h - t)
    cr.line_to(tx - t, y0 + h - 2 * t)
    cr.close_path()
    cr.fill()
    cr.set_operator(cairo.OPERATOR_OVER)
    n = int(count or 0)
    if n > 0:
        text = str(n) if n <= 9 else "9+"
        cell = max(1, (body_h - 4 * t) // 5)                   # one figure pixel
        fw = len(text) * 3 * cell + (len(text) - 1) * cell
        fx, fy = x0 + (w - fw) // 2, y0 + (body_h - 5 * cell) // 2
        for i, ch in enumerate(text):
            for ry, row in enumerate(DIGITS[ch]):
                for rx, c in enumerate(row):
                    if c == "#":
                        _rect(cr, fx + i * 4 * cell + rx * cell, fy + ry * cell, cell, cell)
        cr.fill()
    return s


def bubble(px, count=0, light=False, h=None):
    return _png(surface_bubble(px, count, light, h))


# ---------------------------------------------------------------- ^ and the magnifier
def surface_chevron(w, h, direction="up", light=False):
    s, cr = _surface(w, h)
    ink = _ink(light)
    side = direction in ("left", "right")
    long_, short = (h, w) if side else (w, h)
    lw = stroke_f(max(w, h))
    arm = max(2.0, min((long_ - lw) / 2.0, short - lw))
    cx = w / 2.0
    cy = h / 2.0
    cr.set_source_rgb(*ink)
    cr.set_line_width(lw)
    if direction == "up":
        y_top, y_bot = cy - arm / 2.0, cy + arm / 2.0
        cr.move_to(cx - arm, y_bot)
        cr.line_to(cx, y_top)
        cr.line_to(cx + arm, y_bot)
    elif direction == "down":
        y_top, y_bot = cy - arm / 2.0, cy + arm / 2.0
        cr.move_to(cx - arm, y_top)
        cr.line_to(cx, y_bot)
        cr.line_to(cx + arm, y_top)
    elif direction == "left":
        x_left, x_right = cx - arm / 2.0, cx + arm / 2.0
        cr.move_to(x_right, cy - arm)
        cr.line_to(x_left, cy)
        cr.line_to(x_right, cy + arm)
    else:
        x_left, x_right = cx - arm / 2.0, cx + arm / 2.0
        cr.move_to(x_left, cy - arm)
        cr.line_to(x_right, cy)
        cr.line_to(x_left, cy + arm)
    cr.stroke()
    return s


def chevron(w, h, direction="up", light=False):
    return _png(surface_chevron(w, h, direction, light))


def surface_magnifier(px, light=False, h=None):
    h = min(int(h), px) if h is not None else min(px, height(px / 16.0))
    s, cr = _surface(px)
    ink = _ink(light)
    lw = stroke_f(h)
    off = (px - h) / 2.0
    r = max(2.0, (h - lw) * 0.34)
    cx = cy = off + r + lw / 2.0
    cr.set_source_rgb(*ink)
    cr.set_line_width(lw)
    cr.new_path()
    cr.arc(cx, cy, r, 0, 2 * math.pi)
    cr.stroke()
    k = r / math.sqrt(2)
    cr.move_to(cx + k, cy + k)
    cr.line_to(off + h - lw / 2.0, off + h - lw / 2.0)
    cr.stroke()
    return s


def magnifier(px, light=False, h=None):
    return _png(surface_magnifier(px, light, h))


def bounds(surface):
    """(x, y, w, h) of the painted pixels (alpha > 0) of a cairo ImageSurface, None when empty."""
    w, h = surface.get_width(), surface.get_height()
    stride = surface.get_stride()
    data = bytes(surface.get_data())
    xs, ys = [], []
    for y in range(h):
        row = data[y * stride:y * stride + 4 * w]
        for x in range(w):
            if row[4 * x + 3]:
                xs.append(x)
                ys.append(y)
    if not xs:
        return None
    return min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1


def alphas(surface):
    """The set of alpha values used (tests: hard pixels = only 0, the dim alpha and 255)."""
    w, h, stride = surface.get_width(), surface.get_height(), surface.get_stride()
    data = bytes(surface.get_data())
    return {data[y * stride + 4 * x + 3] for y in range(h) for x in range(w)}
