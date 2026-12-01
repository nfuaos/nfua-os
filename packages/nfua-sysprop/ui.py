"""Small shared parts: labels, the button strip, shield buttons, the message box, the red
warning (with typed confirmation and a short wait where asked), a group box helper, a
background job that hands its result back to the Qt thread (dropped when its window is gone),
the access-key style (a label without a buddy shows a typed '&' as it is) and the dialog body
that scrolls on a short screen (1366x768 at 100 %)."""

import threading
import traceback

from PyQt6 import sip
from PyQt6.QtCore import QObject, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import (QDialog, QFrame, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
                             QScrollArea, QVBoxLayout, QWidget)

from nfua_common.qt import accesskeys

import icons

_MNEMONIC = int(Qt.TextFlag.TextShowMnemonic) | int(Qt.TextFlag.TextHideMnemonic)


def amp(text):
    """TEXT for a button, check box, radio button or group box title: a '&' in it is shown, not taken
    as an access key."""
    return str(text).replace("&", "&&")


class Style(accesskeys.Style):
    """The library's access-key style, except where Qt asked for no access key at all: a QLabel
    without a buddy (a message, a path, a name, a value) shows its '&' as typed. Library candidate:
    accesskeys.Style.drawItemText should keep text_flags as they are when they carry no mnemonic bit."""

    def drawItemText(self, painter, rect, text_flags, palette, enabled, text, *role):
        if not int(text_flags) & _MNEMONIC:
            from PyQt6.QtWidgets import QProxyStyle
            return QProxyStyle.drawItemText(self, painter, rect, text_flags, palette, enabled, text, *role)
        return super().drawItemText(painter, rect, text_flags, palette, enabled, text, *role)


def buddy(lab, widget):
    """A label with an access key ('Computer &description:') moves the focus to WIDGET."""
    lab.setBuddy(widget)
    return lab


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


def icon_label(look, name, size=32):
    """A drawn icon; redrawn in the new look's colours by refresh_icons() on a theme switch."""
    lab = QLabel()
    lab.setProperty("nfuaIcon", name)
    lab.setProperty("nfuaIconPx", look.px(size))
    lab.setPixmap(icons.pixmap(name, look.px(size)))
    lab.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
    lab.setFixedSize(look.px(size), look.px(size))
    return lab


def refresh_icons(root):
    """Draw every icon_label under ROOT (a window) again in the current look's colours."""
    for lab in [root] + root.findChildren(QLabel):
        if isinstance(lab, QLabel) and not sip.isdeleted(lab) and lab.property("nfuaIcon"):
            lab.setPixmap(icons.pixmap(lab.property("nfuaIcon"), int(lab.property("nfuaIconPx"))))


def button(look, text, name, shield=False, width=75):
    b = QPushButton(text)
    b.setObjectName(name)
    if shield:
        b.setIcon(icons.icon("shield", look.px(16)))
        b.setIconSize(QSize(look.px(16), look.px(16)))
    b.setMinimumWidth(look.px(width))
    return b


def link_button(text, name, icon=None, look=None):
    """A blue text link button, clickable with the keyboard too."""
    from PyQt6.QtWidgets import QPushButton
    b = QPushButton(text)
    b.setObjectName(name)
    b.setProperty("link", True)
    b.setFlat(True)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon is not None and look is not None:
        b.setIcon(icons.icon(icon, look.px(16)))
        b.setIconSize(QSize(look.px(16), look.px(16)))
    return b


def gate(widget, reason, keep_tip=False):
    """Grey a change button with the reason as its tooltip."""
    widget.setEnabled(reason is None)
    if reason is not None:
        widget.setToolTip(reason)
    elif not keep_tip:
        widget.setToolTip("")


def greyed(widget, reason):
    widget.setEnabled(False)
    widget.setToolTip(reason)
    return widget


def group(look, title, layout="v"):
    g = QGroupBox(title)
    lay = QVBoxLayout(g) if layout == "v" else QHBoxLayout(g)
    lay.setContentsMargins(look.px(9), look.px(8), look.px(9), look.px(9))
    lay.setSpacing(look.px(6))
    return g, lay


