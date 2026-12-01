"""The account dialogs the netplwiz dialog, Local Users and Groups and `--dialog` (Settings >
Accounts) share: password, add a user, delete (keep files?), properties, account type, account
name, picture, automatic sign-in, and the lusrmgr user / group dialogs.

Each dialog collects, shows the warning rules.py asks for, then hands the change to the
controller; it closes with result 1 only when the change went through (`changed` = True)."""

import os

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout,
                             QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QRadioButton, QTabWidget,
                             QVBoxLayout, QWidget)

import accounts as A
import autologin as AL
import dialogs
import icons
import names
import rules
from nfua_common.qt import filedialog     # Open: the shell's own dialog (portal), Qt's as fallback
from dialogs import label

STANDARD_TEXT = "Standard users can use most software and change system settings that do not affect other users."
ADMIN_TEXT = "Administrators have complete access to the computer and can make any desired changes."


class Form(QDialog):
    """Body (objectName page) + error line + strip; `submit()` does the work."""

    def __init__(self, look, parent, ctrl, title, name, ok_text="OK", shield=True, cancel=True):
        super().__init__(parent)
        self.look = look
        self.ctrl = ctrl
        self.changed = False
        self.setObjectName(name)
        self.setWindowTitle(title)
        px = look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.body = QWidget()
        self.body.setObjectName("page")
        self.bl = QVBoxLayout(self.body)
        self.bl.setContentsMargins(px(14), px(12), px(14), px(12))
        self.bl.setSpacing(px(8))
        lay.addWidget(self.body, 1)
        self.err = label("", "fieldError", wrap=True)
        self.err.setObjectName("fieldError")
        self.err.hide()
        buttons = [("ok", ok_text)] + ([("cancel", "Cancel")] if cancel else [])
        self.strip = dialogs.Strip(look, buttons)
        lay.addWidget(self.strip)
        self.ok_btn = self.strip.buttons["ok"]
        if shield:
            self.ok_btn.setIcon(icons.icon("shield_uac", px(16)))
            self.ok_btn.setIconSize(QSize(px(16), px(16)))
        self.ok_btn.setDefault(True)
        self.ok_btn.clicked.connect(self.submit)
        if cancel:
            self.strip.buttons["cancel"].clicked.connect(lambda: self.done(0))
        if shield:
            dialogs.gate_tip(self.ok_btn, ctrl.gate())

    def finish_body(self):
        self.bl.addWidget(self.err)
        self.bl.addStretch(1)

    def error(self, text):
        self.err.setText(text)
        self.err.setVisible(bool(text))

    def run(self, title, fn, verdict=None, go_text="Continue"):
        """Warning (if the verdict asks), then the change; close on success."""
        if verdict is not None and not verdict.ok:
            self.error(verdict.reason)
            return

        def go():
            self.ok_btn.setEnabled(False)

            def then(kind, val):
                self.ok_btn.setEnabled(self.ctrl.gate() is None)
                if kind == "ok":
                    self.changed = True
                    self.done(1)
                elif kind == "Refused":
                    self.error(str(val))
            self.ctrl.change(title, fn, then=then, quiet_ok=True,
                             expect=verdict.target if verdict is not None else None)
        if verdict is not None and verdict.level in ("confirm", "red", "typed") and verdict.warning:
            d = dialogs.Warn(self.look, self, self.windowTitle(), verdict, go_text=go_text,
                             current=lambda: self.ctrl.state)     # re-verified at the click (no target swap)
            d.finished.connect(lambda r: r and go())
            d.open()
            self.warn_dialog = d
            return
        go()

    def submit(self):
        self.done(1)


def _grid(look):
    g = QGridLayout()
    g.setHorizontalSpacing(look.px(10))
    g.setVerticalSpacing(look.px(6))
    g.setContentsMargins(0, 0, 0, 0)
    g.setColumnStretch(2, 1)
    return g


def _wrap(layout):
    w = QWidget()
    w.setLayout(layout)
    return w


def _line(look, text="", name=None, width=240, max_len=100):
    e = QLineEdit(text)
    if name:
        e.setObjectName(name)
    e.setFixedWidth(look.px(width))
    e.setMaxLength(max_len)
    return e


