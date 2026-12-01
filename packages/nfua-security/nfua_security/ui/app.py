"""The Security window (PyQt6, model B: Qt's own scaling off, sizes x the session scale).

Left pane: Home and one entry per area. Home: the headline (protected / worth a look / action
needed) and a tile per area; a tile opens its area's page with the details, the button that
opens the owning app, and Dismiss for a yellow warning. Every check runs on a worker thread when
the window opens, on F5 / Check again, and when the window is activated again after one of its
buttons opened another app (the user probably fixed something there)."""
import os
import signal
import threading
import time

from PyQt6.QtCore import QObject, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QActionGroup, QColor, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PyQt6.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                             QMainWindow, QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy,
                             QSpacerItem, QStackedWidget, QVBoxLayout, QWidget)

from nfua_common import assets, cli, fmt, instance, scale, theme
from nfua_common.qt import about, accesskeys, leave, widgets
from nfua_common.qt import assets as qassets
from nfua_common.qt import mode as qmode
from nfua_common.qt.instance import QtLineServer

from .. import APP, CFG_APP, DISPLAY_NAME, VERSION, checks, launch, safety, settings
from . import look

SOCK = instance.socket_path(APP)
HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
MANIFEST = os.path.join(HERE, "assets", "slots.json")
THEMES = (("follow", "&Follow the Apps Setting"), ("light", "&Light"), ("dark", "&Dark"))
STATE_WORD = {checks.GOOD: "Protected", checks.WARN: "Recommended", checks.BAD: "Action needed",
              checks.OFF: "Optional", checks.UNKNOWN: "Could not check"}
COLUMNS = 3
TILE_MIN_W = 280
WIN_DEFAULT_W = 1160
WIN_DEFAULT_H = 760
_manifest = []


def area_slot(area):
    if area == "home":
        return "security.area.home"
    if area == "mitigations":
        return "security.area.firmware"
    return "security.area." + area


def pill_info(t):
    if t is None:
        return "Checking\u2026", "pill_off"
    if t.get("dismissed"):
        return "Dismissed", "pill_dismissed"
    st = t["state"]
    return STATE_WORD.get(st, "Could not check"), "pill_" + (st if st in checks.STATES else "unknown")


def manifest():
    if not _manifest:
        _manifest.append(assets.load(MANIFEST))
    return _manifest[0]


def slot_pixmap(slot, size, colour=None, ratio=1.0):
    """The slot's picture at SIZE device pixels (None when nothing resolves)."""
    try:
        r = manifest().resolve(slot, size)
        pm = qassets.pixmap(r, size, colour=colour or look.C.get("text"), ratio=ratio)
        return None if pm.isNull() else pm
    except Exception:
        return None


def state_colour(state):
    return look.C.get(state if state in checks.STATES else "unknown")


def badge_pixmap(area_slot, state, size, badge, disc=None):
    """An area's icon with its state badge at the bottom right (both from slots). DISC: a look
    colour role to put under the badge so it stays readable over the icon (None: no disc, for
    the left pane, whose selected row has another colour)."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    if area_slot:
        icon = slot_pixmap(area_slot, size, look.C.get("text"))
        if icon is not None:
            p.drawPixmap(0, 0, icon)
    if state:
        b = slot_pixmap("security.state." + state, badge, state_colour(state))
        if b is not None:
            x = y = size - badge
            if disc:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(look.C.get(disc) or look.C.get("window")))
                ring = max(1, badge // 8)
                p.drawEllipse(QRectF(x - ring, y - ring, badge + 2 * ring, badge + 2 * ring))
            p.drawPixmap(x, y, b)
    p.end()
    return pm


def shown_state(t):
    """The state a tile is drawn with: a dismissed warning is grey (not counted, not protected)."""
    if t is None:
        return None
    return checks.OFF if t.get("dismissed") else t["state"]


def app_icon():
    ic = QIcon()
    for s in (16, 24, 32, 48, 64):
        pm = slot_pixmap("security.app", s, look.C.get("accent"))
        if pm is not None:
            ic.addPixmap(pm)
    return ic


def label(text="", name=None, wrap=False, select=False):
    w = QLabel(text)
    if name:
        w.setObjectName(name)
    w.setWordWrap(wrap)
    if select:
        w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return w


def link(text, on_click):
    b = QPushButton(text)
    b.setObjectName("link")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(on_click)
    return b


def clear(layout):
    while layout.count():
        it = layout.takeAt(0)
        w = it.widget()
        if w is not None:
            w.hide()
            w.deleteLater()
        elif it.layout() is not None:
            clear(it.layout())


def wake_on_signals(app, quit_fn, signals=(signal.SIGTERM, signal.SIGINT, signal.SIGHUP)):
    """Quit at once on SIGTERM / SIGINT / SIGHUP: the C-level handler writes a byte into a socket
    pair that Qt's loop watches, so the loop wakes and the Python handler runs (a sleeping loop
    never ran it). No timer, nothing while idle."""
    import socket
    from PyQt6.QtCore import QSocketNotifier
    r, w = socket.socketpair()
    r.setblocking(False)
    w.setblocking(False)
    signal.set_wakeup_fd(w.fileno(), warn_on_full_buffer=False)

    def drain():
        try:
            while r.recv(64):
                pass
        except OSError:
            pass

    note = QSocketNotifier(r.fileno(), QSocketNotifier.Type.Read, app)
    note.activated.connect(lambda *_: drain())
    for sig in signals:
        signal.signal(sig, lambda *_: QTimer.singleShot(0, quit_fn))
    return r, w, note


class Bridge(QObject):
    """Results of the worker threads, delivered on the window's thread."""
    tile = pyqtSignal(int, object)
    finished = pyqtSignal(int)


