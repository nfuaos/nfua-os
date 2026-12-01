"""Clean and Format in the window, on a private hidden screen with the stand-in udisks:
Format... on the volume of a hybrid-ISO stick opens the whole-drive Format dialog (says the whole
USB drive is erased, real size, what goes; exFAT default; Cancel default), the disk row's
"Clean and Format..." (greyed with the reason on internal / system disks), the change on the
stand-in, and `--format X` of the ISO volume.

  wipe_gui_test.py gui     behaviour
  wipe_gui_test.py dark    pictures shots/diskmgmt-dark-format-whole-usb.png
  wipe_gui_test.py light   pictures shots/diskmgmt-light-format-whole-usb.png"""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
PASS = sys.argv[1] if len(sys.argv) > 1 else "gui"
W = os.environ["W"]
REGION = os.path.join(W, "region.json")
with open(REGION, "w") as f:
    json.dump({"numbers": "en_US", "dates": "en_US"}, f)
os.environ["NFUA_SHELL_REGION"] = ""
os.environ["NFUA_SHELL_REGION_FILE"] = REGION
if PASS in ("dark", "light"):
    os.environ["NFUA_SHELL_THEME"] = PASS
os.environ["NFUA_COMMON_LEAVE"] = "return"
os.environ["NFUA_DISKMGMT_CONFIRM"] = "0"

import wire       # noqa: E402,F401
import fixture    # noqa: E402
import isostick   # noqa: E402
F = fixture.setup(os.path.join(W, "wipe-" + PASS), "extra")
fixture.edit(F, lambda bd: bd.extend(isostick.drives()))
os.makedirs(os.path.join(F, "root", "run/media/user", "d-live 13.7.0 kd amd64"), exist_ok=True)
BUS = fixture.Bus(F)
os.environ["NFUA_DISKMGMT_SERVER"] = os.path.join(W, "wipe-%s.sock" % PASS)

from nfua_common import scale   # noqa: E402
scale.qt_scaling_off("nfua-diskmgmt")

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtGui import QImage   # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel, QMenu   # noqa: E402

from nfua_common import testing   # noqa: E402
from nfua_common.testing import hidden   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import app as dmapp   # noqa: E402
import dialogs   # noqa: E402

t = Checks("wipe-" + PASS)
SHOTS = os.path.join(HERE, "shots")


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


# A dialog opens through the event loop and a fresh disk reading: with several suites on the machine at once
# 3 s was not enough (timed out with six suites in parallel). Bounded: a dialog that never comes still fails.
DIALOG_WAIT = 30.0


