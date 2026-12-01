"""Message boxes of the Fonts folder: a plain message, the "Font Already
Installed" question, the install progress, and starting other programs."""

import json
import os
import subprocess

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton,
                             QVBoxLayout, QWidget)

APP = "nfua-fontmgr"
OPEN = []          # dialogs open now (status / tests)


class Box(QDialog):
    """Text on the dialog body, buttons in the strip below. `buttons`: [(key, text)], the first
    is the default. exec() result: the key of the button pressed (None on Escape / close)."""

    def __init__(self, parent, look, title, text, buttons=(("ok", "OK"),), detail=None, check=None,
                 width=420):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setObjectName("box")
        self.answer = None
        px = look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(px(12), px(12), px(12), px(14))
        bl.setSpacing(px(8))
        self.label = QLabel(text)
        self.label.setWordWrap(True)
        self.label.setObjectName("boxText")
        self.label.setMinimumWidth(px(width) - px(24))
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        bl.addWidget(self.label)
        if detail:
            d = QLabel(detail)
            d.setObjectName("dim")
            d.setWordWrap(True)
            bl.addWidget(d)
        self.check = None
        if check:
            self.check = QCheckBox(check)
            bl.addWidget(self.check)
        lay.addWidget(body)
        strip = QWidget()
        strip.setObjectName("strip")
        sl = QHBoxLayout(strip)
        sl.setContentsMargins(px(12), px(10), px(12), px(10))
        sl.setSpacing(px(8))
        sl.addStretch(1)
        self.buttons = {}
        for i, (key, label) in enumerate(buttons):
            b = QPushButton(label)
            b.setMinimumWidth(px(75))
            b.clicked.connect(lambda _c=False, k=key: self._press(k))
            if i == 0:
                b.setDefault(True)
                b.setAutoDefault(True)
            self.buttons[key] = b
            sl.addWidget(b)
        lay.addWidget(strip)

    def _press(self, key):
        self.answer = key
        self.accept()

    def ask(self):
        OPEN.append(self)
        try:
            self.exec()
        finally:
            OPEN.remove(self)
        return self.answer


def message(parent, look, title, text, detail=None):
    return Box(parent, look, title, text, detail=detail).ask()


def ask_conflict(parent, look, plan, packages):
    """One "Font Already Installed" question. Returns (answer, for_all): answer in
    "replace" / "install" / "skip" / "cancel"."""
    if plan.conflict == "user":
        text = ("The font “%s” is already installed. Do you want to replace it?" % plan.name)
        buttons = (("replace", "&Yes"), ("skip", "&No"), ("cancel", "Cancel"))
        detail = "Your copy in your own font folder is moved to the Recycle Bin."
    else:
        pk = sorted({packages.get(f.file) for f in plan.existing if packages.get(f.file)})
        where = ("a system font from the package “%s”" % ", ".join(pk)) if pk else "a system font"
        text = ("The font “%s” is already installed as %s. Do you want to install your own "
                "copy as well?" % (plan.name, where))
        buttons = (("install", "&Yes"), ("skip", "&No"), ("cancel", "Cancel"))
        detail = "System fonts are not replaced; programs may use either copy."
    b = Box(parent, look, "Font Already Installed", text, buttons, detail=detail,
            check="&Do this for all current items")
    a = b.ask()
    return (a or "cancel"), bool(b.check and b.check.isChecked())


class Progress(QDialog):
    """"Installing Font" with the current name and a bar (a small progress box)."""

    def __init__(self, parent, look, title="Installing Font"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setObjectName("progress")
        px = look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(12), px(12), px(12), px(12))
        lay.setSpacing(px(8))
        self.label = QLabel("")
        self.label.setMinimumWidth(px(320))
        lay.addWidget(self.label)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 0)
        lay.addWidget(self.bar)
        self.setModal(True)

    def set(self, text, done=None, total=None):
        self.label.setText(text)
        if total:
            self.bar.setRange(0, total)
            self.bar.setValue(done or 0)


def launch(argv):
    """Start another shell app detached with the session's environment. argv[0] is the app's NEW
    command name; `nfua_common.apps` finds the installed command (new name, else the old one).
    Tests set NFUA_FONTMGR_LAUNCH_LOG: the call is written there (one JSON line) and nothing starts."""
    logp = os.environ.get("NFUA_FONTMGR_LAUNCH_LOG")
    if logp:
        with open(logp, "a") as f:
            f.write(json.dumps(argv) + "\n")
        return True
    from nfua_common import apps
    real = (list(argv) if os.path.isabs(argv[0]) and os.access(argv[0], os.X_OK)
            else apps.run_args(argv[0], *argv[1:]))
    if real is None:
        return False
    try:
        from nfua_common import restart
        restart.launch(real)
        return True
    except Exception:
        try:
            subprocess.Popen(real, start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except OSError:
            return False


def run_cmd(argv, timeout=5):
    """Run a command of another app (argv[0] = its NEW command name): (exit code, stdout, stderr),
    or None when the command is not installed / could not run. Tests (NFUA_FONTMGR_LAUNCH_LOG set)
    run only the stand-in named by NFUA_FONTMGR_STANDIN_<NAME>, never the real command."""
    if os.environ.get("NFUA_FONTMGR_LAUNCH_LOG"):
        key = "".join(c if c.isalnum() else "_" for c in os.path.basename(argv[0])).upper()
        stand = os.environ.get("NFUA_FONTMGR_STANDIN_%s" % key)
        if stand is None:
            return None
        argv = [stand] + argv[1:]
    else:
        from nfua_common import apps
        argv = apps.run_args(argv[0], *argv[1:])
        if argv is None:
            return None
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.returncode, r.stdout, r.stderr


def run_text(argv, timeout=5):
    """Run a read-only command of another app and give its output (None when missing / failed)."""
    r = run_cmd(argv, timeout)
    return r[1] if r and r[0] == 0 else None
