"""Every icon, drawn (no image files), except the app icon: the user's set picture carried in
icons/app (appicon.py, slot tasksched.app); the tree root keeps the drawn clock and calendar page.
Small glyphs take their colours from look.C (dark / light)."""

import os

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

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


def draw_app(p, s):
    """Calendar page (blue top bar, rings, grid) with a clock at the bottom right."""
    u = s / 32.0
    # calendar
    cal = QRectF(2 * u, 4 * u, 22 * u, 22 * u)
    p.setPen(_pen("#5a6b7d", max(1.0, u)))
    p.setBrush(QColor("#ffffff"))
    p.drawRect(cal)
    p.fillRect(QRectF(cal.left(), cal.top(), cal.width(), 6 * u), QColor("#1f6fc5"))
    if s >= 20:
        p.setPen(_pen("#9aa7b4", max(1.0, u * 0.9)))
        for i in range(1, 4):
            x = cal.left() + i * cal.width() / 4
            p.drawLine(QPointF(x, cal.top() + 6 * u), QPointF(x, cal.bottom()))
        for j in range(1, 3):
            y = cal.top() + 6 * u + j * (cal.height() - 6 * u) / 3
            p.drawLine(QPointF(cal.left(), y), QPointF(cal.right(), y))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#3b4a5a"))
    for x in (7, 19):
        p.drawRoundedRect(QRectF((x - 1) * u, 2 * u, 2.2 * u, 5 * u), u, u)
    # clock
    c = QPointF(22 * u, 22 * u)
    r = 9 * u
    p.setPen(_pen("#2d5f8f", max(1.0, 1.4 * u)))
    p.setBrush(QColor("#f4f8fc"))
    p.drawEllipse(c, r, r)
    if s >= 24:
        p.setPen(_pen("#2d5f8f", max(1.0, u)))
        for k in range(12):
            import math
            a = k * math.pi / 6
            p.drawLine(QPointF(c.x() + math.cos(a) * r * 0.78, c.y() + math.sin(a) * r * 0.78),
                       QPointF(c.x() + math.cos(a) * r * 0.92, c.y() + math.sin(a) * r * 0.92))
    hand = _pen("#1b2733", max(1.0, 1.6 * u))
    hand.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(hand)
    p.drawLine(c, QPointF(c.x(), c.y() - r * 0.62))
    p.drawLine(c, QPointF(c.x() + r * 0.5, c.y() + r * 0.1))


def draw_folder(p, s, c):
    u = s / 16.0
    p.setPen(_pen(c["folder_dark"], max(1.0, u * 0.8)))
    p.setBrush(QColor(c["folder"]))
    path = QPainterPath()
    path.moveTo(1.5 * u, 3.5 * u)
    path.lineTo(6 * u, 3.5 * u)
    path.lineTo(7.5 * u, 5 * u)
    path.lineTo(14.5 * u, 5 * u)
    path.lineTo(14.5 * u, 13.5 * u)
    path.lineTo(1.5 * u, 13.5 * u)
    path.closeSubpath()
    p.drawPath(path)


def draw_clock(p, s, c, x=0.0, y=0.0, size=None):
    import math
    size = size or s
    u = size / 16.0
    cc = QPointF(x + 8 * u, y + 8 * u)
    r = 6.5 * u
    p.setPen(_pen(c["blue"], max(1.0, 1.2 * u)))
    p.setBrush(QColor(c["paper"]))
    p.drawEllipse(cc, r, r)
    p.setPen(_pen(c["glyph"], max(1.0, 1.2 * u)))
    p.drawLine(cc, QPointF(cc.x(), cc.y() - r * 0.65))
    p.drawLine(cc, QPointF(cc.x() + r * 0.5, cc.y()))


def draw_task(p, s, c):
    """A page with a small clock: one task."""
    u = s / 16.0
    p.setPen(_pen(c["paper_line"], max(1.0, u * 0.8)))
    p.setBrush(QColor(c["paper"]))
    p.drawRect(QRectF(2.5 * u, 1.5 * u, 9 * u, 12 * u))
    p.setPen(_pen(c["glyph_dim"], max(1.0, u * 0.7)))
    for i in range(3):
        p.drawLine(QPointF(4.5 * u, (4.5 + 2.5 * i) * u), QPointF(9.5 * u, (4.5 + 2.5 * i) * u))
    draw_clock(p, s, c, 6 * u, 6 * u, 10 * u)


