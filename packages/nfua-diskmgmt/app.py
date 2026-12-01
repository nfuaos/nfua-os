"""The Disk Management window (PyQt6). Started by run.py with Qt's own scaling turned off.

MMC frame: menus File / Action / View / Help, a toolbar, two panes (by default the volume list
on top and the graphical view below; View > Top / Bottom picks Disk List, Volume List,
Graphical View or Hidden), a legend at the bottom. Selection is shared by every view.

Every classic action is in the menus. Each change runs: its dialog (Format, Shrink, ...) →
a plan on a fresh reading (actions.py: tier, warnings, the exact udisks calls) → the tier's
confirmation (A refused and greyed with the classic wording, B red with typed confirmation after
5 s, C the usual question) → the udisks calls in a worker (polkit asks the password) → re-read.
From an automation session no real change is sent and no real confirmation opens (udisks.gate).

Changes are noticed without polling: `udevadm monitor --udev --subsystem-match=block` runs as a
child process while the window is open, and the kernel's mount table is watched for changes
(poll on /proc/self/mountinfo)."""

import html
import os
import shlex
import sys
import threading

from PyQt6.QtCore import QObject, QProcess, QSize, QSocketNotifier, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QActionGroup, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QHBoxLayout, QLabel,
                             QMainWindow, QMenu, QMessageBox, QPushButton, QScrollArea,
                             QSplitter, QStatusBar, QToolBar, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout, QWidget)

import wire
from nfua_common import paths
from nfua_common import cli, config, fmt, instance, restart, scale, theme
from nfua_common.qt import about, accesskeys, leave, widgets
from nfua_common.qt import mode as qmode
from nfua_common.qt import winstate as qws
from nfua_common.qt.instance import QtLineServer

import actions
import automount
import dialogs
import diskmap
import disks
import icons
import ntfs
import udisks
import look as looks
import props
from look import Look

APP = wire.APP
TITLE = "Disk Management"
SOCK = instance.socket_path(APP)
KEYS = {"refresh": cli.Action("read the disks again (Action > Refresh)")}
ROLE = Qt.ItemDataRole.UserRole
SORT = Qt.ItemDataRole.UserRole + 1
VIEWS = ("disks", "volumes", "graph")
VIEW_NAMES = {"disks": "&Disk List", "volumes": "&Volume List", "graph": "&Graphical View",
              "hidden": "&Hidden"}
VOL_COLS = [("Volume", 150), ("Layout", 60), ("Type", 50), ("File System", 80), ("Status", 260),
            ("Capacity", 85), ("Free Space", 85), ("% Free", 60)]
DISK_COLS = [("Disk", 80), ("Type", 70), ("Capacity", 85), ("Unallocated Space", 115),
             ("Status", 70), ("Device Type", 85), ("Partition Style", 95)]
NOT_MOUNTED = "Not mounted: mount it first."
WORKERS = []


def state_file():
    return wire.config_dir("state.json")


class SortItem(QTreeWidgetItem):
    def __lt__(self, other):
        col = self.treeWidget().sortColumn() if self.treeWidget() else 0
        a, b = self.data(col, SORT), other.data(col, SORT)
        if a is None or b is None:
            return (self.text(col).lower()) < (other.text(col).lower())
        return a < b


class _Relay(QObject):
    scanned = pyqtSignal(object, bool, str)
    acted = pyqtSignal(str, str, bool, str)
    planned = pyqtSignal(object, str, str, str)      # plan or None, action, target, refusal
    roomed = pyqtSignal(str, object)
    lettered = pyqtSignal(str, object)
    driver = pyqtSignal(bool, str)
    automounted = pyqtSignal(str, bool, str, object)


