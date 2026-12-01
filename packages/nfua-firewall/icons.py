"""Every icon, drawn (no image files), except the app icon: the user's set picture carried in
icons/app (appicon.py, slot firewall.app). Shields: the library's admin shield on buttons that ask for permission, green / red /
yellow state shields. Small glyphs take their colours from look.C (dark / light)."""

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
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def wall(p, x, y, w, h, c, rows=4):
    """A brick wall in the rectangle."""
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(c["brick_line"]))
    p.drawRect(QRectF(x, y, w, h))
    rh = h / rows
    gap = max(0.6, rh * 0.16)
    bw = w / 2.0
    p.setBrush(QColor(c["brick"]))
    for r in range(rows):
        off = 0 if r % 2 == 0 else -bw / 2
        bx = x + off
        while bx < x + w:
            x0 = max(x, bx) + gap / 2
            x1 = min(x + w, bx + bw) - gap / 2
            if x1 > x0:
                p.drawRect(QRectF(x0, y + r * rh + gap / 2, x1 - x0, rh - gap))
            bx += bw


def globe(p, cx, cy, r, c):
    p.setPen(_pen("#1b4f8a", max(1.0, r * 0.08)))
    p.setBrush(QColor(c["globe"]))
    p.drawEllipse(QPointF(cx, cy), r, r)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(c["globe_land"]))
    land = QPainterPath()
    land.moveTo(cx - r * 0.55, cy - r * 0.55)
    land.cubicTo(cx - r * 0.1, cy - r * 0.8, cx + r * 0.1, cy - r * 0.3, cx - r * 0.15, cy - r * 0.05)
    land.cubicTo(cx - r * 0.35, cy + r * 0.2, cx - r * 0.2, cy + r * 0.6, cx - r * 0.45, cy + r * 0.75)
    land.cubicTo(cx - r * 0.9, cy + r * 0.3, cx - r * 0.95, cy - r * 0.3, cx - r * 0.55, cy - r * 0.55)
    p.drawPath(land)
    land2 = QPainterPath()
    land2.moveTo(cx + r * 0.25, cy + r * 0.05)
    land2.cubicTo(cx + r * 0.7, cy - r * 0.2, cx + r * 0.9, cy + r * 0.25, cx + r * 0.55, cy + r * 0.6)
    land2.cubicTo(cx + r * 0.35, cy + r * 0.75, cx + r * 0.15, cy + r * 0.4, cx + r * 0.25, cy + r * 0.05)
    p.drawPath(land2)
    p.setPen(_pen("#ffffff", max(0.6, r * 0.05)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setOpacity(0.35)
    p.drawEllipse(QPointF(cx, cy), r * 0.45, r * 0.98)
    p.drawLine(QPointF(cx - r, cy), QPointF(cx + r, cy))
    p.setOpacity(1.0)


def shield_path(x, y, w, h):
    path = QPainterPath()
    path.moveTo(x + w / 2, y)
    path.lineTo(x + w, y + h * 0.14)
    path.cubicTo(x + w, y + h * 0.6, x + w * 0.8, y + h * 0.85, x + w / 2, y + h)
    path.cubicTo(x + w * 0.2, y + h * 0.85, x, y + h * 0.6, x, y + h * 0.14)
    path.closeSubpath()
    return path


def admin_shield_image(size):
    """The "needs admin rights" marker at SIZE device px: the library's shared slot symbol.admin-shield
    (nfua_common 0.2.11, the user's NFUA shield), the exact PNG of that size when the set has it. The
    firewall's own state shields (on / off / warning) below keep their meaning and drawing."""
    from PyQt6.QtCore import QSize
    from nfua_common.qt import assets as qassets
    return qassets.admin_shield_icon().pixmap(QSize(size, size), 1.0).toImage()


def draw_shield(p, s, kind, c):
    u = s / 16.0
    path = shield_path(2 * u, 1 * u, 12 * u, 14 * u)
    fill = {"on": c["green"], "off": c["red"], "warn": c["yellow"]}[kind]
    p.setPen(_pen(QColor(fill).darker(140).name(), max(0.8, 0.7 * u)))
    p.setBrush(QColor(fill))
    p.drawPath(path)
    pen = _pen("#ffffff", max(1.4, 1.7 * u))
    p.setPen(pen)
    if kind == "on":
        p.drawPolyline(QPolygonF([QPointF(5 * u, 8 * u), QPointF(7.3 * u, 10.5 * u), QPointF(11 * u, 5.5 * u)]))
    elif kind == "off":
        p.drawLine(QPointF(5.5 * u, 5 * u), QPointF(10.5 * u, 10.5 * u))
        p.drawLine(QPointF(10.5 * u, 5 * u), QPointF(5.5 * u, 10.5 * u))
    else:
        p.drawLine(QPointF(8 * u, 4.5 * u), QPointF(8 * u, 8.8 * u))
        p.drawPoint(QPointF(8 * u, 11.2 * u))


def draw_rule(p, s, kind, on, c):
    u = s / 16.0
    col = (c["green"] if kind == "allow" else c["red"]) if on else c["glyph_dim"]
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(col))
    p.drawEllipse(QPointF(8 * u, 8 * u), 6.5 * u, 6.5 * u)
    p.setPen(_pen("#ffffff", max(1.3, 1.8 * u)))
    if kind == "allow":
        p.drawPolyline(QPolygonF([QPointF(4.8 * u, 8.2 * u), QPointF(7.2 * u, 10.6 * u), QPointF(11.3 * u, 5.6 * u)]))
    else:
        p.drawLine(QPointF(4.5 * u, 8 * u), QPointF(11.5 * u, 8 * u))


def draw_glyph(p, name, s, c):
    u = s / 16.0
    lw = max(1.0, u)
    if name in ("inbound", "outbound"):
        wall(p, (8.5 if name == "inbound" else 1.5) * u, 2 * u, 6 * u, 12 * u, c, rows=4)
        p.setPen(_pen(c["blue"], max(1.3, 1.8 * u)))
        if name == "inbound":
            p.drawLine(QPointF(1 * u, 8 * u), QPointF(7 * u, 8 * u))
            p.drawPolyline(QPolygonF([QPointF(4.5 * u, 5.5 * u), QPointF(7 * u, 8 * u), QPointF(4.5 * u, 10.5 * u)]))
        else:
            p.drawLine(QPointF(9 * u, 8 * u), QPointF(15 * u, 8 * u))
            p.drawPolyline(QPolygonF([QPointF(12.5 * u, 5.5 * u), QPointF(15 * u, 8 * u), QPointF(12.5 * u, 10.5 * u)]))
    elif name == "wall":
        wall(p, 1.5 * u, 3 * u, 13 * u, 10 * u, c, rows=4)
    elif name == "monitor":
        p.setPen(_pen(c["glyph"], lw))
        p.setBrush(QColor(c["blue"]))
        p.drawRect(QRectF(1.5 * u, 2.5 * u, 13 * u, 9 * u))
        p.drawLine(QPointF(8 * u, 11.5 * u), QPointF(8 * u, 13.5 * u))
        p.drawLine(QPointF(5 * u, 13.5 * u), QPointF(11 * u, 13.5 * u))
        p.setPen(_pen("#ffffff", lw))
        p.drawPolyline(QPolygonF([QPointF(3 * u, 9 * u), QPointF(6 * u, 6 * u), QPointF(8.5 * u, 8 * u),
                                  QPointF(13 * u, 4 * u)]))
    elif name == "home":
        p.setPen(_pen(c["glyph"], lw))
        p.setBrush(QColor(c["blue"]))
        p.drawPolygon(QPolygonF([QPointF(8 * u, 1.5 * u), QPointF(15 * u, 8 * u), QPointF(13 * u, 8 * u),
                                 QPointF(13 * u, 14.5 * u), QPointF(3 * u, 14.5 * u), QPointF(3 * u, 8 * u),
                                 QPointF(1 * u, 8 * u)]))
        p.setBrush(QColor(c["paper"]))
        p.drawRect(QRectF(6.5 * u, 10 * u, 3 * u, 4.5 * u))
    elif name == "public":
        globe(p, 8 * u, 8 * u, 6.5 * u, c)
    elif name == "lan":
        p.setPen(_pen(c["glyph"], lw))
        p.setBrush(QColor(c["blue"]))
        p.drawRect(QRectF(2 * u, 2 * u, 12 * u, 8 * u))
        p.drawLine(QPointF(8 * u, 10 * u), QPointF(8 * u, 14 * u))
        p.drawLine(QPointF(3 * u, 14 * u), QPointF(13 * u, 14 * u))
    elif name == "new":
        p.setPen(_pen(c["paper_line"], max(1.0, u * 0.8)))
        p.setBrush(QColor(c["paper"]))
        p.drawRect(QRectF(3.5 * u, 2.5 * u, 9 * u, 12 * u))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["yellow"]))
        star = []
        import math
        for k in range(10):
            r = 3.5 * u if k % 2 == 0 else 1.5 * u
            a = -math.pi / 2 + k * math.pi / 5
            star.append(QPointF(12 * u + math.cos(a) * r, 4 * u + math.sin(a) * r))
        p.drawPolygon(QPolygonF(star))
    elif name == "filter":
        p.setPen(_pen(c["glyph"], lw))
        p.setBrush(QColor(c["blue"]))
        p.drawPolygon(QPolygonF([QPointF(2 * u, 3 * u), QPointF(14 * u, 3 * u), QPointF(9.5 * u, 8.5 * u),
                                 QPointF(9.5 * u, 13.5 * u), QPointF(6.5 * u, 12 * u), QPointF(6.5 * u, 8.5 * u)]))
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
    elif name == "restore":
        p.setPen(_pen(c["blue"], max(1.2, 1.6 * u)))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(3 * u, 3 * u, 10 * u, 10 * u), 220 * 16, -290 * 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["blue"]))
        p.drawPolygon(QPolygonF([QPointF(1.5 * u, 5 * u), QPointF(6 * u, 1.5 * u), QPointF(6.5 * u, 6.5 * u)]))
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
    elif name == "info":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["blue"]))
        p.drawEllipse(QPointF(8 * u, 8 * u), 6.5 * u, 6.5 * u)
        p.setPen(_pen("#ffffff", max(1.4, 1.8 * u)))
        p.drawLine(QPointF(8 * u, 7 * u), QPointF(8 * u, 11.5 * u))
        p.drawPoint(QPointF(8 * u, 4.6 * u))
    elif name == "error":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["red"]))
        p.drawEllipse(QPointF(8 * u, 8 * u), 6.5 * u, 6.5 * u)
        p.setPen(_pen("#ffffff", max(1.4, 1.8 * u)))
        p.drawLine(QPointF(5.5 * u, 5.5 * u), QPointF(10.5 * u, 10.5 * u))
        p.drawLine(QPointF(10.5 * u, 5.5 * u), QPointF(5.5 * u, 10.5 * u))
    elif name == "warning":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["yellow"]))
        p.drawPolygon(QPolygonF([QPointF(8 * u, 1.5 * u), QPointF(15 * u, 14 * u), QPointF(1 * u, 14 * u)]))
        p.setPen(_pen("#000000", max(1.4, 1.6 * u)))
        p.drawLine(QPointF(8 * u, 6 * u), QPointF(8 * u, 10 * u))
        p.drawPoint(QPointF(8 * u, 12.2 * u))
    elif name in ("export", "import"):
        p.setPen(_pen(c["paper_line"], max(1.0, u * 0.8)))
        p.setBrush(QColor(c["paper"]))
        p.drawRect(QRectF(2.5 * u, 1.5 * u, 9 * u, 12 * u))
        p.setPen(_pen(c["green"], max(1.2, 1.6 * u)))
        if name == "export":
            p.drawLine(QPointF(8 * u, 12 * u), QPointF(14 * u, 12 * u))
            p.drawPolyline(QPolygonF([QPointF(12 * u, 10 * u), QPointF(14 * u, 12 * u), QPointF(12 * u, 14 * u)]))
        else:
            p.drawLine(QPointF(8 * u, 12 * u), QPointF(14 * u, 12 * u))
            p.drawPolyline(QPolygonF([QPointF(10 * u, 10 * u), QPointF(8 * u, 12 * u), QPointF(10 * u, 14 * u)]))
    elif name == "delete":
        p.setPen(_pen(c["red"], max(1.5, 2 * u)))
        p.drawLine(QPointF(4 * u, 4 * u), QPointF(12 * u, 12 * u))
        p.drawLine(QPointF(12 * u, 4 * u), QPointF(4 * u, 12 * u))
    elif name == "enable":
        draw_rule(p, s, "allow", True, c)
    elif name == "disable":
        draw_rule(p, s, "allow", False, c)
    elif name in ("back", "forward", "up"):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["glyph_dim"] if name != "up" else c["glyph"]))
        if name == "back":
            p.drawPolygon(QPolygonF([QPointF(3 * u, 8 * u), QPointF(9 * u, 3 * u), QPointF(9 * u, 13 * u)]))
            p.drawRect(QRectF(8 * u, 6.5 * u, 5 * u, 3 * u))
        elif name == "forward":
            p.drawPolygon(QPolygonF([QPointF(13 * u, 8 * u), QPointF(7 * u, 3 * u), QPointF(7 * u, 13 * u)]))
            p.drawRect(QRectF(3 * u, 6.5 * u, 5 * u, 3 * u))
        else:
            p.drawPolygon(QPolygonF([QPointF(8 * u, 3 * u), QPointF(13 * u, 9 * u), QPointF(3 * u, 9 * u)]))
            p.drawRect(QRectF(6.5 * u, 8 * u, 3 * u, 5 * u))
    elif name in ("tree", "pane"):
        p.setPen(_pen(c["glyph"], max(1.0, u)))
        p.setBrush(QColor(c["paper"]))
        p.drawRect(QRectF(1.5 * u, 2.5 * u, 13 * u, 11 * u))
        p.setBrush(QColor(c["blue"]))
        p.drawRect(QRectF(1.5 * u if name == "tree" else 10.5 * u, 2.5 * u, 4 * u, 11 * u))
    elif name == "search":
        p.setPen(_pen(c["glyph"], max(1.2, 1.5 * u)))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(6.5 * u, 6.5 * u), 4 * u, 4 * u)
        p.drawLine(QPointF(9.5 * u, 9.5 * u), QPointF(14 * u, 14 * u))
    elif name == "program":
        p.setPen(_pen(c["glyph"], max(1.0, u * 0.8)))
        p.setBrush(QColor(c["paper"]))
        p.drawRect(QRectF(1.5 * u, 2.5 * u, 13 * u, 11 * u))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["blue"]))
        p.drawRect(QRectF(1.5 * u, 2.5 * u, 13 * u, 3 * u))
    elif name == "bell":
        p.setPen(_pen(c["glyph"], max(1.0, u)))
        p.setBrush(QColor(c["yellow"]))
        path = QPainterPath()
        path.moveTo(8 * u, 2 * u)
        path.cubicTo(11.5 * u, 2 * u, 12 * u, 5 * u, 12 * u, 8 * u)
        path.lineTo(13.5 * u, 11.5 * u)
        path.lineTo(2.5 * u, 11.5 * u)
        path.lineTo(4 * u, 8 * u)
        path.cubicTo(4 * u, 5 * u, 4.5 * u, 2 * u, 8 * u, 2 * u)
        p.drawPath(path)
        p.drawEllipse(QPointF(8 * u, 13 * u), 1.5 * u, 1.5 * u)
    elif name == "controlpanel":
        p.setPen(_pen(c["glyph"], max(1.0, u * 0.8)))
        p.setBrush(QColor(c["paper"]))
        p.drawRect(QRectF(1.5 * u, 2.5 * u, 13 * u, 11 * u))
        p.setPen(Qt.PenStyle.NoPen)
        for i, col in enumerate((c["blue"], c["green"], c["yellow"], c["red"])):
            p.setBrush(QColor(col))
            p.drawRect(QRectF((3.5 + (i % 2) * 5) * u, (4.5 + (i // 2) * 4) * u, 4 * u, 3 * u))


def image(name, size, colours=None):
    if name == "app":                    # slot firewall.app: the user's set picture (appicon.py)
        return appicon.image(size)
    if name == "shield_uac":             # "needs admin rights": the library's shared symbol.admin-shield
        return admin_shield_image(size)
    c = colours or look.C
    im, p = _img(size)
    if name.startswith("shield_"):
        draw_shield(p, size, name[7:], c)
    elif name in ("allow", "block", "allow_off", "block_off"):
        draw_rule(p, size, name.split("_")[0], not name.endswith("_off"), c)
    else:
        draw_glyph(p, name, size, c)
    p.end()
    return im


def icon(name, size, colours=None):
    return QIcon(QPixmap.fromImage(image(name, size, colours)))


def pixmap(name, size, colours=None):
    return QPixmap.fromImage(image(name, size, colours))


def app_icon():
    return appicon.qicon()
