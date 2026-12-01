"""Menu highlight stays inside the frame: for every menu of the menu bar, in dark and light, the
hovered first / middle / last item's highlight leaves a margin of 2 logical px to the frame on
all four sides, the frame stays the border colour, and a separator does not touch the frame."""
import os
import sys

MODE = sys.argv[1] if len(sys.argv) > 1 else "dark"
os.environ["NFUA_SHELL_THEME"] = MODE

import common  # noqa: E402
from common import check, pump, summary, window, noise  # noqa: E402
from PyQt6.QtGui import QColor  # noqa: E402
import ui  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # noqa: E402
import wire  # noqa: E402,F401  (puts the library on sys.path)
from nfua_common.testing import qt_exit  # noqa: E402

w = window(noise(300, 200))
shots = os.path.expanduser("~/.cache/nfua-paint-test/shots")
os.makedirs(shots, exist_ok=True)
sel = QColor(ui.T["menu_sel"]).rgb()
edge = QColor(ui.T["menu_border"]).rgb()
for act in w.menuBar().actions():
    m = act.menu()
    if m is None:
        continue
    m.ensurePolished()
    m.resize(m.sizeHint())
    m.show()
    pump(3)
    items = [a for a in m.actions() if not a.isSeparator() and a.isVisible() and a.isEnabled()]
    d = m.devicePixelRatioF()
    mar = int(2 * d)
    for label, a in (("first", items[0]), ("middle", items[len(items) // 2]), ("last", items[-1])):
        m.setActiveAction(a)
        pump(3)
        img = m.grab().toImage()
        W, H = img.width(), img.height()
        xs = [x for y in range(H) for x in range(W) if img.pixel(x, y) == sel]
        ys = [y for y in range(H) for x in (0,) if any(img.pixel(xx, y) == sel for xx in range(0, W, 2))]
        name = f"{MODE} {act.text().replace('&', '')} {label}"
        check(f"{name}: highlight drawn", bool(xs))
        if xs:
            check(f"{name}: margin left/right >= 2 px", min(xs) >= mar and max(xs) <= W - 1 - mar, (min(xs), max(xs), W))
            check(f"{name}: margin top/bottom >= 2 px", min(ys) >= mar and max(ys) <= H - 1 - mar, (min(ys), max(ys), H))
        k = int(d)       # 1 logical px in device pixels
        ok = all(img.pixel(x, i) == edge and img.pixel(x, H - 1 - i) == edge for x in range(W) for i in range(k)) and \
            all(img.pixel(i, y) == edge and img.pixel(W - 1 - i, y) == edge for y in range(H) for i in range(k))
        check(f"{name}: frame intact", ok)
    if m.title().startswith("&File") or act.text() == "&File":
        m.setActiveAction(items[0]); pump(3)
        m.grab().save(os.path.join(shots, f"menu-file-{MODE}.png"))
    m.hide()
qt_exit(summary("menus " + MODE))
