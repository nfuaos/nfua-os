"""Network Settings: the settings-style main window. Left: Status, Ethernet, Wi-Fi, Airplane mode."""
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow, QPushButton,
                             QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from .. import NAME, actions, appicon, ipconf, linkinfo, model, regdomain, wifi
from .. import consts as K
from . import dialogs, look
from .widgets import Banner, Card, Switch, label, link

PAGES = (("status", "Status", "network.nav-status"), ("ethernet", "Ethernet", "network.nav-ethernet"),
         ("wifi", "Wi-Fi", "network.nav-wifi"), ("airplane", "Airplane mode", "network.nav-airplane"),
         ("hotspot", "Mobile hotspot", "network.nav-hotspot"), ("vpn", "VPN", "network.nav-vpn"),
         ("proxy", "Proxy", "network.nav-proxy"))


def scroll_page(inner):
    sc = QScrollArea()
    sc.setObjectName("pageScroll")
    sc.setWidgetResizable(True)
    sc.setFrameShape(QScrollArea.Shape.NoFrame)
    inner.setObjectName("pageInner")
    sc.setWidget(inner)
    return sc


class Page(QWidget):
    def __init__(self, shell, title):
        QWidget.__init__(self)
        self.shell, self.ctl = shell, shell.ctl
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(24, 16, 24, 16)
        self.lay.setSpacing(8)
        self.title = label(title, "pageTitle")
        self.lay.addWidget(self.title)

    def refresh(self):
        pass


class StatusPage(Page):
    def __init__(self, shell):
        Page.__init__(self, shell, "Status")
        self.lay.addWidget(label("Network status", "sectionTitle"))
        pic = QHBoxLayout()
        self.pc, self.mid, self.net = QLabel(), QLabel(), QLabel()
        self.line1, self.line2 = QLabel("———"), QLabel("———")
        for w in (self.pc, self.line1, self.mid, self.line2, self.net):
            pic.addWidget(w)
        pic.addStretch(1)
        self.lay.addLayout(pic)
        self.state = label("", "bigState")
        self.lay.addWidget(self.state)
        self.sub = label("", "dim")
        self.lay.addWidget(self.sub)
        self.card = Card("network.adapter-ethernet", "", "")
        self.card.clicked.connect(self._props)
        self.lay.addWidget(self.card)
        row = QHBoxLayout()
        self.props_btn = QPushButton("&Properties")
        self.props_btn.clicked.connect(self._props)
        self.copy_ip_btn = QPushButton("Copy &local IP")
        self.copy_ip_btn.clicked.connect(self._copy_local_ip)
        self.ip_note = label("", "dim")
        row.addWidget(self.props_btn)
        row.addWidget(self.copy_ip_btn)
        row.addWidget(self.ip_note)
        row.addStretch(1)
        self.lay.addLayout(row)
        self.lay.addSpacing(10)
        self.lay.addWidget(label("Change your network settings", "sectionTitle"))
        self.adapters = link("Change adapter options")
        self.adapters.clicked.connect(self.shell.open_adapters)
        self.lay.addWidget(self.adapters)
        self.lay.addWidget(label("View network adapters and change connection settings.", "dim"))
        self.hw = link("View hardware and connection properties")
        self.hw.clicked.connect(self.shell.open_overview)
        self.lay.addWidget(self.hw)
        self.trouble = link("Network troubleshooter")
        self.trouble.clicked.connect(lambda: self.shell.open_diagnose(self._primary()))
        self.lay.addWidget(self.trouble)
        self.lay.addWidget(label("Find and explain network problems (checks only, nothing is changed).", "dim"))
        self.reset = link("Network reset")
        self.reset.clicked.connect(self.shell.open_reset)
        self.lay.addWidget(self.reset)
        self.lay.addWidget(label("Delete every saved connection and start fresh (with a saved copy and a way back).", "dim"))
        self.lay.addStretch(1)

    def _primary(self):
        s = self.ctl.snap
        d = next((d for d in s["devices"] if d.get("primary")), None)
        if d is None:
            d = next((d for d in model.visible_devices(s) if d["state"] == K.ACTIVATED), None)
        return d

    def _props(self):
        d = self._primary()
        if d and d.get("connection"):
            self.shell.open_properties(d["connection"])

    def _copy_local_ip(self):
        ip = model.local_ip(self.ctl.snap)
        if ip:
            QGuiApplication.clipboard().setText(ip)
            self.ip_note.setText("Copied %s" % ip)

    def refresh(self):
        s = self.ctl.snap
        d = self._primary()
        self.pc.setPixmap(look.pixmap("network.status-pc", 48, "text"))
        self.mid_slot = look.link_slot(d if s["running"] else None, s["connectivity"])
        self.mid.setPixmap(look.pixmap(self.mid_slot, 32, "text"))
        inet = s["running"] and s["connectivity"] == K.CONN_FULL and d is not None
        self.net.setPixmap(look.pixmap("network.status-internet" if inet else "network.status-no-internet", 48,
                                       "accent" if inet else "dim"))
        self.line2.setVisible(True)
        if not s["running"]:
            self.state.setText("NetworkManager is not running")
            self.sub.setText("The network service of this computer is stopped, so nothing can be shown or changed.")
        elif d is None:
            self.state.setText("You're not connected")
            self.sub.setText("No network connection is in use. Plug in a cable or pick a Wi-Fi network.")
        elif s["connectivity"] == K.CONN_FULL or s["connectivity"] == K.CONN_UNKNOWN:
            self.state.setText("You're connected to the Internet" if s["connectivity"] == K.CONN_FULL else "You're connected")
            self.sub.setText("If you have a limited data plan, you can make this network a metered connection or "
                             "change other properties.")
        elif s["connectivity"] == K.CONN_PORTAL:
            self.state.setText("Sign in to this network")
            self.sub.setText("A sign-in page stands between this network and the Internet: open a web browser.")
        else:
            self.state.setText("No Internet access")
            self.sub.setText("This computer is on a network, but the Internet does not answer through it.")
        self.card.setVisible(d is not None)
        self.props_btn.setVisible(d is not None)
        ip = model.local_ip(s) if s["running"] else ""
        self.copy_ip_btn.setVisible(bool(ip))
        self.ip_note.setVisible(bool(ip))
        if not ip:
            self.ip_note.setText("")
        if d is not None:
            st = d.get("stats") or {}
            used = (st.get("rx_bytes") or 0) + (st.get("tx_bytes") or 0)
            from nfua_common import fmt
            self.card.set(look.adapter_slot(d, s["connectivity"]), "%s\n%s" % (model.kind_word(d["kind"]), d.get("connection_id") or d["iface"]),
                          "%s used since the adapter started" % fmt.size(used))
        self.trouble.setEnabled(s["running"])
        self.reset.setEnabled(s["running"])


