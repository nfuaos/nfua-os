"""The Status dialog of an adapter, its Details list, the Diagnose window and the text overview."""
import ipaddress
import threading
import time

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import (QDialog, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                             QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from nfua_common import fmt

from .. import actions, diagnose, linkinfo, model
from .. import consts as K
from . import dialogs, look
from .widgets import label


def _lease_time(dhcp, key):
    v = dhcp.get(key)
    try:
        return fmt.datetime(int(v))
    except (TypeError, ValueError):
        return ""


def detail_rows(d):
    """(property, value) rows of the Details dialog."""
    rows = []
    rows.append(("Connection-specific DNS suffix", ", ".join(d["ip4"]["domains"] + d["ip4"]["searches"]) or
                 d.get("dhcp4", {}).get("domain_name", "")))
    rows.append(("Description", d.get("description") or model.kind_word(d["kind"])))
    rows.append(("Physical address", (d.get("hw") or "").replace(":", "-")))
    rows.append(("DHCP enabled", "Yes" if d.get("dhcp4") else "No"))
    for a, p in d["ip4"]["addresses"]:
        rows.append(("IPv4 address", a))
        rows.append(("IPv4 subnet mask", model.prefix_to_mask(p)))
    if d.get("dhcp4"):
        lease = d["dhcp4"]
        try:
            exp = int(lease.get("expiry", 0))
            got = exp - int(lease.get("dhcp_lease_time", 0))
            rows.append(("Lease obtained", fmt.datetime(got)))
            rows.append(("Lease expires", fmt.datetime(exp)))
        except (TypeError, ValueError):
            pass
    rows.append(("IPv4 default gateway", d["ip4"]["gateway"]))
    if d.get("dhcp4", {}).get("dhcp_server_identifier"):
        rows.append(("IPv4 DHCP server", d["dhcp4"]["dhcp_server_identifier"]))
    for i, s in enumerate(d["ip4"]["dns"]):
        rows.append(("IPv4 DNS server" if i == 0 else "", s))
    for a, p in d["ip6"]["addresses"]:
        ll = ipaddress.ip_address(a).is_link_local
        rows.append(("Link-local IPv6 address" if ll else "IPv6 address", "%s/%d" % (a, p)))
    rows.append(("IPv6 default gateway", d["ip6"]["gateway"]))
    for i, s in enumerate(d["ip6"]["dns"]):
        rows.append(("IPv6 DNS server" if i == 0 else "", s))
    rows.append(("Interface", d["iface"]))
    rows.append(("Driver", d.get("driver") or ""))
    rows.append(("MTU", str(d.get("mtu") or "")))
    return rows


class DetailsDialog(QDialog):
    def __init__(self, shell, iface, parent=None):
        QDialog.__init__(self, parent)
        self.shell, self.ctl, self.iface = shell, shell.ctl, iface
        self.setWindowTitle("Network Connection Details")
        lay = QVBoxLayout(self)
        lay.addWidget(label("Network Connection Details:", None))
        self.tree = QTreeWidget()
        self.tree.setObjectName("props")
        self.tree.setHeaderLabels(["Property", "Value"])
        self.tree.setRootIsDecorated(False)
        self.tree.setColumnWidth(0, 210)
        self.tree.setMinimumSize(460, 330)
        lay.addWidget(self.tree, 1)
        row = QHBoxLayout()
        copy = QPushButton("&Copy")
        copy.clicked.connect(self.copy)
        close = QPushButton("&Close")
        close.clicked.connect(self.accept)
        close.setDefault(True)
        row.addWidget(copy)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        self.ctl.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        d = self.ctl.device(self.iface)
        self.tree.clear()
        if d is None:
            self.tree.addTopLevelItem(QTreeWidgetItem(["The adapter is gone", ""]))
            return
        for k, v in detail_rows(d):
            self.tree.addTopLevelItem(QTreeWidgetItem([k, v]))

    def text(self):
        out = []
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            out.append("%s\t%s" % (it.text(0), it.text(1)))
        return "\n".join(out)

    def copy(self):
        QGuiApplication.clipboard().setText(self.text())


class StatusDialog(QDialog):
    """<adapter> Status: connectivity, media state, duration, speed; bytes and packets sent / received."""

    def __init__(self, shell, iface, parent=None):
        QDialog.__init__(self, parent)
        self.shell, self.ctl, self.iface = shell, shell.ctl, iface
        tabs = QTabWidget()
        gen = QWidget()
        gl = QVBoxLayout(gen)
        box = QGroupBox("Connection")
        g = QGridLayout(box)
        self.vals = {}
        keys = ["IPv4 Connectivity:", "IPv6 Connectivity:", "Media State:", "SSID:", "Signal Quality:", "Duration:", "Speed:"]
        for i, k in enumerate(keys):
            lab = QLabel(k)
            val = QLabel()
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            g.addWidget(lab, i, 0)
            g.addWidget(val, i, 1)
            self.vals[k] = (lab, val)
        self.details_b = QPushButton("D&etails…")
        self.details_b.clicked.connect(lambda: self.shell.open_details(self.iface, self))
        g.addWidget(self.details_b, len(keys), 0)
        gl.addWidget(box)
        act = QGroupBox("Activity")
        a = QGridLayout(act)
        a.addWidget(QLabel(""), 0, 0)
        a.addWidget(QLabel("Sent"), 0, 1, Qt.AlignmentFlag.AlignRight)
        a.addWidget(QLabel("Received"), 0, 2, Qt.AlignmentFlag.AlignRight)
        a.addWidget(QLabel("Bytes:"), 1, 0)
        a.addWidget(QLabel("Packets:"), 2, 0)
        self.tx_b, self.rx_b, self.tx_p, self.rx_p = QLabel(), QLabel(), QLabel(), QLabel()
        a.addWidget(self.tx_b, 1, 1, Qt.AlignmentFlag.AlignRight)
        a.addWidget(self.rx_b, 1, 2, Qt.AlignmentFlag.AlignRight)
        a.addWidget(self.tx_p, 2, 1, Qt.AlignmentFlag.AlignRight)
        a.addWidget(self.rx_p, 2, 2, Qt.AlignmentFlag.AlignRight)
        gl.addWidget(act)
        row = QHBoxLayout()
        self.props_b = QPushButton("&Properties")
        self.disable_b = QPushButton("&Disable")
        self.diag_b = QPushButton("Dia&gnose")
        self.props_b.clicked.connect(self._props)
        self.disable_b.clicked.connect(self._disable)
        self.diag_b.clicked.connect(lambda: self.shell.open_diagnose(self.ctl.device(self.iface)))
        for b in (self.props_b, self.disable_b, self.diag_b):
            row.addWidget(b)
        row.addStretch(1)
        gl.addLayout(row)
        tabs.addTab(gen, "General")
        lay = QVBoxLayout(self)
        lay.addWidget(tabs)
        r2 = QHBoxLayout()
        r2.addStretch(1)
        close = QPushButton("&Close")
        close.setDefault(True)
        close.clicked.connect(self.accept)
        r2.addWidget(close)
        lay.addLayout(r2)
        self.setMinimumWidth(380)
        self.base_age, self.base_t = None, time.monotonic()
        self.ctl.changed.connect(self.refresh)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.refresh()

    def _dev(self):
        return self.ctl.device(self.iface)

    def _props(self):
        path = model.profile_for_device(self.ctl.snap, self._dev())
        if path:
            self.shell.open_properties(path)

    def _disable(self):
        d = self._dev()
        if d is None:
            return
        tier, why = actions.disable_tier(d)

        def go(ok):
            if ok:
                self.ctl.apply_change(self, "Disable", actions.disable_device, self.ctl.client, self.ctl.snap, d["path"],
                                      self.ctl.keep_seconds)
        dialogs.confirm(self, tier, "Disable %s?" % (d.get("connection_id") or d["iface"]), why, "Disable", then=go)

    def refresh(self):
        d = self._dev()
        self.setWindowTitle("%s Status" % ((d.get("connection_id") or d["iface"]) if d else self.iface))
        if d is None:
            self.vals["Media State:"][1].setText("The adapter is gone")
            for b in (self.props_b, self.disable_b, self.diag_b, self.details_b):
                b.setEnabled(False)
            return
        on = d["state"] == K.ACTIVATED
        self.vals["IPv4 Connectivity:"][1].setText(model.ip_connectivity_text(d, 4) if on else "No network access")
        self.vals["IPv6 Connectivity:"][1].setText(model.ip_connectivity_text(d, 6) if on else "No network access")
        media = "Enabled" if on else ("Disabled" if d.get("disabled") else model.device_state_text(d))
        self.vals["Media State:"][1].setText(media)
        wifi = d["kind"] == "wifi"
        for k in ("SSID:", "Signal Quality:"):
            for w in self.vals[k]:
                w.setVisible(wifi)
        if wifi:
            ap = next((n for n in d.get("networks", []) if n.get("connected")), None)
            self.vals["SSID:"][1].setText(ap["ssid"] if ap else "")
            self.vals["Signal Quality:"][1].setText("%d%%" % ap["strength"] if ap else "")
        self.vals["Speed:"][1].setText(model.speed_text(d.get("speed")) if on else "")
        self.base_age, self.base_t = (d.get("age") if on else None), time.monotonic()
        ro = self.ctl.gate is not None
        self.disable_b.setEnabled(not ro and d["managed"] and not d.get("disabled"))
        self.props_b.setEnabled(model.profile_for_device(self.ctl.snap, d) is not None)
        self.details_b.setEnabled(on)
        self.tick()

    def tick(self):
        d = self._dev()
        if d is None:
            return
        if self.base_age is not None:
            self.vals["Duration:"][1].setText(linkinfo.duration_text(self.base_age + time.monotonic() - self.base_t))
        else:
            self.vals["Duration:"][1].setText("")
        st = linkinfo.stats(d["ip_iface"] or d["iface"])
        self.tx_b.setText(fmt.num(st.get("tx_bytes") or 0))
        self.rx_b.setText(fmt.num(st.get("rx_bytes") or 0))
        self.tx_p.setText(fmt.num(st.get("tx_packets") or 0))
        self.rx_p.setText(fmt.num(st.get("rx_packets") or 0))

    def done(self, r):
        self.timer.stop()
        QDialog.done(self, r)


class DiagnoseDialog(QDialog):
    """Checks one adapter (read-only) and explains what it finds."""
    _ready = pyqtSignal(object)

    def __init__(self, shell, iface, parent=None):
        QDialog.__init__(self, parent)
        self.shell, self.ctl, self.iface = shell, shell.ctl, iface
        self.setWindowTitle("Network troubleshooter")
        lay = QVBoxLayout(self)
        self.head = label("Checking…", "sectionTitle")
        lay.addWidget(self.head)
        self.tree = QTreeWidget()
        self.tree.setObjectName("checks")
        self.tree.setHeaderLabels(["Check", "Result"])
        self.tree.setRootIsDecorated(False)
        self.tree.setColumnWidth(0, 130)
        self.tree.setWordWrap(True)
        self.tree.setMinimumSize(520, 260)
        lay.addWidget(self.tree, 1)
        self.advice = label("", None)
        lay.addWidget(self.advice)
        row = QHBoxLayout()
        self.again = QPushButton("Check &again")
        self.again.clicked.connect(self.start)
        self.reconnect = QPushButton("&Try reconnecting")
        self.reconnect.clicked.connect(self._reconnect)
        close = QPushButton("&Close")
        close.clicked.connect(self.accept)
        row.addWidget(self.again)
        row.addWidget(self.reconnect)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        self.rows = []
        self._ready.connect(self._show)
        self.start()

    def start(self):
        self.head.setText("Checking %s…" % self.iface)
        self.again.setEnabled(False)
        self.reconnect.setEnabled(False)
        self.tree.clear()
        snap = self.ctl.snap
        dev = self.ctl.device(self.iface)
        threading.Thread(target=lambda: self._ready.emit(diagnose.run(snap, dev)), daemon=True,
                         name="nfua-network-diagnose").start()

    def _show(self, rows):
        self.rows = rows
        self.tree.clear()
        icons = {"ok": ("network.ok", "green"), "fail": ("network.fail", "red"), "warn": ("network.warning", "yellow"),
                 "skip": ("network.ok", "dim")}
        for r in rows:
            it = QTreeWidgetItem([r["check"], r["text"] + (("\n" + r["advice"]) if r["advice"] and r["status"] != "ok" else "")])
            slot, col = icons.get(r["status"], icons["skip"])
            it.setIcon(0, look.icon(slot, col, sizes=[16]))
            it.setData(0, Qt.ItemDataRole.UserRole, r["status"])
            self.tree.addTopLevelItem(it)
        status, text = diagnose.verdict(rows)
        self.head.setText(text)
        bad = next((r for r in rows if r["status"] == "fail"), None)
        self.advice.setText(bad["advice"] if bad else "")
        d = self.ctl.device(self.iface)
        self.again.setEnabled(True)
        self.reconnect.setEnabled(self.ctl.gate is None and d is not None and model.profile_for_device(self.ctl.snap, d) is not None
                                  and not d.get("disabled") and status != "ok")

    def _reconnect(self):
        d = self.ctl.device(self.iface)
        if d is None:
            return
        prof = model.profile_for_device(self.ctl.snap, d) or K.NO_PATH
        tier = "yellow" if d.get("primary") else "none"
        dialogs.confirm(self, tier, "Reconnect %s?" % (d.get("connection_id") or d["iface"]),
                        "The connection is started again; it is gone for a few seconds.", "Reconnect",
                        then=lambda ok: ok and self.ctl.run(actions.connect, self.ctl.client, prof, d["path"],
                                                            done=lambda r, e: dialogs.error(self, "Reconnect", e) if e else
                                                            QTimer.singleShot(3000, self.start)))


class TextDialog(QDialog):
    def __init__(self, title, text, parent=None):
        QDialog.__init__(self, parent)
        self.setWindowTitle(title)
        lay = QVBoxLayout(self)
        self.edit = QPlainTextEdit(text)
        self.edit.setReadOnly(True)
        self.edit.setMinimumSize(520, 400)
        lay.addWidget(self.edit, 1)
        row = QHBoxLayout()
        copy = QPushButton("&Copy")
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.edit.toPlainText()))
        close = QPushButton("&Close")
        close.clicked.connect(self.accept)
        row.addWidget(copy)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
