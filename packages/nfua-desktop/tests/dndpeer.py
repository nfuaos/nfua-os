#!/usr/bin/env python3
"""A second program for the drag-and-drop tests (private display only).

  dndpeer.py source <out.json> <x> <y> files <path...>     a window that starts a file drag
  dndpeer.py source <out.json> <x> <y> link <url> <title>  ... a browser-style link drag
  dndpeer.py source <out.json> <x> <y> text <text>         ... a text drag
  dndpeer.py target <out.json> <x> <y>                     a window that takes drops and writes what
                                                           it got (files, action) to out.json
Window: 300x200 screen pixels at <x>,<y>.
"""
import json
import os
import sys

assert os.environ.get("DISPLAY") not in (":0", ":0.0", None, ""), "never :0"
os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)
from PyQt6.QtCore import QMimeData, Qt, QUrl
from PyQt6.QtGui import QDrag
from PyQt6.QtWidgets import QApplication, QLabel

mode, out, x, y = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
rest = sys.argv[5:]
app = QApplication(sys.argv[:1])


class Win(QLabel):
    def __init__(self):
        super().__init__(mode)
        self.setWindowTitle("dndpeer " + mode)
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setAcceptDrops(mode == "target")
        self.setStyleSheet("QLabel{background:#205080;color:white;}")
        self.setGeometry(x, y, 300, 200)
        self.press = None

    def mousePressEvent(self, e):
        self.press = e.position()

    def mouseMoveEvent(self, e):
        if mode != "source" or self.press is None:
            return
        if (e.position() - self.press).manhattanLength() < 8:
            return
        self.press = None
        md = QMimeData()
        if rest[0] == "files":
            md.setUrls([QUrl.fromLocalFile(p) for p in rest[1:]])
        elif rest[0] == "link":
            md.setUrls([QUrl(rest[1])])
            # (Qt replaces a text/x-moz-url of ours with one made from the URL list, without the
            # title; browsers also send _NETSCAPE_URL, which Qt passes through untouched)
            md.setData("_NETSCAPE_URL", (rest[1] + "\n" + rest[2]).encode("utf-8"))
            md.setText(rest[1])
        else:
            md.setText(rest[1])
        drag = QDrag(self)
        drag.setMimeData(md)
        action = drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction | Qt.DropAction.LinkAction,
                           Qt.DropAction.CopyAction)
        with open(out, "w") as f:
            json.dump({"action": action.name}, f)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, e):
        with open(out, "w") as f:
            json.dump({"files": [u.toLocalFile() for u in e.mimeData().urls()],
                       "text": e.mimeData().text(), "formats": list(e.mimeData().formats())}, f)
        e.setDropAction(Qt.DropAction.CopyAction)
        e.accept()


w = Win()
w.show()
app.exec()