class EthernetPage(Page):
    def __init__(self, shell):
        Page.__init__(self, shell, "Ethernet")
        self.stack = QStackedWidget()
        self.lay.addWidget(self.stack, 1)
        # list
        self.list_w = QWidget()
        self.list_l = QVBoxLayout(self.list_w)
        self.list_l.setContentsMargins(0, 0, 0, 0)
        self.cards = {}
        self.none = label("No Ethernet adapter was found on this computer.", "dim")
        self.list_l.addWidget(self.none)
        self.cards_l = QVBoxLayout()
        self.list_l.addLayout(self.cards_l)
        self.list_l.addSpacing(8)
        self.list_l.addWidget(label("Related settings", "sectionTitle"))
        a = link("Change adapter options")
        a.clicked.connect(self.shell.open_adapters)
        self.list_l.addWidget(a)
        self.list_l.addStretch(1)
        self.stack.addWidget(self.list_w)
        # detail
        self.det = QWidget()
        dl = QVBoxLayout(self.det)
        dl.setContentsMargins(0, 0, 0, 0)
        back = link("‹ All Ethernet adapters")
        back.clicked.connect(lambda: self.show_device(None))
        dl.addWidget(back)
        self.det_title = label("", "sectionTitle")
        dl.addWidget(self.det_title)
        dl.addWidget(label("Metered connection", "sectionTitle"))
        dl.addWidget(label("If you have a limited data plan and want more control over data usage, make this "
                           "connection a metered network.", "dim"))
        self.metered = Switch()
        self.metered.setAccessibleName("Set as metered connection")
        self.metered.clicked.connect(self._metered)
        dl.addWidget(self.metered)
        dl.addSpacing(6)
        dl.addWidget(label("IP settings", "sectionTitle"))
        self.ip_text = label("", None)
        dl.addWidget(self.ip_text)
        row = QHBoxLayout()
        self.edit4 = QPushButton("Edit IPv&4…")
        self.edit6 = QPushButton("Edit IPv&6…")
        self.edit4.clicked.connect(lambda: self._edit(4))
        self.edit6.clicked.connect(lambda: self._edit(6))
        row.addWidget(self.edit4)
        row.addWidget(self.edit6)
        row.addStretch(1)
        dl.addLayout(row)
        dl.addSpacing(6)
        dl.addWidget(label("Properties", "sectionTitle"))
        self.props_text = label("", None)
        self.props_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        dl.addWidget(self.props_text)
        row2 = QHBoxLayout()
        self.copy = QPushButton("&Copy")
        self.copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.props_text.text()))
        self.copy_ip = QPushButton("Copy local &IP")
        self.copy_ip.clicked.connect(self._copy_ip)
        self.more = QPushButton("&Advanced properties…")
        self.more.clicked.connect(self._advanced)
        row2.addWidget(self.copy)
        row2.addWidget(self.copy_ip)
        row2.addWidget(self.more)
        row2.addStretch(1)
        dl.addLayout(row2)
        dl.addStretch(1)
        self.stack.addWidget(self.det)
        self.current = None

    def show_device(self, iface):
        self.current = iface
        self.stack.setCurrentIndex(1 if iface else 0)
        self.refresh()

    def _dev(self):
        return self.ctl.device(self.current)

    def _metered(self):
        """The switch works on the adapter's profile, the same one refresh() shows and enables it for (it used
        d["connection"], set only while connected: on an unplugged adapter the click did nothing and the
        switch stayed flipped); a refusal puts the switch back."""
        d = self._dev()
        path = model.profile_for_device(self.ctl.snap, d) if d else None
        if not path:
            self.refresh()
            return
        on = self.metered.isChecked()
        self.ctl.run(actions.set_metered, self.ctl.client, path, on,
                     done=lambda r, e: e and (self.refresh(), dialogs.error(self, "Metered connection", e)))

    def _edit(self, fam):
        path = model.profile_for_device(self.ctl.snap, self._dev())
        if path:
            self.shell.open_ip(path, fam)

    def _advanced(self):
        path = model.profile_for_device(self.ctl.snap, self._dev())
        if path:
            self.shell.open_properties(path)

    def _device_ip(self, d):
        return model.device_ip(d)

    def _copy_ip(self):
        ip = self._device_ip(self._dev())
        if ip:
            QGuiApplication.clipboard().setText(ip)

    def refresh(self):
        s = self.ctl.snap
        eths = [d for d in s["devices"] if d["kind"] == "ethernet"]
        self.none.setVisible(not eths)
        seen = set()
        for d in eths:
            c = self.cards.get(d["iface"])
            if c is None:
                c = Card(look.adapter_slot(d), "", "")
                c.clicked.connect(lambda i=d["iface"]: self.show_device(i))
                self.cards[d["iface"]] = c
                self.cards_l.addWidget(c)
            name = d.get("connection_id") or d["iface"]
            c.set(look.adapter_slot(d), name, model.device_state_text(d) if d["state"] != K.ACTIVATED else
                  "Connected" + (", " + model.speed_text(d.get("speed")) if d.get("speed") else ""))
            seen.add(d["iface"])
        for i in list(self.cards):
            if i not in seen:
                self.cards.pop(i).deleteLater()
        d = self._dev()
        if self.current and d is None:
            self.show_device(None)
            return
        if d is None:
            return
        path = model.profile_for_device(s, d)
        prof = model.find_profile(s, path) if path else None
        self.det_title.setText(look.amp(d.get("connection_id") or (prof["id"] if prof else d["iface"])))
        ro = self.ctl.gate is not None or prof is None
        self.metered.setEnabled(not ro)
        self.metered.blockSignals(True)
        self.metered.setChecked(bool(prof and prof["metered"] in (K.METERED_YES, K.METERED_GUESS_YES)))
        self.metered.blockSignals(False)
        self.edit4.setEnabled(prof is not None)
        self.edit6.setEnabled(prof is not None)
        self.more.setEnabled(prof is not None)
        ip = self._device_ip(d)
        self.copy_ip.setEnabled(bool(ip))
        self.copy_ip.setText("Copy local &IP (%s)" % ip if ip else "Copy local &IP")
        if prof:
            a4, d4 = ipconf.summary(prof["ipv4"], 4)
            a6, d6 = ipconf.summary(prof["ipv6"], 6)
            self.ip_text.setText("IPv4 assignment: %s\nIPv4 DNS server assignment: %s\nIPv6 assignment: %s" % (a4, d4, a6))
        else:
            self.ip_text.setText("No connection profile for this adapter.")
        self.props_text.setText(adapter_properties(d))


