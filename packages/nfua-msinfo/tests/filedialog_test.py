#!/usr/bin/env python3
"""File > Export opens the shell's file dialog through nfua_common.qt.filedialog (FileChooser portal;
Qt's dialog only as fallback) with the same title, start folder, file name and filter as before. A
stand-in portal on the hidden session's private bus (nfua_common.testing.fdcheck) records the calls and answers;
nothing real is opened or written (the export is a stand-in here).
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
portal = fdcheck.Portal([{"code": 0, "uris": ["file://%s/my%%20pc.txt" % HOME]}])     # then Cancel
check("the stand-in portal owns the name on the private bus", portal.ready)
from PyQt6.QtWidgets import QApplication, QWidget  # noqa: E402
qapp = QApplication(sys.argv)
import app as appmod  # noqa: E402

w = QWidget()
w.exported = []
w.export = w.exported.append
w.show()
qapp.processEvents()
n = len(portal.calls())
appmod.SysInfo.export_dialog(w)
fdcheck.expect(check, portal.calls()[n:], "File > Export", "save", "Export As", folder=HOME, name="msinfo.txt",
               filters="Text File (*.txt)")
check("...the report goes to the chosen file", w.exported == [os.path.join(HOME, "my pc.txt")], w.exported)
n = len(portal.calls())
appmod.SysInfo.export_dialog(w)
check("...Cancel writes nothing", len(w.exported) == 1 and len(portal.calls()) == n + 1, w.exported)
fdcheck.no_qfiledialog(check, HERE)
portal.stop()
print("filedialog: %d passed, %d failed" % (count - fails, fails))
testing.qt_exit(1 if fails else 0)
