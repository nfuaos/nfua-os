"""The app icon: every size on its own grid, the small ones in hard pixels; the files in
icons/ are what the drawing gives. Off screen (no display)."""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import wire   # noqa: E402,F401
from nfua_common.testing import offscreen   # noqa: E402
TMP = offscreen.setup(app="nfua-programs", model="B")
from PyQt6.QtGui import QImage   # noqa: E402
from PyQt6.QtWidgets import QApplication   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

qa = QApplication.instance() or QApplication(["icon-test"])
import appicon   # noqa: E402
import icons     # noqa: E402

t = Checks("icon")
t.eq(appicon.SIZES, (16, 22, 24, 32, 48, 64, 96, 128, 256), "the nine sizes")
for s in appicon.SIZES:
    img = appicon.image(s)
    t.eq((img.width(), img.height()), (s, s), "%d px: drawn at its own size" % s)
    alphas, colours, filled = set(), set(), 0
    for y in range(s):
        for x in range(s):
            c = img.pixelColor(x, y)
            alphas.add(c.alpha())
            if c.alpha():
                filled += 1
                colours.add(c.rgb())
    t.ok(filled > s * s * 0.45, "%d px: the picture fills its square (%d %%)" % (s, 100 * filled // (s * s)))
    if s in appicon.SMALL:
        t.eq(alphas, {0, 255}, "%d px: hard pixels only (no half-transparent edge)" % s)
        spec = appicon.SMALL[s]
        x0, y0, x1, y1 = spec["win"]
        line = img.pixelColor(x1, y0).name()
        t.ok(line == appicon.WIN_LINE and img.pixelColor(x1 - 1, y0 + 1).name() != line, "%d px: the window has a 1 px outline" % s)
        bx0, by0, bx1, by1 = spec["box"]
        t.ok(img.pixelColor(bx0, by1).name() == appicon.BOX_LINE and img.pixelColor(bx0 + 1, by1 - 1).name() != appicon.BOX_LINE,
             "%d px: the box has a 1 px outline" % s)
        cx, cy, r = spec["disc"]
        t.eq(img.pixelColor(int(cx + r - 0.6), int(cy)).name(), appicon.DISC_LINE, "%d px: the disc has its outline" % s)
    else:
        t.ok(len(colours) > 300, "%d px: the full drawing with shading (%d colours)" % (s, len(colours)))
t.ok(appicon.image(16) != appicon.image(32).scaled(16, 16), "16 px is not a scaled-down 32 px")
ic = icons.app_icon()
t.eq(sorted(sz.width() for sz in ic.availableSizes()), list(appicon.SIZES), "the window icon carries every size")
t.ok(icons.image("app", 48) == appicon.image(48), "the window icon is this drawing")
env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
env.pop("DISPLAY", None)
r = subprocess.run([sys.executable, os.path.join(HERE, "make_icons.py"), "--check"], capture_output=True, text=True, env=env)
t.eq(r.returncode, 0, "icons/ holds exactly what the drawing gives (make_icons.py --check)", r.stdout + r.stderr)
from nfua_common import testing as nfua_testing   # noqa: E402
nfua_testing.qt_exit(t)            # clean Qt exit (library 0.1.26): no segfault at exit
