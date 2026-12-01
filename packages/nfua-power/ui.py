"""Control Panel > Hardware and Sound > Power Options, the classic look (powercfg.cpl).

Three pages: the plans ("Choose or customize a power plan"), "Edit Plan Settings" (display and
sleep times) and "System Settings" ("Choose what the power buttons do"). On a laptop (UPower
reports a lid or a battery) the times and the buttons get the classic "On battery" / "Plugged in"
columns, the buttons page a "When I close the lid" row and the edit page battery saver; on a
desktop those rows are not shown. Qt scales (model A),
the shell's UI font by role (nfua_common.fonts) as the Settings app's Control Panel, colours from its table; dark / light follows the
shell's "apps" key or the window's own switch (View > Theme)."""

import json
import os
import shutil
import sys

import power
from power import ACTION_TEXT, PLAN_TEXT, SAVER_LEVELS, time_items

from PyQt6.QtCore import QPoint, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                             QLineEdit, QMenu, QMenuBar, QPushButton, QRadioButton, QScrollArea, QSizePolicy,
                             QStackedWidget, QVBoxLayout, QWidget)

from nfua_common import automation, config, fonts, instance, theme
from nfua_common.qt import marks, widgets

HERE = os.path.dirname(os.path.abspath(__file__))
ICONS = os.path.join(HERE, "icons")
FAMILY = fonts.family("ui")                 # by role, never by name
UI_APP = power.APP + "-ui"
UI_SOCK = instance.socket_path(UI_APP)
OLD_UI_SOCK = instance.socket_path(power.OLD + "-ui") if power.OLD else ""  # a window opened by the code before the rename

# the Settings app's Control Panel colours (dark, light)
PAIRS = {
    "cp_bg": ("#202020", "#ffffff"), "cp_bar": ("#191919", "#ffffff"), "cp_bar_text": ("#ffffff", "#000000"),
    "cp_field": ("#191919", "#ffffff"), "cp_field_border": ("#535353", "#d9d9d9"),
    "cp_field_hover": ("#7a7a7a", "#7eb4ea"), "cp_menu": ("#2b2b2b", "#ffffff"), "cp_menu_line": ("#3c3c3c", "#ededed"),
    "cp_menu_hover": ("#414141", "#e5f3ff"), "cp_heading": ("#8ab4ff", "#1e43ad"), "cp_link": ("#4cc2ff", "#1e64c8"),
    "cp_dim": ("#a6a6a6", "#6d6d6d"), "cp_rule": ("#3c3c3c", "#deecf9"), "cp_glyph": ("#ffffff", "#000000"),
    "cp_glyph_off": ("#6d6d6d", "#b0b0b0"), "cp_side": ("#1b1b1b", "#f0f6fd"), "cp_side_line": ("#2b2b2b", "#d5e3f2"),
    "cp_group": ("#d0d0d0", "#1e3287"), "cp_warn": ("#ff9c9c", "#c50f1f"), "cp_ok": ("#7ed492", "#107c10"),
    "cp_text": ("#ffffff", "#000000"), "cp_info_bg": ("#262a30", "#f5f9ff"), "cp_info_line": ("#3a4552", "#c9dcf3"),
}
K = {}
MODE = ["dark"]

SHEET = """
QWidget#cproot, QWidget#cpbody, QScrollArea#cpscroll, QWidget#cppage { background:%(cp_bg)s; border:none; }
QWidget#cpbar { background:%(cp_bar)s; }
QWidget#cpside { background:%(cp_side)s; border-right:1px solid %(cp_side_line)s; }
QMenuBar { background:%(cp_menu)s; color:%(text)s; border-bottom:1px solid %(cp_menu_line)s; font-size:12px;
    font-family:'%(font)s'; padding:0 2px; }
QMenuBar::item { background:transparent; padding:3px 7px; }
QMenuBar::item:selected { background:%(cp_menu_hover)s; }
QMenu { background:%(list)s; color:%(text)s; border:1px solid %(menu_border)s; font-size:12px; font-family:'%(font)s'; padding:2px; }
QMenu::item { padding:4px 26px 4px 26px; }
QMenu::item:selected { background:%(cp_menu_hover)s; }
QMenu::separator { height:1px; background:%(menu_separator)s; margin:3px 6px; }
QFrame#cpaddress, QLineEdit#cpsearch { background:%(cp_field)s; border:1px solid %(cp_field_border)s;
    color:%(cp_bar_text)s; font-size:12px; font-family:'%(font)s'; }
QFrame#cpaddress:hover, QLineEdit#cpsearch:hover { border-color:%(cp_field_hover)s; }
QLineEdit#cpsearch { padding:0 26px 0 8px; selection-background-color:%(accent)s; }
QLineEdit#cpsearch:focus { border-color:%(accent)s; }
QLabel { color:%(cp_text)s; font-size:12px; font-family:'%(font)s'; background:transparent; }
QLabel:disabled { color:%(text_disabled)s; }
QLabel#cpcrumb { color:%(cp_bar_text)s; padding:0 3px; }
QLabel#cpcrumb:hover { background:%(cp_menu_hover)s; }
QLabel#cpheading { color:%(cp_heading)s; font-size:15px; }
QLabel#cplink, QLabel#cpsidelink { color:%(cp_link)s; }
QLabel#cplink:disabled { color:%(text_disabled)s; }
QLabel#cpsidehome { color:%(cp_link)s; }
QLabel#cpdim, QLabel#cpdesc { color:%(cp_dim)s; }
QLabel#cpgroup { color:%(cp_group)s; }
QLabel#cpwarn { color:%(cp_warn)s; }
QLabel#cpok { color:%(cp_ok)s; }
QFrame#cprule { background:%(cp_rule)s; border:none; }
QFrame#cpinfo { background:%(cp_info_bg)s; border:1px solid %(cp_info_line)s; }
QRadioButton, QCheckBox { color:%(cp_text)s; font-size:12px; font-family:'%(font)s'; font-weight:bold; spacing:6px; }
QRadioButton:disabled, QCheckBox:disabled { color:%(text_disabled)s; }
QComboBox { background:%(field)s; color:%(field_text)s; border:1px solid %(field_border)s; padding:2px 6px;
    font-size:12px; font-family:'%(font)s'; min-height:18px; }
QComboBox:hover { border-color:%(field_border_hover)s; }
QComboBox:disabled { color:%(text_disabled)s; }
QComboBox QAbstractItemView { background:%(list)s; color:%(text)s; border:1px solid %(menu_border)s;
    selection-background-color:%(accent)s; selection-color:#ffffff; outline:0; }
QPushButton { font-size:12px; font-family:'%(font)s'; min-width:66px; padding:3px 10px; }
QScrollBar:vertical { background:%(scroll_track)s; width:17px; margin:0; }
QScrollBar::handle:vertical { background:%(scroll_handle)s; min-height:24px; margin:0 1px; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QScrollBar::add-page, QScrollBar::sub-page { background:%(scroll_track)s; }
QToolTip { background:%(bar)s; color:%(text)s; border:1px solid %(tooltip_border)s; padding:2px 4px; }
"""


