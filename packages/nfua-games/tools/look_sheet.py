"""Pictures of the window for the look sheet (run inside nfua_hidden; never on the real screen).

    python3 tools/look_sheet.py OUT_DIR MODE [GAME ...]

Reads the libraries named by $NFUA_GAMES_STEAM_ROOT / $NFUA_GAMES_DIR / $NFUA_GAMES_DESKTOP_DIRS
(read only). Game Mode, Presets and the overlay are the test stand-ins (so their controls show
as they will); nothing is started. Writes window-MODE[-GAME].png, panel-MODE-GAME.png (the
whole panel), tiles-small-MODE.png and crop-MODE.png (1:1 device pixels), then a composed
look-sheet-MODE.png."""
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_games import wire  # noqa: E402,F401
from nfua_common import config, scale, testing  # noqa: E402

testing.require_harness()
OUT, MODE = sys.argv[1], sys.argv[2]
GAMES = sys.argv[3:]
import fixtures  # noqa: E402

keep = {k: os.environ[k] for k in ("NFUA_GAMES_STEAM_ROOT", "NFUA_GAMES_DIR", "NFUA_GAMES_DESKTOP_DIRS") if k in os.environ}
P = fixtures.build(os.path.join(os.environ["W"], "standins"), pictures=not keep)
fixtures.apply(P, fence=False)
os.environ.update(keep)
scale.qt_scaling_off("nfua-games")
from nfua_games import store  # noqa: E402
config.merge_write(store.settings_path(), {"theme": MODE})
from PyQt6.QtCore import QRect, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QFont, QImage, QPainter  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
from nfua_games.ui import app as appmod, look  # noqa: E402

sh = appmod.Shell(scale_factor=2)
win = sh.win
win.worker.sync = True
win.loader.sync = True
sh.show("")


def spin(ms):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.01)


spin(500)
os.makedirs(OUT, exist_ok=True)
files = []


def save(img, name):
    p = os.path.join(OUT, name)
    img.save(p)
    files.append(p)
    return p


first = win.grid.current
for g in GAMES or [first]:
    win.select_game(g)
    spin(400)
    tag = g.replace(":", "_")
    save(win.grab().toImage(), "window-%s-%s.png" % (MODE, tag))
    save(win.panel.grab().toImage(), "panel-%s-%s.png" % (MODE, tag))
win.select_game(GAMES[0] if GAMES else first)
spin(200)
r = win.grid.rect_of(0)
gtop = win.grid.mapTo(win, r.topLeft())
full = win.grab().toImage()
crop = full.copy(QRect(gtop.x() - 20, gtop.y() - 20, r.width() + 40, r.height() + 140))
pb = win.panel.play_btn
pt = pb.mapTo(win, pb.rect().topLeft())
fv = win.panel.fav
fr = fv.mapTo(win, fv.rect().bottomRight())
crop2 = full.copy(QRect(pt.x() - 10, pt.y() - 10, fr.x() - pt.x() + 20, pb.height() + 20))
win.tiles.setCurrentIndex(win.tiles.findData("small"))
spin(300)
small = save(win.grab().toImage(), "tiles-small-%s.png" % MODE)
win.tiles.setCurrentIndex(win.tiles.findData("large"))
spin(100)

# compose: title, the main window at half size, the panels at half size, 1:1 crops
c = look.C
wins = [QImage(f) for f in files if "/window-" in f][:1]
pans = [QImage(f) for f in files if "/panel-" in f]
half = lambda im: im.scaled(im.width() // 2, im.height() // 2, Qt.AspectRatioMode.KeepAspectRatio,  # noqa: E731
                            Qt.TransformationMode.SmoothTransformation)
wins = [half(i) for i in wins] + [half(QImage(small))]
pans = [half(i) for i in pans]
pad = 40
width = max([i.width() for i in wins] + [sum(i.width() + pad for i in pans) + max(crop.width(), crop2.width()) + pad]) + 2 * pad
height = 120 + sum(i.height() + pad for i in wins) + max([i.height() for i in pans] + [crop.height() + crop2.height() + pad]) + 2 * pad
sheet = QImage(width, height, QImage.Format.Format_RGB32)
sheet.fill(QColor(c["window"]))
p = QPainter(sheet)
f = QFont(win.lk.heading(16, 3))
p.setFont(f)
p.setPen(QColor(c["text"]))
p.drawText(QRect(pad, 20, width, 60), Qt.AlignmentFlag.AlignVCenter,
           "GAME LIBRARY · LOOK SHEET · %s · window at half size, crops at 1:1 (200 %%)" % MODE.upper())
y = 110
for im in wins:
    p.drawImage(pad, y, im)
    y += im.height() + pad
x = pad
for im in pans:
    p.drawImage(x, y, im)
    x += im.width() + pad
p.drawImage(x, y, crop)
p.drawImage(x, y + crop.height() + pad, crop2)
p.end()
print("sheet", save(sheet, "look-sheet-%s.png" % MODE))
sh.quit()
testing.qt_exit(0)
