"""The User Accounts dialog (netplwiz, control userpasswords2).

Users tab: the automatic sign-in box ("Users must enter a user name and password to use this
computer", the same AccountsService setting as Settings > Sign-in options), the users list
(User Name | Group), Add… / Remove / Properties, and the password box of the selected account
(Change Password… for your own, Reset Password… for another). Advanced tab: Local Users and
Groups (Advanced…); Manage Passwords and Secure sign-in are greyed with the reason.

The box applies on OK / Apply; the buttons act at once."""

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtWidgets import (QCheckBox, QDialog, QGroupBox, QHBoxLayout, QLabel, QPushButton, QTabWidget,
                             QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

import accountdialogs as AD
import autologin as AL
import dialogs
import icons
from dialogs import label


class Netplwiz(QDialog):
    def __init__(self, look, ctrl, app, parent=None):
        super().__init__(parent)
        self.look = look
        self.ctrl = ctrl
        self.app = app
        self.setObjectName("netplwiz")
        self.setWindowTitle("User Accounts")
        self.box_pending = None          # True / False = to apply; None = nothing pending
        px = look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(8), px(8), px(8), 0)
        lay.setSpacing(px(8))
        self.tabs = QTabWidget()
        self.tabs.setObjectName("netTabs")
        lay.addWidget(self.tabs, 1)
        self.tabs.addTab(self.users_tab(), "Users")
        self.tabs.addTab(self.advanced_tab(), "Advanced")
        strip = dialogs.Strip(look, (("ok", "OK"), ("cancel", "Cancel"), ("apply", "Apply")))
        strip.setObjectName("plainStrip")
        lay.addWidget(strip)
        self.strip = strip
        strip.buttons["ok"].clicked.connect(self.ok)
        strip.buttons["cancel"].clicked.connect(self.reject)
        strip.buttons["apply"].clicked.connect(self.apply)
        strip.buttons["ok"].setDefault(True)
        ctrl.changed.connect(self.fill)
        self.resize(px(420), px(470))
        self.fill()

    def users_tab(self):
        px = self.look.px
        w = QWidget()
        w.setObjectName("page")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(px(10), px(10), px(10), px(10))
        lay.setSpacing(px(8))
        top = QHBoxLayout()
        ic = QLabel()
        ic.setPixmap(icons.pixmap("app", px(32)))
        top.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
        top.addWidget(label("Use the list below to grant or deny users access to your computer, and to change "
                            "passwords and other settings.", wrap=True), 1)
        lay.addLayout(top)
        self.must = QCheckBox("Users must enter a user name and password to use this computer.")
        self.must.setObjectName("mustSignIn")
        self.must.clicked.connect(self.box_clicked)
        lay.addWidget(self.must)
        self.box_note = label("", "dim", wrap=True)
        self.box_note.setObjectName("boxNote")
        lay.addWidget(self.box_note)
        lay.addWidget(label("Users for this computer:"))
        self.tree = QTreeWidget()
        self.tree.setObjectName("netUsers")
        self.tree.setHeaderLabels(["User Name", "Group"])
        self.tree.setRootIsDecorated(False)
        self.tree.setIconSize(QSize(px(16), px(16)))
        self.tree.setColumnWidth(0, px(170))
        self.tree.currentItemChanged.connect(lambda *_: self.selected_changed())
        self.tree.itemDoubleClicked.connect(lambda *_: self.properties())
        lay.addWidget(self.tree, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.add_btn = dialogs.shield_button(self.look, "Add…", "btn_add")
        self.remove_btn = dialogs.shield_button(self.look, "Remove", "btn_remove")
        self.props_btn = QPushButton("Properties")
        self.props_btn.setObjectName("btn_properties")
        for b, fn in ((self.add_btn, self.add), (self.remove_btn, self.remove), (self.props_btn, self.properties)):
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addLayout(row)
        self.pw_box = QGroupBox("Password")
        self.pw_box.setObjectName("passwordBox")
        pl = QHBoxLayout(self.pw_box)
        self.pw_icon = QLabel()
        pl.addWidget(self.pw_icon, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        self.pw_text = label("", wrap=True)
        self.pw_text.setObjectName("passwordText")
        col.addWidget(self.pw_text)
        brow = QHBoxLayout()
        brow.addStretch(1)
        self.pw_btn = dialogs.shield_button(self.look, "Reset Password…", "btn_password")
        self.pw_btn.clicked.connect(self.password)
        brow.addWidget(self.pw_btn)
        col.addLayout(brow)
        pl.addLayout(col, 1)
        lay.addWidget(self.pw_box)
        return w

    def advanced_tab(self):
        px = self.look.px
        w = QWidget()
        w.setObjectName("page")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(px(10), px(10), px(10), px(10))
        lay.setSpacing(px(10))
        for title, text, btn, name, fn, why in (
                ("Passwords", "You can manage the passwords you have stored on this computer.", "Manage Passwords",
                 "btn_managePasswords", None, "No keyring manager is installed on this PC (secret-tool only)."),
                ("Advanced user management", "Local Users and Groups can be used to perform advanced user management "
                 "tasks.", "Advanced", "btn_advanced", lambda: self.app.open_lusrmgr("users"), None),
                ("Secure sign-in", "For added security, you can require users to press Ctrl+Alt+Delete when signing "
                 "in.", None, None, None, "Not on this PC: the login screen has no Ctrl+Alt+Delete step.")):
            g = QGroupBox(title)
            gl = QVBoxLayout(g)
            gl.addWidget(label(text, wrap=True))
            if btn:
                b = QPushButton(btn)
                b.setObjectName(name)
                if fn:
                    b.clicked.connect(fn)
                dialogs.gate_tip(b, why) if why else None
                r = QHBoxLayout()
                r.addStretch(1)
                r.addWidget(b)
                gl.addLayout(r)
            else:
                cb = QCheckBox("Require users to press Ctrl+Alt+Delete")
                cb.setObjectName("secureSignIn")
                cb.setEnabled(False)
                cb.setToolTip(why)
                gl.addWidget(cb)
            lay.addWidget(g)
        lay.addStretch(1)
        return w

    # ---------------------------------------------------------------- state
    def effective_auto(self):
        return AL.effective()["user"]

    def fill(self):
        st = self.ctrl.state
        sel = self.selected_name()
        self.tree.clear()
        for u in st.users:
            it = QTreeWidgetItem([u.name, "Administrators" if u.admin else "Users"])
            it.setIcon(0, icons.icon("user_off" if u.locked else "user", self.look.px(16)))
            it.setData(0, Qt.ItemDataRole.UserRole, u.name)
            self.tree.addTopLevelItem(it)
            if u.name == sel or (sel is None and u.me):
                self.tree.setCurrentItem(it)
        auto = self.effective_auto()
        if self.box_pending is None:
            self.must.setChecked(not auto)
        gate = self.ctrl.gate()
        self.box_note.setText(("Signs in automatically as %s. The local app keyring stays unlocked so browsers "
                               "and apps don't prompt on every launch. Changes take effect the next time the PC starts."
                               % auto) if auto else "")
        self.box_note.setVisible(bool(auto))
        self.must.setEnabled(gate is None)
        self.must.setToolTip(gate or "")
        for b in (self.add_btn,):
            dialogs.gate_tip(b, gate)
        self.selected_changed()

    def selected_name(self):
        it = self.tree.currentItem() if hasattr(self, "tree") else None
        return it.data(0, Qt.ItemDataRole.UserRole) if it else None

    def selected(self):
        n = self.selected_name()
        return self.ctrl.state.user(n) if n else None

    def selected_changed(self):
        u = self.selected()
        gate = self.ctrl.gate()
        px = self.look.px
        if u is None:
            self.pw_box.setTitle("Password")
            self.pw_text.setText("")
            self.pw_btn.setEnabled(False)
            self.remove_btn.setEnabled(False)
            self.props_btn.setEnabled(False)
            return
        import rules
        self.pw_box.setTitle(("Password for %s" % u.name).replace("&", "&&"))
        self.pw_icon.setPixmap(icons.pixmap("keys", px(32)))         # keys sign, as in netplwiz
        self.pw_icon.setProperty("glyph", "keys")
        if u.me:
            self.pw_text.setText("To change your password, click Change Password.")
            self.pw_btn.setText("Change Password…")
        else:
            self.pw_text.setText("To change the password for %s, click Reset Password." % u.name)
            self.pw_btn.setText("Reset Password…")
        dialogs.gate_tip(self.pw_btn, gate)
        v = rules.delete(self.ctrl.state, u, False)
        dialogs.gate_tip(self.remove_btn, gate or (None if v.ok else v.reason))
        self.props_btn.setEnabled(True)

    # ---------------------------------------------------------------- actions
    def box_clicked(self):
        want_auto = not self.must.isChecked()
        current_auto = bool(self.effective_auto())
        self.box_pending = None if want_auto == current_auto else want_auto

    def apply(self):
        if self.box_pending is None:
            return True
        if self.box_pending:
            u = self.selected()
            d = AD.AutologinDialog(self.look, self, self.ctrl, preselect=u.name if u else None)

            def done(r):
                self.box_pending = None
                self.fill()
            self.app.run_dialog(d, done)
            return False
        self.box_pending = None
        AD.turn_off_autologin(self.app, self)
        self.fill()
        return True

    def ok(self):
        if self.apply():
            self.accept()

    def add(self):
        self.app.run_dialog(AD.AddUserDialog(self.look, self, self.ctrl))

    def remove(self):
        u = self.selected()
        if u is not None:
            self.app.run_dialog(AD.DeleteDialog(self.look, self, self.ctrl, u))

    def properties(self):
        u = self.selected()
        if u is not None:
            self.app.run_dialog(AD.NetProperties(self.look, self, self.ctrl, u))

    def password(self):
        u = self.selected()
        if u is not None:
            self.app.run_dialog(AD.PasswordDialog(self.look, self, self.ctrl, u))

    def restyle_glyphs(self):
        self.fill()

    def status(self):
        return {"visible": self.isVisible(), "tab": self.tabs.currentIndex(), "must_sign_in": self.must.isChecked(),
                "pending": self.box_pending, "selected": self.selected_name(),
                "users": [self.tree.topLevelItem(i).text(0) for i in range(self.tree.topLevelItemCount())]}
