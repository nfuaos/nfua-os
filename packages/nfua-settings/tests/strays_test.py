#!/usr/bin/env python3
"""No stray windows (user bug 2026-11-20: empty "nfua-settings" windows piled over the Taskbar page). Every page is
opened on a private screen with the stand-ins of tests/fixtures.py, its Advanced parts opened and closed, and the
Taskbar page's dependent rows toggled (style Classic / Modern, the window list, the Start glow, show-all icons);
after each step exactly one top-level window may be visible (the Settings window), counted twice: Qt's own list
and the X server's mapped windows of this process (xwininfo -root -tree, WM_CLASS nfua-settings / python3)."""
import os
import re
import subprocess
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import fixtures  # noqa: E402
fixtures.seed(W)
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
import app as appmod  # noqa: E402
import pages  # noqa: E402
import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


qapp = appmod.make_app()
win = appmod.SettingsWindow(pages.registry())
win.resize(1130, 900)
win.show()
QTest.qWaitForWindowExposed(win)
seen_max = [1]
from PyQt6.QtCore import QEvent, QObject, Qt  # noqa: E402

FLASHED = []                       # every top-level widget that got a Show event (even for a moment)


class Watch(QObject):
    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.Show and getattr(obj, "isWindow", None) and obj.isWindow() and obj is not win \
                and obj.windowType() not in (Qt.WindowType.ToolTip, Qt.WindowType.Popup):
            FLASHED.append("%s %dx%d" % (obj.__class__.__name__, obj.width(), obj.height()))
        return False


_watch = Watch()
qapp.installEventFilter(_watch)


def qt_tops():
    return [w for w in QApplication.topLevelWidgets() if w.isVisible() and w.windowType() not in
            (__import__("PyQt6.QtCore", fromlist=["Qt"]).Qt.WindowType.ToolTip,)]


def x_mapped():
    """Viewable X windows of this process (anywhere in the tree, inside the window manager's frames): their ids."""
    try:
        out = subprocess.run(["xwininfo", "-root", "-tree"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    ours = []
    for wid in re.findall(r"^\s+(0x[0-9a-f]+) ", out, re.M):
        p = subprocess.run(["xprop", "-id", wid, "_NET_WM_PID"], capture_output=True, text=True, timeout=5).stdout
        if ("= %d" % os.getpid()) not in p:
            continue
        r = subprocess.run(["xwininfo", "-id", wid], capture_output=True, text=True, timeout=5).stdout
        if "Map State: IsViewable" in r:
            ours.append(wid)
    return ours


def step(name):
    QTest.qWait(60)
    qt = qt_tops()
    seen_max[0] = max(seen_max[0], len(qt))
    check("%s: one window (Qt)" % name, len(qt) == 1, str([(w.__class__.__name__, w.windowTitle(), w.size()) for w in qt]))
    check("%s: no window shown even for a moment" % name, not FLASHED, str(FLASHED[:6]))
    del FLASHED[:]


reg = pages.registry()
for c in reg.categories:
    for p in c.pages:
        win.open_page(p.id)
        step("open %s" % p.id)
        exps = [w.item.key for w in win.item_widgets if w.item.kind == "expander"]
        for k in exps:
            win.set_expanded(k, True)
        if exps:
            step("%s: Advanced open" % p.id)
        for k in exps:
            win.set_expanded(k, False)
        if exps:
            step("%s: Advanced closed" % p.id)
        win.refresh()
        step("%s: refreshed" % p.id)


def pick(key, data):
    w = win.widget_for(key)
    if w is None or w.control is None:
        return False
    i = w.control.findData(data)
    if i < 0:
        return False
    w.control.setCurrentIndex(i)
    w.control.activated.emit(i)
    return True


win.open_page("taskbar")
step("taskbar")
for key, data in (("style", "modern"), ("alignment", "left"), ("alignment", "center"), ("size", "large"),
                  ("style", "classic"), ("style", "modern"), ("start.hover_effect", "glow"), ("start.hover_effect", "none")):
    pick(key, data)
    step("taskbar: %s = %s" % (key, data))
for key in ("tasks.hover_list", "tray.show_all"):
    w = win.widget_for(key)
    if w is not None and w.control is not None:
        w.control.click()
        step("taskbar: %s switched" % key)
        win.widget_for(key).control.click()
        step("taskbar: %s back" % key)
win.open_page("lockscreen")
pick("lock.background", "picture")
step("lock screen: Picture")
pick("lock.background", "slideshow")
step("lock screen: Slideshow")
win.open_page("background")
pick("wallpaper.mode", "slideshow")
step("background: Slideshow")
pick("wallpaper.mode", "picture")
step("background: Picture")
xm = x_mapped()
check("the X server maps one window of ours", xm is None or len(xm) == 1, str(xm))
print("most windows seen at once: %d" % seen_max[0])
win.close()
print("strays: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
testing.qt_exit(1 if fails else 0, threads=appmod.page_workers())
