#!/usr/bin/env python3
"""Pixel checks of the icons and drop-down arrows under the REAL session's font settings (the
user's ~/.config/fontconfig/fonts.conf, copied read-only into the sandbox: antialiasing off,
hinting on, 200 %). The other hidden tests run with smooth fonts, which hid two bugs
(2026-11-15): an icon cut off at the top and a drop-down arrow drawn on the box's border.

  every icon     the painted pixels lie inside the icon's cell with at least 1 pixel to spare
  every drop-down  a whole chevron is painted inside the box (border + 2 px away from it), and
                   the border itself is one unbroken colour
for the main window (home tiles, page list, every page) and the classic windows (System, Mouse
Properties).  look_test.py [before|after]  also saves crops as shots/look-<tag>-*.png."""
import os
import pwd
import shutil
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
TAG = sys.argv[1] if len(sys.argv) > 1 else ""
real_conf = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".config", "fontconfig", "fonts.conf")
cfg = os.environ.get("XDG_CONFIG_HOME") or os.environ["HOME"] + "/.config"
REAL_FONTS = os.path.isfile(real_conf)
if REAL_FONTS:                                    # before Qt starts
    os.makedirs(cfg + "/fontconfig", exist_ok=True)
    shutil.copyfile(real_conf, cfg + "/fontconfig/fonts.conf")
import fixtures  # noqa: E402
fixtures.seed(W)
os.environ.update(fixtures.seed_storage(W))
fixtures.seed_mouse(W)
from PyQt6.QtCore import QRect  # noqa: E402
from PyQt6.QtGui import QColor  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QComboBox  # noqa: E402
import app as appmod  # noqa: E402
import controls  # noqa: E402
import pages  # noqa: E402

fails, checks = 0, 0
saved = set()


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def far(c1, c2, by=40):
    return abs(c1.red() - c2.red()) + abs(c1.green() - c2.green()) + abs(c1.blue() - c2.blue()) > by


def ink_box(img, rect, background):
    """(left, top, right, bottom, count) of the pixels in rect that differ from the background."""
    x0, y0, x1, y1, n = None, None, None, None, 0
    for y in range(rect.top(), rect.bottom() + 1):
        for x in range(rect.left(), rect.right() + 1):
            if far(img.pixelColor(x, y), background):
                n += 1
                x0 = x if x0 is None else min(x0, x)
                x1 = x if x1 is None else max(x1, x)
                y0 = y if y0 is None else min(y0, y)
                y1 = y if y1 is None else max(y1, y)
    return x0, y0, x1, y1, n


def crop(widget, name, around=12):
    """A crop of the widget with some of its surroundings, from its window."""
    if not TAG or name in saved:
        return
    saved.add(name)
    win = widget.window()
    p = widget.mapTo(win, widget.rect().topLeft())
    r = QRect(p.x() - around, p.y() - around, min(widget.width(), 90) + 2 * around, widget.height() + 2 * around)
    if widget.width() > 90:                       # a drop-down: its right end
        r.moveLeft(p.x() + widget.width() - 90 - around)
    os.makedirs(os.path.join(ROOT, "shots"), exist_ok=True)
    win.grab(r).save(os.path.join(ROOT, "shots", "look-%s-%s.png" % (TAG, name)))


def check_icon(g, where):
    img = g.window().grab(QRect(g.mapTo(g.window(), g.rect().topLeft()), g.size())).toImage()
    bg = img.pixelColor(0, 0)
    x0, y0, x1, y1, n = ink_box(img, img.rect(), bg)
    ok = n > 0 and x0 >= 1 and y0 >= 1 and x1 <= img.width() - 2 and y1 <= img.height() - 2
    check("icon inside its cell: %s" % where, ok, "ink %s in %dx%d" % ((x0, y0, x1, y1), img.width(), img.height()))
    return ok


