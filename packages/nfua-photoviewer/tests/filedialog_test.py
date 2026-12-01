#!/usr/bin/env python3
"""Open, Make a copy and Copy to / Move to (Browse...) open the shell's file dialog through
nfua_common.qt.filedialog (FileChooser portal; Qt's dialog only as fallback) with the same title, start
folder, file name and filters as before. A stand-in portal on the hidden session's private bus
(nfua_common.testing.fdcheck) records the calls and answers; nothing real is opened, copied or moved (every answer
but Open's is Cancel; the opened path goes to a stand-in). Run: tests/gui.sh filedialog_test."""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0") or not os.environ.get("W") or os.environ.get("HOME") == os.environ.get("REAL_HOME"):
    sys.exit("FAIL not on a hidden screen with a throwaway HOME (DISPLAY=%r)" % d)
from nfua_common import testing  # noqa: E402
from nfua_common.testing import fdcheck  # noqa: E402  (stand-in portal + checks, 0.2.17)

count = fails = 0


def check(what, ok, detail=None):
    global count, fails
    count += 1
    fails += not ok
    print("%s %s%s" % ("PASS" if ok else "FAIL", what, "" if ok else "   %r" % (detail,)), flush=True)


HOME = os.path.expanduser("~")
PICS = os.path.join(HOME, "Pictures", "Trip")
os.makedirs(PICS, exist_ok=True)
PIC = os.path.join(PICS, "beach day.jpg")
open(PIC, "wb").close()
portal = fdcheck.Portal([{"code": 1},                                                    # Make a copy: Cancel
                         {"code": 0, "uris": ["file://%s/sea%%201.png" % PICS]},          # Open
                         {"code": 1}, {"code": 1}])                                       # Copy to / Move to: Cancel
check("the stand-in portal owns the name on the private bus", portal.ready)
from PyQt6.QtWidgets import QApplication, QWidget  # noqa: E402
qapp = QApplication(sys.argv)
import viewer as V  # noqa: E402

w = QWidget()
w.path, w.dir = PIC, PICS
w.opened = []
w.open_path = w.opened.append
w._targets = lambda: []
w.show()
qapp.processEvents()


def step(label, call, *a, **k):
    n = len(portal.calls())
    call()
    fdcheck.expect(check, portal.calls()[n:], label, *a, **k)


before = sorted(os.listdir(PICS))
step("Make a copy", lambda: V.ViewerWindow.make_copy(w), "save", "Make a copy", folder=PICS,
     name="beach day - Copy.jpg", filters="Pictures (*.jpg);;All files (*)")
exts = " ".join("*.%s" % e for e in sorted(V.FO.ALL_EXT))
step("Open", lambda: V.ViewerWindow.open_dialog(w), "open", "Open", folder=PICS, filters="Pictures (%s);;All files (*)" % exts)
check("...the chosen picture opens", w.opened == [os.path.join(PICS, "sea 1.png")], w.opened)
step("Copy to > Choose folder", lambda: V.ViewerWindow.transfer(w, None, False), "folder", "Copy to", folder=PICS)
step("Move to > Choose folder", lambda: V.ViewerWindow.transfer(w, None, True), "folder", "Move to", folder=PICS)
check("...Cancel copies / moves nothing", sorted(os.listdir(PICS)) == before, sorted(os.listdir(PICS)))
fdcheck.no_qfiledialog(check, HERE)
portal.stop()
print("filedialog: %d passed, %d failed" % (count - fails, fails))
testing.qt_exit(1 if fails else 0)
