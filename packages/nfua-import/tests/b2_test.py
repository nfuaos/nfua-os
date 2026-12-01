"""Wave B2 checks of the window on a private hidden 1366x768 screen at 100 % (run through
nfua_hidden --screen 1366x768 --scale 1), in the fenced fake world with a stand-in gio:

* X3: the Options' "Import photos to:" / "Import videos to:" labels have their field as buddy and
  their own access keys (both were "&to:" on a row layout, so Qt set no buddy and Alt+T did
  nothing), every page and the Options have one control per access key, a label without a buddy
  draws a '&' (a device's or a folder's name) as typed;
* X2: no brand names in the window's own texts (device hint, locked page, kinds);
* X4: a live Dark -> Light switch tints the device icons, the previews still waiting for their
  photo and the done mark again (they kept the old mode's colours);
* X5: the window, its pages and the Options fit a 1366x768 screen at 100 %.

    b2_test.py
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
os.environ["NFUA_SHELL_THEME"] = "dark"

from nfua_import import wire   # noqa: E402,F401
from nfua_common import scale, testing   # noqa: E402
import sandbox   # noqa: E402
from sandbox import PIXEL   # noqa: E402

testing.require_harness()
before = sandbox.fingerprint()
scale.qt_scaling_off("nfua-import")

from PyQt6.QtCore import QEventLoop, QPoint, QRect, Qt, QTimer   # noqa: E402
from PyQt6.QtGui import QGuiApplication   # noqa: E402
from PyQt6.QtWidgets import QAbstractButton, QApplication, QLabel, QMessageBox   # noqa: E402
from nfua_common.qt import accesskeys, widgets   # noqa: E402

with widgets.plain_platform_theme():
    qapp = QApplication(["nfua-import"])

w = sandbox.World()
w.apply(NFUA_SHELL_THEME="dark")
import tempfile   # noqa: E402
tempfile.tempdir = None

from nfua_common.testing.check import Checks   # noqa: E402
from nfua_import import devices   # noqa: E402
from nfua_import.ui import app as appmod   # noqa: E402

t = Checks("b2")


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


def keys_of(widgets_):
    out = []
    for x in widgets_:
        if not x.isVisibleTo(x.window()):
            continue
        if isinstance(x, QLabel) and x.buddy() is None:
            continue
        k = x.text().replace("&&", "")
        i = k.find("&")
        if i >= 0 and i + 1 < len(k):
            out.append((k[i + 1].lower(), x.text()))
    return out


def dups(widgets_):
    seen, bad = {}, []
    for k, txt in keys_of(widgets_):
        if k in seen and seen[k] != txt:
            bad.append((k, seen[k], txt))
        seen.setdefault(k, txt)
    return bad, sorted(seen)


def look_same(a, b):
    la, lb = QLabel(a), QLabel(b)
    for lab in (la, lb):
        lab.setTextFormat(Qt.TextFormat.PlainText)
        lab.resize(200, 30)
    return la.grab().toImage() == lb.grab().toImage()


try:
    app, win = appmod.build(scale_factor=1)
    win.show()
    t.ok(widgets.wait_painted(win, 5.0), "the window is painted")
    win.start("")
    t.ok(until(lambda: win.dev_list.count() == 4), "four devices listed", win.dev_list.count())

    # ---- X2 ----
    own = " ".join([win.dev_hint.text(), devices.LOCKED_TEXT, devices.LOCKED_MORE] + list(devices.KIND_TEXT.values()))
    bad = [b for b in ("iPhone", "Android", "Apple", "Google") if b in own]
    t.eq(bad, [], "no brand names in the window's own texts")
    t.eq(devices.LOCKED_TEXT, "Unlock your phone and tap Trust", "the locked page's heading")

    # ---- X3: a label without a buddy ----
    t.ok(not look_same("Tom & Jerry", "Tom  Jerry"), "a label without a buddy draws its '&' (the library style hid it)")
    t.eq(win.rev_head.textFormat(), Qt.TextFormat.PlainText, "headings with a device's name are plain text")

    # ---- X5 + X3 on the device page ----
    avail = QGuiApplication.primaryScreen().availableGeometry()
    t.eq((QGuiApplication.primaryScreen().geometry().width(), QGuiApplication.primaryScreen().geometry().height()),
         (1366, 768), "the hidden screen is 1366x768")
    spin(300)
    fg = win.frameGeometry()
    t.ok(avail.contains(fg), "the window opens inside the work area (%s in %s)" % (fg, avail))
    ms = win.minimumSizeHint()
    t.ok(ms.width() <= avail.width() and ms.height() <= avail.height(),
         "its smallest size fits the screen (%dx%d)" % (ms.width(), ms.height()))

    def page_fits(name):
        page = win.pages[name]
        r = QRect(page.mapTo(win, QPoint(0, 0)), page.size())
        t.ok(QRect(0, 0, win.width(), win.height()).contains(r), "%s page inside the window" % name)
        for b in page.findChildren(QAbstractButton):
            if b.isVisibleTo(win):
                br = QRect(b.mapTo(page, QPoint(0, 0)), b.size())
                t.ok(page.rect().contains(br), "%s: %r not cut off" % (name, accesskeys.plain(b.text()) or "(tick)"))
        bad, keys = dups(page.findChildren(QAbstractButton) + page.findChildren(QLabel))
        t.eq(bad, [], "%s: one control per access key (%s)" % (name, ", ".join(keys)))

    page_fits("devices")

    # ---- X4: the device icons follow a live switch ----
    it = win.dev_list.item(0)
    dark_icon = it.icon().pixmap(32, 32).toImage()
    f = app._import_follow
    f.set_pin("light")
    f.apply(True)
    spin(200)
    light_icon = win.dev_list.item(0).icon().pixmap(32, 32).toImage()
    t.ok(dark_icon != light_icon, "a device's icon is tinted again for Light")
    f.set_pin("dark")
    f.apply(True)
    spin(200)
    t.ok(win.dev_list.item(0).icon().pixmap(32, 32).toImage() == dark_icon, "and back for Dark")

    # ---- the review page ----
    win.open_spec(PIXEL)
    t.ok(until(lambda: win.current_page() == "review"), "the phone's review page", win.status())
    spin(300)
    page_fits("review")
    waiting = [(box, it) for box in win.boxes for it, _b in box.items.values()
               if getattr(appmod, "ROLE_TINT", None) is None or it.data(appmod.ROLE_TINT)]
    if waiting:
        box, it = waiting[0]
        before_img = it.icon().pixmap(96, 96).toImage()
        f.set_pin("light")
        f.apply(True)
        spin(200)
        t.ok(it.icon().pixmap(96, 96).toImage() != before_img, "a preview still waiting for its photo is tinted again")
        f.set_pin("dark")
        f.apply(True)
        spin(200)
    else:
        t.ok(True, "(every preview already has its photo)")

    # ---- the Options ----
    seen = {}

    def opts(dlg):
        spin(200)
        seen["fits"] = avail.contains(dlg.frameGeometry())
        seen["size"] = dlg.frameGeometry()
        labs = getattr(dlg, "field_labels", None) or {k: QLabel() for k in ("Photos", "Videos")}
        seen["buddies"] = (labs["Photos"].buddy() is dlg.pic, labs["Videos"].buddy() is dlg.vid)
        seen["texts"] = (labs["Photos"].text(), labs["Videos"].text())
        seen["dups"] = dups(dlg.findChildren(QAbstractButton) + dlg.findChildren(QLabel))
        dlg.activateWindow()
        dlg.pattern.setFocus()
        spin(50)
        from PyQt6.QtTest import QTest
        QTest.keyClick(dlg, Qt.Key.Key_V, Qt.KeyboardModifier.AltModifier)
        spin(100)
        seen["alt_v"] = QApplication.focusWidget() is dlg.vid
        QTest.keyClick(dlg, Qt.Key.Key_P, Qt.KeyboardModifier.AltModifier)
        spin(100)
        seen["alt_p"] = QApplication.focusWidget() is dlg.pic
        dlg.reject()

    def watch():
        m = QApplication.activeModalWidget()
        if isinstance(m, appmod.OptionsDialog) and m.isVisible() and not seen:
            seen["started"] = True
            QTimer.singleShot(0, lambda: opts(m))
        elif isinstance(m, QMessageBox):
            m.reject()
    timer = QTimer()
    timer.timeout.connect(watch)
    timer.start(100)
    win.options()
    timer.stop()
    t.eq(seen.get("buddies"), (True, True), "the two folder labels have their fields as buddies")
    t.eq(seen.get("texts"), ("Import &photos to:", "Import &videos to:"), "with their own access keys")
    t.eq((seen.get("alt_p"), seen.get("alt_v")), (True, True), "Alt+P / Alt+V move to the photos / videos field")
    t.eq((seen.get("dups") or ([None], []))[0], [], "the Options: one control per access key (%s)"
         % ", ".join((seen.get("dups") or ([], []))[1]))
    t.ok(seen.get("fits"), "the Options fit the work area (%s)" % seen.get("size"))

    # ---- the done mark follows a live switch ----
    win.start_import()
    t.ok(until(lambda: win.current_page() == "done", 30), "import done", win.status())
    spin(200)
    page_fits("done")
    mark = win.done_icon.pixmap().toImage()
    f.set_pin("light")
    f.apply(True)
    spin(200)
    t.ok(not win.done_icon.pixmap().isNull() and win.done_icon.pixmap().toImage() != mark,
         "the done mark is tinted with Light's green")
    f.set_pin("follow")
    f.apply(True)
    win.leaving = True
    win.close()
finally:
    w.close()
t.eq(sandbox.fingerprint(), before, "the real settings and Pictures / Videos are unchanged")
testing.qt_exit(t)
