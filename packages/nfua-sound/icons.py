"""Device pictures drawn with QPainter on a 32-unit grid (any size): speakers, headphones,
headset, HDMI monitor, digital (S/PDIF) output, line out / line in jacks, microphone; the
status badges (default tick, disabled, unplugged), the app icon (speaker with waves) and the
small speaker / muted glyph of the Levels tab. Device colours are the same in both modes (as
the classic icons); only `glyph` colours come from the mode's table."""

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

GREY_D, GREY, GREY_L, CONE = "#3c3f44", "#6b7078", "#b9bec6", "#2a2c30"
BLUE, GREEN, RED = "#1e88e5", "#2e9a38", "#e81123"
NAMES = ("speakers", "headphones", "headset", "hdmi", "digital", "line", "linein", "mic", "app", "phone")


def _p(img):
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    s = img.width() / 32.0
    p.scale(s, s)
    return p


def _blank(size):
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    return img


def _speaker_box(p, x, y, w, h):
    p.setPen(QPen(QColor(GREY_D), 0.8))
    p.setBrush(QColor(GREY))
    p.drawRoundedRect(QRectF(x, y, w, h), 1.5, 1.5)
    p.setBrush(QColor(CONE))
    p.setPen(QPen(QColor(GREY_L), 0.8))
    r = w * 0.36
    p.drawEllipse(QPointF(x + w / 2, y + h * 0.66), r, r)
    p.drawEllipse(QPointF(x + w / 2, y + h * 0.24), r * 0.45, r * 0.45)


