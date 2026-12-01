"""The Services window (PyQt6), started by run.py with Qt's own scaling off.

Like services.msc: the console tree (Services (Local) = the system manager, Services (User) =
your own user manager, and under it this shell's services), the middle with the Extended /
Standard tabs (Extended: the selected service's name, its Start / Stop / Pause / Resume /
Restart links and description on the left of the list), the Actions pane on the right.

Following changes without polling: the managers' UnitNew / UnitRemoved / UnitFilesChanged /
Reloading / JobRemoved signals and PropertiesChanged of the services (Gio, after Subscribe).
Every read and every change runs in a worker thread; a change waits for polkit's own prompt
there (system services) while the "Service Control" window shows what is happening."""

import json
import os
import sys
import threading
import time

from PyQt6.QtCore import QObject, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QActionGroup, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QHBoxLayout, QLabel, QMainWindow, QMenu,
                             QPushButton, QScrollArea, QSplitter, QTabBar, QToolBar, QToolButton, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget)

from nfua_common import brand, cli, config, instance, paths, scale
from nfua_common.qt import about, accesskeys, filedialog, leave, widgets
from nfua_common.qt import mode as qmode
from nfua_common.qt import winstate as qws
from nfua_common.qt.instance import QtLineServer

import wire  # noqa: F401  (the library is found by run.py / the tests first)
import dialogs
import icons
import look as looks
import model
import sysbus
from look import Look

APP = wire.APP
TITLE = "Services"
SOCK = instance.socket_path(APP)
ROLE = Qt.ItemDataRole.UserRole
DEFAULTS = {"theme": "follow", "actions_pane": True, "view": "extended"}
KEYS = {"theme": cli.Word("follow", ("follow", "dark", "light"),
                          "View > Theme: follow the shell (apps key), or pin Dark / Light"),
        "actions_pane": cli.Bool(True, "View > Action Pane: the Actions pane on the right"),
        "view": cli.Word("extended", ("extended", "standard"), "the Extended / Standard tab under the list"),
        "refresh": cli.Action("read every service again (Refresh)")}
COLUMNS = ("Name", "Description", "Status", "Startup Type", "Log On As")
NODES = (("system", "Services (Local)"), ("user", "Services (User)"), ("shell", "This shell's services"))
VERBS = {"start": "start", "stop": "stop", "restart": "restart", "pause": "pause", "resume": "resume",
         "startup": "change the startup type of", "recovery": "change the recovery settings of"}
LINKS = (("stop", "Stop"), ("pause", "Pause"), ("restart", "Restart"), ("start", "Start"), ("resume", "Resume"))


def settings_path():
    return paths.config_dir(wire.FILES, "settings.json")


def state_path():
    return paths.config_dir(wire.FILES, "state.json")


class FrameFit(qws.Remembered):
    """The library's fit of the WHOLE frame (title bar included) into the work area right after the
    window manager frames a window (nfua_common.qt.winstate.Remembered.fit_frame), without its
    saving: this app keeps its place in its own state file. The default 1280 x 720 window on a
    1366 x 768 screen at 100 % had its bottom edge (or its title bar) off the screen (X5).
    Library candidate: winstate.fit_after_show(window, first_open=False)."""

    def __init__(self, window, first_open=False):
        super().__init__(window, None, None, None, False, first_open=first_open)

    def __call__(self):
        return None


class _Relay(QObject):
    scanned = pyqtSignal(object)
    unit = pyqtSignal(object)
    done = pyqtSignal(object)
    bus = pyqtSignal(str, str, str)


class SortItem(QTreeWidgetItem):
    def __lt__(self, other):
        col = self.treeWidget().sortColumn() if self.treeWidget() else 0
        a, b = self.text(col).lower(), other.text(col).lower()
        if a == b:
            return self.text(0).lower() < other.text(0).lower()
        if col == 2:                         # Status: Running before blank, as the classic console sorts
            return (a == "", a) < (b == "", b)
        return a < b


