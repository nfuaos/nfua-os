#!/usr/bin/env python3
"""X5: the window and every dialog fit a 1366 x 768 screen at 100 % (work area minus a 40 px taskbar),
nothing cut off: the main window, Properties of each tile, Troubleshoot, the print queue, Printing
preferences, Add a device, Add a printer (each page). Inside with_stand.sh on a hidden 1366x768 screen
(tests/all.sh: --screen 1366x768 --scale 1)."""

import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from nfua_devices import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402
from PyQt6.QtWidgets import QApplication, QPushButton  # noqa: E402

from nfua_devices import app as dapp  # noqa: E402
from nfua_devices import dialogs  # noqa: E402

t = Checks("fit-1366")
AREA_W, AREA_H = 1366, 768 - 40


def pump(sec=0.05):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.01)


def until(cond, sec=10.0):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def fits(w, what, buttons=True):
    pump(0.2)
    g = w.frameGeometry()
    t.ok(g.width() <= AREA_W and g.height() <= AREA_H, "%s fits 1366 x %d (%d x %d)" % (what, AREA_H, g.width(), g.height()))
    for b in [x for x in w.findChildren(QPushButton) if x.isVisible()][-2:] if buttons else []:
        t.ok(b.mapTo(w, b.rect().bottomLeft()).y() <= w.height(), "%s: button %s not cut off" % (what, b.text()))


app, win = dapp.build(1.0)
win.ask = lambda text, title="": True
win.tell = lambda text, error=False: None
scr = app.primaryScreen().geometry()
t.eq((scr.width(), scr.height()), (1366, 768), "the hidden screen is 1366 x 768")
win.show()
win.refresh()
t.ok(until(lambda: not win.loading and win.jobs.running == 0, 15), "the page reads the devices")
fits(win, "main window", buttons=False)     # its groups scroll
for tile in win.page.tiles:
    d = dialogs.open_properties(win, tile)
    for i in range(d.tabs.count()):
        d.tabs.setCurrentIndex(i)
        fits(d, "Properties of %s, tab %d" % (tile.name, i))
    d.close()
    if "troubleshoot" in tile.actions:
        d = dialogs.open_troubleshoot(win, tile)
        fits(d, "Troubleshoot %s" % tile.name)
        d.close()
printer = win.page.by_id["printer:Office_Laser"]
q = dialogs.open_queue(win, printer)
fits(q, "print queue")
q.close()
pr = dialogs.open_prefs(win, printer)
t.ok(until(lambda: pr.ok.isEnabled(), 5), "preferences read")
fits(pr, "Printing preferences")
pr.close()
ad = dialogs.open_add_device(win)
until(lambda: ad.list.count() >= 1, 8)
fits(ad, "Add a device")
ad.close()
ap = dialogs.open_add_printer(win)
until(lambda: ap.list.count() >= 1, 8)
for n in range(3):
    ap.show_page(n)
    fits(ap, "Add a printer, page %d" % (n + 1))
ap.close()
until(lambda: win.jobs.running == 0, 10)
testing.qt_exit(t)
