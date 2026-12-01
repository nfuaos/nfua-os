"""The folder-sharing windows: Network access (Give access to > Specific people,
then "Your folder is shared."), Remove access, the Sharing page of Properties, Advanced Sharing,
Permissions for <share>, Select Users or Groups, and the network password box.

Every change goes through shares.py (usershares, as the user) or client.py (root service +
polkit); both refuse when shares.write_gate() says so, and the windows grey the buttons with the
same reason first."""

import os
import subprocess

from PyQt6.QtCore import QFileSystemWatcher, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QCursor, QGuiApplication, QIcon
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QGroupBox,
                             QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
                             QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QTabWidget, QToolButton,
                             QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

import icons
import shares as S
import sharenames as N



# --------------------------------------------------------------------------- small parts
class Link(QLabel):
    clicked = pyqtSignal()

    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setObjectName("link")
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self._text = text

    def enterEvent(self, e):
        if self.isEnabled():
            f = self.font()
            f.setUnderline(True)
            self.setFont(f)
        super().enterEvent(e)

    def leaveEvent(self, e):
        f = self.font()
        f.setUnderline(False)
        self.setFont(f)
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if self.isEnabled() and e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.pos()):
            self.clicked.emit()
        super().mouseReleaseEvent(e)


def label(text, name=None, wrap=True, selectable=False):
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    if selectable:
        lb.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lb


def ratio():
    """Device pixels per logical pixel: 1 in our own windows (Qt scaling off), 2 in a Qt-scaled host."""
    scr = QGuiApplication.primaryScreen()
    return scr.devicePixelRatio() if scr is not None else 1.0


def shield_button(look, text):
    b = QPushButton(text)
    icons.live(b, lambda: b.setIcon(QIcon(icons.shield(look.px(16), ratio()))))
    b.setIconSize(QSize(look.px(16), look.px(16)))
    return b


def live_people(view, look):
    """Rows of people (tree or list) get their icons again at a dark / light switch (by SID_ROLE)."""
    def draw():
        if hasattr(view, "topLevelItemCount"):
            items = [view.topLevelItem(i) for i in range(view.topLevelItemCount())]
            for it in items:
                sid = it.data(0, SID_ROLE)
                if sid:
                    it.setIcon(0, people_icon(look, sid))
        else:
            for i in range(view.count()):
                it = view.item(i)
                sid = it.data(SID_ROLE)
                if sid:
                    it.setIcon(people_icon(look, sid))
    view._nfua_redraw = draw


def strip(look, buttons, left=()):
    w = QWidget()
    w.setObjectName("strip")
    h = QHBoxLayout(w)
    h.setContentsMargins(look.px(12), look.px(10), look.px(12), look.px(10))
    h.setSpacing(look.px(8))
    for x in left:
        h.addWidget(x)
    h.addStretch(1)
    for b in buttons:
        b.setMinimumWidth(look.px(75))
        h.addWidget(b)
    return w


class Bar(QWidget):
    """A coloured box with a sign, text and optional button/link: warn (red), info (yellow), ok."""

    def __init__(self, look, kind, text, extra=None):
        super().__init__()
        self.setObjectName({"warn": "warn", "info": "info", "ok": "okbar"}[kind])
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        h = QHBoxLayout(self)
        h.setContentsMargins(look.px(8), look.px(6), look.px(8), look.px(6))
        h.setSpacing(look.px(8))
        sign = QLabel()
        sign.setPixmap({"warn": icons.error, "info": icons.warning, "ok": icons.info}[kind](look.px(16)))
        sign.setAlignment(Qt.AlignmentFlag.AlignTop)
        h.addWidget(sign)
        col = QVBoxLayout()
        col.setSpacing(look.px(4))
        self.text = label(text)
        col.addWidget(self.text)
        if extra is not None:
            row = QHBoxLayout()
            row.addWidget(extra)
            row.addStretch(1)
            col.addLayout(row)
        h.addLayout(col, 1)


def message(parent, title, text, kind="info"):
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    box.setIcon({"info": QMessageBox.Icon.Information, "warn": QMessageBox.Icon.Warning,
                 "error": QMessageBox.Icon.Critical}[kind])
    box.exec()


