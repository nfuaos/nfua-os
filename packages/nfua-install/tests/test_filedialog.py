#!/usr/bin/env python3
"""Add an AppImage opens the shell's file dialog through nfua_common.qt.filedialog (FileChooser portal;
Qt's dialog only as fallback) with the same title, start folder and filters as before. A stand-in portal
on the hidden session's private bus (nfua_common.testing.fdcheck) records the calls and answers; nothing real is
opened or installed (the next step is a stand-in here).
Run through tests/all.sh (nfua_hidden --allow org.freedesktop.portal.Desktop)."""
import os
import sys
import types

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path[:0] = [HERE, REPO]
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0") or not os.environ.get("W") or os.environ.get("HOME") == os.environ.get("REAL_HOME"):
    sys.exit("FAIL not on a hidden screen with a throwaway HOME (DISPLAY=%r)" % d)
from nfua_common import testing   # noqa: E402
from nfua_common.testing import fdcheck  # noqa: E402  (stand-in portal + checks, 0.2.17)

count = fails = 0


def check(what, ok, detail=None):
    global count, fails
    count += 1
    fails += not ok
    print("%s %s%s" % ("PASS" if ok else "FAIL", what, "" if ok else "   %r" % (detail,)), flush=True)


HOME = os.path.expanduser("~")
portal = fdcheck.Portal([{"code": 0, "uris": ["file://%s/Downloads/My%%20Tool.AppImage" % HOME]}])     # then Cancel
check("the stand-in portal owns the name on the private bus", portal.ready)
from PyQt6.QtWidgets import QApplication, QWidget  # noqa: E402
qapp = QApplication(sys.argv)
from nfua_install.ui import app as appmod  # noqa: E402

opened = []
fake = types.SimpleNamespace(win=QWidget(), open_file=opened.append)
fake.win.show()
qapp.processEvents()
FILTERS = "AppImages (*.AppImage *.appimage);;All files (*)"
n = len(portal.calls())
appmod.App.add_appimage(fake)
fdcheck.expect(check, portal.calls()[n:], "Add an AppImage", "open", "Add an AppImage", folder=HOME, filters=FILTERS)
check("...the chosen file goes on to its page", opened == [os.path.join(HOME, "Downloads", "My Tool.AppImage")], opened)
n = len(portal.calls())
appmod.App.add_appimage(fake)
check("...Cancel opens nothing", len(opened) == 1 and len(portal.calls()) == n + 1, opened)
fdcheck.no_qfiledialog(check, REPO)
portal.stop()
print("filedialog: %d passed, %d failed" % (count - fails, fails))
testing.qt_exit(1 if fails else 0, app=qapp)
