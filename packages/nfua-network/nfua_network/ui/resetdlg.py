"""Network reset: every saved connection deleted, fresh automatic ones made, radios on, proxy off. A typed
confirmation, a backup of every profile, a rollback point and the 60 s countdown; later a restore from the copy."""
from PyQt6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

from nfua_common import fmt

from .. import actions, appicon
from . import dialogs, look
from .widgets import label, link


class ResetDialog(QDialog):
    def __init__(self, shell, parent=None):
        QDialog.__init__(self, parent)
        self.shell, self.ctl = shell, shell.ctl
        self.setWindowTitle("Network reset")
        self.setWindowIcon(appicon.icon())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 12)
        lay.addWidget(label("Network reset", "pageTitle"))
        box = QFrame()
        box.setObjectName("redBox")
        bl = QHBoxLayout(box)
        ic = QLabel()
        ic.setPixmap(look.pixmap("network.warning", 32, "red"))
        bl.addWidget(ic)
        col = QVBoxLayout()
        head = label("This starts the network settings from scratch", "redHead")
        col.addWidget(head)
        self.items = label("", None)
        col.addWidget(self.items)
        self.pw = label("", "redHead")
        self.pw.setObjectName("pwNote")
        col.addWidget(self.pw)
        col.addWidget(label("The connection drops for a moment. Every connection is saved first, without its "
                            "password. For 60 seconds you can keep the result or go back: then everything comes back "
                            "as it was, passwords included (held in memory for that minute only, never written to "
                            "disk). Later the saved copy can be restored from here, without passwords.", "dim"))
        bl.addLayout(col, 1)
        lay.addWidget(box)
        lay.addWidget(label("Type %s to confirm:" % actions.RESET_WORD, None))
        self.word = QLineEdit()
        self.word.setAccessibleName("Confirmation word")
        self.word.textChanged.connect(self._enable)
        lay.addWidget(self.word)
        self.note = label(self.ctl.gate or "", "dim")
        self.note.setVisible(bool(self.ctl.gate))
        lay.addWidget(self.note)
        row = QHBoxLayout()
        self.restore = link("Restore settings saved before a reset…")
        self.restore.clicked.connect(self._restore)
        row.addWidget(self.restore)
        row.addStretch(1)
        self.go = QPushButton("&Reset now")
        self.go.clicked.connect(self._go)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        cancel.setDefault(True)
        row.addWidget(self.go)
        row.addWidget(cancel)
        lay.addLayout(row)
        self.ctl.changed.connect(self.refresh)
        self.refresh()
        self.setMinimumWidth(480)

    def refresh(self):
        pl = actions.reset_plan(self.ctl.snap)
        names = ", ".join(p["id"] for p in pl["delete"][:8]) + (" …" if len(pl["delete"]) > 8 else "")
        self.items.setText(look.amp("\n".join("• " + s for s in pl["steps"]) + ("\n\nDeleted: " + names if names else "")))
        self.pw.setText(actions.passwords_text(pl["passwords"]))
        self.restore.setVisible(bool(actions.reset_backups()) and self.ctl.gate is None)
        self._enable()

    def _enable(self):
        self.go.setEnabled(self.ctl.gate is None and self.ctl.snap["running"]
                           and self.word.text().strip() == actions.RESET_WORD)

    def _go(self):
        if self.word.text().strip() != actions.RESET_WORD:
            return
        self.go.setEnabled(False)
        self.word.clear()
        self.ctl.apply_change(self, "Network reset", actions.network_reset, self.ctl.client, self.ctl.snap,
                              self.ctl.reset_seconds, done=lambda ok: self.accept() if ok else self._enable())

    def _restore(self):
        b = actions.reset_backups()
        if not b:
            return
        folder, when = b[0]
        names = actions.backup_passwords(folder)
        pw = ("Passwords will be asked again for: %s (the copy holds no passwords)." % ", ".join(names) if names else
              "No connection of that copy needs a password." if names == [] else
              "Connections that need a password (Wi-Fi, VPN) come back without it: it will be asked again.")
        dialogs.confirm(self, "yellow", "Restore the connections saved on %s?" % fmt.datetime(when),
                        "Every connection of that copy that is not there now is added back, and the Wi-Fi, "
                        "adapter and proxy settings of that moment come back. Connections made since stay. " + pw,
                        "Restore", then=lambda ok: ok and self.ctl.run(
                            actions.restore_reset_backup, self.ctl.client, folder,
                            done=lambda r, e: dialogs.error(self, "Restore", e) if e else
                            dialogs.info(self, "Network reset", "%d connection%s added back." % (r, "" if r == 1 else "s"))))
