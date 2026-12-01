"""Show accent colour on the taskbar: the bar's colours worked out from the accent (no GTK here).

The bar takes a tint of the accent that the look's own ink can stand on (white glyphs and text in
the dark look, black in the light one): the accent darkened (dark look) or lightened (light look)
until text keeps a contrast of at least 4.5 (WCAG) against the bar and every state colour on it.
The state colours are translucent overlays of the colour that stands out from the bar (white on a
dark bar, black on a light one), so a hover / pressed / running / active tile is the bar's own tint
a little lighter or darker, never an opaque grey: no fixed #2b2b2b fill on a blue bar. The lines
are solid and crisp: the active app's underline / pill an accent tint toward the ink with at least
4.5:1 against everything it sits on, the running one a neutral of the ink with at least 3:1, and the
bar's edge a subtle accent-tinted hairline (1.3 .. 2.2 against the bar).

palette(accent, light) -> dict; css_rules(palette, ...) -> the @define-color lines for the bar's
generated sheet. Only colour names no other window of the taskbar uses are redefined (the
flyouts, menus and the Volume Mixer keep theirs)."""

DEFAULT_ACCENT = "#0078d7"

# alpha of the overlay colour per state (the classic look's names; the modern look's tiles after them)
ALPHA = {
    "hover_bg": 0.10, "press_bg": 0.06,
    "run_bg": 0.08, "run_hover": 0.14, "run_press": 0.05,
    "active_bg": 0.16, "active_hover": 0.22, "active_press": 0.12,
    "w11_hover": 0.10, "w11_press": 0.06, "w11_active": 0.08,
    "search_bg": 0.12,
}
TEXT_MIN = 4.5          # text and glyphs against the bar and every state colour
ACTIVE_MIN = 4.5        # the active app's line / pill against everything it sits on (as text: it must read)
LINE_MIN = 3.0          # a running app's line / pill (WCAG's 3:1 for graphical objects)
EDGE_RANGE = (1.3, 2.2)  # the hairline: seen, but quiet


def parse(c):
    """#rgb / #rrggbb -> (r, g, b) 0..255; None when it is not a colour."""
    if not isinstance(c, str) or not c.startswith("#"):
        return None
    h = c[1:]
    if len(h) == 3:
        h = "".join(x * 2 for x in h)
    if len(h) != 6:
        return None
    try:
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return None


def hexa(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(v)))) for v in rgb)


def luminance(rgb):
    """WCAG relative luminance of an sRGB colour."""
    def ch(v):
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def mix(a, b, t):
    """a moved by t (0..1) toward b."""
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def over(bg, fg, alpha):
    """fg at ALPHA composited over the opaque bg (what GTK paints for alpha(fg, ALPHA))."""
    return mix(bg, fg, alpha)


WHITE, BLACK = (255, 255, 255), (0, 0, 0)


def palette(accent=None, light=False):
    """Every colour of the accent bar for ACCENT (#rrggbb; None = the default) in the dark look
    (white ink) or the LIGHT one (black ink). Numbers as #rrggbb, alphas as given in ALPHA."""
    acc = parse(accent) or parse(DEFAULT_ACCENT)
    ink = BLACK if light else WHITE
    away = WHITE if light else BLACK                     # where the bar moves until the ink stands on it
    bar = mix(acc, away, 0.62 if light else 0.5)
    top = max(ALPHA.values())

    def overlay_of(b):
        return WHITE if contrast(WHITE, b) >= contrast(BLACK, b) else BLACK

    def worst_text(b):
        ov = overlay_of(b)
        return min(contrast(ink, over(b, ov, a)) for a in [0.0] + list(ALPHA.values()))
    for _ in range(60):
        if worst_text(bar) >= TEXT_MIN + 0.05:
            break
        bar = mix(bar, away, 0.06)
    ov = overlay_of(bar)
    states = [over(bar, ov, a) for a in [0.0] + [ALPHA[k] for k in ALPHA if k != "search_bg"]]

    def worst_line(c):
        return min(contrast(c, s) for s in states)

    def first(base, toward, need, lo=0.0):
        """base moved toward TOWARD by the least t (lo .. 1) that meets NEED; TOWARD itself at worst."""
        for i in range(0, 41):
            t = lo + (1.0 - lo) * i / 40.0
            c = mix(base, toward, t)
            if need(c):
                return c
        return toward
    # the active app's line / pill: the accent itself when it stands out, else tinted toward the overlay
    active = first(acc, ov, lambda c: worst_line(c) >= ACTIVE_MIN + 0.05)
    # a running app's: a neutral of the overlay, as quiet as 3:1 allows, kept apart from the active one
    running = first(bar, ov, lambda c: worst_line(c) >= LINE_MIN + 0.05 and contrast(c, active) >= 1.15
                    or worst_line(c) >= LINE_MIN + 0.05 and c == ov, lo=0.4)
    tint = mix(acc, ov, 0.5)
    edge = first(bar, tint, lambda c: contrast(c, bar) >= EDGE_RANGE[0] + 0.05, lo=0.1)
    if contrast(edge, bar) > EDGE_RANGE[1]:              # (a bar right at the tint's end: tone it down)
        edge = first(bar, ov, lambda c: contrast(c, bar) >= EDGE_RANGE[0] + 0.05, lo=0.05)
    return {"accent": hexa(acc), "light": bool(light), "bar": hexa(bar), "ink": hexa(ink),
            "overlay": hexa(ov), "overlay_kind": "white" if ov == WHITE else "black",
            "active_line": hexa(active), "running_line": hexa(running), "edge": hexa(edge),
            "alpha": dict(ALPHA)}


def state_colours(p):
    """name -> the opaque colour each overlay paints over the bar (for the contrast checks)."""
    bar, ov = parse(p["bar"]), parse(p["overlay"])
    out = {"bar": bar}
    out.update({k: over(bar, ov, a) for k, a in p["alpha"].items()})
    return out


def css_rules(p):
    """@define-color lines for the bar's generated sheet (bar-only names; see the module text)."""
    ov = p["overlay"]
    rules = ["@define-color %s %s;" % (n, p["bar"]) for n in ("accent_bar", "bar_bg")]
    rules += ["@define-color %s %s;" % (n, p["edge"]) for n in ("bar_edge", "w11_edge")]
    rules += ["@define-color %s alpha(%s, %.2f);" % (n, ov, a) for n, a in p["alpha"].items() if n != "search_bg"]
    rules += ["@define-color %s %s;" % (n, p["running_line"]) for n in ("run_line", "run_mark", "w11_pill")]
    rules += ["@define-color acc_line %s;" % p["active_line"],
              "@define-color acc_search_bg alpha(%s, %.2f);" % (ov, p["alpha"]["search_bg"]),
              "@define-color veil %s;" % ov]
    return rules
