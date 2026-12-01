"""Icons by slot (assets/slots.json, nfua_common.assets): the toolbar glyphs, the disk / volume /
CD-ROM icons of the lists and the disk map, the protected-lock badge, the drop-down arrow and the
app icon (the user's set picture carried in icons/app: appicon.py). A slot the user assigned a picture to shows that picture; every other slot is drawn
here in code on a 16 x 16 grid scaled to the asked size."""
import os

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (QColor, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
                         QPixmap, QPolygonF)

_cache = {}
_SLOTS = []
HERE = os.path.dirname(os.path.realpath(__file__))


def slots():
    """The app's icon slots (assets/slots.json), loaded once."""
    if not _SLOTS:
        from nfua_common import assets
        _SLOTS.append(assets.load(os.path.join(HERE, "assets", "slots.json")))
    return _SLOTS[0]


def slot_image(sid, size, colour=None):
    """QImage of SIZE px for a slot the user assigned a picture to; None = draw our own."""
    try:
        r = slots().resolve(sid, size)
    except (OSError, ValueError, KeyError, ImportError):
        return None
    if r.kind == "none":
        return None
    from nfua_common.qt import assets as qassets
    pm = qassets.pixmap(r, size, colour)
    return None if pm.isNull() else pm.toImage()


def _p(img, size, grid=16.0):
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(size / grid, size / grid)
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


def _blank(size):
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    return img


def _drive(p, y=4.5, h=7.5):
    """A hard disk seen from the front: grey case, darker front strip, green light."""
    g = QLinearGradient(0, y, 0, y + h)
    g.setColorAt(0, QColor("#e4e7ea"))
    g.setColorAt(1, QColor("#9aa3ad"))
    p.setPen(_pen("#5d6670", 0.8))
    p.setBrush(g)
    p.drawRoundedRect(QRectF(0.9, y, 14.2, h), 1.2, 1.2)
    _rect(p, 1.6, y + h - 2.8, 12.8, 2.0, "#5d6670")
    _rect(p, 11.6, y + h - 2.3, 1.8, 1.0, "#57d364")


def draw(key, p):
    if key == "disk":
        _drive(p)
    elif key == "volume":
        _drive(p, 5.5, 7)
        _rect(p, 2.4, 3.0, 11.2, 1.6, "#3a8fd8")
    elif key == "cdrom":
        _drive(p, 6.5, 6.5)
        _rect(p, 2.5, 8.2, 8, 1.2, "#3b3f45")
    elif key == "removable":
        _rect(p, 4.5, 1, 7, 6, "#c9ced4", "#5d6670", 0.8)
        _drive(p, 6, 8)


def image(key, size):
    """Slot diskmgmt.<key> (app, disk, volume, cdrom, removable)."""
    if key == "app":                     # the user's set picture carried in icons/app (appicon.py)
        import appicon
        return appicon.image(size)
    own = slot_image("diskmgmt." + key, size)
    if own is not None:
        return own
    img = _blank(size)
    p = _p(img, size)
    draw(key, p)
    p.end()
    return img


def _lock(p):
    """A padlock filling the 16 grid."""
    _rect(p, 2.5, 7.0, 11, 8.5, "#f2c94c", "#7a5c00", 1.0)
    p.setPen(_pen("#7a5c00", 1.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QRectF(4.6, 1.2, 6.8, 11), 0, 180 * 16)
    _rect(p, 7.2, 9.6, 1.6, 3.2, "#7a5c00")


def lock_image(size):
    """Slot diskmgmt.lock."""
    own = slot_image("diskmgmt.lock", size)
    if own is not None:
        return own
    img = _blank(size)
    p = _p(img, size)
    _lock(p)
    p.end()
    return img


def lock_badge(img, size):
    """A small padlock in the lower right corner: a protected volume or disk."""
    own = slot_image("diskmgmt.lock", max(8, size // 2))
    if own is not None:
        p = QPainter(img)
        p.drawImage(size - own.width(), size - own.height(), own)
        p.end()
        return img
    p = _p(img, size)
    p.translate(8.5, 7.5)
    p.scale(0.47, 0.53)
    _lock(p)
    p.end()
    return img


def icon(key, size, locked=False):
    k = (key, size, locked)
    ic = _cache.get(k)
    if ic is None:
        img = image(key, size)
        if locked:
            lock_badge(img, size)
        ic = QIcon(QPixmap.fromImage(img))
        _cache[k] = ic
    return ic


def app_icon():
    import appicon
    return appicon.qicon()


# ------------------------------------------------------------------ toolbar glyphs
def glyph(key, size, enabled=True):
    import look
    k = ("g", key, size, enabled, look.MODE["now"])
    ic = _cache.get(k)
    if ic is not None:
        return ic
    c = look.C
    on = enabled
    own = slot_image("diskmgmt.tool-" + key, size, c["glyph"] if on else c["glyph_off"])
    if own is not None:
        ic = QIcon(QPixmap.fromImage(own))
        _cache[k] = ic
        return ic
    img = _blank(size)
    p = _p(img, size)
    col = c["glyph"] if on else c["glyph_off"]
    blue = c["glyph_blue"] if on else c["glyph_blue_off"]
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
    elif key == "console":
        _rect(p, 1, 2, 14, 12, c["glyph_paper"] if on else c["glyph_paper_off"], col, 0.8)
        _rect(p, 1, 2, 5, 12, c["glyph_box"], col, 0.8)
    elif key == "refresh":
        p.setPen(_pen(blue, 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(2.5, 2.5, 11, 11), 60 * 16, 290 * 16)
        _poly(p, [(9.2, 0.6), (13.6, 3.2), (9.4, 6.0)], blue)
    p.end()
    ic = QIcon(QPixmap.fromImage(img))
    _cache[k] = ic
    return ic


def down_arrow_png(path, size, color):
    """Slot diskmgmt.drop-down (the arrow of the drop-down lists)."""
    own = slot_image("diskmgmt.drop-down", size, color)
    if own is not None:
        own.save(path)
        return path
    img = _blank(size)
    p = _p(img, size)
    p.setPen(_pen(color, 1.0))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolyline(QPolygonF([QPointF(4, 6), QPointF(8, 10), QPointF(12, 6)]))
    p.end()
    img.save(path)
    return path
