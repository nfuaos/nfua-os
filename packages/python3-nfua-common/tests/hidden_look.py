#!/usr/bin/python3
"""Inside a hidden session: the real look is readable but not inside the sandbox HOME (0.1.11),
and "visible is not painted" (PaintWatch, wait_painted)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702 (0.1.23: never by hand)
import os
import subprocess
import sys
import time

from nfua_common import installer
from nfua_common.testing import hidden
from nfua_common.testing.check import Checks

t = Checks("look")
W, HOME, REAL = os.environ["W"], os.environ["HOME"], os.environ["REAL_HOME"]
share = os.path.join(HOME, ".local/share")

# ---------------------------------------------------------------- the look folders
for part in ("icons", "themes", "fonts"):
    mine, real = os.path.join(share, part), os.path.join(REAL, ".local/share", part)
    t.ok(os.path.isdir(mine) and not os.path.islink(mine) and os.listdir(mine) == [],
         "the sandbox's own ~/.local/share/%s is an empty real folder, not a link" % part)
    if os.path.isdir(real):
        t.eq(os.path.realpath(os.path.join(W, "look", part)), os.path.realpath(real), "$W/look/%s points at the real folder" % part)
t.ok(os.path.join(W, "look") in os.environ["XDG_DATA_DIRS"].split(":") and os.environ.get("NFUA_LOOK") == os.path.join(W, "look"),
     "$W/look is on XDG_DATA_DIRS (and named in $NFUA_LOOK)")
real_icons = os.path.join(REAL, ".local/share/icons")


def tree(path):
    n, newest = 0, 0
    for base, dirs, files in os.walk(path):
        for name in dirs + files:
            n += 1
            try:
                newest = max(newest, os.lstat(os.path.join(base, name)).st_mtime_ns)
            except OSError:
                pass
    return n, newest


before = tree(real_icons) if os.path.isdir(real_icons) else None
ins = installer.Installer("nfualooktest", quiet=True)          # NO fence: the hazard case
name = "nfualooktest-%d" % os.getpid()
path = ins.icon_bytes(name, 48, b"\x89PNG not really")
ins.finish()
t.ok(path.startswith(HOME + os.sep) and os.path.isfile(path), "an installer without a fence writes its icon into the sandbox", path)
real_file = os.path.join(real_icons, "hicolor", "48x48", "apps", name + ".png")
t.ok(not os.path.lexists(real_file), "...and no file appears in the REAL icons folder", real_file)
if before is not None:
    t.eq(tree(real_icons), before, "the real icons folder is unchanged (entries, newest change)")
t.ok(ins.undo() and not os.path.exists(path), "undo removes it again")

if os.path.isdir(os.path.join(REAL, ".local/share/fonts")):
    r = subprocess.run(["fc-list"], capture_output=True, text=True, timeout=60)
    t.ok(os.path.join(W, "look", "fonts") in r.stdout, "fontconfig still finds the user's fonts (through $W/look/fonts)")
if os.path.isdir(os.path.join(REAL, ".local/share/themes")):
    from nfua_common import x11
    theme = subprocess.run(["xfconf-query", "-c", "xfwm4", "-p", "/general/theme"], capture_output=True, text=True).stdout.strip()
    where = [d for d in os.environ["XDG_DATA_DIRS"].split(":") if os.path.isdir(os.path.join(d, "themes", theme, "xfwm4"))]
    t.ok(x11.wm_running() and (not theme or where or os.path.isdir("/usr/share/themes/" + theme)),
         "the window theme %r is found through XDG_DATA_DIRS" % theme, where)

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk
apps = os.path.join(real_icons, "hicolor", "48x48", "apps")
names = [n[:-4] for n in sorted(os.listdir(apps)) if n.endswith(".png")][:3] if os.path.isdir(apps) else []
if names:
    it = Gtk.IconTheme.get_default()
    t.ok(all(it.has_icon(n) for n in names), "the user's own icons are still found by name (GTK icon theme)", names)

# ---------------------------------------------------------------- visible is not painted
from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QApplication, QLabel, QWidget
from nfua_common.qt import widgets

app = QApplication(["look"])
win = QLabel("painted")
win.resize(300, 120)
watch = widgets.PaintWatch(win)
win.show()
t.ok(win.isVisible() and not watch.painted, "right after show() the window is visible but NOT painted")
t.ok(widgets.wait_painted(win, 5.0) and watch.painted and watch.count >= 1, "wait_painted(): true once the first paint event came")
hid = QWidget()
t.ok(not widgets.wait_painted(hid, 0.3), "wait_painted() on a window that is not shown: False after the time limit")
t.ok(hidden.wait_painted(int(win.winId()), 5.0), "hidden.wait_painted(): the window shows a picture, seen from outside")


class Flat(QWidget):
    def paintEvent(self, e):
        QPainter(self).fillRect(self.rect(), QColor("#336699"))


flat = Flat()
flat.resize(200, 100)
flat.show()
widgets.wait_painted(flat, 5.0)
t0 = time.monotonic()
t.ok(not hidden.wait_painted(int(flat.winId()), 0.6) and time.monotonic() - t0 < 10, "a window of one flat colour never counts as painted from outside (documented)")
r = subprocess.run(["bash", "-c", '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; nfua_wait_painted %d 5' % int(win.winId())])
t.eq(r.returncode, 0, "nfua_wait_painted WINDOW 5 exits 0")
env = dict(os.environ, DISPLAY=":0")
r = subprocess.run([sys.executable, "-m", "nfua_common.testing.hidden", "--wait-painted", "1"], env=env, capture_output=True, text=True)
t.ok(r.returncode == 2 and "refusing" in r.stderr, "wait_painted refuses the real screen", r.stderr[-200:])
from nfua_common import testing  # noqa: E402
testing.qt_exit(t)
