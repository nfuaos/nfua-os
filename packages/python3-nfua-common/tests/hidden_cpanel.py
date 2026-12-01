#!/usr/bin/python3
"""Runs INSIDE a hidden session (tests/test_hidden.sh): nfua_common.qt.cpanel.NavBar (0.2.3) under
xfwm4 with real clicks and keys. Nothing is started: the bar's launch is a recorder, the commands
are stand-in files in the work folder."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702
import os
import sys
import time

from nfua_common import cpanel, theme, x11
from nfua_common.testing import keys, mouse
from nfua_common.testing.check import Checks

t = Checks("hidden cpanel")
if os.environ["DISPLAY"] in (":0", ":0.0") or not os.environ.get("W"):
    sys.exit("refusing: not inside a hidden session")

# stand-in commands (never run: the bar's launch only records)
BIN = os.path.join(os.environ["W"], "cp-bin")
os.makedirs(BIN, exist_ok=True)
for n in ("nfua-settings", "nfua-fontmgr", "plainprog"):
    with open(os.path.join(BIN, n), "w") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(os.path.join(BIN, n), 0o755)
os.environ["PATH"] = BIN + os.pathsep + os.environ.get("PATH", "")
os.environ["NFUA_APPS_DIR"] = os.path.join(os.environ["W"], "no-apps")      # no table: new names only

from PyQt6.QtCore import QEventLoop, QPoint, QTimer
from PyQt6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

from nfua_common.qt import cpanel as qcp


def spin(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=4.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(30)
    return bool(cond())


def click(widget, pos=None):
    p = widget.rect().center() if pos is None else pos
    g = widget.mapToGlobal(p)
    r = widget.devicePixelRatioF() or 1.0
    mouse.click(int(g.x() * r), int(g.y() * r))
    spin(150)


def click_action(menu, text):
    act = next(a for a in menu.actions() if a.text() == text)
    click(menu, menu.actionGeometry(act).center())


app = QApplication(["hidden-cpanel"])
started, seen, searches, refreshes = [], [], [], []
allow = {"on": True}


def on_nav(place, keys_):
    seen.append((place, keys_))
    return allow["on"]


win = QWidget()
win.setWindowTitle("CP bar")
lay = QVBoxLayout(win)
bar = qcp.NavBar("programs", on_navigate=on_nav, on_search=searches.append, on_refresh=lambda: refreshes.append(1),
                 launch=started.append, extra_children=lambda place, k: [("Installed Updates", "updates")] if not k else [])
lay.addWidget(bar)
lay.addWidget(QLabel("content"))
win.resize(1000, 200)
win.show()
spin(400)
wid = int(win.winId())
x11.activate(wid)
t.ok(until(lambda: x11.active_window() == wid), "(the window is active)")
keys.target(wid)

# ---------------------------------------------------------------- the crumbs
t.eq(bar.crumb_texts(), ["Control Panel", "Programs", "Installed Programs"], "crumbs: Control Panel > Programs > Installed Programs")
t.eq((bar.btn["back"].isEnabled(), bar.btn["forward"].isEnabled(), bar.btn["up"].isEnabled()), (False, False, True),
     "Back / Forward off, Up on at the start")
chevrons = [w for w in bar._crumb_widgets if w.objectName() == "nfuaCpChevron"]
t.eq(len(chevrons), 3, "a ▸ after every crumb that has places under it (the page has the app's own level)")

click(chevrons[1])
menu = bar._menu
t.ok(until(lambda: menu.isVisible()), "▸ after Programs opens its drop-down")
titles = [a.text() for a in menu.actions()]
t.eq(titles, [p.title for p in cpanel.pages("programs")], "...listing the pages of Programs", titles)
bold = [a.text() for a in menu.actions() if a.font().bold()]
t.eq(bold, ["Installed Programs"], "...the page shown now in bold")
click_action(menu, "Default Programs")
t.ok(until(lambda: started), "choosing another page opens it with its own program")
t.eq(started[-1], [os.path.join(BIN, "nfua-settings"), "--page", "defaultapps"], "...the Settings page through apps.run_args")
t.eq(bar.crumb_texts()[-1], "Installed Programs", "...and this window stays where it was")

chevrons = [w for w in bar._crumb_widgets if w.objectName() == "nfuaCpChevron"]
click(chevrons[2])
menu = bar._menu
t.ok(until(lambda: menu.isVisible()) and [a.text() for a in menu.actions()] == ["Installed Updates"],
     "▸ after the page lists the app's own levels (extra_children)")
click_action(menu, "Installed Updates")
t.ok(until(lambda: bar.crumb_texts()[-1:] == ["Installed Updates"]), "the app's own level: on_navigate, then a 4th crumb", bar.crumb_texts())
t.eq(seen[-1], ("programs", ("updates",)), "on_navigate(place, keys)")
t.eq(bar.btn["back"].isEnabled(), True, "Back is on now")

# ---------------------------------------------------------------- keys
keys.press("alt+Left"); spin(150)
t.eq((bar.crumb_texts()[-1], seen[-1]), ("Installed Programs", ("programs", ())), "Alt+Left: back")
keys.press("alt+Right"); spin(150)
t.eq(bar.crumb_texts()[-1], "Installed Updates", "Alt+Right: forward")
keys.press("alt+Up"); spin(150)
t.eq(bar.crumb_texts()[-1], "Installed Programs", "Alt+Up: the app's own level up")
n = len(started)
keys.press("alt+Up"); spin(150)
t.eq(started[n:], [[os.path.join(BIN, "nfua-settings"), "--control", "programs"]], "Alt+Up from the page: opens the category in the Control Panel window")

allow["on"] = False
before = bar.history.index
keys.press("alt+Left"); spin(150)
t.eq((bar.history.index, bar.crumb_texts()[-1]), (before, "Installed Programs"), "on_navigate returning False: nothing moves")
allow["on"] = True

click(bar.btn["recent"])
menu = bar._menu
t.ok(until(lambda: menu.isVisible()), "the ▾ next to Forward opens the recent list")
t.eq([a.text() for a in menu.actions()], ["Installed Programs", "Installed Updates"], "...newest first, each once")
t.eq([a.text() for a in menu.actions() if a.isChecked()], ["Installed Programs"], "...the current one ticked")
click_action(menu, "Installed Updates")
t.eq(bar.crumb_texts()[-1], "Installed Updates", "choosing an entry goes there")

# ---------------------------------------------------------------- typing
keys.press("alt+d"); spin(150)
t.ok(bar.edit.isVisible() and bar.edit.hasFocus() and not bar.crumbs.isVisible(), "Alt+D: the address becomes a field, focused")
t.eq(bar.edit.selectedText(), "Control Panel\\Programs\\Installed Programs\\Installed Updates", "...holding the path, selected")
n = len(started)
keys.type_text("Fonts"); keys.press("Return"); spin(200)
t.eq(started[n:], [[os.path.join(BIN, "nfua-fontmgr")]], "typing a page name + Enter opens it")
t.ok(not bar.edit.isVisible() and bar.crumbs.isVisible(), "...and the crumbs come back")
keys.press("ctrl+l"); spin(100)
n = len(started)
keys.type_text("control panel > hardware and sound"); keys.press("Return"); spin(200)
t.eq(started[n:], [[os.path.join(BIN, "nfua-settings"), "--control", "hardware"]], "Ctrl+L, a typed path: the category opens")
keys.press("alt+d"); spin(100)
keys.type_text("frobnicate"); keys.press("Return"); spin(150)
t.ok(bar.edit.isVisible() and bar.address.property("error") == "true", "an unknown name: the field stays, marked")
keys.press("Escape"); spin(100)
t.ok(not bar.edit.isVisible(), "Esc leaves the field")
keys.press("alt+d"); spin(100)
n = len(started)
keys.type_text("plainprog --x"); keys.press("Return"); spin(150)
t.eq(started[n:], [[os.path.join(BIN, "plainprog"), "--x"]], "a typed command runs (its first word on PATH)")
keys.press("F4"); spin(250)
pop = bar.completer.popup()
t.ok(bar.edit.isVisible() and pop.isVisible(), "F4: the field with the list of places")
t.ok(pop.model().rowCount() >= len(cpanel.pages()), "...every place listed", pop.model().rowCount())
keys.press("Escape"); spin(100); keys.press("Escape"); spin(100)
t.ok(not bar.edit.isVisible() and not pop.isVisible(), "Esc closes the list and the field")
click(bar.crumbs, QPoint(bar.crumbs.width() - 20, bar.crumbs.height() // 2))
t.ok(bar.edit.isVisible(), "a click on the empty part of the address starts typing")
keys.press("Escape"); spin(100)
click(bar.btn["list"]); spin(150)
t.ok(bar.completer.popup().isVisible(), "the ▾ at the right end of the address lists the places")
keys.press("Escape"); spin(100); keys.press("Escape"); spin(100)

# ---------------------------------------------------------------- search, refresh
keys.press("ctrl+f"); spin(100)
t.ok(bar.search.hasFocus(), "Ctrl+F: the search box")
keys.type_text("abc"); spin(100)
t.eq(searches[-1], "abc", "on_search gets the text as it is typed")
keys.press("Escape"); spin(100)
t.eq((bar.search.text(), searches[-1]), ("", ""), "Esc clears the search")
win.setFocus(); spin(50)
keys.press("F3"); spin(100)
t.ok(bar.search.hasFocus(), "F3: the search box too")
keys.press("F5"); spin(100)
click(bar.btn["refresh"])
t.eq(len(refreshes), 2, "F5 and the Refresh button call on_refresh")

# ---------------------------------------------------------------- look
for mode, table in (("light", theme.LIGHT), ("dark", theme.DARK)):
    bar.restyle(mode)
    spin(100)
    img = bar.grab().toImage()
    t.eq(img.pixelColor(2, 2).name(), table["pane"], "restyle(%s): the bar is painted in the theme's pane colour" % mode)
    t.ok(table["field"] in bar.styleSheet() and table["border"] in bar.styleSheet(), "...the address and the search use its field colours")

# ---------------------------------------------------------------- close_on_leave
other = QWidget()
ob = qcp.NavBar("fonts", launch=started.append, close_on_leave=True, search=False)
QVBoxLayout(other).addWidget(ob)
other.show(); spin(300)
t.eq((ob.search.isVisible(), ob.btn["refresh"].isVisible()), (False, False), "search=False and no on_refresh: no search box, no Refresh")
ob.navigate("home")
t.ok(until(lambda: not other.isVisible()), "close_on_leave: the window closes when another place opened")
t.raises(KeyError, lambda: qcp.NavBar("nope"), "an unknown page: KeyError at once")

win.close()
keys.close()
from nfua_common import testing  # noqa: E402
testing.qt_exit(t)
