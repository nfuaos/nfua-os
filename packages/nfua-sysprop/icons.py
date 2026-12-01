"""Every icon, drawn (no image files), except the app icon (the user's set picture carried in
icons/app: appicon.py, slot sysprop.app) and the admin shield (the library's): the message icons
(info, warning, error, question), a computer (its screen shows the NFUA 3x3 grid), a device-manager
box, a backup drive and a remote-desktop screen."""

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

from nfua_common import fonts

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


GRID_CYAN = "#38bdf8"
GRID_GOLD = "#ffd700"


def admin_shield_image(size):
    """The "needs admin rights" marker at SIZE device px: the library's shared slot symbol.admin-shield
    (nfua_common 0.2.11, the user's NFUA shield), the exact PNG of that size when the set has it."""
    from PyQt6.QtCore import QSize
    from nfua_common.qt import assets as qassets
    return qassets.admin_shield_icon().pixmap(QSize(size, size), 1.0).toImage()


def grid_logo_rects(s):
    """The NFUA 3x3 grid on the monitor's screen, in whole pixels: [(x, y, cell, colour)], or []
    when the icon is too small for the grid to stay crisp (cells under 2 px: the screen stays plain)."""
    cell = int(s * 2 // 32)
    if cell < 2:
        return []
    gap = max(1, cell // 2)
    total = 3 * cell + 2 * gap
    u = s / 32.0
    cx, cy = 16 * u, 13.5 * u                     # the screen's centre (4..28 x 6..21 in 32ths)
    x0, y0 = int(round(cx - total / 2.0)), int(round(cy - total / 2.0))
    return [(x0 + i * (cell + gap), y0 + j * (cell + gap), cell, GRID_GOLD if (i, j) == (1, 1) else GRID_CYAN)
            for j in range(3) for i in range(3)]


def draw_grid_logo(p, s):
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    p.setPen(Qt.PenStyle.NoPen)
    for x, y, cell, colour in grid_logo_rects(s):
        p.setBrush(QColor(colour))
        p.drawRect(x, y, cell, cell)
    p.restore()


def draw_monitor(p, s, c, screen=None):
    u = s / 32.0
    p.setPen(_pen(c.get("bezel_line", "#2b2b2b"), max(1.0, u)))      # light on a dark page, dark on a light one
    p.setBrush(QColor("#4a4a4a"))
    p.drawRoundedRect(QRectF(2 * u, 4 * u, 28 * u, 19 * u), 1.5 * u, 1.5 * u)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(screen or c["screen"]))
    p.drawRect(QRectF(4 * u, 6 * u, 24 * u, 15 * u))
    draw_grid_logo(p, s)
    p.setBrush(QColor("#7a7a7a"))
    p.drawRect(QRectF(13 * u, 23 * u, 6 * u, 4 * u))
    p.setBrush(QColor("#5a5a5a"))
    p.drawRoundedRect(QRectF(8 * u, 27 * u, 16 * u, 2.5 * u), u, u)


def draw_message(p, s, kind, c):
    u = s / 32.0
    if kind == "warning":
        tri = QPolygonF([QPointF(16 * u, 2.5 * u), QPointF(30.5 * u, 28.5 * u), QPointF(1.5 * u, 28.5 * u)])
        p.setPen(_pen(QColor(c["yellow"]).darker(130).name(), max(1.0, u)))
        p.setBrush(QColor("#ffcc00"))
        p.drawPolygon(tri)
        p.setPen(_pen("#000000", 3 * u))
        p.drawLine(QPointF(16 * u, 11 * u), QPointF(16 * u, 19.5 * u))
        p.drawPoint(QPointF(16 * u, 24.5 * u))
        return
    fill = {"info": "#1e74d0", "error": "#d70f1f", "question": "#1e74d0", "red": "#d70f1f"}[kind]
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(fill))
    p.drawEllipse(QRectF(2 * u, 2 * u, 28 * u, 28 * u))
    p.setPen(_pen("#ffffff", 3 * u))
    if kind == "info":
        p.drawPoint(QPointF(16 * u, 9.5 * u))
        p.drawLine(QPointF(16 * u, 14 * u), QPointF(16 * u, 23 * u))
    elif kind in ("error", "red"):
        p.drawLine(QPointF(11 * u, 11 * u), QPointF(21 * u, 21 * u))
        p.drawLine(QPointF(21 * u, 11 * u), QPointF(11 * u, 21 * u))
    else:
        f = QFont(fonts.family("ui") or "sans-serif")          # the shell's UI font role
        f.setPixelSize(int(20 * u))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#ffffff"))
        p.drawText(QRectF(2 * u, 2 * u, 28 * u, 28 * u), Qt.AlignmentFlag.AlignCenter, "?")


