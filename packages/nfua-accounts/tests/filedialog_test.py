#!/usr/bin/env python3
"""The picture Browse... buttons (Change your picture; the account page) open the shell's file dialog
through nfua_common.qt.filedialog (FileChooser portal; Qt's dialog only as fallback), with the same
title, start folder and filter as before. A stand-in portal on the hidden session's private bus
(nfua_common.testing.fdcheck) records the calls and answers; nothing real is opened or written.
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
from PyQt6.QtWidgets import QApplication, QWidget   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

t = Checks("filedialog")


def check(what, ok, detail=None):
    t.ok(ok, what, detail)


PICS = os.path.join(os.path.expanduser("~"), "Pictures")
os.makedirs(PICS, exist_ok=True)
FILTER = "Pictures (*.png *.jpg *.jpeg *.bmp *.gif *.webp)"
portal = fdcheck.Portal([{"code": 0, "uris": ["file://%s/me%%20too.png" % PICS]}])     # then Cancel; before Qt asks
check("the stand-in portal owns the name on the private bus", portal.ready)          # the bus for its settings
app = QApplication(sys.argv)

import accountdialogs as AD   # noqa: E402
import cpl   # noqa: E402


class Owner(QWidget):
    """Stands in for the dialog / window: only what browse() touches."""

    def __init__(self):
        super().__init__()
        self.picked = []

    def pick(self, path):
        self.picked.append(path)

    pick_file = pick


w = Owner()
w.show()
app.processEvents()
n = len(portal.calls())
AD.PictureDialog.browse(w)
fdcheck.expect(check, portal.calls()[n:], "Change your picture > Browse", "open", "Open", folder=PICS, filters=FILTER)
check("...the chosen picture goes on (URI decoded)", w.picked == [os.path.join(PICS, "me too.png")], w.picked)
n = len(portal.calls())
cpl.UserAccounts.browse_picture(w)
fdcheck.expect(check, portal.calls()[n:], "account page > Browse", "open", "Open", folder=PICS, filters=FILTER)
check("...Cancel picks nothing", len(w.picked) == 1, w.picked)
os.rmdir(PICS)
n = len(portal.calls())
AD.PictureDialog.browse(w)
fdcheck.expect(check, portal.calls()[n:], "no Pictures folder", "open", "Open", folder="~", filters=FILTER)
fdcheck.no_qfiledialog(check, HERE)
portal.stop()
testing.qt_exit(t)
