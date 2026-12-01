"""The classic "Mouse Properties" window (Settings > Devices > Mouse > Additional mouse
options, `main.cpl`), in the dark house style. Opened by `nfua-settings --mouse [--tab NAME]`,
its own single instance.

Tabs: Buttons, Pointers, Pointer Options, Wheel, Hardware. Every live control changes the real
system through mouse.apply(); OK applies and closes, Apply applies and stays, Cancel closes and
drops what was not applied (what Apply already applied stays). A control
with no counterpart on this system is left out or drawn disabled with a tooltip saying why.
Access keys are underlined only while Alt is held.
"""
import os
import sys

from PyQt6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                             QListWidget, QListWidgetItem, QProxyStyle, QPushButton, QRadioButton, QSlider, QSpinBox,
                             QStyle, QStyledItemDelegate, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                             QWidget, QMenu)

import controls
import look
import mouse
import store
import wire
import xcursor
from nfua_common import cli, instance, scale, theme
from nfua_common.qt import accesskeys, leave, widgets
from nfua_common.qt.instance import QtLineServer

C = look.K                          # the table in force (library table of the mode + look.PAIRS)
TABS = ("buttons", "pointers", "options", "wheel", "hardware")
TAB_ALIASES = {"pointer": "pointers", "cursor": "pointers", "cursors": "pointers", "pointer-options": "options",
               "pointeroptions": "options", "motion": "options", "speed": "options", "button": "buttons",
               "scroll": "wheel", "devices": "hardware"}
NO_SNAP = "Nothing on this system moves the pointer to the default button of a dialog"
NO_TRAILS = "Pointer trails do not exist on this system (the X server draws one pointer picture)"
NO_HIDE = "No program that hides the pointer while typing is installed here (it would be 'unclutter' or 'xbanish')"
NO_SCREEN = "The wheel helper sends a fixed number of lines per notch; it cannot send 'one screen'"
NO_HORIZ = "Tilting the wheel is left to each program; the wheel helper changes only up and down"

STYLE = """
* { font-family:'%(font_ui)s'; font-size:12px; color:%(text)s; }
QWidget#mproot { background:%(dialog)s; }
QWidget#mpstrip { background:%(dialog)s; }
QLabel { background:transparent; }
QLabel#dim { color:%(text_dim)s; }
QLabel#err { color:%(c_err)s; }
QTabWidget::pane { border:1px solid %(border)s; background:%(bar)s; top:-1px; }
QTabBar::tab { background:%(dialog)s; border:1px solid %(border)s; border-bottom:none; padding:3px 9px 4px 9px;
    margin-top:2px; margin-right:-1px; }
QTabBar::tab:selected { background:%(bar)s; margin-top:0; padding-bottom:6px; }
QTabBar::tab:hover:!selected { background:%(hover)s; }
QWidget#mptab { background:%(bar)s; }
QGroupBox { border:1px solid %(border)s; margin-top:8px; padding:10px 8px 8px 8px; background:transparent; }
QGroupBox::title { subcontrol-origin:margin; left:8px; padding:0 3px; background:%(bar)s; }
QPushButton { background:%(button)s; border:1px solid %(button_border)s; padding:2px 12px; min-height:19px; min-width:60px; }
QPushButton:hover { background:%(button_hover_dialog)s; border-color:%(button_border_hover)s; }
QPushButton:pressed { background:%(pressed)s; }
QPushButton:default { border-color:%(button_default_border)s; }
QPushButton:focus { border-color:%(button_focus_border)s; }
QPushButton:disabled { color:%(text_disabled)s; border-color:%(button_border_disabled)s; }
QLabel:disabled { color:%(text_disabled)s; }
QComboBox, QSpinBox { background:%(field)s; border:1px solid %(field_border)s; padding:1px 6px; min-height:19px; }
QComboBox:hover, QSpinBox:hover { border-color:%(field_border_hover)s; }
QComboBox:focus, QSpinBox:focus { border-color:%(field_border_focus)s; }
QComboBox:disabled, QSpinBox:disabled { color:%(text_disabled)s; border-color:%(button_border_disabled)s; }
QComboBox::drop-down { border:none; width:28px; }
QComboBox::down-arrow { image:none; width:0; height:0; }
QComboBox QAbstractItemView { background:%(list)s; border:1px solid %(list_border)s; outline:0;
    selection-background-color:%(accent_text_bg)s; selection-color:%(accent_text)s; }
QListWidget, QTreeWidget { background:%(field)s; border:1px solid %(list_border)s; outline:0; }
QListWidget::item:selected, QTreeWidget::item:selected { background:%(accent_text_bg)s; color:%(accent_text)s; }
QHeaderView::section { background:%(bar)s; border:none; border-right:1px solid %(line)s;
    border-bottom:1px solid %(line)s; padding:2px 6px; }
QSlider::groove:horizontal { height:2px; background:%(text_dim)s; margin:0 5px; }
QSlider::handle:horizontal { width:9px; height:19px; margin:-9px -5px; background:%(accent)s; }
QSlider::handle:horizontal:hover { background:%(text)s; }
QSlider::handle:horizontal:focus { background:%(accent_hover)s; border:1px solid %(text)s; }
QSlider::handle:horizontal:disabled { background:%(text_disabled)s; }
QToolTip { background:%(bar)s; color:%(text)s; border:1px solid %(tooltip_border)s; padding:2px 4px; }
QScrollBar:vertical { background:%(scroll_track)s; width:17px; margin:0; }
QScrollBar::handle:vertical { background:%(scroll_handle)s; min-height:24px; margin:0 1px; }
QScrollBar::handle:hover { background:%(scroll_handle_hover)s; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QScrollBar::add-page, QScrollBar::sub-page { background:%(scroll_track)s; }
"""                                 # a template over the table: look.styled(window, STYLE)