# --------------------------------------------------------------------------- password
class PasswordDialog(Form):
    """Change your password (own) / Reset Password (another account)."""

    def __init__(self, look, parent, ctrl, user):
        own = user.me
        super().__init__(look, parent, ctrl, "Change Password" if own else "Reset Password", "passwordDialog",
                         ok_text="OK")
        self.user = user
        px = look.px
        head = QHBoxLayout()
        ic = QLabel()
        ic.setPixmap(icons.account_picture(user.icon, px(32)))
        head.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
        head.addWidget(label(("Type a new password for your account." if own else
                              "Type a new password for %s." % user.display), wrap=True), 1)
        self.bl.addWidget(_wrap(head))
        if own:
            self.bl.addWidget(label("You will be asked for your current password (the administrator prompt). "
                                    + rules.KEYRING_TEXT, "dim", wrap=True))
        else:
            self.bl.addWidget(label("Resetting this password: %s's saved passwords (their keyring) stay locked with "
                                    "the old password; %s can unlock them once by typing the old one."
                                    % (user.display, user.display), "dim", wrap=True))
        g = _grid(look)
        g.addWidget(label("New password:"), 0, 0)
        self.new = dialogs.password_field(look, "newPassword")
        g.addWidget(self.new, 0, 1)
        g.addWidget(label("Confirm new password:"), 1, 0)
        self.conf = dialogs.password_field(look, "confirmPassword")
        g.addWidget(self.conf, 1, 1)
        g.addWidget(label("Password hint:"), 2, 0)
        self.hint = _line(look, "", "hint", 220, 200)
        g.addWidget(self.hint, 2, 1)
        self.bl.addWidget(_wrap(g))
        self.finish_body()
        self.new.setFocus()

    def submit(self):
        if self.new.text() != self.conf.text():
            self.error("The passwords you typed don't match. Please retype the new password in both boxes.")
            dialogs.wipe(self.new, self.conf)
            return
        pw, hint = self.new.text(), self.hint.text().strip()
        if pw and hint and pw.lower() in hint.lower():
            self.error("The password hint can't contain the password.")
            return
        u = self.user
        v = rules.password(self.ctrl.state, u, empty=not pw)
        dialogs.wipe(self.new, self.conf)
        self.run("Change your password" if u.me else "Reset %s's password" % u.display,
                 lambda c: c.set_password(u.name, pw, hint), v, go_text="Change password")


# --------------------------------------------------------------------------- add a user
class AddUserDialog(Form):
    """Add a user (netplwiz Add…, Settings "Add someone else to this PC", lusrmgr New User…)."""

    def __init__(self, look, parent, ctrl, style="netplwiz"):
        lus = style == "lusrmgr"
        super().__init__(look, parent, ctrl, "New User" if lus else "Add a user", "addUserDialog",
                         ok_text="Create" if lus else "Finish")
        self.style = style
        st = ctrl.state
        self.taken = [x.name for x in st.users + st.system_users]
        self.groups = [g.name for g in st.groups]
        self.edited = False
        px = look.px
        if not lus:
            self.bl.addWidget(label("Add a user to this PC", "wizTitle"))
            self.bl.addWidget(label("Choose a name and a password for the new account. " +
                                    "New accounts start with the standard Xfce desktop; the NFUA OS shell runs "
                                    "only in the accounts it is set up for.", "dim", wrap=True))
        g = _grid(look)
        rows = (("User name:" if lus else "Account name:", "display"), ("Sign-in name:", "login"),
                ("Password:", "new"), ("Confirm password:", "confirm"), ("Password hint:", "hint"))
        self.f = {}
        for i, (text, key) in enumerate(rows):
            g.addWidget(label(text), i, 0)
            if key in ("new", "confirm"):
                w = dialogs.password_field(look, {"new": "newPassword", "confirm": "confirmPassword"}[key])
            else:
                w = _line(look, "", {"display": "newDisplay", "login": "newLogin", "hint": "hint"}[key], 240,
                          names.MAX_LEN if key == "login" else 200)
            g.addWidget(w, i, 1)
            self.f[key] = w
        self.bl.addWidget(_wrap(g))
        self.f["display"].textChanged.connect(self._follow)
        self.f["login"].textEdited.connect(lambda _t: setattr(self, "edited", True))
        if lus:
            self.must = QCheckBox("User must change password at next logon")
            self.must.setObjectName("mustChange")
            v = rules.Verdict(False, "User must change password at next sign-in " + rules.HELPER_NEEDED + ".") \
                if not ctrl.helper else rules.Verdict()
            self.must.setEnabled(v.ok)
            self.must.setToolTip(v.reason or "")
            self.bl.addWidget(self.must)
            self.disabled = QCheckBox("Account is disabled")
            self.disabled.setObjectName("accountDisabled")
            self.bl.addWidget(self.disabled)
        self.type = QButtonGroup(self)
        box = QVBoxLayout()
        for t, title, desc in ((A.STANDARD, "Standard user", STANDARD_TEXT), (A.ADMINISTRATOR, "Administrator", ADMIN_TEXT)):
            r = QRadioButton(title)
            r.setObjectName("type_%s" % ("standard" if t == A.STANDARD else "administrator"))
            r.setChecked(t == A.STANDARD)
            self.type.addButton(r, t)
            box.addWidget(r)
            d = label(desc, "dim", wrap=True)
            d.setContentsMargins(px(22), 0, 0, px(4))
            box.addWidget(d)
        self.bl.addWidget(_wrap(box))
        self.finish_body()
        self.f["display"].setFocus()

    def _follow(self, text):
        if not self.edited:
            self.f["login"].setText(names.login_from(text, self.taken) if text.strip() else "")

    def submit(self):
        f = self.f
        display, login = f["display"].text().strip(), f["login"].text().strip()
        p = names.display_problem(display) or names.problem(login, self.taken, self.groups)
        if p:
            self.error(p)
            return
        if f["new"].text() != f["confirm"].text():
            self.error("The passwords you typed don't match. Please retype the password in both boxes.")
            dialogs.wipe(f["new"], f["confirm"])
            return
        pw, hint = f["new"].text(), f["hint"].text().strip()
        if pw and hint and pw.lower() in hint.lower():
            self.error("The password hint can't contain the password.")
            return
        t = self.type.checkedId()
        lock = self.style == "lusrmgr" and self.disabled.isChecked()
        must = self.style == "lusrmgr" and self.must.isChecked() and self.must.isEnabled()
        dialogs.wipe(f["new"], f["confirm"])

        def work(c):
            r = c.create(display, login, t, pw or None, hint)
            if lock:
                c.set_locked(login, True)
            if must:
                c.must_change(login, True)
            return r
        self.created = login
        self.run("Create the account %s" % display, work, rules.create(display, login, t == A.ADMINISTRATOR, not pw),
                 go_text="Create Account")


