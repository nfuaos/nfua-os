"""Small Device Manager icons, drawn (no image files): one per category plus the toolbar
glyphs, the warning overlay and the app icon. Every drawing is on a 16 x 16 grid scaled to the
asked size, so the same code gives the 16 px tree icons at 100 % and the 32 px ones at 200 %."""

import os

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (QBrush, QColor, QIcon, QImage, QLinearGradient, QPainter, QPainterPath,
                         QPen, QPixmap, QPolygonF)

HERE = os.path.dirname(os.path.realpath(__file__))
_cache = {}

BLUE = "#3a8fd8"
DARKBLUE = "#1f5f9e"
GREY = "#9aa3ad"
DARKGREY = "#5d6670"
LIGHT = "#e9edf1"
SCREEN = "#4aa3e8"
GREEN = "#3fae49"
YELLOW = "#f2c94c"
BLACK = "#1b1b1b"


USB_KEYS = ("usb", "usbdevice", "usbhub", "usbdev")    # drawn in the mode's ink (no plate behind them)


def _mode():
    import look                     # late: look imports this module
    return look.MODE["now"]


def usb_ink():
    """The USB trident's colour for the mode in force (it has no plate of its own behind it)."""
    import look
    return look.C.get("usb_ink") or ("#3a3f45" if _mode() == "light" else "#c5cad1")


def _p(img, size):
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(size / 16.0, size / 16.0)
    return p


def _pen(c, w=1.0):
    pen = QPen(QColor(c), w)
    pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
    return pen


def _rect(p, x, y, w, h, fill, line=None, lw=1.0):
    p.setPen(_pen(line, lw) if line else Qt.PenStyle.NoPen)
    p.setBrush(QColor(fill) if fill else Qt.BrushStyle.NoBrush)
    p.drawRect(QRectF(x, y, w, h))


def _poly(p, pts, fill, line=None, lw=1.0):
    p.setPen(_pen(line, lw) if line else Qt.PenStyle.NoPen)
    p.setBrush(QColor(fill) if fill else Qt.BrushStyle.NoBrush)
    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))


