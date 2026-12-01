"""Every icon, drawn (no image files), except the app icon: the user's set picture carried in
icons/app (appicon.py, slot accounts.app). The library's admin shield (symbol.admin-shield) marks every control that brings a polkit password prompt; when no account picture is set, the shipped NFUA OS default avatar is shown (falling back to a grey silhouette). Glyphs take their
colours from look.C (dark / light)."""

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


def person(p, x, y, w, h, fill, line):
    """A head-and-shoulders figure in the rectangle."""
    p.setPen(_pen(line, max(0.8, w / 14)))
    p.setBrush(QColor(fill))
    body = QPainterPath()
    body.moveTo(x, y + h)
    body.cubicTo(x, y + h * 0.55, x + w * 0.2, y + h * 0.5, x + w * 0.5, y + h * 0.5)
    body.cubicTo(x + w * 0.8, y + h * 0.5, x + w, y + h * 0.55, x + w, y + h)
    body.closeSubpath()
    p.drawPath(body)
    p.drawEllipse(QRectF(x + w * 0.27, y, w * 0.46, h * 0.46))


def admin_shield_image(size):
    """The "needs admin rights" marker at SIZE device px: the library's shared slot symbol.admin-shield
    (nfua_common 0.2.11, the user's NFUA shield), the exact PNG of that size when the set has it."""
    from PyQt6.QtCore import QSize
    from nfua_common.qt import assets as qassets
    return qassets.admin_shield_icon().pixmap(QSize(size, size), 1.0).toImage()


def draw_sign(p, s, kind, c):
    """info (blue circle i), warning (yellow triangle !), error (red circle x), question (blue ?)."""
    u = s / 32.0
    if kind == "warning":
        p.setPen(_pen(QColor(c["yellow"]).darker(150).name(), max(1.0, u)))
        p.setBrush(QColor(c["yellow"]))
        p.drawPolygon(QPolygonF([QPointF(16 * u, 2.5 * u), QPointF(30 * u, 28.5 * u), QPointF(2 * u, 28.5 * u)]))
        p.setPen(_pen("#000000", 3 * u))
        p.drawLine(QPointF(16 * u, 11 * u), QPointF(16 * u, 19.5 * u))
        p.drawPoint(QPointF(16 * u, 24.5 * u))
        return
    fill = {"info": c["blue"], "error": c["red"], "question": c["blue"]}[kind]
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(fill))
    p.drawEllipse(QRectF(2 * u, 2 * u, 28 * u, 28 * u))
    p.setPen(_pen("#ffffff", 3 * u))
    if kind == "info":
        p.drawPoint(QPointF(16 * u, 9.5 * u))
        p.drawLine(QPointF(16 * u, 14.5 * u), QPointF(16 * u, 23.5 * u))
    elif kind == "error":
        p.drawLine(QPointF(11 * u, 11 * u), QPointF(21 * u, 21 * u))
        p.drawLine(QPointF(21 * u, 11 * u), QPointF(11 * u, 21 * u))
    else:
        f = p.font()
        f.setPixelSize(int(20 * u))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#ffffff"))
        p.drawText(QRectF(0, 0, 32 * u, 32 * u), Qt.AlignmentFlag.AlignCenter, "?")


