"""Glyphs drawn with QPainter (no image files): folder, shared folder, person, people (Everyone),
the warning and info signs, the profile chevron; the admin shield is the library's picture. Colours
come from look.C, so they follow dark / light. Sizes are device pixels (model B) unless a ratio is given."""

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

import sharelook as look


def _pm(n, ratio=1.0):
    pm = QPixmap(int(round(n * ratio)), int(round(n * ratio)))
    pm.fill(Qt.GlobalColor.transparent)
    pm.setDevicePixelRatio(ratio)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    return pm, p


def _c(role):
    return QColor(look.C[role])


def paint_folder(p, r):
    x, y, w, h = r.x(), r.y(), r.width(), r.height()
    back = QPainterPath()
    back.moveTo(x + w * 0.04, y + h * 0.22)
    back.lineTo(x + w * 0.38, y + h * 0.22)
    back.lineTo(x + w * 0.46, y + h * 0.30)
    back.lineTo(x + w * 0.96, y + h * 0.30)
    back.lineTo(x + w * 0.96, y + h * 0.86)
    back.lineTo(x + w * 0.04, y + h * 0.86)
    back.closeSubpath()
    p.setPen(QPen(_c("folder_dark"), max(1.0, w / 32)))
    p.setBrush(_c("folder_back"))
    p.drawPath(back)
    front = QRectF(x + w * 0.04, y + h * 0.38, w * 0.92, h * 0.48)
    p.setBrush(_c("folder"))
    p.drawRect(front)


def paint_person(p, r, colour="person", dark="person_dark"):
    x, y, w, h = r.x(), r.y(), r.width(), r.height()
    p.setPen(QPen(_c(dark), max(1.0, w / 24)))
    p.setBrush(_c(colour))
    p.drawEllipse(QRectF(x + w * 0.30, y + h * 0.06, w * 0.40, h * 0.40))
    body = QPainterPath()
    body.moveTo(x + w * 0.08, y + h * 0.96)
    body.cubicTo(x + w * 0.08, y + h * 0.52, x + w * 0.92, y + h * 0.52, x + w * 0.92, y + h * 0.96)
    body.closeSubpath()
    p.drawPath(body)


def folder(n, ratio=1.0):
    pm, p = _pm(n, ratio)
    paint_folder(p, QRectF(0, 0, n, n))
    p.end()
    return pm


def shared_folder(n, ratio=1.0):
    pm, p = _pm(n, ratio)
    paint_folder(p, QRectF(0, 0, n, n))
    paint_person(p, QRectF(n * 0.02, n * 0.50, n * 0.32, n * 0.48))
    paint_person(p, QRectF(n * 0.22, n * 0.54, n * 0.30, n * 0.45))
    p.end()
    return pm


def person(n, ratio=1.0):
    pm, p = _pm(n, ratio)
    paint_person(p, QRectF(n * 0.12, n * 0.04, n * 0.76, n * 0.92))
    p.end()
    return pm


def people(n, ratio=1.0):
    pm, p = _pm(n, ratio)
    paint_person(p, QRectF(n * 0.00, n * 0.08, n * 0.62, n * 0.84), "person_dark", "person_dark")
    paint_person(p, QRectF(n * 0.36, n * 0.18, n * 0.62, n * 0.80))
    p.end()
    return pm


def shield(n, ratio=1.0):
    """The "needs admin rights" marker (n logical px at RATIO): the library's shared slot
    symbol.admin-shield (nfua_common 0.2.11, the user's NFUA shield), the exact PNG for the device
    size when the set has it."""
    from PyQt6.QtCore import QSize
    from nfua_common.qt import assets as qassets
    dev = max(1, int(round(n * ratio)))
    pm = qassets.admin_shield_icon().pixmap(QSize(dev, dev), 1.0)
    pm.setDevicePixelRatio(ratio)
    return pm