def adapter_properties(d):
    rows = []
    sp = model.speed_text(d.get("speed"))
    if d["kind"] == "ethernet":
        rows.append(("Link speed (Receive/Transmit)", "%s/%s" % (sp, sp) if sp else "Not connected"))
        if d.get("duplex"):
            rows.append(("Duplex", d["duplex"].capitalize()))
    elif d["kind"] == "wifi" and sp:
        rows.append(("Link speed", sp))
    for a, p in d["ip6"]["addresses"]:
        import ipaddress
        rows.append(("Link-local IPv6 address" if ipaddress.ip_address(a).is_link_local else "IPv6 address", "%s/%d" % (a, p)))
    if d["ip6"]["dns"]:
        rows.append(("IPv6 DNS servers", ", ".join(d["ip6"]["dns"])))
    for a, p in d["ip4"]["addresses"]:
        rows.append(("IPv4 address", "%s (%s)" % (a, model.prefix_to_mask(p))))
    if d["ip4"]["gateway"]:
        rows.append(("IPv4 default gateway", d["ip4"]["gateway"]))
    if d["ip4"]["dns"]:
        rows.append(("IPv4 DNS servers", ", ".join(d["ip4"]["dns"])))
    if d.get("description"):
        rows.append(("Description", d["description"]))
    if d.get("driver"):
        rows.append(("Driver", d["driver"]))
    rows.append(("Physical address (MAC)", d.get("hw") or ""))
    rows.append(("Interface", d["iface"]))
    return "\n".join("%s:  %s" % r for r in rows)


