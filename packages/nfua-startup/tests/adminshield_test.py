#!/usr/bin/env python3
"""The "needs admin rights" marker is the library's shared slot symbol.admin-shield (nfua_common 0.2.11,
the user's NFUA shield): at every device size this app draws it, its picture is the library's, pixel
for pixel. Offscreen, no window."""
import os
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("DISPLAY", None)
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
try:
    import wire  # noqa: F401  (finds the library)
except ImportError:
    if os.environ.get("NFUA_COMMON"):
        sys.path.insert(0, os.environ["NFUA_COMMON"])
from PyQt6.QtCore import QSize  # noqa: E402
from PyQt6.QtGui import QGuiApplication, QImage  # noqa: E402

app = QGuiApplication([])
from nfua_common.qt import assets as qassets  # noqa: E402
from nfua_common.testing import qt_exit  # noqa: E402

PASS, FAIL = 0, []


def ok(cond, what):
    global PASS
    if cond:
        PASS += 1
        print("PASS", what)
    else:
        FAIL.append(what)
        print("FAIL", what)


def norm(img):
    return img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)


# ---- how this app gets its marker at SIZE device px (a QImage)
import app as A  # noqa: E402


def get(z):
    return A.admin_shield_pixmap(z, 1.0).toImage()
# ----

for z in (16, 20, 24, 32, 40):
    want = norm(qassets.admin_shield_icon().pixmap(QSize(z, z), 1.0).toImage())
    got = norm(get(z))
    ok(not want.isNull() and got.size() == want.size() and got == want,
       "admin marker at %d px = the library's symbol.admin-shield (%dx%d)" % (z, got.width(), got.height()))

print("adminshield: %d passed, %d failed" % (PASS, len(FAIL)))
qt_exit(1 if FAIL else 0)
