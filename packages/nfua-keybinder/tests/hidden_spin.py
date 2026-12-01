#!/usr/bin/python3
"""The up / down buttons of the number boxes (inside nfua_hidden only, 4K at 200 %, Qt scales):
the overlay settings' idle box in dark and light: theme button colours, arrows >= 3:1 against
them and not under the x-height, up / down clicks, hover, dimmed when disabled; before / after
pictures (spin-*.png in the shots folder)."""
import os
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tests"))
from nfua_keybinder import lib  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("spin")
DISPLAY = os.environ.get("DISPLAY", "")
num = DISPLAY.split(":")[-1].split(".")[0]
if not num.isdigit() or int(num) < 100:
    print("FAIL not on a hidden screen (%r): nothing done" % DISPLAY)
    sys.exit(t.finish() or 1)
W = os.environ["W"]
SHOTS = os.environ.get("NFUA_KEYBINDER_SHOTS") or os.path.join(W, "shots")
os.makedirs(SHOTS, exist_ok=True)

from PyQt6.QtWidgets import QApplication  # noqa: E402
import spin_check  # noqa: E402
from nfua_keybinder import editor, look  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv[:1])


def spin(ms=50):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)


class NoBindings:
    def active(self):
        return []


def run(mode):
    look.use(mode)
    dlg = editor.OverlayDialog(NoBindings())
    dlg.show()
    spin(300)
    t.eq(dlg.devicePixelRatio(), 2.0, "%s: drawn at 200 %% (Qt scales)" % mode)
    spin_check.check(t, dlg.idle, dlg, dict(look.COLOURS, **editor.spin_colours()), 1.0, dlg.setStyleSheet,
                     editor.dialog_qss(spin=False), editor.dialog_qss(), SHOTS, "idle-" + mode, spin,
                     "%s idle box" % mode)
    dlg.close()
    dlg.deleteLater()
    spin(50)


def test_dark():
    run("dark")


def test_light():
    run("light")


for fn in (test_dark, test_light):
    t.section(fn)
look.use("dark")
print("shots: %s" % SHOTS)
testing.qt_exit(t, app=app)