# ------------------------------------------------------------------ access keys only with Alt
class AltStyle(accesskeys.Style):
    """Underlines the access keys only while Alt is held (default)."""
    alt = False

    def styleHint(self, hint, option=None, widget=None, data=None):
        if hint == QStyle.StyleHint.SH_UnderlineShortcut:
            return 1 if (AltStyle.alt or accesskeys.shown()) else 0
        return super().styleHint(hint, option, widget, data)


class AltWatch(QObject):
    def eventFilter(self, obj, e):
        t = e.type()
        if t in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and e.key() == Qt.Key.Key_Alt:
            self._set(t == QEvent.Type.KeyPress)
        elif t == QEvent.Type.WindowDeactivate:
            self._set(False)
        return False

    @staticmethod
    def _set(on):
        on = bool(on)
        if AltStyle.alt != on or accesskeys.shown() != on:
            AltStyle.alt = on
            accesskeys.set_shown(on)
            for w in QApplication.topLevelWidgets():
                for c in [w] + w.findChildren(QWidget):
                    c.update()


# ------------------------------------------------------------------ drawing
def draw_mouse(p, s, left_handed=None):
    """The classic mouse icon in an s x s box; left_handed True/False also tints the primary button."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    body = QRectF(s * 0.24, s * 0.20, s * 0.52, s * 0.74)
    path = QPainterPath()
    path.addRoundedRect(body, s * 0.24, s * 0.24)
    g = QLinearGradient(body.topLeft(), body.bottomRight())
    g.setColorAt(0, QColor("#ffffff"))
    g.setColorAt(1, QColor("#bdbdbd"))
    line = max(1.0, s / 28.0)
    p.setPen(QPen(QColor("#5a5a5a"), line))
    p.setBrush(QBrush(g))
    p.drawPath(path)
    mid_y = body.top() + body.height() * 0.40
    if left_handed is not None:
        half = QRectF(body.center().x() if left_handed else body.left(), body.top(), body.width() / 2,
                      mid_y - body.top())
        p.save()
        p.setClipPath(path)
        p.fillRect(half, QColor(C["accent"]))
        p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
    p.drawLine(QPointF(body.left(), mid_y), QPointF(body.right(), mid_y))
    p.drawLine(QPointF(body.center().x(), body.top()), QPointF(body.center().x(), mid_y))
    wheel = QRectF(body.center().x() - s * 0.035, body.top() + s * 0.08, s * 0.07, s * 0.15)
    p.setBrush(QColor("#5a5a5a"))
    p.drawRoundedRect(wheel, s * 0.03, s * 0.03)
    cable = QPainterPath(QPointF(body.center().x(), body.top()))
    cable.cubicTo(QPointF(body.center().x(), s * 0.06), QPointF(s * 0.72, s * 0.16), QPointF(s * 0.80, s * 0.04))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(cable)


def mouse_icon():
    """The user's cp-mouse picture (appicon.py, icons/app)."""
    import appicon                          # the user's cp-mouse picture, every carried size (icons/app)
    return appicon.qicon(appicon.MOUSE)


def cursor_pixmap(pic, dpr):
    """A theme's cursor picture as a pixmap that is drawn at its real on-screen size."""
    if not pic:
        return None
    img = QImage(pic["pixels"], pic["width"], pic["height"], 4 * pic["width"],
                 QImage.Format.Format_ARGB32_Premultiplied).copy()
    pm = QPixmap.fromImage(img)
    pm.setDevicePixelRatio(dpr)
    return pm


class MousePicture(QWidget):
    def __init__(self):
        super().__init__()
        self.left_handed = False
        self.setFixedSize(84, 84)

    def paintEvent(self, _):
        p = QPainter(self)
        draw_mouse(p, 84, self.left_handed)


