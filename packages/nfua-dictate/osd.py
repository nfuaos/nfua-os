#!/usr/bin/python3
"""Dictation's status pill: a small dark box at the top centre that never takes the focus.

Read from stdin, one line each: `listening [WINDOW TITLE]`, `heard WORDS` (live text), `transcribing`, `done`,
`error TEXT`, `quit`. `done` hides the pill, except an error pill still in its read time (2.5-9 s): that
one stays until its own timer ends (the daemon sends `done` right after an empty / quiet-mic error). Text in the shell's ui font role (nfua_common.fonts). The three marks are
icon slots (assets/slots.json): a picture the user assigned to a slot replaces the text mark.
"""

import os
import sys

import wire  # first: finds the library
import hotkeys
import settings
from nfua_common import assets, fonts
from PyQt6.QtCore import Qt, QSocketNotifier, QTimer
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QLabel, QWidget

MARK_PX = 16                                     # logical size of a slot picture
_SLOTS = []


def slots():
    """The app's icon slots (assets/slots.json), loaded once."""
    if not _SLOTS:
        _SLOTS.append(assets.load(os.path.join(wire.HERE, "assets", "slots.json")))
    return _SLOTS[0]


def slot_pixmap(state, colour, ratio=1.0):
    """The picture the user assigned to the slot dictate.<state>; None = draw the text mark."""
    try:
        r = slots().resolve("dictate." + state, MARK_PX)
    except (OSError, ValueError, KeyError):
        return None
    if r.kind == "none":
        return None
    from nfua_common.qt import assets as qassets
    pm = qassets.pixmap(r, MARK_PX, colour, ratio)
    return None if pm.isNull() else pm



def key_hint():
    """"Num 0 / Del / Super+Enter: send · Super+H / Scroll Lock: stop", from the settings."""
    send = hotkeys.labels([k for k in str(settings.value("flush_keys")).split(",") if k.strip()])
    try:
        stop = hotkeys.labels(hotkeys.parse(settings.value("keys")), most=2)
    except ValueError:
        stop = []
    parts = [" / ".join(send) + ": send"] if send else []
    parts += [" / ".join(stop) + ": stop"] if stop else []
    return " · ".join(parts)

class DictatePill(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self.box = QWidget(self)
        self.box.setObjectName("pill")
        self.box.setStyleSheet(
            "#pill {"
            "  background-color: rgba(28, 28, 28, 238);"
            "  border: 1px solid #454545;"
            "  border-radius: 6px;"
            "}"
        )

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.box)

        inner = QHBoxLayout(self.box)
        inner.setContentsMargins(14, 8, 16, 8)
        inner.setSpacing(8)

        family = wire.env("FONT") or fonts.family("ui")      # by role, never by name
        self.dot = QLabel("●")
        self.dot.setFont(QFont(family, 10))
        self.dot.setStyleSheet("color: #E81123; background: transparent;")
        inner.addWidget(self.dot)

        self.label = QLabel("Listening…")
        self.label.setTextFormat(Qt.TextFormat.PlainText)     # window titles / heard words are never markup
        self.label.setFont(QFont(family, 10))
        self.label.setStyleSheet("color: #FFFFFF; background: transparent;")
        inner.addWidget(self.label)

        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.timeout.connect(self.hide)

        self.notifier = QSocketNotifier(
            sys.stdin.fileno(), QSocketNotifier.Type.Read, self
        )
        self.notifier.activated.connect(self._on_stdin)

    def _position_top_center(self):
        # shrink as well as grow: adjustSize() alone kept the width of the longer "Listening" text
        inner = self.box.layout()
        screen = QApplication.primaryScreen()
        self.label.setWordWrap(False)
        self.label.setMinimumWidth(0)
        self.label.setMaximumWidth(16777215)
        inner.invalidate()
        hint = inner.sizeHint()
        if not screen:
            self.setFixedSize(hint)
            return
        geo = screen.availableGeometry()
        most = max(200, geo.width() - 32)              # a long error wraps: never wider than the screen
        if hint.width() > most:
            self.label.setWordWrap(True)
            self.label.setFixedWidth(max(100, most - (hint.width() - self.label.sizeHint().width())))
            inner.invalidate()
            hint = inner.sizeHint()
            hint.setHeight(max(hint.height(), inner.totalHeightForWidth(hint.width())))
        self.setFixedSize(hint)
        x = geo.x() + (geo.width() - self.width()) // 2
        y = geo.y() + 14
        self.move(x, y)

    def _mark(self, state, text, colour):
        """The state's mark: the slot's picture when the user assigned one, else the text mark."""
        pm = slot_pixmap(state, colour, self.devicePixelRatioF())
        if pm is not None:
            self.dot.setPixmap(pm)
        else:
            self.dot.setText(text)
        self.dot.setStyleSheet("color: %s; background: transparent;" % colour)

    def _error_up(self):
        """An error pill is on screen and its read time (up to 9 s) is not over yet."""
        return getattr(self, "_state", "") == "error" and self.isVisible() and self.hide_timer.isActive()

    def _on_stdin(self):
        line = sys.stdin.readline()
        if not line:
            self.notifier.setEnabled(False)
            if self._error_up():
                self.hide_timer.timeout.connect(QApplication.quit)
            else:
                QApplication.quit()
            return
        cmd = line.strip()
        if cmd == "done" and self._error_up():
            return              # the end of the session must not wipe an error / quiet-mic hint: its timer hides it
        self.hide_timer.stop()
        self._state = cmd.split(" ", 1)[0]
        if cmd == "listening" or cmd.startswith("listening "):
            target = cmd[10:].strip() if cmd.startswith("listening ") else ""
            if len(target) > 30:
                target = target[:29] + "…"
            self._mark("listening", "●", "#E81123")
            self._target = target
            if target:
                self.label.setText(f"Listening → {target}  ({key_hint()})")
            else:
                self.label.setText(f"Listening…  ({key_hint()})")
            self._position_top_center()
            self.show()
        elif cmd.startswith("heard "):                 # live text while recording
            words = cmd[6:].strip()
            if len(words) > 50:
                words = "…" + words[-49:]
            where = getattr(self, "_target", "")
            self.label.setText(("Listening → %s  " % where if where else "Listening…  ") + "“%s”" % words)
            self._position_top_center()
            if not self.isVisible():
                self.show()
        elif cmd == "transcribing":
            self._mark("transcribing", "⏳", "#4CC2FF")
            self.label.setText("Transcribing…")
            self._position_top_center()
            self.show()
        elif cmd == "done":
            self.hide()
        elif cmd.startswith("error "):
            self._mark("error", "⚠", "#FFB900")
            self.label.setText(cmd[6:].strip() or "Dictation error")
            self._position_top_center()
            self.show()
            self.hide_timer.start(min(9000, 2500 + 40 * len(cmd)))     # long hints stay long enough to read
        elif cmd == "quit":
            QApplication.quit()


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    pill = DictatePill()
    _ = pill
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