def _monitor(p, x=0.5, y=1.5, w=15, h=10, stand=True):
    _rect(p, x, y, w, h, "#2f3a45", "#202830", 1)
    g = QLinearGradient(0, y, 0, y + h)
    g.setColorAt(0, QColor("#7cc4f5"))
    g.setColorAt(1, QColor("#2c7fc8"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(g))
    p.drawRect(QRectF(x + 1.5, y + 1.5, w - 3, h - 3))
    if stand:
        _rect(p, 6.5, y + h, 3, 2, GREY)
        _rect(p, 4, y + h + 2, 8, 1.2, DARKGREY)


def _chip(p, x, y, w, h, body="#3b3f45", pins="#c9b26b"):
    for i in range(int(w // 2)):
        _rect(p, x + 1 + i * 2, y - 1.2, 1, 1.2, pins)
        _rect(p, x + 1 + i * 2, y + h, 1, 1.2, pins)
    _rect(p, x, y, w, h, body, "#1e2124", 0.8)


def _board(p, x, y, w, h, color=GREEN):
    _rect(p, x, y, w, h, color, "#1f6a27", 0.8)
    for i in range(int(w // 3)):
        _rect(p, x + 1 + i * 3, y + h, 1.6, 1.4, "#d2b448")


def draw(key, p):
    if key in ("computer", "devmgr_v1"):
        _monitor(p)
        if key == "devmgr_v1":            # the first app icon (2026-11-15), kept for the sheet
            # a small grey gear-like chip in front: the Device Manager mark
            _chip(p, 8.5, 9, 6.5, 5, "#d6d9dd")
            _rect(p, 10.5, 10.5, 2.5, 2, BLUE)
    elif key == "audioendpoint":
        _poly(p, [(2, 6), (5, 6), (9, 2.5), (9, 13.5), (5, 10), (2, 10)], "#cfd5db", DARKGREY, 0.8)
        p.setPen(_pen(BLUE, 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(7, 4.5, 6, 7), -60 * 16, 120 * 16)
        p.drawArc(QRectF(7, 2, 9, 12), -55 * 16, 110 * 16)
    elif key == "battery":
        _rect(p, 1.5, 4.5, 12, 7, "#2b2f33", LIGHT, 1)
        _rect(p, 13.5, 6.5, 1.5, 3, LIGHT)
        _rect(p, 3, 6, 7, 4, GREEN)
    elif key == "bluetooth":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#2a6fd1"))
        p.drawRoundedRect(QRectF(3, 0.5, 10, 15), 5, 5)
        p.setPen(_pen("#ffffff", 1.2))
        p.drawPolyline(QPolygonF([QPointF(5, 5), QPointF(10.5, 10.5), QPointF(8, 13), QPointF(8, 3),
                                  QPointF(10.5, 5.5), QPointF(5, 11)]))
    elif key == "camera":
        _rect(p, 1, 5, 11, 8, "#4a5058", "#24282c", 0.8)
        _poly(p, [(12, 7), (15.5, 5), (15.5, 13), (12, 11)], "#4a5058", "#24282c", 0.8)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(SCREEN))
        p.drawEllipse(QRectF(4, 6.5, 5, 5))
    elif key == "cdrom":
        _rect(p, 0.5, 4, 15, 8, "#c9ced4", DARKGREY, 0.8)
        _rect(p, 2, 6.5, 12, 1.2, "#2b2f33")
        _rect(p, 11.5, 9.5, 2.5, 1, GREEN)
    elif key in ("disk",):
        _rect(p, 1, 3.5, 14, 9, "#c7ccd2", "#5b636b", 0.8)
        _rect(p, 1, 9.5, 14, 3, "#9aa2ab", "#5b636b", 0.8)
        _rect(p, 11.5, 10.4, 2, 1.2, GREEN)
        _rect(p, 3, 5, 6, 1, "#7b838c")
    elif key == "display":
        _board(p, 0.5, 4, 15, 7.5)
        _rect(p, 2, 5.5, 6, 4.5, "#2d3136")
        _rect(p, 10, 5.5, 4, 2, BLUE)
        _rect(p, 0, 3, 1.4, 10, GREY)
    elif key == "firmware":
        _chip(p, 3, 4, 10, 8, "#2f3540")
        _rect(p, 5, 6, 6, 4, "#5aa0e0")
    elif key in ("hid",):
        p.setPen(_pen("#2b2f33", 0.8))
        p.setBrush(QColor("#d4d8dd"))
        p.drawRoundedRect(QRectF(1, 5, 14, 7.5), 3.5, 3.5)
        _rect(p, 3, 7.5, 2.5, 1, DARKGREY)
        _rect(p, 3.75, 6.75, 1, 2.5, DARKGREY)
        p.setBrush(QColor(BLUE))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(10, 6.5, 2, 2))
        p.drawEllipse(QRectF(11.5, 8.5, 2, 2))
    elif key == "keyboard":
        _rect(p, 0.5, 4.5, 15, 8, "#d4d8dd", "#4b525a", 0.8)
        for row in range(3):
            for col in range(6):
                _rect(p, 1.8 + col * 2.2, 6 + row * 2, 1.4, 1.2, "#5f6770")
        _rect(p, 4, 11, 8, 0.9, "#5f6770")
    elif key == "mouse":
        p.setPen(_pen("#3b4148", 0.8))
        p.setBrush(QColor("#d9dde2"))
        p.drawRoundedRect(QRectF(4, 2, 8, 12.5), 4, 4)
        p.drawLine(QPointF(8, 2), QPointF(8, 7))
        p.drawLine(QPointF(4, 7), QPointF(12, 7))
        p.setPen(_pen(DARKGREY, 0.8))
        p.drawLine(QPointF(8, 0), QPointF(8, 2))
    elif key == "monitor":
        _monitor(p)
    elif key == "net":
        _monitor(p, 0.5, 0.5, 11, 8, False)
        _rect(p, 4.5, 8.5, 3, 1.5, GREY)
        p.setPen(_pen("#d0d6dc", 1))
        p.drawLine(QPointF(6, 10), QPointF(6, 13.5))
        p.drawLine(QPointF(1, 13.5), QPointF(15, 13.5))
        _rect(p, 12.5, 12, 3, 3, "#2f6fd0")
    elif key == "other":
        _rect(p, 2, 1.5, 12, 13, "#d7dbe0", "#59616a", 0.8)
        p.setPen(_pen("#3a3f45", 1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath()
        path.moveTo(5.5, 6)
        path.cubicTo(5.5, 2.5, 10.5, 2.5, 10.5, 6)
        path.cubicTo(10.5, 8, 8, 8, 8, 10)
        p.drawPath(path)
        _rect(p, 7.2, 11.2, 1.6, 1.6, "#3a3f45")
    elif key == "ports":
        _poly(p, [(1, 4), (15, 4), (13, 12), (3, 12)], "#c9ced4", "#4f565e", 0.8)
        for i in range(5):
            _rect(p, 3.2 + i * 2.1, 6, 1.1, 1.1, "#2f3337")
        for i in range(4):
            _rect(p, 4.2 + i * 2.1, 8.8, 1.1, 1.1, "#2f3337")
    elif key == "printqueue":
        _rect(p, 4, 1.5, 8, 5, "#ffffff", DARKGREY, 0.8)
        _rect(p, 1, 6, 14, 6, "#9aa2ab", "#4f565e", 0.8)
        _rect(p, 4, 10, 8, 4.5, "#ffffff", DARKGREY, 0.8)
        _rect(p, 12, 7.5, 1.5, 1, GREEN)
    elif key == "processor":
        _chip(p, 2.5, 2.5, 11, 11, "#3a3f45")
        _rect(p, 5, 5, 6, 6, "#9da6b0")
    elif key == "security":
        _poly(p, [(8, 0.5), (14.5, 3), (14, 9), (8, 15.5), (2, 9), (1.5, 3)], "#3b78c4", "#1e4c85", 0.8)
        _rect(p, 5.5, 7.5, 5, 4, "#f2c94c")
        p.setPen(_pen("#f2c94c", 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(6.2, 4.5, 3.6, 5), 0, 180 * 16)
    elif key == "softwaredevice":
        _rect(p, 1.5, 2, 13, 12, "#e9edf1", "#59616a", 0.8)
        _rect(p, 1.5, 2, 13, 3, BLUE)
        p.setPen(_pen("#2f6fd0", 1.2))
        p.drawPolyline(QPolygonF([QPointF(5.5, 7.5), QPointF(3.5, 9.5), QPointF(5.5, 11.5)]))
        p.drawPolyline(QPolygonF([QPointF(10.5, 7.5), QPointF(12.5, 9.5), QPointF(10.5, 11.5)]))
    elif key == "media":
        _rect(p, 0.5, 5, 9, 9, "#3a3f45", "#1f2226", 0.8)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#9da6b0"))
        p.drawEllipse(QRectF(2, 7, 6, 6))
        p.setBrush(QColor("#2f3337"))
        p.drawEllipse(QRectF(4, 9, 2, 2))
        p.setPen(_pen(BLUE, 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(13, 1.5), QPointF(13, 10))
        p.drawLine(QPointF(13, 1.5), QPointF(15.5, 3))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(BLUE))
        p.drawEllipse(QRectF(10.5, 9, 3, 2.5))
    elif key == "scsiadapter":
        _board(p, 0.5, 5, 15, 6, "#2e7d4f")
        _rect(p, 2, 6.5, 4, 3, "#2d3136")
        _rect(p, 7.5, 6.5, 6, 1.4, "#c9ced4")
        _rect(p, 7.5, 8.5, 6, 1.4, "#c9ced4")
    elif key == "hdc":
        _board(p, 0.5, 5, 15, 6, "#2e7d4f")
        _rect(p, 2, 6.5, 12, 1.6, "#1d1f22")
        _rect(p, 2.5, 8.8, 4, 1.2, "#c9ced4")
    elif key == "system":
        _rect(p, 1.5, 0.5, 13, 15, "#c7ccd2", "#4f565e", 0.8)
        _rect(p, 3, 2, 10, 4, "#2e3338")
        _rect(p, 3, 7, 10, 1, "#7d858e")
        _rect(p, 3, 9, 10, 1, "#7d858e")
        _rect(p, 10.5, 12, 2, 1.5, GREEN)
    elif key in USB_KEYS:
        ink = usb_ink()             # a bare line glyph: dark on the light tree, light on the dark one (X4)
        p.setPen(_pen(ink, 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(8, 2.5), QPointF(8, 14))
        p.drawPolyline(QPolygonF([QPointF(8, 11), QPointF(4, 8.5), QPointF(4, 6.5)]))
        p.drawPolyline(QPolygonF([QPointF(8, 9.5), QPointF(12, 7), QPointF(12, 5.5)]))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(ink))
        _poly(p, [(8, 0.5), (10, 3), (6, 3)], ink)
        p.drawEllipse(QRectF(2.6, 5, 2.8, 2.8))
        _rect(p, 10.8, 3.8, 2.4, 2.4, ink)
        p.drawEllipse(QRectF(6.5, 13, 3, 3))
        if key in ("usb",):
            pass
        if key == "usbhub":
            _rect(p, 0.5, 13, 4.5, 2.5, BLUE)
    elif key == "1394":
        _rect(p, 1, 4, 14, 8, "#c9ced4", DARKGREY, 0.8)
        _rect(p, 4, 6.5, 8, 3, "#2d3136")
    else:
        _rect(p, 2, 2, 12, 12, "#c9ced4", DARKGREY, 0.8)


# ------------------------------------------------------------------ icon slots
# Every picture has a slot in assets/slots.json (devmgr.app, devmgr.device.<key>, devmgr.tool.<key>,
# devmgr.mark.<warning|disabled>, devmgr.tree-<open|closed>). A slot the user assigned a picture to
# is drawn from it; every other slot is drawn by the code below.
_SLOTS = []


def slots():
    if not _SLOTS:
        from nfua_common import assets
        _SLOTS.append(assets.load(os.path.join(HERE, "assets", "slots.json")))
    return _SLOTS[0]


def slot_image(sid, size, colour=None):
    """QImage of SIZE px for a slot the user assigned a picture to; None = draw our own."""
    try:
        r = slots().resolve(sid, size)
    except (OSError, ValueError, KeyError):
        return None
    if r.kind == "none":
        return None
    from nfua_common.qt import assets as qassets
    pm = qassets.pixmap(r, size, colour)
    return None if pm.isNull() else pm.toImage()


def _paint_over(img, own):
    p = QPainter(img)
    p.drawImage(0, 0, own)
    p.end()
    return img


def image(key, size):
    own = slot_image("devmgr.app" if key == "devmgr" else "devmgr.device." + key, size)
    if own is not None:
        return own.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    if key == "devmgr":                   # the app icon: own pixel grids per size (appicon.py)
        import appicon
        return appicon.image(size)
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = _p(img, size)
    draw(key, p)
    p.end()
    return img


def warning_overlay(img, size):
    """The yellow triangle with '!' in the lower left corner."""
    own = slot_image("devmgr.mark.warning", size)
    if own is not None:
        return _paint_over(img, own)
    p = _p(img, size)
    _poly(p, [(0.3, 15.7), (4.6, 7.8), (8.9, 15.7)], YELLOW, BLACK, 0.7)
    _rect(p, 4.1, 10.3, 1, 3, BLACK)
    _rect(p, 4.1, 14, 1, 1, BLACK)
    p.end()
    return img


def disabled_overlay(img, size):
    """The disabled mark: a white down arrow in a dark circle, lower right."""
    own = slot_image("devmgr.mark.disabled", size)
    if own is not None:
        return _paint_over(img, own)
    p = _p(img, size)
    p.setPen(QPen(QColor(BLACK), 0.6))
    p.setBrush(QColor("#3c3c3c"))
    p.drawEllipse(QPointF(11.6, 11.6), 4.1, 4.1)
    _poly(p, [(9.3, 10.6), (13.9, 10.6), (11.6, 14.1)], "#ffffff", "#ffffff", 0.3)
    _rect(p, 10.9, 8.6, 1.4, 2.2, "#ffffff")
    p.end()
    return img


def mark(dev):
    """The overlay a device gets: "disabled" (Code 22), True (any other problem) or False."""
    if dev.problem:
        return "disabled" if dev.problem[0] == 22 else True
    return False


def faded(img):
    out = QImage(img)
    p = QPainter(out)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    p.fillRect(out.rect(), QColor(0, 0, 0, 110))
    p.end()
    return out


def icon(key, size, warn=False, ghost=False):
    k = (key, size, warn, ghost, _mode() if key in USB_KEYS else None)
    ic = _cache.get(k)
    if ic is None:
        img = image(key, size)
        if warn == "disabled":
            disabled_overlay(img, size)
        elif warn:
            warning_overlay(img, size)
        if ghost:
            img = faded(img)
        ic = QIcon(QPixmap.fromImage(img))
        _cache[k] = ic
    return ic


# ------------------------------------------------------------------ toolbar glyphs
def glyph(key, size, enabled=True):
    import look
    k = ("g", key, size, enabled, look.MODE["now"])
    ic = _cache.get(k)
    if ic is not None:
        return ic
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = _p(img, size)
    c = look.C
    on = enabled
    col = c["glyph"] if on else c["glyph_off"]
    blue = c["glyph_blue"] if on else c["glyph_blue_off"]
    own = slot_image("devmgr.tool." + key, size, col)
    if own is not None:
        p.end()
        img = own.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        if not on:
            img = faded(img)
        ic = QIcon(QPixmap.fromImage(img))
        _cache[k] = ic
        return ic
    if key in ("back", "forward"):
        pts = [(13, 7), (6, 7), (8.5, 4.2), (7.2, 3), (2.5, 8), (7.2, 13), (8.5, 11.8), (6, 9), (13, 9)]
        if key == "forward":
            pts = [(16 - x, y) for x, y in pts]
        _poly(p, pts, blue)
    elif key == "properties":
        _rect(p, 2, 1.5, 12, 13, c["glyph_paper"] if on else c["glyph_paper_off"], col, 1)
        for i, w in enumerate((8, 6, 8, 5)):
            _rect(p, 4, 4 + i * 2.5, w, 1.1, col)
    elif key == "help":
        p.setPen(_pen(blue, 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(1.5, 1.5, 13, 13))
        path = QPainterPath()
        path.moveTo(5.8, 6.2)
        path.cubicTo(5.8, 3.6, 10.2, 3.6, 10.2, 6.2)
        path.cubicTo(10.2, 7.8, 8, 7.8, 8, 9.6)
        p.drawPath(path)
        _rect(p, 7.4, 10.8, 1.3, 1.3, blue)
    elif key == "scan":
        _monitor(p, 0.5, 1, 11, 8, False)
        _rect(p, 4.5, 9, 3, 1.5, GREY)
        p.setPen(_pen(blue, 1.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(8.5, 7.5, 5, 5))
        p.drawLine(QPointF(12.7, 11.7), QPointF(15.3, 14.3))
    elif key == "update":
        _rect(p, 1.5, 5, 9, 9, c["glyph_box"], col, 0.8)
        _poly(p, [(12, 1), (15.5, 5), (13, 5), (13, 9), (11, 9), (11, 5), (8.5, 5)], c["glyph_green"] if on else c["glyph_blue_off"])
    elif key == "disable":
        _rect(p, 1.5, 3, 10, 9, c["glyph_box"], col, 0.8)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["glyph_grey"] if on else c["glyph_grey_off"]))
        p.drawEllipse(QRectF(8, 8, 7.5, 7.5))
        p.setPen(_pen(c["glyph_mark"], 1.4))
        p.drawLine(QPointF(10, 10), QPointF(13.5, 13.5))
    elif key == "enable":
        _rect(p, 1.5, 3, 10, 9, c["glyph_box"], col, 0.8)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["glyph_green"] if on else c["glyph_grey_off"]))
        p.drawEllipse(QRectF(8, 8, 7.5, 7.5))
        _poly(p, [(9.6, 12.6), (11.75, 9.6), (13.9, 12.6)], c["glyph_mark"], c["glyph_mark"], 0.3)
        _rect(p, 11.1, 12.4, 1.3, 1.9, c["glyph_mark"])
    elif key == "uninstall":
        _rect(p, 1.5, 3, 10, 9, c["glyph_box"], col, 0.8)
        p.setPen(_pen(c["glyph_red"] if on else c["glyph_blue_off"], 1.8))
        p.drawLine(QPointF(9, 9), QPointF(15, 15))
        p.drawLine(QPointF(15, 9), QPointF(9, 15))
    elif key == "console":
        _rect(p, 1, 2, 14, 12, c["glyph_paper"], col, 0.8)
        _rect(p, 1, 2, 5, 12, c["glyph_box"], col, 0.8)
    p.end()
    ic = QIcon(QPixmap.fromImage(img))
    _cache[k] = ic
    return ic


def chevron_png(path, size, open_, color="#b8b8b8"):
    """The tree arrow (> closed, v open) as a PNG file for the style sheet."""
    own = slot_image("devmgr.tree-open" if open_ else "devmgr.tree-closed", size, color)
    if own is not None:
        own.save(path)
        return path
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = _p(img, size)
    p.translate(8, 8)
    if open_:
        p.rotate(45)
        p.setPen(_pen("#e0e0e0", 1.0))
        # the open arrow is a filled small triangle pointing down-right
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF([QPointF(-0.5, -3.5), QPointF(-0.5, 2.8), QPointF(-6.8, 2.8)]).translated(2.6, 0.4))
    else:
        pen = _pen(color, 1.0)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPolygon(QPolygonF([QPointF(-2, -4), QPointF(2, 0), QPointF(-2, 4)]))
    p.end()
    img.save(path)
    return path
