"""`nfua-taskbar --logo-render PATTERN.json --size N --scale S --look dark|light --out FILE.png
[--button --style classic|modern --bar-size small|normal|large] [--phase 0..1]`: the exact picture of
a Start logo pattern, drawn by the taskbar's own code (for the configurator's preview).

  logo only (default): the user's base logo (their start.logo_pattern / logo_colours) with the
      pattern on top, N x S px, every pixel fully on or off (startlogo.render). No display needed.
  --button: the whole Start button as the bar draws it (the bar's colour, its edge line, the
      pattern's glow by the formula the bar's CSS gives GTK, the logo 1:1 and centred), computed
      here: no display needed; checked against the bar's own button (within 1 colour level).
      --phase: where in a pulse / breathe cycle (0 = the bright peak, 0.5 = the dim end; default 0).
"""
import json
import math
import os
import sys

import patterns
import startlogo

SIZES = {   # (bar height, Start button width, automatic logo) per style and button size, logical px
    ("classic", "small"): (30, 38, 12), ("classic", "normal"): (40, 50, 16), ("classic", "large"): (48, 60, 20),
    ("modern", "small"): (30, 28, 12), ("modern", "normal"): (48, 44, 20), ("modern", "large"): (60, 54, 24),
}


def load_pattern(file):
    with open(file, encoding="utf-8") as f:
        raw = json.load(f)
    if isinstance(raw, dict) and set(raw) == {"builtin"}:
        pid = raw["builtin"] if str(raw["builtin"]).startswith("builtin:") else "builtin:" + str(raw["builtin"])
        if pid not in patterns.BUILTINS:
            raise ValueError("no built-in pattern %r (known: %s)" % (raw["builtin"], ", ".join(patterns.BUILTINS)))
        return patterns.builtin(pid)
    return patterns.check_pattern(raw)


def user_start():
    """The user's start settings (base logo, gap, low contrast), from config.json as the bar reads it."""
    import config
    try:
        return config.Config().data.get("start") or {}
    except Exception:
        return dict(config.DEFAULTS["start"])


def logo_rgba(p, px, look, start):
    try:
        base = startlogo.base_look(start.get("logo_pattern", "all"), start.get("logo_colours", "mono"))
    except (ValueError, TypeError):
        base = startlogo.base_look()
    squares = startlogo.compose(base, [p["squares"]])
    off = "dark" if p.get("off") == "dark" else (start.get("logo_off") if start.get("logo_off") in ("hidden", "dark") else "hidden")
    return startlogo.render(px, squares, look, off, start.get("logo_low_contrast", "outline"),
                            "wide" if start.get("logo_gap") == "wide" else "narrow")


def save_png(data, w, h, out):
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, GLib
    pb = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(data), GdkPixbuf.Colorspace.RGB, True, 8, w, h, w * 4)
    pb.savev(out, "png", [], [])


def strength_at(p, phase):
    """The glow's strength at a point of its cycle: as the CSS transitions take it (peak <-> a quarter)."""
    g = p.get("glow") or {}
    peak = float(g.get("strength", 60))
    if p.get("anim") == "pulse":                 # one smooth rise and fall over the period
        f = (1 + math.cos(2 * math.pi * phase)) / 2.0
    elif p.get("anim") == "breathe":             # fade out (a quarter), hold, fade in, hold
        q = phase % 1.0
        f = 1.0 if q < 0.0 else (1 - q / 0.25) if q < 0.25 else 0.0 if q < 0.5 else ((q - 0.5) / 0.25) if q < 0.75 else 1.0
        f = max(0.0, min(1.0, f))
    else:
        f = 1.0
    return peak * (0.25 + 0.75 * f)


def css_colours(look):
    """The bar's named colours (@define-color) for a look: style.css, then style-light.css over it."""
    import re
    here = os.path.dirname(os.path.realpath(__file__))
    out = {}
    for name in ("style.css",) + (("style-light.css",) if look == "light" else ()):
        with open(os.path.join(here, name), encoding="utf-8") as f:
            out.update(re.findall(r"@define-color\s+(\w+)\s+(#[0-9a-fA-F]{6})\s*;", f.read()))
    return {k: startlogo.rgb(v) for k, v in out.items()}


