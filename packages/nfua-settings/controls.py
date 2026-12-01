"""Two drawn parts every window of Settings shares: the icon (one symbol: the library's shared slot
for an old icon-font code point, nfua_common 0.2.13 assets.slot_for_code + qt.assets.draw_slot, the
user's System UI Line set with a Fluent stand-in for a gap) and the drop-down with its chevron.

Both are measured, not assumed: the symbol is drawn off screen once, its real painted box is found,
and that box is put in the middle of the cell on whole device pixels (and drawn a size smaller when
it would not fit with a pixel to spare). The chevron of a drop-down is painted by the drop-down
itself, inside its own box.
"""
from PyQt6.QtCore import QPointF, QSize, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import QComboBox, QSlider, QStyle, QStyleOptionSlider, QWidget

import look


def amp(text):
    """A text for a QPushButton / QToolButton / QAction: a lone "&" would be eaten as a keyboard mnemonic
    ("Components & Extras" showed "Components  Extras" with an underlined E), so it is doubled."""
    return str(text).replace("&", "&&")


def alive(obj):
    """False once Qt has deleted the object behind this Python wrapper (a page left while an answer was on its way)."""
    if obj is None:
        return False
    from PyQt6 import sip
    try:
        return not sip.isdeleted(obj)
    except TypeError:                     # not a Qt object at all
        return True


def if_alive(obj, fn):
    """fn wrapped for an asynchronous answer (D-Bus reply, polkit, worker): it runs only while `obj` still exists,
    so a page or dialog closed before the answer came never gets a call on deleted widgets."""
    def run(*a, **kw):
        if alive(obj):
            return fn(*a, **kw)
        return None
    return run


def selectable(label):
    """A value the user may select and copy (Ctrl+C), as text in Settings: no right-click menu
    (Settings shows none on text; Qt's own Copy / Select All popup was unstyled)."""
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    label.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
    return label

# the slider of the Settings pages: a template, use look.styled(slider, controls.SLIDER)
SLIDER = """
QSlider::groove:horizontal { height:2px; background:%(s_groove)s; margin:0 4px; }
QSlider::sub-page:horizontal { height:2px; background:%(s_accent)s; margin:0 4px; }
QSlider::handle:horizontal { width:8px; height:24px; margin:-11px -4px; background:%(s_accent)s; border-radius:4px; }
QSlider::handle:horizontal:hover { background:%(s_handle_hover)s; }
QSlider::handle:horizontal:focus { background:%(s_handle_focus)s; }
QSlider::handle:horizontal:disabled { background:%(s_handle_dead)s; }
QSlider::sub-page:horizontal:disabled { background:%(s_handle_dead)s; }
"""
_cache = {}


def _ink(img):
    """(left, top, right, bottom) of the pixels that are not fully clear; None for an empty picture."""
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    data = img.constBits().asstring(img.sizeInBytes())
    top = bottom = None
    left, right = w, -1
    for y in range(h):
        alpha = data[y * bpl + 3:y * bpl + 4 * w:4]
        if not any(alpha):
            continue
        top = y if top is None else top
        bottom = y
        a = alpha.lstrip(b"\0")
        left = min(left, len(alpha) - len(a))
        right = max(right, len(alpha.rstrip(b"\0")) - 1)
    return None if top is None else (left, top, right, bottom)


def draw_symbol(p, code, cx, cy, size, colour):
    """Draw the shared slot for old icon-font code CODE centred on (cx, cy), SIZE logical px, in COLOUR
    (a role of look.K or a plain colour); False when the code has no slot."""
    from nfua_common import assets
    from nfua_common.qt import assets as qassets
    slot = assets.slot_for_code(code)
    return bool(slot) and qassets.draw_slot(p, slot, cx, cy, size, QColor(look.col(colour)))


def draw_slot(p, slot, cx, cy, size, colour):
    """Draw the shared slot SLOT (a name such as symbol.ethernet) centred on (cx, cy), SIZE logical px, in COLOUR."""
    from nfua_common.qt import assets as qassets
    return bool(qassets.draw_slot(p, slot, cx, cy, size, QColor(look.col(colour))))


