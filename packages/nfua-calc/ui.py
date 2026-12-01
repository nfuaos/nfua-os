"""Shared drawing pieces: scale, colours, hard-pixel fonts, vector icons, the key button,
the display, the scrolling item list and popups.

Qt's own high-DPI scaling is off (run.py); every size here is a logical size multiplied by
``S`` (2 on the 4K screen at 200 %), so text is drawn 1:1 in device pixels with a hinted,
non-antialiased face of the shell's "ui" font role (nfua_common.fonts), like the other apps."""

import os

from nfua_common import fonts as nfonts
from PyQt6.QtCore import QPoint, QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QPolygon, QBrush
from PyQt6.QtWidgets import QAbstractButton, QScrollArea, QWidget, QFrame, QSizePolicy

S = 1.0
FAMILY = os.environ.get("NFUA_CALC_FONT") or nfonts.family("ui")     # by role, never by name

# Every interface colour, one value per mode (shell-wide dark / light switch, key "apps":
# the shell theme-mode contract). Dark = the look before the switch existed; light = the classic
# light calculator. Paint code reads the module names below (BG, TEXT, ...), which apply_mode()
# sets; widgets built once keep ROLE NAMES ("PANEL") and resolve them with col() when painting.
COLOURS = {
    #  role            dark        light
    "BG":           ("#1f1f1f", "#e6e6e6"),
    "NUM":          ("#060606", "#fafafa"),
    "NUM_HOVER":    ("#393939", "#d6d6d6"),
    "NUM_PRESS":    ("#5a5a5a", "#bfbfbf"),
    "OP":           ("#131313", "#f0f0f0"),
    "OP_HOVER":     ("#393939", "#d6d6d6"),
    "OP_PRESS":     ("#5a5a5a", "#bfbfbf"),
    "EQ":           ("#134a7c", "#8abbe5"),
    "EQ_HOVER":     ("#0078d7", "#76aee0"),
    "EQ_PRESS":     ("#3d8fd6", "#5e9fd8"),
    "FLAT_HOVER":   ("#393939", "#d6d6d6"),
    "FLAT_PRESS":   ("#4d4d4d", "#bfbfbf"),
    "TEXT":         ("#ffffff", "#000000"),
    "DIM":          ("#a6a6a6", "#575757"),
    "DISABLED":     ("#5a5a5a", "#a0a0a0"),
    "ACCENT":       ("#0078d7", "#0078d7"),
    "ACCENT_LIGHT": ("#4cc2ff", "#0063b1"),
    "PANEL":        ("#2b2b2b", "#f2f2f2"),
    "PANEL_HOVER":  ("#3d3d3d", "#dadada"),
    "NAV":          ("#2b2b2b", "#f2f2f2"),
    "POPUP_BORDER": ("#454545", "#cccccc"),
    "MENU":         ("#2b2b2b", "#f2f2f2"),
    "MENU_HOVER":   ("#3d3d3d", "#dadada"),
    "MENU_DISABLED": ("#777777", "#8c8c8c"),
    "SCROLL_HANDLE": ("#5d5d5d", "#c2c2c2"),
    "SCROLL_HOVER": ("#8a8a8a", "#a0a0a0"),
    "MEM_BUTTON_HOVER": ("#555555", "#c4c4c4"),
}
MODE = "dark"


def colours(mode=None):
    """{role: "#rrggbb"} of a mode (None = the one in force)."""
    i = 1 if (mode or MODE) == "light" else 0
    return {k: v[i] for k, v in COLOURS.items()}


def apply_mode(mode):
    """Make `mode` ("dark" / "light") the one paint code reads."""
    global MODE
    MODE = "light" if mode == "light" else "dark"
    globals().update(colours())


def col(c):
    """A role name ("PANEL") in the mode in force, or a literal colour as it is."""
    v = COLOURS.get(c)
    return v[1 if MODE == "light" else 0] if v else c


apply_mode("dark")


def set_scale(s):
    global S
    S = max(1.0, float(s))


