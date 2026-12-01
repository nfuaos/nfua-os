#!/usr/bin/env python3
"""Links into other shell apps, on a private screen with a sandbox HOME (run by tests/all.sh):
Update (App Installer: updates, history), Apps & features (App Installer: browse, extras;
Uninstall a program), Backup (Backup and Restore), Sign-in options (Run the setup again: nfua-welcome), and the Control
Panel's Backup and Restore / App Installer / Getting Started items. First without the programs (greyed, saying so), then with stand-ins on PATH
(each logs its arguments): the exact command each link starts. Nothing real is started.
"""
import os
import sys
import time

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
import fixtures  # noqa: E402
fixtures.seed(W)
os.environ.update(fixtures.seed_storage(W))
from PyQt6.QtTest import QTest  # noqa: E402
import app as appmod  # noqa: E402
import cpitems  # noqa: E402
import pages  # noqa: E402
import wire  # noqa: E402,F401
from nfua_common import apps, testing  # noqa: E402

fails, checks = 0, 0
B = W + "/bin/"


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def calls():
    try:
        return open(os.environ["NFUA_SETTINGS_CALLS"]).read().splitlines()
    except OSError:
        return []


def wait_call(line, since):
    for _ in range(100):
        if line in calls()[since:]:
            return True
        QTest.qWait(50)
    return False


LINKS = [   # page, item key, the call its stand-in logs
    ("update", "update.history", "nfua-install --page history"),
    ("appsfeatures", "apps.browse", "nfua-install --page browse"),
    ("appsfeatures", "apps.extras", "nfua-install --page extras"),
    ("backup", "backup.open", "nfua-backup "),
    ("signin", "signin.welcome", "nfua-welcome "),
    ("themes-icons", "themes.studio", "nfua-studio --page icons"),
    ("security", "security.open", "nfua-security "),
    ("security", "security.backup", "nfua-security --page backup"),
    ("security", "security.antivirus", "nfua-security --page antivirus"),
    ("themes-icons", "themes.presets", "nfua-studio --page presets"),
    ("themes-icons", "themes.desktop", "nfua-studio --page desktop"),
    ("autoplay", "autoplay.import", "nfua-import "),     # M3 W-DEFAULTS: no menu entry of its own on NFUA OS
]
for n in ("nfua-install", "nfua-backup", "nfua-welcome", "nfua-studio", "nfua-security", "nfua-import"):
    check("%s is not found before its stand-in (the real one is never reached)" % n, apps.run_args(n) is None, str(apps.run_args(n)))

qapp = appmod.make_app()
reg = pages.registry()
win = appmod.SettingsWindow(reg)
win.resize(1130, 800)
win.show()
QTest.qWaitForWindowExposed(win)
for name, pid in (("ms-settings:appsfeatures", "appsfeatures"), ("optionalfeatures", "appsfeatures"),
                  ("ms-settings:backup", "backup"), ("update", "update")):
    check("page name %s" % name, reg.find(name) is not None and reg.find(name).id == pid)

# ---- not installed: greyed, with the reason
for pid, key, _c in LINKS:
    win.open_page(pid)
    lw = win.widget_for(key)
    check("%s / %s without the program: locked, says it is not installed" % (pid, key),
          lw is not None and lw.item.readonly and "not installed" in lw.item.readonly, str(lw and lw.item.readonly))
its = {i[0]: i for i in cpitems.shown_items()}
check("Control Panel without them: Backup and Restore opens the Storage page, no App Installer or Getting Started item",
      its["backup"][4][-2:] == ["--page", "storage"] and "installer" not in its and "welcome" not in its, str(its["backup"][4]))

# ---- with stand-ins
for n in ("nfua-install", "nfua-backup", "nfua-welcome", "nfua-studio", "nfua-security", "nfua-import"):
    fixtures.tool(B, n)
for pid, key, line in LINKS:
    win.open_page("defaultapps")
    win.open_page(pid)
    lw = win.widget_for(key)
    k = len(calls())
    check("%s / %s with the program: live" % (pid, key), lw is not None and not lw.item.readonly)
    lw.control.click()
    check("... it starts `%s`" % line.strip(), wait_call(line, k), str(calls()[k:]))
win.open_page("appsfeatures")
check("Apps & features: Uninstall a program is there", win.widget_for("apps.programs") is not None)
its = {i[0]: i for i in cpitems.shown_items()}
check("Control Panel: Backup and Restore opens Backup and Restore, its tasks too",
      its["backup"][4] == [B + "nfua-backup"] and ("Back up or restore your files", [B + "nfua-backup"]) in its["backup"][5],
      str(its["backup"][4:6]))
check("Control Panel: App Installer next to Uninstall a program, with Get programs / Check for updates / optional features",
      its.get("installer") and its["installer"][4] == [B + "nfua-install"]
      and [c for _t, c in its["installer"][5]] == [[B + "nfua-install", "--page", p] for p in ("browse", "updates", "extras")],
      str(its.get("installer")))
check("Control Panel: Getting Started with Run the setup again (nfua-welcome)",
      its.get("welcome") and its["welcome"][4] == [B + "nfua-welcome"]
      and its["welcome"][5] == [("Run the setup again", [B + "nfua-welcome"])], str(its.get("welcome")))
