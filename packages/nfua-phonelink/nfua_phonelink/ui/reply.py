"""The reply box behind a notification's Reply button: the message it answers, a text field,
Send (Ctrl+Enter) and Cancel. Sends through the daemon's Reply(); closes when the phone has it."""
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout

from .. import DISPLAY_NAME, safety
from ..texts import _
from .client import Client

MAX = 4096


class ReplyBox(QDialog):
    def __init__(self, lk, device, reply_id, app="", title="", text="", client=None):
        super().__init__()
        self.lk = lk
        self.device, self.reply_id = device, reply_id
        self.c = client or Client()
        self.sent = False
        self.sending = False
        self.setWindowTitle(_("Reply") + " — " + DISPLAY_NAME)
        self.setObjectName("nfua-phonelink-reply")
        v = QVBoxLayout(self)
        v.setContentsMargins(lk.px(16), lk.px(14), lk.px(16), lk.px(14))
        v.setSpacing(lk.px(8))
        head = QLabel(title or app or _("Message"))
        head.setObjectName("h2")
        v.addWidget(head)
        if app:
            sub = QLabel(app)
            sub.setObjectName("dim")
            v.addWidget(sub)
        msg = QLabel(text[:2000])
        msg.setWordWrap(True)
        msg.setTextFormat(Qt.TextFormat.PlainText)
        msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(msg)
        self.edit = QPlainTextEdit()
        self.edit.setPlaceholderText(_("Your reply"))
        self.edit.setMinimumHeight(lk.px(80))
        self.edit.textChanged.connect(self.update_buttons)
        v.addWidget(self.edit, 1)
        self.note = QLabel("")
        self.note.setObjectName("warn")
        self.note.setWordWrap(True)
        self.note.hide()
        v.addWidget(self.note)
        row = QHBoxLayout()
        row.addStretch(1)
        self.send_btn = QPushButton(_("&Send"))
        self.send_btn.setDefault(True)
        self.send_btn.clicked.connect(self.send)
        cancel = QPushButton(_("Cancel"))
        cancel.clicked.connect(self.reject)
        row.addWidget(self.send_btn)
        row.addWidget(cancel)
        v.addLayout(row)
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.send)
        QShortcut(QKeySequence("Ctrl+Enter"), self, activated=self.send)
        why = safety.gate()
        if why:
            self.note.setText(why)
            self.note.show()
        self.update_buttons()
        self.resize(lk.px(420), lk.px(300))

    def update_buttons(self):
        t = self.edit.toPlainText()
        self.send_btn.setEnabled(bool(t.strip()) and len(t) <= MAX and not self.sending and safety.gate() is None)

    def send(self):
        if not self.send_btn.isEnabled():
            return
        self.sending = True
        self.update_buttons()
        self.c.call("Reply", [self.device, self.reply_id, self.edit.toPlainText()], "(sss)",
                    on_ok=self._sent, on_err=self._failed)

    def _sent(self, _res):
        self.sent = True
        self.accept()

    def _failed(self, name, msg):
        self.sending = False
        self.note.setText(_("Not sent: %s") % msg if name != "NotReachable" else
                          _("Not sent: the phone is not connected."))
        self.note.show()
        self.update_buttons()

    def done(self, r):
        self.c.close()
        super().done(r)


def open_box(lk, device, reply_id, app="", title="", text="", client=None):
    """The reply box, back at its last place and size (nfua_common.qt.winstate.remember:
    ~/.config/nfua/phonelink/windows.json, key "reply"; the first time centred on the screen under
    the pointer)."""
    from nfua_common.qt import winstate as qws
    from .. import APP
    box = ReplyBox(lk, device, reply_id, app, title, text, client=client)
    box.saver = qws.remember(box, "nfua/" + APP, "reply", default=(box.width(), box.height()))
    return box
