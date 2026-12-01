#!/usr/bin/env python3
"""The list editors on the pages, on a private screen with a sandbox HOME (run by tests/all.sh).
Every app is a stand-in (tests/fakehook.py, state in $W/hooks/<name>.json): the lists are read
from its --status and written with its --set, never a file, never a real app."""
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
import tidy  # noqa: E402
tidy.set_details(True)      # these checks read the "Saved." / "Stored in" lines (Show technical details on)
os.environ.update(fixtures.seed_storage(W))
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
import app as appmod  # noqa: E402
import controls  # noqa: E402
import listedit  # noqa: E402
import look  # noqa: E402
import pagelist  # noqa: E402
import pages  # noqa: E402
import pages.system as sysmod  # noqa: E402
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
    try:
        with open(os.environ["NFUA_SETTINGS_CALLS"]) as f:
            return f.read().splitlines()
    except OSError:
        return []


def H(name):
    with open(os.path.join(W, "hooks", name + ".json")) as f:
        return json.load(f)["settings"]


def sets(since, name):
    return [c for c in calls()[since:] if c.startswith(name + " ") and "--set" in c.split() or c.startswith(name + " set ")]


def editor(page, key):
    win.open_page(page)
    QTest.qWait(60)
    iw = win.widget_for(key)
    assert iw is not None, "%s has no item %s" % (page, key)
    assert isinstance(iw.control, listedit.ListEditor), "%s is not a list editor" % key
    win.page_scroll.ensureWidgetVisible(iw.control, 0, 200)
    QTest.qWait(40)
    return iw.control


def tick(ed, value):
    for i, (v, _on) in enumerate(ed.rows()):
        if ed.spec.ident(v) == ed.spec.ident(value):
            r = ed.list.visualItemRect(ed.list.item(i))
            QTest.mouseClick(ed.list.viewport(), Qt.MouseButton.LeftButton, pos=listedit.BOX.translated(r.topLeft()).center())
            QTest.qWait(40)
            return
    raise AssertionError("no row %r" % (value,))


def select(ed, value):
    for i, (v, _on) in enumerate(ed.rows()):
        if ed.spec.ident(v) == ed.spec.ident(value):
            ed.list.setFocus()
            ed.list.setCurrentRow(i)
            return i
    raise AssertionError("no row %r" % (value,))


def shown(ed):
    return [ed.spec.label(v) for v, on in ed.rows() if on]


qapp = appmod.make_app()
reg = pages.registry()
win = appmod.SettingsWindow(reg)
win.resize(1130, 900)
win.show()
QTest.qWaitForWindowExposed(win)

# ================================================================ Notification Center: Edit your quick actions
n0 = len(calls())
ed = editor("notifications", "ac.tiles")
ids = [t[0] for t in sysmod.AC_TILES]
check("quick actions: all twelve tiles, the pinned ones first in their order and ticked",
      ed.rows() == [("dnd", True), ("snip", True)] + [(i, False) for i in ids if i not in ("dnd", "snip")], str(ed.rows()))
check("each tile with its label", [ed.spec.label(v) for v, _ in ed.rows()][:4] == ["Focus assist", "Screen snip", "All settings", "Network"]
      and ed.spec.label("brand_new") == "brand_new")
dpr = win.devicePixelRatioF()
check("each tile with its sign (every sign has a shared slot)",
      all(controls.glyph_pixmap(t[2], 16, look.K["s_text"], dpr, (22, 22)) is not None for t in sysmod.AC_TILES)
      and len({t[2] for t in sysmod.AC_TILES}) == 12)
check("the ids and the default order are the Notification Center's (SETTINGS-MAP, af14c2d)",
      ids == ["settings", "network", "dnd", "snip", "compositor", "ventilation", "mic", "screen_off", "clipboard", "brightness", "taskmgr", "search"]
      and sysmod.AC_TILE_DEFAULTS == ids[:9])