def glyph_pixmap(code, px, colour, dpr, cell):
    """The symbol that replaces icon-font glyph CODE (nfua_common 0.2.13: the user's System UI Line set
    as shared slots via assets.slot_for_code, a Fluent stand-in for a gap): its painted pixels only
    (device pixels), small enough for `cell` (w, h in logical pixels) with one device pixel to spare on
    every side. None when the code has no slot (the page and category codes whose picture is the user's
    Settings Line / Sharp icon: settingsicons)."""
    colour = look.col(colour)             # a role of look.K, or a plain colour
    key = (code, px, colour, dpr, cell)
    if key in _cache:
        return _cache[key]
    from nfua_common import assets
    from nfua_common.qt import assets as qassets
    slot = assets.slot_for_code(code)
    max_w, max_h = int(cell[0] * dpr) - 2, int(cell[1] * dpr) - 2
    pm, size = None, px
    while slot and size >= 4:
        side = int((size * 2 + 8) * dpr)
        img = QImage(side, side, QImage.Format.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(dpr)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        qassets.draw_slot(p, slot, side / dpr / 2, side / dpr / 2, size, QColor(colour), dpr)
        p.end()
        box = _ink(img)
        if box is None:
            break
        w, h = box[2] - box[0] + 1, box[3] - box[1] + 1
        if w <= max_w and h <= max_h:
            pm = QPixmap.fromImage(img.copy(box[0], box[1], w, h))
            pm.setDevicePixelRatio(1.0)
            break
        size -= 1
    _cache[key] = pm
    return pm


class Glyph(QWidget):
    """One symbol (an old icon-font code point -> the library's shared slot: glyph_pixmap), drawn whole
    in the middle of its cell."""

    def __init__(self, code, px=16, colour="s_text", box=None, parent=None):
        super().__init__(parent)
        self.code, self.px, self.colour = code, px, colour
        self.setFixedSize(*(box or (px + 2, px + 2)))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def text(self):
        return chr(self.code)

    def sizeHint(self):
        return QSize(self.width(), self.height())

    def paintEvent(self, _):
        dpr = self.devicePixelRatioF()
        pm = glyph_pixmap(self.code, self.px, self.colour, dpr, (self.width(), self.height()))
        if pm is None:
            return
        p = QPainter(self)
        # whole device pixels, so nothing is smeared or cut
        x = (int(self.width() * dpr) - pm.width()) // 2
        y = (int(self.height() * dpr) - pm.height()) // 2
        p.scale(1 / dpr, 1 / dpr)
        p.drawPixmap(x, y, pm)


class Combo(QComboBox):
    """A drop-down that paints its own chevron inside its box (the style sheet's arrow is off:
    `QComboBox::down-arrow { image:none; }`). `frame` = the border width its style sheet gives it."""
    ZONE = 28
    arrow, arrow_off = "s_text", "s_disabled"          # roles of look.K

    def __init__(self, frame=2, parent=None):
        super().__init__(parent)
        self.frame = frame

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(look.col(self.arrow if self.isEnabled() else self.arrow_off)), 1.2)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        p.setPen(pen)
        cx = self.width() - self.frame - self.ZONE / 2.0
        cy = self.height() / 2.0 + 0.5
        p.drawPolyline(QPolygonF([QPointF(cx - 4.5, cy - 2.5), QPointF(cx, cy + 2), QPointF(cx + 4.5, cy - 2.5)]))


def border_width(combo):
    return getattr(combo, "frame", 2)


class Slider(QSlider):
    """QSlider with a 30 px vertical hit box and direct click-to-jump-and-drag."""
    HIT_HEIGHT = 30

    def __init__(self, orientation=Qt.Orientation.Horizontal, parent=None):
        super().__init__(orientation, parent)
        if orientation == Qt.Orientation.Horizontal:
            self.setFixedHeight(self.HIT_HEIGHT)

    def _value_at(self, pos):
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        st = self.style()
        gr = st.subControlRect(QStyle.ComplexControl.CC_Slider, opt, QStyle.SubControl.SC_SliderGroove, self)
        hr = st.subControlRect(QStyle.ComplexControl.CC_Slider, opt, QStyle.SubControl.SC_SliderHandle, self)
        if self.orientation() == Qt.Orientation.Horizontal:
            span = gr.width() - hr.width()
            p = int(round(pos.x())) - (gr.x() + hr.width() // 2)
        else:
            span = gr.height() - hr.height()
            p = int(round(pos.y())) - (gr.y() + hr.height() // 2)
        if span <= 0:
            return self.minimum()
        return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), p, span, opt.upsideDown)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            if self.focusPolicy() != Qt.FocusPolicy.NoFocus:
                self.setFocus(Qt.FocusReason.MouseFocusReason)
            self.setSliderDown(True)
            val = self._value_at(e.position())
            self.setSliderPosition(val)
            self.setValue(val)
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.isSliderDown() and (e.buttons() & Qt.MouseButton.LeftButton):
            val = self._value_at(e.position())
            self.setSliderPosition(val)
            self.setValue(val)
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.isSliderDown():
            val = self._value_at(e.position())
            self.setSliderPosition(val)
            self.setValue(val)
            self.setSliderDown(False)
            e.accept()
            return
        super().mouseReleaseEvent(e)
