#!/usr/bin/env python3
"""System > Display: the brightness slider, on a private screen with a sandbox HOME (run by
tests/all.sh). The monitor is a stand-in `ddcutil` (tests/fakeddc.py); `brightness-toggle` is a
copy of the user's real script running against that stand-in, so its lock and its read-back are
the real ones. The real brightness is never read or changed here."""
import json
import os
import pwd
import sys
import time

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
assert os.environ.get("XDG_RUNTIME_DIR", "").startswith(W + "/"), "private runtime folder required"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
import fixtures  # noqa: E402
fixtures.seed(W)
os.environ.update(fixtures.seed_storage(W))
RT = os.environ["XDG_RUNTIME_DIR"]
fixtures.w(W + "/bin/ddcutil", '#!/bin/bash\nexec /usr/bin/python3 "%s/fakeddc.py" "$@"\n' % HERE, 0o755)
fixtures.w(W + "/bin/logger", '#!/bin/bash\necho "logger $*" >> "$NFUA_SETTINGS_CALLS"\n', 0o755)
real_script = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".local", "bin", "brightness-toggle")
REAL = os.path.isfile(real_script)
if REAL:
    with open(real_script) as f:
        body = f.read()
else:                                             # the same contract, shortest form
    body = ('#!/bin/bash\nexec 9>"$XDG_RUNTIME_DIR/brightness-toggle.lock"\nflock -n 9 || exit 0\n'
            'ddcutil --bus 7 --noverify setvcp 10 "$1" || exit 1\n')
fixtures.w(W + "/bin/brightness-toggle", body.replace("#!/bin/bash\n", '#!/bin/bash\necho "brightness-toggle $*" >> "$NFUA_SETTINGS_CALLS"\n', 1), 0o755)
fixtures.w(W + "/ddc.json", json.dumps({"v": 60}))

from PyQt6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402
import app as appmod  # noqa: E402
import brightness  # noqa: E402
import pages  # noqa: E402
import store  # noqa: E402
from nfua_common.qt import widgets  # noqa: E402
from nfua_common.testing import keys  # noqa: E402
from nfua_common.testing import mouse as tmouse  # noqa: E402

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def calls():
    try:
        with open(os.environ["NFUA_SETTINGS_CALLS"]) as f:
            return f.read().splitlines()
    except OSError:
        return []


def monitor():
    with open(W + "/ddc.json") as f:
        return json.load(f)["v"]


def set_monitor(v):
    fixtures.w(W + "/ddc.json", json.dumps({"v": v}))


def pump(ms=80):
    QTest.qWait(ms)


def settle(seconds=8.0):
    end = time.time() + seconds
    pump(60)
    while time.time() < end and (bw.busy or bw.pending is not None or bw.want_read or bw.gap.isActive()):
        pump(30)
    pump(60)


def toggles(since):
    return [c for c in calls()[since:] if c.startswith("brightness-toggle ")]


# ---------------------------------------------------------------- the back end
check("the user's real brightness-toggle is what runs against the stand-in monitor", REAL, real_script)
check("read: the monitor's value, bus found once and cached in the private runtime folder",
      brightness.read() == 60 and open(RT + "/brightness-toggle.bus").read().strip() == "7")
n = len(calls())
check("write: through brightness-toggle N", brightness.write(45) is True and monitor() == 45 and toggles(n) == ["brightness-toggle 45"], str(calls()[n:]))
check("every talk to the monitor happened under the lock",
      [c for c in calls() if c.startswith("ddcutil") and ("getvcp" in c or "setvcp" in c)] != [] and
      not [c for c in calls() if "NOLOCK" in c], str([c for c in calls() if "NOLOCK" in c]))
check("values are kept in 0..100", brightness.write(250, verify=True) is True and monitor() == 100 and brightness.write(-5) and monitor() == 0)
set_monitor(60)

