"""Small parts and the dialogs every window shares: labels, the button strip, the shield button,
messages, and the warning before a change (plain confirm, red warning, red warning with the
account name typed). Dialogs only collect; the change itself goes through ctrl.Controller."""

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget)

import icons


class Strip(QWidget):
    """The grey button strip at the bottom of a dialog."""

    def __init__(self, look, buttons, left=None):
        super().__init__()
        self.setObjectName("strip")
        lay = QHBoxLayout(self)
        px = look.px
        lay.setContentsMargins(px(10), px(10), px(10), px(10))
        lay.setSpacing(px(8))
        if left is not None:
            lay.addWidget(left)
        lay.addStretch(1)
        self.buttons = {}
        for key, text in buttons:
            b = QPushButton(text)
            b.setObjectName("btn_" + key)
            lay.addWidget(b)
            self.buttons[key] = b


def label(text, name=None, wrap=False, select=False, rich=False):
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    lab.setTextFormat(Qt.TextFormat.RichText if rich else Qt.TextFormat.PlainText)
    if select:
        lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lab


def hline():
    f = QFrame()
    f.setObjectName("rule")
    f.setFixedHeight(1)
    return f


def shield_button(look, text, name, shield=True):
    b = QPushButton(text)
    b.setObjectName(name)
    if shield:
        b.setIcon(icons.icon("shield_uac", look.px(16)))
        b.setIconSize(QSize(look.px(16), look.px(16)))
    return b


def gate_tip(widget, reason):
    """Grey a control with the reason as its tooltip."""
    widget.setEnabled(reason is None)
    widget.setToolTip(reason or "")


def avatar_button(px, path, tip, name, on_pick):
    """Square thumbnail button for an account picture choice."""
    from PyQt6.QtGui import QIcon
    b = QPushButton()
    b.setObjectName(name)
    b.setFixedSize(px(56), px(56))
    b.setIcon(QIcon(icons.account_picture(path, px(48))))
    b.setIconSize(QSize(px(48), px(48)))
    b.setToolTip(tip)
    b.setProperty("avatar_path", path)
    b.clicked.connect(lambda _c=False, p=path: on_pick(p))
    return b