class Strip(QWidget):
    """The buttons at the bottom right of a dialog (key, text[, shield])."""

    def __init__(self, look, buttons, left=None):
        super().__init__()
        self.setObjectName("strip")
        lay = QHBoxLayout(self)
        px = look.px
        lay.setContentsMargins(px(10), px(4), px(10), px(10))
        lay.setSpacing(px(6))
        if left is not None:
            lay.addWidget(left)
        lay.addStretch(1)
        self.buttons = {}
        for spec in buttons:
            key, text = spec[0], spec[1]
            b = button(look, text, "btn_" + key, shield=len(spec) > 2 and spec[2])
            lay.addWidget(b)
            self.buttons[key] = b


class FitScroll(QScrollArea):
    """The dialog body in a frameless scroll area: as big as the body wants, but a dialog taller
    than the work area (1366x768 at 100 %) is clamped by fit_screen() and its body scrolls."""

    def __init__(self, body):
        super().__init__()
        self.setObjectName("dialogScroll")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidget(body)
        self.viewport().setAutoFillBackground(False)

    def sizeHint(self):
        w = self.widget()
        return w.sizeHint() if w is not None else super().sizeHint()

    FRAME_GUESS = 48                   # a title bar + borders before the window manager has framed it

    def minimumSizeHint(self):
        """As tall as the body needs (as before), but never more than the work area leaves for it."""
        w = self.widget()
        if w is None:
            return super().minimumSizeHint()
        m = w.minimumSizeHint()
        h = m.height()
        scr = self.screen() or QGuiApplication.primaryScreen()
        if scr is not None:
            par = self.parentWidget()
            kids = par.findChildren(Strip, options=Qt.FindChildOption.FindDirectChildrenOnly) if par is not None else ()
            rest = sum(c.sizeHint().height() for c in kids)           # the button strip under the body
            h = max(0, min(h, scr.availableGeometry().height() - self.FRAME_GUESS - rest))
        return QSize(m.width() + self.verticalScrollBar().sizeHint().width(), h)


def fit_screen(win, grow=False):
    """Keep WIN (shown) inside its screen's work area: a window taller or wider than it is made
    smaller (its FitScroll body scrolls) and moved inside. grow (its first show, no remembered size):
    first as big as it wants within the work area (Qt opens a window at most 2/3 of the screen)."""
    if sip.isdeleted(win) or not win.isVisible():
        return
    scr = win.screen() or QGuiApplication.primaryScreen()
    if scr is None:
        return
    a = scr.availableGeometry()
    fr, g = win.frameGeometry(), win.geometry()
    extra_w, extra_h = max(0, fr.width() - g.width()), max(0, fr.height() - g.height())
    if extra_h == 0:                   # not framed by the window manager yet: leave room for a title bar
        extra_h = FitScroll.FRAME_GUESS
    w, h = win.width(), win.height()
    if grow:
        hint = win.sizeHint()
        w, h = max(w, hint.width()), max(h, hint.height())
    w, h = min(w, a.width() - extra_w), min(h, a.height() - extra_h)
    scroll = win.findChild(FitScroll)
    if scroll is not None and h < win.sizeHint().height():          # the body scrolls: room for its scroll bar
        w = min(max(w, win.sizeHint().width() + scroll.verticalScrollBar().sizeHint().width()), a.width() - extra_w)
    if (w, h) != (win.width(), win.height()):
        win.setMinimumSize(min(win.minimumWidth(), w), min(win.minimumHeight(), h))
        win.resize(w, h)
    x = min(max(fr.x(), a.x()), a.x() + a.width() - (w + extra_w))
    y = min(max(fr.y(), a.y()), a.y() + a.height() - (h + extra_h))
    if (x, y) != (fr.x(), fr.y()):
        win.move(x, y)


