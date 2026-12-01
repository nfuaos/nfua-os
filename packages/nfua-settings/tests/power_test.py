#!/usr/bin/env python3
"""System > Power & sleep against a stand-in nfua-power (tests/fakehook.py): Windows' minute lists through
--set, sleep not offered when the PC cannot suspend, the link to Power Options. Never the real nfua-power."""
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
SET = {"button": "ask", "sleep_button": "nothing", "display_off": 0, "display_method": "brightness", "sleep_after": 0,
       "wakeup_password": True, "theme": "follow"}
fixtures.hook(W, "nfua-power", SET, command="nfua-power", extra={"can_suspend": "yes", "plan": "balanced"})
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


def H():
    with open(W + "/hooks/nfua-power.json") as f:
        return json.load(f)["settings"]


def pump(ms=100):
    QTest.qWait(ms)


def choose(iw, data):
    i = iw.control.findData(data)
    iw.control.setCurrentIndex(i)
    iw.control.activated.emit(i)
    pump(100)


spawned = []
store.spawn = lambda cmd: spawned.append(list(cmd)) or True
qapp = appmod.make_app()
win = appmod.SettingsWindow(pages.registry())
win.resize(1130, 800)
win.show()
QTest.qWaitForWindowExposed(win)
pump(300)
check("System > Power & sleep opens, also as 'power-sleep'", win.open_page("power-sleep") and win.current.id == "powersleep")
pump(200)
scr = win.widget_for("power.display_off")
check("Windows' list: 1 minute … 5 hours, Never", [scr.control.itemText(i) for i in (0, 3, 10, 15)] ==
      ["1 minute", "5 minutes", "1 hour", "Never"] and scr.control.currentData() == 0)
win.grab().save(os.path.join(SHOTS, "power-sleep-dark.png"))
choose(scr, 15)
check("screen off after 15 minutes through --set", H()["display_off"] == 15)
slp = win.widget_for("power.sleep_after")
choose(slp, 60)
check("sleep after 1 hour through --set", H()["sleep_after"] == 60)
wp = win.widget_for("power.wakeup_password")
check("Password protection on wakeup: shown, on (nfua-power's default), changeable",
      wp is not None and wp.control is not None and wp.item.writable and wp.control.isChecked())
wp.control.click()
pump(200)
check("... off through --set wakeup_password false", H()["wakeup_password"] is False and not wp.control.isChecked(),
      str(H().get("wakeup_password")))
wp.control.click()
pump(200)
check("... on again", H()["wakeup_password"] is True)
win.widget_for("power.more").control.click()
pump(100)
check("Additional power settings opens nfua-power", spawned and spawned[-1][0].endswith("/nfua-power"), str(spawned))
fixtures.hook(W, "nfua-power", SET, command="nfua-power", extra={"can_suspend": "na"})
pages.system.POWER._at = -1e9
win.open_page("display")
pump(100)
win.open_page("powersleep")
pump(200)
slp = win.widget_for("power.sleep_after")
check("a PC that cannot suspend: the sleep timer is shown as Never, read-only, with the reason",
      not slp.item.writable and "cannot sleep" in (slp.item.readonly or ""), str(slp.item.readonly))
look.stop(qapp)
os.environ["NFUA_SHELL_THEME"] = "light"
look.start(qapp, sheet=appmod.SHEET)
pump(300)
win.grab().save(os.path.join(SHOTS, "power-sleep-light.png"))
look.stop(qapp)
for w2 in QApplication.topLevelWidgets():
    w2.close()
    w2.deleteLater()
print("power: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
QTest.qWait(150)
leave.leave(1 if fails else 0, threads=appmod.page_workers())
