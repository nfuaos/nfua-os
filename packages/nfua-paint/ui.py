"""Look of Paint: dark and light colours (same as the Explorer), the style sheet,
hard-pixel text (approach from the Notepad clone: text is drawn 1:1 in device pixels with
a hinted pixel-size font, then blitted), the library's symbol slots for generic UI symbols, our own
vector tool icons, and a self-painting dark menu."""

import math
import os

from PyQt6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PyQt6.QtGui import (QColor, QFont, QFontMetrics, QImage, QPainter, QPainterPath, QPalette,
                         QPen, QPolygonF)
from PyQt6.QtWidgets import QCheckBox, QLabel, QMenu, QProxyStyle, QRadioButton, QStyle

HERE = os.path.dirname(os.path.abspath(__file__))

# ONE paired table (dark = the look before the switch existed, light = the light look).
# Interface colours only: the picture, its checkerboard, the palette swatches and the marks
# drawn on the picture (crop handles, snap guide, selection outline) never change with the mode.
PAIRS = {            # name: (dark, light)
    "title": ("#2b2b2b", "#f5f6f7"),         # bars
    "bg": ("#202020", "#d0d0d0"),            # canvas surroundings
    "deep": ("#191919", "#ffffff"),
    "line": ("#3c3c3c", "#d7d7d7"),
    "border": ("#535353", "#adadad"),
    "hover": ("#414141", "#e5f3ff"),
    "press": ("#5a5a5a", "#cce4f7"),
    "checked": ("#4d4d4d", "#cce8ff"),
    "text": ("#ffffff", "#000000"),
    "dim": ("#c8c8c8", "#575757"),
    "grey": ("#7a7a7a", "#838383"),
    "dis": ("#6d6d6d", "#6d6d6d"),
    "accent": ("#0078d7", "#0078d7"),
    "accent_hi": ("#1a8ae6", "#1a8ae6"),
    "snap": ("#00c8ff", "#00c8ff"),          # over the picture: same in both modes
    "dialog": ("#2b2b2b", "#f0f0f0"),
    "field": ("#1f1f1f", "#ffffff"),
    "field_alt": ("#262626", "#f5f5f5"),
    "field_border": ("#6d6d6d", "#7a7a7a"),
    "field_border_hover": ("#9b9b9b", "#171717"),
    "field_border_dis": ("#444444", "#cccccc"),
    "tip_border": ("#767676", "#767676"),
    "btn": ("#333333", "#e1e1e1"),
    "btn_hover": ("#3d3d3d", "#e5f1fb"),
    "btn_press": ("#666666", "#cce4f7"),
    "btn_checked": ("#4d4d4d", "#cce4f7"),
    "btn_border": ("#9b9b9b", "#adadad"),
    "btn_border_hover": ("#d6d6d6", "#0078d7"),
    "btn_border_dis": ("#555555", "#bfbfbf"),
    "sb_track": ("#171717", "#f0f0f0"),
    "sb_handle": ("#4d4d4d", "#cdcdcd"),
    "sb_hover": ("#7a7a7a", "#a6a6a6"),
    "list_sel": ("#414141", "#cce8ff"),
    "header_text": ("#dedede", "#333333"),
    "combo_border": ("#a0a0a0", "#8c8c8c"),
    "placeholder": ("#8a8a8a", "#6d6d6d"),
    "pal_light": ("#505050", "#ffffff"),
    "pal_mid": ("#3c3c3c", "#d7d7d7"),
    "pal_dark": ("#1a1a1a", "#a0a0a0"),
    "menu_bg": ("#2b2b2b", "#f2f2f2"),
    "menu_border": ("#a0a0a0", "#8c8c8c"),
    "menu_sel": ("#414141", "#91c9f7"),
    "menu_sel_dis": ("#353535", "#e6e6e6"),
    "menu_sep": ("#808080", "#d7d7d7"),
    "link": ("#9fd0ff", "#0066cc"),          # key names in the help
    "cell": ("#3d3d3d", "#cfcfcf"),          # alignment grid cell
    "fillbox": ("#9a9a9a", "#8c8c8c"),       # "fill" sample in the options box
    "swatch_edge": ("#8a8a8a", "#767676"),
    "swatch_hover": ("#ffffff", "#000000"),
}
MODES = ("dark", "light")