check("Control Panel: NFUA Security (category system) opens nfua-security, its tasks open their areas, its own app icon",
      its.get("security") and its["security"][4] == [B + "nfua-security"] and its["security"][3] == "system"
      and its["security"][2] == "launcher:nfua-security"
      and ("Check backup status", [B + "nfua-security", "--page", "backup"]) in its["security"][5], str(its.get("security")))
check("'Security and Maintenance' is no longer listed as left out", "Security and Maintenance" not in [n for n, _r in cpitems.LEFT_OUT])
win.open_page("security")
QTest.qWait(100)
from PyQt6.QtWidgets import QLabel as _QL  # noqa: E402
_t = " ".join(l.text() for l in win.findChildren(_QL))
check("the Security page: nine areas, no 'Windows Security' text", all(win.widget_for("security." + a) is not None for a in
      ("firewall", "updates", "restore", "backup", "encryption", "secureboot", "account", "firmware", "antivirus"))
      and "Windows Security" not in _t)
cat = {c[0]: c for c in cpitems.shown_categories()}
check("Control Panel home: Programs has Get programs, opening App Installer's Get programs page (the task's own "
      "arguments, Wave B2)", ("Get programs", "installer", [B + "nfua-install", "--page", "browse"]) in cat["programs"][3],
      str(cat["programs"][3]))
# ---- Devices > AutoPlay: the taskbar's drives keys through its --set (stand-in taskbar)
import json  # noqa: E402


def tb():
    return json.load(open(W + "/hooks/nfua-taskbar.json"))["settings"]


check("page autoplay", reg.find("autoplay") is not None and reg.find("ms-settings:autoplay").id == "autoplay")
win.open_page("autoplay")
use, rem, drv = (win.widget_for(k) for k in ("autoplay.use", "autoplay.removable", "autoplay.drives"))
check("AutoPlay: the three items, read from the taskbar (on, Ask me every time, icon on)",
      use and rem and drv and use.item.get() is True and rem.item.get() == "ask" and drv.item.get() is True)
k = len(calls())
rem.item.set("open")
check("Removable drive: Open folder → nfua-taskbar --set drives.autoplay open", tb()["drives.autoplay"] == "open"
      and any(c.startswith("nfua-taskbar --set drives.autoplay open") for c in calls()[k:]), str(calls()[k:]))
use.item.set(False)
check("Use AutoPlay off → nothing", tb()["drives.autoplay"] == "nothing" and use.item.get() is False)
use.item.set(True)
check("Use AutoPlay on again → Ask me every time", tb()["drives.autoplay"] == "ask")
drv.item.set(False)
check("Safely Remove icon off → drives.enabled false", tb()["drives.enabled"] is False)
# G8: the switch and the drop-down show one key: a change of either shows on the other at once (no page rebuild)
win.open_page("appsfeatures")
win.open_page("autoplay")
QTest.qWait(100)
use, rem = win.widget_for("autoplay.use"), win.widget_for("autoplay.removable")
check("AutoPlay page: on, Ask me every time", use.control.isChecked() and rem.control.currentData() == "ask")
use.control.click()
QTest.qWait(200)
check("the switch off → the drop-down shows Take no action at once", tb()["drives.autoplay"] == "nothing"
      and rem.control.currentData() == "nothing" and win.widget_for("autoplay.removable") is rem, str(rem.control.currentData()))
j = rem.control.findData("open")
rem.control.setCurrentIndex(j)
rem.control.activated.emit(j)
QTest.qWait(200)
check("the drop-down → Open folder → the switch shows On at once", tb()["drives.autoplay"] == "open"
      and use.control.isChecked() and use.state.text() == "On", use.state.text())
j = rem.control.findData("nothing")
rem.control.setCurrentIndex(j)
rem.control.activated.emit(j)
QTest.qWait(200)
check("the drop-down → Take no action → the switch shows Off", not use.control.isChecked() and use.state.text() == "Off")
# G8: a shown-only row (value) is read again when a key it follows changed
import model  # noqa: E402
_v = {"t": "first"}
vrow = appmod.ItemWidget(model.value("Stand-in value", lambda: _v["t"], key="g8.value"), win)
_v["t"] = "second"
vrow.reshow()
check("a value row shows the new text after reshow()", vrow.control.text() == "second", vrow.control.text())
vrow.deleteLater()
# G8: '&' in a link / button / expander label is shown, not taken as a keyboard mnemonic
win.open_page("appsfeatures")
QTest.qWait(100)
from PyQt6.QtWidgets import QPushButton as _QPB  # noqa: E402
amp = [b for b in win.findChildren(_QPB) if "Components" in b.text()]
check("the link 'Optional features (Components & Extras)' keeps its '&' (doubled for Qt)",
      amp and amp[0].text() == "Optional features (Components && Extras)", str([b.text() for b in amp]))
for kind, it in (("button", model.button("Run", "Back & restore", lambda: None, key="g8.b")),
                 ("expander", model.expander("Sharing & privacy", "g8.e"))):
    row = appmod.ItemWidget(it, win)
    t = row.control.text()
    check("%s: '&' doubled in the label (%s)" % (kind, t), "&&" in t and "& " not in t.replace("&&", ""), t)
    row.deleteLater()
try:
    rem.item.set("explode")
    check("a value the taskbar does not know is refused", False)
except Exception as e:
    check("a value the taskbar does not know is refused with its own line", "must be one of" in str(e), str(e))
win.close()
print("links: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
testing.qt_exit(1 if fails else 0, threads=appmod.page_workers())
