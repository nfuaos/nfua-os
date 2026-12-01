"""Dark / light mode (shell theme-mode contract, key "apps") on a private hidden
screen with the stand-in machine.

  theme_test.py light   the light look pinned (NFUA_SHELL_THEME=light): colours, contrast,
                        glyphs and chevrons drawn and visible, screenshot shots/devmgr-light.png
  theme_test.py file    the mode from a PRIVATE theme file (NFUA_SHELL_THEME empty,
                        NFUA_SHELL_THEME_FILE in the work folder) changed while the window and a
                        Properties dialog are open: both change at once, the tree keeps its state;
                        screenshot shots/devmgr-dark.png before the change.
Never writes the user's theme file."""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
PASS = sys.argv[1] if len(sys.argv) > 1 else "light"

import fixture   # noqa: E402
import wire   # noqa: E402,F401  (finds the library)

W = os.environ["W"]
ROOT = fixture.build(os.path.join(W, "root-theme"))
EVENTS = os.path.join(W, "udev-events-theme")
open(EVENTS, "w").close()
os.environ["NFUA_DEVMGR_ROOT"] = ROOT
os.environ["NFUA_DEVMGR_MONITOR"] = "tail -n 0 -F %s" % EVENTS
os.environ["NFUA_DEVMGR_SERVER"] = os.path.join(W, "devmgr-theme.sock")
THEME = os.path.join(W, "theme.json")
if PASS == "file":
    with open(THEME, "w") as f:
        json.dump({"apps": "dark", "shell": "dark"}, f)
    os.environ["NFUA_SHELL_THEME"] = ""
    os.environ["NFUA_SHELL_THEME_FILE"] = THEME
else:
    os.environ["NFUA_SHELL_THEME"] = "light"

from nfua_common import paths, scale, theme   # noqa: E402
REAL = paths.shell_file("theme.json")
scale.qt_scaling_off(wire.APP)

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtGui import QColor   # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel   # noqa: E402

from nfua_common.testing.check import Checks   # noqa: E402

import app   # noqa: E402
import icons   # noqa: E402
import look   # noqa: E402

t = Checks("theme-" + PASS)
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)
real_before = os.path.exists(REAL) and open(REAL, "rb").read()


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


def colours_of(img):
    return {img.pixel(x, y) for x in range(img.width()) for y in range(img.height())}


def ink(img, bg):
    """Pixels of an image that differ clearly from the background colour bg (#rrggbb)."""
    b = QColor(bg)
    n = 0
    for x in range(img.width()):
        for y in range(img.height()):
            c = img.pixelColor(x, y)
            if c.alpha() < 60:
                continue
            if abs(c.red() - b.red()) + abs(c.green() - b.green()) + abs(c.blue() - b.blue()) > 90:
                n += 1
    return n


def strong(img, bg):
    """Pixels of an image that stand out from bg with a contrast ratio >= 3 (non-text contrast)."""
    n = 0
    for x in range(img.width()):
        for y in range(img.height()):
            c = img.pixelColor(x, y)
            if c.alpha() >= 128 and theme.contrast(c.name(), bg) >= 3.0:
                n += 1
    return n


