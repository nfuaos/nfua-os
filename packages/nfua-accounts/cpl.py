"""Control Panel > User Accounts > User Accounts (nusrmgr.cpl), classic account pages:

  home      Make changes to your user account (the own account's tile and links)
  manage    Manage Accounts: Choose the user you would like to change (tiles, Add a new user)
  user      Make changes to NAME's account
  name      Change the account name            password  Change the password
  picture   Change the picture                 type      Change the account type
  create    Name the account and choose an account type
  delete    Do you want to keep NAME's files?  confirm   Are you sure you want to delete NAME's account?

Display pages are rebuilt after every read; form pages keep what was typed and only go away when
their account does. Warnings follow rules.py; every change goes through the controller."""

import os

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QButtonGroup, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
                             QPushButton, QRadioButton, QScrollArea, QToolButton, QVBoxLayout, QWidget)

import accounts as A
import autologin as AL
import dialogs
import icons
import look as looks
import names
import rules
from dialogs import label
from nfua_common.qt import filedialog     # Open: the shell's own dialog (portal), Qt's as fallback
import wire

TITLES = {"home": "User Accounts", "manage": "Manage Accounts", "user": "Change an Account",
          "name": "Rename Account", "password": "Change Password", "picture": "Change Picture",
          "type": "Change Account Type", "create": "Create New Account", "delete": "Delete Account",
          "confirm": "Delete Account"}
FORMS = ("name", "password", "picture", "type", "create", "delete", "confirm")
STANDARD_TEXT = ("Standard accounts can use most software and change system settings that don't affect other "
                 "users or the security of this PC.")
ADMIN_TEXT = ("Administrators have complete control over the PC. They can change any settings and access all of "
              "the files and programs stored on the PC.")
NEW_ACCOUNT_NOTE = ("New accounts start with the standard Xfce desktop. The NFUA OS shell runs only in the accounts it "
                    "is set up for.")


def link(text, href):
    return '<a href="%s" style="color:%s; text-decoration:none">%s</a>' % (href, looks.C["link"], text)