class Base(QDialog):
    """Body (dialogBody, scrolls on a short screen) + strip; Escape = Cancel."""

    def __init__(self, look, parent, title, name, buttons=(("ok", "OK"), ("cancel", "Cancel")), margins=(11, 11, 11, 4)):
        super().__init__(parent)
        self.look = look
        self.setObjectName(name)
        self.setWindowTitle(title)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.body = QWidget()
        self.body.setObjectName("dialogBody")
        self.bl = QVBoxLayout(self.body)
        px = look.px
        self.bl.setContentsMargins(*[px(m) for m in margins])
        self.bl.setSpacing(px(7))
        self.body_scroll = FitScroll(self.body)
        lay.addWidget(self.body_scroll, 1)
        self.strip = Strip(look, buttons)
        lay.addWidget(self.strip)
        if "cancel" in self.strip.buttons:
            self.strip.buttons["cancel"].clicked.connect(self.reject)
        if "ok" in self.strip.buttons:
            self.strip.buttons["ok"].setDefault(True)

    def showEvent(self, ev):
        super().showEvent(ev)
        first, self._fitted = not getattr(self, "_fitted", False), True
        grow = first and getattr(self, "saver", None) is None        # a remembered size (winstate) stays
        QTimer.singleShot(0, lambda: fit_screen(self, grow))
        QTimer.singleShot(300, lambda: fit_screen(self))              # again with the real frame