def warning(n, ratio=1.0):
    pm, p = _pm(n, ratio)
    w = float(n)
    tri = QPolygonF([QPointF(w * 0.5, w * 0.06), QPointF(w * 0.97, w * 0.92), QPointF(w * 0.03, w * 0.92)])
    p.setPen(QPen(QColor("#8a6100"), max(1.0, w / 20)))
    p.setBrush(QColor("#f7c600"))
    p.drawPolygon(tri)
    p.setPen(QPen(QColor("#000000"), max(1.5, w / 9), cap=Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(w * 0.5, w * 0.36), QPointF(w * 0.5, w * 0.62))
    p.drawPoint(QPointF(w * 0.5, w * 0.78))
    p.end()
    return pm


def error(n, ratio=1.0):
    pm, p = _pm(n, ratio)
    w = float(n)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#e81123"))
    p.drawEllipse(QRectF(w * 0.04, w * 0.04, w * 0.92, w * 0.92))
    p.setPen(QPen(QColor("#ffffff"), max(1.5, w / 8), cap=Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(w * 0.33, w * 0.33), QPointF(w * 0.67, w * 0.67))
    p.drawLine(QPointF(w * 0.67, w * 0.33), QPointF(w * 0.33, w * 0.67))
    p.end()
    return pm


def info(n, ratio=1.0):
    pm, p = _pm(n, ratio)
    w = float(n)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#1a73d9"))
    p.drawEllipse(QRectF(w * 0.04, w * 0.04, w * 0.92, w * 0.92))
    p.setPen(QPen(QColor("#ffffff"), max(1.5, w / 8), cap=Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(w * 0.5, w * 0.45), QPointF(w * 0.5, w * 0.74))
    p.drawPoint(QPointF(w * 0.5, w * 0.28))
    p.end()
    return pm


def chevron(n, up, ratio=1.0):
    """The round arrow button of a Control Panel profile header (collapsible expander)."""
    pm, p = _pm(n, ratio)
    w = float(n)
    p.setPen(QPen(_c("cp_dim"), max(1.0, w / 16)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QRectF(w * 0.06, w * 0.06, w * 0.88, w * 0.88))
    p.setPen(QPen(_c("cp_text"), max(1.0, w / 10)))
    if up:
        pts = [QPointF(w * 0.30, w * 0.58), QPointF(w * 0.5, w * 0.38), QPointF(w * 0.70, w * 0.58)]
    else:
        pts = [QPointF(w * 0.30, w * 0.42), QPointF(w * 0.5, w * 0.62), QPointF(w * 0.70, w * 0.42)]
    p.drawPolyline(QPolygonF(pts))
    p.end()
    return pm


def arrow_file(direction, colour, n):
    """A small chevron as a PNG file (style sheets need a file): combo box and spin box arrows."""
    import os
    from PyQt6.QtGui import QImage
    d = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache"),
                     "nfua", "sharing")
    path = os.path.join(d, "arrow-%s-%s-%d.png" % (direction, colour.lstrip("#"), n))
    if os.path.exists(path):
        return path
    os.makedirs(d, exist_ok=True)
    img = QImage(n, n, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(QPen(QColor(colour), max(1.0, n / 9.0)))
    w = float(n)
    if direction == "down":
        pts = [QPointF(w * 0.2, w * 0.36), QPointF(w * 0.5, w * 0.66), QPointF(w * 0.8, w * 0.36)]
    else:
        pts = [QPointF(w * 0.2, w * 0.64), QPointF(w * 0.5, w * 0.34), QPointF(w * 0.8, w * 0.64)]
    p.drawPolyline(QPolygonF(pts))
    p.end()
    tmp = path + ".%d.tmp" % os.getpid()
    img.save(tmp, "PNG")
    os.replace(tmp, path)
    return path


def _appicon():
    """appicon.py of this folder under a name of its own: these modules also run inside the
    Explorer (explorer_hook), whose folders come first on its path."""
    import importlib.util
    import os
    import sys
    m = sys.modules.get("nfua_sharing_appicon")
    if m is None:
        here = os.path.dirname(os.path.realpath(__file__))
        spec = importlib.util.spec_from_file_location("nfua_sharing_appicon", os.path.join(here, "appicon.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        sys.modules["nfua_sharing_appicon"] = m
    return m


def app_icon():
    """The app icon (slot sharing.app): the user's set picture carried in icons/app."""
    return _appicon().qicon()


def png_bytes(pm):
    from PyQt6.QtCore import QBuffer, QIODevice
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    pm.save(buf, "PNG")
    return bytes(buf.data())





def live(widget, draw):
    """Draw now and again after every dark / light switch (redraw_all, called by the app's restyle):
    the glyphs take look.C at the moment they are painted, so a picture made once kept the old look
    (a white chevron on the light Control Panel page, pale people on the light list). DRAW is kept on
    the widget's own wrapper; a deleted widget simply is no longer listed."""
    widget._nfua_redraw = draw
    draw()
    return widget


def redraw_all():
    """Call every live() drawer of every widget that still exists."""
    from PyQt6.QtWidgets import QApplication
    n = 0
    for w in QApplication.allWidgets():
        fn = getattr(w, "_nfua_redraw", None)
        if fn is not None:
            try:
                fn()
                n += 1
            except RuntimeError:              # a child of it was deleted meanwhile
                pass
    return n
