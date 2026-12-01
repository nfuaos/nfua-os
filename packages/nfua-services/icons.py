"""Every icon, drawn (no image files), except the app icon: the user's set picture carried in
icons/app (appicon.py, slot services.app). The tree root keeps the drawn two gears. Small glyphs take their colours from look.C (dark / light)."""

import math

import os

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

import appicon
import look


def _img(size):
    im = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    im.fill(Qt.GlobalColor.transparent)
    p = QPainter(im)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    return im, p


def _pen(c, w):
    pen = QPen(QColor(c))
    pen.setWidthF(w)
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
    return pen


def gear_path(cx, cy, r_out, r_in, teeth, r_hole, turn=0.0):
    """A gear outline (teeth as trapezoids) with a round hole."""
    path = QPainterPath()
    n = teeth * 4
    pts = []
    for k in range(n):
        a = turn + 2 * math.pi * k / n
        r = r_out if k % 4 in (1, 2) else r_in
        pts.append(QPointF(cx + math.cos(a) * r, cy + math.sin(a) * r))
    path.addPolygon(QPolygonF(pts + [pts[0]]))
    hole = QPainterPath()
    hole.addEllipse(QPointF(cx, cy), r_hole, r_hole)
    return path.subtracted(hole)


def draw_gear(p, cx, cy, r, fill, edge, teeth=8, turn=0.0, lw=1.0):
    p.setPen(_pen(edge, lw) if edge else Qt.PenStyle.NoPen)
    p.setBrush(QColor(fill))
    p.drawPath(gear_path(cx, cy, r, r * 0.78, teeth, r * 0.36, turn))


def draw_app(p, s):
    """The big grey gear at the top left, the small blue gear at the bottom right."""
    u = s / 32.0
    lw = max(1.0, u * 0.9)
    draw_gear(p, 12.5 * u, 12.5 * u, 11 * u, "#9aa6b2", "#4b5662", 9, 0.12, lw)
    draw_gear(p, 23 * u, 23 * u, 8 * u, "#2f7ed8", "#1b4f8a", 7, 0.3, lw)


def draw_service(p, s, c):
    """The row icon: one gear."""
    u = s / 16.0
    draw_gear(p, 8 * u, 8 * u, 7 * u, c["gear"], c["gear_dark"], 8, 0.1, max(1.0, 0.8 * u))


