#!/usr/bin/env python3
"""Update & security > Update on a private screen with a sandbox HOME (run by tests/all.sh).

App Installer's update engine is a stand-in (tests/fakeinstall.py as $W/bin/nfua-install, its state in
$W/install.json) that prints the documented JSON: no real apt, helper, timer or package is asked or changed.
"""
import json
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
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton  # noqa: E402
import app as appmod  # noqa: E402
import pages  # noqa: E402
import updates  # noqa: E402
import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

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


def until(fn, s=10.0):
    end = time.monotonic() + s
    while time.monotonic() < end:
        QApplication.processEvents()
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.02)
    return False


def upd(name, frm, to, ch="ubuntu", sec=False):
    return {"name": name, "arch": "amd64", "from": frm, "version": to, "security": sec, "origin": "Ubuntu",
            "new": False, "channel": ch}


UPS = [upd("libc6", "2.42-1", "2.42-2", sec=True), upd("firefox", "140.0", "141.0"), upd("mesa", "25.1", "25.2")]
CAN = {"check": True, "install": True, "auto": True, "undo": True, "clean": True}


def seed(ups=UPS, **more):
    st = {"read_only": False, "read_only_reason": None, "helper": {"installed": True, "version": "9", "can": dict(CAN)},
          "last_checked": int(time.time()) - 3600,
          "sections": [{"id": "nfua", "name": "NFUA OS", "version": "0.9-dev",
                        "message": "Development install: updated by the coordinator", "updates": []},
                       {"id": "ubuntu", "name": "Ubuntu", "updates": list(ups)}],
          "updates": list(ups), "counts": {"total": len(ups), "security": sum(1 for u in ups if u["security"]),
                                           "nfua": 0, "ubuntu": len(ups)},
          "kept_back": [], "phased": [], "held": [], "autoremovable": [], "errors": [], "ok": True,
          "auto": {"enabled": False, "installed": True, "schedule": "daily", "day": 0, "time": "03:00",
                   "what": "security", "mode": "notify"}, "sets": [], "hooks_pending": []}
    d = {"state": st, "history": {"sets": [], "apt": []}, "step_s": 0.03,
         "clean": {"items": [{"kind": "kernel", "name": "linux-image-7.0.0-40", "bytes": 250 * 1024 ** 2},
                             {"kind": "cache", "name": "apt cache", "bytes": 50 * 1024 ** 2}], "bytes": 300 * 1024 ** 2}}
    d.update(more)
    fixtures.w(W + "/install.json", json.dumps(d, indent=1))
    updates.forget()


def disk():
    return json.load(open(W + "/install.json"))


qapp = appmod.make_app()
reg = pages.registry()
win = appmod.SettingsWindow(reg)
win.resize(1130, 1000)
win.show()
QTest.qWaitForWindowExposed(win)

# ---------------------------------------------------------------- App Installer missing
win.open_page("update")
card = win.widget_for("update.card").control
check("without App Installer: the card says it cannot read, buttons off", until(lambda: card.reading is None)
      and "cannot be read" in card.headline.text() and "not installed" in card.sub.text() and not card.check_btn.isEnabled(),
      card.headline.text() + " | " + card.sub.text())
au = win.widget_for("update.auto")
check("... automatic updates locked with the reason", au and "not installed" in (au.item.readonly or ""), au and au.item.readonly)

# ---------------------------------------------------------------- with the stand-in engine
seed()
fixtures.w(B + "nfua-install", '#!/bin/bash\nexec /usr/bin/python3 "%s/fakeinstall.py" "$@"\n' % HERE, 0o755)
win.open_page("defaultapps")
win.open_page("update")
card = win.widget_for("update.card").control
check("state read: Updates available, 3 waiting, 1 for security, last checked shown",
      until(lambda: card.st is not None) and card.headline.text() == "Updates available"
      and "3 updates waiting, 1 for security" in card.sub.text()
      and "Last checked: " + updates.when(card.st["last_checked"]) in card.sub.text(), card.sub.text())   # (not "today": a run may cross midnight)
nf = card.findChild(QLabel, "update-body-nfua")
ub = card.findChild(QLabel, "update-body-ubuntu")
check("two sections: NFUA OS says Development install, Ubuntu lists the updates",
      nf and "Development install: updated by the coordinator" in nf.text() and ub and "libc6   2.42-1 → 2.42-2   (security)" in ub.text(),
      "%s | %s" % (nf and nf.text(), ub and ub.text()))
check("Install now shown, Check enabled", card.install_btn.isVisible() and card.check_btn.isEnabled())
QTest.qWait(300)
check("the channel sections are laid out (not squeezed)", nf.height() > 10 and ub.height() > 40 and nf.isVisible(),
      "%s %s" % (nf.height(), ub.height()))
win.grab().save(os.path.join(ROOT, "shots", "update-page-dark.png"))
au = win.widget_for("update.auto")
check("automatic updates: live, off", au and not au.item.readonly and au.control.isChecked() is False)
check("its options read from the engine", win.widget_for("update.auto-schedule").control.currentData() == "daily"
      and win.widget_for("update.auto-what").control.currentData() == "security"
      and win.widget_for("update.auto-mode").control.currentData() == "notify")

