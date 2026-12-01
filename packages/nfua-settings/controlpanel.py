"""Classic Control Panel: "All Control Panel Items" (Large icons / Small icons) and the
Control Panel home (Category), System Tools, and search across items and their tasks.

    nfua-settings --control [home|all|tools|CATEGORY]     (also --page control / control-panel / …)

What is shown and what each entry starts lives in cpitems.py (no Qt); only entries with a working
target are drawn. Each entry starts its own command (a Settings page, a classic window of Settings,
or another app by its own command); this window changes nothing itself.

Look: light = classic light Control Panel (white content, green names, the blue heading and its rule, measured from
notes/briefs/control-panel-reference-2026-11-16.png); dark = the house's classic dark. The window
follows the shell's app mode live, or a look pinned with View > Theme (library 0.1.20's pin).
No timer runs: type-ahead compares times, nothing polls. The process ends with the window.
"""
import os
import sys
import time

from PyQt6.QtCore import QEvent, QPoint, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QAction, QActionGroup, QColor, QFont, QIcon, QKeySequence, QPainter, QPixmap
from PyQt6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QMenuBar,
                             QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

import controls
import cpitems
import look
import store
import wire
from look import K
from nfua_common import cli, instance, scale, winstate
from nfua_common.qt import leave, widgets
from nfua_common.qt import winstate as qws
from nfua_common.qt.instance import QtLineServer

HERE = os.path.dirname(os.path.realpath(__file__))
OUR_ICONS = os.path.join(HERE, "assets", "cpicons")      # the user's Control Panel sets (CC0, NFUA art): every picture
VIEWS = ("category", "large", "small")
VIEW_NAMES = {"category": "Category", "large": "Large icons", "small": "Small icons"}
THEMES = (("follow", "Follow the shell"), ("dark", "Dark"), ("light", "Light"))
LARGE = (226, 45)             # a cell of Large icons: the reference (taken at 150 %) measured, / 1.5
SMALL = (226, 24)
LEFT = 14                     # left edge of the content, as the reference / 1.5
TYPE_AHEAD = 1.0              # seconds between letters that still extend the typed name

STYLE = """
QWidget#cproot, QWidget#cpbody, QScrollArea#cpscroll, QWidget#cpgrid { background:%(cp_bg)s; border:none; }
QWidget#cpbar { background:%(cp_bar)s; }
QMenuBar { background:%(cp_menu)s; color:%(text)s; border-bottom:1px solid %(cp_menu_line)s; font-size:12px;
    font-family:'%(font_ui)s'; padding:0 2px; }
QMenuBar::item { background:transparent; padding:3px 7px; }
QMenuBar::item:selected { background:%(cp_menu_hover)s; }
QMenu { background:%(list)s; color:%(text)s; border:1px solid %(menu_border)s; font-size:12px; font-family:'%(font_ui)s'; padding:2px; }
QMenu::item { padding:4px 26px 4px 26px; }
QMenu::item:selected { background:%(cp_menu_hover)s; }
QMenu::item:disabled { color:%(text_disabled)s; }
QMenu::separator { height:1px; background:%(menu_separator)s; margin:3px 6px; }
QFrame#cpaddress, QLineEdit#cpsearch, QLineEdit#cpedit { background:%(cp_field)s; border:1px solid %(cp_field_border)s;
    color:%(cp_bar_text)s; font-size:12px; font-family:'%(font_ui)s'; }
QFrame#cpaddress:hover, QLineEdit#cpsearch:hover { border-color:%(cp_field_hover)s; }
QLineEdit#cpsearch { padding:0 26px 0 8px; selection-background-color:%(accent)s; }
QLineEdit#cpsearch:focus { border-color:%(accent)s; }
QLineEdit#cpedit { border:none; padding:0 2px; selection-background-color:%(accent)s; }
QFrame#cpaddress[editing="true"] { border-color:%(accent)s; }
QLabel#cpcrumb { color:%(cp_bar_text)s; font-size:12px; font-family:'%(font_ui)s'; padding:0 3px; }
QLabel#cpcrumb:hover { background:%(cp_menu_hover)s; }
QLabel#cpheading { color:%(cp_heading)s; font-size:15px; font-family:'%(font_ui)s'; }
QLabel#cpviewby { color:%(cp_dim)s; font-size:12px; font-family:'%(font_ui)s'; }
QLabel#cpviewlink { color:%(cp_link)s; font-size:12px; font-family:'%(font_ui)s'; }
QLabel#cpname { color:%(cp_name)s; font-size:14px; font-family:'%(font_ui)s'; background:transparent; }
QLabel#cpsmall { color:%(cp_name)s; font-size:12px; font-family:'%(font_ui)s'; background:transparent; }
QLabel#cpcat { color:%(cp_name)s; font-size:15px; font-family:'%(font_ui)s'; background:transparent; }
QLabel#cptask { color:%(cp_link)s; font-size:12px; font-family:'%(font_ui)s'; background:transparent; }
QLabel#cpnote { color:%(cp_dim)s; font-size:12px; font-family:'%(font_ui)s'; background:transparent; }
QScrollBar:vertical { background:%(scroll_track)s; width:17px; margin:0; }
QScrollBar::handle:vertical { background:%(scroll_handle)s; min-height:24px; margin:0 1px; }
QScrollBar::handle:hover { background:%(scroll_handle_hover)s; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QScrollBar::add-page, QScrollBar::sub-page { background:%(scroll_track)s; }
QToolTip { background:%(bar)s; color:%(text)s; border:1px solid %(tooltip_border)s; padding:2px 4px; }
"""


