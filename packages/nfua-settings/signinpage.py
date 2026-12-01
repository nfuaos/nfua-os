"""Accounts > Sign-in options: the automatic sign-in switch (signin.py is the back end).

"Users must enter a user name and password to use this computer", turned around: the
switch says "Sign in automatically as <user> when this PC starts". It carries the shield: a click asks
AccountsService (SetAutomaticLogin), and polkit asks for the password. The state shown is LightDM's
effective config (conf.d, then lightdm.conf) beside AccountsService's own view. While a conf.d file holds
autologin-user (which AccountsService cannot see or change), the switch is greyed and the page shows the one
command that moves it out of the way; Settings never runs it.
"""
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

import controls
import look
import signin

G_SHIELD = 0xEA18


class AutoSigninWidget(QWidget):
    done = pyqtSignal()                 # after a change was answered and the page shows the new state (tests)

    def __init__(self, win):
        super().__init__()
        import app as appmod
        self.win = win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.title = self._label("")
        lay.addWidget(self.title)
        row = QHBoxLayout()
        self.switch = appmod.Toggle()
        self.switch.toggled.connect(self.flip)
        self.state = QLabel("")
        self.shield = QLabel()
        self.shield.setToolTip("Needs your password (polkit): an administrator's change")
        row.addWidget(self.switch)
        row.addSpacing(12)
        row.addWidget(self.state)
        row.addSpacing(10)
        row.addWidget(self.shield)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(self._label("Takes effect the next time the PC starts.", "dim"))
        self.where = controls.selectable(self._label("", "dim"))
        lay.addWidget(self.where)
        self.warn = self._label("", "warn")
        lay.addWidget(self.warn)
        self.keyring_note = self._label(
            "When automatic sign-in is enabled, the local app keyring stays unlocked so browsers and apps "
            "don't prompt on every launch.", "dim")
        self.keyring_note.setObjectName("keyringNote")
        lay.addWidget(self.keyring_note)
        self.migrate = self._label("", "warn")
        lay.addWidget(self.migrate)
        self.command = controls.selectable(self._label(""))
        self.command.setObjectName("command")
        look.styled(self.command, "QLabel#command { font-family:'%(font_mono)s'; font-size:13px; "
                                  "background:%(s_output)s; padding:6px; }")
        lay.addWidget(self.command)
        self.message = self._label("", "ok")
        lay.addWidget(self.message)
        self.fill()

    def _label(self, text, name=None):
        lab = QLabel(text)
        if name:
            lab.setObjectName(name)
        lab.setWordWrap(True)
        return lab

    def _shield(self):
        import brandart                      # the user's administrator shield (assets/shield)
        pm = brandart.shield_pixmap(16, self.devicePixelRatioF() or 1.0)
        if pm is not None:
            self.shield.setPixmap(pm)

    def _state(self):
        """(effective {"user","session","from"}, migration command, AccountsService's view or None, its text):
        from nfua-accounts (its autologin module + --list --json) when installed, else Settings' own signin.py."""
        import accounts
        mod = accounts.autologin() if accounts.tool() else None
        if mod is not None:
            st = mod.status()
            eff = {"user": st["effective_user"], "session": st["effective_session"], "from": st["from"]}
            try:
                acc_user = accounts.listing().get("autologin", {}).get("accountsservice_user")
                acc = acc_user == signin.me()
                return eff, st["migration_command"], acc, "on" if acc else "off"
            except Exception as e:                                     # noqa: BLE001
                return eff, st["migration_command"], None, "cannot be asked (%s)" % e
        eff = signin.effective()
        try:
            acc = signin.accounts_auto()
            return eff, signin.migration_command(), acc, "on" if acc else "off"
        except signin.SigninError as e:
            return eff, signin.migration_command(), None, "cannot be asked (%s)" % e

    def fill(self):
        user = signin.me()
        self.title.setText("Sign in automatically as %s when this PC starts" % user)
        self.switch.setAccessibleName(self.title.text())
        self._shield()
        eff, cmd, acc, acc_text = self._state()
        on = eff["user"] == user
        self.switch.blockSignals(True)
        self.switch.setChecked(on)
        self.switch.blockSignals(False)
        self.state.setText("On" if on else "Off")
        src = eff["from"] or "nowhere: LightDM shows the sign-in screen"
        self.where.setText("LightDM's setting at the next start: %s%s (from %s). AccountsService says: %s." % (
            ("autologin-user=" + eff["user"]) if eff["user"] else "no automatic sign-in",
            (", session " + eff["session"]) if eff["session"] else "", src, acc_text))
        self.warn.setText("While this is on, anyone who turns on this PC gets your desktop. The lock screen still "
                          "protects it after Win+L." if on else "")
        self.warn.setVisible(on)
        if cmd:
            self.migrate.setText("Automatic sign-in is set in an extra LightDM file that AccountsService cannot "
                                 "change, so this switch cannot turn it off yet. Run this once in a terminal (it "
                                 "comments the two lines out; automatic sign-in is then off until you turn this "
                                 "switch on):")
            self.command.setText(cmd)
        self.migrate.setVisible(bool(cmd))
        self.command.setVisible(bool(cmd))
        self.switch.setEnabled(not cmd and acc is not None)
        self.switch.setToolTip(self.migrate.text() if cmd else "" if acc is not None else acc_text)

    def _say(self, text, ok=True):
        self.message.setObjectName("ok" if ok else "err")
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)
        self.message.setText(text)

    def flip(self, on):
        """Only from the user's click. With nfua-accounts: `nfua-accounts --autologin on USER --yes` / `off --yes`
        (its one implementation: polkit, the conf.d blocker and the automation-session refusal live there);
        else AccountsService directly (signin.py)."""
        import accounts
        self.switch.setEnabled(False)
        self._say("Waiting for the password prompt…", True)

        def done(err):
            self._say(err or ("Automatic sign-in is %s; it takes effect the next time the PC starts." %
                              ("on" if on else "off")), err is None)
            self.fill()
            self.done.emit()
        cmd = accounts.autologin_cmd(on, signin.me()) if accounts.autologin() else None
        if cmd is None:
            signin.set_auto(on, done)
            return
        from PyQt6.QtCore import QProcess
        p = QProcess(self)
        self._proc = p

        def finished(code, _status):
            err = bytes(p.readAllStandardError()).decode(errors="replace").strip()
            done(None if code == 0 else "Not changed: %s" % (err.splitlines()[-1] if err else "exit %d" % code))
        p.finished.connect(finished)
        p.start(cmd[0], cmd[1:])
