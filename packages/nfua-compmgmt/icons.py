"""Every icon, drawn (no image files): the console tree's nodes in Computer
Management (computer, toolbox, clock, log, shared folder, people, chart, chip, disk, gears) and
the toolbar glyphs (from the Services app's icons.py, so the console matches the snap-ins). Colours
from look.C (dark / light)."""

import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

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
    elif name == "up":
        p.setPen(_pen(c["folder_dark"], max(1.0, 0.7 * u)))
        p.setBrush(QColor(c["folder"]))
        p.drawRect(QRectF(1.5 * u, 6 * u, 13 * u, 8 * u))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["green"]))
        p.drawPolygon(QPolygonF([QPointF(8 * u, 1 * u), QPointF(12 * u, 5.5 * u), QPointF(4 * u, 5.5 * u)]))
        p.drawRect(QRectF(6.8 * u, 5 * u, 2.4 * u, 5 * u))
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
    elif name == "user":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["blue"]))
        p.drawEllipse(QPointF(8 * u, 5 * u), 3 * u, 3 * u)
        p.drawRoundedRect(QRectF(2.5 * u, 9 * u, 11 * u, 6 * u), 3 * u, 3 * u)


def _monitor(p, u, c, x=1.0, y=1.5, w=14.0, h=9.5):
    p.setPen(_pen(c["case_dark"], max(1.0, 0.8 * u)))
    p.setBrush(QColor(c["case"]))
    p.drawRect(QRectF(x * u, y * u, w * u, h * u))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(c["screen"]))
    p.drawRect(QRectF((x + 1.2) * u, (y + 1.2) * u, (w - 2.4) * u, (h - 2.4) * u))
    p.setBrush(QColor(c["screen_glow"]))
    p.drawPolygon(QPolygonF([QPointF((x + 1.2) * u, (y + 1.2) * u), QPointF((x + w * 0.55) * u, (y + 1.2) * u),
                             QPointF((x + 1.2) * u, (y + h * 0.6) * u)]))
    p.setBrush(QColor(c["case_dark"]))
    p.drawRect(QRectF((x + w / 2 - 1.5) * u, (y + h) * u, 3 * u, 1.6 * u))
    p.drawRect(QRectF((x + w / 2 - 4) * u, (y + h + 1.6) * u, 8 * u, 1.2 * u))


def _person(p, u, c, cx, top, k=1.0, main=True):
    col = c["person"] if main else c["person_dark"]
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(col))
    p.drawEllipse(QPointF(cx * u, (top + 2.6 * k) * u), 2.5 * k * u, 2.5 * k * u)
    p.drawRoundedRect(QRectF((cx - 4 * k) * u, (top + 5.6 * k) * u, 8 * k * u, 5 * k * u), 2.4 * k * u, 2.4 * k * u)


def _folder(p, u, c):
    p.setPen(_pen(c["folder_dark"], max(1.0, 0.7 * u)))
    p.setBrush(QColor(c["folder_dark"]))
    p.drawRect(QRectF(1.5 * u, 3 * u, 6 * u, 2.5 * u))
    p.setBrush(QColor(c["folder"]))
    p.drawRect(QRectF(1.5 * u, 4.5 * u, 13 * u, 9.5 * u))


def _disk(p, u, c, y=5.0):
    p.setPen(_pen(c["disk_dark"], max(1.0, 0.8 * u)))
    p.setBrush(QColor(c["disk"]))
    p.drawRect(QRectF(1.5 * u, y * u, 13 * u, 6 * u))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(c["green"]))
    p.drawRect(QRectF(11 * u, (y + 3.6) * u, 2 * u, 1.2 * u))
    p.setBrush(QColor(c["disk_dark"]))
    p.drawRect(QRectF(3 * u, (y + 3.8) * u, 6 * u, 0.8 * u))


