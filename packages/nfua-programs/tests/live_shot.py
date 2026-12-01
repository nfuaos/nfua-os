"""Pictures of the window showing the REAL machine, on a private hidden screen. Read-only:
NFUA_PROGRAMS_READONLY=1 is required; the test opens a confirmation and a refusal (both come
from simulations) and closes them again. It never presses Uninstall.

    nfua_hidden --app nfua-programs --real-home --look fonts,icons,themes --scale 2 --env NFUA_PROGRAMS_READONLY=1 \
        -- python3 tests/live_shot.py
"""

import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0") or os.environ.get("NFUA_PROGRAMS_READONLY") != "1" or os.environ.get("NFUA_PROGRAMS_ROOT"):
    sys.exit("FAIL needs a hidden screen and NFUA_PROGRAMS_READONLY=1")
os.environ["NFUA_PROGRAMS_SERVER"] = os.path.join(os.environ["W"], "live.sock")
os.environ["XDG_CONFIG_HOME"] = os.path.join(os.environ["W"], "config")      # its own state file stays untouched
# the user's REAL Region setting (read-only), not the harness pin: the pictures show what the
# real window shows. "dates: system" follows LC_TIME, set below as in the user's session.
os.environ.pop("LC_ALL", None)                # the session's locale as `locale` prints it on this desktop
os.environ.update(LANG="en_US.UTF-8", LC_TIME="uk_UA.UTF-8", LC_NUMERIC="uk_UA.UTF-8")

import wire   # noqa: E402,F401
from nfua_common import paths, scale   # noqa: E402
os.environ["NFUA_SHELL_REGION"] = ""
os.environ["NFUA_SHELL_REGION_FILE"] = paths.shell_file(
    "region.json", environ={"HOME": os.environ.get("REAL_HOME") or os.path.expanduser("~")})
scale.qt_scaling_off(wire.APP)
from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from nfua_common.qt import widgets   # noqa: E402
from nfua_common.testing import hidden, qt_exit   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402
import app   # noqa: E402

t = Checks("live window")
SHOTS = os.path.join(HERE, "shots")


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(50)
    return cond()


qa, win = app.build()
win.show()
widgets.raise_window(win)
win.reload()
t.ok(until(lambda: win.inv is not None, 30), "the window lists the real machine")
want = len([p for p in win.inv.programs if p.kind == "deb" and not p.system and not p.protected])
t.ok(until(lambda: len(win.sims) >= want, 240), "one simulation per program finished (%d)" % want)
spin(500)
from nfua_common import fmt   # noqa: E402
print("# region: %s" % {k: v for k, v in fmt.region().items() if k in ("numbers", "dates", "file", "pinned")})
print("# sample: %s | %s" % (fmt.date(1794000000), fmt.size(473282560)))
t.ok(hidden.shot(os.path.join(SHOTS, "real-list.png")), "shots/real-list.png")
win.apply_setting = lambda k, v: None          # never write the real settings from here
win.show_tools = True
win.apply_filter()
spin(300)
t.ok(hidden.shot(os.path.join(SHOTS, "real-list-with-tools.png")), "shots/real-list-with-tools.png")
win.show_tools = False
win.apply_filter()
for name, kind, pic in (("google-chrome-stable", "confirm", "real-confirm.png"), ("xfwm4", "refuse", "real-refusal.png")):
    if not win.select_program(name).startswith("OK"):
        continue
    win.request_uninstall()
    ok = until(lambda: win.dialog is not None and win.dialog.kind == kind, 30)
    t.ok(ok, "%s: the %s dialog from the real simulation" % (name, kind))
    spin(300)
    t.ok(hidden.shot(os.path.join(SHOTS, pic)), "shots/" + pic)
    if win.dialog is not None:
        win.dialog.reject()
    until(lambda: win.dialog is None, 5)
print("# status: %s" % {k: v for k, v in win.status().items() if k in ("programs", "by_kind", "system_components", "protected", "read_only")})
win.gen += 1
qt_exit(t)
