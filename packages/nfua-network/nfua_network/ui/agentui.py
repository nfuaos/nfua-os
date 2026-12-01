"""The password agent process: no window until NetworkManager needs a password, then one password window per
request (raised over everything). Single instance (`nfua-network --agent`), its own command socket:
STATUS (JSON, never a secret), QUIT. Zero work while idle: no timers; NetworkManager's calls wake it."""
import json
import os
import sys

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QCheckBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

from nfua_common import instance, theme
from nfua_common.qt import accesskeys, leave, widgets as qw
from nfua_common.qt import mode as qmode
from nfua_common.qt.instance import QtLineServer

from .. import APP, appicon
from ..agent import NOT_SAVED, Agent, agent_refused
from ..model import ssid_text
from . import look
from .widgets import KeyField, label

AGENT_APP = APP + "-agent"


def sock_path():
    return instance.socket_path(AGENT_APP)


class PasswordDialog(QDialog):
    """Asks for the secrets of one request. done(values or None, remember)."""

    def __init__(self, req, done):
        QDialog.__init__(self, None)
        self.req, self._done, self._sent = req, done, False
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.setWindowIcon(appicon.icon())
        kind = req["kind"]
        name = ssid_text(req.get("ssid")) if kind == "wifi" and req.get("ssid") else req["id"]
        title = {"wifi": "Wi-Fi network password", "vpn": "VPN sign-in", "enterprise": "Network sign-in",
                 "mobile": "Mobile broadband"}.get(kind, "Network password")
        self.setWindowTitle(title)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 12)
        head = {"wifi": "Enter the network security key for \"%s\"" % name,
                "vpn": "Sign in to \"%s\"" % name,
                "enterprise": "Sign in to the network \"%s\"" % name}.get(kind, "\"%s\" needs a password" % name)
        lay.addWidget(label(look.amp(head), "sectionTitle", plain=True))
        if req.get("retry"):
            lay.addWidget(label("The password was not accepted. Enter it again.", "fieldError"))
        form = QFormLayout()
        if req.get("username"):
            u = QLabel(look.amp(req["username"]))
            u.setTextFormat(Qt.TextFormat.PlainText)
            form.addRow("User name:", u)
        self.fields = {}
        for key, flags, text in req["keys"]:
            f = KeyField()
            f.edit.setAccessibleName(text)
            if key in (req.get("known") or {}):
                f.edit.setText(req["known"][key])
            f.returnPressed.connect(self._ok)
            form.addRow(text + ":", f)
            self.fields[key] = (f, flags)
        lay.addLayout(form)
        can_save = any(not fl & NOT_SAVED for _f, fl in self.fields.values())
        self.remember = QCheckBox("&Remember it (kept in your keyring)")
        self.remember.setChecked(can_save)
        self.remember.setEnabled(can_save)
        lay.addWidget(self.remember)
        if not can_save:
            lay.addWidget(label("This connection is set to ask every time.", "dim"))
        self.err = label("", "fieldError")
        lay.addWidget(self.err)
        row = QHBoxLayout()
        row.addStretch(1)
        self.ok = QPushButton("&Connect")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self._ok)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row.addWidget(self.ok)
        row.addWidget(cancel)
        lay.addLayout(row)
        self.setMinimumWidth(420)
        req["cancel"] = self._canceled_by_nm
        first = next(iter(self.fields.values()), None)
        if first:
            first[0].setFocus()

    def _ok(self):
        values = {k: f.text() for k, (f, _fl) in self.fields.items()}
        if not all(values.values()):
            self.err.setText("Enter the password to connect, or Cancel.")
            return
        self._send(values, self.remember.isChecked())
        self.accept()

    def _send(self, values, remember=True):
        if self._sent:
            return
        self._sent = True
        for f, _fl in self.fields.values():
            f.clear()
        self._done(values, remember)

    def reject(self):
        self._send(None)
        QDialog.reject(self)

    def closeEvent(self, ev):
        self._send(None)
        ev.accept()

    def _canceled_by_nm(self):
        self._sent = True                       # NetworkManager withdrew it: nothing to answer
        for f, _fl in self.fields.values():
            f.clear()
        QDialog.reject(self)


class AgentApp:
    def __init__(self, qa):
        self.qa = qa
        self.dialogs = []
        self.icon_sync = {}                     # the last appicon.sync() result
        self.agent = Agent(asker=self.ask)

    def ask(self, req, done):
        d = PasswordDialog(req, done)
        self.dialogs.append(d)
        d.finished.connect(lambda _r, d=d: (self.dialogs.remove(d) if d in self.dialogs else None, d.deleteLater()))
        d.show()
        qw.raise_window(d)
        return d

    def status(self):
        st = {"running": True, "pid": os.getpid(), "windows": len(self.dialogs)}
        st.update(self.agent.status())
        st.update(theme.status_fields("apps"))
        st["app_icon"] = self.icon_sync
        return st


def main():
    why = agent_refused()
    if why:
        sys.stderr.write("%s --agent: %s\n" % (APP, why))
        return 1
    lock = instance.lock(AGENT_APP)
    if lock is None:
        sys.stderr.write("%s --agent: already running (pid %s)\n" % (APP, instance.lock_pid(AGENT_APP)))
        return 0
    with qw.plain_platform_theme():
        qa = QApplication(sys.argv[:1])
    from nfua_common.qt import crash
    crash.install(qa, "nfua-network")
    qa.setApplicationName(AGENT_APP)
    qa.setDesktopFileName(APP)
    qa.setQuitOnLastWindowClosed(False)
    accesskeys.install(qa)

    def restyle(_c, m):
        look.use(m)
        qa.setStyleSheet(look.qss())
    stop_mode = qmode.follow(qa, restyle, which="apps")
    app = AgentApp(qa)

    def icon_synced(r):                       # the installed app icon follows the accent (appicon.follow)
        app.icon_sync = r
        if r.get("changed"):
            qa.setWindowIcon(appicon.icon())
    stop_icon = appicon.follow(icon_synced)

    def command(line, pid):
        if line == "STATUS":
            return json.dumps(app.status())
        if line == "QUIT":
            return "OK", quit_now
        return None

    def quit_now():
        app.agent.stop()
        leave.quit_loop(0)

    server = QtLineServer(sock_path(), command, parent=qa)
    server.listen()
    try:
        app.agent.start()
    except Exception as e:
        sys.stderr.write("%s --agent: %s\n" % (APP, e))
    rc = qa.exec()
    app.agent.stop()
    stop_mode()
    stop_icon()
    server.close()
    del lock
    return leave.leave(rc)
