#!/usr/bin/env python3
"""Display > Scale and layout: Windows' list (stage 1: 100 % and 200 %), written only through the library into a
SANDBOX scale.json ($NFUA_SHELL_SCALE_FILE), "Sign out now" asking first and starting only a stand-in
xfce4-session-logout. Never the real scale.json, never a real sign-out."""
import json
import os
import pwd
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
os.environ.pop("NFUA_SHELL_SCALE", None)
os.environ["NFUA_SHELL_SCALE_FILE"] = W + "/scale.json"
import fixtures  # noqa: E402
fixtures.seed(W)
os.environ.update(fixtures.seed_storage(W))
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
fixtures.seed_display(W)                 # the stand-in monitor (3840 px on 700 mm) the Recommended mark comes from
fixtures.tool(W + "/bin", "xfce4-session-logout")
fixtures.tool(W + "/bin", "dbus-update-activation-environment")
REALS = [os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".config", *d, "scale.json") for d in (("nfua", "shell"), ("win10shell",))]
REAL = REALS[0]
REAL_BEFORE = [os.stat(p).st_mtime_ns if os.path.exists(p) else None for p in REALS]
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402
import app as appmod  # noqa: E402
import look  # noqa: E402
import pages  # noqa: E402
import store  # noqa: E402
from nfua_common import scale  # noqa: E402
from nfua_common.qt import leave  # noqa: E402

SHOTS = os.path.join(ROOT, "shots")
os.makedirs(SHOTS, exist_ok=True)
fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def pump(ms=100):
    QTest.qWait(ms)


spawned = []
store.spawn = lambda cmd: spawned.append(list(cmd)) or True
qapp = appmod.make_app()
win = appmod.SettingsWindow(pages.registry())
win.resize(1130, 900)
win.show()
QTest.qWaitForWindowExposed(win)
pump(200)
win.open_page("display")
pump(300)
sc = win.widget_for("display.scale")
import pages.system as _ps  # noqa: E402
_o = lambda w, h, wmm, hmm: [{"current": {"w": w, "h": h, "rate": 60.0}, "width_mm": wmm, "height_mm": hmm}]  # noqa: E731
MONITORS = [  # (W, H, mm wide, mm high, what Recommended must be)
    (1920, 1080, 531, 299, 1.0),     # 24" 1080p
    (1920, 1080, 344, 194, 1.5),     # 15.6" 1080p laptop
    (2560, 1600, 286, 179, 2.0),     # 13" 2560 x 1600: 2.25 would leave fewer than 720 logical pixels in height
    (1920, 1200, 302, 189, 1.5),     # 14" 1920 x 1200 (162 dpi: 1.68 rounds down to 1.5 in the library's rule)
    (3840, 2160, 698, 393, 1.5),     # 32" 4K (this PC)
    (3840, 2160, 597, 336, 1.75),    # 27" 4K
    (1366, 768, 344, 194, 1.0),      # 15.6" 1366 x 768
    (3840, 2160, 0, 0, 2.0),         # no size in the EDID: 2000 px high or more
    (1920, 1080, 0, 0, 1.0),         # no size in the EDID
    (1920, 1080, 16, 9, 1.0),        # a placeholder size (projector, VM)
]
got = [_ps.scale_recommended(_o(*m[:4])) for m in MONITORS]
check("recommended = the library's fit_scale() for every monitor (H-22: the same rule as a fresh user's default and "
      "the login screen's auto scale)", got == [m[4] for m in MONITORS] ==
      [scale.fit_scale(*m[:4]) for m in MONITORS], str(list(zip(got, [m[4] for m in MONITORS]))))
two = [{"current": {"w": 1920, "h": 1080, "rate": 60.0}, "width_mm": 531, "height_mm": 299},
       {"current": {"w": 3840, "h": 2160, "rate": 60.0}, "width_mm": 597, "height_mm": 336},
       {"width_mm": 286, "height_mm": 179}]                         # connected, switched off: not asked
