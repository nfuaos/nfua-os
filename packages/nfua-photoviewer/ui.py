"""Look of the viewer: colours, style sheet, icons by slot, bar buttons, the zoom slider.

Same dark colours and menus as the Explorer; every icon is a slot of assets/slots.json (or a shared symbol.* slot
of the library), recoloured to the bar's text colour."""

import math
import os

import wire  # noqa: F401  (finds nfua_common)
import decode as D
from nfua_common import fonts

from PyQt6.QtCore import QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (QColor, QFont, QFontMetrics, QPainter, QPen,
                         QTransform)
from PyQt6.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QToolTip, QWidget

HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- colours: one paired table
# name: (dark, light).  Dark is the look before the dark/light switch existed; light is modelled on
# the classic light look (light-grey picture backdrop, light bars).  Picture
# content never changes; the full-screen / slide-show backdrop and the bubbles drawn over the
# picture (toast, notice, play button) are dark in both modes, as a viewer's chrome usually is.
PAIRS = {
    "bg":        ("#202020", "#e6e6e6"),     # picture area
    "full":      ("#000000", "#000000"),     # picture area in full screen / slide show (always dark)
    "bar":       ("#2b2b2b", "#f0f0f0"),     # top and bottom bars, dialogs, menus
    "line":      ("#3c3c3c", "#d0d0d0"),
    "hover":     ("#414141", "#d6e8f9"),
    "press":     ("#5a5a5a", "#b3d4f1"),
    "text":      ("#ffffff", "#000000"),
    "dim":       ("#c8c8c8", "#4a4a4a"),
    "grey":      ("#7a7a7a", "#666666"),
    "off":       ("#5c5c5c", "#8a8a8a"),     # disabled glyphs / text in the bars
    "accent":    ("#0078d7", "#0078d7"),
    "accent_hi": ("#1a8ae6", "#1a8ae6"),
    "accent_lo": ("#005fae", "#005a9e"),
    "on_accent": ("#ffffff", "#ffffff"),     # glyph on the round accent button
    "round_off": ("#3a3a3a", "#c8c8c8"),     # round button, disabled
    "red":       ("#e81123", "#c50f1f"),
    "sep":       ("#4a4a4a", "#c4c4c4"),     # bar separator
    "empty":     ("#6d6d6d", "#7a7a7a"),     # big picture glyph of the message screen
    "warn":      ("#fcd116", "#b07d00"),     # warning glyph on the backdrop
    # zoom slider (vertical pop-up)
    "sl_border": ("#767676", "#8c8c8c"),
    "sl_track":  ("#5a5a5a", "#c4c4c4"),
    "sl_thumb":  ("#d9d9d9", "#6e6e6e"),
    # checkerboard behind transparent pictures
    "chk_a":     ("#2e2e2e", "#ffffff"),
    "chk_b":     ("#3d3d3d", "#d4d4d4"),
    # info panel and histogram
    "panel":     ("#262626", "#f7f7f7"),
    "panel_handle": ("#4d4d4d", "#c2c2c2"),
    "panel_head": ("#9a9a9a", "#555555"),
    "panel_key": ("#a8a8a8", "#555555"),
    "link":      ("#4cc2ff", "#0066cc"),
    "hist_bg":   ("#1b1b1b", "#ffffff"),
    "hist_grid": ("#3a3a3a", "#d4d4d4"),
    "hist_edge": ("#ebebeb", "#3a3a3a"),
    # filmstrip
    "strip":     ("#1c1c1c", "#e9e9e9"),
    "strip_sel": ("#3d3d3d", "#c9dff5"),
    "strip_hov": ("#2f2f2f", "#dcebf9"),
    "strip_glyph": ("#5a5a5a", "#9a9a9a"),
    # menus, tool tips, dialogs, buttons (style sheet)
    "menu_border": ("#a0a0a0", "#8c8c8c"),
    "menu_sep":  ("#808080", "#d7d7d7"),
    "menu_off":  ("#6d6d6d", "#6d6d6d"),
    "btn":       ("#333333", "#e1e1e1"),
    "btn_border": ("#9b9b9b", "#adadad"),
    "btn_hover": ("#3d3d3d", "#e5f1fb"),
    "btn_hover_border": ("#d6d6d6", "#0078d7"),
    "btn_press": ("#666666", "#cce4f7"),
    "btn_off_border": ("#555555", "#bfbfbf"),
    "field":     ("#1f1f1f", "#ffffff"),
    "field_border": ("#6d6d6d", "#7a7a7a"),
    # palette extras
    "alt_base":  ("#262626", "#f7f7f7"),
    "mid":       ("#555555", "#adadad"),
    "dark_role": ("#1a1a1a", "#a0a0a0"),
    "midlight":  ("#444444", "#e3e3e3"),
}