def render_button(p, size, scale, look, style, bar_size, phase, start):
    """The Start button as the bar draws it, computed here with the formula the bar's CSS gives GTK
    (glow.py: stacked two-stop radial fades over the bar's colour; modern: on the rounded tile,
    the bar's edge line on top): RGBA bytes, width, height. The logo is startlogo's, 1:1, centred."""
    import glow
    height, width, auto_logo = SIZES[(style, bar_size)]
    size = size or auto_logo
    W = int(round(width * scale))
    H = int(round(height * scale))
    px = int(round(size * scale))
    col = css_colours(look)
    bg = col["w11_bg" if style == "modern" else "bar_bg"]
    img = [list(bg) for _ in range(W * H)]
    g = p.get("glow")
    if g:
        colour = startlogo.rgb(glow.accent() if g["colour"] == "accent" else g["colour"])
        peak = max(0.0, min(0.999, strength_at(p, phase) / 100.0))
        reach = g["size"] / 100.0
        if style == "modern":
            t = int(round(int(round(height * 5 / 6.0)) // 2 * 2 * scale))
            box = ((W - t) // 2, (H - t) // 2, t, t)
        else:
            edge_pad = max(1, int(scale))
            box = (0, edge_pad, W, H - 2 * edge_pad)     # 1 logical px short of both long edges
        total = sum(w for _s, w in glow.LAYERS)
        alphas = [(sz * reach / 200.0, 1.0 - (1.0 - peak) ** (w / total)) for sz, w in glow.LAYERS]
        bx, by, bw, bh = box
        for y in range(by, by + bh):
            for x in range(bx, bx + bw):
                dx = (x + 0.5 - bx - bw / 2.0) / bw
                dy = (y + 0.5 - by - bh / 2.0) / bh
                keep = 1.0
                for r, a in alphas:
                    d = ((dx / r) ** 2 + (dy / r) ** 2) ** 0.5
                    if d < 1.0:
                        keep *= 1.0 - a * (1.0 - d)
                if keep < 1.0:
                    c = img[y * W + x]
                    img[y * W + x] = [int(round(colour[i] * (1 - keep) + c[i] * keep)) for i in range(3)]
    if style == "modern":                                  # the bar's own edge line, 1 logical px
        for y in range(max(1, int(scale))):
            for x in range(W):
                img[y * W + x] = list(col["w11_edge"])
    logo = logo_rgba(p, px, look, start)
    ox, oy = (W - px) // 2, (H - px) // 2
    for y in range(px):
        for x in range(px):
            k = (y * px + x) * 4
            if logo[k + 3]:
                img[(oy + y) * W + ox + x] = list(logo[k:k + 3])
    data = bytearray()
    for c in img:
        data += bytes((c[0], c[1], c[2], 255))
    return bytes(data), W, H


def main(argv):
    """argv: the words after --logo-render. Returns (exit code, message)."""
    def opt(name, default=None):
        return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else default
    if not argv or argv[0].startswith("--"):
        return 2, "usage: nfua-taskbar --logo-render PATTERN.json --size N --scale S --look dark|light --out FILE.png"
    try:
        p = load_pattern(argv[0])
    except (OSError, ValueError) as e:
        return 1, str(e).replace("\n", "; ")
    try:
        size = int(opt("--size", "0") or 0)
        scale = float(opt("--scale", "1"))
        phase = float(opt("--phase", "0"))
    except ValueError:
        return 2, "--size: whole number, --scale: 1 to 4, --phase: 0 to 1"
    look, out = opt("--look", "dark"), opt("--out")
    style, bar_size = opt("--style", "classic"), opt("--bar-size", "normal")
    if look not in ("dark", "light") or not out or not 1 <= scale <= 4 or not 0 <= phase <= 1 \
            or style not in ("classic", "modern") or bar_size not in ("small", "normal", "large") \
            or (size and not 8 <= size <= 64) or (not size and "--button" not in argv):
        return 2, "usage: nfua-taskbar --logo-render PATTERN.json --size N --scale S --look dark|light --out FILE.png " \
                  "[--button --style classic|modern --bar-size small|normal|large] [--phase 0..1]"
    start = user_start()
    note = ""
    if not start.get("logo_effects", True) and "--ignore-effects" not in argv:
        p = patterns.builtin("builtin:base")       # as the bar shows it: effects off = the plain logo
        note = " (start.logo_effects off: the plain logo; --ignore-effects draws the pattern)"
    if "--button" in argv:
        data, w, h = render_button(p, size, scale, look, style, bar_size, phase, start)
        save_png(data, w, h, out)
        return 0, "%dx%d%s" % (w, h, note)
    px = int(round(size * scale))
    save_png(logo_rgba(p, px, look, start), px, px, out)
    return 0, "%dx%d%s" % (px, px, note)


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    code, text = main(sys.argv[1:])
    print(text, file=sys.stderr if code else sys.stdout)
    sys.exit(code)