# --------------------------------------------------------------------------- delete
class DeleteDialog(Form):
    """netplwiz Remove / Settings Remove: keep the files? then the confirmation."""

    def __init__(self, look, parent, ctrl, user):
        super().__init__(look, parent, ctrl, "Delete Account", "deleteDialog", ok_text="Delete Account")
        self.user = user
        st = ctrl.state
        px = look.px
        head = QHBoxLayout()
        ic = QLabel()
        ic.setPixmap(icons.account_picture(user.icon, px(48)))
        head.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
        head.addWidget(label("Do you want to keep %s's files?" % user.display, "wizTitle", wrap=True), 1)
        self.bl.addWidget(_wrap(head))
        base = rules.delete(st, user, False)
        if not base.ok:
            self.bl.addWidget(label(base.reason, "error", wrap=True))
            self.ok_btn.setEnabled(False)
            self.finish_body()
            return
        self.choice = QButtonGroup(self)
        keep = rules.keep_files(st, user, ctrl.helper)
        opts = (("keep", "Keep Files: copy the home folder to \"%s's files\" on your desktop, then delete" % user.display,
                 keep),
                ("delete", "Delete Files: delete the account and everything in %s" % user.home, rules.delete(st, user, True)),
                ("leave", "Delete the account but leave its home folder at %s" % user.home, base))
        for i, (key, text, v) in enumerate(opts):
            r = QRadioButton(text.replace("&", "&&"))      # a display name / home path may hold "&" (no mnemonic)
            r.setObjectName("choice_" + key)
            r.setEnabled(v.ok)
            r.setToolTip(v.reason or "")
            self.choice.addButton(r, i)
            self.bl.addWidget(r)
            if not v.ok:
                d = label(v.reason, "dim", wrap=True)
                d.setContentsMargins(px(22), 0, 0, 0)
                self.bl.addWidget(d)
        first = 0 if keep.ok else 2          # the safe default: keep the files, else leave the home folder
        self.choice.button(first).setChecked(True)
        self.keys = [o[0] for o in opts]
        self.finish_body()

    def submit(self):
        mode = self.keys[self.choice.checkedId()]
        u, st = self.user, self.ctrl.state
        v = (rules.keep_files(st, u, self.ctrl.helper) if mode == "keep" else rules.delete(st, u, mode == "delete"))
        if v.ok and v.level == "plain":
            v = rules.Verdict(level="confirm", warning="Are you sure you want to delete %s's account?" % u.display,
                              target=rules.target_of(u))
        self.run("Delete the account %s" % u.display, lambda c: c.delete(u.name, mode), v, go_text="Delete Account")


# --------------------------------------------------------------------------- type / name / picture / autologin
class TypeDialog(Form):
    def __init__(self, look, parent, ctrl, user):
        super().__init__(look, parent, ctrl, "Change account type", "typeDialog")
        self.user = user
        self.bl.addWidget(label("Change account type for %s" % user.display, "wizTitle"))
        self.type = QButtonGroup(self)
        st = ctrl.state
        for t, title, desc in ((A.STANDARD, "Standard user", STANDARD_TEXT), (A.ADMINISTRATOR, "Administrator", ADMIN_TEXT)):
            r = QRadioButton(title)
            r.setObjectName("type_%s" % ("standard" if t == A.STANDARD else "administrator"))
            r.setChecked(user.admin == (t == A.ADMINISTRATOR))
            self.type.addButton(r, t)
            self.bl.addWidget(r)
            self.bl.addWidget(label(desc, "dim", wrap=True))
        if user.admin:
            v = rules.set_type(st, user, A.STANDARD)
            if not v.ok:
                self.type.button(A.STANDARD).setEnabled(False)
                self.bl.addWidget(label(v.reason, "dim", wrap=True))
        self.finish_body()

    def submit(self):
        t = self.type.checkedId()
        u = self.user
        if t == (A.ADMINISTRATOR if u.admin else A.STANDARD):
            self.done(0)
            return
        self.run("Change the account type of %s" % u.display, lambda c: c.set_account_type(u.name, t),
                 rules.set_type(self.ctrl.state, u, t), go_text="Change Account Type")


