#!/usr/bin/env python3
"""Devices > Keyboard shortcuts (shortcutspage.py + shortcuts.py) on a private screen, against the stand-in
xfconf-query (tests/fakemouse.py) and a stand-in record (apply-hotkeys.sh) in the sandbox. Never the real
xfce4-keyboard-shortcuts channel, never a key sent to the real screen."""
import json
import os
import subprocess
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
fixtures.seed_mouse(W)
fixtures.seed_shortcuts(W)
fixtures.seed_control(W)
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402
import app as appmod  # noqa: E402
import cpitems  # noqa: E402
import look  # noqa: E402
import pages  # noqa: E402
import shortcuts  # noqa: E402
from nfua_common.qt import leave  # noqa: E402

SHOTS = os.path.join(ROOT, "shots")
os.makedirs(SHOTS, exist_ok=True)
CH = "xfce4-keyboard-shortcuts"
fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def pump(ms=100):
    QTest.qWait(ms)


def chan():
    with open(W + "/mouse-state.json") as f:
        return {k: v["v"][0] for k, v in json.load(f)["xfconf"][CH].items()}


def writes():
    with open(os.environ["NFUA_SETTINGS_CALLS"]) as f:
        return [c for c in f.read().splitlines() if c.startswith("xfconf-query -c %s" % CH) and (" -s " in c or c.endswith(" -r"))]


def ov():
    try:
        with open(shortcuts.OVERLAY()) as f:
            return json.load(f)
    except OSError:
        return None


check("every tool and file is the sandbox's", shortcuts.tool("xfconf-query").startswith(W + "/") and
      shortcuts.OVERLAY().startswith(W + "/") and shortcuts.SCRIPT().startswith(W + "/"))
d, dels = shortcuts.defaults()
check("the record's defaults are read ($B filled in, del lines kept apart)",
      d.get("/commands/custom/<Alt>q") == "/home/user/.local/bin/brightness-toggle" and
      d.get("/xfwm4/custom/<Super>d") == "show_desktop_key" and "/xfwm4/custom/<Super>Tab" in dels and len(d) == 6, str(d))
live = shortcuts.live()
check("the live channel: commands and wm keys, no child properties, no 'override'",
      "/commands/custom/XF86Mail" in live and "/commands/custom/override" not in live and
      not any("startup-notify" in k for k in live) and len(live) == 8, str(sorted(live)))
check("keys as Windows writes them", shortcuts.shown("<Primary><Shift>Escape") == "Ctrl+Shift+Esc" and
      shortcuts.shown("<Super>s") == "Win+S" and shortcuts.canon("<Control>A") == shortcuts.canon("<Primary>a"))
check("Win+Tab belongs to nfua-alttab (a held key) in the conflict check",
      [r["source"] for r in shortcuts.conflicts("<Super>Tab")] == ["nfua-alttab"])

qapp = appmod.make_app()
qapp.setCursorFlashTime(0)
win = appmod.SettingsWindow(pages.registry())
win.resize(1180, 1000)
win.show()
QTest.qWaitForWindowExposed(win)
pump(300)
check("Devices > Keyboard shortcuts opens, also as 'hotkeys'", win.open_page("hotkeys") and win.current.id == "keyboard-shortcuts")
pump(300)
sw = win.widget_for("keyboard-shortcuts").control
n0 = len(writes())
check("opening the page writes nothing", n0 == 0, str(writes()))


def item_for(keys):
    for i in range(sw.tree.topLevelItemCount()):
        it = sw.tree.topLevelItem(i)
        r = it.data(0, Qt.ItemDataRole.UserRole)
        if r and r["keys"] == keys:
            return it
    return None


texts = [sw.tree.topLevelItem(i).text(0) for i in range(sw.tree.topLevelItemCount())]
check("four groups: programs, window manager, program-held, other programs", [t for t in texts if t in (
    "Shortcuts that start programs", "Window manager keys", "Keys held by the shell's own programs (read-only)",
    "Set in other programs (review only)")] == ["Shortcuts that start programs", "Window manager keys",
                                                 "Keys held by the shell's own programs (read-only)",
                                                 "Set in other programs (review only)"], str(texts))
