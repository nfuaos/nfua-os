"""The window on a private hidden screen (run through nfua_hidden), at scale 2, in a fenced fake
world with a stand-in gio: the device list, a phone's review page with groups and previews,
regrouping, naming a group, the options (delete-after needs a Yes), importing, "nothing new"
afterwards, the locked iPhone that is retried by itself, and the Claude-session gate.
Screenshots in shots/<page>-<dark|light>.png.

    gui_test.py dark|light
Never touches :0, the real home or a real device."""
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
PASS = sys.argv[1] if len(sys.argv) > 1 else "dark"
os.environ["NFUA_SHELL_THEME"] = PASS

from nfua_import import wire   # noqa: E402,F401
from nfua_import import safety   # noqa: E402
from nfua_common import scale, testing   # noqa: E402
import sandbox   # noqa: E402
from sandbox import IPHONE, PIXEL   # noqa: E402

testing.require_harness()
before = sandbox.fingerprint()
scale.qt_scaling_off("nfua-import")

from PyQt6.QtCore import QBuffer, QEventLoop, QIODevice, QTimer   # noqa: E402
from PyQt6.QtGui import QColor, QImage, QPainter   # noqa: E402
from PyQt6.QtWidgets import QApplication, QMessageBox   # noqa: E402
from nfua_common.qt import widgets   # noqa: E402

with widgets.plain_platform_theme():
    qapp = QApplication(["nfua-import"])


def real_jpeg():
    img = QImage(640, 480, QImage.Format.Format_RGB32)
    img.fill(QColor("#3a7bd5"))
    p = QPainter(img)
    p.fillRect(0, 300, 640, 180, QColor("#2e8b57"))
    p.setBrush(QColor("#ffd34e"))
    p.drawEllipse(460, 60, 110, 110)
    p.end()
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "JPEG", 80)
    return bytes(buf.data())


w = sandbox.World(jpeg_body=real_jpeg())
w.apply(NFUA_SHELL_THEME=PASS)
import tempfile   # noqa: E402
tempfile.tempdir = None

from nfua_common.testing.check import Checks   # noqa: E402
from nfua_common.testing import hidden   # noqa: E402
from nfua_import.ui import app as appmod   # noqa: E402

t = Checks("gui-" + PASS)
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=15.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(50)
    return bool(cond())


def shot(name, widget=None):
    spin(300)
    p = os.path.join(SHOTS, "%s-%s.png" % (name, PASS))
    hidden.shot(p, int((widget or win).winId()))
    return p


class Answers:
    """Answers every message box: Yes / No by `self.yes`, else OK; keeps the texts. Options
    dialogs are handled by the test itself (`self.dialog` callback)."""

    def __init__(self):
        self.yes, self.seen, self.dialog = False, [], None
        self.timer = QTimer()
        self.timer.timeout.connect(self.tick)
        self.timer.start(100)

    def tick(self):
        m = QApplication.activeModalWidget()
        if isinstance(m, QMessageBox) and m.isVisible():
            self.seen.append(m.text())
            b = m.button(QMessageBox.StandardButton.Yes if self.yes else QMessageBox.StandardButton.No) or \
                m.button(QMessageBox.StandardButton.Ok)
            if b:
                b.click()
            return
        if isinstance(m, appmod.OptionsDialog) and m.isVisible() and self.dialog:
            fn, self.dialog = self.dialog, None
            QTimer.singleShot(0, lambda: fn(m))     # not inside this timer: a nested box needs it