class Tile(QFrame):
    """One elevated 8px area card on the home page: clean icon, status pill, title, status, CTA + Dismiss."""

    def __init__(self, win, area):
        super().__init__()
        self.win, self.area = win, area
        self._dismissed = False
        self.setObjectName("tile")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        lk = win.lk
        self.setMinimumWidth(lk.px(TILE_MIN_W))
        self.setMinimumHeight(lk.px(184))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        v = QVBoxLayout(self)
        v.setContentsMargins(lk.px(14), lk.px(14), lk.px(14), lk.px(12))
        v.setSpacing(lk.px(6))
        top_row = QHBoxLayout()
        top_row.setSpacing(lk.px(8))
        self.icon = QLabel()
        self.icon.setFixedSize(lk.px(32), lk.px(32))
        self.pill = QLabel("Checking\u2026")
        self.pill.setObjectName("pill_off")
        self.pill.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        top_row.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignVCenter)
        top_row.addStretch(1)
        top_row.addWidget(self.pill, 0, Qt.AlignmentFlag.AlignVCenter)
        v.addLayout(top_row)
        self.title = label(checks.TITLES[area], "tileTitle", wrap=True)
        self.status = label("Checking\u2026", "tileStatus", wrap=True)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(lk.px(6))
        self.button = QPushButton()
        self.button.setObjectName("fix")
        self.button.hide()
        self.button.clicked.connect(lambda: win.open_fix(self.area))
        self.button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.dismiss_btn = QPushButton("Dismiss")
        self.dismiss_btn.setObjectName("dismissBtn")
        self.dismiss_btn.hide()
        self.dismiss_btn.clicked.connect(lambda: win.dismiss(self.area, not self._dismissed))
        self.dismiss_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        btn_row.addWidget(self.button)
        btn_row.addWidget(self.dismiss_btn)
        btn_row.addStretch(1)
        v.addWidget(self.title)
        v.addWidget(self.status)
        v.addStretch(1)
        v.addLayout(btn_row)
        self.show_tile(None)

    def show_tile(self, t):
        lk = self.win.lk
        self._dismissed = bool(t and t.get("dismissed"))
        pm = slot_pixmap(area_slot(self.area), lk.px(32), look.C.get("text"))
        self.icon.setPixmap(pm or QPixmap())
        pill_txt, pill_obj = pill_info(t)
        self.pill.setText(pill_txt)
        if self.pill.objectName() != pill_obj:
            self.pill.setObjectName(pill_obj)
            self.pill.style().unpolish(self.pill)
            self.pill.style().polish(self.pill)
        if t is None:
            self.status.setText("Checking\u2026")
            self.button.hide()
            self.dismiss_btn.hide()
            return
        self.status.setText(t["status"] + (" (dismissed)" if self._dismissed else ""))
        fix = t.get("fix")
        if fix and t["state"] in (checks.WARN, checks.BAD, checks.OFF) and not self._dismissed:
            self.button.setText(fix["label"])
            self.button.setProperty("tier", "primary" if t["state"] in (checks.WARN, checks.BAD) else "secondary")
            self.button.style().unpolish(self.button)
            self.button.style().polish(self.button)
            self.button.show()
        else:
            self.button.hide()
        if t["state"] in (checks.WARN, checks.OFF, checks.UNKNOWN):
            self.dismiss_btn.setText("Restore" if self._dismissed else "Dismiss")
            self.dismiss_btn.setToolTip(
                "Restore this item to the active list" if self._dismissed else "Dismiss this item"
            )
            self.dismiss_btn.show()
        else:
            self.dismiss_btn.hide()
        self.setToolTip("%s: %s" % (t["title"], pill_txt))

    def event(self, e):
        from PyQt6.QtCore import QEvent
        if e.type() in (QEvent.Type.HoverEnter, QEvent.Type.HoverLeave):
            self.setProperty("hover", e.type() == QEvent.Type.HoverEnter)
            self.style().unpolish(self)
            self.style().polish(self)
        return super().event(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.win.go(self.area)
        super().mouseReleaseEvent(e)


class Main(QMainWindow):
    def __init__(self, lk):
        super().__init__()
        self.lk = lk
        self.setWindowTitle(DISPLAY_NAME)
        self.setObjectName(APP)
        self.tiles = {}             # area -> last tile dict
        self.gen = 0
        self.checking = False
        self.checked_at = None
        self.opened_at = None       # a button opened another app: check again when we are active again
        self.last_message = ""
        self.gate_text = safety.gate() or ""
        self.bridge = Bridge()
        self.bridge.tile.connect(self.got_tile)
        self.bridge.finished.connect(self.got_all)
        self.threads = []
        self.paint_watch = widgets.PaintWatch(self)
        self._f5 = QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        self.build_body()
        self.go("home")

    # ------------------------------------------------------------------ building
    def _build_theme_menu(self):
        menu = QMenu(self)
        grp = QActionGroup(self)
        self.theme_actions = {}
        for key, text in THEMES:
            act = QAction(text, self, checkable=True)
            act.triggered.connect(lambda _=False, k=key: self.set_theme(k))
            grp.addAction(act)
            menu.addAction(act)
            self.theme_actions[key] = act
        self.theme_actions.get(self.theme_setting(), self.theme_actions["follow"]).setChecked(True)
        return menu

    def build_body(self):
        lk = self.lk
        central = QWidget()
        central.setObjectName("central")
        h = QHBoxLayout(central)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setFixedWidth(lk.px(212))
        self.nav.setIconSize(QSize(lk.px(20), lk.px(20)))
        self.nav.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.nav_ids = ["home"] + list(checks.ORDER)
        for pid in self.nav_ids:
            it = QListWidgetItem("Home" if pid == "home" else checks.TITLES[pid])
            it.setData(Qt.ItemDataRole.UserRole, pid)
            self.nav.addItem(it)
        self.nav.currentRowChanged.connect(lambda r: self.show_page(self.nav_ids[r]) if r >= 0 else None)
        h.addWidget(self.nav)
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        self.gate_bar = QFrame()
        self.gate_bar.setObjectName("gate")
        gl = QHBoxLayout(self.gate_bar)
        gl.setContentsMargins(lk.px(16), lk.px(6), lk.px(16), lk.px(6))
        gl.addWidget(label(self.gate_text, wrap=True))
        self.gate_bar.setVisible(bool(self.gate_text))
        right.addWidget(self.gate_bar)
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        h.addLayout(right, 1)
        self.setCentralWidget(central)
        # home page
        self.home_scroll, home = self.scroll_page()
        hv = home.layout()
        hdr_bar = QHBoxLayout()
        hdr_bar.setSpacing(lk.px(8))
        hdr_bar.addStretch(1)
        self.again = QPushButton("Refresh")
        self.again.setObjectName("hdrBtn")
        self.again.setToolTip("Check all areas again (F5)")
        self.again.clicked.connect(self.refresh)
        self.theme_btn = QPushButton("Theme \u25be")
        self.theme_btn.setObjectName("hdrBtn")
        self.theme_btn.setMenu(self._build_theme_menu())
        self.about_btn = QPushButton("About")
        self.about_btn.setObjectName("hdrBtn")
        self.about_btn.clicked.connect(self.about)
        hdr_bar.addWidget(self.again)
        hdr_bar.addWidget(self.theme_btn)
        hdr_bar.addWidget(self.about_btn)
        hv.addLayout(hdr_bar)
        hv.addSpacing(lk.px(6))
        self.hero = QFrame()
        self.hero.setObjectName("hero")
        hero_l = QHBoxLayout(self.hero)
        hero_l.setContentsMargins(lk.px(18), lk.px(16), lk.px(18), lk.px(16))
        hero_l.setSpacing(lk.px(14))
        self.head_icon = QLabel()
        self.head_icon.setFixedSize(lk.px(56), lk.px(56))
        hero_l.addWidget(self.head_icon, 0, Qt.AlignmentFlag.AlignTop)
        tv = QVBoxLayout()
        tv.setSpacing(lk.px(6))
        self.head_title = label("Checking this PC\u2026", "h1", wrap=True)
        self.head_text = label("", "dim", wrap=True)
        self.chips_row = QHBoxLayout()
        self.chips_row.setSpacing(lk.px(6))
        self.head_when = label("", "small")
        tv.addWidget(self.head_title)
        tv.addWidget(self.head_text)
        tv.addLayout(self.chips_row)
        tv.addWidget(self.head_when)
        hero_l.addLayout(tv, 1)
        hv.addWidget(self.hero)
        hv.addSpacing(lk.px(14))
        hv.addWidget(label("Security && system checks", "h2"))
        hv.addSpacing(lk.px(4))
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(lk.px(12))
        self.grid.setVerticalSpacing(lk.px(12))
        self.tiles_w = {area: Tile(self, area) for area in checks.ORDER}
        self._grid_spacers = []
        self._dis_spacers = []
        self.columns = 0
        hv.addLayout(self.grid)
        # collapsible Dismissed section
        self.dismissed_section = QWidget()
        ds_v = QVBoxLayout(self.dismissed_section)
        ds_v.setContentsMargins(0, lk.px(14), 0, 0)
        ds_v.setSpacing(lk.px(8))
        self.dismissed_toggle = QPushButton("Dismissed (0) \u25b8")
        self.dismissed_toggle.setObjectName("sectionToggle")
        self.dismissed_toggle.setCheckable(True)
        self.dismissed_toggle.setChecked(False)
        self.dismissed_toggle.toggled.connect(self._toggle_dismissed_section)
        ds_v.addWidget(self.dismissed_toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self.dismissed_wrap = QWidget()
        dw_l = QVBoxLayout(self.dismissed_wrap)
        dw_l.setContentsMargins(0, 0, 0, 0)
        self.dismissed_grid = QGridLayout()
        self.dismissed_grid.setHorizontalSpacing(lk.px(12))
        self.dismissed_grid.setVerticalSpacing(lk.px(12))
        dw_l.addLayout(self.dismissed_grid)
        self.dismissed_wrap.hide()
        ds_v.addWidget(self.dismissed_wrap)
        self.dismissed_section.hide()
        hv.addWidget(self.dismissed_section)
        self.lay_tiles(COLUMNS, force=True)
        hv.addStretch(1)
        self.home_scroll.viewport().installEventFilter(self)
        self.stack.addWidget(self.home_scroll)
        # one area page, filled for the area shown
        self.area_scroll, area = self.scroll_page()
        self.area_box = area.layout()
        self.stack.addWidget(self.area_scroll)
        self.area_now = None
        self.refresh_nav()
        self.show_headline()

    def _toggle_dismissed_section(self, on):
        self.dismissed_wrap.setVisible(on)
        n = sum(1 for a in checks.ORDER if (self.tiles.get(a) or {}).get("dismissed"))
        self.dismissed_toggle.setText("Dismissed (%d) %s" % (n, "\u25be" if on else "\u25b8"))

    def _place_grid(self, grid, areas, cols, spacers):
        for sp in spacers:
            grid.removeItem(sp)
        spacers.clear()
        for c in range(COLUMNS + 1):
            grid.setColumnStretch(c, 0)
        for i, area in enumerate(areas):
            grid.addWidget(self.tiles_w[area], i // cols, i % cols)
            self.tiles_w[area].show()
        for c in range(cols):
            grid.setColumnStretch(c, 1)
            if c >= len(areas):
                sp = QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
                grid.addItem(sp, 0, c)
                spacers.append(sp)

    def lay_tiles(self, cols, force=False):
        """Put active tiles in self.grid and dismissed tiles in self.dismissed_grid."""
        cols = max(1, min(COLUMNS, cols))
        if cols == self.columns and not force:
            return
        self.columns = cols
        for w in self.tiles_w.values():
            self.grid.removeWidget(w)
            self.dismissed_grid.removeWidget(w)
        active = [a for a in checks.ORDER if not (self.tiles.get(a) or {}).get("dismissed")]
        dismissed = [a for a in checks.ORDER if (self.tiles.get(a) or {}).get("dismissed")]
        self._place_grid(self.grid, active, cols, self._grid_spacers)
        self._place_grid(self.dismissed_grid, dismissed, cols, self._dis_spacers)
        self.dismissed_section.setVisible(bool(dismissed))
        self.dismissed_toggle.setText("Dismissed (%d) %s" % (
            len(dismissed), "\u25be" if self.dismissed_toggle.isChecked() else "\u25b8"))

    def eventFilter(self, obj, e):
        from PyQt6.QtCore import QEvent
        if e.type() == QEvent.Type.Resize and obj is self.home_scroll.viewport():
            lk = self.lk
            room = obj.width() - 2 * lk.px(28)
            self.lay_tiles((room + lk.px(12)) // (lk.px(TILE_MIN_W) + lk.px(12)))
        return super().eventFilter(obj, e)

    def scroll_page(self):
        lk = self.lk
        sc = QScrollArea()
        sc.setObjectName("pageScroll")
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.Shape.NoFrame)
        page = QWidget()
        page.setObjectName("page")
        v = QVBoxLayout(page)
        v.setContentsMargins(lk.px(28), lk.px(20), lk.px(28), lk.px(20))
        v.setSpacing(lk.px(6))
        sc.setWidget(page)
        return sc, page

    # ------------------------------------------------------------------ pages
    def go(self, page):
        if page not in self.nav_ids:
            page = "home"
        row = self.nav_ids.index(page)
        if self.nav.currentRow() != row:
            self.nav.setCurrentRow(row)       # -> show_page
        else:
            self.show_page(page)

    def current_page(self):
        r = self.nav.currentRow()
        return self.nav_ids[r] if r >= 0 else "home"

    def show_page(self, page):
        if page == "home":
            self.area_now = None
            self.stack.setCurrentWidget(self.home_scroll)
            return
        self.area_now = page
        self.fill_area(page)
        self.stack.setCurrentWidget(self.area_scroll)
        self.area_scroll.verticalScrollBar().setValue(0)

    def fill_area(self, area):
        lk = self.lk
        box = self.area_box
        clear(box)
        t = self.tiles.get(area)
        state = shown_state(t)
        top = QHBoxLayout()
        top.setSpacing(lk.px(14))
        ic = QLabel()
        ic.setFixedSize(lk.px(48), lk.px(48))
        ic.setPixmap(slot_pixmap(area_slot(area), lk.px(48), look.C.get("text")) or QPixmap())
        top.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
        tv = QVBoxLayout()
        tv.setSpacing(lk.px(4))
        title_row = QHBoxLayout()
        title_row.setSpacing(lk.px(10))
        title_row.addWidget(label(checks.TITLES[area], "h1"))
        if t is not None:
            ptxt, pobj = pill_info(t)
            p_lbl = label(ptxt, pobj)
            p_lbl.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            title_row.addWidget(p_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)
        tv.addLayout(title_row)
        if t is None:
            tv.addWidget(label("Checking\u2026", "dim"))
        else:
            st = label(t["status"] + ("  (dismissed)" if t.get("dismissed") else ""),
                       "state_" + (state or "unknown"), wrap=True, select=True)
            st.setAccessibleName("%s: %s" % (STATE_WORD.get(t["state"], ""), t["status"]))
            tv.addWidget(st)
        top.addLayout(tv, 1)
        box.addLayout(top)
        if t is None:
            box.addStretch(1)
            return
        if t.get("note"):
            box.addSpacing(lk.px(8))
            box.addWidget(label(t["note"], "note", wrap=True, select=True))
        btns = QHBoxLayout()
        btns.setSpacing(lk.px(10))
        fix = t.get("fix")
        if fix:
            b = QPushButton(fix["label"])
            b.setObjectName("fix")
            b.setProperty("tier", "primary" if t["state"] in (checks.WARN, checks.BAD) else "secondary")
            b.setDefault(t["state"] in (checks.WARN, checks.BAD))
            b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            b.clicked.connect(lambda: self.open_fix(area))
            if not launch.argv_of(fix, self.probe_for_plan()):
                b.setEnabled(False)
                b.setToolTip("%s is not installed." % fix["app"])
            btns.addWidget(b)
        if t["state"] in (checks.WARN, checks.OFF, checks.UNKNOWN):
            db = QPushButton("Restore" if t.get("dismissed") else "Dismiss")
            db.setObjectName("dismissBtn")
            db.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            db.clicked.connect(lambda: self.dismiss(area, not bool(t.get("dismissed"))))
            btns.addWidget(db)
        btns.addStretch(1)
        box.addSpacing(lk.px(10))
        box.addLayout(btns)
        for m in t.get("more") or []:
            lb = link(m["label"], lambda _=False, a=m: self.open_action(a))
            if not launch.argv_of(m, self.probe_for_plan()):
                lb.setEnabled(False)
                lb.setToolTip("%s is not installed." % m["app"])
            box.addWidget(lb, 0, Qt.AlignmentFlag.AlignLeft)
        self.msg = label(self.last_message if self.last_message_area == area else "", "dim", wrap=True, select=True)
        self.msg.setVisible(bool(self.msg.text()))
        box.addWidget(self.msg)
        if t.get("details"):
            box.addSpacing(lk.px(14))
            box.addWidget(label("Details", "h2"))
            fr = QFrame()
            fr.setObjectName("details")
            g = QGridLayout(fr)
            g.setContentsMargins(lk.px(14), lk.px(10), lk.px(14), lk.px(10))
            g.setHorizontalSpacing(lk.px(24))
            g.setVerticalSpacing(lk.px(6))
            for i, (k, v) in enumerate(t["details"]):
                g.addWidget(label(k, "key", select=True), i, 0, Qt.AlignmentFlag.AlignTop)
                g.addWidget(label(v, None, wrap=True, select=True), i, 1)
            g.setColumnStretch(1, 1)
            box.addWidget(fr)
        if t.get("source"):
            box.addSpacing(lk.px(8))
            box.addWidget(label("Read from: %s" % t["source"], "small", wrap=True, select=True))
        box.addStretch(1)

    last_message_area = None

    def say(self, area, text):
        self.last_message, self.last_message_area = text, area
        if self.area_now == area and getattr(self, "msg", None) is not None:
            self.msg.setText(text)
            self.msg.setVisible(bool(text))

    # ------------------------------------------------------------------ actions
    def probe_for_plan(self):
        from .. import probes
        if getattr(self, "_probe", None) is None:
            self._probe = probes.Probe()
        return self._probe

    def open_fix(self, area):
        t = self.tiles.get(area)
        if t and t.get("fix"):
            self.open_action(t["fix"], area)

    def open_action(self, act, area=None):
        area = area or self.area_now
        ok, text = launch.open_action(act, self.probe_for_plan())
        if ok:
            self.opened_at = time.monotonic()
            self.say(area, "Opened %s. Security checks again when you come back." % act["label"].replace("Open ", ""))
        else:
            argv = launch.argv_of(act, self.probe_for_plan())
            self.say(area, text + ("\nWould open: %s" % " ".join(argv) if argv and self.gate_text else ""))

    def dismiss(self, area, on):
        why = safety.gate()
        if why:
            self.say(area, why)
            return
        t = self.tiles.get(area)
        d = dict(settings.load().get("dismissed") or {})
        if on and t:
            d[area] = checks.fingerprint(t)
        else:
            d.pop(area, None)
        settings.save({"dismissed": d})
        self.apply_dismissed()

    def apply_dismissed(self):
        dis = settings.load().get("dismissed") or {}
        for a, t in self.tiles.items():
            t["dismissed"] = checks.is_dismissed(t, dis)
            self.tiles_w[a].show_tile(t)
        self.lay_tiles(self.columns or COLUMNS, force=True)
        self.refresh_nav()
        self.show_headline()
        if self.area_now:
            self.fill_area(self.area_now)

    def theme_setting(self):
        v = settings.load().get("theme", "follow")
        return v if v in ("follow", "light", "dark") else "follow"

    def set_theme(self, key, save=True):
        if save:
            why = safety.gate()
            if why:
                QMessageBox.information(self, DISPLAY_NAME, why)
                self.theme_actions[self.theme_setting()].setChecked(True)
                return
            settings.save({"theme": key})
        self.theme_actions[key].setChecked(True)
        f = getattr(QApplication.instance(), "_security_follow", None)
        if f is not None:
            f.set_pin(key)

    def about(self):
        t = self.theme_setting()
        about.show_about(
            self,
            title=DISPLAY_NAME,
            version=VERSION,
            summary="Shows whether this PC is protected across key system areas and opens the app that manages each setting.",
            features=(
                "Read-only checks for firewall, updates, restore points, backup, encryption, Secure Boot, account, and firmware",
                "Opens the owning system app for any changes; never modifies the system itself",
                "One-click warning dismissal and automatic re-check on return",
            ),
            shortcuts=(
                ("F5", "Check all security areas again"),
                ("Esc", "Return to Home from an area page"),
            ),
            icon=app_icon(),
            dark=None if t == "follow" else (t == "dark"),
            scale=self.lk.s,
        )

    # ------------------------------------------------------------------ checking
    def refresh(self):
        self.gen += 1
        gen = self.gen
        self.checking = True
        self.opened_at = None
        self._probe = None
        self.again.setEnabled(False)
        self.head_when.setText("Checking…")
        dis = settings.load().get("dismissed") or {}

        def work():
            def one(t):
                t["dismissed"] = checks.is_dismissed(t, dis)
                self.bridge.tile.emit(gen, t)
            checks.run_all(on_tile=one)
            self.bridge.finished.emit(gen)
        th = threading.Thread(target=work, daemon=True, name="checks")
        self.threads = [x for x in self.threads if x.is_alive()] + [th]
        th.start()

    def got_tile(self, gen, t):
        if gen != self.gen:
            return
        self.tiles[t["id"]] = t
        self.tiles_w[t["id"]].show_tile(t)
        self.lay_tiles(self.columns or COLUMNS, force=True)
        self.refresh_nav()
        if self.area_now == t["id"]:
            self.fill_area(t["id"])

    def got_all(self, gen):
        if gen != self.gen:
            return
        self.checking = False
        self.checked_at = time.time()
        self.again.setEnabled(True)
        self.lay_tiles(self.columns or COLUMNS, force=True)
        self.show_headline()

    def ordered(self):
        return [self.tiles[a] for a in checks.ORDER if a in self.tiles]

    def show_headline(self):
        lk = self.lk
        clear(self.chips_row)
        if self.checking or len(self.tiles) < len(checks.ORDER):
            self.head_icon.setPixmap(slot_pixmap("security.app", lk.px(56), look.C.get("text_dim")) or QPixmap())
            self.head_title.setText("Checking this PC\u2026")
            self.head_text.setText("")
            return
        ordered = self.ordered()
        s = checks.summary(ordered)
        self.head_icon.setPixmap(slot_pixmap("security.state." + s["state"], lk.px(56), state_colour(s["state"]))
                                 or QPixmap())
        self.head_title.setText(s["title"])
        self.head_text.setText(s["text"])
        self.head_when.setText("Checked %s" % fmt.time(self.checked_at) if self.checked_at else "")
        n_good = sum(1 for t in ordered if not t.get("dismissed") and t["state"] == checks.GOOD)
        n_warn = len(s["warn"]) + len(s["bad"])
        n_opt = len(s.get("optional") or [])
        n_dis = len(s.get("dismissed") or [])
        for count, word, obj in ((n_good, "protected", "pill_good"),
                                 (n_warn, "recommended" if not s["bad"] else "to review",
                                  "pill_bad" if s["bad"] else "pill_warn"),
                                 (n_opt, "optional", "pill_off"),
                                 (n_dis, "dismissed", "pill_dismissed")):
            if count:
                self.chips_row.addWidget(label("%d %s" % (count, word), obj))
        self.chips_row.addStretch(1)

    def refresh_nav(self):
        lk = self.lk
        for i, pid in enumerate(self.nav_ids):
            it = self.nav.item(i)
            pm = slot_pixmap(area_slot(pid), lk.px(20), look.C.get("text"))
            it.setIcon(QIcon(pm) if pm is not None else QIcon())

    def restyled(self):
        for a, w in self.tiles_w.items():
            w.show_tile(self.tiles.get(a))
        self.refresh_nav()
        self.show_headline()
        if self.area_now:
            self.fill_area(self.area_now)

    # ------------------------------------------------------------------ window events
    def changeEvent(self, e):
        from PyQt6.QtCore import QEvent
        if e.type() == QEvent.Type.ActivationChange and self.isActiveWindow() and self.opened_at is not None:
            if time.monotonic() - self.opened_at > 1.0 and not self.checking:
                self.refresh()
        super().changeEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape and self.area_now:
            self.go("home")
            return
        super().keyPressEvent(e)

    def status(self):
        st = {"visible": self.isVisible(), "page": self.current_page(), "painted": self.paint_watch.painted,
              "checking": self.checking, "checked_at": self.checked_at, "gate": self.gate_text,
              "message": self.last_message,
              "tiles": {a: ("dismissed" if t.get("dismissed") else t["state"]) for a, t in self.tiles.items()}}
        if not self.checking and len(self.tiles) == len(checks.ORDER):
            st["summary"] = checks.summary(self.ordered())["state"]
        f = getattr(QApplication.instance(), "_security_follow", None)
        st.update(f.status_fields() if f is not None and hasattr(f, "status_fields")
                  else theme.status_fields("apps", has_light=True, setting=self.theme_setting()))
        return st


def build(scale_factor=None):
    app = QApplication.instance()
    if app is None:
        scale.qt_scaling_off(APP)
        with widgets.plain_platform_theme():
            app = QApplication([APP])
    app.setApplicationName(APP)
    app.setApplicationDisplayName("")
    app.setDesktopFileName(APP)
    if not getattr(app, "_nfua_common_accesskey_style", None):
        accesskeys.install(app)
    s = scale_factor or scale.app_scale(APP)
    if not s or s < 1:
        s = 1.0
    lk = look.Look(s)
    app.setFont(lk.font())
    holder = {}

    def restyle(c, m):                  # the ONE place that applies colours (dark / light)
        look.use(m)
        app.setStyleSheet(lk.qss())
        w = holder.get("win")
        if w is not None:
            w.restyled()
        app.setWindowIcon(app_icon())

    def pin():
        v = settings.load().get("theme", "follow")
        return v if v in ("follow", "light", "dark") else "follow"
    app._security_follow = qmode.follow(app, restyle, which="apps", colours=look.table, pin=pin)
    win = Main(lk)
    holder["win"] = win
    win.restyled()
    app.setWindowIcon(app_icon())
    remember_place(win, (lk.px(WIN_DEFAULT_W), lk.px(WIN_DEFAULT_H)))
    return app, win


def remember_place(win, default):
    """The window reopens at its last place and size (nfua_common.qt.winstate.remember:
    ~/.config/nfua/security/windows.json, key "main"; the first time DEFAULT centred on the
    pointer's screen; a place off every screen comes back inside the work area)."""
    from nfua_common.qt import winstate as qws
    win.saver = qws.remember(win, "nfua/" + CFG_APP, "main", default=default)
    return win.saver


def main(page=""):
    lock = instance.lock(APP)
    if lock is None:
        return 0 if instance.hand_over(SOCK, "SHOW\t" + page if page else "SHOW", wait=8) else 1
    app, win = build()

    def apply_setting(key, value):
        why = safety.gate()
        if why:
            raise ValueError(why)
        settings.save({key: value})
        if key == "theme":
            win.set_theme(value, save=False)
        else:
            win.apply_dismissed()

    def command(line, pid):
        if line.startswith(("SET ", "SETMANY ", "DO ")):
            why = safety.gate_pid(pid)
            if why:
                return "ERR " + why
        r = cli.serve_hook(line, settings.KEYS, settings=lambda: settings.load(), apply=apply_setting,
                           state=win.status)
        if r is not None:
            return r
        if line.startswith("SHOW"):
            pg = line[5:] if "\t" in line else ""
            if win.isMinimized():
                win.showNormal()
            widgets.raise_window(win)
            if pg:
                win.go(pg)
            return "OK"
        if line == "REFRESH":
            win.refresh()
            return "OK"
        if line == "PING":
            return "OK"
        if line == "QUIT":
            return "OK", win.close
        return "ERR unknown command"

    server = QtLineServer(SOCK, command, parent=app)
    server.listen()
    if page:
        win.go(page)
    win.show()
    widgets.raise_window(win)
    win.refresh()
    keep = wake_on_signals(app, win.close)
    app.exec()
    server.close()
    del keep
    return leave.leave(0, threads=[t for t in win.threads if t.is_alive()])
