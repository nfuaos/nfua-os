#!/usr/bin/env python3
"""GUI test on a private screen with a sandbox HOME (run by tests/all.sh through the shared harness).
Covers: every page builds, deep links, back, search, writes reach the files (and only the
wanted key), backups, read-only items are locked, actions call the right commands,
single instance + second start switches page, window place is remembered."""
import json
import os
import subprocess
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
import tidy  # noqa: E402
tidy.set_details(True)      # these checks read the "Saved." / "Stored in" lines (Show technical details on)
os.environ.update(fixtures.seed_storage(W))

HOOKED_BEFORE = None
from PyQt6.QtCore import QPoint, Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel  # noqa: E402
import app as appmod  # noqa: E402
import pages  # noqa: E402
import pages.system as sysmod  # noqa: E402
import store  # noqa: E402

CFG = os.environ["XDG_CONFIG_HOME"]
fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def J(rel):
    with open(os.path.join(CFG, rel)) as f:
        return json.load(f)


def H(name):
    """Settings of a stand-in app (tests/fakehook.py state)."""
    with open(os.path.join(W, "hooks", name + ".json")) as f:
        return json.load(f)["settings"]


def choose(iw, data):
    iw.control.setCurrentIndex(iw.control.findData(data))
    iw.control.activated.emit(iw.control.currentIndex())
    pump()


def type_in(iw, text):
    iw.control.setText(text)
    iw.control.editingFinished.emit()
    pump()


def tree_state():
    """Bytes of every file under the sandbox config of the apps that have a front end."""
    out = {}
    for app in ("nfua-taskbar", "nfua-startmenu", "nfua-taskmgr", "nfua-explorer", "nfua-eventviewer",
                "nfua-photoviewer", "nfua-notepad", "snip", "nfua-frames", "nfua-paint", "nfua-alttab"):
        for d, _dirs, files in os.walk(os.path.join(CFG, app)):
            for n in files:
                out[os.path.join(d, n)] = open(os.path.join(d, n), "rb").read()
    out["ac"] = open(os.path.join(CFG, "nfua/actioncenter/config.json"), "rb").read()
    return out


def calls():
    try:
        return open(os.environ["NFUA_SETTINGS_CALLS"]).read().splitlines()
    except OSError:
        return []


def pump(ms=60):
    QTest.qWait(ms)