it = item_for("Alt+Q")
check("a default row: keys, what it runs, where it comes from", it is not None and it.text(1) == "brightness-toggle" and
      it.text(2) == "this shell's default")
check("an Xfce row and a window manager row", item_for("Mail key").text(2) == "Xfce" and item_for("Alt+F4").text(1) == "Close the window")
win.grab().save(os.path.join(SHOTS, "shortcuts-dark.png"))

# ---- a program-held key cannot be edited
sw.edit(item_for("Alt+Tab"))
check("a held key says who holds it, opens nothing", "nfua-alttab" in sw.message.text() and sw.message.objectName() == "err",
      sw.message.text())

# ---- search
sw.search.setText("brightness")
pump(80)
shown_rows = [sw.tree.topLevelItem(i).text(0) for i in range(sw.tree.topLevelItemCount()) if not sw.tree.topLevelItem(i).isHidden()]
check("search by program", shown_rows == ["Alt+Q", "Alt+Z"], str(shown_rows))
sw.search.clear()

# ---- add: record the keys by pressing them; a taken combination is refused before OK
dlg = sw.add()
pump(150)
dlg.rec.setFocus()
QTest.keyClick(dlg.rec, Qt.Key.Key_Tab, Qt.KeyboardModifier.MetaModifier)
pump(80)
check("pressing Win+Tab records it, and it is refused: nfua-alttab holds it",
      dlg.rec.accel == "<Super>Tab" and "nfua-alttab" in dlg.msg.text() and not dlg.ok.isEnabled(), repr((dlg.rec.accel, dlg.rec.text(), dlg.msg.text(), QApplication.focusWidget())))