def draw_box(p, s, c):
    """Device Manager: a computer case with a gear-ish chip."""
    u = s / 32.0
    p.setPen(_pen("#3c3c3c", max(1.0, u)))
    p.setBrush(QColor("#d6d6d6"))
    p.drawRoundedRect(QRectF(8 * u, 3 * u, 16 * u, 26 * u), 1.5 * u, 1.5 * u)
    p.setBrush(QColor("#2a62c9"))
    p.drawRect(QRectF(11 * u, 7 * u, 10 * u, 3 * u))
    p.setBrush(QColor("#3fae49"))
    p.drawEllipse(QPointF(16 * u, 22 * u), 2.2 * u, 2.2 * u)


def draw_drive(p, s, c):
    u = s / 32.0
    p.setPen(_pen("#3c3c3c", max(1.0, u)))
    p.setBrush(QColor("#c8c8c8"))
    p.drawRoundedRect(QRectF(3 * u, 11 * u, 26 * u, 12 * u), 2 * u, 2 * u)
    p.setBrush(QColor("#3fae49"))
    p.drawEllipse(QPointF(24 * u, 17 * u), 1.8 * u, 1.8 * u)
    p.setPen(_pen("#2a62c9", 2 * u))
    path = QPainterPath()
    path.moveTo(9 * u, 7 * u)
    path.arcTo(QRectF(9 * u, 2 * u, 12 * u, 10 * u), 180, -180)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)


def draw_cloud(p, s, c):
    u = s / 32.0
    p.setPen(_pen("#2a62c9", max(1.0, u)))
    p.setBrush(QColor("#9fc8ff"))
    path = QPainterPath()
    path.addEllipse(QRectF(5 * u, 13 * u, 10 * u, 10 * u))
    path.addEllipse(QRectF(11 * u, 8 * u, 13 * u, 13 * u))
    path.addEllipse(QRectF(19 * u, 13 * u, 9 * u, 9 * u))
    path.addRect(QRectF(10 * u, 17 * u, 14 * u, 6 * u))
    p.drawPath(path.simplified())


def image(name, size, colours=None):
    if name == "app":                    # slot sysprop.app: the user's set picture (appicon.py)
        return appicon.image(size)
    if name == "shield":                 # "needs admin rights": the library's shared symbol.admin-shield
        return admin_shield_image(size)
    c = colours or look.C
    im, p = _img(size)
    if name == "computer":
        draw_monitor(p, size, c, screen="#16212e")          # dark, so the cyan / gold grid reads
    elif name == "remote":
        draw_monitor(p, size, c, screen="#5a5a5a")
    elif name in ("info", "warning", "error", "question", "red"):
        draw_message(p, size, name, c)
    elif name == "devmgr":
        draw_box(p, size, c)
    elif name == "drive":
        draw_drive(p, size, c)
    elif name == "cloud":
        draw_cloud(p, size, c)
    p.end()
    return im


def icon(name, size, colours=None):
    return QIcon(QPixmap.fromImage(image(name, size, colours)))


def pixmap(name, size, colours=None):
    return QPixmap.fromImage(image(name, size, colours))


def app_icon():
    return appicon.qicon()
