"""VPN: the list of VPN connections (connect, disconnect, remove, privacy & usability toggles, live RX/TX,
Kill Switch via nfua-firewall) and Add a VPN connection (file picker, drag-and-drop, --import, Paste config)."""
import os
import threading

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout, QLineEdit,
                             QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QRadioButton, QStackedWidget,
                             QVBoxLayout, QWidget)

from .. import actions, appicon, linkinfo, model, vpnimport
from .. import consts as K
from . import dialogs, look
from .widgets import KeyField, label, link

FILTERS = "VPN files (*.conf *.ovpn *.pcf *.ini);;All files (*)"


def _dropped_vpn_file(mime):
    if mime.hasUrls():
        for url in mime.urls():
            p = url.toLocalFile()
            if p and os.path.isfile(p):
                return p
    if mime.hasText():
        txt = mime.text().strip()
        if txt and "\n" not in txt and os.path.isfile(os.path.expanduser(txt)):
            return os.path.expanduser(txt)
    return ""


class VpnList(QWidget):
    def __init__(self, shell):
        QWidget.__init__(self)
        self.shell, self.ctl = shell, shell.ctl
        self._page_active = False
        self._ks = {"available": False, "active": False, "allow_lan": True, "vpn_name": ""}
        self.setAcceptDrops(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.add = QPushButton("&Add a VPN connection…")
        self.add.clicked.connect(lambda: self.shell.open_vpn_import())
        row0 = QHBoxLayout()
        row0.addWidget(self.add)
        row0.addStretch(1)
        lay.addLayout(row0)
        self.none = label("No VPN connection yet. Add or drop a WireGuard (.conf) or OpenVPN (.ovpn) file here, "
                          "or paste its configuration.", "dim")
        lay.addWidget(self.none)
        self.list = QListWidget()
        self.list.setObjectName("wifiList")
        self.list.setMinimumHeight(130)
        self.list.currentRowChanged.connect(lambda _r: self._selected())
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.connect_b = QPushButton("&Connect")
        self.connect_b.clicked.connect(self._connect)
        self.props = QPushButton("Ad&vanced options")
        self.props.clicked.connect(self._props)
        self.remove = QPushButton("&Remove")
        self.remove.clicked.connect(self._remove)
        for b in (self.connect_b, self.props, self.remove):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.status = label("", "dim")
        lay.addWidget(self.status)

        # Selected VPN details + privacy toggles
        self.panel = QFrame()
        self.panel.setObjectName("card")
        pl = QVBoxLayout(self.panel)
        pl.setContentsMargins(10, 8, 10, 8)
        pl.setSpacing(4)
        self.live_head = label("Selected VPN", "sectionTitle")
        self.live_info = label("", "dim")
        self.live_traffic = label("", "dim")
        pl.addWidget(self.live_head)
        pl.addWidget(self.live_info)
        pl.addWidget(self.live_traffic)
        self.dns_leak = QCheckBox("Block &DNS leaks (route all DNS queries through this VPN)")
        self.dns_leak.clicked.connect(self._toggle_dns_leak)
        self.allow_lan = QCheckBox("Allow &local network (LAN, shared folders, printers)")
        self.allow_lan.clicked.connect(self._toggle_allow_lan)
        self.autoconnect = QCheckBox("Connect &automatically")
        self.autoconnect.clicked.connect(self._toggle_autoconnect)
        for cb in (self.dns_leak, self.allow_lan, self.autoconnect):
            pl.addWidget(cb)
        lay.addWidget(self.panel)

        # Kill Switch (backed by nfua-firewall)
        self.ks_box = QFrame()
        self.ks_box.setObjectName("card")
        kl = QHBoxLayout(self.ks_box)
        kl.setContentsMargins(10, 8, 10, 8)
        kcol = QVBoxLayout()
        kcol.setSpacing(2)
        kcol.addWidget(label("VPN Kill Switch", "sectionTitle"))
        self.ks_status = label("", "dim")
        kcol.addWidget(self.ks_status)
        kl.addLayout(kcol, 1)
        self.ks_btn = QPushButton("Enable &Kill Switch…")
        self.ks_btn.clicked.connect(self._toggle_kill_switch)
        kl.addWidget(self.ks_btn)
        lay.addWidget(self.ks_box)

        self.rxtx_timer = QTimer(self)
        self.rxtx_timer.setInterval(1000)
        self.rxtx_timer.timeout.connect(self._update_traffic)

    def dragEnterEvent(self, ev):
        if _dropped_vpn_file(ev.mimeData()):
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        p = _dropped_vpn_file(ev.mimeData())
        if p:
            ev.acceptProposedAction()
            self.shell.open_vpn_import(p)

    def set_page_active(self, active):
        self._page_active = bool(active)
        self._sync_timer()

    def _sync_timer(self):
        any_on = any(p.get("active_state") == K.AC_ACTIVATED for p in self.vpns())
        if self._page_active and any_on:
            if not self.rxtx_timer.isActive():
                self.rxtx_timer.start()
        elif self.rxtx_timer.isActive():
            self.rxtx_timer.stop()

    def vpns(self):
        return [p for p in self.ctl.snap["profiles"] if p["kind"] in ("vpn", "wireguard")]

    def current(self):
        it = self.list.currentItem()
        return model.find_profile(self.ctl.snap, it.data(Qt.ItemDataRole.UserRole)) if it else None

    def refresh(self):
        cur = self.current()
        self.list.blockSignals(True)
        self.list.clear()
        vpns = sorted(self.vpns(), key=lambda p: p["id"].lower())
        for p in vpns:
            state = {K.AC_ACTIVATING: "Connecting…", K.AC_ACTIVATED: "Connected",
                     K.AC_DEACTIVATING: "Disconnecting…"}.get(p.get("active_state"), "")
            kind = vpnimport.LABELS.get(p.get("vpn_kind") or "", p.get("vpn_kind") or "VPN")
            it = QListWidgetItem(look.icon("network.adapter-vpn", "text", sizes=[24]),
                                 "%s\n%s%s%s" % (p["id"], kind, (" · " + p["server"]) if p.get("server") else "",
                                                 (" · " + state) if state else ""))
            it.setData(Qt.ItemDataRole.UserRole, p["uuid"])
            self.list.addItem(it)
            if cur and cur["uuid"] == p["uuid"]:
                self.list.setCurrentItem(it)
        if self.list.currentRow() < 0 and self.list.count() > 0:
            self.list.setCurrentRow(0)
        self.list.blockSignals(False)
        if self.status.text().startswith("Connecting to ") and any(
                p.get("active_state") in (K.AC_ACTIVATED, K.AC_DEACTIVATED, None) for p in vpns
                if self.status.text() == "Connecting to %s…" % p["id"]):
            self.status.setText("")
        self.none.setVisible(not vpns)
        self.list.setVisible(bool(vpns))
        self.add.setEnabled(self.ctl.gate is None and self.ctl.snap["running"])
        self._ks = actions.kill_switch_state(self.ctl.client) if self.ctl.snap["running"] else {
            "available": False, "active": False, "allow_lan": True, "vpn_name": ""}
        self._selected()
        self._sync_timer()

    def _selected(self):
        self._buttons()
        self._update_panel()

    def _buttons(self):
        p = self.current()
        ro = self.ctl.gate is not None
        on = bool(p and p.get("active"))
        self.connect_b.setText("Dis&connect" if on else "&Connect")
        self.connect_b.setEnabled(p is not None and not ro)
        self.remove.setEnabled(p is not None and not ro)
        self.props.setEnabled(p is not None)
        has_vpns = bool(self.vpns())
        for b in (self.connect_b, self.props, self.remove):
            b.setVisible(has_vpns)
        self.panel.setVisible(p is not None)
        ks_on = bool(self._ks.get("active"))
        self.ks_box.setVisible(has_vpns or ks_on)
        avail = bool(self._ks.get("available"))
        if ks_on:
            self.ks_btn.setText("&Turn off Kill Switch")
            lan_txt = "local network allowed" if self._ks.get("allow_lan", True) else "local network blocked"
            self.ks_status.setText(look.amp("Active (%s; %s): all other outgoing traffic is blocked." % (
                self._ks.get("vpn_name") or "VPN", lan_txt)))
        elif not avail:
            self.ks_btn.setText("Enable &Kill Switch…")
            self.ks_status.setText("Requires the NFUA Firewall service (nfua-firewall/install.py --helper).")
        else:
            self.ks_btn.setText("Enable &Kill Switch…")
            self.ks_status.setText("Off: blocks all outgoing traffic outside the VPN tunnel if it disconnects.")
        self.ks_btn.setEnabled(not ro and avail and (ks_on or p is not None))

    def _update_panel(self):
        p = self.current()
        if p is None:
            return
        ro = self.ctl.gate is not None
        self.live_head.setText(look.amp(p["id"]))
        state = {K.AC_ACTIVATING: "Connecting…", K.AC_ACTIVATED: "Connected",
                 K.AC_DEACTIVATING: "Disconnecting…"}.get(p.get("active_state"), "Disconnected")
        kind = vpnimport.LABELS.get(p.get("vpn_kind") or "", p.get("vpn_kind") or "VPN")
        bits = [state, kind]
        if p.get("server"):
            bits.append("Server: " + p["server"])
        if p.get("device_iface"):
            bits.append("Interface: " + p["device_iface"])
        ips = [a for a, _pfx in (p.get("ip4_live") or {}).get("addresses", [])]
        if ips:
            bits.append("IP: " + ", ".join(ips))
        self.live_info.setText(look.amp(" · ".join(bits)))
        for cb, val in ((self.dns_leak, bool(p.get("dns_leak"))),
                        (self.allow_lan, bool(p.get("allow_lan", True))),
                        (self.autoconnect, bool(p.get("autoconnect")))):
            cb.blockSignals(True)
            cb.setChecked(val)
            cb.blockSignals(False)
            cb.setEnabled(not ro)
        self._update_traffic()

    def _update_traffic(self):
        p = self.current()
        if p is None:
            return
        if p.get("active_state") != K.AC_ACTIVATED:
            self.live_traffic.setText("Traffic: not connected")
            return
        iface = p.get("device_iface") or ""
        st = linkinfo.stats(iface) if iface else {}
        if st.get("rx_bytes") is None and st.get("tx_bytes") is None:
            st = p.get("stats") or {}
        rx = st.get("rx_bytes") or 0
        tx = st.get("tx_bytes") or 0
        from nfua_common import fmt
        self.live_traffic.setText("Live traffic: Received %s · Sent %s" % (fmt.size(rx), fmt.size(tx)))

    def _save_option(self, title, dns_leak=None, allow_lan=None, autoconnect=None):
        p = self.current()
        if p is None:
            return
        self.ctl.run(actions.set_vpn_options, self.ctl.client, self.ctl.snap, p["path"],
                     dns_leak, allow_lan, autoconnect,
                     done=lambda r, e: (e and dialogs.error(self, title, e)) or self.refresh())

    def _toggle_dns_leak(self):
        self._save_option("DNS leak protection", dns_leak=self.dns_leak.isChecked())

    def _toggle_allow_lan(self):
        allow = self.allow_lan.isChecked()
        p = self.current()
        if p is None:
            return

        def done(r, e):
            if e is not None:
                dialogs.error(self, "Allow local network", e)
            elif self._ks.get("active"):
                self.ctl.run(actions.set_kill_switch, self.ctl.client, self.ctl.snap, True, p, allow,
                             done=lambda _r2, e2: e2 and dialogs.error(self, "VPN Kill Switch", e2))
            self.refresh()
        self.ctl.run(actions.set_vpn_options, self.ctl.client, self.ctl.snap, p["path"],
                     None, allow, None, done=done)

    def _toggle_autoconnect(self):
        self._save_option("Auto-connect", autoconnect=self.autoconnect.isChecked())

    def _toggle_kill_switch(self):
        if self._ks.get("active"):
            self.ks_btn.setEnabled(False)
            self.ctl.run(actions.set_kill_switch, self.ctl.client, self.ctl.snap, False,
                         done=lambda r, e: (e and dialogs.error(self, "Turn off Kill Switch", e), self.refresh()))
            return
        p = self.current()
        if p is None:
            return
        allow = bool(p.get("allow_lan", True))
        lan_msg = ("Local network access (LAN, shared folders, printers) stays allowed."
                   if allow else "Local network access (LAN) will also be blocked.")
        msg = ("Turning on the VPN Kill Switch adds NFUA Firewall rules that block ALL outgoing traffic outside "
               "\"%s\". If the VPN disconnects, Internet access stops until you click \"Turn off Kill Switch\".\n\n%s"
               % (p["id"], lan_msg))

        def go(ok):
            if not ok:
                return
            self.ks_btn.setEnabled(False)
            self.ctl.run(actions.set_kill_switch, self.ctl.client, self.ctl.snap, True, p, allow,
                         done=lambda r, e: (e and dialogs.error(self, "VPN Kill Switch", e), self.refresh()))
        dialogs.confirm(self, "red", "Enable VPN Kill Switch?", msg, "Enable Kill Switch", then=go)

    def _connect(self):
        p = self.current()
        if p is None:
            return
        if p.get("active"):
            self.ctl.run(actions.vpn_disconnect, self.ctl.client, p["active"],
                         done=lambda r, e: e and dialogs.error(self, "Disconnect", e))
            return
        tier, why = actions.vpn_tier(self.ctl.snap, p)

        def go(ok):
            if not ok:
                return
            self.status.setText(look.amp("Connecting to %s…" % p["id"]))

            def done(r, e):
                if e is not None:
                    self.status.setText("")
                    dialogs.error(self, "Connect %s" % p["id"], e)
            self.ctl.run(actions.vpn_connect, self.ctl.client, p["path"], done=done)
        dialogs.confirm(self, tier, "Send all traffic through the VPN?", why, "Connect", then=go)

    def _props(self):
        p = self.current()
        if p:
            self.shell.open_properties(p["path"])

    def _remove(self):
        p = self.current()
        if p is None:
            return
        tier = "yellow" if p.get("active") else "none"

        def go(ok):
            if ok:
                self.ctl.run(actions.wifi_forget, self.ctl.client, p["path"],
                             done=lambda r, e: dialogs.error(self, "Remove", e) if e else
                             self.status.setText(look.amp("\"%s\" was removed (a copy without its keys is kept)." % p["id"])))
        if tier == "none":
            dialogs.confirm(self, "yellow", "Remove \"%s\"?" % p["id"], "The VPN connection is deleted. Its file can be "
                            "imported again later.", "Remove", then=go)
        else:
            dialogs.confirm(self, tier, "Remove \"%s\"?" % p["id"], "It is connected now: removing it disconnects it.",
                            "Remove", then=go)


class ImportDialog(QDialog):
    """Add a VPN connection: file or pasted config -> NetworkManager's importer -> options -> Add."""
    _read = pyqtSignal(int, object)

    def __init__(self, shell, parent=None, path=None):
        QDialog.__init__(self, parent)
        self.shell, self.ctl = shell, shell.ctl
        self.setWindowTitle("Add a VPN connection")
        self.setWindowIcon(appicon.icon())
        self.setAcceptDrops(True)
        self.profile = None
        self._read_gen = 0
        self._reading_key = None
        lay = QVBoxLayout(self)
        lay.addWidget(label("Add a VPN connection", "sectionTitle"))
        lay.addWidget(label("Pick or drop a WireGuard (.conf) or OpenVPN (.ovpn) file, or paste the config directly.",
                            "dim"))
        mrow = QHBoxLayout()
        self.mode_file = QRadioButton("From &file")
        self.mode_paste = QRadioButton("&Paste config")
        mg = QButtonGroup(self)
        mg.addButton(self.mode_file)
        mg.addButton(self.mode_paste)
        self.mode_file.setChecked(True)
        mrow.addWidget(self.mode_file)
        mrow.addWidget(self.mode_paste)
        mrow.addStretch(1)
        lay.addLayout(mrow)

        self.src_stack = QStackedWidget()
        file_w = QWidget()
        frow = QHBoxLayout(file_w)
        frow.setContentsMargins(0, 0, 0, 0)
        self.file = QLineEdit(path or "")
        self.file.setAccessibleName("VPN file")
        self.file.setPlaceholderText("vpn.conf or vpn.ovpn")
        self.file.textChanged.connect(self._guess)
        browse = QPushButton("&Browse…")
        browse.clicked.connect(self._browse)
        frow.addWidget(self.file, 1)
        frow.addWidget(browse)
        self.src_stack.addWidget(file_w)

        paste_w = QWidget()
        pwl = QVBoxLayout(paste_w)
        pwl.setContentsMargins(0, 0, 0, 0)
        self.paste = QPlainTextEdit()
        self.paste.setAccessibleName("Paste VPN configuration")
        self.paste.setPlaceholderText("Paste WireGuard [Interface] / [Peer] or OpenVPN .ovpn config here…")
        self.paste.setMaximumHeight(96)
        self.paste.textChanged.connect(self._guess)
        pwl.addWidget(self.paste)
        prow = QHBoxLayout()
        paste_clip = QPushButton("Paste from &clipboard")
        paste_clip.clicked.connect(self._paste_clipboard)
        prow.addWidget(paste_clip)
        prow.addStretch(1)
        pwl.addLayout(prow)
        self.src_stack.addWidget(paste_w)
        lay.addWidget(self.src_stack)

        form = QFormLayout()
        self.kind = QComboBox()
        for name, _svc, lab in vpnimport.kinds():
            self.kind.addItem(lab, name)
        form.addRow("VPN &type:", self.kind)
        lay.addLayout(form)
        rrow = QHBoxLayout()
        rrow.addStretch(1)
        self.read_b = QPushButton("&Read the file")
        self.read_b.clicked.connect(self._read_file)
        rrow.addWidget(self.read_b)
        lay.addLayout(rrow)
        self.err = label("", "fieldError")
        lay.addWidget(self.err)
        self.details = QWidget()
        dl = QFormLayout(self.details)
        self.name = QLineEdit()
        self.name.setAccessibleName("Connection name")
        dl.addRow("Connection &name:", self.name)
        self.server = label("", None)
        dl.addRow("Server:", self.server)
        self.auth = label("", None)
        dl.addRow("Sign-in:", self.auth)
        self.user = QLineEdit()
        self.user.setAccessibleName("User name")
        self.user_label = label("&User name:", None)
        dl.addRow(self.user_label, self.user)
        self.user_label.setBuddy(self.user)
        self.pw = KeyField()
        self.pw.edit.setAccessibleName("Password")
        self.pw_label = label("&Password:", None)
        self.pw_label.setBuddy(self.pw.edit)
        dl.addRow(self.pw_label, self.pw)
        self.agent = actions.agent_running()
        self.keyring_pw = QRadioButton("Keep it in my &keyring (the password agent gives it at connect)")
        self.save_pw = QRadioButton("&Save it for this computer (NetworkManager keeps it, readable only by the system)")
        self.ask_pw = QRadioButton("Ask for it &every time I connect")
        (self.keyring_pw if self.agent else self.save_pw).setChecked(True)
        for b in (self.keyring_pw, self.save_pw, self.ask_pw):
            dl.addRow("", b)
        self.keyring_pw.setEnabled(self.agent)
        self.ask_pw.setEnabled(self.agent)
        self.ask_note = label("" if self.agent else
                              "The password agent is not running, so the keyring and asking at connect are not "
                              "available now (start it with nfua-network --agent-restart, or sign in again).", "dim")
        self.ask_note.setVisible(not self.agent)
        dl.addRow("", self.ask_note)
        self.dns_leak = QCheckBox("Block &DNS leaks (route all DNS through VPN)")
        self.allow_lan = QCheckBox("Allow local &network (LAN, shared folders, printers)")
        self.allow_lan.setChecked(True)
        self.autoconnect = QCheckBox("Connect a&utomatically")
        for cb in (self.dns_leak, self.allow_lan, self.autoconnect):
            dl.addRow("", cb)
        self.tunnel = label("", "fieldWarn")
        dl.addRow("", self.tunnel)
        lay.addWidget(self.details)
        self.details.setVisible(False)
        self.note = label(self.ctl.gate or "", "dim")
        self.note.setVisible(bool(self.ctl.gate))
        lay.addWidget(self.note)
        brow = QHBoxLayout()
        brow.addStretch(1)
        self.add_b = QPushButton("&Add")
        self.add_b.setEnabled(False)
        self.add_b.clicked.connect(self._add)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        brow.addWidget(self.add_b)
        brow.addWidget(cancel)
        lay.addLayout(brow)
        self._read.connect(self._show)
        self.mode_file.toggled.connect(self._mode_changed)
        self.pw.edit.textChanged.connect(lambda _t: self.err.setText(""))
        self.name.textChanged.connect(lambda _t: self.err.setText(""))
        self.ask_pw.toggled.connect(lambda on: self.pw.setEnabled(not on))
        self.setMinimumWidth(520)
        self._mode_changed()
        if path and os.path.isfile(os.path.expanduser(path)):
            QTimer.singleShot(0, self._auto_read)

    def _auto_read(self):
        if sip.isdeleted(self):
            return
        if self._read_gen == 0 and not self.details.isVisible():
            self._read_file()

    def dragEnterEvent(self, ev):
        mime = ev.mimeData()
        if _dropped_vpn_file(mime) or (mime.hasText() and vpnimport.guess_text(mime.text())):
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        mime = ev.mimeData()
        p = _dropped_vpn_file(mime)
        if p:
            ev.acceptProposedAction()
            self.mode_file.setChecked(True)
            self.file.setText(p)
            self._read_file()
        elif mime.hasText() and mime.text().strip():
            ev.acceptProposedAction()
            self.mode_paste.setChecked(True)
            self.paste.setPlainText(mime.text())
            self._read_file()

    def _mode_changed(self):
        paste = self.mode_paste.isChecked()
        self.src_stack.setCurrentIndex(1 if paste else 0)
        self.read_b.setText("&Read config" if paste else "&Read the file")
        self._guess()
        self.adjustSize()

    def _paste_clipboard(self):
        txt = QGuiApplication.clipboard().text()
        if txt:
            self.paste.setPlainText(txt)

    def _browse(self):
        from nfua_common.qt import filedialog
        start = os.path.dirname(self.file.text()) if self.file.text() else os.path.expanduser("~")
        p = filedialog.open(self, "Open a VPN file", folder=start, filters=FILTERS)
        if p:
            self.file.setText(p)

    def _guess(self):
        if self.mode_paste.isChecked():
            txt = self.paste.toPlainText()
            g = vpnimport.guess_text(txt) if txt.strip() else ""
            has_input = bool(txt.strip())
        else:
            p = self.file.text().strip()
            g = vpnimport.guess(p) if p else ""
            has_input = bool(p)
        if g:
            i = self.kind.findData(g)
            if i >= 0:
                self.kind.setCurrentIndex(i)
        self.read_b.setEnabled(has_input)

    def _read_file(self):
        kind = self.kind.currentData()
        paste = self.mode_paste.isChecked()
        src = self.paste.toPlainText() if paste else os.path.expanduser(self.file.text().strip())
        key = (paste, kind, src)
        if self._reading_key == key:
            return
        self._reading_key = key
        self._read_gen += 1
        gen = self._read_gen
        self.details.setVisible(False)
        self.add_b.setEnabled(False)
        self.err.setText("Reading…")
        self.read_b.setEnabled(False)

        def worker():
            res = vpnimport.read_text(src, kind) if paste else vpnimport.read(src, kind)
            if sip.isdeleted(self):
                return
            try:
                self._read.emit(gen, res)
            except RuntimeError:
                pass
        threading.Thread(target=worker, daemon=True, name="nfua-network-vpn-read").start()

    def _show(self, gen, r):
        if sip.isdeleted(self) or gen != self._read_gen:
            return
        self._reading_key = None
        self.read_b.setEnabled(True)
        if not r.get("ok"):
            self.err.setText(look.amp(r.get("error", "The file could not be read.")))
            self.details.setVisible(False)
            self.add_b.setEnabled(False)
            self.profile = None
            return
        self.err.setText("")
        self.profile = r["profile"]
        sm = vpnimport.summary(self.profile)
        self.name.setText(actions.unique_name(self.ctl.snap, sm["id"] or "VPN"))
        self.server.setText(look.amp(sm["server"] or "(set in the file)"))
        self.auth.setText(look.amp(sm["auth"] or ""))
        need = sm["needs_password"] and self.profile.type == "vpn"
        for w in (self.user_label, self.user, self.pw_label, self.pw, self.save_pw, self.ask_pw, self.keyring_pw):
            w.setVisible(need)
        self.ask_note.setVisible(need and not self.agent)
        if need:
            self.user.setText(sm["username"])
            self.pw.clear()
        self.dns_leak.setChecked(bool(sm["full_tunnel"]))
        self.allow_lan.setChecked(True)
        self.autoconnect.setChecked(False)
        self.tunnel.setText("All Internet traffic goes through this VPN while it is connected." if sm["full_tunnel"] else
                            "Only the VPN's own networks go through it.")
        self.details.setVisible(True)
        self.add_b.setEnabled(self.ctl.gate is None)
        self.adjustSize()

    def _add(self):
        if self.profile is None:
            return
        need = self.user.isVisible()
        if not self.name.text().strip():
            self.err.setText("Give the connection a name.")
            return
        store = "ask" if self.ask_pw.isChecked() else "keyring" if self.keyring_pw.isChecked() else "system"
        if need and store != "ask" and not self.pw.text():
            self.err.setText("Enter the password, or choose to be asked when connecting.")
            return
        pw = self.pw.text() if (need and store != "ask") else None
        user = self.user.text().strip() if need else None
        self.add_b.setEnabled(False)

        def done(r, e):
            if sip.isdeleted(self):
                if e is not None:
                    dialogs.error(self.ctl._live_parent(self), "Add a VPN connection", e)
                return
            self.add_b.setEnabled(True)
            if e is not None:
                dialogs.error(self, "Add a VPN connection", e)
                return
            self.pw.clear()
            self.accept()
        self.ctl.run(actions.vpn_add, self.ctl.client, self.ctl.snap, self.profile, self.name.text().strip(), user, pw,
                     store if need else "system", self.dns_leak.isChecked(),
                     self.allow_lan.isChecked(), self.autoconnect.isChecked(), done=done)


__all__ = ["VpnList", "ImportDialog", "link"]
