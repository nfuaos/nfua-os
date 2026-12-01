"""Enable device / Disable device in the window: the confirmation (with a red line per risk on
this PC and a typed word for the worst cases), the call to the root helper in a worker thread
(polkit's password prompt shows meanwhile), the keep-or-revert countdown for keyboards and mice,
and the outcome. Every change is logged to ~/.local/share/nfua/devmgr/changes.log."""

import os
import threading
import time

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QCheckBox, QLineEdit, QMessageBox, QPushButton,
                             QStyle, QVBoxLayout)

import devctl
import look as looks

TYPED_WORD = "disable"


def data_dir():
    from nfua_common import paths
    return paths.data_dir("devmgr")


def log_change(what, result, detail=""):
    try:
        os.makedirs(data_dir(), exist_ok=True)
        with open(os.path.join(data_dir(), "changes.log"), "a") as f:
            f.write("%s\t%s\t%s%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), what, result,
                                        ("\t" + detail.replace("\n", " ")) if detail else ""))
    except OSError:
        pass


def _icon_label(look, which):
    lab = QLabel()
    st = lab.style()
    ic = st.standardIcon(which)
    lab.setPixmap(ic.pixmap(look.px(32), look.px(32)))
    lab.setAlignment(Qt.AlignmentFlag.AlignTop)
    return lab


class ConfirmDialog(QDialog):
    """The disable confirmation (devctl.DISABLE_WARNING) with this PC's risks."""

    def __init__(self, look, dev, a, parent=None):
        super().__init__(parent)
        self.setObjectName("confirm-disable")
        self.setWindowTitle(dev.name)
        self.a = a
        px = look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(12), px(12), px(12), px(10))
        lay.setSpacing(px(8))
        top = QHBoxLayout()
        top.setSpacing(px(12))
        top.addWidget(_icon_label(look, QStyle.StandardPixmap.SP_MessageBoxWarning))
        col = QVBoxLayout()
        col.setSpacing(px(8))
        self.text = QLabel(devctl.DISABLE_WARNING)
        self.text.setWordWrap(True)
        col.addWidget(self.text)
        self.red = []
        reds = [r for r in a["risks"] if r["red"]]
        plain = [r for r in a["risks"] if not r["red"]]
        if reds:
            head = QLabel("On this PC:")
            head.setObjectName("warn-head")
            col.addWidget(head)
            self.red.append(head)
        for r in reds:
            lab = QLabel("•  " + r["text"][0].upper() + r["text"][1:] + ("" if r["text"].endswith(".") else "."))
            lab.setObjectName("warn-red")
            lab.setWordWrap(True)
            col.addWidget(lab)
            self.red.append(lab)
        for r in plain:
            lab = QLabel("•  " + r["text"][0].upper() + r["text"][1:] + ("" if r["text"].endswith(".") else "."))
            lab.setWordWrap(True)
            col.addWidget(lab)
        if a["revert"]:
            lab = QLabel("A keyboard or mouse stops with it. You then have %d seconds to choose Keep with "
                         "what still works; with no answer the device is enabled again by itself."
                         % devctl.ds.REVERT_SECONDS)
            lab.setObjectName("warn-red")
            lab.setWordWrap(True)
            col.addWidget(lab)
            self.red.append(lab)
        self.unmount_net = None
        if a.get("net_mounts"):
            self.unmount_net = QCheckBox("Unmount the network shares first (%s)" % ", ".join(
                m["mp"].replace("&", "&&") for m in a["net_mounts"]))     # a share's name is no access key (X3)
            self.unmount_net.setObjectName("unmount-net")
            self.unmount_net.setChecked(True)
            col.addWidget(self.unmount_net)
        note = QLabel(devctl.PERSIST_NOTE + " Your password is asked next.")
        note.setWordWrap(True)
        col.addWidget(note)
        self.typed = None
        if a["typed"]:
            row = QHBoxLayout()
            row.addWidget(QLabel("Type  %s  to confirm:" % TYPED_WORD))
            self.typed = QLineEdit()
            self.typed.setObjectName("typed")
            self.typed.setMaximumWidth(px(120))
            self.typed.textChanged.connect(self._typed)
            row.addWidget(self.typed)
            row.addStretch(1)
            col.addLayout(row)
        top.addLayout(col, 1)
        lay.addLayout(top)
        bb = QHBoxLayout()
        bb.addStretch(1)
        self.yes = QPushButton("&Yes")
        self.no = QPushButton("&No")
        for b in (self.yes, self.no):
            b.setMinimumWidth(px(75))
            bb.addWidget(b)
        self.yes.clicked.connect(self.accept)
        self.no.clicked.connect(self.reject)
        self.no.setDefault(True)
        self.no.setFocus()
        lay.addLayout(bb)
        self.setFixedWidth(px(420))
        self.restyle()
        self._typed()

    def restyle(self):
        c = looks.C
        for lab in self.red:
            lab.setStyleSheet("color:%s;%s" % (c["warn_red"], "font-weight:bold;" if lab.objectName() == "warn-head"
                                                else ""))

    def _typed(self, *_):
        self.yes.setEnabled(self.typed is None or self.typed.text().strip().lower() == TYPED_WORD)