class WifiPage(Page):
    def __init__(self, shell):
        Page.__init__(self, shell, "Wi-Fi")
        self.none = label("No Wi-Fi adapter was found on this computer.", "dim")
        self.lay.addWidget(self.none)
        self.switch = Switch()
        self.switch.setAccessibleName("Wi-Fi")
        self.switch.clicked.connect(self._switch)
        self.lay.addWidget(self.switch)
        self.hw_note = label("", "dim")
        self.lay.addWidget(self.hw_note)
        from .wifiui import WifiList
        self.list = WifiList(shell)
        self.lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.known = link("Manage known networks")
        self.known.clicked.connect(self.shell.open_known)
        self.hidden = link("Hidden network…")
        self.hidden.clicked.connect(self.list.start_hidden)
        self.hwprops = link("Hardware properties")
        self.hwprops.clicked.connect(self._hw)
        row.addWidget(self.known)
        row.addWidget(self.hidden)
        row.addWidget(self.hwprops)
        row.addStretch(1)
        self.lay.addLayout(row)
        # power saving of the network in use (802-11-wireless.powersave) and the country's Wi-Fi rules (read-only)
        self.adapter_box = QWidget()
        al = QVBoxLayout(self.adapter_box)
        al.setContentsMargins(0, 6, 0, 0)
        al.setSpacing(6)
        al.addWidget(label("Power saving", "sectionTitle"))
        al.addWidget(label(wifi.POWERSAVE_WHY, "dim"))
        self.ps_for = label("", None)
        al.addWidget(self.ps_for)
        prow = QHBoxLayout()
        self.ps = QComboBox()
        self.ps.setAccessibleName("Wi-Fi power saving")
        self.ps.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.ps.activated.connect(self._powersave)
        prow.addWidget(self.ps)
        prow.addStretch(1)
        al.addLayout(prow)
        self.ps_note = label(wifi.POWERSAVE_WHEN, "dim")
        al.addWidget(self.ps_note)
        al.addSpacing(6)
        al.addWidget(label("Country or region for Wi-Fi", "sectionTitle"))
        self.reg_text = label("", None)
        self.reg_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        al.addWidget(self.reg_text)
        al.addWidget(label("Why it matters: " + regdomain.WORLD_WHY, "dim"))
        rrow = QHBoxLayout()
        self.reg_change = QPushButton("Change…")
        self.reg_change.setEnabled(False)                  # until the hardware setup's helper is found
        self.reg_change.setToolTip(regdomain.CHANGE_NEEDS_HELPER)
        self.reg_change.clicked.connect(self._change_country)
        rrow.addWidget(self.reg_change)
        rrow.addStretch(1)
        al.addLayout(rrow)
        self.reg_note = label(regdomain.CHANGE_NEEDS_HELPER, "dim")
        al.addWidget(self.reg_note)
        self.reg_helper = False
        self.country_dlg = None
        self.lay.addWidget(self.adapter_box)
        self.reg = None
        self._reg_key = None
        self.ps_profile = None

    def _dev(self):
        return next((d for d in self.ctl.snap["devices"] if d["kind"] == "wifi"), None)

    def _ps_profile(self, d):
        """The Wi-Fi profile in use on the adapter (not the hotspot): power saving belongs to a network."""
        if not d or not d.get("connection"):
            return None
        p = model.find_profile(self.ctl.snap, d["connection"])
        return p if p and p["kind"] == "wifi" and not p.get("hotspot") else None

    def _powersave(self, _idx=None):
        p = self.ps_profile
        val = self.ps.currentData()
        if p is None or val is None or val == p.get("powersave", 0):
            return
        self.ctl.run(actions.set_wifi_powersave, self.ctl.client, p["path"], val,
                     done=lambda r, e: (e and dialogs.error(self, "Wi-Fi power saving", e)) or self.refresh())

    def _read_reg(self, d):
        """Read the regulatory domain again only when the adapter's state changes (connecting may bring the
        router's country); never without a Wi-Fi adapter."""
        key = (d["iface"], d["state"])
        if key != self._reg_key:
            self._reg_key = key
            self.reg = regdomain.read()
            self.reg_helper = regdomain.helper_ready(self.ctl.client)
        return self.reg

    def _reg_controls(self):
        """Change… is usable with the hardware setup's helper and no gate; the text below says why not."""
        why = None if self.reg_helper else regdomain.CHANGE_NEEDS_HELPER
        if why is None and self.ctl.gate is not None:
            why = self.ctl.gate
        self.reg_change.setEnabled(why is None)
        self.reg_change.setToolTip(why or regdomain.CHANGE_HOW)
        self.reg_note.setText(why or regdomain.CHANGE_HOW)

    def _change_country(self):
        def got(info, err):
            if err is not None:
                dialogs.error(self, "Wi-Fi country", err)
                return
            from .wifiui import CountryDialog
            self.country_dlg = CountryDialog(self, info, (self.reg or {}).get("country"), self._set_country)
            self.country_dlg.open()
        self.ctl.run(regdomain.helper_info, self.ctl.client, done=got)

    def _set_country(self, code):
        def done(res, err):
            self._reg_key = None                         # read the country again
            if err is not None:
                dialogs.error(self, "Wi-Fi country", err)
            else:
                name = regdomain.country_name(res.get("applied"))
                dialogs.info(self, "Wi-Fi country", "The Wi-Fi country is now %s (%s): %s." % (
                    name, res.get("applied"), res.get("detail") or "done"))
            self.refresh()
        self.ctl.run(regdomain.set_country, self.ctl.client, code, done=done)

    def _switch(self):
        on = self.switch.isChecked()
        s = self.ctl.snap
        prim = next((d for d in s["devices"] if d.get("primary")), None)
        tier = "red" if (not on and prim and prim["kind"] == "wifi") else "none"

        def go(ok):
            if not ok:
                self.refresh()
                return
            self.ctl.run(actions.set_wifi, self.ctl.client, on, done=lambda r, e: e and dialogs.error(self, "Wi-Fi", e))
        dialogs.confirm(self, tier, "Turn Wi-Fi off?",
                        "Wi-Fi carries this computer's connection \"%s\": it goes offline until Wi-Fi is turned on "
                        "again." % (prim.get("connection_id") if prim else ""), "Turn off", then=go)

    def _hw(self):
        d = self._dev()
        if d:
            self.shell.open_status(d["iface"])

    def refresh(self):
        s = self.ctl.snap
        d = self._dev()
        has = d is not None
        self.none.setVisible(not has)
        for w in (self.switch, self.list, self.hidden, self.hwprops):
            w.setVisible(has)
        self.known.setVisible(has or any(p["kind"] == "wifi" for p in s["profiles"]))
        self.switch.blockSignals(True)
        self.switch.setChecked(bool(s["wireless"]["enabled"]))
        self.switch.blockSignals(False)
        self.switch.setEnabled(has and self.ctl.gate is None and s["wireless"]["hardware"])
        self.hw_note.setVisible(has and not s["wireless"]["hardware"])
        self.hw_note.setText("The Wi-Fi radio is turned off by a switch or key on the computer.")
        self.list.refresh()
        self.adapter_box.setVisible(has)
        if not has:
            return
        p = self.ps_profile = self._ps_profile(d)
        cur = p.get("powersave", 0) if p else wifi.PS_DEFAULT
        self.ps.blockSignals(True)
        self.ps.clear()
        for v, text in wifi.powersave_items(cur):
            self.ps.addItem(text, v)
        self.ps.setCurrentIndex(self.ps.findData(cur))
        self.ps.blockSignals(False)
        self.ps.setVisible(p is not None)
        self.ps_note.setVisible(p is not None)
        self.ps.setEnabled(p is not None and self.ctl.gate is None)
        self.ps_for.setText(("For the network in use, \"%s\":" % p["id"]) if p else
                            "Connect to a network to set its power saving (or open Manage known networks).")
        info = self._read_reg(d)
        self.reg_text.setText("Current: " + regdomain.summary(info))
        self._reg_controls()


