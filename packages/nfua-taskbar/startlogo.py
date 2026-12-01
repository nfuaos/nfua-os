"""The NFUA Start logo, drawn square by square.

The logo is the user's flat 3x3 grid (their nfua-logo-flat-mono.svg): margin : square : gap =
1 : 4 : 1 of a 16-unit box. Drawn here in whole pixels only, so every pixel is fully on or off at
every size, and each of the nine squares can be on or off and have its own colour. At 16, 32, 48,
64, 96, 128, 192 and 256 px the drawing is the user's own render (icons/start-logo/<px>.png) byte for
byte. Pure Python, no GTK: `render()` gives RGBA bytes; the bar wraps them in a pixbuf.

Squares are numbered row by row:   0 1 2
                                    3 4 5
                                    6 7 8

A look is 9 square specs: a colour (a name of COLOURS or #rrggbb) or "off". A logo state (a layer
put on top of the base look, see logostate.py) may also say "base" for a square: that square shows
whatever is under it.
"""

# ---- geometry ------------------------------------------------------------------------------

def geometry(n, gap="narrow"):
    """(margin, square, gap, extra) for an n x n device-pixel logo: 2*margin + 3*square + 2*gap
    + extra == n, extra 0 or 1 (the odd pixel goes to the right / bottom margin, as GTK would
    centre it). Nearest whole pixels to the 1:4:1 grid; sizes divisible by 16 are the exact grid
    (32 = 2/8/2, 48 = 3/12/3, the user's crisp files). On a tie `gap` decides: "narrow" (40 px =
    3/10/2) or "wide" (2/10/3)."""
    n = int(n)
    if n < 5:
        raise ValueError("logo smaller than 5 px")
    u = n / 16.0
    best = None
    for s in range(1, n // 3 + 1):
        for g in range(1, n):
            rest = n - 3 * s - 2 * g
            if rest < 0:
                break
            m, extra = rest // 2, rest % 2
            err = abs(s - 4 * u) / 2 + abs(g - u) + abs(m + extra / 2.0 - u) + 0.3 * extra
            key = (round(err, 6), g if gap != "wide" else -g)
            if best is None or key < best[0]:
                best = (key, (m, s, g, extra))
    return best[1]


def square_rects(n, gap="narrow"):
    """The nine (x, y, size) squares, row by row."""
    m, s, g, _ = geometry(n, gap)
    return [(m + c * (s + g), m + r * (s + g), s) for r in range(3) for c in range(3)]


# ---- patterns ------------------------------------------------------------------------------

PATTERNS = {
    "all":       "111111111",   # the logo as it has always been
    "plus":      "010111010",   # crosshair with its centre
    "crosshair": "010101010",   # the four arms, open centre
    "x":         "101010101",
    "corners":   "101000101",
    "ring":      "111101111",
    "centre":    "000010000",
}


def mask(pattern):
    """A pattern name or 9 characters of 1 / 0 (row by row) -> 9 booleans. Never all off."""
    text = str(pattern).strip().lower()
    p = PATTERNS.get(text, text.replace(" ", "").replace(",", ""))
    if len(p) != 9 or set(p) - {"0", "1"} or "1" not in p:
        raise ValueError("pattern: a name (%s) or 9 digits 1 / 0, not all 0" % ", ".join(PATTERNS))
    return [c == "1" for c in p]


# ---- colours -------------------------------------------------------------------------------
# Brand colours from the user's NFUA-OS-Branding-Guide.md and their flat SVGs.

COLOURS = {
    "ink": None,                 # the bar's ink: #fcfcfc on the dark bar, its inverse on the light bar
    "mono": None,
    "accent": "#0078d7",         # the bar's @accent (style.css)
    "esports-blue": "#0078d7",
    "esports-sky": "#38bdf8",
    "ua-blue": "#0078ff",
    "ua-yellow": "#ffd500",
    "red": "#e8222b",
    "green": "#2bd94a",
}

# whole-logo colour sets = the user's own flat files, square by square
PRESETS = {
    "mono":         ["ink"] * 9,
    "esports":      ["esports-blue"] * 4 + ["esports-sky"] + ["esports-blue"] * 4,
    "ua-dual":      ["ua-blue"] * 6 + ["ua-yellow"] * 3,
    "ua-left-flag": ["ink"] * 3 + ["ua-blue", "ink", "ink", "ua-yellow", "ink", "ink"],
}

INK_DARK = (252, 252, 252)
DARK_SQUARE = {"dark": (70, 70, 70), "light": (150, 150, 150)}     # an "off" square drawn dark

BARS = {   # bar, hover, pressed backgrounds of style.css / style-light.css
    "dark":  ["#101010", "#262626", "#1c1c1c"],
    "light": ["#cccccc", "#e0e0e0", "#b2b2b2"],
}


def rgb(c):
    c = str(c).strip().lstrip("#")
    if len(c) != 6:
        raise ValueError("colour: a name (%s) or #rrggbb" % ", ".join(COLOURS))
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def resolve(name, bar="dark"):
    """A colour name / #rrggbb -> (r, g, b) for this bar."""
    key = str(name).strip().lower()
    if key in ("ink", "mono"):
        return INK_DARK if bar == "dark" else tuple(255 - v for v in INK_DARK)   # = look.ink()
    if key in COLOURS:
        return rgb(COLOURS[key])
    return rgb(key)


def colours(spec):
    """'mono' / a preset / one colour / 9 comma-separated colours (or a list) -> 9 colour names."""
    if isinstance(spec, (list, tuple)):
        items = [str(x).strip().lower() for x in spec]
    else:
        s = str(spec).strip().lower()
        if s in PRESETS:
            return list(PRESETS[s])
        items = [x.strip() for x in s.split(",") if x.strip()]
    if len(items) == 1:
        items *= 9
    if len(items) != 9:
        raise ValueError("colours: one colour, 9 colours or a preset (%s)" % ", ".join(PRESETS))
    for it in items:
        resolve(it)
    return items


def square_spec(value, layer=False):
    """One square of a look: 'off', a colour, or (a layer only) 'base'. Returns it lower case."""
    text = str(value).strip().lower()
    if text == "off" or (layer and text == "base"):
        return text
    resolve(text)
    return text


def base_look(pattern="all", colour_spec="mono"):
    """9 square specs from a pattern and colours."""
    return [c if on else "off" for on, c in zip(mask(pattern), colours(colour_spec))]


def layer_look(state):
    """9 square specs (with "base") of a logo state: its "squares" (9 entries), or its "pattern"
    + "colours" (the squares outside the pattern are off). Raises ValueError."""
    if not isinstance(state, dict):
        raise ValueError("a state is an object")
    sq = state.get("squares")
    if sq is not None:
        if isinstance(sq, str):
            sq = [x for x in sq.split(",")]
        if not isinstance(sq, list) or len(sq) != 9:
            raise ValueError("squares: 9 entries (base / off / a colour)")
        return [square_spec(x, layer=True) for x in sq]
    return base_look(state.get("pattern", "all"), state.get("colours", "mono"))


def compose(base, layers):
    """The look shown: `base` (9 specs) with each layer (9 specs with "base") put on top in order."""
    out = list(base)
    for layer in layers:
        out = [b if t == "base" else t for b, t in zip(out, layer)]
    return out


# ---- contrast ------------------------------------------------------------------------------

def _lum(c):
    def ch(v):
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(v) for v in c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


MIN_CONTRAST = 1.8


def worst(c, bar):
    return min(contrast(c, rgb(bg)) for bg in BARS[bar])


def shade(c, bar):
    """The colour moved toward black (light bar) / white (dark bar) in steps until it stands out
    from the bar, hover and pressed backgrounds by MIN_CONTRAST."""
    out = c
    for _ in range(40):
        if worst(out, bar) >= MIN_CONTRAST:
            return out
        if bar == "light":
            out = tuple(int(v * 0.93) for v in out)
        else:
            out = tuple(min(255, int(v + (255 - v) * 0.12) + 1) for v in out)
    return out


# ---- drawing -------------------------------------------------------------------------------

def render(n, look=None, bar="dark", off="hidden", low_contrast="outline", gap="narrow"):
    """n x n RGBA bytes (row-major) of a look (9 square specs; None = all on, mono).
    off: "hidden" (transparent) or "dark" (a solid dark square, still fully opaque).
    low_contrast: "outline" (a 1 px ink frame inside a square below MIN_CONTRAST with the bar),
    "shade" (the colour darkened / lightened) or "as-is"."""
    look = look or ["ink"] * 9
    bar = "light" if bar == "light" else "dark"
    buf = bytearray(n * n * 4)
    ink = resolve("ink", bar)

    def fill(x0, y0, w, h, c):
        px = bytes((c[0], c[1], c[2], 255)) * w
        for y in range(y0, y0 + h):
            i = (y * n + x0) * 4
            buf[i:i + 4 * w] = px

    for spec, (x, y, s) in zip(look, square_rects(n, gap)):
        if spec in ("off", "base"):
            if off == "dark":
                fill(x, y, s, s, DARK_SQUARE[bar])
            continue
        c = resolve(spec, bar)
        low = spec not in ("ink", "mono") and worst(c, bar) < MIN_CONTRAST
        if low and low_contrast == "shade":
            c = shade(c, bar)
        if low and low_contrast == "outline" and s >= 4:
            fill(x, y, s, s, ink)
            fill(x + 1, y + 1, s - 2, s - 2, c)
        else:
            fill(x, y, s, s, c)
    return bytes(buf)
