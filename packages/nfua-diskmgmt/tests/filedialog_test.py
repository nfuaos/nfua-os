#!/usr/bin/env python3
"""Change Drive Letter and Paths > Add > Browse... opens the shell's folder dialog through
nfua_common.qt.filedialog (FileChooser portal; Qt's dialog only as fallback) with the same title and
start folder as before (the typed path, else /mnt). A stand-in portal on the hidden session's private bus
(nfua_common.testing.fdcheck) records the calls and answers; nothing real is mounted or changed.
Run through tests/all.sh (nfua_hidden --allow org.freedesktop.portal.Desktop)."""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0") or not os.environ.get("W") or os.environ.get("HOME") == os.environ.get("REAL_HOME"):
    sys.exit("FAIL not on a hidden screen with a throwaway HOME (DISPLAY=%r)" % d)
import wire  # noqa: E402,F401  (finds the library)
from nfua_common import testing  # noqa: E402
from nfua_common.testing import fdcheck  # noqa: E402  (stand-in portal + checks, 0.2.17)

count = fails = 0


def check(what, ok, detail=None):
    global count, fails
    count += 1
    fails += not ok
    print("%s %s%s" % ("PASS" if ok else "FAIL", what, "" if ok else "   %r" % (detail,)), flush=True)


HOME = os.path.expanduser("~")
portal = fdcheck.Portal([{"code": 0, "uris": ["file:///mnt/data%20disk"]}])     # then Cancel
check("the stand-in portal owns the name on the private bus", portal.ready)
from PyQt6.QtWidgets import QApplication, QLineEdit, QWidget  # noqa: E402
qapp = QApplication(sys.argv)
import dialogs  # noqa: E402

w = QWidget()
w.path = QLineEdit(w)
w.show()
qapp.processEvents()
n = len(portal.calls())
dialogs.AddPathDialog.browse(w)
fdcheck.expect(check, portal.calls()[n:], "Add drive path > Browse (empty: /mnt)", "folder", "Browse for Drive Path", folder="/mnt")
check("...the chosen folder goes in", w.path.text() == "/mnt/data disk", w.path.text())
w.path.setText(HOME)
n = len(portal.calls())
dialogs.AddPathDialog.browse(w)
fdcheck.expect(check, portal.calls()[n:], "Add drive path > Browse (typed path)", "folder", "Browse for Drive Path", folder=HOME)
check("...Cancel leaves the typed path", w.path.text() == HOME, w.path.text())
fdcheck.no_qfiledialog(check, HERE)
portal.stop()
print("filedialog: %d passed, %d failed" % (count - fails, fails))
testing.qt_exit(1 if fails else 0)