QTest.keyClick(dlg.rec, Qt.Key.Key_D, Qt.KeyboardModifier.MetaModifier)
pump(80)
check("Win+D is the window manager's (Show the desktop)", "Show the desktop" in dlg.msg.text() and not dlg.ok.isEnabled())
QTest.keyClick(dlg.rec, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
pump(80)
check("Ctrl+Alt+K is free", dlg.rec.accel == "<Primary><Alt>k" and dlg.rec.text() == "Ctrl+Alt+K" and dlg.ok.isEnabled(),
      dlg.rec.accel + " " + dlg.msg.text())
QTest.keyClick(dlg.rec, Qt.Key.Key_Escape)
check("Esc alone stops the recording, the keys stay", dlg.rec.accel == "<Primary><Alt>k")
dlg.command.setText("/bin/true --hello")
dlg.ok.click()
pump(150)
check("OK does not write: the change waits for Apply", len(writes()) == 0 and sw.apply_btn.isEnabled() and
      item_for("Ctrl+Alt+K") is not None and item_for("Ctrl+Alt+K").text(2) == "changed, not applied yet")

# ---- change keys of a default (Alt+Q -> Alt+J) and remove another (Alt+Z)
dlg = sw.edit(item_for("Alt+Q"))
pump(150)
QTest.keyClick(dlg.rec, Qt.Key.Key_J, Qt.KeyboardModifier.AltModifier)
pump(80)
dlg.ok.click()
pump(100)
dlg = sw.edit(item_for("Alt+Z"))
pump(150)
dlg.remove.click()
pump(100)
check("still nothing written", len(writes()) == 0)
sw.apply_btn.click()
pump(200)
c = chan()
check("Apply writes the live channel: the new key, the moved key, the removed ones",
      c.get("/commands/custom/<Primary><Alt>k") == "/bin/true --hello" and
      c.get("/commands/custom/<Alt>j") == "/home/user/.local/bin/brightness-toggle" and
      "/commands/custom/<Alt>q" not in c and "/commands/custom/<Alt>z" not in c, str(sorted(c)))
o = ov()
check("... and the overlay, together: set = new and moved keys, removed = the defaults taken away",
      o and o["set"] == {"/commands/custom/<Primary><Alt>k": "/bin/true --hello",
                         "/commands/custom/<Alt>j": "/home/user/.local/bin/brightness-toggle"} and
      sorted(o["removed"]) == ["/commands/custom/<Alt>q", "/commands/custom/<Alt>z"], str(o))
check("the list is read again and says so", item_for("Ctrl+Alt+K").text(2) == "added by you" and "applied" in sw.message.text(),
      sw.message.text())

# ---- Cancel drops what was not applied
dlg = sw.edit(item_for("Win+S"))
pump(150)
dlg.remove.click()
pump(100)
sw.cancel_btn.click()
pump(100)
check("Cancel drops an unapplied change", item_for("Win+S").text(2) == "this shell's default" and not sw.apply_btn.isEnabled()
      and "/commands/custom/<Super>s" in chan())

# ---- replay after a log-in: the record first, then nfua-settings --apply-hotkeys
subprocess.run(["sh", shortcuts.SCRIPT()], check=True, capture_output=True)
c = chan()
check("the record alone brings the defaults back (as at a log-in)", "/commands/custom/<Alt>q" in c and "/commands/custom/<Alt>z" in c)
run = [sys.executable, os.path.join(ROOT, "run.py"), "--apply-hotkeys"]
r = subprocess.run(run, capture_output=True, text=True, timeout=30)
c = chan()
check("--apply-hotkeys replays the user's changes after it", r.returncode == 0 and "/commands/custom/<Alt>q" not in c and
      c.get("/commands/custom/<Primary><Alt>k") == "/bin/true --hello", r.stdout + r.stderr)
r = subprocess.run(run + ["--check"], capture_output=True, text=True, timeout=30)
chk = json.loads(r.stdout)
check("--check: JSON of every command of the overlay, with whether its program exists",
      r.returncode == 0 and {x["keys"]: x["exists"] for x in chk["commands"]} == {"Ctrl+Alt+K": True, "Alt+J": False},
      r.stdout)

# ---- export
text = sw.export()
check("Export list: the whole list as text on the clipboard", "Shortcuts that start programs" in text and
      "Ctrl+Alt+K" in text and "nfua-alttab" in QApplication.clipboard().text())

# ---- restore defaults (asked first)
box = sw.restore()
pump(150)
box.button(QMessageBox.StandardButton.Yes).click()
pump(300)
c = chan()
o = ov()
backups = [f for f in os.listdir(os.path.dirname(shortcuts.OVERLAY())) if f.startswith("hotkeys.json.bak-")]
check("Restore defaults: the defaults back, the user's added key gone, the overlay emptied, a backup kept",
      "/commands/custom/<Alt>q" in c and "/commands/custom/<Primary><Alt>k" not in c and "/commands/custom/<Alt>j" not in c
      and o == {"version": 1, "set": {}, "removed": []} and backups, str((sorted(c), o, backups)))
check("Control Panel > Keyboard has 'View and change keyboard shortcuts'",
      any(t == "View and change keyboard shortcuts" and cmd[-2:] == ["--page", "keyboard-shortcuts"]
          for t, cmd in next(i for i in cpitems.shown_items() if i[0] == "keyboard")[5]))
look.stop(qapp)
os.environ["NFUA_SHELL_THEME"] = "light"
look.start(qapp, sheet=appmod.SHEET)
pump(300)
win.open_page("keyboard-shortcuts")
pump(300)
win.grab().save(os.path.join(SHOTS, "shortcuts-light.png"))
check("light: the page follows the mode", look.MODE[0] == "light")
look.stop(qapp)
for w2 in QApplication.topLevelWidgets():
    w2.close()
    w2.deleteLater()
print("shortcuts: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
QTest.qWait(150)
leave.leave(1 if fails else 0, threads=appmod.page_workers())