def table(mode):
    light = mode == "light"
    out = dict(theme.LIGHT if light else theme.DARK)
    out.update({k: v[1 if light else 0] for k, v in PAIRS.items()})
    return out


def sheet(mode):
    c = table(mode)
    K.clear()
    K.update(c)
    MODE[0] = mode
    base = theme.style_sheet(light=mode == "light", indicators=True, **marks.for_sheet(c, 13))
    return base + SHEET % dict(c, font=FAMILY)


def draw_glyph(p, code, cx, cy, size, color):
    """The symbol that replaces icon-font glyph CODE (nfua_common 0.2.13: the user's System UI Line set
    as shared slots, a Fluent stand-in for a gap), SIZE logical px centred on (cx, cy), tinted COLOR."""
    from nfua_common import assets
    from nfua_common.qt import assets as qassets
    slot = assets.slot_for_code(code)
    return bool(slot) and qassets.draw_slot(p, slot, cx, cy, size, QColor(color).name())


CONTROL = os.path.join(ICONS, "control")      # the user's Control Panel picture cp-control-panel (SOURCE.txt there)


def icon_pixmap(name, px, dpr):
    """The Control Panel picture (slot power.control; NAME "control") at PX logical pixels for a screen of
    DPR: the exact PNG for the device size when the set has it, else the nearest larger one scaled down."""
    want = int(round(px * dpr))
    sizes = sorted(int(f[len("cp-control-panel_"):-4]) for f in os.listdir(CONTROL)
                   if f.startswith("cp-control-panel_") and f.endswith(".png") and f[len("cp-control-panel_"):-4].isdigit())
    if name != "control" or not sizes:
        return QPixmap()
    size = next((s for s in sizes if s >= want), sizes[-1])
    pm = QPixmap(os.path.join(CONTROL, "cp-control-panel_%d.png" % size))
    if size != want:
        pm = pm.scaled(want, want, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    pm.setDevicePixelRatio(dpr)
    return pm


def start(argv):
    """A program of the shell (given by its new name: apps.command finds it, or its old command),
    detached; True when started."""
    import subprocess
    from nfua_common import scale
    try:
        subprocess.Popen([power.program(argv[0])] + list(argv[1:]), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, env=scale.child_env())
        return True
    except OSError:
        return False


# ------------------------------------------------------------------ small parts
class Link(QLabel):
    clicked = pyqtSignal()

    def __init__(self, text, name="cplink"):
        super().__init__(text)
        self.setObjectName(name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)

    def _underline(self, on):
        f = self.font()
        f.setUnderline(on)
        self.setFont(f)

    def enterEvent(self, e):
        self._underline(True)

    def leaveEvent(self, e):
        self._underline(False)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()


class Glyph(QWidget):
    """One symbol (old icon-font code point -> the library's shared slot), drawn in the middle of its box;
    clickable when asked."""
    clicked = pyqtSignal()

    def __init__(self, code, px, box, role="cp_glyph", tip="", button=False):
        super().__init__()
        self.code, self.px, self.role, self.button = code, px, role, button
        self.setFixedSize(*box)
        if tip:
            self.setToolTip(tip)
        self.hover = False

    def enterEvent(self, e):
        self.hover = True
        self.update()

    def leaveEvent(self, e):
        self.hover = False
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if self.button and self.hover and self.isEnabled():
            p.fillRect(self.rect(), QColor(K.get("cp_menu_hover", "#414141")))
        role = self.role if self.isEnabled() else "cp_glyph_off"
        draw_glyph(p, self.code, self.width() / 2, self.height() / 2, self.px, K.get(role, "#ffffff"))
        p.end()

    def mouseReleaseEvent(self, e):
        if self.isEnabled() and e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()


class Rule(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("cprule")
        self.setFixedHeight(1)


def amp(text):
    """Dynamic text (an error, another program's name) for a plain QLabel: "&" doubled, so the shell's
    access-key style never eats it."""
    return str(text).replace("&", "&&")


def label(text, name=None, wrap=False):
    w = QLabel(text)
    if name:
        w.setObjectName(name)
    w.setWordWrap(wrap)
    w.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
    w.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
    return w


def group_header(text):
    """The classic section title with a line running to the right."""
    row = QHBoxLayout()
    row.setSpacing(8)
    row.addWidget(label(text, "cpgroup"))
    r = Rule()
    row.addWidget(r, 1, Qt.AlignmentFlag.AlignVCenter)
    return row


# ------------------------------------------------------------------ the window
class PowerOptions(QWidget):
    PAGE_TITLES = {"plans": "Power Options", "edit": "Edit Plan Settings", "buttons": "System Settings"}

    def __init__(self, page="plans", follow=None):
        super().__init__()
        self.setObjectName("cproot")
        import appicon                   # slot power.app: the user's Control Panel picture, every size
        self.setWindowIcon(appicon.qicon())
        self.setMinimumSize(600, 420)
        self.follow = follow
        self.started = []                    # commands started (tests read them)
        self.history, self.pos = [], -1
        self.page = None
        self.info = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._bar())
        root.addWidget(self._menus())
        body = QWidget()
        body.setObjectName("cpbody")
        self.body = QHBoxLayout(body)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(0)
        self.side = QWidget()
        self.side.setObjectName("cpside")
        self.side.setFixedWidth(236)
        self.body.addWidget(self.side)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("cpscroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body.addWidget(self.scroll, 1)
        root.addWidget(body, 1)
        self.show_extra = False
        self.navigate(page or "plans")

    # ---- toolbar
    def _bar(self):
        bar = QWidget()
        bar.setObjectName("cpbar")
        bar.setFixedHeight(38)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(8, 6, 10, 6)
        lay.setSpacing(0)
        self.back = Glyph(0xE72B, 14, (26, 26), tip="Back (Alt+Left)", button=True)
        self.fwd = Glyph(0xE72A, 14, (26, 26), tip="Forward (Alt+Right)", button=True)
        self.recent = Glyph(0xE70D, 8, (16, 26), tip="Recent locations", button=True)
        self.up = Glyph(0xE74A, 14, (26, 26), tip="Up (Backspace)", button=True)
        self.back.clicked.connect(self.go_back)
        self.fwd.clicked.connect(self.go_forward)
        self.recent.clicked.connect(self._recent_menu)
        self.up.clicked.connect(self.go_up)
        for b in (self.back, self.fwd, self.recent, self.up):
            lay.addWidget(b)
        lay.addSpacing(6)
        self.address = QFrame()
        self.address.setObjectName("cpaddress")
        self.address.setFixedHeight(24)
        self.addr = QHBoxLayout(self.address)
        self.addr.setContentsMargins(4, 0, 2, 0)
        self.addr.setSpacing(0)
        lay.addWidget(self.address, 1)
        self.reload_btn = Glyph(0xE72C, 11, (26, 24), tip="Refresh (F5)", button=True)
        self.reload_btn.clicked.connect(self.refresh)
        lay.addWidget(self.reload_btn)
        lay.addSpacing(8)
        self.search = QLineEdit()
        self.search.setObjectName("cpsearch")
        self.search.setPlaceholderText("Search Control Panel")
        self.search.setFixedSize(236, 24)
        self.search.returnPressed.connect(lambda: self.run(["nfua-settings", "--control", "all"]))
        mag = Glyph(0xE721, 11, (22, 22), "cp_dim")
        mag.setParent(self.search)
        mag.move(236 - 23, 1)
        lay.addWidget(self.search)
        return bar

    def _crumbs(self):
        while self.addr.count():
            w = self.addr.takeAt(0).widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        pic = QLabel()
        pic.setPixmap(icon_pixmap("control", 16, self.devicePixelRatioF() or 1.0))
        pic.setFixedSize(20, 16)
        self.addr.addWidget(pic)
        path = [("Control Panel", ["nfua-settings", "--control", "home"]),
                ("Hardware and Sound", ["nfua-settings", "--control", "hardware"]),
                ("Power Options", "plans")]
        if self.page != "plans":
            path.append((self.PAGE_TITLES[self.page], self.page))
        self.crumb_texts = [t for t, _ in path]
        for text, target in path:
            chev = Glyph(0xE76C, 8, (18, 22))
            self.addr.addWidget(chev)
            c = Link(text, "cpcrumb")
            c.clicked.connect(lambda t=target: self.navigate(t) if isinstance(t, str) else self.run(t))
            self.addr.addWidget(c)
        self.addr.addStretch(1)

    def _menus(self):
        mb = QMenuBar()
        mb.setNativeMenuBar(False)
        f = mb.addMenu("File")
        f.addAction("&Close").triggered.connect(self.close)
        e = mb.addMenu("Edit")
        e.addAction("&Copy address").triggered.connect(
            lambda: QApplication.clipboard().setText("\\".join(self.crumb_texts)))
        v = mb.addMenu("View")
        v.addAction("&Refresh\tF5").triggered.connect(self.refresh)
        t = v.addMenu("&Theme")
        self.theme_actions = {}
        for key, text in (("follow", "&Follow the shell"), ("dark", "&Dark"), ("light", "&Light")):
            a = t.addAction(text)
            a.setCheckable(True)
            a.triggered.connect(lambda _c=False, key=key: self.set_theme(key))
            self.theme_actions[key] = a
        tl = mb.addMenu("Tools")
        tl.addAction("&Control Panel").triggered.connect(lambda: self.run(["nfua-settings", "--control", "home"]))
        self._theme_marks()
        return mb

    def _theme_marks(self):
        cur = power.settings().get("theme", "follow")
        for k, a in self.theme_actions.items():
            a.setChecked(k == cur)

    def set_theme(self, key):
        power.send_settings({"theme": key})
        if self.follow is not None:
            self.follow.set_pin(key)
        self._theme_marks()

    # ---- navigation
    def navigate(self, page, remember=True):
        if page not in self.PAGE_TITLES:
            return
        if page == "plans":
            self.editing_plan = None
        if remember:
            del self.history[self.pos + 1:]
            self.history.append(page)
            self.pos = len(self.history) - 1
        self.page = page
        self.setWindowTitle(self.PAGE_TITLES[page])
        self.back.setEnabled(self.pos > 0)
        self.fwd.setEnabled(self.pos < len(self.history) - 1)
        self.refresh()

    def go_back(self):
        if self.pos > 0:
            self.pos -= 1
            self.navigate(self.history[self.pos], remember=False)

    def go_forward(self):
        if self.pos < len(self.history) - 1:
            self.pos += 1
            self.navigate(self.history[self.pos], remember=False)

    def go_up(self):
        if self.page == "plans":
            self.run(["nfua-settings", "--control", "hardware"])
        else:
            self.navigate("plans")

    def _recent_menu(self):
        m = QMenu(self)
        for i, p in enumerate(self.history[-10:]):
            a = m.addAction(self.PAGE_TITLES[p])
            a.triggered.connect(lambda _c=False, p=p: self.navigate(p))
        m.popup(self.recent.mapToGlobal(QPoint(0, self.recent.height())))
        self._menu = m

    def run(self, argv):
        self.started.append(list(argv))
        start(argv)

    def keyPressEvent(self, e):
        k, mods = e.key(), e.modifiers()
        alt = mods & Qt.KeyboardModifier.AltModifier
        if k == Qt.Key.Key_F5:
            self.refresh()
        elif alt and k == Qt.Key.Key_Left or k == Qt.Key.Key_Backspace and not self.search.hasFocus():
            self.go_back() if alt else self.go_up()
        elif alt and k == Qt.Key.Key_Right:
            self.go_forward()
        elif k == Qt.Key.Key_Escape and self.page != "plans":
            self.navigate("plans")
        else:
            super().keyPressEvent(e)

    # ---- drawing
    def refresh(self):
        self.info = {"plans": power.plans(), "settings": power.settings(), "outside": power.outside_state(),
                     "cooling": power.cooling_state(probe=not automation.in_environ())}
        self.info["upower"] = self.info["outside"].get("upower") or power.upower()
        self.laptop = power.is_laptop(self.info["upower"])
        self._crumbs()
        self.side.setVisible(self.page == "plans")
        if self.page == "plans":
            self._side()
        old = self.scroll.takeWidget()
        if old:
            old.hide()
            old.deleteLater()
        page = QWidget()
        page.setObjectName("cppage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(28, 18, 28, 18)
        lay.setSpacing(0)
        {"plans": self._plans, "edit": self._edit, "buttons": self._buttons}[self.page](lay)
        lay.addStretch(1)
        self.scroll.setWidget(page)
        if self.search.hasFocus() or QApplication.focusWidget() is None:
            page.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            page.setFocus()

    def _side(self):
        if self.side.layout() is None:
            lay = QVBoxLayout(self.side)
            lay.setContentsMargins(18, 16, 12, 16)
            lay.setSpacing(10)
            home = Link("Control Panel Home", "cpsidehome")
            home.clicked.connect(lambda: self.run(["nfua-settings", "--control", "home"]))
            lay.addWidget(home)
            lay.addSpacing(4)
            links = (("Choose what the power buttons do", "buttons"),)
            if self.laptop:
                links += (("Choose what closing the lid does", "buttons"),)
            for text, page in links + (
                               ("Choose when to turn off the display", "edit"),
                               ("Change when the computer sleeps", "edit")):
                lk = Link(text, "cpsidelink")
                lk.setWordWrap(True)
                lk.clicked.connect(lambda p=page: self.navigate(p))
                lay.addWidget(lk)
            lay.addStretch(1)
            lay.addWidget(label("See also", "cpdim"))
            snd = Link("Sound", "cpsidelink")
            snd.clicked.connect(lambda: self.run(["nfua-sound"]))
            lay.addWidget(snd)

    def _heading(self, lay, text, sub=None):
        lay.addWidget(label(text, "cpheading"))
        if sub:
            lay.addSpacing(8)
            lay.addWidget(label(sub, wrap=True))
        lay.addSpacing(16)

    def _info(self, lay, text, warn=False):
        box = QFrame()
        box.setObjectName("cpinfo")
        row = QHBoxLayout(box)
        row.setContentsMargins(8, 6, 10, 6)
        row.setSpacing(8)
        g = Glyph(0xE7BA if warn else 0xE946, 14, (18, 18), "cp_warn" if warn else "cp_link")
        row.addWidget(g, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(label(text, "cpwarn" if warn else None, wrap=True), 1)
        lay.addWidget(box)
        return box

    # page 1: plans
    def _plans(self, lay):
        self._heading(lay, "Choose or customize a power plan",
                      "A power plan is a collection of hardware and system settings (like display brightness, "
                      "sleep, etc.) that manages how your computer uses power.")
        info = self.info["plans"]
        offered, active = info.get("offered") or [], info.get("active")
        lay.addLayout(group_header("Preferred plans"))
        lay.addSpacing(10)
        self.plan_group = QButtonGroup(self)
        self.plan_radios = {}
        desc = {"balanced": "Automatically balances performance with energy consumption on capable hardware.",
                "power-saver": "Saves energy by reducing your computer's performance where possible.",
                "performance": "Favors performance, but may use more energy."}
        for name in ("balanced", "power-saver"):
            self._plan_row(lay, name, desc[name], name in offered, name == active)
        lay.addSpacing(6)
        more = QHBoxLayout()
        more.setSpacing(6)
        exp = Glyph(0xE70E if self.show_extra else 0xE70D, 9, (18, 18), "cp_dim", button=True)
        txt = Link("Hide additional plans" if self.show_extra else "Show additional plans")
        for w in (exp, txt):
            w.clicked.connect(self._toggle_extra)
            more.addWidget(w)
        more.addStretch(1)
        lay.addLayout(more)
        self.extra_shown = self.show_extra
        if self.show_extra:
            lay.addSpacing(8)
            self._plan_row(lay, "performance", desc["performance"], "performance" in offered, active == "performance")
        self.fan_boost_check = None
        self.vendor_fan_combo = None
        self._cooling_rows(lay, self.info.get("cooling") or {})
        lay.addSpacing(18)
        lay.addWidget(self._honest_box(info))

    def _cooling_rows(self, lay, cinfo):
        """Show verified fan controls only when hardware actually accepts and confirms writes."""
        fb = cinfo.get("fan_boost") or {}
        vf = cinfo.get("vendor_fan") or {}
        if not fb.get("available") and not vf.get("available"):
            return
        lay.addSpacing(14)
        lay.addLayout(group_header("Cooling"))
        lay.addSpacing(8)
        st = self.info["settings"]
        if fb.get("available"):
            self.fan_boost_check = QCheckBox("Fan boost (maximum cooling speed on verified hwmon control)")
            fb_mode = st.get("fan_boost", "auto")
            self.fan_boost_check.setChecked(fb_mode == "on" or (fb_mode != "off" and bool(fb.get("active"))))
            self.fan_boost_check.toggled.connect(self._toggle_fan_boost)
            lay.addWidget(self.fan_boost_check)
        if vf.get("available"):
            row = QHBoxLayout()
            row.setSpacing(10)
            row.addWidget(label("Laptop fan mode (lg-laptop):"))
            if vf.get("writable"):
                self.vendor_fan_combo = self._combo(
                    [("auto", "Auto (follow power plan)"), ("normal", "Normal"),
                     ("silent", "Low / Silent"), ("performance", "High / Performance"),
                     ("no-noise", "No Noise")],
                    st.get("vendor_fan_mode", "auto"),
                )
                self.vendor_fan_combo.currentIndexChanged.connect(self._choose_vendor_fan)
                row.addWidget(self.vendor_fan_combo)
            else:
                row.addWidget(label("%s (read-only)" % (vf.get("mode_name") or "unknown"), "cpdim"))
            row.addStretch(1)
            lay.addLayout(row)

    def _toggle_fan_boost(self, checked):
        want = "on" if checked else "off"
        ok, text = power.send_settings({"fan_boost": want})
        if ok and "not running" in text and not automation.in_environ():
            import cooling
            cooling.set_hwmon_fan_boost(bool(checked))
        self.refresh()

    def _choose_vendor_fan(self):
        if self.vendor_fan_combo is None:
            return
        power.send_settings({"vendor_fan_mode": self.vendor_fan_combo.currentData()})
        self.refresh()

    def _honest_box(self, info):
        holder = QWidget()
        v = QVBoxLayout(holder)
        v.setContentsMargins(0, 0, 0, 0)
        if info.get("error") or not info.get("offered"):
            self._info(v, "Power plans are not available: power-profiles-daemon did not answer (%s)."
                       % (info.get("error") or "no profiles"), warn=True)
            return holder
        parts = []
        if power.only_placeholder(info):
            if not os.path.isdir("/sys/devices/system/cpu/cpu0/cpufreq"):
                parts.append("On this PC a plan changes no clock speed: the processor has no frequency driver "
                             "(its speed is fixed in the firmware) and power-profiles-daemon has only its "
                             "placeholder driver.")
            else:
                parts.append("On this PC power-profiles-daemon has only its placeholder driver: a plan changes "
                             "no processor or platform setting.")
            parts.append("The plan is still reported to programs that ask for it.")
        if "performance" not in info.get("offered", []):
            parts.append("High performance is not offered here: power-profiles-daemon offers it only with a "
                         "driver that supports it.")
        cinfo = self.info.get("cooling") or {}
        t1 = cinfo.get("platform_profile") or {}
        if t1.get("available"):
            parts.append("Cooling profile: %s (choices: %s)." % (
                t1.get("current") or "unknown", ", ".join(t1.get("choices") or ()) or "none"))
        parts.append("Each power plan keeps its own display and sleep times (plugged in and on battery).")
        self._info(v, " ".join(parts))
        return holder

    def _plan_row(self, lay, name, description, offered, active):
        row = QHBoxLayout()
        row.setSpacing(0)
        rb = QRadioButton(PLAN_TEXT[name] + (" (recommended)" if name == "balanced" else ""))
        rb.setEnabled(offered)
        rb.setChecked(active)
        rb.toggled.connect(lambda on, n=name: on and self.choose_plan(n))
        self.plan_group.addButton(rb)
        self.plan_radios[name] = rb
        row.addWidget(rb)
        row.addStretch(1)
        lk = Link("Change plan settings")
        lk.setEnabled(offered)
        lk.clicked.connect(lambda n=name: self.edit_plan(n))
        row.addWidget(lk)
        lay.addLayout(row)
        lay.addSpacing(2)
        d = label(description if offered else description + " Not offered on this PC.", "cpdesc", wrap=True)
        d.setContentsMargins(22, 0, 0, 0)
        lay.addWidget(d)
        lay.addSpacing(12)

    def _toggle_extra(self):
        self.show_extra = not self.show_extra
        self.refresh()

    def choose_plan(self, name):
        if name == self.info["plans"].get("active"):
            return
        ok, text = power.set_plan(name)
        self.last_plan_result = (ok, text)
        self.refresh()

    def edit_plan(self, name):
        self.editing_plan = name
        self.navigate("edit")

    # page 2: display and sleep times
    def _combo(self, items, current):
        c = QComboBox()
        for value, text in items:
            c.addItem(text, value)
        i = c.findData(current)
        c.setCurrentIndex(i if i >= 0 else 0)
        c.setMinimumWidth(190)
        return c

    def _edit(self, lay):
        st = self.info["settings"]
        plan = getattr(self, "editing_plan", None) or self.info["plans"].get("active") or "balanced"
        self.editing_plan_name = plan
        pt = power.timeouts_for_plan(plan)
        self._heading(lay, "Change settings for the plan: %s" % PLAN_TEXT.get(plan, plan),
                      "Choose the sleep and display settings that you want your computer to use.")
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(14)
        self.display_combo = self._combo(time_items(pt["display_off"]), pt["display_off"])
        self.sleep_combo = self._combo(time_items(pt["sleep_after"]), pt["sleep_after"])
        can_sleep = power.possible("sleep")
        self.sleep_combo.setEnabled(can_sleep)
        self.display_combo_b = self.sleep_combo_b = self.saver_combo = self.auto_profile_check = None
        self.saver_text = ""
        if self.laptop:
            self.display_combo_b = self._combo(time_items(pt["display_off_battery"]), pt["display_off_battery"])
            self.sleep_combo_b = self._combo(time_items(pt["sleep_after_battery"]), pt["sleep_after_battery"])
            self.sleep_combo_b.setEnabled(can_sleep)
            for w in (self.display_combo, self.sleep_combo, self.display_combo_b, self.sleep_combo_b):
                w.setMinimumWidth(150)
        # the local override program (never shipped) adds a second way; without it only DPMS exists
        self.has_method = bool(power.override("display_off"))
        self.method_combo = self._combo([("dpms", "Signal off (DPMS)"),
                                         ("brightness", "Brightness to 0 (the local screen-off program; keeps "
                                                        "the display link up, a key press turns it on)")],
                                        st["display_method"])
        self.method_combo.setVisible(self.has_method)
        if self.laptop:
            self._source_heads(grid)
            rows = [(0xE7F4, "Turn off the display:", (self.display_combo_b, self.display_combo)),
                    (0xE708, "Put the computer to sleep:", (self.sleep_combo_b, self.sleep_combo))]
            self._source_rows(grid, rows, 1)
            if self.has_method:
                grid.addWidget(Glyph(0xE706, 16, (22, 22), "cp_text"), 3, 0)
                grid.addWidget(label("Turn the display off by:"), 3, 1)
                grid.addWidget(self.method_combo, 3, 2, 1, 2, Qt.AlignmentFlag.AlignLeft)
            grid.setColumnStretch(4, 1)
        else:
            rows = [(0xE7F4, "Turn off the display:", self.display_combo),
                    (0xE708, "Put the computer to sleep:", self.sleep_combo),
                    (0xE706, "Turn the display off by:", self.method_combo)][:3 if self.has_method else 2]
            for r, (code, text, w) in enumerate(rows):
                grid.addWidget(Glyph(code, 16, (22, 22), "cp_text"), r, 0)
                grid.addWidget(label(text), r, 1)
                grid.addWidget(w, r, 2, Qt.AlignmentFlag.AlignLeft)
            grid.setColumnStretch(3, 1)
        lay.addLayout(grid)
        has_ppd = bool(self.info["plans"].get("offered")) or shutil.which(power.ppd_tool()) is not None
        if self.laptop and has_ppd:
            self._saver_rows(lay, st)
        if self.laptop:
            lay.addSpacing(12)
            self.auto_profile_check = QCheckBox(
                "Auto-switch to 60 Hz & Power saver on battery (restore previous rate & plan on AC)")
            self.auto_profile_check.setChecked(bool(st.get("ac_battery_auto_profile", False)))
            lay.addWidget(self.auto_profile_check)
        if not can_sleep:
            lay.addSpacing(8)
            lay.addWidget(label("This PC cannot sleep (logind CanSuspend = %s)." % power.can("suspend"), "cpdim"))
        lay.addSpacing(18)
        restore = Link("Restore default settings for this plan")
        restore.clicked.connect(self.restore_defaults)
        lay.addWidget(restore)
        lay.addSpacing(18)
        lay.addWidget(label("These times apply to the %s plan (plugged in and on battery). The display is turned "
                            "off and the PC sleeps only after that much time without keyboard or mouse input; Never "
                            "leaves the screen and the PC on." % PLAN_TEXT.get(plan, plan), "cpdim", wrap=True))
        self._save_row(lay, self.save_edit)

    def _source_heads(self, grid):
        """The classic column heads: On battery | Plugged in."""
        for col, (code, text) in ((2, (0xE83F, "On battery")), (3, (0xE83E, "Plugged in"))):
            head = QHBoxLayout()
            head.setSpacing(4)
            head.addWidget(Glyph(code, 16, (22, 22), "cp_text"))
            head.addWidget(label(text))
            head.addStretch(1)
            grid.addLayout(head, 0, col)

    def _source_rows(self, grid, rows, first):
        for r, (code, text, (battery, plugged)) in enumerate(rows, first):
            grid.addWidget(Glyph(code, 16, (22, 22), "cp_text"), r, 0)
            grid.addWidget(label(text), r, 1)
            grid.addWidget(battery, r, 2, Qt.AlignmentFlag.AlignLeft)
            grid.addWidget(plugged, r, 3, Qt.AlignmentFlag.AlignLeft)

    def _saver_rows(self, lay, st):
        """Battery saver: plan Power saver at or below the level, off again when plugged in."""
        lay.addSpacing(22)
        lay.addLayout(group_header("Battery saver"))
        lay.addSpacing(12)
        levels = [(v, "%d%%" % v if v else "Never") for v in SAVER_LEVELS]
        if st["saver_threshold"] not in SAVER_LEVELS:
            levels.append((st["saver_threshold"], "%d%%" % st["saver_threshold"]))
            levels.sort(key=lambda kv: kv[0] or 1000)
        else:
            levels = [kv for kv in levels if kv[0]] + [(0, "Never")]
        self.saver_combo = self._combo(levels, st["saver_threshold"])
        self.saver_combo.setMinimumWidth(150)
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(Glyph(0xE83F, 16, (22, 22), "cp_text"))
        row.addWidget(label("Turn battery saver on automatically at:"))
        row.addWidget(self.saver_combo)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addSpacing(8)
        b = self.info["upower"]["battery"]
        now = ("Battery now: %s%% (%s)." % (("%.0f" % b["percent"]) if b["percent"] is not None else "?", b["state"])
               if b["present"] else "No battery reported by UPower.")
        offered = "power-saver" in (self.info["plans"].get("offered") or [])
        self.saver_text = now + (" Battery saver switches to the Power saver plan while on battery and back to the "
                                 "plan you had when you plug in." if offered else
                                 " Battery saver is not available: power-profiles-daemon offers no Power saver plan.")
        lay.addWidget(label(self.saver_text, "cpdim", wrap=True))
        self.saver_combo.setEnabled(offered)

    def _set_value(self, combo, value):
        if combo is not None:
            combo.setCurrentIndex(max(0, combo.findData(value)))

    def _set(self, combo, key):
        self._set_value(combo, power.KEYS[key].default)

    def restore_defaults(self):
        plan = getattr(self, "editing_plan_name", None) or self.info["plans"].get("active") or "balanced"
        defs = power.PLAN_TIMEOUT_DEFAULTS.get(plan, power.PLAN_TIMEOUT_DEFAULTS["balanced"])
        self._set_value(self.display_combo, defs["display_off"])
        self._set_value(self.sleep_combo, defs["sleep_after"])
        if self.has_method:
            self._set(self.method_combo, "display_method")
        self._set_value(self.display_combo_b, defs["display_off_battery"])
        self._set_value(self.sleep_combo_b, defs["sleep_after_battery"])
        self._set(self.saver_combo, "saver_threshold")
        if self.auto_profile_check is not None:
            self.auto_profile_check.setChecked(bool(power.KEYS["ac_battery_auto_profile"].default))

    def _save_row(self, lay, save):
        lay.addSpacing(24)
        self.result = label("", "cpwarn", wrap=True)
        self.result.hide()
        lay.addWidget(self.result)
        row = QHBoxLayout()
        row.addStretch(1)
        self.save_btn = QPushButton("Save changes")
        self.save_btn.setDefault(True)
        self.cancel_btn = QPushButton("Cancel")
        self.save_btn.clicked.connect(save)
        self.cancel_btn.clicked.connect(lambda: self.navigate("plans"))
        row.addWidget(self.save_btn)
        row.addSpacing(8)
        row.addWidget(self.cancel_btn)
        lay.addLayout(row)

    def _saved(self, ok, text):
        self.last_save = (ok, text)
        if ok:
            self.navigate("plans")
        else:
            self.result.setText(amp("Not saved: " + text))
            self.result.show()

    def save_edit(self):
        plan = getattr(self, "editing_plan_name", None) or self.info["plans"].get("active") or "balanced"
        timeouts = {"display_off": self.display_combo.currentData(),
                    "sleep_after": self.sleep_combo.currentData()}
        other = {}
        if self.has_method:
            other["display_method"] = self.method_combo.currentData()
        if self.laptop:
            timeouts.update(display_off_battery=self.display_combo_b.currentData(),
                            sleep_after_battery=self.sleep_combo_b.currentData())
            if self.saver_combo is not None and self.saver_combo.isEnabled():
                other["saver_threshold"] = self.saver_combo.currentData()
            if self.auto_profile_check is not None:
                other["ac_battery_auto_profile"] = self.auto_profile_check.isChecked()
        if not power.possible("sleep"):          # the disabled sleep combos: leave what is stored
            timeouts.pop("sleep_after", None)
            timeouts.pop("sleep_after_battery", None)
        ok, text = power.send_plan_timeouts(plan, timeouts)
        if not ok:
            self._saved(ok, text)
            return
        if other:
            self._saved(*power.send_settings(other))
        else:
            self._saved(ok, text)

    # page 3: the buttons
    def _buttons(self, lay):
        st = self.info["settings"]
        self._heading(lay, "Define power buttons and turn on password protection",
                      "Choose the power settings that you want for your computer. The changes you make to the "
                      "settings on this page apply to all of your power plans.")
        lay.addLayout(group_header("Power and sleep buttons and lid settings" if self.laptop
                                   else "Power and sleep buttons settings"))
        lay.addSpacing(12)
        items = [(a, ACTION_TEXT[a]) for a in power.ACTIONS if power.possible(a)]
        self.power_combo = self._combo(items, st["button"])
        self.sleepkey_combo = self._combo(items, st["sleep_button"])
        self.power_combo_b = self.sleepkey_combo_b = self.lid_combo = self.lid_combo_b = None
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(14)
        if self.laptop:
            lid_items = [(a, ACTION_TEXT[a]) for a in power.LID_ACTIONS if power.possible(a)]
            self.power_combo_b = self._combo(items, st["button_battery"])
            self.sleepkey_combo_b = self._combo(items, st["sleep_button_battery"])
            self.lid_combo = self._combo(lid_items, st["lid"])
            self.lid_combo_b = self._combo(lid_items, st["lid_battery"])
            for w in (self.power_combo, self.sleepkey_combo, self.power_combo_b, self.sleepkey_combo_b,
                      self.lid_combo, self.lid_combo_b):
                w.setMinimumWidth(170)
            self._source_heads(grid)
            self._source_rows(grid, ((0xE7E8, "When I press the power button:", (self.power_combo_b, self.power_combo)),
                                     (0xE708, "When I press the sleep button:", (self.sleepkey_combo_b, self.sleepkey_combo)),
                                     (0xE7F8, "When I close the lid:", (self.lid_combo_b, self.lid_combo))), 1)
            grid.setColumnStretch(4, 1)
        else:
            for r, (code, text, w) in enumerate(((0xE7E8, "When I press the power button:", self.power_combo),
                                                 (0xE708, "When I press the sleep button:", self.sleepkey_combo))):
                grid.addWidget(Glyph(code, 16, (22, 22), "cp_text"), r, 0)
                grid.addWidget(label(text), r, 1)
                grid.addWidget(w, r, 2, Qt.AlignmentFlag.AlignLeft)
            grid.setColumnStretch(3, 1)
        lay.addLayout(grid)
        self._password_rows(lay, st)
        lay.addSpacing(20)
        lay.addLayout(group_header("Who handles the power button now"))
        lay.addSpacing(10)
        o = self.info["outside"]
        by = o.get("power_key_handled_by")
        if by == power.APP:
            self.handler_text = "Power Options handles the power button (handler pid %s)." % o.get("inhibitor_pid")
            lay.addWidget(label(self.handler_text, "cpok", wrap=True))
        elif by == power.XFPM:
            self.handler_text = ("Xfce Power Manager still handles the power button: these settings take effect "
                                 "after the switch-over (install.py).")
            lay.addWidget(label(self.handler_text, wrap=True))
        elif by:
            self.handler_text = "%s holds the power button." % by
            lay.addWidget(label(amp(self.handler_text), wrap=True))
        else:
            self.handler_text = ("Nothing holds the power button: pressing it now switches the PC off at once "
                                 "(logind's own default).")
            self._info(lay, self.handler_text, warn=True)
        lay.addSpacing(8)
        lay.addWidget(label("\"Ask what to do\" opens the taskbar's Shut Down box. \"Shut down\" gives the "
                            "5-second notice with Cancel first. Holding the power button down for "
                            "several seconds still switches the PC off in the hardware.", "cpdim", wrap=True))
        self._save_row(lay, self.save_buttons)

    def _password_rows(self, lay, st):
        """Password protection on wakeup: the lock screen locks before every sleep (it reads
        wakeup_password from this app's settings file at each sleep)."""
        lay.addSpacing(22)
        lay.addLayout(group_header("Password protection on wakeup"))
        lay.addSpacing(12)
        self.pw_group = QButtonGroup(self)
        self.pw_radios = {}
        for value, text, sub in ((True, "Require a password (recommended)",
                                  "When your computer wakes from sleep, no one can use it without entering the "
                                  "correct password to unlock it."),
                                 (False, "Don't require a password",
                                  "When your computer wakes from sleep, anyone near it can use it: the "
                                  "desktop is not locked.")):
            rb = QRadioButton(text)
            rb.setChecked(bool(st["wakeup_password"]) == value)
            self.pw_group.addButton(rb)
            self.pw_radios[value] = rb
            lay.addWidget(rb)
            note = label(sub, "cpdim", wrap=True)
            note.setContentsMargins(22, 0, 0, 0)
            lay.addWidget(note)
            lay.addSpacing(8)

    def save_buttons(self):
        values = {"button": self.power_combo.currentData(), "sleep_button": self.sleepkey_combo.currentData(),
                  "wakeup_password": self.pw_radios[True].isChecked()}
        if self.laptop:
            values.update(button_battery=self.power_combo_b.currentData(),
                          sleep_button_battery=self.sleepkey_combo_b.currentData(),
                          lid=self.lid_combo.currentData(), lid_battery=self.lid_combo_b.currentData())
        self._saved(*power.send_settings(values))

    # ---- for tests and --status of the window
    def state(self):
        st = {"page": self.page, "title": self.windowTitle(), "crumbs": list(self.crumb_texts),
              "history": list(self.history), "pos": self.pos, "started": list(self.started),
              "theme": MODE[0], "laptop": self.laptop}
        if self.page == "plans":
            st["plans"] = {n: {"checked": r.isChecked(), "enabled": r.isEnabled()} for n, r in self.plan_radios.items()}
            st["cooling"] = self.info.get("cooling")
            st["fan_boost_shown"] = getattr(self, "fan_boost_check", None) is not None
            st["fan_boost_checked"] = bool(self.fan_boost_check.isChecked()) if getattr(self, "fan_boost_check", None) is not None else False
            st["vendor_fan_shown"] = getattr(self, "vendor_fan_combo", None) is not None
        if self.page == "edit":
            st["editing_plan"] = getattr(self, "editing_plan_name", None)
            st["display"] = self.display_combo.currentData()
            st["sleep"] = self.sleep_combo.currentData()
            st["method"] = self.method_combo.currentData() if self.has_method else None
            st["sleep_enabled"] = self.sleep_combo.isEnabled()
            if self.laptop:
                st["display_battery"] = self.display_combo_b.currentData()
                st["sleep_battery"] = self.sleep_combo_b.currentData()
                if self.saver_combo is not None:
                    st["saver"] = self.saver_combo.currentData()
                    st["saver_enabled"] = self.saver_combo.isEnabled()
                    st["saver_text"] = self.saver_text
                if self.auto_profile_check is not None:
                    st["ac_battery_auto_profile"] = self.auto_profile_check.isChecked()
            st["rows"] = [w.text() for w in self.scroll.widget().findChildren(QLabel) if w.text().endswith(":")]
        if self.page == "buttons":
            st["power"] = self.power_combo.currentData()
            st["sleepkey"] = self.sleepkey_combo.currentData()
            st["choices"] = [self.power_combo.itemData(i) for i in range(self.power_combo.count())]
            st["handler_text"] = self.handler_text
            st["wakeup_password"] = self.pw_radios[True].isChecked()
            st["wakeup_choices"] = [rb.text() for rb in self.pw_radios.values()]
            st["rows"] = [w.text() for w in self.scroll.widget().findChildren(QLabel) if w.text().endswith(":")]
            if self.laptop:
                st["power_battery"] = self.power_combo_b.currentData()
                st["sleepkey_battery"] = self.sleepkey_combo_b.currentData()
                st["lid"] = self.lid_combo.currentData()
                st["lid_battery"] = self.lid_combo_b.currentData()
                st["lid_choices"] = [self.lid_combo.itemData(i) for i in range(self.lid_combo.count())]
        return st

    def sizeHint(self):
        return QSize(940, 640)


def make_app(argv=None):
    QApplication.setDesktopFileName(power.APP)
    with widgets.plain_platform_theme():
        app = QApplication(argv or sys.argv[:1])
    app.setApplicationName(power.APP)
    app.setStyle("Fusion")
    app.setFont(QFont(FAMILY))
    return app


def follow_theme(app, win=None):
    from nfua_common.qt import mode

    def restyle(_colours, m):
        app.setStyleSheet(sheet(m))
        for w in app.topLevelWidgets():
            w.update()
    return mode.follow(app, restyle, pin=lambda: power.settings().get("theme", "follow"))


def open_window(page=None, follow=None):
    """The Power Options window, back at its last place and size (nfua_common.qt.winstate.remember:
    ~/.config/nfua/power/windows.json (the old folder while an old handler still runs on it), key
    "main"; the first time centred on the pointer's screen)."""
    from nfua_common.qt import winstate as qws
    win = PowerOptions(page or "plans", follow=follow)
    hint = win.sizeHint()
    place = os.path.relpath(power.folder("config"), config.config_home())     # as config.path takes it
    win.saver = qws.remember(win, place, "main", default=(hint.width(), hint.height()))
    return win


def main(page=None):
    for s in (UI_SOCK, OLD_UI_SOCK):
        r = instance.ask(s, "PAGE %s" % (page or "")) if s and os.path.exists(s) else None
        if r:
            return 0
    lock = instance.lock(UI_APP)
    if lock is None:
        r = instance.hand_over(UI_SOCK, "PAGE %s" % (page or ""), wait=8)
        return 0 if r else 1
    app = make_app()
    f = follow_theme(app)
    win = open_window(page, f)

    def command(line, pid):
        verb, _, arg = line.partition(" ")
        if verb == "PAGE":
            if arg.strip():
                win.navigate(arg.strip())
            widgets.raise_window(win)
            return "OK"
        if verb == "STATE":
            return json.dumps(win.state())
        if verb == "QUIT":
            return "OK", app.quit
        return None
    from nfua_common.qt.instance import QtLineServer
    server = QtLineServer(UI_SOCK, command, parent=app)
    server.listen()
    win.show()
    rc = app.exec()
    from nfua_common.qt import leave
    leave.leave(rc)
