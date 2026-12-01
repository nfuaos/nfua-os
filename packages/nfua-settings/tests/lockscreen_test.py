#!/usr/bin/env python3
"""Personalisation > Lock screen against a stand-in nfua-lockscreen (tests/fakehook.py) on a private screen:
every control through --set, Preview through --preview, the status line, and the page when the lock screen
is not switched on (the commands shown as text, never run). Never the real lock screen."""
import json
import os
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
import fixtures  # noqa: E402
fixtures.seed(W)
os.environ.update(fixtures.seed_storage(W))
SETTINGS = {"background": "blue", "picture": "", "slideshow_folder": "", "slideshow_minutes": 30, "signin_picture": True,
            "clock_24h": True, "show_date": True, "user_picture": "~/.face", "smooth_text": True, "show_network": True,
            "show_power": True, "show_switch_user": True, "idle_minutes": 0, "signin_idle_seconds": 60}
EXTRA = {"installed": "2026-11-16 10:57:47", "locked": False, "last_lock": "2026-11-16 10:51:47",
         "last_unlock": "2026-11-16 10:51:53", "last_error": None,
         "core": {"name": "xsecurelock", "version": "1.9.0-3", "ok": True, "problem": None}}
fixtures.hook(W, "nfua-lockscreen", SETTINGS, command="nfua-lockscreen", extra=EXTRA,
              allowed={"background": ["blue", "wallpaper", "picture", "slideshow"]})
from PyQt6.QtWidgets import QApplication  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
import app as appmod  # noqa: E402
import look  # noqa: E402
import pages  # noqa: E402
import store  # noqa: E402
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


def calls():
    with open(os.environ["NFUA_SETTINGS_CALLS"]) as f:
        return [c for c in f.read().splitlines() if c.startswith("nfua-lockscreen")]


def H():
    with open(W + "/hooks/nfua-lockscreen.json") as f:
        return json.load(f)["settings"]


def pump(ms=100):
    QTest.qWait(ms)


spawned = []
store.spawn = lambda cmd: spawned.append(list(cmd)) or True
qapp = appmod.make_app()
qapp.setCursorFlashTime(0)
win = appmod.SettingsWindow(pages.registry())
win.resize(1130, 900)
win.show()
QTest.qWaitForWindowExposed(win)
pump(300)
check("Personalisation > Lock screen opens, also as 'lock-screen'", win.open_page("lock-screen") and win.current.id == "lockscreen")
pump(300)
check("switched on: no install text", win.widget_for("lock.off") is None)
bg = win.widget_for("lock.background")
check("Background shows the lock screen's value", bg.control.currentData() == "blue")
win.grab().save(os.path.join(SHOTS, "lockscreen-dark.png"))
n = len(calls())
i = bg.control.findData("wallpaper")
bg.control.setCurrentIndex(i)
bg.control.activated.emit(i)
pump(100)
check("Background goes through --set", "nfua-lockscreen --set background wallpaper" in calls()[n:] and H()["background"] == "wallpaper",
      str(calls()[n:]))
t = win.widget_for("lock.clock_24h")
t.control.click()
pump(100)
check("a switch goes through --set (12-hour clock)", H()["clock_24h"] is False and t.state.text() == "Off")
idle = win.widget_for("lock.idle_minutes")
idle.control.setValue(15)
idle.control.editingFinished.emit()
pump(100)
check("idle minutes as a whole number", H()["idle_minutes"] == 15)
pic = win.widget_for("lock.picture")
check("Choose your picture hides while Background is not Picture", not pic.isVisibleTo(win))
bgw = win.widget_for("lock.background")
bgw.control.setCurrentIndex(bgw.control.findData("picture"))
bgw.control.activated.emit(bgw.control.currentIndex())
pump(100)
check("... and shows for Picture", pic.isVisibleTo(win) and not win.widget_for("lock.slideshow_folder").isVisibleTo(win))
pic.control.setText("/pics/lock.jpg")
pic.control.editingFinished.emit()
pump(100)
check("the picture path", H()["picture"] == "/pics/lock.jpg")
win.widget_for("lock.preview").control.click()
pump(100)
check("Preview runs nfua-lockscreen --preview (no grab, no password)", spawned and spawned[-1][-1] == "--preview" and
      spawned[-1][0].endswith("/nfua-lockscreen"), str(spawned))
st = win.widget_for("lock.status")
check("the status line: core ready, last lock", "core xsecurelock 1.9.0-3: ready" in st.control.text() and
      "last locked 2026-11-16 10:51:47" in st.control.text(), st.control.text())
# ---- not switched on: say so, show the commands, run nothing
fixtures.hook(W, "nfua-lockscreen", SETTINGS, command="nfua-lockscreen", extra=dict(EXTRA, installed=None))
n = len(calls())
win.open_page("display")
pump(100)
pages.personalisation.LOCK._at = -1e9                     # the cached --status is old
win.open_page("lockscreen")
pump(300)
off = win.widget_for("lock.off")
cmds = win.widget_for("lock.off-commands")
check("not switched on: the page says so; the install commands only as technical details", off is not None and
      "never switches it on" in off.item.label and (cmds is None) != __import__("tidy").details()
      and (cmds is None or "install.py --trial" in cmds.item.label), off and off.item.label)
check("... and runs none of them", not any("install.py" in " ".join(c) for c in spawned) and
      all(c.split()[1] in ("--status", "--get") for c in calls()[n:]), str(calls()[n:]))
# ---- the package's copy (NFUA OS): no installer record, but `--status` says packaged: no note, no Undo line
fixtures.hook(W, "nfua-lockscreen", SETTINGS, command="nfua-lockscreen", extra=dict(EXTRA, installed=None, packaged=True))
win.open_page("display")
pump(100)
pages.personalisation.LOCK._at = -1e9
win.open_page("lockscreen")
pump(300)
check("packaged lock screen: no 'not switched on' note and no install / Undo commands",
      win.widget_for("lock.off") is None and win.widget_for("lock.off-commands") is None
      and win.widget_for("lock.background") is not None)
fixtures.hook(W, "nfua-lockscreen", SETTINGS, command="nfua-lockscreen", extra=dict(EXTRA, installed=None, packaged=False))
win.open_page("display")
pump(100)
pages.personalisation.LOCK._at = -1e9
win.open_page("lockscreen")
pump(300)
check("... a checkout copy that is not installed (packaged false, this PC's kind of copy) still shows the note",
      win.widget_for("lock.off") is not None)
look.stop(qapp)
os.environ["NFUA_SHELL_THEME"] = "light"
look.start(qapp, sheet=appmod.SHEET)
pump(300)
win.grab().save(os.path.join(SHOTS, "lockscreen-light.png"))
look.stop(qapp)
for w2 in QApplication.topLevelWidgets():
    w2.close()
    w2.deleteLater()
print("lockscreen: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
QTest.qWait(150)
leave.leave(1 if fails else 0, threads=appmod.page_workers())