class NameDialog(Form):
    def __init__(self, look, parent, ctrl, user):
        super().__init__(look, parent, ctrl, "Change account name", "nameDialog", shield=not user.me)
        self.user = user
        self.bl.addWidget(label("Type a new account name for %s" % ("your account" if user.me else user.display)))
        self.name = _line(look, user.display, "newName", 280)
        self.bl.addWidget(self.name)
        self.bl.addWidget(label("This name will appear on the sign-in screen and in the Start menu.", "dim", wrap=True))
        self.finish_body()

    def submit(self):
        text = self.name.text().strip()
        p = names.display_problem(text)
        if p:
            self.error(p)
            return
        u = self.user
        self.run("Change the account name of %s" % u.display, lambda c: c.set_real_name(u.name, text))


class PictureDialog(Form):
    """Settings > Your info > Browse for one: gallery avatars or a file chooser, then the picture is set."""

    def __init__(self, look, parent, ctrl, user):
        super().__init__(look, parent, ctrl, "Choose a picture", "pictureDialog", shield=not user.me)
        import pictures
        self.user = user
        self.path = None
        px = look.px
        top = QHBoxLayout()
        top.setSpacing(px(12))
        self.preview = QLabel()
        self.preview.setObjectName("picturePreview")
        self.preview.setFixedSize(px(96), px(96))
        self.preview.setPixmap(icons.account_picture(user.icon, px(96)))
        top.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignTop)
        btns = QVBoxLayout()
        btns.setSpacing(px(6))
        b = QPushButton("Browse…")
        b.setObjectName("btn_browse")
        b.clicked.connect(self.browse)
        btns.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        d = QPushButton("Default picture")
        d.setObjectName("btn_default")
        d.clicked.connect(lambda: self.select(""))
        btns.addWidget(d, 0, Qt.AlignmentFlag.AlignLeft)
        btns.addStretch(1)
        top.addLayout(btns, 1)
        self.bl.addWidget(_wrap(top))
        gallery = pictures.gallery()
        if gallery:
            self.bl.addWidget(label("Choose an avatar:"))
            gbox, self.gallery_buttons = dialogs.avatar_gallery_grid(px, gallery, self.select)
            self.bl.addWidget(gbox)
        else:
            self.gallery_buttons = []
        self.finish_body()
        self.ok_btn.setEnabled(False)

    def browse(self):
        start = os.path.join(os.path.expanduser("~"), "Pictures")
        path = filedialog.open(self, "Open", folder=start if os.path.isdir(start) else os.path.expanduser("~"),
                               filters="Pictures (*.png *.jpg *.jpeg *.bmp *.gif *.webp)")
        if path:
            self.pick(path)

    def select(self, path):
        self.error("")
        self.path = path
        self.preview.setPixmap(icons.account_picture(path, self.look.px(96)))
        self.ok_btn.setEnabled(self.ctrl.gate() is None)

    def pick(self, path):
        import pictures
        if path:
            try:
                path = pictures.prepare(path, self.user.name)
            except pictures.PictureError as e:
                self.error(str(e))
                return
        self.select(path)

    def submit(self):
        if self.path is None:
            return
        u, path = self.user, self.path
        if path:
            import pictures
            if not os.path.dirname(path).startswith(pictures.cache_dir()):
                try:
                    path = pictures.prepare(path, u.name)
                except pictures.PictureError as e:
                    self.error(str(e))
                    return
        self.run("Change the picture of %s" % u.display, lambda c: c.set_picture(u.name, path))


class AutologinDialog(Form):
    """The "Automatically sign in" dialog (netplwiz, after unticking the box): which account."""

    def __init__(self, look, parent, ctrl, preselect=None):
        super().__init__(look, parent, ctrl, "Automatically sign in", "autologinDialog")
        self.bl.addWidget(label("You can set up your computer so that users do not have to type a user name and "
                                "password to sign in. Choose the account that signs in automatically.", wrap=True))
        g = _grid(look)
        g.addWidget(label("User name:"), 0, 0)
        self.combo = QComboBox()
        self.combo.setObjectName("autoUser")
        for u in ctrl.state.users:
            self.combo.addItem(u.name, u.name)
        if preselect:
            i = self.combo.findData(preselect)
            if i >= 0:
                self.combo.setCurrentIndex(i)
        g.addWidget(self.combo, 0, 1)
        self.bl.addWidget(_wrap(g))
        self.bl.addWidget(label("No password is needed here: the login screen (LightDM) signs the account in "
                                "without one. Takes effect the next time the PC starts.", "dim", wrap=True))
        kr = label("When automatic sign-in is enabled, the local app keyring stays unlocked so browsers and "
                   "apps don't prompt on every launch.", "dim", wrap=True)
        kr.setObjectName("keyringNote")
        self.bl.addWidget(kr)
        self.finish_body()

    def submit(self):
        name = self.combo.currentData()
        u = self.ctrl.state.user(name)
        self.run("Automatic sign-in as %s" % name, lambda c: c.set_autologin(name),
                 rules.autologin(self.ctrl.state, u, True), go_text="Sign in automatically")


