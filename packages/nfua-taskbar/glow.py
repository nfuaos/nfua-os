"""A soft neon glow behind the Start logo (start.hover_effect glow), drawn by GTK's own CSS.

While the pointer is over Start (not pressed, the start menu not open) the button gets the class
"glow"; the bar's generated style sheet (taskbar.build) gives that class a radial gradient as its
background IMAGE: an ellipse centred on the logo that reaches the button's edges and fades to
nothing there, over the button's own background colour and under the logo (a child widget). So it
is in the button's own pixels, the button keeps its size, and there is no extra window (no
compositor here). GTK's CSS transitions fade it in (120 ms) and out (200 ms), frame-timed by GTK;
the slow breathing (glow_pulse) is a class swapped every half breath while hovered, smoothed by
the same transitions. Nothing runs while the button is idle.
(A cairo draw handler is not possible here: python3-gi-cairo is not installed.)
"""
import math

PULSE_S = 2.4                  # one breath (s)
FADE_IN, FADE_OUT = 120, 200   # ms


def falloff(r):
    """Glow strength at r = 0 (the centre) .. 1 (the edge): soft, exactly 0 at the edge."""
    if r >= 1.0:
        return 0.0
    return math.exp(-2.6 * r * r) * (1.0 - r * r) ** 1.5


def accent():
    """The shell accent (the common library's theme), else the default accent #0078d7."""
    try:
        __import__("wire")
        from nfua_common import theme
        c = theme.named().get("accent")
        if isinstance(c, str) and c.startswith("#") and len(c) == 7:
            return c
    except Exception:
        pass
    return "#0078d7"


def colour_of(cfg):
    c = cfg.get("glow_colour") or "accent"
    return accent() if c == "accent" else c


def strength_of(cfg):
    try:
        return max(0, min(100, int(cfg.get("glow_strength", 60)))) / 100.0
    except (TypeError, ValueError):
        return 0.6


# GTK 3 draws a radial gradient with more than two colour stops at the wrong radius (the stops
# land as if 100 % were twice the ellipse), so the soft falloff is built from plain two-stop
# gradients instead: LAYERS ellipses (size in % of the button, weight) on top of each other.
LAYERS = ((100, 0.30), (78, 0.30), (56, 0.22), (34, 0.18))


def gradient(colour, peak, reach=1.0):
    """The CSS background layers of a glow of `colour` (#rrggbb), `peak` (0 .. 1) at its centre:
    each layer fades linearly from its centre to nothing at its own edge; together they make a
    soft glow that is exactly 0 at the button's edges and exactly `peak` at the centre."""
    h = colour.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    total = sum(w for _s, w in LAYERS)
    peak = max(0.0, min(0.999, peak))
    out = []
    for size, w in LAYERS:
        a = 1.0 - (1.0 - peak) ** (w / total)       # alphas whose product at the centre gives `peak`
        s = size * reach / 2.0
        out.append("radial-gradient(ellipse %g%% %g%% at center, rgba(%d,%d,%d,%.4f) 0%%, rgba(%d,%d,%d,0) 100%%)"
                   % (s, s, r, g, b, a, r, g, b))
    return ", ".join(out)