def draw_glyph(p, name, s, c):
    u = s / 16.0
    if name == "start":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["green"]))
        p.drawPolygon(QPolygonF([QPointF(4 * u, 2.5 * u), QPointF(13 * u, 8 * u), QPointF(4 * u, 13.5 * u)]))
    elif name == "stop":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["glyph"]))
        p.drawRect(QRectF(3.5 * u, 3.5 * u, 9 * u, 9 * u))
    elif name == "pause":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["glyph"]))
        p.drawRect(QRectF(3.5 * u, 3 * u, 3.2 * u, 10 * u))
        p.drawRect(QRectF(9.3 * u, 3 * u, 3.2 * u, 10 * u))
    elif name == "resume":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["glyph"]))
        p.drawRect(QRectF(2.5 * u, 3 * u, 2.6 * u, 10 * u))
        p.setBrush(QColor(c["green"]))
        p.drawPolygon(QPolygonF([QPointF(7 * u, 3 * u), QPointF(14 * u, 8 * u), QPointF(7 * u, 13 * u)]))
    elif name == "restart":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["glyph"]))
        p.drawRect(QRectF(2.5 * u, 3 * u, 3 * u, 10 * u))
        p.setBrush(QColor(c["green"]))
        p.drawPolygon(QPolygonF([QPointF(6.5 * u, 3 * u), QPointF(10 * u, 8 * u), QPointF(6.5 * u, 13 * u)]))
        p.drawPolygon(QPolygonF([QPointF(10 * u, 3 * u), QPointF(13.5 * u, 8 * u), QPointF(10 * u, 13 * u)]))
    elif name == "properties":
        p.setPen(_pen(c["paper_line"], max(1.0, u * 0.8)))
        p.setBrush(QColor(c["paper"]))
        p.drawRect(QRectF(3.5 * u, 1.5 * u, 9 * u, 13 * u))
        p.setPen(_pen(c["blue"], max(1.0, u)))
        for i in range(4):
            p.drawLine(QPointF(5.5 * u, (4.5 + 2.5 * i) * u), QPointF(10.5 * u, (4.5 + 2.5 * i) * u))
    elif name == "refresh":
        p.setPen(_pen(c["green"], max(1.2, 1.6 * u)))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(3 * u, 3 * u, 10 * u, 10 * u), 30 * 16, 290 * 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["green"]))
        p.drawPolygon(QPolygonF([QPointF(10 * u, 1.5 * u), QPointF(14.5 * u, 5 * u), QPointF(9.5 * u, 6.5 * u)]))
    elif name == "help":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["blue"]))
        p.drawEllipse(QPointF(8 * u, 8 * u), 6.5 * u, 6.5 * u)
        p.setPen(QColor("#ffffff"))
        f = p.font()
        f.setPixelSize(max(6, int(10 * u)))
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(0, 0, s, s), Qt.AlignmentFlag.AlignCenter, "?")
    elif name in ("back", "forward"):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["glyph_dim"]))
        if name == "back":
            p.drawPolygon(QPolygonF([QPointF(3 * u, 8 * u), QPointF(9 * u, 3 * u), QPointF(9 * u, 13 * u)]))
            p.drawRect(QRectF(8 * u, 6.5 * u, 5 * u, 3 * u))
        else:
            p.drawPolygon(QPolygonF([QPointF(13 * u, 8 * u), QPointF(7 * u, 3 * u), QPointF(7 * u, 13 * u)]))
            p.drawRect(QRectF(3 * u, 6.5 * u, 5 * u, 3 * u))
    elif name in ("tree", "pane"):
        p.setPen(_pen(c["glyph"], max(1.0, u)))
        p.setBrush(QColor(c["paper"]))
        p.drawRect(QRectF(1.5 * u, 2.5 * u, 13 * u, 11 * u))
        p.setBrush(QColor(c["blue"]))
        if name == "tree":
            p.drawRect(QRectF(1.5 * u, 2.5 * u, 4 * u, 11 * u))
        else:
            p.drawRect(QRectF(10.5 * u, 2.5 * u, 4 * u, 11 * u))
    elif name == "export":
        p.setPen(_pen(c["paper_line"], max(1.0, u * 0.8)))
        p.setBrush(QColor(c["paper"]))
        p.drawRect(QRectF(2.5 * u, 1.5 * u, 9 * u, 12 * u))
        p.setPen(_pen(c["green"], max(1.2, 1.6 * u)))
        p.drawLine(QPointF(8 * u, 12 * u), QPointF(14 * u, 12 * u))
        p.drawLine(QPointF(12 * u, 10 * u), QPointF(14 * u, 12 * u))
        p.drawLine(QPointF(12 * u, 14 * u), QPointF(14 * u, 12 * u))
    elif name == "shield":
        path = QPainterPath()
        path.moveTo(8 * u, 1.5 * u)
        path.lineTo(14 * u, 3.5 * u)
        path.cubicTo(14 * u, 9.5 * u, 11.5 * u, 12.5 * u, 8 * u, 14.5 * u)
        path.cubicTo(4.5 * u, 12.5 * u, 2 * u, 9.5 * u, 2 * u, 3.5 * u)
        path.closeSubpath()
        p.setPen(_pen(c["gear_dark"], max(1.0, 0.8 * u)))
        p.setBrush(QColor(c["shield"]))
        p.drawPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["blue"]))
        p.drawRect(QRectF(8 * u, 3 * u, 4.6 * u, 5.4 * u))
        p.drawRect(QRectF(3.4 * u, 8.4 * u, 4.6 * u, 4.4 * u))
    elif name == "warning":                       # the classic yellow triangle with "!"
        path = QPainterPath()
        path.moveTo(8 * u, 1.2 * u)
        path.lineTo(15.2 * u, 14.2 * u)
        path.lineTo(0.8 * u, 14.2 * u)
        path.closeSubpath()
        p.setPen(_pen("#9a7400", max(1.0, 0.7 * u)))
        p.setBrush(QColor("#ffc83d"))
        p.drawPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#000000"))
        p.drawRect(QRectF(7.2 * u, 5 * u, 1.6 * u, 5 * u))
        p.drawRect(QRectF(7.2 * u, 11.2 * u, 1.6 * u, 1.6 * u))
    elif name == "blocked":                       # the classic red circle with a white cross
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#e81123"))
        p.drawEllipse(QPointF(8 * u, 8 * u), 7 * u, 7 * u)
        p.setPen(_pen("#ffffff", max(1.4, 1.8 * u)))
        p.drawLine(QPointF(5 * u, 5 * u), QPointF(11 * u, 11 * u))
        p.drawLine(QPointF(11 * u, 5 * u), QPointF(5 * u, 11 * u))
    elif name == "user":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["blue"]))
        p.drawEllipse(QPointF(8 * u, 5 * u), 3 * u, 3 * u)
        p.drawRoundedRect(QRectF(2.5 * u, 9 * u, 11 * u, 6 * u), 3 * u, 3 * u)


_SLOTS = []


def slots():
    """The app's icon slots (assets/slots.json), loaded once."""
    if not _SLOTS:
        from nfua_common import assets
        _SLOTS.append(assets.load(os.path.join(os.path.dirname(os.path.realpath(__file__)), "assets", "slots.json")))
    return _SLOTS[0]


def slot_image(name, size, colour=None):
    """QImage of SIZE px when the user assigned a picture to slot services.NAME; None = draw ours."""
    try:
        r = slots().resolve("services." + name, size)
    except (OSError, ValueError, KeyError):
        return None
    if r.kind == "none":
        return None
    from nfua_common.qt import assets as qassets
    pm = qassets.pixmap(r, size, colour)
    return None if pm.isNull() else pm.toImage()


def image(name, size, colours=None):
    if name == "app":                    # slot services.app: the user's set picture (appicon.py)
        return appicon.image(size)
    c = colours or look.C
    own = slot_image(name, size, c.get("glyph") if isinstance(c, dict) else None)
    if own is not None:
        return own
    im, p = _img(size)
    if name == "root":
        draw_app(p, size)
    elif name == "service":
        draw_service(p, size, c)
    elif name == "shell":
        draw_service(p, size, c)
        u = size / 16.0
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(4):                       # this shell's mark: four squares in the accent blue
            p.setBrush(QColor(c["blue"]))
            p.drawRect(QRectF((9 + (i % 2) * 3.5) * u, (9 + (i // 2) * 3.5) * u, 3 * u, 3 * u))
    elif name == "user_services":
        draw_service(p, size, c)
        u = size / 16.0
        p.save()
        p.translate(7 * u, 7 * u)
        p.scale(0.55, 0.55)
        draw_glyph(p, "user", size, c)
        p.restore()
    else:
        draw_glyph(p, name, size, c)
    p.end()
    return im


def icon(name, size, colours=None):
    return QIcon(QPixmap.fromImage(image(name, size, colours)))


def app_icon():
    return appicon.qicon()
