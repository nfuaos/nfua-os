"""Wi-Fi: the list of networks with the connect steps, the hidden network steps, and Manage known networks."""
import time

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QGuiApplication, QPixmap
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QPushButton, QVBoxLayout, QWidget)

from .. import actions, appicon, model, qrcode, wifi
from .. import consts as K
from . import dialogs, look
from .widgets import KeyField, label

WRONG_KEY = "The network security key isn't correct. Please try again."
NO_CONNECT = "Can't connect to this network."


class Row(QWidget):
    """One network: bars + lock, name, security; expanded: connect steps."""

    def __init__(self, owner, net=None, hidden=False):
        QWidget.__init__(self)
        self.owner, self.net, self.hidden = owner, net, hidden
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(4)
        top = QHBoxLayout()
        self.bars = QLabel()
        top.addWidget(self.bars)
        col = QVBoxLayout()
        col.setSpacing(0)
        self.name = QLabel()
        self.name.setTextFormat(Qt.TextFormat.PlainText)
        self.sub = QLabel()
        self.sub.setObjectName("dim")
        col.addWidget(self.name)
        col.addWidget(self.sub)
        top.addLayout(col, 1)
        lay.addLayout(top)
        self.more = QWidget()
        ml = QVBoxLayout(self.more)
        ml.setContentsMargins(28, 0, 0, 0)
        # step 0 (hidden only): the name and the security type
        self.ssid = QLineEdit()
        self.ssid.setPlaceholderText("Network name (SSID)")
        self.ssid.setAccessibleName("Network name")
        self.sec = QComboBox()
        for key, text in wifi.HIDDEN_SECURITY:
            self.sec.addItem(text, key)
        self.sec.setCurrentIndex(1)
        # step 1: connect automatically + Connect
        self.auto = QCheckBox("Connect &automatically")
        self.auto.setChecked(True)
        # step 2: key
        self.key_label = label("Enter the network security key", None)
        self.key = KeyField()
        self.key.returnPressed.connect(self._next)
        self.error = label("", "fieldError")
        self.status = label("", "dim")
        btns = QHBoxLayout()
        btns.addStretch(1)
        self.go = QPushButton("&Connect")
        self.go.clicked.connect(self._go)
        self.next = QPushButton("&Next")
        self.next.clicked.connect(self._next)
        self.cancel = QPushButton("Cancel")
        self.cancel.clicked.connect(self.owner.collapse)
        self.disc = QPushButton("&Disconnect")
        self.disc.clicked.connect(self._disconnect)
        for b in (self.go, self.next, self.disc, self.cancel):
            btns.addWidget(b)
        for w in (self.ssid, self.sec, self.auto, self.key_label, self.key, self.error, self.status):
            ml.addWidget(w)
        ml.addLayout(btns)
        lay.addWidget(self.more)
        self.step = 0 if hidden else 1
        self.more.setVisible(False)
        self.set_net(net)

    def set_net(self, net):
        self.net = net
        if self.hidden:
            self.slot = "network.wifi-hidden"
            self.bars.setPixmap(look.pixmap("network.wifi-hidden", 24, "text"))
            self.name.setText("Hidden network")
            self.sub.setText("A network that does not show its name")
            return
        self.slot = look.wifi_slot(net["bars"], net["security"])
        self.bars.setPixmap(look.pixmap(self.slot, 24, "text"))
        self.name.setText(look.amp(net["ssid"]))
        sec = K.SECURITY_WORDS.get(net["security"], "Secured")
        parts = []
        if net.get("connected"):
            parts.append("Connected")
        parts.append(sec)
        if net.get("band"):
            parts.append(net["band"])
        self.sub.setText(", ".join(parts))
        self.setToolTip("Signal %d%%" % net["strength"])

    def expand(self, on):
        self.more.setVisible(on)
        if on:
            self.error.setText("")
            self.status.setText("")
            if self.hidden:
                self.step = 0
            else:
                self.step = 1
            self._show_step()

    def _show_step(self):
        ro = self.owner.ctl.gate is not None
        connected = bool(self.net and self.net.get("connected"))
        self.ssid.setVisible(self.hidden and self.step == 0)
        self.sec.setVisible(self.hidden and self.step == 0)
        self.auto.setVisible(self.step == 1 and not connected)
        self.key_label.setVisible(self.step == 2)
        self.key.setVisible(self.step == 2)
        self.go.setVisible(self.step == 1 and not connected)
        self.next.setVisible(self.step in (0, 2))
        self.disc.setVisible(connected and self.step == 1)
        self.cancel.setVisible(self.step in (0, 2))
        for b in (self.go, self.next, self.disc):
            b.setEnabled(not ro and not self.owner.connecting)
        self.error.setVisible(bool(self.error.text()))
        if ro:
            self.status.setText(self.owner.ctl.gate)
        if self.step == 2:
            self.key.setFocus()
        elif self.step == 0:
            self.ssid.setFocus()
        if self.net and self.net.get("security") == "wpa-eap" and self.step == 1:
            self.go.setEnabled(False)
            self.status.setText(wifi.check_key("wpa-eap", ""))

    def security(self):
        return self.sec.currentData() if self.hidden else self.net["security"]

    def ssid_text(self):
        return self.ssid.text().strip() if self.hidden else self.net["ssid"]

    def _go(self):
        """Connect: a saved network or an open one goes at once; a secured new one asks for the key first."""
        if self.net and (self.net.get("saved") or not wifi.needs_key(self.security())):
            self.owner.connect(self, "")
            return
        self.step = 2
        self._show_step()

    def _next(self):
        if self.step == 0:
            bad = wifi.check_ssid(self.ssid.text().strip())
            if bad:
                self.error.setText(look.amp(bad))
                self.error.setVisible(True)
                return
            self.error.setText("")
            if wifi.needs_key(self.security()):
                self.step = 2
                self._show_step()
            else:
                self.owner.connect(self, "")
            return
        bad = wifi.check_key(self.security(), self.key.text())
        if bad:
            self.error.setText(look.amp(bad))
            self.error.setVisible(True)
            return
        self.error.setText("")
        self.owner.connect(self, self.key.text())

    def _disconnect(self):
        self.owner.disconnect()

    def wrong_key(self, text=WRONG_KEY):
        self.step = 2 if wifi.needs_key(self.security()) else 1
        self.key.clear()
        self.error.setText(look.amp(text))
        self.status.setText("")
        self._show_step()


