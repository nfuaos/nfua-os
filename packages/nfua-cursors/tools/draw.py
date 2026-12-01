#!/usr/bin/env python3
"""Draws the SVG sources of NFUA Cursors (artwork/light/*.svg, artwork/dark/*.svg).

Every shape here is drawn from a plain description (a white arrow with a black outline, a
pointing hand, a busy ring ...) as coordinates on a 24-unit grid. The SVG files this writes are
the sources the build renders; they open in any SVG viewer as they are.

    python3 tools/draw.py            write both variants
    python3 tools/draw.py --check    exit 1 when a source differs from what this would write

How a source is laid out (build.py relies on it):
  * viewBox 0 0 24 24 = the grid. Straight edges sit on whole units, so the build can put them
    on whole pixels at every size (24 / 48 / 72 / 96 exactly, 32 / 64 rounded).
  * Two passes per figure: first the SILHOUETTE (class "sil": the outline colour, the shape
    grown by the outline width w), then the BODY (class "body": the fill colour, the shape
    itself). The union of several parts gets one outline; a gap of one unit between two parts
    shows as a dark line. "halo" / "mark" are the same two passes with the colours swapped
    (a dark mark with a light rim); "ink" is a thin detail line of width w.
  * data-thick="T": the part is a stroke of thickness T units (fingers, the handle of the
    magnifier); class "free": the build scales it but does not move it onto the pixel grid
    (diagonals, curves); <g class="spin" data-cx data-cy>: the part of an animation that turns.
  * <g class="sym" data-cx data-cy data-stem>: a figure symmetric about (cx, cy) with a stem
    data-stem units wide (the resize arrows). The build gives the stem a whole number of pixels
    and puts the centre on the middle of a pixel (odd stem) or a pixel corner (even stem), and
    every other point a whole number of pixels from it, so the figure stays symmetric about
    its hot spot at every size. A stroke (data-thick) in such a group (the text beam) has its
    centre line's points a whole number of pixels from the centre: every part of it is equally
    thick and crisp.
  * data-rim="R" on a silhouette / halo: that pass is R units wide (at least one pixel) instead
    of the outline width (the text beam's thin rim).
  * <g class="grid" data-cx data-cy data-cell data-gap>: a 3 x 3 grid of squares (the busy grid).
    The build gives every size equal whole-pixel squares and gaps: the frame rect (data-frame)
    and each square (data-col, data-row) get their place from the group, not from x / y.
    Squares of class "step" (data-step = place 0..7 on the way round, clockwise from the top
    centre) light up in turn: the group's data-trail ("1 0.55 0.22": the head and the squares
    behind it) and data-lead (squares over which the next one fades in) say how.
  * The outline width w and the accent colour are the build's: here w = 1 unit (what the file
    shows at 24 px) and the accent is the default #0078d7.

This file and its output: The Unlicense (code) / CC0 1.0 (the drawings). See LICENSE.
"""
import math
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SRC = os.path.join(HERE, "artwork")
GRID = 24
ACCENT = "#0078d7"
PALETTES = {
    "light": {"body": "#ffffff", "line": "#000000"},
    "dark": {"body": "#000000", "line": "#ffffff"},
}


def num(v):
    """A coordinate as short text (3 decimals at most, no trailing zeros)."""
    s = ("%.3f" % v).rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def d(*parts):
    """Path data from commands and numbers: d("M", 2, 3, "L", 12, 13, "Z")."""
    return " ".join(p if isinstance(p, str) else num(p) for p in parts)


def poly(points):
    out = ["M", points[0][0], points[0][1]]
    for x, y in points[1:]:
        out += ["L", x, y]
    return d(*out, "Z")


def circle_path(cx, cy, r, reverse=False):
    """A whole circle as two half arcs that start and end on the horizontal through the centre."""
    sweep = 0 if reverse else 1
    return d("M", cx + r, cy, "A", r, r, 0, 1, sweep, cx - r, cy, "A", r, r, 0, 1, sweep, cx + r, cy, "Z")


def donut(cx, cy, ro, ri):
    return circle_path(cx, cy, ro) + " " + circle_path(cx, cy, ri, reverse=True)