class TestFolder(QWidget):
    """The folder that opens / closes on a double-click at the CHOSEN speed (its own timing, so
    the slider is tested before Apply)."""

    def __init__(self, interval):
        super().__init__()
        self.interval = interval          # callable -> ms
        self.open = False
        self.toggles = 0
        self.trace = []                   # ms between the last presses (-1: a first press), for tests
        self._last = None                 # X server time of the last press that was not used up
        self.setFixedSize(64, 54)
        self.setToolTip("Double-click this folder to test the setting")

    def _press(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        now = int(e.timestamp())           # the X server's time of the press: not when we got to it
        gap = -1 if self._last is None else now - self._last
        self.trace = (self.trace + [gap])[-8:]
        if self._last is not None and 0 <= gap <= self.interval():
            self.open = not self.open
            self.toggles += 1
            self._last = None
            self.update()
        else:
            self._last = now

    def mousePressEvent(self, e):
        self._press(e)

    def mouseDoubleClickEvent(self, e):
        self._press(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QPen(QColor("#a87b1e"), 1))
        p.setBrush(QColor("#d9a436"))
        back = QPainterPath()
        back.moveTo(8, 12)
        back.lineTo(26, 12)
        back.lineTo(31, 17)
        back.lineTo(56, 17)
        back.lineTo(56, 46)
        back.lineTo(8, 46)
        back.closeSubpath()
        p.drawPath(back)
        p.setBrush(QColor("#f5d266"))
        front = QPainterPath()
        if self.open:
            front.moveTo(16, 28)
            front.lineTo(62, 28)
            front.lineTo(56, 46)
            front.lineTo(8, 46)
        else:
            front.moveTo(8, 21)
            front.lineTo(56, 21)
            front.lineTo(56, 46)
            front.lineTo(8, 46)
        front.closeSubpath()
        p.drawPath(front)


class Preview(QWidget):
    """The box top right of the Pointers tab: the chosen role's picture at its real size."""

    def __init__(self):
        super().__init__()
        self.pm = None
        self.setFixedSize(76, 76)

    def show_picture(self, pm):
        self.pm = pm
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(C["field"]))
        p.setPen(QColor(C["list_border"]))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        if self.pm:
            w, h = self.pm.width() / self.pm.devicePixelRatio(), self.pm.height() / self.pm.devicePixelRatio()
            p.setClipRect(self.rect().adjusted(1, 1, -1, -1))
            p.drawPixmap(QPointF((self.width() - w) / 2, (self.height() - h) / 2), self.pm)


class RoleDelegate(QStyledItemDelegate):
    """Customize list: the role's name on the left, the theme's real picture on the right."""
    ROW = 40

    def sizeHint(self, option, index):
        pm = index.data(Qt.ItemDataRole.UserRole)
        h = self.ROW
        if pm is not None:
            h = max(h, int(min(pm.height() / pm.devicePixelRatio(), 68)) + 6)
        return QSize(100, h)

    def paint(self, p, option, index):
        r = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected:
            p.fillRect(r, QColor(C["accent_text_bg"]))
        pm = index.data(Qt.ItemDataRole.UserRole)
        p.setPen(QColor(C["accent_text" if selected else "text"] if pm is not None else C["text_disabled"]))
        p.setFont(option.font)
        text = index.data(Qt.ItemDataRole.DisplayRole) + ("" if pm is not None else "   (not in this scheme)")
        p.drawText(r.adjusted(8, 0, -80, 0), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), text)
        if pm is not None:
            w, h = pm.width() / pm.devicePixelRatio(), pm.height() / pm.devicePixelRatio()
            p.save()
            p.setClipRect(r)
            p.drawPixmap(QPointF(r.right() - 12 - w, r.top() + (r.height() - h) / 2), pm)
            p.restore()


def start(cmd):
    """Start a program with the session's environment (not this window's)."""
    import subprocess
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, env=scale.child_env())
        return True
    except OSError:
        return False