def until(cond, seconds=8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return cond()


qa, win = dmapp.build(2.0)
win.load_now()
win.move(60, 60)
win.resize(1500, 1000)
win.show()
until(lambda: win.isVisible(), 3)
spin(300)


def dialog():
    return next((w for w in QApplication.topLevelWidgets() if w.isVisible() and isinstance(w, dialogs.FormatDialog)), None)


MENUS = []


def menu(ident):
    m = QMenu()
    MENUS.append(m)                          # keep it alive while its actions are read
    win.fill_menu(m, win.lay.find(ident))
    return {a.text().replace("&", ""): a for a in m.actions() if not a.isSeparator()}


if PASS == "gui":
    print("== menus", flush=True)
    a = menu("sdj1")
    t.ok(a["Format..."].isEnabled(), "Format... on the ISO volume is enabled")
    a = menu("sdj")
    t.ok("Clean and Format..." in a and a["Clean and Format..."].isEnabled(), "the stick's row: Clean and Format...")
    a = menu("sda")
    t.ok(not a["Clean and Format..."].isEnabled() and "removable" in a["Clean and Format..."].toolTip(),
         "an internal disk: greyed, says removable only")
    a = menu("nvme0n1")
    t.ok(not a["Clean and Format..."].isEnabled() and "running system" in a["Clean and Format..."].toolTip(),
         "the system disk: greyed")
    a = menu("sds")
    t.ok(not a["Clean and Format..."].isEnabled(), "a stick the system runs from: greyed")

    print("== the whole-drive dialog", flush=True)
    win.change("format", "sdj1")
    t.ok(until(lambda: dialog() is not None, DIALOG_WAIT), "Format... opens the dialog")
    dl = dialog()
    t.ok(dl.whole and dl.windowTitle() == "Format USB Drive - Transcend 16GB", "whole-drive title: %r" % dl.windowTitle())
    text = " ".join(x.text() for x in dl.findChildren(QLabel))
    t.ok("This erases the whole USB drive: Transcend 16GB (15.00 GB)." in text, "says the whole USB drive is erased, real size")
    t.ok("d-live 13.7.0 kd amd64" in text and "3.90 GB" in text, "lists what goes")
    t.eq(dl.fs.currentData(), "exfat", "exFAT is the default")
    t.ok(dl.fs.findData("vfat") >= 0, "FAT32 offered (15 GB)")
    t.ok(dl.cancel.isDefault() and not dl.ok.isDefault(), "Cancel is the default")
    dl.label.setText("STICK")
    dl.accept()
    t.ok(until(lambda: getattr(win, "last_action", None) and win.last_action.get("action") == "wipe", 10),
         "the change ran")
    t.ok(win.last_action.get("ok"), "done: %s" % win.last_action.get("message"))
    until(lambda: win.lay.find("sdj") is not None and [v.fstype for v in win.lay.find("sdj").volumes] == ["exfat"], 5)
    dj = win.lay.find("sdj")
    t.eq([(v.fstype, v.label) for v in dj.volumes], [("exfat", "STICK")], "the stick: one exFAT volume STICK")
    t.eq([c["method"] for c in fixture.calls(F)][-4:], ["Unmount", "Format", "CreatePartitionAndFormat", "Mount"],
         "udisks calls")

    print("== the dialog's file system reaches the plan (FAT32)", flush=True)
    win.change("wipe", "sdj")
    t.ok(until(lambda: dialog() is not None, DIALOG_WAIT), "Clean and Format... opens the whole-drive dialog")
    dl = dialog()
    dl.fs.setCurrentIndex(dl.fs.findData("vfat"))
    dl.label.setText("fat")
    n0 = len(fixture.calls(F))
    dl.accept()
    t.ok(until(lambda: any(c["method"] == "CreatePartitionAndFormat" for c in fixture.calls(F)[n0:]), 10), "the change ran")
    cp = [c for c in fixture.calls(F)[n0:] if c["method"] == "CreatePartitionAndFormat"][0]
    t.eq(cp["args"][5], "vfat", "udisks got FAT32 (vfat), the dialog's choice")
    t.ok(until(lambda: any("after: FAT FAT32" in x for x in fixture.log(F, "changes.log")[-1:]), 5),
         "changes.log: after FAT FAT32 (%s)" % (fixture.log(F, "changes.log")[-1:] or [""])[0][-120:])
    until(lambda: not win.busy, 10)

    print("== a drive that stays busy: the message", flush=True)
    fixture.polkit(F, busy_times={"Format": 99})
    os.environ["NFUA_DISKMGMT_BACKOFF_SCALE"] = "0.01"
    win.messages.clear() if hasattr(win.messages, "clear") else None
    win.change("wipe", "sdj")
    t.ok(until(lambda: dialog() is not None, DIALOG_WAIT), "Clean and Format... opens the dialog again (busy case)")
    if dialog() is not None:
        dialog().accept()
    t.ok(until(lambda: any("could not be cleaned" in m for m in win.messages), 15), "a failure box")
    m = next((m for m in win.messages if "could not be cleaned" in m), "")
    t.ok("Reason:" in m and "busy" in m and "What to try:" in m, "the box gives the reason and what to try")
    for w in QApplication.topLevelWidgets():
        if w.isVisible() and w is not win and w.inherits("QMessageBox"):
            w.close()
    fixture.polkit(F)

    print("== --format of an ISO volume", flush=True)
    win.hide()                               # --format quits when no window of it is left open
    seen = {}

    def accept():
        dl = dialog()
        if dl is None:
            QTimer.singleShot(100, accept)
            return
        seen["whole"] = dl.whole
        dl.accept()
    QTimer.singleShot(200, accept)
    rc = dmapp.format_only("/dev/sdr1")
    t.eq(rc, 0, "--format /dev/sdr1: the whole 4 TB USB disk, exit 0")
    t.ok(seen.get("whole"), "the whole-drive dialog")
    t.ok(any(c["method"] == "Format" and c["device"] == "/dev/sdr" and c["args"][0] == "gpt" for c in fixture.calls(F)),
         "GPT on the 4 TB disk")
    print("== --format when the drive stays busy: the Explorer's one line", flush=True)
    fixture.polkit(F, busy_times={"Format": 999})
    import contextlib
    import io

    def accept_then_ok():
        dl = dialog()
        if dl is not None:
            dl.accept()
            QTimer.singleShot(300, close_boxes)
            return
        QTimer.singleShot(100, accept_then_ok)

    def close_boxes():
        b = [w for w in QApplication.topLevelWidgets() if w.isVisible() and w.inherits("QMessageBox")]
        if not b:
            QTimer.singleShot(150, close_boxes)
            return
        b[0].close()
    QTimer.singleShot(200, accept_then_ok)
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        rc = dmapp.format_only("/dev/sdr")
    line = err.getvalue().strip().splitlines()[-1] if err.getvalue().strip() else ""
    t.eq(rc, 1, "exit 1")
    t.ok(line.startswith("nfua-diskmgmt: WD Elements could not be cleaned and formatted. Reason: the drive stayed busy"),
         "the last stderr line says what and why: %r" % line[:140])
    fixture.polkit(F)
    t.eq(fixture.log(F, "traps.log"), [], "no disk tool trap fired")
else:
    win.change("format", "sdj1")
    t.ok(until(lambda: dialog() is not None, DIALOG_WAIT), "Format... opens the whole-drive dialog")
    dl = dialog()
    dl.move(win.x() + 120, win.y() + 100)
    spin(500)
    full = os.path.join(W, "full-%s.png" % PASS)
    ok = hidden.shot(full)
    if ok:
        QImage(full).copy(dl.frameGeometry().adjusted(-2, -2, 2, 2)).save(
            os.path.join(SHOTS, "diskmgmt-%s-format-whole-usb.png" % PASS))
    t.ok(ok, "picture: the whole-drive Format dialog")

    # the look sheet: the shell's accent check boxes (checked / unchecked / disabled), not a bare tick
    from PyQt6.QtGui import QColor
    from PyQt6.QtWidgets import QStyle, QStyleOptionButton
    import look as looks
    C = looks.C

    def box(cb):
        o = QStyleOptionButton()
        o.initFrom(cb)
        r = cb.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, o, cb)
        return cb.grab().toImage(), r

    def near(a, b, tol=40):
        a, b = QColor(a), QColor(b)
        return abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue()) <= tol

    img, r = box(dl.quick)
    t.ok(r.width() >= 24, "indicator scaled to 200 %% (%d px)" % r.width())
    corner = img.pixelColor(r.left() + 3, r.top() + 3).name()
    t.ok(near(corner, C["accent"]), "checked: accent box (%s vs %s)" % (corner, C["accent"]))
    whites = sum(1 for x in range(r.left(), r.right()) for y in range(r.top(), r.bottom())
                 if img.pixelColor(x, y).lightness() > 220)
    t.ok(whites > 10, "checked: a white tick inside the box (%d px)" % whites)
    edge_fill = img.pixelColor(r.center().x(), r.center().y()).name()
    dl.quick.setChecked(False)
    spin(150)
    img, r = box(dl.quick)
    border = img.pixelColor(r.left(), r.center().y()).name()
    fill = img.pixelColor(r.center().x(), r.center().y()).name()
    bg = img.pixelColor(1, 1).name()
    t.ok(not near(border, bg, 30), "unchecked: the box has a visible border (%s on %s)" % (border, bg))
    t.ok(not near(fill, C["accent"]), "unchecked: no accent fill (%s)" % fill)
    img, r = box(dl.compress)
    dborder = img.pixelColor(r.left(), r.center().y()).name()
    t.ok(not dl.compress.isEnabled() and not near(dborder, img.pixelColor(1, 1).name(), 20),
         "disabled: the box is drawn (%s)" % dborder)
    sheet = os.path.join(SHOTS, "diskmgmt-%s-checkboxes.png" % PASS)
    dl.quick.setChecked(True)
    spin(150)
    a = dl.quick.grab().toImage()
    dl.quick.setChecked(False)
    spin(150)
    b = dl.quick.grab().toImage()
    c = dl.compress.grab().toImage()
    out = QImage(max(a.width(), b.width(), c.width()) + 20, a.height() + b.height() + c.height() + 40,
                 QImage.Format.Format_RGB32)
    out.fill(QColor(C["dialog_strip"] if "dialog_strip" in C else C["window"]))
    from PyQt6.QtGui import QPainter
    pt = QPainter(out)
    y = 10
    for im in (a, b, c):
        pt.drawImage(10, y, im)
        y += im.height() + 10
    pt.end()
    t.ok(out.save(sheet), "look sheet: checked, unchecked, disabled")
    dl.reject()

BUS.stop()
testing.qt_exit(t, threads=[w for w in dmapp.WORKERS if w.is_alive()])