class KeepDialog(QDialog):
    """Keyboard / mouse: keep the change, or let the helper enable the device again."""

    def __init__(self, look, dev, seconds, parent=None):
        super().__init__(parent)
        self.setObjectName("keep-change")
        self.setWindowTitle("Device Manager")
        self.left = int(seconds)
        px = look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(12), px(12), px(12), px(10))
        top = QHBoxLayout()
        top.setSpacing(px(12))
        top.addWidget(_icon_label(look, QStyle.StandardPixmap.SP_MessageBoxQuestion))
        self.text = QLabel()
        self.text.setWordWrap(True)
        top.addWidget(self.text, 1)
        lay.addLayout(top)
        self.name = dev.name
        bb = QHBoxLayout()
        bb.addStretch(1)
        self.keep = QPushButton("&Keep change")
        self.revert = QPushButton("&Revert")
        for b in (self.keep, self.revert):
            b.setMinimumWidth(px(90))
            bb.addWidget(b)
        self.keep.clicked.connect(self.accept)
        self.revert.clicked.connect(self.reject)
        self.revert.setDefault(True)      # Enter, Esc and the countdown all mean Revert (audit E3)
        self.revert.setFocus()             # the focus starts there too, not on Keep change
        lay.addLayout(bb)
        self.setFixedWidth(px(400))
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        self._show()

    def _show(self):
        self.text.setText("%s is disabled.\n\nDo you want to keep this change? If you do nothing, the device is "
                          "enabled again in %d seconds." % (self.name, self.left))

    def _tick(self):
        self.left -= 1
        if self.left <= 0:
            self.timer.stop()
            self.done(2)                    # the helper enables it by itself
            return
        self._show()


class _Relay(QObject):
    done = pyqtSignal(object)


