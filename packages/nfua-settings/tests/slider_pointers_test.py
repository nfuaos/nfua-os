#!/usr/bin/env python3
"""Offscreen Qt regression tests for:
  1. Laptop backlight brightness floor (5 %), +/-1 % readback tolerance, never disabling the
     slider or showing DDC/CI errors on mismatch, and 28-32 px click-to-jump-and-drag sliders.
  2. Mouse Properties -> Pointers tab button layout under Liberation Sans at 100 % and 150 % (plus 200 %).
"""
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (finds nfua-common)

from nfua_common.testing import offscreen  # noqa: E402

TMP = offscreen.setup(app="nfua-settings", scale="1")
os.environ["NFUA_SETTINGS_ROOT"] = TMP + "/root"
os.environ["NFUA_SETTINGS_CALLS"] = TMP + "/calls.log"
os.environ["NFUA_SETTINGS_MOUSE_SERVER"] = TMP + "/run/mouse-test.sock"
os.environ["PATH"] = TMP + "/bin:" + os.environ["PATH"]

from nfua_common.testing.check import Checks  # noqa: E402
import fixtures  # noqa: E402

fixtures.seed(TMP)
fixtures.seed_mouse(TMP)

# Resolve Liberation Sans for both QApplication font and look.styled() sheets.
roles_file = os.path.join(TMP, "font-roles.json")
with open(roles_file, "w", encoding="utf-8") as fh:
    json.dump({"ui": "Liberation Sans"}, fh)
os.environ["NFUA_SHELL_FONT_ROLES_FILE"] = roles_file

import look  # noqa: E402
look._FONTS.clear()
look.use("dark")

from PyQt6.QtCore import QPoint, Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import app as appmod  # noqa: E402
import brightness  # noqa: E402
import brightnesspage  # noqa: E402
import controls  # noqa: E402
import mouseprops  # noqa: E402
import store  # noqa: E402
from nfua_common.testing import clipcheck  # noqa: E402
from nfua_common.qt import leave  # noqa: E402

t = Checks("slider_pointers")
qapp = mouseprops.make_app()


def find_osd_run():
    apps = store.apps_dir()
    for name in ("nfua-osd-dev", "nfua-osd"):
        cand = os.path.join(apps, name, "run.py")
        if os.path.isfile(cand):
            return cand
    return shutil.which("nfua-osd")


OSD_RUN = find_osd_run()
t.ok(OSD_RUN is not None, "nfua-osd runner found", OSD_RUN)

SYSFS = os.path.join(TMP, "sys")
BL_DIR = os.path.join(SYSFS, "class", "backlight", "test_backlight")
os.makedirs(BL_DIR, exist_ok=True)


def set_sysfs_panel(raw, mx, kind="raw"):
    for fname, val in (("type", kind), ("brightness", raw), ("max_brightness", mx)):
        with open(os.path.join(BL_DIR, fname), "w", encoding="utf-8") as fh:
            fh.write("%s\n" % val)
    ab = os.path.join(BL_DIR, "actual_brightness")
    if os.path.lexists(ab):
        os.unlink(ab)
    os.symlink("brightness", ab)


def read_sysfs_raw():
    with open(os.path.join(BL_DIR, "brightness"), encoding="utf-8") as fh:
        return int(fh.read().strip())


os.environ["NFUA_OSD_SYSFS"] = SYSFS
os.environ["NFUA_OSD_LOGIND_BUS"] = "unix:path=/nonexistent/no-logind"
if OSD_RUN and OSD_RUN.endswith(".py"):
    fixtures.w(
        TMP + "/bin/nfua-osd",
        '#!/bin/bash\nexec "%s" "%s" "$@"\n' % (sys.executable, OSD_RUN),
        0o755,
    )
elif OSD_RUN:
    fixtures.w(TMP + "/bin/nfua-osd", '#!/bin/bash\nexec "%s" "$@"\n' % OSD_RUN, 0o755)


def settle(bw, seconds=5.0):
    end = time.time() + seconds
    QTest.qWait(40)
    while time.time() < end and (bw.busy or bw.pending is not None or bw.want_read or bw.gap.isActive()):
        QTest.qWait(25)
    QTest.qWait(40)


def slider_x_for(s, pct):
    lo, hi = s.minimum(), s.maximum()
    frac = (pct - lo) / max(1, hi - lo)
    return max(1, min(s.width() - 2, int(round(4 + (s.width() - 8) * frac))))


# ---------------------------------------------------------------- 1. M-66: laptop backlight + slider hit box
set_sysfs_panel(2441, 4882)
p = brightness.panel()
t.ok(p is not None and p.get("id") == "backlight:test_backlight" and p.get("min") == 5,
     "brightness.panel() exposes min=5 for internal panel", p)
t.ok(brightness.write(0, verify=True) is True and read_sysfs_raw() == 245,
     "brightness.write(0, verify=True) floors at 5 % (raw 245) and succeeds", read_sysfs_raw())
t.ok(brightness.write(5, verify=True) is True and read_sysfs_raw() == 245,
     "brightness.write(5, verify=True) succeeds at floor 5 %", read_sysfs_raw())

# +/-1 % readback rounding tolerance: max_brightness=40 -> 7 % writes raw 3 -> reads back 8 %.
set_sysfs_panel(20, 40)
t.ok(brightness.write(7, verify=True) is True and brightness.read() == 8,
     "brightness.write accepts +/-1 % readback rounding (7 % -> 8 %)", brightness.read())

# Widget test with standard laptop panel (max 4882, initial 50 %).
set_sysfs_panel(2441, 4882)
bw = brightnesspage.BrightnessWidget(None)
bw.resize(420, 120)
bw.show()
QApplication.processEvents()
settle(bw)
s = bw.slider

