#!/usr/bin/python3
"""A plain X11 program that copies or reads the clipboard (stands in for "an app the user
copies from" in the whole-shell test).
    clip_helper.py set <text> [seconds]   own the clipboard with <text>, stay for N seconds
    clip_helper.py get                    print the clipboard text
    clip_helper.py formats                print the clipboard's formats, one per line
    clip_helper.py window <title> [secs]  just show a small window with that title
"""
import sys

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QLabel

app = QApplication(sys.argv[:1])
mode = sys.argv[1]
cb = app.clipboard()
if mode == "set":
    cb.setText(sys.argv[2])
    QTimer.singleShot(int(float(sys.argv[3]) * 1000) if len(sys.argv) > 3 else 3000, app.quit)
    app.exec()
elif mode == "window":
    w = QLabel(sys.argv[2])
    w.setWindowTitle(sys.argv[2])
    w.resize(300, 120)
    w.show()
    QTimer.singleShot(int(float(sys.argv[3]) * 1000) if len(sys.argv) > 3 else 20000, app.quit)
    app.exec()
else:
    def out():
        md = cb.mimeData()
        if mode == "formats":
            print("\n".join(md.formats()))
        else:
            sys.stdout.write(cb.text())
        sys.stdout.flush()
        app.quit()
    QTimer.singleShot(300, out)
    app.exec()
