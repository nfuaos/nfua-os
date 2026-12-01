"""The Edit button for the quick actions (2026-11-20, user: the gear at the top is too far; then
"near brightness lots of space"): pencil + "Edit" at the free right end of the brightness row,
"Done" there while editing (the Collapse link hides: one Done only); with no brightness slider it
sits left of Collapse / Expand (hidden while editing, "Done" is the Collapse link).  Shown when
collapsed; Tab focuses it, Enter toggles; geometry key "edit".  Look sheet shots/edit-link-<mode>.png:
slider / slider collapsed / slider editing / no slider / no slider editing.

    python3 tests/test_edit_link.py dark|light"""
import os
os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)
os.environ["QT_SCALE_FACTOR"] = "2"
import common
from common import check
from nfua_common import testing
import sys

MODE = sys.argv[1] if len(sys.argv) > 1 else "dark"
from PyQt6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PyQt6.QtGui import QImage, QKeyEvent, QMouseEvent, QPainter  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
app = QApplication(sys.argv[:1])
import actioncenter  # noqa: E402
import panel as P  # noqa: E402

d = actioncenter.Daemon(app)
p = d.panel
p.open(); p.resize(396, 1040); p.relayout()


def click(pos):
    for k in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
        b = Qt.MouseButton.LeftButton
        QApplication.sendEvent(p, QMouseEvent(k, QPointF(pos), QPointF(p.mapToGlobal(pos)), b,
                                              b if k == QEvent.Type.MouseButtonPress else Qt.MouseButton.NoButton,
                                              Qt.KeyboardModifier.NoModifier))
    app.processEvents()


def key(k):
    QApplication.sendEvent(p, QKeyEvent(QEvent.Type.KeyPress, k, Qt.KeyboardModifier.NoModifier))
    app.processEvents()


def band():
    B = p.bottom()
    img = p.grab().toImage()
    dpr = p.devicePixelRatioF()
    y0 = B["coll"] - 4
    return img.copy(0, int(y0 * dpr), img.width(), int((p.height() - y0) * dpr))


shots = []
# ---------------------------------------------------------------- with a brightness slider
p.brightness = 60
p.update()
g = d.stats()["geom"]
er, tr = p._edit_rect(), p._bri_track()
check(p.edit_spot() == "bri" and g["edit"] == list(er.getRect()), "slider: Edit in the brightness row, in the dump", g.get("edit"))
check(er.left() > tr.right() + 44 and abs(er.center().y() - tr.center().y()) <= 1 and er.right() <= p.width() - P.TILE_SIDE,
      "free right end of the row, centred on the slider, clear of the value", (er, tr))
check(p.hit(er.center()) == ("edit",) and p.hit(p._collapse_rect().center()) == ("collapse",), "hits")
shots.append(band())
click(p._collapse_rect().center())
check(p.collapsed and p.hit(p._edit_rect().center()) == ("edit",), "collapsed: Edit still shows")
shots.append(band())
click(p._collapse_rect().center())
click(p._edit_rect().center())
check(p.edit_tiles and not p._edit_rect().isNull() and p._collapse_hidden()
      and p.hit(p._collapse_rect().center()) != ("collapse",), "editing: Done in the same place, Collapse hidden")
shots.append(band())
click(p._edit_rect().center())
check(not p.edit_tiles, "Done ends editing")
key(Qt.Key.Key_Tab)
key(Qt.Key.Key_Return)
check(p.kfocus == "edit" and p.edit_tiles, "Tab + Enter: edit mode")
key(Qt.Key.Key_Return)
key(Qt.Key.Key_Tab)
check(not p.edit_tiles and p.kfocus is None, "Enter: Done; Tab: focus off")

# ---------------------------------------------------------------- no brightness slider
p.brightness = None
p.update()
er, cr = p._edit_rect(), p._collapse_rect()
check(p.edit_spot() == "coll" and er.right() < cr.left() and er.y() == cr.y(), "no slider: left of Collapse, same row")
shots.append(band())
click(er.center())
check(p.edit_tiles and p._edit_rect().isNull() and p.hit(p._collapse_rect().center()) == ("collapse",),
      "no slider, editing: Done is the Collapse link")
shots.append(band())
click(p._collapse_rect().center())
check(not p.edit_tiles, "Done ends editing")
src = open(os.path.join(common.ROOT, "actioncenter.py")).read() + open(os.path.join(common.ROOT, "panel.py")).read()
check(src.count('"Edit quick actions"') >= 2, "gear menu and tile right-click items kept")

h = max(s.height() for s in shots)
w = shots[0].width()
sheet = QImage(w, len(shots) * (h + 8), QImage.Format.Format_ARGB32)
sheet.fill(P.C_EDGE)
qp = QPainter(sheet)
for i, s in enumerate(shots):
    qp.drawImage(0, i * (h + 8), s)
qp.end()
os.makedirs(os.path.join(common.ROOT, "shots"), exist_ok=True)
sheet.save(os.path.join(common.ROOT, "shots", f"edit-link-{MODE}.png"))
p.close()
testing.qt_exit(common.done(f"edit link {MODE}"))