try:
    app, win = appmod.build(scale_factor=2)
    ans = Answers()
    win.show()
    t.ok(widgets.wait_painted(win, 5.0), "the window is painted")
    win.start("")
    t.ok(until(lambda: win.dev_list.count() == 4), "four devices listed", win.dev_list.count())
    t.eq(win.current_page(), "devices", "several devices: the list shows (nothing opens by itself)")
    t.ok("Pixel 7" in win.dev_list.item(0).text() or any("Pixel 7" in win.dev_list.item(i).text()
                                                         for i in range(win.dev_list.count())), "the phone's name")
    shot("devices")

    # ---- the phone ----
    win.open_spec(PIXEL)
    t.ok(until(lambda: win.current_page() == "review"), "the phone's review page", win.status())
    st = win.status()
    t.eq((st["items"], st["selected"], st["groups"]), (5, 5, 3), "5 items, all new and selected, 3 groups")
    t.ok("5 new items found on Pixel 7" in win.rev_head.text(), "heading", win.rev_head.text())
    t.ok(until(lambda: win.thumb_count >= 3), "previews of the photos (EXIF-free real JPEGs read in full)",
         win.thumb_count)
    shot("review")
    win.gap.setValue(1.0)
    t.ok(until(lambda: win.status()["groups"] == 4), "regroup at 1 hour: 4 groups")
    box = [b for b in win.boxes if len(b.g["bundles"]) == 2][0]
    box.name.setText("Hike")
    t.ok(box.folder.text().endswith("2026-11-01 Hike"), "the folder follows the group's name", box.folder.text())
    small = [b for b in win.boxes if len(b.g["bundles"]) == 1 and b.g["bundles"][0]["main"]["name"].endswith(".png")][0]
    small.tick.click()
    t.eq(win.status()["selected"], 4, "untick a group: 4 selected")
    t.ok(win.b_import.text().replace("&", "") == "Import 4", "the button counts", win.b_import.text())

    # options: delete after needs a Yes (we say No), the pattern preview
    def opts(dlg):
        spin(200)
        hidden.shot(os.path.join(SHOTS, "options-%s.png" % PASS), int(dlg.winId()))
        t.ok(not dlg.delete.isChecked(), "delete-after is off by default")
        dlg.delete.setChecked(True)
        dlg.pattern.setCurrentText("YYYY/YYYY-MM-DD Name")
        t.ok("Holiday" in dlg.example.text(), "the pattern example", dlg.example.text())
        dlg.check()                     # asks: Answers says No -> stays open
        t.ok(dlg.isVisible(), "No to the delete warning keeps the dialog open")
        dlg.delete.setChecked(False)
        dlg.check()
    ans.dialog = opts
    win.options()
    t.ok(any("Delete the imported items" in x for x in ans.seen), "the red delete warning asked", ans.seen)
    t.eq(win.s.get("pattern"), "YYYY/YYYY-MM-DD Name", "the pattern was saved")
    t.ok(box.folder.text().endswith("2026/2026-11-01 Hike"), "the groups show the new folders", box.folder.text())

    win.start_import()
    t.ok(until(lambda: win.current_page() == "done", 30), "import done", win.status())
    r = win.status().get("result", {})
    t.eq((r.get("imported"), r.get("failed"), r.get("deleted")), (4, 0, 0), "4 imported, nothing deleted")
    t.ok(os.path.isfile(os.path.join(w.pictures, "2026", "2026-11-01 Hike", "PXL_20261101_101500123.jpg")),
         "photo in Pictures/2026/2026-11-01 Hike")
    t.ok(os.path.isfile(os.path.join(w.videos, "2026", "2026-11-01", "PXL_20261101_120000000.mp4")),
         "the noon video (its own group at 1 hour) in Videos/2026/2026-11-01")
    t.ok(os.path.isfile(w.device_path(PIXEL, "Internal shared storage/DCIM/Camera/PXL_20261101_101500123.jpg")),
         "the phone keeps its files")
    t.ok("notify-send" in w.calls(), "notification sent")
    shot("done")

    win.open_spec(PIXEL)
    t.ok(until(lambda: win.current_page() == "review" and win.plan is not None), "the phone again")
    st = win.status()
    t.eq((st["items"], st["selected"]), (5, 1), "only the unticked screenshot is still new")
    win.select("none")
    t.ok(not win.b_import.isEnabled(), "nothing selected: Import is off")

    # ---- Browse... (the library's picker returns a str, "" when cancelled) + an exact gap ----
    from nfua_common.qt import filedialog as fdmod
    picked = os.path.join(w.pictures, "Chosen photos")
    os.makedirs(picked, exist_ok=True)
    asked = []

    def fake_qt(mode, **kw):            # the library's own test hook (a real QFileDialog waits for a person)
        asked.append((mode, kw.get("title"), kw.get("folder")))
        if fake_qt.cancel:
            return fdmod.Result(via="qt", cancelled=True)
        return fdmod.Result(paths=[picked], via="qt")
    fake_qt.cancel = False
    os.environ["NFUA_COMMON_FILEDIALOG"] = "qt"
    real_qt, fdmod.qt_dialog = fdmod.qt_dialog, fake_qt

    def browse_and_gap(dlg):
        spin(100)
        before_vid = dlg.vid.text()
        browse = [b for b in dlg.findChildren(appmod.QPushButton) if b.text() == "Browse..."]
        t.eq(len(browse), 2, "two Browse... buttons (photos, videos)")
        browse[0].click()
        t.eq(dlg.pic.text(), picked, "Photos Browse...: the chosen folder fills the field", (dlg.pic.text(), asked))
        t.ok(asked and asked[-1][0] == "folder" and "photos" in asked[-1][1], "a folder picker for photos", asked)
        t.ok(asked and asked[-1][2] and not asked[-1][2].startswith("~"), "it starts in a real folder (no ~)", asked)
        fake_qt.cancel = True
        browse[1].click()
        t.eq(dlg.vid.text(), before_vid, "Videos Browse... cancelled: the field stays as it was")
        t.ok(asked and asked[-1][0] == "folder" and "videos" in asked[-1][1], "a folder picker for videos", asked)
        fake_qt.cancel = False
        browse[1].click()
        t.eq(dlg.vid.text(), picked, "Videos Browse...: the chosen folder fills the field")
        dlg.pic.setText("")
        dlg.vid.setText("")
        dlg.gap.setValue(5.0)            # not one of the slider's steps (4 and 6 are)
        dlg.check()
    try:
        ans.dialog = browse_and_gap
        win.options()
    finally:
        fdmod.qt_dialog = real_qt
        os.environ.pop("NFUA_COMMON_FILEDIALOG", None)
    t.eq(len(asked), 3, "three pickers asked", asked)
    spin(600)                            # past the slider's regroup timer
    t.eq(win.gap.value(), 5.0, "the slider keeps 5 hours (no snap to 4 or 6)", win.gap.value())
    t.eq(float(win.s.get("gap_hours")), 5.0, "the window keeps gap_hours 5", win.s.get("gap_hours"))
    from nfua_import import settings as setmod
    t.eq(float(setmod.load().get("gap_hours")), 5.0, "gap_hours 5 is saved, not the slider's step",
         setmod.load().get("gap_hours"))
    t.ok("5 hours" in win.gap_text.text(), "the slider's text says 5 hours", win.gap_text.text())
    win.gap.setValue(5.0)
    win.regroup()
    t.eq(float(setmod.load().get("gap_hours")), 5.0, "a regroup keeps 5")
    win.gap.setValue(12.0)               # the --set gap_hours path: an exact step
    spin(600)
    t.eq(float(setmod.load().get("gap_hours")), 12.0, "a new value from code is saved as it is")
    win.gap.setValue(5.0)
    spin(600)
    i = appmod.GapSlider.step_for(5.0)
    appmod.QSlider.setValue(win.gap, i + 2)    # the user moves the handle: the step's value counts
    spin(600)
    t.eq(win.gap.value(), float(appmod.GAPS[i + 2]), "moved by hand: the step's value", win.gap.value())
    t.eq(float(setmod.load().get("gap_hours")), float(appmod.GAPS[i + 2]), "moved by hand: the step is saved")

    # ---- the locked iPhone, retried by itself ----
    w.iphone(locked=2, mounted=False)
    win.open_spec(IPHONE)
    t.ok(until(lambda: win.current_page() == "locked"), "a locked iPhone: the unlock page", win.status())
    t.eq(win.status()["message"], "Unlock your phone and tap Trust", "the message")
    shot("locked")
    t.ok(until(lambda: win.current_page() == "review", 20), "unlocked: it went on by itself", win.status())
    t.eq(win.status()["items"], 3, "the iPhone's three items")

    # ---- the Claude gate ----
    os.environ["CLAUDE_X"] = "1"
    win.show_gate()
    t.ok(win.banner.isVisible() and safety.GATE_TEXT in win.banner.text(), "the gate banner shows")
    shot("gate")
    win.start_import()
    t.eq(win.status()["message"], "refused", "Import refused")
    t.ok(not os.path.isdir(os.path.join(w.pictures, "2026", "2026-10-20")), "nothing copied from the iPhone")
    del os.environ["CLAUDE_X"]
    win.show_gate()
    t.ok(not win.banner.isVisible(), "the banner goes again")
    for marker in ("ANTIGRAVITY_AGENT", "AGY_SESSION"):
        os.environ[marker] = "1"
        try:
            win.show_gate()
            t.ok(win.banner.isVisible(), "gate banner shows under %s" % marker)
        finally:
            os.environ.pop(marker, None)
    win.show_gate()
    win.back_to_devices()
    t.eq(win.current_page(), "devices", "Back to the device list")
finally:
    try:
        win.leaving = True
        win.close()
    except Exception:
        pass
    w.close()
t.eq(sandbox.fingerprint(), before, "the real state, Pictures and Videos are unchanged")
testing.qt_exit(t)
