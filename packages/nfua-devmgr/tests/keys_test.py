"""Access keys with REAL key presses on the private hidden screen, under both keyboard layouts.

The screen gets the session's layouts (us,ua) with setxkbmap on ITS display only; the group is
switched with XkbLockGroup; keys are pressed with XTest by key position (keycodes), exactly as a
keyboard does. Refuses :0. Checks, in the US group and in the Ukrainian group:
  the layout really is active (a plain D gives "d" / "в" in a text field),
  Alt held shows the underlines, Alt released hides them,
  Alt+A opens the Action menu (underlines while it is open, gone after Esc Esc),
  Alt+D in the Driver tab opens Driver File Details with the underlines hidden before and after.
Keys through nfua_common.testing.keys (0.1.6): XTest on the harness's own Xvfb only."""

import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
DISPLAY = os.environ.get("DISPLAY", "")
if DISPLAY in ("", ":0", ":0.0") or not os.environ.get("W"):
    sys.exit("keys_test.py: only on a private hidden screen (use tests/all.sh)")
os.environ["LC_ALL"] = os.environ["LANG"] = "uk_UA.UTF-8"

import fixture   # noqa: E402
import wire   # noqa: E402,F401  (finds the library)

W = os.environ["W"]
os.environ["NFUA_DEVMGR_ROOT"] = fixture.build(os.path.join(W, "root-keys"))
os.environ["NFUA_DEVMGR_MONITOR"] = "off"
os.environ["NFUA_DEVMGR_SERVER"] = os.path.join(W, "devmgr-keys.sock")

from nfua_common.testing.check import Checks   # noqa: E402

t = Checks("keys")
from nfua_common import testing   # noqa: E402
from nfua_common.testing import keys   # noqa: E402  (the shared key sender: own Xvfb only)
t.ok(keys.layouts("us,ua"), "layouts us,ua set on the private screen")


def key(name, press):
    (keys.hold if press else keys.release)(name)


def group(n):
    return keys.group(n)


from nfua_common import scale   # noqa: E402
scale.qt_scaling_off(wire.APP)
from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtWidgets import QApplication, QLineEdit   # noqa: E402

import app   # noqa: E402
from nfua_common.qt import accesskeys   # noqa: E402


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=4.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(30)
    return cond()


def activate(w):
    """Front and active for Qt AND the window manager; later presses wait for it (keys.target)."""
    w.raise_()
    w.activateWindow()
    ok = until(lambda: QApplication.activeWindow() is w)
    keys.target(int(w.window().winId()))
    try:
        keys.wait_active()
    except RuntimeError:
        return False
    return ok


def tap(name):
    keys.press(name)
    spin(60)


def alt(letter):
    keys.hold("alt")
    spin(60)
    keys.press(letter)
    spin(30)
    keys.release("alt")
    spin(120)


qa, win = app.build()
win.load_now()
win.show()
probe = QLineEdit()
probe.setWindowTitle("layout probe")
probe.show()
t.ok(until(lambda: win.isVisible() and probe.isVisible()), "window and probe up")


def run(n, label):
    t.eq(group(n), n, "%s group locked" % label)
    spin(150)
    t.ok(activate(probe), "%s: probe active" % label)
    probe.clear()
    tap("d")
    t.eq(probe.text(), "d" if n == 0 else "в", "%s: the D key types %s" % (label, "d" if n == 0 else "в"))

    t.ok(activate(win), "%s: window active" % label)
    win.tree.setFocus()
    accesskeys.set_shown(False)
    keys.hold("alt")
    t.ok(until(lambda: accesskeys.shown(), 2), "%s: Alt held shows the underlines" % label)
    keys.release("alt")
    spin(150)
    if accesskeys.keyboard_menus_active():
        tap("Escape")
    t.ok(until(lambda: not accesskeys.shown(), 2), "%s: Alt released, underlines gone" % label)

    alt("a")
    pop = QApplication.activePopupWidget()
    t.eq(pop.title() if pop else None, "&Action", "%s: Alt+A opens the Action menu by key position" % label)
    t.ok(accesskeys.shown(), "%s: underlines while the menu is open" % label)
    tap("Escape")
    tap("Escape")
    t.ok(until(lambda: QApplication.activePopupWidget() is None and not accesskeys.shown(), 2),
         "%s: Esc Esc closes it, underlines gone" % label)

    for dlg in list(win.dialogs.values()):
        dlg.close()
    spin(50)
    app.find_and_open(win, "TestVendor Test Graphics 9000")
    until(lambda: len(win.dialogs) == 1, 3)
    dlg = list(win.dialogs.values())[0]
    dlg.tabs.setCurrentIndex(1)
    t.ok(activate(dlg), "%s: Properties dialog active" % label)
    t.ok(not accesskeys.shown(), "%s: no underlines in the dialog at rest" % label)
    alt("d")
    t.ok(until(lambda: getattr(dlg, "driver_details", None) is not None and dlg.driver_details.isVisible(), 3),
         "%s: Alt+D opens Driver File Details by key position" % label)
    dd = getattr(dlg, "driver_details", None)
    if dd is not None:
        activate(dd)
        tap("Escape")
        t.ok(until(lambda: not dd.isVisible(), 2), "%s: Esc closes it" % label)
    t.ok(until(lambda: not accesskeys.shown(), 2), "%s: underlines gone afterwards" % label)
    dlg.close()
    spin(50)


for n, label in ((0, "US"), (1, "Ukrainian")):
    t.section(lambda: run(n, label), "%s section ran to the end" % label)
group(0)
win.close()
probe.close()
testing.qt_exit(t)
