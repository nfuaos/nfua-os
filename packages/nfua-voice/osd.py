#!/usr/bin/python3
"""Voice Commands status pill: a small dark box at the top centre that never takes the focus.

Read from stdin, one line each:
    listening          red dot, "Listening..."
    working            blue hourglass, "Working..."
    ok TEXT            green check + TEXT, hides after 3 s
    fail TEXT          amber warning + TEXT, hides after 4 s
    ask TEXT           blue question + TEXT ("Did you mean ...? Press Menu"), hides after 8 s
    hide | quit
End of input (the daemon exited): quits once a shown result has had its time.
Same look as Dictation's pill (the shell's ui font role, dark, 6 px radius). The five marks are
icon slots (assets/slots.json): a picture the user assigned to a slot replaces the text mark.
"""

import os
import sys

import wire  # first: finds the library
from nfua_common import assets, fonts
from PyQt6.QtCore import QSocketNotifier, Qt, QTimer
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
    """The picture the user assigned to the slot voice.<state>; None = draw the text mark."""
    try:
        r = slots().resolve("voice." + state, MARK_PX)
    except (OSError, ValueError, KeyError):
        return None
    if r.kind == "none":
        return None
    from nfua_common.qt import assets as qassets
    pm = qassets.pixmap(r, MARK_PX, colour, ratio)
    return None if pm.isNull() else pm


STATES = {
    "listening": ("●", "#E81123", "Listening…  say a command  (Menu: done)", 0),
    "working": ("⏳", "#4CC2FF", "Working…", 0),
    "ok": ("✓", "#6CCB5F", "", 3000),
    "fail": ("⚠", "#FFB900", "", 4000),
    "ask": ("?", "#4CC2FF", "", 8000),
}


class Pill(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.box = QWidget(self)
        self.box.setObjectName("pill")
        self.box.setStyleSheet("#pill { background-color: rgba(28, 28, 28, 238); border: 1px solid #454545;"
                               " border-radius: 6px; }")
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.box)
        inner = QHBoxLayout(self.box)
        inner.setContentsMargins(14, 8, 16, 8)
        inner.setSpacing(8)
        family = wire.env("FONT") or fonts.family("ui")      # by role, never by name
        self.icon = QLabel()
        self.icon.setFont(QFont(family, 10))
        inner.addWidget(self.icon)
        self.label = QLabel()
        self.label.setFont(QFont(family, 10))
        self.label.setStyleSheet("color: #FFFFFF; background: transparent;")
        inner.addWidget(self.label)
        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.timeout.connect(self.hide)
        self.notifier = QSocketNotifier(sys.stdin.fileno(), QSocketNotifier.Type.Read, self)
        self.notifier.activated.connect(self.on_line)

    def place(self):
        # shrink as well as grow: adjustSize() alone keeps the width of a longer earlier text
        inner = self.box.layout()
        inner.invalidate()
        self.setFixedSize(inner.sizeHint())
        screen = QApplication.primaryScreen()
        if screen:
            g = screen.availableGeometry()
            self.move(g.x() + (g.width() - self.width()) // 2, g.y() + 14)

    def on_line(self):
        line = sys.stdin.readline()
        if not line:                       # the daemon ended (it does after each command)
            self.notifier.setEnabled(False)
            if self.isVisible() and self.hide_timer.isActive():
                self.hide_timer.timeout.connect(QApplication.quit)     # show the result to the end
            else:
                QApplication.quit()
            return
        if line.strip() == "quit":
            QApplication.quit()
            return
        word, _, text = line.strip().partition(" ")
        self.hide_timer.stop()
        if word not in STATES:
            self.hide()
            return
        icon, colour, default, ms = STATES[word]
        if len(text) > 90:
            text = text[:89] + "…"
        pm = slot_pixmap(word, colour, self.devicePixelRatioF())
        if pm is not None:
            self.icon.setPixmap(pm)
        else:
            self.icon.setText(icon)
        self.icon.setStyleSheet("color: %s; background: transparent;" % colour)
        self.label.setText(text or default)
        self.place()
        self.show()
        self.raise_()
        if ms:
            self.hide_timer.start(ms)


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    pill = Pill()
    _ = pill
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
