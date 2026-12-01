"""Print the X clipboard of the hidden test screen as JSON {"text", "html"} (a separate process,
so the note's process really hands the clipboard over through X)."""
import json
import os
import sys

if not os.environ.get("NFUA_HIDDEN_DISPLAY") or os.environ.get("DISPLAY") in (None, "", ":0"):
    sys.exit("clip_read: only on the harness's hidden screen")
os.environ["QT_QPA_PLATFORM"] = "xcb"
from PyQt6.QtCore import QTimer  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])


def read():
    md = app.clipboard().mimeData()
    print(json.dumps({"text": md.text() if md and md.hasText() else "",
                      "html": md.html() if md and md.hasHtml() else ""}))
    app.quit()


QTimer.singleShot(200, read)
app.exec()
