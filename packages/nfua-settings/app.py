"""NFUA Settings window (dark or light: look.py). Draws the pages described in pages/*.py.

Started through run.py (single instance: a second start hands its request to the running
window over a local socket).  All sizes are logical pixels; Qt doubles them on this 200 % screen.
"""

import contextlib
import os
import sys

from PyQt6.QtCore import QEvent, QProcess, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (QAbstractSpinBox, QApplication, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel,
                             QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton,
                             QScrollArea, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

import wire                                     # first: it finds nfua-common
from nfua_common import cli, instance, winstate
from nfua_common.qt import leave, widgets
from nfua_common.qt import winstate as qws
from nfua_common.qt.instance import QtLineServer

import model
import controls
import appnames
import look
import tidy
import store
from look import K

HERE = os.path.dirname(os.path.realpath(__file__))

NAV_W = 320

# the application style sheet as a template over look.K (dark and light values: look.PAIRS)
SHEET = """
* { font-family:'%(font_ui)s'; font-size:15px; color:%(s_text)s; }
QWidget#root, QWidget#page, QWidget#home, QScrollArea, QWidget#pagebody { background:%(s_bg)s; border:none; }
QWidget#nav { background:%(s_nav)s; }
QToolTip { background:%(s_tip)s; color:%(s_tip_text)s; border:1px solid %(s_tip_border)s; padding:2px 4px; font-size:12px; }
QLabel#title { font-size:28px; font-weight:300; }
QLabel#hometitle { font-size:28px; font-weight:300; }
QLabel#header { font-size:20px; }
QLabel#dim, QLabel#stored { color:%(s_dim)s; font-size:13px; }
QLabel#err { color:%(s_err)s; font-size:13px; }
QLabel#ok { color:%(s_ok)s; font-size:13px; }
QLabel#warn { color:%(s_warn)s; font-size:14px; }
QDialog { background:%(s_nav)s; }
QLabel#lock { color:%(s_dim)s; font-size:13px; }
QLabel#navtitle { font-size:15px; font-weight:600; }
QLabel#apptitle { font-size:12px; }
QLineEdit#search { background:%(s_search)s; border:1px solid %(s_field_border)s; padding:0 34px 0 10px; height:34px;
    selection-background-color:%(s_accent)s; }
QLineEdit#search:hover { border-color:%(s_field_hover)s; }
QLineEdit#search:focus { border:2px solid %(s_accent)s; padding:0 33px 0 9px; background:%(s_field)s; }
QListWidget#results { background:%(s_popup)s; border:1px solid %(s_popup_border)s; outline:0; }
QListWidget#results::item { padding:7px 10px; }
QListWidget#results::item:selected, QListWidget#results::item:hover { background:%(s_popup_hover)s; color:%(s_text)s; }
QListWidget#listedit { background:%(s_bg)s; border:1px solid %(s_popup_border)s; outline:0; }
QPushButton { background:%(s_control)s; border:2px solid %(s_control)s; padding:4px 18px; min-height:22px; }
QPushButton:hover { border-color:%(s_button_hover)s; }
QPushButton:pressed { background:%(s_button_pressed)s; border-color:%(s_button_pressed)s; }
QPushButton:disabled { color:%(s_disabled)s; }
QPushButton#link { background:transparent; border:none; color:%(s_link)s; padding:2px 0; text-align:left; }
QPushButton#link:hover { color:%(s_link_hover)s; }
QComboBox, QSpinBox { background:%(s_field)s; border:2px solid %(s_field_border)s; padding:3px 8px; min-height:22px; min-width:230px; max-width:230px; }
QComboBox#widecombo { max-width:520px; }
QLineEdit#textitem { background:%(s_field)s; border:2px solid %(s_field_border)s; padding:3px 8px; min-height:22px; }
QLineEdit#textitem:hover { border-color:%(s_field_hover)s; }
QLineEdit#textitem:focus { border-color:%(s_accent)s; }
QLineEdit#textitem:disabled { color:%(s_disabled)s; border-color:%(s_disabled_border)s; }
QSpinBox { max-width:90px; }
QSpinBox { min-width:90px; }
QComboBox:hover, QSpinBox:hover { border-color:%(s_field_hover)s; }
QComboBox:disabled, QSpinBox:disabled { color:%(s_disabled)s; border-color:%(s_disabled_border)s; }
QComboBox::drop-down { border:none; width:28px; }
QComboBox::down-arrow { image:none; width:0; height:0; }
QComboBox QAbstractItemView { background:%(s_popup)s; border:1px solid %(s_popup_border)s; outline:0;
    selection-background-color:%(s_sel)s; selection-color:%(s_sel_text)s; }
QPlainTextEdit { background:%(s_output)s; border:1px solid %(s_output_border)s; font-family:'%(font_mono)s'; font-size:12px; }
QScrollBar:vertical { background:%(s_scroll)s; width:12px; margin:0; }
QScrollBar::handle:vertical { background:%(s_scroll_handle)s; min-height:24px; }
QScrollBar::handle:hover { background:%(s_scroll_hover)s; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QScrollBar::add-page, QScrollBar::sub-page { background:%(s_scroll)s; }
"""


def __getattr__(name):
    if name == "STYLE":                 # the sheet of the mode in force (tests style a lone page with it)
        return SHEET % K + look.indicators()
    raise AttributeError(name)


class Glyph(controls.Glyph):
    """One symbol (controls.Glyph: the library's shared slot for an old icon-font code point, drawn whole
    in a cell of px + 2)."""

    def __init__(self, code, px=16, color="s_text", parent=None):
        super().__init__(code, px, color, None, parent)


def swatch_icon(colours, px=16):
    """A small picture of a colour set for a dropdown entry: one colour fills it, 9 colours make a 3 x 3 grid,
    other counts make stripes. None = the text colour."""
    from PyQt6.QtGui import QIcon, QPixmap
    dpr = QApplication.instance().devicePixelRatio() if QApplication.instance() else 1.0
    dev = int(round(px * dpr))
    pm = QPixmap(dev, dev)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    cols = [QColor(c) if c else QColor(K.get("s_text", "#ffffff")) for c in (colours or [None])]
    if len(cols) == 9:
        cell = dev // 3
        for i, c in enumerate(cols):
            p.fillRect((i % 3) * cell, (i // 3) * cell, cell - (1 if dev >= 12 else 0), cell - (1 if dev >= 12 else 0), c)
    else:
        n = len(cols)
        for i, c in enumerate(cols):
            x0, x1 = dev * i // n, dev * (i + 1) // n
            p.fillRect(x0, 0, x1 - x0, dev, c)
    p.end()
    pm.setDevicePixelRatio(dpr)
    return QIcon(pm)


def app_icon():
    """The user's "Apps & Admin Tools" picture app-settings, every carried size (appicon.py, icons/app)."""
    import appicon
    return appicon.qicon()


class Toggle(QWidget):
    """Toggle switch: 44 x 20, knob slides; text On / Off beside it."""
    toggled = pyqtSignal(bool)

    def __init__(self, on=False, parent=None):
        super().__init__(parent)
        self._on = bool(on)
        self.setFixedSize(44, 20)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def isChecked(self):
        return self._on

    def setChecked(self, on):
        self._on = bool(on)
        self.update()

    def click(self):
        if self.isEnabled():
            self._on = not self._on
            self.update()
            self.toggled.emit(self._on)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.click()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return):
            self.click()
        else:
            super().keyPressEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(1, 1, 42, 18)
        en = self.isEnabled()
        if self._on:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(K["s_accent" if en else "s_switch_dead_fill"]))
            p.drawRoundedRect(r, 9, 9)
            p.setBrush(QColor(K["s_switch_knob" if en else "s_switch_dead_knob"]))
            p.drawEllipse(QRectF(29, 5, 10, 10))
        else:
            p.setPen(QPen(QColor(K["s_text" if en else "s_switch_dead"]), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r, 9, 9)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(K["s_text" if en else "s_switch_dead"]))
            p.drawEllipse(QRectF(5, 5, 10, 10))


class Row(QWidget):
    """Clickable row with icon + text: nav entries, Home, back."""
    clicked = pyqtSignal()

    def __init__(self, code, text, height=40, parent=None, icon=None):
        super().__init__(parent)
        self.setFixedHeight(height)
        self.selected = False
        self._hover = False
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 0, 8, 0)
        lay.setSpacing(16)
        import settingsicons
        self.icon = settingsicons.Icon(icon, code, NAV_ICON, "accent")      # a page without a picture: its glyph, also in the accent
        lay.addWidget(self.icon)
        self.text = QLabel(text)
        self.text.setStyleSheet("background:transparent; font-size:14px;")
        lay.addWidget(self.text, 1)

    def setSelected(self, on):
        self.selected = on
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        if self._hover:
            p.fillRect(self.rect(), QColor(K["s_hover"]))
        if self.selected:
            p.fillRect(QRect(0, 8, 4, self.height() - 16), QColor(K["s_accent"]))


