#!/usr/bin/python3
"""Runs INSIDE a hidden session (tests/test_hidden.sh): qt.accesskeys with REAL key presses
(nfua_common.testing.keys: XTest on the harness's own display only), under xfwm4, with a style sheet set."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702 (0.1.23: never by hand)
import os
import subprocess
import sys
import time

from nfua_common import theme
from nfua_common.testing import keys
from nfua_common.testing.check import Checks

t = Checks("hidden accesskeys")
DISPLAY = os.environ["DISPLAY"]
if DISPLAY in (":0", ":0.0") or not os.environ.get("W"):
    sys.exit("refusing: not inside a hidden session (DISPLAY=%s)" % DISPLAY)

from PyQt6.QtCore import QEvent, QEventLoop, QPoint, Qt, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (QApplication, QCheckBox, QLabel, QLineEdit, QMainWindow, QMenu, QPushButton,
                             QTabWidget, QVBoxLayout, QWidget)

from nfua_common import x11
from nfua_common.qt import accesskeys, widgets


def spin(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(30)
    return bool(cond())


def key(how, name):
    """Real keys on the private display: key("keydown", "alt"), key("key", "f")."""
    {"keydown": keys.hold, "keyup": keys.release, "key": keys.press}[how](name)
    spin(60)


class Body(QWidget):
    def contextMenuEvent(self, ev):
        self.menu = QMenu(self)
        self.menu.addAction("&Properties")
        self.menu.popup(ev.globalPos())


app = QApplication(["hidden-accesskeys"])
watcher = accesskeys.install(app)
app.setStyleSheet(theme.style_sheet(font="Arial") +
                  "QMenuBar { background:#202020; color:#ffffff; } QMenuBar::item { padding:2px 7px; }"
                  "QMenuBar::item:selected { background:#414141; } QWidget { background:#202020; color:#ffffff; }")
t.ok(isinstance(app.style(), accesskeys.Style) or app.style().inherits("QStyleSheetStyle"),
     "install() + a style sheet: the application style is in place")

win = QMainWindow()
win.setWindowTitle("Access keys")
file_menu = win.menuBar().addMenu("&File")
opened = []
file_menu.addAction("&Open...").triggered.connect(lambda: opened.append("open"))
file_menu.addAction("E&xit")
win.menuBar().addMenu("&Edit").addAction("&Undo")
body = Body()
lay = QVBoxLayout(body)
tabs = QTabWidget()
tabs.addTab(QWidget(), "&General")
tabs.addTab(QWidget(), "&Driver")
button = QPushButton("&Apply")
clicks = []
button.clicked.connect(lambda: clicks.append(1))
check = QCheckBox("&Check me")
label, edit = QLabel("&Name:"), QLineEdit()
label.setBuddy(edit)
for w in (tabs, button, check, label, edit):
    lay.addWidget(w)
win.setCentralWidget(body)
win.resize(420, 300)
win.show()
spin(400)
widgets.raise_window(win)
t.ok(until(lambda: x11.active_window() == int(win.winId())), "(the test window has the focus)")
button.setFocus()
spin(100)

PARTS = (("menu bar", win.menuBar()), ("push button", button), ("tab bar", tabs.tabBar()),
         ("check box", check), ("label with a buddy", label))


def grabs():
    spin(80)
    return {name: w.grab().toImage() for name, w in PARTS}


def fresh(name):
    spin(80)
    return dict(PARTS)[name].grab().toImage()


# ------------------------------------------------------------------ nothing held
plain = grabs()
t.ok(not accesskeys.shown(), "at start the underlines are not shown")

# ------------------------------------------------------------------ Alt held (real key)
key("keydown", "alt")
t.ok(until(accesskeys.shown), "Alt pressed: underlines shown")
lined = grabs()
for name, _w in PARTS:
    t.ok(lined[name] != plain[name], "Alt held: the %s draws its underline" % name)
key("keyup", "alt")
spin(200)
if win.menuBar().activeAction() is not None:              # Qt's menu bar goes into keyboard mode
    t.ok(accesskeys.shown(), "Alt tapped: menu bar in keyboard mode, underlines stay")
    key("key", "Escape")
t.ok(until(lambda: not accesskeys.shown()), "Alt released and the menu bar left: underlines gone")
t.ok(fresh("menu bar") == plain["menu bar"] and fresh("push button") == plain["push button"],
     "...and the widgets look as before")

# ------------------------------------------------------------------ menu opened by keyboard
key("keydown", "alt")
key("key", "f")
t.ok(until(lambda: app.activePopupWidget() is file_menu), "Alt+F opens the File menu while the underlines are hidden",
     repr(app.activePopupWidget()))
key("keyup", "alt")
spin(200)
t.ok(accesskeys.shown(), "menu opened by keyboard: underlines stay after Alt is released")
keyboard_menu = file_menu.grab().toImage()
key("key", "o")
t.ok(until(lambda: opened == ["open"]), "the access key inside the menu works", opened)
spin(200)
if win.menuBar().activeAction() is not None:
    key("key", "Escape")
t.ok(until(lambda: not accesskeys.shown() and app.activePopupWidget() is None), "menu closed: underlines gone")

# ------------------------------------------------------------------ menu opened by mouse
bar = win.menuBar()
QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.actionGeometry(bar.actions()[0]).center())
t.ok(until(lambda: app.activePopupWidget() is file_menu), "(a click opens the File menu)")
spin(150)
t.ok(not accesskeys.shown(), "menu opened by mouse: no underlines")
mouse_menu = file_menu.grab().toImage()
t.ok(mouse_menu != keyboard_menu, "the menu rows differ: underlined by keyboard, plain by mouse")
key("keydown", "alt")
t.ok(until(accesskeys.shown), "Alt pressed while the mouse-opened menu is up: underlines appear")
key("keyup", "alt")
file_menu.close()
bar.setActiveAction(None)
t.ok(until(lambda: not accesskeys.shown()), "...and go when the menu closes")

# ------------------------------------------------------------------ a click ends them
key("keydown", "alt")
t.ok(until(accesskeys.shown), "(Alt held again)")
QTest.mouseClick(edit, Qt.MouseButton.LeftButton)
spin(100)
t.ok(not accesskeys.shown(), "a mouse click ends the underlines")
key("keyup", "alt")
spin(200)
if bar.activeAction() is not None:
    key("key", "Escape")
spin(100)

# ------------------------------------------------------------------ access keys work while hidden
button.setFocus()
n = len(clicks)
key("key", "alt+a")
t.ok(until(lambda: len(clicks) == n + 1), "Alt+A presses the Apply button (access keys always work)", len(clicks))
spin(200)
if bar.activeAction() is not None:
    key("key", "Escape")
t.ok(until(lambda: not accesskeys.shown()), "...and no underline is left behind")

# ------------------------------------------------------------------ context menu by keyboard
button.setFocus()
key("key", "Menu")
t.ok(until(lambda: isinstance(app.activePopupWidget(), QMenu) and app.activePopupWidget() is not file_menu),
     "(the Menu key opens the context menu)", repr(app.activePopupWidget()))
spin(150)
t.ok(accesskeys.shown(), "context menu opened with the Menu key: underlines shown")
key("key", "Escape")
t.ok(until(lambda: not accesskeys.shown() and app.activePopupWidget() is None), "context menu closed: underlines gone")
QTest.mouseClick(body, Qt.MouseButton.RightButton, pos=QPoint(5, body.height() - 5))
app.sendEvent(body, __import__("PyQt6.QtGui").QtGui.QContextMenuEvent(
    __import__("PyQt6.QtGui").QtGui.QContextMenuEvent.Reason.Mouse, QPoint(5, 5), body.mapToGlobal(QPoint(5, 5))))
spin(150)
t.ok(app.activePopupWidget() is not None and not accesskeys.shown(), "context menu opened with the mouse: no underlines")
app.activePopupWidget().close()
spin(100)

# ------------------------------------------------------------------ another window
accesskeys.set_shown(True)
app.sendEvent(app, QEvent(QEvent.Type.ApplicationDeactivate))
t.ok(not accesskeys.shown(), "the application loses the focus: underlines gone")

# ------------------------------------------------------------------ a stuck Alt heals itself
watcher.alt_down = True                    # as if a task switcher's grab swallowed the release
accesskeys.set_shown(True)
key("key", "Right")
t.ok(until(lambda: not accesskeys.shown() and not watcher.alt_down),
     "an Alt release that went elsewhere is noticed at the next key")

win.close()
from nfua_common import testing  # noqa: E402
testing.qt_exit(t)
