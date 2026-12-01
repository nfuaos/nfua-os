"""The Task Scheduler window (PyQt6). Started by run.py with Qt's own scaling turned off.

Three panes like taskschd.msc: the console tree (Task Scheduler (Local) > Task Scheduler
Library > folders), the middle (the overview on the root node; on a folder the task list and
the tabbed details of the selected task), and the Actions pane.

Following changes, without polling: a file watch on the unit, autostart and cron.d folders,
the systemd managers' PropertiesChanged / UnitNew / UnitRemoved signals for the timers and
services on the list (D-Bus, user and system bus; off with the stand-in tools), and one
single-shot timer at the next run time shown. Every read runs in a worker thread."""

import json
import os
import sys
import threading
import time

from PyQt6.QtCore import QFileSystemWatcher, QObject, QSize, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QAction, QActionGroup, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QGridLayout, QPushButton,
                             QHBoxLayout, QLabel, QMainWindow, QMenu, QMessageBox,
                             QScrollArea, QSplitter, QStackedWidget, QTabWidget, QToolBar,
                             QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

try:
    from PyQt6.QtDBus import QDBusMessage
except ImportError:                                  # no D-Bus module: the file watch still works
    QDBusMessage = None

import wire  # noqa: F401  (must precede nfua_common imports)
from nfua_common import apps, cli, config, fmt, instance, paths, restart, scale, theme  # noqa: E402
from nfua_common.qt import about, accesskeys, filedialog, leave, widgets  # noqa: E402
from nfua_common.qt import mode as qmode  # noqa: E402
from nfua_common.qt import winstate as qws  # noqa: E402
from nfua_common.qt.instance import QtLineServer  # noqa: E402

import dialogs
import icons
import look as looks
import model
import sched
import units
from look import Look

APP = wire.APP
TITLE = "Task Scheduler"
SOCK = instance.socket_path(APP)
ROLE = Qt.ItemDataRole.UserRole
DEFAULTS = {"theme": "follow", "actions_pane": True}
KEYS = {"theme": cli.Word("follow", ("follow", "dark", "light"),
                          "View > Theme: follow the shell (apps key), or pin Dark / Light"),
        "actions_pane": cli.Bool(True, "View > Action Pane: the Actions pane on the right"),
        "refresh": cli.Action("read every task again (Refresh)")}
COLUMNS = ("Name", "Status", "Triggers", "Next Run Time", "Last Run Time", "Last Run Result",
           "Author", "Created")
ROOT_ID = "@root"
LIB_ID = "@lib"


def settings_path():
    return paths.config_dir(wire.FILES, "settings.json")


def state_path():
    return paths.config_dir(wire.FILES, "state.json")


def when(t):
    return dialogs.datetime_text(t)


class _Relay(QObject):
    scanned = pyqtSignal(object)
    changed = pyqtSignal(object)


class ActionsPane(QWidget):
    """The Actions pane: a title, then sections (folder, selected item) of clickable rows."""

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
        """sections: [(title, [(key, text, icon_name, enabled)])]"""
        while self.body.count():
            w = self.body.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.rows = {}
        px = self.win.look.px
        for title, items in sections:
            h = QPushButton(("▸  " if title in self.collapsed else "▾  ") + title)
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