class WifiList(QWidget):
    def __init__(self, shell):
        QWidget.__init__(self)
        self.shell, self.ctl = shell, shell.ctl
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.head = label("Available networks", "sectionTitle")
        lay.addWidget(self.head)
        self.list = QListWidget()
        self.list.setObjectName("wifiList")
        self.list.setMinimumHeight(260)
        self.list.currentRowChanged.connect(self._current)
        lay.addWidget(self.list, 1)
        self.rows = {}           # ssid -> (item, Row); "" -> the hidden row
        self.expanded = None
        self.connecting = None   # {"key", "ssid", "result", "since", "seen"}
        self._confirming = False
        self._needs_refresh = False
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self._watch)
        self.ctl.changed.connect(self._watch)

    def dev(self):
        return next((d for d in self.ctl.snap["devices"] if d["kind"] == "wifi"), None)

    def _live_row(self, key):
        entry = self.rows.get(key)
        if not entry:
            return None
        _item, r = entry
        return r if r is not None and not sip.isdeleted(r) else None

    def _flush_refresh(self):
        if self._needs_refresh and not self._confirming and self.connecting is None:
            self._needs_refresh = False
            self.refresh()

    def refresh(self):
        if self._confirming or self.connecting is not None:
            self._needs_refresh = True
            return
        d = self.dev()
        nets = d.get("networks", []) if d else []
        if d is None or not self.ctl.snap["wireless"]["enabled"]:
            nets = []
        want = [n["ssid"] for n in nets] + [""]
        have = [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())]
        if want != have:
            keep_cur = self.expanded
            self.list.blockSignals(True)
            for ssid in list(self.rows):
                if ssid not in want:
                    item, row = self.rows.pop(ssid)
                    self.list.takeItem(self.list.row(item))
                    if row is not None and not sip.isdeleted(row):
                        row.deleteLater()
            for i, ssid in enumerate(want):
                net = next((n for n in nets if n["ssid"] == ssid), None)
                if ssid in self.rows:
                    item, row = self.rows[ssid]
                    cur = self.list.row(item)
                    if cur == i:
                        continue
                    # Qt schedules an itemWidget for deleteLater() on takeItem(); never re-attach it.
                    state = None
                    if row is not None and not sip.isdeleted(row) and ssid == keep_cur:
                        state = (row.step, row.error.text(), row.status.text(),
                                 row.auto.isChecked(), row.key.text(),
                                 row.ssid.text(), row.sec.currentIndex())
                    self.list.takeItem(cur)
                    if row is not None and not sip.isdeleted(row):
                        row.deleteLater()
                    row = Row(self, net, hidden=(ssid == ""))
                    item = QListWidgetItem()
                    item.setData(Qt.ItemDataRole.UserRole, ssid)
                    self.list.insertItem(i, item)
                    self.list.setItemWidget(item, row)
                    self.rows[ssid] = (item, row)
                    if state is not None:
                        step, err_t, st_t, auto_v, key_v, ssid_v, sec_i = state
                        row.expand(True)
                        row.step = step
                        row.auto.setChecked(auto_v)
                        row.key.edit.setText(key_v)
                        row.ssid.setText(ssid_v)
                        row.sec.setCurrentIndex(sec_i)
                        row.error.setText(err_t)
                        row.status.setText(st_t)
                        row._show_step()
                    continue
                row = Row(self, net, hidden=(ssid == ""))
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, ssid)
                self.list.insertItem(i, item)
                self.list.setItemWidget(item, row)
                self.rows[ssid] = (item, row)
            if keep_cur in self.rows:
                self.list.setCurrentItem(self.rows[keep_cur][0])
            elif keep_cur is not None:
                self.expanded = None
                self.list.setCurrentRow(-1)
            self.list.blockSignals(False)
        for n in nets:
            row = self._live_row(n["ssid"])
            if row is not None:
                row.set_net(n)
        hidden_row = self._live_row("")          # the hidden-network row too: its picture follows the look
        if hidden_row is not None:
            hidden_row.set_net(None)
        for _ssid, (item, row) in list(self.rows.items()):
            if row is not None and not sip.isdeleted(row):
                item.setSizeHint(row.sizeHint())
        self.head.setText("Available networks" if nets else (
            "Wi-Fi is turned off" if d is not None and not self.ctl.snap["wireless"]["enabled"] else "No networks found"))

    def _current(self, idx):
        item = self.list.item(idx) if idx >= 0 else None
        ssid = item.data(Qt.ItemDataRole.UserRole) if item else None
        if ssid == self.expanded:
            return
        if self.expanded is not None and self.expanded in self.rows and self.expanded != ssid:
            it, r = self.rows[self.expanded]
            if r is not None and not sip.isdeleted(r):
                r.expand(False)
                it.setSizeHint(r.sizeHint())
        self.expanded = ssid
        if ssid is not None and ssid in self.rows:
            it, r = self.rows[ssid]
            if r is not None and not sip.isdeleted(r):
                r.expand(True)
                it.setSizeHint(r.sizeHint())

    def collapse(self):
        self.list.setCurrentRow(-1)
        self._current(-1)

    def select(self, ssid):
        if ssid in self.rows:
            self.list.setCurrentItem(self.rows[ssid][0])
            return self._live_row(ssid)
        return None

    def start_hidden(self):
        r = self.select("")
        if r:
            r.ssid.setFocus()

    def _relayout(self, row):
        if row is None or sip.isdeleted(row):
            return
        for _ssid, (it, r) in list(self.rows.items()):
            if not sip.isdeleted(r) and r is row:
                it.setSizeHint(r.sizeHint())

    def connect(self, row, key):
        if self._confirming or self.connecting is not None:
            return
        d = self.dev()
        if d is None or row is None or sip.isdeleted(row):
            return
        ssid = row.ssid_text()
        sec = row.security()
        auto_connect = row.auto.isChecked()
        hidden = bool(row.hidden)
        ap_path = (row.net or {}).get("path")
        row_key = "" if hidden else ssid
        dev_path = d["path"]
        prim = next((x for x in self.ctl.snap["devices"] if x.get("primary")), None)
        tier = "red" if (prim and prim["path"] == d["path"] and prim.get("connection_id")) else "none"

        def go(ok):
            if sip.isdeleted(self):
                return
            self._confirming = False
            if not ok:
                self._flush_refresh()
                return
            self.connecting = {"key": row_key, "ssid": ssid, "result": None, "since": time.time(), "seen": False}
            r = self._live_row(row_key)
            if r is not None:
                r.status.setText("Connecting…")
                r._show_step()
                self._relayout(r)

            def done(result, err):
                if sip.isdeleted(self):
                    return
                if self.connecting is None:
                    self._flush_refresh()
                    return
                if err is not None:
                    self.connecting = None
                    r2 = self._live_row(row_key)
                    if r2 is not None:
                        r2.wrong_key(NO_CONNECT + " " + (err.message if err.kind != "Invalid" else err.message))
                        self._relayout(r2)
                    self._flush_refresh()
                    return
                self.connecting["result"] = result
                self.timer.start()
            self.ctl.run(actions.wifi_connect, self.ctl.client, self.ctl.snap, dev_path, ssid, sec, key,
                         auto_connect, hidden, ap_path, done=done)

        self._confirming = True
        dlg = dialogs.confirm(self, tier, "Switch Wi-Fi network?",
                              "This computer's connection \"%s\" ends while it connects to \"%s\". If the new network does "
                              "not work, pick the old one again here." % (prim.get("connection_id") if prim else "", ssid),
                              "Connect", then=go)
        if dlg is None:
            self._confirming = False

    def _watch(self):
        if sip.isdeleted(self):
            return
        c = self.connecting
        if not c or not c.get("result"):
            return
        d = self.dev()
        res = c["result"]
        if d is None:
            self.connecting = None
            self.timer.stop()
            self._flush_refresh()
            return
        mine = d.get("active") == res["active"]
        if mine:
            c["seen"] = True
        if mine and d["state"] == K.ACTIVATED:
            self.connecting = None
            self.timer.stop()
            row = self._live_row(c["key"])
            if row is not None:
                row.status.setText("Connected")
                row.key.clear()
            self.collapse()
            self._flush_refresh()
            return
        waited = time.time() - c["since"]
        wrong = d["state"] == K.NEED_AUTH or (d.get("reason") in K.WRONG_KEY_REASONS and not mine)
        ended = (not mine) and (c["seen"] or waited > 1.5) and d["state"] in (K.DISCONNECTED, K.FAILED, K.UNAVAILABLE)
        if mine and d["state"] == K.NEED_AUTH:
            ended = True
        if ended or waited > 45:
            self.connecting = None
            self.timer.stop()
            if res.get("new") and res.get("profile"):
                self.ctl.run(actions.wifi_forget, self.ctl.client, res["profile"])     # do not keep a wrong key
            elif d.get("active") == res["active"]:
                self.ctl.run(self.ctl.client.deactivate, res["active"])
            row = self._live_row(c["key"])
            if row is not None:
                row.wrong_key(WRONG_KEY if wrong else NO_CONNECT + (
                    " " + K.REASON_WORDS[d.get("reason")].capitalize() + "." if d.get("reason") in K.REASON_WORDS else ""))
                self._relayout(row)
            self._flush_refresh()

    def disconnect(self):
        d = self.dev()
        if d is None:
            return
        tier = "red" if d.get("primary") else "none"
        dialogs.confirm(self, tier, "Disconnect from this network?",
                        "\"%s\" carries this computer's connection: it goes offline." % (d.get("connection_id") or ""),
                        "Disconnect", then=lambda ok: ok and self.ctl.run(
                            actions.disconnect, self.ctl.client, self.ctl.snap, d["path"],
                            done=lambda r, e: e and dialogs.error(self, "Disconnect", e)))