def turn_off_autologin(app, parent):
    """Tick "Users must enter a user name and password": migration notice first if needed."""
    ok, why = AL.can_turn_off()
    if not ok:
        app.message("User Accounts", why, "warning", parent=parent)
        return False
    return app.ctrl.change("Ask for a password when this PC starts", lambda c: c.set_autologin(None), quiet_ok=True)


# --------------------------------------------------------------------------- netplwiz Properties
class NetProperties(Form):
    """netplwiz Properties: General (user name, full name, description) and Group Membership."""

    def __init__(self, look, parent, ctrl, user):
        super().__init__(look, parent, ctrl, "%s Properties" % user.name, "netProperties")
        self.user = user
        st = ctrl.state
        tabs = QTabWidget()
        tabs.setObjectName("propTabs")
        gen = QWidget()
        gen.setObjectName("page")
        g = _grid(look)
        self.uname = _line(look, user.name, "userName", 220, names.MAX_LEN)
        self.full = _line(look, user.real_name, "fullName", 260)
        self.desc = _line(look, (getattr(st, "descriptions", {}) or {}).get("users", {}).get(user.name, ""),
                          "description", 260, 200)
        for i, (t, w) in enumerate((("User name:", self.uname), ("Full name:", self.full), ("Description:", self.desc))):
            g.addWidget(label(t), i, 0)
            g.addWidget(w, i, 1)
        rn = rules.rename(st, user)
        if not rn.ok:
            self.uname.setReadOnly(True)
            self.uname.setToolTip(rn.reason)
        if not ctrl.helper:
            self.desc.setReadOnly(True)
            self.desc.setToolTip("Descriptions " + rules.HELPER_NEEDED + ".")
        g.setRowStretch(3, 1)
        gen.setLayout(g)
        tabs.addTab(gen, "General")
        mem = QWidget()
        mem.setObjectName("page")
        ml = QVBoxLayout(mem)
        ml.addWidget(label("What level of access do you want to grant this user?", wrap=True))
        self.type = QButtonGroup(self)
        for t, title, desc in ((A.STANDARD, "Standard user", STANDARD_TEXT), (A.ADMINISTRATOR, "Administrator", ADMIN_TEXT)):
            r = QRadioButton(title)
            r.setObjectName("type_%s" % ("standard" if t == A.STANDARD else "administrator"))
            r.setChecked(user.admin == (t == A.ADMINISTRATOR))
            self.type.addButton(r, t)
            ml.addWidget(r)
            ml.addWidget(label(desc, "dim", wrap=True))
        if user.admin:
            v = rules.set_type(st, user, A.STANDARD)
            if not v.ok:
                self.type.button(A.STANDARD).setEnabled(False)
                ml.addWidget(label(v.reason, "dim", wrap=True))
        ml.addWidget(label("Other groups: Local Users and Groups > Member Of.", "dim", wrap=True))
        ml.addStretch(1)
        tabs.addTab(mem, "Group Membership")
        self.bl.addWidget(tabs)
        self.finish_body()

    def submit(self):
        u, st = self.user, self.ctrl.state
        steps, verdicts = [], []
        new_name = self.uname.text().strip()
        full = self.full.text().strip()
        if full != u.real_name:
            p = names.display_problem(full)
            if p:
                self.error(p)
                return
            steps.append(lambda c: c.set_real_name(u.name, full))
        desc_now = (getattr(st, "descriptions", {}) or {}).get("users", {}).get(u.name, "")
        if self.ctrl.helper and self.desc.text().strip() != desc_now:
            steps.append(lambda c, d=self.desc.text().strip(): c.set_description("user", u.name, d))
        t = self.type.checkedId()
        if t != (A.ADMINISTRATOR if u.admin else A.STANDARD):
            verdicts.append(rules.set_type(st, u, t))
            steps.append(lambda c: c.set_account_type(u.name, t))
        if new_name != u.name:
            p = names.problem(new_name, [x.name for x in st.users + st.system_users if x.name != u.name],
                              [g.name for g in st.groups if g.name != u.name])
            if p:
                self.error(p)
                return
            verdicts.append(rules.rename(st, u))
            steps.append(lambda c: c.set_user_name(u.name, new_name))       # last: the others use the old name
        if not steps:
            self.done(0)
            return
        worst = None
        for v in verdicts:
            if not v.ok:
                self.error(v.reason)
                return
            if worst is None or ["plain", "confirm", "red", "typed"].index(v.level) > \
                    ["plain", "confirm", "red", "typed"].index(worst.level):
                worst = v
        if worst is not None:                    # every account the confirmation is about, not only the worst's
            worst.target = [t for v in verdicts for t in v.target]

        def work(c):
            r = None
            for s in steps:
                r = s(c)
            return r
        self.run("Change %s's properties" % u.display, work, worst)