# check: progress from the JSON lines
seen = []
card.progress_orig = card.progress
card.progress = lambda d: (seen.append((d.get("phase"), d.get("overall"), card.headline.text())), card.progress_orig(d))
st = disk()
st["after_check"] = UPS + [upd("nfua-shell", "1.0", "1.1", "nfua")]
st["step_s"] = 0.15
fixtures.w(W + "/install.json", json.dumps(st))
done = []
card.settled.connect(lambda n, c: done.append((n, c)))
k = len(calls())
QTest.mouseClick(card.check_btn, Qt.MouseButton.LeftButton)
check("Check: the bar shows while it runs", until(lambda: card.bar.isVisible(), 3) and not card.check_btn.isEnabled())
check("... the engine is asked: nfua-install --updates check --json-progress", until(lambda: done, 15)
      and "nfua-install --updates check --json-progress" in calls()[k:], str(calls()[k:]))
check("... the progress lines moved the bar and the headline (check phase)", any(p == "check" for p, _o, _h in seen)
      and any("Checking for updates… " in h and "%" in h for _p, _o, h in seen), str(seen[:6]))
check("... after it: 4 waiting, the NFUA update in its own section", until(lambda: card.reading is None and card.st["counts"]["total"] == 4)
      and "nfua-shell" in card.findChild(QLabel, "update-body-nfua").text() and not card.bar.isVisible())

# install with a removal to confirm: No, then Yes
st = disk()
st["confirm"] = {"remove": ["oldpkg"]}
fixtures.w(W + "/install.json", json.dumps(st))
done.clear()
QTest.mouseClick(card.install_btn, Qt.MouseButton.LeftButton)
check("Install: the engine wants a confirmation (exit 3): the red lines in a question, No is the default",
      until(lambda: done == [("install", 3)] and getattr(card, "confirm_box", None) is not None, 15)
      and "Remove: oldpkg" in card.confirm_box.text()
      and card.confirm_box.defaultButton() is card.confirm_box.button(QMessageBox.StandardButton.No), str(done))
card.confirm_box.button(QMessageBox.StandardButton.No).click()
check("No: nothing changed, said so", until(lambda: "Nothing was changed" in card.msg.text()) and disk()["state"]["counts"]["total"] == 4)
QTest.mouseClick(card.install_btn, Qt.MouseButton.LeftButton)
until(lambda: getattr(card, "confirm_box", None) is not None, 15)
done.clear()
seen.clear()
k = len(calls())
card.confirm_box.button(QMessageBox.StandardButton.Yes).click()
check("Yes: run again with --accept-remove oldpkg, installed", until(lambda: done == [("install", 0)], 20)
      and "nfua-install --updates install --accept-remove oldpkg --json-progress" in calls()[k:], str(calls()[k:]))
check("... the headline counted up: Installing… N %", any(h.startswith("Installing… ") for _p, _o, h in seen), str(seen[-3:]))
check("... then You're up to date, Updates installed", until(lambda: card.headline.text() == "You're up to date")
      and "Updates installed" in card.msg.text())

# cancel while downloading
seed(step_s=0.5)
card.reread()
until(lambda: card.reading is None and card.install_btn.isVisible())
done.clear()
QTest.mouseClick(card.install_btn, Qt.MouseButton.LeftButton)
until(lambda: card.cancel_btn.isVisible() and card.cancel_btn.isEnabled(), 5)
until(lambda: card.last.get("phase") == "download", 5)
card.cancel_btn.click()
check("Cancel while downloading: the engine stops (SIGTERM), said in red, nothing installed",
      until(lambda: done == [("install", 1)], 10) and "Stopped" in card.msg.text() and card.msg.objectName() == "err"
      and disk()["state"]["counts"]["total"] == 3, "%s %s" % (done, card.msg.text()))

# history and undo
seed()
st = disk()
st["history"]["sets"] = [{"id": "set-7", "time": int(time.time()), "source": "Settings",
                          "changes": [{"name": "firefox", "from": "140.0", "to": "141.0"}], "undoable": True},
                         {"id": "set-6", "time": int(time.time()) - 86400, "source": "automatic",
                          "changes": [{"name": "mesa", "from": "25.0", "to": "25.1"}], "undoable": False,
                          "why": "its older versions are no longer kept"}]
fixtures.w(W + "/install.json", json.dumps(st))
card.reread()
until(lambda: card.reading is None)
card.history_link.click()
undo = None
check("history: both sets, Undo only on the newest undoable", until(lambda: card.findChild(QLabel, "update-set-set-6") is not None)
      and card.findChild(QPushButton, "undo-set-7") is not None and card.findChild(QPushButton, "undo-set-6") is None)
check("... an older set says why it cannot be undone", "Cannot be undone: its older versions are no longer kept"
      in card.findChild(QLabel, "update-set-set-6").text())
undo = card.findChild(QPushButton, "undo-set-7")
done.clear()
undo.click()
check("Undo: a downgrade to confirm first", until(lambda: getattr(card, "confirm_box", None) is not None and done, 15)
      and "Downgrade: firefox 141.0 → 140.0" in card.confirm_box.text())