# ------------------------------------------------------------------ icons
_pix = {}


def icon_pixmap(name, px, dpr):
    """The item picture `name` at px logical pixels for this screen (cpicons/<name>-<size>.png:
    the exact device size when there is one, else the nearest larger scaled smoothly)."""
    key = (name, px, dpr)
    if key in _pix:
        return _pix[key]
    want = int(round(px * dpr))
    folder = OUR_ICONS
    sizes = sorted(int(f.rsplit("-", 1)[1][:-4]) for f in os.listdir(folder)
                   if f.startswith(name + "-") and f.endswith(".png") and f.rsplit("-", 1)[1][:-4].isdigit())
    pm = QPixmap()
    if sizes:
        size = next((s for s in sizes if s >= want), sizes[-1])
        pm = QPixmap(os.path.join(folder, "%s-%d.png" % (name, size)))
        if size != want:
            pm = pm.scaled(want, want, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        pm.setDevicePixelRatio(dpr)
    _pix[key] = pm
    return pm


def control_icon():
    """The Control Panel's own icon (the user's cp-control-panel), every carried size (Qt picks the exact one)."""
    import appicon
    return appicon.icon_from_files([os.path.join(OUR_ICONS, "control-%d.png" % z) for z in control_sizes()])


def control_sizes():
    """The carried sizes of the Control Panel's own picture (assets/cpicons/control-<n>.png)."""
    return sorted(int(f[8:-4]) for f in os.listdir(OUR_ICONS)
                  if f.startswith("control-") and f.endswith(".png") and f[8:-4].isdigit())


def item_pixmap(icon, px, dpr):
    """An item's picture: "launcher:<name>" = that app's own icon, else the Control Panel picture."""
    if icon.startswith("launcher:"):
        return launcher_pixmap(icon[len("launcher:"):], px, dpr)
    return icon_pixmap(icon, px, dpr)


def launcher_pixmap(launcher, px, dpr):
    """A System Tools entry's own app icon (its launcher's Icon=), else the System Tools picture."""
    icon = cpitems.desktop_icon(launcher) if launcher else None
    if icon:
        want = max(1, int(round(px * dpr)))
        qi = QIcon(icon) if os.path.isabs(icon) else QIcon.fromTheme(icon)
        if not qi.isNull():
            pm = qi.pixmap(QSize(want, want))
            if not pm.isNull():
                if pm.width() != want or pm.height() != want:
                    pm = pm.scaled(want, want, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
                pm.setDevicePixelRatio(dpr)
                return pm
    return icon_pixmap("system" if launcher is None else "tools", px, dpr)


def start(cmd):
    """Start a program with the session's environment (not this window's). True when started."""
    import subprocess
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, env=scale.child_env())
        return True
    except OSError:
        return False


# ------------------------------------------------------------------ small parts
class Link(QLabel):
    """A Control Panel link: its colour from the style sheet, underlined under the pointer."""
    clicked = pyqtSignal()

    def __init__(self, text, name):
        super().__init__(text)
        self.setObjectName(name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setWordWrap(True)

    def enterEvent(self, e):
        f = self.font()
        f.setUnderline(True)
        self.setFont(f)

    def leaveEvent(self, e):
        f = self.font()
        f.setUnderline(False)
        self.setFont(f)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()


class GlyphButton(QWidget):
    """A toolbar sign (back, forward, recent places, up, refresh, the address chevrons)."""
    clicked = pyqtSignal()

    def __init__(self, code, px, box, tip=""):
        super().__init__()
        self.setFixedSize(*box)
        self.glyph = controls.Glyph(code, px, "cp_glyph", box, self)
        self.setToolTip(tip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def changeEvent(self, e):
        if e.type() == QEvent.Type.EnabledChange:
            self.glyph.colour = "cp_glyph" if self.isEnabled() else "cp_glyph_off"
            self.glyph.update()
        super().changeEvent(e)

    def mouseReleaseEvent(self, e):
        if self.isEnabled() and e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()


class Cell(QWidget):
    """One entry of Large icons, Small icons or System Tools: picture + name (wraps to two lines)."""
    activated = pyqtSignal()

    def __init__(self, entry, pic, size, small):
        super().__init__()
        self.entry, self.pic, self.small = entry, pic, small
        self.selected = False
        w, h = size
        self.setFixedSize(w, h)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(entry["tip"])
        px = 16 if small else 32
        self.name = QLabel(entry["title"], self)
        self.name.setObjectName("cpsmall" if small else "cpname")
        self.name.setWordWrap(not small)
        x = 4 + px + (6 if small else 10)
        self.name.setGeometry(x, 0, w - x - 10, h)
        self.name.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        self.name.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.px = px
        self.setAccessibleName(entry["title"])

    def set_selected(self, on):
        if on != self.selected:
            self.selected = on
            self.update()

    def enterEvent(self, e):
        f = self.name.font()
        f.setUnderline(True)
        self.name.setFont(f)

    def leaveEvent(self, e):
        f = self.name.font()
        f.setUnderline(False)
        self.name.setFont(f)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.activated.emit()

    def paintEvent(self, _):
        p = QPainter(self)
        if self.selected:
            r = self.rect().adjusted(0, 2, -6, -2)
            p.fillRect(r, QColor(K["cp_sel"]))
            p.setPen(QColor(K["cp_sel_border"]))
            p.drawRect(r.adjusted(0, 0, -1, -1))
        pm = self.pic(self.px, self.devicePixelRatioF())
        if pm is not None and not pm.isNull():
            p.drawPixmap(QPoint(4 if not self.small else 4, (self.height() - self.px) // 2), pm)


class Grid(QWidget):
    """Cells in as many columns as fit (reflowing with the width); arrows, Enter and
    type-ahead move and open."""
    opened = pyqtSignal(int)

    def __init__(self, cells, size):
        super().__init__()
        self.setObjectName("cpgrid")
        self.cells, self.size_ = cells, size
        self.sel = -1
        self.typed, self.typed_at = "", 0.0
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        for i, c in enumerate(cells):
            c.setParent(self)
            c.activated.connect(lambda i=i: self._click(i))
        self.cols = 1

    def arrange(self, width):
        w, h = self.size_
        self.cols = max(1, min(len(self.cells) or 1, (width - LEFT) // w))
        for i, c in enumerate(self.cells):
            r, k = divmod(i, self.cols)
            c.move(LEFT + k * w, r * h)
        rows = (len(self.cells) + self.cols - 1) // self.cols
        self.setFixedHeight(rows * h + 10)

    def resizeEvent(self, e):
        self.arrange(self.width())

    def select(self, i):
        if not self.cells:
            return
        i = max(0, min(len(self.cells) - 1, i))
        for k, c in enumerate(self.cells):
            c.set_selected(k == i)
        self.sel = i
        scroll = self.parent()
        while scroll is not None and not isinstance(scroll, QScrollArea):
            scroll = scroll.parent()
        if scroll is not None:
            scroll.ensureWidgetVisible(self.cells[i], 0, 20)

    def _click(self, i):
        self.select(i)
        self.opened.emit(i)

    def focusInEvent(self, e):
        if self.sel < 0 and self.cells:
            self.select(0)
        super().focusInEvent(e)

    def keyPressEvent(self, e):
        k, n = e.key(), len(self.cells)
        if not n:
            return super().keyPressEvent(e)
        cur = max(self.sel, 0)
        moves = {Qt.Key.Key_Right: 1, Qt.Key.Key_Left: -1, Qt.Key.Key_Down: self.cols, Qt.Key.Key_Up: -self.cols}
        if k in moves and not e.modifiers() & Qt.KeyboardModifier.AltModifier:
            self.select(cur + moves[k] if self.sel >= 0 else 0)
        elif k == Qt.Key.Key_Home:
            self.select(0)
        elif k == Qt.Key.Key_End:
            self.select(n - 1)
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.sel >= 0:
            self.opened.emit(self.sel)
        elif e.text() and e.text().isprintable() and not e.modifiers() & (Qt.KeyboardModifier.ControlModifier |
                                                                           Qt.KeyboardModifier.AltModifier):
            now = time.monotonic()
            self.typed = (self.typed if now - self.typed_at < TYPE_AHEAD else "") + e.text().lower()
            self.typed_at = now
            names = [c.entry["title"].lower() for c in self.cells]
            order = list(range(cur + (0 if len(self.typed) > 1 else 1), n)) + list(range(0, n))
            hit = next((i for i in order if names[i].startswith(self.typed)), None)
            if hit is None and len(self.typed) > 1:          # "mm": repeat the first letter = next one
                ch = self.typed[0]
                hit = next((i for i in list(range(cur + 1, n)) + list(range(0, n)) if names[i].startswith(ch)), None)
            if hit is not None:
                self.select(hit)
        else:
            super().keyPressEvent(e)


# ------------------------------------------------------------------ the address bar
class Address(QFrame):
    """The breadcrumb: icon, "Control Panel ▸ All Control Panel Items", each crumb clickable and each ▸
    a list of the places under it; a click on the empty part (or Alt+D) lets you type a place or a name."""
    go = pyqtSignal(str)              # a place ("home", "all", "tools", "cat:ID")
    typed = pyqtSignal(str)           # text typed into it

    def __init__(self):
        super().__init__()
        self.setObjectName("cpaddress")
        self.setFixedHeight(24)
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(4, 0, 2, 0)
        self.lay.setSpacing(0)
        self.edit = QLineEdit(self)
        self.edit.setObjectName("cpedit")
        self.edit.setAutoFillBackground(True)      # opaque: nothing of the crumbs shows through
        self.edit.hide()
        self.editing = False
        self.edit.returnPressed.connect(self._typed)
        self.edit.installEventFilter(self)
        self.parts = []
        self.path = []

    def show_path(self, path):
        """path = [(text, place)] from the root."""
        self.path = path
        for w in self.parts:
            w.deleteLater()
        self.parts = []
        while self.lay.count():
            self.lay.takeAt(0)
        pic = QLabel()
        pic.setPixmap(icon_pixmap("control", 16, self.devicePixelRatioF() or 1.0))
        pic.setFixedSize(20, 16)
        self.lay.addWidget(pic)
        self.parts.append(pic)
        for i, (text, place) in enumerate(path):
            chev = GlyphButton(0xE76C, 8, (18, 22), "Places in %s" % (path[i - 1][0] if i else "Control Panel"))
            chev.clicked.connect(lambda i=i, chev=chev: self._siblings(i, chev))
            self.lay.addWidget(chev)
            crumb = Link(text, "cpcrumb")
            crumb.setWordWrap(False)
            crumb.clicked.connect(lambda place=place: self.go.emit(place))
            self.lay.addWidget(crumb)
            self.parts += [chev, crumb]
            if self.editing:                      # a new path during an edit: the crumbs wait hidden
                chev.hide()
                crumb.hide()
        self.lay.addStretch(1)
        if self.editing:
            self._place_edit()

    def _siblings(self, i, anchor):
        """The ▸ before crumb i lists the places of its level (crumb menus)."""
        menu = QMenu(self)
        if i == 0:
            places = [("Control Panel", "home")]
        else:
            places = [("All Control Panel Items", "all")] + [(c[1], "cat:" + c[0]) for c in cpitems.shown_categories()]
        cur = self.path[i][1] if i < len(self.path) else None
        for text, place in places:
            a = menu.addAction(controls.amp(text))
            f = a.font()
            f.setBold(place == cur)
            a.setFont(f)
            a.triggered.connect(lambda _c=False, place=place: self.go.emit(place))
        menu.popup(anchor.mapToGlobal(QPoint(0, anchor.height())))
        self._menu = menu

    def _place_edit(self):
        """The field covers the bar right of the small Control Panel icon."""
        left = self.parts[0].geometry().right() + 3 if self.parts else 1
        self.edit.setGeometry(QRect(left, 1, max(10, self.width() - left - 1), self.height() - 2))
        self.edit.raise_()

    def _set_editing(self, on):
        self.editing = on
        for w in self.parts[1:]:                  # chevrons and crumbs; the icon stays
            w.setVisible(not on)
        self.setProperty("editing", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def start_edit(self):
        self.edit.setText("\\".join(t for t, _p in self.path) or "Control Panel")
        self._set_editing(True)
        self._place_edit()
        self.edit.show()
        self.edit.setFocus()
        self.edit.selectAll()

    def stop_edit(self):
        if not self.editing:
            return
        self.edit.hide()
        self._set_editing(False)

    def _typed(self):
        text = self.edit.text().strip()
        self.stop_edit()
        if text:
            self.typed.emit(text)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.start_edit()

    def resizeEvent(self, e):
        if self.editing:
            self._place_edit()
        super().resizeEvent(e)

    def eventFilter(self, obj, e):
        if obj is self.edit:
            if e.type() == QEvent.Type.KeyPress and e.key() == Qt.Key.Key_Escape:
                self.stop_edit()
                return True
            if e.type() == QEvent.Type.FocusOut:
                self.stop_edit()
        return False


# ------------------------------------------------------------------ the window
class ControlPanel(QWidget):
    opened = pyqtSignal(list)         # a command was started (tests listen)

    def __init__(self, where="all", follow=None):
        super().__init__()
        self.setObjectName("cproot")
        self.setWindowTitle("All Control Panel Items")
        self.setWindowIcon(control_icon())
        look.styled(self, STYLE)
        self.setMinimumSize(560, 360)
        self.follow = follow
        self.started = []
        self.items, self.tools, self.cats = [], [], []
        self.view = store.own_get("controlpanel_view", "large")
        if self.view not in VIEWS:
            self.view = "large"
        self.history, self.pos = [], -1
        self.where = None
        self.grid = None
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._bar())
        root.addWidget(self._menus())
        self.scroll = QScrollArea()
        self.scroll.setObjectName("cpscroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        root.addWidget(self.scroll, 1)
        self.refresh(navigate=False)
        self.navigate(self._place(where) or ("home" if self.view == "category" else "all"))
        self._restore_geometry()

    # ---- toolbar: arrows, address, search
    def _bar(self):
        bar = QWidget()
        bar.setObjectName("cpbar")
        bar.setFixedHeight(38)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(8, 6, 10, 6)
        lay.setSpacing(0)
        self.back = GlyphButton(0xE72B, 14, (26, 26), "Back (Alt+Left)")
        self.fwd = GlyphButton(0xE72A, 14, (26, 26), "Forward (Alt+Right)")
        self.recent = GlyphButton(0xE70D, 8, (16, 26), "Recent locations")
        self.up = GlyphButton(0xE74A, 14, (26, 26), "Up (Backspace)")
        self.back.clicked.connect(self.go_back)
        self.fwd.clicked.connect(self.go_forward)
        self.recent.clicked.connect(lambda: self._recent_menu(self.recent))
        self.up.clicked.connect(self.go_up)
        for b in (self.back, self.fwd, self.recent, self.up):
            lay.addWidget(b)
        lay.addSpacing(6)
        self.address = Address()
        self.address.go.connect(self.navigate)
        self.address.typed.connect(self.open_typed)
        lay.addWidget(self.address, 1)
        self.reload_btn = GlyphButton(0xE72C, 11, (26, 24), "Refresh (F5)")
        self.reload_btn.clicked.connect(lambda: self.refresh())
        lay.addWidget(self.reload_btn)
        lay.addSpacing(8)
        self.search = QLineEdit()
        self.search.setObjectName("cpsearch")
        self.search.setPlaceholderText("Search Control Panel")
        self.search.setFixedSize(236, 24)
        self.search.textChanged.connect(self._searched)
        mag = controls.Glyph(0xE721, 11, "cp_dim", (22, 22))
        mag.setParent(self.search)
        mag.move(236 - 23, 1)
        lay.addWidget(self.search)
        return bar

    def _menus(self):
        mb = QMenuBar()
        mb.setNativeMenuBar(False)
        f = mb.addMenu("File")
        a = f.addAction("&Close")
        a.triggered.connect(self.close)
        e = mb.addMenu("Edit")
        a = e.addAction("&Copy address")
        a.triggered.connect(lambda: QApplication.clipboard().setText("\\".join(t for t, _p in self.address.path)))
        v = mb.addMenu("View")
        self.view_actions = {}
        grp = QActionGroup(self)
        for key in VIEWS:
            a = QAction(VIEW_NAMES[key], self, checkable=True)
            a.setChecked(key == self.view)
            a.triggered.connect(lambda _c=False, key=key: self.set_view(key))
            grp.addAction(a)
            v.addAction(a)
            self.view_actions[key] = a
        v.addSeparator()
        t = v.addMenu("&Theme")
        self.theme_actions = {}
        tg = QActionGroup(self)
        cur = store.own_get("controlpanel_theme", "follow")
        for key, text in THEMES:
            a = QAction(text, self, checkable=True)
            a.setChecked(key == (cur if cur in ("dark", "light") else "follow"))
            a.triggered.connect(lambda _c=False, key=key: self.set_theme(key))
            tg.addAction(a)
            t.addAction(a)
            self.theme_actions[key] = a
        v.addSeparator()
        a = v.addAction("&Refresh")
        a.setShortcut(QKeySequence("F5"))
        a.triggered.connect(lambda: self.refresh())
        tools = mb.addMenu("Tools")
        a = tools.addAction("&Folder options…")
        ex = cpitems.item("explorer")
        cmd = cpitems.resolve(ex[4]) if ex else None
        a.setEnabled(cmd is not None)
        a.triggered.connect(lambda: cmd and self.run(cmd))
        self.menubar = mb
        return mb

    # ---- what is shown
    def refresh(self, navigate=True):
        """Look at the targets again (a program installed or removed meanwhile) and redraw."""
        self.items = cpitems.shown_items()
        self.tools = cpitems.shown_tools()
        self.cats = cpitems.shown_categories(self.items)
        if navigate and self.where:
            self._draw(self.where)

    def _place(self, where):
        """A place name from outside (home, all, tools, a category id, cat:ID), or None."""
        w = (where or "").strip().lower()
        if w in ("", "all", "control", "control-panel", "all-control-panel-items", "control.exe"):
            return "all" if w else None
        if w in ("home", "category"):
            return "home"
        if w in ("tools", "admintools", "windows-tools"):
            return "tools"
        cid = w[4:] if w.startswith("cat:") else w
        if any(c[0] == cid for c in cpitems.CATEGORIES):
            return "cat:" + cid
        return None

    def crumbs(self, where):
        root = [("Control Panel", "home")]
        if where == "home":
            return root
        if where == "all":
            return root + [("All Control Panel Items", "all")]
        if where == "tools":
            return root + [("All Control Panel Items", "all"), ("System Tools", "tools")]
        if where.startswith("cat:"):
            c = next((c for c in cpitems.CATEGORIES if c[0] == where[4:]), None)
            return root + [(c[1] if c else where[4:], where)]
        return root

    def title_for(self, where):
        return {"home": "Control Panel", "all": "All Control Panel Items", "tools": "System Tools"}.get(
            where, self.crumbs(where)[-1][0])

    def navigate(self, where, remember=True):
        if self.search.text():
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
        if remember and where != (self.history[self.pos] if 0 <= self.pos < len(self.history) else None):
            del self.history[self.pos + 1:]
            self.history.append(where)
            del self.history[:-50]
            self.pos = len(self.history) - 1
        self._draw(where)

    def _draw(self, where):
        self.where = where
        self.setWindowTitle(self.title_for(where))
        self.address.show_path(self.crumbs(where))
        self.back.setEnabled(self.pos > 0)
        self.fwd.setEnabled(self.pos < len(self.history) - 1)
        self.up.setEnabled(where != "home")
        if where == "all":
            view = "small" if self.view == "small" else "large"
            body = self._icons(self._entries(), view)
        elif where == "tools":
            body = self._icons(self._tool_entries(), "large", heading="System Tools", viewby=False)
        elif where.startswith("cat:"):
            cid = where[4:]
            body = self._results([(it, it[5]) for it in self.items if it[3] == cid],
                                 heading=self.crumbs(where)[-1][0])
        else:
            body = self._home()
        self.scroll.setWidget(body)
        for key, a in self.view_actions.items():
            a.setChecked(key == ("category" if where == "home" else self.view if self.view != "category" else "large"))

    def _entries(self):
        out = []
        for it in self.items:
            e = {"id": it[0], "title": it[1], "cmd": it[4], "tip": (it[5][0][0] if it[5] else it[1])}
            if it[2].startswith("launcher:"):           # an app's own icon (its menu entry), not a Control Panel picture
                e["launcher"] = it[2][len("launcher:"):]
            else:
                e["icon"] = it[2]
            out.append(e)
        return out

    def _tool_entries(self):
        return [{"id": t[0], "title": t[1], "cmd": t[3], "launcher": t[2], "tip": t[1]} for t in self.tools]

    # ---- the parts of a page
    def _page(self, heading, viewby=True):
        page = QWidget()
        page.setObjectName("cpbody")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 16)
        lay.setSpacing(0)
        row = QHBoxLayout()
        row.setContentsMargins(LEFT, 15, 70, 0)
        h = QLabel(heading)
        h.setObjectName("cpheading")
        row.addWidget(h)
        row.addStretch(1)
        if viewby:
            lab = QLabel("View by:")
            lab.setObjectName("cpviewby")
            row.addWidget(lab)
            row.addSpacing(12)
            self.viewby = Link(VIEW_NAMES["category" if self.where == "home" else
                                          ("small" if self.view == "small" else "large")] + "  ▾", "cpviewlink")
            self.viewby.setWordWrap(False)
            self.viewby.clicked.connect(self._viewby_menu)
            row.addWidget(self.viewby)
        lay.addLayout(row)
        lay.addSpacing(17)
        lay.addWidget(Rule())
        lay.addSpacing(20)
        return page, lay

    def _icons(self, entries, view, heading="Adjust your computer's settings", viewby=True):
        page, lay = self._page(heading, viewby)
        small = view == "small"
        dpr = self.devicePixelRatioF() or 1.0
        cells = []
        for en in entries:
            if "launcher" in en:
                pic = (lambda px, d, l=en["launcher"]: launcher_pixmap(l, px, d))
            else:
                pic = (lambda px, d, n=en["icon"]: icon_pixmap(n, px, d))
            cells.append(Cell(en, pic, SMALL if small else LARGE, small))
        self.grid = Grid(cells, SMALL if small else LARGE)
        self.grid.opened.connect(lambda i, entries=entries: self.open_entry(entries[i]))
        lay.addWidget(self.grid)
        if not entries:
            lay.addWidget(self._note("Nothing here has a working program on this system."))
        lay.addStretch(1)
        self._dpr = dpr
        return page

    def _note(self, text):
        n = QLabel(text)
        n.setObjectName("cpnote")
        n.setContentsMargins(LEFT, 0, LEFT, 0)
        n.setWordWrap(True)
        return n

    def _home(self):
        """Control Panel home, View by: Category: two columns of categories with their links."""
        self.grid = None
        page, lay = self._page("Adjust your computer's settings")
        cols = QHBoxLayout()
        cols.setContentsMargins(LEFT, 0, LEFT, 0)
        cols.setSpacing(30)
        halves = [QVBoxLayout(), QVBoxLayout()]
        for i, (cid, title, icon, links) in enumerate(self.cats):
            block = QHBoxLayout()
            block.setSpacing(14)
            pic = QLabel()
            pic.setPixmap(icon_pixmap(icon, 48, self.devicePixelRatioF() or 1.0))
            pic.setFixedSize(52, 52)
            pic.setAlignment(Qt.AlignmentFlag.AlignTop)
            block.addWidget(pic, 0, Qt.AlignmentFlag.AlignTop)
            col = QVBoxLayout()
            col.setSpacing(3)
            head = Link(title, "cpcat")
            head.setWordWrap(False)
            head.clicked.connect(lambda cid=cid: self.navigate("cat:" + cid))
            col.addWidget(head)
            for text, iid, cmd in links:
                ln = Link(text, "cptask")
                ln.setWordWrap(False)
                ln.clicked.connect(lambda cmd=cmd: self.run(cmd))
                col.addWidget(ln)
            col.addStretch(1)
            block.addLayout(col, 1)
            halves[0 if i < (len(self.cats) + 1) // 2 else 1].addLayout(block)
            halves[0 if i < (len(self.cats) + 1) // 2 else 1].addSpacing(22)
        for h in halves:
            h.addStretch(1)
            cols.addLayout(h, 1)
        lay.addLayout(cols)
        lay.addStretch(1)
        return page

    def _results(self, found, heading):
        """Items with their tasks: a category page, or the search results."""
        self.grid = None
        page, lay = self._page(heading, viewby=False)
        self.result_links = []
        for it, tasks in found:
            block = QHBoxLayout()
            block.setContentsMargins(LEFT, 0, LEFT, 0)
            block.setSpacing(14)
            pic = QLabel()
            pic.setPixmap(item_pixmap(it[2], 32, self.devicePixelRatioF() or 1.0))
            pic.setFixedSize(36, 36)
            block.addWidget(pic, 0, Qt.AlignmentFlag.AlignTop)
            col = QVBoxLayout()
            col.setSpacing(3)
            head = Link(it[1], "cpname")
            head.setWordWrap(False)
            head.clicked.connect(lambda it=it: self.open_entry({"id": it[0], "cmd": it[4], "title": it[1]}))
            col.addWidget(head)
            self.result_links.append((it[1], head))
            for text, cmd in tasks:
                ln = Link(text, "cptask")
                ln.clicked.connect(lambda cmd=cmd: self.run(cmd))
                col.addWidget(ln)
                self.result_links.append((text, ln))
            block.addLayout(col, 1)
            lay.addLayout(block)
            lay.addSpacing(18)
        if not found:
            lay.addWidget(self._note("No items match your search."))
        lay.addStretch(1)
        return page

    # ---- actions
    def run(self, cmd):
        """Start a command (or go to a place inside this window)."""
        if cmd and cmd[0] == "view":
            self.navigate(cmd[1])
            return True
        self.started.append(list(cmd))
        self.opened.emit(list(cmd))
        return start(cmd)

    def open_entry(self, entry):
        return self.run(entry["cmd"])

    def open_typed(self, text):
        """Typed into the address: a place (Control Panel\\All Control Panel Items …), or an item's name."""
        t = text.replace("/", "\\").strip("\\ ").lower()
        last = t.split("\\")[-1].strip()
        for title, place in (("control panel", "home"), ("all control panel items", "all"), ("windows tools", "tools")):
            if last == title:
                return self.navigate(place)
        for c in cpitems.CATEGORIES:
            if last == c[1].lower():
                return self.navigate("cat:" + c[0])
        place = self._place(last)
        if place:
            return self.navigate(place)
        it = next((it for it in self.items if last in (it[0], it[1].lower()) or last in it[7]), None)
        if it is not None:
            return self.run(it[4])
        self.search.setText(text)

    def set_view(self, key):
        if key not in VIEWS:
            return
        if key != "category":
            self.view = key
        try:
            store.own_set("controlpanel_view", key)
        except OSError:
            pass
        if key == "category":
            self.navigate("home")
        else:
            self.navigate("all") if self.where != "all" else self._draw("all")

    def set_theme(self, key):
        try:
            store.own_set("controlpanel_theme", key)
        except OSError:
            pass
        for k, a in self.theme_actions.items():
            a.setChecked(k == key)
        if self.follow is not None:
            self.follow.set_pin(key)

    def _viewby_menu(self):
        menu = QMenu(self)
        cur = "category" if self.where == "home" else ("small" if self.view == "small" else "large")
        for key in VIEWS:
            a = menu.addAction(VIEW_NAMES[key])
            a.setCheckable(True)
            a.setChecked(key == cur)
            a.triggered.connect(lambda _c=False, key=key: self.set_view(key))
        menu.popup(self.viewby.mapToGlobal(QPoint(0, self.viewby.height())))
        self._menu = menu

    def _recent_menu(self, anchor):
        menu = QMenu(self)
        for i in range(len(self.history) - 1, -1, -1):
            a = menu.addAction(controls.amp(self.title_for(self.history[i])))
            f = a.font()
            f.setBold(i == self.pos)
            a.setFont(f)
            a.triggered.connect(lambda _c=False, i=i: self._jump(i))
        menu.popup(anchor.mapToGlobal(QPoint(0, anchor.height())))
        self._menu = menu

    def _jump(self, i):
        if 0 <= i < len(self.history):
            self.pos = i
            self._draw(self.history[i])

    def go_back(self):
        if self.search.text():
            self.search.clear()
            return
        if self.pos > 0:
            self._jump(self.pos - 1)

    def go_forward(self):
        if self.pos < len(self.history) - 1:
            self._jump(self.pos + 1)

    def go_up(self):
        crumbs = self.crumbs(self.where or "home")
        if len(crumbs) > 1:
            self.navigate(crumbs[-2][1])

    def _searched(self, text):
        if not text.strip():
            if self.where:
                self._draw(self.where)
            return
        found = cpitems.find(text, self.items)
        self.scroll.setWidget(self._results(found, "Search results"))
        self.setWindowTitle("%s - Search results" % text.strip())

    def keyPressEvent(self, e):
        k, mods = e.key(), e.modifiers()
        alt, ctrl = mods & Qt.KeyboardModifier.AltModifier, mods & Qt.KeyboardModifier.ControlModifier
        if alt and k == Qt.Key.Key_Left:
            self.go_back()
        elif alt and k == Qt.Key.Key_Right:
            self.go_forward()
        elif alt and k == Qt.Key.Key_Up:
            self.go_up()
        elif alt and k == Qt.Key.Key_D:
            self.address.start_edit()
        elif k == Qt.Key.Key_Backspace and not isinstance(QApplication.focusWidget(), QLineEdit):
            self.go_up()
        elif (ctrl and k in (Qt.Key.Key_F, Qt.Key.Key_E)) or k == Qt.Key.Key_F3:
            self.search.setFocus()
            self.search.selectAll()
        elif k == Qt.Key.Key_F5:
            self.refresh()
        elif k == Qt.Key.Key_Escape and self.search.hasFocus() and self.search.text():
            self.search.clear()
        else:
            super().keyPressEvent(e)

    # ---- window place (own keys in the Settings file)
    def _restore_geometry(self):
        self.track = qws.NormalTracker(self)
        g = store.own_get("controlpanel_geometry")
        if winstate.parse(g):
            qws.restore(self, g, maximize=False)
        else:
            self.resize(self.sizeHint())
        self._was_max = bool(store.own_get("controlpanel_maximized", False))

    def show_first(self):
        if self._was_max:
            self.showMaximized()
        else:
            self.show()
        if self.grid is not None:
            self.grid.setFocus()

    def save_geometry(self):
        g = qws.save(self, self.track)
        try:
            store.own_set("controlpanel_maximized", g["max"])
            store.own_set("controlpanel_geometry", winstate.to_list(g))
        except OSError:
            pass

    def closeEvent(self, e):
        self.save_geometry()
        super().closeEvent(e)

    def sizeHint(self):
        return QSize(926, 636)          # the reference window at 100 %


class Rule(QWidget):
    """The two-tone line under the heading."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(2)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(QRect(0, 0, self.width(), 1), QColor(K["cp_rule_soft"]))
        p.fillRect(QRect(0, 1, self.width(), 1), QColor(K["cp_rule"]))


# ------------------------------------------------------------------ the process
def make_app():
    from nfua_common.qt import crash
    QApplication.setDesktopFileName(wire.CP_APP)
    with widgets.plain_platform_theme():
        app = QApplication([wire.CP_APP])
    crash.install(app, "nfua-settings")
    app.setApplicationName(wire.CP_APP)
    app.setStyle("Fusion")
    app.setFont(QFont(look.font("ui")))           # by role (nfua_common.fonts), H-39
    app.setWindowIcon(control_icon())
    pin = store.own_get("controlpanel_theme", "follow")
    app._follow = look.start(app, palette=True, pin=pin if pin in ("follow", "dark", "light") else "follow")
    return app


def main(where=""):
    sock = wire.CP_SOCK
    lock = instance.lock(wire.CP_APP)              # two starts at once: only one serves
    if lock is None:
        return 0 if instance.hand_over(sock, "SHOW\t%s" % where, wait=8) else 1
    app = make_app()
    win = ControlPanel(where, app._follow)

    def quit_():
        win.save_geometry()
        app.quit()

    def command(line, pid):
        r = cli.serve_hook(line, wire.KEYS, settings=dict, apply=lambda k, v: None,
                           state=lambda: {**app._follow.status_fields(), "visible": win.isVisible(),
                                          "page": "control", "where": win.where, "view": win.view})
        if r is not None:
            return r
        word, _, arg = line.strip("\r\n").partition("\t")
        if word.strip() == "QUIT":
            return "OK", quit_
        if word.strip() == "SHOW":
            place = win._place(arg)
            if place:
                win.navigate(place)
            widgets.raise_window(win)
        return "OK"

    server = QtLineServer(sock, command, parent=app)
    if not server.listen():
        return 0 if instance.hand_over(sock, "SHOW\t%s" % where, wait=3) else 1
    win.show_first()
    rc = app.exec()
    server.close()
    return leave.leave(rc)             # never returns: Qt is not taken apart (the lock goes with the process)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else ""))