def ask_share_anyway(parent, verdict):
    box = QMessageBox(parent)
    box.setWindowTitle("Network access")
    box.setIcon(QMessageBox.Icon.Warning)
    box.setText("This folder may hold private data.")
    box.setInformativeText("\n".join(verdict.reasons + ([verdict.note] if verdict.note else [])) +
                           "\n\nAnyone you share it with can read it from another PC. Share it anyway?")
    yes = box.addButton("Share anyway", QMessageBox.ButtonRole.AcceptRole)
    no = box.addButton("Don't share", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(no)
    box.exec()
    return box.clickedButton() is yes


def launch(args):
    """Another window of this app as its own process (the session's environment)."""
    run = os.path.join(os.path.dirname(os.path.realpath(__file__)), "run.py")
    argv = ["/usr/bin/python3", run] + list(args)
    try:
        from nfua_common import scale
        env = scale.child_env(drop_prefixes=())
    except Exception:
        env = dict(os.environ)
    env.update(N.env_items())                       # tests: keep the private paths
    subprocess.Popen(argv, env=env, start_new_session=True, stdin=subprocess.DEVNULL)


class Ctx:
    """What the windows share: the look, the root-service client (made when first needed)."""

    def __init__(self, look, in_process=True):
        self.look = look
        self.in_process = in_process
        self._client = None
        self.svc_state = None

    @property
    def client(self):
        if self._client is None:
            import client
            self._client = client.Client()
        return self._client

    @property
    def firewall(self):
        import client
        return client.firewall(self.client)

    def service_state(self, refresh=False):
        if self.svc_state is None or refresh:
            self.svc_state = self.client.state() if S.service_installed() or \
                N.env("BUS_ADDRESS") else None
        return self.svc_state

    def open(self, what, path=None, parent=None):
        """Open another window: in this process (our own app) or as a process (the Explorer)."""
        if not self.in_process:
            launch(["--" + what] + ([path] if path else []))
            return
        if what == "share":
            NetworkAccess(self, path, parent).exec()
        elif what == "stop":
            StopSharing(self, path, parent).exec()
        elif what == "advanced-sharing":
            AdvancedSharing(self, path, parent).exec()
        elif what == "password":
            PasswordDialog(self, parent).exec()
        elif what in ("advanced", "list"):
            launch(["--advanced"])


SID_ROLE = Qt.ItemDataRole.UserRole + 41   # the sid of a people row (its icon is drawn again at a switch)


def people_icon(look, sid, n=16):
    return QIcon(icons.people(look.px(n)) if sid == S.EVERYONE else icons.person(look.px(n)))


def file_sharing_on(units):
    return bool(units and units.get("smbd", {}).get("active"))


# --------------------------------------------------------------------------- Network access (File Sharing)
class NetworkAccess(QDialog):
    """Give access to > Specific people...: choose people, Share, then "Your folder is shared."."""

    def __init__(self, ctx, path, parent=None):
        super().__init__(parent)
        self.ctx, self.look, self.path = ctx, ctx.look, os.path.realpath(path)
        px = self.look.px
        self.setWindowTitle("Network access")
        self.setWindowIcon(icons.app_icon())
        self.conf = S.Conf()
        self.existing = S.shares_for(self.path, self.conf)
        self.share = self.existing[0] if self.existing else None
        self.verdict = S.check_folder(self.path)
        self.gate = S.write_gate()
        self.units = S.unit_states()
        self.result_name = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.body = QWidget()
        self.body.setObjectName("wizard")
        self.body.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.bl = QVBoxLayout(self.body)
        self.bl.setContentsMargins(px(30), px(20), px(30), px(16))
        self.bl.setSpacing(px(8))
        lay.addWidget(self.body, 1)
        self.share_btn = QPushButton("&Share")
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.reject)
        self.share_btn.clicked.connect(self.do_share)
        self.share_btn.setDefault(True)
        self.strip = strip(self.look, [self.share_btn, self.cancel_btn])
        lay.addWidget(self.strip)
        self.page_people()
        self.resize(px(640), px(470))

    # ---- page 1
    def page_people(self):
        px = self.look.px
        bl = self.bl
        bl.addWidget(label("Choose people to share with", "head"))
        bl.addWidget(label("Type a name and then click Add, or click the arrow to find someone."))
        row = QHBoxLayout()
        self.name_box = QComboBox()
        self.name_box.setEditable(True)
        for sid, name in S.people_choices():
            if name != S.me():
                self.name_box.addItem(name, sid)
        self.name_box.setCurrentIndex(-1)
        self.name_box.setMinimumWidth(px(300))
        self.add_btn = QPushButton("&Add")
        self.add_btn.clicked.connect(self.add_typed)
        row.addWidget(self.name_box)
        row.addWidget(self.add_btn)
        row.addStretch(1)
        bl.addLayout(row)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Name", "Permission Level"])
        self.tree.setRootIsDecorated(False)
        self.tree.setIconSize(QSize(px(16), px(16)))
        live_people(self.tree, self.look)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        hdr = self.tree.header()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.resizeSection(1, px(160))
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        bl.addWidget(self.tree, 1)
        self.rows = {}                                # sid -> (item, letter)
        self.add_row(S.sid_of_user(S.me()), "F", owner=True)
        if self.share:
            for sid, letter in self.share.acl:
                if sid != S.sid_of_user(S.me()) and letter in ("R", "F"):
                    self.add_row(sid, letter)
        self.trouble = Link("I'm having trouble sharing")
        self.trouble.clicked.connect(self.show_trouble)
        self.bars = QVBoxLayout()
        self.bars.setSpacing(px(6))
        bl.addLayout(self.bars)
        tl = QHBoxLayout()
        tl.addWidget(self.trouble)
        tl.addStretch(1)
        bl.addLayout(tl)
        self.anyway = None
        self.show_problems()

    def show_problems(self):
        problems = []
        st = S.usershare_dir_state(self.conf)
        if self.verdict.level == "refuse":
            problems.append(("warn", " ".join(self.verdict.reasons)))
        if st != "ok":
            problems.append(("info", S.USERSHARE_PROBLEMS[st]))
        if self.gate:
            problems.append(("info", self.gate))
        for kind, text in problems:
            self.bars.addWidget(Bar(self.look, kind, text))
        if self.verdict.level == "warn" and not problems:
            self.anyway = QCheckBox("Share it anyway")
            self.anyway.toggled.connect(self.update_buttons)
            self.bars.addWidget(Bar(self.look, "warn", "\n".join(self.verdict.reasons) +
                                    ("\n" + self.verdict.note if self.verdict.note else ""), self.anyway))
        self.blocked = bool(problems)
        self.update_buttons()

    def update_buttons(self):
        ok = not self.blocked and (self.anyway is None or self.anyway.isChecked())
        self.share_btn.setEnabled(ok)
        for w in (self.name_box, self.add_btn):
            w.setEnabled(not self.blocked)
        for sid, (item, _l) in self.rows.items():
            btn = getattr(self.tree.itemWidget(item, 1), "button", None)
            if btn is not None:
                btn.setEnabled(not self.blocked)
        if self.blocked:
            self.share_btn.setToolTip("Sharing isn't possible right now; the box above says why.")
        else:
            self.share_btn.setToolTip("")

    def add_row(self, sid, letter, owner=False):
        if sid in self.rows:
            return
        item = QTreeWidgetItem([S.sid_name(sid), ""])
        item.setIcon(0, people_icon(self.look, sid))
        item.setData(0, SID_ROLE, sid)
        self.tree.addTopLevelItem(item)
        if owner:
            lb = QLabel("Owner")
            lb.setContentsMargins(self.look.px(4), 0, 0, 0)
            self.tree.setItemWidget(item, 1, lb)
        else:
            btn = QToolButton()
            btn.setObjectName("level")
            btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            m = QMenu(btn)
            for key, text in (("R", "Read"), ("F", "Read/Write")):
                a = QAction(text, m)
                a.setCheckable(True)
                a.triggered.connect(lambda _c=False, s=sid, k=key: self.set_level(s, k))
                m.addAction(a)
            m.addSeparator()
            m.addAction("Remove", lambda s=sid: self.remove_row(s))
            btn.setMenu(m)
            cell = QWidget()
            h = QHBoxLayout(cell)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(btn)
            h.addStretch(1)
            cell.button = btn
            self.tree.setItemWidget(item, 1, cell)
        self.rows[sid] = (item, letter)
        self.set_level(sid, letter)

    def set_level(self, sid, letter):
        item, _old = self.rows[sid]
        self.rows[sid] = (item, letter)
        w = getattr(self.tree.itemWidget(item, 1), "button", None)
        if w is not None:
            w.setText({"R": "Read", "F": "Read/Write"}[letter] + "  ▾")
            for a in w.menu().actions():
                if a.isCheckable():
                    a.setChecked(a.text() == {"R": "Read", "F": "Read/Write"}[letter])

    def remove_row(self, sid):
        item, _l = self.rows.pop(sid)
        self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(item))

    def add_typed(self):
        text = self.name_box.currentText().strip()
        sid = S.resolve_name(text)
        if sid is None:
            message(self, "Network access", "\"%s\" was not found. Choose a name from the list "
                    "(people who can sign in to this PC, or Everyone)." % text, "warn")
            return
        self.add_row(sid, "R")                    # default: Read
        self.name_box.setCurrentIndex(-1)
        self.name_box.setEditText("")

    def show_trouble(self):
        message(self, "Network access", TROUBLE_TEXT % {"host": S.hostname()})

    def acl(self):
        return [(sid, letter) for sid, (_i, letter) in self.rows.items()]

    def do_share(self):
        acl = self.acl()
        protected = self.conf.password_protected
        guest = (not protected) and any(s == S.EVERYONE for s, _l in acl)
        name = self.share.name if self.share else S.unique_name(self.path, self.conf)
        comment = self.share.comment if self.share else ""
        try:
            S.add_share(name, self.path, acl, comment=comment, guest_ok=guest, replace=bool(self.share),
                        conf=self.conf, allow_warned=self.verdict.level == "warn" and self.anyway is not None
                        and self.anyway.isChecked())
        except (S.Refused, S.NetFailed) as e:
            message(self, "Network access", "The folder couldn't be shared.\n\n%s" % e, "error")
            return
        self.result_name = name
        self.page_done(name)

    # ---- page 2
    def page_done(self, name):
        px = self.look.px
        while self.bl.count():
            it = self.bl.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
            elif it.layout():
                _clear(it.layout())
        self.done_head = label("Almost ready to share", "head")
        self.bl.addWidget(self.done_head)
        self.bl.addWidget(label("Copy a network path below to open this folder from another PC."))
        box = QFrame()
        box.setObjectName("page")
        box.setFrameShape(QFrame.Shape.Box)
        g = QGridLayout(box)
        g.setContentsMargins(px(10), px(10), px(10), px(10))
        g.setHorizontalSpacing(px(10))
        g.setVerticalSpacing(px(6))
        pic = QLabel()
        icons.live(pic, lambda: pic.setPixmap(icons.shared_folder(px(32), ratio())))
        g.addWidget(pic, 0, 0, 3, 1, Qt.AlignmentFlag.AlignTop)
        g.addWidget(label(os.path.basename(self.path) or self.path, "bold"), 0, 1, 1, 2)
        self.net_path = S.network_path(name)
        g.addWidget(label(self.net_path, selectable=True), 1, 1)
        self.copy_path_btn = QPushButton("Copy path")
        self.copy_path_btn.clicked.connect(lambda: self._copy_with_feedback(self.copy_path_btn, self.net_path, "Copy path"))
        g.addWidget(self.copy_path_btn, 1, 2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        alt = ["\\\\%s\\%s" % (a, name) for a in S.addresses()]
        self.copy_ip_btn = None
        if alt:
            g.addWidget(label("If another PC can't find %s by name: %s" % (S.hostname(), "  ".join(alt)), "dim",
                              selectable=True), 2, 1)
            self.copy_ip_btn = QPushButton("Copy IP")
            self.copy_ip_btn.clicked.connect(lambda: self._copy_with_feedback(self.copy_ip_btn, alt[0], "Copy IP"))
            g.addWidget(self.copy_ip_btn, 2, 2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        g.setColumnStretch(1, 1)
        self.bl.addWidget(box)
        self.after_bars = QVBoxLayout()
        self.bl.addLayout(self.after_bars)
        self.fill_after_bars()
        show_all = Link("Show me all the network shares on this computer.")
        show_all.clicked.connect(lambda: self.ctx.open("list"))
        self.bl.addWidget(show_all)
        self.bl.addStretch(1)
        # strip: Done on the right
        lay = self.layout()
        lay.removeWidget(self.strip)
        self.strip.deleteLater()
        done = QPushButton("&Done")
        done.setDefault(True)
        done.clicked.connect(self.accept)
        self.strip = strip(self.look, [done])
        lay.addWidget(self.strip)
        self.done_btn = done

    def fill_after_bars(self):
        _clear(self.after_bars)
        units = S.unit_states()
        ready = True
        if not units["smbd"]["installed"] and not units["smbd"]["program"]:
            ready = False
            self.after_bars.addWidget(Bar(self.look, "info", "Samba (the file sharing server) isn't installed, "
                                          "so other PCs can't open the folder yet."))
        elif not file_sharing_on(units):
            ready = False
            btn = shield_button(self.look, "Turn on file sharing")
            btn.clicked.connect(lambda: self.turn_on(btn))
            if self.gate:
                btn.setEnabled(False)
                btn.setToolTip(self.gate)
            self.after_bars.addWidget(Bar(self.look, "info", "File sharing is turned off, so other PCs can't "
                                          "open this folder yet.", btn))
        if self.conf.password_protected:
            st = self.ctx.service_state()
            if st is not None and st.get("has_password") is False:
                ready = False
                btn = shield_button(self.look, "Set network password...")
                btn.clicked.connect(lambda: (self.ctx.open("password", parent=self), self.refresh_service()))
                if self.gate:
                    btn.setEnabled(False)
                    btn.setToolTip(self.gate)
                self.after_bars.addWidget(Bar(self.look, "info", "Other PCs sign in as %s with a network "
                                              "password, and it isn't set yet." % S.me(), btn))
        if getattr(self, "done_head", None) is not None:
            self.done_head.setText("\u2713 Your folder is shared" if ready else "Almost ready to share")

    def refresh_service(self):
        self.ctx.service_state(refresh=True)
        self.fill_after_bars()

    def turn_on(self, btn):
        """smbd on through the sharing service, then the firewall's File and Printer Sharing;
        a firewall refusal is shown, sharing is not rolled back."""
        btn.setEnabled(False)
        btn.setText("Waiting for permission...")

        def fw_done(err):
            self.fill_after_bars()
            import client
            if err and err != client.NOT_INSTALLED:
                self.after_bars.addWidget(Bar(self.look, "info", "File sharing is on, but the firewall wasn't "
                                              "changed: %s Other PCs can't connect while the firewall is on and "
                                              "File and Printer Sharing isn't allowed." % err))

        def done(err):
            if err:
                message(self, "Network access", err, "error")
                self.fill_after_bars()
                return
            self.ctx.firewall.set(True, fw_done)
        self.ctx.client.call("SetFileSharing", [True], done)

    def _copy_with_feedback(self, btn, text, label_text):
        QGuiApplication.clipboard().setText(text)
        btn.setText("Copied \u2713")
        gen = getattr(btn, "_copy_gen", 0) + 1
        btn._copy_gen = gen
        QTimer.singleShot(1500, lambda b=btn, t=label_text, g=gen: (
            b.setText(t) if getattr(b, "_copy_gen", 0) == g else None
        ))

    def copy(self):
        QGuiApplication.clipboard().setText(self.net_path)


def _clear(layout):
    while layout.count():
        it = layout.takeAt(0)
        if it.widget():
            it.widget().deleteLater()
        elif it.layout():
            _clear(it.layout())


TROUBLE_TEXT = """Sharing a folder from this PC needs:

• Samba (the file sharing server) installed and file sharing turned on (Control Panel > \
Advanced sharing settings).
• With password protected sharing on: a network password for you (Set network password... \
on the same page). The other PC signs in to %(host)s with your user name and that password.
• The other PC finds %(host)s under Network when network discovery is on (wsdd). If the name \
doesn't work, type the address shown on the "Your folder is shared." page.
• Your home folder, ~/.ssh, ~/.config and ~/.local can't be shared: they hold your keys and \
passwords."""


# --------------------------------------------------------------------------- Remove access
class StopSharing(QDialog):
    def __init__(self, ctx, path, parent=None):
        super().__init__(parent)
        self.ctx, self.look, self.path = ctx, ctx.look, os.path.realpath(path)
        px = self.look.px
        self.setWindowTitle("Network access")
        self.setWindowIcon(icons.app_icon())
        self.gate = S.write_gate()
        self.shares = S.shares_for(self.path)
        self.stopped = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        body = QWidget()
        body.setObjectName("wizard")
        body.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bl = QVBoxLayout(body)
        bl.setContentsMargins(px(30), px(20), px(30), px(16))
        bl.setSpacing(px(8))
        name = os.path.basename(self.path) or self.path
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        if not self.shares:
            bl.addWidget(label("\"%s\" isn't shared." % name, "head"))
            bl.addWidget(label("No one on another PC can open this folder through this PC."))
            cancel.setText("Close")
        else:
            bl.addWidget(label("Do you want to stop sharing \"%s\"?" % name, "head"))
            self.stop_btn = self.cmdlink(bl, "Stop sharing", "No one will be able to open %s from another PC."
                                         % ", ".join(S.network_path(s.name) for s in self.shares))
            self.stop_btn.clicked.connect(self.do_stop)
            change = self.cmdlink(bl, "Change sharing permissions",
                                  "Choose who can open the folder and whether they can change files in it.")
            change.clicked.connect(self.do_change)
            if self.gate:
                self.stop_btn.setEnabled(False)
                change.setEnabled(False)
                bl.addWidget(Bar(self.look, "info", self.gate))
        bl.addStretch(1)
        lay.addWidget(body, 1)
        lay.addWidget(strip(self.look, [cancel]))
        self.resize(px(560), px(300))

    def cmdlink(self, layout, title, note):
        px = self.look.px
        b = QPushButton("→  " + title)
        b.setObjectName("cmdlink")
        b.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        layout.addWidget(b)
        n = label(note, "cmdnote")
        n.setContentsMargins(px(30), 0, 0, px(6))
        layout.addWidget(n)
        return b

    def do_stop(self):
        try:
            self.stopped = S.stop_sharing(self.path)
        except (S.Refused, S.NetFailed) as e:
            message(self, "Network access", "Sharing couldn't be stopped.\n\n%s" % e, "error")
            return
        self.accept()

    def do_change(self):
        self.hide()
        self.ctx.open("share", self.path, self.parent())
        self.accept()


# --------------------------------------------------------------------------- the Sharing page
class SharingPage(QWidget):
    """Properties > Sharing. In the Explorer it is built with Look(1.0) and in_process=False: the
    buttons start this app's windows as their own processes, the page follows the usershare
    folder and refreshes when it changes."""

    def __init__(self, ctx, path, parent=None):
        super().__init__(parent)
        self.ctx, self.look, self.path = ctx, ctx.look, os.path.realpath(path)
        px = self.look.px
        self.setObjectName("page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(10), px(8), px(10), px(10))
        lay.setSpacing(px(8))
        # Network File and Folder Sharing
        g1 = QGroupBox("Network File and Folder Sharing")
        v1 = QGridLayout(g1)
        v1.setContentsMargins(px(10), px(14), px(10), px(10))
        v1.setHorizontalSpacing(px(10))
        pic = QLabel()
        self.pic = pic
        self.pic_shared = False
        icons.live(pic, lambda: pic.setPixmap((icons.shared_folder if self.pic_shared else icons.folder)(
            px(32), ratio())))
        v1.addWidget(pic, 0, 0, 2, 1, Qt.AlignmentFlag.AlignTop)
        self.name_lb = label(os.path.basename(self.path) or self.path)
        self.state_lb = label("Not Shared", "dim")
        v1.addWidget(self.name_lb, 0, 1)
        v1.addWidget(self.state_lb, 1, 1)
        v1.addWidget(label("Network Path:"), 2, 0, 1, 2)
        self.path_lb = label("Not Shared", selectable=True)
        v1.addWidget(self.path_lb, 3, 0, 1, 2)
        self.share_btn = QPushButton("&Share...")
        self.share_btn.clicked.connect(lambda: self.ctx.open("share", self.path, self.window()) or self.refresh())
        row = QHBoxLayout()
        row.addWidget(self.share_btn)
        row.addStretch(1)
        v1.addLayout(row, 4, 0, 1, 2)
        v1.setColumnStretch(1, 1)
        lay.addWidget(g1)
        # Advanced Sharing
        g2 = QGroupBox("Advanced Sharing")
        v2 = QVBoxLayout(g2)
        v2.setContentsMargins(px(10), px(14), px(10), px(10))
        v2.addWidget(label("Set custom permissions, create multiple shares, and set other advanced sharing options."))
        self.adv_btn = shield_button(self.look, "A&dvanced Sharing...")
        self.adv_btn.clicked.connect(lambda: self.ctx.open("advanced-sharing", self.path, self.window())
                                     or self.refresh())
        row = QHBoxLayout()
        row.addWidget(self.adv_btn)
        row.addStretch(1)
        v2.addLayout(row)
        lay.addWidget(g2)
        # Password Protection
        g3 = QGroupBox("Password Protection")
        v3 = QVBoxLayout(g3)
        v3.setContentsMargins(px(10), px(14), px(10), px(10))
        self.pw_lb = label("")
        v3.addWidget(self.pw_lb)
        link = Link("Network and Sharing Center")
        link.clicked.connect(lambda: self.ctx.open("advanced"))
        v3.addWidget(link)
        lay.addWidget(g3)
        lay.addStretch(1)
        self.watch = QFileSystemWatcher(self)
        self.watch.directoryChanged.connect(lambda _p: QTimer.singleShot(150, self.refresh))
        self.refresh()

    def refresh(self):
        conf = S.Conf()
        if os.path.isdir(conf.usershare_dir) and conf.usershare_dir not in self.watch.directories():
            self.watch.addPath(conf.usershare_dir)
        mine = S.shares_for(self.path, conf)
        px = self.look.px
        if mine:
            self.state_lb.setText("Shared")
            self.path_lb.setText("\n".join(S.network_path(s.name) for s in mine))
            self.pic_shared = True
            self.pic._nfua_redraw()
        else:
            self.state_lb.setText("Not Shared")
            self.path_lb.setText("Not Shared")
            self.pic_shared = False
            self.pic._nfua_redraw()
        if conf.password_protected:
            self.pw_lb.setText("People must have a user account and password for this computer to access "
                               "shared folders.\nTo change this setting, use the Network and Sharing Center.")
        else:
            self.pw_lb.setText("Password protected sharing is off: anyone on your network can open folders "
                               "shared with Everyone.\nTo change this setting, use the Network and Sharing Center.")
        v = S.check_folder(self.path, scan=False)
        refused = v.level == "refuse"
        for b in (self.share_btn, self.adv_btn):
            b.setEnabled(not refused)
            b.setToolTip(" ".join(v.reasons) if refused else "")
        self.verdict = v


class PropertiesWindow(QDialog):
    """"<folder> Properties" with the Sharing tab (nfua-sharing --properties PATH)."""

    def __init__(self, ctx, path, parent=None):
        super().__init__(parent)
        self.ctx, self.look = ctx, ctx.look
        px = self.look.px
        name = os.path.basename(os.path.realpath(path)) or path
        self.setWindowTitle("%s Properties" % name)
        self.setWindowIcon(icons.app_icon())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(8), px(8), px(8), 0)
        self.tabs = QTabWidget()
        self.page = SharingPage(ctx, path)
        self.tabs.addTab(self.page, "Sharing")
        lay.addWidget(self.tabs, 1)
        ok, cancel, apply_ = QPushButton("OK"), QPushButton("Cancel"), QPushButton("&Apply")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        apply_.setEnabled(False)            # every change applies in its own window
        st = strip(self.look, [ok, cancel, apply_])
        st.setObjectName("")
        lay.addWidget(st)
        self.resize(px(380), px(470))


# --------------------------------------------------------------------------- Permissions
RIGHTS = ("full", "change", "read")
RIGHT_TEXT = {"full": "Full Control", "change": "Change", "read": "Read"}


def letter_rights(letter):
    """(allow, deny) sets shown for a usershare letter."""
    return {"F": ({"full", "change", "read"}, set()), "R": ({"read"}, set()),
            "D": (set(), {"full", "change", "read"})}.get(letter, (set(), set()))


def click_letter(letter, column, right, ticked):
    """The new letter after a tick in the grid (Samba shares know only R, F and D)."""
    if column == "allow":
        if right in ("full", "change"):
            return "F" if ticked else ("R" if letter == "F" else letter)
        return ("R" if letter in (None, "D") else letter) if ticked else None
    if right == "read":
        return "D" if ticked else None
    return letter


class PermissionsDialog(QDialog):
    def __init__(self, ctx, share_name, acl, parent=None):
        super().__init__(parent)
        self.ctx, self.look = ctx, ctx.look
        px = self.look.px
        self.setWindowTitle("Permissions for %s" % share_name)
        self.setWindowIcon(icons.app_icon())
        self.entries = [[sid, letter] for sid, letter in acl]
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(8), px(8), px(8), 0)
        tabs = QTabWidget()
        page = QWidget()
        page.setObjectName("page")
        page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        pl = QVBoxLayout(page)
        pl.setContentsMargins(px(10), px(10), px(10), px(10))
        names_lb = label("&Group or user names:")
        pl.addWidget(names_lb)
        self.list = QListWidget()
        names_lb.setBuddy(self.list)
        self.list.setObjectName("people")
        self.list.setIconSize(QSize(px(16), px(16)))
        live_people(self.list, self.look)
        self.list.currentRowChanged.connect(self.show_entry)
        pl.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        add, self.remove_btn = QPushButton("A&dd..."), QPushButton("&Remove")
        add.clicked.connect(self.add)
        self.remove_btn.clicked.connect(self.remove)
        row.addWidget(add)
        row.addWidget(self.remove_btn)
        pl.addLayout(row)
        grid = QGridLayout()
        self.perm_for = label("Permissions", wrap=False)
        grid.addWidget(self.perm_for, 0, 0)
        grid.addWidget(label("Allow", wrap=False), 0, 1, Qt.AlignmentFlag.AlignHCenter)
        grid.addWidget(label("Deny", wrap=False), 0, 2, Qt.AlignmentFlag.AlignHCenter)
        self.boxes = {}
        for i, r in enumerate(RIGHTS):
            grid.addWidget(label(RIGHT_TEXT[r], wrap=False), i + 1, 0)
            for j, col in enumerate(("allow", "deny")):
                cb = QCheckBox()
                cb.clicked.connect(lambda t, c=col, rr=r: self.tick(c, rr, t))
                if col == "deny" and r != "read":
                    cb.setEnabled(False)
                    cb.setToolTip("Samba shares can deny all access (Deny Read) but not just changing files.")
                grid.addWidget(cb, i + 1, j + 1, Qt.AlignmentFlag.AlignHCenter)
                self.boxes[(col, r)] = cb
        grid.setColumnStretch(0, 1)
        grid.setColumnMinimumWidth(1, px(60))
        grid.setColumnMinimumWidth(2, px(60))
        pl.addLayout(grid)
        pl.addWidget(label("Here Change and Full Control are the same: read and write. Read is read only; "
                           "Deny Read keeps the person out.", "note"))
        tabs.addTab(page, "Share Permissions")
        lay.addWidget(tabs, 1)
        ok, cancel, self.apply_btn = QPushButton("OK"), QPushButton("Cancel"), QPushButton("&Apply")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        self.apply_btn.setEnabled(False)
        self.applied_acl = None
        self.apply_btn.clicked.connect(self.apply)
        st = strip(self.look, [ok, cancel, self.apply_btn])
        st.setObjectName("")
        lay.addWidget(st)
        self.fill()
        self.resize(px(380), px(440))

    def fill(self, select=0):
        self.list.clear()
        for sid, _l in self.entries:
            it = QListWidgetItem(people_icon(self.look, sid), S.sid_name(sid), self.list)
            it.setData(SID_ROLE, sid)
        if self.entries:
            self.list.setCurrentRow(min(select, len(self.entries) - 1))
        else:
            self.show_entry(-1)

    def show_entry(self, row):
        has = 0 <= row < len(self.entries)
        self.remove_btn.setEnabled(has)
        letter = self.entries[row][1] if has else None
        allow, deny = letter_rights(letter)
        self.perm_for.setText("Permissions for %s" % (S.sid_name(self.entries[row][0]) if has else ""))
        for (col, r), cb in self.boxes.items():
            cb.setChecked(r in (allow if col == "allow" else deny))
            if col == "allow" or r == "read":
                cb.setEnabled(has)

    def tick(self, column, right, ticked):
        row = self.list.currentRow()
        if not 0 <= row < len(self.entries):
            return
        self.entries[row][1] = click_letter(self.entries[row][1], column, right, ticked)
        self.show_entry(row)
        self.apply_btn.setEnabled(True)

    def add(self):
        d = SelectUsers(self.ctx, self)
        if d.exec() and d.sids:
            for sid in d.sids:
                if sid not in [e[0] for e in self.entries]:
                    self.entries.append([sid, "R"])
            self.fill(len(self.entries) - 1)
            self.apply_btn.setEnabled(True)

    def remove(self):
        row = self.list.currentRow()
        if 0 <= row < len(self.entries):
            del self.entries[row]
            self.fill(row)
            self.apply_btn.setEnabled(True)

    def acl(self):
        return [(sid, l) for sid, l in self.entries if l in ("R", "F", "D")]

    def apply(self):
        self.applied_acl = self.acl()
        self.apply_btn.setEnabled(False)

    def result_acl(self):
        """Run the dialog: the ACL from OK, else from the last Apply, else None."""
        return self.acl() if self.exec() else self.applied_acl


class SelectUsers(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.look = ctx.look
        px = self.look.px
        self.sids = []
        self.setWindowTitle("Select Users or Groups")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(12), px(12), px(12), px(12))
        g = QGridLayout()
        g.addWidget(label("Select this object type:"), 0, 0, 1, 2)
        t = QLineEdit("Users or Built-in security principals")
        t.setReadOnly(True)
        g.addWidget(t, 1, 0)
        ob = QPushButton("&Object Types...")
        ob.setEnabled(False)
        g.addWidget(ob, 1, 1)
        g.addWidget(label("From this location:"), 2, 0, 1, 2)
        loc = QLineEdit(S.hostname())
        loc.setReadOnly(True)
        g.addWidget(loc, 3, 0)
        lb = QPushButton("&Locations...")
        lb.setEnabled(False)
        g.addWidget(lb, 3, 1)
        g.addWidget(label("Enter the object names to select (one per line or separated by ;):"), 4, 0, 1, 2)
        self.names = QPlainTextEdit()
        self.names.setPlaceholderText("Everyone; %s" % S.me())
        g.addWidget(self.names, 5, 0)
        check = QPushButton("&Check Names")
        check.clicked.connect(self.check)
        g.addWidget(check, 5, 1, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(g)
        lay.addWidget(label("Known here: %s" % ", ".join([n for _s, n in S.people_choices()]), "note"))
        row = QHBoxLayout()
        row.addStretch(1)
        ok, cancel = QPushButton("OK"), QPushButton("Cancel")
        ok.setDefault(True)
        ok.clicked.connect(self.ok)
        cancel.clicked.connect(self.reject)
        row.addWidget(ok)
        row.addWidget(cancel)
        lay.addLayout(row)
        self.resize(px(460), px(280))

    def parse(self):
        parts = [p.strip() for p in self.names.toPlainText().replace("\n", ";").split(";") if p.strip()]
        found, missing = [], []
        for p in parts:
            sid = S.resolve_name(p)
            (found if sid else missing).append((p, sid))
        return found, missing

    def check(self):
        found, missing = self.parse()
        if missing:
            message(self, "Name Not Found", "An object named \"%s\" cannot be found. Check the name and try "
                    "again." % missing[0][0], "warn")
        self.names.setPlainText("; ".join(S.sid_name(s) for _p, s in found) +
                                ("; " + "; ".join(p for p, _s in missing) if missing else ""))
        return not missing

    def ok(self):
        found, missing = self.parse()
        if missing:
            self.check()
            return
        self.sids = [s for _p, s in found]
        self.accept()


# --------------------------------------------------------------------------- Advanced Sharing
class AdvancedSharing(QDialog):
    def __init__(self, ctx, path, parent=None):
        super().__init__(parent)
        self.ctx, self.look, self.path = ctx, ctx.look, os.path.realpath(path)
        px = self.look.px
        self.setWindowTitle("Advanced Sharing")
        self.setWindowIcon(icons.app_icon())
        self.conf = S.Conf()
        self.gate = S.write_gate()
        self.verdict = S.check_folder(self.path)
        self.load()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(12), px(12), px(12), 0)
        lay.setSpacing(px(8))
        self.share_cb = QCheckBox("&Share this folder")
        self.share_cb.setChecked(bool(self.model))
        self.share_cb.toggled.connect(self.on_toggle)
        lay.addWidget(self.share_cb)
        g = QGroupBox("Settings")
        gl = QGridLayout(g)
        gl.setContentsMargins(px(10), px(14), px(10), px(10))
        name_lb = label("Share &name:", wrap=False)
        gl.addWidget(name_lb, 0, 0, 1, 3)
        self.name_combo = QComboBox()
        name_lb.setBuddy(self.name_combo)
        self.name_combo.setEditable(not self.model)
        self.name_combo.currentIndexChanged.connect(self.on_pick)
        gl.addWidget(self.name_combo, 1, 0, 1, 3)
        self.add_btn, self.rm_btn = QPushButton("A&dd"), QPushButton("Remo&ve")
        self.add_btn.clicked.connect(self.add_name)
        self.rm_btn.clicked.connect(self.remove_name)
        brow = QHBoxLayout()
        brow.addWidget(self.add_btn)
        brow.addWidget(self.rm_btn)
        brow.addStretch(1)
        gl.addLayout(brow, 2, 0, 1, 3)
        lim = label("&Limit the number of simultaneous users to:", wrap=False)
        self.limit = QSpinBox()
        self.limit.setRange(1, 20)
        self.limit.setValue(20)
        lim.setBuddy(self.limit)
        lim.setEnabled(False)
        self.limit.setEnabled(False)
        self.limit.setToolTip("Folders shared by a user (Samba usershares) have no user limit.")
        lim.setToolTip(self.limit.toolTip())
        gl.addWidget(lim, 3, 0, 1, 2)
        gl.addWidget(self.limit, 3, 2)
        com_lb = label("&Comments:", wrap=False)
        gl.addWidget(com_lb, 4, 0, 1, 3)
        self.comment = QPlainTextEdit()
        com_lb.setBuddy(self.comment)
        self.comment.setFixedHeight(px(52))
        self.comment.textChanged.connect(self.on_comment)
        gl.addWidget(self.comment, 5, 0, 1, 3)
        self.perm_btn, self.cache_btn = QPushButton("&Permissions"), QPushButton("C&aching")
        self.perm_btn.clicked.connect(self.permissions)
        self.cache_btn.setEnabled(False)
        self.cache_btn.setToolTip("Offline files caching isn't available on this PC.")
        prow = QHBoxLayout()
        prow.addWidget(self.perm_btn)
        prow.addWidget(self.cache_btn)
        prow.addStretch(1)
        gl.addLayout(prow, 6, 0, 1, 3)
        self.group = g
        lay.addWidget(g)
        self.bars = QVBoxLayout()
        lay.addLayout(self.bars)
        problems = []
        if self.verdict.level == "refuse":
            problems.append(("warn", " ".join(self.verdict.reasons)))
        st = S.usershare_dir_state(self.conf)
        if st != "ok":
            problems.append(("info", S.USERSHARE_PROBLEMS[st]))
        if self.gate:
            problems.append(("info", self.gate))
        for kind, text in problems:
            self.bars.addWidget(Bar(self.look, kind, text))
        self.blocked = bool(problems)
        lay.addStretch(1)
        ok, cancel, self.apply_btn = QPushButton("OK"), QPushButton("Cancel"), QPushButton("&Apply")
        ok.setDefault(True)
        ok.clicked.connect(self.ok)
        cancel.clicked.connect(self.reject)
        self.apply_btn.clicked.connect(self.apply)
        self.ok_btn = ok
        st = strip(self.look, [ok, cancel, self.apply_btn])
        st.setObjectName("")
        lay.addWidget(st)
        self.dirty = False
        self.fill_names()
        self.on_toggle(self.share_cb.isChecked(), init=True)
        self.resize(px(400), px(450))

    def load(self):
        """model: name -> {comment, acl, existed}; removed: names to delete on Apply."""
        self.model, self.removed = {}, set()
        for s in S.shares_for(self.path, self.conf):
            self.model[s.name] = {"comment": s.comment, "acl": list(s.acl), "existed": True, "guest": s.guest_ok}
        self.order = list(self.model)

    def fill_names(self, pick=None):
        self.name_combo.blockSignals(True)
        self.name_combo.clear()
        if self.model:
            self.name_combo.setEditable(False)
            for n in self.order:
                self.name_combo.addItem(n)
            self.name_combo.setCurrentIndex(self.order.index(pick) if pick in self.order else 0)
        else:
            self.name_combo.setEditable(True)
            self.name_combo.setEditText(S.unique_name(self.path, self.conf))
        self.name_combo.blockSignals(False)
        self.on_pick()

    def current(self):
        if not self.model:
            return None
        n = self.name_combo.currentText()
        return n if n in self.model else None

    def on_pick(self, *_):
        n = self.current()
        self.comment.blockSignals(True)
        self.comment.setPlainText(self.model[n]["comment"] if n else "")
        self.comment.blockSignals(False)
        self.rm_btn.setEnabled(bool(n) and len(self.order) > 0 and self.share_cb.isChecked() and not self.blocked)

    def on_comment(self):
        n = self.current()
        if n:
            self.model[n]["comment"] = self.comment.toPlainText().replace("\n", " ")
        self.dirty = True

    def on_toggle(self, on, init=False):
        self.group.setEnabled(on and not self.blocked)
        self.limit.setEnabled(False)
        self.cache_btn.setEnabled(False)
        self.share_cb.setEnabled(not self.blocked)
        self.apply_btn.setEnabled(False if init else not self.blocked)
        if not init:
            self.dirty = True
        self.on_pick()

    def add_name(self):
        d = NewShare(self.ctx, self.path, self.conf, [n for n in self.order], self)
        if d.exec():
            self.model[d.name] = {"comment": d.comment_text, "acl": d.acl, "existed": False, "guest": False}
            self.order.append(d.name)
            self.removed.discard(d.name)
            self.fill_names(d.name)
            self.dirty = True
            self.apply_btn.setEnabled(True)

    def remove_name(self):
        n = self.current()
        if not n:
            return
        if self.model[n]["existed"]:
            self.removed.add(n)
        del self.model[n]
        self.order.remove(n)
        if not self.order:
            self.share_cb.setChecked(False)
        self.fill_names()
        self.dirty = True
        self.apply_btn.setEnabled(True)

    def permissions(self):
        n = self.current()
        acl = self.model[n]["acl"] if n else [(S.EVERYONE, "R")]
        d = PermissionsDialog(self.ctx, n or self.name_combo.currentText(), acl, self)
        got = d.result_acl()
        if got is not None:
            if n:
                self.model[n]["acl"] = got
            else:
                self.pending_acl = got
            self.dirty = True
            self.apply_btn.setEnabled(True)

    def apply(self):
        """Write the staged changes. True when everything was written."""
        if not self.dirty and self.apply_btn.isEnabled() is False:
            return True
        protected = self.conf.password_protected
        try:
            if not self.share_cb.isChecked():
                for n in list(self.model) + list(self.removed):
                    if n in self.removed or self.model.get(n, {}).get("existed"):
                        S.delete_share(n, self.conf)
                self.load()
            else:
                if not self.model:                  # a first share: name from the box
                    name = self.name_combo.currentText().strip()
                    problem = S.name_problem(name, self.conf)
                    if problem:
                        message(self, "Advanced Sharing", problem, "warn")
                        return False
                    acl = getattr(self, "pending_acl", None) or [(S.EVERYONE, "R")]
                    self.model[name] = {"comment": self.comment.toPlainText().replace("\n", " "), "acl": acl,
                                        "existed": False, "guest": False}
                    self.order = [name]
                allow = False
                if any(not m["existed"] for m in self.model.values()) and self.verdict.level == "warn":
                    if not ask_share_anyway(self, self.verdict):
                        return False
                    allow = True
                for n in sorted(self.removed):
                    S.delete_share(n, self.conf)
                self.removed.clear()
                for n in self.order:
                    m = self.model[n]
                    if not m["acl"]:
                        message(self, "Advanced Sharing", "%s has no one to share with. Add someone in "
                                "Permissions." % n, "warn")
                        return False
                    guest = (not protected) and any(s == S.EVERYONE and l != "D" for s, l in m["acl"])
                    S.add_share(n, self.path, m["acl"], comment=m["comment"], guest_ok=guest,
                                replace=m["existed"], conf=self.conf,
                                allow_warned=allow or m["existed"])
                    m["existed"] = True
        except (S.Refused, S.NetFailed) as e:
            message(self, "Advanced Sharing", "The change couldn't be saved.\n\n%s" % e, "error")
            return False
        self.dirty = False
        self.apply_btn.setEnabled(False)
        self.fill_names(self.current())
        return True

    def ok(self):
        if (self.dirty or self.apply_btn.isEnabled()) and not self.blocked:
            if not self.apply():
                return
        self.accept()


class NewShare(QDialog):
    def __init__(self, ctx, path, conf, taken, parent=None):
        super().__init__(parent)
        self.ctx, self.look, self.conf, self.taken = ctx, ctx.look, conf, taken
        px = self.look.px
        self.setWindowTitle("New Share")
        self.acl = [(S.EVERYONE, "R")]
        lay = QGridLayout(self)
        lay.setContentsMargins(px(12), px(12), px(12), px(12))
        lay.addWidget(label("Share name:", wrap=False), 0, 0)
        self.name_edit = QLineEdit(S.unique_name(path, conf))
        lay.addWidget(self.name_edit, 0, 1)
        lay.addWidget(label("Comments:", wrap=False), 1, 0, Qt.AlignmentFlag.AlignTop)
        self.comment = QPlainTextEdit()
        self.comment.setFixedHeight(px(52))
        lay.addWidget(self.comment, 1, 1)
        perm = QPushButton("&Permissions")
        perm.clicked.connect(self.permissions)
        lay.addWidget(perm, 2, 1, Qt.AlignmentFlag.AlignLeft)
        row = QHBoxLayout()
        row.addStretch(1)
        ok, cancel = QPushButton("OK"), QPushButton("Cancel")
        ok.setDefault(True)
        ok.clicked.connect(self.ok)
        cancel.clicked.connect(self.reject)
        row.addWidget(ok)
        row.addWidget(cancel)
        lay.addLayout(row, 3, 0, 1, 2)
        self.resize(px(360), px(200))

    def permissions(self):
        d = PermissionsDialog(self.ctx, self.name_edit.text(), self.acl, self)
        got = d.result_acl()
        if got is not None:
            self.acl = got

    def ok(self):
        n = self.name_edit.text().strip()
        problem = S.name_problem(n, self.conf)
        if problem is None and n.lower() in {t.lower() for t in self.taken}:
            problem = "The share name \"%s\" is already in use on this computer." % n
        if problem:
            message(self, "New Share", problem, "warn")
            return
        self.name = n
        self.comment_text = self.comment.toPlainText().replace("\n", " ")
        self.accept()


# --------------------------------------------------------------------- protection off: red confirmation
class ProtectionOffDialog(QDialog):
    """Save with Password protected sharing turned off: a red warning first (full control with
    warnings). Cancel (the default) saves nothing; "Turn off protection" goes on with the save."""

    def __init__(self, look, guest_shares=(), parent=None):
        super().__init__(parent)
        self.look = look
        px = look.px
        self.setObjectName("protectionoff")
        self.setWindowTitle("Advanced sharing settings")
        self.setWindowIcon(icons.app_icon())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        body = QWidget()
        body.setObjectName("wizard")
        body.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bl = QVBoxLayout(body)
        bl.setContentsMargins(px(20), px(16), px(20), px(12))
        bl.setSpacing(px(8))
        bl.addWidget(label("Turn off password protected sharing?", "head"))
        text = ("Anyone on your network will be able to open every folder you share, without a user name or "
                "password (Read at least; Read/Write where Everyone may change files).")
        if guest_shares:
            shown = list(guest_shares)[:8]
            more = len(guest_shares) - len(shown)
            text += " Open to them at once: %s%s." % (", ".join(shown), " and %d more" % more if more > 0 else "")
        self.bar = Bar(look, "warn", text)
        bl.addWidget(self.bar)
        bl.addWidget(label("Only do this on a network where you trust every device. You can turn it on again here.",
                           "dim"))
        bl.addStretch(1)
        lay.addWidget(body, 1)
        self.yes_btn = QPushButton("&Turn off protection")
        self.no_btn = QPushButton("Cancel")
        self.yes_btn.setAutoDefault(False)
        self.no_btn.setDefault(True)
        self.yes_btn.clicked.connect(self.accept)
        self.no_btn.clicked.connect(self.reject)
        lay.addWidget(strip(look, [self.yes_btn, self.no_btn]))
        self.setMinimumWidth(px(460))
        self.no_btn.setFocus()


# --------------------------------------------------------------------------- the network password
class PasswordDialog(QDialog):
    """The user types the password; it goes once to the root service (polkit) and is forgotten."""

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx, self.look = ctx, ctx.look
        px = self.look.px
        self.setWindowTitle("Network password")
        self.setWindowIcon(icons.app_icon())
        self.gate = S.write_gate()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(16), px(14), px(16), px(12))
        lay.setSpacing(px(8))
        lay.addWidget(label("Set the password other PCs use to open your shared folders", "head"))
        lay.addWidget(label("Another PC signs in to %s as %s with this password. It is kept by Samba and "
                            "can differ from the password you sign in to this PC with." % (S.hostname(), S.me())))
        g = QGridLayout()
        pw1_lb = label("&New password:", wrap=False)
        g.addWidget(pw1_lb, 0, 0)
        self.pw1 = QLineEdit()
        pw1_lb.setBuddy(self.pw1)
        self.pw1.setEchoMode(QLineEdit.EchoMode.Password)
        g.addWidget(self.pw1, 0, 1)
        pw2_lb = label("&Confirm password:", wrap=False)
        g.addWidget(pw2_lb, 1, 0)
        self.pw2 = QLineEdit()
        pw2_lb.setBuddy(self.pw2)
        self.pw2.setEchoMode(QLineEdit.EchoMode.Password)
        g.addWidget(self.pw2, 1, 1)
        lay.addLayout(g)
        self.status = label("", "dim")
        lay.addWidget(self.status)
        if self.gate:
            lay.addWidget(Bar(self.look, "info", self.gate))
        lay.addStretch(1)
        self.ok_btn = shield_button(self.look, "OK")
        self.ok_btn.setDefault(True)
        self.ok_btn.clicked.connect(self.ok)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.ok_btn)
        row.addWidget(cancel)
        lay.addLayout(row)
        for w in (self.pw1, self.pw2, self.ok_btn):
            w.setEnabled(not self.gate)
        self.resize(px(440), px(250))

    def ok(self):
        a, b = self.pw1.text(), self.pw2.text()
        if not a:
            self.status.setText("Type a password.")
            return
        if a != b:
            self.status.setText("The passwords don't match. Type them again.")
            self.pw1.clear()
            self.pw2.clear()
            return
        if any(c in a for c in "\n\r\0") or len(a) > 127:
            self.status.setText("Use at most 127 characters and no line breaks.")
            return
        for w in (self.pw1, self.pw2, self.ok_btn):
            w.setEnabled(False)
        self.status.setText("Waiting for permission...")
        self.ctx.client.call("SetPassword", [a], self.answered)
        a = b = None                                 # noqa: F841 (nothing keeps the password)
        self.pw1.clear()
        self.pw2.clear()

    def answered(self, err):
        if err:
            self.status.setText(err)
            for w in (self.pw1, self.pw2, self.ok_btn):
                w.setEnabled(True)
            return
        self.ctx.service_state(refresh=True)
        self.status.setText("The network password is set.")
        QTimer.singleShot(600, self.accept)
