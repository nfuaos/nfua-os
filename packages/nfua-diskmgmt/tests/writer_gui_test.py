"""The USB Image Writer window and `--format X` on a private hidden screen, fed by the stand-in
disks (layout "extra" plus USB sticks) and the stand-in udisks2 on a private bus: the "stick" is a
file in the throwaway folder. Never :0, never the system bus, never a real disk.

  writer_gui_test.py gui     behaviour: drives offered / greyed, image kinds, the red question
                             (Cancel default, typed model above 64 GB), write + verify, eject, cancel,
                             stick pulled, the Claude gate, Disk Management's menu entry, --format
  writer_gui_test.py dark    pictures shots/usbwriter-dark*.png
  writer_gui_test.py light   pictures shots/usbwriter-light*.png"""

import json
import os
import struct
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

import wire      # noqa: E402,F401
import fixture   # noqa: E402
F = fixture.setup(os.path.join(W, "writer-" + PASS), "extra")
GiB = 1024 ** 3
MiB = 1024 * 1024


def stick(name, size, model, **kw):
    return {"name": name, "kname": name, "path": "/dev/" + name, "type": "disk", "size": size,
            "fstype": None, "label": None, "pttype": "dos", "ptuuid": "pt-" + name, "mountpoints": [],
            "model": model, "serial": "SER-" + name.upper(), "vendor": "USB", "tran": "usb", "rota": False,
            "rm": True, "ro": False, "hotplug": True, "log-sec": 512, "wwn": None, "rev": "1.0",
            "children": kw.pop("children", []), **kw}


fixture.edit(F, lambda bd: bd.extend([
    stick("sdj", 16 * GiB, "Transcend 16GB", children=[
        {"name": "sdj1", "kname": "sdj1", "path": "/dev/sdj1", "type": "part", "size": 4 * GiB,
         "fstype": "iso9660", "label": "d-live 13.7.0", "uuid": "2025-01-01", "parttype": "0x0",
         "mountpoints": [], "pkname": "sdj", "start": 0, "log-sec": 512}]),
    stick("sdk", 128 * GiB, "Samsung T7", rm=False)]))
BUS = fixture.Bus(F)
os.environ["NFUA_DISKMGMT_SERVER"] = os.path.join(W, "wgui-%s.sock" % PASS)

from nfua_common import scale   # noqa: E402
scale.qt_scaling_off("nfua-diskmgmt")

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtGui import QImage   # noqa: E402
from PyQt6.QtWidgets import QApplication, QMessageBox   # noqa: E402

from nfua_common import testing   # noqa: E402
from nfua_common.testing import hidden   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import app as dmapp   # noqa: E402
import dialogs   # noqa: E402
import imagewriter   # noqa: E402
import udisks   # noqa: E402
import writerwin   # noqa: E402

t = Checks("writer-" + PASS)
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)
IMG = os.path.join(W, "img-" + PASS)
os.makedirs(IMG, exist_ok=True)


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return cond()