def draw_node(p, name, s, c):
    """A console tree node. False when `name` is not a node."""
    u = s / 16.0
    if name in ("computer", "app", "root"):
        _monitor(p, u, c)
        p.save()
        p.translate(8 * u, 7 * u)
        p.scale(0.5, 0.5)
        draw_gear(p, 8 * u, 8 * u, 7 * u, c["gear"], c["gear_dark"], 8, 0.1, max(1.0, 1.2 * u))
        p.restore()
    elif name == "tools":                                # System Tools: a toolbox
        p.setPen(_pen(c["case_dark"], max(1.0, 0.8 * u)))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(5.5 * u, 2.5 * u, 5 * u, 3 * u))
        p.setBrush(QColor("#c0392b"))
        p.drawRect(QRectF(1.5 * u, 5 * u, 13 * u, 9 * u))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#8e2a20"))
        p.drawRect(QRectF(1.5 * u, 8.5 * u, 13 * u, 1.4 * u))
        p.setBrush(QColor(c["disk"]))
        p.drawRect(QRectF(7 * u, 8 * u, 2 * u, 2.4 * u))
    elif name == "taskschd":                             # a clock over a calendar page
        p.setPen(_pen(c["paper_line"], max(1.0, 0.8 * u)))
        p.setBrush(QColor(c["paper"]))
        p.drawRect(QRectF(1.5 * u, 2.5 * u, 10 * u, 11 * u))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["red"]))
        p.drawRect(QRectF(1.5 * u, 2.5 * u, 10 * u, 2.5 * u))
        p.setPen(_pen(c["blue"], max(1.0, 0.9 * u)))
        p.setBrush(QColor(c["paper"]))
        p.drawEllipse(QPointF(10.5 * u, 10.5 * u), 4.5 * u, 4.5 * u)
        p.drawLine(QPointF(10.5 * u, 10.5 * u), QPointF(10.5 * u, 7.5 * u))
        p.drawLine(QPointF(10.5 * u, 10.5 * u), QPointF(12.8 * u, 11.5 * u))
    elif name == "eventvwr":                             # a log with a warning sign
        p.setPen(_pen(c["paper_line"], max(1.0, 0.8 * u)))
        p.setBrush(QColor(c["paper"]))
        p.drawRect(QRectF(1.5 * u, 1.5 * u, 10 * u, 13 * u))
        p.setPen(_pen(c["glyph_dim"], max(1.0, 0.8 * u)))
        for i in range(4):
            p.drawLine(QPointF(3.5 * u, (4.5 + 2.4 * i) * u), QPointF(9.5 * u, (4.5 + 2.4 * i) * u))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#f2c600"))
        p.drawPolygon(QPolygonF([QPointF(11.5 * u, 7 * u), QPointF(15.5 * u, 14.5 * u), QPointF(7.5 * u, 14.5 * u)]))
        p.setBrush(QColor("#000000"))
        p.drawRect(QRectF(11 * u, 9.5 * u, 1 * u, 3 * u))
        p.drawRect(QRectF(11 * u, 13 * u, 1 * u, 1 * u))
    elif name == "fsmgmt":                               # a folder held by a hand: a shared folder
        _folder(p, u, c)
        _person(p, u, c, 11.5, 7.5, 0.6)
    elif name in ("lusrmgr", "groups"):
        _person(p, u, c, 10.5, 2, 0.95, main=False)
        _person(p, u, c, 6, 4, 1.05)
    elif name == "users":
        _person(p, u, c, 8, 2.5, 1.2)
    elif name == "user":
        _person(p, u, c, 8, 2.5, 1.2)
    elif name == "group":
        _person(p, u, c, 10.5, 2, 0.95, main=False)
        _person(p, u, c, 6, 4, 1.05)
    elif name == "perfmon":                              # a chart
        p.setPen(_pen(c["paper_line"], max(1.0, 0.8 * u)))
        p.setBrush(QColor(c["paper"]))
        p.drawRect(QRectF(1.5 * u, 2.5 * u, 13 * u, 11 * u))
        p.setPen(_pen(c["chart"], max(1.2, 1.4 * u)))
        p.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath()
        path.moveTo(3 * u, 11 * u)
        for x, y in ((5.5, 8), (7.5, 9.5), (10, 5), (13, 6.5)):
            path.lineTo(x * u, y * u)
        p.drawPath(path)
    elif name == "devmgmt":                              # a computer with a chip
        _monitor(p, u, c, 1, 1.5, 11, 8)
        p.setPen(_pen(c["case_dark"], max(1.0, 0.7 * u)))
        p.setBrush(QColor("#3c3c3c"))
        p.drawRect(QRectF(9 * u, 8.5 * u, 6 * u, 6 * u))
        p.setPen(_pen("#e6e6e6", max(1.0, 0.6 * u)))
        for i in range(3):
            p.drawLine(QPointF((10 + 2 * i) * u, 7.6 * u), QPointF((10 + 2 * i) * u, 8.5 * u))
            p.drawLine(QPointF((10 + 2 * i) * u, 14.5 * u), QPointF((10 + 2 * i) * u, 15.4 * u))
    elif name == "storage":
        _disk(p, u, c, 2.5)
        _disk(p, u, c, 8.5)
    elif name == "diskmgmt":
        _disk(p, u, c, 5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["blue"]))
        p.drawPie(QRectF(8 * u, 1 * u, 7 * u, 7 * u), 90 * 16, 270 * 16)
    elif name == "servicesapps":                         # a window with a gear
        p.setPen(_pen(c["case_dark"], max(1.0, 0.8 * u)))
        p.setBrush(QColor(c["paper"]))
        p.drawRect(QRectF(1.5 * u, 2.5 * u, 11 * u, 9 * u))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["blue"]))
        p.drawRect(QRectF(1.5 * u, 2.5 * u, 11 * u, 2 * u))
        draw_gear(p, 11 * u, 11 * u, 4.5 * u, c["gear"], c["gear_dark"], 8, 0.1, max(1.0, 0.8 * u))
    elif name == "services":
        draw_gear(p, 6.2 * u, 6.2 * u, 5.5 * u, c["gear"], c["gear_dark"], 9, 0.12, max(1.0, 0.8 * u))
        draw_gear(p, 11.5 * u, 11.5 * u, 4 * u, "#2f7ed8", "#1b4f8a", 7, 0.3, max(1.0, 0.8 * u))
    elif name == "wmimgmt":
        p.setPen(_pen(c["case_dark"], max(1.0, 0.8 * u)))
        p.setBrush(QColor(c["disk"]))
        p.drawRect(QRectF(2 * u, 5 * u, 12 * u, 9 * u))
        draw_gear(p, 8 * u, 6 * u, 4.5 * u, c["gear"], c["gear_dark"], 8, 0.2, max(1.0, 0.8 * u))
    elif name == "folder":
        _folder(p, u, c)
    else:
        return False
    return True


def image(name, size, colours=None):
    c = colours or look.C
    im, p = _img(size)
    if not draw_node(p, name, size, c):
        draw_glyph(p, name, size, c)
    p.end()
    return im


def icon(name, size, colours=None):
    return QIcon(QPixmap.fromImage(image(name, size, colours)))


def disabled_icon(name, size, colours=None):
    """The node greyed (WMI Control, Shared Folders before sharing is installed)."""
    im = image(name, size, colours)
    g = im.convertToFormat(QImage.Format.Format_ARGB32)
    for y in range(g.height()):
        for x in range(g.width()):
            px = g.pixelColor(x, y)
            if px.alpha():
                v = int(0.3 * px.red() + 0.59 * px.green() + 0.11 * px.blue())
                v = 128 + (v - 128) // 2
                px.setRgb(v, v, v, px.alpha() // 2 + 40)
                g.setPixelColor(x, y, px)
    return QIcon(QPixmap.fromImage(g))


def app_icon():
    """The app icon (slot compmgmt.app): the user's set picture carried in icons/app (appicon.py)."""
    import appicon
    return appicon.qicon()