done.clear()
card.confirm_box.button(QMessageBox.StandardButton.Yes).click()
check("Yes: undone (--accept-downgrade firefox), the history shows it", until(lambda: done == [("undo", 0)], 15)
      and until(lambda: card.findChild(QLabel, "update-set-set-7") is not None and "(undone)" in card.findChild(QLabel, "update-set-set-7").text()),
      str(done))

# remove old updates
card.clean_link.click()
check("Remove old updates: the space and the plan", until(lambda: card.findChild(QLabel, "update-clean-plan") is not None)
      and "300.0 MB can be freed" in card.findChild(QLabel, "update-clean-plan").text())
done.clear()
card.findChild(QPushButton, "update-clean-run").click()
check("... Remove runs the engine's clean, says what was freed", until(lambda: done == [("clean", 0)], 15)
      and "300.0 MB freed" in card.msg.text(), card.msg.text())
st = disk()
st["clean"] = {"items": [{"kind": "autoremove", "name": "libold1", "bytes": 1024 ** 2}], "bytes": 1024 ** 2}
fixtures.w(W + "/install.json", json.dumps(st))
card.clean_link.click()
until(lambda: card.findChild(QPushButton, "update-clean-run") is not None)
done.clear()
card.findChild(QPushButton, "update-clean-run").click()
check("autoremove in the clean: its exact list to confirm (exit 3)", until(lambda: done == [("clean", 3)], 15)
      and "Remove: libold1" in card.confirm_box.text())
done.clear()
k = len(calls())
card.confirm_box.button(QMessageBox.StandardButton.Yes).click()
check("... Yes: clean --accept-remove libold1", until(lambda: done == [("clean", 0)], 15)
      and "nfua-install --updates clean --accept-remove libold1 --json-progress" in calls()[k:], str(calls()[k:]))

# automatic runs line
st = disk()
st["state"]["auto"].update(timer={"enabled": True, "next": int(time.time()) + 3600},
                           last_run={"time": int(time.time()) - 600, "result": "done", "set": "set-7"})
fixtures.w(W + "/install.json", json.dumps(st))
updates.forget()
win.open_page("defaultapps")
win.open_page("update")
card = win.widget_for("update.card").control
until(lambda: card.st is not None)
card.settled.connect(lambda n, c: done.append((n, c)))
runs = win.widget_for("update.auto-runs")
rt = " ".join(l.text() for l in runs.findChildren(QLabel))
check("Automatic runs: next and last (with its set)", "Next: " in rt and "none" not in rt and "done (set set-7)" in rt, rt)
# automatic updates through the engine
au = win.widget_for("update.auto")
k = len(calls())
au.control.click()
check("Automatic updates on → nfua-install --updates auto on", until(lambda: disk()["state"]["auto"]["enabled"] is True)
      and "nfua-install --updates auto on" in calls()[k:], str(calls()[k:]))
sc = win.widget_for("update.auto-schedule").control
sc.setCurrentIndex(sc.findData("weekly"))
sc.activated.emit(sc.currentIndex())                  # what a pick from the list sends
check("How often: weekly → auto set schedule=weekly", until(lambda: disk()["state"]["auto"]["schedule"] == "weekly"))
au.control.click()
check("... and off again", until(lambda: disk()["state"]["auto"]["enabled"] is False))

# the helper is too old for auto / undo / clean
seed()
st = disk()
st["state"]["helper"]["can"].update(auto=False, undo=False, clean=False)
fixtures.w(W + "/install.json", json.dumps(st))
updates.forget()
win.open_page("defaultapps")
win.open_page("update")
card = win.widget_for("update.card").control
until(lambda: card.st is not None)
au = win.widget_for("update.auto")
check("helper without the timer: automatic updates locked, saying it comes with the next system part",
      "next system part" in (au.item.readonly or ""), au.item.readonly)
check("... Remove old updates greyed", not card.clean_link.isEnabled())

# an automation session / read-only engine
seed()
st = disk()
st["state"]["read_only_reason"] = "started from an automation session: changes are refused"
fixtures.w(W + "/install.json", json.dumps(st))
updates.forget()
win.open_page("defaultapps")
win.open_page("update")
card = win.widget_for("update.card").control
check("engine read-only: said, Check and Install off", until(lambda: card.st is not None) and card.banner.isVisible()
      and "automation session" in card.banner.text() and not card.check_btn.isEnabled() and not card.install_btn.isEnabled())

# advanced expander
adv = win.widget_for("update.advanced").control
check("Advanced options closed at first", not adv.body.isVisible())
adv.button.click()
check("... opened: the old facts (apt switches, timers, release upgrade)", until(lambda: adv.body.isVisible())
      and any("Offer of a new Ubuntu release" == l.text() for l in adv.body.findChildren(QLabel)))

check("only the stand-in engine was asked (no apt, no sudo)", not [c for c in calls() if c.split()[0] in ("apt", "apt-get", "sudo", "pkexec")])
win.close()
print("update: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
testing.qt_exit(1 if fails else 0, threads=appmod.page_workers())
