#!/usr/bin/env python3
"""The action's program Browse... and Export Task open the shell's file dialog through
nfua_common.qt.filedialog (FileChooser portal; Qt's dialog only as fallback) with the same title and
start folder as before (Export Task: a folder). A stand-in portal on the hidden session's private bus
(nfua_common.testing.fdcheck) records the calls and answers; nothing real is opened or written (the export is a
stand-in here). Run through tests/all.sh (nfua_hidden --allow org.freedesktop.portal.Desktop)."""
import os
import sys
import types

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0") or not os.environ.get("W") or os.environ.get("HOME") == os.environ.get("REAL_HOME"):
    sys.exit("FAIL not on a hidden screen with a throwaway HOME (DISPLAY=%r)" % d)
import wire  # noqa: E402,F401  (finds the library)
from nfua_common.testing import fdcheck, qt_exit  # noqa: E402  (stand-in portal + checks, 0.2.17)

count = fails = 0


def check(what, ok, detail=None):
    global count, fails
    count += 1
    fails += not ok
    print("%s %s%s" % ("PASS" if ok else "FAIL", what, "" if ok else "   %r" % (detail,)), flush=True)


HOME = os.path.expanduser("~")
portal = fdcheck.Portal([{"code": 0, "uris": ["file:///usr/bin/backup%20tool"]},
                         {"code": 0, "uris": ["file://%s/Exports" % HOME]}])     # then Cancel
check("the stand-in portal owns the name on the private bus", portal.ready)
from PyQt6.QtWidgets import QApplication, QLineEdit, QWidget  # noqa: E402
app = QApplication(sys.argv)
import app as appmod  # noqa: E402
import dialogs  # noqa: E402

w = QWidget()
w.program = QLineEdit(w)
w.exported = []
w.current_task = lambda: "task"
w.allowed = lambda key, t: True
w.changes = types.SimpleNamespace(export=lambda t, folder: w.exported.append((t, folder)))
w.show()
app.processEvents()
n = len(portal.calls())
dialogs.ProgramFields._browse(w)
fdcheck.expect(check, portal.calls()[n:], "Start a program > Browse", "open", "Open", folder=HOME)
check("...the program goes in", w.program.text() == "/usr/bin/backup tool", w.program.text())
n = len(portal.calls())
appmod.TaskScheduler.do_action(w, "export")
fdcheck.expect(check, portal.calls()[n:], "Export Task", "folder", "Export Task", folder=HOME)
check("...the task is exported into the chosen folder", w.exported == [("task", os.path.join(HOME, "Exports"))], w.exported)
n = len(portal.calls())
appmod.TaskScheduler.do_action(w, "export")
check("...Cancel exports nothing", len(w.exported) == 1 and len(portal.calls()) == n + 1, w.exported)
fdcheck.no_qfiledialog(check, HERE)
portal.stop()
print("filedialog: %d passed, %d failed" % (count - fails, fails))
qt_exit(1 if fails else 0)