t.eq((s.minimum(), s.maximum()), (5, 100), "laptop brightness slider floor is 5..100")
t.ok(abs(s.value() - 50) <= 1 and s.isEnabled() and not bw.note.isVisible(),
     "initial laptop brightness read keeps slider enabled with no note", (s.value(), bw.note.isVisible()))
t.ok(28 <= s.height() <= 32, "brightness slider vertical hit box is 28..32 px", s.height())

# Clicks across top/middle/bottom of the vertical band must jump directly and update brightness.
for target, y in ((25, 2), (78, s.height() // 2), (42, s.height() - 2)):
    x = slider_x_for(s, target)
    QTest.mousePress(s, Qt.MouseButton.LeftButton, pos=QPoint(x, y))
    QApplication.processEvents()
    t.ok(abs(s.value() - target) <= 2,
         "direct click at y=%d jumps immediately to ~%d%% (not a page step)" % (y, target), s.value())
    QTest.mouseRelease(s, Qt.MouseButton.LeftButton, pos=QPoint(x, y))
    settle(bw)
    t.ok(abs(brightness.read() - s.value()) <= 1 and s.isEnabled() and not bw.note.isVisible(),
         "brightness updated after click at y=%d and slider stayed enabled" % y,
         (brightness.read(), s.value(), bw.note.text()))

# Drag all the way to the left edge (0 % position): clamps to floor 5 %, stays enabled, zero DDC/CI error.
QTest.mousePress(s, Qt.MouseButton.LeftButton, pos=QPoint(slider_x_for(s, 60), 2))
QApplication.processEvents()
QTest.mouseMove(s, QPoint(0, s.height() - 2))
QApplication.processEvents()
QTest.mouseRelease(s, Qt.MouseButton.LeftButton, pos=QPoint(0, s.height() - 2))
settle(bw)
t.eq(s.value(), 5, "drag to left edge floors slider at 5 %")
t.eq(read_sysfs_raw(), 245, "drag to left edge writes 5 % floor raw (245) to fake sysfs")
t.ok(s.isEnabled() and bw.value.isEnabled() and not bw.note.isVisible() and "DDC/CI" not in bw.note.text(),
     "slider stays enabled with zero DDC/CI error at 5 % floor", (s.isEnabled(), bw.note.isVisible(), bw.note.text()))

# Readback mismatch > 1 % on an internal panel (max_brightness=10 -> 5 % writes raw 1 = 10 %):
# must NEVER disable the slider or show the DDC/CI error.
set_sysfs_panel(5, 10, kind="firmware")
bw.reread()
settle(bw)
QTest.mousePress(s, Qt.MouseButton.LeftButton, pos=QPoint(slider_x_for(s, 5), s.height() // 2))
QApplication.processEvents()
QTest.mouseRelease(s, Qt.MouseButton.LeftButton, pos=QPoint(slider_x_for(s, 5), s.height() // 2))
settle(bw)
t.ok(s.isEnabled() and bw.value.isEnabled(), "mismatch on internal panel never disables slider", s.isEnabled())
t.ok(not bw.note.isVisible() and "DDC/CI" not in bw.note.text(),
     "mismatch on internal panel never shows DDC/CI error", (bw.note.isVisible(), bw.note.text()))

bw.close()
bw.deleteLater()
QApplication.processEvents()

# Generic controls.Slider check (used by all Settings sliders).
cs = controls.Slider(Qt.Orientation.Horizontal)
cs.setRange(0, 100)
cs.setFixedWidth(300)
cs.setValue(10)
cs.show()
QApplication.processEvents()
t.ok(28 <= cs.height() <= 32, "controls.Slider hit box is 28..32 px", cs.height())
QTest.mousePress(cs, Qt.MouseButton.LeftButton, pos=QPoint(slider_x_for(cs, 80), 2))
QTest.mouseRelease(cs, Qt.MouseButton.LeftButton, pos=QPoint(slider_x_for(cs, 80), 2))
t.ok(abs(cs.value() - 80) <= 2, "controls.Slider jumps on click near top of vertical band", cs.value())
cs.close()
cs.deleteLater()
QApplication.processEvents()

# ---------------------------------------------------------------- 2. M-65: Pointers tab clipcheck
clipcheck.check_no_clipping(
    t,
    lambda _s: mouseprops.MouseWindow("pointers"),
    scales=(1.0, 1.5),
    font_family="Liberation Sans",
    label="Mouse Properties Pointers",
)

# Also verify all 3 buttons and pointer size combo at 200 % and inspect margins explicitly.
clipcheck.check_no_clipping(
    t,
    lambda _s: mouseprops.MouseWindow("pointers"),
    scales=(2.0,),
    font_family="Liberation Sans",
    label="Mouse Properties Pointers 2x",
)

mw = mouseprops.MouseWindow("pointers")
mw.show()
QApplication.processEvents()
for bname, btn in (("add_btn", mw.add_btn), ("remove_btn", mw.remove_btn), ("store_btn", mw.store_btn)):
    t.ok(btn.isVisible() and btn.width() >= btn.sizeHint().width(),
         "%s fits without clipping (%d >= %d)" % (bname, btn.width(), btn.sizeHint().width()),
         (btn.width(), btn.sizeHint().width()))
t.ok(mw.store_btn.y() == mw.size.y() or abs(mw.store_btn.geometry().center().y() - mw.size.geometry().center().y()) <= 4,
     "Get more pointers shares the Pointer size row cleanly",
     (mw.store_btn.geometry(), mw.size.geometry()))
mw.close()
mw.deleteLater()
QApplication.processEvents()

rc = t.finish()
leave.leave(rc, threads=appmod.page_workers())