def table(mode):
    """{name: "#rrggbb"} of one mode."""
    i = 1 if mode == "light" else 0
    return {k: v[i] for k, v in PAIRS.items()}


MODE = "dark"
T = table("dark")                 # the table in force (plain strings, for style sheets)
C_TITLE = C_BG = C_DEEP = C_LINE = C_BORDER = C_HOVER = C_PRESS = C_CHECKED = QColor()
C_TEXT = C_DIM = C_GREY = C_DIS = C_ACCENT = C_ACCENT_HI = C_SNAP = QColor()
C_DIALOG = C_FIELD = C_CELL = C_LINK = C_FILLBOX = C_SWATCH_EDGE = C_SWATCH_HOVER = QColor()
C_TOAST_BG = C_TOAST_BORDER = QColor()

_QSS = """
QToolTip { background:%(dialog)s; color:%(text)s; border:1px solid %(tip_border)s; padding:2px 4px; }
QDialog, QMessageBox { background:%(dialog)s; color:%(text)s; }
QLabel { color:%(text)s; }
QGroupBox { color:%(text)s; border:1px solid %(border)s; margin-top:8px; padding-top:6px; }
QGroupBox::title { subcontrol-origin:margin; left:8px; padding:0 3px; }
QPushButton { background:%(btn)s; color:%(text)s; border:1px solid %(btn_border)s; padding:3px 14px; min-width:44px; min-height:15px; }
QPushButton:hover { border-color:%(btn_border_hover)s; background:%(btn_hover)s; }
QPushButton:default { border:2px solid %(accent)s; }
QPushButton:pressed { background:%(btn_press)s; }
QPushButton:disabled { color:%(dis)s; border-color:%(btn_border_dis)s; }
QPushButton:checked { background:%(btn_checked)s; border-color:%(accent)s; }
QLineEdit, QSpinBox, QDoubleSpinBox { background:%(field)s; color:%(text)s; border:1px solid %(field_border)s; padding:1px 3px;
    selection-background-color:%(accent)s; selection-color:#ffffff; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus { border-color:%(accent)s; }
QSpinBox:disabled, QDoubleSpinBox:disabled, QLineEdit:disabled { color:%(dis)s; border-color:%(field_border_dis)s; }
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button { width:0; border:none; }
QComboBox { background:%(field)s; color:%(text)s; border:1px solid %(field_border)s; padding:1px 4px; }
QComboBox:hover { border-color:%(field_border_hover)s; }
QComboBox::drop-down { border:none; width:14px; }
QComboBox QAbstractItemView { background:%(dialog)s; color:%(text)s; border:1px solid %(combo_border)s;
    selection-background-color:%(list_sel)s; selection-color:%(text)s; outline:0; }
QScrollBar:vertical { background:%(sb_track)s; width:17px; margin:0; }
QScrollBar:horizontal { background:%(sb_track)s; height:17px; margin:0; }
QScrollBar::handle:vertical { background:%(sb_handle)s; min-height:24px; margin:0 1px; }
QScrollBar::handle:horizontal { background:%(sb_handle)s; min-width:24px; margin:1px 0; }
QScrollBar::handle:hover { background:%(sb_hover)s; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QScrollBar::add-page, QScrollBar::sub-page { background:%(sb_track)s; }
QListView, QTreeView { background:%(field)s; color:%(text)s; border:1px solid %(border)s; }
QFileDialog QWidget { color:%(text)s; }
QHeaderView::section { background:%(dialog)s; color:%(header_text)s; border:none; border-right:1px solid %(border)s; padding:2px 5px; }
QColorDialog { background:%(dialog)s; }
QMenuBar { background:%(title)s; color:%(text)s; padding:1px 2px; }
QMenuBar::item { padding:3px 8px; background:transparent; }
QMenuBar::item:selected { background:%(hover)s; }
QMenuBar::item:pressed { background:%(press)s; }
"""