class Message(QDialog):
    """A message box: icon, text, buttons (key, text); `answer` is the key pressed."""
    answered = pyqtSignal(str)

    def __init__(self, look, parent, title, text, buttons=(("ok", "OK"),), icon="info", name="message", default=None,
                 detail=None, mono=None):
        super().__init__(parent)
        self.setObjectName(name)
        self.setWindowTitle(title)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.answer = None
        px = look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        body = QWidget()
        body.setObjectName("tabPage")
        bl = QHBoxLayout(body)
        bl.setContentsMargins(px(14), px(14), px(14), px(14))
        bl.setSpacing(px(12))
        bl.addWidget(icon_label(look, icon), 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(px(8))
        self.text = label(text, "messageText", wrap=True, select=True)
        self.text.setMinimumWidth(px(340))
        col.addWidget(self.text)
        if detail:
            col.addWidget(label(detail, "dim", wrap=True, select=True))
        if mono:
            box = QPlainTextEdit(mono)
            box.setObjectName("mono")
            box.setReadOnly(True)
            box.setMinimumSize(px(460), px(160))
            col.addWidget(box)
        bl.addLayout(col, 1)
        lay.addWidget(body, 1)
        self.strip = Strip(look, buttons)
        lay.addWidget(self.strip)
        for key, b in self.strip.buttons.items():
            b.clicked.connect(lambda _c=False, k=key: self.press(k))
        d = self.strip.buttons.get(default or buttons[0][0])
        if d is not None:
            d.setDefault(True)
            d.setFocus()

    def press(self, key):
        self.answer = key
        self.answered.emit(key)
        self.done(1 if key in ("ok", "yes", "now") else 0)


class Warning(QDialog):
    """Red warning dialog before a risky change: a red title band, what will happen on this
    PC in plain words, optionally a typed confirmation (the exact word) and a few seconds before
    the button works. accepted = the user said go."""

    def __init__(self, look, parent, title, heading, text, points=(), typed=None, delay=0, go="Continue",
                 name="warning", recovery=None):
        super().__init__(parent)
        self.setObjectName(name)
        self.setWindowTitle(title)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.look = look
        self.typed = typed
        self.left = int(delay)
        px = look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QWidget()
        head.setObjectName("warnHead")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(px(14), px(10), px(14), px(10))
        hl.setSpacing(px(10))
        hl.addWidget(icon_label(look, "warning", 24))
        self.heading = label(heading, "warnHeadText", wrap=True)
        hl.addWidget(self.heading, 1)
        lay.addWidget(head)
        body = QWidget()
        body.setObjectName("tabPage")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(px(14), px(12), px(14), px(12))
        bl.setSpacing(px(8))
        self.text = label(text, "warnBody", wrap=True, select=True)
        self.text.setMinimumWidth(px(420))
        bl.addWidget(self.text)
        self.points = []
        for pt in points:
            lab = label("•  " + pt, "warnPoint", wrap=True, select=True)
            bl.addWidget(lab)
            self.points.append(pt)
        if recovery:
            box = QWidget()
            box.setObjectName("warnBox")
            vb = QVBoxLayout(box)
            vb.setContentsMargins(px(8), px(6), px(8), px(6))
            vb.addWidget(label("To undo it from a text console (Ctrl+Alt+F3):", wrap=True))
            r = label(recovery, "mono", wrap=True, select=True)
            vb.addWidget(r)
            bl.addWidget(box)
        self.edit = None
        if typed:
            bl.addWidget(label("Type %s to confirm:" % typed, "typedLabel"))
            self.edit = QLineEdit()
            self.edit.setObjectName("typed")
            self.edit.textChanged.connect(self.update_go)
            bl.addWidget(self.edit)
        lay.addWidget(body, 1)
        self.strip = Strip(look, (("go", go, True), ("cancel", "Cancel")))
        lay.addWidget(self.strip)
        self.go = self.strip.buttons["go"]
        self.go.clicked.connect(self.accept)
        self.strip.buttons["cancel"].clicked.connect(self.reject)
        self.strip.buttons["cancel"].setDefault(True)
        self.strip.buttons["cancel"].setFocus()
        if self.edit is not None:
            self.edit.setFocus()
        self.go_text = go
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        if self.left > 0:
            self.timer.start(1000)
        self.update_go()

    def tick(self):
        self.left -= 1
        if self.left <= 0:
            self.timer.stop()
        self.update_go()

    def update_go(self, *_):
        ok = self.left <= 0 and (self.edit is None or self.edit.text().strip() == self.typed)
        self.go.setEnabled(ok)
        self.go.setText(self.go_text if self.left <= 0 else "%s (%d)" % (self.go_text, self.left))


class Diff(Base):
    """A read-only text (a diff, a command's output)."""

    def __init__(self, look, parent, title, intro, text, name="diff"):
        super().__init__(look, parent, title, name, (("close", "Close"),))
        self.bl.addWidget(label(intro, wrap=True))
        box = QPlainTextEdit(text or "(no change)")
        box.setObjectName("diff")
        box.setReadOnly(True)
        box.setMinimumSize(look.px(520), look.px(260))
        self.bl.addWidget(box, 1)
        self.box = box
        self.strip.buttons["close"].clicked.connect(self.accept)
        self.strip.buttons["close"].setDefault(True)


class Job(QObject):
    """fn() in a thread; done(result, error) on the Qt thread. error = the exception or None.
    OWNER (a widget; by default the object of a bound on_done) gone by then (its window closed and
    deleted): the result is dropped, the callback never reaches a deleted widget."""
    done = pyqtSignal(object, object)
    alive = []
    dropped = []                       # names of results dropped for a deleted owner (tests, --status)

    def __init__(self, fn, on_done, name="job", owner=None):
        super().__init__()
        self.fn = fn
        self.name = name
        if owner is None and isinstance(getattr(on_done, "__self__", None), QObject):
            owner = on_done.__self__
        self.owner = owner
        self.on_done = on_done
        self.done.connect(self._deliver)
        self.done.connect(lambda *_: Job.alive.remove(self) if self in Job.alive else None)
        Job.alive.append(self)
        self.thread = threading.Thread(target=self._run, name="nfua-sysprop-" + name, daemon=True)
        self.thread.start()

    def _deliver(self, r, e):
        if self.owner is not None and sip.isdeleted(self.owner):
            Job.dropped.append(self.name)
            return
        self.on_done(r, e)

    def _run(self):
        try:
            r = self.fn()
        except Exception as e:                      # handed back to the window
            e.trace = traceback.format_exc()
            self.done.emit(None, e)
            return
        self.done.emit(r, None)


def threads():
    return [j.thread for j in Job.alive if j.thread.is_alive()]