def check_look(mode):
    c = look.C
    t.eq(look.MODE["now"], mode, "%s: the look in force is %s" % (PASS, mode))
    t.eq(win.status()["theme"], mode, "%s: --status says theme %s" % (PASS, mode))
    t.eq(win.status()["theme_which"], "apps", "%s: --status names the key apps" % PASS)
    want = theme.LIGHT if mode == "light" else theme.DARK
    t.eq(c["window"], want["window"], "%s: window colour from the library table" % mode)
    if mode == "light":
        t.eq(c["tree"], "#ffffff", "light: white tree")
    for fg, bg, what in (("tree_text", "tree", "tree text"), ("text", "window", "menu / toolbar text"),
                         ("text", "dialog", "dialog text"), ("field_text", "field", "field text"),
                         ("tree_sel_text", "tree_sel", "selected row"),
                         ("text_dim", "window", "status bar text"),
                         ("disabled_text", "dialog", "greyed label")):
        r = theme.contrast(c[fg], c[bg])
        if mode == "dark" and fg in ("tree_sel_text", "disabled_text"):
            continue            # today's dark look, unchanged by contract (accent row, greyed text)
        t.ok(r >= 4.5, "%s: %s contrast %.1f >= 4.5" % (mode, what, r))
    qss = QApplication.instance().styleSheet()
    t.ok(("background:%s" % c["tree"]) in qss, "%s: style sheet carries the tree colour" % mode)
    t.ok(("branch-closed-%s.png" % mode) in qss, "%s: chevrons of this mode in the style sheet" % mode)
    ic = win.look.px(16)
    for key in ("back", "properties", "help", "scan", "update", "uninstall"):
        x = win.tb_actions[key]
        img = x.icon().pixmap(ic, ic).toImage()
        t.ok(len(colours_of(img)) > 1, "%s: glyph %s is not one flat colour" % (mode, key))
        if x.isEnabled():
            t.ok(ink(img, c["window"]) >= 6, "%s: glyph %s visible on the toolbar" % (mode, key))
    from PyQt6.QtGui import QImage
    for name in ("closed", "open"):
        from nfua_common import paths as npaths
        p = npaths.cache_dir(wire.FILES, "img-%d" % ic, "branch-%s-%s.png" % (name, mode))
        img = QImage(p)
        t.ok(not img.isNull() and ink(img, c["tree"]) >= 3, "%s: %s chevron visible on the tree" % (mode, name))
    # X4: every category icon (the bare USB trident too) stands out from the tree in this mode,
    # also right after a live switch (no icon left in the other mode's ink)
    root = win.tree.topLevelItem(0)
    for i in range(root.childCount()):
        it = root.child(i)
        img = it.icon(0).pixmap(ic, ic).toImage()
        t.ok(strong(img, c["tree"]) >= 12, "%s: %s icon visible on the tree (%d px)" % (mode, it.text(0), strong(img, c["tree"])))
    usb = win.find_item(lambda it: it.text(0) == "Universal Serial Bus controllers")
    t.ok(usb is not None and usb.childCount() > 0, "%s: the USB category is there" % mode)
    for i in range(usb.childCount()):
        img = usb.child(i).icon(0).pixmap(ic, ic).toImage()
        t.ok(strong(img, c["tree"]) >= 12, "%s: USB row %s visible" % (mode, usb.child(i).text(0)))
    heads = [(dlg, lab) for dlg in win.dialogs.values() for lab in dlg.findChildren(QLabel, "devmgr_header_icon")
             if lab.isVisible()]          # the current tab of each dialog
    if win.dialogs:
        t.ok(len(heads) == len(win.dialogs), "%s: each open dialog shows a header icon" % mode)
    from PyQt6.QtCore import QPoint
    for dlg, lab in heads:
        img = lab.pixmap().toImage()
        at = lab.mapTo(dlg, QPoint(0, 0))
        bg = dlg.grab().toImage().pixelColor(at.x(), at.y()).name()    # what the dialog paints behind it
        opaque = sum(1 for x in range(img.width()) for y in range(img.height()) if img.pixelColor(x, y).alpha() >= 128)
        n = strong(img, bg)
        t.ok(n >= max(12, opaque // 3), "%s: dialog header icon visible on %s (%d of %d px)" % (mode, bg, n, opaque))
    shot = win.grab().toImage()
    tree_pt = win.tree.mapTo(win, win.tree.rect().bottomRight())
    px = shot.pixelColor(tree_pt.x() - win.look.px(30), tree_pt.y() - win.look.px(10)).name()
    t.eq(px, c["tree"], "%s: the tree is painted in the tree colour" % mode)
    return shot


qa, win = app.build()
win.load_now()
win.show()
win.start_monitor()
t.ok(until(lambda: win.isVisible()), "window up")
cat = win.find_item(lambda it: it.text(0) == "Display adapters")


def s_light():
    t.eq(theme.mode("apps"), "light", "light pinned through NFUA_SHELL_THEME")
    cat.setExpanded(True)
    win.tree.setCurrentItem(cat.child(0))
    spin(200)
    shot = check_look("light")
    t.ok(shot.save(os.path.join(SHOTS, "devmgr-light.png")), "screenshot light saved")
    r = app.find_and_open(win, cat.child(0).text(0))
    t.ok(r.startswith("OK") and until(lambda: len(win.dialogs) == 1, 3), "Properties dialog opens")
    dlg = list(win.dialogs.values())[0]
    spin(200)
    t.ok(dlg.grab().save(os.path.join(SHOTS, "devmgr-light-properties.png")), "screenshot light dialog saved")
    t.eq(dlg.palette().color(dlg.backgroundRole()).name(), look.C["dialog_strip"], "dialog light")
    dlg.close()


def s_file():
    t.eq(theme.mode("apps"), "dark", "dark from the private file")
    cat.setExpanded(True)
    win.tree.setCurrentItem(cat.child(0))
    spin(200)
    shot = check_look("dark")
    t.ok(shot.save(os.path.join(SHOTS, "devmgr-dark.png")), "screenshot dark saved")
    r = app.find_and_open(win, cat.child(0).text(0))
    t.ok(r.startswith("OK") and until(lambda: len(win.dialogs) == 1, 3), "Properties dialog opens")
    dlg = list(win.dialogs.values())[0]
    r = app.find_and_open(win, "Generic USB Hub")       # a USB glyph in a dialog header too (X4)
    t.ok(r.startswith("OK") and until(lambda: len(win.dialogs) == 2, 3), "USB hub Properties opens")
    dlg_usb = [x for x in win.dialogs.values() if x is not dlg][0]
    win.tree.setCurrentItem(win.find_item(lambda it: it.text(0) == cat.child(0).text(0)))
    sel = win.tree.currentItem().text(0)
    expanded = [it.text(0) for it in [win.tree.topLevelItem(0)] + [win.tree.topLevelItem(0).child(i)
                for i in range(win.tree.topLevelItem(0).childCount())] if it.isExpanded()]
    for m in ("light", "dark", "light"):
        with open(THEME, "w") as f:
            json.dump({"apps": m, "shell": "dark"}, f)
        t.ok(until(lambda: look.MODE["now"] == m, 5), "file -> %s: the open window follows" % m)
        spin(150)
        check_look(m)
        t.ok(dlg.isVisible() and len(win.dialogs) == 2, "file -> %s: the Properties dialogs stay open" % m)
        t.eq(dlg.palette().color(dlg.backgroundRole()).name(), look.C["dialog_strip"],
             "file -> %s: the dialog changed with it" % m)
        t.eq(win.tree.currentItem().text(0), sel, "file -> %s: selection kept" % m)
        now = [it.text(0) for it in [win.tree.topLevelItem(0)] + [win.tree.topLevelItem(0).child(i)
               for i in range(win.tree.topLevelItem(0).childCount())] if it.isExpanded()]
        t.eq(now, expanded, "file -> %s: open branches kept" % m)
    with open(THEME, "w") as f:
        f.write("{broken")
    t.ok(until(lambda: look.MODE["now"] == "dark", 5), "a broken file means dark")
    dlg_usb.close()
    dlg.close()


t.section(s_light if PASS == "light" else s_file, "section %s ran to the end" % PASS)
win.close()
spin(100)
real_after = os.path.exists(REAL) and open(REAL, "rb").read()
t.eq(real_after, real_before, "the real theme.json untouched")
from nfua_common.qt import leave   # noqa: E402
sys.exit(leave.leave(t.finish()))   # no Qt teardown at exit (it crashed once in a while)