C = {}                  # the table in force (name -> QColor), filled by apply_mode
DK = {}                 # the dark set, for things drawn on the always-dark backdrop
MODE = ["dark"]


def table(mode):
    i = 1 if mode == "light" else 0
    return {k: QColor(v[i]) for k, v in PAIRS.items()}


def hexes(mode):
    i = 1 if mode == "light" else 0
    return {k: v[i] for k, v in PAIRS.items()}


def style_sheet(mode=None):
    h = dict(hexes(mode or MODE[0]), family=fonts.family("ui").replace("'", ""))
    return """
* { font-family:'%(family)s'; font-size:9pt; }
QToolTip { background:%(bar)s; color:%(text)s; border:1px solid %(sl_border)s; padding:2px 4px; }
QMenu { background:%(bar)s; color:%(text)s; border:1px solid %(menu_border)s; padding:2px 0; }
QMenu::item { padding:4px 34px 4px 32px; background:transparent; }
QMenu::item:selected { background:%(hover)s; }
QMenu::item:disabled { color:%(menu_off)s; }
QMenu::separator { height:1px; background:%(menu_sep)s; margin:3px 0 3px 30px; }
QMenu::icon { padding-left:8px; }
QMenu::indicator { width:14px; height:14px; left:9px; }
QMenu::right-arrow { margin-right:8px; }
QDialog, QMessageBox { background:%(bar)s; color:%(text)s; }
QLabel { color:%(text)s; }
QPushButton { background:%(btn)s; color:%(text)s; border:1px solid %(btn_border)s; padding:3px 16px; min-width:52px; min-height:15px; }
QPushButton:hover { border-color:%(btn_hover_border)s; background:%(btn_hover)s; }
QPushButton:default { border:2px solid %(accent)s; }
QPushButton:pressed { background:%(btn_press)s; }
QPushButton:disabled { color:%(menu_off)s; border-color:%(btn_off_border)s; }
QLineEdit { background:%(field)s; color:%(text)s; border:1px solid %(field_border)s; padding:2px 4px; selection-background-color:%(accent)s; }
QScrollArea { background:%(bar)s; border:none; }
""" % h + indicators(mode or MODE[0], h)


def indicators(mode, h):
    """Check boxes and radio buttons in the shared accent form of the library."""
    from nfua_common import theme
    from nfua_common.qt import marks
    c = dict(theme.colours(mode == "light"), text=h["text"], field=h["field"], text_disabled=h["menu_off"])
    return theme.indicator_qss(c, theme.METRICS, **marks.for_sheet(c, theme.METRICS["indicator"]))


def palette(mode=None):
    from PyQt6.QtGui import QPalette
    h = hexes(mode or MODE[0])
    p = QPalette()
    R, G = QPalette.ColorRole, QPalette.ColorGroup
    for role, key in ((R.Window, "bar"), (R.WindowText, "text"), (R.Base, "bg"), (R.AlternateBase, "alt_base"),
                      (R.Text, "text"), (R.Button, "btn"), (R.ButtonText, "text"), (R.BrightText, "text"),
                      (R.Highlight, "accent"), (R.ToolTipBase, "bar"), (R.ToolTipText, "text"),
                      (R.PlaceholderText, "grey"), (R.Link, "link"), (R.Mid, "mid"), (R.Dark, "dark_role"),
                      (R.Light, "mid" if mode != "light" else "bar"), (R.Midlight, "midlight")):
        p.setColor(role, QColor(h[key]))
    p.setColor(R.HighlightedText, QColor("#ffffff"))
    p.setColor(R.Shadow, QColor("#000000"))
    for role in (R.Text, R.WindowText, R.ButtonText):
        p.setColor(G.Disabled, role, QColor(h["menu_off"]))
    return p


def apply_mode(mode):
    """Make `mode` ("dark" | "light") the one every paint routine reads: the C_* names below,
    the table `C`, the style sheet `STYLE`.  Does not touch widgets (viewer.restyle does)."""
    mode = "light" if mode == "light" else "dark"
    MODE[0] = mode
    C.clear()
    C.update(table(mode))
    g = globals()
    for k, v in C.items():
        g["C_" + k.upper()] = v
    g["STYLE"] = style_sheet(mode)
    return mode