class ActionsPane(QWidget):
    """The Actions pane: a title, then sections of clickable rows."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("actionsPane")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(0)
        t = QLabel("Actions")
        t.setObjectName("actionsTitle")
        self.lay.addWidget(t)
        self.body = QVBoxLayout()
        self.body.setSpacing(0)
        self.lay.addLayout(self.body)
        self.lay.addStretch(1)
        self.collapsed = set()
        self.rows = {}

    def set_sections(self, sections):
        while self.body.count():
            w = self.body.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.rows = {}
        px = self.win.look.px
        for title, items in sections:
            # X3: a section is titled with the selected service's own name ("A & B" stays text)
            h = QPushButton(("▸  " if title in self.collapsed else "▾  ") + title.replace("&", "&&"))
            h.setObjectName("sectionHead")
            h.setFlat(True)
            h.clicked.connect(lambda _c=False, t=title: self._toggle(t))
            self.body.addWidget(h)
            if title in self.collapsed:
                continue
            for key, text, icon_name, enabled in items:
                b = QToolButton()
                b.setObjectName("action")
                b.setProperty("key", key)
                b.setText(text)
                if icon_name:
                    b.setIcon(icons.icon(icon_name, px(16)))
                b.setIconSize(QSize(px(16), px(16)))
                b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
                b.setSizePolicy(b.sizePolicy().horizontalPolicy().Expanding, b.sizePolicy().verticalPolicy())
                b.setEnabled(enabled)
                b.setAutoRaise(True)
                b.clicked.connect(lambda _c=False, k=key: self.win.do_action(k))
                self.body.addWidget(b)
                self.rows[key] = b

    def _toggle(self, title):
        self.collapsed ^= {title}
        self.win.update_actions()


class Extended(QWidget):
    """The left part of the Extended view: the selected service, its links, its description."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("extended")
        px = win.look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(10), px(10), px(10), px(10))
        lay.setSpacing(px(6))
        self.name = QLabel("")
        self.name.setObjectName("extName")
        self.name.setWordWrap(True)
        lay.addWidget(self.name)
        self.links = {}
        for key, verb in LINKS:
            lab = QLabel()
            lab.setObjectName("extLink")
            lab.setProperty("key", key)
            lab.setTextFormat(Qt.TextFormat.RichText)
            lab.linkActivated.connect(lambda _h, k=key: self.win.do_action(k))
            lay.addWidget(lab)
            self.links[key] = lab
        lay.addSpacing(px(8))
        self.desc_head = QLabel("Description:")
        self.desc_head.setObjectName("extText")
        lay.addWidget(self.desc_head)
        self.desc = QLabel("")
        self.desc.setObjectName("extText")
        self.desc.setWordWrap(True)
        self.desc.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.desc)
        self.prot = QLabel("")
        self.prot.setObjectName("protected")
        self.prot.setWordWrap(True)
        lay.addWidget(self.prot)
        lay.addStretch(1)
        self.setFixedWidth(px(230))

    def show_service(self, s):
        if s is None:
            self.name.setText("Select an item to view its description.")
            self.name.setObjectName("extText")
            self.name.setStyleSheet("")
            for lab in self.links.values():
                lab.hide()
            self.desc_head.hide()
            self.desc.hide()
            self.prot.hide()
            return
        self.name.setObjectName("extName")
        self.name.setStyleSheet("")
        self.name.setText(s.display)
        al = s.allowed()
        for key, verb in LINKS:
            lab = self.links[key]
            ok = al[key][0]
            lab.setText('<a href="%s" style="color:%s">%s</a> the service' % (key, looks.C["link"], verb))
            lab.setVisible(ok)
        self.desc_head.show()
        self.desc.show()
        text = model.long_text(s)
        if s.description and s.description != s.display:
            text = (text + "\n\n" if text else "") + s.description
        self.desc.setText((text + "\n\n" if text else "") + "Unit: %s" % s.name)
        notes = []
        if s.protected:
            notes.append("Warning: %s." % s.protected)
        if s.blocks:
            notes.append("Not offered (%s): it would break the running session at once." % ", ".join(sorted(s.blocks)))
        self.prot.setVisible(bool(notes))
        self.prot.setText("\n\n".join(notes))


