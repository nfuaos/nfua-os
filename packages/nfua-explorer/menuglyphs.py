"""Small monochrome line symbols for the right-click menus, drawn in code (wave B2 M-45).

No picture files: every symbol is a few 1 px lines on a 16 x 16 grid, snapped to whole device
pixels at the scale in force (1, 1.25, 1.5, 1.75, 2 ...), so it stays sharp; the line is thicker
only where the scale reaches 1.75.  The colour is the look's muted menu symbol colour
(`menu_glyph`, disabled rows `disabled`), read when a menu is built, so a menu opened after a
Dark <-> Light switch has the new colours.

    menuglyphs.icon("copy")            QIcon (normal + disabled) of the look in force
    menuglyphs.decorate(menu)          give the known entries of a menu their symbol
                                       (only entries without an icon of their own)
"""
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap

from look import K

GRID = 16
SCALES = (1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0)

# menu entry text -> symbol
FOR_TEXT = {
    "Open in new tab": "new_tab",
    "Open in new window": "new_window",
    "Pin to Quick access": "pin",
    "Pin this folder to Quick access": "pin",
    "Cut": "cut",
    "Copy": "copy",
    "Paste": "paste",
    "Delete": "delete",
    "Rename": "rename",
    "Rename...": "rename",
    "Properties": "properties",
    "Quick Look": "preview",
    "Refresh": "refresh",
    "Set as desktop background": "wallpaper",
    "Convert / Resize image...": "convert",
    "Convert for DaVinci Resolve...": "convert",
}

# menu entry text -> the desktop entries of the program it starts: the entry shows that
# program's own icon (a real app icon, never a symbol of ours)
APP_FOR_TEXT = {
    "Open in Terminal": ("xfce4-terminal.desktop",),
}
_app_icons = {}


def app_icon(text):
    """The own icon of the program the entry `text` starts (APP_FOR_TEXT), or None."""
    if text not in _app_icons:
        found = None
        try:
            import openwith
            for app_id in APP_FOR_TEXT.get(text, ()):
                app = openwith.app_by_id(app_id)
                n = app.icon_name if app is not None else ""
                if n:
                    ic = QIcon(n) if n.startswith("/") else QIcon.fromTheme(n)
                    if not ic.isNull():
                        found = ic
                        break
        except Exception:
            found = None
        _app_icons[text] = found
    return _app_icons[text]


class _Pen:
    """Lines on the 16-unit grid as filled device-pixel bars: a line at grid coordinate g covers
    device pixels [round(g * s), round(g * s) + t)."""

    def __init__(self, p, px, color):
        self.p, self.s, self.c = p, px / GRID, QColor(color)
        self.t = max(1, int(self.s + 0.25))

    def at(self, g):
        return int(round(g * self.s))

    def h(self, x0, x1, y):
        """Horizontal line from grid x0 to x1 (both ends included) at grid y."""
        a, b = self.at(x0), self.at(x1) + self.t
        self.p.fillRect(a, self.at(y), b - a, self.t, self.c)

    def v(self, x, y0, y1):
        a, b = self.at(y0), self.at(y1) + self.t
        self.p.fillRect(self.at(x), a, self.t, b - a, self.c)

    def box(self, x0, y0, x1, y1):
        self.h(x0, x1, y0)
        self.h(x0, x1, y1)
        self.v(x0, y0, y1)
        self.v(x1, y0, y1)

    def fill(self, x0, y0, x1, y1):
        a, b = self.at(x0), self.at(y0)
        self.p.fillRect(a, b, self.at(x1) + self.t - a, self.at(y1) + self.t - b, self.c)

    def line(self, x0, y0, x1, y1):
        """A slanted line (smoothed: only the scissors need one)."""
        self.p.save()
        self.p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(self.c, self.t)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        self.p.setPen(pen)
        h = self.t / 2.0
        self.p.drawLine(QPointF(self.at(x0) + h, self.at(y0) + h), QPointF(self.at(x1) + h, self.at(y1) + h))
        self.p.restore()

    def ring(self, cx, cy, r):
        self.p.save()
        self.p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.p.setPen(QPen(self.c, self.t))
        self.p.setBrush(Qt.BrushStyle.NoBrush)
        h = self.t / 2.0
        d = self.at(r) * 2
        self.p.drawEllipse(QRectF(self.at(cx) - self.at(r) + h, self.at(cy) - self.at(r) + h, d, d))
        self.p.restore()


def _new_tab(g):
    g.box(1, 4, 14, 13)            # the window
    g.h(1, 6, 2)                   # its tab sticking out on top
    g.v(1, 2, 4)
    g.v(6, 2, 4)
    g.h(7, 11, 8)                  # a small plus: "new"
    g.v(9, 6, 10)


def _new_window(g):
    g.h(4, 14, 1)                  # the window behind: top and right edge only
    g.v(14, 1, 10)
    g.h(12, 14, 10)
    g.v(4, 1, 3)
    g.box(1, 4, 11, 14)            # the new window in front, with its title bar
    g.h(1, 11, 6)


def _pin(g):
    g.box(5, 1, 10, 6)             # the head
    g.h(3, 12, 7)                  # the plate
    g.v(7, 8, 14)                  # the needle