class Figure:
    """One cursor drawing: parts are added in paint order; each part knows its pass."""

    def __init__(self, name, palette, title):
        self.name, self.p, self.title = name, palette, title
        self.defs, self.items = [], []

    # -------------------------------------------------------------- colours of a pass
    def _colour(self, cls):
        return {"sil": self.p["line"], "mark": self.p["line"], "ink": self.p["line"],
                "body": self.p["body"], "halo": self.p["body"], "accent": ACCENT}[cls]

    def _attrs(self, cls, thick=None, join="miter", cap="round", evenodd=False, free=False, opacity=None, rim=None):
        """Presentation attributes for viewing the file as it is (outline 1 unit, or `rim`)."""
        col = self._colour(cls)
        klass = cls + (" free" if free else "")
        a = ['class="%s"' % klass]
        edge = 1 if rim is None else rim
        if rim is not None and cls in ("sil", "halo"):
            a.append('data-rim="%s"' % num(rim))
        if thick is not None:
            a.append('data-thick="%s"' % num(thick))
            width = thick + (2 * edge if cls in ("sil", "halo") else 0)
            a += ['fill="none"', 'stroke="%s"' % col, 'stroke-width="%s"' % num(width),
                  'stroke-linecap="%s"' % cap, 'stroke-linejoin="round"']
        elif cls == "ink":
            a += ['fill="none"', 'stroke="%s"' % col, 'stroke-width="1"', 'stroke-linecap="butt"']
        else:
            a.append('fill="%s"' % col)
            if cls in ("sil", "halo"):
                a += ['stroke="%s"' % col, 'stroke-width="2"', 'stroke-linejoin="%s"' % join]
        if evenodd:
            a.append('fill-rule="evenodd"')
        if opacity is not None:
            a.append('fill-opacity="%s"' % num(opacity))
        return " ".join(a)

    # -------------------------------------------------------------- parts
    def shape(self, path, outline="sil", fill="body", join="miter", evenodd=False, free=False, meet=(), keep=(),
              extra=""):
        """A filled shape: silhouette now, body later (see `later`). `meet`: corners (0 = the
        first point) that the build puts where their two edges cross once the other corners sit
        on the pixel grid, so both edges keep their direction at every size. `keep`: corners that
        sit on the pixel grid like any other, except at a size where that would turn the edge
        INTO them off its direction: there they are placed like a `meet` corner."""
        extra = (' data-meet="%s"' % " ".join(str(i) for i in meet) if meet else "") + extra
        extra += ' data-keep="%s"' % " ".join(str(i) for i in keep) if keep else ""
        self.items.append('<path %s%s d="%s"/>' % (self._attrs(outline, join=join, evenodd=evenodd, free=free), extra, path))
        return '<path %s%s d="%s"/>' % (self._attrs(fill, evenodd=evenodd, free=free), extra, path)

    def stroke(self, path, thick, outline="sil", fill="body", cap="round", free=False, rim=None, extra=""):
        """A stroke `thick` units wide; `rim`: the silhouette / halo this many units wide instead
        of the outline (the build gives it at least one pixel). `extra`: more attributes as text."""
        self.items.append('<path %s%s d="%s"/>' % (self._attrs(outline, thick=thick, cap=cap, free=free, rim=rim),
                                                   extra, path))
        return '<path %s%s d="%s"/>' % (self._attrs(fill, thick=thick, cap=cap, free=free), extra, path)

    def circle(self, cx, cy, r, outline="sil", fill="body"):
        self.items.append('<circle %s cx="%s" cy="%s" r="%s"/>' % (self._attrs(outline), num(cx), num(cy), num(r)))
        return '<circle %s cx="%s" cy="%s" r="%s"/>' % (self._attrs(fill), num(cx), num(cy), num(r))

    def later(self, *bodies):
        """Add body passes (after all silhouettes of a group were added)."""
        self.items.extend(b for b in bodies if b)

    def add(self, cls, path, free=False, evenodd=False):
        """A single-pass part: "mark" (outline colour), "accent", "body", "ink"."""
        self.items.append('<path %s d="%s"/>' % (self._attrs(cls, free=free, evenodd=evenodd), path))

    def spinner(self, cx, cy, ro, ri):
        """A busy ring: a track with outline, and an accent head with a fading tail that the
        build turns frame by frame (group "spin" around data-cx / data-cy)."""
        track = donut(cx, cy, ro, ri)
        cid = "track-%s-%s" % (num(cx), num(cy))
        self.later(self.shape(track, evenodd=True))
        self.defs.append('<clipPath id="%s"><path class="body" d="%s" clip-rule="evenodd"/></clipPath>' % (cid, track))
        reach = ro * 2.2

        def wedge(a0, a1):
            pts = [(cx, cy)]
            n = max(1, int(math.ceil((a1 - a0) / 30.0)))
            for i in range(n + 1):
                a = math.radians(a0 + (a1 - a0) * i / n)
                pts.append((cx + reach * math.sin(a), cy - reach * math.cos(a)))
            return poly(pts)

        parts = []
        # tail: ten see-through layers that overlap more towards the head (no seams)
        for j in range(10):
            parts.append('<path %s d="%s"/>' % (self._attrs("accent", free=True, opacity=0.15), wedge(-150 + 15 * j, 0)))
        parts.append('<path %s d="%s"/>' % (self._attrs("accent", free=True), wedge(0, 100)))
        self.items.append('<g clip-path="url(#%s)"><g class="spin" data-cx="%s" data-cy="%s">%s</g></g>'
                          % (cid, num(cx), num(cy), "".join(parts)))

    def grid(self, cx, cy, cell, gap, trail=(1.0, 0.55, 0.22), lead=1):
        """The NFUA 3 x 3 squares as a busy sign: a frame in the outline colour, nine squares in
        the fill colour, the centre square in the accent, and eight accent squares on top that
        the build lights in turn (a short comet going round clockwise from the top centre)."""
        n = 3 * cell + 2 * gap
        x0, y0 = cx - n / 2.0, cy - n / 2.0

        def sq(col, row):
            return 'x="%s" y="%s" width="%s" height="%s"' % (num(x0 + col * (cell + gap)), num(y0 + row * (cell + gap)),
                                                           num(cell), num(cell))
        parts = ['<rect %s data-frame="1" x="%s" y="%s" width="%s" height="%s"/>'
                 % (self._attrs("sil"), num(x0), num(y0), num(n), num(n))]
        for i in range(9):
            parts.append('<rect %s data-col="%d" data-row="%d" %s/>' % (self._attrs("body"), i % 3, i // 3, sq(i % 3, i // 3)))
        parts.append('<rect %s data-col="1" data-row="1" %s/>' % (self._attrs("accent"), sq(1, 1)))
        for step, i in enumerate(GRID_RING):
            shown = trail[(-step) % 8] if (-step) % 8 < len(trail) else 0     # frame 0: head at the top centre
            parts.append('<rect class="accent step" data-step="%d" data-col="%d" data-row="%d" %s fill="%s" '
                         'fill-opacity="%s"/>' % (step, i % 3, i // 3, sq(i % 3, i // 3), ACCENT, num(shown)))
        self.items.append('<g class="grid" data-cx="%s" data-cy="%s" data-cell="%s" data-gap="%s" data-trail="%s" '
                          'data-lead="%s">%s</g>' % (num(cx), num(cy), num(cell), num(gap),
                                                    " ".join(num(v) for v in trail), num(lead), "".join(parts)))

    def svg(self):
        head = ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d">\n'
                % (GRID, GRID, GRID, GRID))
        out = [head, "  <title>%s</title>\n" % self.title,
               "  <desc>NFUA Cursors, drawn for NFUA OS. CC0 1.0: no rights reserved.</desc>\n"]
        if self.defs:
            out.append("  <defs>%s</defs>\n" % "".join(self.defs))
        out += ["  %s\n" % i for i in self.items]
        out.append("</svg>\n")
        return "".join(out)


# ---------------------------------------------------------------------------- shared parts
GRID_RING = [1, 2, 5, 8, 7, 6, 3, 0]      # the squares (0..8 in reading order) clockwise from the top centre
# tip first, clockwise: the 45 degree diagonal down to the ledge, the ledge, the tail (down and
# back), the shoulder up to the left edge. The tail sits half a unit left of the first drawing
# (the owner's choice, 2026-11-19); its left corner slides along the shoulder to (17/3, 43/3).
ARROW = [(2, 3), (12, 13), (7.5, 13), (10.5, 19), (8.5, 20), (17 / 3.0, 43 / 3.0), (2, 18)]
ARROW_MEET = (5,)            # the tail's left corner: where the tail edge meets the shoulder
ARROW_KEEP = (3,)            # the tail's right end: keeps the tail's right edge parallel to its left one (36 px)


def arrow(f):
    f.later(f.shape(poly(ARROW), meet=ARROW_MEET, keep=ARROW_KEEP))


def badge_box(f, x0, y0, x1, y1):
    f.later(f.shape(d("M", x0, y0, "H", x1, "V", y1, "H", x0, "Z")))


def rect(x0, y0, x1, y1):
    return d("M", x0, y0, "H", x1, "V", y1, "H", x0, "Z")


# ---------------------------------------------------------------------------- the cursors
def c_default(f):
    arrow(f)


INDEX = 2.25          # the index finger's width (3 in the first drawing; slimmer on the owner's request)
INDEX_RIGHT = 11      # its right edge: the one-unit gap to the folded fingers stays where it was
INDEX_TOP = 3         # the top of its round tip (the hot spot is the middle of the top row)


FOLDED, FOLDED_GAP, PALM_RIGHT = 2, 1, 20     # the folded fingers' width, the gaps, the palm's right edge
# data-row on the folded fingers and the palm: "<index right> <index width> <gap> <finger width>
# <fingers>". The build lays the row out per size as a whole from the index finger's right edge:
# equal whole-pixel fingers and gaps (dark lines), the palm's right edge (data-row-right) under the
# last finger. At 24 / 32 / 48 / 64 / 72 / 96 px that is exactly where plain snapping put them;
# at the sizes between, plain snapping gave uneven gaps (36, 42 px) or two fingers run together (30).
ROW = 'data-row="%s %s %s %s 3"' % (num(INDEX_RIGHT), num(INDEX), num(FOLDED_GAP), num(FOLDED))


def c_pointer(f):
    # a hand pointing up: the index finger straight, three fingers folded beside it (each a step
    # lower), the thumb along the left; one-unit gaps between the parts show as dark lines
    parts = [
        f.stroke(d("M", INDEX_RIGHT - INDEX / 2, 15.5, "V", INDEX_TOP + INDEX / 2), INDEX),   # index finger
        f.stroke(d("M", 13, 15, "V", 9), FOLDED, extra=' %s data-row-i="0"' % ROW),   # folded fingers
        f.stroke(d("M", 16, 15, "V", 10), FOLDED, extra=' %s data-row-i="1"' % ROW),
        f.stroke(d("M", 19, 15, "V", 11.5), FOLDED, extra=' %s data-row-i="2"' % ROW),
        f.shape(d("M", 8, 14, "H", PALM_RIGHT, "V", 17, "Q", PALM_RIGHT, 21, 16, 21, "H", 12, "Q", 9, 21, 8, 19, "Z"),
                join="round", extra=' %s data-row-right="%s"' % (ROW, num(PALM_RIGHT))),
        f.stroke(d("M", 9, 17.5, "L", 5, 12.5), 3, free=True),        # thumb
    ]
    f.later(*parts)


# the text beam: one solid stroke in the outline colour (black in the light theme) with a thin
# rim of the fill colour, so it reads on white and on black; stem and serifs BEAM units thick
# (the outline's weight: 1 / 1 / 2 / 2 / 2 / 3 px at 24 ... 96), the serifs' centre lines
# BEAM_SERIF from the stem's (4.5 units of ink across), the serifs' centre lines BEAM_HALF above
# and below the middle (14.75 units of ink, about 85 % of the 17.5 the beam had until the owner
# found it a bit too tall, 2026-11-20: "shorter like 10-20 %"; it was 8.375; 6.625 gives ~80 %,
# 7.375 ~90 %). Until 2026-11-20 it was a white beam 1 unit wide
# with an outline, serifs 5 units across (the owner: too wide).
BEAM, BEAM_SERIF, BEAM_HALF, BEAM_RIM = 0.75, 1.875, 7, 0.375


def beam(f, cx, cy, across):
    """The text beam about (cx, cy) in a sym group: exactly symmetric about its middle, the stem
    and the serifs the same whole number of pixels thick at every size. across: the stem runs
    left-right (the vertical-text beam)."""
    def p(u, v):                        # u along the serifs, v along the stem
        return (cx + v, cy + u) if across else (cx + u, cy + v)
    a, b, c, e = p(-BEAM_SERIF, -BEAM_HALF), p(BEAM_SERIF, -BEAM_HALF), p(-BEAM_SERIF, BEAM_HALF), p(BEAM_SERIF, BEAM_HALF)
    s0, s1 = p(0, -BEAM_HALF), p(0, BEAM_HALF)
    path = d("M", a[0], a[1], "L", b[0], b[1], "M", s0[0], s0[1], "L", s1[0], s1[1], "M", c[0], c[1], "L", e[0], e[1])
    f.items.append('<g class="sym" data-cx="%s" data-cy="%s" data-stem="%s">' % (num(cx), num(cy), num(BEAM)))
    f.later(f.stroke(path, BEAM, outline="halo", fill="mark", cap="square", rim=BEAM_RIM))
    f.items.append("</g>")


def c_text(f):
    beam(f, 11.5, 12, False)


def c_vertical_text(f):
    beam(f, 12, 11.5, True)


def c_wait_ring(f):
    f.spinner(12, 12, 9, 6)


def c_progress_ring(f):
    arrow(f)
    f.spinner(18, 18, 5, 3)


def c_wait_grid(f):
    f.grid(12, 12, 4, 1)


def c_progress_grid(f):
    arrow(f)
    f.grid(17.5, 17.5, 3, 1)


def c_help(f):
    arrow(f)
    hook = d("M", 14.5, 7, "A", 2.5, 2.5, 0, 1, 1, 18.6, 8.9, "Q", 17, 10, 17, 11.5)
    f.later(f.stroke(hook, 2, cap="butt", free=True), f.circle(17, 14, 1))


def c_crosshair(f):
    f.later(f.shape(d("M", 11, 2, "H", 12, "V", 11, "H", 21, "V", 12, "H", 12, "V", 21, "H", 11, "V", 12,
                      "H", 2, "V", 11, "H", 11, "Z")))


def c_move(f):
    # four arrows from the middle: thin shafts, heads 3 units each side, well apart
    pts = [(12, 2), (15, 5), (13, 5), (13, 11), (19, 11), (19, 9), (22, 12), (19, 15), (19, 13), (13, 13),
           (13, 19), (15, 19), (12, 22), (9, 19), (11, 19), (11, 13), (5, 13), (5, 15), (2, 12), (5, 9),
           (5, 11), (11, 11), (11, 5), (9, 5)]
    f.later(f.shape(poly(pts)))


def c_not_allowed(f):
    a = 6 / math.sqrt(2)
    f.later(f.shape(donut(12, 12, 8, 5), evenodd=True),
            f.stroke(d("M", 12 - a, 12 - a, "L", 12 + a, 12 + a), 3, cap="butt", free=True))


# the open and closed hands: four fingers 2 units wide, 1 apart, from x 7 to the palm's right edge
# 18; laid out per size as a row like the pointing hand's folded fingers (see ROW)
HAND_ROW = 'data-row="7 0 1 2 4"'


def hand_finger(f, x, top, bottom, i):
    return f.stroke(d("M", x, bottom, "V", top), 2, extra=' %s data-row-i="%d"' % (HAND_ROW, i))


def hand_palm(f, top):
    return f.shape(d("M", 6, top, "H", 18, "V", 17, "Q", 18, 20, 15, 20, "H", 10, "Q", 7, 20, 6, 17, "Z"), join="round",
                   extra=' %s data-row-right="18"' % HAND_ROW)


def c_grab(f):
    parts = [
        hand_finger(f, 8, 6, 13, 0),
        hand_finger(f, 11, 5, 13, 1),
        hand_finger(f, 14, 6, 13, 2),
        hand_finger(f, 17, 8, 13, 3),
        hand_palm(f, 12),
        f.stroke(d("M", 7.5, 16.5, "L", 4, 12.5), 2.5, free=True),
    ]
    f.later(*parts)


def c_grabbing(f):
    parts = [
        hand_finger(f, 8, 9.5, 11, 0),
        hand_finger(f, 11, 9, 11, 1),
        hand_finger(f, 14, 9, 11, 2),
        hand_finger(f, 17, 10, 11, 3),
        hand_palm(f, 10),
        f.stroke(d("M", 7, 15.5, "L", 4.5, 12.5), 2.5, free=True),
    ]
    f.later(*parts)


def c_copy(f):
    arrow(f)
    badge_box(f, 13, 14, 21, 22)
    f.add("mark", rect(16, 15, 18, 21))
    f.add("mark", rect(14, 17, 20, 19))


def c_alias(f):
    arrow(f)
    badge_box(f, 13, 14, 21, 22)
    f.items.append('<path %s d="%s"/>' % (f._attrs("mark", thick=1.5, cap="butt", free=True),
                                          d("M", 15.5, 21, "V", 19.5, "Q", 15.5, 17.5, 17.5, 17.5)))
    f.add("mark", poly([(17, 15), (20, 17.5), (17, 20)]), free=True)


def c_context_menu(f):
    arrow(f)
    badge_box(f, 13, 13, 21, 22)
    for y in (15, 17, 19):
        f.add("mark", rect(15, y, 19, y + 1))


def c_cell(f):
    f.later(f.shape(d("M", 10, 4, "H", 14, "V", 10, "H", 20, "V", 14, "H", 14, "V", 20, "H", 10, "V", 14,
                      "H", 4, "V", 10, "H", 10, "Z")))


def _zoom(f, plus):
    f.later(f.stroke(d("M", 14.5, 14.5, "L", 20, 20), 3, free=True))
    f.items.append('<circle %s cx="10" cy="10" r="7"/>' % f._attrs("sil"))
    f.items.append('<circle %s cx="10" cy="10" r="6"/>' % f._attrs("body"))
    f.add("mark", rect(7, 9, 13, 11))
    if plus:
        f.add("mark", rect(9, 7, 11, 13))


def c_zoom_in(f):
    _zoom(f, True)


def c_zoom_out(f):
    _zoom(f, False)


# The resize arrows (2026-11-19, thinned on the owner's request): a stem one unit wide and
# heads 5 units across (were 2 and 8), tip to tip as before. Each sits in a "sym" group, so the
# build keeps it exactly symmetric about the hot spot at every size; the tips (and the corners
# where a diagonal stem meets a head) are data-meet corners, so every slanted edge stays at 45
# degrees.
STEM, HEAD = 1.0, 2.5           # stem width; head half width (the heads are 45 degree triangles)
EW = [(3, 12), (3 + HEAD, 12 - HEAD), (3 + HEAD, 12 - STEM / 2), (21 - HEAD, 12 - STEM / 2), (21 - HEAD, 12 - HEAD),
      (21, 12), (21 - HEAD, 12 + HEAD), (21 - HEAD, 12 + STEM / 2), (3 + HEAD, 12 + STEM / 2), (3 + HEAD, 12 + HEAD)]
EW_MEET = (0, 5)
# diagonal: tip in the corner, legs of 4 units along the edges (were 6), the stem a band 1 unit
# either side of the diagonal (was 2); the band meets the head's back edge x + y = 12. The two
# extra points on each band edge sit 3 units from the centre (a whole number of pixels at every
# size), so the band's width does not hang on where its corners round: 1 / 1 / 2 / 2 / 3 / 4
# pixels either side of the diagonal at 24 / 32 / 48 / 64 / 72 / 96 px.
LEG, BAND = 4.0, 1.0
NWSE = [(4, 4), (4 + LEG, 4), (4 + (LEG + BAND) / 2, 4 + (LEG - BAND) / 2), (9, 9 - BAND), (15 + BAND, 15),
        (20 - (LEG - BAND) / 2, 20 - (LEG + BAND) / 2), (20, 20 - LEG), (20, 20), (20 - LEG, 20),
        (20 - (LEG + BAND) / 2, 20 - (LEG - BAND) / 2), (15, 15 + BAND), (9 - BAND, 9),
        (4 + (LEG - BAND) / 2, 4 + (LEG + BAND) / 2), (4, 4 + LEG)]
NWSE_MEET = (2, 5, 9, 12)


def resize(f, points, meet):
    f.items.append('<g class="sym" data-cx="12" data-cy="12" data-stem="%s">' % num(STEM))
    f.later(f.shape(poly(points), meet=meet))
    f.items.append("</g>")


def c_ew_resize(f):
    resize(f, EW, EW_MEET)


def c_ns_resize(f):
    resize(f, [(y, x) for x, y in EW], EW_MEET)


def c_nwse_resize(f):
    resize(f, NWSE, NWSE_MEET)


def c_nesw_resize(f):
    resize(f, [(GRID - x, y) for x, y in NWSE], NWSE_MEET)


def c_pencil(f):
    # a pencil lying from the bottom-left (its point, the hot spot) to the top-right
    tip = (3.0, 21.0)
    u = (1 / math.sqrt(2), -1 / math.sqrt(2))          # along the pencil
    n = (1 / math.sqrt(2), 1 / math.sqrt(2))           # across it

    def at(s, h):
        return (tip[0] + s * u[0] + h * n[0], tip[1] + s * u[1] + h * n[1])

    half, cone, end, cap = 2.0, 5.0, 18.5, 22.0
    outline = [tip, at(cone, -half), at(cap, -half), at(cap, half), at(cone, half)]
    f.later(f.shape(poly(outline), free=True))
    f.items.append('<path %s d="%s"/>' % (f._attrs("ink", free=True),
                                          d("M", *at(cone, -half), "L", *at(cone, half))))
    f.items.append('<path %s d="%s"/>' % (f._attrs("ink", free=True),
                                          d("M", *at(end, -half), "L", *at(end, half))))
    f.add("mark", poly([tip, at(1.8, -0.72), at(1.8, 0.72)]), free=True)


CURSORS = {
    "default": (c_default, "Arrow"),
    "pointer": (c_pointer, "Pointing hand"),
    "text": (c_text, "Text beam"),
    "vertical-text": (c_vertical_text, "Vertical text beam"),
    "wait-grid": (c_wait_grid, "Busy squares"),
    "wait-ring": (c_wait_ring, "Busy ring"),
    "progress-grid": (c_progress_grid, "Arrow with busy squares"),
    "progress-ring": (c_progress_ring, "Arrow with a busy ring"),
    "help": (c_help, "Arrow with a question mark"),
    "crosshair": (c_crosshair, "Crosshair"),
    "move": (c_move, "Four-way arrow"),
    "not-allowed": (c_not_allowed, "Circle with a bar"),
    "grab": (c_grab, "Open hand"),
    "grabbing": (c_grabbing, "Closed hand"),
    "copy": (c_copy, "Arrow with a plus box"),
    "alias": (c_alias, "Arrow with a link box"),
    "context-menu": (c_context_menu, "Arrow with a menu box"),
    "cell": (c_cell, "Thick plus"),
    "zoom-in": (c_zoom_in, "Magnifier with a plus"),
    "zoom-out": (c_zoom_out, "Magnifier with a minus"),
    "ew-resize": (c_ew_resize, "Left-right arrow"),
    "ns-resize": (c_ns_resize, "Up-down arrow"),
    "nwse-resize": (c_nwse_resize, "Diagonal arrow, top-left to bottom-right"),
    "nesw-resize": (c_nesw_resize, "Diagonal arrow, top-right to bottom-left"),
    "pencil": (c_pencil, "Pencil"),
}


def render(name, variant):
    fn, title = CURSORS[name]
    f = Figure(name, PALETTES[variant], title)
    fn(f)
    return f.svg()


def main(argv):
    check = "--check" in argv
    bad = []
    for variant in PALETTES:
        folder = os.path.join(SRC, variant)
        os.makedirs(folder, exist_ok=True)
        for name in CURSORS:
            text = render(name, variant)
            path = os.path.join(folder, name + ".svg")
            if check:
                try:
                    with open(path, encoding="utf-8") as fh:
                        same = fh.read() == text
                except OSError:
                    same = False
                if not same:
                    bad.append(os.path.relpath(path, HERE))
                continue
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
        for old in sorted(os.listdir(folder)):           # sources of shapes that are gone
            if old.endswith(".svg") and old[:-4] not in CURSORS:
                if check:
                    bad.append(os.path.relpath(os.path.join(folder, old), HERE) + " (not drawn any more)")
                else:
                    os.unlink(os.path.join(folder, old))
    if check:
        for b in bad:
            print("differs from tools/draw.py:", b)
        return 1 if bad else 0
    print("wrote %d sources in %s" % (len(CURSORS) * len(PALETTES), os.path.relpath(SRC, HERE)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