def px(v):
    return max(1, int(round(v * S)))


_fonts = {}


def font(size, bold=False, family=None):
    """Hard-pixel font, ``size`` in device pixels."""
    size = max(6, int(round(size)))
    key = (size, bold, family)
    f = _fonts.get(key)
    if f is None:
        f = QFont(family or FAMILY)
        f.setPixelSize(size)
        f.setBold(bold)
        f.setStyleStrategy(QFont.StyleStrategy.NoAntialias)
        f.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
        f.setKerning(False)
        _fonts[key] = f
    return f


_advance = {}


def text_width(text, size, bold=False):
    """Widest line of ``text`` in a font of ``size`` device pixels (cached: called per paint)."""
    key = (text, size, bold)
    v = _advance.get(key)
    if v is None:
        if len(_advance) > 4000:
            _advance.clear()
        fm = QFontMetrics(font(size, bold))
        v = max(fm.horizontalAdvance(line) for line in text.split("\n"))
        _advance[key] = v
    return v


def quantize(size):
    """Font sizes in whole logical pixels: while a window is dragged only a few sizes occur,
    so glyphs come from Qt's cache instead of being rasterised again for every frame."""
    return max(6, int(size / S) * S)


def fit_size(text, width, size, minimum, bold=False):
    s = int(quantize(size))
    step = max(1, int(S))
    while s > minimum and text_width(text, s, bold) > width:
        s -= max(step, int(s // 12 // step * step))
    return max(s, int(minimum))


def fit_font(text, width, size, minimum, bold=False):
    """Largest font from ``size`` down to ``minimum`` in which ``text`` fits ``width``."""
    return font(fit_size(text, width, size, minimum, bold), bold)


def elide_left(text, fm, width):
    if fm.horizontalAdvance(text) <= width:
        return text
    return fm.elidedText(text, Qt.TextElideMode.ElideLeft, width)


# ------------------------------------------------------------------ icons

_manifest = []


def manifest():
    """The app's icon slots (assets/slots.json; None when it cannot be read)."""
    if not _manifest:
        try:
            from nfua_common import assets
            _manifest.append(assets.load(os.path.join(os.path.dirname(os.path.realpath(__file__)),
                                                      "assets", "slots.json")))
        except Exception:                # noqa: BLE001 - a broken manifest leaves the own drawings
            _manifest.append(None)
    return _manifest[0]


def user_icon(name, size, colour=None, ratio=1.0):
    """Pixmap of slot calc.NAME when the user assigned a picture to it (its "source"), else None:
    the own drawing stays until the user chooses (never a picked stand-in)."""
    m = manifest()
    if m is None:
        return None
    try:
        res = m.resolve("calc." + name, size)
    except Exception:                    # noqa: BLE001 - unknown slot: own drawing
        return None
    if res.step != "source":
        return None
    from nfua_common.qt import assets as qassets
    pm = qassets.pixmap(res, size, colour=colour, ratio=ratio)
    return None if pm.isNull() else pm


def draw_icon(p, name, r, color):
    """Small line icons drawn on whole pixels (no antialiasing) inside rect ``r``; slot
    calc.<name> (assets/slots.json) when the user assigned a picture to it."""
    side = max(1, int(round(min(r.width(), r.height(), 20 * S) / S)))
    pm = user_icon(name, side, colour=QColor(color).name(), ratio=S)
    if pm is not None:
        w = int(round(pm.width() / pm.devicePixelRatio()))
        h = int(round(pm.height() / pm.devicePixelRatio()))
        p.drawPixmap(r.center().x() - w // 2, r.center().y() - h // 2, pm)
        return
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    lw = max(1, int(round(S)))
    pen = QPen(QColor(color), lw)
    pen.setCapStyle(Qt.PenCapStyle.SquareCap)
    pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    cx, cy = r.center().x(), r.center().y()
    u = S  # one logical pixel

    def P(x, y):
        return QPoint(int(round(cx + x * u)), int(round(cy + y * u)))

    if name == "menu":
        for dy in (-5, 0, 5):
            p.fillRect(QRect(P(-8, dy), QSize(px(16), lw)), QColor(color))
    elif name == "history":
        rad = int(round(7 * u))
        p.drawEllipse(QRect(cx - rad, cy - rad, 2 * rad, 2 * rad))
        p.drawLine(P(0, -4), P(0, 0))
        p.drawLine(P(0, 0), P(3, 2))
    elif name == "backspace":
        poly = QPolygon([P(-9, 0), P(-4, -6), P(9, -6), P(9, 6), P(-4, 6)])
        p.drawPolygon(poly)
        p.drawLine(P(-1, -3), P(5, 3))
        p.drawLine(P(-1, 3), P(5, -3))
    elif name in ("ontop", "offtop"):
        p.drawRect(QRect(P(-8, -6), QSize(px(16), px(12))))
        if name == "ontop":
            p.drawLine(P(-3, 3), P(4, -3))
            p.drawLine(P(4, -3), P(0, -3))
            p.drawLine(P(4, -3), P(4, 1))
        else:
            p.drawLine(P(4, -3), P(-3, 3))
            p.drawLine(P(-3, 3), P(1, 3))
            p.drawLine(P(-3, 3), P(-3, -1))
    elif name == "swap":
        p.drawLine(P(-4, -7), P(-4, 7))
        p.drawLine(P(-4, -7), P(-7, -4))
        p.drawLine(P(-4, -7), P(-1, -4))
        p.drawLine(P(4, -7), P(4, 7))
        p.drawLine(P(4, 7), P(1, 4))
        p.drawLine(P(4, 7), P(7, 4))
    elif name == "chevron":
        p.drawLine(P(-4, -2), P(0, 2))
        p.drawLine(P(0, 2), P(4, -2))
    elif name == "trash":
        p.drawLine(P(-7, -5), P(7, -5))
        p.drawRect(QRect(P(-5, -5), QSize(px(10), px(12))))
        p.drawLine(P(-2, -7), P(2, -7))
        p.drawLine(P(-2, -2), P(-2, 4))
        p.drawLine(P(2, -2), P(2, 4))
    elif name == "keypad":
        d = max(2, px(3))
        for ix in (-6, -1, 4):
            for iy in (-6, -1, 4):
                p.fillRect(QRect(P(ix, iy), QSize(d, d)), QColor(color))
    elif name == "bits":
        d = max(2, px(3))
        on = {(0, 0), (2, 0), (1, 1), (3, 1), (0, 2), (1, 2)}
        for ix in range(4):
            for iy in range(3):
                rr = QRect(P(-8 + ix * 4.5, -6 + iy * 5), QSize(d, d))
                if (ix, iy) in on:
                    p.fillRect(rr, QColor(color))
                else:
                    p.drawRect(rr.adjusted(0, 0, -lw, -lw))
    elif name == "bitwise":
        p.drawLine(P(-7, -4), P(-2, -4))
        p.drawLine(P(-7, 4), P(-2, 4))
        p.drawLine(P(-2, -6), P(-2, 6))
        p.drawLine(P(-2, -6), P(3, -6))
        p.drawLine(P(-2, 6), P(3, 6))
        p.drawLine(P(3, -6), P(7, 0))
        p.drawLine(P(3, 6), P(7, 0))
    elif name == "bitshift":
        p.drawLine(P(-7, 0), P(7, 0))
        p.drawLine(P(7, 0), P(3, -4))
        p.drawLine(P(7, 0), P(3, 4))
        p.drawLine(P(-7, -5), P(-7, 5))
    elif name == "check":
        p.drawLine(P(-6, 0), P(-2, 4))
        p.drawLine(P(-2, 4), P(6, -4))
    elif name == "calc":
        p.drawRect(QRect(P(-6, -8), QSize(px(12), px(16))))
        p.drawRect(QRect(P(-3, -5), QSize(px(6), px(3))))
        for ix in (-3, 0, 3):
            for iy in (1, 4):
                p.fillRect(QRect(P(ix - 0.5, iy), QSize(lw, lw)), QColor(color))
    elif name == "code":
        p.drawLine(P(-3, -5), P(-8, 0))
        p.drawLine(P(-8, 0), P(-3, 5))
        p.drawLine(P(3, -5), P(8, 0))
        p.drawLine(P(8, 0), P(3, 5))
        p.drawLine(P(1, -7), P(-1, 7))
    elif name == "sci":
        # flask: the Scientific mode
        p.drawLine(P(-2, -7), P(2, -7))
        p.drawLine(P(-1, -7), P(-1, -2))
        p.drawLine(P(1, -7), P(1, -2))
        p.drawLine(P(-1, -2), P(-6, 6))
        p.drawLine(P(1, -2), P(6, 6))
        p.drawLine(P(-6, 6), P(6, 6))
        p.drawLine(P(-4, 2), P(4, 2))
    elif name == "trig":
        # right triangle with an angle mark
        p.drawLine(P(-7, 6), P(7, 6))
        p.drawLine(P(7, 6), P(7, -6))
        p.drawLine(P(-7, 6), P(7, -6))
        p.drawLine(P(-3, 6), P(-3, 3))
    elif name == "function":
        # f(x)
        p.drawLine(P(-2, -6), P(-5, -6))
        p.drawLine(P(-5, -6), P(-5, 7))
        p.drawLine(P(-7, -1), P(-2, -1))
        p.drawLine(P(1, -3), P(6, 5))
        p.drawLine(P(6, -3), P(1, 5))
    elif name == "layouts":
        # narrow keypad next to a wide one: the Programmer layout switch
        p.drawRect(QRect(P(-8, -6), QSize(px(5), px(12))))
        p.drawRect(QRect(P(-1, -6), QSize(px(9), px(12))))
        p.drawLine(P(2, -6), P(2, 6))
    elif name == "money":
        # banknote with a coin
        p.drawRect(QRect(P(-8, -5), QSize(px(16), px(10))))
        p.drawEllipse(QRect(P(-2, -2), QSize(px(4), px(4))))
        p.drawLine(P(-6, -3), P(-5, -3))
        p.drawLine(P(5, 3), P(6, 3))
    elif name == "ruler":
        p.drawRect(QRect(P(-8, -4), QSize(px(16), px(8))))
        for ix in (-5, -1, 3):
            p.drawLine(P(ix, -4), P(ix, 0))
    p.restore()


# ------------------------------------------------------------------ key button

class KeyButton(QAbstractButton):
    """A calculator key: kinds 'num', 'op', 'eq', 'flat' (memory row, header), 'tab'."""

    def __init__(self, text="", kind="op", name="", icon=None, ratio=0.36, maxpx=None, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.kind = kind
        self.icon_name = icon
        self.ratio = ratio
        self.maxpx = maxpx
        self.checked_bar = False
        self.setObjectName("key_" + name if name else "")
        self.key_name = name
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._flash = False
        self.text_color = None
        self.align = Qt.AlignmentFlag.AlignCenter
        self.fit_ref = None   # keys of one group share the size that fits this (longest) label

    def flash(self):
        if not self.isEnabled():
            return
        self._flash = True
        self.update()
        QTimer.singleShot(110, self._unflash)

    def _unflash(self):
        self._flash = False
        self.update()

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)

    def sizeHint(self):
        return QSize(px(40), px(40))

    def minimumSizeHint(self):
        return QSize(px(20), px(16))

    def colors(self):
        down = self.isDown() or self._flash
        hover = self.underMouse() and self.isEnabled()
        k = self.kind
        if k == "num":
            bg = NUM_PRESS if down else NUM_HOVER if hover else NUM
        elif k == "eq":
            bg = EQ_PRESS if down else EQ_HOVER if hover else EQ
        elif k == "op":
            bg = OP_PRESS if down else OP_HOVER if hover else OP
        else:
            bg = FLAT_PRESS if down else FLAT_HOVER if hover else None
        if not self.isEnabled():
            bg = {"num": NUM, "op": OP, "eq": OP}.get(k)
            fg = DISABLED
        else:
            fg = col(self.text_color) if self.text_color else TEXT
        return bg, fg

    def paintEvent(self, e):
        p = QPainter(self)
        bg, fg = self.colors()
        r = self.rect()
        if bg:
            p.fillRect(r, QColor(bg))
        if self.checked_bar:
            p.fillRect(QRect(r.left(), r.bottom() - px(2) + 1, r.width(), px(2)), QColor(ACCENT))
        if self.icon_name:
            draw_icon(p, self.icon_name, r, fg)
        if self.text():
            t = self.text()
            lines = t.count("\n") + 1
            size = min(r.height() / lines, r.width() * 1.6) * self.ratio
            if self.maxpx:
                size = min(size, self.maxpx * S)
            # never wider than the key (narrow windows, long labels)
            f = font(fit_size(self.fit_ref or t, r.width() - px(8), size, 7 * S))
            p.setFont(f)
            p.setPen(QColor(fg))
            tr = r.adjusted(px(8), 0, -px(8), 0) if self.align != Qt.AlignmentFlag.AlignCenter else r
            p.drawText(tr, int(self.align | Qt.AlignmentFlag.AlignVCenter), t)
        p.end()


# ------------------------------------------------------------------ display

class Display(QWidget):
    """Expression line above the big value; the value font shrinks to fit."""

    def __init__(self, big=46, small=14, parent=None):
        super().__init__(parent)
        self.big = big
        self.small = small
        self.value_text = "0"
        self.expr_text = ""
        self.setMinimumHeight(px(small + big * 0.75 + 20))

    def set_texts(self, value, expr):
        if value != self.value_text or expr != self.expr_text:
            self.value_text, self.expr_text = value, expr
            self.update()

    def value_size(self):
        """The value grows with the window like the classic display: with the width (from the
        322 px base width) and with the room above the keys, never taller than the area."""
        w, h = self.width(), self.height()
        grow = min(w / (322 * S), h / (self.minimumHeight() * 1.5), 2.2)
        return quantize(min(self.big * S * max(1.0, grow), (h - (self.small + 16) * S) * 0.95))

    def paintEvent(self, e):
        p = QPainter(self)
        r = self.rect().adjusted(px(12), px(6), -px(12), -px(4))
        fs = font(self.small * S)
        p.setFont(fs)
        p.setPen(QColor(DIM))
        fm = QFontMetrics(fs)
        er = QRect(r.left(), r.top(), r.width(), fm.height())
        p.drawText(er, int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                   elide_left(self.expr_text, fm, er.width()))
        size, text = self.value_layout(r.width(), r.bottom() - er.bottom())
        p.setFont(font(size))
        p.setPen(QColor(TEXT))
        vr = QRect(r.left(), er.bottom(), r.width(), r.bottom() - er.bottom())
        p.drawText(vr, int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), text)
        p.end()

    def value_layout(self, width=None, height=None):
        """(font size, text) of the value: shrunk to fit the width; a long grouped value
        (64-bit BIN in a narrow window) is split into two lines instead of being cut."""
        if width is None:
            width = self.width() - px(24)
            height = self.height() - px(10) - QFontMetrics(font(self.small * S)).height()
        return wrap_fit(self.value_text, width, height, self.value_size(), self.small * S)


def wrap_fit(text, width, height, size, minimum):
    s = fit_size(text, width, size, minimum)
    if text_width(text, s) <= width or " " not in text:
        return s, text
    parts = text.split(" ")
    half = (len(parts) + 1) // 2
    two = " ".join(parts[:half]) + "\n" + " ".join(parts[half:])
    cap = max(6, int(height / 2.3)) if height else size
    return fit_size(two, width, min(size, cap), 6), two


# ------------------------------------------------------------------ list of items (history, memory, units)

class ItemCanvas(QWidget):
    """Painted list; the owner provides items and how to paint/hit-test them."""

    clicked = pyqtSignal(int, str)      # index, part ('' or a mini button name)

    def __init__(self, painter, height_of, count, parent=None):
        super().__init__(parent)
        self.painter = painter
        self.height_of = height_of
        self.count = count
        self.hover = -1
        self.mouse = QPoint(-1, -1)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.parts = {}                 # (index, name) -> rect, filled while painting

    def rows(self):
        y = 0
        for i in range(self.count()):
            h = self.height_of(i)
            yield i, QRect(0, y, self.width(), h)
            y += h

    def total_height(self):
        return sum(self.height_of(i) for i in range(self.count()))

    def relayout(self):
        self.setFixedHeight(max(1, self.total_height()))
        self.update()

    def index_at(self, pos):
        for i, r in self.rows():
            if r.contains(pos):
                return i
        return -1

    def mouseMoveEvent(self, e):
        self.mouse = e.position().toPoint()
        h = self.index_at(self.mouse)
        if h != self.hover:
            self.hover = h
        self.update()

    def leaveEvent(self, e):
        self.hover = -1
        self.mouse = QPoint(-1, -1)
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        pos = e.position().toPoint()
        i = self.index_at(pos)
        if i < 0:
            return
        for (j, name), rr in list(self.parts.items()):
            if j == i and rr.contains(pos):
                self.clicked.emit(i, name)
                return
        self.clicked.emit(i, "")

    def paintEvent(self, e):
        p = QPainter(self)
        self.parts = {}
        for i, r in self.rows():
            if r.intersects(e.rect()):
                self.painter(p, i, r, i == self.hover, self.mouse, self.parts)
        p.end()


class ItemList(QScrollArea):
    def __init__(self, painter, height_of, count, bg="PANEL", parent=None):
        super().__init__(parent)
        self.canvas = ItemCanvas(painter, height_of, count)
        self.setWidget(self.canvas)
        self.setWidgetResizable(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.bg = bg
        self.restyle()

    def restyle(self):
        self.setStyleSheet(scroll_style(col(self.bg)))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.relayout()

    def relayout(self):
        self.canvas.setFixedWidth(self.viewport().width())
        self.canvas.relayout()


def scroll_style(bg):
    return ("QScrollArea, QScrollArea > QWidget > QWidget { background:%(bg)s; border:none; }"
            "QScrollBar:vertical { background:%(bg)s; width:%(w)dpx; margin:0; }"
            "QScrollBar::handle:vertical { background:%(h1)s; min-height:%(h)dpx; }"
            "QScrollBar::handle:vertical:hover { background:%(h2)s; }"
            "QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }"
            "QScrollBar::add-page, QScrollBar::sub-page { background:%(bg)s; }"
            % dict(bg=bg, w=px(6), h=px(24), h1=SCROLL_HANDLE, h2=SCROLL_HOVER))


# ------------------------------------------------------------------ popup

class Popup(QWidget):
    """Frameless popup that closes on a click outside or Esc."""

    def __init__(self, parent=None, bg="PANEL"):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.bg = bg
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(col(self.bg)))
        p.setPen(QPen(QColor(POPUP_BORDER), max(1, int(S))))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        p.end()


class Shade(QWidget):
    """Half-transparent cover that closes an overlay when clicked."""

    clicked = pyqtSignal()

    def __init__(self, parent=None, alpha=110):
        super().__init__(parent)
        self.alpha = alpha

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, self.alpha))
        p.end()

    def mousePressEvent(self, e):
        self.clicked.emit()


def fill(widget, color):
    """Background of a widget: a role name (followed by restyle_fills) or a literal colour."""
    widget._fill_role = color
    widget.setAutoFillBackground(True)
    pal = widget.palette()
    pal.setColor(widget.backgroundRole(), QColor(col(color)))
    widget.setPalette(pal)


def draw_brush_rect(p, r, color):
    p.fillRect(r, QBrush(QColor(color)))
