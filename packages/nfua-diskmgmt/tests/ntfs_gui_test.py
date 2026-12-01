"""The NTFS parts of the window on a private hidden screen (run through nfua_hidden): the status
words, Check and Repair in the volume menu (greyed with the reason while Windows is hibernated),
the message after a read-only Mount with its "How to turn Fast Startup off" button, the needs-a-check
message with its Check and Repair button, and Action > NTFS Driver through the REAL helper code on a
private bus (fake root). Stand-in disks with NTFS images; never :0, the system bus or a real disk.
Pictures of the two messages and the dialog go to $W/shots."""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
W = os.environ["W"]
REGION = os.path.join(W, "region.json")
with open(REGION, "w") as f:
    json.dump({"numbers": "en_US", "dates": "en_US"}, f)
os.environ["NFUA_SHELL_REGION"] = ""
os.environ["NFUA_SHELL_REGION_FILE"] = REGION

import wire       # noqa: E402,F401
import fixture    # noqa: E402
import ntfsimage  # noqa: E402
F = fixture.setup(os.path.join(W, "fake-ntfs"), "extra")
ntfsimage.build(os.path.join(F, "devs", "sde1"), hiber="HIBR")
ntfsimage.build(os.path.join(F, "devs", "sdf1"), dirty=True)
BUS = fixture.Bus(F, helper=True)
os.environ["NFUA_DISKMGMT_SERVER"] = os.path.join(W, "ntfs-gui.sock")
os.environ["NFUA_DISKMGMT_CONFIRM_DELAY"] = "1"
os.environ["NFUA_DISKMGMT_DEBOUNCE_MS"] = "150"
SHOTS = os.path.join(W, "shots")
os.makedirs(SHOTS, exist_ok=True)

from nfua_common import scale   # noqa: E402
scale.qt_scaling_off("nfua-diskmgmt")

from PyQt6.QtCore import QEventLoop, QPoint, QTimer   # noqa: E402
from PyQt6.QtWidgets import QMessageBox, QPushButton   # noqa: E402

from nfua_common.testing.check import Checks   # noqa: E402

import actions   # noqa: E402
import app       # noqa: E402
import dialogs   # noqa: E402
import ntfs      # noqa: E402

t = Checks("ntfs-gui")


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


qa, win = app.build(2.0)
win.load_now()
win.show()
until(lambda: win.isVisible(), 3)
spin(300)


def menu_for(ident):
    win.select(ident)
    m = win.popup_menu(None, win.mapToGlobal(QPoint(50, 50)))
    spin(60)
    acts = {a.text().replace("&", ""): a for a in m.actions() if not a.isSeparator()}
    m.close()
    return acts


def row_text(ident, col):
    tw = win.volume_list
    for i in range(tw.topLevelItemCount()):
        if tw.topLevelItem(i).data(0, app.ROLE) == ident:
            return tw.topLevelItem(i).text(col)
    return None


def shot(w, name):
    spin(150)
    w.grab().save(os.path.join(SHOTS, name))


def buttons(box):
    return {b.text().replace("&", ""): b for b in box.findChildren(QPushButton)}


def menus_and_status():
    st = row_text("sde1", 4) or ""
    t.ok("Other OS hibernated, read-only" in st, "STICK's status: %s" % st)
    t.ok("Needs check" in (row_text("sdf1", 4) or ""), "OLDWIN's status: %s" % row_text("sdf1", 4))
    a = menu_for("sde1")
    t.ok("Check and Repair..." in a and not a["Check and Repair..."].isEnabled() and
         a["Check and Repair..."].statusTip() == actions.REPAIR_HIBERNATED, "STICK: Check and Repair greyed with the reason")
    a = menu_for("sdf1")
    t.ok(a["Check and Repair..."].isEnabled(), "OLDWIN: Check and Repair offered")
    t.ok("Check and Repair..." not in menu_for("sdg2"), "an ext4 volume has no Check and Repair")
    win.select("sde1")
    win.fill_action_menu()
    names = [x.text().replace("&", "") for x in win.action_menu.actions() if not x.isSeparator()]
    t.ok("NTFS Driver..." in names, "Action menu: NTFS Driver...", names)


def read_only_mount():
    os.environ["NFUA_DISKMGMT_CONFIRM"] = "1"
    n = len(win.confirms)
    t.ok(win.do_action("mount", "sde1"), "Mount STICK")
    t.ok(until(lambda: win.notices, 8), "a message after the mount")
    box = dict(win.confirms[n:]).get("ntfs")
    t.ok(box is not None and box.windowTitle() == ntfs.TITLE_FAST and box.text() == ntfs.MSG_HIBERNATED,
         "title and text: %s / %s" % (box and box.windowTitle(), box and box.text()))
    t.ok(until(lambda: win.lay.find("sde1").mounted, 5), "STICK is mounted")
    c = [x for x in fixture.calls(F) if x["method"] == "Mount" and x["device"] == "/dev/sde1"]
    t.ok(c and c[-1]["args"][0].get("options") == "ro", "mounted read-only", c[-1:])
    b = buttons(box)
    t.ok(ntfs.LINK_FAST in b, "the button %r" % ntfs.LINK_FAST, list(b))
    shot(box, "ntfs-fast-startup-message.png")
    b[ntfs.LINK_FAST].click()
    t.ok(until(lambda: any(k == "how-to" for k, _w in win.confirms), 3), "the how-to opens")
    how = [w for k, w in win.confirms if k == "how-to"][-1]
    t.eq(how.text(), ntfs.HOW_TO, "the how-to text")
    shot(how, "ntfs-fast-startup-how-to.png")
    how.done(QMessageBox.StandardButton.Ok)
    spin(100)