# --------------------------------------------------------------------------- lusrmgr
class LusrUserProps(Form):
    """lusrmgr user Properties: General (full name, description, the flags) and Member Of."""

    def __init__(self, look, parent, ctrl, user, expiry=None):
        super().__init__(look, parent, ctrl, "%s Properties" % user.name, "lusrProperties")
        self.user = user
        self.expiry = expiry
        st = ctrl.state
        px = look.px
        tabs = QTabWidget()
        tabs.setObjectName("propTabs")
        gen = QWidget()
        gen.setObjectName("page")
        gl = QVBoxLayout(gen)
        head = QHBoxLayout()
        ic = QLabel()
        ic.setPixmap(icons.pixmap("user", px(32)))
        head.addWidget(ic)
        head.addWidget(label(user.name, "wizTitle"), 1)
        gl.addWidget(_wrap(head))
        gl.addWidget(dialogs.hline())
        g = _grid(look)
        self.full = _line(look, user.real_name, "fullName", 300)
        self.desc = _line(look, (getattr(st, "descriptions", {}) or {}).get("users", {}).get(user.name, ""),
                          "description", 300, 200)
        g.addWidget(label("Full name:"), 0, 0)
        g.addWidget(self.full, 0, 1)
        g.addWidget(label("Description:"), 1, 0)
        g.addWidget(self.desc, 1, 1)
        if not ctrl.helper:
            self.desc.setReadOnly(True)
            self.desc.setToolTip("Descriptions " + rules.HELPER_NEEDED + ".")
        gl.addWidget(_wrap(g))
        gl.addWidget(dialogs.hline())
        known = expiry is not None
        self.must = QCheckBox("User must change password at next logon")
        self.cant = QCheckBox("User cannot change password")
        self.never = QCheckBox("Password never expires")
        self.disabled = QCheckBox("Account is disabled")
        self.lockedout = QCheckBox("Account is locked out")
        for name, cb in (("mustChange", self.must), ("cannotChange", self.cant), ("neverExpires", self.never),
                         ("accountDisabled", self.disabled), ("lockedOut", self.lockedout)):
            cb.setObjectName(name)
            gl.addWidget(cb)
        if known:
            self.must.setChecked(expiry.get("must_change", False))
            self.cant.setChecked(expiry.get("cannot_change", False))
            self.never.setChecked(expiry.get("never_expires", True))
        self.disabled.setChecked(user.locked)
        mv = rules.must_change(st, user, ctrl.helper)
        self.must.setEnabled(mv.ok and known)
        self.must.setToolTip(mv.reason or ("" if known else "Not read: needs an administrator's permission."))
        for cb in (self.cant, self.never):
            cb.setEnabled(known)
            if not known:
                cb.setToolTip("Not read: needs an administrator's permission (press Read below).")
        fv = rules.force_change(st, user)
        if not fv.ok and self.never.isChecked():
            self.never.setEnabled(False)
            self.never.setToolTip(fv.reason)
        lv = rules.set_locked(st, user, True)
        if not user.locked and not lv.ok:
            self.disabled.setEnabled(False)
            self.disabled.setToolTip(lv.reason)
        self.lockedout.setEnabled(False)
        self.lockedout.setToolTip("No lock-out after failed sign-ins is set up on this PC (pam_faillock).")
        if not known:
            rd = dialogs.shield_button(look, "Read password settings", "btn_readExpiry")
            rd.clicked.connect(lambda: self.done(2))
            gl.addWidget(rd, 0, Qt.AlignmentFlag.AlignLeft)
        gl.addStretch(1)
        tabs.addTab(gen, "General")
        mem = QWidget()
        mem.setObjectName("page")
        ml = QVBoxLayout(mem)
        ml.addWidget(label("Member of:"))
        self.groups = QListWidget()
        self.groups.setObjectName("members")
        self.groups.setIconSize(QSize(px(16), px(16)))
        for gname in user.groups:
            QListWidgetItem(icons.icon("group", px(16)), gname, self.groups)
        ml.addWidget(self.groups, 1)
        row = QHBoxLayout()
        self.add_btn = QPushButton("Add…")
        self.add_btn.setObjectName("btn_addGroup")
        self.rm_btn = QPushButton("Remove")
        self.rm_btn.setObjectName("btn_removeGroup")
        row.addWidget(self.add_btn)
        row.addWidget(self.rm_btn)
        row.addStretch(1)
        ml.addWidget(_wrap(row))
        ml.addWidget(label("Changes to a user's group membership are not effective until the next time the user logs "
                           "on.", "dim", wrap=True))
        if not ctrl.helper:
            for b in (self.add_btn, self.rm_btn):
                b.setEnabled(False)
                b.setToolTip("Changing group membership " + rules.HELPER_NEEDED + ".")
            ml.addWidget(label("Group membership " + rules.HELPER_NEEDED + ". The account type (Administrators = "
                               "sudo) changes in User Accounts.", "dim", wrap=True))
        self.add_btn.clicked.connect(self.add_group)
        self.rm_btn.clicked.connect(self.remove_group)
        self.added, self.removed = [], []
        tabs.addTab(mem, "Member Of")
        prof = QWidget()
        prof.setObjectName("page")
        pl = _grid(look)
        pl.addWidget(label("Home folder:"), 0, 0)
        pl.addWidget(label(user.home, select=True), 0, 1)
        pl.addWidget(label("Shell:"), 1, 0)
        pl.addWidget(label(user.shell, select=True), 1, 1)
        pl.addWidget(label("User ID:"), 2, 0)
        pl.addWidget(label(str(user.uid), select=True), 2, 1)
        pl.setRowStretch(3, 1)
        prof.setLayout(pl)
        tabs.addTab(prof, "Profile")
        self.tabs = tabs
        self.bl.addWidget(tabs)
        self.finish_body()

    def add_group(self):
        st = self.ctrl.state
        d = GroupPicker(self.look, self, [g.name for g in A.interesting_groups(st.groups, True)
                                          if g.name not in self.user.groups and g.name not in self.added])
        if d.exec() and d.choice:
            self.added.append(d.choice)
            if d.choice in self.removed:
                self.removed.remove(d.choice)
            QListWidgetItem(icons.icon("group", self.look.px(16)), d.choice, self.groups)

    def remove_group(self):
        it = self.groups.currentItem()
        if it is None:
            return
        name = it.text()
        if name in self.added:
            self.added.remove(name)
        else:
            self.removed.append(name)
        self.groups.takeItem(self.groups.row(it))

    def submit(self):
        u, st = self.user, self.ctrl.state
        steps, verdicts = [], []
        full = self.full.text().strip()
        if full != u.real_name:
            p = names.display_problem(full)
            if p:
                self.error(p)
                return
            steps.append(lambda c: c.set_real_name(u.name, full))
        desc_now = (getattr(st, "descriptions", {}) or {}).get("users", {}).get(u.name, "")
        if self.ctrl.helper and self.desc.text().strip() != desc_now:
            steps.append(lambda c, d=self.desc.text().strip(): c.set_description("user", u.name, d))
        if self.disabled.isChecked() != u.locked:
            verdicts.append(rules.set_locked(st, u, self.disabled.isChecked()))
            steps.append(lambda c, b=self.disabled.isChecked(): c.set_locked(u.name, b))
        if self.expiry is not None:
            never, cant = self.never.isChecked(), self.cant.isChecked()
            if never != self.expiry["never_expires"] or cant != self.expiry["cannot_change"]:
                if not never:
                    verdicts.append(rules.force_change(st, u))
                steps.append(lambda c: c.set_expiry(u.name, never_expires=never, cannot_change=cant,
                                                    current=self.expiry))
            if self.must.isEnabled() and self.must.isChecked() != self.expiry.get("must_change", False):
                verdicts.append(rules.must_change(st, u, self.ctrl.helper))
                steps.append(lambda c, b=self.must.isChecked(): c.must_change(u.name, b))
        for gname in self.added:
            verdicts.append(rules.group_member(st, u, gname, True, self.ctrl.helper))
        for gname in self.removed:
            verdicts.append(rules.group_member(st, u, gname, False, self.ctrl.helper))
        for gname in self.added:
            steps.append(lambda c, g=gname: c.set_members(g, add=[u.name]))
        for gname in self.removed:
            steps.append(lambda c, g=gname: c.set_members(g, remove=[u.name]))
        if not steps:
            self.done(0)
            return
        order = ["plain", "confirm", "red", "typed"]
        worst = None
        texts = []
        for v in verdicts:
            if not v.ok:
                self.error(v.reason)
                return
            if v.warning:
                texts.append(v.warning)
            if worst is None or order.index(v.level) > order.index(worst.level):
                worst = v
        if worst is not None and len(texts) > 1:
            worst = rules.Verdict(level=worst.level, typed=worst.typed, warning="\n\n".join(texts),
                                  target=[t for v in verdicts for t in v.target])

        def work(c):
            r = None
            for s in steps:
                r = s(c)
            return r
        self.run("Change %s's properties" % u.display, work, worst)