DK.update(table("dark"))
C_BG = C_FULL = C_BAR = C_LINE = C_HOVER = C_PRESS = C_TEXT = C_DIM = C_GREY = C_ACCENT = None
C_ACCENT_HI = C_ACCENT_LO = C_RED = C_OFF = C_SEP = C_EMPTY = C_WARN = STYLE = None


def _initial_mode():
    try:
        from nfua_common import theme
        return theme.mode("apps")
    except Exception:
        return "dark"


# Icon slots (assets/slots.json; the shared symbol.* slots of the library): the user's own pictures when assigned,
# else the library's free stand-ins
G_ZOOM, G_ACTUAL, G_FIT = "photoviewer.zoom", "photoviewer.actual-size", "photoviewer.fit"
G_PREV, G_NEXT, G_PLAY, G_PAUSE = "photoviewer.previous", "photoviewer.next", "symbol.play", "symbol.pause"
G_ROT_L, G_ROT_R, G_DELETE, G_CLOSE = "photoviewer.rotate-left", "photoviewer.rotate-right", \
    "photoviewer.delete", "symbol.cancel"
G_EDIT = "photoviewer.edit"                       # pencil: Edit in Paint
G_LEFT, G_RIGHT, G_DOWN = "photoviewer.left", "symbol.chevron-right", "symbol.chevron-down"
G_PICTURE, G_WARN = "photoviewer.picture", "symbol.warning"
G_ZOOM_IN, G_ZOOM_OUT = "symbol.zoom-in", "symbol.zoom-out"
apply_mode(_initial_mode())

_manifest = [None]
_pix = {}


_retry = [False]


def _retry_paint():
    """Repaint every window shortly (a glyph was skipped while a decode thread was inside Qt)."""
    if _retry[0]:
        return
    _retry[0] = True

    def go():
        _retry[0] = False
        from PyQt6.QtWidgets import QApplication
        for w in QApplication.topLevelWidgets():
            if w.isVisible():
                w.update()
    QTimer.singleShot(40, go)


def _slot_pixmap(slot, size, ratio, color):
    """The slot's picture `size` logical px large in `color` (a null pixmap when the slot draws nothing)."""
    key = (slot, size, ratio, color)
    pm = _pix.get(key)
    if pm is None:
        from nfua_common import assets
        from nfua_common.qt import assets as qassets
        if _manifest[0] is None:
            _manifest[0] = assets.load(os.path.join(HERE, "assets", "slots.json"))
        m = _manifest[0] if slot in _manifest[0] else assets.shared()
        if not D.GATE.try_gui():        # a decode thread is inside Qt: no glyph now, repaint soon
            _retry_paint()
            return None
        try:
            pm = qassets.pixmap(m.resolve(slot, int(math.ceil(size))), int(math.ceil(size)), colour=color,
                                ratio=ratio)
        finally:
            D.GATE.gui_done()
        if len(_pix) > 400:
            _pix.clear()
        _pix[key] = pm
    return pm


def draw_glyph(p, slot, cx, cy, size, color, mirror=False):
    """The icon of SLOT `size` px large centred on (cx, cy).  False when the slot draws nothing."""
    ratio = p.device().devicePixelRatioF() if p.device() is not None else 1.0
    pm = _slot_pixmap(slot, size, ratio, QColor(color).name())
    if pm is None:
        return False
    if pm.isNull():
        return False
    p.save()
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    s_px = pm.width() / pm.devicePixelRatio()
    p.setTransform(QTransform(-1 if mirror else 1, 0, 0, 1, cx, cy), True)
    p.drawPixmap(QPointF(-s_px / 2, -s_px / 2), pm)
    p.restore()
    return True


