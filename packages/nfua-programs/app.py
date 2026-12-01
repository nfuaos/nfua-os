"""The Uninstall a program window (PyQt6). Started by run.py with Qt's own scaling off.

An Explorer-like frame (breadcrumb, search), the left pane of the Control Panel page, the
title with the hint line, a command bar, the details list and the details bar. Everything
slow runs in worker threads: the scan, publishers, folder sizes, and one SIMULATION per
program (for the shield and the true size); the window never waits for a package tool."""

import concurrent.futures
import html
import os
import threading
import time

from PyQt6.QtCore import QEvent, QObject, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QIcon, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QFrame, QHBoxLayout, QHeaderView, QLabel,
                             QLineEdit, QMainWindow, QMenu, QStackedWidget, QToolButton, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget)

import wire   # noqa: E402,F401  (puts nfua_common on the path)

from nfua_common import apps, cli, config, fmt, instance, restart, scale   # noqa: E402
from nfua_common.qt import accesskeys, widgets   # noqa: E402
from nfua_common.qt import winstate as qws   # noqa: E402
from nfua_common.qt.instance import QtLineServer   # noqa: E402

import aptlog   # noqa: E402
import cpucheck   # noqa: E402
import dialogs   # noqa: E402
import icons   # noqa: E402
import inventory   # noqa: E402
import protect   # noqa: E402
import tools   # noqa: E402
import uninstall   # noqa: E402
import look as looks   # noqa: E402
import navbar   # noqa: E402
from look import C, Look
from nfua_common import theme
from nfua_common.qt import mode as qmode
from wire import APP, KEYS, SOCK, TITLE

ROLE = Qt.ItemDataRole.UserRole
SORT = Qt.ItemDataRole.UserRole + 1
COLUMNS = ("Name", "Publisher", "Installed On", "Size", "Version")
WIDTHS = (270, 170, 96, 84, 150)
UPDATE_COLUMNS = ("Name", "Version", "Previous version", "Installed On", "Installed by")
UPDATE_WIDTHS = (260, 170, 170, 96, 240)
SIM_WORKERS = 3


def settings():
    return cli.effective(KEYS, config.read(wire.settings_file()))


class Row(QTreeWidgetItem):
    def __lt__(self, other):
        col = self.treeWidget().sortColumn()
        a, b = self.data(col, SORT), other.data(col, SORT)
        try:
            return a < b
        except TypeError:
            return str(a) < str(b)


class List(QTreeWidget):
    """The details list. Type-to-find looks only at the rows that are shown (Qt's own search
    also walks hidden rows): letters typed within a second build one prefix, the same letter
    again steps to the next name that starts with it."""
    TYPE_AHEAD = 1.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.typed = ""
        self.typed_at = 0.0

    def keyboardSearch(self, text):
        if not text or not text.isprintable():
            return
        now = time.monotonic()
        self.typed = (self.typed if now - self.typed_at < self.TYPE_AHEAD else "") + text.lower()
        self.typed_at = now
        rows = [self.topLevelItem(i) for i in range(self.topLevelItemCount())]
        rows = [it for it in rows if not it.isHidden()]
        if not rows:
            return
        cur = self.currentItem()
        at = rows.index(cur) if cur in rows else -1
        same = len(set(self.typed)) == 1
        needle = self.typed[0] if same and len(self.typed) > 1 else self.typed
        start = at + 1 if (len(self.typed) == 1 or same) else max(at, 0)
        order = rows[start:] + rows[:start]
        hit = next((it for it in order if it.text(0).lower().startswith(needle)), None)
        if hit is not None:
            self.setCurrentItem(hit)
            self.scrollToItem(hit)


