"""The Control Panel item: NFUA Firewall (firewall.cpl).

Pages: status (Private / Guest or public networks), Allowed apps, Customize settings (Turn on or
off, notifications), Restore defaults, Troubleshoot my network. Classic left-hand links.
Every page is built from the controller's state, again after each read; the Allowed apps page
keeps the user's unsaved ticks across a rebuild."""

import os

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                             QMainWindow, QPushButton, QRadioButton, QScrollArea, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout, QWidget)

import dialogs
import icons
import look as looks
import model
from dialogs import label

PAGES = ("status", "apps", "onoff", "defaults", "troubleshoot")
TITLES = {"status": "NFUA Firewall", "apps": "Allowed apps", "onoff": "Customize Settings",
          "defaults": "Restore Default Settings", "troubleshoot": "Troubleshoot my network"}
INCOMING = {False: "Block all connections to apps that are not on the list of allowed apps",
            True: "Block all incoming connections, including those in the list of allowed apps"}


QUICK = (("apps", "Allow an app through the firewall", "Choose the apps and ports other computers may reach", "wall"),
         ("advanced", "Advanced settings", "Inbound and outbound rules, monitoring (wf.msc)", "shield_uac"),
         ("defaults", "Restore defaults", "Remove every rule and start again", "restore"),
         ("notify", "Notifications", "When NFUA Firewall blocks a new app, per network", "bell"))


class Tile(QFrame):
    """A clickable box with an icon and a link-coloured title (also by keyboard: Space / Enter)."""

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.fn()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.fn()
        else:
            super().keyPressEvent(e)


def link(text, href):
    return '<a href="%s" style="color:%s; text-decoration:none">%s</a>' % (href, looks.C["link"], text)