# ---------------------------------------------------------------- the page
qapp = appmod.make_app()
reg = pages.registry()
items = reg.pages["display"].build()
check("Display: the slider replaced the toggle button", [it.kind for it in items if it.key == "brightness"] == ["custom"] and
      not [it for it in items if it.kind == "button" and "60" in (it.button or "")])
win = appmod.SettingsWindow(reg)
win.show_first()
QTest.qWaitForWindowExposed(win)
win.open_page("display")
pump(200)
widgets.raise_window(win)
win.activateWindow()
pump(300)
keys.target(int(win.winId()))
bw = win.widget_for("brightness").control
s = bw.slider
settle()
check("slider 0..100, shows the monitor's value", (s.minimum(), s.maximum()) == (0, 100) and s.value() == 60 and
      bw.value.text() == "60" and s.isEnabled() and not bw.note.isVisible(), "%s %s" % (s.value(), bw.value.text()))
check("the slider has Windows 10's width (300 logical = 600 screen pixels at 200 %), not the page's",
      s.width() == 300 and int(s.width() * s.devicePixelRatioF()) == 600 and bw.width() > 500, "%s in %s" % (s.width(), bw.width()))
check("left-aligned, the number right after it", s.mapTo(bw, s.rect().topLeft()).x() == 0 and
      0 < bw.value.x() - (s.x() + s.width()) <= 20, "%s %s" % (s.x(), bw.value.x()))
win.grab().save(os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "shots", "display-brightness-slider.png"))
check("the last value is remembered for the next opening", store.own_get("brightness_last") == 60)