def draw_glyph(p, name, s, c):
    u = s / 16.0
    if name == "run":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["green"]))
        p.drawPolygon(QPolygonF([QPointF(4 * u, 2.5 * u), QPointF(13 * u, 8 * u), QPointF(4 * u, 13.5 * u)]))
    elif name == "end":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["red"]))
        p.drawRect(QRectF(3.5 * u, 3.5 * u, 9 * u, 9 * u))
    elif name in ("disable", "enable"):
        p.setPen(_pen(c["glyph"], max(1.0, u)))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(2.5 * u, 2.5 * u, 11 * u, 11 * u))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["red"] if name == "disable" else c["green"]))
        if name == "disable":
            p.drawRect(QRectF(5 * u, 7 * u, 6 * u, 2 * u))
        else:
            p.drawRect(QRectF(5 * u, 7 * u, 6 * u, 2 * u))
            p.drawRect(QRectF(7 * u, 5 * u, 2 * u, 6 * u))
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
    elif name == "change":                        # a pencil
        p.setPen(_pen(c["glyph"], max(1.0, 0.8 * u)))
        p.setBrush(QColor("#ffc83d"))
        p.drawPolygon(QPolygonF([QPointF(3 * u, 13 * u), QPointF(4 * u, 10 * u), QPointF(11 * u, 3 * u),
                                 QPointF(13 * u, 5 * u), QPointF(6 * u, 12 * u)]))
    elif name == "delete":
        pen = _pen(c["red"], max(1.5, 2 * u))
        p.setPen(pen)
        p.drawLine(QPointF(4 * u, 4 * u), QPointF(12 * u, 12 * u))
        p.drawLine(QPointF(12 * u, 4 * u), QPointF(4 * u, 12 * u))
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
    elif name in ("create", "basic"):
        draw_task(p, s, c)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#f2c94c"))
        star = QPolygonF()
        import math
        cx, cy, r1, r2 = 3.5 * u, 3.5 * u, 3.5 * u, 1.5 * u
        for k in range(10):
            a = -math.pi / 2 + k * math.pi / 5
            r = r1 if k % 2 == 0 else r2
            star.append(QPointF(cx + math.cos(a) * r, cy + math.sin(a) * r))
        p.drawPolygon(star)
    elif name == "export":
        draw_task(p, s, c)
        p.setPen(_pen(c["green"], max(1.2, 1.6 * u)))
        p.drawLine(QPointF(8 * u, 12 * u), QPointF(14 * u, 12 * u))
        p.drawLine(QPointF(12 * u, 10 * u), QPointF(14 * u, 12 * u))
        p.drawLine(QPointF(12 * u, 14 * u), QPointF(14 * u, 12 * u))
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
    elif name == "autoruns":
        import math
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["glyph"]))
        for k in range(8):
            a = k * math.pi / 4
            p.drawEllipse(QPointF(8 * u + math.cos(a) * 5 * u, 8 * u + math.sin(a) * 5 * u), 1.6 * u, 1.6 * u)
        p.drawEllipse(QPointF(8 * u, 8 * u), 4.5 * u, 4.5 * u)
        p.setBrush(QColor(c["tree"]))
        p.drawEllipse(QPointF(8 * u, 8 * u), 2 * u, 2 * u)
    elif name == "view":
        p.setPen(_pen(c["glyph"], max(1.0, u)))
        for i in range(3):
            p.drawLine(QPointF(3 * u, (4 + 4 * i) * u), QPointF(13 * u, (4 + 4 * i) * u))


_SLOTS = []


def slots():
    """The app's icon slots (assets/slots.json), loaded once."""
    if not _SLOTS:
        from nfua_common import assets
        _SLOTS.append(assets.load(os.path.join(os.path.dirname(os.path.realpath(__file__)), "assets", "slots.json")))
    return _SLOTS[0]


def slot_image(name, size, colour=None):
    """QImage of SIZE px when the user assigned a picture to slot tasksched.NAME; None = draw ours."""
    try:
        r = slots().resolve("tasksched." + name, size)
    except (OSError, ValueError, KeyError):
        return None
    if r.kind == "none":
        return None
    from nfua_common.qt import assets as qassets
    pm = qassets.pixmap(r, size, colour)
    return None if pm.isNull() else pm.toImage()


def image(name, size, colours=None):
    if name == "app":                    # slot tasksched.app: the user's set picture (appicon.py)
        return appicon.image(size)
    c = colours or look.C
    own = slot_image(name, size, c.get("glyph") if isinstance(c, dict) else None)
    if own is not None:
        return own
    im, p = _img(size)
    if name == "folder":
        draw_folder(p, size, c)
    elif name == "task":
        draw_task(p, size, c)
    elif name == "library":
        draw_folder(p, size, c)
        draw_clock(p, size, c, size * 0.4, size * 0.4, size * 0.6)
    elif name == "root":
        draw_app(p, size)
    else:
        draw_glyph(p, name, size, c)
    p.end()
    return im


def icon(name, size, colours=None):
    return QIcon(QPixmap.fromImage(image(name, size, colours)))


def app_icon():
    return appicon.qicon()