def click(widget):
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(widget.width() // 2, widget.height() // 2))
    pump()


def shot(win, name):
    os.makedirs(os.path.join(ROOT, "shots"), exist_ok=True)
    win.grab().save(os.path.join(ROOT, "shots", name + ".png"))


qapp = appmod.make_app()
reg = pages.registry()
win = appmod.SettingsWindow(reg)
win.show_first()
QTest.qWaitForWindowExposed(win)
pump(200)

# ---------------------------------------------------------------- home
check("starts on home", win.current is None and win.stack.currentWidget() is win.home)
check("one tile per category", len(win.tiles) == len(reg.categories) == 12)
import storage  # noqa: E402
storage.STAT_TIMEOUT = 1.5
check("dpr 2 like the real screen", win.devicePixelRatioF() == 2.0, str(win.devicePixelRatioF()))
shot(win, "home")
click(win.tiles[3])
check("tile opens the category's first page", win.current is not None and win.current.id == "background")
check("nav lists the category's pages", list(win.nav_rows) == [p.id for p in reg.categories[3].pages])
check("nav row selected", win.nav_rows["background"].selected and not win.nav_rows["taskbar"].selected)
click(win.nav_rows["taskbar"])
check("nav click", win.current.id == "taskbar")
click(win.back)
check("back -> previous page", win.current.id == "background")
click(win.back)
check("back -> home", win.current is None)
click(win.back) if win.back.isVisible() else None

# ---------------------------------------------------------------- every page builds and shows values
bad = []
for c in reg.categories:
    for p in c.pages:
        check("open " + p.id, win.open_page(p.id))
        pump(30)
        for iw in win.item_widgets:
            if iw.item.get and iw.error and iw.error.startswith("could not be read"):
                bad.append("%s/%s: %s" % (p.id, iw.item.key, iw.error))
        shot(win, "page-" + p.id)
check("no page item crashed", not bad, "; ".join(bad))
check("unknown page refused", win.open_page("nonsense") is False)
check("alias", win.open_page("ms-settings:quiethours") and win.current.id == "notifications")
check("category id as link", win.open_page("personalisation") and win.current.id == "background")


def item(page, key):
    win.open_page(page)
    pump(30)
    iw = win.widget_for(key)
    assert iw is not None, "%s has no item %s" % (page, key)
    return iw


# ---------------------------------------------------------------- taskbar (through nfua-taskbar --set)
HOOKED_BEFORE = tree_state()
n = len(calls())
iw = item("taskbar", "tasks.previews")
check("value from --status (stderr noise ignored)", iw.control.isChecked() is True and iw.error is None, str(iw.error))
click(iw.control)
check("toggle went through --set", "nfua-taskbar --set tasks.previews false" in calls()[n:], str(calls()[n:]))
check("the app has the value", H("nfua-taskbar")["tasks.previews"] is False)
check("a tidy row: no Saved. line, the switch says Off", not iw.msg.isVisible() and iw.state.text() == "Off", iw.msg.text())
click(iw.control)
check("toggle back", H("nfua-taskbar")["tasks.previews"] is True)
iw = item("taskbar", "tasks.middle_click")
choose(iw, "close")
check("choice set", H("nfua-taskbar")["tasks.middle_click"] == "close")
iw = item("taskbar", "height")
iw.control.setValue(50)
iw.control.editingFinished.emit()
check("number set as an int", H("nfua-taskbar")["height"] == 50)
iw = item("taskbar", "hard_edge")
check("hard edge is a switch now", iw.item.writable and iw.control.isChecked() is True)
click(iw.control)
check("hard edge off", H("nfua-taskbar")["hard_edge"] is False)
iw = item("taskbar", "items")
check("a JSON list is a text box under Advanced", iw.item.kind == "text" and iw.item.writable
      and iw.item.under == "taskbar.advanced")
# the page is built from the taskbar's own table (nfua-taskbar --keys)
import taskbarkeys  # noqa: E402
win.open_page("taskbar")
pump(60)
keys_now = [w.item.key for w in win.item_widgets]
check("Taskbar: built from --keys, the Taskbar section first in its order",
      [k for k in keys_now if k in ("style", "size", "locked", "autohide", "tasks.combine", "tasks.badges",
                                    "peek.use_peek")] == ["style", "size", "locked", "autohide", "tasks.combine",
                                                          "tasks.badges", "peek.use_peek"], str(keys_now[:12]))
check("Taskbar: short labels", win.widget_for("locked").item.label == "Lock the taskbar" and
      win.widget_for("tasks.combine").item.label == "Combine taskbar buttons")
check("Taskbar location on screen: not shown until every app follows the bar", win.widget_for("edge") is None
      and win.widget_for("taskbar.location") is None)
cb = win.widget_for("tasks.combine")
check("a choice gets its labels", [cb.control.itemText(i) for i in range(cb.control.count())] ==
      ["Always, hide labels", "When the taskbar is full", "Never"])
check("system icons: one switch each", win.widget_for("system_icons.clock").item.label == "Clock" and
      win.widget_for("system_icons.network") is not None)
tray_keys = [k for k in keys_now if k.startswith("tray.icon.")]
check("Select which icons appear on the taskbar: one switch per known icon, on the bar = on",
      tray_keys == ["tray.icon.a", "tray.icon.b", "tray.icon.c-app"] and win.widget_for("tray.icon.a").control.isChecked()
      and not win.widget_for("tray.icon.c-app").control.isChecked() and win.widget_for("tray.show_all") is not None
      and keys_now.index("tray.show_all") < keys_now.index("tray.icon.a"), str(tray_keys))
n = len(calls())
click(win.widget_for("tray.icon.c-app").control)
pump(60)
check("an icon switched on: the whole list through --set tray.shown, in the known order",
      H("nfua-taskbar")["tray.shown"] == ["a", "b", "c-app"] and any(c.startswith("nfua-taskbar --set tray.shown") for c in calls()[n:]),
      str(calls()[n:]))
click(win.widget_for("tray.icon.a").control)
pump(60)
check("... and one switched off", H("nfua-taskbar")["tray.shown"] == ["b", "c-app"])
sysk = [k for k in keys_now if k.startswith("system_icons.")]
check("System icons: the ones the taskbar has, in order", sysk == ["system_icons." + p for p in ("clock", "volume", "network")],
      str(sysk))
import taskbarspec  # noqa: E402
hidden_keys = {e["key"] for e in taskbarspec.load()[0] if e.get("hidden")} | {"edge", "vertical_width"}
check("every shown key of the table has a row (pinned apps in their list editor)",
      all(r["key"] in keys_now or r["key"] in hidden_keys for r in taskbarkeys.keys()) and "taskbar.pinned" in keys_now,
      str([r["key"] for r in taskbarkeys.keys() if r["key"] not in keys_now and r["key"] not in hidden_keys]))
n = len(calls())
lat = win.widget_for("solarclock.lat")
lat.control.setText("50.45")
lat.control.editingFinished.emit()
pump(60)
check("a decimal number goes through --set", "nfua-taskbar --set solarclock.lat 50.45" in calls()[n:] and
      H("nfua-taskbar")["solarclock.lat"] == 50.45, str(calls()[n:]))
lab = win.widget_for("layout.labels")
check("a JSON value is a text box with its JSON", lab.item.writable and '"us": "EN"' in lab.control.text())
win.grab().save(os.path.join(ROOT, "shots", "taskbar-page-dark.png"))
win.page_scroll.widget().grab().save(os.path.join(ROOT, "shots", "taskbar-page-full-dark.png"))
iw = item("dateandtime", "clock.time")
choose(iw, "%H:%M:%S")
check("clock format", H("nfua-taskbar")["clock.time"] == "%H:%M:%S")
check("change log names the command", "nfua-taskbar tasks.previews" in open(store.LOG_FILE()).read())

# ---------------------------------------------------------------- desktop
iw = item("desktop-icons", "show_icons")
click(iw.control)
d = J("nfua/desktop/config.json")
check("desktop icons off", d["show_icons"] is False and d["wallpaper"]["image"] == "/x/pic.jpg")
iw = item("desktop-icons", "special.network")
click(iw.control)
check("nested key merged", J("nfua/desktop/config.json")["special"] == {"network": True})
iw = item("desktop-icons", "Icon size")
iw.control.setCurrentIndex(iw.control.findData(96))
iw.control.activated.emit(iw.control.currentIndex())
check("icon size is a number", J("nfua/desktop/config.json")["icon_size"] == 96)
iw = item("background", "Choose a fit")
iw.control.setCurrentIndex(iw.control.findData("tile"))
iw.control.activated.emit(iw.control.currentIndex())
d = J("nfua/desktop/config.json")
check("wallpaper fit", d["wallpaper"] == {"image": "/x/pic.jpg", "style": "tile", "color": "#102030"})
iw = item("background", "wallpaper.mode")
check("Background: Picture while a picture is set and no mode is written", iw.control.currentData() == "picture"
      and [iw.control.itemData(i) for i in range(iw.control.count())] == ["picture", "color", "slideshow"])
choose(iw, "slideshow")
check("Slideshow chosen: written as wallpaper.mode, asks for the folder", J("nfua/desktop/config.json")["wallpaper"]["mode"]
      == "slideshow" and "folder" in iw.msg.text(), iw.msg.text())
iw = item("background", "wallpaper.slideshow.folder")
type_in(iw, W + "/no-such-folder")
check("a folder that does not exist is refused", "no such folder" in iw.msg.text()
      and "slideshow" not in J("nfua/desktop/config.json")["wallpaper"], iw.msg.text())
os.makedirs(W + "/home/Pictures/Slides", exist_ok=True)
type_in(iw, "~/Pictures/Slides")
check("the folder: stored as a full path", J("nfua/desktop/config.json")["wallpaper"]["slideshow"]["folder"]
      == W + "/home/Pictures/Slides", str(J("nfua/desktop/config.json")["wallpaper"]))
iw = item("background", "wallpaper.slideshow.interval_min")
check("Change picture every: Windows' list, 30 minutes until chosen", iw.control.currentData() == 30 and iw.control.count() == 6)
choose(iw, 60)
click(item("background", "wallpaper.slideshow.shuffle").control)
pump()
ss = J("nfua/desktop/config.json")["wallpaper"]
check("interval and shuffle in the same group, the picture and fit kept", ss["slideshow"] == {
    "folder": W + "/home/Pictures/Slides", "interval_min": 60, "shuffle": True} and ss["style"] == "tile" and ss["image"] == "/x/pic.jpg", str(ss))
fixtures.tool(os.path.join(W, "bin"), "nfua-studio")
n = len(calls())
click(item("background", "background.icons").control)
pump(400)
check("Change icons opens NFUA Studio on its icons page (nfua_common.apps.run_args)",
      any(c.strip() == "nfua-studio --page icons" for c in calls()[n:]), str(calls()[n:]))
n = len(calls())
click(item("background", "Picture and colour").control)
check("Personalise opens the desktop's own window", any(c == "nfua-desktop --personalize" for c in calls()[n:]) or
      (pump(400) or any(c == "nfua-desktop --personalize" for c in calls()[n:])))

# ---------------------------------------------------------------- colours, Start (their --set)
iw = item("colours", "tm.themeMode")
check("task manager mode shown (three states) and writable", iw.control.currentData() == "white" and iw.item.writable
      and [iw.control.itemData(i) for i in range(iw.control.count())] == ["follow", "dark", "white"])
n = len(calls())
choose(iw, "follow")
check("task manager follows the shell through --set themeMode", "nfua-taskmgr --set themeMode follow" in calls()[n:] and
      H("nfua-taskmgr")["themeMode"] == "follow" and not any("whiteMode" in c for c in calls()[n:]), str(calls()[n:]))
iw = item("colours", "tm.font")
type_in(iw, "Arial")
check("text item set", H("nfua-taskmgr")["font"] == "Arial" and iw.msg.text() == "Saved.", iw.msg.text())
choose(item("colours", "tm.textSize"), 12)
check("text size", H("nfua-taskmgr")["textSize"] == 12)
n = len(calls())
choose(item("colours", "np.theme"), "dark")
check("notepad pinned dark through --set theme (app not running: still set)", H("notepad")["theme"] == "dark"
      and "notepad --set theme dark" in calls()[n:], str(calls()[n:]))
iw = item("colours", "colours.start")
check("start menu left pane offers Follow the shell", iw.control.findData("follow") == 0)
iw = item("start", "start.left_theme")
choose(iw, "black")
check("start menu theme", H("startmenu")["left_theme"] == "black" and iw.msg.text() == "Saved.")
iw = item("start", "start.power_button")
check("Start: the power button row shows the saved Restart, offers the menu's five actions in its words",
      iw.control.currentData() == "restart" and iw.control.currentText() == "Restart" and iw.item.writable
      and [(iw.control.itemData(i), iw.control.itemText(i)) for i in range(iw.control.count())] ==
      [("shutdown", "Shut down"), ("restart", "Restart"), ("sleep", "Sleep"), ("lock", "Lock"), ("logoff", "Log off")],
      str([iw.control.itemText(i) for i in range(iw.control.count())]))
n = len(calls())
choose(iw, "shutdown")
check("... Shut down goes to the menu through --set power_button shutdown", H("startmenu")["power_button"] == "shutdown"
      and "startmenu --set power_button shutdown" in calls()[n:] and iw.msg.text() == "Saved.", str(calls()[n:]))
choose(iw, "lock")
check("... and Lock", H("startmenu")["power_button"] == "lock" and iw.control.currentText() == "Lock")
iw = item("search-index", "search.flyout.layout")
check("Searching: the search box layout row shows auto, offers auto / full / compact, through Search's command",
      iw.control.currentData() == "auto" and iw.item.writable and iw.item.stored == "nfua-search --set flyout.layout"
      and [iw.control.itemData(i) for i in range(iw.control.count())] == ["auto", "full", "compact"], iw.item.stored)
n = len(calls())
choose(iw, "compact")
check("... Compact goes to Search through --set flyout.layout compact (its file is never written here)",
      H("search")["flyout.layout"] == "compact" and "search --set flyout.layout compact" in calls()[n:]
      and iw.msg.text() == "Saved." and "flyout" not in open(CFG + "/nfua/search/config.json").read(),
      str(calls()[n:]))
choose(iw, "full")
check("... and Full", H("search")["flyout.layout"] == "full" and iw.control.currentData() == "full")
iw = item("start", "start.home_max")
iw.control.setValue(7)
iw.control.editingFinished.emit()
check("start menu first page", H("startmenu")["home_max"] == 7)
check("hidden list shown", [v for v, _on in item("start", "start.hidden").control.rows()] == ["h.desktop"])
click(item("start", "start.unhide").control)
check("un-hide all sends an empty list", H("startmenu")["hidden"] == [] and "startmenu --set hidden []" in calls())

# ---------------------------------------------------------------- window frames: on-the-fly with 200 ms debounce + immediate buttons/alignment
n = len(calls())
check("frames: no Apply/Discard/Pending widgets",
      win.open_page("window-frames") and win.widget_for("frames.apply") is None
      and win.widget_for("frames.discard") is None and win.widget_for("frames.pending") is None)
iw = item("window-frames", "frames.title_height")
iw.control.setValue(64)
iw.control.editingFinished.emit()
pump(40)
iw2 = item("window-frames", "frames.title_active")
type_in(iw2, "#101010")
check("frames: debounced before 200 ms (preview updates at once)",
      not [c for c in calls()[n:] if "--set" in c]
      and item("window-frames", "frames.preview").control.values()["title_active"] == "#101010", str(calls()[n:]))
pump(280)
sets = [c for c in calls()[n:] if "--set" in c]
check("frames: debounce batches edits into ONE --set call",
      sets == ["nfua-frames --set title_height 64 title_active #101010"]
      and H("nfua-frames")["title_height"] == 64 and H("nfua-frames")["title_active"] == "#101010", str(sets))
iw_bl = item("window-frames", "frames.button_layout")
type_in(iw_bl, "no!")
pump(280)
check("frames: the app's refusal is shown", "button_layout: bad value" in iw_bl.msg.text(), iw_bl.msg.text())
check("frames: invalid value reverted", iw_bl.control.text() == "O|HMC", iw_bl.control.text())
iw_cr = item("window-frames", "frames.corner_radius")
iw_bs = win.widget_for("frames.button_style")
rc = win.widget_for("frames.corners")
pv = win.widget_for("frames.preview").control
n = len(calls())
check("rounded corners 0 to 12", (iw_cr.control.minimum(), iw_cr.control.maximum(), iw_cr.control.value()) == (0, 12, 0))
iw_cr.control.setValue(8)
iw_cr.control.editingFinished.emit()
iw_bs.control.setCurrentIndex(iw_bs.control.findData("outline"))
iw_bs.control.activated.emit(iw_bs.control.currentIndex())
check("Rounded corners: a dropdown Off / Small / Medium / Large, Medium = the waiting 8 px",
      [rc.control.itemText(i) for i in range(rc.control.count())] == ["Off", "Small", "Medium", "Large"]
      and rc.control.currentText() == "Medium" and rc.item.under is None, str([rc.control.itemText(i) for i in range(rc.control.count())]))
check("... the exact number is under Advanced", iw_cr.item.under == "frames.advanced")
check("the preview draws the staged values", pv.values()["corner_radius"] == 8 and pv.values()["button_style"] == "outline")
pump(280)
sets = [c for c in calls()[n:] if "--set" in c]
check("corners and button style batched into one nfua-frames --set call",
      sets == ["nfua-frames --set corner_radius 8 button_style outline"]
      and H("nfua-frames")["corner_radius"] == 8 and H("nfua-frames")["button_style"] == "outline", str(sets))
pv.grab().save(os.path.join(ROOT, "shots", "frames-preview-dark.png"))
choose(rc, 12)
check("... Large stages as 12", iw_cr.control.value() == 12)
choose(rc, 8)
iw_cr.control.setValue(6)
iw_cr.control.editingFinished.emit()
check("... any other value shows as Custom (6 px)", rc.control.currentText() == "Custom (6 px)")
iw_cr.control.setValue(8)
iw_cr.control.editingFinished.emit()
pump(280)

# ---------------------------------------------------------------- notifications (ini, line exact)
rc = os.path.join(CFG, "nfua/actioncenter/notifyrc")
orig = open(rc).read()
iw = item("notifications", "notify:org.kde.konsole")
check("an app the Notification Center marks Installed=false: greyed, '(not installed)', its choice still editable",
      iw.item.label.endswith("(not installed)") and iw.item.faded and iw.item.writable and iw.control.isEnabled() and
      iw.control.currentData() == "quiet", iw.item.label)
iw.control.setCurrentIndex(iw.control.findData("off"))
iw.control.activated.emit(iw.control.currentIndex())
t = open(rc).read()
check("... its choice is written, the Installed line left as it is (the Notification Center owns it)",
      "[Applications][org.kde.konsole]\nSeen=true\nShowPopups=false\nInstalled=false\nShowInHistory=false\n" in t, repr(t))
iw.control.setCurrentIndex(iw.control.findData("quiet"))
iw.control.activated.emit(iw.control.currentIndex())
check("... and back", open(rc).read() == orig)
check("an installed app is not greyed", not item("notifications", "notify:alpha").item.faded)
iw = item("notifications", "notify:alpha")
check("app on", iw.control.currentData() == "on")
iw.control.setCurrentIndex(iw.control.findData("off"))
iw.control.activated.emit(iw.control.currentIndex())
t = open(rc).read()
check("app turned off = both false lines", "[Applications][alpha]\nSeen=true\nShowPopups=false\nShowInHistory=false\n" in t, repr(t))
check("mode 600 kept", oct(os.stat(rc).st_mode & 0o777) == "0o600")
iw = item("notifications", "notify:alpha")
iw.control.setCurrentIndex(iw.control.findData("on"))
iw.control.activated.emit(iw.control.currentIndex())
check("app back on = file byte-identical", open(rc).read() == orig)
iw = item("notifications", "notify:beta")
check("off app shown off", iw.control.currentData() == "off")
iw.control.setCurrentIndex(iw.control.findData("quiet"))
iw.control.activated.emit(iw.control.currentIndex())
t = open(rc).read()
check("quiet = no pop-up, history kept", "ShowPopups=false" in t and "ShowInHistory" not in t and "ShowBadges=false" in t)

# ---------------------------------------------------------------- Notification Center options (run.py --set)
n = len(calls())
iw = item("notifications", "ac.focus_assist")
check("focus assist off shown", iw.control.isChecked() is False)
click(iw.control)
check("focus assist on", "actioncenter --set focus_assist on" in calls()[n:] and
      H("actioncenter")["focus_assist"]["on"] is True and iw.msg.text() == "Saved.", iw.msg.text())
iw = item("notifications", "ac.toast_ms")
iw.control.setValue(7000)
iw.control.editingFinished.emit()
check("toast time", H("actioncenter")["toast_ms"] == 7000)
click(item("notifications", "ac.toasts_over_fullscreen").control)
check("toasts over fullscreen", H("actioncenter")["toasts_over_fullscreen"] is True)
check("muted list shown in a list editor", [v for v, _on in item("notifications", "ac.muted").control.rows()] == [["x", "X app"]])

# ---------------------------------------------------------------- clipboard, events, explorer, apps
iw = item("clipboard", "position")
check("clipboard position shown", iw.control.currentData() == "tray")
choose(iw, "mouse")
check("clipboard position set", H("clipboard")["position"] == "mouse" and
      not os.path.exists(os.path.join(CFG, "nfua-clipboard.json")))
iw = item("clipboard", "clip.history_size")
iw.control.setValue(40)
iw.control.editingFinished.emit()
check("history size", H("clipboard")["history_size"] == 40)
n = len(calls())
click(item("clipboard", "clip.persistence").control)
check("persistence sent as on/off", "clipboard --set persistence off" in calls()[n:] and
      H("clipboard")["persistence"] is False)
ed = item("clipboard", "clip.excluded_apps").control
for name in ("keepassxc", "Bitwarden"):
    ed.entry.setText(name)
    ed.add_typed()
check("excluded apps added one by one in the list editor", H("clipboard")["excluded_apps"] == ["keepassxc", "Bitwarden"] and
      ed.msg.text() == "Saved." and [v for v, _on in ed.rows()] == ["keepassxc", "Bitwarden"], ed.msg.text())
iw = item("events", "badge_levels")
choose(iw, "critical,error,warning")
check("levels sent as a list", H("watcher")["badge_levels"] == ["critical", "error", "warning"] and
      H("watcher")["secret_files"] == ["~/.secret"])
click(item("events", "notify_critical").control)
check("watcher toggle", H("watcher")["notify_critical"] is False)
check("watcher's command and secrets are locked", not item("events", "Hook command").item.writable and
      not item("events", "Files whose contents are always blanked out").item.writable)
n = len(calls())
click(item("explorer", "classic").control)
check("copy window style", H("copydialog")["classic"] is True and "copydialog set classic true" in calls()[n:])
click(item("explorer", "ex.show_hidden").control)
check("explorer hidden items", H("explorer")["show_hidden"] is True)
iw = item("explorer", "ex.sort")
check("sort shown", iw.control.currentData() == "date,asc", str(iw.control.currentData()))
choose(iw, "size,desc")
check("sort set", H("explorer")["sort"] == [3, 1] and iw.msg.text() == "Saved.", iw.msg.text())
choose(item("explorer", "ex.view"), "details")
check("default view", H("explorer")["view"] == "details")
n = len(calls())
choose(item("app-options", "pv.transparency"), "light")
check("photo viewer uses KEY=VALUE", "photoviewer --set transparency=light" in calls()[n:] and
      H("photoviewer")["transparency"] == "light", str(calls()[n:]))
open(os.path.join(W, "hooks", "photoviewer.down"), "w").close()
iw = item("app-options", "pv.filmstrip")
click(iw.control)
check("refusal: the app's own line, switch goes back", iw.msg.text() == "photoviewer is not running" and
      iw.control.isChecked() is False and H("photoviewer")["filmstrip"] is False, iw.msg.text())
os.remove(os.path.join(W, "hooks", "photoviewer.down"))
iw = item("app-options", "snip.file_prefix")
type_in(iw, "no!")
check("bad text refused, old text back", iw.msg.text() == "file_prefix: bad value" and iw.control.text() == "Snip"
      and H("snip")["file_prefix"] == "Snip", iw.msg.text())
type_in(iw, "Shot")
check("snip prefix", H("snip")["file_prefix"] == "Shot")
iw = item("app-options", "snip.default_delay")
iw.control.setValue(3)
iw.control.editingFinished.emit()
check("snip delay", H("snip")["default_delay"] == 3)
click(item("app-options", "np.wrap").control)
check("notepad wrap", H("notepad")["wrap"] is False)
choose(item("app-options", "tm.defaultTab"), "details")
click(item("app-options", "tm.trayIcon").control)
check("task manager options", H("nfua-taskmgr")["defaultTab"] == "details" and H("nfua-taskmgr")["trayIcon"] is True)
n = len(calls())
iw = item("app-options", "paint.jpeg_quality")
iw.control.setValue(85)
iw.control.editingFinished.emit()
check("paint quality through --set", "paint --set jpeg_quality 85" in calls()[n:] and H("paint")["jpeg_quality"] == 85)
iw = item("app-options", "paint.new_size")
check("paint new size shown as WxH", iw.control.text() == "1600x900", iw.control.text())
type_in(iw, "1920 x 1080")
check("paint new size typed loosely", H("paint")["new_size"] == [1920, 1080] and iw.msg.text() == "Saved."
      and iw.control.text() == "1920x1080", iw.msg.text())
type_in(iw, "big")
check("paint refuses a bad size with its own line", iw.msg.text() == "new_size: WxH expected" and
      iw.control.text() == "1920x1080", iw.msg.text())
iw = item("app-options", "paint.opts.text.size")
iw.control.setValue(40)
iw.control.editingFinished.emit()
click(item("app-options", "paint.opts.text.bold").control)
choose(item("app-options", "paint.opts.rect.mode"), "both")
p_ = H("paint")
check("paint nested tool keys are sent dotted", p_["opts.text.size"] == 40 and p_["opts.text.bold"] is True and
      p_["opts.rect.mode"] == "both" and "paint --set opts.text.size 40" in calls())
check("paint working state is not on the page", win.widget_for("paint.tool") is None and
      win.widget_for("paint.recent") is None)
t = item("startupapps", "startup.items").control.text()
check("startup list comes from NFUA Startup, read-only", "On    One thing   (running)" in t and "Off   Two thing" in t
      and "nfua-startup --status --json" in calls() and not [c for c in calls() if c.startswith("nfua-startup") and "status" not in c], t)

# ---------------------------------------------------------------- Alt+Tab switcher (nfua-alttab --set)
at = os.path.join(CFG, "nfua/alttab/config.json")
iw = item("alttab", "alttab.live")
check("alt+tab value from --status", iw.control.isChecked() is True and iw.error is None, str(iw.error))
n = len(calls())
click(iw.control)
check("alt+tab: through --set, no --reload", "nfua-alttab --set live false" in calls()[n:] and
      not [c for c in calls() if c.startswith("nfua-alttab --reload")] and iw.msg.text() == "Saved.", iw.msg.text())
iw = item("alttab", "alttab.thumb_height")
iw.control.setValue(200)
iw.control.editingFinished.emit()
type_in(item("alttab", "alttab.font"), "Tahoma")
choose(item("alttab", "alttab.scale"), 2)
a_ = H("nfua-alttab")
check("alt+tab numbers, text, choice", (a_["live"], a_["thumb_height"], a_["font"], a_["scale"]) ==
      (False, 200, "Tahoma", 2), str(a_))
check("alt+tab: its file is never touched", not os.path.exists(at))
check("alt+tab state line", item("alttab", "alttab.status").control.text() == "Running, holds Alt+Tab",
      item("alttab", "alttab.status").control.text())
check("alt+tab deep links", win.open_page("ms-settings:multitasking-alttab") and win.current.id == "alttab")
click(item("multitasking", "Alt+Tab switcher settings").control)
check("link from Multitasking", win.current.id == "alttab")
# Snap Assist: nfua-alttab's key snap_assist, shown on Multitasking like in Windows 10
iw = item("multitasking", "alttab.snap_assist")
check("snap assist: the Windows 10 wording, on (from --status)", iw.item.label ==
      "When I snap a window, show what I can snap next to it" and iw.control.isChecked() is True and iw.error is None,
      "%s %s" % (iw.item.label, iw.error))
n = len(calls())
click(iw.control)
check("snap assist off: through nfua-alttab --set, nothing else", [c for c in calls()[n:] if "--status" not in c] ==
      ["nfua-alttab --set snap_assist false"] and H("nfua-alttab")["snap_assist"] is False and iw.msg.text() == "Saved.",
      "%s %s" % (calls()[n:], iw.msg.text()))
item("alttab", "alttab.live")
iw = item("multitasking", "alttab.snap_assist")
check("snap assist: off is read back after leaving the page", iw.control.isChecked() is False)
click(iw.control)
check("snap assist on again", H("nfua-alttab")["snap_assist"] is True and "nfua-alttab --set snap_assist true" in calls()[n:])
check("snap assist: the switcher's file is never touched", not os.path.exists(at))
hf = os.path.join(W, "hooks", "nfua-alttab.json")
keep = open(hf).read()
d_ = json.loads(keep)
del d_["settings"]["snap_assist"]
open(hf, "w").write(json.dumps(d_))
pump(int(sysmod.ALTTAB.CACHE * 1000) + 200)            # past the short --status cache
item("alttab", "alttab.live")
iw = item("multitasking", "alttab.snap_assist")
check("snap assist: a switcher without the key = shown as not available, with the reason",
      iw.error is not None and "snap_assist" in str(iw.error) and iw.control is None, str(iw.error))
open(hf, "w").write(keep)
pump(int(sysmod.ALTTAB.CACHE * 1000) + 200)
item("alttab", "alttab.live")
check("snap assist: back when the key is there", item("multitasking", "alttab.snap_assist").error is None)
check("snap assist is found by the search box", any(p.id == "multitasking" for p, _i, _t in reg.search("snap assist")))
check("Settings never edited a file of an app that has a front end", tree_state() == HOOKED_BEFORE)

click(item("search-index", "content.network").control)
d = J("nfua/search/config.json")
check("search key merged, list untouched", d == {"exclude_paths": ["/proc", "/sys"], "content": {"network": True}})
click(item("search-permissions", "results.history").control)
check("search history off", J("nfua/search/config.json")["results"] == {"history": False})

# ---------------------------------------------------------------- default apps (real xdg-mime, sandbox file)
iw = item("defaultapps", "default:text/plain")
ids = [iw.control.itemData(i) for i in range(iw.control.count())]
check("current default shown", iw.control.currentData() == "fakepad.desktop", str(iw.control.currentData()))
check("Paint is never offered", "nfua-paint.desktop" not in ids and "otherpad.desktop" in ids, str(ids))
iw.control.setCurrentIndex(iw.control.findData("otherpad.desktop"))
iw.control.activated.emit(iw.control.currentIndex())
t = open(os.path.join(CFG, "mimeapps.list")).read()
check("xdg-mime wrote both types", "text/plain=otherpad.desktop" in t and "text/markdown=otherpad.desktop" in t, t)
check("mimeapps backup", os.path.isfile(os.path.join(
    store.BACKUP_DIR(), os.path.join(CFG, "mimeapps.list").strip("/").replace("/", "__"))))

# ---------------------------------------------------------------- display: only `gsync on|off|status`
n = len(calls())
iw = item("advanced-display", "gsync")
check("gsync off shown", iw.control.isChecked() is False)
click(iw.control)
new = [c for c in calls()[n:] if c.startswith("gsync")]
check("gsync on through the command", "gsync on" in new and set(new) <= {"gsync status", "gsync on"}, str(new))
check("gsync now on", iw.control.isChecked() is True)
click(iw.control)
check("gsync off again", calls()[-2:] and "gsync off" in calls()[n:] and iw.control.isChecked() is False)
check("nothing ever sets use_compositing", not any("use_compositing" in c and " -s" in c for c in calls()))

# ---------------------------------------------------------------- update page: report-only command
adv = item("update", "update.advanced").control
adv.button.click()
pump(100)
from PyQt6.QtWidgets import QLabel as _QL  # noqa: E402
texts = [l.text() for l in adv.body.findChildren(_QL)]
check("Advanced options: apt's old switches read from the file (Off)", any(t.startswith("Off") for t in texts), str(texts))
iw = item("update", "update.patches")
n = len(calls())
click(iw.control)
for _ in range(40):
    pump(50)
    if iw.output is not None:
        break
check("check-patches ran without arguments", calls()[n:] == ["check-patches "], str(calls()[n:]))
check("report shown", iw.output is not None and "fake-patch" in iw.output.toPlainText())
shot(win, "update-report")
n = len(calls())
click(item("startupapps", "Turn login items on or off").control)
pump(300)
check("hand-over to NFUA Startup", "nfua-startup " in calls()[n:], str(calls()[n:]))

# ---------------------------------------------------------------- storage (fake drives, one hung share)
n = len(calls())
ticks = []
from PyQt6.QtCore import QTimer  # noqa: E402
tick = QTimer()
tick.timeout.connect(lambda: ticks.append(time.time()))
tick.start(50)
t0 = time.time()
check("deep link storage", win.open_page("storage") and win.current.id == "storage")
sw = win.widget_for("storage").control
check("page is up before the reading ends", time.time() - t0 < 1.0 and sw.data is None, "%.2f" % (time.time() - t0))
for _ in range(120):
    pump(50)
    if sw.data is not None:
        break
took = time.time() - t0
tick.stop()
gaps = [b - a for a, b in zip(ticks, ticks[1:])]
check("reading finished, bounded by the share timeout", sw.data is not None and 1.4 < took < 5, "%.2f" % took)
check("window never froze while a share hung", gaps and max(gaps) < 0.5, "max gap %.2f" % (max(gaps) if gaps else -1))
d = sw.data
check("no read error", d["error"] is None, str(d["error"]))
roles = [x["role"] for x in d["drives"]]
check("zram left out, 4 drives", len(d["drives"]) == 4 and all("zram" not in x["kname"] for x in d["drives"]))
check("system drive first, found by its / mount", d["drives"][0]["kname"] == "fakeA" and roles[0].startswith("Active system"))
check("clone found by label", any(x["kname"] == "fakeB" and "clone_sys" in x["role"] for x in d["drives"]))
check("Windows clone found by serial", any(x["kname"] == "fakeC" and x["role"] == "Windows clone" for x in d["drives"]))
check("unknown drive is a data drive", any(x["kname"] == "fakeD" and x["role"] == "Data drive" for x in d["drives"]))
sm = {x["kname"]: x["smart"] for x in d["drives"]}
check("nvme health", sm["fakeA"] == {"ok": True, "temp": 41, "hours": 19031, "wear": 3, "error": None}, str(sm["fakeA"]))
check("sata wear from attribute 177", sm["fakeB"]["wear"] == 10 and sm["fakeB"]["ok"])
check("failing drive flagged", sm["fakeC"]["ok"] is False and "FAILING" in storage.health_text(sm["fakeC"]))
check("sleeping drive = not available, with the reason", "STANDBY" in (sm["fakeD"].get("error") or ""), str(sm["fakeD"]))
smart_calls = [c for c in calls() if c.startswith("smartctl")]      # read once, when the page was first opened
check("smartctl only with read-only flags", len(smart_calls) == 4 and all(
    c.split()[1:6] == ["-j", "-n", "standby", "-i", "-H"] and c.split()[6] == "-A" and len(c.split()) == 8
    for c in smart_calls), str(smart_calls))
check("sudo only as sudo -n smartctl", all(c.split()[1:3] == ["-n", os.path.join(W, "bin", "smartctl")]
                                            for c in calls() if c.startswith("sudo")), str(calls()[n:]))
sh = {x["name"]: x for x in d["shares"]}
check("share name with a space", "Big Share" in sh and sh["Big Share"]["reachable"] is True
      and (sh["Big Share"]["total"], sh["Big Share"]["free"], sh["Big Share"]["used"]) == (4096000, 1024000, 3072000))
check("hung share = not reachable", sh["hung"]["mounted"] and sh["hung"]["reachable"] is False
      and "no answer" in sh["hung"]["note"], str(sh["hung"]))
check("unmounted share is not touched", sh["off"]["mounted"] is False and sh["off"]["automount"]
      and not any("off" in c for c in calls()[n:] if c.startswith("stat")))
bk = d["backups"]
check("backups come from the user's list, in its order", [b["name"] for b in bk] == ["Nightly snapshot", "Bootable clone", "Online archive"], str(bk))
check("no user set-up: no backup rows, neutral roles", storage.backups(d["drives"], setup={}) == []
      and storage.roles({}).get("by_serial") == {} and storage.roles({}).get("by_label") == {}, str(storage.roles({})))
check("unknown backup kind says so", "unknown kind" in storage.backups([], setup={"backups": [{"kind": "x"}]})[0]["detail"])
check("nightly snapshot date", bk[0]["when"] == "2026-11-13" and "2 daily" in bk[0]["detail"], str(bk[0]))
check("clone log date", "ALL DONE" in bk[1]["detail"] and bk[1]["when"][:2] == "20", str(bk[1]))
check("backup tool status", bk[2]["when"] == "2026-11-13 05:15 (ok)", str(bk[2]))
rows = {r.title.text(): r for r in sw.rows}
check("volume rows", {"sys", "EFI", "clone_sys", "WIN", "Dawn", "Big Share", "hung", "off"} <= set(rows), str(list(rows)))
check("MSR partition without a file system is left out", not any("reserved" in t for t in rows))
check("95 % full volume is red", rows["WIN"].full and not rows["sys"].full and rows["WIN"].usage.objectName() == "err")
check("usage text", rows["sys"].usage.text().startswith("200 GB used") and "1.26 TB free" in rows["sys"].usage.text(),
      rows["sys"].usage.text())
check("unmounted volume says so and is not clickable", rows["Dawn"].usage.text().startswith("Not mounted")
      and rows["Dawn"].path == "" and rows["hung"].path == "")
win.page_scroll.ensureWidgetVisible(rows["clone_sys"])
pump(100)
n2 = len(calls())
click(rows["clone_sys"])
pump(500)
check("click opens the volume in the Explorer", ("explorer %s/home/backupvol" % W) in calls()[n2:], str(calls()[n2:]))
shot(win, "page-storage")
win.page_scroll.verticalScrollBar().setValue(win.page_scroll.verticalScrollBar().maximum())
pump(100)
shot(win, "page-storage-bottom")
from PyQt6.QtWidgets import QAbstractButton, QComboBox as _QC, QSpinBox as _QS  # noqa: E402
check("no buttons or inputs on the storage page (read-only)",
      not sw.findChildren(QAbstractButton) and not sw.findChildren(_QC) and not sw.findChildren(_QS))
check("nothing written, mounted or unmounted", not any(
    c.split()[0] in ("mount", "umount", "udisksctl", "mkfs", "rm", "fstrim") for c in calls()))
before_reader = sw.reader
sw.read()
for _ in range(100):
    pump(50)
    if sw.reader is not before_reader and not sw.reader.isRunning():
        break
check("refresh while open reads again, SMART from cache", sw.reader is not before_reader
      and len([c for c in calls() if c.startswith("smartctl")]) == 4)

# ---------------------------------------------------------------- "home" as a page name (Control Panel Home)
win.open_page("clipboard")
check("--page home goes to the home screen", win.open_page("home") is True and win.current is None)
check("--page home when already home", win.open_page("home") is True and win.current is None)

# ---------------------------------------------------------------- search box
win.show_home()
for _ in range(100):                               # the window builds its search index once, in the background
    if getattr(win.reg, "_index", None) is not None:
        break
    pump(50)
import time as _t  # noqa: E402
n_calls = len(calls())
per_key = []
for i in range(1, len("notifications") + 1):          # what one keystroke costs once the index is there
    t0 = _t.perf_counter()
    win._search(win.home_search, "notifications"[:i])
    per_key.append((_t.perf_counter() - t0) * 1000)
check("search: under 16 ms per keystroke with the index built (worst %.1f ms)" % max(per_key), max(per_key) < 16,
      str([round(x, 1) for x in per_key]))
check("search: no program started and nothing read per keystroke", len(calls()) == n_calls, str(calls()[n_calls:]))
win._hide_results()
QTest.keyClicks(win.home_search, "white")
pump(300)                                          # one search, 120 ms after the last key
texts = [win.results.item(i).text() for i in range(win.results.count())]
check("search finds a setting", win.results.isVisible() and any("Task Manager" in t for t in texts), str(texts))
shot(win, "search")
QTest.keyClick(win.home_search, Qt.Key.Key_Return)
pump()
check("Enter opens the page of the hit", win.current is not None and win.current.id == "colours")
QTest.keyClicks(win.nav_search, "zzzzqq")
pump(300)
check("no results line", win.results.count() == 1 and win.results.item(0).text().startswith("No results"))
QTest.keyClick(win.nav_search, Qt.Key.Key_Escape)
check("Escape closes the list", not win.results.isVisible())
QTest.keyClicks(win.nav_search, "previews")
QTest.keyClick(win.nav_search, Qt.Key.Key_Return)     # Enter within the delay: searches now, then opens
pump()
check("search jumps to the taskbar item", win.current.id in ("taskbar", "explorer"))

# ---------------------------------------------------------------- outside change is picked up on refresh
win.open_page("taskbar")
r = subprocess.run(["nfua-taskbar", "--set", "tasks.previews", "false"], capture_output=True)
pump(1200)
win.refresh()
pump()
check("refresh shows the outside change", r.returncode == 0 and
      win.widget_for("tasks.previews").control.isChecked() is False)

# ---------------------------------------------------------------- window place remembered
win.resize(900, 640)
win.move(200, 120)
pump(150)
win.close()
pump(100)
g = json.load(open(store.OWN_CONFIG()))["geometry"]
check("geometry saved", g[2:] == [900, 640], str(g))
win2 = appmod.SettingsWindow(reg)
check("geometry restored", (win2.width(), win2.height()) == (900, 640))
win2.deleteLater()
pump()
# a window saved on a screen that is gone comes back on screen, at its size
cfg_ = json.load(open(store.OWN_CONFIG()))
cfg_["geometry"] = [9000, 5000, 900, 640]
json.dump(cfg_, open(store.OWN_CONFIG(), "w"))
win3 = appmod.SettingsWindow(reg)
win3.show_first()
QTest.qWaitForWindowExposed(win3)
pump(150)
area = qapp.primaryScreen().availableGeometry()
check("lost screen: window comes back fully on screen", area.contains(win3.frameGeometry()) and
      (win3.width(), win3.height()) == (900, 640), "%s in %s" % (win3.frameGeometry(), area))
win3.close()
pump(100)
g = json.load(open(store.OWN_CONFIG()))
check("stored form unchanged: list + maximized", isinstance(g["geometry"], list) and len(g["geometry"]) == 4 and
      g["maximized"] is False and g["geometry"][2:] == [900, 640] and g["geometry"][0] < 2000, str(g))
win3.deleteLater()
pump()

# ---------------------------------------------------------------- single instance through run.py
run = [sys.executable, os.path.join(ROOT, "run.py")]
sock = os.environ["NFUA_SETTINGS_SERVER"]
r = subprocess.run(run + ["--status"], capture_output=True, text=True, timeout=10)
st = json.loads(r.stdout or "{}")
check("--status when not running", r.returncode == 0 and st.get("running") is False and st.get("page") is None
      and not os.path.exists(sock), r.stdout + r.stderr)
# two starts at the same moment -> one window (three rounds)
for round_ in range(3):
    two = [subprocess.Popen(run + ["--page", p_], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
           for p_ in ("clipboard", "taskbar")]
    end = time.time() + 15
    while time.time() < end and sum(p_.poll() is None for p_ in two) != 1:
        time.sleep(0.1)
    time.sleep(0.6)
    alive = [p_ for p_ in two if p_.poll() is None]
    gone = [p_ for p_ in two if p_.poll() is not None]
    wins = subprocess.run(["xdotool", "search", "--name", "^Settings$"], capture_output=True, text=True).stdout.split()
    st = json.loads(subprocess.run(run + ["--status"], capture_output=True, text=True, timeout=10).stdout or "{}")
    check("two starts at once: one stays, the other handed over (round %d)" % round_,
          len(alive) == 1 and len(gone) == 1 and gone[0].returncode == 0 and len(wins) == 1 and
          st.get("running") is True and st.get("pid") == alive[0].pid and st.get("page") in ("clipboard", "taskbar"),
          "alive %d, codes %s, windows %s, status %s" % (len(alive), [p_.returncode for p_ in two], wins, st))
    subprocess.run(run + ["--quit"], timeout=10)
    for p_ in two:
        try:
            p_.wait(5)
        except subprocess.TimeoutExpired:
            p_.kill()
r = subprocess.run(run + ["--list-pages"], capture_output=True, text=True)
check("--list-pages", r.returncode == 0 and "notifications" in r.stdout)
first = subprocess.Popen(run + ["--page", "clipboard"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
for _ in range(100):
    if os.path.exists(sock):
        break
    time.sleep(0.1)
check("first instance listens", os.path.exists(sock))
time.sleep(0.5)
t0 = time.time()
r = subprocess.run(run + ["--page", "taskbar"], capture_output=True, text=True, timeout=10)
check("second start hands over and exits", r.returncode == 0 and time.time() - t0 < 2 and first.poll() is None,
      "%s %s" % (r.returncode, r.stderr))
r = subprocess.run(run + ["ms-settings:notifications"], capture_output=True, text=True, timeout=10)
check("ms-settings: link", r.returncode == 0)
st = json.loads(subprocess.run(run + ["--status"], capture_output=True, text=True, timeout=10).stdout or "{}")
check("--status of the running window", st.get("running") is True and st.get("pid") == first.pid and
      st.get("visible") is True and st.get("page") == "notifications" and st.get("settings") == {"icon_style": "line", "home_layout": "stacked", "show_details": True}, str(st))
r = subprocess.run(run + ["--set", "x", "1"], capture_output=True, text=True, timeout=10)
check("--set: nothing to set, refused with one line", r.returncode != 0 and len(r.stderr.strip().splitlines()) == 1,
      r.stderr)
import socket as socket_  # noqa: E402
raw = socket_.socket(socket_.AF_UNIX, socket_.SOCK_STREAM)
raw.settimeout(3)
raw.connect(sock)
raw.sendall(b"PAGE\tclipboard")          # the old client's form: no newline at the end... then one
raw.sendall(b"\n")
check("wire kept: PAGE<tab>name -> OK", raw.recv(16).decode().strip() == "OK")
raw.close()
r = subprocess.run(run + ["--page", "nope"], capture_output=True, text=True, timeout=10)
check("unknown page -> exit 2", r.returncode == 2 and "unknown page" in r.stderr, "%s %s" % (r.returncode, r.stderr))
n = subprocess.run(["xdotool", "search", "--name", "^Settings$"], capture_output=True, text=True).stdout.split()
check("exactly one Settings window", len(n) == 1, str(n))
subprocess.run(run + ["--quit"], timeout=10)
try:
    first.wait(5)
except subprocess.TimeoutExpired:
    first.kill()
check("--quit ends it", first.returncode == 0, str(first.returncode))
check("socket and lock cleaned up or reusable", subprocess.run(run + ["--status"], capture_output=True, text=True,
                                                             timeout=10).stdout.count('"running": false') == 1)

# ---------------------------------------------------------------- Apps: Uninstall a program link
check("no Uninstall a program link without the program",
      not [it for it in reg.pages["defaultapps"].build() if it.key == "programs-and-features"])
fixtures.tool(os.path.join(W, "bin"), "nfua-programs")
win.open_page("home")
n = len(calls())
click(item("defaultapps", "programs-and-features").control)
pump(300)
check("Uninstall a program only starts nfua-programs", [c.strip() for c in calls()[n:]] == ["nfua-programs"], str(calls()[n:]))
os.remove(os.path.join(W, "bin", "nfua-programs"))

# ---------------------------------------------------------------- installer (sandbox HOME only)
inst = [sys.executable, os.path.join(ROOT, "install.py")]
home_ = os.environ["HOME"]
import appicon  # noqa: E402
NAMES = {"nfua-settings": appicon.NAME, "nfua-settings-system": appicon.SYSTEM, "nfua-settings-mouse": appicon.MOUSE}
png = lambda name, size: home_ + "/.local/share/icons/hicolor/%dx%d/apps/%s.png" % (size, size, name)      # noqa: E731
paths = [home_ + "/.local/bin/nfua-settings", home_ + "/.local/share/applications/nfua-settings.desktop",
         png("nfua-settings", 256),
         home_ + "/.local/share/applications/nfua-settings-system.desktop", png("nfua-settings-system", 256),
         home_ + "/.local/share/applications/nfua-settings-mouse.desktop", png("nfua-settings-mouse", 256)]
SIZES_OF = {t_: [s_ for s_ in appicon.LAUNCHER_SIZES if s_ in appicon.files(n_)] for t_, n_ in NAMES.items()}   # what each set carries
paths += [png(t_, s_) for t_ in NAMES for s_ in SIZES_OF[t_] if s_ != 256]
CP_SIZES = [s_ for s_ in appicon.LAUNCHER_SIZES if os.path.isfile(os.path.join(ROOT, "assets", "cpicons", "control-%d.png" % s_))]
paths += [home_ + "/.local/share/applications/nfua-settings-control.desktop"] + [png("nfua-settings-control", s_) for s_ in CP_SIZES]
import cpitems  # noqa: E402
ITEM_ICONS = [png(n_, s_) for n_, files_ in sorted(cpitems.theme_icons().items()) for s_ in appicon.LAUNCHER_SIZES
              if s_ in files_]                  # P2 (Wave B2 M-46): each Control Panel item's own picture by name
paths += ITEM_ICONS
old_launcher = "#!/bin/sh\necho old\n"
os.makedirs(os.path.dirname(paths[0]), exist_ok=True)
open(paths[0], "w").write(old_launcher)
r = subprocess.run(inst, capture_output=True, text=True, timeout=60)
check("install writes the launcher, three entries and every icon in nine sizes", r.returncode == 0 and all(os.path.isfile(p_) for p_ in paths) and
      "run.py" in open(paths[0]).read() and os.access(paths[0], os.X_OK) and
      "Exec=%s %%u" % paths[0] in open(paths[1]).read() and
      "Exec=%s --system" % paths[0] in open(paths[3]).read() and "Exec=%s --mouse" % paths[0] in open(paths[5]).read(),
      r.stdout + r.stderr)
r = subprocess.run(inst + ["--status"], capture_output=True, text=True, timeout=30)
EXTRA = 1     # the Win+P sign-in entry (no old names since wave 2c)
check("install --status", r.stdout.count("installed") == len(paths) + EXTRA and
      len(paths) == 7 + sum(len(v) - 1 for v in SIZES_OF.values()) + 1 + len(CP_SIZES) + len(ITEM_ICONS)
      and len(ITEM_ICONS) >= 20 * 8, r.stdout)
cpd = open(home_ + "/.local/share/applications/nfua-settings-control.desktop").read()
check("Control Panel launcher: its name, --control, its window class, its own icon in every carried size",
      "Name=Control Panel" in cpd and "--control" in cpd and "StartupWMClass=nfua-settings-control" in cpd
      and "Icon=nfua-settings-control" in cpd and all(open(png("nfua-settings-control", s_), "rb").read() ==
      open(os.path.join(ROOT, "assets", "cpicons", "control-%d.png" % s_), "rb").read() for s_ in CP_SIZES), cpd)
check("every launcher icon is the user's picture in every size it carries, byte for byte (icons/app: app-settings, "
      "cp-system-03-carbon, cp-mouse)",
      all(open(png(t_, s_), "rb").read() == open(appicon.files(n_)[s_], "rb").read()
          for t_, n_ in NAMES.items() for s_ in SIZES_OF[t_]))
check("the System launcher is the user's pick cp-system-03-carbon, no 22 px made up", appicon.SYSTEM == "cp-system-03-carbon"
      and 22 not in SIZES_OF["nfua-settings-system"] and not os.path.exists(png("nfua-settings-system", 22)))
r = subprocess.run(inst + ["--undo"], capture_output=True, text=True, timeout=30)
check("undo puts back what was there before", r.returncode == 0 and open(paths[0]).read() == old_launcher and
      not any(os.path.exists(p_) for p_ in paths[1:]), r.stdout + r.stderr)

# ---------------------------------------------------------------- nothing escaped the sandbox
check("no forbidden command was ever run", not any(
    w_ in c for c in calls() for w_ in ("xdotool key", "terminate-", "apt ", "autoremove", "do-release-upgrade")))
print("gui: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
# end as the app itself ends (no interpreter teardown with Qt alive: it could crash after ALL OK)
from nfua_common.qt import leave as _leave  # noqa: E402
_leave.leave(1 if fails else 0, threads=__import__("app").page_workers())