class AirplanePage(Page):
    def __init__(self, shell):
        Page.__init__(self, shell, "Airplane mode")
        self.lay.addWidget(label("Turn this on to stop all wireless communication, such as Wi-Fi and mobile "
                                 "broadband.", "dim"))
        self.main = Switch()
        self.main.setAccessibleName("Airplane mode")
        self.main.clicked.connect(self._main)
        self.lay.addWidget(self.main)
        self.lay.addSpacing(8)
        self.lay.addWidget(label("Wireless devices", "sectionTitle"))
        self.wifi_l = label("Wi-Fi", None)
        self.wifi = Switch()
        self.wifi.setAccessibleName("Wi-Fi radio")
        self.wifi.clicked.connect(lambda: self._radio("WirelessEnabled", self.wifi.isChecked()))
        self.wwan_l = label("Mobile broadband", None)
        self.wwan = Switch()
        self.wwan.setAccessibleName("Mobile broadband radio")
        self.wwan.clicked.connect(lambda: self._radio("WwanEnabled", self.wwan.isChecked()))
        for w in (self.wifi_l, self.wifi, self.wwan_l, self.wwan):
            self.lay.addWidget(w)
        self.note = label("", "dim")
        self.lay.addWidget(self.note)
        self.lay.addStretch(1)

    def _main(self):
        on = self.main.isChecked()
        tier, why = actions.airplane_tier(self.ctl.snap) if on else ("none", "")

        def go(ok):
            if not ok:
                self.refresh()
                return
            self.ctl.run(actions.set_airplane, self.ctl.client, on,
                         done=lambda r, e: e and dialogs.error(self, "Airplane mode", e))
        dialogs.confirm(self, tier, "Turn on airplane mode?", why, "Turn on", then=go)

    def _radio(self, which, on):
        """The Wi-Fi / mobile broadband switch: switching off the radio that carries this computer's connection
        warns first (red, like airplane mode: it used to go off without a word); No puts the switch back."""
        tier, why = actions.radio_tier(self.ctl.snap, which, on)

        def go(ok):
            if not ok:
                self.refresh()
                return
            self.ctl.run(actions.set_radio, self.ctl.client, which, on,
                         done=lambda r, e: e and (self.refresh(), dialogs.error(self, "Airplane mode", e)))
        return dialogs.confirm(self, tier, "Turn off %s?" % ("Wi-Fi" if which == "WirelessEnabled" else
                                                              "mobile broadband"), why, "Turn off", then=go)

    def refresh(self):
        s = self.ctl.snap
        ro = self.ctl.gate is not None or not s["running"]
        for sw, val in ((self.main, actions.airplane_on(s) if s["running"] else False),
                        (self.wifi, s["wireless"]["enabled"]), (self.wwan, s["wwan"]["enabled"])):
            sw.blockSignals(True)
            sw.setChecked(bool(val))
            sw.blockSignals(False)
            sw.setEnabled(not ro)
        has_wifi = any(d["kind"] == "wifi" for d in s["devices"])
        has_wwan = any(d["kind"] == "modem" for d in s["devices"]) or s["wwan"]["hardware"]
        self.wifi_l.setVisible(has_wifi)
        self.wifi.setVisible(has_wifi)
        self.wwan_l.setVisible(has_wwan)
        self.wwan.setVisible(has_wwan)
        notes = []
        if not has_wifi and not has_wwan:
            notes.append("This computer has no wireless adapter that NetworkManager switches; airplane mode changes "
                         "nothing it uses.")
        if has_wifi and not s["wireless"]["hardware"]:
            notes.append("The Wi-Fi radio is off by a hardware switch or key.")
        self.note.setText(" ".join(notes))
        self.note.setVisible(bool(notes))


class MainWindow(QMainWindow):
    def __init__(self, shell, page="status"):
        QMainWindow.__init__(self)
        self.shell, self.ctl = shell, shell.ctl
        self.setWindowTitle(NAME)
        self.setObjectName("nfuaNetworkMain")
        self.setWindowIcon(appicon.icon())
        body = QWidget()
        outer = QVBoxLayout(body)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.banner = Banner()
        outer.addWidget(self.banner)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        nav = QWidget()
        nav.setObjectName("nav")
        nl = QVBoxLayout(nav)
        nl.setContentsMargins(0, 12, 0, 0)
        head = label("Network && Internet", "sectionTitle")      # && = one "&" (labels take access keys)
        head.setContentsMargins(12, 0, 12, 6)
        nl.addWidget(head)
        self.nav = QListWidget()
        self.nav.setObjectName("navList")
        for key, text, slot in PAGES:
            it = QListWidgetItem(look.icon(slot, "text", sizes=[16]), text)
            it.setData(Qt.ItemDataRole.UserRole, key)
            self.nav.addItem(it)
        nl.addWidget(self.nav, 1)
        nav.setFixedWidth(210)
        row.addWidget(nav)
        self.stack = QStackedWidget()
        self.stack.setObjectName("page")
        self.pages = {"status": StatusPage(shell), "ethernet": EthernetPage(shell), "wifi": WifiPage(shell),
                      "airplane": AirplanePage(shell), "hotspot": HotspotPage(shell), "vpn": VpnPage(shell),
                      "proxy": ProxyPage(shell)}
        for key, _t, _s in PAGES:
            self.stack.addWidget(scroll_page(self.pages[key]))
        row.addWidget(self.stack, 1)
        outer.addLayout(row, 1)
        self.setCentralWidget(body)
        self.nav.currentRowChanged.connect(self._go)
        self.resize(860, 600)
        self.ctl.changed.connect(self.refresh)
        self.set_page(page)
        self.refresh()

    def set_page(self, page):
        keys = [k for k, _t, _s in PAGES]
        self.nav.setCurrentRow(keys.index(page) if page in keys else 0)

    def page(self):
        return PAGES[self.nav.currentRow()][0]

    def _go(self, row):
        self.stack.setCurrentIndex(max(0, row))
        self.refresh()
        vpn_page = self.pages.get("vpn")
        if vpn_page is not None and hasattr(vpn_page, "list"):
            vpn_page.list.set_page_active(self.page() == "vpn")

    def refresh(self):
        s = self.ctl.snap
        if getattr(self, "_gen", None) != look.GENERATION[0]:
            self._gen = look.GENERATION[0]
            for i, (_k, _t, slot) in enumerate(PAGES):
                self.nav.item(i).setIcon(look.icon(slot, "text", sizes=[16]))
            self.setWindowIcon(appicon.icon())
        if not s["running"]:
            self.banner.set("NetworkManager is not running: nothing can be shown or changed. (%s)" % (s.get("error") or ""))
        elif self.ctl.gate:
            self.banner.set(self.ctl.gate)
        else:
            self.banner.set("")
        self.pages[self.page()].refresh()


