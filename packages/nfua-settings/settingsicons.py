"""Settings' own icons, drawn (iconlook.py holds the look, the accent and the maps without Qt).

    pixmap(name, px, dpr)        the icon with currentColor = the accent, rendered by Qt's SVG image reader
                                 straight at the device size (px x dpr), never scaled; cached per
                                 (look, name, device size, colour)
    Icon(name, fallback_code, px)   a widget: that picture, or the old glyph when the set has no such icon;
                                 every Icon repaints when the look or the accent changes
"""
import os
import weakref

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt
from PyQt6.QtGui import QImageReader, QPainter, QPixmap
from PyQt6.QtWidgets import QWidget

import controls
from iconlook import *  # noqa: F401,F403  (style, set_style, accent, set_accent, maps ...)
from iconlook import FOLDER, accent, on_change, style
from nfua_common import theme

_cache = {}
_icons = weakref.WeakSet()


# ------------------------------------------------------------------ drawing
def path(name, look=None):
    return os.path.join(FOLDER, look or style(), name + ".svg")


def pixmap(name, px, dpr, colour=None, look=None):
    """The icon at px logical pixels for a screen of dpr, in COLOUR (default: the accent); a null QPixmap when
    the set has no such icon or it cannot be drawn."""
    look = look or style()
    colour = colour or accent()
    dev = max(1, int(round(px * dpr)))
    key = (look, name, dev, colour)
    if key in _cache:
        return _cache[key]
    pm = QPixmap()
    try:
        with open(path(name, look), encoding="utf-8") as f:
            data = f.read().replace("currentColor", colour).encode("utf-8")
    except OSError:
        data = None
    if data:
        buf = QBuffer()
        buf.setData(QByteArray(data))
        buf.open(QIODevice.OpenModeFlag.ReadOnly)
        reader = QImageReader(buf, b"svg")
        reader.setScaledSize(QSize(dev, dev))
        img = reader.read()
        if not img.isNull():
            pm = QPixmap.fromImage(img)
            pm.setDevicePixelRatio(dpr)
    _cache[key] = pm
    return pm


def _repaint():
    for w in list(_icons):
        try:
            w.update()
        except RuntimeError:
            pass


on_change(_repaint)


_watching = [False]


def watch():
    """Follow an accent changed by another program (the library's theme-file watch)."""
    if _watching[0] or not hasattr(theme, "on_change"):
        return
    _watching[0] = True
    try:
        import iconlook
        theme.on_change(lambda *_a: iconlook.changed())
    except Exception:
        _watching[0] = False


class Icon(QWidget):
    """One of Settings' icons at px (a cell of px + 2, as the glyphs had); the old glyph when there is none."""

    def __init__(self, name, code, px=16, colour_role="s_text", parent=None):
        super().__init__(parent)
        self.name, self.code, self.px, self.role = name, code, px, colour_role
        self.setFixedSize(px + 2, px + 2)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        _icons.add(self)

    def drawn(self):
        """The picture this widget paints now (None: the glyph)."""
        if not self.name:
            return None
        pm = pixmap(self.name, self.px, self.devicePixelRatioF())
        return None if pm.isNull() else pm

    def paintEvent(self, _):
        pm = self.drawn()
        p = QPainter(self)
        dpr = self.devicePixelRatioF()
        if pm is not None:                           # on whole device pixels: the file's pixels as rendered
            dev = QPixmap(pm)
            dev.setDevicePixelRatio(1.0)
            p.scale(1 / dpr, 1 / dpr)
            p.drawPixmap((int(self.width() * dpr) - dev.width()) // 2, (int(self.height() * dpr) - dev.height()) // 2, dev)
            return
        colour = accent() if self.role == "accent" else self.role       # "accent": the same colour as the pictures
        g = controls.glyph_pixmap(self.code, self.px, colour, dpr, (self.width(), self.height()))
        if g is None:
            return
        x = (int(self.width() * dpr) - g.width()) // 2
        y = (int(self.height() * dpr) - g.height()) // 2
        p.scale(1 / dpr, 1 / dpr)
        p.drawPixmap(x, y, g)