def make_image(name, size=3 * MiB, mbr=True, pad=0):
    b = bytearray(os.urandom(size))
    b[0:512] = b"\0" * 512
    if mbr:
        b[510:512] = b"\x55\xaa"
        b[446:462] = bytes([0x80, 0, 0, 0, 0x17, 0, 0, 0]) + struct.pack("<II", 0, size // 512)
        b[462:478] = bytes([0, 0, 0, 0, 0xef, 0, 0, 0]) + struct.pack("<II", 64, 2048)
    b[0x8000:0x8006] = b"\x01CD001"
    b[0x8028:0x8048] = b"NFUA_LIVE".ljust(32)
    p = os.path.join(IMG, name)
    with open(p, "wb") as f:
        f.write(b)
        if pad:
            f.truncate(size + pad)
    return p, bytes(b)


HYB, HYB_DATA = make_image("nfua-live.iso")
PLAIN, _ = make_image("install.iso", mbr=False)
BIG, _ = make_image("big.iso", pad=300 * MiB)


def boxes(kind=None):
    return [w for w in QApplication.topLevelWidgets() if w.isVisible() and isinstance(w, QMessageBox)
            and (kind is None or kind in w.text())]


def calls(method):
    return [c for c in fixture.calls(F) if c["method"] == method]


# ---------------------------------------------------------------- --format X (the Explorer's Format...)
if PASS == "gui":
    print("== --format", flush=True)
    _qa0, _dm0 = dmapp.build(2.0)              # the QApplication first: timers need it
    _dm0.hide()
    seen = {}

    def accept_format():
        dl = [w for w in QApplication.topLevelWidgets() if w.isVisible() and isinstance(w, dialogs.FormatDialog)]
        if not dl:
            QTimer.singleShot(100, accept_format)
            return
        seen["title"] = dl[0].windowTitle()
        seen["main_hidden"] = not any(w.isVisible() for w in QApplication.topLevelWidgets()
                                      if isinstance(w, dmapp.DiskManagement))
        dl[0].label.setText("NEWSTICK")
        dl[0].fs.setCurrentIndex(dl[0].fs.findData("exfat"))
        dl[0].accept()
    QTimer.singleShot(200, accept_format)
    rc = dmapp.format_only("sde1")
    t.eq(rc, 0, "--format sde1: formatted, exit 0")
    t.ok(seen.get("title", "").startswith("Format"), "only the Format dialog: %r" % seen.get("title"))
    t.ok(seen.get("main_hidden"), "no main window shown")
    fm = calls("Format")
    t.ok(fm and fm[-1]["device"] == "/dev/sde1" and fm[-1]["args"][0] == "exfat", "udisks Format exfat on /dev/sde1")

    import io
    import contextlib
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        rc = dmapp.format_only("nvme0n1p2")
    t.eq(rc, 1, "--format of the system volume: exit 1")
    t.ok("cannot format" in err.getvalue() and err.getvalue().count("\n") == 1, "one stderr line: %r" % err.getvalue())
    t.ok(not any(w.isVisible() for w in QApplication.topLevelWidgets()), "refused: no window or box opened")
    t.eq(dmapp.format_only("nope"), 1, "--format of nothing: exit 1")
    for w in QApplication.topLevelWidgets():
        w.hide()

qa, win = writerwin.build(2.0)
win.move(60, 60)
win.show()
until(lambda: win.isVisible(), 3)
spin(300)


def items():
    m = win.model
    return {m.item(i).data(256): (m.item(i).isEnabled(), m.item(i).toolTip()) for i in range(m.rowCount())}


def wait_result(seconds=20):
    return until(lambda: win.result is not None and not win.writing, seconds)


def confirm():
    return until(lambda: getattr(win, "confirm", None) is not None and win.confirm.isVisible(), 5)


if PASS == "gui":
    print("== drives and images", flush=True)
    it = items()
    t.eq(it.get("/dev/sde", (False,))[0], True, "the USB stick is offered")
    t.eq(it.get("/dev/sdj", (False,))[0], True, "a stick with an earlier live image is offered")
    t.eq(it.get("/dev/nvme0n1", (True,))[0], False, "the system disk is greyed")
    t.ok("running system" in it.get("/dev/nvme0n1", (0, ""))[1], "its tooltip says why")
    t.eq(it.get("/dev/sdd", (True,))[0], False, "the internal clone is greyed")
    t.ok(win.set_image(PLAIN), "a plain ISO is read")
    t.ok("not in this version" in win.image_text.text() and not win.start_btn.isEnabled(),
         "plain ISO: says Files mode is not here, Start greyed")
    t.ok(not win.mode_files.isEnabled(), "Files mode greyed")
    t.ok(win.set_image(HYB) and "Hybrid ISO" in win.image_text.text() and "NFUA_LIVE" in win.image_text.text(),
         "hybrid ISO: kind and label shown")
    win.hash_image()
    t.ok(until(lambda: len(win.sha_text.text()) == 64, 5), "SHA-256 shown")
    t.ok(win.select_drive("/dev/sde") and win.start_btn.isEnabled(), "drive picked, Start enabled")
    t.ok(not win.select_drive("/dev/nvme0n1"), "the system disk cannot be picked")
    win.select_drive("/dev/sde")

    print("== the red question and a write", flush=True)
    win.start()
    t.ok(confirm(), "the question opens")
    c = win.confirm
    labels = " ".join(x.text() for x in c.findChildren(type(win.status)))
    t.ok("Everything on SanDisk Ultra (64.00 GB) will be erased." in labels, "names model and size")
    t.ok(c.cancel.isDefault() and not c.ok.isDefault(), "Cancel is the default")
    t.ok(c.typed is None and c.ok.isEnabled(), "64 GB: no typed confirmation")
    c.reject()
    t.ok(until(lambda: win.status.text() == "Not written.", 3) and not calls("OpenForRestore"), "Cancel: nothing opened")
    win.start()
    confirm()
    win.confirm.ok.click()
    t.ok(wait_result(), "the write ended")
    r = win.result
    t.ok(r.ok and r.verified, "written and verified: %s" % r.message)
    with open(os.path.join(F, "devs", "sde"), "rb") as f:
        t.eq(f.read(len(HYB_DATA)), HYB_DATA, "the stick holds the image")
    t.eq(win.bar.value(), 1000, "progress bar full")
    done = boxes("Eject the drive now?")
    t.ok(done, "offers to eject")
    t.ok(win.eject_btn.isEnabled(), "Eject button enabled")
    done[0].done(QMessageBox.StandardButton.No)
    spin(100)

    print("== typed model above 64 GB", flush=True)
    win.select_drive("/dev/sdk")
    win.start()
    confirm()
    c = win.confirm
    t.ok(c.typed is not None and not c.ok.isEnabled(), "128 GB: Erase greyed until the model is typed")
    c.typed.setText("Samsung T")
    t.ok(not c.ok.isEnabled(), "a partial model is not enough")
    c.typed.setText("Samsung T7")
    t.ok(c.ok.isEnabled(), "the model typed: Erase enabled")
    c.reject()
    spin(100)

    print("== cancel mid-write", flush=True)
    win.set_image(BIG)
    win.select_drive("/dev/sdj")
    win.start()
    confirm()
    win.confirm.ok.click()
    t.ok(until(lambda: win.writing and win.phase == "write", 5), "writing")
    win.close()                                 # closing while writing asks first
    t.ok(until(lambda: getattr(win, "cancel_box", None) is not None, 3) and win.isVisible(), "close while writing asks")
    cb = win.cancel_box
    t.ok(cb.defaultButton() is cb.button(QMessageBox.StandardButton.No), "Keep writing is the default")
    t.ok("not usable" in cb.text(), "says the drive is not usable afterwards")
    cb.done(QMessageBox.StandardButton.Yes)
    t.ok(wait_result(), "stopped")
    t.ok(win.result.cancelled and win.result.unusable, "cancelled: %s" % win.result.message)
    for b in boxes():
        b.done(QMessageBox.StandardButton.Ok)

    print("== stick pulled", flush=True)
    fixture.polkit(F, pull_after=2 * MiB)
    win.set_image(BIG)
    win.select_drive("/dev/sdj")
    win.start()
    confirm()
    win.confirm.ok.click()
    t.ok(wait_result(), "the write ended")
    t.ok(boxes("stopped answering"), "a warning: the drive stopped answering")
    for b in boxes():
        b.done(QMessageBox.StandardButton.Ok)
    fixture.polkit(F)
    t.ok(until(lambda: (win.read_drives(), "/dev/sdj" not in items())[1], 5), "the pulled stick leaves the list")

    print("== the Claude gate", flush=True)
    win.set_image(HYB)
    win.select_drive("/dev/sde")
    saved = win.client
    win.client = udisks.Client(address="")
    n = len(calls("OpenForRestore"))
    win.start()
    gate = until(lambda: boxes("test harness"), 3)
    t.ok(gate, "the real udisks: the plan is shown instead of the question")
    b = boxes("test harness")
    t.ok(b and "OpenForRestore" in b[0].detailedText(), "the dry run under Show Details")
    t.eq(len(calls("OpenForRestore")), n, "nothing opened")
    for b in boxes():
        b.done(QMessageBox.StandardButton.Ok)
    win.client = saved

    print("== eject", flush=True)
    win.plan = imagewriter.plan(win.lay, win.info, "/dev/sde")
    win.eject()
    t.ok(until(lambda: "can be removed" in win.status.text(), 5), "eject: %s" % win.status.text())
    t.ok("/dev/sde" not in items(), "the stick left the list")

    print("== Disk Management's menu", flush=True)
    os.environ["NFUA_COMMON_LEAVE"] = "return"
    qa2, dm = dmapp.build(2.0)
    dm.load_now()
    from PyQt6.QtWidgets import QMenu
    m = QMenu()
    dm.fill_menu(m, dm.lay.find("sdk"))
    acts = {a.text().replace("&", ""): a for a in m.actions() if not a.isSeparator()}
    t.ok("Write Image to Drive..." in acts and acts["Write Image to Drive..."].isEnabled(), "removable disk: entry enabled")
    acts["Write Image to Drive..."].trigger()
    t.ok(until(lambda: any("--to /dev/sdk" in x for x in fixture.log(F, "writer.log")), 3), "starts the writer with --to")
    m2 = QMenu()
    dm.fill_menu(m2, dm.lay.find("nvme0n1"))
    a2 = {a.text().replace("&", ""): a for a in m2.actions() if not a.isSeparator()}
    t.ok(not a2["Write Image to Drive..."].isEnabled() and "running system" in a2["Write Image to Drive..."].toolTip(),
         "system disk: greyed with the reason")
    dm.hide()
    t.eq(fixture.log(F, "traps.log"), [], "no disk tool trap fired")

else:
    print("== pictures", flush=True)

    def crop(name, widgets_):
        full = os.path.join(W, "full-%s.png" % PASS)
        if not hidden.shot(full):
            return False
        r = widgets_[0].frameGeometry()
        for w in widgets_[1:]:
            r = r.united(w.frameGeometry())
        QImage(full).copy(r.adjusted(-2, -2, 2, 2)).save(os.path.join(SHOTS, "usbwriter-%s-%s.png" % (PASS, name)))
        return True
    win.set_image(HYB)
    win.select_drive("/dev/sdj")
    win.sha_text.setText("9f2c4e1b7d0a5c3e8f6b2a4d1c9e7f0b3a5d8c2e6f1b4a7d9c0e3f5a8b2d6c1e")
    spin(400)
    t.ok(crop("ready", [win]), "picture: ready")
    win.bar.setValue(420)
    win.status.setText("Writing 1.68 GB of 4.00 GB · 31.2 MB/s · 1 min 14 s left")
    win.start_btn.setEnabled(False)
    win.close_btn.setText("Cancel")
    spin(300)
    t.ok(crop("writing", [win]), "picture: writing")
    win.bar.setValue(0)
    win.status.setText("Ready.")
    win.select_drive("/dev/sdk")
    win.start()
    confirm()
    win.confirm.move(win.x() + 40, win.y() + 120)
    win.confirm.typed.setText("Samsung")
    spin(500)
    t.ok(crop("confirm-typed", [win, win.confirm]), "picture: the red question with the typed model")
    win.confirm.reject()
    spin(100)
    bg = win.grab().toImage().pixelColor(4, win.height() - 4).name()
    t.ok((bg < "#808080") == (PASS == "dark"), "window background follows %s (%s)" % (PASS, bg))

BUS.stop()
testing.qt_exit(t, threads=[w for w in writerwin.WORKERS + dmapp.WORKERS if w.is_alive()])
