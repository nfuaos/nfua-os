#!/usr/bin/env python3
"""Browse... opens the shell's file dialog through nfua_common.qt.filedialog (FileChooser portal; Qt's
dialog only as fallback): title "Browse", the home folder, Programs / All files; the chosen path goes
in quoted when it has a space. A stand-in portal on the hidden session's private bus (nfua_common.testing.fdcheck)
records the calls and answers; nothing real is opened or started.
Run through tests/all.sh (nfua_hidden --allow org.freedesktop.portal.Desktop)."""
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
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
portal = fdcheck.Portal([{"code": 0, "uris": ["file://%s/My%%20Folder/tool.sh" % HOME]}])     # then Cancel
check("the stand-in portal owns the name on the private bus", portal.ready)
from PyQt6.QtWidgets import QApplication, QComboBox, QPushButton, QWidget  # noqa: E402
app = QApplication(sys.argv)
import app as runapp  # noqa: E402

box = QWidget()
box.ctx = types.SimpleNamespace(home=HOME)
box.combo = QComboBox(box)
box.combo.setEditable(True)
box.ok = QPushButton(box)
box.typed = ""
box.text = box.combo.currentText
box.show()
app.processEvents()
n = len(portal.calls())
runapp.RunDialog.choose_file(box)
fdcheck.expect(check, portal.calls()[n:], "Browse...", "open", "Browse", folder=HOME, filters="Programs (*);;All files (*)")
want = '"%s/My Folder/tool.sh"' % HOME
check("...the chosen path goes in, quoted for its space", box.combo.currentText() == want and box.typed == want,
      (box.combo.currentText(), box.typed))
n = len(portal.calls())
runapp.RunDialog.choose_file(box)
check("...Cancel leaves the box as it was", box.combo.currentText() == want and len(portal.calls()) == n + 1)
fdcheck.no_qfiledialog(check, ROOT)
portal.stop()
print("filedialog: %d passed, %d failed" % (count - fails, fails))
testing.qt_exit(1 if fails else 0)