check("two screens in use: the widest decides (default_shell_scale's choice), a switched-off one is not asked",
      _ps.scale_recommended(two) == 1.75 and _ps.scale_recommended([]) == 1.0, str(_ps.scale_recommended(two)))
check("Windows' list 100 to 300 % in 25 % steps, Recommended from the stand-in monitor's dpi (3840 px on 700 mm: "
      "139 dpi → 150%); today 200%", [sc.control.itemText(i) for i in range(sc.control.count())]
      == ["100%", "125%", "150% (Recommended)", "175%", "200%", "225%", "250%", "275%", "300%"] and sc.control.currentData() == 2.0 and not os.path.exists(W + "/scale.json"))
check("the sign-out line and link are there", win.widget_for("display.scale-note") is not None and
      win.widget_for("display.signout") is not None)
win.grab().save(os.path.join(SHOTS, "scale-dark.png"))
i = sc.control.findData(1.0)
sc.control.setCurrentIndex(i)
sc.control.activated.emit(i)
pump(150)
with open(W + "/scale.json") as f:
    check("100%: written through the library into the sandbox scale.json", json.load(f) == {"scale": 1} and
          scale.shell_scale() == 1.0 and "next sign-in" in sc.msg.text(), sc.msg.text())
check("the sign-out line shows once, not in the Saved line too", "sign out" not in sc.msg.text().lower() and
      "when you sign out" in win.widget_for("display.scale-note").item.label)
i = sc.control.findData(1.5)
sc.control.setCurrentIndex(i)
sc.control.activated.emit(i)
pump(150)
with open(W + "/scale.json") as f:
    check("150%: a fractional step is written as 1.5", json.load(f) == {"scale": 1.5} and scale.shell_scale() == 1.5
          and "150%" in sc.msg.text(), sc.msg.text())
calls_log = open(os.environ["NFUA_SETTINGS_CALLS"]).read().splitlines() if os.path.exists(os.environ["NFUA_SETTINGS_CALLS"]) else []
dbus_lines = [c for c in calls_log if c.startswith("dbus-update-activation-environment --systemd ")]
check("R20: scale apply propagates WINIT_X11_SCALE_FACTOR via dbus-update-activation-environment",
      any("WINIT_X11_SCALE_FACTOR=1.5" in c and "QT_SCREEN_SCALE_FACTORS=" in c and "XCURSOR_SIZE=" in c
          and "QT_FONT_DPI=96" in c for c in dbus_lines), str(dbus_lines))
try:
    pages.system._scale_set(3.5)
    off = ""
except Exception as e:
    off = str(e)
check("a value off the list is refused", "one of" in off, off)
i = sc.control.findData(2.0)
sc.control.setCurrentIndex(i)
sc.control.activated.emit(i)
pump(150)
with open(W + "/scale.json") as f:
    check("and back to 200%", json.load(f) == {"scale": 2})
win.widget_for("display.signout").control.click()
pump(200)
box = pages.system._sign_out.box
check("Sign out now asks first, No is the default", box.isVisible() and box.defaultButton() is box.button(QMessageBox.StandardButton.No))
box.button(QMessageBox.StandardButton.No).click()
pump(100)
check("No: nothing started", spawned == [])
win.widget_for("display.signout").control.click()
pump(200)
pages.system._sign_out.box.button(QMessageBox.StandardButton.Yes).click()
pump(100)
check("Yes: xfce4-session-logout --logout (the stand-in)", spawned == [[W + "/bin/xfce4-session-logout", "--logout"]], str(spawned))
check("the real scale.json was never touched", [os.stat(p).st_mtime_ns if os.path.exists(p) else None for p in REALS] == REAL_BEFORE)
look.stop(qapp)
os.environ["NFUA_SHELL_THEME"] = "light"
look.start(qapp, sheet=appmod.SHEET)
pump(300)
win.grab().save(os.path.join(SHOTS, "scale-light.png"))
look.stop(qapp)
for w2 in QApplication.topLevelWidgets():
    w2.close()
    w2.deleteLater()
print("scale: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
QTest.qWait(150)
leave.leave(1 if fails else 0, threads=appmod.page_workers())
