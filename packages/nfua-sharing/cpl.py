"""Control Panel > Network and Internet > Network and Sharing Center > Advanced sharing settings.

Three network profiles; each switch shows what it really changes here (grey "Here:" line).
Save changes runs the root steps through the service (one polkit prompt, auth_admin_keep) and the
usershare steps as the user, in a safe order, then reads everything back."""

import os

from PyQt6.QtCore import QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QRadioButton,
                             QScrollArea, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, QHeaderView,
                             QToolButton)

import dialogs as D
import icons
import shares as S
import sharenames as N

PUBLIC_NAME = "Public"


def public_dir():
    return os.path.join(S.home(), "Public")


class ProfileHeader(QWidget):
    clicked = pyqtSignal()

    def __init__(self, look, text, open_):
        super().__init__()
        self.look = look
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, look.px(6), 0, look.px(4))
        self.title = QLabel(text)
        self.title.setObjectName("cpH2")
        f = self.title.font()
        f.setPixelSize(look.px(14))
        self.title.setFont(f)
        self.chev = QLabel()
        h.addWidget(self.title)
        h.addStretch(1)
        h.addWidget(self.chev)
        self.set_open(open_)

    def set_open(self, open_):
        self.open = open_
        icons.live(self.chev, lambda: self.chev.setPixmap(icons.chevron(self.look.px(18), self.open)))

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()


class Section(QWidget):
    def __init__(self, look, title, open_=False):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.head = ProfileHeader(look, title, open_)
        v.addWidget(self.head)
        rule = QWidget()
        rule.setFixedHeight(max(1, look.px(1)))
        rule.setObjectName("cpRule")
        rule.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        v.addWidget(rule)
        self.body = QWidget()
        self.bl = QVBoxLayout(self.body)
        self.bl.setContentsMargins(look.px(26), look.px(10), look.px(10), look.px(14))
        self.bl.setSpacing(look.px(6))
        v.addWidget(self.body)
        self.body.setVisible(open_)
        self.head.clicked.connect(self.toggle)

    def toggle(self):
        self.set_open(not self.head.open)

    def set_open(self, o):
        self.head.set_open(o)
        self.body.setVisible(o)


def cp_label(text, name="cpText"):
    lb = QLabel(text)
    lb.setObjectName(name)
    lb.setWordWrap(True)
    return lb


class Switch:
    """A pair of radio buttons (on / off) with its "Here:" note."""

    def __init__(self, layout, look, title, text, on_text, off_text, note):
        px = look.px
        h2 = cp_label(title, "cpH2")
        layout.addWidget(h2)
        layout.addWidget(cp_label(text))
        box = QWidget()
        bv = QVBoxLayout(box)
        bv.setContentsMargins(px(20), px(2), 0, px(2))
        bv.setSpacing(px(4))
        self.on = QRadioButton(on_text)
        self.off = QRadioButton(off_text)
        self.group = QButtonGroup(box)
        self.group.addButton(self.on)
        self.group.addButton(self.off)
        bv.addWidget(self.on)
        self.extra = bv
        bv.addWidget(self.off)
        layout.addWidget(box)
        self.note = cp_label(note, "cpNote")
        layout.addWidget(self.note)
        self.title = h2

    def set(self, on):
        (self.on if on else self.off).setChecked(True)

    def value(self):
        return self.on.isChecked()

    def enable(self, ok, why=""):
        for b in (self.on, self.off):
            b.setEnabled(ok)
            b.setToolTip("" if ok else why)