class UserAccounts(QMainWindow):
    def __init__(self, look, ctrl, app):
        super().__init__()
        self.look = look
        self.ctrl = ctrl
        self.app = app
        self.page = "home"
        self.who = None             # the account a page is about
        self.mode = None            # confirm page: "delete" | "leave" | "keep"
        self.history = []
        self.forward = []
        self.fields = {}
        self.picture_choice = None  # picture page: path of the chosen picture, "" = default
        self.login_edited = False
        self.setObjectName("userAccounts")
        self.setWindowTitle(TITLES["home"])
        self.build()
        ctrl.changed.connect(self.on_changed)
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
        self.back_btn = self._tool("back", "Back (Alt+Left)", self.go_back)
        self.fwd_btn = self._tool("forward", "Forward (Alt+Right)", self.go_forward)
        self.up_btn = self._tool("up", "Up", self.go_up)
        for b in (self.back_btn, self.fwd_btn, self.up_btn):
            al.addWidget(b)
        self.crumb_icon = QLabel()
        self.crumb_icon.setPixmap(icons.pixmap("app", px(16)))
        al.addWidget(self.crumb_icon)
        self.crumb = label("", "crumb")
        al.addWidget(self.crumb, 1)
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
        self.nav.setFixedWidth(px(230))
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
        if self.page not in FORMS:       # a form keeps what was typed; the style sheet restyles it anyway
            self.rebuild()

    def show_busy(self, title):
        if title:
            self.busy_text.setText("%s: waiting for your permission (an administrator password prompt)…" % title)
            self.busy_bar.show()
        else:
            self.busy_bar.hide()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_F5:
            self.ctrl.refresh()
        elif e.modifiers() & Qt.KeyboardModifier.AltModifier and e.key() == Qt.Key.Key_Left:
            self.go_back()
        elif e.modifiers() & Qt.KeyboardModifier.AltModifier and e.key() == Qt.Key.Key_Right:
            self.go_forward()
        elif e.key() == Qt.Key.Key_Backspace:
            self.go_up()
        else:
            super().keyPressEvent(e)

    # ---------------------------------------------------------------- navigation
    def me(self):
        return self.ctrl.state.me

    def user(self):
        return self.ctrl.state.user(self.who) if self.who else None

    def show_page(self, page, who=None, remember=True, mode=None):
        if page not in TITLES:
            page = "home"
        if page in ("user", "name", "password", "picture", "type", "delete", "confirm") and not who:
            who = self.me().name if self.me() else None
        if page == "user" and self.me() is not None and who == self.me().name:
            page = "home"
        if remember and (page, who) != (self.page, self.who):
            self.history.append((self.page, self.who, self.mode))
            self.forward = []
        self.page, self.who, self.mode = page, who, mode
        self.fields = {}
        self.picture_choice = None
        self.login_edited = False
        self.rebuild()

    def go_back(self):
        if self.history:
            self.forward.append((self.page, self.who, self.mode))
            p, w, m = self.history.pop()
            self.page, self.who, self.mode = p, w, m
            self.fields = {}
            self.rebuild()

    def go_forward(self):
        if self.forward:
            self.history.append((self.page, self.who, self.mode))
            p, w, m = self.forward.pop()
            self.page, self.who, self.mode = p, w, m
            self.fields = {}
            self.rebuild()

    def go_up(self):
        if self.page in ("home", "manage"):
            self.app.launch([wire.command("nfua-settings"), "--page", "control"])
            return
        if self.page in ("user", "create"):
            self.show_page("manage")
        elif self.page == "confirm":
            self.show_page("delete", self.who)
        else:
            u = self.user()
            self.show_page("home" if (u is None or u.me) else "user", self.who)

    def after_change(self):
        """Back to the account's page after a change."""
        u = self.user()
        if u is None or self.page in ("delete", "confirm"):
            self.show_page("manage")
        else:
            self.show_page("home" if u.me else "user", u.name)

    def nav_link(self, href):
        if ":" in href:
            page, who = href.split(":", 1)
            self.show_page(page, who)
        elif href in TITLES:
            self.show_page(href)
        elif href == "controlpanel":
            self.app.launch([wire.command("nfua-settings"), "--page", "control"])
        elif href == "pcsettings":
            self.app.launch([wire.command("nfua-settings"), "--page", "signin"])
        elif href == "lusrmgr":
            self.app.open_lusrmgr("users")
        elif href == "netplwiz":
            self.app.open_netplwiz()

    def on_changed(self):
        if self.page in FORMS:
            if self.who and self.user() is None and self.page != "create":
                self.show_page("manage", remember=False)
            else:
                self.update_gate_notes()
            return
        self.rebuild()

    def rebuild(self):
        u = self.user()
        crumbs = ["Control Panel", "User Accounts", "User Accounts"]
        if self.page != "home":
            if self.page in ("manage", "user", "create", "delete", "confirm") or (u is not None and not u.me):
                crumbs.append("Manage Accounts")
            if self.page not in ("manage", "home", "create") and u is not None and not u.me:
                crumbs.append("Change an Account")
            if self.page not in ("manage", "user", "home"):
                crumbs.append(TITLES[self.page])
        self.setWindowTitle(TITLES[self.page] if self.page != "user" else "Change an Account")
        self.crumb.setText("  ›  ".join(crumbs))
        self.back_btn.setEnabled(bool(self.history))
        self.fwd_btn.setEnabled(bool(self.forward))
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
        self.gate_box = None
        self.note_box(lay)
        getattr(self, "page_" + self.page)(lay)
        lay.addStretch(1)
        self.scroll.setWidget(page)

    def build_nav(self):
        while self.nav_l.count():
            it = self.nav_l.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        home = label(link("Control Panel Home", "controlpanel"), "navHome", rich=True)
        home.linkActivated.connect(self.nav_link)
        self.nav_l.addWidget(home)
        if self.page != "home":
            lab = label(link("User Accounts", "home"), "navLink", rich=True)
            lab.setObjectName("nav_home")
            lab.linkActivated.connect(self.nav_link)
            self.nav_l.addWidget(lab)
        self.nav_l.addStretch(1)
        self.nav_l.addWidget(label("See also", "cpDim"))
        for text, href in (("Local Users and Groups", "lusrmgr"), ("Advanced user accounts (netplwiz)", "netplwiz")):
            lab = label(link(text, href), "navLink", rich=True, wrap=True)
            lab.setObjectName("nav_" + href)
            lab.linkActivated.connect(self.nav_link)
            self.nav_l.addWidget(lab)

    # ---------------------------------------------------------------- common parts
    def note_box(self, lay):
        notes = list(self.ctrl.state.errors[:2])
        g = self.ctrl.gate()
        if g:
            notes.insert(0, g)
        if not notes:
            return
        px = self.look.px
        w = QWidget()
        w.setObjectName("cpWarn")
        wl = QHBoxLayout(w)
        wl.setContentsMargins(px(8), px(6), px(8), px(6))
        ic = QLabel()
        ic.setPixmap(icons.pixmap("info", px(16)))
        ic.setAlignment(Qt.AlignmentFlag.AlignTop)
        wl.addWidget(ic)
        t = label("\n".join(notes), "cpText", wrap=True)
        t.setObjectName("cpNote")
        wl.addWidget(t, 1)
        lay.addWidget(w)
        self.gate_box = w

    def update_gate_notes(self):
        for key, (b, verdict) in list(self.fields.get("_shields", {}).items()):
            self._arm(b, verdict)

    def h1(self, lay, text):
        lay.addWidget(label(text, "cpH1", wrap=True))

    def text(self, lay, text, name="cpText"):
        lab = label(text, name, wrap=True)
        lay.addWidget(lab)
        return lab

    def tile(self, u, size=48, clickable=False):
        px = self.look.px
        w = QWidget()
        w.setObjectName("tile" if clickable else "plainTile")
        hl = QHBoxLayout(w)
        hl.setContentsMargins(px(8), px(8), px(8), px(8)) if clickable else hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(px(12))
        pic = QLabel()
        pic.setObjectName("tilePicture")
        pic.setPixmap(icons.account_picture(u.icon, px(size), disabled=u.locked))
        pic.setFixedSize(px(size), px(size))
        pic.setAlignment(Qt.AlignmentFlag.AlignTop)
        hl.addWidget(pic, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(px(1))
        col.addWidget(label(u.display, "tileName"))
        lines = ["Local Account", "Administrator" if u.admin else "Standard user", u.password_text]
        if u.display != u.name:
            lines.append("Sign-in name: %s" % u.name)
        if u.signed_in and not u.me:
            lines.append("Signed in")
        if u.autologin or (AL.effective()["user"] == u.name):
            lines.append("Signs in automatically")
        for line in lines:
            col.addWidget(label(line, "tileLine"))
        col.addStretch(1)
        hl.addLayout(col, 1)
        if clickable:
            w.setCursor(Qt.CursorShape.PointingHandCursor)
            w.setProperty("account", u.name)
            w.mousePressEvent = lambda e, n=u.name: self.show_page("user", n)
            w.enterEvent = lambda e, x=w: self._hover(x, True)
            w.leaveEvent = lambda e, x=w: self._hover(x, False)
        return w

    def _hover(self, w, on):
        w.setProperty("hover", "true" if on else "false")
        w.style().unpolish(w)
        w.style().polish(w)

    def link_list(self, lay, items):
        """items: (text, href, shield, verdict-or-None). A blocked verdict greys the link and says why."""
        px = self.look.px
        for text, href, shield, verdict in items:
            row = QHBoxLayout()
            row.setSpacing(px(5))
            ic = QLabel()
            ic.setFixedWidth(px(16))
            if shield:
                ic.setPixmap(icons.pixmap("shield_uac", px(16)))
            row.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
            col = QVBoxLayout()
            col.setSpacing(0)
            blocked = verdict is not None and not verdict.ok
            if blocked:
                lab = label(text, "greyLink")
                lab.setToolTip(verdict.reason)
            else:
                lab = label(link(text, href), "cpLink", rich=True)
                lab.linkActivated.connect(self.nav_link)
            lab.setProperty("key", "link_" + href.split(":")[0])
            col.addWidget(lab)
            if blocked:
                d = label(verdict.reason, "cpDim", wrap=True)
                d.setProperty("key", "why_" + href.split(":")[0])
                col.addWidget(d)
            row.addLayout(col, 1)
            w = QWidget()
            row.setContentsMargins(0, 0, 0, 0)
            w.setLayout(row)
            lay.addWidget(w)

    def box(self, lay, text, kind="info", name=None):
        """kind info (plain box) | red (red warning) | block (why something is greyed)."""
        px = self.look.px
        w = QWidget()
        w.setObjectName({"red": "redBox", "block": "blockBox"}.get(kind, "infoBox"))
        hl = QHBoxLayout(w)
        hl.setContentsMargins(px(10), px(8), px(10), px(8))
        hl.setSpacing(px(8))
        ic = QLabel()
        ic.setPixmap(icons.pixmap({"red": "warning", "block": "info"}.get(kind, "info"), px(16 if kind != "red" else 24)))
        ic.setAlignment(Qt.AlignmentFlag.AlignTop)
        hl.addWidget(ic)
        t = label(text, "redText" if kind == "red" else "cpText", wrap=True)
        if name:
            t.setObjectName(name)
        hl.addWidget(t, 1)
        lay.addWidget(w)
        return t

    def field(self, grid, row, text, widget, key):
        grid.setColumnStretch(2, 1)
        grid.addWidget(label(text, "fieldLabel"), row, 0, Qt.AlignmentFlag.AlignVCenter)
        grid.addWidget(widget, row, 1, Qt.AlignmentFlag.AlignLeft)
        self.fields[key] = widget
        return widget

    def buttons(self, lay, items):
        """items: (key, text, shield, fn, verdict-or-None). Returns {key: button}."""
        px = self.look.px
        w = QWidget()
        w.setObjectName("buttonsRow")
        hl = QHBoxLayout(w)
        hl.setContentsMargins(0, px(8), 0, 0)
        hl.setSpacing(px(8))
        hl.addStretch(1)
        out = {}
        shields = self.fields.setdefault("_shields", {})
        for key, text, shield, fn, verdict in items:
            b = dialogs.shield_button(self.look, text, "btn_" + key, shield=shield)
            b.setMinimumWidth(px(110))
            b.clicked.connect(fn)
            hl.addWidget(b)
            out[key] = b
            if shield or verdict is not None:
                shields[key] = (b, verdict)
                self._arm(b, verdict)
        lay.addWidget(w)
        return out

    def _arm(self, b, verdict):
        why = self.ctrl.gate()
        if why is None and verdict is not None and not verdict.ok:
            why = verdict.reason
        dialogs.gate_tip(b, why)

    def error_label(self, lay):
        e = label("", "fieldError", wrap=True)
        e.setObjectName("fieldError")
        e.hide()
        lay.addWidget(e)
        self.fields["_error"] = e
        return e

    def show_error(self, text):
        e = self.fields.get("_error")
        if e is not None:
            e.setText(text)
            e.setVisible(bool(text))

    def warn_then(self, title, verdict, go_text, fn, shield=True):
        """Show the warning the verdict asks for, then run fn() on yes."""
        if not verdict.ok:
            self.app.message(title, verdict.reason, "warning", parent=self)
            return
        if verdict.level in ("confirm", "red", "typed") and verdict.warning:
            d = dialogs.Warn(self.look, self, title, verdict, go_text=go_text, shield=shield,
                             current=lambda: self.ctrl.state)     # re-verified at the click (no target swap)
            self.app.run_dialog(d, lambda r: r and fn())
            return
        fn()

    # ---------------------------------------------------------------- home
    def page_home(self, lay):
        me = self.me()
        if me is None:
            self.h1(lay, "User Accounts")
            self.text(lay, "The accounts could not be read.")
            return
        st = self.ctrl.state
        self.h1(lay, "Make changes to your user account")
        row = QHBoxLayout()
        col = QVBoxLayout()
        col.setSpacing(self.look.px(8))
        items = [("Make changes to my account in PC settings", "pcsettings", False, None),
                 ("Change your account name", "name:" + me.name, False, None),
                 ("Change your password", "password:" + me.name, True, None),
                 ("Change your picture", "picture:" + me.name, False, None),
                 ("Change your account type", "type:" + me.name, True,
                  rules.set_type(st, me, A.STANDARD) if me.admin else None)]
        if me.admin and rules.last_admin(st, me):
            items[-1] = ("Change your account type", "type:" + me.name, True,
                         rules.block("You are the only administrator of this PC. Make another account an "
                                     "administrator first."))
        self.link_list(col, items)
        col.addSpacing(self.look.px(10))
        self.link_list(col, [("Manage another account", "manage", True, None),
                             ("Change User Account Control settings", "uac", True,
                              rules.block("Not on this PC: an administrator password prompt (polkit) replaces "
                                          "the User Account Control slider."))])
        col.addStretch(1)
        row.addLayout(col, 1)
        row.addWidget(self.tile(me, 64), 0, Qt.AlignmentFlag.AlignTop)
        w = QWidget()
        w.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(w)

    # ---------------------------------------------------------------- manage
    def page_manage(self, lay):
        self.h1(lay, "Choose the user you would like to change")
        px = self.look.px
        grid = QGridLayout()
        grid.setSpacing(px(10))
        for i, u in enumerate(self.ctrl.state.users):
            t = self.tile(u, 48, clickable=True)
            t.setObjectName("tile")
            t.setMinimumWidth(px(300))
            grid.addWidget(t, i // 2, i % 2)
        w = QWidget()
        w.setLayout(grid)
        grid.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(w)
        lay.addSpacing(px(12))
        self.link_list(lay, [("Add a new user", "create", True, None)])
        self.text(lay, NEW_ACCOUNT_NOTE, "cpDim")

    # ---------------------------------------------------------------- one account
    def page_user(self, lay):
        u = self.user()
        if u is None:
            self.h1(lay, "This account no longer exists.")
            return
        st = self.ctrl.state
        self.h1(lay, "Make changes to %s's account" % u.display)
        row = QHBoxLayout()
        row.setSpacing(self.look.px(20))
        row.addWidget(self.tile(u, 64), 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(self.look.px(8))
        pw_text = "Create a password" if u.password_mode != A.MODE_REGULAR else "Change the password"
        self.link_list(col, [
            ("Change the account name", "name:" + u.name, True, None),
            (pw_text, "password:" + u.name, True, None),
            ("Change the picture", "picture:" + u.name, True, None),
            ("Change the account type", "type:" + u.name, True,
             rules.set_type(st, u, A.STANDARD) if u.admin and rules.last_admin(st, u) else None),
            ("Delete the account", "delete:" + u.name, True, rules.delete(st, u, False)),
        ])
        col.addSpacing(self.look.px(10))
        self.link_list(col, [("Manage another account", "manage", False, None)])
        col.addStretch(1)
        row.addLayout(col, 1)
        w = QWidget()
        w.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(w)

    # ---------------------------------------------------------------- name
    def page_name(self, lay):
        u = self.user()
        if u is None:
            return
        own = u.me
        self.h1(lay, "Change your account name" if own else "Type a new account name for %s's account" % u.display)
        lay.addWidget(self.tile(u, 48))
        if own:
            self.text(lay, "Type a new account name")
        e = QLineEdit(u.display)
        e.setObjectName("newName")
        e.setFixedWidth(self.look.px(260))
        e.setMaxLength(100)
        self.fields["name"] = e
        lay.addWidget(e)
        self.text(lay, "This name will appear on the sign-in screen and in the Start menu.", "cpDim")
        if u.display != u.name:
            self.text(lay, "The sign-in name stays %s (Local Users and Groups > Rename changes it)." % u.name, "cpDim")
        self.error_label(lay)
        self.buttons(lay, [("change", "Change Name", not own, self.do_name, None),
                           ("cancel", "Cancel", False, self.go_up, None)])
        e.returnPressed.connect(self.do_name)
        e.setFocus()

    def do_name(self):
        u = self.user()
        text = self.fields["name"].text().strip()
        p = names.display_problem(text)
        if p:
            self.show_error(p)
            return
        if text == u.real_name:
            self.after_change()
            return
        self.show_error("")
        self.ctrl.change("Change the account name of %s" % u.display, lambda c: c.set_real_name(u.name, text),
                         then=lambda k, v: k == "ok" and self.after_change(), quiet_ok=True)

    # ---------------------------------------------------------------- password
    def page_password(self, lay):
        u = self.user()
        if u is None:
            return
        own = u.me
        px = self.look.px
        if own:
            self.h1(lay, "Change your password")
        elif u.password_mode != A.MODE_REGULAR:
            self.h1(lay, "Create a password for %s's account" % u.display)
        else:
            self.h1(lay, "Change %s's password" % u.display)
        lay.addWidget(self.tile(u, 48))
        if own:
            self.box(lay, "You will be asked for your current password (the administrator prompt) when you press "
                          "Change password.\n\n" + rules.KEYRING_TEXT, name="keyringNote")
        elif u.password_mode == A.MODE_REGULAR:
            self.box(lay, "You are changing the password for %s. If you do this, %s's saved passwords (their "
                          "keyring) stay locked with the old password; %s can unlock them once by typing the old one."
                     % (u.display, u.display, u.display), name="otherNote")
        grid = QGridLayout()
        grid.setHorizontalSpacing(px(10))
        grid.setVerticalSpacing(px(6))
        new = self.field(grid, 0, "New password", dialogs.password_field(self.look, "newPassword"), "new")
        conf = self.field(grid, 1, "Confirm new password", dialogs.password_field(self.look, "confirmPassword"), "confirm")
        w = QWidget()
        w.setLayout(grid)
        grid.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(w)
        self.text(lay, "If the password contains capital letters, they must be typed the same way every time you "
                       "sign in.", "cpDim")
        self.text(lay, "Type a password hint")
        hint = QLineEdit()
        hint.setObjectName("hint")
        hint.setFixedWidth(px(320))
        hint.setMaxLength(200)
        self.fields["hint"] = hint
        lay.addWidget(hint)
        self.text(lay, "The password hint will be visible to everyone who uses this computer.", "cpDim")
        self.error_label(lay)
        self.buttons(lay, [("change", "Change password" if u.password_mode == A.MODE_REGULAR else "Create password",
                            True, self.do_password, None),
                           ("cancel", "Cancel", False, self.go_up, None)])
        new.setFocus()

    def do_password(self):
        u = self.user()
        new, conf, hint = self.fields["new"], self.fields["confirm"], self.fields["hint"]
        if new.text() != conf.text():
            self.show_error("The passwords you typed don't match. Please retype the new password in both boxes.")
            dialogs.wipe(new, conf)
            new.setFocus()
            return
        if new.text() and hint.text() and new.text().lower() in hint.text().lower():
            self.show_error("The password hint can't contain the password.")
            return
        self.show_error("")
        pw = new.text()
        hint_text = hint.text().strip()
        verdict = rules.password(self.ctrl.state, u, empty=not pw)

        def go():
            dialogs.wipe(new, conf)
            title = "Change your password" if u.me else "Change %s's password" % u.display
            self.ctrl.change(title, lambda c: c.set_password(u.name, pw, hint_text),
                             then=lambda k, v: k == "ok" and self.after_change(), quiet_ok=True,
                             expect=verdict.target)
        if u.me or verdict.level in ("red", "typed"):
            self.warn_then("Change password", verdict, "Change password", go)
        else:
            go()

    # ---------------------------------------------------------------- picture
    def page_picture(self, lay):
        u = self.user()
        if u is None:
            return
        import pictures
        px = self.look.px
        self.h1(lay, "Choose your new picture" if u.me else "Choose a new picture for %s's account" % u.display)
        self.text(lay, "Your picture appears on the sign-in screen, the lock screen and the Start menu." if u.me else
                  "%s's picture appears on the sign-in screen." % u.display)
        row = QHBoxLayout()
        row.setSpacing(px(16))
        self.preview = QLabel()
        self.preview.setObjectName("picturePreview")
        self.preview.setFixedSize(px(96), px(96))
        row.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(px(8))
        recent = QHBoxLayout()
        recent.setSpacing(px(8))
        choices = [("", "Default picture")] + [(p, os.path.basename(p)) for p in pictures.recent()]
        for i, (path, tip) in enumerate(choices):
            recent.addWidget(dialogs.avatar_button(px, path, tip, "pictureChoice%d" % i, self.choose_picture))
        recent.addStretch(1)
        col.addLayout(recent)
        gallery = pictures.gallery()
        if gallery:
            col.addWidget(label("Choose an avatar", "cpDim"))
            gbox, _ = dialogs.avatar_gallery_grid(px, gallery, self.choose_picture)
            col.addWidget(gbox)
        browse = label(link("Browse for one…", "browse"), "cpLink", rich=True)
        browse.setObjectName("link_browse")
        browse.linkActivated.connect(lambda _h: self.browse_picture())
        col.addWidget(browse)
        col.addStretch(1)
        row.addLayout(col, 1)
        w = QWidget()
        w.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(w)
        self.error_label(lay)
        btns = self.buttons(lay, [("change", "Change Picture", not u.me, self.do_picture, None),
                                  ("cancel", "Cancel", False, self.go_up, None)])
        self.change_btn = btns["change"]
        self.choose_picture(u.icon if u.icon and os.path.isfile(u.icon) else "", initial=True)

    def choose_picture(self, path, initial=False):
        self.picture_choice = None if initial else path
        self.preview.setPixmap(icons.account_picture(path, self.look.px(96)))
        b = getattr(self, "change_btn", None)
        if b is not None:
            b.setEnabled(not initial and self.ctrl.gate() is None)

    def browse_picture(self):
        start = os.path.join(os.path.expanduser("~"), "Pictures")
        path = filedialog.open(self, "Open", folder=start if os.path.isdir(start) else os.path.expanduser("~"),
                               filters="Pictures (*.png *.jpg *.jpeg *.bmp *.gif *.webp)")
        if path:
            self.pick_file(path)

    def pick_file(self, path):
        import pictures
        try:
            prepared = pictures.prepare(path, self.who or "picture")
        except pictures.PictureError as e:
            self.show_error(str(e))
            return
        self.show_error("")
        self.choose_picture(prepared)

    def do_picture(self):
        u = self.user()
        if self.picture_choice is None:
            return
        path = self.picture_choice
        if path:
            import pictures
            if not os.path.dirname(path).startswith(pictures.cache_dir()):
                try:
                    path = pictures.prepare(path, u.name)
                except pictures.PictureError as e:
                    self.show_error(str(e))
                    return
        self.ctrl.change("Change the picture of %s" % u.display, lambda c: c.set_picture(u.name, path),
                         then=lambda k, v: k == "ok" and self.after_change(), quiet_ok=True)

    # ---------------------------------------------------------------- type
    def page_type(self, lay):
        u = self.user()
        if u is None:
            return
        st = self.ctrl.state
        px = self.look.px
        self.h1(lay, "Choose a new account type for %s" % ("your account" if u.me else u.display))
        lay.addWidget(self.tile(u, 48))
        grp = QButtonGroup(self)
        for i, (t, title, desc) in enumerate(((A.STANDARD, "Standard", STANDARD_TEXT),
                                              (A.ADMINISTRATOR, "Administrator", ADMIN_TEXT))):
            r = QRadioButton(title)
            r.setObjectName("type_%s" % ("standard" if t == A.STANDARD else "administrator"))
            r.setChecked(u.admin == (t == A.ADMINISTRATOR))
            grp.addButton(r, t)
            lay.addWidget(r)
            d = label(desc, "cpDim", wrap=True)
            d.setContentsMargins(px(22), 0, 0, px(6))
            lay.addWidget(d)
        self.fields["type"] = grp
        block = rules.set_type(st, u, A.STANDARD) if u.admin else None
        if block is not None and not block.ok:
            self.box(lay, block.reason, "block", name="typeBlocked")
            grp.button(A.STANDARD).setEnabled(False)
        self.error_label(lay)
        self.buttons(lay, [("change", "Change Account Type", True, self.do_type, None),
                           ("cancel", "Cancel", False, self.go_up, None)])

    def do_type(self):
        u = self.user()
        t = self.fields["type"].checkedId()
        if t == (A.ADMINISTRATOR if u.admin else A.STANDARD):
            self.after_change()
            return
        v = rules.set_type(self.ctrl.state, u, t)
        go_text = "Make administrator" if t == A.ADMINISTRATOR else "Make standard user"
        self.warn_then("Change Account Type", v, go_text,
                       lambda: self.ctrl.change("Change the account type of %s" % u.display,
                                                lambda c: c.set_account_type(u.name, t),
                                                then=lambda k, val: k == "ok" and self.after_change(), quiet_ok=True,
                                                expect=v.target))

    # ---------------------------------------------------------------- create
    def page_create(self, lay):
        st = self.ctrl.state
        px = self.look.px
        self.h1(lay, "Name the account and choose an account type")
        self.text(lay, "This name will appear on the sign-in screen and in the Start menu.")
        grid = QGridLayout()
        grid.setHorizontalSpacing(px(10))
        grid.setVerticalSpacing(px(6))
        disp = QLineEdit()
        disp.setObjectName("newDisplay")
        disp.setFixedWidth(px(260))
        disp.setMaxLength(100)
        disp.setPlaceholderText("New account name")
        self.field(grid, 0, "Account name", disp, "display")
        login = QLineEdit()
        login.setObjectName("newLogin")
        login.setFixedWidth(px(260))
        login.setMaxLength(names.MAX_LEN)
        self.field(grid, 1, "Sign-in name", login, "login")
        self.field(grid, 2, "Password", dialogs.password_field(self.look, "newPassword"), "new")
        self.field(grid, 3, "Confirm password", dialogs.password_field(self.look, "confirmPassword"), "confirm")
        hint = QLineEdit()
        hint.setObjectName("hint")
        hint.setFixedWidth(px(260))
        hint.setMaxLength(200)
        self.field(grid, 4, "Password hint", hint, "hint")
        w = QWidget()
        w.setLayout(grid)
        grid.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(w)
        self.text(lay, "Leave the password empty for an account that signs in without one. The sign-in name is "
                       "made of small letters a-z, digits, - and _.", "cpDim")
        grp = QButtonGroup(self)
        for t, title, desc in ((A.STANDARD, "Standard user", STANDARD_TEXT), (A.ADMINISTRATOR, "Administrator", ADMIN_TEXT)):
            r = QRadioButton(title)
            r.setObjectName("type_%s" % ("standard" if t == A.STANDARD else "administrator"))
            r.setChecked(t == A.STANDARD)
            grp.addButton(r, t)
            lay.addWidget(r)
            d = label(desc, "cpDim", wrap=True)
            d.setContentsMargins(px(22), 0, 0, px(6))
            lay.addWidget(d)
        self.fields["type"] = grp
        self.box(lay, NEW_ACCOUNT_NOTE, name="newAccountNote")
        self.error_label(lay)
        taken = [x.name for x in st.users + st.system_users]

        def follow(text):
            if not self.login_edited:
                login.blockSignals(True)
                login.setText(names.login_from(text, taken) if text.strip() else "")
                login.blockSignals(False)

        def edited(_t):
            self.login_edited = True
        disp.textChanged.connect(follow)
        login.textEdited.connect(edited)
        self.buttons(lay, [("create", "Create Account", True, self.do_create, None),
                           ("cancel", "Cancel", False, lambda: self.show_page("manage"), None)])
        disp.setFocus()

    def do_create(self):
        st = self.ctrl.state
        f = self.fields
        display = f["display"].text().strip()
        login = f["login"].text().strip()
        p = names.display_problem(display) or names.problem(login, [x.name for x in st.users + st.system_users],
                                                            [g.name for g in st.groups])
        if p:
            self.show_error(p)
            return
        if f["new"].text() != f["confirm"].text():
            self.show_error("The passwords you typed don't match. Please retype the password in both boxes.")
            dialogs.wipe(f["new"], f["confirm"])
            return
        pw = f["new"].text()
        hint = f["hint"].text().strip()
        if pw and hint and pw.lower() in hint.lower():
            self.show_error("The password hint can't contain the password.")
            return
        self.show_error("")
        t = f["type"].checkedId()
        v = rules.create(display, login, t == A.ADMINISTRATOR, not pw)

        def go():
            dialogs.wipe(f["new"], f["confirm"])

            def then(kind, val):
                if kind == "ok":
                    self.show_page("user", login, remember=False)
            self.ctrl.change("Create the account %s" % display,
                             lambda c: c.create(display, login, t, pw or None, hint), then=then, quiet_ok=True,
                             expect=v.target)
        self.warn_then("Create New Account", v, "Create Account", go)

    # ---------------------------------------------------------------- delete
    def page_delete(self, lay):
        u = self.user()
        if u is None:
            return
        st = self.ctrl.state
        v = base = rules.delete(st, u, False)
        self.h1(lay, "Do you want to keep %s's files?" % u.display)
        lay.addWidget(self.tile(u, 48))
        if not v.ok:
            self.box(lay, v.reason, "block", name="deleteBlocked")
            self.buttons(lay, [("cancel", "Cancel", False, self.go_up, None)])
            return
        self.text(lay, "Before you delete %s's account, the whole home folder %s (desktop, documents, pictures, "
                       "downloads and settings) can be copied to a new folder called \"%s's files\" on your desktop."
                  % (u.display, u.home, u.display))
        keep = rules.keep_files(st, u, self.ctrl.helper)
        go_leave = lambda: self.show_page("confirm", u.name, mode="leave")          # noqa: E731
        if not keep.ok:
            self.box(lay, "Keep Files %s. Until then, Leave Files is the safe choice: it deletes the account but "
                          "leaves its home folder at %s, where only an administrator can open it."
                     % (rules.HELPER_NEEDED, u.home), "block", name="keepGreyed")
        items = [("deletefiles", "Delete Files", True, lambda: self.show_page("confirm", u.name, mode="delete"),
                  rules.delete(st, u, True)),
                 ("keepfiles", "Keep Files", True, lambda: self.show_page("confirm", u.name, mode="keep"), keep)]
        if not keep.ok:
            items.append(("leavefiles", "Leave Files", True, go_leave, base))
        items.append(("cancel", "Cancel", False, self.go_up, None))
        btns = self.buttons(lay, items)
        if "leavefiles" in btns:
            btns["leavefiles"].setToolTip("Delete the account but leave its home folder at %s" % u.home)
        safe = btns["keepfiles"] if keep.ok else btns["leavefiles"]       # keeping files is the safe default
        for b in btns.values():
            b.setAutoDefault(False)
        safe.setDefault(True)
        safe.setFocus()
        if keep.ok:
            leave = label(link("Delete the account but leave its home folder at %s" % u.home, "leave"), "cpLink",
                          rich=True, wrap=True)
            leave.setObjectName("link_leave")
            leave.linkActivated.connect(lambda _h: go_leave())
            lay.addWidget(leave)

    def page_confirm(self, lay):
        u = self.user()
        if u is None:
            return
        st = self.ctrl.state
        mode = self.mode or "delete"
        self.h1(lay, "Are you sure you want to delete %s's account?" % u.display)
        lay.addWidget(self.tile(u, 48))
        if mode == "keep":
            v = rules.keep_files(st, u, self.ctrl.helper)
            text = ("%s's files will be copied to \"%s's files\" on your desktop, then the account and its home "
                    "folder will be deleted." % (u.display, u.display))
        elif mode == "leave":
            v = rules.delete(st, u, False)
            text = v.warning if v.ok else ""
        else:
            v = rules.delete(st, u, True)
            text = v.warning if v.ok else ""
        if not v.ok:
            self.box(lay, v.reason, "block", name="confirmBlocked")
            self.buttons(lay, [("cancel", "Cancel", False, self.go_up, None)])
            return
        self.box(lay, text, "red" if mode != "keep" else "info", name="confirmText")
        typed = None
        if v.level == "typed":
            lay.addWidget(label("To delete the account and its files, type %s:" % v.typed, "fieldLabel"))
            typed = QLineEdit()
            typed.setObjectName("typedName")
            typed.setFixedWidth(self.look.px(220))
            lay.addWidget(typed)
            self.fields["typed"] = typed
        self.confirm_verdict = v                  # what the user confirms here: checked again at the click
        self.confirm_target = v.target or rules.target_of(u)     # the account this page was built for
        btns = self.buttons(lay, [("delete", "Delete Account", True, lambda: self.do_delete(mode), v),
                                  ("cancel", "Cancel", False, self.go_up, None)])
        if typed is not None:
            def check(t, b=btns["delete"], want=v.typed):
                b.setEnabled(t.strip() == want and self.ctrl.gate() is None)
            typed.textChanged.connect(check)
            check("")

    def do_delete(self, mode):
        """Delete Account: the page (a form, kept while the accounts are read again in the background) was
        built for one account. At the click the confirmation is checked against the CURRENT state: the
        same account (name and user number) and the typed name still its name; else nothing is sent and
        the page is built again for what is there now. The change itself checks the same account again
        on its own fresh read (expect)."""
        v = getattr(self, "confirm_verdict", None)
        target = getattr(self, "confirm_target", None)
        typed = self.fields.get("typed")
        if v is None or not target:
            why = "Nothing to confirm on this page. Nothing was changed."
        else:
            why = rules.target_problem(self.ctrl.state, target) or \
                rules.confirm_problem(self.ctrl.state, v, typed.text() if typed is not None else None)
        u = self.user()
        if why is None and u is None:
            why = "The account %s was renamed or deleted while this page was open. Nothing was changed." % self.who
        if why:
            self.app.message("Delete Account", why, "warning", parent=self)
            self.rebuild()
            return
        files = {"delete": "delete", "leave": "leave", "keep": "keep"}[mode]

        def then(kind, val):
            if kind == "ok":
                self.show_page("manage", remember=False)
        self.ctrl.change("Delete the account %s" % u.display, lambda c: c.delete(u.name, files), then=then,
                         quiet_ok=True, expect=target)

    # ---------------------------------------------------------------- status (tests)
    def status(self):
        return {"page": self.page, "who": self.who, "mode": self.mode, "title": self.windowTitle(),
                "crumb": self.crumb.text(), "busy": self.busy_bar.isVisible(),
                "history": len(self.history)}