class Changer(QObject):
    """One per window. result(kind, text): kind "ok" or the helper's error kind."""

    result = pyqtSignal(str, str)

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.client = devctl.Client()
        self.working = None
        self.history = []                   # [(title, kind, text)]
        self.confirm = None
        self.keepdlg = None
        self.workers = []
        self._relay = _Relay()
        self._relay.done.connect(self._done)
        self.unsub = None
        self.installed = None
        if devctl.gate() is None:
            self.installed = self.client.installed()
            try:
                self.unsub = self.client.subscribe(lambda what: self.win.rescan(force=True))
            except Exception:
                self.unsub = None

    # ---- what the buttons say
    def info(self, dev):
        """(enabled, label word 'Disable'|'Enable', tooltip, assessment)."""
        if dev is None or not dev.devpath or not str(dev.devpath).startswith("/devices/"):
            return False, "Disable", "This entry is not a device Linux can switch off.", None
        a = devctl.assess(dev.devpath)
        word = "Enable" if a["disabled"] else "Disable"
        if not a["can"]:
            return False, word, a["blocked"], a
        g = devctl.gate()
        if g:
            return False, word, g, a
        if self.installed is False:
            return False, word, devctl.NOT_INSTALLED, a
        if self.working:
            return False, word, "Waiting for: %s" % self.working, a
        tip = "Enable the device." if a["disabled"] else "Disable the device."
        if a["risks"] and not a["disabled"]:
            tip += " Warning: " + "; ".join(r["text"] for r in a["risks"]) + "."
        return True, word, tip, a

    # ---- the flow
    def request(self, dev, parent=None):
        ok, word, tip, a = self.info(dev)
        if not ok:
            self._tell("refused", "%s device" % word, tip)
            return False
        parent = parent or self.win
        if word == "Enable":
            self._send(dev, True, a)
            return True
        self.confirm = ConfirmDialog(self.win.look, dev, a, parent)
        self._last_confirm_net = False
        cf = self.confirm
        self.confirm.finished.connect(lambda r, d=dev, aa=a, c=cf: (
            setattr(self, "_last_confirm_net", bool(c.unmount_net and c.unmount_net.isChecked())),
            self._confirmed(r, d, aa)))
        self.confirm.open()
        return True

    def _confirmed(self, r, dev, a):
        self.confirm = None
        if r == QDialog.DialogCode.Accepted:
            a = dict(a, unmount_network=bool(self._last_confirm_net))
            self._send(dev, False, a)
        else:
            log_change("Disable %s (%s)" % (dev.name, dev.devpath), "cancelled")

    def _send(self, dev, on, a):
        title = "%s %s" % ("Enable" if on else "Disable", dev.name)
        self.working = title
        self.win.update_actions()
        self.win.statusBar().showMessage("%s: waiting for permission..." % title)
        relay = self._relay
        client = self.client
        revert = devctl.ds.REVERT_SECONDS if (a["revert"] and not on) else 0

        def work():
            try:
                tok = client.set_enabled(dev.devpath, on, name=dev.name, revert_after=revert,
                                         unmount_network=bool(a.get("unmount_network")))
                relay.done.emit((dev, on, title, "ok", tok or "", revert))
            except devctl.ServiceError as e:
                relay.done.emit((dev, on, title, e.kind, e.words(), 0))
            except Exception as e:                  # a change must always end
                relay.done.emit((dev, on, title, "Failed", "%s: %s" % (type(e).__name__, e), 0))
        th = threading.Thread(target=work, name="change", daemon=True)
        self.workers = [w for w in self.workers if w.is_alive()] + [th]
        th.start()

    def _done(self, r):
        dev, on, title, kind, text, revert = r
        self.working = None
        self.win.statusBar().clearMessage()
        log_change("%s (%s)" % (title, dev.devpath), kind, "" if kind == "ok" else text)
        self.win.rescan(force=True)
        if kind == "ok" and text and revert:
            self.keepdlg = KeepDialog(self.win.look, dev, revert, self.win)
            self.keepdlg.finished.connect(lambda res, tok=text, d=dev: self._kept(res, tok, d))
            self.keepdlg.open()
            self.history.append((title, "pending", text))
            return
        self._tell(kind, title, "" if kind == "ok" else text)

    def _kept(self, res, token, dev):
        self.keepdlg = None
        client, relay = self.client, self._relay
        if res == 2:                           # countdown over: the helper enables it by itself
            self._tell("reverted", "Disable %s" % dev.name, "No answer: the device was enabled again.")
            self.win.rescan(force=True)
            return

        def work():
            try:
                (client.keep if res == QDialog.DialogCode.Accepted else client.revert)(token)
                relay.done.emit((dev, res != QDialog.DialogCode.Accepted,
                                 ("Keep disabled %s" if res == QDialog.DialogCode.Accepted else "Revert %s") % dev.name,
                                 "ok", "", 0))
            except devctl.ServiceError as e:
                relay.done.emit((dev, False, "Keep %s" % dev.name, e.kind, e.words(), 0))
        threading.Thread(target=work, name="keep", daemon=True).start()

    def _tell(self, kind, title, text):
        self.history.append((title, kind, text))
        self.result.emit(kind, text)
        if kind == "ok":
            return
        if os.environ.get("NFUA_DEVMGR_NO_MESSAGES"):
            return
        box = QMessageBox(QMessageBox.Icon.Information if kind in ("reverted", "Dismissed") else
                          QMessageBox.Icon.Warning, title, text or title, QMessageBox.StandardButton.Ok, self.win)
        box.setObjectName("change-result")
        box.open()
        self.box = box

    def stop(self):
        if self.unsub:
            self.unsub()
            self.unsub = None
