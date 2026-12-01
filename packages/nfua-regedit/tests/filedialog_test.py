#!/usr/bin/env python3
"""File > Export / Import (and Export on a key's menu) open the shell's file dialog through
nfua_common.qt.filedialog (FileChooser portal; Qt's dialog only as fallback) with the same title, start
folder, file name and filters as before. A stand-in portal on the hidden session's private bus
(nfua_common.testing.fdcheck) records the calls and answers; nothing real is opened, read, written or changed (the
export / import steps are stand-ins here).
Run through tests/all.sh (nfua_hidden --allow org.freedesktop.portal.Desktop)."""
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
FILTERS = "Registration Files (*.reg);;All Files (*)"
portal = fdcheck.Portal([{"code": 0, "uris": ["file://%s/desktop%%20keys.reg" % HOME]},
                         {"code": 1},
                         {"code": 0, "uris": ["file://%s/saved.reg" % HOME]}])     # then Cancel
check("the stand-in portal owns the name on the private bus", portal.ready)
from PyQt6.QtWidgets import QApplication, QWidget  # noqa: E402
qapp = QApplication(sys.argv)
import app as appmod  # noqa: E402

w = QWidget()
w.done = []
w.current_path = lambda: ("HKEY_CURRENT_USER", "Desktop Keys")
w.export_to = lambda fn, path=None: w.done.append(("export", fn, path)) or fn
w.import_file = lambda fn, ask=True: w.done.append(("import", fn)) or True
w.show()
qapp.processEvents()


def step(label, call, *a, **k):
    n = len(portal.calls())
    r = call()
    fdcheck.expect(check, portal.calls()[n:], label, *a, **k)
    return r


step("File > Export (the selected key)", lambda: appmod.RegEdit.export_dialog(w), "save", "Export Registry File",
     folder=HOME, name="Desktop_Keys.reg", filters=FILTERS)
check("...exports the key to the chosen file",
      w.done == [("export", os.path.join(HOME, "desktop keys.reg"), ("HKEY_CURRENT_USER", "Desktop Keys"))], w.done)
r = step("Export with no key (the whole registry)", lambda: appmod.RegEdit.export_dialog(w, ()), "save",
         "Export Registry File", folder=HOME, name="registry.reg", filters=FILTERS)
check("...Cancel exports nothing (None)", r is None and len(w.done) == 1, (r, w.done))
step("File > Import", lambda: appmod.RegEdit.import_dialog(w), "open", "Import Registry File", folder=HOME, filters=FILTERS)
check("...the chosen file goes to the import (its preview and questions)", w.done[1:] == [("import", os.path.join(HOME, "saved.reg"))],
      w.done)
r = step("File > Import, Cancel", lambda: appmod.RegEdit.import_dialog(w), "open", "Import Registry File", folder=HOME,
         filters=FILTERS)
check("...Cancel imports nothing (None)", r is None and len(w.done) == 2, (r, w.done))
fdcheck.no_qfiledialog(check, HERE)
portal.stop()
print("filedialog: %d passed, %d failed" % (count - fails, fails))
testing.qt_exit(1 if fails else 0, app=qapp)