def overview_text(snap):
    """'View hardware and connection properties': every adapter as text."""
    out = []
    for d in model.visible_devices(snap, show_hidden=False):
        out.append("Name:  %s" % (d.get("connection_id") or d["iface"]))
        out.append("Kind:  %s" % model.kind_word(d["kind"]))
        out.append("State:  %s" % model.device_state_text(d))
        if d.get("age") is not None and d["state"] == K.ACTIVATED:
            out.append("Duration:  %s" % linkinfo.duration_text(d["age"]))
        out.append(adapter_properties(d))
        out.append("")
    return "\n".join(out) if out else "No network adapters."


class ProxyPage(Page):
    """Proxy for the whole session: a setup script or a proxy server (GSettings + sign-in variables)."""

    def __init__(self, shell):
        Page.__init__(self, shell, "Proxy")
        from PyQt6.QtWidgets import QCheckBox, QLineEdit, QPlainTextEdit
        from .. import proxy
        self.proxy = proxy
        self.lay.addWidget(label("Automatic proxy setup", "sectionTitle"))
        self.lay.addWidget(label("A setup script (PAC file) from the network tells programs which proxy to use.", "dim"))
        self.auto = Switch()
        self.auto.setAccessibleName("Use setup script")
        self.lay.addWidget(label("Use setup script", None))
        self.lay.addWidget(self.auto)
        self.lay.addWidget(label("Script address", None))
        self.script = QLineEdit()
        self.script.setAccessibleName("Script address")
        self.script.setPlaceholderText("http://proxy.example/proxy.pac")
        self.lay.addWidget(self.script)
        self.script_err = label("", "fieldError")
        self.lay.addWidget(self.script_err)
        self.lay.addSpacing(8)
        self.lay.addWidget(label("Manual proxy setup", "sectionTitle"))
        self.lay.addWidget(label("Send web and file transfers through a proxy server.", "dim"))
        self.lay.addWidget(label("Use a proxy server", None))
        self.manual = Switch()
        self.manual.setAccessibleName("Use a proxy server")
        self.lay.addWidget(self.manual)
        row = QHBoxLayout()
        col1, col2 = QVBoxLayout(), QVBoxLayout()
        col1.addWidget(label("Address", None))
        self.host = QLineEdit()
        self.host.setAccessibleName("Proxy address")
        self.host.setPlaceholderText("proxy.example")
        col1.addWidget(self.host)
        col2.addWidget(label("Port", None))
        self.port = QLineEdit()
        self.port.setAccessibleName("Proxy port")
        self.port.setMaximumWidth(90)
        col2.addWidget(self.port)
        row.addLayout(col1, 1)
        row.addLayout(col2)
        self.lay.addLayout(row)
        self.host_err = label("", "fieldError")
        self.lay.addWidget(self.host_err)
        self.lay.addWidget(label("Go straight, without the proxy, to these addresses (separate them with semicolons):", None))
        self.bypass = QPlainTextEdit()
        self.bypass.setAccessibleName("Addresses without the proxy")
        self.bypass.setMaximumHeight(60)
        self.lay.addWidget(self.bypass)
        self.bypass_err = label("", "fieldError")
        self.lay.addWidget(self.bypass_err)
        self.local = QCheckBox("Don't use the proxy server for &local (intranet) addresses")
        self.lay.addWidget(self.local)
        row2 = QHBoxLayout()
        self.save = QPushButton("&Save")
        self.save.clicked.connect(self._save)
        row2.addWidget(self.save)
        self.undo = link("Restore the previous proxy settings")
        self.undo.clicked.connect(self._undo)
        row2.addWidget(self.undo)
        row2.addStretch(1)
        self.lay.addLayout(row2)
        self.note = label("Web browsers and command-line programs read the proxy when you sign in: sign out and in "
                          "again after a change. A setup script reaches only programs that ask the desktop.", "dim")
        self.lay.addWidget(self.note)
        self.status = label("", "dim")
        self.lay.addWidget(self.status)
        self.lay.addStretch(1)
        self.script.textChanged.connect(lambda _t: self.script_err.setText(""))
        self.host.textChanged.connect(lambda _t: self.host_err.setText(""))
        self.port.textChanged.connect(lambda _t: self.host_err.setText(""))
        self.bypass.textChanged.connect(lambda: self.bypass_err.setText(""))
        self.auto.clicked.connect(lambda: self._exclusive(self.auto))
        self.manual.clicked.connect(lambda: self._exclusive(self.manual))
        self._loaded = False

    def _exclusive(self, which):
        if which.isChecked():
            (self.manual if which is self.auto else self.auto).setChecked(False)
        self._enable()

    def _enable(self):
        ro = self.ctl.gate is not None
        for w in (self.auto, self.manual, self.local, self.save):
            w.setEnabled(not ro)
        self.script.setEnabled(not ro and self.auto.isChecked())
        for w in (self.host, self.port, self.bypass):
            w.setEnabled(not ro and self.manual.isChecked())
        self.local.setEnabled(not ro and self.manual.isChecked())

    def load(self):
        cfg = self.proxy.read()
        self.auto.setChecked(cfg["mode"] == "auto")
        self.manual.setChecked(cfg["mode"] == "manual")
        self.script.setText(cfg["script"])
        self.host.setText(cfg["host"])
        self.port.setText(str(cfg["port"] or ""))
        self.bypass.setPlainText("; ".join(cfg["bypass"]))
        self.local.setChecked(cfg["bypass_local"])
        self._loaded = True
        self._enable()

    def form(self):
        mode = "auto" if self.auto.isChecked() else "manual" if self.manual.isChecked() else "none"
        port = self.port.text().strip()
        return {"mode": mode, "script": self.script.text().strip(), "host": self.host.text().strip(),
                "port": int(port) if port.isdigit() else port, "bypass_local": self.local.isChecked(),
                "bypass": [b.strip() for b in self.bypass.toPlainText().replace(",", ";").split(";") if b.strip()]}

    def _save(self):
        cfg = self.form()
        probs = self.proxy.check(cfg)
        self.script_err.setText(next((t for f, t in probs if f == "script"), ""))
        self.host_err.setText(" ".join(t for f, t in probs if f in ("host", "port")))
        self.bypass_err.setText(" ".join(t for f, t in probs if f.startswith("bypass")))
        if probs:
            return
        pl = self.proxy.plan(cfg)
        if not pl["changes"]:
            self.status.setText("Nothing changed.")
            return
        details = "\n".join("%s: %s → %s" % c for c in pl["changes"])

        def go(ok):
            if not ok:
                return

            def done(r, e):
                if e is not None:
                    dialogs.error(self, "Proxy", e)
                    return
                self.status.setText("Saved. Sign out and in again so every program uses it.")
                self.load()
            self.ctl.run(self.proxy.write, cfg, done=done)
        tier = "yellow" if cfg["mode"] != "none" else "none"
        dialogs.confirm(self, tier, "Use this proxy?", "A wrong proxy stops web pages and downloads from working "
                        "until it is fixed here. The previous settings are saved and can be restored.", "Save",
                        details=details, then=go)

    def _undo(self):
        b = self.proxy.backups()
        if not b:
            return

        def go(ok):
            if ok:
                self.ctl.run(self.proxy.undo, b[0][0], done=lambda r, e: dialogs.error(self, "Proxy", e) if e else
                             (self.status.setText("The previous proxy settings are back."), self.load()))
        from nfua_common import fmt
        dialogs.confirm(self, "yellow", "Restore the proxy settings saved on %s?" % fmt.datetime(b[0][1]),
                        "The proxy settings go back to the copy saved before the last change.", "Restore", then=go)

    def refresh(self):
        try:
            if not self._loaded:
                self.load()
        except Exception as e:          # no schema, no file: the page still opens
            self.status.setText(str(e))
        self.undo.setVisible(bool(self.proxy.backups()) and self.ctl.gate is None)
        self._enable()


