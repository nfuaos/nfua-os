#!/usr/bin/env python3
"""System > Display > Night light against a stand-in OSD (tests/fakehook.py as $W/bin/nfua-osd: --status / --set with
the nightlight_* keys, `nightlight on|off|status --json`), on a private screen with a sandbox HOME (run by tests/all.sh).
The real OSD and the real gamma ramps are never touched."""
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
import fixtures  # noqa: E402
fixtures.seed(W)
fixtures.hook(W, "nfua-osd", {"nightlight_strength": 50, "nightlight_schedule": "off", "nightlight_from": "21:00",
                              "nightlight_to": "07:00", "nightlight_lat": "", "nightlight_lon": "", "nightlight_fade_ms": 2000},
              command="nfua-osd", allowed={"nightlight_schedule": ["off", "hours", "sunset"]},
              nightlight={"running": False, "on": False, "why": "off", "level": None, "next_change": None})
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QLabel  # noqa: E402
import app as appmod  # noqa: E402
import pages  # noqa: E402
import store  # noqa: E402
import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def osd():
    return json.load(open(W + "/hooks/nfua-osd.json"))


def calls():
    return open(os.environ["NFUA_SETTINGS_CALLS"]).read().splitlines()


check("the stand-in OSD is the one found", store.tool("nfua-osd") == W + "/bin/nfua-osd", str(store.tool("nfua-osd")))
qapp = appmod.make_app()
reg = pages.registry()
win = appmod.SettingsWindow(reg)
win.resize(1130, 1000)
win.show()
QTest.qWaitForWindowExposed(win)
sysids = [p.id for p in reg.categories[0].pages]
check("System's order: Display, Advanced display, Night light (user 2026-11-20)",
      sysids[:3] == ["display", "advanced-display", "nightlight"], str(sysids[:4]))
check("page names", reg.find("nightlight").id == "nightlight" and reg.find("ms-settings:nightlight-settings").id == "nightlight")
win.open_page("display")
QTest.qWait(150)
sw = win.widget_for("display.nightlight")
check("Display: a Night light switch (off) and the Night light settings link", sw is not None and not sw.control.isChecked()
      and win.widget_for("display.nightlight-settings") is not None)
sw.control.click()
QTest.qWait(200)
check("the switch on -> nfua-osd nightlight on", osd()["nightlight"]["on"] is True and "nfua-osd nightlight on" in calls())
win.open_page("nightlight")
QTest.qWait(200)
W_ = win.widget_for
st = " ".join(l.text() for l in W_("nightlight.state").findChildren(QLabel))
check("Night light page: the switch on, the state from nightlight status --json", W_("nightlight.on").control.isChecked()
      and "On (switched by hand)" in st, st)
s = W_("nightlight.strength").control
check("Strength: a slider 0-100 at 50", s.objectName() == "numslider" and s.value() == 50 and s.maximum() == 100)
s.setValue(80)
QTest.qWait(700)
check("Strength 80 -> nfua-osd --set nightlight_strength=80", osd()["settings"]["nightlight_strength"] == 80
      and any(c.startswith("nfua-osd --set nightlight_strength=80") for c in calls()), str(calls()[-3:]))
sc = W_("nightlight.schedule").control
sc.setCurrentIndex(sc.findData("sunset"))
sc.activated.emit(sc.currentIndex())
QTest.qWait(200)
check("Schedule: sunset to sunrise", osd()["settings"]["nightlight_schedule"] == "sunset")
fr = W_("nightlight.from").control
fr.setText("22:30")
fr.editingFinished.emit()
QTest.qWait(200)
check("Turn on 22:30", osd()["settings"]["nightlight_from"] == "22:30")
lat = W_("nightlight.lat").control
lat.setText("50.45")
lat.editingFinished.emit()
QTest.qWait(200)
check("Latitude 50.45", osd()["settings"]["nightlight_lat"] == "50.45")
check("the sign-in note names the OSD update, Settings writes no autostart file",
      W_("nightlight.signin") is not None and not os.path.exists(W + "/home/.config/autostart/nfua-nightlight.desktop"))
W_("nightlight.on").control.click()
QTest.qWait(200)
check("the switch off -> nfua-osd nightlight off", osd()["nightlight"]["on"] is False and "nfua-osd nightlight off" in calls())
check("no gamma tool was ever started", not [c for c in calls() if c.split()[0] in ("xrandr", "xgamma", "redshift", "gammastep")])
win.grab().save(os.path.join(ROOT, "shots", "nightlight-dark.png"))
os.rename(W + "/bin/nfua-osd", W + "/bin/nfua-osd.off")
win.open_page("display")
win.open_page("nightlight")
QTest.qWait(200)
check("OSD missing: the switch shows the reason, read only", W_("nightlight.on").error is not None
      and "not installed" in W_("nightlight.on").error, str(W_("nightlight.on").error))
os.rename(W + "/bin/nfua-osd.off", W + "/bin/nfua-osd")
win.close()
print("nightlight: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
testing.qt_exit(1 if fails else 0, threads=appmod.page_workers())