class Link(QLabel):
    clicked = pyqtSignal()

    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setObjectName("link")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setWordWrap(True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)      # Tab reaches it; Enter or Space follows it

    def setEnabled(self, on):
        super().setEnabled(on)
        self.setCursor(Qt.CursorShape.PointingHandCursor if on else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton and self.isEnabled() and self.rect().contains(ev.position().toPoint()):
            self.clicked.emit()

    def keyPressEvent(self, ev):
        if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and self.isEnabled():
            self.clicked.emit()
            return
        super().keyPressEvent(ev)


class _Relay(QObject):
    loaded = pyqtSignal(int, object, object, str)
    changed = pyqtSignal(int, object)            # [keys] whose row texts changed
    simulated = pyqtSignal(int, str, object)     # key, {"also": [...], "refused": [...], "freed": n}
    facts = pyqtSignal(int, object, object)      # patches, baseline orphans
    planned = pyqtSignal(int, object, str)       # plan, action


class Window(QMainWindow):
    left = pyqtSignal()              # the window was closed for good: the program ends

    def __init__(self, look):
        super().__init__()
        self.look = look
        self.setWindowTitle(TITLE)
        self.setObjectName(APP)
        st = config.read(wire.state_file())
        self.sort = st.get("sort") if isinstance(st.get("sort"), list) and len(st.get("sort")) == 2 else [0, 0]
        self.widths = st.get("widths") if isinstance(st.get("widths"), list) and len(st.get("widths")) == 5 else None
        self.hidden_columns = [c for c in (st.get("hidden_columns") or []) if c in COLUMNS[1:]]
        self.since = config.baseline(st, self.state())
        self.show_system = bool(settings()["show_system"])
        self.show_tools = bool(settings()["show_tools"])
        self.inv = None
        self.prot = None
        self.gen = 0
        self.scans = 0
        self.loading = False
        self.reload_again = False
        self.patches = {}
        self.base_orphans = None
        self.sims = {}                   # key -> result of the background simulation
        self.cpu = None                  # the processor check of the last scan (cpucheck.Checker)
        self.sim_total = 0
        self.rows = {}
        self.forced = set()              # system rows shown although the switch is off (--select)
        self.view = "programs"
        self.dialog = None
        self.planning = None
        self.job = None
        self.after_job = None
        self.last_result = None
        self.pending_select = None
        self.pending_leftovers = None    # found while another dialog was open: shown when it closes
        self.workers = []                # the worker threads, so the program can wait for them at the end
        self.closing = False
        self.launched = []
        self.region_changes = 0
        self._relay = _Relay()
        self._relay.loaded.connect(self._loaded)
        self._relay.changed.connect(self._changed)
        self._relay.simulated.connect(self._simulated)
        self._relay.facts.connect(self._facts)
        self._relay.planned.connect(self._planned)
        self.build_ui()
        fmt.on_change(self.region_changed)
        qws.restore(self, st.get("geometry"), default=(look.px(1010), look.px(640)))
        self.track = qws.NormalTracker(self)

    def spawn(self, fn):
        """Start a worker thread and remember it (see stop_workers)."""
        th = threading.Thread(target=fn, daemon=True)
        self.workers = [w for w in self.workers if w.is_alive()] + [th]
        th.start()
        return th

    def stop_workers(self, seconds=8.0):
        """Tell the workers to stop (they look at the generation number between steps) and wait
        for them. The program must not leave while one still runs: Qt objects taken apart
        under a live thread end in a native crash. -> True when all have ended."""
        self.closing = True
        self.gen += 1
        end = time.monotonic() + seconds
        for th in list(self.workers):
            th.join(max(0.0, end - time.monotonic()))
        self.workers = [w for w in self.workers if w.is_alive()]
        return not self.workers

    def state(self):
        return {"sort": list(self.sort), "widths": self.widths, "hidden_columns": list(self.hidden_columns)}

    # ---------------------------------------------------------------- UI
    def build_ui(self):
        px = self.look.px
        central = QWidget(self)
        central.setObjectName("central")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # --- navigation row: arrows, breadcrumb, search
        nav = QWidget(central)
        nav.setObjectName("navbar")
        h = QHBoxLayout(nav)
        h.setContentsMargins(px(6), px(6), px(8), px(6))
        h.setSpacing(px(2))
        self.nav = {}
        self.history = navbar.History("programs")
        for key, tip in (("back", "Back (Alt + Left Arrow)"), ("forward", "Forward (Alt + Right Arrow)"),
                         ("recent", "Recent locations"), ("up", "Up (Alt + Up Arrow)")):
            b = navbar.nav_button(nav, self.look, key, tip)
            self.nav[key] = b
            h.addWidget(b)
        self.nav["recent"].setFixedWidth(px(14))
        self.nav["recent"].setObjectName("navrecent")
        self.nav["back"].clicked.connect(self.go_back)
        self.nav["forward"].clicked.connect(self.go_forward)
        self.nav["recent"].clicked.connect(self.recent_menu)
        self.nav["up"].clicked.connect(self.go_up)
        h.addSpacing(px(4))
        self.address = navbar.AddressBar(self.look, nav)
        self.address.can_leave = self.control_command() is not None
        self.address.go.connect(self.go)
        self.address.typed.connect(self.go_typed)
        self.address.refresh.connect(lambda: self.reload(user=True))
        self.address.cancelled.connect(lambda: self.current_list().setFocus())
        h.addWidget(self.address, 1)
        h.addSpacing(px(8))
        self.search = QLineEdit(nav)
        self.search.setObjectName("search")
        self.search.setFixedWidth(px(240))
        self.search.setFixedHeight(px(24))
        self.search.setClearButtonEnabled(False)
        self.search_glyph = self.search.addAction(icons.glyph("search", px(16), C["glyph_faint"]),
                                                  QLineEdit.ActionPosition.TrailingPosition)
        self.search.textChanged.connect(self.apply_filter)
        h.addWidget(self.search)
        root.addWidget(nav)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        root.addLayout(body, 1)

        # --- left pane
        left = QWidget(central)
        left.setObjectName("leftpane")
        left.setFixedWidth(px(190))
        lv = QVBoxLayout(left)
        lv.setContentsMargins(px(18), px(14), px(10), px(10))
        lv.setSpacing(px(12))
        # The classic "Turn features on or off" and "Install a program from the network" have
        # nothing behind them here: not drawn at all (no dead ends). Without the Control Panel
        # (Settings) "Control Panel Home" is not drawn either.
        self.link_home = Link("Control Panel Home", left)
        self.link_home.clicked.connect(lambda: self.go("cp:home"))
        self.link_home.setVisible(self.address.can_leave)
        self.link_updates = Link("View installed updates", left)
        self.link_updates.clicked.connect(lambda: self.go("programs" if self.view == "updates" else "updates"))
        for w in (self.link_home, self.link_updates):
            lv.addWidget(w)
        lv.addStretch(1)
        body.addWidget(left)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        body.addLayout(right, 1)
        head = QWidget(central)
        hv = QVBoxLayout(head)
        hv.setContentsMargins(px(14), px(12), px(14), px(12))
        hv.setSpacing(px(8))
        self.title = QLabel(head)
        self.title.setObjectName("title")
        self.hint = QLabel(head)
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        hv.addWidget(self.title)
        hv.addWidget(self.hint)
        right.addWidget(head)

        # --- command bar
        bar = QWidget(central)
        bar.setObjectName("cmdbar")
        bh = QHBoxLayout(bar)
        bh.setContentsMargins(px(8), px(1), px(8), px(1))
        bh.setSpacing(px(2))
        self.cmd = {}

        def cmd(key, text, slot=None, menu=None, tip=None):
            b = QToolButton(bar)
            b.setObjectName("cmd")
            b.setText(text)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            if menu is not None:
                b.setMenu(menu)
                b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            if slot:
                b.clicked.connect(slot)
            if tip:
                b.setToolTip(tip)
            self.cmd[key] = b
            bh.addWidget(b)
            return b

        self.organize_menu = QMenu(self)
        self.act_tools = QAction("Show &tools you installed", self, checkable=True)
        self.act_tools.setChecked(self.show_tools)
        self.act_tools.triggered.connect(lambda on: self.apply_setting("show_tools", bool(on)))
        self.act_system = QAction("Show &system components", self, checkable=True)
        self.act_system.setChecked(self.show_system)
        self.act_system.triggered.connect(lambda on: self.apply_setting("show_system", bool(on)))
        self.act_refresh = QAction("&Refresh", self)
        self.act_refresh.setShortcut(QKeySequence("F5"))
        self.act_refresh.triggered.connect(lambda: self.reload(user=True))
        self.addAction(self.act_refresh)
        self.act_log = QAction("Open the uninstall &log folder", self)
        self.act_log.triggered.connect(self.open_log_folder)
        self.act_close = QAction("&Close", self)
        self.act_close.triggered.connect(self.close)
        self.organize_menu.addAction(self.act_tools)
        self.organize_menu.addAction(self.act_system)
        self.organize_menu.addAction(self.act_refresh)
        self.organize_menu.addSeparator()
        self.organize_menu.addAction(self.act_log)
        self.organize_menu.addSeparator()
        self.organize_menu.addAction(self.act_close)
        cmd("organize", "Organize", menu=self.organize_menu)
        cmd("uninstall", "Uninstall", lambda: self.request_uninstall(), tip="Uninstall this program.")
        cmd("repair", "Repair", lambda: self.request_uninstall(action="repair"),
            tip="Install the same version again from the local package cache (no download).")
        bh.addStretch(1)
        self.view_menu = QMenu(self)
        self.act_details = QAction("&Details", self, checkable=True)
        self.act_details.setChecked(True)
        self.act_details.triggered.connect(lambda: self.act_details.setChecked(True))
        self.view_menu.addAction(self.act_details)
        self.view_menu.addSeparator()
        self.column_actions = {}
        for name in COLUMNS[1:]:
            x = QAction(name, self, checkable=True)
            x.setChecked(name not in self.hidden_columns)
            x.triggered.connect(lambda on, n=name: self.show_column(n, on))
            self.view_menu.addAction(x)
            self.column_actions[name] = x
        b = cmd("view", "", menu=self.view_menu, tip="Change your view.")
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        b.setIcon(icons.glyph("view", px(16), C["glyph"]))      # the mode's glyph colour (redrawn by restyle)
        b.setIconSize(QSize(px(16), px(16)))
        right.addWidget(bar)

        # --- the lists
        self.stack = QStackedWidget(central)
        self.tree = self.make_tree(COLUMNS, WIDTHS, self.widths)
        self.tree.setObjectName("programs")
        self.tree.setSortingEnabled(True)
        self.tree.sortByColumn(int(self.sort[0]), Qt.SortOrder(int(self.sort[1])))
        self.tree.header().sortIndicatorChanged.connect(self.sort_changed)
        self.tree.header().sectionResized.connect(self.width_changed)
        self.tree.header().setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.header().customContextMenuRequested.connect(
            lambda pos: self.view_menu.popup(self.tree.header().mapToGlobal(pos)))
        self.tree.itemSelectionChanged.connect(self.selection_changed)
        self.tree.itemActivated.connect(lambda *_a: self.request_uninstall())
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.context_menu)
        for name in self.hidden_columns:
            self.tree.setColumnHidden(COLUMNS.index(name), True)
        self.updates = self.make_tree(UPDATE_COLUMNS, UPDATE_WIDTHS, None)
        self.updates.setObjectName("programs")
        self.updates.setSortingEnabled(True)
        self.updates.sortByColumn(3, Qt.SortOrder.DescendingOrder)
        self.stack.addWidget(self.tree)
        self.stack.addWidget(self.updates)
        right.addWidget(self.stack, 1)
        d = QShortcut(QKeySequence(Qt.Key.Key_Delete), self.tree)
        d.setContext(Qt.ShortcutContext.WidgetShortcut)
        d.activated.connect(lambda: self.request_uninstall())
        for seq in ("Ctrl+F", "Ctrl+E", "F3"):
            s = QShortcut(QKeySequence(seq), self)
            s.activated.connect(self.focus_search)
        esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self.search)
        esc.setContext(Qt.ShortcutContext.WidgetShortcut)
        esc.activated.connect(lambda: (self.search.clear(), self.current_list().setFocus()))
        self.search.returnPressed.connect(self.search_entered)
        # Explorer's navigation keys
        for seq, slot in (("Alt+Left", self.go_back), ("Alt+Right", self.go_forward), ("Alt+Up", self.go_up),
                          ("Alt+D", self.address.start_edit), ("Ctrl+L", self.address.start_edit),
                          ("F4", self.address.start_edit), ("Back", self.go_back), ("Forward", self.go_forward)):
            s = QShortcut(QKeySequence(seq), self)
            s.activated.connect(slot)
        for lst in (self.tree, self.updates):     # Backspace in a list = Back (Explorer)
            b = QShortcut(QKeySequence(Qt.Key.Key_Backspace), lst)
            b.setContext(Qt.ShortcutContext.WidgetShortcut)
            b.activated.connect(self.go_back)
        QApplication.instance().installEventFilter(self)      # the mouse's side buttons, anywhere in the window

        # --- details bar
        det = QWidget(central)
        det.setObjectName("details")
        det.setFixedHeight(px(78))
        dh = QHBoxLayout(det)
        dh.setContentsMargins(px(14), px(8), px(14), px(8))
        dh.setSpacing(px(12))
        self.d_icon = QLabel(det)
        self.d_icon.setFixedSize(px(48), px(48))
        dh.addWidget(self.d_icon, 0, Qt.AlignmentFlag.AlignVCenter)
        dv = QVBoxLayout()
        dv.setSpacing(px(3))
        self.d_name = QLabel(det)
        self.d_name.setObjectName("dname")
        self.d_facts = QLabel(det)
        self.d_facts.setObjectName("dkey")
        self.d_link = QLabel(det)
        self.d_link.setObjectName("dval")
        self.d_link.setTextFormat(Qt.TextFormat.RichText)
        self.d_link.linkActivated.connect(self.open_link)
        self.d_warn = QLabel(det)
        self.d_warn.setObjectName("dwarn")
        for w in (self.d_name, self.d_facts, self.d_warn):
            w.setTextFormat(Qt.TextFormat.PlainText)    # program names and package texts are data, never markup
        for w in (self.d_name, self.d_facts, self.d_link, self.d_warn):
            w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.LinksAccessibleByMouse)
            dv.addWidget(w)
        dv.addStretch(1)
        dh.addLayout(dv, 1)
        right.addWidget(det)
        self.set_view("programs", first=True)
        self.update_commands()
        self.update_details()
        # Tab order: search box, left-pane links, command bar, the list (Shift+Tab backwards)
        chain = [self.search, self.link_home, self.link_updates] + [self.cmd[k] for k in ("organize", "uninstall", "repair", "view")] \
            + [self.tree, self.updates]
        for a, b in zip(chain, chain[1:] + [self.search]):      # ... and round again
            QWidget.setTabOrder(a, b)
        self.tree.setFocus()

    def make_tree(self, columns, widths, stored):
        px = self.look.px
        t = List(self)
        t.setColumnCount(len(columns))
        t.setHeaderLabels(list(columns))
        t.setRootIsDecorated(False)
        t.setUniformRowHeights(True)
        t.setItemsExpandable(False)
        t.setAllColumnsShowFocus(True)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setIconSize(QSize(px(16), px(16)))
        t.setIndentation(0)
        t.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        hd = t.header()
        hd.setSectionsMovable(False)
        hd.setStretchLastSection(True)
        hd.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        hd.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hd.setMinimumSectionSize(px(40))
        for i, w in enumerate(widths):
            t.setColumnWidth(i, int(stored[i]) if stored else px(w))
        return t

    def set_view(self, view, first=False):
        if view == self.view and not first:
            return
        self.view = view
        px = self.look.px
        if view == "updates":
            self.fill_updates()
            self.stack.setCurrentWidget(self.updates)
            self.title.setText("Installed updates")
            self.hint.setText("The package upgrades recorded in the apt history, newest first. This list is "
                              "read-only: an update is not taken back from here.")
            self.link_updates.setText("Uninstall a program")
            self.search.setPlaceholderText("Search Installed Updates")
        else:
            self.stack.setCurrentWidget(self.tree)
            self.title.setText("Uninstall or change a program")
            self.hint.setText("To uninstall a program, select it from the list and then click Uninstall, Change, or Repair.")
            self.link_updates.setText("View installed updates")
            self.search.setPlaceholderText("Search programs")
        self.address.show_place(view)
        if self.search.text():
            self.search.clear()                  # each place starts unfiltered (Explorer)
        self.paint_nav()
        self.apply_filter()
        self.update_commands()
        self.update_details()

    # ---------------------------------------------------------------- loading
    def reload(self, user=False):
        """Read what is installed again, in a worker thread."""
        if self.loading:
            self.reload_again = True
            return
        self.loading = True
        self.gen += 1
        gen, relay = self.gen, self._relay
        if user or self.inv is None:
            self.d_facts.setText("Reading the installed programs...")

        def work():
            try:
                inv = inventory.scan()
                prot = protect.Protection(inv)
                prot.read_session()
                prot.mark()
                relay.loaded.emit(gen, inv, prot, "")
            except Exception as e:                    # never kill the window over one bad read
                relay.loaded.emit(gen, None, None, repr(e))
        self.spawn(work)

    def _loaded(self, gen, inv, prot, error):
        self.loading = False
        if inv is not None and gen == self.gen:
            keep = self.selected_key()
            self.inv, self.prot = inv, prot
            self.scans += 1
            self.sims = {}
            self.populate(keep)
            self.enrich(gen)
        elif error:
            self.d_warn.setText("The installed programs could not be read: %s" % error)
        if self.reload_again:
            self.reload_again = False
            self.reload()
        if self.pending_select and self.inv is not None:
            text, self.pending_select = self.pending_select, None
            self.select_program(text)

    def enrich(self, gen):
        """Everything slow, after the list is on screen. Each result updates its rows."""
        inv, prot, relay = self.inv, self.prot, self._relay
        limit = int(settings()["max_also_removed"])
        want_system = self.show_system

        def alive():
            return gen == self.gen

        def work():
            try:
                debs = [p for p in inv.programs if p.kind == "deb" and (want_system or not p.system)]
                pub = inventory.publishers([p.packages[0] for p in debs])
                touched = []
                for p in debs:
                    o = pub.get(p.packages[0])
                    if o and inventory.origin_text(o) != p.publisher:
                        p.publisher = inventory.origin_text(o)
                        touched.append(p.key)
                inv.publishers_for_system = want_system
                relay.changed.emit(gen, touched)
                if not alive():
                    return
                chk = cpucheck.Checker()          # what a program needs that this processor lacks (read-only)
                gaps = []
                for p in inv.programs:
                    if not alive():
                        return
                    g = chk.gap(p)
                    if g != p.cpu_gap:
                        p.cpu_gap = g
                        gaps.append(p.key)
                self.cpu = {"known": chk.known(), "level": chk.level, "data_entries": len(chk.entries),
                            "ignored_entries": chk.ignored}
                if gaps:
                    relay.changed.emit(gen, gaps)
                patches = uninstall.patched_packages() if tools.have("check-patches") else {}
                base = uninstall.baseline_orphans() if tools.have("apt-get") else []
                relay.facts.emit(gen, patches, base)
                for p in inv.programs:
                    if not alive():
                        return
                    if p.system:
                        continue
                    if p.kind == "shell":
                        p.version, first = inventory.git_facts(p.path)
                        p.installed = first
                        p.size = inventory.folder_size(p.path, stop=lambda: not alive())
                        relay.changed.emit(gen, [p.key])
                    elif p.kind == "folder":
                        p.size = inventory.folder_size(p.path, stop=lambda: not alive())
                        relay.changed.emit(gen, [p.key])
                    elif p.kind == "deb" and not p.size:
                        p.size = deb_files_size(p.packages[0]) or None
                        relay.changed.emit(gen, [p.key])
                todo = [p for p in inv.programs if p.kind == "deb" and not p.system and not p.protected]

                def one(p):
                    if not alive():
                        return
                    pl = uninstall.plan(p, inv, prot, limit, patches, base)
                    relay.simulated.emit(gen, p.key, {"also": pl.also, "refused": pl.refused, "freed": pl.freed})
                with concurrent.futures.ThreadPoolExecutor(SIM_WORKERS) as pool:
                    list(pool.map(one, todo))
            except Exception as e:
                relay.changed.emit(gen, ["!" + repr(e)])
        self.spawn(work)

    def _changed(self, gen, keys):
        if gen != self.gen:
            return
        for k in keys:
            if k.startswith("!"):
                self.d_warn.setText("Some details could not be read: %s" % k[1:])
            elif k in self.rows and self.inv.by_key.get(k):
                self.fill_row(self.rows[k], self.inv.by_key[k])
        if keys:
            self.update_details()

    def _facts(self, gen, patches, base):
        if gen != self.gen:
            return
        self.patches, self.base_orphans = patches, base
        if self.after_job is not None:
            before, self.after_job = self.after_job, None
            new = [n for n in (base or []) if n not in before]
            if new:
                self.pending_leftovers = new         # shown now, or when the open dialog closes
                self.show_pending_leftovers()

    def _simulated(self, gen, key, result):
        if gen != self.gen or key not in self.rows:
            return
        self.sims[key] = result
        p = self.inv.by_key[key]
        p.also = result["also"]
        p.sim_refused = [h + " " + "; ".join(d[:3]) for h, d in result["refused"]] if not p.protected else []
        self.fill_row(self.rows[key], p)
        if key == self.selected_key():
            self.update_details()
            self.update_commands()

    # ---------------------------------------------------------------- the list
    def shown_size(self, p):
        """Size column: the program plus what the simulation removes with it."""
        if p.size is None:
            return None
        return p.size + sum(a[2] for a in (p.also or []))

    def reasons(self, p):
        """Why a row carries the shield: the protected set, or what its simulation showed."""
        return list(p.protected) or list(getattr(p, "sim_refused", []))

    def fill_row(self, it, p):
        px = self.look.px
        pm = icons.program_pixmap(p.icon, px(16), p.system)
        why = self.reasons(p)
        if why:
            pm = icons.with_shield(pm)
        if p.cpu_gap:
            pm = icons.with_cpu_gap(pm)
        it.setIcon(0, QIcon(pm))
        size = self.shown_size(p)
        texts = (p.name, p.publisher, fmt.date(p.installed) if p.installed else "",
                 fmt.size(size) if size else "", p.version)
        keys = (p.name.lower(), p.publisher.lower(), p.installed or 0.0, size or 0, p.version)
        for i, (t, k) in enumerate(zip(texts, keys)):
            it.setText(i, t)
            it.setData(i, SORT, k)
        it.setTextAlignment(3, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        tip = p.summary or ""
        if p.cpu_gap:
            tip = (tip + "\n" if tip else "") + cap(p.cpu_gap["text"])
        if why:
            tip = (tip + "\n" if tip else "") + "Protected: " + "; ".join(why)[:300]
        it.setToolTip(0, tip)

    def populate(self, keep=None):
        t = self.tree
        t.setSortingEnabled(False)
        t.clear()
        self.rows = {}
        items = []
        for p in self.inv.programs:
            it = Row()
            it.setData(0, ROLE, p.key)
            self.fill_row(it, p)
            self.rows[p.key] = it
            items.append(it)
        t.addTopLevelItems(items)
        t.setSortingEnabled(True)
        self.apply_filter()
        if keep and keep in self.rows and not self.rows[keep].isHidden():
            t.setCurrentItem(self.rows[keep])
        self.update_commands()
        self.update_details()
        if self.view == "updates":
            self.fill_updates()

    def fill_updates(self):
        t = self.updates
        t.setSortingEnabled(False)
        t.clear()
        items = []
        for u in aptlog.updates(self.inv.history if self.inv else []):
            it = Row()
            who = u["command"]
            who = "Automatic updates" if "unattended-upgrade" in who else who
            texts = (aptlog.bare(u["name"]), u["new"], u["old"], fmt.date(u["when"]) if u["when"] else "", who)
            keys = (texts[0].lower(), u["new"], u["old"], u["when"] or 0.0, who.lower())
            for i, (x, k) in enumerate(zip(texts, keys)):
                it.setText(i, x)
                it.setData(i, SORT, k)
            it.setIcon(0, QIcon(icons.program_pixmap("", self.look.px(16), True)))
            items.append(it)
        t.addTopLevelItems(items)
        t.setSortingEnabled(True)

    def apply_filter(self, *_a):
        needle = self.search.text().strip().lower()
        if self.view == "updates":
            for i in range(self.updates.topLevelItemCount()):
                it = self.updates.topLevelItem(i)
                it.setHidden(bool(needle) and not any(needle in it.text(c).lower() for c in range(5)))
            self.update_details()
            return
        if self.inv is None:
            return
        for p in self.inv.programs:
            it = self.rows.get(p.key)
            if it is None:
                continue
            show = p.key in self.forced or (self.show_system if p.system else
                                            (self.show_tools or self.show_system) if p.tool else True)
            if show and needle:
                show = needle in p.name.lower() or needle in p.publisher.lower() or \
                    any(needle in n for n in p.packages)
            it.setHidden(not show)
        cur = self.tree.currentItem()
        if cur is not None and cur.isHidden():
            self.tree.setCurrentItem(None)
            self.tree.clearSelection()
        self.update_details()
        self.update_commands()

    def visible_programs(self):
        if self.inv is None:
            return []
        return [p for p in self.inv.programs if p.key in self.rows and not self.rows[p.key].isHidden()]

    def selected_key(self):
        if self.view != "programs":
            return None
        it = self.tree.currentItem()
        return it.data(0, ROLE) if it is not None and it.isSelected() and not it.isHidden() else None

    def selected(self):
        k = self.selected_key()
        return self.inv.by_key.get(k) if k and self.inv else None

    def selection_changed(self):
        self.update_commands()
        self.update_details()

    def can_repair(self, p):
        if p is None or p.kind != "deb" or len(p.packages) != 1 or p.protected or self.inv is None:
            return False
        k = self.inv.pkgs.get(p.packages[0])
        return k is not None and uninstall.cached_deb(k) is not None

    def update_commands(self):
        p = self.selected()
        busy = self.planning is not None or self.job is not None
        self.cmd["uninstall"].setEnabled(p is not None and not busy)
        self.cmd["uninstall"].setVisible(self.view == "programs")
        self.cmd["repair"].setVisible(self.view == "programs" and self.can_repair(p))
        self.cmd["repair"].setEnabled(not busy)

    def paint_nav(self):
        """Which arrows work, and their glyphs coloured from the table (again on every mode change)."""
        px = self.look.px
        up = navbar.parent(self.view)
        self.nav["back"].setEnabled(self.history.can_back())
        self.nav["forward"].setEnabled(self.history.can_forward())
        self.nav["recent"].setEnabled(len(self.history.items) > 1)
        self.nav["up"].setEnabled(bool(up) and (up in navbar.OWN or self.address.can_leave))
        self.nav["up"].setToolTip('Up to "%s" (Alt + Up Arrow)' % navbar.title(up) if up else "Up")
        for k in ("back", "forward", "up"):
            b = self.nav[k]
            b.setIcon(icons.glyph(k, px(16), C["glyph"] if b.isEnabled() else C["glyph_dim"]))
        r = self.nav["recent"]
        r.setIcon(icons.glyph("down", px(16), C["glyph"] if r.isEnabled() else C["glyph_dim"]))

    # ---------------------------------------------------------------- navigation
    def current_list(self):
        return self.updates if self.view == "updates" else self.tree

    def go(self, place, record=True):
        """Go to a place: this window's own views change in place (and enter the history); a
        Control Panel place opens the Control Panel window at that page."""
        if place in navbar.OWN:
            if record:
                self.history.visit(place)
            self.set_view(place)
            self.paint_nav()
            return True
        args = navbar.control_args(place)
        cmd = self.control_command(*args) if args else None
        return self.launch(cmd) if cmd else False

    def go_back(self):
        if self.history.can_back():
            self.go(self.history.back(), record=False)

    def go_forward(self):
        if self.history.can_forward():
            self.go(self.history.forward(), record=False)

    def go_up(self):
        up = navbar.parent(self.view)
        if up and self.nav["up"].isEnabled():
            self.go(up)

    def recent_menu(self):
        m = QMenu(self)
        for index, place in self.history.recent()[:9]:
            a = m.addAction(navbar.amp(navbar.title(place)))
            a.setCheckable(True)
            a.setChecked(index == self.history.i)
            a.triggered.connect(lambda _c=False, k=index: self.go(self.history.jump(k), record=False))
        self.menu = m
        b = self.nav["recent"]
        m.popup(b.mapToGlobal(b.rect().bottomLeft()))
        return m

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.MouseButtonPress and ev.button() in (Qt.MouseButton.BackButton, Qt.MouseButton.ForwardButton) \
                and isinstance(obj, QWidget) and obj.window() is self and self.dialog is None:
            self.go_back() if ev.button() == Qt.MouseButton.BackButton else self.go_forward()
            return True
        return False

    def go_typed(self, text):
        """A path typed into the address bar."""
        hit = navbar.resolve(text)
        if hit is None or (hit[0] == "place" and hit[1] not in navbar.OWN and not self.address.can_leave):
            self.open_dialog(dialogs.MessageDialog(
                self, self.look, "Cannot find \u201c%s\u201d." % text,
                texts=("Check the spelling and try again. The address bar takes a place such as "
                       "Control Panel\\Programs\\Uninstall a program, Installed Updates or appwiz.cpl, "
                       "or a folder.",), kind="notfound"))
            return False
        if hit[0] == "folder":
            opener = tools.tool("xdg-open")
            return self.launch([opener, hit[1]]) if opener else False
        return self.go(hit[1])

    def search_entered(self):
        """Enter in the search box: the list takes the focus at its first match."""
        lst = self.current_list()
        for i in range(lst.topLevelItemCount()):
            it = lst.topLevelItem(i)
            if not it.isHidden():
                if lst.currentItem() is None or lst.currentItem().isHidden():
                    lst.setCurrentItem(it)
                break
        lst.setFocus()

    def restyle(self):
        """Called after the colour table changed: redraw every glyph and coloured text; the
        list, its selection, sort and scroll position stay as they are."""
        self.search_glyph.setIcon(icons.glyph("search", self.look.px(16), C["glyph_faint"]))
        self.cmd["view"].setIcon(icons.glyph("view", self.look.px(16), C["glyph"]))
        self.address.restyle()
        self.paint_nav()
        self.update_details()
        self.update()

    def update_details(self):
        px = self.look.px
        if self.view == "updates":
            n = sum(1 for i in range(self.updates.topLevelItemCount()) if not self.updates.topLevelItem(i).isHidden())
            self.d_icon.setPixmap(icons.app_icon().pixmap(QSize(px(48), px(48))))
            self.d_name.setText("Currently installed updates")
            self.d_facts.setText("%s update%s installed" % (fmt.num(n), "" if n == 1 else "s"))
            self.d_link.setText("")
            self.d_warn.setText("")
            return
        p = self.selected()
        if p is None:
            vis = self.visible_programs()
            total = sum(self.shown_size(q) or 0 for q in vis)
            self.d_icon.setPixmap(icons.app_icon().pixmap(QSize(px(48), px(48))))
            self.d_name.setText("Currently installed programs   Total size: %s" % (fmt.size(total) if total else "0 bytes")
                                if self.inv is not None else "Currently installed programs")
            if self.inv is not None:
                self.d_facts.setText("%s program%s installed" % (fmt.num(len(vis)), "" if len(vis) == 1 else "s"))
            self.d_link.setText("")
            self.d_warn.setText("")
            return
        pm = icons.program_pixmap(p.icon, px(48), p.system)
        why = self.reasons(p)
        pm = icons.with_shield(pm) if why else pm
        self.d_icon.setPixmap(icons.with_cpu_gap(pm) if p.cpu_gap else pm)
        self.d_name.setText("%s   %s" % (p.name, p.publisher) if p.publisher else p.name)
        size = self.shown_size(p)
        what = "Tool you installed" if p.tool else "System component" if p.system and p.kind == "deb" else inventory.KIND_TEXT[p.kind]
        if p.kind == "deb":
            what += ": package %s" % ", ".join(p.packages)
        facts = []
        if p.version:
            facts.append("Product version: %s" % p.version)
        if size:
            facts.append("Size: %s" % fmt.size(size))
        if p.also:
            facts.append("with %d other package%s" % (len(p.also), "" if len(p.also) == 1 else "s"))
        facts.append(what)
        self.d_facts.setText("     ".join(facts))
        # d_link is rich text: the package's own texts are escaped (a homepage or summary with <, > or
        # & is shown as it is, never as markup); only http(s) homepages become a link
        if p.homepage and p.homepage.startswith(("http://", "https://")):
            self.d_link.setText('<span style="color:%s">Help link:</span> <a style="color:%s" href="%s">%s</a>'
                                % (C["text_dim"], C["link"], html.escape(p.homepage, quote=True),
                                   html.escape(p.homepage, quote=False)))
        elif p.homepage:
            self.d_link.setText('<span style="color:%s">Help link:</span> %s' % (C["text_dim"], html.escape(p.homepage)))
        else:
            self.d_link.setText(html.escape(p.summary[:160]) if p.summary else "")
        warn, tips = [], list(why)
        if p.cpu_gap:
            warn.append(cap(p.cpu_gap["text"]))
            tips.insert(0, "%s (%s)" % (cap(p.cpu_gap["text"]), p.cpu_gap["why"]))
        if why:
            warn.append("Protected: " + "; ".join(why))
        self.d_warn.setText("     ".join(warn)[:400])
        self.d_warn.setToolTip("\n".join(tips))

    def sort_changed(self, col, order):
        self.sort = [int(col), int(order.value if hasattr(order, "value") else order)]

    def width_changed(self, *_a):
        self.widths = [self.tree.columnWidth(i) for i in range(5)]

    def show_column(self, name, on):
        self.tree.setColumnHidden(COLUMNS.index(name), not on)
        self.hidden_columns = [n for n in COLUMNS[1:] if self.tree.isColumnHidden(COLUMNS.index(n))]
        self.column_actions[name].setChecked(on)

    def focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    def context_menu(self, pos):
        it = self.tree.itemAt(pos)
        if it is None:
            return
        self.tree.setCurrentItem(it)
        m = QMenu(self)
        a = m.addAction("&Uninstall", lambda: self.request_uninstall())
        m.setDefaultAction(a)
        if self.can_repair(self.selected()):
            m.addAction("&Repair", lambda: self.request_uninstall(action="repair"))
        self.menu = m
        m.popup(self.tree.viewport().mapToGlobal(pos))

    def region_changed(self, *_a):
        self.region_changes += 1
        if self.inv is not None:
            for p in self.inv.programs:
                if p.key in self.rows:
                    self.fill_row(self.rows[p.key], p)
        if self.view == "updates":
            self.fill_updates()
        self.update_details()

    # ---------------------------------------------------------------- settings (menu and --set: one path)
    def apply_setting(self, key, value):
        config.merge_write(wire.settings_file(), {key: value})
        if key == "show_tools":
            self.show_tools = bool(value)
            self.act_tools.setChecked(self.show_tools)
            self.apply_filter()
        elif key == "show_system":
            self.show_system = bool(value)
            self.act_system.setChecked(self.show_system)
            self.apply_filter()
            if self.show_system and self.inv is not None and not getattr(self.inv, "publishers_for_system", False):
                self.system_publishers()
        elif key == "max_also_removed" and self.inv is not None:
            self.reload()

    def system_publishers(self):
        gen, inv, relay = self.gen, self.inv, self._relay
        inv.publishers_for_system = True

        def work():
            debs = [p for p in inv.programs if p.kind == "deb" and p.system]
            pub = inventory.publishers([p.packages[0] for p in debs])
            touched = []
            for p in debs:
                o = pub.get(p.packages[0])
                if o and inventory.origin_text(o) != p.publisher:
                    p.publisher = inventory.origin_text(o)
                    touched.append(p.key)
            relay.changed.emit(gen, touched)
        self.spawn(work)

    # ---------------------------------------------------------------- other programs
    def control_command(self, *args):
        """The Control Panel (Settings `--control ...`), through nfua_common.apps (its new command,
        else its old one); None when Settings is not installed. In a sandbox only the throwaway
        home's ~/.local/bin counts, never a real installed copy."""
        env = {"HOME": tools.HOME, "PATH": os.pathsep} if tools.SANDBOX else dict(os.environ, HOME=tools.HOME)
        return apps.run_args("nfua-settings", *(args or ("--control", "home")), environ=env)

    def launch(self, argv):
        self.launched.append(list(argv))
        try:
            restart.launch(argv, drop_prefixes=("NFUA_PROGRAMS_",) if not tools.SANDBOX else ())
            return True
        except OSError as e:
            self.d_warn.setText("Could not start %s: %s" % (argv[0], e))
            return False

    def open_link(self, url):
        opener = tools.tool("xdg-open")
        if opener and url.startswith(("http://", "https://")):
            self.launch([opener, url])

    def open_log_folder(self):
        opener = tools.tool("xdg-open")
        os.makedirs(uninstall.log_dir(), exist_ok=True)
        if opener:
            self.launch([opener, uninstall.log_dir()])

    # ---------------------------------------------------------------- uninstalling
    def open_dialog(self, dlg):
        self.dialog = dlg
        dlg.finished.connect(lambda _r, d=dlg: self._dialog_closed(d))
        dlg.open()
        return dlg

    def _dialog_closed(self, dlg):
        if self.dialog is dlg:
            self.dialog = None
        dlg.deleteLater()
        self.update_commands()
        QTimer.singleShot(0, self.show_pending_leftovers)

    def request_uninstall(self, program=None, action="uninstall"):
        """Uninstall (or Repair) the selected program: SIMULATE first, in a worker thread, then
        show the confirmation with everything the simulation lists, or the refusal."""
        p = program or self.selected()
        if p is None or self.planning is not None or self.job is not None or self.dialog is not None or self.inv is None:
            return False
        if action == "repair" and not self.can_repair(p):
            return False
        self.planning = p.key
        self.update_commands()
        self.d_facts.setText("Checking what %s %s would change (simulation only)..."
                             % ("repairing" if action == "repair" else "uninstalling", p.name))
        gen, relay = self.gen, self._relay
        make = self.planner(p, action)

        def work():
            try:
                pl = make()
            except Exception as e:
                pl = uninstall.Plan(p)
                pl.refused.append(("The check failed.", [repr(e)]))
            relay.planned.emit(gen, pl, action)
        self.spawn(work)
        return True

    def planner(self, p, action):
        inv, prot, patches, base = self.inv, self.prot, self.patches, self.base_orphans
        limit = int(settings()["max_also_removed"])
        if action == "repair":
            return lambda: uninstall.repair_plan(p, inv, prot, patches)
        return lambda: uninstall.plan(p, inv, prot, limit, patches, base)

    def _planned(self, gen, pl, action):
        self.planning = None
        self.update_commands()
        self.update_details()
        if self.closing:
            return
        # A list refresh in between does not drop the answer: the plan is shown, and the job
        # repeats the simulation right before it runs anyway.
        if not pl.ok:
            self.open_dialog(dialogs.RefuseDialog(self, self.look, pl, "repaired" if action == "repair" else "uninstalled"))
            return
        dlg = dialogs.ConfirmDialog(self, self.look, pl, repair=action == "repair")
        dlg.confirmed.connect(lambda purge, pl=pl, action=action: QTimer.singleShot(0, lambda: self.start_job(pl, purge, action)))
        self.open_dialog(dlg)

    def start_job(self, pl, purge, action):
        if pl.handoff:
            allowed, why = tools.may_change()
            if not allowed:
                text, lines = "Nothing was started: %s." % why, []
            elif self.launch(pl.handoff):
                text = "%s was started." % ("Steam" if pl.kind == "steam" else "The program's own uninstaller")
                lines = [" ".join(pl.handoff), "Press F5 here when it has finished."]
            else:
                text, lines = "The uninstaller could not be started.", [" ".join(pl.handoff)]
            self.last_result = {"ok": allowed, "text": text, "program": pl.program.key}
            self.open_dialog(dialogs.MessageDialog(self, self.look, text, lines=lines, kind="handoff"))
            return
        dlg = dialogs.ProgressDialog(self, self.look, pl, self.planner(pl.program, action), purge, action)
        self.job = dlg
        dlg.job_done.connect(lambda ok, text, pl=pl, d=dlg: self._job_done(ok, text, pl, d))
        self.open_dialog(dlg)
        self.update_commands()

    def _job_done(self, ok, text, pl, dlg):
        self.job = None
        self.last_result = {"ok": ok, "text": text, "program": pl.program.key,
                            "log": dlg.log.path if dlg.log is not None else None, "commands": dlg.commands}
        if dlg.state != "cancelled" and dlg.commands:
            if ok and pl.kind == "deb":
                self.after_job = set(self.base_orphans or [])
            self.reload()                      # the list follows what really happened, also after a failure
        self.update_commands()

    def show_pending_leftovers(self):
        if self.pending_leftovers and self.dialog is None and not self.closing:
            names, self.pending_leftovers = self.pending_leftovers, None
            self.leftovers(names)

    def leftovers(self, names):
        dlg = dialogs.MessageDialog(
            self, self.look,
            "%d automatically installed package%s no longer needed by anything." % (len(names), " is" if len(names) == 1 else "s are"),
            texts=["They were NOT removed. You can leave them, or review and remove them as a separate, confirmed step."],
            lines=names, buttons=(("review", "Review and remove..."), ("close", "Close")), kind="leftovers")
        dlg.chosen.connect(lambda key, names=list(names): key == "review" and QTimer.singleShot(0, lambda: self.remove_group(names)))
        self.open_dialog(dlg)

    def remove_group(self, names):
        names = [uninstall.norm(n, self.inv.pkgs) for n in names]
        names = [n for n in names if n in self.inv.pkgs]
        if not names:
            return
        if len(names) == 1:
            p = self.inv.by_key.get("deb:" + names[0])
        else:
            p = inventory.Program("group:" + ",".join(names), "deb", "%d packages that are no longer needed" % len(names),
                                  packages=names, system=True)
        if p is not None:
            self.request_uninstall(p)

    # ---------------------------------------------------------------- for the socket / tests
    def select_program(self, text):
        if self.inv is None:
            self.pending_select = text
            return "OK loading"
        p = self.inv.find(text)
        if p is None:
            return "ERR no installed program matches %r" % text
        self.go("programs")
        if self.search.text():
            self.search.clear()
        it = self.rows[p.key]
        if it.isHidden():                    # a tool or a system component: show this one row
            self.forced.add(p.key)
            self.apply_filter()
        self.tree.setCurrentItem(it)
        self.tree.scrollToItem(it, QAbstractItemView.ScrollHint.PositionAtCenter)
        self.tree.setFocus()
        return "OK " + p.name

    def status(self):
        st = {"visible": self.isVisible(), "view": self.view, "scans": self.scans, "loading": self.loading,
              "search": self.search.text(), "show_tools": self.show_tools, "show_system": self.show_system,
              "busy": self.planning is not None or self.job is not None,
              "simulated": len(self.sims), "read_only": tools.may_change()[1] or False,
              "region": {k: v for k, v in fmt.region().items() if k in ("numbers", "dates")}}
        if self.inv is not None:
            st.update(self.inv.counts())
            st["shown"] = len(self.visible_programs())
            p = self.selected()
            st["selected"] = {"key": p.key, "name": p.name, "protected": bool(self.reasons(p)),
                              "cpu_gap": p.cpu_gap["text"] if p.cpu_gap else None} if p else None
            st["cpu"] = dict(self.cpu or {}, gaps=sorted(q.key for q in self.inv.programs if q.cpu_gap))
            st["protected_set"] = self.prot.summary()
        if self.dialog is not None:
            st["dialog"] = {"kind": self.dialog.kind, "program": getattr(getattr(self.dialog, "plan", None), "title", None),
                            "state": getattr(self.dialog, "state", None)}
        else:
            st["dialog"] = None
        st["last_result"] = self.last_result
        st.update(theme.status_fields("apps", has_light=True))
        return st

    def save_state(self):
        now = dict(self.state())
        g = qws.save(self, self.track)
        if g:
            now["geometry"] = g
        try:
            self.since = config.save_changes(wire.state_file(), now, self.since, replace_broken=True)
        except OSError:
            pass

    def closeEvent(self, ev):
        if self.job is not None and self.job.state in ("checking", "running"):
            ev.ignore()                      # a job is never left alone: cancel it (while it still
            self.job.reject()                # checks) or wait for the package tool to finish
            return
        self.closing = True
        self.gen += 1                        # workers stop at their next step
        self.save_state()
        fmt.off_change(self.region_changed)
        super().closeEvent(ev)
        self.left.emit()


def cap(text):
    return text[:1].upper() + text[1:]


def deb_files_size(name):
    """Bytes of a package's files, for the few packages that do not state an Installed-Size."""
    total = 0
    base = tools.sys_path("/var/lib/dpkg/info/")
    for cand in (name, name.split(":", 1)[0]):
        try:
            with open(base + cand + ".list", encoding="utf-8", errors="replace") as f:
                for line in f:
                    try:
                        st = os.lstat(tools.sys_path(line.rstrip("\n")))
                    except OSError:
                        continue
                    if not os.path.isdir(tools.sys_path(line.rstrip("\n"))) or os.path.islink(tools.sys_path(line.rstrip("\n"))):
                        total += st.st_size
            return total
        except OSError:
            continue
    return total


def build(scale_factor=None):
    app = QApplication.instance()
    if app is None:
        with widgets.plain_platform_theme():
            app = QApplication([APP])
    app.setApplicationName(APP)
    app.setApplicationDisplayName("")
    app.setDesktopFileName(APP)
    if not getattr(app, "_nfua_common_accesskey_style", None):
        accesskeys.install(app)                 # access-key underlines only while Alt is used
    s = scale_factor or scale.app_scale(APP)
    if not s or s < 1:
        s = 1.0
    look = Look(s)
    app.setFont(look.font())
    holder = {"win": None}

    def restyle(colours, mode):           # the ONE place that applies colours
        looks.set_mode(mode)
        app.setStyleSheet(look.qss())
        if holder["win"] is not None:
            holder["win"].restyle()

    stop = qmode.follow(app, restyle, which="apps", colours=looks.table)
    app.setWindowIcon(icons.app_icon())
    win = Window(look)
    holder["win"] = win
    win.stop_theme = stop
    return app, win


_KEEP = []          # Qt objects held until the process ends (see main)


def command_handler(win):
    """What the window answers on its command socket."""
    def do(name, arg):
        if name == "refresh":
            win.reload(user=True)
        return None

    def command(line, pid):
        r = cli.serve_hook(line, KEYS, settings=lambda: config.read(wire.settings_file()),
                           apply=win.apply_setting, state=win.status, do=do)
        if r is not None:
            return r
        if win.closing and (line == "SHOW" or line.startswith("SELECT\t")):
            return "BUSY closing"        # never show a window that is leaving: the caller starts a new one
        if line == "SHOW":
            widgets.raise_window(win)
            return "OK"
        if line.startswith("SELECT\t"):
            widgets.raise_window(win)
            return win.select_program(line[7:])
        if line == "QUIT":
            if win.job is not None and win.job.state in ("checking", "running"):
                return "ERR an uninstall is running"
            return "OK", win.close
        return None
    return command


def main(select=None):
    line = "SELECT\t" + select if select else "SHOW"
    end = time.monotonic() + 12
    while True:
        lock = instance.lock(APP)
        if lock is not None:
            break
        # Another copy holds the lock: it is starting (give it the request), or it is leaving
        # (it answers BUSY, or nothing at all: wait for its lock and become the window).
        r = instance.ask(SOCK, line, timeout=2)
        if r and not r.startswith("BUSY"):
            return 0 if not r.startswith("ERR") else 1
        if time.monotonic() >= end:
            return 1
        time.sleep(0.1)
    app, win = build()
    win.left.connect(app.quit, Qt.ConnectionType.QueuedConnection)     # closed is closed

    command = command_handler(win)
    server = QtLineServer(SOCK, command, parent=app)
    server.listen()
    if select:
        win.pending_select = select
    win.show()
    widgets.raise_window(win)
    win.tree.setFocus()
    win.reload()
    QTimer.singleShot(0, lambda: app.setFont(win.look.font()))      # qt6ct re-applies its font
    app.exec()
    server.close()
    # Shutdown order: the window is closed and its state saved; now the workers (a scan, the
    # background simulations) are told to stop and waited for, and only then does the program
    # leave. run.py leaves through os._exit, so Qt is never taken apart under a live thread.
    try:
        os.close(lock)                 # a new start in this last second becomes the new window
    except OSError:
        pass
    win.stop_workers()
    # Nothing of Qt may be freed on the way out: when this function's frame is cleared, Python
    # would drop the application object before the window, and sip then touches a dead object
    # (a native crash at exit, seen in 8 of 40 quick start-and-quit runs). The objects stay
    # referenced until run.py leaves through os._exit.
    _KEEP.extend([app, win, server, command])
    return 0
