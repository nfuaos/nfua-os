#!/usr/bin/env python3
"""Startup and Recovery's registry-file Save and the Environment Variables Browse... buttons (a variable's
folder / file, a list entry's folder) open the shell's file dialog through nfua_common.qt.filedialog
(FileChooser portal; Qt's dialog only as fallback) with the same title, start folder, file name and
filter as before. A stand-in portal on the hidden session's private bus (nfua_common.testing.fdcheck) records the
calls and answers; nothing real is opened, written or changed (saving is a stand-in here).
Run through tests/all.sh (nfua_hidden --allow org.freedesktop.portal.Desktop)."""
import os
import sys
import types

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0") or not os.environ.get("W") or os.environ.get("HOME") == os.environ.get("REAL_HOME"):
    sys.exit("FAIL not on a hidden screen with a throwaway HOME (DISPLAY=%r)" % d)
from nfua_common.testing import fdcheck, qt_exit  # noqa: E402  (stand-in portal + checks, 0.2.17)

count = fails = 0


def check(what, ok, detail=None):
    global count, fails
    count += 1
    fails += not ok
    print("%s %s%s" % ("PASS" if ok else "FAIL", what, "" if ok else "   %r" % (detail,)), flush=True)


HOME = os.path.expanduser("~")
TOOLS = os.path.join(HOME, "tools")
os.makedirs(TOOLS, exist_ok=True)
open(os.path.join(TOOLS, "run.sh"), "w").close()
portal = fdcheck.Portal([{"code": 0, "uris": ["file://%s/clock" % HOME]},           # registry file: no .reg typed
                         {"code": 0, "uris": ["file://%s/my%%20bin" % HOME]},        # variable: folder
                         {"code": 1},                                                # variable: file, Cancel
                         {"code": 1}])                                               # list entry: Cancel
check("the stand-in portal owns the name on the private bus", portal.ready)
from PyQt6.QtWidgets import QApplication, QLineEdit, QListWidget, QWidget  # noqa: E402
qapp = QApplication(sys.argv)
import envd  # noqa: E402
import envdlg  # noqa: E402
import startup  # noqa: E402

w = QWidget()
w.saved, w.said = [], []
w.save_reg = w.saved.append
w.app = types.SimpleNamespace(message=lambda *a, **k: w.said.append(a[2] if len(a) > 2 else a))
w.value = QLineEdit(w)
w.list = QListWidget(w)
w.show()
qapp.processEvents()


def step(label, call, *a, **k):
    n = len(portal.calls())
    call()
    fdcheck.expect(check, portal.calls()[n:], label, *a, **k)


step("Startup and Recovery > registry file", lambda: startup.Startup.save_reg_dialog(w), "save",
     "Save registry file", folder=HOME, name=startup.REG_NAME, filters="Registry files (*.reg)")
check("...saved with .reg added, and the info message", w.saved == [os.path.join(HOME, "clock.reg")] and len(w.said) == 1,
      (w.saved, w.said))
w.value.setText(TOOLS)
step("variable > Browse Directory", lambda: envdlg.EditVar.browse(w, True), "folder", "Browse For Folder", folder=TOOLS)
check("...the folder goes in", w.value.text() == os.path.join(HOME, "my bin"), w.value.text())
w.value.setText(os.path.join(TOOLS, "run.sh"))
step("variable > Browse File (its value a file: its folder)", lambda: envdlg.EditVar.browse(w, False), "open",
     "Browse For File", folder=TOOLS)
check("...Cancel leaves the value", w.value.text() == os.path.join(TOOLS, "run.sh"), w.value.text())
step("list entry > Browse", lambda: envdlg.ListEdit.browse(w), "folder", "Browse For Folder", folder=envd.home())
check("...Cancel adds nothing", w.list.count() == 0, w.list.count())
fdcheck.no_qfiledialog(check, HERE)
portal.stop()
print("filedialog: %d passed, %d failed" % (count - fails, fails))
qt_exit(1 if fails else 0)