class Services(QMainWindow):
    def __init__(self, look, cfg):
        super().__init__()
        self.look = look
        self.cfg = cfg
        self.setWindowTitle(TITLE)
        self.setObjectName(APP)
        self.managers = {k: sysbus.Manager(k) for k in sysbus.SCOPES}
        self.changes = model.Changes(self.managers)
        self.scan = model.Scan()
        self.node = "system"
        self.scans = 0
        self.events = 0
        self.scanning = False
        self.again = False
        # Every read (a scan or one service) gets a number when it starts. An answer older than what is
        # shown is dropped: a slow read must not bring back a service's state from before a newer scan,
        # a newer read of that service or a finished change (the list row, self.scan and an open
        # Properties dialog would all show the old state until the next signal).
        self.read_seq = 0
        self.scan_gen = 0           # the number of the scan on screen
        self.unit_gen = {}          # service id -> no answer for it older than this number is shown
        self.busy = {}              # (service id, change number) -> Progress dialog: one per change, so two at
        self.change_no = 0          # once on one service (Startup type + Recovery in one Apply) each close their own
        self.dialogs = []
        self.messages = []          # every message shown (tests, --status)
        self.workers = []
        self.subs = []
        self._relay = _Relay()
        self._relay.scanned.connect(self._scanned)
        self._relay.unit.connect(self._unit_read)
        self._relay.done.connect(self._done)
        self._relay.bus.connect(self._bus_event)
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(int(os.environ.get("NFUA_SERVICES_DEBOUNCE_MS") or 300))
        self.debounce.timeout.connect(self.rescan)
        self.pending_units = set()
        self.unit_timer = QTimer(self)
        self.unit_timer.setSingleShot(True)
        self.unit_timer.setInterval(120)
        self.unit_timer.timeout.connect(self._read_pending)
        self.build_ui()
        st = config.read(state_path())
        qws.restore(self, st.get("geometry"), default=(look.px(1280), look.px(720)))
        self.track = qws.NormalTracker(self)
        self.fitter = FrameFit(self, first_open=not st.get("geometry"))

    # ---------------------------------------------------------------- UI
    def build_ui(self):
        px = self.look.px
        a = self.acts = {}

        def act(key, text, slot=None, shortcut=None, icon=None, checkable=False):
            x = QAction(text, self)
            if slot:
                x.triggered.connect(slot)
            if shortcut:
                x.setShortcut(QKeySequence(shortcut))
            if icon:
                x.setIcon(icons.icon(icon, px(16)))
                x.setData(icon)
            x.setCheckable(checkable)
            a[key] = x
            return x

        act("exit", "E&xit", self.close)
        for key, text, icon in (("start", "&Start", "start"), ("stop", "St&op", "stop"), ("pause", "&Pause", "pause"),
                                ("resume", "Res&ume", "resume"), ("restart", "R&estart", "restart"),
                                ("properties", "P&roperties", "properties")):
            act(key, text, lambda _c=False, k=key: self.do_action(k), icon=icon)
        act("refresh", "Re&fresh", lambda: self.rescan(user=True), icon="refresh")
        act("export", "Export &List...", lambda: self.do_action("export"), icon="export")
        act("help", "&Help Topics", self.about, icon="help")
        act("about", "&About Services", self.about)
        act("back", "Back", icon="back")
        act("forward", "Forward", icon="forward")
        a["back"].setEnabled(False)
        a["forward"].setEnabled(False)
        act("tree", "Show/Hide Console Tree", self.toggle_tree, icon="tree", checkable=True)
        act("pane", "&Action Pane", lambda c: self.set_actions_pane(c), icon="pane", checkable=True)
        a["tree"].setChecked(True)
        a["pane"].setChecked(bool(self.cfg.data.get("actions_pane", True)))
        g = QActionGroup(self)
        for key, text in (("follow", "&Follow the Shell"), ("dark", "&Dark"), ("light", "&Light")):
            x = act("theme_" + key, text, lambda _c=False, k=key: self.set_theme(k), checkable=True)
            g.addAction(x)
        gv = QActionGroup(self)
        for key, text in (("extended", "&Extended"), ("standard", "&Standard")):
            x = act("view_" + key, text, lambda _c=False, k=key: self.set_view(k), checkable=True)
            gv.addAction(x)
        self.sync_checks()

        mb = self.menuBar()
        m = mb.addMenu("&File")
        m.addAction(a["exit"])
        self.action_menu = mb.addMenu("&Action")
        self.action_menu.aboutToShow.connect(lambda: self.fill_menu(self.action_menu))
        self.fill_menu(self.action_menu)
        m = mb.addMenu("&View")
        m.addAction(a["view_extended"])
        m.addAction(a["view_standard"])
        m.addSeparator()
        m.addAction(a["pane"])
        tm = m.addMenu("&Theme")
        for k in ("follow", "dark", "light"):
            tm.addAction(a["theme_" + k])
        m.addSeparator()
        m.addAction(a["refresh"])
        m = mb.addMenu("&Help")
        m.addAction(a["help"])
        m.addSeparator()
        m.addAction(a["about"])

        tb = QToolBar("Standard")
        tb.setObjectName("toolbar")
        tb.setMovable(False)
        tb.setIconSize(QSize(px(16), px(16)))
        for k in ("back", "forward", None, "tree", "properties", "refresh", "export", None, "help", "pane", None,
                  "start", "stop", "pause", "restart"):
            if k is None:
                tb.addSeparator()
            else:
                tb.addAction(a[k])
        self.addToolBar(tb)
        self.toolbar = tb

        central = QWidget()
        central.setObjectName("central")
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setObjectName("split")
        self.split.setHandleWidth(max(1, px(1)))
        cl.addWidget(self.split)
        self.setCentralWidget(central)

        self.nav = QTreeWidget()
        self.nav.setObjectName("nav")
        self.nav.setHeaderHidden(True)
        self.nav.setIconSize(QSize(px(16), px(16)))
        self.nav.setIndentation(px(19))
        self.nav_items = {}
        top_user = None
        for key, text in NODES:
            parent = top_user if key == "shell" else self.nav
            if key == "user":
                text = "Services (User: %s)" % model.me()
            it = QTreeWidgetItem(parent, [text])
            it.setData(0, ROLE, key)
            it.setIcon(0, icons.icon({"system": "service", "user": "user_services", "shell": "shell"}[key], px(16)))
            self.nav_items[key] = it
            if key == "user":
                top_user = it
        top_user.setExpanded(True)
        self.nav.currentItemChanged.connect(self._nav_changed)
        self.split.addWidget(self.nav)

        self.middle = QWidget()
        self.middle.setObjectName("middle")
        ml = QVBoxLayout(self.middle)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(0)
        self.head = QLabel()
        self.head.setObjectName("paneTitle")
        ml.addWidget(self.head)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.extended = Extended(self)
        row.addWidget(self.extended)
        self.list = QTreeWidget()
        self.list.setObjectName("services")
        self.list.setRootIsDecorated(False)
        self.list.setHeaderLabels(list(COLUMNS))
        self.list.setIconSize(QSize(px(16), px(16)))
        self.list.setSortingEnabled(True)
        self.list.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setAllColumnsShowFocus(True)
        self.list.currentItemChanged.connect(lambda *_: self._selected())
        self.list.itemDoubleClicked.connect(lambda *_: self.do_action("properties"))
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._list_menu)
        for i, w in enumerate((180, 200, 64, 140, 96)):
            self.list.setColumnWidth(i, px(w))
        row.addWidget(self.list, 1)
        ml.addLayout(row, 1)
        self.tabs = QTabBar()
        self.tabs.setObjectName("viewTabs")
        self.tabs.setShape(QTabBar.Shape.RoundedSouth)
        self.tabs.addTab("Extended")
        self.tabs.addTab("Standard")
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        self.tabs.currentChanged.connect(lambda i: self.set_view(("extended", "standard")[i]))
        tl = QHBoxLayout()
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addWidget(self.tabs)
        tl.addStretch(1)
        ml.addLayout(tl)
        self.split.addWidget(self.middle)

        self.pane = ActionsPane(self)
        self.pane_scroll = QScrollArea()
        self.pane_scroll.setObjectName("paneScroll")
        self.pane_scroll.setWidgetResizable(True)
        self.pane_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.pane_scroll.setWidget(self.pane)
        self.split.addWidget(self.pane_scroll)
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setStretchFactor(2, 0)
        self.split.setSizes([px(170), px(910), px(200)])
        if st_split := config.read(state_path()).get("splitter"):
            self.split.setSizes(st_split)
        self.pane_scroll.setVisible(a["pane"].isChecked())

        for seq, fn in (("Return", lambda: self.do_action("properties")), ("Enter", lambda: self.do_action("properties"))):
            sc = QShortcut(QKeySequence(seq), self.list)
            sc.setContext(Qt.ShortcutContext.WidgetShortcut)
            sc.activated.connect(fn)
        QShortcut(QKeySequence("F5"), self).activated.connect(lambda: self.rescan(user=True))
        self.set_view(self.cfg.data.get("view", "extended"), save=False)
        self.nav.setCurrentItem(self.nav_items["system"])
        self.extended.show_service(None)

    def restyle_glyphs(self):
        px = self.look.px
        for x in self.acts.values():
            if x.data():
                x.setIcon(icons.icon(x.data(), px(16)))
        for key, it in self.nav_items.items():
            it.setIcon(0, icons.icon({"system": "service", "user": "user_services", "shell": "shell"}[key], px(16)))
        self.fill_list(keep=True)
        self.update_actions()

    # ---------------------------------------------------------------- reading
    def rescan(self, user=False):
        if self.scanning:
            self.again = True
            return
        self.scanning = True
        self.read_seq += 1
        seq = self.read_seq

        def work():
            try:
                r = model.scan(self.managers)
            except Exception as e:                      # a scan must end
                r = model.Scan()
                r.errors["scan"] = repr(e)
            self._relay.scanned.emit((seq, r))
        t = threading.Thread(target=work, name="scan", daemon=True)
        self.workers = [w for w in self.workers if w.is_alive()] + [t]
        t.start()

    def load_now(self):
        """The first read, before the window shows (no empty list flashing). In the caller's thread: a
        background scan still running started before it and is dropped when it answers (see _show)."""
        self.read_seq += 1
        seq = self.read_seq
        try:
            r = model.scan(self.managers)
        except Exception as e:
            r = model.Scan()
            r.errors["scan"] = repr(e)
        self._show(seq, r)

    def _scanned(self, r):
        """The answer of a background scan (rescan)."""
        self.scanning = False
        self._show(*r)
        if self.again:
            self.again = False
            self.rescan()

    def _show(self, seq, r):
        if seq < self.scan_gen:
            return                  # started before the scan on screen: older, dropped
        self.scan_gen = seq
        # a service read again after this scan started (or changed since) is newer in the list than in
        # this scan: read it once more instead of showing this scan's older copy for good
        newer = {i for i, g in self.unit_gen.items() if g > seq}
        self.unit_gen = {i: g for i, g in self.unit_gen.items() if g > seq}
        self.scan = r
        self.scans += 1
        self.fill_list(keep=True)
        for d in self.dialogs:
            if isinstance(d, dialogs.Properties):
                s = self.scan.by_id().get(d.s.id)
                if s is not None:
                    d.fill(s)
        if self.scans == 1:
            self.watch_bus()
        ids = self.scan.by_id()
        newer &= set(ids)
        if newer:
            self.pending_units |= newer
            self.unit_timer.start()

    def node_services(self):
        if self.node == "shell":
            return [s for s in self.scan.services if s.is_shell]
        return self.scan.scope(self.node)

    def fill_list(self, keep=True):
        px = self.look.px
        cur = self.current() if keep else None
        keep_id = cur.id if cur else None
        self.list.setSortingEnabled(False)
        self.list.clear()
        sel = None
        for s in self.node_services():
            it = SortItem(self.list, [s.display, model.long_text(s), s.status, s.startup, s.logon])
            it.setData(0, ROLE, s.id)
            it.setIcon(0, icons.icon("shield" if s.protected else "service", px(16)))
            it.setToolTip(0, "%s%s" % (s.name, ("\nWarning: " + s.protected) if s.protected else ""))
            it.setToolTip(1, model.long_text(s) or s.description)
            if s.id == keep_id:
                sel = it
        self.list.setSortingEnabled(True)
        err = self.scan.errors.get("system" if self.node == "system" else "user")
        where = {"system": "Services (Local)", "user": "Services (User: %s)" % model.me(),
                 "shell": "This shell's services"}[self.node]
        self.head.setText(where + (" — could not read the services: %s" % err if err else ""))
        if sel is not None:
            self.list.setCurrentItem(sel)
        self._selected()

    def current(self):
        if not hasattr(self, "list"):
            return None
        it = self.list.currentItem()
        if it is None:
            return None
        return self.scan.by_id().get(it.data(0, ROLE))

    def lookup(self, scope, name):
        return self.scan.by_id().get("%s:%s" % (scope, name))

    def _nav_changed(self, cur, _prev):
        if cur is None:
            return
        self.node = cur.data(0, ROLE)
        self.fill_list(keep=False)

    def _selected(self):
        self.extended.show_service(self.current())
        self.update_actions()

    def select(self, text):
        s = model.match(self.scan.services, text)
        if s is None:
            return None
        if s not in self.node_services():
            self.nav.setCurrentItem(self.nav_items[s.scope])
        for i in range(self.list.topLevelItemCount()):
            it = self.list.topLevelItem(i)
            if it.data(0, ROLE) == s.id:
                self.list.setCurrentItem(it)
                self.list.scrollToItem(it)
                break
        return s

    # ---------------------------------------------------------------- live
    def watch_bus(self):
        """Subscribe to both managers' signals (Gio, delivered on the GLib main context Qt runs)."""
        if os.environ.get("NFUA_SERVICES_NO_WATCH"):
            return
        for scope, mgr in self.managers.items():
            try:
                conn = mgr.conn()
                mgr.subscribe()
            except Exception:
                continue
            sender = mgr.dest()

            def cb(_c, _sender, path, iface, member, params, scope=scope):
                try:
                    arg = params.unpack() if params is not None else ()
                except Exception:
                    arg = ()
                self._relay.bus.emit(scope, member, json.dumps([path] + [str(x) for x in arg[:3]]))
            for member in ("UnitNew", "UnitRemoved", "UnitFilesChanged", "Reloading", "JobRemoved"):
                self.subs.append((conn, conn.signal_subscribe(sender, sysbus.MANAGER, member, sysbus.PATH, None, 0, cb)))
            self.subs.append((conn, conn.signal_subscribe(sender, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                                                         None, None, 0, cb)))

    def _bus_event(self, scope, member, args):
        self.events += 1
        a = json.loads(args)
        if member == "PropertiesChanged":
            path = a[0]
            for s in self.scan.scope(scope):
                if s.path == path:
                    self.pending_units.add(s.id)
                    self.unit_timer.start()
                    return
            return
        if member == "JobRemoved" and len(a) > 3:
            sid = "%s:%s" % (scope, a[3])
            if sid in self.scan.by_id():
                self.pending_units.add(sid)
                self.unit_timer.start()
                return
        if member == "UnitNew" and len(a) > 1 and not a[1].endswith(".service"):
            return
        if member == "Reloading" and a[-1] == "True":
            return
        self.debounce.start()

    def _read_pending(self):
        ids, self.pending_units = self.pending_units, set()
        services = [self.scan.by_id()[i] for i in ids if i in self.scan.by_id()]
        if not services:
            return
        self.read_seq += 1
        seq = self.read_seq
        for s in services:          # a newer read of a service: any older one still running is dropped
            self.unit_gen[s.id] = seq

        def work():
            for s in services:
                try:
                    mgr = self.managers[s.scope]
                    path = s.path or mgr.unit_path(s.name)
                    if not path:
                        continue
                    fresh = model.read_one(mgr, s, path)
                    self._relay.unit.emit((seq, fresh))
                except Exception:
                    continue
        t = threading.Thread(target=work, name="unit", daemon=True)
        self.workers = [w for w in self.workers if w.is_alive()] + [t]
        t.start()

    def _unit_read(self, r):
        seq, s = r
        if seq < max(self.scan_gen, self.unit_gen.get(s.id, 0)):
            return                  # started before a newer scan, a newer read of it or a finished change
        old = self.scan.by_id().get(s.id)
        if old is None:
            return
        i = self.scan.services.index(old)
        self.scan.services[i] = s
        for k in range(self.list.topLevelItemCount()):
            it = self.list.topLevelItem(k)
            if it.data(0, ROLE) == s.id:
                for col, v in enumerate((s.display, model.long_text(s), s.status, s.startup, s.logon)):
                    it.setText(col, v)
                break
        for d in self.dialogs:
            if isinstance(d, dialogs.Properties) and d.s.id == s.id:
                d.fill(s)
        self._selected()

    # ---------------------------------------------------------------- actions
    def allowed(self, key, s=None):
        s = s or self.current()
        if key in ("refresh", "help", "export", "about"):
            return True
        if s is None:
            return False
        if key == "properties":
            return True
        return s.allowed().get(key, (False, ""))[0]

    def update_actions(self):
        if not hasattr(self, "pane"):
            return                                   # still building the window
        s = self.current()
        for k in ("start", "stop", "pause", "resume", "restart", "properties"):
            self.acts[k].setEnabled(self.allowed(k, s))
        where = {"system": "Services (Local)", "user": "Services (User)", "shell": "This shell's services"}[self.node]
        sections = [(where, [("refresh", "Refresh", "refresh", True), ("export", "Export List...", "export", True),
                             ("help", "Help", "help", True)])]
        if s is not None:
            sections.append((s.display, [(k, t, i, self.allowed(k, s)) for k, t, i in (
                ("start", "Start", "start"), ("stop", "Stop", "stop"), ("pause", "Pause", "pause"),
                ("resume", "Resume", "resume"), ("restart", "Restart", "restart"),
                ("properties", "Properties", "properties"), ("help", "Help", "help"))]))
        self.pane.set_sections(sections)

    def fill_menu(self, m, context=False):
        m.clear()
        for k in ("start", "stop", "pause", "resume", "restart"):
            m.addAction(self.acts[k])
        m.addSeparator()
        m.addAction(self.acts["refresh"])
        if not context:
            m.addAction(self.acts["export"])
        m.addSeparator()
        m.addAction(self.acts["properties"])
        m.addSeparator()
        m.addAction(self.acts["help"])
        self.update_actions()

    def _list_menu(self, pos):
        it = self.list.itemAt(pos)
        if it is None:
            return
        self.list.setCurrentItem(it)
        m = QMenu(self)
        self.fill_menu(m, context=True)
        m.setDefaultAction(self.acts["properties"])
        m.popup(self.list.viewport().mapToGlobal(pos))

    def do_action(self, key):
        """One entry for menus, toolbar, links, the Actions pane and the tests. Returns the dialog
        opened (or True), None when nothing happened."""
        if key == "refresh":
            self.rescan(user=True)
            return True
        if key == "help":
            return self.about()
        if key == "export":
            return self.export()
        s = self.current()
        if s is None:
            return None
        if key == "properties":
            return self.properties(s)
        return self.request(s, key, None)

    def request(self, s, action, extra):
        """The user asked for `action` on `s` (list, links, Properties): hard blocks, the gate, the
        red warning (typed name for the worst cases), the stop confirmation, then the change in a
        worker with the Service Control window."""
        al = s.allowed()
        blocked = s.blocks.get("disabled") if (action == "startup" and extra == "Disabled") else None
        if blocked is None and not al.get(action, (False, ""))[0] and action in s.blocks:
            blocked = s.blocks[action]
        if blocked:
            model.log_change(s.scope, s.name, model.describe(action, extra), "refused", "blocked: " + blocked)
            return self.message("Services", "Services cannot %s %s.\n\n%s" % (
                VERBS[action].replace(" of", "") if action != "startup" else "set Disabled for", s.display,
                model.blocked_text(blocked)), icon="blocked", name="blockedRefusal")
        if not al.get(action, (False, ""))[0]:
            return self.message("Services", al.get(action, (False, "Not possible."))[1], name="notPossible")
        why = model.gate(self.managers[s.scope])
        if why:
            model.log_change(s.scope, s.name, model.describe(action, extra), "refused", why)
            return self.message("Services", "Nothing was changed: %s." % why, name="gateRefusal")
        w = model.warning(s, action, extra)
        if w:
            d = dialogs.Message(self.look, self, w["title"], w["text"], buttons=(("yes", "&Yes"), ("no", "&No")),
                                icon="warning", name="dangerWarning", default="no",
                                head="Warning: this changes how this PC works.", typed=w["typed"])
            self.messages.append({"name": "dangerWarning", "text": w["text"], "time": time.time()})

            def answered(k, d=d):
                if k == "yes":
                    self._after_warning(s, action, extra, d.typed_text() if w["typed"] else True)
            d.answered.connect(answered)
            return self._open(d)
        return self._after_warning(s, action, extra, False)

    def _after_warning(self, s, action, extra, confirmed):
        if action == "stop" or (action == "startup" and extra == "Disabled" and s.running):
            return self.confirm_stop(s, action, extra, confirmed)
        return self.run_change(s, action, extra, confirmed)

    def confirm_stop(self, s, action, extra, confirmed=False):
        deps = model.dependents(self.scan.services, s)
        if confirmed and not deps:                  # the red warning already asked
            return self.run_change(s, action, extra, confirmed)
        if deps:
            d = dialogs.Message(self.look, self, "Stop Other Services",
                                "When %s stops, these other services will also stop." % s.display,
                                buttons=(("yes", "&Yes"), ("no", "&No")), icon="help", items=[x.display for x in deps],
                                after="Do you want to stop these services?", name="stopConfirm", default="no")
        else:
            d = dialogs.Message(self.look, self, "Services",
                                "Are you sure you want to stop the %s service?" % s.display,
                                buttons=(("yes", "&Yes"), ("no", "&No")), icon="help", name="stopConfirm", default="no")
        d.answered.connect(lambda k: self.run_change(s, action, extra, confirmed) if k == "yes" else None)
        return self._open(d)

    def run_change(self, s, action, extra, confirmed=False):
        where = "Local Computer" if s.scope == "system" else "the user manager of %s" % model.me()
        p = dialogs.Progress(self.look, self, VERBS[action] if action != "startup" else "change", s.display, where)
        if s.scope == "system" and not self.managers["system"].fake:
            p.note.setText("If an authentication window opens, answer it there (polkit).")
        self.change_no += 1
        key = (s.id, self.change_no)
        self.busy[key] = p
        self._open(p)

        def work():
            try:
                line = self.changes.do(s, action, extra, confirmed)
                self._relay.done.emit((s, action, extra, True, line, key))
            except model.ChangeRefused as e:
                self._relay.done.emit((s, action, extra, False, str(e), key))
            except Exception as e:
                self._relay.done.emit((s, action, extra, False, sysbus.error_text(e), key))
        t = threading.Thread(target=work, name="change", daemon=True)
        self.workers = [w for w in self.workers if w.is_alive()] + [t]
        t.start()
        return p

    def _done(self, r):
        s, action, extra, ok, text, key = r
        p = self.busy.pop(key, None)
        if p is not None:
            p.close()
            if p in self.dialogs:
                self.dialogs.remove(p)
        if not ok:
            self.message("Services", "%s could not %s the %s service on %s.\n\n%s" % (
                brand.OS_NAME, VERBS[action], s.display, "Local Computer" if s.scope == "system" else "your user manager", text),
                icon="shield" if "Protected" in text else "help", name="changeFailed")
        # a read of this service started before the change ended shows the state from before it: drop it
        self.read_seq += 1
        self.unit_gen[s.id] = self.read_seq
        self.pending_units.add(s.id)
        self.unit_timer.start()
        if action in ("stop", "startup", "recovery"):
            self.debounce.start()

    def message(self, title, text, icon="help", name="message"):
        d = dialogs.Message(self.look, self, title, text, icon=icon, name=name)
        self.messages.append({"name": name, "text": text, "time": time.time()})
        return self._open(d)

    def _open(self, d):
        self.dialogs.append(d)
        if getattr(d, "fitter", None) is None:
            d.fitter = FrameFit(d)                # X5: never past the work area's edge
        d.finished.connect(lambda _r, d=d: self.dialogs.remove(d) if d in self.dialogs else None)
        if os.environ.get("NFUA_SERVICES_DIALOGS") == "show":
            d.show()
        else:
            d.open()
        return d

    def properties(self, s):
        for d in self.dialogs:
            if isinstance(d, dialogs.Properties) and d.s.id == s.id:
                widgets.raise_window(d)
                return d
        d = dialogs.Properties(self.look, self, s, self.request, self.lookup)
        return self._open(d)

    def export(self):
        path = filedialog.save(self, "Export List", folder=os.path.expanduser("~"), name="services.txt",
                               filters="Text (Tab Delimited) (*.txt);;Text (Comma Delimited) (*.csv)")
        if not path:
            return None
        return self.export_to(path)

    def export_to(self, path):
        sep = "," if path.endswith(".csv") else "\t"
        rows = [COLUMNS] + [r for r in model.as_text_rows(self.node_services())]
        with open(path, "w") as f:
            for r in rows:
                f.write(sep.join(('"%s"' % x.replace('"', '""')) if sep == "," else x.replace("\t", " ") for x in r) + "\n")
        return path

    def about(self):
        t = self.cfg.data.get("theme", "follow")
        dark = True if t == "dark" else False if t == "light" else None
        dlg = about.AboutDialog(
            self,
            title="Services",
            summary="Manages systemd system services and your user services in Extended or Standard view.",
            features=(
                "Inspect Services (Local), Services (User), and shell services",
                "Start, stop, pause, resume, restart, and configure startup type or failure recovery",
                "View dependencies, unit details, and export service lists to TXT or CSV",
                "Live updates from systemd signals; system changes prompt via polkit",
            ),
            shortcuts=(
                ("F5", "Refresh service list"),
                ("Enter", "Open selected service properties"),
            ),
            icon=icons.app_icon(),
            extra="Changes are written to %s." % model.changes_log_path(),
            dark=dark,
            scale=self.look.s,
        )
        return self._open(dlg)

    # ---------------------------------------------------------------- view
    def toggle_tree(self, on):
        self.nav.setVisible(on)

    def set_actions_pane(self, on, save=True):
        self.pane_scroll.setVisible(bool(on))
        self.acts["pane"].setChecked(bool(on))
        if save:
            self.cfg.set("actions_pane", bool(on))

    def set_view(self, which, save=True):
        which = which if which in ("extended", "standard") else "extended"
        self.extended.setVisible(which == "extended")
        self.tabs.blockSignals(True)
        self.tabs.setCurrentIndex(0 if which == "extended" else 1)
        self.tabs.blockSignals(False)
        if save and self.cfg.data.get("view") != which:
            self.cfg.set("view", which)
        self.sync_checks()

    def set_theme(self, which, save=True):
        if save:
            self.cfg.set("theme", which)
        self.sync_checks()
        f = getattr(QApplication.instance(), "_nfua_services_follow", None)
        if f is not None:
            f.apply()

    def sync_checks(self):
        cur = self.cfg.data.get("theme", "follow")
        for k in ("follow", "dark", "light"):
            x = self.acts.get("theme_" + k)
            if x:
                x.setChecked(k == cur)
        v = self.cfg.data.get("view", "extended")
        for k in ("extended", "standard"):
            x = self.acts.get("view_" + k)
            if x:
                x.setChecked(k == v)

    # ---------------------------------------------------------------- status
    def status(self):
        s = self.current()
        st = {"visible": self.isVisible(), "scans": self.scans, "events": self.events, "node": self.node,
              "selected": s.id if s else None, "counts": self.scan.counts(), "errors": self.scan.errors,
              "dialogs": [d.objectName() for d in self.dialogs], "messages": self.messages[-5:],
              "view": self.cfg.data.get("view", "extended"), "actions_pane": self.pane_scroll.isVisible(),
              "busy": sorted({k[0] for k in self.busy}), "watching": len(self.subs) > 0,
              "changes_allowed": {k: model.gate(m) is None for k, m in self.managers.items()}}
        f = getattr(QApplication.instance(), "_nfua_services_follow", None)
        if f is not None:
            st.update(f.status_fields())
        return st

    def save_state(self):
        if getattr(self, "_embed", None) is not None:
            return                             # embedded in Computer Management: its place is the host's
        g = qws.save(self, self.track)
        config.merge_write(state_path(), {"geometry": g, "splitter": self.split.sizes()})

    def closeEvent(self, e):
        self.save_state()
        for conn, sid in self.subs:
            try:
                conn.signal_unsubscribe(sid)
            except Exception:
                pass
        self.subs = []
        for d in list(self.dialogs):
            d.close()
        e.accept()


