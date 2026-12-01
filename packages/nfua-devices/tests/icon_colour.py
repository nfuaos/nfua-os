"""icon_colour.py PNG: exit 0 when most opaque pixels of the picture are the look's accent colour (M-52:
the app icon is drawn in the accent like the other apps, never #202020 / the text colour)."""
import os
import sys

sys.path.insert(0, os.environ.get("NFUA_COMMON") or "")

from PyQt6.QtGui import QColor, QImage

from nfua_common import testing, theme

img = QImage(sys.argv[1])
acc = QColor(theme.named(which="apps")["accent"])
opaque = near = 0
for x in range(img.width()):
    for y in range(img.height()):
        c = img.pixelColor(x, y)
        if c.alpha() < 200:
            continue
        opaque += 1
        if abs(c.red() - acc.red()) + abs(c.green() - acc.green()) + abs(c.blue() - acc.blue()) <= 24:
            near += 1
print("%s: %d of %d opaque pixels in the accent %s" % (sys.argv[1], near, opaque, acc.name()))
testing.qt_exit(0 if opaque and near * 2 >= opaque else 1)