class KnownNetworks(QDialog):
    def __init__(self, shell, parent=None):
        QDialog.__init__(self, parent)
        self.shell, self.ctl = shell, shell.ctl
        self.setWindowTitle("Manage known networks")
        lay = QVBoxLayout(self)
        lay.addWidget(label("Wi-Fi networks this computer remembers", "sectionTitle"))
        self.list = QListWidget()
        self.list.setObjectName("wifiList")
        self.list.setMinimumSize(360, 220)
        self.list.currentRowChanged.connect(lambda _i: self._buttons())
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.props = QPushButton("&Properties…")
        self.qr_b = QPushButton("Show &QR code…")
        self.forget = QPushButton("&Forget")
        self.close_b = QPushButton("Close")
        self.props.clicked.connect(self._props)
        self.qr_b.clicked.connect(self._qr)
        self.forget.clicked.connect(self._forget)
        self.close_b.clicked.connect(self.accept)
        row.addWidget(self.props)
        row.addWidget(self.qr_b)
        row.addWidget(self.forget)
        row.addStretch(1)
        row.addWidget(self.close_b)
        lay.addLayout(row)
        self.ctl.changed.connect(self.refresh)
        self.refresh()

    def profiles(self):
        return sorted([p for p in self.ctl.snap["profiles"] if p["kind"] == "wifi"], key=lambda p: p["id"].lower())

    def current(self):
        it = self.list.currentItem()
        if not it:
            return None
        return model.find_profile(self.ctl.snap, it.data(Qt.ItemDataRole.UserRole))

    def refresh(self):
        cur = self.current()
        self.list.clear()
        for p in self.profiles():
            it = QListWidgetItem(look.icon("network.wifi-4", "text", sizes=[16]), p["id"] if p["id"] == p.get("ssid") else
                                 "%s (%s)" % (p["id"], p.get("ssid", "")))
            it.setData(Qt.ItemDataRole.UserRole, p["uuid"])
            self.list.addItem(it)
            if cur and cur["uuid"] == p["uuid"]:
                self.list.setCurrentItem(it)
        if not self.profiles():
            it = QListWidgetItem("No known networks")
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(it)
        self._buttons()

    def _buttons(self):
        p = self.current()
        ro = self.ctl.gate is not None
        self.props.setEnabled(p is not None)
        self.qr_b.setEnabled(p is not None and not ro and p.get("security") != "wpa-eap")
        self.forget.setEnabled(p is not None and not ro)

    def _forget(self):
        p = self.current()
        if not p:
            return
        dev = model.device_of_profile(self.ctl.snap, p["path"])
        in_use = bool(dev and dev.get("connection") == p["path"])
        tier = "red" if (in_use and dev.get("primary")) else ("yellow" if in_use else "none")
        dialogs.confirm(self, tier, "Forget \"%s\"?" % p["id"],
                        "This network is in use: forgetting it disconnects this computer%s. Its key has to be "
                        "entered again to come back." % (" from the network" if tier == "red" else ""), "Forget",
                        then=lambda ok: ok and self.ctl.run(actions.wifi_forget, self.ctl.client, p["path"],
                                                            done=lambda r, e: e and dialogs.error(self, "Forget", e)))
        if tier == "none":
            return

    def _props(self):
        p = self.current()
        if p:
            WifiProfileDialog(self.shell, p, self).open()

    def _qr(self):
        p = self.current()
        if not p or self.ctl.gate is not None:
            return
        self.qr_b.setEnabled(False)

        def got(res, err):
            if sip.isdeleted(self):
                if err is not None:
                    dialogs.error(self.ctl._live_parent(self), "Wi-Fi QR code", err)
                return
            self._buttons()
            if err is not None:
                dialogs.error(self, "Wi-Fi QR code", err)
                return
            if self.isVisible():
                QrDialog(res, self).open()
        self.ctl.run(actions.wifi_password, self.ctl.client, p["path"], done=got)