def _waves(p, x, y, n, colour=BLUE):
    p.setBrush(Qt.BrushStyle.NoBrush)
    for i in range(n):
        p.setPen(QPen(QColor(colour), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        r = 3.5 + 3.5 * i
        p.drawArc(QRectF(x - r, y - r, 2 * r, 2 * r), -45 * 16, 90 * 16)


def draw(name, size, glyph="#e6e6e6"):
    img = _blank(size)
    p = _p(img)
    if name == "speakers":
        _speaker_box(p, 3, 5, 11, 22)
        _speaker_box(p, 18, 5, 11, 22)
    elif name in ("headphones", "headset"):
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(GREY_D), 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawArc(QRectF(5, 4, 22, 24), 0, 180 * 16)
        p.setPen(QPen(QColor(GREY_D), 0.8))
        p.setBrush(QColor(GREY))
        p.drawRoundedRect(QRectF(3, 15, 7, 12), 2.5, 2.5)
        p.drawRoundedRect(QRectF(22, 15, 7, 12), 2.5, 2.5)
        if name == "headset":
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(GREY_D), 1.6))
            p.drawArc(QRectF(6, 14, 14, 15), 180 * 16, 90 * 16)
            p.setBrush(QColor(GREY_D))
            p.drawEllipse(QPointF(14, 28.5), 1.8, 1.8)
    elif name == "hdmi":
        p.setPen(QPen(QColor(GREY_D), 0.8))
        p.setBrush(QColor(GREY_D))
        p.drawRoundedRect(QRectF(2, 5, 28, 18), 1.2, 1.2)
        p.setBrush(QColor("#4aa3f0"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRect(QRectF(4, 7, 24, 14))
        p.setBrush(QColor(GREY))
        p.drawRect(QRectF(14, 23, 4, 4))
        p.drawRoundedRect(QRectF(9, 27, 14, 2.4), 1, 1)
    elif name == "digital":
        p.setPen(QPen(QColor(GREY_D), 0.8))
        p.setBrush(QColor(GREY))
        p.drawRoundedRect(QRectF(4, 8, 24, 16), 2, 2)
        p.setBrush(QColor(CONE))
        p.drawRect(QRectF(10, 12, 12, 8))
        p.setBrush(QColor(RED))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(16, 16), 2.2, 2.2)
    elif name in ("line", "linein"):
        p.setPen(QPen(QColor(GREY_D), 0.8))
        p.setBrush(QColor(GREY_L))
        p.drawRoundedRect(QRectF(3, 13, 12, 6), 1.2, 1.2)               # plug body
        p.setBrush(QColor(GREY))
        p.drawRect(QRectF(15, 14.5, 9, 3))                               # sleeve
        p.setBrush(QColor("#c9a227"))
        p.drawRect(QRectF(24, 15, 4, 2))                                 # tip
        p.setBrush(QColor("#2e9a38" if name == "line" else "#1e88e5"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRect(QRectF(5, 13, 3, 6))
        p.setPen(QPen(QColor(GREY_D), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(3, 16), QPointF(0.5, 16))
    elif name == "mic":
        p.setPen(QPen(QColor(GREY_D), 0.8))
        p.setBrush(QColor(GREY))
        p.drawRoundedRect(QRectF(11, 2, 10, 17), 5, 5)
        p.setPen(QPen(QColor(GREY_L), 0.7))
        for yy in (6, 9, 12):
            p.drawLine(QPointF(12.5, yy), QPointF(19.5, yy))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(GREY_D), 1.8))
        p.drawArc(QRectF(7.5, 6, 17, 17), 180 * 16, 180 * 16)
        p.drawLine(QPointF(16, 23), QPointF(16, 28))
        p.drawLine(QPointF(11, 28.5), QPointF(21, 28.5))
    elif name == "phone":
        path = QPainterPath()
        path.moveTo(6, 10)
        path.cubicTo(6, 4, 26, 4, 26, 10)
        path.lineTo(26, 14)
        path.lineTo(20, 14)
        path.lineTo(20, 11)
        path.cubicTo(18, 9.5, 14, 9.5, 12, 11)
        path.lineTo(12, 14)
        path.lineTo(6, 14)
        path.closeSubpath()
        p.setPen(QPen(QColor(GREY_D), 0.8))
        p.setBrush(QColor(GREY))
        p.drawPath(path)
        p.drawRoundedRect(QRectF(8, 16, 16, 12), 2, 2)
        p.setBrush(QColor(GREY_L))
        for i in range(3):
            for j in range(2):
                p.drawRect(QRectF(10.5 + i * 4, 18.5 + j * 4, 2.5, 2.5))
    elif name == "app":
        p.setPen(QPen(QColor(GREY_D), 0.8))
        p.setBrush(QColor(GREY_L))
        p.drawPolygon(QPolygonF([QPointF(3, 12), QPointF(9, 12), QPointF(17, 5), QPointF(17, 27),
                                 QPointF(9, 20), QPointF(3, 20)]))
        _waves(p, 18, 16, 3)
    p.end()
    return img


def badge(img, kind):
    """The classic small overlay at the bottom right: default (green tick), disabled (grey arrow
    down), unplugged (red arrow down)."""
    out = img.copy()
    p = _p(out)
    col = {"default": GREEN, "disabled": "#7a7a7a", "unplugged": RED}[kind]
    p.setPen(QPen(QColor("#ffffff"), 1.0))
    p.setBrush(QColor(col))
    p.drawEllipse(QPointF(25, 25), 6.5, 6.5)
    p.setPen(QPen(QColor("#ffffff"), 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    if kind == "default":
        p.drawPolyline(QPolygonF([QPointF(21.8, 25.2), QPointF(24.2, 27.6), QPointF(28.4, 22.6)]))
    else:
        p.drawLine(QPointF(25, 21.5), QPointF(25, 28.2))
        p.drawPolyline(QPolygonF([QPointF(22, 25.5), QPointF(25, 28.5), QPointF(28, 25.5)]))
    p.end()
    return out


def device_pixmap(name, size, status=None):
    img = draw(name if name in NAMES else "speakers", size)
    if status == "Default Device":
        img = badge(img, "default")
    elif status == "Disabled":
        img = badge(img, "disabled")
    elif status == "Not plugged in":
        img = badge(img, "unplugged")
    return QPixmap.fromImage(img)


def speaker_glyph(size, colour, muted):
    """The small speaker of the Levels tab; muted: with a red no-entry sign."""
    img = _blank(size)
    p = _p(img)
    p.setPen(QPen(QColor(colour), 1.4))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolygon(QPolygonF([QPointF(4, 12), QPointF(10, 12), QPointF(17, 6), QPointF(17, 26),
                             QPointF(10, 20), QPointF(4, 20)]))
    if muted:
        p.setPen(QPen(QColor(RED), 2.2))
        p.drawEllipse(QPointF(24, 22), 5.5, 5.5)
        p.drawLine(QPointF(20.2, 25.8), QPointF(27.8, 18.2))
    else:
        _waves(p, 18, 16, 2, colour)
    p.end()
    return QPixmap.fromImage(img)


def app_icon():
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(QPixmap.fromImage(draw("app", s)))
    return ic


def chevron_file(size, colour):
    """A small down chevron for the combo boxes, as a file a style sheet can name (one per size
    and colour: Qt caches style sheet images by their url)."""
    import os
    from nfua_common import paths
    base = paths.cache_dir("sound", create=True)               # ~/.cache/nfua/sound (wire.FILES)
    path = os.path.join(base, "chevron-%d-%s.png" % (size, colour.lstrip("#")))
    if not os.path.exists(path):
        img = _blank(size)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        u = size / 16.0
        p.setPen(QPen(QColor(colour), max(1.0, 1.3 * u)))
        p.drawPolyline(QPolygonF([QPointF(4 * u, 6 * u), QPointF(8 * u, 10 * u), QPointF(12 * u, 6 * u)]))
        p.end()
        img.save(path + ".tmp.png", "PNG")
        os.replace(path + ".tmp.png", path)
    return path
