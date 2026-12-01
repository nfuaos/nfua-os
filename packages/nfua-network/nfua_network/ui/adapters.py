"""Network Connections: one tile per adapter, with Disable / Enable, Connect / Disconnect, Status, Diagnose,
Rename and Properties (toolbar and right-click)."""
from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtGui import QAction, QActionGroup, QColor, QGuiApplication, QPainter
from PyQt6.QtWidgets import (QAbstractItemView, QListWidget, QListWidgetItem, QMainWindow, QMenu, QStackedWidget,
                             QStyle, QStyledItemDelegate, QToolBar, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import ADAPTERS_NAME, actions, appicon, model
from .. import consts as K
from . import dialogs, look
from .widgets import Banner

ROLE_IFACE = Qt.ItemDataRole.UserRole
ROLE_LINES = Qt.ItemDataRole.UserRole + 1
ROLE_SLOT = Qt.ItemDataRole.UserRole + 2


class TileDelegate(QStyledItemDelegate):
    """Icon on the left, then the name, the state and the adapter description (three lines)."""

    def sizeHint(self, option, index):
        return QSize(270, 58)

    def paint(self, p, option, index):
        p.save()
        r = option.rect
        sel = option.state & QStyle.StateFlag.State_Selected
        if sel:
            p.fillRect(r, QColor(look.C["tile_sel"]))
            p.setPen(QColor(look.C["tile_sel_line"]))
            p.drawRect(r.adjusted(0, 0, -1, -1))
        elif option.state & QStyle.StateFlag.State_MouseOver:
            p.fillRect(r, QColor(look.C["hover_list"]))
        slot = index.data(ROLE_SLOT)
        if slot:
            pm = look.pixmap(slot, 48, "text")
            p.drawPixmap(r.left() + 4, r.top() + (r.height() - 48) // 2, pm)
        lines = index.data(ROLE_LINES) or ["", "", ""]
        x = r.left() + 58
        fm = option.fontMetrics
        lh = fm.height()
        y = r.top() + (r.height() - 3 * lh) // 2
        p.setPen(QColor(look.C["text"]))
        p.drawText(QRect(x, y, r.right() - x - 4, lh), int(Qt.AlignmentFlag.AlignVCenter),
                   fm.elidedText(index.data(Qt.ItemDataRole.DisplayRole) or "", Qt.TextElideMode.ElideRight, r.right() - x - 4))
        p.setPen(QColor(look.C["text_dim"]))
        for i, t in enumerate(lines[1:3]):
            p.drawText(QRect(x, y + lh * (i + 1), r.right() - x - 4, lh), int(Qt.AlignmentFlag.AlignVCenter),
                       fm.elidedText(t, Qt.TextElideMode.ElideRight, r.right() - x - 4))
        p.restore()


class AdaptersWindow(QMainWindow):
    def __init__(self, shell):
        QMainWindow.__init__(self)
        self.shell, self.ctl = shell, shell.ctl
        self.setWindowTitle(ADAPTERS_NAME)
        self.setObjectName("nfuaNetworkAdapters")
        self.setWindowIcon(appicon.icon())
        self.tb = QToolBar("Actions")
        self.tb.setMovable(False)
        self.tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.addToolBar(self.tb)
        self.a_disable = QAction(look.icon("network.tool-disable", "text"), "Disable this network device", self)
        self.a_diag = QAction(look.icon("network.tool-diagnose", "text"), "Diagnose this connection", self)
        self.a_rename = QAction(look.icon("network.tool-rename", "text"), "Rename this connection", self)
        self.a_status = QAction(look.icon("network.tool-status", "text"), "View status of this connection", self)
        self.a_props = QAction(look.icon("network.tool-properties", "text"), "Change settings of this connection", self)
        self.a_connect = QAction("Connect / Disconnect", self)
        for a in (self.a_disable, self.a_diag, self.a_rename, self.a_status, self.a_props):
            self.tb.addAction(a)
        self.a_disable.triggered.connect(self.toggle_enabled)
        self.a_diag.triggered.connect(lambda: self.shell.open_diagnose(self.current()))
        self.a_rename.triggered.connect(self.start_rename)
        # F2 goes through Rename (its checks, the remembered old name): the tiles' own F2 editor used to open
        # without it, so the new name was thrown away (and the read-only gate skipped); Details view too
        self.a_rename.setShortcut("F2")
        self.a_rename.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.a_status.triggered.connect(lambda: self.current() and self.shell.open_status(self.current()["iface"]))
        self.a_props.triggered.connect(self.open_props)
        self.a_connect.triggered.connect(self.toggle_connect)
        view = self.menuBar().addMenu("&View")
        grp = QActionGroup(self)
        self.v_tiles = view.addAction("&Tiles")
        self.v_details = view.addAction("&Details")
        for a in (self.v_tiles, self.v_details):
            a.setCheckable(True)
            grp.addAction(a)
        view.addSeparator()
        self.v_hidden = view.addAction("Show &hidden adapters")
        self.v_hidden.setCheckable(True)
        self.v_refresh = view.addAction("&Refresh")
        self.v_refresh.setShortcut("F5")
        self.v_refresh.triggered.connect(self.ctl.refresh)
        self.v_tiles.triggered.connect(lambda: self.set_view("tiles"))
        self.v_details.triggered.connect(lambda: self.set_view("details"))
        self.v_hidden.toggled.connect(lambda _v: self.refresh())
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        self.banner = Banner()
        bl.addWidget(self.banner)
        self.stack = QStackedWidget()
        self.tiles = QListWidget()
        self.tiles.setObjectName("tiles")
        self.tiles.setViewMode(QListWidget.ViewMode.IconMode)
        self.tiles.setFlow(QListWidget.Flow.LeftToRight)
        self.tiles.setWrapping(True)
        self.tiles.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.tiles.setMovement(QListWidget.Movement.Static)
        self.tiles.setGridSize(QSize(280, 64))
        self.tiles.setSpacing(4)
        self.tiles.setMouseTracking(True)
        self.tiles.setItemDelegate(TileDelegate(self.tiles))
        self.tiles.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)     # only start_rename() edits
        self.details = QTreeWidget()
        self.details.setObjectName("details")
        self.details.setHeaderLabels(["Name", "Status", "Device name", "Connectivity", "Kind"])
        self.details.setRootIsDecorated(False)
        self.details.setColumnWidth(0, 200)
        self.details.setColumnWidth(1, 170)
        self.details.setColumnWidth(2, 220)
        self.details.setColumnWidth(3, 130)
        self.stack.addWidget(self.tiles)
        self.stack.addWidget(self.details)
        bl.addWidget(self.stack, 1)
        self.setCentralWidget(body)
        for w in (self.tiles, self.details):
            w.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            w.customContextMenuRequested.connect(self.menu)
        self.tiles.itemSelectionChanged.connect(self._sel)
        self.details.itemSelectionChanged.connect(self._sel)
        self.tiles.itemDoubleClicked.connect(lambda _i: self._double())
        self.details.itemDoubleClicked.connect(lambda _i, _c: self._double())
        self.tiles.itemChanged.connect(self._renamed)
        self.tiles.itemDelegate().closeEditor.connect(self._editor_closed)
        self._renaming = None
        self.resize(820, 420)
        self.ctl.changed.connect(self.refresh)
        self.set_view(shell.setting("adapters_view", "tiles"), save=False)
        self.v_hidden.setChecked(bool(shell.setting("show_hidden_adapters", False)))
        self.refresh()

    def set_view(self, which, save=True):
        self.stack.setCurrentIndex(1 if which == "details" else 0)
        (self.v_details if which == "details" else self.v_tiles).setChecked(True)
        if save:
            self.shell.set_setting("adapters_view", which)
        self._sel()

    def view(self):
        return "details" if self.stack.currentIndex() == 1 else "tiles"

    def devices(self):
        return model.visible_devices(self.ctl.snap, show_hidden=self.v_hidden.isChecked())

    def current(self):
        if self.view() == "tiles":
            it = self.tiles.currentItem() if self.tiles.selectedItems() else None
            key = it.data(ROLE_IFACE) if it else None
        else:
            it = self.details.currentItem() if self.details.selectedItems() else None
            key = it.data(0, ROLE_IFACE) if it else None
        return self.ctl.device(key)

    def select(self, iface):
        for i in range(self.tiles.count()):
            if self.tiles.item(i).data(ROLE_IFACE) == iface:
                self.tiles.setCurrentRow(i)
        for i in range(self.details.topLevelItemCount()):
            if self.details.topLevelItem(i).data(0, ROLE_IFACE) == iface:
                self.details.setCurrentItem(self.details.topLevelItem(i))

    def refresh(self):
        s = self.ctl.snap
        if getattr(self, "_gen", None) != look.GENERATION[0]:
            self._gen = look.GENERATION[0]
            for a, slot in ((self.a_disable, "network.tool-disable"), (self.a_diag, "network.tool-diagnose"),
                            (self.a_rename, "network.tool-rename"), (self.a_status, "network.tool-status"),
                            (self.a_props, "network.tool-properties")):
                a.setIcon(look.icon(slot, "text"))
        if not s["running"]:
            self.banner.set("NetworkManager is not running: the adapters cannot be shown.")
        else:
            self.banner.set(self.ctl.gate or "")
        cur = self.current()
        cur_if = cur["iface"] if cur else None
        devs = self.devices()
        self.tiles.blockSignals(True)
        if self._renaming is None:
            self.tiles.clear()
            for d in devs:
                it = QListWidgetItem(self.tile_name(d))
                it.setData(ROLE_IFACE, d["iface"])
                it.setData(ROLE_LINES, [self.tile_name(d), model.device_state_text(d) if d["state"] != K.ACTIVATED else
                                        self.connected_line(d), d.get("description") or d["iface"]])
                it.setData(ROLE_SLOT, look.adapter_slot(d))
                it.setSizeHint(QSize(270, 58))
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
                it.setToolTip("%s (%s)" % (d["iface"], model.kind_word(d["kind"])))
                self.tiles.addItem(it)
        self.tiles.blockSignals(False)
        self.details.blockSignals(True)
        self.details.clear()
        for d in devs:
            it = QTreeWidgetItem([self.tile_name(d), model.device_state_text(d), d.get("description") or d["iface"],
                                  model.ip_connectivity_text(d, 4) if d["state"] == K.ACTIVATED else "",
                                  model.kind_word(d["kind"])])
            it.setIcon(0, look.icon(look.adapter_slot(d), "text", sizes=[16]))
            it.setData(0, ROLE_IFACE, d["iface"])
            self.details.addTopLevelItem(it)
        self.details.blockSignals(False)
        if cur_if:
            self.select(cur_if)
        self._sel()

    def tile_name(self, d):
        if d.get("connection_id"):
            return d["connection_id"]
        if d["kind"] == "wifi":
            return "Wi-Fi"
        path = model.profile_for_device(self.ctl.snap, d)
        p = model.find_profile(self.ctl.snap, path) if path else None
        return p["id"] if p else d["iface"]

    def connected_line(self, d):
        if d["kind"] == "wifi":
            return d.get("connection_id") or "Connected"
        return {K.CONN_FULL: "Network", K.CONN_LIMITED: "No Internet access"}.get(d.get("ip4_connectivity"), "Connected")

    def profile_path(self, d):
        return model.profile_for_device(self.ctl.snap, d)

    def _sel(self):
        d = self.current()
        ro = self.ctl.gate is not None
        has = d is not None
        self.a_disable.setText("Enable this network device" if has and d.get("disabled") else "Disable this network device")
        self.a_disable.setEnabled(has and not ro and d["managed"])
        self.a_diag.setEnabled(has)
        self.a_rename.setEnabled(has and not ro and self.profile_path(d) is not None)
        self.a_status.setEnabled(has)
        self.a_props.setEnabled(has and self.profile_path(d) is not None)
        if has:
            act = d["state"] >= K.PREPARE and d["state"] <= K.ACTIVATED
            self.a_connect.setText("Dis&connect" if act else "&Connect")
            self.a_connect.setEnabled(not ro and (act or (d["state"] == K.DISCONNECTED and not d.get("disabled")
                                                         and self.profile_path(d) is not None)))

    def menu(self, pos):
        d = self.current()
        if d is None:
            return
        m = QMenu(self)
        m.addAction(self.a_disable)
        if d["kind"] in ("wifi", "modem", "bluetooth", "tun", "wireguard", "bridge", "bond", "vlan") or d["state"] == K.ACTIVATED:
            m.addAction(self.a_connect)
        m.addAction("Stat&us", lambda: self.shell.open_status(d["iface"]))
        ip = model.device_ip(d)
        if ip:
            m.addAction("Copy local &IP (%s)" % ip,
                        lambda text=ip: QGuiApplication.clipboard().setText(text))
        m.addAction("Dia&gnose", lambda: self.shell.open_diagnose(d))
        m.addSeparator()
        r = m.addAction("Rena&me", self.start_rename)
        r.setEnabled(self.a_rename.isEnabled())
        m.addSeparator()
        pr = m.addAction("P&roperties", self.open_props)
        pr.setEnabled(self.a_props.isEnabled())
        w = self.tiles if self.view() == "tiles" else self.details
        m.popup(w.viewport().mapToGlobal(pos))
        self._menu = m

    def _double(self):
        d = self.current()
        if d is None:
            return
        if d.get("disabled"):
            self.toggle_enabled()
        else:
            self.shell.open_status(d["iface"])

    def open_props(self):
        p = self.profile_path(self.current())
        if p:
            self.shell.open_properties(p)

    def toggle_enabled(self):
        d = self.current()
        if d is None:
            return
        if d.get("disabled"):
            self.ctl.run(actions.enable_device, self.ctl.client, self.ctl.snap, d["path"],
                         done=lambda r, e: e and dialogs.error(self, "Enable", e))
            return
        tier, why = actions.disable_tier(d)

        def go(ok):
            if ok:
                self.ctl.apply_change(self, "Disable", actions.disable_device, self.ctl.client, self.ctl.snap, d["path"],
                                      self.ctl.keep_seconds)
        dialogs.confirm(self, tier, "Disable %s?" % self.tile_name(d), why, "Disable", then=go)

    def toggle_connect(self):
        d = self.current()
        if d is None:
            return
        if d["state"] >= K.PREPARE and d["state"] <= K.ACTIVATED:
            tier, why = actions.disable_tier(d)
            dialogs.confirm(self, tier, "Disconnect %s?" % self.tile_name(d), why, "Disconnect",
                            then=lambda ok: ok and self.ctl.run(actions.disconnect, self.ctl.client, self.ctl.snap, d["path"],
                                                                done=lambda r, e: e and dialogs.error(self, "Disconnect", e)))
        else:
            self.ctl.run(actions.connect, self.ctl.client, self.profile_path(d) or K.NO_PATH, d["path"],
                         done=lambda r, e: e and dialogs.error(self, "Connect", e))

    def start_rename(self):
        d = self.current()
        if d is None or self.profile_path(d) is None or self.ctl.gate:
            return
        if self.view() != "tiles":
            self.set_view("tiles", save=False)     # renaming from Details is no change of the saved view
        self.select(d["iface"])
        it = self.tiles.currentItem()
        if it is None:
            return
        self._renaming = (d["iface"], self.profile_path(d), it.text())
        self.tiles.editItem(it)

    def _editor_closed(self, *_a):
        if self._renaming is not None:          # Esc: nothing was committed
            self._renaming = None
            self.refresh()

    def _renamed(self, it):
        if self._renaming is None:
            return
        iface, path, old = self._renaming
        self._renaming = None
        new = it.text().strip()
        if not new or new == old:
            self.refresh()
            return
        self.ctl.run(actions.rename, self.ctl.client, path, new, done=lambda r, e: e and dialogs.error(self, "Rename", e))