def steady_css(spec, edge="bottom", look="button", thick=None):
    """A glow behind the Start logo that stays while something is on (Start gets the class "preset"):
    the active performance preset or the winning per-program pattern (taskbar.glow_spec).
    spec: {"colour": "#rrggbb", "strength": 0-100, "size": 40-100 (% of the button's reach),
    "anim": none | pulse | breathe, "period_ms"}. Drawn like the hover glow (same look rules, so
    the bar's edge line stays even). The animation is a class ("preset-dim") swapped every half
    period by the taskbar, smoothed by a CSS transition: pulse = a transition over the whole half
    period (a smooth rise and fall), breathe = over a quarter (fade, hold, fade, hold).
    Put before css(): the hover glow, when on, wins while hovered."""
    colour = spec["colour"]
    peak = max(0, min(100, int(spec.get("strength", 60)))) / 100.0
    reach = max(40, min(100, int(spec.get("size", 100)))) / 100.0
    anim, period = spec.get("anim", "none"), int(spec.get("period_ms", 2400))
    ms = period // 2 if anim == "pulse" else period // 4
    trans = " transition: background-image %dms ease-in-out;" % ms if anim in ("pulse", "breathe") else ""
    n = len(LAYERS)
    if look == "modern":
        def tile(pk):
            return ("background-image: %s; background-size: %s; background-position: %s; background-repeat: no-repeat;%s"
                    % (gradient(colour, pk, reach), ", ".join(["100% 100%"] * n), ", ".join(["center"] * n), trans))
        rules = [".bar.w11 .item.start.preset .tile { %s }" % tile(peak)]
        if trans:
            rules.append(".bar.w11 .item.start.preset.preset-dim .tile { %s }" % tile(peak * 0.25))
        return rules
    line = "linear-gradient(@bar_edge, @bar_edge)"
    pos, size = LINE.get(edge, LINE["bottom"])
    if look == "line":
        size = "0 0"
    across = edge in ("left", "right")
    glow_size = "100% 100%" if not thick else ("%dpx 100%%" % (int(thick) - 2) if across else "100%% %dpx" % (int(thick) - 2))

    def layers(pk):
        return ("background-image: %s, %s; background-size: %s%s; background-position: %s%s; background-repeat: no-repeat;%s"
                % (line, gradient(colour, pk, reach), size, (", " + glow_size) * n, pos, ", center" * n, trans))
    rules = [".bar .item.start.preset { %s }" % layers(peak)]
    if trans:
        rules.append(".bar .item.start.preset.preset-dim { %s }" % layers(peak * 0.25))
    return rules


# where each bar edge keeps its line (style.css): (position, size) of the 1 px line layer
LINE = {"bottom": ("left top", "100% 1px"), "top": ("left bottom", "100% 1px"),
        "left": ("right top", "1px 100%"), "right": ("left top", "1px 100%")}


def css(cfg, edge="bottom", look="button", thick=None):
    """Style rules for the bar's generated sheet (empty when hover_effect is not glow).
    look: how the bar draws its edge line under the parts, so the glow keeps it exactly as every
    other part has it (2026-11-20: a piece of the classic line showed over Start in the modern style):
      "button" (classic, tasks.running_style button): each part carries the bar's line as a 1 px
               background layer (style.css): the glow is a second layer under it;
      "line"   (classic, the line look): that layer has no size (the bar shows no line along it);
      "modern" the bar draws its own line, the parts are see-through: the glow goes on Start's
               rounded tile instead (inside the bar, never on its edge rows).
    thick: the bar's thickness (logical px): the classic glow stops 1 px short of both long edges,
    so the bar's edge rows never take its tint."""
    if cfg.get("hover_effect", "none") != "glow":
        return []
    colour, peak = colour_of(cfg), strength_of(cfg)
    n = len(LAYERS)
    if look == "modern":
        def tile(g):
            return ("background-image: %s; background-size: %s; background-position: %s; background-repeat: no-repeat;"
                    % (g, ", ".join(["100% 100%"] * n), ", ".join(["center"] * n)))
        return [".bar.w11 .item.start .tile { %s transition: background-image %dms ease-out; }" % (tile(gradient(colour, 0.0)), FADE_OUT),
                ".bar.w11 .item.start.glow .tile { %s transition: background-image %dms ease-in; }" % (tile(gradient(colour, peak)), FADE_IN),
                ".bar.w11 .item.start.glow.glow-dim .tile { %s transition: background-image %dms ease-in-out; }"
                % (tile(gradient(colour, peak * 0.5)), int(PULSE_S * 500))]
    line = "linear-gradient(@bar_edge, @bar_edge)"
    pos, size = LINE.get(edge, LINE["bottom"])
    if look == "line":
        size = "0 0"

    across = edge in ("left", "right")
    glow_size = "100% 100%" if not thick else ("%dpx 100%%" % (int(thick) - 2) if across else "100%% %dpx" % (int(thick) - 2))

    def layers(g):
        return ("background-image: %s, %s; background-size: %s%s; background-position: %s%s; "
                "background-repeat: no-repeat;" % (line, g, size, (", " + glow_size) * n, pos, ", center" * n))
    return [".bar .item.start { %s transition: background-image %dms ease-out; }" % (layers(gradient(colour, 0.0)), FADE_OUT),
            ".bar .item.start.glow { %s transition: background-image %dms ease-in; }" % (layers(gradient(colour, peak)), FADE_IN),
            # the breathing (glow_pulse): items.Start swaps "glow-dim" in and out every half breath
            ".bar .item.start.glow.glow-dim { %s transition: background-image %dms ease-in-out; }"
            % (layers(gradient(colour, peak * 0.5)), int(PULSE_S * 500))]