class GroupPicker(QDialog):
    """Select Groups (a plain list of available groups)."""

    def __init__(self, look, parent, groups):
        super().__init__(parent)
        self.setObjectName("groupPicker")
        self.setWindowTitle("Select Groups")
        self.choice = None
        lay = QVBoxLayout(self)
        lay.addWidget(label("Select a group:"))
        self.lst = QListWidget()
        self.lst.setObjectName("members")
        for g in groups:
            QListWidgetItem(icons.icon("group", look.px(16)), g, self.lst)
        lay.addWidget(self.lst, 1)
        strip = dialogs.Strip(look, (("ok", "OK"), ("cancel", "Cancel")))
        lay.addWidget(strip)
        strip.buttons["ok"].clicked.connect(self._ok)
        strip.buttons["cancel"].clicked.connect(lambda: self.done(0))
        self.lst.itemDoubleClicked.connect(lambda _i: self._ok())

    def _ok(self):
        it = self.lst.currentItem()
        self.choice = it.text() if it else None
        self.done(1 if self.choice else 0)


class SetPasswordWarning(dialogs.Message):
    """lusrmgr Set Password…: warning before the password box."""

    def __init__(self, look, parent, user):
        super().__init__(look, parent, "Set Password for %s" % user.name,
                         "Resetting this password might cause irreversible loss of information for this user account. "
                         "For security reasons, %s's saved passwords (their keyring) stay locked with the old "
                         "password; they can unlock them once by typing the old one.\n\nYou should use this command "
                         "only if a user has forgotten their password." % user.display,
                         buttons=(("go", "Proceed"), ("cancel", "Cancel")), icon="warning", name="setPasswordWarning",
                         default="cancel")


