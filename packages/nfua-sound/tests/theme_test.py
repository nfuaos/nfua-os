"""Dark / light mode (contract the shell notes theme-mode.md, key "apps") on a private hidden
screen with the pactl stand-in.

  theme_test.py light   light pinned by the shell (NFUA_SHELL_THEME=light): colours, contrast,
                        screenshots shots/sound-*-light.png
  theme_test.py file    a PRIVATE theme file changed while the dialog and a Properties dialog are
                        open: both change at once; then the app's own three-state switch
                        (theme = dark / light / follow) pins and releases the look.
Never writes the real shell theme.json."""

import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
PASS = sys.argv[1] if len(sys.argv) > 1 else "light"

W0 = os.environ["W"]
FAKE = os.path.join(W0, "fake-theme-" + PASS)
BIN = subprocess.run([sys.executable, os.path.join(HERE, "tests", "fakepactl.py"), "install", FAKE],
                     stdout=subprocess.PIPE, check=True).stdout.decode().strip()
os.environ["W"] = FAKE
os.environ["NFUA_SOUND_SANDBOX"] = FAKE
os.environ["PATH"] = BIN + ":" + os.environ["PATH"]
os.environ["PULSE_SERVER"] = "unix:/nonexistent/nfua-sound-test"
os.environ["NFUA_SOUND_SERVER"] = os.path.join(W0, "sound-theme.sock")
THEME = os.path.join(W0, "theme.json")
REALS = [os.path.join(os.environ.get("REAL_HOME", "/nonexistent"), ".config", d, "theme.json")
         for d in ("nfua/shell", "win10shell")]     # the shell's theme file, new folder and old one
if PASS == "file":
    with open(THEME, "w") as f:
        json.dump({"apps": "dark", "shell": "dark"}, f)
    os.environ["NFUA_SHELL_THEME"] = ""
    os.environ["NFUA_SHELL_THEME_FILE"] = THEME
else:
    os.environ["NFUA_SHELL_THEME"] = "light"

from nfua_common import scale, theme   # noqa: E402
scale.qt_scaling_off("nfua-sound")

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtGui import QColor   # noqa: E402
from PyQt6.QtWidgets import QApplication   # noqa: E402

from nfua_common.qt import widgets   # noqa: E402
from nfua_common.testing import hidden   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import app   # noqa: E402
import look   # noqa: E402

t = Checks("theme-" + PASS)
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)
def real_files():
    return [os.path.exists(r) and open(r, "rb").read() for r in REALS]


real_before = real_files()


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return cond()


def shot(name, w):
    widgets.wait_painted(w, 3.0)
    spin(350)
    p = os.path.join(SHOTS, name)
    hidden.shot(p, int(w.winId()))
    return p


def pixel(path, x, y):
    from PyQt6.QtGui import QImage
    return QImage(path).pixelColor(x, y).name()


def colours(path):
    from PyQt6.QtGui import QImage
    img = QImage(path)
    seen = set()
    for y in range(0, img.height(), 7):
        for x in range(0, img.width(), 7):
            seen.add(img.pixel(x, y))
    return len(seen)


qa, dlg = app.build(2.0)
dlg.show()
dlg.start()
until(lambda: dlg.snap is not None and dlg.paint_watch.painted)
ONB = "alsa_output.pci-0000_2d_00.4.analog-stereo"

if PASS == "light":
    t.eq(look.MODE["now"], "light", "the shell says light: the dialog is light")
    t.eq(dlg.status().get("theme"), "light", "--status theme: light")
    for a, b, what in (("list_text", "list_bg", "list text on the list"), ("list_dim", "list_bg", "second lines on the list"),
                       ("text", "dialog", "dialog text"), ("note", "page", "notes on the page"),
                       ("list_text", "row_sel", "selected row text")):
        t.ok(theme.contrast(look.C[a], look.C[b]) >= 4.5, "contrast %s >= 4.5" % what,
             "%.2f" % theme.contrast(look.C[a], look.C[b]))
    p = shot("sound-playback-light.png", dlg)
    lst = dlg.lists["playback"]
    pt = lst.viewport().mapTo(dlg, lst.viewport().rect().bottomLeft())
    t.eq(pixel(p, pt.x() + 20, pt.y() - 20), look.C["list_bg"], "the device list is white")
    t.ok(colours(p) > 8, "the picture is not one flat colour")
    pd = dlg.open_props(ONB)
    until(pd.isVisible)
    shot("sound-props-general-light.png", pd)
    pd.tabs.setCurrentIndex(1)
    shot("sound-props-levels-light.png", pd)
    pd.close()
    dlg.show_tab("sounds")
    shot("sound-sounds-light.png", dlg)
    dlg.show_tab("communications")
    shot("sound-comms-light.png", dlg)
else:
    t.eq(look.MODE["now"], "dark", "file says dark: dark")
    pd = dlg.open_props(ONB)
    until(pd.isVisible)
    p = shot("sound-playback-dark-before.png", dlg)
    lst = dlg.lists["playback"]
    lst.setCurrentRow(1)
    with open(THEME, "w") as f:
        json.dump({"apps": "light", "shell": "dark"}, f)
    t.ok(until(lambda: look.MODE["now"] == "light"), "the file changed to light: the open dialog turns light at once")
    t.eq(qa.styleSheet().count(look.OVERRIDES["light"]["list_bg"]) > 0, True, "... its style sheet has the light list colour")
    t.ok(pd.isVisible() and ONB in dlg.props, "... the Properties dialog is still open")
    t.eq(lst.currentRow(), 1, "... the selection is kept")
    p = shot("sound-playback-light-live.png", dlg)
    pt = lst.viewport().mapTo(dlg, lst.viewport().rect().bottomLeft())
    t.eq(pixel(p, pt.x() + 20, pt.y() - 20), look.C["list_bg"], "... and is painted light")
    # the app's own three-state switch
    dlg.apply_setting("theme", "dark")
    t.eq(look.MODE["now"], "dark", "own switch Dark: dark although the shell says light")
    t.eq(json.load(open(app.cfg_path())).get("theme"), "dark", "... saved in the app's settings")
    t.eq(dlg.status().get("theme_setting"), "dark", "--status theme_setting: dark")
    with open(THEME, "w") as f:
        json.dump({"apps": "dark", "shell": "dark"}, f)
    spin(400)
    with open(THEME, "w") as f:
        json.dump({"apps": "light", "shell": "dark"}, f)
    spin(400)
    t.eq(look.MODE["now"], "dark", "pinned dark stays dark through file changes")
    dlg.apply_setting("theme", "follow")
    t.eq(look.MODE["now"], "light", "Follow the shell again: light")
    dlg.apply_setting("theme", "light")
    t.eq(look.MODE["now"], "light", "own switch Light: light")
    lst = dlg.lists["playback"]
    dlg.context_menu("playback", lst.visualItemRect(lst.item(0)).center())
    tm = [a for a in dlg.menu.actions() if a.text().replace("&", "") == "Theme"]
    t.ok(tm and [a.text().replace("&", "") for a in tm[0].menu().actions()] == ["Follow the shell", "Dark", "Light"],
         "right-click Theme menu: Follow the shell / Dark / Light")
    dlg.menu.close()

t.ok(real_files() == real_before, "the real theme.json was not touched")
dlg.close()
rc = t.finish()
from nfua_common.qt import leave   # noqa: E402
leave.leave(rc)