def _cut(g):
    g.ring(4, 12, 2)
    g.ring(11, 12, 2)
    g.line(5, 10, 10, 1)
    g.line(10, 10, 5, 1)


def _copy(g):
    g.h(5, 14, 1)                  # the copy behind: only what the front page leaves free
    g.v(14, 1, 10)
    g.h(11, 14, 10)
    g.v(5, 1, 4)
    g.box(2, 4, 11, 14)            # the front page
    g.h(4, 8, 7)
    g.h(4, 9, 9)
    g.h(4, 7, 11)


def _paste(g):
    g.box(2, 3, 13, 14)            # the clipboard
    g.fill(5, 1, 10, 4)            # its clip
    g.h(5, 10, 8)
    g.h(5, 9, 10)


def _delete(g):
    g.h(1, 14, 3)                  # the lid
    g.h(5, 10, 1)                  # its handle
    g.v(5, 1, 3)
    g.v(10, 1, 3)
    g.h(3, 12, 14)                 # the can
    g.v(3, 3, 14)
    g.v(12, 3, 14)
    g.v(6, 6, 11)
    g.v(9, 6, 11)


def _rename(g):
    g.h(1, 9, 4)                   # the name field, open on the right where the cursor stands
    g.h(1, 9, 11)
    g.v(1, 4, 11)
    g.h(13, 14, 4)
    g.h(13, 14, 11)
    g.v(14, 4, 11)
    g.v(11, 2, 13)                 # the text cursor
    g.h(10, 12, 1)
    g.h(10, 12, 14)
    g.h(3, 7, 7)                   # the name in it


def _properties(g):
    g.box(2, 1, 13, 14)            # a sheet with rows
    g.fill(4, 4, 5, 5)
    g.h(7, 11, 4)
    g.fill(4, 7, 5, 8)
    g.h(7, 11, 7)
    g.fill(4, 10, 5, 11)
    g.h(7, 11, 10)


def _preview(g):
    g.box(2, 3, 13, 12)            # eye / frame outline (100% pixel-snapped)
    g.box(6, 6, 9, 9)              # lens box
    g.fill(7, 7, 8, 8)             # pupil


def _refresh(g):
    g.h(3, 11, 2)                  # top bar
    g.v(2, 3, 12)                  # left bar
    g.h(4, 13, 13)                 # bottom bar
    g.v(13, 6, 12)                 # right bar
    g.fill(10, 1, 13, 4)           # top-right arrowhead block


def _wallpaper(g):
    g.box(1, 2, 14, 11)            # monitor frame
    g.h(5, 10, 14)                 # base
    g.v(7, 12, 14)                 # stand
    g.h(3, 12, 9)                  # horizon
    g.fill(4, 4, 6, 6)             # sun block


def _convert(g):
    g.box(1, 4, 10, 13)            # inner frame
    g.h(5, 14, 1)                  # outer resize corner
    g.v(14, 1, 10)
    g.fill(12, 1, 14, 3)


DRAW = {"new_tab": _new_tab, "new_window": _new_window, "pin": _pin, "cut": _cut, "copy": _copy,
        "paste": _paste, "delete": _delete, "rename": _rename, "properties": _properties,
        "preview": _preview, "refresh": _refresh, "wallpaper": _wallpaper, "convert": _convert}
NAMES = tuple(DRAW)


def image(name, px, color):
    """The symbol NAME as a px x px picture in COLOR (device pixels, no scale attached)."""
    img = QImage(px, px, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    DRAW[name](_Pen(p, px, color))
    p.end()
    return img


def icon(name, color=None, disabled=None):
    """QIcon of the symbol in the look's menu symbol colour (and the disabled colour for greyed
    entries), one sharp picture per common scale."""
    color = QColor(color) if color is not None else K.menu_glyph
    disabled = QColor(disabled) if disabled is not None else K.disabled
    ic = QIcon()
    for s in SCALES:
        px = int(round(GRID * s))
        for mode, c in ((QIcon.Mode.Normal, color), (QIcon.Mode.Disabled, disabled)):
            pm = QPixmap.fromImage(image(name, px, c))
            pm.setDevicePixelRatio(s)
            ic.addPixmap(pm, mode)
    return ic


def key_of(action):
    return action.text().replace("&&", "\0").replace("&", "").replace("\0", "&").strip()


def decorate(menu):
    """Give the entries of `menu` that have a symbol here (FOR_TEXT) and no icon of their own
    their symbol, and entries that start a program (APP_FOR_TEXT) that program's own icon.
    Submenus are left as they are, and so is a menu marked `plain_entries` (the Desktop's
    background menu: only Display settings and Personalize carry icons there)."""
    if menu.property("plain_entries"):
        return menu
    cache = {}
    for a in menu.actions():
        if a.isSeparator() or a.menu() is not None or not a.icon().isNull():
            continue
        text = key_of(a)
        if text in APP_FOR_TEXT:
            ic = app_icon(text)
            if ic is not None:
                a.setIcon(ic)
            continue
        name = FOR_TEXT.get(text)
        if name is None:
            continue
        if name not in cache:
            cache[name] = icon(name)
        a.setIcon(cache[name])
        a.setProperty("menu_glyph", name)
    return menu