def style_sheet(mode=None):
    """The app's sheet; check boxes and radio buttons are the shared accent form
    (nfua_common.theme.indicator_qss, 13 px): accent fill + white tick, accent ring + dot."""
    from nfua_common import theme
    from nfua_common.qt import marks
    m = mode or MODE
    c = dict(theme.colours(m == "light"), text=T["text"] if mode is None else table(m)["text"])
    return (_QSS % (T if mode is None else table(m))
            + theme.indicator_qss(c, theme.METRICS, **marks.for_sheet(c, theme.METRICS["indicator"])))


def make_palette(mode=None):
    t = T if mode is None else table(mode)
    pal = QPalette()
    R, G = QPalette.ColorRole, QPalette.ColorGroup
    for role, name in ((R.Window, "dialog"), (R.WindowText, "text"), (R.Base, "field"), (R.AlternateBase, "field_alt"),
                       (R.Text, "text"), (R.Button, "btn"), (R.ButtonText, "text"), (R.Highlight, "accent"),
                       (R.ToolTipBase, "dialog"), (R.ToolTipText, "text"), (R.PlaceholderText, "placeholder"),
                       (R.Light, "pal_light"), (R.Mid, "pal_mid"), (R.Dark, "pal_dark")):
        pal.setColor(role, QColor(t[name]))
    pal.setColor(R.HighlightedText, QColor("#ffffff"))
    pal.setColor(R.Shadow, QColor("#000000"))
    for role in (R.WindowText, R.Text, R.ButtonText):
        pal.setColor(G.Disabled, role, QColor(t["dis"]))
    return pal


def apply(mode):
    """Make `mode` the table in force: the C_* colours that paint code reads at paint time."""
    global MODE, T, C_TITLE, C_BG, C_DEEP, C_LINE, C_BORDER, C_HOVER, C_PRESS, C_CHECKED, C_TEXT, C_DIM, C_GREY
    global C_DIS, C_ACCENT, C_ACCENT_HI, C_SNAP, C_DIALOG, C_FIELD, C_CELL, C_LINK, C_FILLBOX, C_SWATCH_EDGE
    global C_SWATCH_HOVER, C_TOAST_BG, C_TOAST_BORDER
    MODE = "light" if mode == "light" else "dark"
    T = t = table(MODE)
    C_TITLE, C_BG, C_DEEP, C_LINE = QColor(t["title"]), QColor(t["bg"]), QColor(t["deep"]), QColor(t["line"])
    C_BORDER, C_HOVER, C_PRESS = QColor(t["border"]), QColor(t["hover"]), QColor(t["press"])
    C_CHECKED, C_TEXT, C_DIM = QColor(t["checked"]), QColor(t["text"]), QColor(t["dim"])
    C_GREY, C_DIS, C_ACCENT = QColor(t["grey"]), QColor(t["dis"]), QColor(t["accent"])
    C_ACCENT_HI, C_SNAP = QColor(t["accent_hi"]), QColor(t["snap"])
    C_DIALOG, C_FIELD, C_CELL, C_LINK = QColor(t["dialog"]), QColor(t["field"]), QColor(t["cell"]), QColor(t["link"])
    C_FILLBOX, C_SWATCH_EDGE, C_SWATCH_HOVER = QColor(t["fillbox"]), QColor(t["swatch_edge"]), QColor(t["swatch_hover"])
    C_TOAST_BG, C_TOAST_BORDER = QColor(t["field"]), QColor(t["field_border"])


apply("dark")


# ------------------------------------------------------------------ hard-pixel text
_font_cache = {}


def family():
    """The interface font family: the library's "ui" role (nfua_common.fonts)."""
    from nfua_common import fonts
    return fonts.family("ui")


def ui_font(pt=9, bold=False):
    f = QFont(family())
    f.setPointSizeF(pt)
    f.setBold(bold)
    f.setStyleStrategy(QFont.StyleStrategy.NoAntialias)
    f.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
    return f


def device_font(font, dpr):
    """Pixel-size, fully hinted, non-antialiased copy of `font` for device pixels."""
    key = (font.key(), dpr)
    f = _font_cache.get(key)
    if f is None:
        f = QFont(font)
        px = font.pixelSize() * dpr if font.pixelSize() > 0 else font.pointSizeF() * 96.0 * dpr / 72.0
        f.setPixelSize(max(4, int(round(px))))
        f.setStyleStrategy(QFont.StyleStrategy.NoAntialias)
        f.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
        f.setKerning(False)
        _font_cache[key] = f
    return f