class AdvancedSettings(QWidget):
    def __init__(self, ctx, expand=None):
        super().__init__()
        self.ctx, self.look = ctx, ctx.look
        px = self.look.px
        self.setObjectName("cpWindow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setWindowTitle("Advanced sharing settings")
        self.setWindowIcon(icons.app_icon())
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self.address_bar())
        self.scroll = QScrollArea()
        self.scroll.setObjectName("cpScroll")
        self.scroll.setWidgetResizable(True)
        body = QWidget()
        body.setObjectName("cpBody")
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(px(30), px(16), px(40), px(20))
        self.body.setSpacing(px(8))
        self.scroll.setWidget(body)
        outer.addWidget(self.scroll, 1)
        self.save_btn = D.shield_button(self.look, "Save changes")
        self.save_btn.clicked.connect(self.save)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.cancel)
        st = D.strip(self.look, [self.save_btn, self.cancel_btn])
        st.setObjectName("cpStrip")
        outer.addWidget(st)
        self.busy = False
        self.expand = expand
        self.build()
        self.load()
        self.resize(px(860), px(700))

    # ---- parts
    def address_bar(self):
        px = self.look.px
        w = QWidget()
        w.setObjectName("cpAddress")
        w.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        h = QHBoxLayout(w)
        h.setContentsMargins(px(8), px(5), px(8), px(5))
        h.setSpacing(px(2))
        for glyph in ("←", "→", "↑"):
            b = QToolButton()
            b.setText(glyph)
            b.setEnabled(False)
            h.addWidget(b)
        pic = QLabel()
        icons.live(pic, lambda: pic.setPixmap(icons.shared_folder(px(16))))
        h.addWidget(pic)
        for i, part in enumerate(("Control Panel", "Network and Internet", "Network and Sharing Center",
                                  "Advanced sharing settings")):
            if i:
                arrow = QLabel("›")
                arrow.setObjectName("crumb")
                h.addWidget(arrow)
            c = QLabel(part)
            c.setObjectName("crumb")
            h.addWidget(c)
        h.addStretch(1)
        refresh = QToolButton()
        refresh.setText("↻")
        refresh.setToolTip("Refresh")
        refresh.clicked.connect(self.load)
        h.addWidget(refresh)
        search = QLineEdit()
        search.setPlaceholderText("Search Control Panel")
        search.setEnabled(False)
        search.setFixedWidth(px(200))
        h.addWidget(search)
        return w

    def build(self):
        b, look = self.body, self.look
        h1 = cp_label("Change sharing options for different network profiles", "cpH1")
        b.addWidget(h1)
        b.addWidget(cp_label("Each network you use gets its own profile, with sharing options of its own. You can "
                             "choose them here for each profile."))
        self.bars = QVBoxLayout()
        b.addLayout(self.bars)
        # Private
        self.private = Section(look, "Private (current profile)", True)
        pl = self.private.bl
        self.discovery = Switch(pl, look, "Network discovery",
                                "When network discovery is on, this computer can see other network computers "
                                "and devices and is visible to other network computers.",
                                "Turn on network discovery", "Turn off network discovery",
                                "Here: wsdd (Web Services Discovery) on or off. When on, %s shows in other PCs' "
                                "Network folder." % S.hostname())
        self.auto_setup = QCheckBox("Turn on automatic setup of network connected devices.")
        self.auto_setup.setEnabled(False)
        self.auto_setup.setToolTip("Not available on this PC.")
        row = QWidget()
        rh = QHBoxLayout(row)
        rh.setContentsMargins(look.px(22), 0, 0, 0)        # indented under "Turn on"
        rh.addWidget(self.auto_setup)
        rh.addStretch(1)
        self.discovery.extra.insertWidget(1, row)
        self.fw_note = None
        self.filesharing = Switch(pl, look, "File and printer sharing",
                                  "When file and printer sharing is on, files and printers that you have shared "
                                  "from this computer can be accessed by people on the network.",
                                  "Turn on file and printer sharing", "Turn off file and printer sharing",
                                  "Here: the Samba server (smbd) runs and starts with the PC, or is stopped. "
                                  "No printers are shared on this PC.")
        self.fw_note = cp_label("", "cpNote")
        pl.addWidget(self.fw_note)
        b.addWidget(self.private)
        # Guest or Public
        self.public_net = Section(look, "Guest or Public", False)
        gl = self.public_net.bl
        self.g_disc = Switch(gl, look, "Network discovery",
                             "When network discovery is on, this computer can see other network computers and "
                             "devices and is visible to other network computers.",
                             "Turn on network discovery", "Turn off network discovery",
                             "There are no public networks on this PC: this stays off.")
        self.g_share = Switch(gl, look, "File and printer sharing",
                              "When file and printer sharing is on, files and printers that you have shared from "
                              "this computer can be accessed by people on the network.",
                              "Turn on file and printer sharing", "Turn off file and printer sharing",
                              "There are no public networks on this PC: this stays off.")
        for sw in (self.g_disc, self.g_share):
            sw.set(False)
            sw.enable(False, "There are no public networks on this PC.")
        b.addWidget(self.public_net)
        # All Networks
        self.all_net = Section(look, "All Networks", self.expand == "all")
        al = self.all_net.bl
        self.publicfolder = Switch(al, look, "Public folder sharing",
                                   "When Public folder sharing is on, people on the network can access files in "
                                   "the Public folders.",
                                   "Turn on sharing so anyone with network access can read and write files in the "
                                   "Public folders",
                                   "Turn off Public folder sharing (people logged on to this computer can still "
                                   "access these folders)",
                                   "Here: %s is shared as \\\\%s\\%s, Everyone Read/Write." % (
                                       "~/Public", S.hostname(), PUBLIC_NAME))
        al.addWidget(cp_label("Media streaming", "cpH2"))
        al.addWidget(cp_label("When media streaming is on, people and devices on the network can access pictures, "
                              "music, and videos on this computer. This computer can also find media on the "
                              "network."))
        ms = D.Link("Choose media streaming options...")
        ms.setEnabled(False)
        ms.setToolTip("Media streaming isn't available on this PC.")
        al.addWidget(ms)
        self.enc = Switch(al, look, "File sharing connections",
                          "File sharing connections are protected with 128-bit encryption. Some devices can only "
                          "use 40- or 56-bit encryption.",
                          "Use 128-bit encryption to help protect file sharing connections (recommended)",
                          "Enable file sharing for devices that use 40- or 56-bit encryption",
                          "Here: Samba always uses SMB 2 or 3 (signing, and encryption when the other PC asks).")
        self.enc.set(True)
        self.enc.enable(False, "Fixed on this PC.")
        self.protected = Switch(al, look, "Password protected sharing",
                                "When password protected sharing is on, only people who have a user account and "
                                "password on this computer can access shared files, printers attached to this "
                                "computer, and the Public folders. To give other people access, you must turn off "
                                "password protected sharing.",
                                "Turn on password protected sharing", "Turn off password protected sharing",
                                "Here: on = other PCs must sign in (Samba asks for the user name and password; "
                                "guests are refused). Off = guests may open shares that Everyone has; they sign "
                                "in as 'nobody', so folders inside your home folder or on your drives still "
                                "won't open for them.")
        row = QHBoxLayout()
        self.pw_state = cp_label("", "cpText")
        self.pw_btn = D.shield_button(look, "Set network password...")
        self.pw_btn.clicked.connect(self.set_password)
        row.addWidget(self.pw_state, 1)
        row.addWidget(self.pw_btn)
        al.addLayout(row)
        b.addWidget(self.all_net)
        # Shared folders
        self.list_sec = Section(look, "Shared folders on this PC", self.expand in ("shares", "list"))
        ll = self.list_sec.bl
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Share name", "Folder", "People", "Network path"])
        self.tree.setRootIsDecorated(False)
        self.tree.setIconSize(QSize(look.px(16), look.px(16)))
        self.tree._nfua_redraw = self.redraw_list     # the folder icons again at a dark / light switch
        self.tree.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setMinimumHeight(look.px(140))
        self.tree.itemDoubleClicked.connect(self.open_share)
        ll.addWidget(self.tree)
        lrow = QHBoxLayout()
        self.stop_btn = QPushButton("Stop sharing")
        self.stop_btn.clicked.connect(self.stop_selected)
        self.props_btn = QPushButton("Advanced Sharing...")
        self.props_btn.clicked.connect(self.open_share)
        lrow.addWidget(self.props_btn)
        lrow.addWidget(self.stop_btn)
        lrow.addStretch(1)
        ll.addLayout(lrow)
        b.addWidget(self.list_sec)
        b.addStretch(1)
        if self.expand in ("shares", "list"):
            QTimer.singleShot(0, lambda: self.scroll.ensureWidgetVisible(self.list_sec))

    # ---- state
    def load(self):
        self.conf = S.Conf()
        self.units = S.unit_states()
        self.gate = S.write_gate()
        self.svc_ok = S.service_installed() or bool(N.env("BUS_ADDRESS"))
        self.svc = self.ctx.service_state(refresh=True) if self.svc_ok else None
        pub = [s for s in S.read_shares(self.conf) if os.path.realpath(s.path) == os.path.realpath(public_dir())]
        self.initial = {"discovery": self.units["wsdd"]["active"], "filesharing": self.units["smbd"]["active"],
                        "public": bool(pub), "protected": self.conf.password_protected}
        fw = self.ctx.firewall
        self.fw_state = fw.state()
        self.fw_error = fw.error
        self.fw_allowed = {"allowed": True, "blocked": False}.get(self.fw_state)
        self.fill_firewall()
        self.discovery.set(self.initial["discovery"])
        self.filesharing.set(self.initial["filesharing"])
        self.publicfolder.set(self.initial["public"])
        self.protected.set(self.initial["protected"])
        self.fill_bars()
        self.enable_switches()
        self.fill_password()
        self.fill_list()

    def fill_firewall(self):
        import client
        if self.fw_state == client.NOT_INSTALLED:
            txt = "Firewall: NFUA Firewall isn't installed, so there is nothing to open."
        elif self.fw_state == "unknown":
            txt = ("Firewall: can't tell whether File and Printer Sharing is allowed (%s). Saving tries to allow "
                   "it." % (self.fw_error or "no answer"))
        elif self.fw_allowed:
            txt = ("Firewall: File and Printer Sharing and Network Discovery are allowed on Private networks "
                   "(TCP 445, UDP 3702, TCP 5357).")
        else:
            txt = ("Firewall: File and Printer Sharing isn't allowed. Saving with sharing or discovery on allows "
                   "it (Private networks only).")
        self.fw_note.setText(txt)

    def fill_bars(self):
        D._clear(self.bars)
        notes = []
        if not self.units["smbd"]["installed"]:
            notes.append(("info", "Samba (the file sharing server) isn't installed: file sharing can't be turned "
                                  "on. It comes with the package samba."))
        if not self.units["wsdd"]["installed"]:
            notes.append(("info", "wsdd-server isn't installed: network discovery can't be turned on. It comes "
                                  "with the package wsdd-server."))
        if not self.svc_ok:
            notes.append(("info", "The sharing app's system part isn't installed, so the switches that need "
                                  "administrator rights are greyed. Run %s once." % os.path.join(
                                      os.path.dirname(os.path.realpath(__file__)), "install.py")))
        st = S.usershare_dir_state(self.conf)
        if st != "ok":
            notes.append(("info", S.USERSHARE_PROBLEMS[st]))
        if self.gate:
            notes.append(("info", self.gate))
        for kind, text in notes:
            self.bars.addWidget(D.Bar(self.look, kind, text))

    def enable_switches(self):
        root_why = self.gate or ("" if self.svc_ok else "Needs the sharing app's system part (install.py).")
        u = self.units
        self.discovery.enable(not root_why and u["wsdd"]["installed"],
                              root_why or "wsdd-server isn't installed.")
        self.filesharing.enable(not root_why and u["smbd"]["installed"],
                                root_why or "Samba isn't installed.")
        self.protected.enable(not root_why, root_why)
        us = S.usershare_dir_state(self.conf)
        pub_ok = not self.gate and us == "ok" and os.path.isdir(public_dir())
        self.publicfolder.enable(pub_ok, self.gate or (S.USERSHARE_PROBLEMS.get(us) if us != "ok" else
                                                       "There is no ~/Public folder."))
        self.save_btn.setEnabled(not self.gate and not self.busy)
        self.save_btn.setToolTip(self.gate or "")
        self.pw_btn.setEnabled(not root_why and not self.busy)
        self.pw_btn.setToolTip(root_why)
        for b in (self.stop_btn, self.props_btn):
            b.setEnabled(not self.gate)

    def fill_password(self):
        if self.svc is None:
            txt = "Network password for %s: unknown (the system part isn't installed)." % S.me()
        elif self.svc.get("has_password") is None:
            txt = "Network password for %s: unknown (Samba isn't installed)." % S.me()
        elif self.svc.get("has_password"):
            txt = "Network password for %s: set. Other PCs sign in as %s with it." % (S.me(), S.me())
        else:
            txt = "Network password for %s: not set yet. Other PCs can't sign in until you set one." % S.me()
        self.pw_state.setText(txt)
        self.pw_btn.setText("Change network password..." if self.svc and self.svc.get("has_password")
                            else "Set network password...")

    def redraw_list(self):
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if it.data(0, Qt.ItemDataRole.UserRole):
                it.setIcon(0, QIcon(icons.shared_folder(self.look.px(16))))

    def fill_list(self):
        self.tree.clear()
        for s in S.read_shares(self.conf):
            people = ", ".join("%s (%s)" % (S.sid_name(sid), S.LEVELS.get(l, l)) for sid, l in s.acl)
            it = QTreeWidgetItem([s.name, s.path, people + (" + guests" if s.guest_ok else ""),
                                  S.network_path(s.name)])
            it.setIcon(0, QIcon(icons.shared_folder(self.look.px(16))))
            it.setData(0, Qt.ItemDataRole.UserRole, s.path)
            self.tree.addTopLevelItem(it)
        if not self.tree.topLevelItemCount():
            it = QTreeWidgetItem(["(no folders are shared)", "", "", ""])
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.tree.addTopLevelItem(it)

    def selected_path(self):
        it = self.tree.currentItem()
        return it.data(0, Qt.ItemDataRole.UserRole) if it else None

    def open_share(self, *_):
        p = self.selected_path()
        if p:
            D.AdvancedSharing(self.ctx, p, self).exec()
            self.load()

    def stop_selected(self):
        p = self.selected_path()
        if p:
            D.StopSharing(self.ctx, p, self).exec()
            self.load()

    def set_password(self):
        D.PasswordDialog(self.ctx, self).exec()
        self.svc = self.ctx.service_state(refresh=True)
        self.fill_password()

    def cancel(self):
        self.close()

    # ---- saving
    def wanted(self):
        return {"discovery": self.discovery.value(), "filesharing": self.filesharing.value(),
                "public": self.publicfolder.value(), "protected": self.protected.value()}

    def plan(self):
        """The steps of a save, in order: ('root', method, value) or ('user', what, value)."""
        w, i = self.wanted(), self.initial
        steps = []
        if w["protected"] != i["protected"]:
            if w["protected"]:
                steps += [("user", "guests", False), ("root", "SetPasswordProtected", True)]
            else:
                steps += [("root", "SetPasswordProtected", False), ("user", "guests", True)]
        if w["public"] != i["public"]:
            steps.append(("user", "public", w["public"]))
        if w["filesharing"] != i["filesharing"]:
            steps.append(("root", "SetFileSharing", w["filesharing"]))
        if w["discovery"] != i["discovery"]:
            steps.append(("root", "SetDiscovery", w["discovery"]))
        # the firewall after our own services (its predefined groups cover both): never rolls sharing back
        if w["filesharing"] != i["filesharing"] or w["discovery"] != i["discovery"]:
            want = w["filesharing"] or w["discovery"]
            if want != self.fw_allowed:
                steps.append(("firewall", "SetFileSharing", want))
        return steps

    def save(self):
        steps = self.plan()
        if not steps:
            self.close()
            return
        if ("root", "SetPasswordProtected", False) in steps and not self.confirm_protection_off():
            return                      # Cancel: nothing saved, the page stays open with the user's choices
        self.busy = True
        self.enable_switches()
        self.save_btn.setText("Waiting for permission...")
        self.errors = []
        self.fw_errors = []
        self.run_steps(list(steps))

    def confirm_protection_off(self):
        """The red confirmation before Password protected sharing goes off (UI only: the service's
        SetPasswordProtected is unchanged). Names the shares that would let guests in at once."""
        guests = []
        try:                            # set_guest_flags(True) opens every own share to guests (Read at least)
            for x in S.read_shares(S.Conf()):
                try:
                    mine = os.stat(x.file).st_uid == os.getuid()
                except OSError:
                    mine = False
                if mine:
                    guests.append(S.network_path(x.name))
        except Exception:               # the list is only a hint: the warning is shown anyway
            guests = []
        self._protect_dlg = D.ProtectionOffDialog(self.look, guests, self)
        return self._protect_dlg.exec() == D.ProtectionOffDialog.DialogCode.Accepted

    def run_steps(self, steps):
        if not steps:
            return self.finished()
        kind, what, value = steps.pop(0)
        if kind == "firewall":
            def fw_done(err):
                import client
                if err and err != client.NOT_INSTALLED:
                    self.fw_errors.append(err)
                self.run_steps(steps)
            self.ctx.firewall.set(value, fw_done)
            return
        if kind == "root":
            def done(err):
                if err:
                    self.errors.append(err)
                    return self.finished()
                self.run_steps(steps)
            self.ctx.client.call(what, [value], done)
            return
        try:
            if what == "guests":
                S.set_guest_flags(value, S.Conf())
            elif what == "public":
                if value:
                    conf = S.Conf()
                    guest = not conf.password_protected
                    S.add_share(PUBLIC_NAME if S.name_problem(PUBLIC_NAME, conf) is None else
                                S.unique_name(public_dir(), conf), public_dir(),
                                [(S.sid_of_user(S.me()), "F"), (S.EVERYONE, "F")], comment="Public folder",
                                guest_ok=guest, conf=conf)
                else:
                    S.stop_sharing(public_dir())
        except (S.Refused, S.NetFailed) as e:
            self.errors.append(str(e))
            return self.finished()
        QTimer.singleShot(0, lambda: self.run_steps(steps))

    def finished(self):
        self.busy = False
        self.save_btn.setText("Save changes")
        self.load()
        if self.errors:
            D.message(self, "Advanced sharing settings", "Not every change was saved.\n\n" + "\n".join(self.errors),
                      "error")
        elif self.fw_errors:
            self.bars.addWidget(D.Bar(self.look, "info", "Your sharing settings are saved, but the firewall wasn't "
                                      "changed: %s While the firewall is on, other PCs can't connect until File "
                                      "and Printer Sharing is allowed." % " ".join(self.fw_errors)))
            self.scroll.ensureVisible(0, 0)
        else:
            self.close()

    def status(self):
        return {"visible": self.isVisible(), "busy": self.busy, "wanted": self.wanted(),
                "initial": getattr(self, "initial", None), "firewall": getattr(self, "fw_state", None),
                "firewall_errors": getattr(self, "fw_errors", [])}