def dirty_mount_and_repair():
    os.environ["NFUA_DISKMGMT_CONFIRM"] = "1"
    k = len(win.notices)
    win.do_action("mount", "sdf1")
    t.ok(until(lambda: len(win.notices) > k, 8), "OLDWIN mounted with a message")
    box = win.confirms[-1][1]
    t.eq(box.text(), ntfs.MSG_DIRTY, "the needs-a-check text")
    b = buttons(box)
    t.ok("Check and Repair..." in b, "its Check and Repair button", list(b))
    shot(box, "ntfs-needs-check-message.png")
    t.ok(until(lambda: win.lay.find("sdf1").mounted, 5), "OLDWIN is mounted")
    n = len(win.confirms)
    b["Check and Repair..."].click()
    t.ok(until(lambda: len(win.confirms) > n and win.confirms[-1][0] == "C", 8), "the repair asks first")
    q = win.confirm_box
    t.ok("ntfsfix" in q.text() and "unmounted while it runs" in q.text(), "the question: %r" % q.text()[:90])
    q.done(QMessageBox.StandardButton.Yes)
    spin(100)
    if len(win.confirms) > n + 1 and win.confirms[-1][0] == "C":         # the in-use question for the unmount
        win.confirm_box.done(QMessageBox.StandardButton.Yes)
    t.ok(until(lambda: getattr(win, "last_action", {}).get("action") == "repair" and not win.busy, 10), "repair ran")
    t.ok(win.last_action.get("ok"), "repair ok: %s" % win.last_action)
    methods = [x["method"] for x in fixture.calls(F) if x["device"] == "/dev/sdf1"][-3:]
    t.eq(methods, ["Unmount", "Repair", "Mount"], "unmount, Repair, mount again")
    t.ok(until(lambda: "Needs check" not in (row_text("sdf1", 4) or "x"), 5), "the status word is gone: %s" % row_text("sdf1", 4))


def driver_dialog():
    dlg = win.ntfs_driver()
    spin(200)
    t.ok(dlg.radios["ntfs3"].isChecked() and dlg.radios["ntfs-3g"].isEnabled(), "ntfs3 now; ntfs-3g can be chosen")
    t.ok(dlg.ok.isEnabled(), "OK enabled (stand-in helper)")
    shot(dlg, "ntfs-driver-dialog.png")
    dlg.radios["ntfs-3g"].setChecked(True)
    n = len(win.messages)
    dlg.accept()
    t.ok(until(lambda: len(win.messages) > n, 8), "a message after the change")
    t.ok("ntfs-3g" in win.messages[-1] and win.last_driver["ok"], "saved: %s" % win.messages[-1])
    t.eq(ntfs.driver_info()["driver"], "ntfs-3g", "the fake root's file says ntfs-3g")
    t.ok(any("ntfs-driver" in ln for ln in fixture.log(F, "changes.log")), "logged in changes.log")
    os.environ["NFUA_DISKMGMT_NTFS3G"] = "0"
    dlg = win.ntfs_driver()
    spin(100)
    t.ok(not dlg.radios["ntfs-3g"].isEnabled() and "not installed" in dlg.radios["ntfs-3g"].toolTip(),
         "ntfs-3g not installed: greyed with the reason")
    dlg.reject()
    os.environ["NFUA_DISKMGMT_NTFS3G"] = "1"
    saved = os.environ.pop("NFUA_DISKMGMT_HELPER_BUS")
    try:
        dlg = win.ntfs_driver()
        spin(100)
        t.ok(not dlg.ok.isEnabled(), "no stand-in helper inside the harness: OK greyed (%s)" % dlg.ok.toolTip()[:80])
        dlg.reject()
    finally:
        os.environ["NFUA_DISKMGMT_HELPER_BUS"] = saved
    for w in qa.topLevelWidgets():
        if isinstance(w, QMessageBox) and w.isVisible():
            w.done(QMessageBox.StandardButton.Ok)
    spin(50)


for fn in (menus_and_status, read_only_mount, dirty_mount_and_repair, driver_dialog):
    t.section(fn)
t.eq(fixture.log(F, "traps.log"), [], "no disk or NTFS tool reached")
win.close()
BUS.stop()
spin(200)
from nfua_common import testing   # noqa: E402
testing.qt_exit(t, threads=[w for w in app.WORKERS if w.is_alive()])
