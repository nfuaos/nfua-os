"""Accounts > Your info and Accounts > Family & other users, from nfua-accounts (accounts.py).

Everything shown comes from `nfua-accounts --list --json`; every change starts one of its dialogs
(`--dialog picture | add | type NAME | remove NAME`), which carry the warnings, polkit and the log, and
grey their shield buttons in an automation session. When a dialog ends the page reads the list again.
"""
from PyQt6.QtCore import QProcess, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPixmap
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

import accounts
import look
import store


def round_picture(path, px, dpr):
    """The account picture as a circle, or a grey circle with the person glyph."""
    out = QPixmap(int(px * dpr), int(px * dpr))
    out.setDevicePixelRatio(dpr)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    clip = QPainterPath()
    clip.addEllipse(QRectF(0, 0, px, px))
    p.setClipPath(clip)
    src = QPixmap(path) if path else QPixmap()
    if not src.isNull():
        p.drawPixmap(QRectF(0, 0, px, px), src, QRectF(src.rect()))
    else:
        p.fillRect(QRectF(0, 0, px, px), QColor(look.K["s_control"]))
        import controls
        g = controls.glyph_pixmap(0xE77B, int(px * 0.45), look.K["s_text"], dpr, (px, px))
        if g is not None:
            p.drawPixmap(QRectF(0, 0, px, px), g, QRectF(g.rect()))
    p.end()
    return out


class AccountsBase(QWidget):
    refreshed = pyqtSignal()          # after the list was read and drawn again (tests)

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(6)
        self.body = None
        self.message = QLabel("")
        self.message.setObjectName("ok")
        self.message.setWordWrap(True)
        self.procs = []
        self.reload()

    def _label(self, text, name=None, style=None):
        lab = QLabel(text)
        if name:
            lab.setObjectName(name)
        if style:
            look.styled(lab, style)
        lab.setWordWrap(True)
        return lab

    def _button(self, text, action, name=None):
        b = QPushButton(text)
        if name:
            b.setObjectName(name)
        b.clicked.connect(action)
        return b

    def reload(self):
        try:
            self.data = accounts.listing()
            err = None
        except store.Missing as e:
            self.data, err = None, str(e)
        if self.body is not None:
            self.body.setParent(None)
            self.body.deleteLater()
        self.body = QWidget()
        self.blay = QVBoxLayout(self.body)
        self.blay.setContentsMargins(0, 0, 0, 0)
        self.blay.setSpacing(6)
        if err:
            self.blay.addWidget(self._label(err, "err"))
        else:
            self.draw(self.data)
        self.blay.addWidget(self.message)
        self.lay.addWidget(self.body)
        self.refreshed.emit()

    def run(self, *args):
        """Start a nfua-accounts dialog (the user's click); read the list again when it ends."""
        cmd = accounts.dialog_cmd(*args)
        if not cmd:
            self.message.setText("User Accounts is not installed")
            return None
        p = QProcess(self)
        self.procs.append(p)
        p.finished.connect(lambda code, _s, p=p: self._ended(p, code, args))
        p.start(cmd[0], cmd[1:])
        return p

    def _ended(self, p, code, args):
        if p in self.procs:
            self.procs.remove(p)
        self.reload()
        self.message.setText("Changed." if code == 0 else "")

    def open_window(self, *args):
        exe = accounts.tool()
        if exe and store.spawn([exe] + list(args)):
            return
        self.message.setText("User Accounts could not be started")


class YourInfoWidget(AccountsBase):
    def draw(self, data):
        u = accounts.me(data)
        if not u:
            self.blay.addWidget(self._label("This account is not in the list of nfua-accounts.", "err"))
            return
        row = QHBoxLayout()
        pic = QLabel()
        pic.setObjectName("yourpicture")
        pic.setPixmap(round_picture(u.get("picture"), 96, self.devicePixelRatioF() or 1.0))
        row.addWidget(pic)
        row.addSpacing(16)
        col = QVBoxLayout()
        col.addWidget(self._label(u.get("display") or u["name"], None, "font-size:28px; font-weight:300;"))
        col.addWidget(self._label("Local account", "dim"))
        col.addWidget(self._label(accounts.type_name(u), "dim"))
        row.addLayout(col)
        row.addStretch(1)
        self.blay.addLayout(row)
        self.blay.addSpacing(10)
        self.blay.addWidget(self._label("Create your picture", "header"))
        self.picture_btn = self._button("Browse for one", lambda: self.run("picture"), "browse")
        self.blay.addWidget(self.picture_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.blay.addSpacing(10)
        link = self._button("Manage my accounts", lambda: self.open_window(), "link")
        link.setCursor(Qt.CursorShape.PointingHandCursor)
        self.blay.addWidget(link, 0, Qt.AlignmentFlag.AlignLeft)
        if data.get("read_only"):
            self.blay.addWidget(self._label(data.get("read_only_reason") or "", "dim"))


class OtherUsersWidget(AccountsBase):
    def draw(self, data):
        self.blay.addWidget(self._label("Other users", "header"))
        self.add_btn = self._button("Add someone else to this PC", lambda: self.run("add"), "adduser")
        self.blay.addWidget(self.add_btn, 0, Qt.AlignmentFlag.AlignLeft)
        people = accounts.others(data)
        if not people:
            self.blay.addWidget(self._label("No one else has an account on this PC.", "dim"))
        dpr = self.devicePixelRatioF() or 1.0
        self.rows = {}
        for u in people:
            row = QHBoxLayout()
            pic = QLabel()
            pic.setPixmap(round_picture(u.get("picture"), 40, dpr))
            row.addWidget(pic)
            row.addSpacing(10)
            col = QVBoxLayout()
            col.addWidget(self._label(u.get("display") or u["name"]))
            col.addWidget(self._label("%s   ·   %s%s" % (accounts.type_name(u), u.get("password", ""),
                                                          "   ·   locked" if u.get("locked") else ""), "dim"))
            row.addLayout(col, 1)
            t = self._button("Change account type", lambda _c=False, n=u["name"]: self.run("type", n), "type-" + u["name"])
            r = self._button("Remove", lambda _c=False, n=u["name"]: self.run("remove", n), "remove-" + u["name"])
            row.addWidget(t)
            row.addWidget(r)
            self.rows[u["name"]] = (t, r)
            self.blay.addLayout(row)
        self.blay.addSpacing(10)
        link = self._button("More user settings (User Accounts)", lambda: self.open_window("--page", "manage"), "link")
        link.setCursor(Qt.CursorShape.PointingHandCursor)
        self.blay.addWidget(link, 0, Qt.AlignmentFlag.AlignLeft)