class GroupDialog(Form):
    """lusrmgr New Group… / group Properties: name, description, members."""

    def __init__(self, look, parent, ctrl, group=None):
        new = group is None
        super().__init__(look, parent, ctrl, "New Group" if new else "%s Properties" % group.name,
                         "groupDialog", ok_text="Create" if new else "OK")
        self.group = group
        st = ctrl.state
        g = _grid(look)
        self.name = _line(look, "" if new else group.name, "groupName", 240, names.MAX_LEN)
        if not new:
            self.name.setReadOnly(True)
        desc_now = "" if new else ((getattr(st, "descriptions", {}) or {}).get("groups", {}).get(group.name)
                                   or group.description)
        self.desc = _line(look, desc_now, "description", 300, 200)
        g.addWidget(label("Group name:"), 0, 0)
        g.addWidget(self.name, 0, 1)
        g.addWidget(label("Description:"), 1, 0)
        g.addWidget(self.desc, 1, 1)
        self.bl.addWidget(_wrap(g))
        self.bl.addWidget(label("Members:"))
        self.members = QListWidget()
        self.members.setObjectName("members")
        self.members.setIconSize(QSize(look.px(16), look.px(16)))
        for m in ([] if new else group.members):
            QListWidgetItem(icons.icon("user", look.px(16)), m, self.members)
        self.bl.addWidget(self.members, 1)
        row = QHBoxLayout()
        self.add_btn = QPushButton("Add…")
        self.add_btn.setObjectName("btn_addMember")
        self.rm_btn = QPushButton("Remove")
        self.rm_btn.setObjectName("btn_removeMember")
        row.addWidget(self.add_btn)
        row.addWidget(self.rm_btn)
        row.addStretch(1)
        self.bl.addWidget(_wrap(row))
        self.added, self.removed = [], []
        self.add_btn.clicked.connect(self.add_member)
        self.rm_btn.clicked.connect(self.remove_member)
        v = rules.group_create(st, ctrl.helper)
        if not v.ok:
            for w in (self.add_btn, self.rm_btn, self.desc, self.name):
                w.setEnabled(False)
                w.setToolTip(v.reason)
            self.ok_btn.setEnabled(False)
            self.bl.addWidget(label(v.reason, "dim", wrap=True))
        self.bl.addWidget(label("Changes to a user's group membership are not effective until the next time the user "
                                "logs on.", "dim", wrap=True))
        self.finish_body()

    def add_member(self):
        st = self.ctrl.state
        have = {self.members.item(i).text() for i in range(self.members.count())}
        d = GroupPicker(self.look, self, [u.name for u in st.users if u.name not in have])
        d.setWindowTitle("Select Users")
        if d.exec() and d.choice:
            self.added.append(d.choice)
            if d.choice in self.removed:
                self.removed.remove(d.choice)
            QListWidgetItem(icons.icon("user", self.look.px(16)), d.choice, self.members)

    def remove_member(self):
        it = self.members.currentItem()
        if it is None:
            return
        n = it.text()
        if n in self.added:
            self.added.remove(n)
        else:
            self.removed.append(n)
        self.members.takeItem(self.members.row(it))

    def submit(self):
        st = self.ctrl.state
        name = self.name.text().strip()
        desc = self.desc.text().strip()
        steps, verdicts = [], []
        if self.group is None:
            p = names.group_problem(name, [g.name for g in st.groups], [u.name for u in st.users])
            if p:
                self.error(p)
                return
            steps.append(lambda c: c.create_group(name, desc))
        else:
            now = (getattr(st, "descriptions", {}) or {}).get("groups", {}).get(name) or self.group.description
            if desc != now:
                steps.append(lambda c: c.set_description("group", name, desc))
        for m in self.added:
            u = st.user(m)
            if u is not None and self.group is not None:
                verdicts.append(rules.group_member(st, u, name, True, self.ctrl.helper))
        for m in self.removed:
            u = st.user(m)
            if u is not None:
                verdicts.append(rules.group_member(st, u, name, False, self.ctrl.helper))
        if self.added or self.removed:
            steps.append(lambda c: c.set_members(name, add=list(self.added), remove=list(self.removed)))
        if not steps:
            self.done(0)
            return
        order = ["plain", "confirm", "red", "typed"]
        worst = None
        for v in verdicts:
            if not v.ok:
                self.error(v.reason)
                return
            if worst is None or order.index(v.level) > order.index(worst.level):
                worst = v
        if worst is not None:                    # every account the confirmation is about, not only the worst's
            worst.target = [t for v in verdicts for t in v.target]

        def work(c):
            r = None
            for s in steps:
                r = s(c)
            return r
        self.run("Group %s" % name, work, worst)