def _slider(lo, hi, value, ticks=1):
    s = controls.Slider(Qt.Orientation.Horizontal)
    s.setRange(lo, hi)
    s.setSingleStep(1)
    s.setPageStep(max(1, (hi - lo) // 10))
    s.setTickPosition(QSlider.TickPosition.TicksBelow)
    s.setTickInterval(ticks)
    s.setValue(value)
    return s


def _dim(text):
    lab = QLabel(text)
    lab.setObjectName("dim")
    lab.setWordWrap(True)
    return lab


def _dead(widget, why):
    """A control with nothing behind it here: disabled, and the tooltip says why."""
    widget.setEnabled(False)
    widget.setToolTip(why)
    return widget


# ------------------------------------------------------------------ the window
class MouseWindow(QWidget):
    def __init__(self, tab=None):
        super().__init__()
        self.setObjectName("mproot")
        self.setWindowTitle("Mouse Properties")
        self.setWindowIcon(mouse_icon())
        look.styled(self, lambda: STYLE % look.K + look.indicators() + look.menus())   # + shared boxes, menus
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowTitleHint | Qt.WindowType.WindowSystemMenuHint
                            | Qt.WindowType.WindowCloseButtonHint)
        self.state = mouse.read()
        self.pending = {}
        self._filling = False
        self.last_result = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(7, 7, 7, 7)
        lay.setSpacing(6)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(False)
        for name, title, build in (("buttons", "Buttons", self._buttons), ("pointers", "Pointers", self._pointers),
                                   ("options", "Pointer Options", self._options), ("wheel", "Wheel", self._wheel),
                                   ("hardware", "Hardware", self._hardware)):
            page = QWidget()
            page.setObjectName("mptab")
            build(page)
            self.tabs.addTab(page, title)
        lay.addWidget(self.tabs, 1)
        self.message = QLabel("")
        self.message.setObjectName("dim")
        self.message.setWordWrap(True)
        self.message.setMinimumHeight(30)
        self.message.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.message)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addStretch(1)
        self.ok = QPushButton("OK")
        self.ok.setDefault(True)
        self.cancel = QPushButton("Cancel")
        self.apply_btn = QPushButton("&Apply")
        for b in (self.ok, self.cancel, self.apply_btn):
            b.setFixedSize(75, 23)
            row.addWidget(b)
        lay.addLayout(row)
        self.ok.clicked.connect(self.do_ok)
        self.cancel.clicked.connect(self.close)
        self.apply_btn.clicked.connect(self.do_apply)
        self.setFixedSize(460, 540)
        self.fill()
        self.show_tab(tab)

    # ---- tabs
    def _buttons(self, page):
        lay = QVBoxLayout(page)
        lay.setContentsMargins(10, 8, 10, 10)
        g = QGroupBox("Button configuration")
        row = QHBoxLayout(g)
        col = QVBoxLayout()
        self.swap = QCheckBox("&Switch primary and secondary buttons")
        self.swap.toggled.connect(lambda on: self.changed("left_handed", bool(on)))
        col.addWidget(self.swap)
        col.addWidget(_dim("Select this check box to make the button on the right the one you use for primary "
                           "functions such as selecting and dragging."))
        col.addStretch(1)
        row.addLayout(col, 1)
        self.mouse_pic = MousePicture()
        row.addWidget(self.mouse_pic, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(g)

        g = QGroupBox("Double-click speed")
        grid = QGridLayout(g)
        grid.addWidget(_dim("Double-click the folder to test your setting. If the folder does not open or close, "
                            "try using a slower setting."), 0, 0, 1, 4)
        grid.addWidget(QLabel("Spee&d:"), 1, 0)
        self.dclick = _slider(0, (mouse.DCLICK_MAX - mouse.DCLICK_MIN) // 10, 0, 7)
        self.dclick.valueChanged.connect(self._dclick_moved)
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Slow"))
        row2.addWidget(self.dclick, 1)
        row2.addWidget(QLabel("Fast"))
        grid.addLayout(row2, 1, 1, 1, 2)
        grid.itemAtPosition(1, 0).widget().setBuddy(self.dclick)
        self.folder = TestFolder(self.dclick_ms)
        grid.addWidget(self.folder, 1, 3, 2, 1)
        self.dclick_text = _dim("")
        grid.addWidget(self.dclick_text, 2, 1, 1, 2)
        grid.setColumnStretch(1, 1)
        lay.addWidget(g)
        lay.addWidget(_dim("ClickLock is not shown: nothing on this system holds the primary button down after a "
                           "long press."))
        lay.addStretch(1)

    def _pointers(self, page):
        lay = QVBoxLayout(page)
        lay.setContentsMargins(10, 8, 10, 10)
        top = QHBoxLayout()
        g = QGroupBox("Scheme")
        gl = QVBoxLayout(g)
        self.scheme = controls.Combo(1)
        self.scheme.arrow = "text"
        self.scheme.setAccessibleName("Scheme")
        self.scheme.activated.connect(self._scheme_picked)
        gl.addWidget(self.scheme)
        srow = QHBoxLayout()
        lab = QLabel("Pointer si&ze:")
        self.size = controls.Combo(1)
        self.size.arrow = "text"
        self.size.setFixedWidth(80)
        lab.setBuddy(self.size)
        self.size.activated.connect(self._size_picked)
        srow.addWidget(lab)
        srow.addWidget(self.size)
        srow.addStretch(1)
        self.store_btn = QPushButton("&Get more pointers…")
        self.store_btn.setToolTip("Browse public pointer themes (store.kde.org) and install one")
        self.store_btn.clicked.connect(self._open_store)
        srow.addWidget(self.store_btn)
        gl.addLayout(srow)
        brow = QHBoxLayout()                              # the user's own themes (brief settings-pointer-themes-add)
        self.add_btn = QPushButton("&Add from file…")
        add_menu = QMenu(self.add_btn)
        add_menu.addAction("Theme archive (.tar.gz, .tar.xz, .zip)…", lambda: self._add_pick("archive"))
        add_menu.addAction("Theme folder…", lambda: self._add_pick("folder"))
        self.add_btn.setMenu(add_menu)
        self.remove_btn = QPushButton("&Remove")
        self.remove_btn.setToolTip("Removes a theme that was added here")
        self.remove_btn.clicked.connect(self._remove_picked)
        brow.addWidget(self.add_btn)
        brow.addWidget(self.remove_btn)
        brow.addStretch(1)
        gl.addLayout(brow)
        top.addWidget(g, 1)
        self.preview = Preview()
        top.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignBottom)
        lay.addLayout(top)
        lab = QLabel("&Customize:")
        lay.addWidget(lab)
        self.roles = QListWidget()
        self.roles.setItemDelegate(RoleDelegate(self.roles))
        self.roles.setUniformItemSizes(False)
        self.roles.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.roles.currentRowChanged.connect(self._role_picked)
        lab.setBuddy(self.roles)
        lay.addWidget(self.roles, 1)
        self.pointer_note = _dim("")
        lay.addWidget(self.pointer_note)

    def _options(self, page):
        lay = QVBoxLayout(page)
        lay.setContentsMargins(10, 8, 10, 10)
        g = QGroupBox("Motion")
        gl = QVBoxLayout(g)
        lab = QLabel("Sele&ct a pointer speed:")
        gl.addWidget(lab)
        self.speed = _slider(1, mouse.NOTCHES, 6)
        self.speed.setPageStep(1)
        lab.setBuddy(self.speed)
        self.speed.valueChanged.connect(self._speed_moved)
        row = QHBoxLayout()
        row.addWidget(QLabel("Slow"))
        row.addWidget(self.speed, 1)
        row.addWidget(QLabel("Fast"))
        gl.addLayout(row)
        self.precision = QCheckBox("&Enhance pointer precision")
        self.precision.toggled.connect(lambda on: self.changed("precision", bool(on)))
        gl.addWidget(self.precision)
        self.speed_text = _dim("")
        gl.addWidget(self.speed_text)
        lay.addWidget(g)

        g = QGroupBox("Snap To")
        gl = QVBoxLayout(g)
        self.snap = _dead(QCheckBox("A&utomatically move pointer to the default button in a dialog box"), NO_SNAP)
        gl.addWidget(self.snap)
        lay.addWidget(g)

        g = QGroupBox("Visibility")
        gl = QVBoxLayout(g)
        self.trails = _dead(QCheckBox("&Display pointer trails"), NO_TRAILS)
        self.hide_typing = _dead(QCheckBox("&Hide pointer while typing"), NO_HIDE)
        self.find = QCheckBox("&Show location of pointer when I press the CTRL key")
        self.find.toggled.connect(lambda on: self.changed("find_cursor", bool(on)))
        for w in (self.trails, self.hide_typing, self.find):
            gl.addWidget(w)
        lay.addWidget(g)
        lay.addStretch(1)

    def _wheel(self, page):
        lay = QVBoxLayout(page)
        lay.setContentsMargins(10, 8, 10, 10)
        g = QGroupBox("Vertical Scrolling")
        gl = QVBoxLayout(g)
        gl.addWidget(QLabel("Roll the wheel one notch to scroll:"))
        self.lines_radio = QRadioButton("The following &number of lines at a time:")
        self.lines_radio.setChecked(True)
        gl.addWidget(self.lines_radio)
        self.lines = widgets.region_numbers(QSpinBox())
        self.lines.setRange(mouse.WHEEL_MIN, mouse.WHEEL_MAX)
        self.lines.setFixedWidth(70)
        self.lines.setAccessibleName("Number of lines")
        self.lines.valueChanged.connect(lambda v: self.changed("wheel_lines", int(v)))
        row = QHBoxLayout()
        row.addSpacing(20)
        row.addWidget(self.lines)
        row.addStretch(1)
        gl.addLayout(row)
        self.screen_radio = _dead(QRadioButton("&One screen at a time"), NO_SCREEN)
        gl.addWidget(self.screen_radio)
        self.once = QCheckBox("Scroll once per notch while Ctrl, Shift, Alt or &Win is held")
        self.once.toggled.connect(lambda on: self.changed("wheel_once", bool(on)))
        gl.addWidget(self.once)
        self.wheel_text = _dim("")
        gl.addWidget(self.wheel_text)
        lay.addWidget(g)

        g = QGroupBox("Horizontal Scrolling")
        gl = QVBoxLayout(g)
        lab = QLabel("&Tilt the wheel to scroll the following number of characters at a time:")
        lab.setWordWrap(True)
        gl.addWidget(_dead(lab, NO_HORIZ))
        self.chars = _dead(QSpinBox(), NO_HORIZ)
        self.chars.setRange(1, 100)
        self.chars.setValue(3)
        self.chars.setFixedWidth(70)
        lab.setBuddy(self.chars)
        row = QHBoxLayout()
        row.addSpacing(20)
        row.addWidget(self.chars)
        row.addStretch(1)
        gl.addLayout(row)
        lay.addWidget(g)
        lay.addStretch(1)

    def _hardware(self, page):
        lay = QVBoxLayout(page)
        lay.setContentsMargins(10, 8, 10, 10)
        lab = QLabel("De&vices:")
        lay.addWidget(lab)
        self.devices = QTreeWidget()
        self.devices.setRootIsDecorated(False)
        self.devices.setHeaderLabels(["Name", "Type"])
        self.devices.setColumnWidth(0, 270)
        self.devices.currentItemChanged.connect(lambda *_: self._device_picked())
        lab.setBuddy(self.devices)
        lay.addWidget(self.devices, 1)
        g = QGroupBox("Device Properties")
        gl = QGridLayout(g)
        self.dev_name, self.dev_node, self.dev_status = QLabel(""), QLabel(""), QLabel("")
        for r, (text, w) in enumerate((("Name:", self.dev_name), ("Location:", self.dev_node),
                                       ("Device status:", self.dev_status))):
            gl.addWidget(QLabel(text), r, 0)
            w.setWordWrap(True)
            gl.addWidget(w, r, 1)
        gl.setColumnStretch(1, 1)
        lay.addWidget(g)
        row = QHBoxLayout()
        row.addStretch(1)
        self.dev_props = QPushButton("P&roperties")
        self.dev_props.clicked.connect(self._device_properties)
        row.addWidget(self.dev_props)
        lay.addLayout(row)

    # ---- values -> controls
    def fill(self):
        """Show self.state (the real values) with the not yet applied changes on top."""
        st, self._filling = self.state, True
        try:
            v = dict(st, **self.pending)
            pointer_ok = not any("xinput" in e for e in st["errors"])
            self.swap.setChecked(bool(v["left_handed"]))
            self.mouse_pic.left_handed = bool(v["left_handed"])
            self.mouse_pic.update()
            ms = max(mouse.DCLICK_MIN, min(mouse.DCLICK_MAX, int(v["double_click_ms"])))
            self.dclick.setValue((mouse.DCLICK_MAX - ms + 5) // 10)
            self.dclick.setEnabled(not st["double_click_ok"])
            self.dclick.setToolTip(st["double_click_ok"])
            self._dclick_label(int(v["double_click_ms"]))
            self.speed.setValue(mouse.speed_to_notch(v["speed"]))
            self.precision.setChecked(bool(v["precision"]))
            for w in (self.swap, self.speed, self.precision):
                w.setEnabled(pointer_ok)
                w.setToolTip(st["pointer_ok"])
            self._speed_label(v)
            self.find.setChecked(bool(v["find_cursor"]))
            self.find.setEnabled(not st["find_cursor_ok"])
            self.find.setToolTip(st["find_cursor_ok"])
            self.lines.setValue(int(v["wheel_lines"]))
            self.once.setChecked(bool(v["wheel_once"]))
            for w in (self.lines, self.lines_radio, self.once):
                w.setEnabled(not st["wheel_ok"])
                w.setToolTip(st["wheel_ok"])
            self.wheel_text.setText(st["wheel_ok"] or "One notch sends this many lines to the window under the pointer "
                                    "(rules per program on the Settings Mouse page). " + st["wheel_state"] + ".")
            self._fill_pointers(v)
            self._fill_devices()
        finally:
            self._filling = False
        self.apply_btn.setEnabled(bool(self.pending))

    def _speed_label(self, v):
        speed = v["speed"]
        text = "Speed %+.1f of -1.0 … +1.0, %s" % (speed, "with acceleration" if v["precision"] else
                                                    "flat: the pointer moves exactly as the mouse does")
        if self.state.get("mixed"):
            text += ". The connected mice differ; Apply makes them the same"
        self.speed_text.setText(self.state["pointer_ok"] or text)

    def _dclick_label(self, ms):
        self.dclick_text.setText("%d ms" % ms)

    def _fill_pointers(self, v):
        st = self.state
        self.scheme.clear()
        for name, shown in st["themes"]:
            self.scheme.addItem(shown if shown == name else "%s (%s)" % (shown, name), name)
        i = self.scheme.findData(v["cursor_theme"])
        if i < 0 and v["cursor_theme"]:
            self.scheme.addItem("%s (not installed)" % v["cursor_theme"], v["cursor_theme"])
            i = self.scheme.count() - 1
        self.scheme.setCurrentIndex(i)
        ok = not st["cursor_ok"]
        for w in (self.scheme, self.size):
            w.setEnabled(ok)
            w.setToolTip(st["cursor_ok"])
        self._fill_sizes(v["cursor_theme"], v["cursor_size"])
        self._fill_roles(v["cursor_theme"], v["cursor_size"])
        self._remove_state()
        self.pointer_note.setText(st["cursor_ok"] or "Pointer shadow, Browse and Save As are not shown: this system "
                                  "has no pointer shadow, and schemes are whole themes: add more with Add from file.")

    def _fill_sizes(self, theme_name, size):
        self.size.clear()
        for s in mouse.sizes_for(theme_name, size):
            self.size.addItem(str(s), s)
        self.size.setCurrentIndex(max(0, self.size.findData(int(size))))

    def _fill_roles(self, theme_name, size):
        row = max(0, self.roles.currentRow())
        self.roles.clear()
        dpr = self.devicePixelRatioF()
        for role, _path, pic in xcursor.roles(theme_name, int(size)):
            it = QListWidgetItem(role)
            it.setData(Qt.ItemDataRole.UserRole, cursor_pixmap(pic, dpr))
            self.roles.addItem(it)
        self.roles.setCurrentRow(row)

    def _fill_devices(self):
        cur = self.devices.currentItem().text(0) if self.devices.currentItem() else None
        self.devices.clear()
        for d in self.state["devices"]:
            it = QTreeWidgetItem([d["name"], "Mice and other pointing devices"])
            it.setData(0, Qt.ItemDataRole.UserRole, d)
            self.devices.addTopLevelItem(it)
            if d["name"] == cur or (cur is None and d["mouse"] and self.devices.currentItem() is None):
                self.devices.setCurrentItem(it)
        if self.devices.currentItem() is None and self.devices.topLevelItemCount():
            self.devices.setCurrentItem(self.devices.topLevelItem(0))
        self._device_picked()

    # ---- controls -> pending
    def changed(self, key, value):
        if self._filling:
            return
        same = (abs(float(value) - float(self.state[key])) < 1e-6) if key == "speed" else (value == self.state[key])
        if same:
            self.pending.pop(key, None)
        else:
            self.pending[key] = value
        if key == "left_handed":
            self.mouse_pic.left_handed = bool(value)
            self.mouse_pic.update()
        if key in ("speed", "precision"):
            self._speed_label(dict(self.state, **self.pending))
        self.apply_btn.setEnabled(bool(self.pending))

    def dclick_ms(self):
        return mouse.DCLICK_MAX - self.dclick.value() * 10

    def _dclick_moved(self, _v):
        if self._filling:
            return
        ms = self.dclick_ms()
        self._dclick_label(ms)
        # the real value may sit between two notches: only a real move of the slider is a change
        if (mouse.DCLICK_MAX - int(self.state["double_click_ms"]) + 5) // 10 == self.dclick.value():
            ms = int(self.state["double_click_ms"])
        self.changed("double_click_ms", ms)

    def _speed_moved(self, notch):
        if self._filling:
            return
        if mouse.speed_to_notch(self.state["speed"]) == notch:
            self.changed("speed", self.state["speed"])       # back on the real value's notch
        else:
            self.changed("speed", mouse.notch_to_speed(notch))

    def _scheme_picked(self, i):
        name = self.scheme.itemData(i)
        size = self.pending.get("cursor_size", self.state["cursor_size"])
        have = mouse.sizes_for(name)
        if have and int(size) not in have:
            size = min(have, key=lambda s: abs(s - int(size)))
            self.changed("cursor_size", int(size))
        self.changed("cursor_theme", name)
        self._remove_state()
        self._filling = True
        try:
            self._fill_sizes(name, size)
            self._fill_roles(name, size)
        finally:
            self._filling = False

    # ---- the user's own pointer themes
    def _say(self, text, ok=True):
        self.message.setObjectName("dim" if ok else "err")
        self.message.setText(text)
        self.message.setStyleSheet("")
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)

    def _add_pick(self, kind):
        from nfua_common.qt import filedialog
        start = store.home("Downloads") if os.path.isdir(store.home("Downloads")) else store.home()
        if kind == "folder":
            path = filedialog.folder(self, "Add a pointer theme folder", folder=start)
        else:
            path = filedialog.open(self, "Add a pointer theme", folder=start,
                                   filters="Pointer themes (*.tar.gz *.tgz *.tar.xz *.txz *.tar.bz2 *.tbz2 *.tar *.zip)")
        if path:
            self.add_path(path)

    def _open_store(self):
        import pointerstoredialog
        if getattr(self, "store", None) is None:
            self.store = pointerstoredialog.StoreDialog(self, install_path=self.add_path)
        self.store.show()
        self.store.raise_()

    def _ask_replace(self, name):
        """A theme added here has this name already: "replace", "keep" (both, the new one renamed) or None."""
        from PyQt6.QtWidgets import QMessageBox
        box = QMessageBox(QMessageBox.Icon.Question, "Pointer theme", "A pointer theme named %s is already there." % name,
                          parent=self)
        rep_ = box.addButton("Replace it", QMessageBox.ButtonRole.AcceptRole)
        keep = box.addButton("Keep both", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        return "replace" if box.clickedButton() is rep_ else "keep" if box.clickedButton() is keep else None

    def add_path(self, path, ask=None):
        """Read, check and install the themes of an archive or folder; the first one becomes the chosen scheme
        (applied with OK / Apply). Returns the installed names."""
        import pointerthemes as pt
        from model import SetError
        why = pt.gate()
        if why:
            self._say("Not added: %s." % why, False)
            return []
        try:
            found = pt.read(path)
        except pt.Refused as e:
            self._say("Not added: %s." % e, False)
            return []
        added = []
        try:
            for th in found.themes:
                replace = False
                if pt.taken(th.name) == "user":
                    answer = (ask or self._ask_replace)(th.name)
                    if answer is None:
                        continue
                    replace = answer == "replace"
                try:
                    added.append(pt.install(th, replace=replace))
                except (SetError, OSError) as e:
                    self._say("Not added: %s." % e, False)
                    return added
        finally:
            found.cleanup()
        if not added:
            return added
        self._refresh_themes(select=added[0])
        self._say("Added %s. Choose Apply or OK to use it." % ", ".join(added))
        return added

    def _refresh_themes(self, select=None):
        self.state["themes"] = xcursor.themes()
        if select:
            self.pending["cursor_theme"] = select
        v = {"cursor_theme": self.pending.get("cursor_theme", self.state["cursor_theme"]),
             "cursor_size": self.pending.get("cursor_size", self.state["cursor_size"])}
        self._filling = True
        try:
            self._fill_pointers(v)
        finally:
            self._filling = False
        if select:
            i = self.scheme.findData(select)
            if i >= 0:
                self._scheme_picked(i)

    def _remove_state(self):
        import pointerthemes as pt
        name = self.scheme.currentData()
        why = pt.removable(name, in_use=self.state.get("cursor_theme")) if name else "no scheme chosen"
        self.remove_btn.setEnabled(why is None and pt.gate() is None)
        self.remove_btn.setToolTip("Removes a theme that was added here" if why is None else "Cannot remove: %s" % why)
        return why

    def _remove_picked(self, confirm=None):
        import pointerthemes as pt
        from model import SetError
        name = self.scheme.currentData()
        if self._remove_state():
            return False
        if confirm is None:
            from PyQt6.QtWidgets import QMessageBox
            yes = QMessageBox.question(self, "Pointer theme", "Remove the pointer theme %s?" % name)
            confirm = yes == QMessageBox.StandardButton.Yes
        if not confirm:
            return False
        try:
            pt.remove(name, in_use=self.state.get("cursor_theme"))
        except (SetError, OSError) as e:
            self._say("Not removed: %s." % e, False)
            return False
        if self.pending.get("cursor_theme") == name:
            self.pending.pop("cursor_theme", None)
        self._refresh_themes()
        self._say("Removed %s." % name)
        return True

    def _size_picked(self, i):
        size = int(self.size.itemData(i))
        self.changed("cursor_size", size)
        self._filling = True
        try:
            self._fill_roles(self.pending.get("cursor_theme", self.state["cursor_theme"]), size)
        finally:
            self._filling = False

    def _role_picked(self, row):
        it = self.roles.item(row) if row >= 0 else None
        self.preview.show_picture(it.data(Qt.ItemDataRole.UserRole) if it else None)

    def _device_picked(self):
        it = self.devices.currentItem()
        d = it.data(0, Qt.ItemDataRole.UserRole) if it else None
        self.dev_name.setText(d["name"] if d else "")
        self.dev_node.setText((d["node"] or "unknown") if d else "")
        self.dev_status.setText("This device is working properly." if d else "")
        exe = store.tool("nfua-devmgr")
        self.dev_props.setEnabled(bool(d and exe))
        self.dev_props.setToolTip("" if exe else "Device Manager (nfua-devmgr) is not installed")

    def _device_properties(self):
        it = self.devices.currentItem()
        exe = store.tool("nfua-devmgr")
        if it and exe:
            start([exe, "--device", it.data(0, Qt.ItemDataRole.UserRole)["name"]])

    # ---- OK / Cancel / Apply
    def do_apply(self):
        """Apply what was changed. True when nothing failed."""
        if not self.pending:
            return True
        ok = True
        try:
            notes = mouse.apply(dict(self.pending))
            self.last_result = " ".join(notes)
            self.message.setObjectName("dim")
        except mouse.MouseError as e:
            self.last_result = "Not everything was applied: %s" % e
            self.message.setObjectName("err")
            ok = False
        self.message.setText(self.last_result)
        self.message.setStyleSheet("")         # object name changed: restyle
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)
        self.pending = {}
        self.state = mouse.read()
        self.fill()
        return ok

    def do_ok(self):
        if self.do_apply():
            self.close()

    def reload(self):
        """A second `--mouse` call: show the real values again (unapplied changes are kept)."""
        self.state = mouse.read()
        self.fill()

    def show_tab(self, name):
        name = (name or "").strip().lower()
        name = TAB_ALIASES.get(name, name)
        if name in TABS:
            self.tabs.setCurrentIndex(TABS.index(name))

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.close()
        elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not isinstance(self.focusWidget(), QPushButton):
            self.do_ok()
        else:
            super().keyPressEvent(e)


def make_app():
    from nfua_common.qt import crash
    QApplication.setDesktopFileName(wire.MOUSE_APP)
    with widgets.plain_platform_theme():
        app = QApplication([wire.MOUSE_APP])
    crash.install(app, "nfua-settings")
    app.setApplicationName(wire.MOUSE_APP)
    accesskeys.install(app, style=AltStyle("Fusion"))
    look.start(app, palette=True)             # palette of the mode in force, now and on a change
    app.setFont(QFont(look.font("ui")))           # by role (nfua_common.fonts), H-39
    app.setWindowIcon(mouse_icon())
    watch = AltWatch(app)
    app.installEventFilter(watch)
    return app


def main(tab=None):
    sock = wire.MOUSE_SOCK
    lock = instance.lock(wire.MOUSE_APP)          # two starts at once: only one serves
    if lock is None:
        return 0 if instance.hand_over(sock, "SHOW\t%s" % (tab or ""), wait=8) else 1
    app = make_app()
    win = MouseWindow(tab)

    def command(line, pid):
        r = cli.serve_hook(line, wire.KEYS, settings=dict, apply=lambda k, v: None,
                           state=lambda: {**look.status_fields(), "visible": win.isVisible(), "page": "mouse-properties",
                                          "tab": TABS[win.tabs.currentIndex()]})
        if r is not None:
            return r
        word, _, arg = line.strip("\n").partition("\t")
        if word.strip() == "QUIT":
            return "OK", app.quit
        if word.strip() == "SHOW":
            win.reload()
            win.show_tab(arg)
            win.show()
            widgets.raise_window(win)
        return "OK"

    server = QtLineServer(sock, command, parent=app)
    if not server.listen():
        return 0 if instance.hand_over(sock, "SHOW\t%s" % (tab or ""), wait=3) else 1
    win.show()
    rc = app.exec()
    server.close()
    return leave.leave(rc)             # never returns: Qt is not taken apart (the lock goes with the process)


if __name__ == "__main__":
    sys.exit(main())