def build(scale_factor=None):
    app = QApplication.instance()
    if app is None:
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
    look = Look(s)
    app.setFont(look.font())
    cfg = config.Config(settings_path(), DEFAULTS)
    holder = {}

    def restyle(c, m):
        app.setStyleSheet(look.qss())
        win = holder.get("win")
        if win is not None:
            win.restyle_glyphs()

    app._nfua_services_follow = qmode.follow(app, restyle, "apps", colours=looks.use,
                                             pin=lambda: cfg.data.get("theme", "follow"))
    app.setWindowIcon(icons.app_icon())
    win = holder["win"] = Services(look, cfg)
    return app, win


def apply_setting(win, key, value):
    if key == "theme":
        win.set_theme(value)
    elif key == "actions_pane":
        win.set_actions_pane(value)
    elif key == "view":
        win.set_view(value)


def main(select=None, embed=None):
    lock = instance.lock(APP) if embed is None else "embedded"
    if lock is None:
        return 0 if instance.hand_over(SOCK, ("SELECT\t" + select) if select else "SHOW", wait=8) else 1
    wire.migrate()                       # once: the old settings / data folders -> ~/.config/nfua/services, ...
    app, win = build()

    def command(line, pid):
        r = cli.serve_hook(line, KEYS, settings=lambda: dict(win.cfg.data),
                           apply=lambda k, v: apply_setting(win, k, v), state=win.status,
                           do=lambda name, arg: (win.rescan(user=True), None)[1])
        if r is not None:
            return r
        if line == "SHOW":
            if win.isMinimized():
                win.showNormal()
            widgets.raise_window(win)
            return "OK"
        if line.startswith("SELECT\t"):
            widgets.raise_window(win)
            s = win.select(line[7:])
            return ("OK " + s.id) if s else "ERR no service matches %s" % line[7:]
        if line == "PING":
            return "OK"
        if line == "QUIT":
            return "OK", win.close
        return None

    win.load_now()
    server = None
    if embed is None:
        server = QtLineServer(SOCK, command, parent=app)
        server.listen()
        win.show()
        widgets.raise_window(win)
    else:                                    # inside Computer Management
        from nfua_common.qt import embed as qembed
        try:
            qembed.attach(win, embed, command=command, tree=win.nav, toolbar=win.toolbar,
                          pane=win.pane_scroll)
        except Exception as e:               # no host / not X11: say so and end cleanly (no Qt teardown)
            print("%s: cannot embed: %s" % (APP, e), file=sys.stderr)
            return leave.leave(1, threads=[w for w in win.workers if w.is_alive()])
    win.list.setFocus()
    if select:
        QTimer.singleShot(0, lambda: win.select(select))
    app.exec()
    if server is not None:
        server.close()
    return leave.leave(0, threads=[w for w in win.workers if w.is_alive()])
