"""The Uninstall a program icon: a software box with a disc in front of a program window.
Our own drawing (a software box with a disc in front of a program window); no image files.

Every size is drawn on its own pixel grid:
  16, 22, 24, 32, 48   hard pixels from a hand-set table of whole-pixel rectangles (SMALL):
                       1 px outlines, no smoothing, readable on white and on the dark taskbar
  64 and larger        the full drawing (shading, the box's three faces, label, disc sheen)

    image(size) -> QImage (ARGB, transparent background)

`python3 make_icons.py` writes the PNG files and the comparison sheet from this module.
"""

import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (QBrush, QColor, QConicalGradient, QImage, QLinearGradient, QPainter, QPainterPath,
                         QPen, QPolygonF, QRadialGradient)

SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)

# ---- colours
WIN_LINE = "#5d6b7a"
WIN_FILL = "#ffffff"
WIN_TITLE = ("#ffb629", "#f08a00")           # top, bottom of the caption
WIN_TEXT = "#c3ccd6"
WIN_PICK = "#ffe7b8"
BOX_LINE = "#8a4a00"
BOX_FACE = ("#ffc93c", "#f28c0a")            # top, bottom of the front
BOX_EDGE = "#ffe38a"                         # the lit top edge of the front
BOX_SIDE = ("#d9780a", "#a85400")            # top, bottom of the right side
BOX_TOP = "#ffe9a3"
LABEL = "#ffffff"
LABEL_INK = "#e88a00"
DISC_LINE = "#66727f"
DISC = ("#fafbfc", "#b9c2cc")                # lit, shaded
DISC_BAND = ("#fff1cf", "#f3c56e")           # the data band
DISC_HUB = "#eef1f4"
DISC_HOLE_LINE = "#7d8996"

# ---- the small sizes: whole pixels, inclusive rectangles (x0, y0, x1, y1)
#   win    the program window (outline included); title = rows of caption inside the outline
#   box    the front of the box (outline included); side = columns of the right side
#   disc   centre x, centre y, radius (pixel centres are at .5); band / hub / hole = radii,
#          open = radius of the part of the hole that is left open (48 only)
#   lines  rows of "text" in the window (y, x0, x1); label = white label on the box, ink = its line
SMALL = {
    16: dict(win=(4, 0, 15, 10), title=2, lines=[(5, 10, 13)],
             box=(0, 4, 7, 15), side=2, label=(2, 7, 5, 8), ink=None,
             disc=(11.5, 11.5, 4.5), band=3.2, hub=1.6, hole=0.0),
    22: dict(win=(6, 1, 21, 14), title=3, lines=[(7, 14, 19), (9, 14, 18)],
             box=(1, 6, 10, 20), side=2, label=(3, 9, 8, 11), ink=(10, 4, 7),
             disc=(15.5, 15.5, 5.8), band=4.4, hub=1.9, hole=0.9),
    24: dict(win=(6, 1, 23, 15), title=3, lines=[(7, 15, 21), (9, 15, 19)],
             box=(1, 7, 11, 22), side=3, label=(3, 10, 9, 13), ink=(11, 4, 8),
             disc=(17.0, 17.0, 6.5), band=4.9, hub=2.4, hole=1.0),
    32: dict(win=(8, 1, 31, 20), title=4, lines=[(9, 19, 28), (11, 19, 26), (13, 19, 28)],
             box=(1, 9, 14, 30), side=4, label=(3, 13, 12, 17), ink=(15, 5, 10),
             disc=(22.0, 22.0, 8.45), band=6.6, hub=3.3, hole=1.0),
    48: dict(win=(12, 2, 47, 30), title=6, lines=[(13, 28, 43), (16, 28, 40), (19, 28, 43), (22, 28, 38)],
             box=(2, 13, 21, 45), side=6, label=(5, 19, 18, 26), ink=(22, 7, 15),
             disc=(34.0, 34.0, 12.5), band=9.6, hub=4.8, hole=2.4, open=1.5),
}