class VpnPage(Page):
    def __init__(self, shell):
        Page.__init__(self, shell, "VPN")
        from .vpnui import VpnList
        self.list = VpnList(shell)
        self.lay.addWidget(self.list, 1)

    def refresh(self):
        self.list.refresh()


class HotspotPage(Page):
    """Mobile hotspot: share this computer's Internet connection over its Wi-Fi adapter."""

    def __init__(self, shell):
        Page.__init__(self, shell, "Mobile hotspot")
        from PyQt6.QtWidgets import QTreeWidget
        self.lay.addWidget(label("Share my Internet connection with other devices", None))
        self.switch = Switch()
        self.switch.setAccessibleName("Mobile hotspot")
        self.switch.clicked.connect(self._switch)
        self.lay.addWidget(self.switch)
        self.why = label("", "dim")
        self.lay.addWidget(self.why)
        self.lay.addWidget(label("Share my Internet connection from", "sectionTitle"))
        self.source = label("", None)
        self.lay.addWidget(self.source)
        self.lay.addSpacing(6)
        self.info = label("", None)
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lay.addWidget(self.info)
        row = QHBoxLayout()
        self.show_pw = QPushButton("Show &password")
        self.show_pw.setCheckable(True)
        self.show_pw.toggled.connect(lambda _on: self.refresh())
        self.edit = QPushButton("&Edit")
        self.edit.clicked.connect(self._edit)
        row.addWidget(self.edit)
        row.addWidget(self.show_pw)
        row.addStretch(1)
        self.lay.addLayout(row)
        self.lay.addSpacing(6)
        self.count = label("", "sectionTitle")
        self.lay.addWidget(self.count)
        self.clients = QTreeWidget()
        self.clients.setObjectName("details")
        self.clients.setHeaderLabels(["Device name", "IP address", "Physical address (MAC)"])
        self.clients.setRootIsDecorated(False)
        self.clients.setColumnWidth(0, 200)
        self.clients.setColumnWidth(1, 140)
        self.clients.setMaximumHeight(160)
        self.lay.addWidget(self.clients)
        self.lay.addStretch(1)
        self._pw = ""

    def _state(self):
        return actions.hotspot_state(self.ctl.snap)

    def _switch(self):
        on = self.switch.isChecked()
        st = self._state()
        if not on:
            self.ctl.run(actions.hotspot_off, self.ctl.client, self.ctl.snap,
                         done=lambda r, e: e and dialogs.error(self, "Mobile hotspot", e))
            return
        if st["profile"] is None:
            self.switch.setChecked(False)
            self._edit(then_on=True)
            return
        tier, why = actions.hotspot_tier(self.ctl.snap)

        def go(ok):
            if not ok:
                self.refresh()
                return
            self.ctl.apply_change(self, "Mobile hotspot", actions.hotspot_on, self.ctl.client, self.ctl.snap,
                                  self.ctl.keep_seconds, done=lambda ok2: self.refresh())
        dialogs.confirm(self, tier, "Turn on the mobile hotspot?", why, "Turn on", then=go)

    def _edit(self, then_on=False):
        st = self._state()
        if st["profile"] is not None and getattr(self, "_pw_for", None) != st["profile"]["path"]:
            self._pw_for = st["profile"]["path"]
            self._pw = actions.hotspot_password(self.ctl.client, self.ctl.snap)
        name = (st["profile"] or {}).get("ssid") or ""
        band = (st["profile"] or {}).get("band") or ""
        unreadable = bool(st["profile"] is not None and not self._pw)
        d = HotspotDialog(self, name, self._pw if st["profile"] else "", band, unreadable=unreadable)

        def saved(r):
            if r != QDialog.DialogCode.Accepted:
                return

            def done(res, e):
                if e is not None:
                    dialogs.error(self, "Mobile hotspot", e)
                    return
                self._pw, self._pw_for = "", None
                self.ctl.refresh()
                if then_on:
                    self.switch.setChecked(True)
                    self._switch()
            self.ctl.run(actions.hotspot_save, self.ctl.client, self.ctl.snap, d.name.text().strip(), d.pw.text(),
                         d.band.currentData(), done=done)
        d.finished.connect(saved)
        d.open()
        self._dlg = d

    def refresh(self):
        st = self._state()
        ro = self.ctl.gate is not None
        self.switch.blockSignals(True)
        self.switch.setChecked(st["on"])
        self.switch.blockSignals(False)
        self.switch.setEnabled(not ro and st["capable"] and not st["why"])
        self.why.setText(st["why"])
        self.why.setVisible(bool(st["why"]))
        src = st["share_from"]
        self.source.setText(("%s (%s)" % (src.get("connection_id") or src["iface"], model.kind_word(src["kind"]))) if src
                            else "No Internet connection to share right now.")
        prof = st["profile"]
        if prof is None:
            self._pw, self._pw_for = "", None
        elif getattr(self, "_pw_for", None) != prof["path"]:
            self._pw_for = prof["path"]                  # read once per profile (and again after Edit)
            self._pw = actions.hotspot_password(self.ctl.client, self.ctl.snap)
        pw = self._pw if self.show_pw.isChecked() else ("•" * len(self._pw) if self._pw else "(not readable here)")
        band = dict(wifi.BANDS).get((prof or {}).get("band") or "", "Any available")
        self.info.setText(("Network name: %s\nNetwork password: %s\nNetwork band: %s" % (prof.get("ssid"), pw, band))
                          if prof else "No hotspot is set up yet: Edit gives it a name and a password.")
        self.show_pw.setVisible(prof is not None)
        self.edit.setEnabled(not ro and st["device"] is not None)
        n = len(st["clients"])
        self.count.setText("Devices connected: %d of %d" % (n, K.HOTSPOT_MAX))
        self.count.setVisible(st["on"])
        self.clients.setVisible(st["on"] and n > 0)
        self.clients.clear()
        from PyQt6.QtWidgets import QTreeWidgetItem
        for mac, ip, name in st["clients"]:
            self.clients.addTopLevelItem(QTreeWidgetItem([name or "(no name)", ip, mac]))


