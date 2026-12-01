"""The restore wizard, Configure and Create reopen at their last place and size (nfua_common.qt.winstate.remember,
keys "wizard" / "configure" / "create" in the sandbox's ~/.config/nfua/restore/windows.json), each opened through
the app's own App.window: the first open lies inside the work area; moved and resized, closed and opened again
it comes back at the same rectangle; a stored place off every screen comes back inside the work area; a question
is not remembered. Hidden screen (run through nfua_hidden), on the fake root of tests/fixture.py.
    python3 tests/place_test.py"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
import libpath                                     # noqa: E402,F401
from nfua_common import testing                    # noqa: E402
testing.require_harness()
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    del os.environ[k]
from nfua_common.testing.check import Checks       # noqa: E402

import fixture                                     # noqa: E402

t = Checks("place")
W = tempfile.mkdtemp(prefix="nfua-restore-place-")
fx = fixture.build(os.path.join(W, "w"))
for k, v in fx.env(NFUA_RESTORE_ROOT=fx.root, NFUA_RESTORE_PROC=fx.proc,
                   NFUA_RESTORE_UNAME="6.8.0-50-generic").items():
    os.environ[k] = v

from PyQt6.QtGui import QGuiApplication            # noqa: E402
from nfua_common import config                     # noqa: E402
from nfua_restore import info                      # noqa: E402
from nfua_restore.ui import app as ui              # noqa: E402

qapp = ui.build()
PATH = config.path("nfua/restore", "windows.json")
t.ok(PATH.startswith(os.environ["HOME"] + os.sep), "the place file is in the sandbox HOME", PATH)
a = ui.App(qapp, info.user_ctx(), confirm=lambda dlg: False, restart=lambda: None, modal=False)


def pump(n=40):
    for _ in range(n):
        qapp.processEvents()
        time.sleep(0.01)


def rect(w):
    return (w.x(), w.y(), w.width(), w.height())


def inside(w):
    ar = (w.screen() or QGuiApplication.primaryScreen()).availableGeometry()
    fr = w.frameGeometry()
    return ar.contains(fr.topLeft()) and fr.right() <= ar.right() + 1 and fr.bottom() <= ar.bottom() + 1


def stored(key):
    try:
        return json.load(open(PATH)).get(key, {})
    except (OSError, ValueError):
        return {}


for key, make in (("wizard", lambda: ui.Wizard(a)), ("configure", lambda: ui.ConfigureDialog(a)),
                  ("create", lambda: ui.CreateDialog(a))):
    w = a.window(make())
    pump()
    t.ok(inside(w), "%s, first open: inside the work area" % key, rect(w))
    w.resize(w.width() + 40, w.height() + 20)
    w.move(w.x() + 60, w.y() - 30)
    pump()
    want = rect(w)
    w.reject()                                     # Cancel / Close: the dialog hides
    pump()
    s = stored(key)
    t.eq((s.get("x"), s.get("y"), s.get("w"), s.get("h")), want, "%s: closing saves the place and size" % key)
    w2 = a.window(make())
    pump()
    t.eq(rect(w2), want, "%s, opened again: the same place and size" % key)
    w2.close()
    pump()
    data = json.load(open(PATH))
    data[key] = {"x": 20000, "y": 15000, "w": want[2], "h": want[3], "max": False}
    with open(PATH, "w") as fh:
        json.dump(data, fh)
    w3 = a.window(make())
    pump()
    t.ok(inside(w3), "%s: a place off every screen comes back inside the work area" % key, rect(w3))
    w3.close()
    pump()
t.eq(sorted(json.load(open(PATH))), ["configure", "create", "wizard"], "one key per window kind, nothing else")
q = ui.Question(a, ui.WIZARD, "A question?", name="restart")
a.show(q)
pump()
q.close()
pump()
t.ok(getattr(q, "saver", None) is None and "restart" not in json.load(open(PATH)), "a question is not remembered")
import shutil                                      # noqa: E402
shutil.rmtree(W, ignore_errors=True)
testing.qt_exit(t)