def _mix(a, b, t):
    a, b = QColor(a), QColor(b)
    t = max(0.0, min(1.0, t))
    return QColor(round(a.red() + (b.red() - a.red()) * t), round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t))


def _blank(size):
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(0)
    return img


def _small(size):
    s = SMALL[size]
    img = _blank(size)

    def put(x, y, c):
        if 0 <= x < size and 0 <= y < size:
            img.setPixelColor(x, y, QColor(c))

    def rect(x0, y0, x1, y1, c):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                put(x, y, c)

    # --- the window, behind
    x0, y0, x1, y1 = s["win"]
    rect(x0, y0, x1, y1, WIN_LINE)
    rect(x0 + 1, y0 + 1, x1 - 1, y1 - 1, WIN_FILL)
    for i in range(s["title"]):
        rect(x0 + 1, y0 + 1 + i, x1 - 1, y0 + 1 + i, _mix(WIN_TITLE[0], WIN_TITLE[1], i / max(1, s["title"] - 1)))
    if size >= 32:                                   # the caption buttons: three light dots
        for k in range(3):
            put(x1 - 2 - 2 * k, y0 + 1 + s["title"] // 2, "#fff0d0")
    for y, a, b in s["lines"]:
        rect(a, y, b, y, WIN_TEXT)

    # --- the box, in front of the window
    x0, y0, x1, y1 = s["box"]
    w = s["side"]
    h = y1 - y0
    rect(x0, y0, x1, y1, BOX_LINE)
    for y in range(y0 + 1, y1):
        rect(x0 + 1, y, x1 - 1, y, _mix(BOX_FACE[0], BOX_FACE[1], (y - y0 - 1) / max(1, h - 2)))
    rect(x0 + 1, y0 + 1, x1 - 1, y0 + 1, BOX_EDGE)
    # the right side: its top is one step lower at every column (the box is turned a little)
    for i in range(1, w + 1):
        x = x1 + i
        drop = (i + 1) // 2 if size >= 32 else 1
        rect(x, y0 + drop, x, y1 - drop, BOX_LINE)
        if i < w:
            for y in range(y0 + drop + 1, y1 - drop):
                put(x, y, _mix(BOX_SIDE[0], BOX_SIDE[1], (y - y0) / max(1, h)))
    lx0, ly0, lx1, ly1 = s["label"]
    rect(lx0, ly0, lx1, ly1, LABEL)
    if s["ink"]:
        y, a, b = s["ink"]
        rect(a, y, b, y, LABEL_INK)
        if size >= 32:
            rect(a, y + 2, b - 2, y + 2, "#f6c065")
    if size >= 24:                                   # two faint lines of small print low on the box
        rect(x0 + 2, y1 - 4, x1 - 3, y1 - 4, "#ffd76a")
        rect(x0 + 2, y1 - 2, x1 - 4, y1 - 2, "#f9b53a")

    # --- the disc, in front of both
    cx, cy, r = s["disc"]
    for y in range(size):
        for x in range(size):
            d = math.hypot(x + 0.5 - cx, y + 0.5 - cy)
            if d > r or d < s.get("open", 0.0):      # outside, or the open hole (what is behind shows)
                continue
            lit = ((x + 0.5 - cx) + (y + 0.5 - cy)) / (2.0 * r) * 0.5 + 0.5      # 0 upper left .. 1 lower right
            if d > r - 1.0:
                c = QColor(DISC_LINE)
            elif d < s["hole"]:
                c = QColor(DISC_HOLE_LINE)
            elif d < s["hub"]:
                c = QColor(DISC_HUB)
            elif d < s["band"]:
                c = _mix(DISC_BAND[0], DISC_BAND[1], lit)
            else:
                c = _mix(DISC[0], DISC[1], lit)
            img.setPixelColor(x, y, c)
    if size >= 22:                                   # one bright glint on the band, upper left
        g = s["band"] * 0.72
        put(int(cx - g * 0.72), int(cy - g * 0.72), "#ffffff")
    return img


def _large(size):
    """The full drawing on a 256 grid, scaled to `size` (64 and up)."""
    img = _blank(size)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(size / 256.0, size / 256.0)
    lw = max(256.0 / size, 2.0)                      # an outline of at least one device pixel

    def pen(c, w=lw):
        q = QPen(QColor(c), w)
        q.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        return q

    def grad(x0, y0, x1, y1, a, b):
        g = QLinearGradient(QPointF(x0, y0), QPointF(x1, y1))
        g.setColorAt(0, QColor(a))
        g.setColorAt(1, QColor(b))
        return QBrush(g)

    def shadow(path, dx=4, dy=6, steps=5, alpha=16):
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(steps, 0, -1):
            p.setBrush(QColor(0, 0, 0, alpha))
            q = QPainterPath(path)
            q.translate(dx * i / steps, dy * i / steps)
            p.drawPath(q)

    # --- the program window, behind (upper right)
    win = QRectF(66, 10, 182, 150)
    wp = QPainterPath()
    wp.addRect(win)
    shadow(wp)
    p.setPen(pen(WIN_LINE))
    p.setBrush(QColor(WIN_FILL))
    p.drawRect(win)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(grad(0, win.top(), 0, win.top() + 30, *WIN_TITLE))
    p.drawRect(QRectF(win.left() + lw / 2, win.top() + lw / 2, win.width() - lw, 30))
    p.setBrush(QColor("#fff3da"))
    for k in range(3):                               # caption buttons
        p.drawRect(QRectF(win.right() - 20 - k * 17, win.top() + 11, 9, 9))
    p.setBrush(QColor("#eef2f6"))                    # a tool strip
    p.drawRect(QRectF(win.left() + lw / 2, win.top() + 30 + lw / 2, win.width() - lw, 14))
    rows = [(58, 96), (74, 80), (90, 100), (106, 70), (122, 88)]
    for i, (y, w) in enumerate(rows):
        if i == 1:                                   # the selected row of the list
            p.setBrush(QColor(WIN_PICK))
            p.drawRect(QRectF(win.left() + 74, win.top() + y - 4, 100, 14))
        p.setBrush(QColor("#7f8c99" if i == 1 else WIN_TEXT))
        p.drawRect(QRectF(win.left() + 80, win.top() + y, w, 6))

    # --- the box (front, left): front face, right side, top face
    fx0, fy0, fx1, fy1 = 12.0, 78.0, 112.0, 244.0     # the front face
    dx, dy = 30.0, -16.0                              # where the back edges are (to the right and up)
    front = QPolygonF([QPointF(fx0, fy0), QPointF(fx1, fy0), QPointF(fx1, fy1), QPointF(fx0, fy1)])
    side = QPolygonF([QPointF(fx1, fy0), QPointF(fx1 + dx, fy0 + dy), QPointF(fx1 + dx, fy1 + dy), QPointF(fx1, fy1)])
    top = QPolygonF([QPointF(fx0, fy0), QPointF(fx0 + dx, fy0 + dy), QPointF(fx1 + dx, fy0 + dy), QPointF(fx1, fy0)])
    whole = QPainterPath()
    whole.addPolygon(QPolygonF([QPointF(fx0, fy0), QPointF(fx0 + dx, fy0 + dy), QPointF(fx1 + dx, fy0 + dy),
                                QPointF(fx1 + dx, fy1 + dy), QPointF(fx1, fy1), QPointF(fx0, fy1)]))
    whole.closeSubpath()
    shadow(whole, 5, 6)
    p.setPen(pen(BOX_LINE))
    p.setBrush(grad(0, fy0, 0, fy1, *BOX_SIDE))
    p.drawPolygon(side)
    p.setBrush(grad(fx0, 0, fx1 + dx, 0, BOX_TOP, "#ffcf5a"))
    p.drawPolygon(top)
    p.setBrush(grad(fx0, fy0, fx1, fy1, *BOX_FACE))
    p.drawPolygon(front)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255, 70))            # the lit upper edge of the front
    p.drawRect(QRectF(fx0 + lw / 2, fy0 + lw / 2, fx1 - fx0 - lw, 5))
    label = QRectF(fx0 + 14, fy0 + 26, fx1 - fx0 - 28, 52)
    p.setBrush(QColor(LABEL))
    p.drawRect(label)
    p.setBrush(QColor(LABEL_INK))                    # the emblem on the label: a plain tile
    p.drawRect(QRectF(label.left() + 8, label.top() + 9, 20, 20))
    p.setBrush(QColor("#ffffff"))
    p.drawRect(QRectF(label.left() + 13, label.top() + 14, 10, 10))
    p.setBrush(QColor(LABEL_INK))
    p.drawRect(QRectF(label.left() + 34, label.top() + 11, 30, 6))
    p.setBrush(QColor("#f6c065"))
    p.drawRect(QRectF(label.left() + 34, label.top() + 22, 22, 5))
    p.drawRect(QRectF(label.left() + 8, label.top() + 37, 52, 5))
    p.setBrush(QColor(255, 255, 255, 110))           # small print low on the front
    for i, w in enumerate((62, 50, 56)):
        p.drawRect(QRectF(fx0 + 14, fy1 - 46 + i * 12, w, 4))

    # --- the disc, in front of both (lower right)
    c = QPointF(176, 176)
    r = 70.0
    dp = QPainterPath()
    dp.addEllipse(c, r, r)
    shadow(dp, 5, 7, 6, 14)
    base = QLinearGradient(QPointF(c.x() - r, c.y() - r), QPointF(c.x() + r, c.y() + r))
    base.setColorAt(0, QColor(DISC[0]))
    base.setColorAt(1, QColor(DISC[1]))
    p.setPen(pen(DISC_LINE))
    p.setBrush(QBrush(base))
    p.drawEllipse(c, r, r)
    band = QConicalGradient(c, 35)                   # the data band with its sheen
    for pos, col in ((0.00, "#fff8e6"), (0.12, "#f6cf85"), (0.25, "#ffe9bd"), (0.38, "#eeb85c"),
                     (0.50, "#fffaf0"), (0.62, "#f6cf85"), (0.75, "#ffebc4"), (0.88, "#eeb85c"), (1.00, "#fff8e6")):
        band.setColorAt(pos, QColor(col))
    p.setPen(pen("#9aa6b2", lw * 0.6))
    p.setBrush(QBrush(band))
    p.drawEllipse(c, r * 0.80, r * 0.80)
    p.setPen(Qt.PenStyle.NoPen)                      # a soft light across the upper left
    glow = QRadialGradient(QPointF(c.x() - r * 0.45, c.y() - r * 0.45), r * 0.9)
    glow.setColorAt(0, QColor(255, 255, 255, 150))
    glow.setColorAt(1, QColor(255, 255, 255, 0))
    p.setBrush(QBrush(glow))
    p.drawEllipse(c, r * 0.80, r * 0.80)
    p.setPen(pen("#9aa6b2", lw * 0.6))
    p.setBrush(QColor(DISC_HUB))
    p.drawEllipse(c, r * 0.36, r * 0.36)
    p.setBrush(QColor("#dfe4e9"))
    p.drawEllipse(c, r * 0.24, r * 0.24)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)     # the hole shows what is behind
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0))
    p.drawEllipse(c, r * 0.13, r * 0.13)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    p.setPen(pen(DISC_HOLE_LINE, lw * 0.7))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(c, r * 0.13, r * 0.13)
    p.end()
    return img


def image(size):
    """The icon at `size` x `size` pixels. Sizes without a pixel table of their own use the next
    table below 64 that fits (scaled without smoothing), or the full drawing."""
    if size in SMALL:
        return _small(size)
    if size >= 56:
        return _large(size)
    base = max(s for s in SMALL if s <= max(size, 16))
    return _small(base).scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)
