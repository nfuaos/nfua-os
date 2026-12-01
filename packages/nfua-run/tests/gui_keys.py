#!/usr/bin/env python3
"""Access keys with REAL key presses (nfua_common.testing.keys on the session's own Xvfb only), under
xfwm4: the underlines of "Open:" and "Browse..." are drawn only while Alt is held (house rule,
nfua_common.qt.accesskeys), and Alt+O / Alt+B work with the US and with the Ukrainian layout.
Every launch goes to the NFUA_RUN_DRYRUN stand-in; Browse... is closed by the test."""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from sandbox import Sandbox  # noqa: E402

DISPLAY = os.environ.get("DISPLAY", "")
if DISPLAY in ("", ":0", ":0.0") or not os.environ.get("W"):
    sys.exit("refusing: not inside a hidden session (DISPLAY=%s)" % DISPLAY)

sb = Sandbox()
for k, v in sb.env.items():
    if k != "PATH":
        os.environ[k] = v
os.environ["PATH"] = sb.bin + ":" + os.environ.get("PATH", "/usr/bin:/bin")
os.environ["NFUA_COMMON_FILEDIALOG"] = "qt"     # Alt+B opens Qt's fallback dialog here (closed by the test)

from nfua_common import scale  # noqa: E402
scale.qt_scaling_off("nfua-run")

from PyQt6.QtCore import QEventLoop, QTimer  # noqa: E402

import app as runapp  # noqa: E402
from nfua_common import x11  # noqa: E402
from nfua_common.qt import accesskeys, widgets  # noqa: E402
from nfua_common import testing  # noqa: E402
from nfua_common.testing import keys  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("run access keys")


def spin(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(30)
    return bool(cond())


def press(combo):
    """A real key on the session's own Xvfb (nfua_common.testing.keys; never :0)."""
    keys.press(combo)
    spin(80)


app, d = runapp.build("", scale_factor=2.0)
d.show()
spin(400)
widgets.raise_window(d)
keys.target(int(d.winId()))
t.ok(until(lambda: x11.active_window() == int(d.winId())), "(the box has the focus)")
t.ok(isinstance(getattr(app, "_nfua_common_accesskey_style", None), accesskeys.Style),
     "build() installs nfua_common.qt.accesskeys")
PARTS = (("Open: label", d.label), ("Browse... button", d.browse))


def grabs():
    spin(80)
    return {name: w.grab().toImage() for name, w in PARTS}


def underlines():
    plain = grabs()
    t.ok(not accesskeys.shown(), "no underlines while Alt is not held")
    keys.hold("alt")
    spin(80)
    t.ok(until(accesskeys.shown), "Alt held: underlines shown")
    lined = grabs()
    for name, _w in PARTS:
        t.ok(lined[name] != plain[name], "Alt held: the %s draws its underline" % name)
    keys.release("alt")
    spin(80)
    t.ok(until(lambda: not accesskeys.shown()), "Alt released: underlines gone")
    t.ok(grabs() == plain, "... and the label and button look as before")


def browse_by_key(sym, layout):
    opened = []

    def close_it():
        w = app.activeModalWidget()
        if w is not None and w is not d:
            opened.append(type(w).__name__)
            w.reject()
        elif not opened:
            QTimer.singleShot(100, close_it)

    d.cancel.setFocus()
    spin(80)
    QTimer.singleShot(150, close_it)
    press("alt+" + sym)
    t.ok(until(lambda: bool(opened)), "%s: Alt+B opens Browse..." % layout, opened)
    spin(200)
    t.ok(until(lambda: not accesskeys.shown()), "%s: no underline left after Alt+B" % layout)


def open_by_key(sym, layout):
    d.cancel.setFocus()
    t.ok(until(lambda: d.cancel.hasFocus()), "(%s: focus on Cancel)" % layout)
    press("alt+" + sym)
    t.ok(until(lambda: d.combo.hasFocus() or d.combo.lineEdit().hasFocus()),
         "%s: Alt+O moves the focus to the Open box" % layout, app.focusWidget())
    t.ok(until(lambda: not accesskeys.shown()), "%s: no underline left after Alt+O" % layout)


def layouts():
    keys.layouts("us,ua")
    keys.group(0)
    open_by_key("o", "US layout")
    browse_by_key("b", "US layout")
    # the session's layouts with Ukrainian active (as after Ctrl+Shift): keys are pressed by
    # position, so "o" is the O KEY, which types Cyrillic shcha in this group
    keys.group(1)
    open_by_key("o", "Ukrainian layout")
    d.combo.setEditText("")
    press("o")
    t.ok(until(lambda: d.text() == "\u0449"), "(the Ukrainian layout is really active: the O key types \u0449)", d.text())
    d.combo.setEditText("")
    browse_by_key("b", "Ukrainian layout")
    keys.group(0)


for fn in (underlines, layouts):
    t.section(fn)
d.close()
t.eq(sb.ran(), [], "no stand-in program was started")
t.eq(sb.launches(), [], "nothing was launched")
sb.cleanup()
testing.qt_exit(t)
