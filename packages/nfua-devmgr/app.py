"""The Device Manager window (PyQt6). Started by run.py with Qt's own scaling turned off.

Menus File / Action / View / Help, a toolbar, and one tree: the computer name at the root and
the device categories below it (or the bus tree, or the resources). Hot-plug: `udevadm monitor`
runs as a child process while the window is open; its event lines (no polling) start a
re-read in a worker thread, and the tree is rebuilt only when the device set changed."""

import os
import shlex
import sys
import threading

from PyQt6.QtCore import QObject, QProcess, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QActionGroup, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QHBoxLayout, QLabel,
                             QMainWindow, QMenu, QPushButton, QStackedWidget, QStatusBar, QToolBar,
                             QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget)

import wire  # noqa: F401  (finds the library)
from nfua_common import cli, config, fmt, instance, paths, scale, theme, winstate
from nfua_common.qt import about, accesskeys, leave, widgets
from nfua_common.qt import mode as qmode
from nfua_common.qt import winstate as qws
from nfua_common.qt.instance import QtLineServer

import disable
import drvui
import hw
import icons
import props
import look as looks
from look import Look

APP = wire.APP
TITLE = "Device Manager"
SOCK = instance.socket_path(APP)
KEYS = {"rescan": cli.Action("read the hardware again (Scan for hardware changes)")}
ROLE = Qt.ItemDataRole.UserRole
VIEWS = ("type", "connection", "resources", "drivers")
TREE_VIEWS = VIEWS[:3]
RES_NAMES = {"IRQ": "Interrupt request (IRQ)", "I/O Range": "Input/output (IO)",
             "Memory Range": "Memory", "DMA": "Direct memory access (DMA)"}


def state_file():
    return paths.config_dir(wire.FILES, "state.json")


def app_icon():
    from PyQt6.QtGui import QIcon, QPixmap
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(QPixmap.fromImage(icons.image("devmgr", s)))
    return ic


class _Relay(QObject):
    scanned = pyqtSignal(object, bool)


