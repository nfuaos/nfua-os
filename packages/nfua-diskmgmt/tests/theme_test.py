"""Dark / light mode (contract notes/theme-mode.md in the shell notes, key "apps") on a private hidden
screen with THIS PC's stand-in layout at 200 %, and the pictures for the report.

  theme_test.py dark    dark pinned (NFUA_SHELL_THEME=dark): colours, pictures shots/diskmgmt-dark*.png
  theme_test.py light   light pinned: colours, pictures shots/diskmgmt-light*.png
  theme_test.py file    the mode from a PRIVATE theme file changed while the window and a
                        Properties dialog are open: both follow at once, the selection stays.
Never writes the shell's theme.json."""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
PASS = sys.argv[1] if len(sys.argv) > 1 else "dark"
W = os.environ["W"]
REGION = os.path.join(W, "region.json")
with open(REGION, "w") as f:
    json.dump({"numbers": "en_US", "dates": "en_US"}, f)
os.environ["NFUA_SHELL_REGION"] = ""
os.environ["NFUA_SHELL_REGION_FILE"] = REGION
THEME = os.path.join(W, "theme.json")
if PASS == "file":
    with open(THEME, "w") as f:
        json.dump({"apps": "dark", "shell": "dark"}, f)
    os.environ["NFUA_SHELL_THEME"] = ""
    os.environ["NFUA_SHELL_THEME_FILE"] = THEME
else:
    os.environ["NFUA_SHELL_THEME"] = PASS

import wire      # noqa: E402,F401
import fixture   # noqa: E402
F = fixture.setup(os.path.join(W, "fake-" + PASS), "thispc")
BUS = fixture.Bus(F)
os.environ["NFUA_DISKMGMT_SERVER"] = os.path.join(W, "theme-%s.sock" % PASS)

from nfua_common import scale   # noqa: E402
scale.qt_scaling_off("nfua-diskmgmt")

from PyQt6.QtCore import QEventLoop, QPoint, QRect, QTimer   # noqa: E402
from PyQt6.QtGui import QColor, QImage, QPainter   # noqa: E402

from nfua_common.testing import hidden   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import app   # noqa: E402
import dialogs   # noqa: E402
import look as looks   # noqa: E402

t = Checks("theme-" + PASS)
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)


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
win.resize(1720, 1300)
win.move(60, 60)
win.show()
until(lambda: win.isVisible(), 3)
spin(500)


def pixel(widget, x, y):
    return widget.grab().toImage().pixelColor(x, y).name()


def screen_crop(path, rect):
    """A picture of the hidden screen (with the window manager's frame), cut to `rect`."""
    full = os.path.join(W, "full.png")
    if not hidden.shot(full):
        return False
    img = QImage(full)
    img.copy(rect).save(path)
    return True


def frame_rect(extra=()):
    r = win.frameGeometry()
    for w in extra:
        r = r.united(w.frameGeometry())
    return r.adjusted(-2, -2, 2, 2)