class QrDialog(QDialog):
    """Phone-scannable Wi-Fi QR code (`WIFI:T:...;S:...;P:...;;`) rendered offline in pure Python."""

    def __init__(self, info, parent=None):
        QDialog.__init__(self, parent)
        self.info = info
        self.setWindowTitle("Share Wi-Fi network")
        self.setWindowIcon(appicon.icon())
        lay = QVBoxLayout(self)
        lay.addWidget(label(look.amp(info.get("ssid") or "Wi-Fi"), "sectionTitle", plain=True))
        sec_word = {"WPA": "WPA/WPA2/WPA3", "WEP": "WEP", "nopass": "Open"}.get(info.get("security"), "")
        lay.addWidget(label("Security: %s%s" % (sec_word, " (hidden)" if info.get("hidden") else ""), "dim"))
        mat = qrcode.encode(info["qr"])
        mpx = 7 if len(mat) <= 33 else 5
        img = qrcode.render_qimage(mat, module_px=mpx, quiet=4)
        self.qr_label = QLabel()
        self.qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_label.setPixmap(QPixmap.fromImage(img))
        lay.addWidget(self.qr_label, 0, Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(label("Scan this QR code with your phone camera to connect.", "dim"))
        row = QHBoxLayout()
        if info.get("password"):
            self.copy_b = QPushButton("&Copy Wi-Fi password")
            self.copy_b.clicked.connect(lambda: QGuiApplication.clipboard().setText(info["password"]))
            row.addWidget(self.copy_b)
        row.addStretch(1)
        close_b = QPushButton("Close")
        close_b.setDefault(True)
        close_b.clicked.connect(self.accept)
        row.addWidget(close_b)
        lay.addLayout(row)


class WifiProfileDialog(QDialog):
    def __init__(self, shell, prof, parent=None):
        QDialog.__init__(self, parent)
        self.shell, self.ctl, self.prof = shell, shell.ctl, prof
        self.setWindowTitle("%s properties" % prof["id"])
        lay = QVBoxLayout(self)
        lay.addWidget(label(look.amp(prof["id"]), "sectionTitle", plain=True))
        lay.addWidget(label(look.amp("Network name (SSID): %s\nSecurity: %s" % (prof.get("ssid", ""), {
            "wpa-psk": "WPA2-Personal", "sae": "WPA3-Personal", "none": "Open or WEP", "owe": "Open (encrypted)",
            "wpa-eap": "Enterprise"}.get(prof.get("security"), prof.get("security") or ""))), "dim", plain=True))
        self.auto = QCheckBox("Connect &automatically when in range")
        self.auto.setChecked(prof["autoconnect"])
        self.hidden = QCheckBox("Connect even if the network is not &broadcasting its name")
        self.hidden.setChecked(bool(prof.get("hidden")))
        self.metered = QCheckBox("Set as &metered connection")
        self.metered.setChecked(prof["metered"] in (K.METERED_YES, K.METERED_GUESS_YES))
        for w in (self.auto, self.hidden, self.metered):
            lay.addWidget(w)
            w.setEnabled(self.ctl.gate is None)
        self.pw_edit = None
        self.show_pw = None
        self.copy_pw = None
        self.qr_btn = None
        self._secret_info = None
        if prof.get("security") != "wpa-eap":
            lay.addWidget(label("Wi-Fi password && sharing", "sectionTitle"))
            prow = QHBoxLayout()
            self.pw_edit = QLineEdit()
            self.pw_edit.setReadOnly(True)
            self.pw_edit.setEchoMode(QLineEdit.EchoMode.Password)
            self.pw_edit.setPlaceholderText("Hidden (click Show Wi-Fi password)")
            self.pw_edit.setAccessibleName("Saved Wi-Fi password")
            self.show_pw = QPushButton("Show Wi-Fi &password")
            self.show_pw.setCheckable(True)
            self.show_pw.toggled.connect(self._toggle_pw)
            self.copy_pw = QPushButton("C&opy")
            self.copy_pw.setEnabled(False)
            self.copy_pw.clicked.connect(self._copy_pw)
            self.qr_btn = QPushButton("Show &QR code…")
            self.qr_btn.clicked.connect(self._show_qr)
            ro = self.ctl.gate is not None
            self.show_pw.setEnabled(not ro)
            self.qr_btn.setEnabled(not ro)
            if ro:
                self.show_pw.setToolTip(self.ctl.gate)
                self.qr_btn.setToolTip(self.ctl.gate)
            prow.addWidget(self.pw_edit, 1)
            prow.addWidget(self.show_pw)
            prow.addWidget(self.copy_pw)
            prow.addWidget(self.qr_btn)
            lay.addLayout(prow)
        self.ps = None
        if not prof.get("hotspot"):
            lay.addWidget(label("Power saving", "sectionTitle"))
            lay.addWidget(label(wifi.POWERSAVE_WHY, "dim"))
            self.ps = QComboBox()
            self.ps.setAccessibleName("Wi-Fi power saving")
            cur = prof.get("powersave", 0)
            for v, text in wifi.powersave_items(cur):
                self.ps.addItem(text, v)
            self.ps.setCurrentIndex(self.ps.findData(cur))
            self.ps.setEnabled(self.ctl.gate is None)
            lay.addWidget(self.ps)
            lay.addWidget(label(wifi.POWERSAVE_WHEN, "dim"))
        if self.ctl.gate:
            lay.addWidget(label(self.ctl.gate, "dim"))
        row = QHBoxLayout()
        row.addStretch(1)
        ok, cancel = QPushButton("OK"), QPushButton("Cancel")
        ok.setDefault(True)
        ok.clicked.connect(self._ok)
        cancel.clicked.connect(self.reject)
        ok.setEnabled(self.ctl.gate is None)
        row.addWidget(ok)
        row.addWidget(cancel)
        lay.addLayout(row)

    def _toggle_pw(self, on):
        if not on:
            self.pw_edit.clear()
            self.pw_edit.setEchoMode(QLineEdit.EchoMode.Password)
            self.copy_pw.setEnabled(False)
            return
        if self._secret_info is not None:
            pw = self._secret_info.get("password") or ""
            self.pw_edit.setEchoMode(QLineEdit.EchoMode.Normal)
            self.pw_edit.setText(pw or "(open network — no password)")
            self.copy_pw.setEnabled(bool(pw))
            return
        self.show_pw.setEnabled(False)

        def got(res, err):
            if sip.isdeleted(self) or not self.isVisible():
                return
            self.show_pw.setEnabled(self.ctl.gate is None)
            if err is not None:
                self.show_pw.blockSignals(True)
                self.show_pw.setChecked(False)
                self.show_pw.blockSignals(False)
                dialogs.error(self, "Show Wi-Fi password", err)
                return
            self._secret_info = res
            pw = res.get("password") or ""
            self.pw_edit.setEchoMode(QLineEdit.EchoMode.Normal)
            self.pw_edit.setText(pw or "(open network — no password)")
            self.copy_pw.setEnabled(bool(pw))
        self.ctl.run(actions.wifi_password, self.ctl.client, self.prof["path"], done=got)

    def _copy_pw(self):
        if self._secret_info and self._secret_info.get("password"):
            QGuiApplication.clipboard().setText(self._secret_info["password"])

    def _show_qr(self):
        if self._secret_info is not None:
            QrDialog(self._secret_info, self).open()
            return
        self.qr_btn.setEnabled(False)

        def got(res, err):
            if sip.isdeleted(self) or not self.isVisible():
                return
            self.qr_btn.setEnabled(self.ctl.gate is None)
            if err is not None:
                dialogs.error(self, "Wi-Fi QR code", err)
                return
            self._secret_info = res
            QrDialog(res, self).open()
        self.ctl.run(actions.wifi_password, self.ctl.client, self.prof["path"], done=got)

    def done(self, r):
        if self.pw_edit is not None:
            self.pw_edit.clear()
        self._secret_info = None
        QDialog.done(self, r)

    def _ok(self):
        c = self.ctl.client
        path = self.prof["path"]
        auto, hidden, metered = self.auto.isChecked(), self.hidden.isChecked(), self.metered.isChecked()
        was = self.prof
        ch = {"connection": {}, "802-11-wireless": {}}
        if auto != was["autoconnect"]:
            ch["connection"]["autoconnect"] = auto
        if metered != (was["metered"] in (K.METERED_YES, K.METERED_GUESS_YES)):
            ch["connection"]["metered"] = K.METERED_YES if metered else K.METERED_NO
        if hidden != bool(was.get("hidden")):
            ch["802-11-wireless"]["hidden"] = hidden
        if self.ps is not None and self.ps.currentData() != was.get("powersave", 0):
            ch["802-11-wireless"]["powersave"] = self.ps.currentData()
        ch = {k: v for k, v in ch.items() if v}
        if not ch:
            self.accept()
            return

        def write():
            p = c.profile(path)
            new = p.changed(ch)
            from .. import journal
            journal.save_backup(p)
            c.update_profile(path, new)
            journal.log("wifi properties", p.id, "saved")
        self.ctl.run(write, done=lambda r, e: dialogs.error(self, "Wi-Fi properties", e) if e else self.accept())


class CountryDialog(QDialog):
    """Country or region for Wi-Fi: every country the hardware setup's helper accepts, the suggested one (from
    the region / time zone) pre-selected, else the one set now. OK hands the code to ON_OK (the helper asks
    the administrator password)."""

    def __init__(self, parent, info, current, on_ok):
        QDialog.__init__(self, parent)
        from .. import regdomain
        self.on_ok = on_ok
        self.setWindowTitle("Country or region for Wi-Fi")
        lay = QVBoxLayout(self)
        lay.addWidget(label("Choose the country this computer is in. Wi-Fi then uses that country's channels and "
                            "signal strength.", None))
        self.combo = QComboBox()
        self.combo.setAccessibleName("Country or region")
        codes = [c for c in info.get("countries", []) if c != regdomain.WORLD]
        rows = sorted(((regdomain.country_name(c), c) for c in codes), key=lambda r: r[0].lower())
        self.combo.addItem("World rules (no country) (00)", regdomain.WORLD)
        for name, c in rows:
            self.combo.addItem("%s (%s)" % (name, c), c)
        derived = (info.get("derived") or {}).get("country")
        pick = derived or info.get("configured") or current
        i = self.combo.findData(pick) if pick else -1
        self.combo.setCurrentIndex(i if i >= 0 else 0)
        lay.addWidget(self.combo)
        if derived:
            self.suggest = label("Suggested from your region and time zone: %s (%s)." % (
                regdomain.country_name(derived), derived), "dim")
        else:
            self.suggest = label("No country could be found from your region and time zone.", "dim")
        lay.addWidget(self.suggest)
        if info.get("configured"):
            lay.addWidget(label("Set now: %s (%s)." % (regdomain.country_name(info["configured"]), info["configured"]),
                                "dim"))
        lay.addWidget(label(regdomain.CHANGE_HOW, "dim"))
        row = QHBoxLayout()
        row.addStretch(1)
        self.ok, cancel = QPushButton("OK"), QPushButton("Cancel")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self._ok)
        cancel.clicked.connect(self.reject)
        row.addWidget(self.ok)
        row.addWidget(cancel)
        lay.addLayout(row)

    def _ok(self):
        code = self.combo.currentData()
        self.accept()
        self.on_ok(code)
