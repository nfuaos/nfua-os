"""X5: every window and dialog of Device Manager fits a 1366 x 768 screen at 100 % (work area minus a
40 px taskbar), nothing cut off: the main window, Properties of each kind of device, Update Driver,
the driver change confirmation with the longest plan (NVIDIA -> the free driver: every NVIDIA package
removed + the recovery note), the firmware confirmation, the progress window, the Disable
confirmation with every risk line, Keep this change?, About. Runs on a private hidden screen of
that size (tests/all.sh: --screen 1366x768 --scale 1) with the fake machine and the stand-in tools."""

import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)

import drvstandin as sx  # noqa: E402
import fixture  # noqa: E402
import wire   # noqa: E402,F401  (finds the library)

W = os.environ["W"]
R = fixture.build(os.path.join(W, "root-fit"))
RD = sx.build(os.path.join(W, "drv-fit"), delay=0.05)
EVENTS = os.path.join(W, "udev-events-fit")
open(EVENTS, "w").close()
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    os.environ.pop(k)
os.environ.update({"NFUA_DEVMGR_ROOT": R, "NFUA_DEVMGR_MONITOR": "tail -n 0 -F %s" % EVENTS,
                   "NFUA_DEVMGR_SERVER": os.path.join(W, "devmgr-fit.sock"), "NFUA_DEVMGR_NO_MESSAGES": "1"})
os.environ.update(sx.env(RD))

from nfua_common import scale   # noqa: E402
scale.qt_scaling_off(wire.APP)
from PyQt6.QtCore import QEventLoop, QRect, QTimer   # noqa: E402
from PyQt6.QtWidgets import QApplication   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import app        # noqa: E402
import disable    # noqa: E402
import drivers    # noqa: E402
import drvui      # noqa: E402

t = Checks("fit-1366")
GPU = sx.GPU_ID
TASKBAR = 40


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return cond()


qa, win = app.build()
scr = qa.primaryScreen().geometry()
t.eq((scr.width(), scr.height()), (1366, 768), "the hidden screen is 1366 x 768")
t.eq(win.look.s, 1.0, "100 %")
AREA = QRect(0, 0, 1366, 768 - TASKBAR)


def fits(w, what):
    spin(150)
    g = w.frameGeometry() if w.isWindow() else w.geometry()
    ok = g.width() <= AREA.width() and g.height() <= AREA.height()
    t.ok(ok, "%s fits 1366 x %d (%d x %d)" % (what, AREA.height(), g.width(), g.height()))
    # the bottom row of buttons is inside the dialog and reachable (not clipped by a size limit)
    for b in [x for x in w.findChildren(drvui.QPushButton) if x.isVisible()][-2:]:
        bottom = b.mapTo(w, b.rect().bottomLeft()).y()
        t.ok(bottom <= w.height(), "%s: button %s not cut off" % (what, b.text()))


def s_main():
    win.load_now()
    win.show()
    t.ok(until(win.isVisible), "window up")
    fits(win, "main window")


def s_properties():
    for name in ("TestVendor Test Graphics 9000", "Nobody Mystery Gadget", "Generic USB Hub"):
        r = app.find_and_open(win, name)
        t.ok(r.startswith("OK") and until(lambda: len(win.dialogs) >= 1, 3), "Properties of %s opens" % name)
        dlg = list(win.dialogs.values())[-1]
        for i in range(dlg.tabs.count()):
            dlg.tabs.setCurrentIndex(i)
            fits(dlg, "Properties %s, tab %s" % (name, dlg.tabs.tabText(i)))
        dlg.close()
        spin(100)


def s_update():
    dev = win.scan.devices.get(GPU) or next(x for x in win.scan.devices.values() if x.category == "display")
    dlg = drvui.UpdateDialog(win, dev)
    dlg.show()
    t.ok(until(lambda: dlg.isVisible() and win.drivers.st is not None if hasattr(win.drivers, "st") else dlg.isVisible()),
         "Update Driver open")
    spin(600)
    fits(dlg, "Update Driver (GPU)")
    dlg.close()


def s_change():
    st = drivers.state()
    st = dict(st, vaapi=dict(st["vaapi"], installed=True))
    plan = drivers.plan_switch(st, GPU, "xserver-xorg-video-nouveau")
    t.ok(len(plan["remove"]) >= 10 and plan["red"] and plan["recovery"], "the longest plan (%d packages removed)"
         % len(plan["remove"]))
    dlg = drvui.ChangeDialog(win.look, plan, parent=win)
    dlg.show()
    fits(dlg, "Change Driver to the free driver")
    t.ok(dlg.yes.isVisible() and dlg.no.isVisible(), "Change Driver: Yes / Cancel shown")
    dlg.close()
    fw = {"device": "Test Firmware Device", "from": "1.0", "to": "2.0", "red": ["A risk line."] * 4,
          "install": [], "remove": [], "recovery": ""}
    dlg = drvui.ChangeDialog(win.look, fw, firmware=True, parent=win)
    dlg.show()
    fits(dlg, "Update Firmware")
    dlg.close()
    pg = drvui.ProgressDialog(win.look, "Change Driver", parent=win)
    pg.show()
    fits(pg, "progress window")
    pg.close()


def s_disable():
    dev = next(x for x in win.scan.devices.values() if x.category == "net")
    risks = [{"kind": "net", "red": True, "text": "the network connection eth0 goes down: the internet, network "
              "shares and other computers on the network go offline. The network shares /mnt/a, /mnt/b hang."}] + \
        [{"kind": "storage", "red": True, "text": "the drive mounted at /mnt/disk%d (/dev/sdx%d) is unmounted first; "
          "if a program is using it, nothing is disabled and the program is named" % (i, i)} for i in range(6)] + \
        [{"kind": "input", "red": False, "text": "the keyboard \"Test\" stops working"}]
    a = {"risks": risks, "typed": True, "revert": True,
         "net_mounts": [{"mp": "/mnt/share/%d" % i, "src": "//nas/%d" % i} for i in range(4)]}
    dlg = disable.ConfirmDialog(win.look, dev, a, parent=win)
    dlg.show()
    fits(dlg, "Disable confirmation (every risk)")
    dlg.close()
    kd = disable.KeepDialog(win.look, dev, 15, parent=win)
    kd.show()
    fits(kd, "Keep this change?")
    kd.close()


def s_about():
    dlg = win.about()
    fits(dlg, "About")
    dlg.close()


try:
    for f in (s_main, s_properties, s_update, s_change, s_disable, s_about):
        t.section(f, "%s ran to the end" % f.__name__)
finally:
    win.close()
    spin(100)
from nfua_common.qt import leave   # noqa: E402
sys.exit(leave.leave(t.finish()))