class DeviceManager(QMainWindow):
    def __init__(self, look):
        super().__init__()
        self.look = look
        self.setWindowTitle(TITLE)
        self.setObjectName(APP)
        st = config.read(state_file())
        self.view = st.get("view") if st.get("view") in VIEWS else "type"
        self.show_hidden = bool(st.get("show_hidden", False))
        self.since = config.baseline(config.read(state_file()), self.state())
        self.scan = None
        self.scans = 0
        self.dialogs = {}
        self.scanning = False
        self.rescan_again = False
        self._relay = _Relay()
        self._relay.scanned.connect(self._scanned)
        self.drivers = drvui.Model(self)
        self.drivers_page = None
        self.build_ui()
        self.changer = disable.Changer(self)
        self.drivers_ui = drvui.DriversUI(self)
        self.drivers.changed.connect(self.drivers_changed)
        self._tree_view = self.view if self.view in TREE_VIEWS else "type"
        if self.view == "drivers":
            self.show_view()
        self.update_actions()
        self.monitor = None
        self.monitor_events = 0
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(int(os.environ.get("NFUA_DEVMGR_DEBOUNCE_MS") or 400))
        self.debounce.timeout.connect(lambda: self.rescan(user=False))
        self.region_changes = 0
        fmt.on_change(self.region_changed)
        qws.restore(self, st.get("geometry"), default=(look.px(640), look.px(480)))
        self.track = qws.NormalTracker(self)

    def state(self):
        return {"view": self.view, "show_hidden": self.show_hidden}

    # ---------------------------------------------------------------- UI
    def build_ui(self):
        px = self.look.px
        ic = px(16)
        mb = self.menuBar()
        a = self.actions = {}

        def act(key, text, slot=None, shortcut=None, enabled=True, tip=None):
            x = QAction(text, self)
            if slot:
                x.triggered.connect(slot)
            if shortcut:
                x.setShortcut(QKeySequence(shortcut))
            x.setEnabled(enabled)
            if tip:
                x.setToolTip(tip)
                x.setStatusTip(tip)
            a[key] = x
            return x

        ro = props.READ_ONLY_TIP
        act("exit", "E&xit", self.close)
        act("update", "&Update driver", self.update_driver, enabled=False, tip="Looking for drivers...")
        act("disable", "&Disable device", self.toggle_device, enabled=False)
        act("uninstall", "U&ninstall device", enabled=False, tip=ro)
        act("scan", "&Scan for hardware changes", lambda: self.rescan(user=True),
            tip="Scan for changed or new Plug and Play devices")
        act("legacy", "&Add legacy hardware", enabled=False, tip=ro)
        act("properties", "P&roperties", self.open_selected, tip="Opens the properties dialog box for the current selection.")
        act("help", "&Help", self.about)
        act("back", "Back", enabled=False)
        act("forward", "Forward", enabled=False)
        act("about", "&About Device Manager", self.about)
        act("helptopics", "&Help Topics", enabled=False)
        g = QActionGroup(self)
        for key, text in (("type", "Devices by &type"), ("connection", "Devices by co&nnection"),
                          ("resources", "Resources by t&ype"), ("drivers", "D&rivers")):
            x = act("view_" + key, text, lambda _c=False, k=key: self.set_view(k))
            x.setCheckable(True)
            x.setChecked(self.view == key)
            g.addAction(x)
        x = act("hidden", "Sho&w hidden devices", self.toggle_hidden)
        x.setCheckable(True)
        x.setChecked(self.show_hidden)

        m = mb.addMenu("&File")
        m.addAction(a["exit"])
        m = self.action_menu = mb.addMenu("&Action")
        self.fill_action_menu(m, menu_bar=True)
        m.aboutToShow.connect(lambda: self.fill_action_menu(self.action_menu, menu_bar=True))
        m = mb.addMenu("&View")
        for k in ("view_type", "view_connection", "view_resources"):
            m.addAction(a[k])
        m.addSeparator()
        m.addAction(a["view_drivers"])
        m.addSeparator()
        m.addAction(a["hidden"])
        m = mb.addMenu("&Help")
        m.addAction(a["helptopics"])
        m.addSeparator()
        m.addAction(a["about"])

        tb = self.toolbar = QToolBar("Standard")
        tb.setMovable(False)
        tb.setIconSize(QSize(ic, ic))
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.addToolBar(tb)
        self.tb_actions = {}
        for key in ("back", "forward", None, "properties", "help", None, "scan", None, "update",
                    "disable", "uninstall"):
            if key is None:
                tb.addSeparator()
                continue
            x = a[key]
            x.setIcon(icons.glyph(key, ic, x.isEnabled()))
            tb.addAction(x)
            self.tb_actions[key] = x
        self.device_tb = [a[k] for k in ("update", "disable", "uninstall")]
        # the separator before the device buttons
        self.device_sep = [x for x in tb.actions() if x.isSeparator()][-1]

        self.tree = QTreeWidget()
        self.tree.setObjectName("devices")
        self.tree.setHeaderHidden(True)
        self.tree.setIconSize(QSize(ic, ic))
        self.tree.setIndentation(px(19))
        self.tree.setUniformRowHeights(True)
        self.tree.setAnimated(False)
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.context_menu)
        self.tree.itemDoubleClicked.connect(self.double_clicked)
        self.tree.currentItemChanged.connect(lambda *_: self.update_actions())
        self.tree.installEventFilter(self)
        central = QWidget()
        central.setObjectName("central")
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.tree)
        lay.addWidget(self.stack)
        self.setCentralWidget(central)
        sb = QStatusBar()
        sb.setSizeGripEnabled(True)
        self.setStatusBar(sb)
        QShortcut(QKeySequence("F5"), self, lambda: self.rescan(user=True))
        QShortcut(QKeySequence("Alt+Return"), self, self.open_selected)
        self.update_actions()

    def fill_action_menu(self, m, menu_bar=False):
        m.clear()
        a = self.actions
        kind = self.selected_kind()
        if kind == "dev":
            for k in ("update", "disable", "uninstall"):
                m.addAction(a[k])
            m.addSeparator()
        m.addAction(a["scan"])
        if menu_bar or kind == "root":
            m.addAction(a["legacy"])
        m.addSeparator()
        m.addAction(a["properties"])
        if kind == "dev":
            m.setDefaultAction(a["properties"])
        if menu_bar:
            m.addSeparator()
            m.addAction(a["help"])
        return m

    def selected_kind(self):
        if not hasattr(self, "tree"):
            return None
        it = self.tree.currentItem()
        if it is None:
            return None
        d = it.data(0, ROLE) or ("root", None)
        return d[0]

    def selected_device(self):
        it = self.tree.currentItem()
        if it is None:
            return None
        d = it.data(0, ROLE) or ("root", None)
        if d[0] == "dev" and self.scan:
            return self.scan.devices.get(d[1])
        return None

    def restyle_glyphs(self):
        """Redraw the toolbar glyphs in the colours of the mode now in force."""
        ic = self.look.px(16)
        for key, x in self.tb_actions.items():
            x.setIcon(icons.glyph(key, ic, x.isEnabled()))
        self.restyle_tree_icons()
        for dlg in list(self.dialogs.values()):
            props.restyle_icons(dlg)
        ch = getattr(self, "changer", None)
        if ch is not None:
            self.update_actions()
            if ch.confirm is not None:
                ch.confirm.restyle()

    def restyle_tree_icons(self):
        """Give every tree row the icon of the mode now in force (the USB glyph has a light and a dark
        ink, X4); rows, selection and open branches stay as they are."""
        if not getattr(self, "scan", None):
            return
        ic = self.look.px(16)
        s = self.scan

        def walk(it):
            d = it.data(0, ROLE) or ("root", None)
            if d[0] == "cat":
                it.setIcon(0, icons.icon(d[1], ic))
            elif d[0] == "dev":
                dev = s.devices.get(d[1])
                if dev is not None:
                    ghost = False if len(d) > 2 else (dev.faded or dev.hidden)
                    it.setIcon(0, icons.icon(props.device_icon_key(dev), ic, warn=icons.mark(dev), ghost=ghost))
            for i in range(it.childCount()):
                walk(it.child(i))
        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))

    def update_actions(self):
        dev = self.selected_device()
        self.actions["properties"].setEnabled(dev is not None)
        ic = self.look.px(16)
        self.actions["properties"].setIcon(icons.glyph("properties", ic, dev is not None))
        tree = self.view != "drivers"
        for k in ("update", "disable", "uninstall"):
            self.actions[k].setVisible(dev is not None and tree)
        self.device_sep.setVisible(dev is not None and tree)
        u = self.actions["update"]
        if dev is not None:
            if hasattr(self, "drivers_ui"):
                self.drivers.ensure()
            on, utip = self.drivers.update_info(dev)
            u.setEnabled(on)
            u.setToolTip(utip)
            u.setStatusTip(utip)
            u.setIcon(icons.glyph("update", ic, on))
        ch = getattr(self, "changer", None)
        x = self.actions["disable"]
        if ch is not None and dev is not None:
            on, word, tip, _a = ch.info(dev)
        else:
            on, word, tip = False, "Disable", props.READ_ONLY_TIP
        x.setText("&%s device" % word if word == "Disable" else "&Enable device")
        x.setEnabled(on)
        x.setToolTip(tip)
        x.setStatusTip(tip)
        x.setIcon(icons.glyph("enable" if word == "Enable" else "disable", ic, on))
        for dlg in list(self.dialogs.values()):
            try:
                dlg.sync_disable_button()
            except (RuntimeError, AttributeError):
                pass

    def toggle_device(self):
        dev = self.selected_device()
        if dev is not None:
            self.changer.request(dev)

    # ---------------------------------------------------------------- data
    def rescan(self, user=False, force=False):
        """Read the hardware again in a worker thread; the tree follows when it is done."""
        if self.scanning:
            self.rescan_again = True
            return
        self.scanning = True
        if user:
            self.statusBar().showMessage("Scanning for hardware changes...")
        relay = self._relay
        src = hw.Source()

        def work():
            try:
                s = hw.Scan(src)
            except Exception as e:                  # never kill the window over one bad read
                print("nfua-devmgr: scan failed: %r" % (e,), file=sys.stderr)
                s = None
            try:
                relay.scanned.emit(s, user or force)
            except RuntimeError:
                pass

        th = threading.Thread(target=work, daemon=True)
        self.workers = [w for w in getattr(self, "workers", []) if w.is_alive()] + [th]
        th.start()

    def region_changed(self, *_a):
        """The regional format changed (Settings > Region): read again, so the numbers and
        dates of the Details and Driver texts follow; an open dialog follows when reopened."""
        self.region_changes += 1
        self.rescan(user=False, force=True)

    def load_now(self):
        """First read, on the UI thread (the window is not shown yet)."""
        self._scanned(hw.Scan(hw.Source()), False, first=True)

    def _scanned(self, s, user, first=False):
        self.scanning = False
        if s is not None:
            changed = self.scan is None or s.snapshot() != self.scan.snapshot()
            old = self.scan
            self.scan = s
            self.scans += 1
            if changed or user:
                self.populate(keep=old is not None)
            if old is not None and changed:
                self.refresh_dialogs()
        if user:
            QTimer.singleShot(300, lambda: self.statusBar().clearMessage())
        if self.rescan_again:
            self.rescan_again = False
            QTimer.singleShot(0, lambda: self.rescan(False))

    def refresh_dialogs(self):
        for key, dlg in list(self.dialogs.items()):
            try:
                if key not in self.scan.devices:
                    dlg.status_box.setPlainText(hw.PROBLEM_TEXT[45])
                else:
                    new = self.scan.devices[key]
                    if dlg.status_box.toPlainText() != new.status_text:
                        dlg.status_box.setPlainText(new.status_text)
                    dlg.sync_disable_button()
            except RuntimeError:
                self.dialogs.pop(key, None)

    # ---------------------------------------------------------------- tree
    def item_key(self, it):
        d = it.data(0, ROLE)
        return tuple(d) if d else None

    def expanded_keys(self):
        out = set()

        def walk(it):
            if it.isExpanded():
                out.add(self.item_key(it))
            for i in range(it.childCount()):
                walk(it.child(i))
        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))
        return out

    def populate(self, keep=True):
        expanded = self.expanded_keys() if keep else None
        cur = self.tree.currentItem()
        cur_key = self.item_key(cur) if cur is not None else None
        top = self.tree.verticalScrollBar().value()
        self.tree.setUpdatesEnabled(False)
        self.tree.clear()
        px = self.look.px
        ic = px(16)
        s = self.scan
        root = QTreeWidgetItem([s.host])
        root.setIcon(0, icons.icon("computer", ic))
        root.setData(0, ROLE, ("root", None))
        self.tree.addTopLevelItem(root)
        self.items = {}
        view = self.view if self.view in TREE_VIEWS else self.tree_view()
        self._tree_shown = view
        if view == "type":
            cats = s.categories(self.show_hidden)
            for key in sorted(cats, key=lambda k: hw.CATEGORIES.get(k, k).lower()):
                ci = QTreeWidgetItem(root, [hw.CATEGORIES.get(key, key)])
                ci.setIcon(0, icons.icon(key, ic))
                ci.setData(0, ROLE, ("cat", key))
                for d in cats[key]:
                    self.device_item(ci, d, ic)
                if expanded is None and any(d.problem for d in cats[key]):
                    ci.setExpanded(True)
        elif view == "connection":
            comp = s.devices["computer"]
            self.add_subtree(root, comp, ic, expanded is None)
        else:
            res = s.resources_by_type(self.show_hidden)
            for kind in sorted(res, key=lambda k: RES_NAMES.get(k, k)):
                ci = QTreeWidgetItem(root, [RES_NAMES.get(kind, kind)])
                ci.setIcon(0, icons.icon("system", ic))
                ci.setData(0, ROLE, ("res", kind))
                for text, d in res[kind]:
                    label = ("[%s]  %s" % (text, d.name)) if kind != "IRQ" else \
                        "(PCI) %s  %s" % (text, d.name)
                    it = QTreeWidgetItem(ci, [label])
                    it.setIcon(0, icons.icon(props.device_icon_key(d), ic, warn=icons.mark(d)))
                    it.setData(0, ROLE, ("dev", d.id, kind, text))
        root.setExpanded(True)
        if expanded:
            def walk(it):
                if self.item_key(it) in expanded:
                    it.setExpanded(True)
                for i in range(it.childCount()):
                    walk(it.child(i))
            walk(root)
        target = None
        if cur_key:
            target = self.find_item(lambda it: self.item_key(it) == cur_key)
        self.tree.setCurrentItem(target or root)
        self.tree.setUpdatesEnabled(True)
        if keep:
            self.tree.verticalScrollBar().setValue(top)
        self.update_actions()

    def device_item(self, parent, d, ic):
        it = QTreeWidgetItem(parent, [d.name])
        it.setIcon(0, icons.icon(props.device_icon_key(d), ic, warn=icons.mark(d),
                                 ghost=d.faded or d.hidden))
        it.setData(0, ROLE, ("dev", d.id))
        if d.problem:
            it.setToolTip(0, d.status_text)
        self.items[d.id] = it
        return it

    def add_subtree(self, parent, d, ic, open_all):
        it = self.device_item(parent, d, ic)
        kids = self.scan.children(d.id, self.show_hidden)
        for k in kids:
            self.add_subtree(it, k, ic, open_all)
        if open_all and d.id == "computer":
            it.setExpanded(True)
        return it

    def find_item(self, pred):
        def walk(it):
            if pred(it):
                return it
            for i in range(it.childCount()):
                r = walk(it.child(i))
                if r is not None:
                    return r
            return None
        for i in range(self.tree.topLevelItemCount()):
            r = walk(self.tree.topLevelItem(i))
            if r is not None:
                return r
        return None

    def select_device(self, dev_id):
        it = self.find_item(lambda it: (it.data(0, ROLE) or (None, None))[:2] == ("dev", dev_id))
        if it is None:
            return None
        p = it.parent()
        while p is not None:
            p.setExpanded(True)
            p = p.parent()
        self.tree.setCurrentItem(it)
        self.tree.scrollToItem(it)
        return it

    # ---------------------------------------------------------------- views
    def tree_view(self):
        return getattr(self, "_tree_view", "type")

    def set_view(self, key):
        if key == self.view:
            return
        self.view = key
        self.actions["view_" + key].setChecked(True)
        self.save_state()
        self.show_view()
        if key in TREE_VIEWS:
            self._tree_view = key
            if self.scan and getattr(self, "_tree_shown", None) != key:
                self.populate(keep=False)

    def show_view(self):
        """The tree, or the Drivers page (made on first use)."""
        if self.view == "drivers":
            self.drivers.ensure()
            if self.drivers_page is None:
                self.drivers_page = drvui.DriversPage(self)
                self.stack.addWidget(self.drivers_page)
            self.stack.setCurrentWidget(self.drivers_page)
            self.drivers_page.setFocus()
        else:
            self.stack.setCurrentWidget(self.tree)
            self.tree.setFocus()
        self.update_actions()

    def drivers_changed(self):
        self.update_actions()
        for dlg in list(self.dialogs.values()):
            try:
                dlg.sync_driver_buttons()
            except (RuntimeError, AttributeError):
                pass

    def update_driver(self, dev=None):
        """Action > Update driver and the Driver tab: this device's drivers and firmware."""
        dev = dev or self.selected_device()
        if dev is None:
            return None
        dlg = drvui.UpdateDialog(self, dev, parent=self.dialogs.get(dev.id) or self)
        dlg.open()
        self.update_dialog = dlg
        return dlg

    def toggle_hidden(self):
        self.show_hidden = self.actions["hidden"].isChecked()
        self.save_state()
        self.populate(keep=True)

    def save_state(self):
        if getattr(self, "_embed", None) is not None:
            return                             # embedded in Computer Management: its place is the host's
        now = dict(self.state())
        g = qws.save(self, self.track)
        if g:
            now["geometry"] = g
        try:
            self.since = config.save_changes(state_file(), now, self.since, replace_broken=True)
        except OSError:
            pass

    # ---------------------------------------------------------------- actions
    def double_clicked(self, it, _col):
        d = it.data(0, ROLE) or ("root", None)
        if d[0] == "dev":
            self.open_properties(d[1])
        else:
            it.setExpanded(not it.isExpanded())

    def open_selected(self):
        dev = self.selected_device()
        if dev is not None:
            return self.open_properties(dev.id)
        it = self.tree.currentItem()
        if it is not None:
            it.setExpanded(not it.isExpanded())
        return None

    def open_properties(self, dev_id):
        dev = self.scan.devices.get(dev_id) if self.scan else None
        if dev is None:
            return None
        old = self.dialogs.get(dev_id)
        if old is not None:
            try:
                widgets.raise_window(old)
                return old
            except RuntimeError:
                pass
        dlg = props.PropertiesDialog(self.look, self.scan, dev, self)
        self.dialogs[dev_id] = dlg
        dlg.destroyed.connect(lambda *_a, k=dev_id: self.dialogs.pop(k, None))
        dlg.show()
        widgets.raise_window(dlg)
        return dlg

    def context_menu(self, pos):
        it = self.tree.itemAt(pos)
        if it is not None:
            self.tree.setCurrentItem(it)
        m = QMenu(self)
        self.fill_action_menu(m)
        self.last_menu = m
        m.popup(self.tree.viewport().mapToGlobal(pos))

    def about(self):
        n = len(self.scan.visible()) if self.scan else 0
        dlg = about.AboutDialog(
            self,
            title="Device Manager",
            summary="Inspects hardware devices (%s shown), drivers, and resources from sysfs, udev, and hardware databases."
            % fmt.num(n),
            features=(
                "Views by device type, connection, resources (IRQ, I/O, Memory, DMA), and drivers",
                "Hot-plug monitoring via udev and hidden-device filtering",
                "Enable and Disable device via the system helper and your password (changes ask first, with warnings)",
                "Update drivers and firmware through App Installer and fwupd (Uninstall device is not offered)",
            ),
            shortcuts=(
                ("F5", "Scan for hardware changes"),
                ("Alt+Enter", "Open device properties"),
                ("Enter", "Open selected device properties"),
                ("+", "Expand selected tree category"),
                ("-", "Collapse selected tree category"),
                ("*", "Expand all child items"),
                ("Shift+F10 / Menu", "Open context menu"),
                ("Ctrl+C", "Copy selected values in Properties > Details"),
            ),
            icon=app_icon(),
            scale=self.look.s,
        )
        dlg.show()
        self.about_box = dlg
        return dlg

    def eventFilter(self, obj, ev):
        if obj is self.tree and ev.type() == ev.Type.KeyPress:
            k = ev.key()
            it = self.tree.currentItem()
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not ev.modifiers():
                self.open_selected()
                return True
            if it is not None and k == Qt.Key.Key_Plus:
                it.setExpanded(True)
                return True
            if it is not None and k == Qt.Key.Key_Minus:
                it.setExpanded(False)
                return True
            if it is not None and k == Qt.Key.Key_Asterisk:
                self.tree.expandRecursively(self.tree.indexFromItem(it))
                return True
            if k == Qt.Key.Key_Menu or (k == Qt.Key.Key_F10 and ev.modifiers() & Qt.KeyboardModifier.ShiftModifier):
                r = self.tree.visualItemRect(it) if it is not None else None
                self.context_menu(r.center() if r is not None else self.tree.rect().center())
                return True
        return super().eventFilter(obj, ev)

    # ---------------------------------------------------------------- hot-plug
    def start_monitor(self):
        cmd = os.environ.get("NFUA_DEVMGR_MONITOR")
        argv = shlex.split(cmd) if cmd else ["udevadm", "monitor", "--udev"]
        if not argv or argv[0] in ("off", "none"):
            return
        p = QProcess(self)
        p.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        p.readyReadStandardOutput.connect(self.monitor_output)
        p.start(argv[0], argv[1:])
        self.monitor = p

    def monitor_output(self):
        data = bytes(self.monitor.readAllStandardOutput()).decode("utf-8", "replace")
        hit = False
        for line in data.splitlines():
            parts = line.split()
            # "UDEV  [1234.5] add      /devices/... (usb)"
            if len(parts) >= 3 and parts[2] in ("add", "remove", "bind", "unbind", "change", "move"):
                if parts[2] == "change" and not any(s in line for s in ("(drm)", "(power_supply)", "(block)")):
                    continue
                hit = True
                self.monitor_events += 1
        if hit:
            self.debounce.start()

    def stop_monitor(self):
        if self.monitor is not None:
            self.monitor.kill()
            self.monitor.waitForFinished(1000)
            self.monitor = None

    def closeEvent(self, ev):
        self.save_state()
        self.changer.stop()
        self.drivers_ui.stop()
        self.stop_monitor()
        fmt.off_change(self.region_changed)
        for dlg in list(self.dialogs.values()):
            try:
                dlg.close()
            except RuntimeError:
                pass
        super().closeEvent(ev)

    # ---------------------------------------------------------------- for the socket / tests
    def status(self):
        st = {"visible": self.isVisible(), "view": self.view, "show_hidden": self.show_hidden,
              "scans": self.scans, "monitor": self.monitor is not None
              and self.monitor.state() == QProcess.ProcessState.Running,
              "open_properties": [d.dev.name for d in self.dialogs.values()],
              "region": {k: v for k, v in fmt.region().items() if k in ("numbers", "dates")}}
        st.update(theme.status_fields("apps", has_light=True))
        import devctl
        st["change_gate"] = devctl.gate() or (devctl.NOT_INSTALLED if self.changer.installed is False else None)
        st["changing"] = self.changer.working
        st["drivers"] = {"read": self.drivers.st is not None, "firmware_read": self.drivers.fw is not None,
                         "gate": drvui.drvjob.gate(), "running": self.drivers_ui.busy(),
                         "history": [list(h) for h in self.drivers_ui.history],
                         "display": (self.drivers.st or {}).get("display") and self.drivers.st["display"]["in_use"]}
        try:
            st["disabled_devices"] = sorted(devctl.disabled_now())
        except Exception:
            st["disabled_devices"] = []
        if self.scan:
            st.update(self.scan.counts())
        return st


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
    holder = {}

    def restyle(c, m):                      # the ONE place that applies colours (dark / light)
        looks.use(m)
        app.setStyleSheet(look.qss())
        win = holder.get("win")
        if win is not None:
            win.restyle_glyphs()

    app._devmgr_follow = qmode.follow(app, restyle, which="apps", colours=looks.table)
    app.setWindowIcon(app_icon())
    win = holder["win"] = DeviceManager(look)
    return app, win