def _dpr(painter):
    dev = painter.device()
    try:
        return dev.devicePixelRatioF() if dev is not None else 1.0
    except AttributeError:
        return 1.0


def draw_text(painter, rect, flags, text, color, font=None):
    """Draw `text` in logical `rect` with Qt alignment `flags` in hard device pixels."""
    if not text:
        return
    d = _dpr(painter)
    font = font or painter.font()
    t = painter.worldTransform()
    if d <= 1.0 or t.m11() != 1 or t.m22() != 1 or t.m12() != 0 or t.m21() != 0:
        painter.save()
        painter.setPen(QPen(QColor(color)))
        painter.setFont(font)
        painter.drawText(QRectF(rect), int(flags), text)
        painter.restore()
        return
    r = QRectF(rect)
    ox, oy = t.dx(), t.dy()
    dev_rect = QRect(int(math.floor((r.x() + ox) * d)), int(math.floor((r.y() + oy) * d)),
                     max(1, int(math.ceil(r.width() * d))), max(1, int(math.ceil(r.height() * d))))
    df = device_font(font, d)
    fm = QFontMetrics(df)
    need = fm.boundingRect(QRect(0, 0, dev_rect.width(), dev_rect.height()), int(flags), text)
    area = need.united(QRect(0, 0, dev_rect.width(), dev_rect.height())).adjusted(-2, -2, 2, 2)
    img = QImage(area.width(), area.height(), QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = QPainter(img)
    p.setFont(df)
    p.setPen(QPen(QColor(color)))
    p.translate(-area.x(), -area.y())
    p.drawText(QRect(0, 0, dev_rect.width(), dev_rect.height()), int(flags), text)
    p.end()
    img.setDevicePixelRatio(d)
    painter.save()
    painter.resetTransform()
    painter.drawImage(QPointF((dev_rect.x() + area.x()) / d, (dev_rect.y() + area.y()) / d), img)
    painter.restore()


def text_width(text, font, widget=None, dpr=None):
    d = dpr or (widget.devicePixelRatioF() if widget is not None else 2.0)
    return QFontMetrics(device_font(font, d)).horizontalAdvance(text) / d


class Style(QProxyStyle):
    """Fusion with hard-pixel item text (labels, buttons, check boxes, menu bar) and
    mnemonics (underlined only while Alt is down)."""
    mnemonics = False

    def styleHint(self, hint, opt=None, widget=None, ret=None):
        if hint == QStyle.StyleHint.SH_UnderlineShortcut:
            return 1 if Style.mnemonics else 0
        return super().styleHint(hint, opt, widget, ret)

    def drawItemText(self, painter, rect, flags, pal, enabled, text, role=QPalette.ColorRole.NoRole):
        if role == QPalette.ColorRole.NoRole:
            color = painter.pen().color()
        else:
            group = QPalette.ColorGroup.Active if enabled else QPalette.ColorGroup.Disabled
            color = pal.color(group, role)
        if not Style.mnemonics:
            flags = (int(flags) & ~int(Qt.TextFlag.TextShowMnemonic)) | int(Qt.TextFlag.TextHideMnemonic)
        # hard-pixel text runs a little wider than Qt's logical metrics: the style sheet
        # clips labels to the logical text rect, the widget edge is enough
        painter.save()
        painter.setClipping(False)
        draw_text(painter, rect, flags, text, color)
        painter.restore()


def _crisp_extra(widget, text):
    """How much wider the hard-pixel text is than Qt's logical measure of it."""
    plain = text.replace("&&", "\0").replace("&", "").replace("\0", "&")
    d = widget.devicePixelRatioF() or 2.0
    return max(0, int(math.ceil(text_width(plain, widget.font(), dpr=d) -
                                QFontMetrics(widget.font()).horizontalAdvance(plain))) + 3)


class CheckBox(QCheckBox):
    """QCheckBox sized for its hard-pixel label."""

    def sizeHint(self):
        s = super().sizeHint()
        return QSize(s.width() + _crisp_extra(self, self.text()), s.height())

    def minimumSizeHint(self):
        return self.sizeHint()


class RadioButton(QRadioButton):
    def sizeHint(self):
        s = super().sizeHint()
        return QSize(s.width() + _crisp_extra(self, self.text()), s.height())

    def minimumSizeHint(self):
        return self.sizeHint()


class CrispLabel(QLabel):
    """QLabel for (word-wrapped) plain text in hard pixels (a word-wrapped QLabel paints
    through the rich-text engine, which never reaches the style)."""

    def _flags(self):
        f = int(self.alignment())
        if self.wordWrap():
            f |= int(Qt.TextFlag.TextWordWrap)
        return f

    def _text_size(self, width):
        d = self.devicePixelRatioF() or 1.0
        fm = QFontMetrics(device_font(self.font(), d))
        w = int(width * d) if width > 0 else 100000
        r = fm.boundingRect(QRect(0, 0, w, 1000000), self._flags(), self.text())
        return math.ceil(r.width() / d), math.ceil(r.height() / d)

    def hasHeightForWidth(self):
        return self.wordWrap()

    def heightForWidth(self, w):
        m = self.contentsMargins()
        return self._text_size(w - m.left() - m.right())[1] + m.top() + m.bottom() + 1

    def sizeHint(self):
        m = self.contentsMargins()
        w, h = self._text_size(0)
        if self.wordWrap():
            w = min(w, 480)
            h = self._text_size(w)[1]
        return QSize(w + m.left() + m.right() + 2, h + m.top() + m.bottom() + 1)

    def minimumSizeHint(self):
        if self.wordWrap():
            s = self.sizeHint()
            return QSize(min(s.width(), 200), self.heightForWidth(min(s.width(), 200)))
        return self.sizeHint()

    def paintEvent(self, ev):
        p = QPainter(self)
        color = self.palette().color(QPalette.ColorGroup.Active if self.isEnabled() else QPalette.ColorGroup.Disabled,
                                     self.foregroundRole())
        draw_text(p, self.contentsRect(), self._flags(), self.text(), color, self.font())
        p.end()


# ------------------------------------------------------------------ symbol glyphs (library slots)
# The picture of each symbol comes from the shared slot (nfua_common.assets): the user's choice if
# one is assigned, else the library's free stand-in. Nothing is bundled here.
G_UNDO, G_REDO, G_CHECK, G_CANCEL = "symbol.undo", "symbol.redo", "symbol.check", "symbol.cancel"
G_ZOOM_IN, G_ZOOM_OUT, G_SWAP = "symbol.zoom-in", "symbol.zoom-out", "symbol.switch"

_gpix = {}


def draw_glyph(p, slot, cx, cy, size, color, mirror=False):
    """Draw the shared symbol SLOT centred on (cx, cy), `size` logical px, in COLOR."""
    from nfua_common import assets
    from nfua_common.qt import assets as qassets
    dpr = max(1.0, p.device().devicePixelRatioF()) if hasattr(p.device(), "devicePixelRatioF") else 1.0
    col = QColor(color).name()
    key = (slot, int(size), col, dpr)
    pm = _gpix.get(key)
    if pm is None:
        pm = qassets.pixmap(assets.resolve(slot, int(round(size))), int(round(size)), colour=col, ratio=dpr)
        _gpix[key] = pm
    if pm.isNull():
        return False
    p.save()
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    p.translate(cx, cy)
    if mirror:
        p.scale(-1, 1)
    w = pm.width() / pm.devicePixelRatio()
    h = pm.height() / pm.devicePixelRatio()
    p.drawPixmap(QPointF(-w / 2, -h / 2), pm)
    p.restore()
    return True


# ------------------------------------------------------------------ own tool icons
def _pen(color, w=1.5, cap=Qt.PenCapStyle.RoundCap):
    pen = QPen(QColor(color), w)
    pen.setCapStyle(cap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def draw_tool_icon(p, name, rc, color, accent=None):
    """Simple line icons drawn in a 20x20 box scaled into rect `rc` (logical px)."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    k = min(rc.width(), rc.height()) / 20.0
    p.translate(rc.x() + (rc.width() - 20 * k) / 2, rc.y() + (rc.height() - 20 * k) / 2)
    p.scale(k, k)
    col = QColor(color)
    acc = QColor(accent) if accent is not None else col
    pen = _pen(col, 1.4)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    P = QPointF
    if name == "select":
        dash = QPen(col, 1.4)
        dash.setDashPattern([2.0, 1.6])
        p.setPen(dash)
        p.drawRect(QRectF(3, 4, 14, 12))
    elif name == "lasso":
        dash = QPen(col, 1.4)
        dash.setDashPattern([2.0, 1.6])
        p.setPen(dash)
        path = QPainterPath(P(5, 13))
        path.cubicTo(P(1, 8), P(6, 2), P(12, 3))
        path.cubicTo(P(19, 4), P(19, 12), P(12, 13))
        path.cubicTo(P(9, 13.5), P(7, 13.5), P(5, 13))
        p.drawPath(path)
        p.setPen(_pen(col, 1.4))
        p.drawLine(P(6, 13.5), P(8, 18))
    elif name == "crop":
        p.setPen(_pen(col, 1.6, Qt.PenCapStyle.SquareCap))
        p.drawPolyline(QPolygonF([P(5, 1.5), P(5, 15), P(18.5, 15)]))
        p.drawPolyline(QPolygonF([P(1.5, 5), P(15, 5), P(15, 18.5)]))
    elif name == "pencil":
        path = QPainterPath(P(3, 17))
        path.lineTo(P(4, 13))
        path.lineTo(P(14, 3))
        path.lineTo(P(17, 6))
        path.lineTo(P(7, 16))
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(P(12, 5), P(15, 8))
        p.setBrush(col)
        p.drawPolygon(QPolygonF([P(3, 17), P(3.6, 14.8), P(5.2, 16.4)]))
    elif name == "brush":
        p.drawLine(P(17, 3), P(9.5, 10.5))
        path = QPainterPath(P(9.5, 10.5))
        path.cubicTo(P(7, 9), P(4.5, 11), P(5, 14))
        path.cubicTo(P(5, 16), P(4, 17), P(2.5, 17.5))
        path.cubicTo(P(6, 18.5), P(10.5, 17), P(10, 12.5))
        path.closeSubpath()
        p.setBrush(acc)
        p.drawPath(path)
    elif name == "highlighter":
        path = QPainterPath(P(6, 15))
        path.lineTo(P(4, 13))
        path.lineTo(P(13, 4))
        path.lineTo(P(16, 7))
        path.lineTo(P(7, 16))
        path.closeSubpath()
        p.drawPath(path)
        p.drawPolyline(QPolygonF([P(4, 13), P(2.5, 16.5), P(5, 15.8)]))
        hp = QPen(QColor(255, 230, 0) if accent is None else acc, 2.2)
        p.setPen(hp)
        p.drawLine(P(9, 18.5), P(18.5, 18.5))
    elif name == "line":
        p.drawLine(P(3, 17), P(17, 3))
    elif name == "arrow":
        p.drawLine(P(3, 17), P(16, 4))
        p.setBrush(col)
        p.drawPolygon(QPolygonF([P(17.5, 2.5), P(15.8, 9), P(11, 4.2)]))
    elif name == "rect":
        p.drawRect(QRectF(3, 4.5, 14, 11))
    elif name == "ellipse":
        p.drawEllipse(QRectF(2.5, 4.5, 15, 11))
    elif name == "text":
        f = QFont(family())
        f.setPixelSize(16)
        f.setBold(True)
        path = QPainterPath()
        path.addText(0, 0, f, "A")
        br = path.boundingRect()
        path.translate(10 - br.center().x(), 10 - br.center().y())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPath(path)
    elif name == "fill":
        body = QPolygonF([P(3, 9), P(9, 3), P(15.5, 9.5), P(9.5, 15.5)])
        p.drawPolygon(body)
        p.drawLine(P(6, 6), P(4, 4))
        p.setBrush(acc)
        p.setPen(Qt.PenStyle.NoPen)
        drop = QPainterPath(P(17, 11))
        drop.cubicTo(P(19.5, 14.5), P(19, 17), P(17, 17))
        drop.cubicTo(P(15, 17), P(14.5, 14.5), P(17, 11))
        p.drawPath(drop)
    elif name == "eraser":
        p.drawPolygon(QPolygonF([P(2.5, 12.5), P(10, 5), P(17, 12), P(11, 18), P(8, 18)]))
        p.setBrush(col)
        p.drawPolygon(QPolygonF([P(10, 5), P(17, 12), P(13.5, 15.5), P(6.5, 8.5)]))
        p.drawLine(P(11, 18), P(18, 18))
    elif name == "picker":
        p.drawLine(P(3, 17), P(10, 10))
        p.drawPolyline(QPolygonF([P(3, 17), P(2.5, 15.5), P(9, 9)]))
        p.setBrush(col)
        p.drawPolygon(QPolygonF([P(8, 8.5), P(11.5, 12), P(13.5, 10), P(10, 6.5)]))
        p.drawEllipse(QPointF(14.5, 5.5), 3.2, 3.2)
    elif name == "blur":
        p.setPen(Qt.PenStyle.NoPen)
        for i, (x, y, r) in enumerate(((6, 7, 3.2), (13.5, 7, 3.2), (6, 14, 3.2), (13.5, 14, 3.2))):
            c = QColor(col)
            c.setAlphaF((1.0, 0.55, 0.55, 0.3)[i])
            p.setBrush(c)
            p.drawEllipse(QPointF(x, y), r, r)
    elif name == "pixelate":
        p.setPen(Qt.PenStyle.NoPen)
        for gy in range(3):
            for gx in range(3):
                c = QColor(col)
                c.setAlphaF((1.0, 0.35)[(gx + gy) % 2])
                p.setBrush(c)
                p.drawRect(QRectF(3 + gx * 4.8, 3 + gy * 4.8, 4.4, 4.4))
    elif name == "rotate":
        path = QPainterPath()
        path.arcMoveTo(QRectF(3, 3, 14, 14), 120)
        path.arcTo(QRectF(3, 3, 14, 14), 120, -260)
        p.drawPath(path)
        end = path.currentPosition()
        p.setBrush(col)
        p.drawPolygon(QPolygonF([P(end.x() - 3.5, end.y() - 1), P(end.x() + 2.5, end.y() - 3.2), P(end.x() + 0.8, end.y() + 3)]))
    elif name == "resize":
        p.drawRect(QRectF(2.5, 7.5, 9, 9))
        p.drawPolyline(QPolygonF([P(9, 3), P(17, 3), P(17, 11)]))
        p.drawLine(P(17, 3), P(11, 9))
    elif name == "autocrop":
        p.setPen(_pen(col, 1.6, Qt.PenCapStyle.SquareCap))
        p.drawPolyline(QPolygonF([P(5, 1.5), P(5, 15), P(18.5, 15)]))
        p.drawPolyline(QPolygonF([P(1.5, 5), P(15, 5), P(15, 18.5)]))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(acc)
        p.drawRect(QRectF(7.5, 7.5, 5, 5))
    p.restore()


# ------------------------------------------------------------------ menu
class Menu(QMenu):
    """QMenu painting itself: menu (dark or light) with hard-pixel text."""
    def submenu(self, title):
        m = Menu(title, self)
        self.addMenu(m)
        return m

    def sizeHint(self):
        s = super().sizeHint()
        widest_sc = 0
        arrow = 0
        for a in self.actions():
            if a.isSeparator() or not a.isVisible():
                continue
            sc = a.text().partition("\t")[2] or a.shortcut().toString(a.shortcut().SequenceFormat.NativeText)
            if sc:
                widest_sc = max(widest_sc, text_width(sc, self.font(), self))
            if a.menu() is not None:
                arrow = 20
        want = int(math.ceil(self._shortcut_x(self.font()) + widest_sc + 24 + arrow))
        if not widest_sc:
            want -= 32
        if want > s.width():
            s.setWidth(want)
        return s

    def paintEvent(self, ev):
        c = {"bg": QColor(T["menu_bg"]), "border": QColor(T["menu_border"]), "text": QColor(T["text"]),
             "dis": QColor(T["dis"]), "sel": QColor(T["menu_sel"]), "sel_dis": QColor(T["menu_sel_dis"]),
             "sep": QColor(T["menu_sep"])}
        p = QPainter(self)
        p.fillRect(self.rect(), c["bg"])
        for fr in (QRect(0, 0, self.width(), 1), QRect(0, self.height() - 1, self.width(), 1),    # the frame: 1 logical px
                   QRect(0, 0, 1, self.height()), QRect(self.width() - 1, 0, 1, self.height())):  # on every side, same weight
            p.fillRect(fr, c["border"])
        font = self.font()
        active = self.activeAction()
        for a in self.actions():
            if not a.isVisible():
                continue
            r = self.actionGeometry(a)
            if not r.intersects(ev.rect()):
                continue
            if a.isSeparator():
                p.fillRect(QRect(28, r.center().y(), self.width() - 30, 1), c["sep"])
                continue
            enabled = a.isEnabled()
            if a is active:
                # inside the 1 px frame with a 2 px margin on every side that touches it (first /
                # last item: top / bottom too); inner column edges stay as they are
                p.fillRect(r.intersected(self.rect().adjusted(2, 2, -2, -2)),
                           c["sel"] if enabled else c["sel_dis"])
            col = c["text"] if enabled else c["dis"]
            if a.isCheckable() and a.isChecked():
                self._check(p, QRect(r.x() + 8, r.y(), 16, r.height()), col)
            label, _, sc = a.text().partition("\t")
            if not sc and not a.shortcut().isEmpty():
                sc = a.shortcut().toString(a.shortcut().SequenceFormat.NativeText)
            flags = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft | \
                (Qt.TextFlag.TextShowMnemonic if Style.mnemonics else Qt.TextFlag.TextHideMnemonic)
            draw_text(p, QRect(r.x() + 30, r.y(), r.width() - 30, r.height()), flags, label, col, font)
            if sc:
                x = self._shortcut_x(font)
                draw_text(p, QRect(x, r.y(), r.right() - x, r.height()),
                          Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, sc, col, font)
            if a.menu() is not None:
                y = r.center().y()
                x = r.right() - 12
                p.save()
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(col)
                p.drawPolygon(QPolygonF([QPointF(x - 2, y - 4), QPointF(x + 2, y), QPointF(x - 2, y + 4)]))
                p.restore()
        p.end()

    def _shortcut_x(self, font):
        best = 0
        for a in self.actions():
            if a.isSeparator():
                continue
            best = max(best, text_width(a.text().partition("\t")[0].replace("&", ""), font, self))
        return int(30 + best + 32)

    @staticmethod
    def _check(p, r, col):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QPen(col, 1.5))
        cx, cy = r.center().x(), r.center().y()
        p.drawPolyline(QPolygonF([QPointF(cx - 4, cy), QPointF(cx - 1.5, cy + 3), QPointF(cx + 4, cy - 3.5)]))
        p.restore()


# ------------------------------------------------------------------ message dialog
def ask(parent, title, text, buttons=("OK",), default=0, escape=None, icon=None):
    """A message dialog in hard-pixel text (QMessageBox draws its text
    through the rich-text engine: another font, scaled 2x, jagged).  Returns the index of
    the clicked button; Esc / closing gives `escape` (default: the last button)."""
    from PyQt6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QVBoxLayout
    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    dlg.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(22, 18, 14, 12)
    lay.setSpacing(16)
    lab = CrispLabel(text)
    lab.setWordWrap(True)
    lab.setFont(ui_font(10))
    lab.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    lay.addWidget(lab)
    row = QHBoxLayout()
    row.setSpacing(8)
    row.addStretch(1)
    esc = len(buttons) - 1 if escape is None else escape
    result = [esc]
    for i, t in enumerate(buttons):
        b = QPushButton(t)
        b.setMinimumWidth(int(text_width(t.replace("&", ""), b.font(), dpr=2.0)) + 40)
        b.setAutoDefault(True)               # Enter presses the focused button (Tab moves focus)
        b.setDefault(i == default)
        b.clicked.connect(lambda _c=False, i=i: (result.__setitem__(0, i), dlg.accept()))
        row.addWidget(b)
        if i == default:
            b.setFocus()
        if "&" in t.replace("&&", ""):        # plain letter works too, (S, N)
            from PyQt6.QtGui import QKeySequence, QShortcut
            letter = t.replace("&&", "")[t.replace("&&", "").index("&") + 1]
            QShortcut(QKeySequence(letter.upper()), dlg, b.click)
    lay.addLayout(row)
    dlg.setMinimumWidth(360)
    dlg.exec()
    return result[0]
