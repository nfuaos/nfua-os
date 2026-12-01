"""The built-in shut-down notice: "Shutting down in 5 seconds" with Shut down now / Cancel, then
logind PowerOff. Used for the "Shut down" action wherever the local `shutdown-countdown` override is
not installed (the public distro). One at a time; Escape or closing the window cancels.
    run.py --countdown"""

import os
import sys

import power

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from nfua_common import instance


def seconds():
    try:
        return max(1, int(float(power.env("COUNTDOWN", "5"))))
    except ValueError:
        return 5


def power_off():
    """(ok, text): logind PowerOff (interactive = False: polkit decides, as for the Start menu)."""
    try:
        Gio, GLib = power.gio()
        power.logind_call("PowerOff", GLib.Variant("(b)", (False,)))
        return True, "PowerOff"
    except Exception as e:
        return False, str(e)


class Countdown(QWidget):
    def __init__(self, secs=None):
        super().__init__(None, Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
        self.setObjectName("cproot")
        self.setWindowTitle("Shut down")
        self.left = secs or seconds()
        self.result = None                    # "poweroff" / "cancelled" / "failed: ..."
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(14)
        self.text = QLabel()
        self.text.setObjectName("cpheading")
        lay.addWidget(self.text)
        lay.addWidget(QLabel("Save your work. Choose Cancel to keep working."))
        row = QHBoxLayout()
        row.addStretch(1)
        self.now_btn = QPushButton("Shut down now")
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setDefault(True)          # Enter never powers off by accident
        self.now_btn.clicked.connect(self.finish)
        self.cancel_btn.clicked.connect(self.cancel)
        row.addWidget(self.now_btn)
        row.addSpacing(8)
        row.addWidget(self.cancel_btn)
        lay.addLayout(row)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1000)
        self.show_left()
        # a plain window has no default button: Enter did nothing and the focus sat on "Shut down now"
        # (first in the tab order, so Space powered off); the focus starts on Cancel, Enter = Cancel
        self.setTabOrder(self.cancel_btn, self.now_btn)
        self.cancel_btn.setFocus(Qt.FocusReason.OtherFocusReason)

    def show_left(self):
        self.text.setText("Shutting down in %d second%s" % (self.left, "" if self.left == 1 else "s"))

    def tick(self):
        self.left -= 1
        if self.left <= 0:
            self.finish()
        else:
            self.show_left()

    def finish(self):
        if self.result:
            return
        self.timer.stop()
        ok, text = power_off()
        self.result = "poweroff" if ok else "failed: " + text
        if ok:
            self.close()
        else:
            self.text.setText("Could not shut down")
            self.now_btn.setEnabled(False)
            self.cancel_btn.setText("Close")

    def cancel(self):
        if not self.result:
            self.timer.stop()
            self.result = "cancelled"
        self.close()

    def showEvent(self, e):
        super().showEvent(e)
        self.cancel_btn.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.cancel()
        elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            # Enter presses the focused button (Shut down now only when the user tabbed to it on purpose),
            # else Cancel, the default: never a power off by accident
            if self.now_btn.hasFocus():
                self.finish()
            else:
                self.cancel()
        else:
            super().keyPressEvent(e)

    def closeEvent(self, e):
        if not self.result:
            self.timer.stop()
            self.result = "cancelled"
        super().closeEvent(e)


def main():
    lock = instance.lock(power.APP + "-countdown")
    if lock is None:                          # one notice at a time (a second press does nothing)
        return 0
    import ui
    app = ui.make_app()
    ui.follow_theme(app)
    w = Countdown()
    w.show()
    w.raise_()
    w.activateWindow()
    app.exec()
    print(w.result, file=sys.stderr)
    return 0 if w.result == "poweroff" else 1
