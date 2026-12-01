"""The battery tray icon, drawn in code (pycairo, no picture files), aligned to the M-116 16 px logical
optical spec: horizontal battery in the bar's line style (#FFFFFF on dark, #1A1A1A on light), shared
1.0 px logical stroke weight, snapped H/V walls with subtle rounded corners and ANTIALIAS_BEST bolt,
an unmistakable AC plug indicator when plugged in at full / charge-limit idle, 11 charge fill steps,
and amber / red warning fill when low on battery.

    step(percent)                  the fill step 0, 10 ... 100 (half up: 4 -> 0, 5 -> 10, 95 -> 100)
    warning(info)                  None | "low" | "critical" (on battery only: <= LOW / <= CRITICAL %)
    geometry(px, scale=None)       the integer pixel boxes the icon is made of (tests and render())
    render(px, step, charging, warning, light, low=None, critical=None, scale=None, plugged=False)
                                   PNG bytes of a px x px icon; low / critical = (r, g, b) 0..255
    LOW, CRITICAL                  20 and 10 %
"""
import io
import math

import cairo

LOW, CRITICAL = 20, 10
INK = {"dark": (255, 255, 255), "light": (0x1a, 0x1a, 0x1a)}
# the bar's warning colours when the style sheets name none (style.css / style-light.css battery_low and
# battery_critical are read by the bar part and passed in)
DEFAULT_WARN = {"dark": {"low": (0xf7, 0xc9, 0x48), "critical": (0xff, 0x5a, 0x4f)},
                "light": {"low": (0x9a, 0x6b, 0x00), "critical": (0xc4, 0x23, 0x1a)}}
# the bolt as a share of its box (x right, y down): top tip, the step left, bottom tip, the step right
BOLT = ((0.74, 0.0), (0.0, 0.6), (0.42, 0.6), (0.26, 1.0), (1.0, 0.4), (0.58, 0.4), (0.74, 0.0))


def step(percent):
    """The fill step for a charge in % (0..100): whole tens, rounded half up the same way at every level."""
    p = max(0, min(100, int(percent)))
    return (p + 5) // 10 * 10


def warning(info):
    """None, "low" (<= LOW %) or "critical" (<= CRITICAL %): only while on battery (a plugged-in laptop
    at 5 % is charging, not in danger; the same rule as the part's css classes)."""
    if not info or info.get("state") != "discharging":
        return None
    pct = info.get("percent", 100)
    if pct <= CRITICAL:
        return "critical"
    if pct <= LOW:
        return "low"
    return None


def _round(v):
    return int(v + 0.5)


