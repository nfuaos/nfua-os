#!/usr/bin/env python3
"""The Search settings window's folder pickers (Excluded folders > Add, Locations > Add) open the shell's
folder dialog through nfua_common.qt.filedialog (FileChooser portal; Qt's dialog only as fallback) with
the same title and start folder as before. A stand-in portal on the hidden session's private bus
(tests/fdcheck.py) records the calls and answers; nothing real is indexed or changed (the settings are a
stand-in here). Run through tests/all.sh install (nfua_hidden --allow org.freedesktop.portal.Desktop)."""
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
import fdcheck  # noqa: E402

count = fails = 0


def check(what, ok, detail=None):
    global count, fails
    count += 1
    fails += not ok
    print("%s %s%s" % ("ok:" if ok else "FAIL:", what, "" if ok else "   %r" % (detail,)), flush=True)


portal = fdcheck.Portal([{"code": 0, "uris": ["file:///home/someone/Old%20Stuff"]}, {"code": 1},
                         {"code": 0, "uris": ["file:///srv/media"]}])     # then Cancel
check("the stand-in portal owns the name on the private bus", portal.ready)
from PyQt6.QtWidgets import QApplication, QWidget  # noqa: E402
qapp = QApplication(sys.argv)
import config as C  # noqa: E402
import settings  # noqa: E402

w = QWidget()
w.log = []
w.cfg = types.SimpleNamespace(add_excluded_path=lambda p: w.log.append(("exclude", p)), data={"locations": []},
                              expand_locations=lambda: [], set=lambda k, v: w.log.append(("set", k, v)))
w.load_config = lambda: w.log.append("reload")
w._set_loc_opt = lambda p, k, v: w.log.append(("opt", p, k))
w.fill_locations = lambda: w.log.append("fill")
w.show()
qapp.processEvents()


def step(label, call, *a, **k):
    n = len(portal.calls())
    call()
    fdcheck.expect(check, portal.calls()[n:], label, *a, **k)


step("Excluded folders > Add", lambda: settings.Settings.add_excluded(w), "folder", "Folder to leave out of search", folder=C.HOME)
check("...the folder is left out", w.log == [("exclude", "/home/someone/Old Stuff"), "reload"], w.log)
step("Excluded folders > Add, Cancel", lambda: settings.Settings.add_excluded(w), "folder", "Folder to leave out of search",
     folder=C.HOME)
step("Locations > Add", lambda: settings.Settings.add_location(w), "folder", "Folder to index", folder="/")
check("...the folder is indexed", w.log[2:] == [("set", "locations", [C.tilde("/srv/media")]), ("opt", "/srv/media", "enabled"), "fill"],
      w.log)
step("Locations > Add, Cancel", lambda: settings.Settings.add_location(w), "folder", "Folder to index", folder="/")
check("...Cancel changes nothing", len(w.log) == 5, w.log)
fdcheck.no_qfiledialog(check, ROOT)
portal.stop()
print("%d checks passed, %d failed" % (count - fails, fails))     # the form tests/all.sh counts
testing.qt_exit(1 if fails else 0, app=qapp)