def find_and_open(win, arg):
    if not win.scan:
        return "ERR no scan yet"
    dev = win.scan.find(arg)
    if dev is None:
        return "ERR no device matches %r" % arg
    if dev.hidden and not win.show_hidden:
        win.actions["hidden"].setChecked(True)
        win.toggle_hidden()
    win.select_device(dev.id)
    win.open_properties(dev.id)
    return "OK " + dev.name


def main(device=None, embed=None, view=None):
    lock = instance.lock(APP) if embed is None else "embedded"
    if lock is None:                             # another copy is starting right now
        line = "DEVICE\t" + device if device else ("VIEW\t" + view) if view else "SHOW"
        return 0 if instance.hand_over(SOCK, line, wait=8) else 1
    if embed is None:
        wire.migrate()
    app, win = build()

    def command(line, pid):
        r = cli.serve_hook(line, KEYS, settings=dict, apply=None, state=win.status,
                           do=lambda name, arg: (win.rescan(user=True), None)[1])
        if r is not None:
            return r
        if line == "SHOW":
            if win.isMinimized():
                win.showNormal()
            widgets.raise_window(win)
            return "OK"
        if line.startswith("VIEW\t"):
            if line[5:] not in VIEWS:
                return "ERR unknown view %r" % line[5:]
            if win.isMinimized():
                win.showNormal()
            widgets.raise_window(win)
            win.set_view(line[5:])
            return "OK " + win.view
        if line.startswith("DEVICE\t"):
            if win.isMinimized():
                win.showNormal()
            widgets.raise_window(win)
            return find_and_open(win, line[7:])
        if line == "PING":
            return "OK"
        if line == "QUIT":
            return "OK", win.close
        return "ERR unknown command"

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
            qembed.attach(win, embed, command=command, quit=win.close, toolbar=win.toolbar)
        except Exception as embed_error:   # no traceback: Qt's teardown could then segfault
            print("nfua-devmgr: cannot embed: %s" % embed_error, file=sys.stderr)
            return leave.leave(1)
    win.tree.setFocus()
    win.start_monitor()
    if view:
        win.set_view(view)
    if device:
        QTimer.singleShot(0, lambda: find_and_open(win, device))
    app.exec()
    win.stop_monitor()
    if server is not None:
        server.close()                           # the state was saved in closeEvent: nothing left to write
    workers = [w for w in getattr(win, "workers", []) + props.WORKERS if w.is_alive()]
    return leave.leave(0, threads=workers)   # no Qt teardown by the interpreter (crash at exit)
