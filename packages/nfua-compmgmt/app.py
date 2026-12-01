"""Computer Management's window: menu bar, toolbar, console tree, the middle pane and the Actions
pane, as classic compmgmt.msc (MMC) draws them.

The snap-ins are the shell's own apps, each in its own process, shown inside the middle pane
(snapin.py). An app that does not have the embedding hook yet opens in its own window from a
link on its page. Local Users and Groups and Performance are drawn here (pages.py, read-only).
Nothing in this window changes the system; every hosted app keeps its own change gate."""

import base64
import json
import os
import subprocess
import threading
import time

from PyQt6.QtCore import QByteArray, QObject, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QActionGroup, QIcon, QKeySequence, QPixmap
from PyQt6.QtWidgets import (QApplication, QCheckBox, QDialog, QDialogButtonBox, QLabel, QMainWindow, QMenu,
                             QPushButton, QScrollArea, QSizePolicy, QSplitter, QStackedWidget, QToolBar,
                             QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from nfua_common import cli, config, fmt, instance, paths, scale
from nfua_common.qt import about, accesskeys, leave, widgets
from nfua_common.qt import mode as qmode
from nfua_common.qt import winstate as qws
from nfua_common.qt.instance import QtLineServer

import icons
import look as looks
import pages
import shares
import snapin
import snapins
import users
import wire
from look import Look

APP = wire.APP
TITLE = "Computer Management"
SOCK = instance.socket_path(APP)
DEFAULTS = {"theme": "follow", "actions_pane": True, "console_tree": True, "toolbar": True, "statusbar": True}
KEYS = {
    "theme": cli.Word("follow", ("follow", "dark", "light"), "View > Theme: follow the shell (apps key), or pin Dark / Light"),
    "actions_pane": cli.Bool(True, "View > Customize > Action pane"),
    "console_tree": cli.Bool(True, "View > Customize > Console tree"),
    "toolbar": cli.Bool(True, "View > Customize > Standard toolbar"),
    "statusbar": cli.Bool(True, "View > Customize > Status bar"),
    "refresh": cli.Action("read the shown page again (Refresh)"),
}
HOST_KEYS = ("alt+f", "alt+a", "alt+v", "alt+h", "F10")
ROLE_NODE = Qt.ItemDataRole.UserRole          # node id ("devmgmt") or "<snap>:<path>" for an app's own items
ROLE_DRAWN = Qt.ItemDataRole.UserRole + 2     # the drawn icon's name of an app's own tree item (redrawn on a theme switch)


def sip_deleted(obj):
    try:
        from PyQt6 import sip
        return sip.isdeleted(obj)
    except ImportError:
        return False


def probe_settings_page():
    """Settings' accounts page name, or "" (Settings missing, slow, or without such a page). Runs on a
    worker thread (Background): `nfua-settings --list-pages` can take seconds."""
    exe = wire.command("nfua-settings")
    if not exe:
        return ""
    try:
        r = subprocess.run([exe, "--list-pages", "--json"], capture_output=True, text=True, timeout=8,
                           env=dict(hosted_env(), QT_QPA_PLATFORM="offscreen"), stdin=subprocess.DEVNULL)
        names = set()
        for p in json.loads(r.stdout or "[]"):
            if isinstance(p, dict):
                names.add(p.get("name", ""))
                names.update(p.get("aliases", []) or [])
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""
    return next((w for w in ("accounts", "yourinfo", "otherusers", "signinoptions", "sign-in-options") if w in names), "")
SKIP_FILE = ("exit", "close", "quit")


def settings_path():
    return paths.config_dir(wire.FILES, "settings.json")


def state_path():
    return paths.config_dir(wire.FILES, "state.json")


def log_dir():
    return paths.cache_dir(wire.FILES)


def hosted_env():
    """The environment for a hosted app: the session's own (Qt scaling as the session has it,
    not our model-B switch-off), keeping every automation-session marker variable: an agent
    session that starts Computer Management must stay read-only in every snap-in (each app's own
    gate decides)."""
    env = scale.original_env()
    for k in ("DESKTOP_STARTUP_ID", "XDG_ACTIVATION_TOKEN", "INVOCATION_ID", "JOURNAL_STREAM",
              "MANAGERPID", "SYSTEMD_EXEC_PID", "NOTIFY_SOCKET"):
        env.pop(k, None)
    env[wire.ENV + "HOSTED"] = "1"
    return env


def start_detached(argv):
    """Open an app's own window (no hook yet, Task Manager, Settings): detached, the session's
    environment with automation-session markers kept (see hosted_env)."""
    env = hosted_env()
    env.pop(wire.ENV + "HOSTED", None)
    try:
        subprocess.Popen(argv, env=env, cwd=snapins.home(), stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        return False


_ICON_CACHE = {}


def png_icon(b64):
    if not b64:
        return QIcon()
    ic = _ICON_CACHE.get(b64)
    if ic is None:
        pm = QPixmap()
        pm.loadFromData(QByteArray(base64.b64decode(b64)), "PNG")
        ic = _ICON_CACHE[b64] = QIcon(pm)
    return ic


def plain(text):
    return (text or "").replace("&&", "\0").replace("&", "").replace("\0", "&").split("\t")[0].strip()


class Background(QObject):
    """Runs a blocking read (testparm / net, the sharing service's GetSessions on the system bus,
    Settings' page list) on a worker thread; the result comes back on the UI thread through a
    queued signal, so the window never waits on another program or the bus (wave B2)."""

    done = pyqtSignal(object, object)          # (callback, result or the exception)

    def __init__(self, parent):
        super().__init__(parent)
        self.running = 0
        self.done.connect(self._deliver)

    def _deliver(self, callback, result):
        self.running -= 1
        callback(result)

    def run(self, fn, callback):
        self.running += 1

        def work():
            try:
                r = fn()
            except Exception as e:             # noqa: BLE001  shown by the callback, never lost
                r = e
            try:
                self.done.emit(callback, r)
            except RuntimeError:               # the window is gone
                pass
        threading.Thread(target=work, name="compmgmt-read", daemon=True).start()


class ActionsPane(QWidget):
    """MMC's Actions pane: 'Actions', then sections of rows (a row may open a menu)."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("actionsPane")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        t = QLabel("Actions")
        t.setObjectName("actionsTitle")
        lay.addWidget(t)
        self.body = QVBoxLayout()
        self.body.setSpacing(0)
        lay.addLayout(self.body)
        lay.addStretch(1)
        self.collapsed = set()
        self.rows = []

    def set_sections(self, sections):
        """sections: [(title, [(text, icon_name or QIcon or None, enabled, fn_or_menu_builder, is_menu)])]."""
        while self.body.count():
            w = self.body.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.rows = []
        px = self.win.look.px
        for title, items in sections:
            # X3: a section is titled with a node's, account's or share's own name ("A & B" stays text)
            h = QPushButton(("▸  " if title in self.collapsed else "▾  ") + title.replace("&", "&&"))
            h.setObjectName("sectionHead")
            h.setFlat(True)
            h.clicked.connect(lambda _c=False, t=title: self._toggle(t))
            self.body.addWidget(h)
            if title in self.collapsed:
                continue
            for text, icon, enabled, fn, is_menu in items:
                b = QToolButton()
                b.setObjectName("action")
                b.setText(text + ("   ▸" if is_menu else ""))
                if isinstance(icon, str):
                    b.setIcon(icons.icon(icon, px(16)))
                elif isinstance(icon, QIcon):
                    b.setIcon(icon)
                else:                                 # keeps the text left, in line with the others
                    blank = QPixmap(px(16), px(16))
                    blank.fill(Qt.GlobalColor.transparent)
                    b.setIcon(QIcon(blank))
                b.setIconSize(QSize(px(16), px(16)))
                b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
                b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                b.setEnabled(enabled)
                b.setAutoRaise(True)
                if is_menu:
                    b.clicked.connect(lambda _c=False, f=fn, btn=b: self._popup(f, btn))
                else:
                    b.clicked.connect(lambda _c=False, f=fn: f())
                self.body.addWidget(b)
                self.rows.append((title, text, b))

    def _popup(self, builder, button):
        m = QMenu(self)
        builder(m)
        if not m.isEmpty():
            m.exec(button.mapToGlobal(button.rect().topLeft()))

    def _toggle(self, title):
        self.collapsed ^= {title}
        self.win.update_actions()


class CustomizeDialog(QDialog):
    """View > Customize...: MMC's 'Customize View' (the parts that exist here)."""

    def __init__(self, win):
        super().__init__(win)
        self.setWindowTitle("Customize View")
        px = win.look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(12), px(12), px(12), px(12))
        lay.addWidget(QLabel("Select or clear the check boxes to show or hide items in the console window."))
        self.boxes = {}
        for key, text in (("console_tree", "Console tree"), ("toolbar", "Standard toolbar"),
                          ("statusbar", "Status bar"), ("actions_pane", "Action pane")):
            cb = QCheckBox(text)
            cb.setChecked(bool(win.cfg.data.get(key, True)))
            cb.toggled.connect(lambda on, k=key: win.set_option(k, on))
            lay.addWidget(cb)
            self.boxes[key] = cb
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        box.accepted.connect(self.accept)
        lay.addWidget(box)


class ComputerManagement(QMainWindow):
    def __init__(self, look, cfg):
        super().__init__()
        self.look = look
        self.cfg = cfg
        self.setWindowTitle(TITLE)
        self.hosts = {}           # snap id -> SnapinHost
        self.host_pages = {}      # snap id -> QStackedWidget (notice | host)
        self.pages = {}           # node id -> page widget
        self.items = {}           # node key -> QTreeWidgetItem
        self.history = []
        self.hpos = -1
        self.navigating = False
        self.syncing = False
        self.snapshot = None      # users.Snapshot
        self.settings_page = None   # None: not asked yet; "" while asking or when Settings has no accounts page
        self.bg = Background(self)  # blocking reads off the UI thread
        self.share_seq = 0          # Shared Folders reads: the newest asked per page, the newest applied
        self.share_want = {}
        self.share_applied = 0
        self.track = qws.NormalTracker(self)
        self.focus_mgr = snapin.FocusManager(self)
        self.build_ui()

    # ================================================================== building
    def build_ui(self):
        px = self.look.px
        a = self.actions_ = {}

        def act(key, text, slot=None, shortcut=None, icon=None, checkable=False, tip=None):
            x = QAction(text, self)
            if shortcut:
                x.setShortcut(QKeySequence(shortcut))
            if icon:
                x.setIcon(icons.icon(icon, px(16)))
                x.setProperty("glyph", icon)
            x.setCheckable(checkable)
            if tip:
                x.setToolTip(tip)
            if slot:
                x.triggered.connect(slot)
            a[key] = x
            return x

        act("exit", "E&xit", self.close)
        act("back", "Back", self.go_back, "Alt+Left", "back", tip="Back")
        act("forward", "Forward", self.go_forward, "Alt+Right", "forward", tip="Forward")
        act("up", "Up One Level", self.go_up, None, "up", tip="Up One Level")
        act("tree", "Show/Hide Console Tree", lambda c: self.set_option("console_tree", c), None, "tree", True,
            tip="Show/Hide Console Tree")
        act("pane", "Show/Hide Action Pane", lambda c: self.set_option("actions_pane", c), None, "pane", True,
            tip="Show/Hide Action Pane")
        act("properties", "P&roperties", self.properties, "Alt+Return", "properties", tip="Properties")
        act("refresh", "Re&fresh", self.refresh, "F5", "refresh", tip="Refresh")
        act("help", "&Help Topics", self.about, None, "help", tip="Help")
        act("about", "&About Computer Management", self.about)
        act("customize", "C&ustomize...", self.customize)
        a["tree"].setChecked(bool(self.cfg.data.get("console_tree", True)))
        a["pane"].setChecked(bool(self.cfg.data.get("actions_pane", True)))
        g = QActionGroup(self)
        for key, text in (("follow", "&Follow the shell"), ("dark", "&Dark"), ("light", "&Light")):
            x = act("theme_" + key, text, lambda _c=False, k=key: self.set_option("theme", k), checkable=True)
            g.addAction(x)
        a["theme_" + self.cfg.data.get("theme", "follow")].setChecked(True)

        mb = self.menuBar()
        self.menus = {}
        for title in ("&File", "&Action", "&View", "&Help"):
            m = mb.addMenu(title)
            m.aboutToShow.connect(lambda m=m, t=plain(title): self.fill_menu(t, m))
            self.menus[plain(title)] = m

        tb = self.toolbar = QToolBar("Standard")
        tb.setObjectName("toolbar")
        tb.setMovable(False)
        tb.setIconSize(QSize(px(16), px(16)))
        for k in ("back", "forward", "|", "up", "tree", "|", "properties", "refresh", "|", "help", "pane"):
            if k == "|":
                tb.addSeparator()
            else:
                tb.addAction(a[k])
        self.snap_tb_sep = tb.addSeparator()
        self.snap_tb_actions = []
        self.addToolBar(tb)

        central = QWidget()
        central.setObjectName("central")
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(max(1, px(1)))
        self.split.setChildrenCollapsible(False)
        self.nav = QTreeWidget()
        self.nav.setObjectName("nav")
        self.nav.setHeaderHidden(True)
        self.nav.setIconSize(QSize(px(16), px(16)))
        self.nav.setUniformRowHeights(True)
        self.nav.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.nav.customContextMenuRequested.connect(self.tree_menu)
        self.nav.currentItemChanged.connect(self.on_current)
        self.nav.setMinimumWidth(px(120))
        self.split.addWidget(self.nav)
        self.middle = QStackedWidget()
        self.middle.setObjectName("middle")
        self.split.addWidget(self.middle)
        self.pane = ActionsPane(self)
        self.pane_scroll = QScrollArea()
        self.pane_scroll.setWidget(self.pane)
        self.pane_scroll.setWidgetResizable(True)
        self.pane_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.pane_scroll.setMinimumWidth(px(150))
        self.split.addWidget(self.pane_scroll)
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setStretchFactor(2, 0)
        cl.addWidget(self.split, 1)
        self.setCentralWidget(central)
        self.status_label = QLabel("")
        self.statusBar().addWidget(self.status_label, 1)
        self.statusBar().setSizeGripEnabled(True)
        self.populate_tree()
        for t, m in self.menus.items():
            self.fill_menu(t, m)
        self.apply_options()

    def populate_tree(self):
        px = self.look.px
        for n in snapins.NODES:
            node = snapins.BY_ID[n[0]]
            parent = self.items.get(node["parent"]) if node["parent"] else None
            it = QTreeWidgetItem(parent if parent is not None else self.nav, [node["name"]])
            it.setData(0, ROLE_NODE, node["id"])
            state = snapins.node_state(node["id"])
            greyed = state in ("absent", "not_installed", "missing")
            it.setIcon(0, (icons.disabled_icon if greyed else icons.icon)(node["icon"], px(16)))
            if greyed:
                it.setForeground(0, self.palette().placeholderText())
            self.items[node["id"]] = it
        if snapins.accounts_hosted():                  # User Accounts brings its own Users / Groups
            for k in ("lusrmgr/users", "lusrmgr/groups"):
                it = self.items.pop(k)
                it.parent().removeChild(it)
        self.items["compmgmt"].setExpanded(True)

    @staticmethod
    def kind_of(snap):
        """The node's kind as shown now: Local Users and Groups is hosted when User Accounts (nfua-accounts) has the hook."""
        if snap == "lusrmgr" and snapins.accounts_hosted():
            return "hosted"
        n = snapins.BY_ID.get(snap)
        return n["kind"] if n else None

    # ================================================================== options
    def set_option(self, key, value, save=True):
        if key == "theme":
            value = value if value in ("follow", "dark", "light") else "follow"
            self.actions_["theme_" + value].setChecked(True)
        else:
            value = bool(value)
        if save:
            self.cfg.set(key, value)
        else:
            self.cfg.data[key] = value
        if key == "actions_pane":
            for h in self.hosts.values():
                if h.state == "ready" and h.info.get("pane"):
                    h.send("@PANE %d" % (1 if value else 0))
        if key == "theme":
            f = getattr(QApplication.instance(), "_nfua_compmgmt_follow", None)
            if f is not None:
                f.apply()
        self.apply_options()

    def apply_options(self):
        d = self.cfg.data
        self.nav.setVisible(bool(d.get("console_tree", True)))
        self.toolbar.setVisible(bool(d.get("toolbar", True)))
        self.statusBar().setVisible(bool(d.get("statusbar", True)))
        self.actions_["tree"].setChecked(bool(d.get("console_tree", True)))
        self.actions_["pane"].setChecked(bool(d.get("actions_pane", True)))
        self.update_actions()

    # ================================================================== tree and pages
    def node_key(self, item=None):
        it = item or self.nav.currentItem()
        return it.data(0, ROLE_NODE) if it is not None else None

    @staticmethod
    def split_key(key):
        """'eventvwr:0/1' -> ('eventvwr', '0/1'); 'devmgmt' -> ('devmgmt', None)."""
        if key and ":" in key:
            s, _, p = key.partition(":")
            return s, p
        return key, None

    def select(self, key):
        it = self.items.get(key)
        if it is None:
            return False
        p = it.parent()
        while p is not None:
            p.setExpanded(True)
            p = p.parent()
        self.nav.setCurrentItem(it)
        self.nav.scrollToItem(it)
        return True

    def on_current(self, cur, _prev):
        if cur is None:
            return
        key = self.node_key(cur)
        if not self.navigating:
            del self.history[self.hpos + 1:]
            if not self.history or self.history[-1] != key:
                self.history.append(key)
            self.hpos = len(self.history) - 1
        self.show_node(key)

    def show_node(self, key):
        snap, path = self.split_key(key)
        node = snapins.BY_ID.get(snap)
        if node is None:
            return
        page = self.page_for(snap)
        self.middle.setCurrentWidget(page)
        if self.kind_of(snap) == "hosted":
            host = self.hosts.get(snap)
            if host is not None and host.state == "ready" and not self.syncing:
                if path is not None:
                    host.send("@TREESEL " + path)
                elif host.info.get("tree") and host.tree:
                    host.send("@TREESEL 0")
        self.update_actions()
        self.update_snap_toolbar()
        self.update_status()

    def page_for(self, snap):
        page = self.pages.get(snap)
        if page is not None:
            if snap in self.hosts or self.kind_of(snap) != "hosted":
                return page
        node = snapins.BY_ID[snap]
        kind = self.kind_of(snap)
        look = self.look
        if kind == "folder":
            page = pages.ListPage(look, ["Name", "Description"], [220, 420], sortable=False)
            px = look.px
            page.set_rows([(c["id"], [c["name"], c["desc"]],
                            (("disabled", c["icon"]) if snapins.node_state(c["id"]) in ("absent", "not_installed", "missing")
                             else c["icon"]), True) for c in snapins.children(snap)])
            page.activated.connect(self.select)
        elif kind == "users":
            page = self.users_page(snap)
        elif kind == "shares":
            page = self.shares_page(snap)
        elif kind == "perf":
            page = pages.PerfPage(look, self.open_taskmgr, fmt)
        elif kind == "absent":
            page = pages.NoticePage(look, node["icon"], "WMI Control is not available on this PC",
                                    "WMI Control configures a management service that this computer does not "
                                    "have: there is nothing to configure here. System information is in "
                                    "System Information (msinfo32) and in Device Manager.", disabled_icon=True)
        else:
            page = self.hosted_page(snap)
        self.pages[snap] = page
        self.middle.addWidget(page)
        return page

    # ------------------------------------------------------------------ hosted apps
    def hosted_page(self, snap):
        info = snapins.app_info(snap)
        node = snapins.BY_ID[snap]
        look = self.look
        if info["state"] == "missing":
            return pages.NoticePage(look, node["icon"], "%s isn't on this PC" % info["title"],
                                    "Computer Management could not find %s (%s)." % (info["title"], info["run"]),
                                    disabled_icon=True)
        if info["state"] == "not_installed":
            return pages.NoticePage(look, node["icon"], "Folder sharing isn't installed",
                                    "Shared Folders shows the folders this computer shares on the network, who "
                                    "is connected and which files are open. It becomes available once "
                                    "folder sharing (nfua-sharing) is installed.", disabled_icon=True)
        if info["state"] == "window" or not snapin.xfocus.available():
            why = ("%s can't be shown inside Computer Management yet: it does not have the embedding "
                   "hook. It opens in its own window." % info["title"]) if info["state"] == "window" else \
                  "Embedding needs the X11 display; %s opens in its own window." % info["title"]
            return pages.NoticePage(look, node["icon"], info["title"], why,
                                    [("open", "Open %s" % info["title"], lambda _c=False, s=snap: self.open_own_window(s))])
        stack = QStackedWidget()
        stack.setObjectName("page")
        notice = pages.NoticePage(look, node["icon"], info["title"], "Loading %s..." % info["title"],
                                  [("restart", "Start %s again" % info["title"], lambda _c=False, s=snap: self.restart_host(s)),
                                   ("open", "Open %s in its own window" % info["title"],
                                    lambda _c=False, s=snap: self.open_own_window(s))])
        notice.buttons["restart"].hide()
        notice.buttons["open"].hide()
        stack.addWidget(notice)
        host = snapin.SnapinHost({"id": snap, "name": info["title"]}, self.focus_mgr, info["command"],
                                 env=hosted_env(), log_dir=log_dir(), keys=HOST_KEYS)
        stack.addWidget(host)
        stack.setCurrentWidget(host)          # shown (and so given its native size) before the app starts
        stack.notice = notice
        self.hosts[snap] = host
        self.host_pages[snap] = stack
        host.ready.connect(lambda s=snap: self.host_ready(s))
        host.menusChanged.connect(self.update_actions)
        # the app's own toolbar changed (its Properties got enabled / greyed with its selection): our
        # standard Properties / Refresh follow it at once, not only at the next node change
        host.toolbarChanged.connect(lambda s=snap: (self.update_snap_toolbar(), self.update_actions()))
        host.treeChanged.connect(lambda s=snap: self.host_tree(s))
        host.treeSelected.connect(lambda path, s=snap: self.host_selected(s, path))
        host.keyForwarded.connect(self.host_key)
        host.exited.connect(lambda reason, s=snap: self.host_exited(s, reason))
        QTimer.singleShot(0, host.start)
        return stack

    def host_ready(self, snap):
        self.update_actions()
        self.update_snap_toolbar()
        self.update_status()
        host = self.hosts[snap]
        if host.info.get("pane") and not self.cfg.data.get("actions_pane", True):
            host.send("@PANE 0")             # shown / hidden, never saved into the app's settings

    def host_exited(self, snap, reason):
        stack = self.host_pages.get(snap)
        if stack is None:
            return
        n = stack.notice
        n.set_text(text=reason + " " + "Start it again, or open it in its own window.")
        n.buttons["restart"].show()
        n.buttons["open"].show()
        stack.setCurrentWidget(n)
        it = self.items.get(snap)
        if it is not None:
            for i in reversed(range(it.childCount())):
                it.removeChild(it.child(i))
        self.update_actions()
        self.update_snap_toolbar()

    def restart_host(self, snap):
        host = self.hosts.get(snap)
        stack = self.host_pages.get(snap)
        if host is None or stack is None:
            return
        stack.notice.set_text(text="Loading %s..." % host.snap["name"])
        stack.notice.buttons["restart"].hide()
        stack.notice.buttons["open"].hide()
        stack.setCurrentWidget(host)
        host.start()

    def open_own_window(self, snap):
        info = snapins.app_info(snap)
        if not info or info["state"] in ("missing", "not_installed"):
            return False
        ok = start_detached(info["command"])
        self.status_label.setText(("Opened %s in its own window." if ok else "%s could not be started.") % info["title"])
        return ok

    def host_tree(self, snap):
        """The app's own navigation tree, under its node (one root = the node itself)."""
        host = self.hosts[snap]
        top = self.items.get(snap)
        if top is None:
            return
        px = self.look.px
        cur = self.node_key()
        expanded = set()

        def remember(it):
            for i in range(it.childCount()):
                c = it.child(i)
                if c.isExpanded():
                    expanded.add(c.data(0, ROLE_NODE))
                remember(c)
        remember(top)
        self.syncing = True
        try:
            for i in reversed(range(top.childCount())):
                top.removeChild(top.child(i))
            roots = host.tree
            kids = roots[0].get("k", []) if len(roots) == 1 else roots

            def add(parent, node):
                key = "%s:%s" % (snap, node["p"])
                it = QTreeWidgetItem(parent, [node.get("t", "")])
                it.setData(0, ROLE_NODE, key)
                if node.get("i"):
                    it.setIcon(0, png_icon(node["i"]))
                else:
                    it.setIcon(0, icons.icon("folder", px(16)))
                    it.setData(0, ROLE_DRAWN, "folder")      # X4: drawn again in the new mode's colours
                if not node.get("on", True):
                    it.setDisabled(True)
                self.items[key] = it
                for c in node.get("k", []):
                    add(it, c)
                if key in expanded or (node.get("x") and key not in expanded and not expanded):
                    it.setExpanded(True)
            for k in [key for key in self.items if key.startswith(snap + ":")]:
                self.items.pop(k, None)
            for node in kids:
                add(top, node)
            if cur and cur in self.items:
                self.nav.setCurrentItem(self.items[cur])
        finally:
            self.syncing = False
        if not getattr(host, "tree_seen", False):
            host.tree_seen = True
            if cur == snap:                   # the node itself: the app's root page (Overview)
                host.send("@TREESEL 0")

    def host_selected(self, snap, path):
        roots = self.hosts[snap].tree
        key = snap if (len(roots) == 1 and path == "0") else "%s:%s" % (snap, path)
        if self.node_key() == key or key not in self.items:
            return
        self.syncing = True
        try:
            self.select(key)
        finally:
            self.syncing = False

    def host_key(self, name):
        """A key of our menus pressed inside a hosted app (its menu bar is hidden)."""
        mb = self.menuBar()
        if name == "F10":
            acts = mb.actions()
            if acts:
                mb.setActiveAction(acts[0])
            return
        letter = name.split("+")[-1].lower()
        for x in mb.actions():
            t = x.text()
            i = t.find("&")
            if i >= 0 and i + 1 < len(t) and t[i + 1].lower() == letter:
                mb.setActiveAction(x)
                return

    def current_host(self):
        snap, _ = self.split_key(self.node_key())
        host = self.hosts.get(snap)
        return host if host is not None and host.state == "ready" else None

    # ------------------------------------------------------------------ Local Users and Groups
    def users_page(self, snap):
        look = self.look
        px = look.px
        self.settings_accounts_page()             # asked in the background now, known by the first Properties
        if snap == "lusrmgr":
            page = pages.ListPage(look, ["Name", "Description"], [220, 420], sortable=False)
            page.set_rows([(c["id"], [c["name"], c["desc"]], c["icon"], True)
                           for c in snapins.children("lusrmgr")])
            page.activated.connect(self.select)
            return page
        if snap == "lusrmgr/users":
            page = pages.ListPage(look, ["Name", "Full Name", "Description"], [160, 180, 360])
        else:
            page = pages.ListPage(look, ["Name", "Description"], [200, 460])
        page.activated.connect(lambda key, s=snap: self.account_properties(s, key))
        page.list.currentItemChanged.connect(lambda *_: self.update_actions())
        page.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        page.list.customContextMenuRequested.connect(lambda pos, p=page, s=snap: self.account_menu(s, p, pos))
        self.fill_users(snap, page)
        return page

    def fill_users(self, snap, page):
        px = self.look.px
        self.snapshot = users.Snapshot()
        s = self.snapshot
        if snap == "lusrmgr/users":
            page.set_rows([(a.name, [a.name, a.full, a.description], "user", True)
                           for a in s.accounts])
        else:
            page.set_rows([(g.name, [g.name, g.description], "group", True) for g in s.groups])

    def account_properties(self, snap, key):
        if not key or self.snapshot is None:
            return
        if snap == "lusrmgr/users":
            a = self.snapshot.account(key)
            if a is None:
                return
            d = pages.AccountDialog(self.look, self, self.snapshot, account=a, open_settings=self.settings_opener())
        else:
            g = self.snapshot.group(key)
            if g is None:
                return
            d = pages.AccountDialog(self.look, self, self.snapshot, group=g, open_settings=self.settings_opener())
        d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        d.show()
        self.last_dialog = d

    def account_menu(self, snap, page, pos):
        m = QMenu(self)
        self.fill_action_menu(m)
        m.exec(page.list.viewport().mapToGlobal(pos))

    def settings_opener(self):
        """Settings > Accounts once Settings has such a page (Sign-in options is in its dev
        branch); None hides the button."""
        page = self.settings_accounts_page()
        if not page:
            return None
        exe = wire.command("nfua-settings")
        return (lambda _c=False: start_detached([exe, "--page", page])) if exe else None

    def settings_accounts_page(self):
        """Settings' accounts page name, "" while it is being asked or when there is none. Asked once,
        on a worker thread (Settings' --list-pages can take seconds): never blocks the window."""
        if self.settings_page is None:
            self.settings_page = ""
            self.bg.run(probe_settings_page, self.settings_page_known)
        return self.settings_page

    def settings_page_known(self, page):
        self.settings_page = page if isinstance(page, str) else ""
        d = getattr(self, "last_dialog", None)
        try:
            if self.settings_page and isinstance(d, pages.AccountDialog) and d.isVisible():
                d.add_settings_button(self.settings_opener())
        except RuntimeError:                      # closed and deleted (WA_DeleteOnClose)
            pass

    # ------------------------------------------------------------------ Shared Folders
    SHARE_COLUMNS = {"fsmgmt/shares": (["Share Name", "Folder Path", "Type", "# Client Connections", "Description"],
                                       [130, 260, 80, 150, 220]),
                     "fsmgmt/sessions": (["User", "Computer", "Type", "# Open Files", "Connected Time", "Idle Time",
                                          "Guest"], [120, 140, 80, 100, 120, 90, 60]),
                     "fsmgmt/openfiles": (["Open File", "Accessed By", "Type", "# Locks", "Open Mode"],
                                          [320, 140, 80, 80, 120])}

    def shares_page(self, snap):
        look = self.look
        px = look.px
        if not snapins.sharing_installed():
            return pages.NoticePage(look, "fsmgmt", "Folder sharing isn't installed",
                                    "Shared Folders shows the folders this computer shares on the network, who is "
                                    "connected and which files are open. It becomes available once folder "
                                    "sharing (nfua-sharing) is installed.", disabled_icon=True)
        if snap == "fsmgmt":
            page = pages.ListPage(look, ["Name", "Description"], [220, 420], sortable=False)
            page.set_rows([(c["id"], [c["name"], c["desc"]], c["icon"], True)
                           for c in snapins.children("fsmgmt")])
            page.activated.connect(self.select)
            return page
        cols, widths = self.SHARE_COLUMNS[snap]
        page = pages.ListPage(look, cols, widths)
        page.list.currentItemChanged.connect(lambda *_: self.update_actions())
        if snap == "fsmgmt/shares":
            page.activated.connect(lambda key: self.share_properties(key))
        page.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        page.list.customContextMenuRequested.connect(lambda pos, p=page, s=snap: self.account_menu(s, p, pos))
        self.fill_shares(snap, page)
        return page

    def fill_shares(self, snap, page):
        """Read Shared Folders on a worker thread (testparm, net usershare, the sharing service on the
        system bus: seconds when a program or the bus is slow); the page says it is reading until the
        answer comes. A newer read of the same page wins; Properties acts on the newest snapshot."""
        self.share_seq += 1
        seq = self.share_want[snap] = self.share_seq
        if not page.keys() or page.keys() == [""]:
            page.set_rows([("", ["Reading the shared folders..."], None, False)])
        self.bg.run(shares.Snapshot, lambda sh, s=snap, p=page, q=seq: self.shares_read(s, p, q, sh))

    def shares_read(self, snap, page, seq, sh):
        if self.share_want.get(snap) != seq or sip_deleted(page):
            return                                # a newer read of this page is under way, or it is gone
        if isinstance(sh, Exception):
            page.set_rows([("", ["The shared folders could not be read: %s" % sh], None, False)])
            return
        if seq > self.share_applied:
            self.share_snap, self.share_applied = sh, seq
        self.show_shares(snap, page, sh)
        if self.split_key(self.node_key())[0] == snap:
            self.update_actions()
            self.update_status()

    def show_shares(self, snap, page, sh):
        if snap == "fsmgmt/shares":
            rows = [(x.name, [x.name, x.path, x.TYPE, "" if x.connections is None else x.connections, x.comment],
                     "fsmgmt" if x.kind == "folder" else "devmgmt", True) for x in sh.shares]
            note = sh.usershares_note if not sh.shares else ""
        elif snap == "fsmgmt/sessions":
            rows = [(s_["id"] or s_["user"], [s_["user"], s_["computer"], s_["type"], s_["open_files"], s_["connected"],
                                             "", s_["guest"]], "user", True) for s_ in sh.sessions]
            note = sh.why
        else:
            rows = [(f["path"], [f["path"], f["by"], f["type"], f["locks"], f["mode"]], "folder", True)
                    for f in sh.open_files]
            note = sh.why
        if not rows and note:
            rows = [("", [note], None, False)]
        page.set_rows(rows)

    def share_properties(self, key):
        sh = getattr(self, "share_snap", None)
        x = sh.share(key) if sh is not None and key else None
        if x is None or not x.user_share or not os.path.isdir(x.path):
            return False
        exe = wire.command("nfua-sharing")
        ok = bool(exe) and start_detached([exe, "--properties", x.path])
        self.status_label.setText(("Opened the sharing properties of %s." if ok else "%s: folder sharing could not start.")
                                  % x.path)
        return ok

    def open_sharing_settings(self, _c=False):
        exe = wire.command("nfua-sharing")
        return bool(exe) and start_detached([exe, "--advanced"])

    # ------------------------------------------------------------------ Performance
    def open_taskmgr(self, _c=False):
        exe = wire.command("nfua-taskmgr")
        ok = bool(exe) and start_detached([exe, "--show", "performance"])
        self.status_label.setText("Opened Task Manager's Performance tab." if ok else "Task Manager is not installed.")
        return ok

    # ================================================================== menus and actions
    def snap_menu(self, host, title):
        for m in host.menus:
            if plain(m.get("title")).lower() == title.lower():
                return m.get("items", [])
        return None

    def add_items(self, menu, items, host, skip=()):
        """Our QMenu from an app's exported items; a click triggers the app's own action."""
        px = self.look.px
        last_sep = True
        for it in items:
            if it.get("sep"):
                if not last_sep:
                    menu.addSeparator()
                    last_sep = True
                continue
            text = it.get("text", "")
            if plain(text).lower() in skip:
                continue
            if "sub" in it:
                sm = menu.addMenu(png_icon(it.get("icon")), text)
                self.add_items(sm, it["sub"], host)
                sm.setEnabled(it.get("on", True))
            else:
                label = text + ("\t" + it["key"] if it.get("key") else "")
                x = menu.addAction(png_icon(it.get("icon")), label)
                x.setEnabled(bool(it.get("on", True)))
                if it.get("chk"):
                    x.setCheckable(True)
                    x.setChecked(bool(it.get("checked")))
                x.triggered.connect(lambda _c=False, i=it["id"], h=host: h.send("@TRIGGER %d" % i))
            last_sep = False
        acts = menu.actions()
        if acts and acts[-1].isSeparator():
            menu.removeAction(acts[-1])
        del px

    def fill_action_menu(self, m):
        key = self.node_key()
        snap, _ = self.split_key(key)
        node = snapins.BY_ID.get(snap)
        a = self.actions_
        if node is None:
            return
        host = self.current_host()
        if self.kind_of(snap) == "hosted" and host is not None:
            items = self.snap_menu(host, "Action")
            if items is None:
                items = [i for mm in host.menus if plain(mm.get("title")).lower() not in ("file", "view", "help")
                         for i in mm.get("items", [])]
            self.add_items(m, items, host)
            return
        if self.kind_of(snap) == "hosted":
            info = snapins.app_info(snap)
            o = m.addAction("&Open %s" % info["title"], lambda: self.open_own_window(snap))
            o.setEnabled(info["state"] not in ("missing", "not_installed"))
            m.addSeparator()
            m.addAction(a["help"])
            return
        if self.kind_of(snap) == "folder":
            c = m.addAction("&Connect to another computer...")
            c.setEnabled(False)
            c.setToolTip("Only this computer can be managed")
            m.addSeparator()
            m.addAction(a["refresh"])
            m.addSeparator()
            m.addAction(a["help"])
            return
        if self.kind_of(snap) == "users":
            nu = m.addAction("New &User..." if snap != "lusrmgr/groups" else "New &Group...")
            nu.setEnabled(False)
            nu.setToolTip(pages.SETTINGS_ACCOUNTS)
            if snap in ("lusrmgr/users", "lusrmgr/groups"):
                m.addSeparator()
                m.addAction(a["properties"])
                a["properties"].setEnabled(self.current_account() is not None)
            m.addSeparator()
            m.addAction(a["refresh"])
            m.addSeparator()
            m.addAction(a["help"])
            return
        if self.kind_of(snap) == "shares":
            installed = snapins.sharing_installed()
            if snap in ("fsmgmt", "fsmgmt/shares"):
                ns = m.addAction("New &Share...")
                ns.setEnabled(False)
                ns.setToolTip("Right-click a folder in File Explorer > Give access to")
            if snap == "fsmgmt/shares":
                st = m.addAction("&Stop Sharing")
                st.setEnabled(False)
                st.setToolTip("Use the folder's Properties > Sharing")
                m.addSeparator()
                m.addAction(a["properties"])
                a["properties"].setEnabled(self.current_account() is not None)
            if snap == "fsmgmt/sessions":
                d = m.addAction("&Disconnect All Sessions")
                d.setEnabled(False)
            if snap == "fsmgmt/openfiles":
                d = m.addAction("&Disconnect All Open Files")
                d.setEnabled(False)
            m.addSeparator()
            o = m.addAction("&Advanced sharing settings...", self.open_sharing_settings)
            o.setEnabled(installed)
            m.addSeparator()
            m.addAction(a["refresh"])
            m.addSeparator()
            m.addAction(a["help"])
            return
        if self.kind_of(snap) == "perf":
            m.addAction("Open &Task Manager", self.open_taskmgr)
            m.addSeparator()
            m.addAction(a["refresh"])
            m.addSeparator()
            m.addAction(a["help"])
            return
        m.addAction(a["help"])

    def fill_menu(self, title, m):
        m.clear()
        a = self.actions_
        host = self.current_host()
        if title == "File":
            if host is not None:
                items = self.snap_menu(host, "File") or []
                before = len(m.actions())
                self.add_items(m, items, host, skip=SKIP_FILE)
                if len(m.actions()) > before:
                    m.addSeparator()
            m.addAction(a["exit"])
        elif title == "Action":
            self.fill_action_menu(m)
        elif title == "View":
            m.addAction(a["customize"])
            tm = m.addMenu("&Theme")
            for k in ("follow", "dark", "light"):
                tm.addAction(a["theme_" + k])
            if host is not None:
                items = self.snap_menu(host, "View") or []
                if items:
                    m.addSeparator()
                    self.add_items(m, items, host)
        elif title == "Help":
            m.addAction(a["help"])
            if host is not None:
                items = self.snap_menu(host, "Help") or []
                if items:
                    m.addSeparator()
                    self.add_items(m, items, host)
            m.addSeparator()
            m.addAction(a["about"])

    def tree_menu(self, pos):
        it = self.nav.itemAt(pos)
        if it is None:
            return
        self.nav.setCurrentItem(it)
        m = QMenu(self)
        self.fill_action_menu(m)
        if not m.isEmpty():
            m.exec(self.nav.viewport().mapToGlobal(pos))

    def update_snap_toolbar(self):
        for x in self.snap_tb_actions:
            self.toolbar.removeAction(x)
        self.snap_tb_actions = []
        host = self.current_host()
        items = [i for i in (host.toolbar if host is not None else []) if not i.get("std")]
        while items and items[0].get("sep"):
            items.pop(0)
        while items and items[-1].get("sep"):
            items.pop()
        self.snap_tb_sep.setVisible(bool(items))
        for it in items:
            if it.get("sep"):
                x = self.toolbar.addSeparator()
            else:
                # plain() turns the app's "&&" into "&": escape it again, or it becomes a mnemonic (X3)
                x = QAction(png_icon(it.get("icon")), plain(it.get("text", "")).replace("&", "&&"), self)
                x.setToolTip(it.get("tip") or plain(it.get("text", "")))
                x.setEnabled(bool(it.get("on", True)))
                if it.get("chk"):
                    x.setCheckable(True)
                    x.setChecked(bool(it.get("checked")))
                x.triggered.connect(lambda _c=False, i=it["id"], h=host: h.send("@TRIGGER %d" % i))
                self.toolbar.addAction(x)
            self.snap_tb_actions.append(x)

    def update_actions(self):
        key = self.node_key()
        snap, _ = self.split_key(key)
        node = snapins.BY_ID.get(snap)
        a = self.actions_
        a["back"].setEnabled(self.hpos > 0)
        a["forward"].setEnabled(0 <= self.hpos < len(self.history) - 1)
        it = self.nav.currentItem()
        a["up"].setEnabled(it is not None and it.parent() is not None)
        a["properties"].setEnabled(self.current_account() is not None)
        host = self.current_host()
        own_pane = host is not None and bool(host.info.get("pane"))
        std = {i.get("std"): i for i in (host.toolbar if host is not None else []) if i.get("std")}
        a["properties"].setEnabled(a["properties"].isEnabled() or bool(std.get("properties", {}).get("on")))
        a["refresh"].setEnabled(node is not None)
        want = bool(self.cfg.data.get("actions_pane", True))
        self.pane_scroll.setVisible(want and not own_pane)
        if node is None or not self.pane_scroll.isVisible():
            return
        title = it.text(0) if it is not None else node["name"]
        sections = [(title, [("More Actions", None, True, self.fill_action_menu, True)])]
        if self.kind_of(snap) == "hosted" and host is None:
            info = snapins.app_info(snap)
            if info["state"] in ("window",) or (info["state"] == "embed" and snap in self.hosts
                                                 and self.hosts[snap].state in ("ended", "failed")):
                sections = [(title, [("Open %s" % info["title"], node["icon"], True,
                                      lambda s=snap: self.open_own_window(s), False),
                                     ("More Actions", None, True, self.fill_action_menu, True)])]
        acc = self.current_account()
        if acc is not None:
            sections.append((acc, [("Properties", "properties", True, self.properties, False),
                                   ("More Actions", None, True, self.fill_action_menu, True)]))
        if self.kind_of(snap) == "perf":
            sections[0][1].insert(0, ("Open Task Manager", "perfmon", True, self.open_taskmgr, False))
        self.pane.set_sections(sections)

    def current_account(self):
        """The selected user, group or (own, user) share: what Properties acts on."""
        snap, _ = self.split_key(self.node_key())
        if snap == "fsmgmt/shares" and snap in self.pages and getattr(self, "share_snap", None) is not None:
            key = self.pages[snap].current_key() if isinstance(self.pages[snap], pages.ListPage) else None
            x = self.share_snap.share(key) if key else None
            return key if x is not None and x.user_share else None
        if snap not in ("lusrmgr/users", "lusrmgr/groups"):
            return None
        page = self.pages.get(snap)
        return page.current_key() if page is not None else None

    def update_status(self):
        snap, _ = self.split_key(self.node_key())
        node = snapins.BY_ID.get(snap)
        text = ""
        if node is not None and self.kind_of(snap) == "users" and self.snapshot is not None and snap != "lusrmgr":
            c = self.snapshot.counts()
            text = ("%d accounts (%d people), read-only" % (c["accounts"], c["users"]) if snap == "lusrmgr/users"
                    else "%d groups, read-only" % c["groups"])
        elif node is not None and snap in self.SHARE_COLUMNS and getattr(self, "share_snap", None) is not None:
            sh = self.share_snap
            n = {"fsmgmt/shares": len(sh.shares), "fsmgmt/sessions": len(sh.sessions),
                 "fsmgmt/openfiles": len(sh.open_files)}[snap]
            text = "%d %s, read-only" % (n, {"fsmgmt/shares": "shares", "fsmgmt/sessions": "sessions",
                                            "fsmgmt/openfiles": "open files"}[snap])
            if not sh.running:
                text += " - the Server service (smbd) isn't running"
        elif node is not None and self.kind_of(snap) == "hosted":
            host = self.hosts.get(snap)
            if host is not None and host.state == "ready":
                text = "%s (process %d)" % (host.snap["name"], host.pid())
        self.status_label.setText(text)

    # ================================================================== commands
    def go_back(self):
        if self.hpos > 0:
            self.hpos -= 1
            self._go(self.history[self.hpos])

    def go_forward(self):
        if self.hpos < len(self.history) - 1:
            self.hpos += 1
            self._go(self.history[self.hpos])

    def _go(self, key):
        self.navigating = True
        try:
            self.select(key)
        finally:
            self.navigating = False
        self.update_actions()

    def go_up(self):
        it = self.nav.currentItem()
        if it is not None and it.parent() is not None:
            self.nav.setCurrentItem(it.parent())

    def std_action(self, name):
        """Our Properties / Refresh buttons act on the hosted app's own (its toolbar's)."""
        host = self.current_host()
        if host is None:
            return False
        for it in host.toolbar:
            if it.get("std") == name and it.get("id") and it.get("on", True):
                host.send("@TRIGGER %d" % it["id"])
                return True
        return False

    def properties(self):
        snap, _ = self.split_key(self.node_key())
        key = self.current_account()
        if key and snap == "fsmgmt/shares":
            self.share_properties(key)
        elif key:
            self.account_properties(snap, key)
        else:
            self.std_action("properties")

    def refresh(self):
        snap, _ = self.split_key(self.node_key())
        node = snapins.BY_ID.get(snap)
        if node is None:
            return
        if self.kind_of(snap) == "users" and snap in self.pages and snap != "lusrmgr":
            self.fill_users(snap, self.pages[snap])
            self.update_status()
        elif self.kind_of(snap) == "perf" and snap in self.pages:
            self.pages[snap].sample()
        elif self.kind_of(snap) == "shares" and snap in self.SHARE_COLUMNS and isinstance(self.pages.get(snap), pages.ListPage):
            self.fill_shares(snap, self.pages[snap])
            self.update_status()
        elif self.kind_of(snap) == "hosted" and self.current_host() is not None:
            if self.std_action("refresh"):
                return
            for m in self.current_host().menus:
                for it in m.get("items", []):
                    if plain(it.get("text")).lower() == "refresh" and it.get("id"):
                        self.current_host().send("@TRIGGER %d" % it["id"])
                        return

    def customize(self):
        d = CustomizeDialog(self)
        d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        d.show()
        self.last_dialog = d

    def about(self):
        pin = self.cfg.data.get("theme", "follow")
        dark = None if pin == "follow" else (pin == "dark")
        return about.show_about(
            self,
            title=TITLE,
            summary="Unified administration console for system tools, storage, and services.",
            features=(
                "Hosts Task Scheduler, Event Viewer, Device Manager, Disk Management, Services, and Local Users and Groups.",
                "Built-in Shared Folders view (Shares, Sessions, Open Files) and Performance summary linking to Task Manager.",
                "Relays each hosted tool's menus, toolbar actions, and shortcuts inside the console.",
                "Customizable layout (View > Customize...) for Console Tree, Standard Toolbar, Status Bar, and Action Pane.",
            ),
            shortcuts=(
                ("Alt+Left", "Navigate back"),
                ("Alt+Right", "Navigate forward"),
                ("Alt+Enter", "Open Properties for selected item"),
                ("F5", "Refresh current view"),
            ),
            icon=icons.app_icon(),
            extra="Changes nothing itself; each hosted tool keeps its own permission prompts and automation-session read-only safeguards.",
            dark=dark,
            which="apps",
            scale=self.look.s,
        )

    # ================================================================== status, state
    def status(self):
        snap, path = self.split_key(self.node_key())
        st = {"visible": self.isVisible(), "node": self.node_key(), "title": self.nav.currentItem().text(0)
              if self.nav.currentItem() else None,
              "hosted": {k: h.status() for k, h in self.hosts.items()},
              "focus_owner": self.focus_mgr.owner_name(), "focus_counts": dict(self.focus_mgr.counts),
              "actions_pane_visible": self.pane_scroll.isVisible(), "console_tree": self.nav.isVisible(),
              "toolbar_visible": self.toolbar.isVisible(), "statusbar_visible": self.statusBar().isVisible(),
              "status_text": self.status_label.text(), "history": len(self.history),
              "popup": QApplication.activePopupWidget().title() if isinstance(QApplication.activePopupWidget(), QMenu) else None,
              "dialog": self.dialog_title(),
              "snap_toolbar": [plain(x.text()) for x in self.snap_tb_actions if not x.isSeparator() and x.isVisible()],
              "enabled": {k: x.isEnabled() for k, x in self.actions_.items() if k in ("back", "forward", "up", "properties")},
              "page_rows": self.pages[snap].keys() if isinstance(self.pages.get(snap), pages.ListPage) else None,
              "reading": self.bg.running,
              "perf": dict(self.pages["perfmon"].values) if "perfmon" in self.pages else None}
        for k, h in self.hosts.items():
            if h.isVisible():
                r = h.devicePixelRatioF()
                g = h.mapToGlobal(h.rect().topLeft())
                st["hosted"][k]["slot_rect"] = [round(g.x() * r), round(g.y() * r), round(h.width() * r), round(h.height() * r)]
        f = getattr(QApplication.instance(), "_nfua_compmgmt_follow", None)
        if f is not None:
            st.update(f.status_fields())
        return st

    def dialog_title(self):
        d = getattr(self, "last_dialog", None)
        try:
            return d.windowTitle() if d is not None and d.isVisible() else None
        except RuntimeError:                      # closed and deleted (WA_DeleteOnClose)
            self.last_dialog = None
            return None

    def tree_json(self):
        def node(it):
            return {"key": it.data(0, ROLE_NODE), "text": it.text(0), "enabled": not it.isDisabled(),
                    "expanded": it.isExpanded(), "children": [node(it.child(i)) for i in range(it.childCount())]}
        return [node(self.nav.topLevelItem(i)) for i in range(self.nav.topLevelItemCount())]

    def menu_json(self, title):
        m = QMenu()
        if title == "More":
            self.fill_action_menu(m)
        else:
            self.fill_menu(title, m)

        def items(menu):
            out = []
            for x in menu.actions():
                if x.isSeparator():
                    out.append("-")
                elif x.menu() is not None:
                    out.append({"text": plain(x.text()), "sub": items(x.menu()), "enabled": x.isEnabled()})
                else:
                    out.append({"text": plain(x.text()), "enabled": x.isEnabled()})
            return out
        r = items(m)
        m.deleteLater()
        return r

    def trigger_menu(self, title, text):
        """Tests: trigger our menu item by its text (after a fresh fill)."""
        m = self.menus.get(title)
        if title == "More":
            m = QMenu(self)
            self.fill_action_menu(m)
        elif m is None:
            return False
        else:
            self.fill_menu(title, m)

        def find(menu):
            for x in menu.actions():
                if x.menu() is not None:
                    r = find(x.menu())
                    if r is not None:
                        return r
                elif plain(x.text()).lower() == text.lower():
                    return x
            return None
        x = find(m)
        if x is None or not x.isEnabled():
            return False
        x.trigger()
        return True

    def save_state(self):
        g = qws.save(self, self.track)
        config.merge_write(state_path(), {"geometry": g, "splitter": self.split.sizes()})

    def restore_state(self):
        st = config.read(state_path())
        px = self.look.px
        qws.restore(self, st.get("geometry"), default=(px(1000), px(640)), maximize=True)
        sizes = st.get("splitter")
        if isinstance(sizes, list) and len(sizes) == 3 and all(isinstance(x, int) for x in sizes):
            self.split.setSizes(sizes)
        else:
            self.split.setSizes([px(230), px(600), px(190)])

    def stop_hosts(self):
        hosts = [h for h in self.hosts.values() if h.proc.state() != h.proc.ProcessState.NotRunning]
        for h in hosts:
            h.send("@QUIT")
            h.proc.closeWriteChannel()
        end = time.monotonic() + 3.0
        for h in hosts:
            left = max(0, int((end - time.monotonic()) * 1000))
            if not h.proc.waitForFinished(left):
                h.stop(200)

    def closeEvent(self, e):
        self.save_state()
        self.stop_hosts()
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
            px = look.px
            for x in win.actions_.values():
                g = x.property("glyph")
                if g:
                    x.setIcon(icons.icon(g, px(16)))
            for key, it in win.items.items():
                node = snapins.BY_ID.get(key)
                if node is not None:
                    greyed = snapins.node_state(key) in ("absent", "not_installed", "missing")
                    it.setIcon(0, (icons.disabled_icon if greyed else icons.icon)(node["icon"], px(16)))
                elif it.data(0, ROLE_DRAWN):
                    it.setIcon(0, icons.icon(it.data(0, ROLE_DRAWN), px(16)))
            for page in list(win.pages.values()):      # X4: the middle pages' drawn icons too
                if hasattr(page, "restyle") and not sip_deleted(page):
                    page.restyle()
            for stack in win.host_pages.values():
                n = getattr(stack, "notice", None)
                if n is not None and not sip_deleted(n):
                    n.restyle()
            win.update_actions()

    app._nfua_compmgmt_follow = qmode.follow(app, restyle, "apps", colours=looks.use,
                                            pin=lambda: cfg.data.get("theme", "follow"))
    app.setWindowIcon(icons.app_icon())
    win = holder["win"] = ComputerManagement(look, cfg)
    return app, win


def apply_setting(win, key, value):
    win.set_option(key, value)


def main(select=None):
    lock = instance.lock(APP)
    if lock is None:
        return 0 if instance.hand_over(SOCK, ("SELECT\t" + select) if select else "SHOW", wait=8) else 1
    app, win = build()

    def command(line, pid):
        r = cli.serve_hook(line, KEYS, settings=lambda: dict(win.cfg.data),
                           apply=lambda k, v: apply_setting(win, k, v), state=win.status,
                           do=lambda name, arg: (win.refresh(), None)[1])
        if r is not None:
            return r
        if line == "SHOW":
            if win.isMinimized():
                win.showNormal()
            widgets.raise_window(win)
            return "OK"
        if line.startswith("SELECT\t"):
            if win.isMinimized():
                win.showNormal()
            widgets.raise_window(win)
            node = snapins.resolve(line[7:])
            if node is None:
                return "ERR no snap-in matches %s" % line[7:]
            win.select(node)
            return "OK " + node
        if line == "PING":
            return "OK"
        if line == "TREE":
            return "OK " + json.dumps(win.tree_json())
        if line.startswith("MENU\t"):
            return "OK " + json.dumps(win.menu_json(line[5:]))
        if line.startswith("TRIGGER\t"):
            _, title, text = line.split("\t", 2)
            return "OK" if win.trigger_menu(title, text) else "ERR no such enabled item"
        if line.startswith("NODE\t"):
            return "OK" if win.select(line[5:]) else "ERR no such node"
        if line.startswith("ACT\t"):
            x = win.actions_.get(line[4:])
            if x is None or not x.isEnabled():
                return "ERR no such enabled action"
            x.trigger()
            return "OK"
        if line.startswith("PAGEROW\t"):
            page = win.middle.currentWidget()
            if not isinstance(page, pages.ListPage):
                return "ERR not a list"
            for i in range(page.list.topLevelItemCount()):
                it = page.list.topLevelItem(i)
                if it.data(0, Qt.ItemDataRole.UserRole) == line[8:]:
                    page.list.setCurrentItem(it)
                    return "OK"
            return "ERR no such row"
        if line.startswith("HOSTRESTART\t"):
            win.restart_host(line[12:])
            return "OK"
        if line.startswith("HOSTSEND\t"):
            _, snap, text = line.split("\t", 2)
            h = win.hosts.get(snap)
            if h is None:
                return "ERR not hosted"
            ans = h.ask(text, 3000)
            return "OK " + json.dumps(ans)
        if line == "QUIT":
            return "OK", win.close
        return None

    server = QtLineServer(SOCK, command, parent=app)
    server.listen()
    win.restore_state()
    win.show()
    win.focus_mgr.started()
    widgets.raise_window(win)
    win.select(snapins.resolve(select) if select and snapins.resolve(select) else "compmgmt")
    win.nav.setFocus()
    app.exec()
    server.close()
    return leave.leave(0)