check("opening the page wrote nothing", sets(n0, "actioncenter") == [], str(sets(n0, "actioncenter")))
check("a fixed set: no Add / Remove; Restore defaults offered", not ed.add_row.isVisible() and not ed.remove.isVisible() and ed.restore.isEnabled())
n = len(calls())
tick(ed, "brightness")
check("tick a tile: the whole list goes through the Notification Center's own --set, as JSON",
      sets(n, "actioncenter") == ['actioncenter --set tiles ["dnd", "snip", "brightness"]'] and H("actioncenter")["tiles"] == ["dnd", "snip", "brightness"]
      and ed.msg.text() == "Saved.", str(sets(n, "actioncenter")))
select(ed, "brightness")
QTest.keyClick(ed.list, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
for _ in range(8):
    QTest.keyClick(ed.list, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
check("Alt+Up: the tile moves in front of the hidden rows and of the others", H("actioncenter")["tiles"] == ["brightness", "dnd", "snip"], str(H("actioncenter")["tiles"]))
tick(ed, "dnd")
check("untick: the tile is unpinned", H("actioncenter")["tiles"] == ["brightness", "snip"] and shown(ed) == ["Brightness", "Screen snip"])
win.grab().save(os.path.join(SHOTS, "lists-quick-actions-dark.png"))
QTest.mouseClick(ed.restore, Qt.MouseButton.LeftButton)
check("Restore defaults: the Notification Center's default tiles in its order", H("actioncenter")["tiles"] == sysmod.AC_TILE_DEFAULTS
      and [v for v, on in ed.rows() if on] == sysmod.AC_TILE_DEFAULTS and not ed.restore.isEnabled(), str(H("actioncenter")["tiles"]))
fixtures.w(W + "/hooks/actioncenter.down", "")
n = len(calls())
tick(ed, "search")
check("the Notification Center refuses (not running): its own line, the list as it is", "not running" in ed.msg.text() and ed.msg.objectName() == "err"
      and H("actioncenter")["tiles"] == sysmod.AC_TILE_DEFAULTS and ("search", False) in ed.rows(), ed.msg.text())
os.remove(W + "/hooks/actioncenter.down")
with open(appmod.store.LOG_FILE()) as f:
    log = f.read()
check("list changes are in the change log", log.count("run.py tiles") >= 4, log[-400:])
entry = [e for e in pagelist.entries(reg) if e["name"] == "notifications"][0]
check("--list-pages --json: the page carries the words", {"quick", "actions", "tiles", "muted", "quiet"} <= set(entry["keywords"].split()))
hits = [(p.id, getattr(i, "key", None)) for p, i, _s in reg.search("quick actions")]
check("the Settings search finds the list itself", ("notifications", "ac.tiles") in hits, str(hits))

# ---- the Notification Center's app lists (under the page's Advanced since 2026-11-20)
win.set_expanded("ac.advanced", True)
ed = editor("notifications", "ac.muted")
check("turned-off apps: the app names, Add / Remove, no order", shown(ed) == ["X app"] and ed.remove.isVisible() and not ed.up.isVisible())
n = len(calls())
select(ed, ["x", "X app"])
QTest.keyClick(ed.list, Qt.Key.Key_Delete)
check("Del turns the app on again (--set muted [])", sets(n, "actioncenter") == ["actioncenter --set muted []"] and H("actioncenter")["muted"] == []
      and ed.empty.isVisible() and ed.empty.text() == "No app is turned off.", str(sets(n, "actioncenter")))
ed = editor("notifications", "ac.quiet")
ed.entry.setFocus()
QTest.keyClicks(ed.entry, "steam")
QTest.keyClick(ed.entry, Qt.Key.Key_Return)
check("add a quiet app by its key: a [key, name] pair is written", H("actioncenter")["quiet"] == [["steam", "steam"]], str(H("actioncenter")["quiet"]))

# ================================================================ taskbar: pinned apps
ed = editor("taskbar", "taskbar.pinned")
check("taskbar pins: the launchers' names, free list with order", shown(ed) == ["nfua-explorer"] and ed.up.isVisible() and ed.add_row.isVisible())
n = len(calls())
ed.entry.setText("fakepad.desktop")
ed.add_typed()
check("pin by launcher name: the id is written as the taskbar keeps it (without .desktop), the name is shown",
      sets(n, "nfua-taskbar") == ['nfua-taskbar --set tasks.pinned ["nfua-explorer", "fakepad"]'] and shown(ed) == ["nfua-explorer", "Fake Pad"],
      "%s %s" % (sets(n, "nfua-taskbar"), shown(ed)))
ed.entry.setText("no-such-program")
ed.add_typed()
check("a name without an installed launcher is refused before anything is written", "No launcher named no-such-program.desktop" in ed.msg.text()
      and H("nfua-taskbar")["tasks.pinned"] == ["nfua-explorer", "fakepad"], ed.msg.text())
ed.entry.clear()
select(ed, "fakepad")
QTest.keyClick(ed.list, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
check("reorder the pins", H("nfua-taskbar")["tasks.pinned"] == ["fakepad", "nfua-explorer"])
QTest.keyClick(ed.list, Qt.Key.Key_Delete)
check("unpin with Del", H("nfua-taskbar")["tasks.pinned"] == ["nfua-explorer"])
check("the parts of the bar stay with Notification Area Icons (a link, not a second editor)",
      win.widget_for("items") is not None and not isinstance(win.widget_for("items").control, listedit.ListEditor))

# ================================================================ Start menu
ed = editor("start", "start.pinned")
check("Start pins shown", [v for v, _ in ed.rows()] == ["a.desktop"])
n = len(calls())
ed.entry.setText("otherpad")
ed.add_typed()
ed.entry.setText("fakepad")
ed.add_typed()
check("pin two programs: ids with .desktop, as the Start menu keeps them", H("startmenu")["pinned"] == ["a.desktop", "otherpad.desktop", "fakepad.desktop"]
      and sets(n, "startmenu")[-1] == 'startmenu --set pinned ["a.desktop", "otherpad.desktop", "fakepad.desktop"]', str(sets(n, "startmenu")))
select(ed, "fakepad.desktop")
QTest.mouseClick(ed.up, Qt.MouseButton.LeftButton)
check("Move up", H("startmenu")["pinned"] == ["a.desktop", "fakepad.desktop", "otherpad.desktop"])
ed = editor("start", "start.hidden")
check("hidden programs: no order buttons, Restore defaults = show all again", shown(ed) == ["h"] and not ed.up.isVisible() and ed.restore.isEnabled())
QTest.mouseClick(ed.restore, Qt.MouseButton.LeftButton)
check("... which sends an empty list", H("startmenu")["hidden"] == [] and ed.empty.isVisible())
ed = editor("start", "start.all_order")
check("All Programs order: empty = the default order, said in words; nothing to add", ed.empty.isVisible()
      and "default order" in ed.empty.text() and not ed.add_row.isVisible())
st = json.load(open(W + "/hooks/startmenu.json"))
st["settings"]["all_order"] = ["folder:/Games", "folder:/Office", "app:fakepad.desktop"]
fixtures.w(W + "/hooks/startmenu.json", json.dumps(st))
import pages.personalisation as pers  # noqa: E402
pers.STARTMENU._at = 0.0
ed = editor("taskbar", "taskbar.pinned")
ed = editor("start", "start.all_order")
check("an own order: folders and programs by name, reorder only", shown(ed) == ["Games", "Office", "Fake Pad"] and ed.up.isVisible()
      and not ed.remove.isVisible(), str(shown(ed)))
select(ed, "app:fakepad.desktop")
QTest.keyClick(ed.list, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
check("reorder All Programs", H("startmenu")["all_order"] == ["folder:/Games", "app:fakepad.desktop", "folder:/Office"])

# ================================================================ Clipboard, tray watcher
ed = editor("clipboard", "clip.excluded_apps")
ed.entry.setText("keepassxc, bitwarden")
ed.add_typed()
check("clipboard: one class name at a time", "no commas" in ed.msg.text() and H("clipboard")["excluded_apps"] == [])
ed.entry.setText("keepassxc")
ed.add_typed()
check("clipboard: excluded app added", H("clipboard")["excluded_apps"] == ["keepassxc"] and shown(ed) == ["keepassxc"])
st = json.load(open(W + "/hooks/watcher.json"))
st["settings"]["ignore"] = [{"source": "kernel", "event_id": 7, "contains": "usb"}, {"source": "sshd"}]
fixtures.w(W + "/hooks/watcher.json", json.dumps(st))
sysmod.WATCH._at = 0.0
ed = editor("events", "watch.ignore")
check("ignore rules: each rule in words; remove only (rules are made in Event Viewer)",
      shown(ed) == ['kernel   ·   event 7   ·   text contains "usb"', "sshd"] and ed.remove.isVisible() and not ed.add_row.isVisible()
      and not ed.up.isVisible(), str(shown(ed)))
select(ed, {"source": "sshd"})
n = len(calls())
QTest.mouseClick(ed.remove, Qt.MouseButton.LeftButton)
check("remove a rule: the rest is written whole, as objects", H("watcher")["ignore"] == [{"source": "kernel", "event_id": 7, "contains": "usb"}]
      and len(sets(n, "watcher")) == 1, str(sets(n, "watcher")))
win.grab().save(os.path.join(SHOTS, "lists-ignore-rules-dark.png"))

# ================================================================ Explorer: Quick access with separator lines (hook 8f72e89)
P0 = ["/home/u/Desktop", "/home/u/Downloads", "---", "/data/Films", "---", "/data/Music"]
n = len(calls())
ed = editor("explorer", "ex.pins")
check("Quick access: unlocked, every row shown, the two separator lines as rows of their own", ed.writable and [v for v, _ in ed.rows()] == P0
      and shown(ed)[2] == shown(ed)[4] and "separator line" in shown(ed)[2] and ed.add_row.isVisible() and ed.up.isVisible())
check("opening wrote nothing", sets(n, "explorer") == [])
ed.list.setFocus()
ed.list.setCurrentRow(5)
QTest.keyClick(ed.list, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
check("a folder moved over a separator: both separators are still in the list that is written",
      H("explorer")["pins"] == ["/home/u/Desktop", "/home/u/Downloads", "---", "/data/Films", "/data/Music", "---"]
      and sets(n, "explorer")[-1] == "explorer --set pins " + json.dumps(H("explorer")["pins"]), str(sets(n, "explorer")))
ed.list.setCurrentRow(5)
QTest.keyClick(ed.list, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
QTest.keyClick(ed.list, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
check("the SECOND separator moved up twice: it is that row that moved, and the selection stayed on it",
      H("explorer")["pins"] == ["/home/u/Desktop", "/home/u/Downloads", "---", "---", "/data/Films", "/data/Music"]
      and ed.list.currentRow() == 3, "%s row %s" % (H("explorer")["pins"], ed.list.currentRow()))
QTest.keyClick(ed.list, Qt.Key.Key_Delete)
check("one separator removed with Del, the other stays", H("explorer")["pins"] == ["/home/u/Desktop", "/home/u/Downloads", "---", "/data/Films", "/data/Music"])
ed.entry.setText("---")
ed.add_typed()
ed.entry.setText("~/Pictures")
ed.add_typed()
check("a separator can be added although one is there already; a folder after it", H("explorer")["pins"][-2:] == ["---", os.environ["HOME"] + "/Pictures"]
      and H("explorer")["pins"].count("---") == 2 and ed.msg.text() == "Saved.", str(H("explorer")["pins"]))
ed.entry.setText("/data/Films")
ed.add_typed()
check("no folder twice", "Already in the list" in ed.msg.text() and H("explorer")["pins"].count("/data/Films") == 1)
ed.entry.setText("Films")
ed.add_typed()
check("a relative path is refused before the Explorer is asked", "full folder path" in ed.msg.text())
ed.entry.clear()
check("no Restore defaults here (the Explorer names no default list)", not ed.restore.isVisible())

# ================================================================ Photo Viewer: folders for Move to / Copy to (hook 09df956)
ed = editor("app-options", "pv.targets")
check("Photo Viewer folders: unlocked, in the viewer's order, Add / Remove / order", ed.writable and [v for v, _ in ed.rows()] == ["/pics/sorted", "/pics/best"]
      and ed.add_row.isVisible() and ed.up.isVisible() and ed.restore.isVisible())
n = len(calls())
ed.entry.setText("~/Pictures/New")
ed.add_typed()
want = ["/pics/sorted", "/pics/best", os.environ["HOME"] + "/Pictures/New"]
check("add a folder: ~ is expanded, the whole list goes through run.py --set targets=<JSON>", H("photoviewer")["targets"] == want
      and sets(n, "photoviewer") == ["photoviewer --set targets=" + json.dumps(want)] and shown(ed)[-1] == "~/Pictures/New", str(sets(n, "photoviewer")))
ed.entry.setText("Pictures/relative")
ed.add_typed()
check("a relative path is refused here, before the viewer is asked", "full folder path" in ed.msg.text() and H("photoviewer")["targets"] == want)
ed.entry.clear()
select(ed, want[2])
QTest.keyClick(ed.list, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
QTest.keyClick(ed.list, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
check("reorder: the new folder first", H("photoviewer")["targets"] == [want[2], want[0], want[1]])
select(ed, "/pics/best")
QTest.keyClick(ed.list, Qt.Key.Key_Delete)
check("remove with Del", H("photoviewer")["targets"] == [want[2], want[0]])
for i in range(7):
    ed.entry.setText("/pics/n%d" % i)
    ed.add_typed()
check("nine folders fit", len(H("photoviewer")["targets"]) == 9 and ed.msg.text() == "Saved.")
n = len(calls())
ed.entry.setText("/pics/tenth")
ed.add_typed()
check("the tenth is refused with the limit, nothing is sent", "at most 9" in ed.msg.text() and len(H("photoviewer")["targets"]) == 9
      and sets(n, "photoviewer") == [], ed.msg.text())
ed.entry.clear()
QTest.mouseClick(ed.restore, Qt.MouseButton.LeftButton)
check("Restore defaults clears the list (--set targets=[])", H("photoviewer")["targets"] == [] and ed.empty.isVisible())
check("the Search lists stay in Search's own window (linked, not copied)", win.open_page("search-index") and
      not any(isinstance(w_.control, listedit.ListEditor) for w_ in win.item_widgets))
words = {e["name"]: set(e["keywords"].split()) for e in pagelist.entries(reg)}
check("--list-pages --json carries the lists' words", {"pinned", "unpin"} <= words["taskbar"] and {"pinned", "hidden"} <= words["start"]
      and {"excluded"} <= words["clipboard"] and {"ignore", "rules"} <= words["events"] and {"quick", "access"} <= words["explorer"])

# ================================================================ light, end
look.stop(qapp)
os.environ["NFUA_SHELL_THEME"] = "light"
look.start(qapp, sheet=appmod.SHEET)
ed = editor("notifications", "ac.tiles")
QTest.qWait(250)
win.grab().save(os.path.join(SHOTS, "lists-quick-actions-light.png"))
check("light: the page with the list follows the mode", look.MODE[0] == "light")
look.stop(qapp)
win.close()
for w2 in QApplication.topLevelWidgets():
    w2.close()
    w2.deleteLater()
print("lists: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
QTest.qWait(100)
leave.leave(1 if fails else 0, threads=appmod.page_workers())
