"""Screenshot tool, not a test (not run by the suite): the Find dialog and Page Setup with ticked,
unticked and disabled check boxes / radio buttons, in the look NFUA_SHELL_THEME says.

    nfua_hidden --app nfua-notepad --dpi 192 --no-wm --env NFUA_SHELL_THEME=light -- python3 tests/shot_indicators.py OUTDIR TAG
    python3 tests/shot_indicators.py --compose OUT.png BEFORE_DIR AFTER_DIR      # side by side
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def compose(out, before, after):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PyQt6.QtGui import QColor, QImage, QPainter
    from PyQt6.QtWidgets import QApplication
    QApplication([])
    rows = []
    for look in ("dark", "light"):
        for what in ("find", "find2", "page"):
            rows.append((look, what))
    imgs = [(QImage(os.path.join(before, f"{l}-{w}.png")), QImage(os.path.join(after, f"{l}-{w}.png"))) for l, w in rows]
    cw = max(max(a.width(), b.width()) for a, b in imgs) + 20
    rh = [max(a.height(), b.height()) + 20 for a, b in imgs]
    big = QImage(2 * cw, sum(rh), QImage.Format.Format_RGB32)
    big.fill(QColor("#808080"))
    p = QPainter(big)
    y = 0
    for (a, b), h in zip(imgs, rh):
        p.drawImage(10, y + 10, a)
        p.drawImage(cw + 10, y + 10, b)
        y += h
    p.end()
    big.save(out)


if sys.argv[1:2] == ["--compose"]:
    compose(*sys.argv[2:5])
    sys.exit(0)

import common as C
os.environ["NFUA_NOTEPAD_SETTINGS"] = os.path.join(C.SANDBOX, "settings-shot.json")
os.environ["DISPLAY"] = C.display()
os.environ["QT_QPA_PLATFORM"] = "xcb"
os.environ["QT_SCREEN_SCALE_FACTORS"] = "2"
from PyQt6.QtCore import QCoreApplication
from PyQt6.QtWidgets import QApplication
import notepad as N
import dialogs as D
from nfua_common import theme as TH

out = sys.argv[1]
os.makedirs(out, exist_ok=True)
qa = QApplication(["np"])
app = N.NotepadApp(qa)
app.set_style(app.effective_dark())
w = app.new_window(show=True)
look = "dark" if app.effective_dark() else "light"
for _ in range(20):
    QCoreApplication.processEvents()

f = D.FindDialog(w, False, {"what": "x", "repl": "", "case": True, "wrap": False, "down": True})
f.show()
for _ in range(20):
    QCoreApplication.processEvents()
f.grab().save(os.path.join(out, f"{look}-find.png"))
f.wrap.setEnabled(False)
f.wrap.setChecked(True)
f.case.setChecked(False)
f.up.setChecked(True)
f.down.setEnabled(False)
for _ in range(5):
    QCoreApplication.processEvents()
f.grab().save(os.path.join(out, f"{look}-find2.png"))
f.close()

pg = D.PageSetupDialog(w, w.settings["page"])
pg.show()
for _ in range(20):
    QCoreApplication.processEvents()
pg.grab().save(os.path.join(out, f"{look}-page.png"))
pg.close()
w._force_close = True
w.close()
