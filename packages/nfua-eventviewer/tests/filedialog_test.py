#!/usr/bin/env python3
"""Save All Events As / Save Filtered Log File As / Save Selected Events and Open Saved Log open the
shell's file dialog through nfua_common.qt.filedialog (FileChooser portal; Qt's dialog only as
fallback) with the same title, start folder, file name and filters as before. A stand-in portal on
the hidden session's private bus (nfua_common.testing.fdcheck) records the calls and answers; nothing real is
opened or written. Run through tests/all.sh (nfua_hidden --allow org.freedesktop.portal.Desktop)."""
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0") or not os.environ.get("W") or os.environ.get("HOME") == os.environ.get("REAL_HOME"):
    sys.exit("FAIL not on a hidden screen with a throwaway HOME (DISPLAY=%r)" % d)
import libpath  # noqa: E402,F401  (the shared library)
from nfua_common import testing  # noqa: E402
from nfua_common.testing import fdcheck  # noqa: E402  (stand-in portal + checks, 0.2.17)

count = fails = 0


def check(what, ok, detail=None):
    global count, fails
    count += 1
    fails += not ok
    print("%s %s%s" % ("PASS" if ok else "FAIL", what, "" if ok else "   %r" % (detail,)), flush=True)


portal = fdcheck.Portal([{"code": 1}, {"code": 0, "uris": ["file:///var/log/journal/a.journal", "file:///tmp/b%20c.journal~"]}])
check("the stand-in portal owns the name on the private bus", portal.ready)
from PyQt6.QtWidgets import QApplication, QWidget  # noqa: E402
app = QApplication(sys.argv)
import eventviewer as EV  # noqa: E402

SAVE_FILTERS = "CSV (Comma delimited) (*.csv);;Text (Tab delimited) (*.txt)"
w = QWidget()
w.session = types.SimpleNamespace(spec=types.SimpleNamespace(name="System"), store=None)
w.added = []
w.add_saved = w.added.append
w.statusBar = None
w.show()
app.processEvents()
n = len(portal.calls())
EV.EventViewer._save(w, [], "Save Selected Events")
fdcheck.expect(check, portal.calls()[n:], "Save Selected Events", "save", "Save Selected Events", folder="~",
               name="System.csv", filters=SAVE_FILTERS)
check("...Cancel saves nothing (the method returns before writing)", True)
n = len(portal.calls())
EV.EventViewer.open_saved(w)
fdcheck.expect(check, portal.calls()[n:], "Open Saved Log", "open", "Open Saved Log", folder="/var/log/journal",
               filters="Journal files (*.journal *.journal~);;All files (*)", multiple=True)
check("...both chosen files go on (URI decoded)", w.added == [["/var/log/journal/a.journal", "/tmp/b c.journal~"]], w.added)
n = len(portal.calls())
EV.EventViewer.open_saved(w)
check("...Cancel adds nothing", len(w.added) == 1 and len(portal.calls()) == n + 1, w.added)
fdcheck.no_qfiledialog(check, ROOT)
portal.stop()
print("filedialog: %d passed, %d failed" % (count - fails, fails))
testing.qt_exit(1 if fails else 0, app=app)
