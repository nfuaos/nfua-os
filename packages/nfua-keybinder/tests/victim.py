#!/usr/bin/python3
"""A plain window for the overlay test: records every key and mouse press it gets (one line each
to $VICTIM_LOG); stdin commands: full, normal, quit."""
import os
import sys
import threading

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import QApplication, QWidget

LOG = os.environ["VICTIM_LOG"]


class Win(QWidget):
    def keyPressEvent(self, e):
        with open(LOG, "a") as f:
            f.write("key %s\n" % (e.text() or e.key()))

    def mousePressEvent(self, e):
        with open(LOG, "a") as f:
            f.write("click %d %d\n" % (e.position().x(), e.position().y()))


class Cmd(QObject):
    got = pyqtSignal(str)


app = QApplication(sys.argv[:1])
w = Win()
w.setWindowTitle(os.environ.get("VICTIM_TITLE", "victim"))
w.setGeometry(0, 0, 1900, 1060)
w.show()
w.raise_()
w.activateWindow()
cmd = Cmd()


def act(line):
    if line == "full":
        w.showFullScreen()
    elif line == "normal":
        w.showNormal()
    elif line == "quit":
        app.quit()


cmd.got.connect(act)


def reader():
    for line in sys.stdin:
        cmd.got.emit(line.strip())


threading.Thread(target=reader, daemon=True).start()
print("ready", flush=True)
app.exec()
os._exit(0)