def draw_glyph(p, name, s, c):
    u = s / 16.0
    lw = max(1.0, u)
    if name == "user":
        person(p, 2.5 * u, 1.5 * u, 11 * u, 13 * u, "#2f8fd8", "#1d5c8c")
    elif name == "user_off":
        person(p, 2.5 * u, 1.5 * u, 11 * u, 13 * u, "#9a9a9a", "#5a5a5a")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["blue"]))
        p.drawEllipse(QRectF(9 * u, 9 * u, 7 * u, 7 * u))
        p.setPen(_pen("#ffffff", max(1.0, u)))
        p.drawLine(QPointF(12.5 * u, 10.5 * u), QPointF(12.5 * u, 14.5 * u))
    elif name == "group":
        person(p, 6.5 * u, 2 * u, 9 * u, 11 * u, "#e8b84a", "#8a6a1f")
        person(p, 0.5 * u, 4 * u, 10 * u, 11.5 * u, "#e8b84a", "#8a6a1f")
    elif name == "keys":                       # password sign in netplwiz: two keys
        for dx, dy, fill, line in ((0.0, 0.0, "#c9a227", "#7a5f0f"), (3.2, 3.6, "#e8c95a", "#8a6a1f")):
            p.setPen(_pen(line, max(0.8, 0.6 * u)))
            p.setBrush(QColor(fill))
            p.drawEllipse(QRectF((1 + dx) * u, (1 + dy) * u, 5.2 * u, 5.2 * u))
            p.setBrush(QColor(c["paper"]))
            p.drawEllipse(QRectF((2.9 + dx) * u, (2.9 + dy) * u, 1.4 * u, 1.4 * u))
            p.setPen(_pen(line, max(1.2, 1.5 * u)))
            p.drawLine(QPointF((5.4 + dx) * u, (5.4 + dy) * u), QPointF((10.6 + dx) * u, (10.6 + dy) * u))
            p.drawLine(QPointF((8.6 + dx) * u, (8.6 + dy) * u), QPointF((7.4 + dx) * u, (9.8 + dy) * u))
            p.drawLine(QPointF((10 + dx) * u, (10 + dy) * u), QPointF((8.8 + dx) * u, (11.2 + dy) * u))
    elif name == "folder":
        p.setPen(_pen("#b48a1f", max(0.8, 0.7 * u)))
        p.setBrush(QColor("#f2c94c"))
        p.drawPolygon(QPolygonF([QPointF(1 * u, 3 * u), QPointF(6 * u, 3 * u), QPointF(7.5 * u, 4.5 * u),
                                 QPointF(15 * u, 4.5 * u), QPointF(15 * u, 13.5 * u), QPointF(1 * u, 13.5 * u)]))
    elif name == "computer":
        p.setPen(_pen(c["glyph"], lw))
        p.setBrush(QColor(c["blue"]))
        p.drawRect(QRectF(1.5 * u, 2.5 * u, 13 * u, 9 * u))
        p.drawLine(QPointF(8 * u, 11.5 * u), QPointF(8 * u, 13.5 * u))
        p.drawLine(QPointF(5 * u, 13.5 * u), QPointF(11 * u, 13.5 * u))
    elif name in ("back", "forward"):
        p.setPen(_pen(c["glyph"], max(1.2, 1.4 * u)))
        if name == "back":
            p.drawLine(QPointF(13 * u, 8 * u), QPointF(3 * u, 8 * u))
            p.drawPolyline(QPolygonF([QPointF(7.5 * u, 3.5 * u), QPointF(3 * u, 8 * u), QPointF(7.5 * u, 12.5 * u)]))
        else:
            p.drawLine(QPointF(3 * u, 8 * u), QPointF(13 * u, 8 * u))
            p.drawPolyline(QPolygonF([QPointF(8.5 * u, 3.5 * u), QPointF(13 * u, 8 * u), QPointF(8.5 * u, 12.5 * u)]))
    elif name == "up":
        p.setPen(_pen(c["glyph"], max(1.2, 1.4 * u)))
        p.drawLine(QPointF(8 * u, 13 * u), QPointF(8 * u, 3 * u))
        p.drawPolyline(QPolygonF([QPointF(3.5 * u, 7.5 * u), QPointF(8 * u, 3 * u), QPointF(12.5 * u, 7.5 * u)]))
    elif name == "refresh":
        p.setPen(_pen(c["glyph"], max(1.2, 1.4 * u)))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(3 * u, 3 * u, 10 * u, 10 * u), 60 * 16, 280 * 16)
        p.drawPolyline(QPolygonF([QPointF(10 * u, 1.5 * u), QPointF(10.8 * u, 4.2 * u), QPointF(8 * u, 4.8 * u)]))
    elif name == "properties":
        p.setPen(_pen(c["paper_line"], max(1.0, u * 0.8)))
        p.setBrush(QColor(c["paper"]))
        p.drawRect(QRectF(3.5 * u, 1.5 * u, 9 * u, 13 * u))
        p.setPen(_pen(c["blue"], max(1.0, u)))
        for i in range(4):
            p.drawLine(QPointF(5.5 * u, (4.5 + 2.5 * i) * u), QPointF(10.5 * u, (4.5 + 2.5 * i) * u))
    elif name == "delete":
        p.setPen(_pen(c["red"], max(1.4, 1.8 * u)))
        p.drawLine(QPointF(4 * u, 4 * u), QPointF(12 * u, 12 * u))
        p.drawLine(QPointF(12 * u, 4 * u), QPointF(4 * u, 12 * u))
    elif name == "tree":
        p.setPen(_pen(c["glyph"], max(1.0, u * 0.8)))
        p.setBrush(QColor(c["paper"]))
        p.drawRect(QRectF(1.5 * u, 2.5 * u, 13 * u, 11 * u))
        p.drawLine(QPointF(6 * u, 2.5 * u), QPointF(6 * u, 13.5 * u))
    elif name == "help":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["blue"]))
        p.drawEllipse(QRectF(1.5 * u, 1.5 * u, 13 * u, 13 * u))
        p.setPen(QColor("#ffffff"))
        f = p.font()
        f.setPixelSize(int(11 * u))
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(0, 0, 16 * u, 16 * u), Qt.AlignmentFlag.AlignCenter, "?")


def image(name, size, colours=None):
    if name == "app":                    # slot accounts.app: the user's set picture (appicon.py)
        return appicon.image(size)
    if name == "shield_uac":             # "needs admin rights": the library's shared symbol.admin-shield
        return admin_shield_image(size)
    c = colours or look.C
    im, p = _img(size)
    if name in ("info", "warning", "error", "question"):
        draw_sign(p, size, name, c)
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


def silhouette(size):
    """The default account picture (square): the house's grey silhouette."""
    im = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    im.fill(QColor("#7a7a7a"))
    p = QPainter(im)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#ffffff"))
    p.save()
    clip = QPainterPath()
    clip.addRect(QRectF(0, 0, size, size))
    p.setClipPath(clip)
    p.drawEllipse(QRectF(size * .33, size * .19, size * .34, size * .34))
    p.drawEllipse(QRectF(size * .16, size * .60, size * .68, size * .62))
    p.restore()
    p.end()
    return im


def account_picture(path, size, disabled=False):
    """The account's picture (AccountsService IconFile) as a square, else the default avatar or silhouette."""
    face = QImage(path) if path else QImage()
    if face.isNull():
        import pictures
        for candidate in pictures.default_avatar_candidates(size):
            face = QImage(candidate)
            if not face.isNull():
                break
    out = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    if face.isNull():
        p.drawImage(0, 0, silhouette(size))
    else:
        s = max(size / face.width(), size / face.height())
        fw, fh = face.width() * s, face.height() * s
        p.drawImage(QRectF((size - fw) / 2, (size - fh) / 2, fw, fh), face)
    if disabled:
        p.fillRect(0, 0, size, size, QColor(255, 255, 255, 140))
    p.end()
    return QPixmap.fromImage(out)