def _fallback_shape(p, code, cx, cy, size, color):
    """Simple drawn shapes when the icon font is not there."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(color), max(1.0, size / 12))
    p.setPen(pen)
    s = size / 2.4
    if code in (G_PREV, G_LEFT):
        p.drawPolyline([QPointF(cx + s / 2, cy - s), QPointF(cx - s / 2, cy), QPointF(cx + s / 2, cy + s)])
    elif code in (G_NEXT, G_RIGHT, G_PLAY):
        p.drawPolyline([QPointF(cx - s / 2, cy - s), QPointF(cx + s / 2, cy), QPointF(cx - s / 2, cy + s)])
    elif code in (G_DELETE, G_CLOSE):
        p.drawLine(QPointF(cx - s, cy - s), QPointF(cx + s, cy + s))
        p.drawLine(QPointF(cx - s, cy + s), QPointF(cx + s, cy - s))
    else:
        p.drawEllipse(QPointF(cx, cy), s, s)
    p.restore()


def glyph(p, code, cx, cy, size, color, mirror=False):
    if not draw_glyph(p, code, cx, cy, size, color, mirror):
        _fallback_shape(p, code, cx, cy, size, color)


def amp(text):
    """A name (file, folder, program) as the text of a menu entry or button: '&' doubled, so it is
    shown as it is and never turns the next letter into an access key."""
    return (text or "").replace("&", "&&")


# ---------------------------------------------------------------- buttons
class GlyphButton(QAbstractButton):
    """A flat square bar button with an icon glyph (hover / pressed backgrounds)."""

    def __init__(self, code, tip, parent=None, size=36, glyph_size=16, color=None, round_=False, dark=False):
        super().__init__(parent)
        self.code, self.tip = code, tip
        self.color = color                  # None = text colour; a table name (str) or a QColor
        self.round = round_
        self.dark = dark                    # sits on the always-dark full-screen chrome: the dark set (DK)
        self.glyph_size = glyph_size
        self.mirror = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setToolTip(tip)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_glyph(self, code, tip=None):
        self.code = code
        if tip:
            self.tip = tip
            self.setToolTip(tip)
        self.update()

    def colours(self):
        """The table this button paints with, read at paint time (a live dark / light switch
        repaints it): the dark set on the always-dark chrome, else the one in force."""
        return DK if self.dark else C

    def paintEvent(self, e):
        p = QPainter(self)
        r = QRectF(self.rect())
        down = self.isDown()
        hover = self.underMouse() and self.isEnabled()
        k = self.colours()
        if self.round:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            col = k["accent_lo"] if down else (k["accent_hi"] if hover else k["accent"])
            if not self.isEnabled():
                col = k["round_off"]
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawEllipse(r.adjusted(1, 1, -1, -1))
            glyph(p, self.code, r.center().x() + (1.5 if self.code == G_PLAY else 0), r.center().y(),
                  self.glyph_size, k["on_accent"] if self.isEnabled() else k["grey"])
            return
        if down:
            p.fillRect(r, k["press"])
        elif hover:
            p.fillRect(r, k["hover"])
        col = self.color
        col = k["text"] if col is None else (k[col] if isinstance(col, str) else QColor(col))
        if not self.isEnabled():
            col = k["off"]
        glyph(p, self.code, r.center().x(), r.center().y(), self.glyph_size, col, self.mirror)


class Separator(QWidget):
    def __init__(self, parent=None, height=22, dark=False):
        super().__init__(parent)
        self.dark = dark                    # on the always-dark chrome: the dark set
        self.setFixedSize(13, height)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(6, 0, 1, self.height(), DK["sep"] if self.dark else C_SEP)


class MenuButton(QAbstractButton):
    """'File ▾' style text button of the top bar."""

    def __init__(self, text, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        fm = QFontMetrics(self.font())
        self.setFixedSize(fm.horizontalAdvance(text) + 30, 26)

    def paintEvent(self, e):
        p = QPainter(self)
        if self.isDown():
            p.fillRect(self.rect(), C_PRESS)
        elif self.underMouse():
            p.fillRect(self.rect(), C_HOVER)
        p.setPen(C_TEXT)
        fm = QFontMetrics(self.font())
        p.drawText(QRect(9, 0, self.width(), self.height()), Qt.AlignmentFlag.AlignVCenter, self.text())
        glyph(p, G_DOWN, 9 + fm.horizontalAdvance(self.text()) + 10, self.height() / 2 + 0.5, 7, C_DIM)


class PercentButton(QAbstractButton):
    """The zoom level as text; a click opens the zoom presets."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        fm = QFontMetrics(self.font())
        self.setFixedSize(fm.horizontalAdvance("1600%") + 30, 36)
        self.setToolTip("Zoom level — click for presets (Z: fit / 100 %)")

    def paintEvent(self, e):
        p = QPainter(self)
        if self.isDown():
            p.fillRect(self.rect(), C_PRESS)
        elif self.underMouse() and self.isEnabled():
            p.fillRect(self.rect(), C_HOVER)
        p.setPen(C_TEXT if self.isEnabled() else C_OFF)
        p.drawText(QRect(0, 0, self.width() - 12, self.height()), Qt.AlignmentFlag.AlignCenter, self.text())
        glyph(p, G_DOWN, self.width() - 13, self.height() / 2 + 0.5, 7, C_DIM if self.isEnabled() else C_OFF)


