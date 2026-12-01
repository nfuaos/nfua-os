"""Shared dialogs: the red / yellow warning, the keep-or-revert countdown, error and info boxes."""
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout)

from . import look

ERROR_WORDS = {
    "Denied": "You did not give the permission (or this account may not change network settings).",
    "NotRunning": "NetworkManager is not running, so nothing can be changed.",
    "Refused": "",
    "Invalid": "NetworkManager did not accept the settings.",
    "Timeout": "NetworkManager did not answer in time.",
}


def _box(parent, title, text, detail=""):
    d = QDialog(parent)
    d.setWindowTitle(title)
    d.setObjectName("messageBox")
    lay = QVBoxLayout(d)
    lay.setContentsMargins(18, 16, 18, 12)
    lab = QLabel(look.amp(text))
    lab.setWordWrap(True)
    lab.setMinimumWidth(360)
    lay.addWidget(lab)
    if detail:
        dl = QLabel(detail)
        dl.setObjectName("dim")
        dl.setWordWrap(True)
        dl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(dl)
    bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
    bb.accepted.connect(d.accept)
    lay.addWidget(bb)
    return d


def error(parent, what, err):
    kind = getattr(err, "kind", "Failed")
    msg = getattr(err, "message", str(err))
    head = ERROR_WORDS.get(kind) or msg
    d = _box(parent, what, head, "" if head == msg else msg)
    d.setProperty("nfuaKind", kind)
    d.open()
    return d


def info(parent, title, text):
    d = _box(parent, title, text)
    d.open()
    return d


class Warning(QDialog):
    """Red (cuts the connection) or yellow (names / tuning) warning; No is the default button."""

    def __init__(self, parent, tier, title, text, yes="Continue", details=None):
        QDialog.__init__(self, parent)
        self.setWindowTitle(title)
        self.tier = tier
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        box = QFrame()
        box.setObjectName("redBox" if tier == "red" else "yellowBox")
        bl = QHBoxLayout(box)
        bl.setContentsMargins(10, 10, 10, 10)
        ic = QLabel()
        ic.setPixmap(look.pixmap("network.warning", 32, "red" if tier == "red" else "yellow"))
        ic.setAlignment(Qt.AlignmentFlag.AlignTop)
        bl.addWidget(ic)
        col = QVBoxLayout()
        head = QLabel(look.amp(title))
        head.setObjectName("redHead" if tier == "red" else "yellowHead")
        head.setTextFormat(Qt.TextFormat.PlainText)
        head.setWordWrap(True)
        col.addWidget(head)
        body = QLabel(look.amp(text))
        body.setTextFormat(Qt.TextFormat.PlainText)
        body.setWordWrap(True)
        body.setMinimumWidth(380)
        col.addWidget(body)
        if details:
            dl = QLabel(look.amp(details))
            dl.setObjectName("dim")
            dl.setTextFormat(Qt.TextFormat.PlainText)
            dl.setWordWrap(True)
            dl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            col.addWidget(dl)
        bl.addLayout(col, 1)
        lay.addWidget(box)
        row = QHBoxLayout()
        row.addStretch(1)
        self.yes = QPushButton(yes)
        self.no = QPushButton("Cancel")
        self.yes.clicked.connect(self.accept)
        self.no.clicked.connect(self.reject)
        row.addWidget(self.yes)
        row.addWidget(self.no)
        lay.addLayout(row)
        self.no.setDefault(True)
        self.no.setAutoDefault(True)
        self.no.setFocus()


def confirm(parent, tier, title, text, yes="Continue", details=None, then=None):
    """Ask only when tier is red or yellow; then(True/False). Returns the dialog (or None when not asked)."""
    if tier not in ("red", "yellow"):
        if then:
            then(True)
        return None
    w = Warning(parent, tier, title, text, yes, details)
    if then:
        w.finished.connect(lambda r: then(r == QDialog.DialogCode.Accepted))
    w.open()
    return w


class KeepDialog(QDialog):
    """Keep these network settings? A countdown; Revert is the default, Esc / close / time out = Revert."""
    answered = pyqtSignal(bool)

    def __init__(self, parent, pending, seconds=30):
        QDialog.__init__(self, parent)
        self.setWindowTitle("Keep these network settings?")
        self.pending, self.left = pending, int(seconds)
        self._done = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 12)
        what = pending.before.id if pending.before is not None else "the connection"
        t = QLabel("Keep these network settings?")
        t.setObjectName("sectionTitle")
        lay.addWidget(t)
        from .. import actions as _a
        if isinstance(pending, _a.ResetPending):
            self.setWindowTitle("Keep the reset network settings?")
            body = QLabel("The network settings were reset. If this computer can reach the network, choose Keep changes. "
                          "Without an answer every saved connection comes back as it was.")
        else:
            body = QLabel(look.amp("The new settings of \"%s\" are in use. If this computer can still reach the network, "
                          "choose Keep changes. Without an answer the previous settings come back." % what))
        body.setTextFormat(Qt.TextFormat.PlainText)
        body.setWordWrap(True)
        body.setMinimumWidth(380)
        lay.addWidget(body)
        self.count = QLabel()
        self.count.setObjectName("countdown")
        lay.addWidget(self.count)
        hard = (getattr(pending, "rfkill", None) or {}).get("hard") if isinstance(pending, _a.ResetPending) else None
        if hard:
            hw = QLabel("A hardware switch keeps %s off: the reset cannot turn it on. Use the switch or key on the "
                        "computer." % ", ".join(_a.radio_label(r) for r in hard))
            hw.setObjectName("dim")
            hw.setWordWrap(True)
            lay.addWidget(hw)
        if not pending.checkpoint:
            note = QLabel("Without a NetworkManager rollback point (%s) the previous settings are put back by this "
                          "window: if it is closed by force, the new settings stay." % (pending.note or "none was made"))
            note.setObjectName("dim")
            note.setWordWrap(True)
            lay.addWidget(note)
        row = QHBoxLayout()
        row.addStretch(1)
        self.keep = QPushButton("&Keep changes")
        self.revert = QPushButton("&Revert")
        self.keep.clicked.connect(lambda: self._answer(True))
        self.revert.clicked.connect(lambda: self._answer(False))
        row.addWidget(self.keep)
        row.addWidget(self.revert)
        lay.addLayout(row)
        self.revert.setDefault(True)
        self.revert.setAutoDefault(True)
        self.keep.setAutoDefault(False)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)
        self._show_left()
        self.timer.start()

    def _show_left(self):
        self.count.setText("Reverting in %d second%s" % (self.left, "" if self.left == 1 else "s"))

    def _tick(self):
        self.left -= 1
        if self.left <= 0:
            self._answer(False)
            return
        self._show_left()

    def _answer(self, keep):
        if self._done:
            return
        self._done = True
        self.timer.stop()
        self.answered.emit(bool(keep))
        QDialog.done(self, QDialog.DialogCode.Accepted if keep else QDialog.DialogCode.Rejected)

    def reject(self):
        self._answer(False)

    def closeEvent(self, ev):
        self._answer(False)
        ev.accept()