class ControlPanel(QMainWindow):
    def __init__(self, look, ctrl, app):
        super().__init__()
        self.look = look
        self.ctrl = ctrl
        self.app = app
        self.page = "status"
        self.history = []
        self.expanded = {"private": False, "public": False}
        self.user_expanded = set()      # network lines the user opened or closed by hand
        self.edits = {}                 # Allowed apps: key -> (private, public), not yet saved
        self.editing = False            # Change settings was pressed
        self.notify = {"private": bool(app.cfg.data.get("notify_private", True)),
                       "public": bool(app.cfg.data.get("notify_public", True))}
        self.onoff = None               # Customize Settings: chosen values, not yet saved
        self.setObjectName("controlPanel")
        self.setWindowTitle(TITLES["status"])
        self.build()
        ctrl.changed.connect(self.rebuild)
        ctrl.busy.connect(self.show_busy)

    # ---------------------------------------------------------------- frame
    def build(self):
        px = self.look.px
        central = QWidget()
        central.setObjectName("cpWindow")
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        addr = QWidget()
        addr.setObjectName("cpAddress")
        al = QHBoxLayout(addr)
        al.setContentsMargins(px(6), px(5), px(8), px(5))
        al.setSpacing(px(4))
        self.back_btn = self._tool("back", "Back", self.go_back)
        self.fwd_btn = self._tool("forward", "Forward", lambda: None)
        self.fwd_btn.setEnabled(False)
        self.up_btn = self._tool("up", "Up to NFUA Firewall", lambda: self.show_page("status"))
        for b in (self.back_btn, self.fwd_btn, self.up_btn):
            al.addWidget(b)
        crumb = QWidget()
        crumb.setObjectName("crumbBox")
        cr = QHBoxLayout(crumb)
        cr.setContentsMargins(px(4), 0, px(4), 0)
        cr.setSpacing(px(4))
        self.crumb_icon = QLabel()
        self.crumb_icon.setPixmap(icons.pixmap("app", px(16)))
        cr.addWidget(self.crumb_icon)
        self.crumb = label("", "crumb")
        cr.addWidget(self.crumb, 1)
        al.addWidget(crumb, 1)
        self.refresh_btn = self._tool("refresh", "Refresh (F5)", self.ctrl.refresh)
        al.addWidget(self.refresh_btn)
        self.search = QLineEdit()
        self.search.setObjectName("cpSearch")
        self.search.setPlaceholderText("Search Control Panel")
        self.search.setFixedWidth(px(190))
        self.search.setEnabled(False)
        self.search.setToolTip("Search Control Panel is in Settings (Win+S)")
        al.addWidget(self.search)
        cl.addWidget(addr)
        self.busy_bar = QWidget()
        self.busy_bar.setObjectName("cpBusy")
        bb = QHBoxLayout(self.busy_bar)
        bb.setContentsMargins(px(10), px(5), px(10), px(5))
        self.busy_icon = QLabel()
        self.busy_icon.setPixmap(icons.pixmap("shield_uac", px(16)))
        bb.addWidget(self.busy_icon)
        self.busy_text = label("", "cpBusyText", wrap=True)
        bb.addWidget(self.busy_text, 1)
        self.busy_bar.hide()
        cl.addWidget(self.busy_bar)
        body = QWidget()
        body.setObjectName("cpBody")
        bl = QHBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)
        self.nav = QWidget()
        self.nav.setObjectName("cpNav")
        self.nav.setFixedWidth(px(250))
        self.nav_l = QVBoxLayout(self.nav)
        self.nav_l.setContentsMargins(px(14), px(14), px(10), px(14))
        self.nav_l.setSpacing(px(9))
        bl.addWidget(self.nav)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("cpScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        bl.addWidget(self.scroll, 1)
        cl.addWidget(body, 1)
        self.setCentralWidget(central)

    def _tool(self, icon, tip, fn):
        from PyQt6.QtWidgets import QToolButton
        b = QToolButton()
        b.setObjectName("tb_" + icon)
        b.setIcon(icons.icon(icon, self.look.px(16)))
        b.setIconSize(QSize(self.look.px(16), self.look.px(16)))
        b.setToolTip(tip)
        b.setAutoRaise(True)
        b.clicked.connect(fn)
        return b

    def restyle_glyphs(self):
        px = self.look.px
        for name, b in (("back", self.back_btn), ("forward", self.fwd_btn), ("up", self.up_btn),
                        ("refresh", self.refresh_btn)):
            b.setIcon(icons.icon(name, px(16)))
        self.crumb_icon.setPixmap(icons.pixmap("app", px(16)))
        self.busy_icon.setPixmap(icons.pixmap("shield_uac", px(16)))
        self.rebuild()

    def show_busy(self, title):
        if title:
            self.busy_text.setText("%s: waiting for your permission (an administrator password prompt)…" % title)
            self.busy_bar.show()
        else:
            self.busy_bar.hide()

    # ---------------------------------------------------------------- navigation
    def show_page(self, page, remember=True):
        if page == "notify":
            page = "onoff"
        if page not in PAGES:
            page = "status"
        if remember and page != self.page:
            self.history.append(self.page)
        if page != self.page:
            self.edits = {}
            self.editing = False
            self.onoff = None
        self.page = page
        self.rebuild()

    def go_back(self):
        if self.history:
            self.show_page(self.history.pop(), remember=False)

    def nav_link(self, href):
        if href == "advanced":
            self.app.open_advanced()
        elif href in PAGES or href == "notify":
            self.show_page(href)
        elif href == "home":
            self.show_page("status")

    def rebuild(self):
        self.setWindowTitle(TITLES[self.page])
        self.crumb.setText("Control Panel  ›  System and Security  ›  NFUA Firewall" +
                           ("" if self.page == "status" else "  ›  " + TITLES[self.page]))
        self.back_btn.setEnabled(bool(self.history))
        self.build_nav()
        old = self.scroll.takeWidget()
        if old is not None:
            old.deleteLater()
        page = QWidget()
        page.setObjectName("cpPage")
        lay = QVBoxLayout(page)
        px = self.look.px
        lay.setContentsMargins(px(26), px(16), px(26), px(16))
        lay.setSpacing(px(10))
        getattr(self, "page_" + self.page)(lay)
        lay.addStretch(1)
        self.scroll.setWidget(page)

    def build_nav(self):
        while self.nav_l.count():
            it = self.nav_l.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        px = self.look.px
        home = label(link("Control Panel Home", "home"), "navHome", rich=True)
        home.linkActivated.connect(self.nav_link)
        self.nav_l.addWidget(home)
        items = (("apps", "Allow an app or feature through NFUA Firewall", False),
                 ("notify", "Change notification settings", True),
                 ("onoff", "Turn NFUA Firewall on or off", True),
                 ("defaults", "Restore defaults", True),
                 ("advanced", "Advanced settings", True),
                 ("troubleshoot", "Troubleshoot my network", False))
        for href, text, shield in items:
            row = QHBoxLayout()
            row.setSpacing(px(5))
            ic = QLabel()
            ic.setFixedWidth(px(16))
            if shield:
                ic.setPixmap(icons.pixmap("shield_uac", px(16)))
            ic.setAlignment(Qt.AlignmentFlag.AlignTop)
            row.addWidget(ic)
            lab = label(link(text, href), "navLink", wrap=True, rich=True)
            lab.setObjectName("nav_" + href)
            lab.linkActivated.connect(self.nav_link)
            row.addWidget(lab, 1)
            w = QWidget()
            w.setLayout(row)
            row.setContentsMargins(0, 0, 0, 0)
            self.nav_l.addWidget(w)
        self.nav_l.addStretch(1)
        self.nav_l.addWidget(label("See also", "cpDim"))
        for text, cmd in (("Services", "nfua-services"), ("Event Viewer", "nfua-eventviewer")):
            lab = label(link(text, cmd), "navLink", rich=True)
            lab.linkActivated.connect(self.app.launch)
            self.nav_l.addWidget(lab)

    # ---------------------------------------------------------------- common parts
    def note_box(self, lay):
        st = self.ctrl.state
        notes = []
        g = self.ctrl.gate()
        if self.ctrl.error:
            notes.append(st.get("note") or self.ctrl.error)
        elif g:
            notes.append(g)
        if self.ctrl.outdated:
            notes.append("The installed firewall service is older than this version of the app: run "
                         "python3 %s --helper again." % os.path.join(model.HERE, "install.py"))
        if notes:
            w = QWidget()
            w.setObjectName("cpWarn")
            wl = QHBoxLayout(w)
            px = self.look.px
            wl.setContentsMargins(px(8), px(6), px(8), px(6))
            ic = QLabel()
            ic.setPixmap(icons.pixmap("info", px(16)))
            ic.setAlignment(Qt.AlignmentFlag.AlignTop)
            wl.addWidget(ic)
            t = label("\n".join(notes), "cpText", wrap=True)
            t.setObjectName("cpNote")
            wl.addWidget(t, 1)
            lay.addWidget(w)

    def h1(self, lay, text):
        lay.addWidget(label(text, "cpH1", wrap=True))

    def kill_switch_box(self, lay):
        ks = (self.ctrl.state.get("kill_switch") or {})
        if not ks.get("active"):
            return
        px = self.look.px
        w = QWidget()
        w.setObjectName("cpWarn")
        wl = QHBoxLayout(w)
        wl.setContentsMargins(px(8), px(6), px(8), px(6))
        ic = QLabel()
        ic.setPixmap(icons.pixmap("shield_uac", px(16)))
        ic.setAlignment(Qt.AlignmentFlag.AlignTop)
        wl.addWidget(ic)
        name = ks.get("vpn_name") or "VPN"
        lan_txt = "local network allowed" if ks.get("allow_lan", True) else "local network blocked"
        t = label("VPN Kill Switch is active (%s; %s): outgoing traffic outside the VPN is blocked." % (name, lan_txt),
                  "cpText", wrap=True)
        t.setObjectName("cpKillSwitchNote")
        wl.addWidget(t, 1)
        btn = QPushButton("Turn off Kill Switch")
        btn.setObjectName("cpKillSwitchOff")
        btn.setEnabled(self.ctrl.gate() is None and not self.ctrl.working)
        btn.clicked.connect(lambda: self.ctrl.change("Turn off VPN Kill Switch",
                                                     lambda c: c.set_vpn_kill_switch(False, {}), quiet_ok=True))
        wl.addWidget(btn)
        lay.addWidget(w)

    def text(self, lay, text, name="cpText"):
        lab = label(text, name, wrap=True)
        lay.addWidget(lab)
        return lab

    # ---------------------------------------------------------------- status
    def page_status(self, lay):
        """Layout A (the user's pick, 2026-11-16): the switch card, a row of four quick links, then one
        line per network type that opens by itself only when something there needs a look."""
        self.h1(lay, "Help protect your PC with NFUA Firewall")
        self.switch_card(lay)
        self.kill_switch_box(lay)
        self.note_box(lay)
        self.quick_links(lay)
        st = self.ctrl.state
        cats = st.get("categories", {})
        nets = st.get("networks", [])
        info = model.network_info() if any(n.get("state") == "up" for n in nets) else {}
        for prof, title in (("private", "Private networks"), ("public", "Guest or public networks")):
            active = [n for n in nets if cats.get(n["name"], "public") == prof and n.get("state") == "up"]
            self.net_bar(lay, prof, title, active, info)

    def state_words(self):
        """(on, the state line, the warning line or "") of the switch card."""
        st = self.ctrl.state
        if st.get("enabled"):
            if any((st.get("block_all") or {}).values()):
                return True, "On: blocking every new incoming connection on some networks, allowed apps too", ""
            return True, "On: blocking new incoming connections except allowed apps", ""
        rules = st.get("rules")
        if rules == []:
            return False, "Off: it has not been set up yet", ("Your PC may be vulnerable. Turning it on first asks "
                                                             "which apps and computers may still connect.")
        if rules:
            return False, "Off: every incoming connection is let in", ("Your PC may be vulnerable. Turning it on "
                                                                      "uses the %d rules you have." % len(rules))
        return False, "Off: every incoming connection is let in", "Your PC may be vulnerable."

    def switch_card(self, lay):
        """The main switch: the state in words, the shield and the switch. On: enables the rules
        there are (polkit), or opens the Turn on dialog when the firewall was never set up. Off:
        polkit, then the classic warning line."""
        st = self.ctrl.state
        px = self.look.px
        on, words, warning = self.state_words()
        card = QWidget()
        card.setObjectName("fwCardOn" if on else "fwCardOff")
        cl = QHBoxLayout(card)
        cl.setContentsMargins(px(12), px(10), px(14), px(10))
        cl.setSpacing(px(12))
        ic = QLabel()
        ic.setPixmap(icons.pixmap("shield_on" if on else "shield_off", px(32)))
        ic.setAlignment(Qt.AlignmentFlag.AlignTop)
        cl.addWidget(ic)
        col = QVBoxLayout()
        col.setSpacing(px(3))
        head = label("NFUA Firewall is %s" % ("on" if on else "off"), "fwState")
        col.addWidget(head)
        sub = label(words, "cpText", wrap=True)
        sub.setObjectName("fwWords")
        col.addWidget(sub)
        if warning:
            warn = label(warning, "fwWarn", wrap=True)
            col.addWidget(warn)
        cl.addLayout(col, 1)
        row = QHBoxLayout()
        row.setSpacing(px(8))
        uac = QLabel()
        uac.setPixmap(icons.pixmap("shield_uac", px(16)))
        row.addWidget(uac)
        sw = dialogs.ToggleSwitch(self.look, on)
        sw.setObjectName("fwSwitch")
        reason = self.ctrl.gate() or (None if st.get("rules") is not None else
                                      (st.get("note") or "the firewall's rules cannot be read"))
        if self.ctrl.working:
            reason = reason or "waiting for: %s" % self.ctrl.working
        sw.setEnabled(reason is None)
        sw.setToolTip(reason or ("Turn NFUA Firewall %s" % ("off" if on else "on")))
        sw.clicked.connect(lambda: self.switch_clicked(sw))
        row.addWidget(sw)
        word = label("On" if on else "Off", "cpText")
        word.setObjectName("fwSwitchWord")
        row.addWidget(word)
        cl.addLayout(row)
        self.fw_switch = sw
        lay.addWidget(card)

    def switch_clicked(self, sw):
        st = self.ctrl.state
        if self.ctrl.gate() or self.ctrl.working:
            return
        if st.get("enabled"):
            sw.set_pending(False)
            if not self.ctrl.change("Turn off NFUA Firewall", lambda c: c.set_enabled(False), quiet_ok=True):
                self.rebuild()
        elif st.get("rules"):
            sw.set_pending(True)
            if not self.ctrl.change("Turn on NFUA Firewall", lambda c: c.set_enabled(True, []),
                                    quiet_ok=True):
                self.rebuild()
        else:
            self.app.turn_on(self)

    def quick_links(self, lay):
        """The four things used most, one click away (they are in the left column too)."""
        px = self.look.px
        row = QHBoxLayout()
        row.setSpacing(px(10))
        for key, title, tip, icon in QUICK:
            t = Tile(lambda k=key: self.nav_link(k))
            t.setObjectName("quickTile")
            t.setProperty("key", key)
            t.setToolTip(tip)
            tl = QHBoxLayout(t)
            tl.setContentsMargins(px(10), px(8), px(10), px(8))
            tl.setSpacing(px(8))
            i = QLabel()
            i.setPixmap(icons.pixmap(icon, px(24)))
            tl.addWidget(i)
            tl.addWidget(label(title, "tileTitle", wrap=True), 1)
            row.addWidget(t, 1)
        lay.addLayout(row)
        lay.addSpacing(px(4))

    def attention(self, prof, active):
        """A network line opens by itself only when something there needs a look: the firewall is off
        on a connected network, or all incoming connections are blocked there."""
        st = self.ctrl.state
        return bool(active) and (not st.get("enabled") or bool((st.get("block_all") or {}).get(prof)))

    def net_bar(self, lay, prof, title, active, info):
        st = self.ctrl.state
        px = self.look.px
        on = bool(st.get("enabled"))
        bar = QWidget()
        bar.setObjectName("netBar" if on else "netBarOff")
        bl = QVBoxLayout(bar)
        bl.setContentsMargins(px(10), px(6), px(10), px(6))
        bl.setSpacing(px(4))
        row = QHBoxLayout()
        row.setSpacing(px(8))
        ic = QLabel()
        ic.setPixmap(icons.pixmap("shield_on" if on else "shield_off", px(20)))
        row.addWidget(ic)
        row.addWidget(label(title, "cpH2"))
        row.addSpacing(px(10))
        if active:
            conn = label("Connected:", "cpDim")
            conn.setObjectName("netConn_" + prof)
            row.addWidget(conn)
            for n in active:
                nt = "%s (%s)" % (n["name"], ", ".join(info.get(n["name"], {}).get("networks", [])) or n.get("state"))
                nl = label(link(nt, "net:" + n["name"]), "cpLink", rich=True)
                nl.setObjectName("netLink_" + n["name"])
                nl.setToolTip("Change the network profile (Private / Public)")
                nl.linkActivated.connect(lambda h: self.app.network_category(self, h[4:]))
                row.addWidget(nl)
        else:
            conn = label("Not connected", "cpDim")
            conn.setObjectName("netConn_" + prof)
            row.addWidget(conn)
        row.addStretch(1)
        blocked = bool((st.get("block_all") or {}).get(prof))
        state = label("Firewall %s%s" % ("on" if on else "off", ", blocking all" if (on and blocked) else ""), "cpText")
        state.setObjectName("netState_" + prof)
        row.addWidget(state)
        exp = self.expanded[prof] if prof in self.user_expanded else self.attention(prof, active)
        b = QPushButton("\u2303" if exp else "\u2304")
        b.setObjectName("expand_" + prof)
        b.setProperty("cpExpand", True)
        b.setFlat(True)
        b.setToolTip("Hide the details" if exp else "Show the details")
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(lambda _c=False, p=prof, e=exp: self.toggle(p, e))
        row.addWidget(b)
        bl.addLayout(row)
        if exp:
            g = QGridLayout()
            g.setContentsMargins(px(28), 0, 0, px(2))
            g.setHorizontalSpacing(px(18))
            g.setVerticalSpacing(px(6))
            sub = ("Networks at home or work where you know and trust the people and devices on the network"
                   if prof == "private" else "Networks in public places such as airports or coffee shops")
            g.addWidget(label(sub, "cpDim", wrap=True), 0, 0, 1, 2)
            notify = self.notify.get(prof, True)
            rows = (("NFUA Firewall state:", "On" if on else "Off"),
                    ("Incoming connections:", INCOMING[blocked]),
                    ("Notification state:", "Notify me when NFUA Firewall blocks a new app" if notify
                     else "Do not notify me when NFUA Firewall blocks a new app"))
            for i, (k, v) in enumerate(rows, start=1):
                g.addWidget(label(k, "cpKey"), i, 0, Qt.AlignmentFlag.AlignTop)
                vl = label(v, "cpValue", wrap=True)
                vl.setObjectName("value_%s_%d" % (prof, i))
                g.addWidget(vl, i, 1)
            g.setColumnStretch(1, 1)
            bl.addLayout(g)
        lay.addWidget(bar)

    def toggle(self, prof, was):
        self.user_expanded.add(prof)
        self.expanded[prof] = not was
        self.rebuild()

    # ---------------------------------------------------------------- allowed apps
    def page_apps(self, lay):
        px = self.look.px
        self.h1(lay, "Allow apps to communicate through NFUA Firewall")
        row = QHBoxLayout()
        self.text_in(row, "To add, change, or remove allowed apps and ports, click Change settings.")
        cs = dialogs.shield_button(self.look, "Change settings", "changeSettings")
        dialogs.gate_tip(cs, self.ctrl.gate())
        cs.setEnabled(cs.isEnabled() and not self.editing)
        cs.clicked.connect(self.change_settings)
        row.addWidget(cs, 0, Qt.AlignmentFlag.AlignRight)
        lay.addLayout(row)
        risks = label(link("What are the risks of allowing an app to communicate?", "risks"), "cpLink", rich=True)
        risks.linkActivated.connect(lambda _h: self.app.message(
            "Allowing apps", "An allowed app's ports accept connections from other computers. Allow only apps you "
            "know, and on Private networks only when you can. ufw allows ports, not programs: any program that "
            "listens on an allowed port is reachable.", "info", parent=self))
        lay.addWidget(risks)
        self.note_box(lay)
        box = QGroupBox("Allowed apps and features:")
        bl = QVBoxLayout(box)
        self.apps_tree = QTreeWidget()
        self.apps_tree.setObjectName("apps")
        self.apps_tree.setRootIsDecorated(False)
        self.apps_tree.setHeaderLabels(["Name", "Private", "Public"])
        self.apps_tree.setIconSize(QSize(px(16), px(16)))
        self.apps_tree.setColumnWidth(0, px(430))
        self.apps_tree.setColumnWidth(1, px(70))
        self.apps_tree.setColumnWidth(2, px(70))
        self.apps_tree.setMinimumHeight(px(260))
        self.app_rows = {}
        rules = self.ctrl.state.get("rules")
        for a in model.allowed_apps(self.ctrl.state):
            pv, pb = self.edits.get(a["key"], (a["private"], a["public"]))
            it = QTreeWidgetItem(self.apps_tree, [a["name"], "", ""])
            it.setData(0, Qt.ItemDataRole.UserRole, a["key"])
            it.setIcon(0, icons.icon("program" if a["key"].startswith("rule:") else "wall", px(16)))
            flags = it.flags() | Qt.ItemFlag.ItemIsUserCheckable
            if not self.editing:
                flags &= ~Qt.ItemFlag.ItemIsEnabled
            it.setFlags(flags)
            it.setCheckState(1, Qt.CheckState.Checked if pv else Qt.CheckState.Unchecked)
            it.setCheckState(2, Qt.CheckState.Checked if pb else Qt.CheckState.Unchecked)
            it.setToolTip(0, "%s\n%s%s" % (a["description"], (a.get("ports") or "").replace("|", ", "),
                                           "\nAllowed only from the local network (its subnet)" if a.get("lan_only")
                                           else ""))
            self.app_rows[a["key"]] = (it, a)
        if rules is None:
            QTreeWidgetItem(self.apps_tree, ["(the rules need the firewall service)", "", ""])
        self.apps_tree.itemChanged.connect(self.app_ticked)
        bl.addWidget(self.apps_tree)
        brow = QHBoxLayout()
        brow.addStretch(1)
        det = QPushButton("Details...")
        det.setObjectName("appDetails")
        det.clicked.connect(self.app_details)
        rem = QPushButton("Remove")
        rem.setObjectName("appRemove")
        rem.setEnabled(self.editing)
        rem.clicked.connect(self.app_remove)
        brow.addWidget(det)
        brow.addWidget(rem)
        bl.addLayout(brow)
        lay.addWidget(box)
        arow = QHBoxLayout()
        arow.addStretch(1)
        add = QPushButton("Allow another app...")
        add.setObjectName("allowAnother")
        add.setEnabled(self.editing)
        add.clicked.connect(self.add_app)
        arow.addWidget(add)
        lay.addLayout(arow)
        orow = QHBoxLayout()
        orow.addStretch(1)
        ok = QPushButton("OK")
        ok.setObjectName("appsOk")
        ok.setDefault(True)
        ok.clicked.connect(self.apps_ok)
        cancel = QPushButton("Cancel")
        cancel.setObjectName("appsCancel")
        cancel.clicked.connect(lambda: self.show_page("status"))
        orow.addWidget(ok)
        orow.addWidget(cancel)
        lay.addLayout(orow)

    def text_in(self, row, text):
        row.addWidget(label(text, "cpText", wrap=True), 1)

    def change_settings(self):
        if self.ctrl.gate():
            return
        self.editing = True
        self.rebuild()

    def app_ticked(self, it, col):
        key = it.data(0, Qt.ItemDataRole.UserRole)
        if key is None or col not in (1, 2):
            return
        self.edits[key] = (it.checkState(1) == Qt.CheckState.Checked, it.checkState(2) == Qt.CheckState.Checked)

    def changed_apps(self):
        out = []
        for key, (pv, pb) in self.edits.items():
            row = self.app_rows.get(key)
            if row is None:
                continue
            a = row[1]
            if (bool(pv), bool(pb)) != (bool(a["private"]), bool(a["public"])):
                out.append((key, pv, pb, a["name"]))
        return out

    def apps_ok(self):
        todo = self.changed_apps()
        if not todo:
            self.show_page("status")
            return

        def work(c):
            for key, pv, pb, _name in todo:
                c.set_allowed_app(key, pv, pb)
        names = ", ".join(t[3] for t in todo)

        def done(kind, _v):
            if kind == "ok":
                self.edits = {}
                self.editing = False
                self.show_page("status")
        self.ctrl.change("Allowed apps (%s)" % names, work, done=done, quiet_ok=True)

    def selected_app(self):
        it = self.apps_tree.currentItem() if hasattr(self, "apps_tree") else None
        if it is None:
            return None
        key = it.data(0, Qt.ItemDataRole.UserRole)
        return self.app_rows.get(key, (None, None))[1]

    def app_details(self):
        a = self.selected_app()
        if a:
            self.app.run_dialog(dialogs.AppDetails(self.look, self, a))

    def app_remove(self):
        a = self.selected_app()
        if not a or not a["rules"]:
            return
        ids = list(a["rules"])
        self.app.ask(self, "Remove an app", "Are you sure you want to remove the rules for “%s”?" % a["name"],
                     lambda: self.ctrl.change("Remove %s" % a["name"], lambda c: c.delete_rules(ids), quiet_ok=True))

    def add_app(self, prefill=None):
        d = dialogs.AddApp(self.look, self, self.ctrl, prefill)

        def finished(r):
            if r and d.fields:
                f = d.fields
                if f.get("app_key"):        # one of our LAN-only profiles: tick it, keep what is ticked
                    row = next((a for a in model.allowed_apps(self.ctrl.state) if a["key"] == f["app_key"]), {})
                    pv, pb = f["private"] or bool(row.get("private")), f["public"] or bool(row.get("public"))
                    self.ctrl.change("Allow %s" % f["name"],
                                     lambda c: c.set_allowed_app(f["app_key"], pv, pb), quiet_ok=True)
                    return
                self.ctrl.change("Allow %s" % f["name"], lambda c: c.add_rule(f), quiet_ok=True)
        self.app.run_dialog(d, finished)
        return d

    # ---------------------------------------------------------------- customize (on / off)
    def page_onoff(self, lay):
        st = self.ctrl.state
        px = self.look.px
        if self.onoff is None:
            self.onoff = {"on": bool(st.get("enabled")), "block": dict(st.get("block_all") or {}),
                          "notify": dict(self.notify)}
        self.h1(lay, "Customize settings for each type of network")
        self.text(lay, "You can modify the firewall settings for each type of network that you use.")
        self.note_box(lay)
        self.onoff_widgets = {}
        for prof, title in (("private", "Private network settings"), ("public", "Public network settings")):
            lay.addWidget(label(title, "cpH2"))
            g = QGridLayout()
            g.setContentsMargins(px(10), 0, 0, px(8))
            g.setVerticalSpacing(px(6))
            grp = QButtonGroup(self)
            ic_on = QLabel()
            ic_on.setPixmap(icons.pixmap("shield_on", px(24)))
            g.addWidget(ic_on, 0, 0, Qt.AlignmentFlag.AlignTop)
            r_on = QRadioButton("Turn on NFUA Firewall")
            r_on.setObjectName("on_" + prof)
            grp.addButton(r_on)
            g.addWidget(r_on, 0, 1)
            block = QCheckBox("Block all incoming connections, including those in the list of allowed apps")
            block.setObjectName("block_" + prof)
            notify = QCheckBox("Notify me when NFUA Firewall blocks a new app")
            notify.setObjectName("notify_" + prof)
            sub = QVBoxLayout()
            sub.setContentsMargins(px(22), 0, 0, 0)
            sub.addWidget(block)
            sub.addWidget(notify)
            g.addLayout(sub, 1, 1)
            ic_off = QLabel()
            ic_off.setPixmap(icons.pixmap("shield_off", px(24)))
            g.addWidget(ic_off, 2, 0, Qt.AlignmentFlag.AlignTop)
            r_off = QRadioButton("Turn off NFUA Firewall (not recommended)")
            r_off.setObjectName("off_" + prof)
            grp.addButton(r_off)
            g.addWidget(r_off, 2, 1)
            g.setColumnStretch(1, 1)
            lay.addLayout(g)
            (r_on if self.onoff["on"] else r_off).setChecked(True)
            block.setChecked(bool(self.onoff["block"].get(prof)))
            notify.setChecked(bool(self.onoff["notify"].get(prof, True)))
            block.setEnabled(self.onoff["on"])
            notify.setEnabled(self.onoff["on"])
            r_on.toggled.connect(lambda on, p=prof: self.onoff_set("on", None, on))
            block.toggled.connect(lambda v, p=prof: self.onoff_set("block", p, v))
            notify.toggled.connect(lambda v, p=prof: self.onoff_set("notify", p, v))
            self.onoff_widgets[prof] = (r_on, r_off, block, notify)
        self.text(lay, "ufw has one switch for every network: turning the firewall on or off here changes both "
                       "types of network. “Notify me” is remembered; the notices themselves come with a "
                       "later version.", "cpDim")
        orow = QHBoxLayout()
        orow.addStretch(1)
        ok = dialogs.shield_button(self.look, "OK", "onoffOk")
        ok.setDefault(True)
        ok.clicked.connect(self.onoff_ok)
        cancel = QPushButton("Cancel")
        cancel.setObjectName("onoffCancel")
        cancel.clicked.connect(lambda: self.show_page("status"))
        orow.addWidget(ok)
        orow.addWidget(cancel)
        lay.addLayout(orow)

    def onoff_set(self, what, prof, value):
        if what == "on":
            if self.onoff["on"] == value:
                return
            self.onoff["on"] = value
            for p, (r_on, r_off, block, notify) in self.onoff_widgets.items():
                for w in (r_on, r_off):
                    w.blockSignals(True)
                (r_on if value else r_off).setChecked(True)
                for w in (r_on, r_off):
                    w.blockSignals(False)
                block.setEnabled(value)
                notify.setEnabled(value)
        else:
            self.onoff[what][prof] = value

    def onoff_ok(self):
        st = self.ctrl.state
        want = self.onoff
        if want["notify"] != self.notify:
            self.notify = dict(want["notify"])
            self.app.cfg.change({"notify_private": bool(self.notify.get("private", True)),
                                 "notify_public": bool(self.notify.get("public", True))})
        steps = []
        for prof in ("private", "public"):
            if bool(want["block"].get(prof)) != bool((st.get("block_all") or {}).get(prof)) and want["on"]:
                steps.append((prof, bool(want["block"].get(prof))))
        if want["on"] and not st.get("enabled"):
            self.app.turn_on(self, then_block=steps, back_to="status")
            return
        if not want["on"] and st.get("enabled"):
            self.ctrl.change("Turn off NFUA Firewall", lambda c: c.set_enabled(False),
                             done=lambda k, v: k == "ok" and self.show_page("status"), quiet_ok=True)
            return
        if steps:
            def work(c):
                for prof, on in steps:
                    c.set_block_all(prof, on)
            self.ctrl.change("Block all incoming connections", work,
                             done=lambda k, v: k == "ok" and self.show_page("status"), quiet_ok=True)
            return
        self.show_page("status")

    # ---------------------------------------------------------------- restore defaults
    def page_defaults(self, lay):
        self.h1(lay, "Restore default settings")
        self.text(lay, "Restoring defaults will remove all NFUA Firewall settings that you have "
                       "configured for all network locations. This might cause some apps to stop working.")
        self.note_box(lay)
        self.text(lay, "Here this runs ufw reset: every rule is removed (an export of them is saved first in "
                       "%s/backups, and ufw keeps copies of its rules files in /etc/ufw), the "
                       "policies go back to /etc/default/ufw (incoming blocked, outgoing allowed) and ufw is turned "
                       "OFF. Turn it on again from the main page." % model.fs.STATE_DIR, "cpDim")
        row = QHBoxLayout()
        row.addStretch(1)
        b = dialogs.shield_button(self.look, "Restore defaults", "restoreDefaults")
        dialogs.gate_tip(b, self.ctrl.gate())
        b.clicked.connect(self.restore)
        c = QPushButton("Cancel")
        c.setObjectName("restoreCancel")
        c.clicked.connect(lambda: self.show_page("status"))
        row.addWidget(b)
        row.addWidget(c)
        lay.addLayout(row)

    def restore(self):
        def go():
            self.ctrl.change("Restore defaults", lambda c: c.restore_defaults(),
                             done=lambda k, v: k == "ok" and (self.app.message(
                                 "Restore Defaults", "Default settings restored. The old rules were saved in %s." % v,
                                 "info", parent=self), self.show_page("status")), quiet_ok=True)
        self.app.ask(self, "Restore Defaults Confirmation",
                     "Are you sure you want to restore your NFUA Firewall default settings?", go)

    # ---------------------------------------------------------------- troubleshoot
    def page_troubleshoot(self, lay):
        px = self.look.px
        st = self.ctrl.state
        self.h1(lay, "Troubleshoot my network")
        self.text(lay, "What is connected, and what the firewall does to every program that waits for connections "
                       "from other computers. Nothing is changed here.")
        info = model.network_info()
        for n in st.get("networks", []):
            i = info.get(n["name"], {})
            self.text(lay, "%s: %s, %s network%s%s" % (
                n["name"], n.get("state"), "Private" if n.get("category") == "private" else "Public",
                (", " + ", ".join(i.get("networks", []))) if i.get("networks") else "",
                (", gateway " + i["gateway"]) if i.get("gateway") else ""))
        self.text(lay, "Firewall: %s; logging %s; incoming %s, outgoing %s." % (
            "on" if st.get("enabled") else "off", st.get("logging"), st.get("defaults", {}).get("incoming"),
            st.get("defaults", {}).get("outgoing")), "cpDim")
        tree = QTreeWidget()
        tree.setObjectName("listeners")
        tree.setRootIsDecorated(False)
        tree.setHeaderLabels(["Program", "Protocol", "Port", "Address", "Firewall %s" % ("now" if st.get("enabled")
                                                                                         else "when turned on")])
        tree.setIconSize(QSize(px(16), px(16)))
        for i, w in enumerate((140, 60, 60, 110, 360)):
            tree.setColumnWidth(i, px(w))
        tree.setMinimumHeight(px(260))
        for v in sorted(model.verdicts(st, model.listeners()), key=lambda x: (x["scope"] == "loopback", x["port"])):
            it = QTreeWidgetItem(tree, [v["process"] or "(another user's program)", v["proto"].upper(), str(v["port"]),
                                        v["address"], "%s: %s" % (v["verdict"].capitalize(), v["why"])])
            it.setIcon(0, icons.icon("block" if v["verdict"].startswith("blocked") else
                                     ("allow" if v["verdict"] == "allowed" else "allow_off"), px(16)))
        lay.addWidget(tree)