def check_combo(c, where):
    img = c.grab().toImage()
    d = img.devicePixelRatio()
    w, h = img.width(), img.height()
    border = max(1, int(round(controls.border_width(c) * d)))
    edge = img.pixelColor(w - 1, h // 2)
    inside = img.pixelColor(int(w - 34 * d), int(h - border - 2))          # the box's own fill
    ring_ok = all(not far(img.pixelColor(w - 1 - b, y), edge, 24) for b in range(border) for y in range(border, h - border)) and \
        all(not far(img.pixelColor(x, y), edge, 24) for x in range(int(w - 30 * d), w) for y in (list(range(border)) + list(range(h - border, h))))
    zone = QRect(int(w - 30 * d), border, int(30 * d) - border, h - 2 * border)
    x0, y0, x1, y1, n = ink_box(img, zone, inside)
    pad = int(2 * d)
    whole = n >= int(10 * d) and x0 >= zone.left() + 1 and x1 <= w - border - pad and y0 >= border + pad and y1 <= h - border - pad - 1 \
        and (x1 - x0) >= int(6 * d) and (y1 - y0) >= int(3 * d)
    check("drop-down border unbroken: %s" % where, ring_ok)
    check("drop-down arrow whole and inside the box: %s" % where, whole, "ink %s n=%s in %dx%d border %d" % ((x0, y0, x1, y1), n, w, h, border))
    return ring_ok and whole


def sweep(win, where, name):
    bad_i = bad_c = None
    import settingsicons
    icons = [g for g in win.findChildren(controls.Glyph) + win.findChildren(settingsicons.Icon)
             if g.isVisible() and not g.visibleRegion().isEmpty() and g.visibleRegion().boundingRect() == g.rect()]
    for i, g in enumerate(icons):
        if isinstance(g, settingsicons.Icon):              # the user's pictures (exact sizes: settingsicons_test)
            pm = g.drawn()
            what = g.name if pm is not None else "U+%04X" % g.code
            if pm is not None:
                check("picture icon at its device size: %s #%d (%s)" % (where, i, what),
                      pm.width() == int(round(g.px * g.devicePixelRatioF())), str(pm.width()))
            ok = check_icon(g, "%s #%d (%s)" % (where, i, what))
        else:
            ok = check_icon(g, "%s #%d (U+%04X)" % (where, i, ord(g.text() or g.code)))
        if not ok and bad_i is None:
            bad_i = g
    combos = [c for c in win.findChildren(QComboBox) if c.isVisible() and c.visibleRegion().boundingRect() == c.rect()]
    for i, c in enumerate(combos):
        if not check_combo(c, "%s #%d" % (where, i)) and bad_c is None:
            bad_c = c
    return len(icons), len(combos), icons, combos, bad_i, bad_c


qapp = appmod.make_app()
reg = pages.registry()
win = appmod.SettingsWindow(reg)
win.show_first()
QTest.qWaitForWindowExposed(win)
QTest.qWait(300)
check("the real session's font settings are in force (no smoothing)", REAL_FONTS, real_conf)
check("200 % screen", win.devicePixelRatioF() == 2.0, str(win.devicePixelRatioF()))
n_i, n_c, icons, _c, _bi, _bc = sweep(win, "home", "home")
total_i, total_c = n_i, n_c
globe = [g for g in icons if isinstance(g, controls.Glyph) and (g.text() or "") == chr(0xE774)]
if globe:
    crop(globe[0], "icon-globe-home", 14)
for cat in reg.categories:
    for p in cat.pages:
        win.open_page(p.id)
        QTest.qWait(350 if p.id in ("storage", "network") else 120)
        n_i, n_c, icons, combos, bad_i, bad_c = sweep(win, p.id, p.id)
        total_i += n_i
        total_c += n_c
        if p.id == "network":
            for g in icons:
                if isinstance(g, controls.Glyph) and (g.text() or "") == chr(0xE774):
                    crop(g, "icon-globe-list", 14)
        if p.id == "taskbar" and combos:
            crop(combos[0], "dropdown-taskbar")
        if p.id == "region" and combos:
            crop(combos[0], "dropdown-region")
        if p.id == "mouse" and combos:
            crop(combos[0], "dropdown-mouse-page")
check("icons were checked on every page", total_i > 150, str(total_i))
check("drop-downs were checked", total_c >= 15, str(total_c))
win.close()

# ---------------------------------------------------------------- the classic windows
import classic  # noqa: E402
import mouseprops  # noqa: E402
qapp.setStyleSheet("")
sysw = classic.SystemWindow()
sysw.show()
QTest.qWait(300)
si, sc, _i, _c, _bi, _bc = sweep(sysw, "System window", "system")
sysw.close()
mw = mouseprops.MouseWindow("pointers")
mw.show()
QTest.qWait(300)
mi, mc, _i, combos, _bi, _bc = sweep(mw, "Mouse Properties", "mouseprops")
check("Mouse Properties: scheme and size drop-downs were checked", mc == 2, str(mc))
if combos:
    crop(combos[0], "dropdown-mouse-properties")
mw.close()
for w_ in QApplication.topLevelWidgets():
    w_.close()
    w_.deleteLater()
win = sysw = mw = None
QTest.qWait(150)
print("look: %d checks, %s (%d icons, %d drop-downs)" % (checks, "ALL OK" if not fails else "%d failed" % fails,
                                                          total_i + si + mi, total_c + sc + mc))
# end as the app itself ends (no interpreter teardown with Qt alive: it could crash after ALL OK)
from nfua_common.qt import leave as _leave  # noqa: E402
_leave.leave(1 if fails else 0, threads=__import__("app").page_workers())