def colours():
    c = looks.C
    t.eq(looks.MODE["now"], PASS, "mode in force")
    t.eq(win.status()["theme"], PASS, "--status reports the mode")
    m = win.map
    r = m.rect_of("sda")
    t.eq(pixel(m, r.x() + r.width() - 6, r.y() + r.height() - 6), QColor(c["head_bg"]).name(), "disk header colour")
    r = m.rect_of("sda2")
    t.eq(pixel(m, r.x() + r.width() // 2, r.y() + 4), QColor(c["band_primary"]).name(), "primary partition band")
    t.eq(pixel(m, r.right() - 8, r.bottom() - 6), QColor(c["part_bg"]).name(), "partition box")
    t.eq(QColor(c["map_bg"]).name(), "#ffffff" if PASS == "light" else "#191919", "map background value")
    t.ok(c["list"] in qa.styleSheet(), "list colour in the style sheet")


def tip_for(menu, act):
    from PyQt6.QtWidgets import QToolTip
    menu.setActiveAction(act)
    g = menu.actionGeometry(act)
    QToolTip.showText(menu.mapToGlobal(g.center() + QPoint(g.width() // 4, g.height())), act.toolTip(), menu)
    spin(400)
    return [w for w in qa.topLevelWidgets() if w.inherits("QTipLabel") and w.isVisible()]


def shoot_dialog(name, dlg, extra=()):
    dlg.move(win.x() + 160, win.y() + 120)
    spin(500)
    rect = dlg.frameGeometry()
    for w in extra:
        rect = rect.united(w.frameGeometry())
    return screen_crop(os.path.join(SHOTS, "diskmgmt-%s-%s.png" % (PASS, name)), rect.adjusted(-2, -2, 2, 2))


def wait_confirm(n):
    return until(lambda: len(win.confirms) > n, 15)


def pictures():
    p = "diskmgmt-" + PASS
    win.select("sdd2")                          # the Linux clone, hatched in the map
    win.volume_list.setFocus()
    spin(300)
    t.ok(screen_crop(os.path.join(SHOTS, p + ".png"), frame_rect()), "picture of the window")
    # A: Delete on the system disk's system volume, greyed with the classic wording
    win.select("nvme0n1p2")
    r = win.map.rect_of("nvme0n1p2")
    m = win.popup_menu(None, win.map.mapToGlobal(r.center() - QPoint(r.width() // 4, 0)))
    until(lambda: m.isVisible(), 2)
    spin(300)
    acts = [a for a in m.actions() if not a.isSeparator()]
    act = next(a for a in acts if a.text() == "&Delete Volume...")
    tips = tip_for(m, act)
    t.ok(tips and act.statusTip() == "You cannot delete the system partition: Linux runs from it.", "A: the classic refusal as tooltip")
    t.ok(screen_crop(os.path.join(SHOTS, p + "-a-system-delete.png"), frame_rect([m] + tips)), "picture: A, Delete on the system disk")
    m.close()
    spin(100)
    # C: Format Torrent: the Format dialog, then the usual question
    win.change("format", "sda2")
    fd = win.param_dialog
    t.ok(shoot_dialog("c-format-dialog", fd), "picture: Format G:")
    n = len(win.confirms)
    fd.ok.click()
    t.ok(wait_confirm(n), "C: the usual question")
    box = win.confirms[-1][1]
    t.ok(shoot_dialog("c-format-question", box), "picture: C, the format question")
    box.done(app.QMessageBox.StandardButton.No)
    spin(200)
    # B: Delete the clone volume, naming the backup
    n = len(win.confirms)
    win.change("delete", "sdd2")
    t.ok(wait_confirm(n), "B: the red confirmation")
    b = win.confirms[-1][1]
    b.typed.setText("kubuntu_q")
    b.t0 = time.monotonic() - 2.2             # the picture shows the countdown at 3
    b.check()
    t.ok(isinstance(b, dialogs.ConfirmB) and "backups" in " ".join(w for w in b.plan.warnings), "B names backups")
    t.ok(shoot_dialog("b-clone-delete", b), "picture: B, Delete linux_clone")
    b.reject()
    spin(200)
    # Shrink Torrent
    win.change("shrink", "sda2")
    t.ok(until(lambda: isinstance(getattr(win, "param_dialog", None), dialogs.ShrinkDialog), 15), "Shrink dialog")
    sd = win.param_dialog
    sd.amount.setValue(1024 * 1024)
    t.ok(shoot_dialog("shrink", sd), "picture: Shrink G:")
    sd.reject()
    spin(150)
    # Change Drive Letter and Paths for Torrent, with Add open
    win.change("paths", "sda2")
    t.ok(until(lambda: isinstance(getattr(win, "param_dialog", None), dialogs.PathsDialog), 15), "paths dialog")
    pd = win.param_dialog
    pd.move(win.x() + 160, win.y() + 120)
    spin(200)
    pd.list.setCurrentRow(0)
    ad = pd.do_change()
    ad.letters.setCurrentText("K")
    ad.move(pd.x() + pd.width() // 2, pd.y() + pd.height() - 40)
    t.ok(shoot_dialog("paths", pd, [ad]), "picture: Change Drive Letter and Paths")
    ad.reject()
    pd.reject()
    spin(150)
    # the existing ones: Torrent's Properties and the clone disk's Health tab
    dlg = win.open_properties("sda2")
    dlg.move(win.x() + 200, win.y() + 160)
    spin(400)
    t.ok(screen_crop(os.path.join(SHOTS, p + "-properties.png"), dlg.frameGeometry().adjusted(-2, -2, 2, 2)),
         "picture of Torrent's Properties")
    dlg.close()
    dd = win.open_properties("sdd")
    dd.move(win.x() + 200, win.y() + 160)
    dd.tabs.setCurrentIndex(2)
    spin(400)
    t.ok(screen_crop(os.path.join(SHOTS, p + "-disk-health.png"), dd.frameGeometry().adjusted(-2, -2, 2, 2)),
         "picture of the clone disk's Health tab")
    dd.close()
    spin(100)
    t.eq(fixture.calls(F), [], "pictures: nothing was sent to udisks")


def live_switch():
    win.select("sdb1")
    dlg = win.open_properties("sdb1")
    spin(200)
    t.eq(looks.MODE["now"], "dark", "starts dark from the file")
    with open(THEME, "w") as f:
        json.dump({"apps": "light", "shell": "dark"}, f)
    t.ok(until(lambda: looks.MODE["now"] == "light", 5), "follows the file to light")
    spin(200)
    m = win.map
    r = m.rect_of("sda2")
    t.eq(pixel(m, r.right() - 8, r.bottom() - 6), "#ffffff", "map repainted light")
    t.eq(win.sel, "sdb1", "selection kept")
    t.ok(dlg.isVisible(), "dialog still open")
    t.eq(dlg.grab().toImage().pixelColor(4, dlg.height() // 2).name(), QColor(looks.C["dialog_strip"]).name(),
         "dialog follows")
    with open(THEME, "w") as f:
        json.dump({"apps": "dark", "shell": "light"}, f)
    t.ok(until(lambda: looks.MODE["now"] == "dark", 5), "and back to dark (apps key only)")
    dlg.close()


if PASS == "file":
    t.section(live_switch)
else:
    t.section(colours)
    t.section(pictures)
t.eq(fixture.log(F, "traps.log"), [], "no disk tool reached")
win.close()
BUS.stop()
spin(100)
from nfua_common import testing   # noqa: E402
testing.qt_exit(t, threads=[w for w in app.WORKERS if w.is_alive()])
