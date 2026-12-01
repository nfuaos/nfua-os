#!/usr/bin/env python3
"""Test client: a Qt app's QFileDialog statics (what qBittorrent, OBS … call), routed by the
platform theme (QT_QPA_PLATFORMTHEME=xdgdesktopportal or qt6ct with standard_dialogs=
xdgdesktopportal; the plugin from QT_PLUGIN_PATH). argv: open|save|dir FOLDER. Prints one JSON line."""
import json, os, sys, time
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QFileDialog, QWidget
app = QApplication(sys.argv[:1])
mode, folder = sys.argv[1], sys.argv[2]
w = QWidget()
w.setWindowTitle("qt client")
w.resize(400, 300)
w.show()
MARKS = os.environ.get("NFUA_FILEDIALOG_MARKS")


def go():
    if MARKS:
        with open(MARKS, "a") as f:
            f.write(json.dumps({"ev": "ask", "who": "qt", "mode": mode, "t": time.monotonic()}) + "\n")
    if mode == "open":
        r = QFileDialog.getOpenFileName(w, "Open (Qt)", folder, "Text files (*.txt);;All files (*)")
        out = {"path": r[0], "filter": r[1]}
    elif mode == "save":
        r = QFileDialog.getSaveFileName(w, "Save As (Qt)", os.path.join(folder, "qtsave.txt"), "Text files (*.txt)")
        out = {"path": r[0], "filter": r[1]}
    else:
        out = {"path": QFileDialog.getExistingDirectory(w, "Select Folder (Qt)", folder)}
    out["theme"] = os.environ.get("QT_QPA_PLATFORMTHEME")
    print(json.dumps(out), flush=True)
    app.quit()


QTimer.singleShot(300, go)
app.exec()
