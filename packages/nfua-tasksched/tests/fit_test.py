"""Wave B2 X5: every window and dialog fits a 1366x768 screen at 100 % (a 40 px taskbar taken off:
work area 1366x728), nothing cut off. Runs on a private hidden 1366x768 screen (nfua_hidden
--screen 1366x768) with the stand-in machine; never :0, never the real schedule."""

import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)

import fixture   # noqa: E402

W = os.environ["W"]
ENV = fixture.build(os.path.join(W, "fake"))
os.environ.update(ENV)
os.environ["NFUA_TASKSCHED_SERVER"] = os.path.join(W, "tasksched-fit.sock")
os.environ["NFUA_TASKSCHED_CONFIRM"] = "yes"

import wire   # noqa: E402
from nfua_common import scale   # noqa: E402
scale.qt_scaling_off(wire.APP)

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtWidgets import QApplication   # noqa: E402

from nfua_common.qt import widgets   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import app   # noqa: E402
import dialogs   # noqa: E402

t = Checks("fit")
MSGS = []
for _m in (app, dialogs):                        # message boxes are recorded, never modal here
    _m.QMessageBox.warning = staticmethod(lambda *a, **k: MSGS.append(a))
    _m.QMessageBox.information = staticmethod(lambda *a, **k: MSGS.append(a))
WORK_W, WORK_H = 1366, 728


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def fits(w, name):
    w.show()
    widgets.wait_painted(w, 5.0)
    spin(120)
    fg = w.frameGeometry()
    mh = w.minimumSizeHint()
    t.ok(fg.width() <= WORK_W and fg.height() <= WORK_H, "%s fits 1366x768 (%dx%d)" % (name, fg.width(), fg.height()))
    t.ok(mh.width() <= WORK_W and mh.height() <= WORK_H,
         "%s: its smallest size fits too (%dx%d)" % (name, mh.width(), mh.height()))
    scr = QApplication.primaryScreen().geometry()
    t.ok(scr.contains(fg.topLeft()) or fg.top() >= scr.top() - 1, "%s: on the screen" % name, (fg, scr))


def pick(win, folder, name):
    win.nav.setCurrentItem(win.lib_item if folder == "" else win.folder_items[folder])
    spin(30)
    for i in range(win.tasks.topLevelItemCount()):
        it = win.tasks.topLevelItem(i)
        if it.text(0) == name:
            win.tasks.setCurrentItem(it)
            spin(30)
            return
    raise AssertionError("no row %r" % name)


def main():
    qa, win = app.build(scale_factor=1.0)
    scr = QApplication.primaryScreen().geometry()
    t.eq((scr.width(), scr.height()), (1366, 768), "the hidden screen is 1366x768")
    win.load_now()
    fits(win, "main window")
    pick(win, "", "Water the plants")
    d = win.do_action("properties")
    for i in range(d.tabs.count()):
        d.tabs.setCurrentIndex(i)
        fits(d, "Properties (own task), tab %s" % d.tabs.tabText(i))
    d.reject()
    pick(win, "System timers", "fstrim")
    d = win.do_action("properties")
    fits(d, "Properties (system timer, read-only)")
    d.reject()
    d = win.do_action("change")
    fits(d, "Edit (system timer)")
    d.reject()
    box = win.do_action("delete")
    fits(box, "warning (system timer)")
    box.press("no")
    pick(win, "Cron", "echo (crontab, line 4)")
    d = win.do_action("change")
    fits(d, "Edit cron line")
    d.reject()
    w = win.create_basic()
    w.name.setText("Fit")
    w.fields.program.setText("/bin/true")
    for step in range(6):
        fits(w, "Create Basic Task, page %d" % (w.at + 1))
        if w.at < 5:
            w.next()
    w.reject()
    c = win.create_task()
    fits(c, "Create Task")
    c.reject()
    for k in ("monthly", "weekly", "daily"):
        td = dialogs.TriggerDialog(win.look, win, {"kind": k, "time": "09:00", "monthdays": [1]})
        fits(td, "New Trigger (%s)" % k)
        td.reject()
    ad = dialogs.ActionDialog(win.look, win)
    fits(ad, "New Action")
    ad.reject()
    ab = win.about()
    fits(ab, "About")
    ab.close()


t.section(main, "the fit checks ran to the end")
from nfua_common.testing import qt_exit   # noqa: E402
qt_exit(t)