def avatar_gallery_grid(px, gallery, on_pick, cols=4):
    """Grid of shipped NFUA OS gallery avatar buttons; returns (QWidget, [QPushButton])."""
    from PyQt6.QtWidgets import QGridLayout
    box = QWidget()
    box.setObjectName("avatarGallery")
    grid = QGridLayout(box)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setSpacing(px(8))
    buttons = []
    for i, (path, tip) in enumerate(gallery):
        slug = tip.lower().replace(" ", "_")
        b = avatar_button(px, path, tip, "galleryAvatar_%s" % slug, on_pick)
        grid.addWidget(b, i // cols, i % cols)
        buttons.append(b)
    grid.setColumnStretch(cols, 1)
    return box, buttons


def password_field(look, name):
    e = QLineEdit()
    e.setObjectName(name)
    e.setEchoMode(QLineEdit.EchoMode.Password)
    e.setFixedWidth(look.px(260))
    e.setMaxLength(256)
    return e


def wipe(*fields):
    """Clear password fields at once (the backend overwrites its own copy)."""
    for f in fields:
        if f is not None:
            f.setText("")
            f.clear()


class Message(QDialog):
    """A message box: icon, text, buttons (key, text); `answer` is the key pressed."""
    answered = pyqtSignal(str)

    def __init__(self, look, parent, title, text, buttons=(("ok", "OK"),), icon="info", name="message", default=None,
                 detail=None):
        super().__init__(parent)
        self.setObjectName(name)
        self.setWindowTitle(title)
        self.answer = None
        px = look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        body = QWidget()
        body.setObjectName("page")
        bl = QHBoxLayout(body)
        bl.setContentsMargins(px(14), px(14), px(14), px(14))
        bl.setSpacing(px(12))
        ic = QLabel()
        ic.setPixmap(icons.pixmap(icon, px(32)))
        ic.setAlignment(Qt.AlignmentFlag.AlignTop)
        bl.addWidget(ic)
        col = QVBoxLayout()
        col.setSpacing(px(8))
        self.text = label(text, "messageText", wrap=True, select=True)
        self.text.setMinimumWidth(px(380))
        col.addWidget(self.text)
        if detail:
            col.addWidget(label(detail, "dim", wrap=True, select=True))
        bl.addLayout(col, 1)
        lay.addWidget(body, 1)
        self.strip = Strip(look, buttons)
        lay.addWidget(self.strip)
        for key, b in self.strip.buttons.items():
            b.clicked.connect(lambda _c=False, k=key: self.press(k))
        d = self.strip.buttons.get(default or buttons[-1][0])
        if d is not None:
            d.setDefault(True)
            d.setFocus()

    def press(self, key):
        self.answer = key
        self.answered.emit(key)
        self.done(1 if key in ("ok", "yes", "go") else 0)


class Warn(QDialog):
    """The warning before a change. level "confirm": text + Yes/No; "red": red box + the go button;
    "typed": red box + the account name must be typed before the go button wakes. The go button
    carries the shield when polkit will ask."""

    def __init__(self, look, parent, title, verdict, go_text="Continue", shield=True, name="warn", current=None):
        """CURRENT: a callable returning the current accounts state. With it, the go button re-checks at
        the click that the accounts the warning names (verdict.target) are still the same ones and the
        typed text is still the name of that account (rules.confirm_problem); otherwise the dialog stays
        open, says why and needs a new confirmation."""
        super().__init__(parent)
        self.current = current
        self.setObjectName(name)
        self.setWindowTitle(title)
        self.verdict = verdict
        px = look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        body = QWidget()
        body.setObjectName("page")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(px(14), px(14), px(14), px(14))
        bl.setSpacing(px(10))
        red = verdict.level in ("red", "typed")
        box = QWidget()
        box.setObjectName("redBox" if red else "plainTile")
        hb = QHBoxLayout(box)
        hb.setContentsMargins(px(10), px(10), px(10), px(10)) if red else hb.setContentsMargins(0, 0, 0, 0)
        hb.setSpacing(px(10))
        ic = QLabel()
        ic.setPixmap(icons.pixmap("warning" if red else "question", px(32)))
        ic.setAlignment(Qt.AlignmentFlag.AlignTop)
        hb.addWidget(ic)
        txt = label(verdict.warning or "", "redText" if red else "messageText", wrap=True, select=True)
        txt.setObjectName("warnText")
        txt.setMinimumWidth(px(420))
        hb.addWidget(txt, 1)
        bl.addWidget(box)
        self.typed = None
        if verdict.level == "typed":
            bl.addWidget(label("To go ahead, type %s:" % verdict.typed, "fieldLabel"))
            self.typed = QLineEdit()
            self.typed.setObjectName("typedName")
            self.typed.setFixedWidth(px(220))
            bl.addWidget(self.typed)
            self.typed.textChanged.connect(self._check)
        self.problem = label("", "error", wrap=True)
        self.problem.setObjectName("warnProblem")
        self.problem.hide()
        bl.addWidget(self.problem)
        lay.addWidget(body, 1)
        self.strip = Strip(look, (("go", go_text), ("cancel", "Cancel")))
        lay.addWidget(self.strip)
        go = self.strip.buttons["go"]
        if shield:
            go.setIcon(icons.icon("shield_uac", px(16)))
            go.setIconSize(QSize(px(16), px(16)))
        go.clicked.connect(self.go)
        self.strip.buttons["cancel"].clicked.connect(lambda: self.done(0))
        self.strip.buttons["cancel"].setDefault(True)
        self.stale = False
        self._check()

    def go(self):
        """The go button: re-verified against the CURRENT accounts at this moment (not when the dialog
        opened: a background refresh may have renamed, deleted or replaced the account since)."""
        if self.current is not None:
            import rules
            why = rules.confirm_problem(self.current(), self.verdict,
                                        self.typed.text() if self.typed is not None else None)
            if why:
                self.stale = True
                self.problem.setText(why)
                self.problem.show()
                if self.typed is not None:
                    self.typed.clear()
                self._check()
                return
        self.done(1)

    def _check(self, *_):
        ok = not self.stale and (self.typed is None or self.typed.text().strip() == self.verdict.typed)
        self.strip.buttons["go"].setEnabled(ok)
