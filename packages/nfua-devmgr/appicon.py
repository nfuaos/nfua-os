"""The Device Manager app icon: a computer
monitor (silver bezel, blue screen with a light reflection, stand) with a grey device
(printer-like box: paper slot, green light) standing in front of it at the lower right.

Own drawing. Every size is drawn on its own pixel grid:
  16, 22, 24, 32, 48: hard pixels only (no antialiasing, every rectangle on whole pixels,
                      1 px outlines), so nothing is a blurred scale-down;
  64, 96, 128, 256:   the full drawing (rounded corners, gradients, shading, highlights).
`python3 tools/make_icon.py` writes the PNGs and the comparison sheet.
"""

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPen

SMALL = (16, 22, 24, 32, 48)
LARGE = (64, 96, 128, 256)
OUTLINE = "#3b4148"            # the dark rim that keeps the silhouette on white and on black
BEZEL_HI, BEZEL_LO = "#e8eaed", "#aeb3b9"
SCREEN_TOP, SCREEN_BOTTOM = "#5fb2f2", "#1764b8"
STAND = "#8d939a"
BOX_HI, BOX_LO = "#f2f3f4", "#c3c7cc"
SLOT = "#2d3237"
LED = "#2fc24a"

# Per small size, hand-placed whole-pixel boxes: (x, y, w, h).
#   mon = monitor outer box (outline included), scr = screen inside it,
#   neck / base = stand, box = the device in front, slot = its paper slot,
#   led = the light (w=h), glare = the reflection band on the screen (x, y, w, h)
PIXELS = {
    16: dict(mon=(0, 1, 13, 10), scr=(2, 3, 9, 6), neck=(5, 11, 3, 1), base=(3, 12, 7, 2),
             box=(8, 9, 8, 6), slot=(9, 11, 6, 1), led=(13, 13, 1, 1), glare=(2, 3, 4, 1)),
    22: dict(mon=(0, 1, 18, 14), scr=(2, 3, 14, 10), neck=(7, 15, 4, 2), base=(4, 17, 10, 2),
             box=(11, 12, 11, 9), slot=(13, 15, 7, 1), led=(18, 18, 2, 1), glare=(2, 3, 6, 2)),
    24: dict(mon=(0, 1, 20, 15), scr=(2, 3, 16, 11), neck=(8, 16, 4, 2), base=(5, 18, 10, 2),
             box=(12, 13, 12, 10), slot=(14, 16, 8, 1), led=(20, 20, 2, 1), glare=(2, 3, 7, 2)),
    32: dict(mon=(0, 2, 26, 20), scr=(3, 5, 20, 14), neck=(10, 22, 6, 2), base=(6, 24, 14, 3),
             box=(15, 17, 17, 13), slot=(18, 21, 11, 2), led=(27, 26, 2, 2), glare=(3, 5, 9, 3)),
    48: dict(mon=(0, 3, 39, 30), scr=(4, 7, 31, 21), neck=(16, 33, 7, 3), base=(9, 36, 21, 4),
             box=(23, 26, 25, 19), slot=(27, 31, 17, 2), led=(41, 39, 3, 2), glare=(4, 7, 14, 4)),
}


def _px(p, r, colour):
    x, y, w, h = r
    p.fillRect(QRect(x, y, w, h), QColor(colour))


def _outline(p, r, colour=OUTLINE):
    """A 1 px frame drawn INSIDE the box (whole pixels)."""
    x, y, w, h = r
    c = QColor(colour)
    p.fillRect(QRect(x, y, w, 1), c)
    p.fillRect(QRect(x, y + h - 1, w, 1), c)
    p.fillRect(QRect(x, y, 1, h), c)
    p.fillRect(QRect(x + w - 1, y, 1, h), c)