def at(value):
    """Device-pixel point of the slider's handle for a value."""
    x = 4 + (s.width() - 8) * value / 100.0
    p = s.mapToGlobal(QPoint(int(round(x)), s.height() // 2))
    r = s.devicePixelRatioF()
    return int(p.x() * r), int(p.y() * r)


# a real drag: bounded writes while moving, the final value always sent
n = len(calls())
t0 = time.time()
tmouse.drag(at(60), at(91), steps=60, step=0.02)
moved = time.time() - t0
settle()
sent = toggles(n)
check("drag: the slider follows the pointer", abs(s.value() - 91) <= 1, str(s.value()))
check("drag: the value it ended on reached the monitor", monitor() == s.value() and sent[-1] == "brightness-toggle %d" % s.value(), "%s %s" % (monitor(), sent))
check("drag: at most about five writes a second (the newest value wins), not one per step",
      2 <= len(sent) <= int(moved / 0.2) + 3 and len(sent) < 20, "%d writes in %.1f s: %s" % (len(sent), moved, sent))
check("drag: every write was a whole brightness-toggle call under its lock, none overlapping",
      not [c for c in calls()[n:] if "NOLOCK" in c] and monitor() == s.value())
check("the window stayed live during the writes", bw.value.text() == str(s.value()))

# keyboard and wheel
s.setFocus()
pump(100)
v = s.value()
keys.press("Left")
settle()
check("Left: one step down, sent", s.value() == v - 1 and monitor() == v - 1, "%s %s" % (s.value(), monitor()))
keys.press("Next")
settle()
check("Page Down: ten down, sent", s.value() == v - 11 and monitor() == v - 11, "%s %s" % (s.value(), monitor()))
keys.press("Prior")
settle()
check("Page Up: ten up, sent", s.value() == v - 1 and monitor() == v - 1)
keys.press("Home")
settle()
check("Home: 0", s.value() == 0 and monitor() == 0, "%s %s" % (s.value(), monitor()))
keys.press("End")
settle()
check("End: 100", s.value() == 100 and monitor() == 100)
tmouse.move(*at(50))
pump(100)
tmouse.scroll(-2)
settle()
check("wheel: moves it and sends the value", s.value() < 100 and monitor() == s.value(), "%s %s" % (s.value(), monitor()))

# changes made elsewhere: shown after the window gets the focus, nothing polled while idle
set_monitor(35)
n = len(calls())
pump(1500)
check("idle: nothing is polled", calls()[n:] == [] and s.value() != 35, str(calls()[n:]))
QApplication.sendEvent(win, QEvent(QEvent.Type.WindowActivate))
settle()
check("a change made elsewhere shows when the window gets the focus", s.value() == 35 and bw.value.text() == "35" and
      not toggles(n), "%s %s" % (s.value(), calls()[n:]))
set_monitor(72)
win.open_page("about")
pump(100)
win.open_page("display")
bw = win.widget_for("brightness").control
s = bw.slider
check("meanwhile the last known value is shown", s.value() == 35, str(s.value()))
settle()
check("... and the real one after the page is shown", s.value() == 72)

# the monitor does not answer
open(W + "/ddc.fail", "w").close()
boxes = len([w_ for w_ in QApplication.topLevelWidgets() if isinstance(w_, QMessageBox)])
QApplication.sendEvent(win, QEvent(QEvent.Type.WindowActivate))
settle()
check("no answer: the slider greys out with one line, no error box", not s.isEnabled() and bw.note.isVisible() and
      "does not answer" in bw.note.text() and
      len([w_ for w_ in QApplication.topLevelWidgets() if isinstance(w_, QMessageBox)]) == boxes, bw.note.text())
os.remove(W + "/ddc.fail")
QApplication.sendEvent(win, QEvent(QEvent.Type.WindowActivate))
settle()
check("the monitor answers again: the slider is back", s.isEnabled() and not bw.note.isVisible() and s.value() == 72)
s.setFocus()
open(W + "/ddc.fail", "w").close()
keys.press("Left")
settle()
check("a write that fails greys it out too", not s.isEnabled() and bw.note.isVisible() and monitor() == 72)
os.remove(W + "/ddc.fail")
QApplication.sendEvent(win, QEvent(QEvent.Type.WindowActivate))
settle()
check("... and the slider shows the monitor's real value again", s.isEnabled() and s.value() == 72)
check("brightness page text has no dev-PC shortcut hints",
      all(bad not in bw.stored.text() for bad in ("brightness-toggle", "Alt+Q", "Alt+Z")), bw.stored.text())
check("qt crash hook installed", sys.excepthook is not sys.__excepthook__)

# AUD-11: fallback when brightness-toggle is absent -> nfua-osd, then ddcutil under flock
_orig_tool = store.tool
try:
    osd_script = W + "/bin/nfua-osd"
    fixtures.w(osd_script,
               '#!/bin/bash\necho "nfua-osd $*" >> "$NFUA_SETTINGS_CALLS"\n'
               'if [ "$1" = "--get-brightness" ]; then\n'
               '  echo \'{"level": 50, "default": "ddc:7", "devices": [{"id": "ddc:7", "kind": "ddc", "level": 50}]}\'\n'
               'fi\nexit 0\n', 0o755)
    store.tool = lambda name: osd_script if name == "nfua-osd" else None
    n = len(calls())
    check("write without brightness-toggle uses nfua-osd ddc:<bus>",
          brightness.write(55) is True and any("nfua-osd brightness 55 --device ddc:7" in c for c in calls()[n:]),
          str(calls()[n:]))
    store.tool = lambda _name: None
    n = len(calls())
    check("write without brightness-toggle or nfua-osd falls back to ddcutil under flock",
          brightness.write(42) is True and monitor() == 42 and
          any(c.startswith("ddcutil --bus 7") and "setvcp 10 42" in c and "[locked]" in c for c in calls()[n:]),
          str(calls()[n:]))
finally:
    store.tool = _orig_tool

os.makedirs(os.path.join(ROOT, "shots"), exist_ok=True)
check("screenshot", win.grab().save(os.path.join(ROOT, "shots", "page-display.png")))
keys.close()
for w_ in QApplication.topLevelWidgets():
    w_.close()
    w_.deleteLater()
win = bw = s = None
pump(200)
print("brightness: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
# end as the app itself ends (no interpreter teardown with Qt alive: it could crash after ALL OK)
from nfua_common.qt import leave as _leave  # noqa: E402
_leave.leave(1 if fails else 0, threads=__import__("app").page_workers())
