"""Own the X clipboard for a while (a stand-in for another program's copy), optionally with the
password-manager secret mark. Runs on the test's hidden screen only:
    python3 tests/clip_owner.py TEXT SECONDS [--secret]"""
import os
import sys

if not os.environ.get("NFUA_HIDDEN_DISPLAY") or os.environ.get("DISPLAY") in (None, "", ":0"):
    sys.exit("clip_owner: only on the harness's hidden screen")
os.environ["QT_QPA_PLATFORM"] = "xcb"
from PyQt6.QtCore import QMimeData, QTimer   # noqa: E402
from PyQt6.QtGui import QGuiApplication   # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
from nfua_phonelink import interop   # noqa: E402

app = QGuiApplication(sys.argv[:1])
m = QMimeData()
m.setText(sys.argv[1])
if "--secret" in sys.argv:
    m.setData(interop.SECRET_CLIPBOARD_TARGET, b"secret")
app.clipboard().setMimeData(m)
QTimer.singleShot(int(float(sys.argv[2]) * 1000), app.quit)
print("owning", flush=True)
app.exec()