def _small(size):
    g = PIXELS[size]
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    # stand (behind the monitor's lower edge)
    _px(p, g["neck"], STAND)
    _outline(p, g["base"])
    bx, by, bw, bh = g["base"]
    _px(p, (bx + 1, by + 1, bw - 2, max(0, bh - 2)), STAND)
    nx, ny, nw, nh = g["neck"]
    p.fillRect(QRect(nx, ny, 1, nh), QColor(OUTLINE))
    p.fillRect(QRect(nx + nw - 1, ny, 1, nh), QColor(OUTLINE))
    # monitor: outline, bezel (light top half, darker bottom), screen
    mx, my, mw, mh = g["mon"]
    _px(p, (mx + 1, my + 1, mw - 2, mh - 2), BEZEL_HI)
    _px(p, (mx + 1, my + mh // 2, mw - 2, mh - mh // 2 - 1), BEZEL_LO)
    _outline(p, g["mon"])
    sx, sy, sw, sh = g["scr"]
    for i in range(sh):                                   # a stepped (not smoothed) gradient
        t = i / max(1, sh - 1)
        c = QColor(SCREEN_TOP)
        c2 = QColor(SCREEN_BOTTOM)
        col = QColor(int(c.red() + (c2.red() - c.red()) * t), int(c.green() + (c2.green() - c.green()) * t),
                     int(c.blue() + (c2.blue() - c.blue()) * t))
        p.fillRect(QRect(sx, sy + i, sw, 1), col)
    _px(p, g["glare"], "#a9dbff")
    # the device in front: outline, light top, darker body, slot, light
    x, y, w, h = g["box"]
    _px(p, (x + 1, y + 1, w - 2, h - 2), BOX_LO)
    _px(p, (x + 1, y + 1, w - 2, max(1, (h - 2) // 3)), BOX_HI)
    _outline(p, g["box"])
    _px(p, g["slot"], SLOT)
    _px(p, g["led"], LED)
    p.end()
    return img


def _large(size):
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    u = size / 64.0
    pen = QPen(QColor(OUTLINE), max(1.0, 1.2 * u))
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)

    def grad(y0, y1, c0, c1):
        g = QLinearGradient(0, y0, 0, y1)
        g.setColorAt(0, QColor(c0))
        g.setColorAt(1, QColor(c1))
        return g

    # stand
    p.setPen(pen)
    p.setBrush(grad(42 * u, 52 * u, "#a7adb3", "#6f757c"))
    p.drawRect(QRectF(21 * u, 41 * u, 10 * u, 7 * u))
    p.setBrush(grad(47 * u, 53 * u, "#c4c8cd", "#7c8289"))
    p.drawRoundedRect(QRectF(12 * u, 47.5 * u, 28 * u, 5.5 * u), 2 * u, 2 * u)
    # monitor
    p.setBrush(grad(4 * u, 43 * u, BEZEL_HI, BEZEL_LO))
    p.drawRoundedRect(QRectF(1 * u, 4 * u, 50 * u, 38 * u), 3 * u, 3 * u)
    p.setPen(QPen(QColor("#5c636b"), max(1.0, 0.8 * u)))
    p.setBrush(grad(8 * u, 36 * u, SCREEN_TOP, SCREEN_BOTTOM))
    scr = QRectF(5 * u, 8 * u, 42 * u, 29 * u)
    p.drawRect(scr)
    # reflection: a light diagonal sheen over the upper left of the screen
    p.setPen(Qt.PenStyle.NoPen)
    sheen = QLinearGradient(scr.topLeft(), QPointF(scr.left() + 26 * u, scr.top() + 22 * u))
    sheen.setColorAt(0, QColor(255, 255, 255, 120))
    sheen.setColorAt(1, QColor(255, 255, 255, 0))
    p.setBrush(sheen)
    from PyQt6.QtGui import QPolygonF
    p.drawPolygon(QPolygonF([scr.topLeft(), QPointF(scr.left() + 30 * u, scr.top()),
                             QPointF(scr.left(), scr.top() + 20 * u)]))
    # power light on the bezel
    p.setBrush(QColor(LED))
    p.drawEllipse(QRectF(44 * u, 38.6 * u, 2 * u, 2 * u))
    # the device in front (printer-like box), with its shadow on the monitor
    p.setBrush(QColor(0, 0, 0, 60))
    p.drawRoundedRect(QRectF(31 * u, 37 * u, 33 * u, 25 * u), 3 * u, 3 * u)
    p.setPen(pen)
    p.setBrush(grad(35 * u, 63 * u, BOX_HI, BOX_LO))
    p.drawRoundedRect(QRectF(29 * u, 35 * u, 34 * u, 27 * u), 3 * u, 3 * u)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(grad(35 * u, 44 * u, "#ffffff", "#dfe2e5"))
    p.drawRoundedRect(QRectF(30 * u, 36 * u, 32 * u, 8 * u), 2.4 * u, 2.4 * u)
    p.setBrush(QColor(SLOT))
    p.drawRoundedRect(QRectF(34 * u, 45.5 * u, 24 * u, 3 * u), 1 * u, 1 * u)
    p.setBrush(QColor("#ffffff"))
    p.drawRect(QRectF(37 * u, 46.6 * u, 18 * u, 1 * u))             # a sheet in the slot
    p.setBrush(QColor("#9aa0a6"))
    for i in range(3):
        p.drawRect(QRectF(34 * u + i * 3 * u, 55 * u, 2 * u, 1.2 * u))   # buttons
    p.setBrush(QColor(LED))
    p.drawEllipse(QRectF(55 * u, 54.4 * u, 3 * u, 2.4 * u))
    p.end()
    return img


def image(size):
    """The icon at `size` px: the hand-placed pixel grid for 16-48, the full drawing above.
    Sizes in between use the nearest drawn size at or below (exact for every installed size)."""
    if size in PIXELS:
        return _small(size)
    if size >= 64:
        return _large(size)
    best = max([s for s in SMALL if s <= size] or [16])
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = QPainter(img)
    off = (size - best) // 2
    p.drawImage(off, off, _small(best))
    p.end()
    return img