class PageBox(QWidget):
    """'◀ 2 / 5 ▶' for pictures with several pages."""
    page = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cur, self.count = 0, 1
        self.setFixedHeight(32)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)
        self.hover = None
        self.setToolTip("Page (Ctrl+Page Up / Ctrl+Page Down)")
        self._resize()

    def set_pages(self, cur, count):
        self.cur, self.count = cur, count
        self._resize()
        self.update()

    def _text(self):
        return f"{self.cur + 1} / {self.count}"

    def _resize(self):
        fm = QFontMetrics(self.font())
        self.setFixedWidth(fm.horizontalAdvance(f"{self.count} / {self.count}") + 64)

    def _part(self, x):
        return -1 if x < 28 else (1 if x > self.width() - 28 else 0)

    def mouseMoveEvent(self, e):
        h = self._part(e.position().x())
        if h != self.hover:
            self.hover = h
            self.update()

    def leaveEvent(self, e):
        self.hover = None
        self.update()

    def mousePressEvent(self, e):
        d = self._part(e.position().x())
        if d and 0 <= self.cur + d < self.count:
            self.page.emit(self.cur + d)

    def paintEvent(self, e):
        p = QPainter(self)
        w, h = self.width(), self.height()
        for d, x in ((-1, 0), (1, w - 28)):
            if self.hover == d:
                p.fillRect(x, 0, 28, h, C_HOVER)
            en = 0 <= self.cur + d < self.count
            glyph(p, G_LEFT if d < 0 else G_RIGHT, x + 14, h / 2, 10, C_TEXT if en else C_OFF)
        p.setPen(C_TEXT)
        p.drawText(QRect(28, 0, w - 56, h), Qt.AlignmentFlag.AlignCenter, self._text())


class ZoomPopup(QFrame):
    """The magnifier's pop-up: a vertical slider from 'fit' to the largest zoom."""
    moved = pyqtSignal(float)          # 0..1 slider position

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setFixedSize(46, 208)
        self.pos01 = 0.0
        self.label = ""
        self.drag = False
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)

    def track(self):
        return QRectF(self.width() / 2 - 2, 34, 4, self.height() - 34 - 16)

    def set_value(self, v, label):
        self.pos01, self.label = max(0.0, min(1.0, v)), label
        self.update()

    def _from_y(self, y):
        t = self.track()
        v = 1.0 - (y - t.top()) / t.height()
        return max(0.0, min(1.0, v))

    def mousePressEvent(self, e):
        if not self.rect().contains(e.position().toPoint()):
            self.close()
            return
        self.drag = True
        self.moved.emit(self._from_y(e.position().y()))

    def mouseMoveEvent(self, e):
        if self.drag:
            self.moved.emit(self._from_y(e.position().y()))

    def mouseReleaseEvent(self, e):
        self.drag = False

    def wheelEvent(self, e):
        steps = e.angleDelta().y() / 120.0
        self.moved.emit(max(0.0, min(1.0, self.pos01 + steps * 0.05)))

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), C_BAR)
        p.setPen(C_SL_BORDER)
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        p.setPen(C_TEXT)
        p.drawText(QRect(0, 6, self.width(), 20), Qt.AlignmentFlag.AlignCenter, self.label)
        t = self.track()
        p.fillRect(t, C_SL_TRACK)
        y = t.bottom() - self.pos01 * t.height()
        p.fillRect(QRectF(t.left(), y, t.width(), t.bottom() - y), C_ACCENT)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(C_SL_THUMB)
        p.drawRoundedRect(QRectF(self.width() / 2 - 9, y - 4, 18, 8), 3, 3)


def checker_brush(cell):
    """A checkerboard (dark or light by mode) for transparent pictures."""
    from PyQt6.QtGui import QBrush, QPixmap
    pm = QPixmap(cell * 2, cell * 2)
    pm.fill(C_CHK_A)
    p = QPainter(pm)
    p.fillRect(0, 0, cell, cell, C_CHK_B)
    p.fillRect(cell, cell, cell, cell, C_CHK_B)
    p.end()
    return QBrush(pm)


def pct(z):
    v = z * 100
    if v >= 10:
        return f"{v:.0f}%"
    return f"{v:.1f}%".replace(".0%", "%")
