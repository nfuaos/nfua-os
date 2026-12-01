"""Icons: the programs' own icons (from the icon theme or a file), and the few drawn ones
(the app icon, a plain program icon, the shield, toolbar glyphs). No image files of our own.

Every drawn picture is an icon SLOT of assets/slots.json (nfua_common.assets): when the user has
assigned a picture to the slot, that picture is drawn; otherwise our own drawing below."""

import configparser
import os

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

import wire
from nfua_common import assets
from tools import HOME, sys_path

_cache = {}
_theme_ready = False
_SLOTS = []
SLOT = {"app": "programs.app", "program": "programs.program", "component": "programs.component",
        "shield": "programs.shield", "cpu_gap": "programs.cpu-gap"}


def slots():
    """The app's icon slots (assets/slots.json), loaded once."""
    if not _SLOTS:
        _SLOTS.append(assets.load(os.path.join(wire.HERE, "assets", "slots.json")))
    return _SLOTS[0]


def slot_image(sid, size, colour=None):
    """QImage of SIZE px for a slot the user assigned a picture to; None = draw our own."""
    try:
        r = slots().resolve(sid, size)
    except (OSError, ValueError, KeyError):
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


def _blank(size):
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    return img


def _box(p):
    """The first Uninstall a program picture (2026-11-15, replaced the same day by appicon.py;
    kept for the comparison sheet of make_icons.py)."""
    g = QLinearGradient(QPointF(2, 2), QPointF(11, 14))
    g.setColorAt(0, QColor("#5fb0f0"))
    g.setColorAt(1, QColor("#1f6fc0"))
    p.setPen(_pen("#134f8c", 0.6))
    p.setBrush(g)
    p.drawRect(QRectF(2.5, 1.5, 8.5, 12))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#134f8c"))
    p.drawPolygon(QPolygonF([QPointF(11, 1.5), QPointF(12.6, 2.6), QPointF(12.6, 14.4), QPointF(11, 13.5)]))
    p.setBrush(QColor("#ffffff"))
    p.drawRect(QRectF(4, 3.2, 5.5, 1.2))
    p.setBrush(QColor("#cfe6fb"))
    p.drawRect(QRectF(4, 5.2, 4, 0.9))
    p.setPen(_pen("#8a8f96", 0.5))
    p.setBrush(QColor("#e9edf1"))
    p.drawEllipse(QRectF(7.2, 7.6, 7.6, 7.6))
    p.setBrush(QColor("#9fd0f8"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QRectF(8.6, 9.0, 4.8, 4.8))
    p.setBrush(QColor("#e9edf1"))
    p.drawEllipse(QRectF(10.2, 10.6, 1.6, 1.6))


def _program(p):
    """A plain program: a small window."""
    p.setPen(_pen("#8a8f96", 0.7))
    p.setBrush(QColor("#f2f4f7"))
    p.drawRect(QRectF(1.5, 2.5, 13, 11))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#3a8fd8"))
    p.drawRect(QRectF(1.9, 2.9, 12.2, 2.4))
    p.setBrush(QColor("#c9d1d9"))
    for i, w in enumerate((8, 6, 9)):
        p.drawRect(QRectF(3.2, 6.8 + i * 2.1, w, 0.9))


def _component(p):
    """A system component: a cog-like block."""
    p.setPen(_pen("#6d747c", 0.7))
    p.setBrush(QColor("#aab2bb"))
    p.drawRect(QRectF(3, 3, 10, 10))
    p.setBrush(QColor("#e9edf1"))
    p.drawRect(QRectF(5.5, 5.5, 5, 5))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#6d747c"))
    for x, y in ((7, 1.2), (7, 13), (1.2, 7), (13, 7)):
        p.drawRect(QRectF(x, y, 2, 1.8))


def _shield(p, x=0.0, y=0.0, s=1.0):
    path = QPainterPath()
    path.moveTo(x + 8 * s, y + 1 * s)
    path.lineTo(x + 14 * s, y + 3 * s)
    path.cubicTo(x + 14 * s, y + 9 * s, x + 11.5 * s, y + 13 * s, x + 8 * s, y + 15 * s)
    path.cubicTo(x + 4.5 * s, y + 13 * s, x + 2 * s, y + 9 * s, x + 2 * s, y + 3 * s)
    path.closeSubpath()
    p.setPen(_pen("#1b1b1b", 0.8 * s))
    p.setBrush(QColor("#f2c94c"))
    p.drawPath(path)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#2f80d0"))
    half = QPainterPath()
    half.moveTo(x + 8 * s, y + 1.9 * s)
    half.lineTo(x + 13.1 * s, y + 3.6 * s)
    half.cubicTo(x + 13 * s, y + 8.6 * s, x + 11 * s, y + 12 * s, x + 8 * s, y + 13.9 * s)
    half.closeSubpath()
    p.drawPath(half)


def _cpu_gap(p, x=0.0, y=0.0, s=1.0):
    """A processor chip in warning amber: 'needs a newer processor'."""
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#1b1b1b"))
    for i in range(3):                       # the pins, on all four sides
        o = (4.5 + 2.6 * i) * s
        for r in (QRectF(x + o, y + 1 * s, 1.3 * s, 2 * s), QRectF(x + o, y + 13 * s, 1.3 * s, 2 * s),
                  QRectF(x + 1 * s, y + o, 2 * s, 1.3 * s), QRectF(x + 13 * s, y + o, 2 * s, 1.3 * s)):
            p.drawRect(r)
    p.setPen(_pen("#1b1b1b", 0.9 * s))
    p.setBrush(QColor("#f2994a"))
    p.drawRoundedRect(QRectF(x + 2.8 * s, y + 2.8 * s, 10.4 * s, 10.4 * s), 1.2 * s, 1.2 * s)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#1b1b1b"))
    p.drawRect(QRectF(x + 7.2 * s, y + 4.8 * s, 1.6 * s, 4.2 * s))      # "!"
    p.drawRect(QRectF(x + 7.2 * s, y + 9.8 * s, 1.6 * s, 1.5 * s))


DRAWN = {"app_old": _box, "program": _program, "component": _component, "shield": _shield, "cpu_gap": _cpu_gap}


def image(key, size):
    k = ("i", key, size)
    img = _cache.get(k)
    if img is None and key in SLOT:
        img = slot_image(SLOT[key], size)
        if img is not None:
            _cache[k] = img
    if img is None and key == "app":                 # the app icon: its own module, one grid per size
        import appicon
        img = _cache[k] = appicon.image(size)
    if img is None:
        img = _blank(size)
        p = _p(img, size)
        DRAWN[key](p)
        p.end()
        _cache[k] = img
    return img


def app_icon():
    ic = QIcon()
    for s in (16, 22, 24, 32, 48, 64, 96, 128, 256):
        ic.addPixmap(QPixmap.fromImage(image("app", s)))
    return ic


def glyph(key, size, color="#e6e6e6"):
    k = ("g", key, size, color)
    ic = _cache.get(k)
    if ic is not None:
        return ic
    own = slot_image("programs.glyph-" + key, size, color)
    if own is not None:
        ic = _cache[k] = QIcon(QPixmap.fromImage(own))
        return ic
    img = _blank(size)
    p = _p(img, size)
    if key in ("back", "forward"):
        pts = [(13, 7.4), (5.4, 7.4), (8.4, 4.4), (7.6, 3.6), (3, 8), (7.6, 12.4), (8.4, 11.6), (5.4, 8.6), (13, 8.6)]
        if key == "forward":
            pts = [(16 - x, y) for x, y in pts]
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
    elif key == "up":
        pts = [(7.4, 13), (7.4, 5.4), (4.4, 8.4), (3.6, 7.6), (8, 3), (12.4, 7.6), (11.6, 8.4), (8.6, 5.4), (8.6, 13)]
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
    elif key == "search":
        p.setPen(_pen(color, 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(6.5, 2.5, 7, 7))
        p.drawLine(QPointF(7.4, 8.6), QPointF(2.6, 13.4))
    elif key == "down":
        p.setPen(_pen(color, 1.0))
        p.drawLine(QPointF(4.5, 6.5), QPointF(8, 10))
        p.drawLine(QPointF(8, 10), QPointF(11.5, 6.5))
    elif key == "right":
        p.setPen(_pen(color, 1.0))
        p.drawLine(QPointF(6.5, 4.5), QPointF(10, 8))
        p.drawLine(QPointF(10, 8), QPointF(6.5, 11.5))
    elif key == "view":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        for i in range(4):
            p.drawRect(QRectF(2, 3 + i * 3, 2, 1.4))
            p.drawRect(QRectF(5.5, 3 + i * 3, 8.5, 1.4))
    elif key == "refresh":
        p.setPen(_pen(color, 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(3, 3, 10, 10), 40 * 16, 290 * 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF([QPointF(10.2, 2.2), QPointF(14, 4.2), QPointF(10.4, 6.6)]))
    p.end()
    ic = QIcon(QPixmap.fromImage(img))
    _cache[k] = ic
    return ic


def png_file(key, size, folder, color="#b8b8b8"):
    """A glyph as a PNG file for the style sheet (arrows of menus and headers)."""
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "%s-%d-%s.png" % (key, size, color.lstrip("#")))
    if not os.path.exists(path):
        glyph(key, size, color).pixmap(QSize(size, size)).save(path)
    return path


# ------------------------------------------------------------------ the programs' own icons
def _setup_theme():
    global _theme_ready
    if _theme_ready:
        return
    _theme_ready = True
    data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share")
    paths = [os.path.join(data_home, "icons"), sys_path("/usr/share/icons"), sys_path("/usr/local/share/icons")]
    QIcon.setThemeSearchPaths([p for p in paths if os.path.isdir(p)] + QIcon.themeSearchPaths())
    QIcon.setFallbackSearchPaths([p for p in (os.path.join(data_home, "icons"), os.path.join(data_home, "pixmaps"),
                                              sys_path("/usr/share/pixmaps"),
                                              os.path.join(HOME, ".local/share/Steam/steam/icons"))
                                  if os.path.isdir(p)])
    name = ""
    try:
        cp = configparser.RawConfigParser(strict=False)
        cp.read(os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config"), "qt6ct", "qt6ct.conf"))
        name = cp.get("Appearance", "icon_theme", fallback="")
    except configparser.Error:
        pass
    QIcon.setThemeName(name or "hicolor")


def _file_pixmap(path, size):
    pm = QPixmap(path)
    if pm.isNull():
        return None
    return pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


def program_pixmap(icon, size, system=False):
    """The program's own icon at `size` device pixels; a drawn one when it has none."""
    k = ("p", icon, size, system)
    pm = _cache.get(k)
    if pm is not None:
        return pm
    _setup_theme()
    pm = None
    if icon:
        if icon.startswith("/"):
            pm = _file_pixmap(icon, size) if os.path.isfile(icon) else None
        else:
            ic = QIcon.fromTheme(icon)
            if not ic.isNull():
                got = ic.pixmap(QSize(size, size))
                if not got.isNull():
                    pm = got if got.width() == size else got.scaled(
                        size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            if pm is None:
                for d in QIcon.fallbackSearchPaths():
                    for ext in ("", ".png", ".svg", ".xpm", ".ico"):
                        f = os.path.join(d, icon + ext)
                        if os.path.isfile(f):
                            pm = _file_pixmap(f, size)
                            break
                    if pm is not None:
                        break
    if pm is None:
        pm = QPixmap.fromImage(image("component" if system else "program", size))
    _cache[k] = pm
    return pm


def with_shield(pm):
    """The icon with the small 'protected' shield at its lower right."""
    k = ("s", pm.cacheKey())
    out = _cache.get(k)
    if out is None:
        size = pm.width()
        out = QPixmap(pm)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        s = size * 0.56 / 16.0
        own = slot_image(SLOT["shield"], max(1, round(16 * s)))
        if own is not None:
            p.drawImage(QPointF(size - own.width(), size - own.height()), own)
        else:
            p.translate(size - 16 * s, size - 16 * s)
            _shield(p, 0, 0, s)
        p.end()
        _cache[k] = out
    return out


def with_cpu_gap(pm):
    """The icon with the small 'needs a newer processor' chip at its lower left."""
    k = ("c", pm.cacheKey())
    out = _cache.get(k)
    if out is None:
        size = pm.width()
        out = QPixmap(pm)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        s = size * 0.56 / 16.0
        own = slot_image(SLOT["cpu_gap"], max(1, round(16 * s)))
        if own is not None:
            p.drawImage(QPointF(0, size - own.height()), own)
        else:
            p.translate(0, size - 16 * s)
            _cpu_gap(p, 0, 0, s)
        p.end()
        _cache[k] = out
    return out


def shield_pixmap(size):
    return QPixmap.fromImage(image("shield", size))