NAV_ICON = 20                      # logical px of the left pane's icons, Back and Home included (the user: 16 was too small)
TILE_ICON = 48                     # logical px of a Home tile's icon (the user's pick, 2026-11-19, from the 32 / 36 / 40 / 48 sheet)
STACK_ICON = 64                    # the stacked layout's icon box (the old Home's proportions: about 56 px of art in a 64 px box)
# the stacked layout, in logical px, measured from the user's screenshot of the early Home page (100 %):
# icon top -> title top 69, title -> description 23, description about 170 wide, 2 lines at most,
# column pitch 232, row pitch 214 (now 160, below), 5 columns. The column pitch here is 224: 232 fits only 4 columns in the first window
# width (1130); 224 (the tiles carry their own white space, no extra margin) gives the 5.
# Rows: the user found 214 too tall (2026-11-20): the tile is its content + about 12 px (icon 8 + 64, title, 2 lines of
# description = about 134), row pitch 160.
STACK_W, STACK_H, STACK_GAP_X, STACK_GAP_Y = 212, 146, 12, 14
STACK_TOP, STACK_TITLE, STACK_DESC, STACK_DESC_W = 8, 69, 23, 170


class Tile(QWidget):
    """Home page category tile."""
    clicked = pyqtSignal()
    W, H = 250, 84

    def __init__(self, cat, parent=None, layout=None):
        super().__init__(parent)
        self.cat = cat
        self._hover = False
        import iconlook
        self.layout_kind = layout or iconlook.home_layout()
        if self.layout_kind == "stacked":
            self._stacked()
            return
        self.setFixedSize(self.W, self.H)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 10, 8, 10)
        lay.setSpacing(14)
        import settingsicons
        self.icon = settingsicons.Icon(settingsicons.CATEGORY.get(cat.id), cat.icon, TILE_ICON, "s_link")
        lay.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(1)
        t = QLabel(cat.title)
        t.setStyleSheet("background:transparent;")
        d = QLabel(cat.desc)
        d.setObjectName("dim")
        d.setWordWrap(True)
        d.setStyleSheet("background:transparent; font-size:12px;")
        d.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        col.addWidget(t)
        col.addWidget(d, 1)
        lay.addLayout(col, 1)

    def _stacked(self):
        """The early Home page's tile: the icon centred on top, the title and a 2-line description centred under it."""
        import settingsicons
        self.setFixedSize(STACK_W, STACK_H)
        px = STACK_ICON
        self.icon = settingsicons.Icon(settingsicons.CATEGORY.get(self.cat.id), self.cat.icon, px, "s_link", self)
        self.icon.move((STACK_W - (px + 2)) // 2, STACK_TOP - 1)
        t = QLabel(self.cat.title, self)
        t.setObjectName("tiletitle")
        t.setStyleSheet("background:transparent;")
        t.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        t.setGeometry(4, STACK_TOP + STACK_TITLE, STACK_W - 8, max(22, t.fontMetrics().height() + 2))
        d = QLabel(self.cat.desc, self)
        d.setObjectName("dim")
        d.setWordWrap(True)
        d.setStyleSheet("background:transparent; font-size:12px;")
        f = QFont(d.font())
        f.setPixelSize(12)
        d.setFont(f)                                             # so the 2-line height below is measured in it
        d.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        max_desc_h = STACK_H - (STACK_TOP + STACK_TITLE + STACK_DESC) - 2
        lines = max(d.fontMetrics().lineSpacing() * 2 + 2, min(d.heightForWidth(STACK_DESC_W), max_desc_h))
        d.setGeometry((STACK_W - STACK_DESC_W) // 2, STACK_TOP + STACK_TITLE + STACK_DESC, STACK_DESC_W, lines)
        self.title_label, self.desc_label = t, d

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, _):
        if self._hover:
            p = QPainter(self)
            p.setPen(QPen(QColor(K["s_tile_border"]), 2))
            p.drawRect(self.rect().adjusted(1, 1, -1, -1))


class TileGrid(QWidget):
    """Tiles in as many columns as fit, centred on the home page."""

    def __init__(self, tiles, parent=None):
        super().__init__(parent)
        self.tiles = []
        self.set_tiles(tiles)

    def set_tiles(self, tiles):
        for t in self.tiles:
            t.setParent(None)
            t.deleteLater()
        self.tiles = tiles
        for t in tiles:
            t.setParent(self)
            t.show()
        self.arrange(self.width())

    def minimumSizeHint(self):
        return QSize(0, self.minimumHeight())

    def arrange(self, width):
        if not self.tiles:
            return
        width = max(1, width)
        stacked = getattr(self.tiles[0], "layout_kind", "side") == "stacked"
        tw, th = self.tiles[0].width(), self.tiles[0].height()
        gx, gy = (STACK_GAP_X, STACK_GAP_Y) if stacked else (14, 14)
        margin = 10 if stacked else 40                    # stacked tiles carry their own white space
        cols = max(1, min(len(self.tiles), (width - margin + gx) // (tw + gx), 5))
        x0 = max(0, (width - (cols * tw + (cols - 1) * gx)) // 2)
        for i, t in enumerate(self.tiles):
            r, c = divmod(i, cols)
            t.move(x0 + c * (tw + gx), r * (th + gy))
        rows = (len(self.tiles) + cols - 1) // cols
        self.setFixedHeight(rows * (th + gy))

    def resizeEvent(self, e):
        self.arrange(self.width())


class SearchBox(QLineEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("search")
        self.setPlaceholderText("Find a setting")
        self.setFixedHeight(36)
        self.mag = Glyph(0xE721, 14, "s_search_glyph", self)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.mag.move(self.width() - 28, (self.height() - self.mag.height()) // 2)


class ItemWidget(QWidget):
    """One setting on a page: label, control, description, storage line, lock / error line."""

    def __init__(self, item, win):
        super().__init__()
        self.item, self.win = item, win
        self.control = None
        self.state = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)
        self.lay = lay
        k = item.kind
        if k == "header":
            lay.setContentsMargins(0, 18, 0, 2)
            h = QLabel(item.label)
            h.setObjectName("header")
            lay.addWidget(h)
            if item.desc:
                self._dim(appnames.plain(item.desc))
            return
        if k == "note":
            self._dim(appnames.plain(item.label), getattr(item, "tone", None) or "dim")
            return
        if k == "custom":
            self.control = item.action(win)
            lay.addWidget(self.control)
            return
        if k == "expander":
            lay.setContentsMargins(0, 18, 0, 4)
            self.control = QPushButton("")
            self.control.setObjectName("expander")
            self.control.setCursor(Qt.CursorShape.PointingHandCursor)
            self.control.setFlat(True)
            look.styled(self.control, "QPushButton#expander { border:none; background:transparent; padding:4px 0; "
                                      "min-height:0; font-size:20px; color:%(s_text)s; text-align:left; }")
            lay.addWidget(self.control, 0, Qt.AlignmentFlag.AlignLeft)
            if item.desc:
                self._dim(item.desc)
            self.control.clicked.connect(lambda: win.set_expanded(item.key, not win.expanded(item.key)))
            self.show_expanded(win.expanded(item.key))
            return
        self.label_widget = None
        if item.label and k != "link":
            lab = QLabel(item.label)
            lab.setWordWrap(True)
            self.label_widget = lab
            if tidy.tidy(item):
                tip = self.details()
                if tip:
                    lab.setToolTip(tip)
                    lab.setProperty("technical", True)
            if getattr(item, "faded", False):
                lab.setObjectName("faded")
                look.styled(lab, "QLabel#faded { color:%(s_dim)s; }")
            lay.addWidget(lab)
        self.error = None
        try:
            cur = item.get() if item.get else None
        except store.Missing as e:
            cur, self.error = None, str(e)
        except Exception as e:                       # a page must never take the window down
            cur, self.error = None, "could not be read: %s" % e
        self.value = cur
        locked = bool(item.readonly) or item.set is None or self.error is not None
        if self.error is not None and k not in ("button", "link"):
            e = QLabel("Not available: " + appnames.plain(self.error))
            e.setObjectName("lock")
            e.setWordWrap(True)
            lay.addWidget(e)
        elif k == "toggle":
            row = QHBoxLayout()
            row.setSpacing(12)
            self.control = Toggle(bool(cur))
            self.control.setEnabled(not locked)
            self.state = QLabel("On" if cur else "Off")
            if locked:
                look.styled(self.state, "color:%(s_locked)s;")
            row.addWidget(self.control)
            row.addWidget(self.state)
            row.addStretch(1)
            lay.addLayout(row)
            self.control.toggled.connect(self._changed)
        elif k == "choice":
            self.control = controls.Combo()
            if getattr(item, "fit", False):
                self.control.setObjectName("widecombo")
                self.control.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
            vals = [v for v, _ in item.options]
            sw = getattr(item, "swatches", None) or {}
            for v, text in item.options:
                if v in sw:
                    self.control.addItem(swatch_icon(sw[v]), text, v)
                else:
                    self.control.addItem(text, v)
            if cur not in vals:
                self.control.addItem(self._other_text(cur), cur)
            self.control.setCurrentIndex(self.control.findData(cur))
            self.control.setEnabled(not locked)
            self.control.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.control.installEventFilter(self)
            lay.addWidget(self.control, 0, Qt.AlignmentFlag.AlignLeft)
            self.control.activated.connect(lambda _i: self._changed(self.control.currentData()))
        elif k == "number" and getattr(item, "slider", False):
            row = QHBoxLayout()
            row.setSpacing(12)
            self.control = controls.Slider(Qt.Orientation.Horizontal)
            self.control.setObjectName("numslider")
            lo, hi, step = item.minmax
            self.control.setRange(lo, hi)
            self.control.setSingleStep(step)
            self.control.setPageStep(step * 2)
            self.control.setFixedWidth(300)
            look.styled(self.control, controls.SLIDER)            # the Settings slider, both modes (Wave B2)
            try:
                self.control.setValue(int(cur))
            except (TypeError, ValueError):
                pass
            self.control.setEnabled(not locked)
            self.control.installEventFilter(self)
            self.slider_value = QLabel("")
            self.slider_value.setObjectName("dim")
            show = lambda v: self.slider_value.setText("%d%s" % (v, (" " + item.suffix) if item.suffix else ""))
            show(self.control.value())
            self.control.valueChanged.connect(show)
            self.slider_wait = QTimer(self)                      # keys: one write after the last step
            self.slider_wait.setSingleShot(True)
            self.slider_wait.setInterval(400)
            self.slider_wait.timeout.connect(self._number_done)
            self.control.valueChanged.connect(lambda _v: None if self.control.isSliderDown() else self.slider_wait.start())
            self.control.sliderReleased.connect(self._number_done)
            row.addWidget(self.control)
            row.addWidget(self.slider_value)
            row.addStretch(1)
            lay.addLayout(row)
        elif k == "number":
            row = QHBoxLayout()
            row.setSpacing(8)
            self.control = widgets.region_numbers(QSpinBox())     # the shell-wide number format
            lo, hi, step = item.minmax
            self.control.setRange(lo, hi)
            self.control.setSingleStep(step)
            self.control.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            try:
                self.control.setValue(int(cur))
            except (TypeError, ValueError):
                pass
            self.control.setEnabled(not locked)
            self.control.installEventFilter(self)
            row.addWidget(self.control)
            if item.suffix:
                row.addWidget(QLabel(item.suffix))
            self.auto_box = None
            if getattr(item, "auto", None) is not None:          # "Automatic": the word item.auto is stored
                self.auto_box = QCheckBox("Automatic")
                self.auto_box.setChecked(cur == item.auto)
                self.auto_box.setEnabled(not locked)
                self.control.setEnabled(not locked and cur != item.auto)
                row.addSpacing(12)
                row.addWidget(self.auto_box)
                self.auto_box.toggled.connect(self._auto_toggled)
            row.addStretch(1)
            lay.addLayout(row)
            self.control.editingFinished.connect(self._number_done)
        elif k == "text":
            self.control = QLineEdit("" if cur is None else str(cur))
            if getattr(item, "placeholder", ""):
                self.control.setPlaceholderText(item.placeholder)
            self.control.setObjectName("textitem")
            self.control.setFixedWidth(420)
            self.control.setEnabled(not locked)
            lay.addWidget(self.control, 0, Qt.AlignmentFlag.AlignLeft)
            self.control.editingFinished.connect(self._text_done)
        elif k == "value":
            lines = cur if isinstance(cur, (list, tuple)) else [cur]
            v = QLabel("\n".join(str(x) for x in lines) if lines else "(none)")
            v.setObjectName("dim")
            v.setStyleSheet("font-size:14px;")
            v.setWordWrap(True)
            controls.selectable(v)
            lay.addWidget(v)
            self.control = v
        elif k == "button":
            self.control = QPushButton(controls.amp(item.button))
            self.control.setEnabled(not item.readonly)
            lay.addWidget(self.control, 0, Qt.AlignmentFlag.AlignLeft)
            self.control.clicked.connect(self._action)
        elif k == "link":
            self.control = QPushButton(controls.amp(item.label))
            self.control.setObjectName("link")
            self.control.setCursor(Qt.CursorShape.PointingHandCursor)
            self.control.setEnabled(not item.readonly)
            lay.addWidget(self.control, 0, Qt.AlignmentFlag.AlignLeft)
            self.control.clicked.connect(self._action)
        if item.desc:
            self._dim(appnames.plain(item.desc))
        if item.readonly and k not in ("value",):
            self._dim("\U0001F512 Read-only: " + appnames.plain(item.readonly), "lock")
        elif item.readonly:
            self._dim(appnames.plain(item.readonly), "lock")
        if item.stored and not tidy.tidy(item):
            text = "Stored in: " + item.stored
            if item.reload and not item.readonly:
                text += "   ·   Applied by: " + item.reload
            self._dim(text, "stored")
        self.msg = QLabel("")
        self.msg.setWordWrap(True)
        self.msg.hide()
        lay.addWidget(self.msg)
        self.output = None
        lay.setContentsMargins(0, 8, 0, 10)

    def details(self):
        """Where the setting lives and how it applies (a compact row's tooltip)."""
        it = self.item
        lines = [x for x in (getattr(it, "tip", ""),
                             ("Stored in: " + it.stored) if it.stored else "",
                             ("Applied by: " + it.reload) if it.reload and not it.readonly else "") if x]
        return "\n".join(lines)

    def _other_text(self, v):
        """A choice's value that is not one of its options (set elsewhere): the item's own words for it."""
        fn = getattr(self.item, "other_text", None)
        return fn(v) if fn else str(v)

    def show_expanded(self, on):
        self.control.setText(("\u25be  " if on else "\u25b8  ") + controls.amp(self.item.label))

    def _auto_toggled(self, on):
        self.control.setEnabled(not on)
        self._changed(self.item.auto if on else self.control.value())

    def _dim(self, text, name="dim"):
        d = QLabel(text)
        d.setObjectName(name)
        d.setWordWrap(True)
        controls.selectable(d)
        self.lay.addWidget(d)
        return d

    def eventFilter(self, obj, ev):
        # the wheel scrolls the page, never a value
        if ev.type() == QEvent.Type.Wheel and not obj.hasFocus():
            ev.ignore()
            return True
        return False

    def say(self, text, ok=False):
        text = appnames.plain(text)
        self.msg.setObjectName("ok" if ok else "err")
        self.msg.setStyleSheet("")          # re-polish for the new object name
        self.msg.style().unpolish(self.msg)
        self.msg.style().polish(self.msg)
        self.msg.setText(text)
        self.msg.setVisible(bool(text))

    def _number_done(self):
        if getattr(self, "auto_box", None) is not None and self.auto_box.isChecked():
            return
        v = self.control.value()
        if v != self.value:
            self._changed(v)

    def _text_done(self):
        v = self.control.text().strip()
        if v != ("" if self.value is None else str(self.value)):
            self._changed(v)

    def _changed(self, new):
        """Write through the item's set(), then show what is REALLY stored now. The page is not rebuilt while
        this runs (SettingsWindow.writing): the control that sent the change stays alive until its signal ends."""
        with self.win.writing():
            self._write(new)

    def _write(self, new):
        it = self.item
        err = None
        note = None
        try:
            note = it.set(new)
        except (model.SetError, store.Missing) as e:
            err = str(e)
        except Exception as e:
            err = "failed: %s" % e
        try:
            real = it.get()
        except Exception as e:
            real, err = self.value, err or str(e)
        self.value = real
        c = self.control
        c.blockSignals(True)
        if it.kind == "toggle":
            c.setChecked(bool(real))
            self.state.setText("On" if real else "Off")
        elif it.kind == "choice":
            i = c.findData(real)
            if i < 0 and real is not None:
                c.addItem(self._other_text(real), real)
                i = c.findData(real)
            if i >= 0:
                c.setCurrentIndex(i)
        elif it.kind == "number":
            try:
                c.setValue(int(real))
            except (TypeError, ValueError):
                pass
            box = getattr(self, "auto_box", None)
            if box is not None:
                box.blockSignals(True)
                box.setChecked(real == it.auto)
                box.blockSignals(False)
                c.setEnabled(real != it.auto and box.isEnabled())
        elif it.kind == "text":
            c.setText("" if real is None else str(real))
        c.blockSignals(False)
        if it.norm and err is None:
            try:
                new = it.norm(new)
            except Exception:
                pass
        if err is None and real != new:
            err = "The change did not stick (value is still %r)." % (real,)
        if tidy.tidy(it):                             # tidy rows: changes apply at once, only an error (or the app's
            self.say(err or (note if isinstance(note, str) else ""), ok=err is None)   # own note) shows
        else:
            self.say(err or (note if isinstance(note, str) and note else "Saved."), ok=err is None)
        self.win.changed.emit(it.key, err is None)

    def reshow(self):
        """Read the item again and show it (no write, no message)."""
        c = self.control
        if c is None or not self.item.get:
            return
        try:
            real = self.item.get()
        except Exception:
            return
        self.value = real
        c.blockSignals(True)
        if self.item.kind == "toggle":
            c.setChecked(bool(real))
            if self.state is not None:
                self.state.setText("On" if real else "Off")
        elif self.item.kind == "number":
            try:
                c.setValue(int(real))
            except (TypeError, ValueError):
                pass
            if getattr(self, "slider_value", None) is not None:
                self.slider_value.setText("%d%s" % (c.value(), (" " + self.item.suffix) if self.item.suffix else ""))
        elif self.item.kind == "choice":
            i = c.findData(real)
            if i < 0 and real is not None:
                c.addItem(self._other_text(real), real)
                i = c.findData(real)
            if i >= 0:
                c.setCurrentIndex(i)
        elif self.item.kind == "value":              # a shown-only row (Item.follows, a refresh): its text again
            lines = real if isinstance(real, (list, tuple)) else [real]
            c.setText("\n".join(str(x) for x in lines) if lines else "(none)")
        elif self.item.kind == "text" and not c.hasFocus():     # never under the user's typing
            c.setText("" if real is None else str(real))
        c.blockSignals(False)

    def _action(self):
        with self.win.writing():
            self._do_action()

    def _do_action(self):
        try:
            r = self.item.action()
        except (model.SetError, store.Missing) as e:
            self.say(str(e))
            return
        except Exception as e:
            self.say("failed: %s" % e)
            return
        if isinstance(r, tuple) and r and r[0] == "page":
            self.win.open_page(r[1])
        elif isinstance(r, model.Job):
            self._run_job(r)
        elif isinstance(r, str):
            self.say(r, ok=True)

    def _show_output(self, text):
        if self.output is None:
            self.output = QPlainTextEdit()
            self.output.setReadOnly(True)
            self.output.setFixedHeight(220)
            self.lay.addWidget(self.output)
        self.output.setPlainText(text)

    def _run_job(self, job):
        self.control.setEnabled(False)
        self.say("Running…", ok=True)
        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        timer = QTimer(self)
        timer.setSingleShot(True)

        def finished(*_):
            timer.stop()
            out = bytes(proc.readAll()).decode("utf-8", "replace").strip()
            rc = proc.exitCode() if proc.exitStatus() == QProcess.ExitStatus.NormalExit else -1
            self.control.setEnabled(True)
            self.say("Finished (exit code %d)." % rc, ok=rc == 0)
            self._show_output(out or "(no output)")
            if job.done:
                job.done(rc, out)
            self.win.changed.emit(self.item.key, rc == 0)

        def failed(_err):
            if proc.state() == QProcess.ProcessState.NotRunning:
                timer.stop()
                self.control.setEnabled(True)
                self.say("Could not start: %s" % " ".join(job.cmd))

        proc.finished.connect(finished)
        proc.errorOccurred.connect(failed)
        timer.timeout.connect(proc.kill)
        timer.start(int(job.timeout * 1000))
        proc.start(job.cmd[0], job.cmd[1:])


class SettingsWindow(QWidget):
    changed = pyqtSignal(str, bool)       # item key, ok  (tests listen)

    def __init__(self, registry):
        super().__init__()
        self.reg = registry
        self.setObjectName("root")
        self.setWindowTitle("Settings")
        self.setMinimumSize(500, 400)
        self.history = []                 # page ids / "home" behind the current view
        self.current = None               # Page or None (home)
        self.item_widgets = []
        self._open_expanders = set()          # expander items opened in this window (kept across pages)
        self._writes = 0                      # rows writing now (writing()); the page is not rebuilt meanwhile
        self._pending_show = None             # (page, item_key, keep_scroll) asked for during a write
        tidy.on_change(lambda: QTimer.singleShot(0, self.refresh))   # technical details on / off: the page again
        tidy.install(QApplication.instance())     # the custom pages' "Stored: …" lines follow the switch too
        self.changed.connect(self._follow)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.stack = QStackedWidget()
        root.addWidget(self.stack)

        # ---- home
        self.home = QWidget()
        self.home.setObjectName("home")
        hl = QVBoxLayout(self.home)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(0)
        hl.addSpacing(34)
        ht = QLabel("Settings")
        ht.setObjectName("hometitle")
        ht.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        hl.addWidget(ht)
        hl.addSpacing(22)
        self.home_search = SearchBox()
        self.home_search.setFixedWidth(380)
        hl.addWidget(self.home_search, 0, Qt.AlignmentFlag.AlignHCenter)
        hl.addSpacing(40)
        self.tiles = self._make_tiles()
        self.grid = TileGrid(self.tiles)
        import iconlook
        iconlook.on_change(self._layout_changed)          # home_layout switched: the tiles are built again
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.timeout.connect(self._search_pending)
        QTimer.singleShot(400, self._start_index)        # the search index, once, in the background
        self.grid.setObjectName("pagebody")
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.Shape.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc.setWidget(self.grid)
        hl.addWidget(sc, 1)
        self.stack.addWidget(self.home)

        # ---- category view: nav pane + page
        self.view = QWidget()
        vl = QHBoxLayout(self.view)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(0)
        self.nav = QWidget()
        self.nav.setObjectName("nav")
        self.nav.setFixedWidth(NAV_W)
        nl = QVBoxLayout(self.nav)
        nl.setContentsMargins(0, 0, 0, 0)
        nl.setSpacing(0)
        self.back = Row(0xE72B, "Settings", 32, icon="ui-back")
        self.back.text.setStyleSheet("background:transparent; font-size:12px;")
        self.back.setToolTip("Back")
        self.back.clicked.connect(self.go_back)
        nl.addWidget(self.back)
        nl.addSpacing(10)
        self.home_row = Row(0xE80F, "Home", 44, icon="ui-home")
        self.home_row.clicked.connect(self.go_home)
        nl.addWidget(self.home_row)
        nl.addSpacing(6)
        box = QHBoxLayout()
        box.setContentsMargins(16, 0, 16, 0)
        self.nav_search = SearchBox()
        box.addWidget(self.nav_search)
        nl.addLayout(box)
        nl.addSpacing(22)
        self.nav_title = QLabel("")
        self.nav_title.setObjectName("navtitle")
        self.nav_title.setContentsMargins(16, 0, 0, 0)
        nl.addWidget(self.nav_title)
        nl.addSpacing(12)
        self.nav_list = QVBoxLayout()
        self.nav_list.setSpacing(0)
        nl.addLayout(self.nav_list)
        nl.addStretch(1)
        self.nav_rows = {}
        vl.addWidget(self.nav)

        self.page_scroll = QScrollArea()
        self.page_scroll.setObjectName("page")
        self.page_scroll.setWidgetResizable(True)
        self.page_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.page_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        vl.addWidget(self.page_scroll, 1)
        self.stack.addWidget(self.view)

        # ---- search results (one list, shown under whichever search box is used)
        self.results = QListWidget(self)
        self.results.setObjectName("results")
        self.results.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.hide()
        self.results.itemClicked.connect(self._pick_result)
        self._hits = []
        for box_ in (self.home_search, self.nav_search):
            box_.textEdited.connect(lambda text, b=box_: self._search_soon(b, text))
            box_.installEventFilter(self)

        self._restore_geometry()

    # ------------------------------------------------------------ navigation
    # ------------------------------------------------------------ writes in progress
    @contextlib.contextmanager
    def writing(self):
        """A row's write runs (ItemWidget._changed / _action). It may wait in a nested event loop (the charge
        limit waits for polkit's password prompt: chargelimit._call_waiting), and anything queued then runs inside
        it: a refresh after the window is activated again, the technical-details switch, a click on the nav list.
        Rebuilding the page there destroys the very control whose signal is still being delivered (2026-11-26,
        live on a laptop: Battery > Charge limit 100 -> 80, SIGSEGV in QComboBox::textActivated after the
        activated slot returned into a deleted combo). So until the last write ends the page is never rebuilt;
        the newest rebuild asked for meanwhile runs right after it, from the event loop."""
        self._writes += 1
        try:
            yield
        finally:
            self._writes -= 1
            if not self._writes and self._pending_show is not None:
                QTimer.singleShot(0, self._show_pending)

    def _show_pending(self):
        p, self._pending_show = self._pending_show, None
        if p is not None and not self._writes:
            self._show_page(*p)
        elif p is not None:
            self._pending_show = p

    def show_home(self):
        self._pending_show = None             # home asked for after a rebuild was put off: home wins
        self._hide_results()
        self.current = None
        self.stack.setCurrentWidget(self.home)
        self.setWindowTitle("Settings")

    def _make_tiles(self):
        tiles = [Tile(c) for c in self.reg.categories]
        for t in tiles:
            t.clicked.connect(lambda c=t.cat: self.open_page(c.pages[0].id))
        return tiles

    def _layout_changed(self):
        import iconlook
        try:
            if self.tiles and self.tiles[0].layout_kind != iconlook.home_layout():
                self.tiles = self._make_tiles()
                self.grid.set_tiles(self.tiles)
        except RuntimeError:                       # the window is gone
            pass

    def go_home(self):
        if self.current is not None:
            self.history.append(self.current.id)
        self.show_home()

    def go_back(self):
        if not self.history:
            self.show_home()
            return
        prev = self.history.pop()
        if prev == "home":
            self.show_home()
        else:
            self._show_page(self.reg.pages[prev])

    def open_page(self, name, item_key=None, remember=True):
        """Deep link / tile / nav click. Returns False for an unknown page name."""
        if isinstance(name, str) and name.strip().lower() in ("home", "ms-settings:home"):
            if self.current is not None:
                self.go_home()
            return True
        page = self.reg.find(name) if isinstance(name, str) else name
        if page is None:
            return False
        if remember and page is not self.current:
            self.history.append(self.current.id if self.current else "home")
            del self.history[:-50]
        self._show_page(page, item_key)
        return True

    def _show_page(self, page, item_key=None, keep_scroll=False):
        if self._writes:                      # a row is writing: never destroy its control now (writing())
            self._pending_show = (page, item_key, keep_scroll)
            return
        self._hide_results()
        cat = page.category
        if self.current is None or self.current.category is not cat:
            while self.nav_list.count():
                w = self.nav_list.takeAt(0).widget()
                if w:
                    w.deleteLater()
            self.nav_rows = {}
            for p in cat.pages:
                if getattr(p, "parent", None):        # a sub-page: reached from its page, no row of its own
                    continue
                r = Row(p.icon, p.title, 40, icon=__import__("settingsicons").PAGE.get(p.id))
                r.clicked.connect(lambda pid=p.id: self.open_page(pid))
                self.nav_list.addWidget(r)
                self.nav_rows[p.id] = r
            self.nav_title.setText(cat.title)
        lit = getattr(page, "parent", None) or page.id
        for pid, r in self.nav_rows.items():
            r.setSelected(pid == lit)
        scroll = self.page_scroll.verticalScrollBar().value() if keep_scroll else 0
        self.current = page
        body = QWidget()
        body.setObjectName("pagebody")
        outer = QHBoxLayout(body)
        outer.setContentsMargins(24, 34, 16, 24)
        holder = QWidget(body)                       # the rows' parent from the start: a row is never a window
        holder.setObjectName("pagebody")
        col = QVBoxLayout(holder)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        title = QLabel(page.title)
        title.setObjectName("title")
        col.addWidget(title)
        col.addSpacing(8)
        self.item_widgets = []
        try:
            items = page.build()
        except Exception as e:
            items = [model.note("This page could not be built: %s" % e)]
        for it in items:
            w = ItemWidget(it, self)
            col.addWidget(w)                         # parented to `holder` before anything shows it
            self.item_widgets.append(w)
        col.addStretch(1)
        holder.setMaximumWidth(680)
        outer.addWidget(holder, 1)
        outer.addStretch(0)
        self._visibility()                           # hidden rows hidden before the page is shown at all
        self.page_scroll.setWidget(body)
        if item_key:                                 # a search jump into a closed section opens it
            for it in items:
                if it.key == item_key and getattr(it, "under", None):
                    self.set_expanded(it.under, True)
        self.stack.setCurrentWidget(self.view)
        self.setWindowTitle("Settings")
        if keep_scroll:
            QTimer.singleShot(0, lambda: self.page_scroll.verticalScrollBar().setValue(scroll))
        elif item_key:
            for w in self.item_widgets:
                if w.item.key == item_key:
                    QTimer.singleShot(0, lambda w=w: self.page_scroll.ensureWidgetVisible(w, 0, 80))
                    break

    def _follow(self, key, _ok):
        """Items that show another view of the same setting (Item.follows) read again after it changed."""
        for w in self.item_widgets:
            if key in (getattr(w.item, "follows", None) or ()):
                w.reshow()
        self._visibility()

    def expanded(self, key):
        return key in self._open_expanders

    def set_expanded(self, key, on):
        (self._open_expanders.add if on else self._open_expanders.discard)(key)
        for w in self.item_widgets:
            if w.item.kind == "expander" and w.item.key == key:
                w.show_expanded(on)
        self._visibility()

    def _visibility(self):
        """Rows under a closed expander and rows whose condition (Item.shown_if) is false are hidden."""
        for w in getattr(self, "item_widgets", ()):
            if w.parentWidget() is None:             # never show a row that is not in the page yet (it would be a window)
                continue
            it = w.item
            on = True
            if getattr(it, "under", None):
                on = it.under in self._open_expanders
            cond = getattr(it, "shown_if", None)
            if on and cond is not None:
                try:
                    on = bool(cond())
                except Exception:
                    on = True
            if not on:
                w.setHidden(True)                    # (a child never shown reads as hidden: always say it)
            elif w.isHidden():
                w.setHidden(False)

    def refresh(self):
        """Re-read the shown page from the real files (after another app changed them)."""
        if self.current is not None and self.stack.currentWidget() is self.view:
            self._show_page(self.current, keep_scroll=True)

    def widget_for(self, key):
        for w in self.item_widgets:
            if w.item.key == key:
                return w
        return None

    def changeEvent(self, e):
        if e.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            fw = QApplication.focusWidget()
            live = any(w.item.kind == "custom" and not getattr(w.item, "spec", None)
                       for w in self.item_widgets)                           # such a page refreshes itself
            if not live and not isinstance(fw, (QSpinBox, QComboBox, QLineEdit)):
                QTimer.singleShot(0, self.refresh)
        super().changeEvent(e)

    # ------------------------------------------------------------ search
    SEARCH_DELAY_MS = 120                    # after the last key (a word typed fast searches once)

    def _search_soon(self, box, text):
        self._pending_search = (box, text)
        if not text.strip():                  # cleared: at once
            self._search_timer.stop()
            self._search(box, text)
            return
        self._search_timer.start(self.SEARCH_DELAY_MS)

    def _search_pending(self):
        if getattr(self, "_pending_search", None):
            self._search(*self._pending_search)

    def _start_index(self):
        """Build the search index once, in a worker: the pages' build() may ask other programs."""
        if getattr(self, "_index_job", None) is not None or getattr(self.reg, "_index", None) is not None:
            return
        from displaypage import Job, _threads
        j = Job("index", self.reg.build_index)
        self._index_job = j
        _threads.add(j)
        j.done.connect(self._index_ready)
        j.finished.connect(lambda j=j: _threads.discard(j))
        j.start()

    def _index_ready(self, *_a):
        try:
            if getattr(self, "_pending_search", None) and self.results.isVisible():
                self._search(*self._pending_search)      # the items join the page hits shown so far
        except RuntimeError:
            pass

    def _search(self, box, text):
        self._hits = self.reg.search(text, wait=False)
        if not text.strip():
            self.results.clear()
            self._hide_results()
            return
        rows = [("No results for " + text.strip(), False)] if not self._hits else \
            [(shown if item is None else "%s   —   %s" % (shown, page.category.title + " › " + page.title), True)
             for page, item, shown in self._hits]
        while self.results.count() > len(rows):                 # reuse the rows that are there
            self.results.takeItem(self.results.count() - 1)
        for i, (text_, live) in enumerate(rows):
            it = self.results.item(i)
            if it is None:
                it = QListWidgetItem()
                self.results.addItem(it)
            it.setText(text_)
            it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable if live else Qt.ItemFlag.NoItemFlags)
        pos = box.mapTo(self, box.rect().bottomLeft())
        rows = max(1, self.results.count())
        self.results.setGeometry(pos.x(), pos.y() + 2, max(box.width(), 420),
                                 min(rows, 10) * self.results.sizeHintForRow(0) + 4)
        self.results.show()
        self.results.raise_()
        if self._hits:
            self.results.setCurrentRow(0)

    def _hide_results(self):
        self.results.hide()
        for b in (self.home_search, self.nav_search):
            b.blockSignals(True)
            b.clear()
            b.blockSignals(False)

    def _pick_result(self, _item=None):
        row = self.results.currentRow()
        if 0 <= row < len(self._hits):
            page, item, _ = self._hits[row]
            self.open_page(page, item.key if item else None)

    def eventFilter(self, obj, ev):
        if obj in (self.home_search, self.nav_search) and ev.type() == QEvent.Type.KeyPress:
            k = ev.key()
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Down, Qt.Key.Key_Up) and self._search_timer.isActive():
                self._search_timer.stop()                         # typed within the delay: search now, then act
                self._search_pending()
            if self.results.isVisible():
                n = self.results.count()
                if k == Qt.Key.Key_Down:
                    self.results.setCurrentRow(min(n - 1, self.results.currentRow() + 1))
                    return True
                if k == Qt.Key.Key_Up:
                    self.results.setCurrentRow(max(0, self.results.currentRow() - 1))
                    return True
                if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    self._pick_result()
                    return True
                if k == Qt.Key.Key_Escape:
                    self._hide_results()
                    return True
        return super().eventFilter(obj, ev)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Back or (e.key() == Qt.Key.Key_Left and
                                          e.modifiers() & Qt.KeyboardModifier.AltModifier):
            self.go_back()
        elif e.key() == Qt.Key.Key_Backspace and not isinstance(QApplication.focusWidget(), QLineEdit):
            self.go_back()
        elif e.key() == Qt.Key.Key_F5:
            self.refresh()
        else:
            super().keyPressEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.BackButton:
            self.go_back()
        self._hide_results() if self.results.isVisible() else None
        super().mousePressEvent(e)

    # ------------------------------------------------------------ window place
    def _restore_geometry(self):
        """Stored form (unchanged): "geometry": [x, y, w, h] + "maximized": bool."""
        g = store.own_get("geometry")
        self.track = qws.NormalTracker(self)        # the un-maximized place, right under xfwm4
        if winstate.parse(g) and qws.restore(self, g, maximize=False):    # no stored place: the WM places it
            self.track.set((self.x(), self.y(), self.width(), self.height()))
        else:
            self.resize(first_size(QGuiApplication.primaryScreen()))
        self._was_max = bool(store.own_get("maximized", False))

    def show_first(self):
        if self._was_max:
            self.showMaximized()
        else:
            self.show()

    def save_geometry(self):
        g = qws.save(self, self.track)
        if self.isMinimized() and self.track.rect is not None:
            g = winstate.pack(*self.track.rect, maximized=g["max"])
        try:
            store.own_set("maximized", g["max"])
            store.own_set("geometry", winstate.to_list(g))
        except OSError:
            pass

    def closeEvent(self, e):
        self.save_geometry()
        super().closeEvent(e)

    def sizeHint(self):
        return first_size(QGuiApplication.primaryScreen())


FIRST_W, FIRST_H = 1130, 800      # logical px: default first size on a large screen


def first_size(screen):
    """The first size (no stored place yet): 1130 x 800, made smaller to fit the screen's free
    area (a small laptop screen, a VM window) with a margin; never under the window's minimum."""
    if screen is None:
        return QSize(FIRST_W, FIRST_H)
    g = screen.availableGeometry()
    return QSize(max(500, min(FIRST_W, int(g.width() * 0.9))), max(400, min(FIRST_H, int(g.height() * 0.9))))


def make_app(argv=None):
    from nfua_common.qt import crash
    QApplication.setDesktopFileName("nfua-settings")
    with widgets.plain_platform_theme():                # the app styles itself (not qt6ct)
        app = QApplication(argv or ["nfua-settings"])        # WM_CLASS nfua-settings (not "run.py"): its launcher matches
    crash.install(app, "nfua-settings")
    app.setApplicationName("nfua-settings")
    app.setStyle("Fusion")
    look.start(app, sheet=SHEET)         # the style sheet of the mode in force, now and on a change
    app.setFont(QFont(look.font("ui")))           # by role (nfua_common.fonts), H-39
    app.setWindowIcon(app_icon())
    return app


def main(page=None):
    import pages
    sock, request = wire.SOCK, "PAGE\t%s" % (page or "")

    def give_away(wait):
        r = instance.hand_over(sock, request, wait=wait)
        return 1 if r is None else wire.answered(r, page)

    lock = instance.lock("nfua-settings")      # held for the whole run: two racing starts never both serve
    if lock is None:                           # another Settings is starting: give it the request
        return give_away(8)
    app = make_app()
    import settingsicons
    settingsicons.watch()                      # an accent changed elsewhere repaints the icons
    win = SettingsWindow(pages.registry())

    def quit_():
        win.save_geometry()
        app.quit()

    def command(line, pid):
        r = cli.serve_hook(line, wire.KEYS, settings=lambda: {"icon_style": settingsicons.style(),
                                                               "home_layout": settingsicons.home_layout(),
                                                               "show_details": tidy.details()},
                           apply=lambda k, v: settingsicons.set_style(v) if k == "icon_style" else
                           (settingsicons.set_home_layout(v) if k == "home_layout" else
                            (tidy.set_details(v) if k == "show_details" else None)),
                           state=lambda: {**look.status_fields(), "visible": win.isVisible(),
                                          "page": win.current.id if win.current else "home"})
        if r is not None:
            return r
        cmd, _, name = line.strip("\r\n").partition("\t")
        cmd, name = cmd.strip(), name.strip()
        if cmd == "QUIT":
            return "OK", quit_                 # the reply goes out first, then the window closes
        if cmd == "PAGE":
            reply = "OK" if (not name or win.open_page(name)) else "NOPAGE"
            widgets.raise_window(win)
            return reply
        return "OK"                            # as before: an unknown line is answered, nothing done

    server = QtLineServer(sock, command, parent=app)
    if not server.listen():                    # someone answers on the socket after all
        return give_away(3)
    if page and not win.open_page(page, remember=False):
        print("nfua-settings: unknown page %r (see --list-pages)" % page, file=sys.stderr)
    win.show_first()
    rc = app.exec()
    server.close()
    return leave.leave(rc, threads=page_workers())      # never returns: Qt is not taken apart (the lock goes with the process)


def page_workers():
    """The worker threads of the pages that read in the background (only of modules that were loaded)."""
    out = []
    for name in ("networkpage", "storagepage", "brightnesspage", "soundpage", "displaypage", "tlwidgets"):
        mod = sys.modules.get(name)
        if mod is not None:
            out.extend(list(getattr(mod, "_threads", ())))
    return out