def geometry(px, scale=None):
    """The icon's boxes in whole screen pixels for a px x px slot aligned to a 16 px logical box:
    {"px", "scale", "line", "gap", "body", "nub", "fill", "bolt", "plug"}."""
    px = max(8, int(px))
    s = float(scale) if scale is not None else max(1.0, px / 22.0)
    t = max(1, _round(1.0 * s))                   # shared 1.0 px logical stroke weight (matching M-124)
    g = max(1, _round(0.8 * s))                   # air between outline and fill
    nub_w = max(1, _round(1.2 * s))
    inset = t + g
    total = min(px, max(_round(16 * s), 10 + 2 * inset + nub_w))    # room for 10 fill widths
    bw = total - nub_w
    bh = max(2 * inset + 2, _round(9 * s))
    fh = bh - 2 * inset
    x0 = (px - total) // 2
    y0 = (px - bh) // 2
    fill = (x0 + inset, y0 + inset, bw - 2 * inset, fh)
    nub = (x0 + bw, y0 + inset, nub_w, fh)        # as tall as the fill: centred on the body
    bolt_h = min(px, bh + max(2, _round(2 * s)))
    bolt_w = max(3, _round(bolt_h * 0.68))
    bolt = (x0 + (bw - bolt_w) // 2, y0 + (bh - bolt_h) // 2, bolt_w, bolt_h)
    prong_w = max(1, t)
    gap_w = max(2, _round(1.6 * s))
    plug_w = max(bolt_w, 2 * prong_w + gap_w + 2 * max(1, t))
    if (plug_w - (2 * prong_w + gap_w)) % 2:
        plug_w += 1
    plug_w = min(bw, plug_w)
    plug = (x0 + (bw - plug_w) // 2, y0 + (bh - bolt_h) // 2, plug_w, bolt_h)
    return {"px": px, "scale": s, "line": t, "gap": g, "body": (x0, y0, bw, bh), "nub": nub,
            "fill": fill, "bolt": bolt, "plug": plug}


def fill_width(px, level, scale=None):
    """Width in screen px of the fill for a step 0..100."""
    full = geometry(px, scale)["fill"][2]
    return (full * max(0, min(100, int(level))) + 50) // 100


def _rgb(c):
    return tuple(v / 255.0 for v in c)


def _bolt_path(cr, box):
    x, y, w, h = box
    pts = [(x + ux * w, y + uy * h) for ux, uy in BOLT]
    cr.move_to(*pts[0])
    for p in pts[1:]:
        cr.line_to(*p)
    cr.close_path()


def _rounded_outline(cr, x, y, w, h, t, r):
    """Snapped H/V box outline with subtle rounded outer corners and crisp rectangular inner cavity."""
    cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
    r = min(float(r), w / 4.0, h / 4.0)
    if r <= 0.4 or w <= 2 * t + 2 or h <= 2 * t + 2:
        cr.rectangle(x, y, w, h)
    else:
        cr.new_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()
    cr.rectangle(x + t, y + t, w - 2 * t, h - 2 * t)
    cr.fill()
    cr.set_fill_rule(cairo.FILL_RULE_WINDING)


def _plug_rects(box, t, s):
    """Integer rectangles (x, y, w, h) forming a crisp two-prong AC plug inside `box`."""
    px0, py0, pw, ph = box
    prong_w = max(1, t)
    gap_w = max(2, _round(1.6 * s))
    if 2 * prong_w + gap_w > pw:
        gap_w = max(1, pw - 2 * prong_w)
    shoulder = max(0, (pw - (2 * prong_w + gap_w)) // 2)
    prong_h = max(2, _round(ph * 0.27))
    cord_h = max(2, _round(ph * 0.27))
    head_h = max(2, ph - prong_h - cord_h)
    cord_w = max(1, t)
    rects = [
        (px0 + shoulder, py0, prong_w, prong_h),
        (px0 + shoulder + prong_w + gap_w, py0, prong_w, prong_h),
    ]
    head_y = py0 + prong_h
    upper_h = max(2, (head_h * 2 + 1) // 3)
    lower_h = head_h - upper_h
    rects.append((px0, head_y, pw, upper_h))
    if lower_h > 0:
        taper = max(1, shoulder // 2) if pw >= cord_w + 4 else 0
        rects.append((px0 + taper, head_y + upper_h, max(cord_w, pw - 2 * taper), lower_h))
    rects.append((px0 + (pw - cord_w) // 2, head_y + head_h, cord_w, cord_h))
    return rects


def _plug_path(cr, box, t, s):
    for rx, ry, rw, rh in _plug_rects(box, t, s):
        cr.rectangle(rx, ry, rw, rh)


def surface(px, level, charging=False, warn=None, light=False, low=None, critical=None, scale=None, plugged=False):
    """The icon as a cairo ImageSurface (ARGB32, px x px)."""
    gm = geometry(px, scale)
    px = gm["px"]
    look = "light" if light else "dark"
    ink = _rgb(INK[look])
    colours = {"low": low or DEFAULT_WARN[look]["low"], "critical": critical or DEFAULT_WARN[look]["critical"]}
    fill_colour = _rgb(colours[warn]) if warn in colours and not charging and not plugged else ink
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, px, px)
    cr = cairo.Context(s)
    cr.set_antialias(cairo.ANTIALIAS_BEST)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    x, y, w, h = gm["body"]
    t = gm["line"]
    cr.set_source_rgb(*ink)
    _rounded_outline(cr, x, y, w, h, t, min(1.5, max(1.0, t * 0.5)))
    nx, ny, nw, nh = gm["nub"]
    nr = min(1.0, nw / 2.0, nh / 2.0)
    if nr >= 0.5 and nw >= 2:
        cr.new_path()
        cr.move_to(nx, ny)
        cr.line_to(nx + nw - nr, ny)
        cr.arc(nx + nw - nr, ny + nr, nr, -math.pi / 2, 0)
        cr.line_to(nx + nw, ny + nh - nr)
        cr.arc(nx + nw - nr, ny + nh - nr, nr, 0, math.pi / 2)
        cr.line_to(nx, ny + nh)
        cr.close_path()
        cr.fill()
    else:
        cr.rectangle(nx, ny, nw, nh)
        cr.fill()
    fx, fy, _fw, fh = gm["fill"]
    fw = fill_width(px, level, scale)
    if fw > 0:
        cr.set_source_rgb(*fill_colour)
        cr.rectangle(fx, fy, fw, fh)
        cr.fill()
    if charging:
        # a clear ring round the bolt first, so it reads over the fill and the outline
        cr.set_operator(cairo.OPERATOR_CLEAR)
        _bolt_path(cr, gm["bolt"])
        cr.set_line_width(max(3.0, 2.5 * gm["gap"]))
        cr.stroke()
        cr.set_operator(cairo.OPERATOR_OVER)
        cr.set_source_rgb(*ink)
        _bolt_path(cr, gm["bolt"])
        cr.fill()
    elif plugged:
        # crisp snapped AC plug indicator with exact integer clear moat when plugged in at full / idle
        pad = max(1, gm["gap"])
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.set_source_rgba(0, 0, 0, 0)
        for rx, ry, rw, rh in _plug_rects(gm["plug"], t, gm["scale"]):
            cr.rectangle(rx - pad, ry - pad, rw + 2 * pad, rh + 2 * pad)
        cr.fill()
        cr.set_operator(cairo.OPERATOR_OVER)
        cr.set_source_rgb(*ink)
        _plug_path(cr, gm["plug"], t, gm["scale"])
        cr.fill()
    s.flush()
    return s


def render(px, level, charging=False, warn=None, light=False, low=None, critical=None, scale=None, plugged=False):
    """PNG bytes of the icon (see surface())."""
    out = io.BytesIO()
    surface(px, level, charging, warn, light, low, critical, scale, plugged).write_to_png(out)
    return out.getvalue()