class DiskManagement(QMainWindow):
    def __init__(self, look):
        super().__init__()
        self.look = look
        self.setWindowTitle(TITLE)
        self.setObjectName(APP)
        st = config.read(state_file())
        self.top = st.get("top") if st.get("top") in VIEWS else "volumes"
        self.bottom = st.get("bottom") if st.get("bottom") in VIEWS + ("hidden",) else "graph"
        if self.bottom == self.top:
            self.bottom = "graph" if self.top != "graph" else "volumes"
        self.split = st.get("split") if isinstance(st.get("split"), list) else None
        self.since = config.baseline(config.read(state_file()), self.state())
        self.lay = None
        self.sel = None
        self.scans = 0
        self.scanning = False
        self.rescan_again = False
        self.busy = {}                 # volume id -> "mount" / "unmount" while it runs
        self.dialogs = {}
        self.messages = []             # texts of the message boxes shown (for --status / tests)
        self.launched = []             # Open / Explore commands started
        self._relay = _Relay()
        self._relay.scanned.connect(self._scanned)
        self._relay.acted.connect(self._acted)
        self._relay.planned.connect(self._planned)
        self._relay.roomed.connect(self._roomed)
        self._relay.lettered.connect(self._lettered)
        self._relay.driver.connect(self._driver_set)
        self._relay.automounted.connect(self._automounted)
        self.running = {}              # volume id -> the plan being sent (its notice after it worked)
        self.notices = []              # NTFS notices shown after a mount (tests read them)
        self.client = udisks.Client()
        self.confirms = []             # the confirmation / question boxes shown (tests read them)
        self.plans = []                # every plan made (tests read them)
        self.build_ui()
        self.monitor = None
        self.monitor_events = 0
        self.mount_events = 0
        self.mount_watch = None
        self.mount_fd = None
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(int(paths.test_env("NFUA_DISKMGMT_DEBOUNCE_MS", "") or 400))
        self.debounce.timeout.connect(lambda: self.rescan(user=False))
        fmt.on_change(self.region_changed)
        qws.restore(self, st.get("geometry"), default=(look.px(860), look.px(620)))
        self.track = qws.NormalTracker(self)

    def state(self):
        return {"top": self.top, "bottom": self.bottom, "split": self.split}

    # ================================================================ UI
    def build_ui(self):
        px = self.look.px
        ic = px(16)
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

        no = actions.NOT_ON_THIS_PC
        act("options", "&Options...", enabled=False, tip="Not in this version.")
        act("exit", "E&xit", self.close)
        act("refresh", "Re&fresh", lambda: self.rescan(user=True), tip="Read the disks and volumes again.")
        act("rescan", "Resca&n Disks", lambda: self.rescan(user=True, text="Rescanning disks..."),
            tip="Read every disk again (the disks are not reset).")
        act("vhd_create", "Create &VHD", enabled=False, tip=no)
        act("vhd_attach", "A&ttach VHD", enabled=False, tip=no)
        act("help", "&Help", self.about)
        act("ntfs_driver", "NTFS &Driver...", self.ntfs_driver,
            tip="Which driver mounts NTFS volumes: ntfs3 or ntfs-3g.")
        act("helptopics", "&Help Topics", enabled=False, tip="Not in this version.")
        act("about", "&About Disk Management", self.about)
        act("settings", "&Settings...", enabled=False, tip="Not in this version.")
        act("customize", "C&ustomize...", enabled=False, tip="Not in this version.")
        act("back", "Back", enabled=False)
        act("forward", "Forward", enabled=False)
        act("console", "Show/Hide Console Tree", enabled=False, tip="This window has no console tree.")
        act("properties", "P&roperties", self.open_selected, tip="Opens the properties dialog box for the current selection.")

        mb = self.menuBar()
        m = mb.addMenu("&File")
        m.addAction(a["options"])
        m.addSeparator()
        m.addAction(a["exit"])
        m = self.action_menu = mb.addMenu("&Action")
        m.aboutToShow.connect(self.fill_action_menu)
        self.fill_action_menu()
        m = mb.addMenu("&View")
        self.view_groups = {}
        for pane in ("top", "bottom"):
            sub = m.addMenu("&Top" if pane == "top" else "&Bottom")
            g = QActionGroup(self)
            for key in VIEWS + (("hidden",) if pane == "bottom" else ()):
                x = act("%s_%s" % (pane, key), VIEW_NAMES[key],
                        lambda _c=False, p=pane, k=key: self.set_view(p, k))
                x.setCheckable(True)
                g.addAction(x)
                sub.addAction(x)
            self.view_groups[pane] = g
        m.addSeparator()
        m.addAction(a["settings"])
        m.addSeparator()
        m.addAction(a["customize"])
        m = mb.addMenu("&Help")
        m.addAction(a["helptopics"])
        m.addSeparator()
        m.addAction(a["about"])
        for mm in mb.findChildren(QMenu):
            mm.setToolTipsVisible(True)

        tb = self.toolbar = QToolBar("Standard")
        tb.setMovable(False)
        tb.setIconSize(QSize(ic, ic))
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.addToolBar(tb)
        self.tb_actions = {}
        for key in ("back", "forward", None, "console", None, "properties", "help", None, "refresh"):
            if key is None:
                tb.addSeparator()
                continue
            x = a[key]
            x.setIcon(icons.glyph(key, ic, x.isEnabled()))
            tb.addAction(x)
            self.tb_actions[key] = x

        # --- the three views
        self.volume_list = self.make_list("volumes", VOL_COLS)
        self.disk_list = self.make_list("disks", DISK_COLS)
        self.map = diskmap.DiskMap(self.look)
        self.map.selected.connect(lambda i: self.select(i, source=self.map))
        self.map.activated.connect(self.open_properties)
        self.map.menu.connect(self.popup_menu)
        self.map_scroll = QScrollArea()
        self.map_scroll.setObjectName("mapscroll")
        self.map_scroll.setWidgetResizable(True)
        self.map_scroll.setWidget(self.map)
        self.map_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.view_widgets = {"volumes": self.volume_list, "disks": self.disk_list, "graph": self.map_scroll}

        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.setChildrenCollapsible(False)
        self.slots = {}
        for pane in ("top", "bottom"):
            w = QWidget()
            lay = QVBoxLayout(w)
            lay.setContentsMargins(0, 0, 0, 0)
            self.slots[pane] = w
            self.splitter.addWidget(w)
        self.splitter.splitterMoved.connect(lambda *_: self.remember_split())
        central = QWidget()
        central.setObjectName("central")
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.splitter)
        self.setCentralWidget(central)

        sb = QStatusBar()
        sb.setSizeGripEnabled(True)
        self.legend = self.make_legend()
        sb.addWidget(self.legend)
        self.setStatusBar(sb)
        self.place_views()

        QShortcut(QKeySequence("F5"), self, lambda: self.rescan(user=True))
        QShortcut(QKeySequence("Alt+Return"), self, self.open_selected)
        self.update_actions()

    def make_list(self, name, cols):
        t = QTreeWidget()
        t.setObjectName(name)
        t.setRootIsDecorated(False)
        t.setUniformRowHeights(True)
        t.setAllColumnsShowFocus(True)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setHeaderLabels([c for c, _w in cols])
        for i, (_c, w) in enumerate(cols):
            t.setColumnWidth(i, self.look.px(w))
        t.setIconSize(QSize(self.look.px(16), self.look.px(16)))
        t.setSortingEnabled(True)
        t.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        t.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        t.customContextMenuRequested.connect(lambda pos, tw=t: self.list_menu(tw, pos))
        t.itemDoubleClicked.connect(lambda it, _c: self.open_properties(it.data(0, ROLE)))
        t.currentItemChanged.connect(lambda cur, _p, tw=t: cur is not None and self.select(cur.data(0, ROLE), source=tw))
        t.installEventFilter(self)
        hd = t.header()
        hd.setStretchLastSection(False)
        hd.setHighlightSections(False)
        return t

    def make_legend(self):
        w = QWidget()
        h = QHBoxLayout(w)
        px = self.look.px
        h.setContentsMargins(px(4), 0, px(4), 0)
        h.setSpacing(px(6))
        self.legend_swatches = []
        for key, text in (("band_free", "Unallocated"), ("band_primary", "Primary partition")):
            sw = QLabel()
            sw.setFixedSize(px(12), px(12))
            sw.setProperty("role", key)
            self.legend_swatches.append(sw)
            h.addWidget(sw)
            h.addWidget(QLabel(text))
            h.addSpacing(px(10))
        self.paint_legend()
        return w

    def paint_legend(self):
        for sw in getattr(self, "legend_swatches", []):
            sw.setStyleSheet("background:%s; border:%dpx solid %s;" % (
                looks.C[sw.property("role")], max(1, self.look.px(1)), looks.C["part_line"]))

    def restyle(self):
        ic = self.look.px(16)
        for key, x in self.tb_actions.items():
            x.setIcon(icons.glyph(key, ic, x.isEnabled()))
        self.paint_legend()
        self.map.update()

    # ---------------------------------------------------------------- panes
    def place_views(self):
        for pane in ("top", "bottom"):
            key = getattr(self, pane)
            self.actions["%s_%s" % (pane, key)].setChecked(True)
            slot = self.slots[pane]
            lay = slot.layout()
            while lay.count():
                lay.takeAt(0)
            if key == "hidden":
                slot.hide()
                continue
            w = self.view_widgets[key]
            w.setParent(slot)
            lay.addWidget(w)
            w.show()
            slot.show()
        for key, w in self.view_widgets.items():
            if key not in (self.top, self.bottom):
                w.hide()
                w.setParent(None)
        if self.bottom != "hidden":
            if self.split and len(self.split) == 2 and min(self.split) > 0:
                self.splitter.setSizes(self.split)
            else:
                self.splitter.setSizes([self.look.px(200), self.look.px(300)])

    def set_view(self, pane, key):
        other = "bottom" if pane == "top" else "top"
        if getattr(self, pane) == key:
            self.actions["%s_%s" % (pane, key)].setChecked(True)
            return
        if getattr(self, other) == key:           # one view cannot be in both panes: swap
            setattr(self, other, getattr(self, pane))
        setattr(self, pane, key)
        self.place_views()
        self.save_state()

    def remember_split(self):
        s = self.splitter.sizes()
        if self.bottom != "hidden" and len(s) == 2 and min(s) > 0:
            self.split = s

    # ---------------------------------------------------------------- data
    def rescan(self, user=False, force=False, text="Refreshing..."):
        """Read the disks again in a worker thread; the views follow when it is done."""
        if self.scanning:
            self.rescan_again = True
            return
        self.scanning = True
        if user:
            self.statusBar().showMessage(text)
        relay = self._relay
        src = disks.Source()

        def work():
            err = ""
            try:
                s = disks.Layout(src)
            except Exception as e:                  # never kill the window over one bad read
                s, err = None, str(e)
                print("nfua-diskmgmt: reading the disks failed: %r" % (e,), file=sys.stderr)
            try:
                relay.scanned.emit(s, user or force, err)
            except RuntimeError:
                pass

        th = threading.Thread(target=work, daemon=True)
        WORKERS[:] = [w for w in WORKERS if w.is_alive()] + [th]
        th.start()

    def region_changed(self, *_a):
        self.rescan(user=False, force=True)

    def load_now(self):
        """First read, on the UI thread (the window is not shown yet)."""
        try:
            lay = disks.Layout(disks.Source())
            err = ""
        except Exception as e:
            lay, err = None, str(e)
        self._scanned(lay, True, err, first=True)

    def _scanned(self, lay, user, err, first=False):
        self.scanning = False
        if lay is not None:
            changed = self.lay is None or lay.snapshot() != self.lay.snapshot()
            self.lay = lay
            self.scans += 1
            if changed or user:
                self.populate()
        elif err:
            self.statusBar().showMessage("Could not read the disks: %s" % err)
        if user and not first and lay is not None:
            QTimer.singleShot(300, lambda: self.statusBar().clearMessage())
        if self.rescan_again:
            self.rescan_again = False
            QTimer.singleShot(0, lambda: self.rescan(False))

    def populate(self):
        lay = self.lay
        sel = self.sel
        px = self.look.px
        ic = px(16)
        for t in (self.volume_list, self.disk_list):
            t.blockSignals(True)
            t.setSortingEnabled(False)
            t.clear()
        for v in lay.volumes:
            free = v.free
            vals = [v.name, v.layout, v.vtype, v.fs_name, v.status, disks.gb(v.capacity),
                    disks.gb(free) if free is not None else "", disks.pct(free, v.capacity)]
            it = SortItem(vals)
            it.setData(0, ROLE, v.id)
            it.setIcon(0, icons.icon("volume", ic, locked=bool(v.protected)))
            for col, key in ((5, v.capacity), (6, free if free is not None else -1),
                             (7, (free / v.capacity) if free is not None and v.capacity else -1)):
                it.setData(col, SORT, key)
                it.setTextAlignment(col, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            tip = self.volume_tip(v)
            for col in range(len(vals)):
                it.setToolTip(col, tip)
            self.volume_list.addTopLevelItem(it)
        for d in lay.disks + lay.roms:
            vals = [d.name, d.dtype, disks.gb(d.size) if d.size else "", disks.gb(d.unallocated) if d.unallocated else "0 MB",
                    d.status, d.device_type, d.style if d.kind_word == "disk" else ""]
            it = SortItem(vals)
            it.setData(0, ROLE, d.id)
            it.setData(0, SORT, (d.kind_word == "rom", d.number))
            it.setData(2, SORT, d.size)
            it.setData(3, SORT, d.unallocated)
            key = "cdrom" if d.kind_word == "rom" else ("removable" if d.removable else "disk")
            it.setIcon(0, icons.icon(key, ic, locked=bool(d.protected)))
            tip = "%s, %s%s" % (d.display_model, d.path, "\nProtected: %s" % d.protected if d.protected else "")
            for col in range(len(vals)):
                it.setToolTip(col, tip)
            self.disk_list.addTopLevelItem(it)
        for t in (self.volume_list, self.disk_list):
            t.setSortingEnabled(True)
            t.blockSignals(False)
        self.map.set_layout(lay)
        if sel and lay.item(sel) is None:
            sel = None
        self.sel = None
        if sel is None and self.volume_list.topLevelItemCount():
            sel = self.volume_list.topLevelItem(0).data(0, ROLE)      # the top row first
        self.select(sel, source=None)
        self.update_actions()
        for k, dlg in list(self.dialogs.items()):     # open dialogs of vanished items: close
            if lay.item(k) is None:
                try:
                    dlg.close()
                except RuntimeError:
                    pass

    def volume_tip(self, v):
        lines = [v.path + ("  mounted at " + ", ".join(v.mounts) if v.mounts else "  (not mounted)")]
        lines.append(props.tier_line(v))
        return "\n".join(lines)

    # ---------------------------------------------------------------- selection
    def select(self, ident, source=None):
        if ident == self.sel and source is not None:
            return
        self.sel = ident
        for t in (self.volume_list, self.disk_list):
            if t is source:
                continue
            t.blockSignals(True)
            target = None
            item = self.lay.item(ident) if (self.lay and ident) else None
            want = ident
            if t is self.disk_list and item is not None and item.kind != "disk" and hasattr(item, "disk"):
                want = item.disk.id                  # a volume selects its disk in the disk list
            for i in range(t.topLevelItemCount()):
                it = t.topLevelItem(i)
                if it.data(0, ROLE) == want:
                    target = it
                    break
            if target is not None:
                t.setCurrentItem(target)
                t.scrollToItem(target)
            else:
                t.clearSelection()
                t.setCurrentItem(None)
            t.blockSignals(False)
        if source is not self.map:
            self.map.set_selected(ident)
        self.update_actions()

    def selected_item(self):
        return self.lay.item(self.sel) if (self.lay and self.sel) else None

    def update_actions(self):
        it = self.selected_item()
        ok = it is not None and getattr(it, "kind", "") != "gap"
        self.actions["properties"].setEnabled(ok)
        self.actions["properties"].setIcon(icons.glyph("properties", self.look.px(16), ok))

    # ---------------------------------------------------------------- menus
    def _entry(self, m, text, slot=None, why="", default=False):
        x = QAction(text, m)
        if slot is not None and not why:
            x.triggered.connect(slot)
        else:
            x.setEnabled(False)
        if why:
            x.setToolTip("<qt>%s</qt>" % html.escape(why))     # rich text: Qt wraps it
            x.setStatusTip(why)
        m.addAction(x)
        if default and not why:
            m.setDefaultAction(x)
        return x

    def _change_entry(self, m, text, action, item):
        """A menu entry for a change: greyed with the reason when not offered; a tier-B entry says
        in its status text that a red warning with typed confirmation follows."""
        if action == "format":                     # a written stick: Format cleans the whole drive
            action, item = actions.format_target(item)
        why = actions.available(self.lay, item, action, self.client)
        if not why and item.id in self.busy:
            why = "Already working on this volume."
        x = self._entry(m, text, lambda: self.change(action, item.id), why)
        if not why and actions.tier_of(item, action) == "B":
            dz = (item.danger if item.kind != "gap" else item.disk.danger) or ["it erases every volume on the disk"]
            tip = "Tier B: %s. A red warning with typed confirmation follows." % dz[0]
            x.setStatusTip(tip)
            x.setToolTip("<qt>%s</qt>" % html.escape(tip))
        return x

    def fill_menu(self, m, item, menu_bar=False):
        """The context menu of `item` (a volume, an unallocated area or a disk) into `m`."""
        m.clear()
        m.setToolTipsVisible(True)
        na = actions.NOT_ON_THIS_PC
        if item is None:
            self._entry(m, "Re&fresh", lambda: self.rescan(user=True))
            self._entry(m, "Resca&n Disks", lambda: self.rescan(user=True, text="Rescanning disks..."))
            return m
        if item.kind == "volume":
            v = item
            open_why = "" if v.mounted else NOT_MOUNTED
            self._entry(m, "&Open", lambda: self.open_volume(v.id), open_why)
            self._entry(m, "E&xplore", lambda: self.open_volume(v.id, explore=True), open_why)
            m.addSeparator()
            self._change_entry(m, "&Mount", "mount", v)
            self._change_entry(m, "&Unmount", "unmount", v)
            if v.fstype in ("ntfs", "ntfs3"):
                self._change_entry(m, "Check and Re&pair...", "repair", v)
            m.addSeparator()
            self._change_entry(m, "Mar&k Partition as Active", "active", v)
            self._change_entry(m, "C&hange Drive Letter and Paths...", "paths", v)
            am_st = automount.status(v, allow_helper=False) if not automount.eligible_why(v) else None
            am_why = automount.eligible_why(v) or (am_st["why"] if am_st and not am_st["eligible"] else "")
            am_on = bool(am_st and am_st.get("enabled"))
            am_act = self._entry(m, "Mount &automatically at startup",
                                 lambda _c=False, vid=v.id, en=not am_on: self.toggle_automount(vid, en),
                                 am_why)
            if not am_why:
                am_act.setCheckable(True)
                am_act.setChecked(am_on)
            self._change_entry(m, "&Format...", "format", v)
            m.addSeparator()
            self._change_entry(m, "Ex&tend Volume...", "extend", v)
            self._change_entry(m, "Shrin&k Volume...", "shrink", v)
            self._entry(m, "Add M&irror...", None, na)
            self._change_entry(m, "&Delete Volume...", "delete", v)
            m.addSeparator()
            self._entry(m, "P&roperties", lambda: self.open_properties(v.id))
        elif item.kind == "gap":
            self._change_entry(m, "New &Simple Volume...", "new", item)
            for text in ("New S&panned Volume...", "New S&triped Volume...", "New &Mirrored Volume...",
                         "New RAID-&5 Volume..."):
                self._entry(m, text, None, na)
            m.addSeparator()
            self._entry(m, "P&roperties", None, "Unallocated space has no properties.")
        else:
            d = item
            if d.kind_word == "disk":
                if not d.pttype and not d.volumes:
                    self._change_entry(m, "&Initialize Disk", "initialize", d)
                for text in ("New S&panned Volume...", "New S&triped Volume...", "New &Mirrored Volume...",
                             "New RAID-&5 Volume..."):
                    self._entry(m, text, None, na)
                m.addSeparator()
                self._entry(m, "Con&vert to Dynamic Disk...", None, na)
                self._change_entry(m, "Convert to &MBR Disk" if d.style == "GPT" else "Convert to &GPT Disk",
                                   "convert", d)
                m.addSeparator()
                self._change_entry(m, "Clean and Fo&rmat...", "wipe", d)
                self._change_entry(m, "&Offline", "offline", d)
            else:
                self._entry(m, "&Eject", None, "Not available in this version.")
            if d.kind_word == "disk":
                import imagewriter
                m.addSeparator()
                self._entry(m, "&Write Image to Drive...", lambda: self.write_image(d.path),
                            imagewriter.target_why(d))
            m.addSeparator()
            self._entry(m, "P&roperties", lambda: self.open_properties(d.id))
        m.addSeparator()
        self._entry(m, "&Help", self.about)
        return m

    def fill_action_menu(self):
        m = self.action_menu
        m.clear()
        m.setToolTipsVisible(True)
        a = self.actions
        m.addAction(a["refresh"])
        m.addAction(a["rescan"])
        m.addSeparator()
        m.addAction(a["vhd_create"])
        m.addAction(a["vhd_attach"])
        m.addSeparator()
        sub = m.addMenu("All Tas&ks")
        self.fill_menu(sub, self.selected_item())
        m.addSeparator()
        m.addAction(a["ntfs_driver"])
        m.addSeparator()
        m.addAction(a["help"])

    def popup_menu(self, ident, gpos):
        if ident:
            self.select(ident, source=None)
        m = QMenu(self)
        self.fill_menu(m, self.selected_item())
        self.last_menu = m
        m.popup(gpos)
        return m

    def list_menu(self, tw, pos):
        it = tw.itemAt(pos)
        if it is not None:
            tw.setCurrentItem(it)
            self.select(it.data(0, ROLE), source=tw)
        return self.popup_menu(None, tw.viewport().mapToGlobal(pos))

    def eventFilter(self, obj, ev):
        if obj in (self.volume_list, self.disk_list) and ev.type() == ev.Type.KeyPress:
            k = ev.key()
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not ev.modifiers():
                self.open_selected()
                return True
            if k == Qt.Key.Key_Menu or (k == Qt.Key.Key_F10 and ev.modifiers() & Qt.KeyboardModifier.ShiftModifier):
                it = obj.currentItem()
                r = obj.visualItemRect(it) if it is not None else obj.rect()
                self.popup_menu(None, obj.viewport().mapToGlobal(r.center()))
                return True
        return super().eventFilter(obj, ev)

    # ---------------------------------------------------------------- actions
    def open_selected(self):
        if self.sel:
            return self.open_properties(self.sel)
        return None

    def open_properties(self, ident):
        item = self.lay.item(ident) if self.lay else None
        if item is None or item.kind == "gap":
            return None
        old = self.dialogs.get(ident)
        if old is not None:
            try:
                widgets.raise_window(old)
                return old
            except RuntimeError:
                pass
        if item.kind == "volume":
            dlg = props.VolumeProperties(self.look, self.lay, item, self, open_disk=self.open_properties,
                                         change=self.change, cleanup=self.disk_cleanup,
                                         cleanup_ready=bool(item.mount_point and self.cleanup_argv(item.mount_point)),
                                         on_automount=self.toggle_automount)
        else:
            dlg = props.DiskProperties(self.look, self.lay, item, self)
        self.dialogs[ident] = dlg
        dlg.destroyed.connect(lambda *_a, k=ident: self.dialogs.pop(k, None))
        dlg.show()
        widgets.raise_window(dlg)
        return dlg

    def open_volume(self, vid, explore=False):
        v = self.lay.item(vid) if self.lay else None
        if v is None or v.kind != "volume" or not v.mounted:
            return False
        cmd = paths.test_env("NFUA_DISKMGMT_OPEN", "")
        argv = (shlex.split(cmd) if cmd else ["xdg-open"]) + [v.mount_point]
        try:
            restart.launch(argv, drop_prefixes=("NFUA_DISKMGMT_",))
        except OSError as e:
            self.message("Disk Management", "Could not open %s: %s" % (v.mount_point, e), True)
            return False
        self.launched.append(argv)
        return True

    def write_image(self, device):
        """The USB image writer for this drive (its own window and process)."""
        cmd = paths.test_env("NFUA_DISKMGMT_WRITER", "")
        argv = (shlex.split(cmd) if cmd else [sys.executable, os.path.join(wire.HERE, "run.py"), "--write-image"]) + \
            ["--to", device]
        if not cmd and udisks.in_harness():
            self.message(TITLE, "Inside a test harness the image writer is not started.", True)
            return False
        try:
            restart.launch(argv, drop_prefixes=("NFUA_DISKMGMT_",))
        except OSError as e:
            self.message(TITLE, "Could not start the image writer: %s" % e, True)
            return False
        self.launched.append(argv)
        return True

    def cleanup_argv(self, mount):
        """The Disk Cleanup command for a mount point (NFUA_DISKMGMT_CLEANUP in tests, else
        nfua-cleanup found through nfua_common.apps), or None when it is not there. Inside the
        test harness the real program is never started."""
        cmd = paths.test_env("NFUA_DISKMGMT_CLEANUP", "")
        if cmd:
            return shlex.split(cmd) + ["--drive", mount]
        if udisks.in_harness():
            return None
        from nfua_common import apps
        return apps.run_args("nfua-cleanup", "--drive", mount)

    def disk_cleanup(self, vid):
        """Properties > General > Disk Cleanup: start Disk Cleanup for the volume's mount point."""
        v = self.lay.item(vid) if self.lay else None
        if v is None or v.kind != "volume" or not v.mount_point:
            return False
        argv = self.cleanup_argv(v.mount_point)
        if not argv:
            self.message("Disk Management", "Disk Cleanup is not installed.", True)
            return False
        try:
            restart.launch(argv, drop_prefixes=("NFUA_DISKMGMT_",))
        except OSError as e:
            self.message("Disk Management", "Could not start Disk Cleanup: %s" % e, True)
            return False
        self.launched.append(argv)
        return True

    def do_action(self, action, vid):              # the first version's name (socket, tests)
        return self.change(action, vid)

    # ---------------------------------------------------------------- changes
    DIALOG_ACTIONS = ("format", "wipe", "shrink", "extend", "new", "paths", "initialize")

    def change(self, action, ident, params=None):
        """One change, from a menu, a dialog or Properties: dialog → plan → confirmation → udisks."""
        item = (self.lay.item(ident) or self.lay.find(ident)) if self.lay else None
        if item is None:
            return False
        if action == "format":                     # a written stick: Format cleans the whole drive
            action, item = actions.format_target(item)
        key = item.id
        if key in self.busy:
            self.message(TITLE, "Already working on %s." % (item.name or key), True)
            return False
        why = actions.available(self.lay, item, action, self.client)
        if why:
            subject = item.name or item.disk.name
            actions.log_change("refused", action, subject, actions.tier_of(item, action) if item.kind != "gap" else item.tier,
                               detail=why)
            self.message(actions.TITLES.get(action, TITLE), why, True)
            return False
        if params is None and action in self.DIALOG_ACTIONS:
            return self.ask_params(action, item)
        return self.start_plan(action, key, params or {})

    def ask_params(self, action, item):
        if action == "shrink":
            self.statusBar().showMessage("Querying volume for available shrink space, please wait...")
            self.busy[item.id] = "querying"
            relay, src = self._relay, disks.Source()

            def work():
                try:
                    room = actions.shrink_room(src, item)
                except Exception as e:                    # noqa: BLE001 - shown to the user
                    room = {"error": str(e)}
                try:
                    relay.roomed.emit(item.id, room)
                except RuntimeError:
                    pass
            self._thread(work)
            return True
        if action in ("format", "wipe"):
            dlg = dialogs.FormatDialog(self.look, item, self)
        elif action == "extend":
            dlg = dialogs.ExtendDialog(self.look, item, actions.next_gap(item), self)
        elif action == "new":
            dlg = dialogs.NewVolumeWizard(self.look, item, self)
        elif action == "initialize":
            dlg = dialogs.InitializeDialog(self.look, item, self)
        else:                                    # paths: ask the Explorer for its letters first (worker)
            self.busy[item.id] = "querying"
            relay = self._relay

            def work():
                import letters
                try:
                    info = letters.read()
                except Exception:                         # noqa: BLE001 - greyed, as when it fails
                    info = None
                try:
                    relay.lettered.emit(item.id, info)
                except RuntimeError:
                    pass
            self._thread(work)
            return True
        dlg.accepted.connect(lambda it=item, a=action, d=dlg: self._dialog_accepted(it, a, d))
        self.param_dialog = dlg
        dlg.open()
        return dlg

    def _dialog_accepted(self, item, action, dlg):
        vals = dlg.values()
        if action == "format" and vals.get("reclaim_whole") and item.kind == "volume":
            self.change("wipe", item.disk.id, vals)
        else:
            self.change(action, item.id, vals)

    def _lettered(self, key, info):
        self.busy.pop(key, None)
        item = self.lay.item(key) if self.lay else None
        if item is None:
            return
        self.letters_info = info
        dlg = dialogs.PathsDialog(self.look, item, actions.fstab_paths(item), self, info=info)
        dlg.request.connect(lambda op, val, k=key, d=dlg:
                            self.change("letter", k, {"letter": val, "swap": getattr(d, "swap_pending", False)})
                            if op == "letter" else self.change("paths", k, {"op": op, "path": val}))
        self.param_dialog = dlg
        dlg.open()

    def _roomed(self, key, room):
        self.busy.pop(key, None)
        self.statusBar().clearMessage()
        item = self.lay.item(key) if self.lay else None
        if item is None:
            return
        if "error" in room:
            self.message("Shrink", "Could not query the volume: %s" % room["error"], True)
            return
        dlg = dialogs.ShrinkDialog(self.look, item, room, self)
        dlg.accepted.connect(lambda k=key, d=dlg: self.change("shrink", k, d.values()))
        self.param_dialog = dlg
        dlg.open()

    def _thread(self, fn):
        th = threading.Thread(target=fn, daemon=True)
        WORKERS[:] = [w for w in WORKERS if w.is_alive()] + [th]
        th.start()
        return th

    def start_plan(self, action, key, params):
        """The plan is made in a worker on a FRESH reading (sizes of kept folders, open files)."""
        self.busy[key] = "planning"
        self.statusBar().showMessage("Checking %s..." % key)
        relay, src, client = self._relay, disks.Source(), self.client

        def work():
            plan, err = None, ""
            try:
                lay = disks.Layout(src, read_smart=False)
                plan = actions.make_plan(lay, action, key, params, client=client)
            except actions.Refused as e:
                err = str(e)
            except Exception as e:                        # noqa: BLE001 - shown to the user
                err = "Could not read the disks: %s" % e
            try:
                relay.planned.emit(plan, action, key, err)
            except RuntimeError:
                pass
        self._thread(work)
        return True

    def _planned(self, plan, action, key, err):
        self.busy.pop(key, None)
        self.statusBar().clearMessage()
        if plan is None:
            item = self.lay.item(key) if self.lay else None
            actions.log_change("refused", action, item.name if item is not None and item.kind != "gap" else key,
                               "-", detail=err)
            self.message(actions.TITLES.get(action, TITLE), err, True)
            return
        self.plans.append(plan)
        if plan.action == "letter":
            import letters
            why = letters.gate()
        else:
            why = udisks.gate(self.client)
        if why:                                  # an automation session: show the dry run, never the real question
            actions.log_plan("refused", plan, why)
            box = QMessageBox(QMessageBox.Icon.Information, plan.title, why,
                              QMessageBox.StandardButton.Ok, self)
            box.setDetailedText(actions.plan_text(plan))
            box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            self.messages.append(why)
            self.confirms.append(("gate", box))
            box.open()
            return
        if plan.tier == "B":
            dlg = dialogs.ConfirmB(self.look, plan, self)
            self.confirms.append(("B", dlg))
            dlg.accepted.connect(lambda p=plan: self.execute(p))
            dlg.rejected.connect(lambda p=plan: actions.log_plan("cancelled", p))
            dlg.open()
            return
        steps = []
        if plan.question and paths.test_env("NFUA_DISKMGMT_CONFIRM", "1") != "0":
            steps.append(lambda: dialogs.question_c(self, plan))
        if plan.unmounts and plan.action not in ("unmount",) and paths.test_env("NFUA_DISKMGMT_CONFIRM", "1") != "0":
            steps.append(lambda: dialogs.in_use_box(self, plan))
        self._ask_chain(plan, steps)

    def _ask_chain(self, plan, steps):
        if not steps:
            self.execute(plan)
            return
        box = steps[0]()
        self.confirms.append(("C", box))
        self.confirm_box = box

        def done(r):
            if r == QMessageBox.StandardButton.Yes:
                self._ask_chain(plan, steps[1:])
            else:
                actions.log_plan("cancelled", plan)
        box.finished.connect(done)
        box.open()

    def execute(self, plan):
        key = plan.target
        self.busy[key] = plan.action
        self.running[key] = plan
        self.statusBar().showMessage("%s %s..." % (actions.VERBS.get(plan.action, plan.title), plan.item.name or key))
        relay, src, client = self._relay, disks.Source(), self.client

        def work():
            try:
                ok, msg = actions.execute(plan, client, src)
            except Exception as e:                        # noqa: BLE001 - shown to the user
                ok, msg = False, "Failed: %s" % e
            try:
                relay.acted.emit(plan.action, key, ok, msg)
            except RuntimeError:
                pass
        self._thread(work)
        return True

    def start_action(self, action, vid):          # Mount / Unmount without a question (tests)
        return self.change(action, vid)

    def _acted(self, action, vid, ok, msg):
        self.busy.pop(vid, None)
        plan = self.running.pop(vid, None)
        self.last_action = {"action": action, "volume": vid, "ok": ok, "message": msg}
        self.statusBar().showMessage(msg if ok else "", 6000)
        if not ok:
            self.message("%s failed" % actions.TITLES.get(action, action), msg, True)
        elif action == "mount" and plan is not None and plan.notice:
            self.notice_box(plan)
        self.rescan(force=True)

    def notice_box(self, plan):
        """The other OS did not shut down: the volume is open read-only (and how to turn Fast Startup
        off), or it needs a check (Check and Repair...)."""
        key = plan.target
        box = dialogs.ntfs_notice(self, plan, repair=None if plan.read_only else
                                  (lambda k=key: self.change("repair", k)))
        self.notices.append(plan.notice)
        self.messages.append(plan.notice)
        self.confirms.append(("ntfs", box))
        self.last_box = box
        box.open()
        return box

    # ---------------------------------------------------------------- the NTFS driver
    def ntfs_driver(self):
        info = ntfs.driver_info()
        info["gate"] = ntfs.driver_gate() or ""
        dlg = dialogs.NtfsDriverDialog(self.look, info, self)
        dlg.accepted.connect(lambda d=dlg: self.set_ntfs_driver(d.values()))
        self.param_dialog = dlg
        dlg.open()
        return dlg

    def set_ntfs_driver(self, vals):
        relay = self._relay
        self.statusBar().showMessage("Saving the NTFS driver...")

        def work():
            try:
                ok, msg = ntfs.set_driver(vals["driver"], vals["base"])
            except Exception as e:                        # noqa: BLE001 - shown to the user
                ok, msg = False, "Failed: %s" % e
            actions.log_change("done" if ok else "failed", "ntfs-driver", vals["driver"], "-", detail=msg)
            try:
                relay.driver.emit(ok, msg)
            except RuntimeError:
                pass
        self._thread(work)
        return True

    def _driver_set(self, ok, msg):
        self.statusBar().clearMessage()
        self.last_driver = {"ok": ok, "message": msg}
        self.message("NTFS Driver", msg, not ok)

    # ---------------------------------------------------------------- startup auto-mount (M-19)
    def toggle_automount(self, vid, enabled, dlg=None):
        v = self.lay.item(vid) if self.lay else None
        if v is None or v.kind != "volume":
            return False
        if vid in self.busy:
            why = "Already working on %s." % (v.name or vid)
            if dlg is not None:
                dlg.set_automount_result(False, why, getattr(dlg, "automount_info", None))
            self.message("Mount Automatically at Startup", why, True)
            return False
        local_st = (getattr(dlg, "automount_info", None)
                    or automount.status(v, allow_helper=False))
        why_elig = actions.available(self.lay, v, "automount", self.client)
        if why_elig:
            actions.log_change("refused", "automount", v.name, actions.tier_of(v, "automount"), detail=why_elig)
            if dlg is not None:
                dlg.set_automount_result(False, why_elig, local_st)
            self.message("Mount Automatically at Startup", why_elig, True)
            return False
        gate_why = automount.gate()
        if gate_why:
            try:
                plan = actions.make_plan(self.lay, "automount", vid,
                                         {"enabled": bool(enabled), "status": local_st})
            except actions.Refused as e:
                why = str(e)
                actions.log_change("refused", "automount", v.name, actions.tier_of(v, "automount"), detail=why)
                if dlg is not None:
                    dlg.set_automount_result(False, why, local_st)
                self.message("Mount Automatically at Startup", why, True)
                return False
            self.plans.append(plan)
            actions.log_plan("refused", plan, gate_why)
            if dlg is not None:
                dlg.set_automount_result(False, gate_why, local_st)
            box = QMessageBox(QMessageBox.Icon.Information, plan.title, gate_why,
                              QMessageBox.StandardButton.Ok, self)
            box.setDetailedText(actions.plan_text(plan))
            box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            self.messages.append(gate_why)
            self.confirms.append(("gate", box))
            box.open()
            return False
        relay = self._relay
        self.busy[vid] = "automount"
        self.statusBar().showMessage("Updating startup mount for %s..." % v.name)
        src = disks.Source()

        def work():
            plan = None
            try:
                lay = disks.Layout(src, read_smart=False, read_ntfs=False)
                plan = actions.make_plan(lay, "automount", vid, {"enabled": bool(enabled)}, inspect=False)
                ok, msg = actions.execute(plan, self.client, src)
            except actions.Refused as e:
                ok, msg = False, str(e)
                actions.log_change("refused", "automount", v.name, actions.tier_of(v, "automount"), detail=msg)
            except Exception as e:                        # noqa: BLE001 - shown to the user
                ok, msg = False, "Failed: %s" % e
                if plan is not None:
                    actions.log_plan("failed", plan, msg)
            st = automount.status(v)
            try:
                relay.automounted.emit(vid, ok, msg, st)
            except RuntimeError:
                pass

        self._thread(work)
        return True

    def _automounted(self, vid, ok, msg, st):
        self.busy.pop(vid, None)
        self.statusBar().showMessage(msg if ok else "", 6000)
        self.last_automount = {"volume": vid, "ok": ok, "message": msg, "status": st}
        dlg = self.dialogs.get(vid)
        if dlg is not None and hasattr(dlg, "set_automount_result"):
            try:
                dlg.set_automount_result(ok, msg, st)
            except RuntimeError:
                pass
        if not ok:
            self.message("Mount Automatically at Startup", msg, True)
        self.rescan(force=True)

    def message(self, title, text, warn=False):
        self.messages.append(text)
        box = QMessageBox(QMessageBox.Icon.Warning if warn else QMessageBox.Icon.Information,
                          title, text, QMessageBox.StandardButton.Ok, self)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.last_box = box
        box.open()
        return box

    def about(self):
        c = self.lay.counts() if self.lay else {}
        dlg = about.AboutDialog(
            self,
            title="Disk Management",
            summary="Manages disks, partitions, and volumes (%s disks, %s volumes) using lsblk and udisks."
            % (fmt.num(c.get("disks", 0), 0), fmt.num(c.get("volumes", 0), 0)),
            features=(
                "Top and bottom panes switchable between Volume List, Disk List, and Graphical View",
                "Format, create, delete, shrink, or extend partitions, labels, drive letters, mount, and repair",
                "Tiered safety confirmations with dry-run plans via udisks and polkit; running system disks stay protected",
                "USB image writing and live block-device hot-plug monitoring",
            ),
            shortcuts=(
                ("F5", "Refresh disks and volumes"),
                ("Alt+Enter", "Open properties for selection"),
                ("Enter", "Open properties for selection"),
                ("Arrow keys", "Navigate items in Graphical View"),
                ("Home / End", "Jump to first or last item in disk row"),
                ("Shift+F10 / Menu", "Open context menu"),
            ),
            icon=icons.app_icon(),
            extra="Changes are logged in ~/.config/nfua/diskmgmt/changes.log.",
            scale=self.look.s,
        )
        dlg.show()
        self.about_box = dlg
        return dlg

    # ---------------------------------------------------------------- watching
    def start_watch(self):
        cmd = paths.test_env("NFUA_DISKMGMT_MONITOR", "")
        argv = shlex.split(cmd) if cmd else ["udevadm", "monitor", "--udev", "--subsystem-match=block"]
        if argv and argv[0] not in ("off", "none"):
            p = QProcess(self)
            p.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
            p.readyReadStandardOutput.connect(self.monitor_output)
            p.start(argv[0], argv[1:])
            self.monitor = p
        path = paths.test_env("NFUA_DISKMGMT_MOUNTINFO", "") or "/proc/self/mountinfo"
        if path not in ("off", "none"):
            try:
                self.mount_fd = os.open(path, os.O_RDONLY)
                n = QSocketNotifier(self.mount_fd, QSocketNotifier.Type.Exception, self)
                n.activated.connect(self.mounts_changed)
                self.mount_watch = n
            except OSError:
                self.mount_watch = None

    def mounts_changed(self, *_a):
        try:                                       # re-arm: read to the end
            if self.mount_fd is None:
                raise OSError("no mount table open")
            os.lseek(self.mount_fd, 0, os.SEEK_SET)
            while os.read(self.mount_fd, 65536):
                pass
        except OSError:
            pass
        self.mount_events += 1
        self.debounce.start()

    def monitor_output(self):
        data = bytes(self.monitor.readAllStandardOutput()).decode("utf-8", "replace")
        hit = False
        for line in data.splitlines():
            parts = line.split()
            if len(parts) >= 3 and parts[2] in ("add", "remove", "change", "move"):
                hit = True
                self.monitor_events += 1
        if hit:
            self.debounce.start()

    def stop_watch(self):
        if self.monitor is not None:
            self.monitor.kill()
            self.monitor.waitForFinished(1000)
            self.monitor = None
        if self.mount_watch is not None:
            self.mount_watch.setEnabled(False)
            self.mount_watch = None
            try:
                os.close(self.mount_fd)
            except OSError:
                pass

    # ---------------------------------------------------------------- end
    def save_state(self):
        if getattr(self, "_embed", None) is not None:
            return                             # embedded in Computer Management: its place is the host's
        self.remember_split()
        now = dict(self.state())
        g = qws.save(self, self.track)
        if g:
            now["geometry"] = g
        try:
            self.since = config.save_changes(state_file(), now, self.since, replace_broken=True)
        except OSError:
            pass

    def closeEvent(self, ev):
        self.save_state()
        self.stop_watch()
        fmt.off_change(self.region_changed)
        for dlg in list(self.dialogs.values()):
            try:
                dlg.close()
            except RuntimeError:
                pass
        super().closeEvent(ev)

    def status(self):
        st = {"visible": self.isVisible(), "top": self.top, "bottom": self.bottom,
              "scans": self.scans, "selected": self.sel,
              "watching": {"udev": self.monitor is not None and self.monitor.state() == QProcess.ProcessState.Running,
                           "mounts": self.mount_watch is not None},
              "busy": dict(self.busy), "last_action": getattr(self, "last_action", None),
              "open_properties": sorted(self.dialogs)}
        st.update(theme.status_fields("apps", has_light=True))
        if self.lay:
            st.update(self.lay.counts())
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
        accesskeys.install(app)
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
            win.restyle()

    app._diskmgmt_follow = qmode.follow(app, restyle, which="apps", colours=looks.table)
    app.setWindowIcon(icons.app_icon())
    win = holder["win"] = DiskManagement(look)
    return app, win


def format_only(target):
    """`--format X`: only the Format dialog of volume X (the Explorer's right-click Format...), then
    the usual question, the password prompt and the change; no main window. Exit 0 when formatted."""
    app, win = build()
    win.load_now()
    item = win.lay.find(target) if win.lay else None
    action, item = actions.format_target(item)   # a written / removable stick: the whole drive
    if item is not None and item.kind == "disk" and action == "format":
        vols = [v for v in item.volumes]
        item = vols[0] if len(vols) == 1 else None
    if item is None or (action == "format" and item.kind != "volume"):
        print("nfua-diskmgmt: %s is not a volume" % target, file=sys.stderr)
        return leave.leave(1, threads=[])
    why = actions.available(win.lay, item, action, win.client)
    if why:                                  # refused (tier A ...): one line, no window at all
        actions.log_change("refused", action, item.name, actions.tier_of(item, action), detail=why)
        print("nfua-diskmgmt: cannot format %s: %s" % (item.name, why), file=sys.stderr)
        return leave.leave(1, threads=[])
    win.setWindowTitle(TITLE)
    win.change(action, item.id)
    seen = {"open": 0.0}

    def check():
        import time as _t
        shown = [w for w in app.topLevelWidgets() if w.isVisible() and w is not win]
        if shown or win.busy or win.running:
            seen["open"] = _t.monotonic()
            return
        if _t.monotonic() - seen["open"] > 0.4:
            app.quit()
    timer = QTimer()
    timer.timeout.connect(check)
    import time as _t
    seen["open"] = _t.monotonic()
    timer.start(150)
    app.exec()
    timer.stop()
    la = getattr(win, "last_action", None) or {}
    done = bool(la.get("ok") and la.get("action") in ("format", "wipe"))
    if not done:                             # the Explorer shows this one line
        msg = (la.get("message") or "").strip() if la else ""
        line = " ".join(msg.splitlines()[:2]) if msg else "Cancelled: nothing was changed."
        print("nfua-diskmgmt: %s" % line, file=sys.stderr)
    return leave.leave(0 if done else 1, threads=[w for w in WORKERS if w.is_alive()])


def select_line(win, arg):
    if not win.lay:
        return "ERR no reading yet"
    it = win.lay.find(arg)
    if it is None:
        return "ERR no disk or volume matches %r" % arg
    win.select(it.id)
    win.open_properties(it.id)
    return "OK " + it.name


def main(target=None, embed=None):
    lock = instance.lock(APP) if embed is None else "embedded"
    if lock is None:
        line = "PROPERTIES\t" + target if target else "SHOW"
        return 0 if instance.hand_over(SOCK, line, wait=8) else 1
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
        if line.startswith("PROPERTIES\t"):
            if win.isMinimized():
                win.showNormal()
            widgets.raise_window(win)
            return select_line(win, line[11:])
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
            qembed.attach(win, embed, command=command, toolbar=win.toolbar)
        except Exception as embed_error:    # no traceback: Qt's teardown could segfault after one
            print("nfua-diskmgmt: cannot embed: %s" % embed_error, file=sys.stderr)
            return leave.leave(1, threads=[w for w in WORKERS if w.is_alive()])
    win.view_widgets[win.top].setFocus()
    win.start_watch()
    if target:
        QTimer.singleShot(0, lambda: select_line(win, target))
    app.exec()
    win.stop_watch()
    if server is not None:
        server.close()
    return leave.leave(0, threads=[w for w in WORKERS if w.is_alive()])
