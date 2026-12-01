#!/usr/bin/python3
"""Wave B2 polish, in process on a private hidden 1366x768 screen at 100 % (nfua_hidden --screen
1366x768 --scale 1): the window and its dialogs fit (X5); the middle pages' drawn icons follow a live
Dark <-> Light switch (X4); names with "&" stay text in the Actions pane and in a hosted app's toolbar
buttons (X3); Settings' page list is asked on a worker thread (a slow nfua-settings never blocks the
window). Stand-in apps only (tests/make_apps.py); inside nfua_hidden only (tests/all.sh)."""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.environ["NFUA_COMMON"])
from nfua_common import testing  # noqa: E402
testing.require_harness()
import subprocess  # noqa: E402

home = os.environ["HOME"]
fake = os.path.join(home, "fake")
subprocess.run([sys.executable, os.path.join(HERE, "make_apps.py"), fake, "--installed", "fsmgmt", "--samba"], check=True)
slow_settings = os.path.join(fake, "bin", "nfua-settings")      # answers --list-pages after 3 s
with open(slow_settings, "w") as f:
    f.write("#!/bin/sh\n[ \"$1\" = --list-pages ] || exit 1\nsleep 3\necho '[{\"name\": \"accounts\"}]'\n")
os.chmod(slow_settings, 0o755)
os.environ.update(NFUA_COMPMGMT_APPS=os.path.join(fake, "apps"), NFUA_COMPMGMT_BIN=os.path.join(fake, "bin"),
                  NFUA_COMPMGMT_USERS_FIXTURE=os.path.join(HERE, "fixtures", "users.json"),
                  NFUA_COMPMGMT_SAMBA_BIN=os.path.join(fake, "samba"), NFUA_COMPMGMT_SMBD_RUNNING="1",
                  NFUA_COMPMGMT_SESSIONS_FIXTURE="none", NFUA_SHELL_THEME="dark")
sys.path.insert(0, ROOT)
import wire  # noqa: E402,F401
from nfua_common import scale  # noqa: E402
scale.qt_scaling_off("nfua-compmgmt")

from PyQt6.QtCore import QEventLoop, QTimer  # noqa: E402
from PyQt6.QtWidgets import QApplication, QDialog, QPushButton  # noqa: E402

from nfua_common.testing.check import Checks  # noqa: E402

import app as appmod  # noqa: E402
import pages  # noqa: E402

t = Checks("nfua-compmgmt polish")


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=6.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return bool(cond())


qa, win = appmod.build(scale_factor=1.0)
win.show()
t.ok(until(win.isVisible), "window up")
avail = QApplication.primaryScreen().availableGeometry()
t.ok(avail.width() <= 1366 and avail.height() <= 768, "work area is the small screen", (avail.width(), avail.height()))


def fits(w, what):
    spin(300)
    fg = w.frameGeometry()
    t.ok(fg.width() <= avail.width() and fg.height() <= avail.height() and avail.contains(fg),
         "X5 %s fits 1366x768 at 100 %%" % what, (fg.x(), fg.y(), fg.width(), fg.height()))


fits(win, "Computer Management (first open)")

# ---- X4: a folder page's and a notice page's drawn icons follow a live theme switch
win.select("systemtools")
spin(200)
page = win.pages["systemtools"]
notice = win.page_for("wmimgmt")


def row_icon():
    it = page.list.topLevelItem(0)
    return it.icon(0).pixmap(16, 16).toImage()


dark_row, dark_notice = row_icon(), notice.icon_label.pixmap().toImage()
win.set_option("theme", "light", save=False)
spin(300)
t.ok(row_icon() != dark_row, "X4 the folder page's row icons are drawn again in Light")
t.ok(notice.icon_label.pixmap().toImage() != dark_notice, "X4 a notice page's icon is drawn again in Light")
win.set_option("theme", "dark", save=False)
spin(300)
t.ok(row_icon() == dark_row, "X4 ... and back in Dark")

# ---- X3: names with "&"
win.pane.set_sections([("Tom & Jerry", [("Properties", "properties", True, lambda: None, False)])])
heads = [b.text() for b in win.pane.findChildren(QPushButton) if b.objectName() == "sectionHead"]
t.ok(any(h.endswith("Tom && Jerry") for h in heads), "X3 Actions pane: a share's name keeps its &", heads)


class FakeHost:
    toolbar = [{"id": 7, "text": "Save && &Close", "icon": None, "on": True}]
    menus = []
    info = {}


real = win.current_host
win.current_host = lambda: FakeHost()
try:
    win.update_snap_toolbar()
    texts = [x.text() for x in win.snap_tb_actions if not x.isSeparator()]
    t.eq(texts, ["Save && Close"], "X3 a hosted app's toolbar button 'Save & Close' stays that text")
finally:
    win.current_host = real
    win.update_snap_toolbar()

# ---- Settings' page list on a worker thread (the stand-in nfua-settings takes 3 s)
t0 = time.monotonic()
win.select("lusrmgr/users")
spin(50)
t.ok(time.monotonic() - t0 < 1.5, "entering Local Users and Groups does not wait for Settings",
     round(time.monotonic() - t0, 2))
t.ok(win.bg.running >= 1, "... Settings is asked in the background")
win.pages["lusrmgr/users"].list.setCurrentItem(win.pages["lusrmgr/users"].list.topLevelItem(0))
t0 = time.monotonic()
win.properties()
t.ok(time.monotonic() - t0 < 1.5, "Properties opens at once", round(time.monotonic() - t0, 2))
d = win.last_dialog
t.ok(isinstance(d, pages.AccountDialog) and d.isVisible(), "the account's Properties dialog is open")
if isinstance(d, pages.AccountDialog):
    fits(d, "account Properties")
    t.ok(until(lambda: win.settings_page == "accounts", 8), "Settings' answer arrives")
    t.ok(d.settings_button is not None and d.settings_button.text() == "Open Settings > Accounts",
         "... and the open dialog gets its 'Open Settings > Accounts' button")
    d.close()

# ---- the other dialogs
win.customize()
fits(win.last_dialog, "Customize View")
win.last_dialog.close()
spin(100)
seen_about = []


def check_about():
    w = QApplication.activeModalWidget()
    if w is not None and w.objectName() == "nfuaAboutDialog" and w.isVisible():
        fits(w, "About Computer Management")
        seen_about.append((w.windowTitle(), len(w.shortcuts_list)))
        w.accept()
        return
    QTimer.singleShot(40, check_about)


QTimer.singleShot(40, check_about)
win.about()
t.ok(seen_about and seen_about[-1][0] == "About Computer Management" and seen_about[-1][1] == 4,
     "About dialog shown, fits 1366x768, and lists shortcuts", seen_about)

win.close()
from nfua_common.qt import leave  # noqa: E402
leave.leave(t.finish())