class HotspotDialog(QDialog):
    def __init__(self, parent, name, password, band, unreadable=False):
        QDialog.__init__(self, parent)
        from PyQt6.QtWidgets import QComboBox, QFormLayout, QLineEdit
        from .widgets import KeyField
        self.unreadable = bool(unreadable)
        self.setWindowTitle("Edit network info")
        lay = QVBoxLayout(self)
        lay.addWidget(label("Edit network info", "sectionTitle"))
        form = QFormLayout()
        self.name = QLineEdit(name or self.default_name())
        self.name.setAccessibleName("Network name")
        self.pw = KeyField()
        if self.unreadable and not password:
            self.pw.edit.setPlaceholderText("Leave blank to keep current password")
        else:
            self.pw.edit.setText(password or wifi.random_password())
        self.band = QComboBox()
        for key, text in wifi.BANDS:
            self.band.addItem(text, key)
        self.band.setCurrentIndex(max(0, self.band.findData(band)))
        form.addRow("Network &name:", self.name)
        form.addRow("Network &password (at least 8 characters):", self.pw)
        form.addRow("Network &band:", self.band)
        lay.addLayout(form)
        self.err = label("", "fieldError")
        lay.addWidget(self.err)
        row = QHBoxLayout()
        row.addStretch(1)
        ok, cancel = QPushButton("&Save"), QPushButton("Cancel")
        ok.setDefault(True)
        ok.clicked.connect(self._ok)
        cancel.clicked.connect(self.reject)
        row.addWidget(ok)
        row.addWidget(cancel)
        lay.addLayout(row)
        self.name.textChanged.connect(lambda _t: self.err.setText(""))
        self.pw.edit.textChanged.connect(lambda _t: self.err.setText(""))

    @staticmethod
    def default_name():
        import socket
        return ("%s hotspot" % socket.gethostname().split(".")[0])[:32]

    def text(self):
        return self.pw.text()

    def _ok(self):
        bad = wifi.check_hotspot(self.name.text().strip(), self.pw.text(), self.band.currentData(),
                                 allow_empty_password=self.unreadable)
        if bad:
            self.err.setText(bad[1])
            return
        self.accept()
