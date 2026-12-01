#!/usr/bin/env python3
"""Paste target for the hidden-screen tests: a text editor that, on every Ctrl+V, writes what
the clipboard offered (formats, hashes of the data) to a JSON file, then pastes normally.
    target.py <out.json>"""
import hashlib
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
from PyQt6.QtGui import QImage, QKeySequence  # noqa: E402
from PyQt6.QtWidgets import QApplication, QPlainTextEdit  # noqa: E402

OUT = sys.argv[1]
app = QApplication(sys.argv[:1])
log = []


def sha(b):
    return hashlib.sha1(b).hexdigest()


class Editor(QPlainTextEdit):
    def keyPressEvent(self, e):
        if e.matches(QKeySequence.StandardKey.Paste):
            md = app.clipboard().mimeData()
            d = {"t": time.time(), "formats": md.formats()}
            if md.hasText():
                t = md.text()
                d.update(text_sha1=sha(t.encode("utf-8", "surrogatepass")), text_len=len(t), text_head=t[:80])
            for m in ("text/html", "text/uri-list", "x-special/gnome-copied-files", "application/x-kde-cutselection", "image/png"):
                if m in md.formats():
                    b = bytes(md.data(m))
                    d[m] = b.decode("utf-8", "replace") if not m.startswith("image") else sha(b)
            if md.hasImage():
                img = md.imageData()
                if isinstance(img, QImage) and not img.isNull():
                    img = img.convertToFormat(QImage.Format.Format_RGB32)
                    ptr = img.constBits(); ptr.setsize(img.sizeInBytes())
                    d["image"] = [img.width(), img.height(), sha(bytes(ptr))]
            super().keyPressEvent(e)
            d["editor_tail"] = self.toPlainText()[-60:]
            log.append(d)
            with open(OUT + ".tmp", "w") as f:
                json.dump(log, f)
            os.replace(OUT + ".tmp", OUT)
            return
        super().keyPressEvent(e)


w = Editor()
w.setWindowTitle("Paste target")
w.resize(900, 600)
w.move(200, 200)
w.show()
w.activateWindow()
testing.qt_exit(app.exec(), app=app)
