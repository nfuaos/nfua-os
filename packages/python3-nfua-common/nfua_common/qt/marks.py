"""The tick and the radio dot for check boxes and radio buttons, as picture files a style
sheet can name (0.1.20; the accent form and for_sheet since 0.1.21).

    from nfua_common import theme
    from nfua_common.qt import marks
    m = theme.scaled(2)                                   # a model B app at 200 %
    c = theme.colours_now("apps")
    qss = theme.style_sheet(scale=2, light=…, indicators=True, **marks.for_sheet(c, m["indicator"]))

A model A app (Qt scales) passes the logical size (13): every file also gets an `@2x` twin,
which Qt takes on a 200 % screen. The files are drawn once per size and colour into
`$XDG_CACHE_HOME/nfua/common/marks` (another folder: `folder=`); drawing needs a
QGuiApplication. The drawing is the Event Viewer's, on its 12 px grid, scaled to the size.
"""

import os

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF

NAMES = ("check", "dot", "up", "down")       # up / down: the spin box arrows (0.2.6)
VERSION = 2                                    # part of the file name: a changed drawing gets new files


def folder():
    from nfua_common import legacy
    return os.path.join(legacy.xdg_dir("cache", "nfua/common"), "marks")


def image(name, size, colour, ratio=1):
    """The mark as a QImage of (size * ratio) pixels square, transparent around it."""
    if name not in NAMES:
        raise ValueError("marks.image: name must be one of %s, not %r" % (", ".join(NAMES), name))
    if name in ("up", "down"):
        return _arrow(name, int(size), colour, ratio)      # size = the arrow's height (half its width)
    n = max(5, int(size))
    px = int(round(n * ratio))
    img = QImage(px, px, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(px / 12.0, px / 12.0)                # the Event Viewer's 12 px grid
    if name == "check":
        p.setPen(QPen(QColor(colour), 1.4))
        p.drawPolyline(QPolygonF([QPointF(2.5, 6.2), QPointF(5.0, 8.6), QPointF(9.6, 3.4)]))
    else:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(colour))
        p.drawEllipse(QPointF(6.0, 6.0), 3.2, 3.2)
    p.end()
    return img


def _arrow(name, half, colour, ratio):
    """A solid triangle pointing up / down: HALF rows high, 2 * HALF wide (times RATIO), each
    row one pixel narrower on each side, the tip 2 px wide: hard edges (the Clock / Backup
    sweep's drawing, 2026-11-19)."""
    h = max(2, int(round(half * ratio)))
    img = QImage(2 * h, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    col = QColor(colour)
    for row in range(h):
        k = row if name == "up" else h - 1 - row
        for x in range(h - 1 - k, h + 1 + k):
            img.setPixelColor(x, row, col)
    return img


def _file(name, size, colour, base):
    stem = os.path.join(base, "%s-%s-%d-v%d" % (name, str(colour).lstrip("#").lower(), int(size), VERSION))
    for ratio, suffix in ((1, ""), (2, "@2x")):
        path = stem + suffix + ".png"
        if not os.path.exists(path):
            tmp = "%s.%d.tmp" % (path, os.getpid())
            if not image(name, size, colour, ratio).save(tmp, "PNG"):
                raise OSError("marks: could not write %s" % tmp)
            os.replace(tmp, path)
    return stem + ".png"


def files(size, colour, folder=None, dot_colour=None):
    """{"check": path, "dot": path}: picture files of `size` pixels, the tick in `colour`, the
    dot in `dot_colour` (default: `colour`), drawn when missing (with an @2x twin). The paths
    can go straight into `url(...)`."""
    base = folder or globals()["folder"]()
    os.makedirs(base, exist_ok=True)
    return {"check": _file("check", size, colour, base), "dot": _file("dot", size, dot_colour or colour, base)}


def for_sheet(c, size, form="accent", folder=None):
    """The pictures `theme.indicator_qss` / `style_sheet(indicators=True)` want, as keyword
    arguments: form "accent" -> {"check": white tick (accent_text), "dot": accent dot,
    "dot_disabled": dot in box_disabled}; form "plain" -> {"check", "dot"} in field_text."""
    from nfua_common import theme
    c = dict(theme.DARK, **c)
    if form == "plain":
        return files(size, c["field_text"], folder)
    if form != "accent":
        raise ValueError("marks.for_sheet: form must be 'accent' or 'plain', not %r" % (form,))
    out = files(size, c["accent_text"], folder, dot_colour=c["accent"])
    out["dot_disabled"] = files(size, c["box_disabled"], folder)["dot"]
    return out


def arrows(c, half, folder=None):
    """The pictures `theme.spinbox_qss` wants (0.2.6), HALF px high, twice as wide: {"up", "down"} in the text colour,
    {"up_off", "down_off"} in text_disabled (a box that is off, or a value at its end)."""
    from nfua_common import theme
    c = dict(theme.DARK, **c)
    base = folder or globals()["folder"]()
    os.makedirs(base, exist_ok=True)
    return {"up": _file("up", half, c["text"], base), "down": _file("down", half, c["text"], base),
            "up_off": _file("up", half, c["text_disabled"], base), "down_off": _file("down", half, c["text_disabled"], base)}