class Details(QTabWidget):
    """The tabbed details under the task list (read-only view of the selected task)."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("details")
        self.task = None
        self.history_for = None
        self.general = self._page()
        self.addTab(self.general, "General")
        self.trig_page, self.trig = self._grid(["Trigger", "Details", "Status"])
        self.addTab(self.trig_page, "Triggers")
        self.acts_page, self.acts = self._grid(["Action", "Details"])
        self.addTab(self.acts_page, "Actions")
        self.cond = self._page()
        self.addTab(self.cond, "Conditions")
        self.sett = self._page()
        self.addTab(self.sett, "Settings")
        self.history = dialogs.HistoryView(win.look, [])
        self.addTab(self.history, "History")
        self.currentChanged.connect(self._tab)

    def _page(self):
        w = QWidget()
        w.setObjectName("page")
        l = QGridLayout(w)
        px = self.win.look.px
        l.setContentsMargins(px(8), px(8), px(8), px(8))
        l.setVerticalSpacing(px(4))
        return w

    def _grid(self, headers):
        w = QWidget()
        w.setObjectName("page")
        l = QVBoxLayout(w)
        l.setContentsMargins(0, 0, 0, 0)
        g = QTreeWidget()
        g.setObjectName("grid")
        g.setRootIsDecorated(False)
        g.setHeaderLabels(headers)
        l.addWidget(g, 1)
        raw = QLabel("")
        raw.setObjectName("dim")
        raw.setWordWrap(True)
        raw.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        l.addWidget(raw)
        g.raw = raw
        return w, g

    def _rows(self, page, rows):
        l = page.layout()
        while l.count():
            w = l.takeAt(0).widget()
            if w:
                w.deleteLater()
        for i in range(l.rowCount() + 1):
            l.setRowStretch(i, 0)
        for i, (k, v) in enumerate(rows):
            a = QLabel(k)
            a.setObjectName("dim")
            b = QLabel(v)
            b.setWordWrap(True)
            b.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            b.setObjectName("value")
            l.addWidget(a, i, 0, Qt.AlignmentFlag.AlignTop)
            l.addWidget(b, i, 1, Qt.AlignmentFlag.AlignTop)
        l.setColumnStretch(1, 1)
        l.setRowStretch(len(rows), 1)

    def show_task(self, t):
        self.task = t
        self.history_for = None
        if t is None:
            for p in (self.general, self.cond, self.sett):
                self._rows(p, [])
            self.trig.clear()
            self.acts.clear()
            self.history.set_rows([])
            return
        gen = [("Name:", t.name), ("Location:", t.location), ("Author:", t.author or ""),
               ("Description:", t.description or "")]
        if t.kind == "timer":
            gen.append(("Unit:", "%s → %s (%s)" % (t.unit, t.service, "user" if t.scope == "user" else "system")))
            gen.append(("Security options:", "Run only when user is logged on (%s)" % model.user_name()
                        if t.scope == "user" else "Runs as the system manager's service (read-only here)"))
        if t.kind == "cron":
            gen.append(("Source:", t.raw))
        if t.kind == "logon":
            gen.append(("File:", t.paths[0] if t.paths else ""))
        if t.note:
            gen.append(("Note:", t.note))
        if t.owned:
            gen.append(("Created by:", "this app (editable: Properties)"))
        self._rows(self.general, gen)
        self.trig.clear()
        for text, raw in t.triggers:
            kind = ("On a schedule" if raw.startswith(("OnCalendar", "*", "@", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9"))
                    and not raw.startswith("@reboot") else
                    "At log on" if ("OnStartup" in raw and t.scope == "user") or raw.startswith("XDG") else
                    "At startup" if ("OnBoot" in raw or "OnStartup" in raw or raw == "@reboot") else
                    "At task creation/modification" if "OnActive" in raw else "Custom")
            QTreeWidgetItem(self.trig, [kind, text, "Enabled" if t.enabled else "Disabled"])
        self.trig.raw.setText("\n".join(r for _, r in t.triggers))
        self.trig.resizeColumnToContents(0)
        self.acts.clear()
        for a in t.actions:
            QTreeWidgetItem(self.acts, ["Start a program", dialogs.action_text(a) +
                                        ("  (start in %s)" % a["start_in"] if a.get("start_in") else "")])
        self.acts.resizeColumnToContents(0)
        st = t.settings or {}
        if t.kind == "timer":
            self._rows(self.cond, [("Power:", "Start the task only if the computer is on AC power" if st.get("ac_power")
                                    else "No power condition"),
                                   ("Other:", "Idle, network and wake conditions do not exist for timers.")])
            self._rows(self.sett, [
                ("Missed start:", "Run task as soon as possible after a scheduled start is missed"
                 if st.get("persistent") else "A missed start is skipped"),
                ("Random delay:", sched.span_words(st.get("random_delay")) if st.get("random_delay") else "None"),
                ("Stop after:", sched.span_words(st.get("timeout")) if st.get("timeout") else "No limit"),
                ("On demand:", "Allowed (Run)" if "run" in t.ops else "Not from this app")])
        else:
            self._rows(self.cond, [("Conditions:", "None recorded for this kind of task.")])
            self._rows(self.sett, [("Settings:", "None recorded for this kind of task.")])
        if self.currentWidget() is self.history:
            self._tab(self.currentIndex())

    def _tab(self, i):
        if self.widget(i) is self.history and self.task is not None and self.history_for != self.task.id:
            self.history_for = self.task.id
            self.history.set_rows(model.history(self.win.tools, self.task) if self.task.kind == "timer" else None)


class TaskScheduler(QMainWindow):
    def __init__(self, look, cfg):
        super().__init__()
        self.look = look
        self.cfg = cfg
        self.setWindowTitle(TITLE)
        self.setObjectName(APP)
        self.tools = model.Tools()
        self.changes = model.Changes(self.tools)
        self.snap = None
        self.runs, self.summary = [], {}
        self.scans = 0
        self.scanning = False
        self.again = False
        self.scan_seq = 0           # every read gets a number when it starts ...
        self.shown_seq = 0          # ... and an older one never replaces a newer one on screen
        self.folder = None          # None = root (overview)
        self.dialogs = []
        self.workers = []
        self.bus_paths = set()
        self.events = 0
        self._relay = _Relay()
        self._relay.scanned.connect(self._scanned)
        self._relay.changed.connect(self._change_done)
        self.messages = []
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(int(os.environ.get("NFUA_TASKSCHED_DEBOUNCE_MS") or 400))
        self.debounce.timeout.connect(self.rescan)
        self.wake = QTimer(self)
        self.wake.setSingleShot(True)
        self.wake.timeout.connect(self.rescan)
        self.build_ui()
        st = config.read(state_path())
        qws.restore(self, st.get("geometry"), default=(look.px(1000), look.px(640)))
        self.track = qws.NormalTracker(self)
        self.split_sizes = st.get("splitter")           # was read and never applied: the panes came back at
        self._saved_splits = (self.split_sizes, st.get("vsplit"))     # the default widths at every start
        fmt.on_change(self.region_changed)

    # ---------------------------------------------------------------- UI
    def build_ui(self):
        px = self.look.px
        a = self.acts = {}

        def act(key, text, slot=None, shortcut=None, icon=None, checkable=False, tip=None):
            x = QAction(text, self)
            if slot:
                x.triggered.connect(slot)
            if shortcut:
                x.setShortcut(QKeySequence(shortcut))
                x.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            if icon:
                x.setIcon(icons.icon(icon, px(16)))
                x.setData(icon)
            x.setCheckable(checkable)
            if tip:
                x.setToolTip(tip)
            a[key] = x
            return x

        act("exit", "E&xit", self.close)
        act("basic", "Create &Basic Task...", self.create_basic, icon="basic")
        act("create", "Create &Task...", self.create_task, icon="create")
        act("export", "E&xport...", lambda: self.do_action("export"), icon="export")
        act("refresh", "Re&fresh", lambda: self.rescan(user=True), icon="refresh")
        act("run", "&Run", lambda: self.do_action("run"), icon="run")
        act("end", "&End", lambda: self.do_action("end"), icon="end")
        act("disable", "D&isable", lambda: self.do_action("disable"), icon="disable")
        act("enable", "E&nable", lambda: self.do_action("enable"), icon="enable")
        act("delete", "&Delete", lambda: self.do_action("delete"), icon="delete")
        act("change", "Ed&it...", lambda: self.do_action("change"), icon="change")
        act("revert", "Use the &unit file's schedule", lambda: self.do_action("revert"), icon="refresh")
        act("properties", "P&roperties", lambda: self.do_action("properties"), icon="properties")
        act("autoruns", "Open NFUA &Startup", lambda: self.do_action("autoruns"), icon="autoruns")
        act("help", "&Help Topics", self.about, icon="help")
        act("about", "&About Task Scheduler", self.about)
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
        self.sync_theme_checks()

        mb = self.menuBar()
        m = mb.addMenu("&File")
        m.addAction(a["exit"])
        self.action_menu = mb.addMenu("&Action")
        self.action_menu.aboutToShow.connect(lambda: self.fill_menu(self.action_menu))
        self.fill_menu(self.action_menu)
        m = mb.addMenu("&View")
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
        for k in ("back", "forward", None, "tree", "properties", "help", "pane", None, "refresh"):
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
        self.nav.currentItemChanged.connect(self._nav_changed)
        self.nav.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.nav.customContextMenuRequested.connect(self._nav_menu)
        self.root_item = QTreeWidgetItem(self.nav, ["Task Scheduler (Local)"])
        self.root_item.setData(0, ROLE, ROOT_ID)
        self.lib_item = QTreeWidgetItem(self.root_item, ["Task Scheduler Library"])
        self.lib_item.setData(0, ROLE, LIB_ID)
        self.folder_items = {}
        for f in model.FOLDERS[1:]:
            it = QTreeWidgetItem(self.lib_item, [f])
            it.setData(0, ROLE, f)
            self.folder_items[f] = it
        self.root_item.setExpanded(True)
        self.lib_item.setExpanded(True)
        self.split.addWidget(self.nav)

        self.middle = QStackedWidget()
        self.middle.setObjectName("middle")
        self.overview = self._build_overview()
        self.middle.addWidget(self.overview)
        fp = QWidget()
        fl = QVBoxLayout(fp)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(0)
        self.vsplit = QSplitter(Qt.Orientation.Vertical)
        self.vsplit.setObjectName("vsplit")
        self.vsplit.setHandleWidth(max(1, px(1)))
        self.tasks = QTreeWidget()
        self.tasks.setObjectName("tasks")
        self.tasks.setRootIsDecorated(False)
        self.tasks.setHeaderLabels(list(COLUMNS))
        self.tasks.setIconSize(QSize(px(16), px(16)))
        self.tasks.setSortingEnabled(True)
        self.tasks.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.tasks.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tasks.currentItemChanged.connect(lambda *_: self._task_changed())
        self.tasks.itemDoubleClicked.connect(lambda *_: self.do_action("properties"))
        self.tasks.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tasks.customContextMenuRequested.connect(self._task_menu)
        for i, w in enumerate((220, 70, 330, 140, 140, 260, 90, 140)):
            self.tasks.setColumnWidth(i, px(w))
        self.vsplit.addWidget(self.tasks)
        self.details = Details(self)
        self.vsplit.addWidget(self.details)
        self.vsplit.setSizes([px(260), px(300)])
        fl.addWidget(self.vsplit)
        self.middle.addWidget(fp)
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
        self.split.setSizes([px(200), px(620), px(200)])
        self.pane_scroll.setVisible(a["pane"].isChecked())

        # keys (as in the classic console): Enter = Properties, Del = Delete, F5 = Refresh, Menu key = context menu
        for seq, fn in (("Return", lambda: self.do_action("properties")), ("Enter", lambda: self.do_action("properties")),
                        ("Delete", lambda: self.do_action("delete"))):
            sc = QShortcut(QKeySequence(seq), self.tasks)
            sc.setContext(Qt.ShortcutContext.WidgetShortcut)
            sc.activated.connect(fn)
        QShortcut(QKeySequence("F5"), self).activated.connect(lambda: self.rescan(user=True))
        self.restyle_glyphs()
        self.nav.setCurrentItem(self.root_item)

    def _build_overview(self):
        px = self.look.px
        sc = QScrollArea()
        sc.setObjectName("overviewScroll")
        sc.setWidgetResizable(True)
        sc.setFrameShape(QScrollArea.Shape.NoFrame)
        w = QWidget()
        w.setObjectName("overview")
        l = QVBoxLayout(w)
        l.setContentsMargins(0, 0, 0, px(8))
        l.setSpacing(px(6))
        t = QLabel("Overview of Task Scheduler")
        t.setObjectName("paneTitle")
        l.addWidget(t)
        intro = QLabel("You can use Task Scheduler to create and manage common tasks that your computer will "
                       "carry out automatically at the times you specify. To begin, click a command in the "
                       "Action menu.\n\nTasks are stored in folders in the Task Scheduler Library. To view or "
                       "perform an operation on an individual task, select the task in the Task Scheduler "
                       "Library and click on a command in the Action menu.")
        intro.setWordWrap(True)
        intro.setContentsMargins(px(8), 0, px(8), 0)
        l.addWidget(intro)
        h = QLabel("Task Status")
        h.setObjectName("boxHead")
        l.addWidget(h)
        self.status_line = QLabel("Status of tasks that have started in the following time period: Last 24 hours")
        self.status_line.setContentsMargins(px(8), 0, px(8), 0)
        l.addWidget(self.status_line)
        self.status_sum = QLabel("")
        self.status_sum.setObjectName("statusSummary")
        self.status_sum.setContentsMargins(px(8), 0, px(8), 0)
        l.addWidget(self.status_sum)
        self.status_grid = QTreeWidget()
        self.status_grid.setObjectName("grid")
        self.status_grid.setRootIsDecorated(False)
        self.status_grid.setHeaderLabels(["Task Name", "Run Result", "Run Start", "Run End", "Location"])
        self.status_grid.setMinimumHeight(px(170))
        self.status_grid.itemDoubleClicked.connect(lambda it, _c: self.select_task(it.data(0, ROLE)))
        for i, wd in enumerate((200, 280, 140, 140, 120)):
            self.status_grid.setColumnWidth(i, px(wd))
        l.addWidget(self.status_grid)
        h = QLabel("Active Tasks")
        h.setObjectName("boxHead")
        l.addWidget(h)
        self.active_line = QLabel("Active tasks are tasks that are currently enabled and have not expired.")
        self.active_line.setContentsMargins(px(8), 0, px(8), 0)
        l.addWidget(self.active_line)
        self.active_sum = QLabel("")
        self.active_sum.setObjectName("activeSummary")
        self.active_sum.setContentsMargins(px(8), 0, px(8), 0)
        l.addWidget(self.active_sum)
        self.active_grid = QTreeWidget()
        self.active_grid.setObjectName("grid")
        self.active_grid.setRootIsDecorated(False)
        self.active_grid.setHeaderLabels(["Task Name", "Next Run Time", "Triggers", "Location"])
        self.active_grid.setMinimumHeight(px(170))
        self.active_grid.itemDoubleClicked.connect(lambda it, _c: self.select_task(it.data(0, ROLE)))
        for i, wd in enumerate((200, 140, 360, 120)):
            self.active_grid.setColumnWidth(i, px(wd))
        l.addWidget(self.active_grid)
        self.refreshed = QLabel("")
        self.refreshed.setObjectName("dim")
        self.refreshed.setContentsMargins(px(8), 0, px(8), 0)
        l.addWidget(self.refreshed)
        self.errors_label = QLabel("")
        self.errors_label.setObjectName("error")
        self.errors_label.setWordWrap(True)
        self.errors_label.setContentsMargins(px(8), 0, px(8), 0)
        self.errors_label.hide()
        l.addWidget(self.errors_label)
        l.addStretch(1)
        sc.setWidget(w)
        return sc

    def restyle_glyphs(self):
        px = self.look.px
        for x in self.acts.values():
            n = x.data()
            if n:
                x.setIcon(icons.icon(n, px(16)))
        self.root_item.setIcon(0, icons.icon("root", px(16)))
        self.lib_item.setIcon(0, icons.icon("library", px(16)))
        for it in self.folder_items.values():
            it.setIcon(0, icons.icon("folder", px(16)))
        for i in range(self.tasks.topLevelItemCount()):
            self.tasks.topLevelItem(i).setIcon(0, icons.icon("task", px(16)))
        self.update_actions()

    # ---------------------------------------------------------------- data
    def rescan(self, user=False):
        if self.scanning:
            self.again = True
            return
        self.scanning = True
        tools = self.tools
        relay = self._relay
        self.scan_seq += 1
        seq = self.scan_seq

        def work():
            try:
                snap = model.scan(tools)
                runs, summ = model.overview(tools, snap)
                relay.scanned.emit((seq, (snap, runs, summ)))
            except Exception as e:                    # never leave the window without an answer
                relay.scanned.emit((seq, e))
        th = threading.Thread(target=work, name="scan", daemon=True)
        self.workers = [w for w in self.workers if w.is_alive()] + [th]
        th.start()

    def load_now(self):
        """A read in the caller's thread: the first one (the window opens with its tasks) and the one right
        after a create (the new task is selected at once). A background read still running was started
        before it and is older: its answer is dropped when it comes (see _show)."""
        self.scan_seq += 1
        seq = self.scan_seq
        snap = model.scan(self.tools)
        runs, summ = model.overview(self.tools, snap)
        self._show(seq, (snap, runs, summ))

    @pyqtSlot(object)
    def _scanned(self, r):
        """The answer of a background read (rescan)."""
        self.scanning = False
        self._show(*r)
        if self.again:
            self.again = False
            self.rescan()

    def _show(self, seq, r):
        if seq < self.shown_seq:
            # started before the snapshot on screen (a load_now in between): showing it would bring back
            # the list from before, drop a just created task and move the selection to another task, so
            # a Delete right after would hit the wrong one
            return
        self.shown_seq = seq
        if isinstance(r, Exception):
            self.errors_label.setText(looks.amp("Reading the tasks failed: %r" % r))
            self.errors_label.show()
        else:
            self.snap, self.runs, self.summary = r
            self.scans += 1
            self.fill()
            self.watch()

    def fill(self):
        s = self.snap
        if s is None:
            return
        counts = s.counts()
        for f, it in self.folder_items.items():
            it.setHidden(f == "NFUA shell" and not counts.get(f))
        cur = self.current_task()
        cur_id = cur.id if cur else None
        self.fill_overview()
        self.fill_tasks(cur_id)
        self.errors_label.setVisible(bool(s.errors))
        self.errors_label.setText(looks.amp("Not everything could be read: " + "; ".join(s.errors)))
        nw = s.next_wake()
        if nw:
            self.wake.start(int(min(max(1.0, nw - time.time() + 1.5), 86400) * 1000))
        else:
            self.wake.stop()

    def fill_overview(self):
        s = self.snap
        summ = self.summary
        self.status_sum.setText("Summary: %s total - %s running, %s succeeded, %s stopped, %s failed" % tuple(
            fmt.num(summ.get(k, 0), 0) for k in ("total", "running", "succeeded", "stopped", "failed")))
        self.status_grid.clear()
        for r in self.runs[:500]:
            it = QTreeWidgetItem(self.status_grid, [r["name"], r["result"], when(r["start"]), when(r["end"]),
                                                    r["location"]])
            it.setData(0, ROLE, r["task"])
        active = model.active_order(t for t in s.tasks if t.enabled and t.kind == "timer")
        self.active_sum.setText("Summary: %s total" % fmt.num(len(active), 0))
        self.active_grid.clear()
        for t in active:
            it = QTreeWidgetItem(self.active_grid, [t.name, when(t.next_run), t.trigger_text, t.location])
            it.setData(0, ROLE, t.id)
        self.refreshed.setText("Last refreshed at %s" % when(s.at))

    def folder_tasks(self):
        s = self.snap
        if s is None or self.folder is None:
            return []
        return s.by_folder().get(self.folder, [])

    def fill_tasks(self, keep_id=None):
        px = self.look.px
        self.tasks.setSortingEnabled(False)
        self.tasks.clear()
        sel = None
        from nfua_common import theme as _t
        for t in self.folder_tasks():
            it = SortItem(self.tasks, [t.name, t.status, t.trigger_text, when(t.next_run), when(t.last_run),
                                       t.last_result, t.author, when(t.created)])
            it.setData(0, ROLE, t.id)
            it.keys = {3: t.next_run or 0, 4: t.last_run or 0, 7: t.created or 0}
            it.setIcon(0, icons.icon("task", px(16)))
            it.setToolTip(2, "\n".join(x for x, _ in t.triggers))
            it.setToolTip(5, t.last_result)
            if t.id == keep_id:
                sel = it
        self.tasks.setSortingEnabled(True)
        if sel is None and self.tasks.topLevelItemCount():
            sel = self.tasks.topLevelItem(0) if keep_id is None else None
        if sel is not None:
            self.tasks.setCurrentItem(sel)
        self._task_changed()

    def current_task(self):
        if self.snap is None or self.middle.currentIndex() != 1:
            return None
        it = self.tasks.currentItem()
        return self.snap.get(it.data(0, ROLE)) if it else None

    def _nav_changed(self, cur, _prev):
        if cur is None:
            return
        fid = cur.data(0, ROLE)
        if fid == ROOT_ID:
            self.folder = None
            self.middle.setCurrentIndex(0)
        else:
            self.folder = "" if fid == LIB_ID else fid
            self.middle.setCurrentIndex(1)
            self.fill_tasks()
        self.update_actions()

    def _task_changed(self):
        self.details.show_task(self.current_task())
        self.update_actions()

    def select_task(self, tid):
        t = self.snap.get(tid) if self.snap and tid else None
        if t is None:
            return False
        self.nav.setCurrentItem(self.lib_item if t.folder == "" else self.folder_items[t.folder])
        for i in range(self.tasks.topLevelItemCount()):
            it = self.tasks.topLevelItem(i)
            if it.data(0, ROLE) == tid:
                self.tasks.setCurrentItem(it)
                self.tasks.setFocus()
                return True
        return False

    def find_task(self, text):
        if not self.snap:
            return None
        low = text.strip().lower()
        for t in self.snap.tasks:
            if t.id == text or t.unit == text or t.name.lower() == low:
                return t
        for t in self.snap.tasks:
            if low and low in t.name.lower():
                return t
        return None

    # ---------------------------------------------------------------- actions
    def allowed(self, key, t=None):
        t = t if t is not None else self.current_task()
        if key in ("basic", "create", "refresh", "help"):
            return True
        if t is None:
            return False
        if key == "properties":
            return True
        if key == "run":
            return "run" in t.ops and not t.running
        if key == "end":
            return "end" in t.ops and t.running
        if key == "enable":
            return "enable" in t.ops and not t.enabled
        if key == "disable":
            return "disable" in t.ops and t.enabled
        return key in t.ops

    def update_actions(self):
        t = self.current_task()
        for k in ("run", "end", "enable", "disable", "delete", "properties", "export", "autoruns", "change", "revert"):
            if k in self.acts:
                self.acts[k].setEnabled(self.allowed(k, t))
        folder_title = ("Task Scheduler (Local)" if self.folder is None else
                        "Task Scheduler Library" if self.folder == "" else self.folder)
        secs = [(folder_title, [("basic", "Create Basic Task...", "basic", True),
                                ("create", "Create Task...", "create", True),
                                ("refresh", "Refresh", "refresh", True),
                                ("help", "Help", "help", True)])]
        if t is not None:
            items = [("run", "Run", "run", self.allowed("run", t)), ("end", "End", "end", self.allowed("end", t))]
            if t.enabled:
                items.append(("disable", "Disable", "disable", self.allowed("disable", t)))
            else:
                items.append(("enable", "Enable", "enable", self.allowed("enable", t)))
            if "export" in t.ops:
                items.append(("export", "Export...", "export", True))
            if "change" in t.ops:
                items.append(("change", "Edit...", "change", True))
            if "revert" in t.ops:
                items.append(("revert", "Use the unit file's schedule", "refresh", True))
            items.append(("properties", "Properties", "properties", True))
            items.append(("delete", "Delete", "delete", self.allowed("delete", t)))
            if "autoruns" in t.ops:
                items.append(("autoruns", "Open NFUA Startup", "autoruns", True))
            items.append(("help", "Help", "help", True))
            secs.append(("Selected Item", items))
        self.pane.set_sections(secs)

    def fill_menu(self, m, task_menu=False):
        m.clear()
        a = self.acts
        t = self.current_task()
        if not task_menu:
            for k in ("basic", "create"):
                m.addAction(a[k])
            m.addSeparator()
            m.addAction(a["refresh"])
            if t is None:
                m.addSeparator()
                m.addAction(a["help"])
                return
            m.addSeparator()
        m.addAction(a["run"])
        m.addAction(a["end"])
        m.addAction(a["disable"] if (t is None or t.enabled) else a["enable"])
        if t is not None and "export" in t.ops:
            m.addAction(a["export"])
        if t is not None and "change" in t.ops:
            m.addAction(a["change"])
        if t is not None and "revert" in t.ops:
            m.addAction(a["revert"])
        m.addAction(a["properties"])
        m.addAction(a["delete"])
        if t is not None and "autoruns" in t.ops:
            m.addAction(a["autoruns"])
        if task_menu:
            m.setDefaultAction(a["properties"])
        self.update_actions()

    def _task_menu(self, pos):
        if self.tasks.itemAt(pos) is None:
            return
        m = QMenu(self)
        self.fill_menu(m, task_menu=True)
        m.popup(self.tasks.viewport().mapToGlobal(pos))

    def _nav_menu(self, pos):
        it = self.nav.itemAt(pos)
        if it is None:
            return
        self.nav.setCurrentItem(it)
        m = QMenu(self)
        for k in ("basic", "create"):
            m.addAction(self.acts[k])
        m.addSeparator()
        m.addAction(self.acts["refresh"])
        m.addSeparator()
        m.addAction(self.acts["help"])
        m.popup(self.nav.viewport().mapToGlobal(pos))

    def do_action(self, key):
        if key == "basic":
            return self.create_basic()
        if key == "create":
            return self.create_task()
        if key == "refresh":
            return self.rescan(user=True)
        if key == "help":
            return self.about()
        t = self.current_task()
        if t is None or not self.allowed(key, t):
            return None
        if key == "properties":
            return self.properties(t)
        if key == "autoruns":
            return self.open_autoruns()
        if key == "export":
            d = filedialog.folder(self, "Export Task", folder=os.path.expanduser("~"))
            if d:
                try:
                    self.changes.export(t, d)
                except (OSError, model.ChangeRefused) as e:
                    QMessageBox.warning(self, TITLE, str(e))
            return None
        return self.request(t, key)

    # ---------------------------------------------------------------- changes (full control with warnings)
    def request(self, t, key, new=None):
        """The user asked for `key` on task `t`: Edit opens its dialog first; then the red
        warning (system tasks, /etc cron, this shell's timers) or the plain delete question; then
        the change (system ones in a worker: polkit's password dialog may take a while)."""
        if key == "change" and new is None:
            d = dialogs.CronEdit(self.look, self, t) if t.kind == "cron" else dialogs.TimerEdit(self.look, self, t)
            self.dialogs.append(d)

            def done(rc, d=d):
                if d in self.dialogs:
                    self.dialogs.remove(d)
                if rc:
                    self.request(t, "change", d.value())
            d.finished.connect(done)
            d.open()
            return d
        w = model.warning(t, key, self.tools)
        if w:
            box = dialogs.WarningBox(self.look, self, w["head"], w["text"])
            self.dialogs.append(box)
            self.messages.append({"name": "dangerWarning", "text": w["text"], "time": time.time()})
            box.answered.connect(lambda k: self.start_change(t, key, new, True) if k == "yes" else None)
            box.finished.connect(lambda _rc, b=box: self.dialogs.remove(b) if b in self.dialogs else None)
            box.open()
            return box
        if key == "delete" and not self.confirm(self.delete_question(t)):
            return None
        return self.start_change(t, key, new, False)

    def delete_question(self, t):
        if t.kind == "cron":
            return ("Are you sure you want to delete this task?\n\nLine %d of your crontab is removed; a copy of the "
                    "crontab is kept first." % t.cron["line"])
        if t.owned:
            return "Are you sure you want to delete this task?"
        if os.path.dirname(t.fragment) == model.unit_dir():
            return ("Are you sure you want to delete this task?\n\n%s is moved to %s (its service file stays)." %
                    (t.unit, os.path.join(model.app_data(), "deleted")))
        return ("Are you sure you want to delete this task?\n\n%s comes from a package: it is masked (systemd refuses "
                "to start it) until you unmask it." % t.unit)

    def start_change(self, t, key, new, confirmed):
        def call():
            if key == "change":
                return self.changes.change(t, new, confirmed)
            return getattr(self.changes, key)(t, confirmed)
        if not t.admin:                                 # the user's own manager / crontab: quick
            try:
                call()
                self._change_done((t, key, None))
            except (model.ChangeRefused, OSError, ValueError) as e:
                self._change_done((t, key, str(e)))
            return True
        relay = self._relay

        def work():
            try:
                call()
                relay.changed.emit((t, key, None))
            except (model.ChangeRefused, OSError, ValueError) as e:
                relay.changed.emit((t, key, str(e)))
        th = threading.Thread(target=work, name="change", daemon=True)
        self.workers = [w for w in self.workers if w.is_alive()] + [th]
        th.start()
        return True

    def _change_done(self, r):
        t, key, err = r
        if err:
            self.messages.append({"name": "changeFailed", "text": err, "time": time.time()})
            QMessageBox.warning(self, TITLE, "%s\n\nNothing else was changed." % err)
        self.rescan()

    def confirm(self, text):
        if os.environ.get("NFUA_TASKSCHED_CONFIRM") in ("yes", "no"):     # tests
            return os.environ["NFUA_TASKSCHED_CONFIRM"] == "yes"
        r = QMessageBox.question(self, TITLE, text, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                 QMessageBox.StandardButton.No)
        return r == QMessageBox.StandardButton.Yes

    def properties(self, t):
        editable = t.owned and "edit" in t.ops
        reason = "" if editable else (
            "This task was not created in Task Scheduler: these pages are read-only. " +
            ("Use NFUA Startup to change log-on programs." if t.kind == "logon" else
             "Edit... (Actions pane) changes this cron line." if "change" in t.ops and t.kind == "cron" else
             "Edit... (Actions pane) changes its triggers and command through a drop-in; Run, End, Enable, "
             "Disable and Delete are there too." if "change" in t.ops else "This cron file is read-only.") +
            (" System tasks show a warning and ask for your password (polkit)." if t.admin else ""))
        hist = model.history(self.tools, t) if t.kind == "timer" else None
        opener = None
        if not editable and t.kind == "timer" and t.paths:
            opener = lambda _c=False, t=t: self.open_unit_file(t)
            reason += " The unit file can be opened in the text editor (Open unit file)."
        d = dialogs.TaskDialog(self.look, self, task=t, editable=editable, reason=reason, history=hist,
                               open_file=opener)
        self.dialogs.append(d)
        d.finished.connect(lambda rc, d=d: self._props_done(d, rc))
        d.open()
        return d

    def _props_done(self, d, rc):
        if d in self.dialogs:
            self.dialogs.remove(d)
        if rc and d.editable and d.task is not None:
            try:
                self.changes.update(d.task, d.result_spec())
            except (model.ChangeRefused, ValueError, OSError) as e:
                QMessageBox.warning(self, TITLE, str(e))
            self.rescan()

    def create_basic(self):
        d = dialogs.BasicWizard(self.look, self)
        self.dialogs.append(d)
        d.finished.connect(lambda rc, d=d: self._wizard_done(d, rc))
        d.open()
        return d

    def _wizard_done(self, d, rc):
        if d in self.dialogs:
            self.dialogs.remove(d)
        if not rc:
            return
        try:
            name = self.changes.create(d.spec())
        except (model.ChangeRefused, ValueError, OSError) as e:
            QMessageBox.warning(self, TITLE, str(e))
            return
        self.load_now()
        self.select_task("user:" + name)
        if d.open_props.isChecked():
            t = self.snap.get("user:" + name)
            if t:
                self.properties(t)

    def create_task(self, spec=None):
        d = dialogs.TaskDialog(self.look, self, spec=spec or {
            "name": "", "description": "", "author": model.user_name(), "triggers": [], "actions": [],
            "settings": dict(units.DEFAULT_SETTINGS), "enabled": True})
        self.dialogs.append(d)
        d.finished.connect(lambda rc, d=d: self._create_done(d, rc))
        d.open()
        return d

    def _create_done(self, d, rc):
        if d in self.dialogs:
            self.dialogs.remove(d)
        if not rc:
            return
        try:
            name = self.changes.create(d.result_spec())
        except (model.ChangeRefused, ValueError, OSError) as e:
            QMessageBox.warning(self, TITLE, str(e))
            return
        self.load_now()
        self.select_task("user:" + name)

    def open_unit_file(self, t):
        """The .timer file in the default text editor (xdg-open; $NFUA_TASKSCHED_OPENER in tests).
        Opening changes nothing; what the user edits there is their own change."""
        path = t.paths[0] if t.paths else ""
        if not path or not os.path.exists(path):
            QMessageBox.warning(self, TITLE, "The unit file of %s was not found." % t.name)
            return False
        opener = os.environ.get("NFUA_TASKSCHED_OPENER") or "xdg-open"
        try:
            restart.launch([opener, path], drop_prefixes=("NFUA_TASKSCHED_",))
        except OSError as e:
            QMessageBox.warning(self, TITLE, "The unit file could not be opened: %s" % e)
            return False
        return True

    def open_autoruns(self):
        argv = apps.run_args("nfua-startup")
        if not argv:                       # not installed: its folder next to this app's
            d = apps.folder("nfua-startup")
            argv = ["/usr/bin/python3", os.path.join(d, "run.py")] if d else None
        if not argv:
            QMessageBox.warning(self, TITLE, "NFUA Startup is not installed.")
            return
        try:
            restart.launch(argv, drop_prefixes=("NFUA_TASKSCHED_",))
        except Exception as e:
            QMessageBox.warning(self, TITLE, "NFUA Startup could not be started: %s" % e)

    def about(self):
        t = self.cfg.data.get("theme", "follow")
        dark = True if t == "dark" else False if t == "light" else None
        dlg = about.AboutDialog(
            self,
            title="Task Scheduler",
            summary="Views and manages your systemd user timers, system timers, cron jobs, and log-on tasks.",
            features=(
                "Create tasks with the Create Basic Task wizard or full Create Task dialog",
                "Run, end, enable, disable, edit, export, or delete scheduled tasks",
                "Inspect triggers, actions, history, and next or last run status",
                "System timers and cron jobs ask for confirmation and polkit authentication",
            ),
            shortcuts=(
                ("F5", "Refresh task list"),
                ("Enter", "Open selected task properties"),
                ("Delete", "Delete selected task"),
            ),
            icon=icons.app_icon(),
            extra="Tasks created here are user timers named %s*; changes are written to %s." % (
                units.PREFIX, model.log_path()),
            dark=dark,
            scale=self.look.s,
        )
        dlg.show()
        self.about_box = dlg
        return dlg

    def toggle_tree(self, on):
        self.nav.setVisible(on)

    def set_actions_pane(self, on, save=True):
        self.pane_scroll.setVisible(bool(on))
        self.acts["pane"].setChecked(bool(on))
        if save:
            self.cfg.set("actions_pane", bool(on))

    def set_theme(self, which, save=True):
        if save:
            self.cfg.set("theme", which)
        self.sync_theme_checks()
        f = getattr(QApplication.instance(), "_tasksched_follow", None)
        if f is not None:
            f.apply()

    def sync_theme_checks(self):
        cur = self.cfg.data.get("theme", "follow")
        for k in ("follow", "dark", "light"):
            x = self.acts.get("theme_" + k)
            if x:
                x.setChecked(k == cur)

    def region_changed(self):
        self.fill()

    # ---------------------------------------------------------------- following changes
    def watch(self):
        if not hasattr(self, "fswatch"):
            self.fswatch = QFileSystemWatcher(self)
            self.fswatch.directoryChanged.connect(self._changed)
            self.fswatch.fileChanged.connect(self._changed)
        user, sysdirs = model.autostart_dirs()
        etc = os.environ.get("NFUA_TASKSCHED_ETC") or "/etc"
        want = [model.unit_dir(), user, os.path.join(etc, "cron.d"), os.path.join(etc, "crontab")] + sysdirs
        want = [p for p in want if os.path.exists(p)]
        if not os.path.exists(model.unit_dir()) and os.path.isdir(os.path.dirname(model.unit_dir())):
            want.append(os.path.dirname(model.unit_dir()))
        have = set(self.fswatch.directories() + self.fswatch.files())
        new = [p for p in want if p not in have]
        if new:
            self.fswatch.addPaths(new)
        self.watch_bus()

    def _changed(self, *_):
        self.events += 1
        self.debounce.start()

    def watch_bus(self):
        """systemd's own signals for the units on the list (no polling)."""
        if self.tools.bin or os.environ.get("NFUA_TASKSCHED_BUS") == "off":
            return
        try:
            from PyQt6.QtDBus import QDBusConnection, QDBusMessage
        except ImportError:
            return
        if not hasattr(self, "_buses"):
            self._buses = {}
            for scope, bus in (("user", QDBusConnection.sessionBus()), ("system", QDBusConnection.systemBus())):
                if not bus.isConnected():
                    continue
                self._buses[scope] = bus
                m = QDBusMessage.createMethodCall("org.freedesktop.systemd1", "/org/freedesktop/systemd1",
                                                  "org.freedesktop.systemd1.Manager", "Subscribe")
                bus.asyncCall(m)
                for sig in ("UnitNew", "UnitRemoved", "Reloading", "UnitFilesChanged"):
                    bus.connect("org.freedesktop.systemd1", "/org/freedesktop/systemd1",
                                "org.freedesktop.systemd1.Manager", sig, self._bus_signal)
        for t in self.snap.tasks if self.snap else []:
            if t.kind != "timer" or t.scope not in self._buses:
                continue
            for u in (t.unit, t.service):
                path = "/org/freedesktop/systemd1/unit/" + _bus_escape(u)
                key = (t.scope, path)
                if key in self.bus_paths:
                    continue
                self.bus_paths.add(key)
                self._buses[t.scope].connect("org.freedesktop.systemd1", path, "org.freedesktop.DBus.Properties",
                                             "PropertiesChanged", self._bus_signal)

    def _bus_signal(self, msg):
        self._changed()

    if QDBusMessage is not None:
        _bus_signal = pyqtSlot(QDBusMessage)(_bus_signal)

    # ---------------------------------------------------------------- state
    def status(self):
        s = self.snap
        st = {"visible": self.isVisible(), "scans": self.scans, "events": self.events,
              "folder": None if self.folder is None else (self.folder or "Task Scheduler Library"),
              "selected": (self.current_task().id if self.current_task() else None),
              "counts": s.counts() if s else {}, "errors": s.errors if s else [],
              "dialogs": [d.objectName() for d in self.dialogs],
              "actions_pane": self.pane_scroll.isVisible()}
        st.update(QApplication.instance()._tasksched_follow.status_fields())
        return st

    def showEvent(self, e):
        super().showEvent(e)
        if getattr(self, "_saved_splits", None) is not None:
            sizes, self._saved_splits = self._saved_splits, None
            # once the window has its real size (a splitter that is not laid out yet squeezes the list)
            QTimer.singleShot(0, lambda: (restore_sizes(self.split, sizes[0]), restore_sizes(self.vsplit, sizes[1])))

    def save_state(self):
        if getattr(self, "_embed", None) is not None:
            return                             # embedded in Computer Management: its place is the host's
        g = qws.save(self, self.track)
        config.merge_write(state_path(), {"geometry": g, "splitter": self.split.sizes(),
                                          "vsplit": self.vsplit.sizes()})

    def closeEvent(self, e):
        try:
            self.save_state()
        except Exception:
            pass
        super().closeEvent(e)


class SortItem(QTreeWidgetItem):
    keys = {}

    def __lt__(self, other):
        c = self.treeWidget().sortColumn() if self.treeWidget() else 0
        if c in self.keys:
            return self.keys[c] < getattr(other, "keys", {}).get(c, 0)
        return self.text(c).lower() < other.text(c).lower()


def restore_sizes(split, sizes):
    """A saved QSplitter size list back, only when it fits this splitter (one whole number >= 0 per pane,
    not all 0); anything else keeps the defaults."""
    if (isinstance(sizes, list) and len(sizes) == split.count() and sizes
            and all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 100000 for v in sizes)
            and sum(sizes) > 0):
        split.setSizes(sizes)
        return True
    return False


def _bus_escape(name):
    """A unit name as the last part of systemd's object path, the way systemd encodes it
    (bus_label_escape): [A-Za-z0-9] stay, every other byte of the UTF-8 text is _xx, a FIRST character that
    is a digit is _3x too (a path element may not start with a digit; "0anacron.timer" is
    _30anacron_2etimer), and an empty name is "_". The digit rule was missing: such units' signals were
    never heard."""
    if not name:
        return "_"
    out = []
    for i, b in enumerate(name.encode("utf-8")):
        if (0x41 <= b <= 0x5a or 0x61 <= b <= 0x7a) or (i > 0 and 0x30 <= b <= 0x39):
            out.append(chr(b))
        else:
            out.append("_%02x" % b)
    return "".join(out)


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

    app._tasksched_follow = qmode.follow(app, restyle, "apps", colours=looks.use,
                                         pin=lambda: cfg.data.get("theme", "follow"))
    app.setWindowIcon(icons.app_icon())
    win = holder["win"] = TaskScheduler(look, cfg)
    return app, win


def apply_setting(win, key, value):
    """--set from outside: the same path as the View menu."""
    if key == "theme":
        win.set_theme(value)
    elif key == "actions_pane":
        win.set_actions_pane(value)


def main(select=None, create=None, embed=None):
    lock = instance.lock(APP) if embed is None else "embedded"
    if lock is None:
        line = ("SELECT\t" + select) if select else ("CREATE\t" + json.dumps(create)) if create else "SHOW"
        return 0 if instance.hand_over(SOCK, line, wait=8) else 1
    wire.migrate()                       # once: the old settings / data folders -> ~/.config/nfua/tasksched, ...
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
            t = win.find_task(line[7:])
            if t is None:
                return "ERR no task matches %s" % line[7:]
            win.select_task(t.id)
            return "OK " + t.id
        if line.startswith("CREATE\t"):
            widgets.raise_window(win)
            try:
                spec = json.loads(line[7:])
            except ValueError:
                return "ERR bad task"
            win.create_task(spec)
            return "OK"
        if line.startswith("ACTION\t"):                   # tests: the Actions pane / menu by key
            return "OK" if win.do_action(line[7:]) is not None else "ERR not available"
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
    win.nav.setFocus()
    if select:
        QTimer.singleShot(0, lambda: (win.select_task(win.find_task(select).id) if win.find_task(select) else None))
    if create:
        QTimer.singleShot(0, lambda: win.create_task(create))
    app.exec()
    if server is not None:
        server.close()
    return leave.leave(0, threads=[w for w in win.workers if w.is_alive()])
