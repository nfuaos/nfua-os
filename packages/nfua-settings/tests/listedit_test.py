#!/usr/bin/env python3
"""The list editor (listedit.ListEditor) by itself, on a private screen: fake setters that only
change Python lists here, real key and mouse events. No app, no config file is involved."""
import os
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
from PyQt6.QtCore import QPoint, Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QScrollArea, QVBoxLayout, QWidget  # noqa: E402
import app as appmod  # noqa: E402
import listedit  # noqa: E402
import look  # noqa: E402
import model  # noqa: E402
import store  # noqa: E402
import tidy  # noqa: E402
tidy.set_details(True)      # these checks read the "Saved." / "Stored in" lines (Show technical details on)
from nfua_common.qt import leave  # noqa: E402

SHOTS = os.path.join(ROOT, "shots")
os.makedirs(SHOTS, exist_ok=True)
fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


class Store:
    """A fake owner of a list: remembers every write; can refuse or change what it is given."""

    def __init__(self, values):
        self.values, self.writes, self.refuse, self.twist = list(values), [], None, None

    def get(self):
        if self.refuse == "read":
            raise store.Missing("the app does not answer")
        return list(self.values)

    def set(self, new):
        self.writes.append(list(new))
        if self.refuse:
            raise model.SetError(self.refuse)
        self.values = self.twist(new) if self.twist else list(new)


def row_point(ed, row, x=120):
    r = ed.list.visualItemRect(ed.list.item(row))
    return QPoint(x, r.center().y())


def box_point(ed, row):
    r = ed.list.visualItemRect(ed.list.item(row))
    return listedit.BOX.translated(r.topLeft()).center()


def labels(ed):
    return [ed.spec.label(v) for v, _on in ed.rows()]


qapp = appmod.make_app()
frame = QScrollArea()                     # the window fits the screen (small screens too); the editors scroll inside
host = QWidget()
host.setObjectName("pagebody")
host.setMinimumSize(740, 1500)
frame.setWidget(host)
frame.setWidgetResizable(True)
_g = qapp.primaryScreen().availableGeometry()
frame.resize(min(780, _g.width()), min(1500, _g.height()))
lay = QVBoxLayout(host)

# ---------------------------------------------------------------- a fixed set: ticks and order
IDS = ["alpha", "beta", "gamma", "delta", "epsilon"]
NAMES = {"alpha": "Alpha", "beta": "Beta", "gamma": "Gamma", "delta": "Delta", "epsilon": "Epsilon"}
GLYPHS = {"alpha": 0xE713, "beta": 0xE701, "gamma": 0xE720, "delta": 0xE767, "epsilon": 0xE721}
t = Store(["gamma", "alpha", "beta"])
tick = listedit.ListEditor(None, "Tiles", model.ListSpec(
    t.get, t.set, known=lambda: IDS, label=lambda v: NAMES.get(v, v), glyph=lambda v: GLYPHS.get(v),
    defaults=["alpha", "beta", "gamma"], stored="fake --set tiles", reload="applied at once"), "tiles", "Tick what is shown.")
lay.addWidget(tick)
# ---------------------------------------------------------------- a free list: add, remove, order
f = Store(["/one", "/two", "/three"])


def make(text):
    if not text.startswith("/"):
        raise model.SetError("A path must start with /.")
    return text.rstrip("/") or "/"


free = listedit.ListEditor(None, "Folders", model.ListSpec(f.get, f.set, free=True, make=make, defaults=[],
                                                          stored="fake --set folders", add_hint="Add a folder"), "folders")
lay.addWidget(free)
# ---------------------------------------------------------------- pairs, no order; a locked one; one that cannot be read
pr = Store([["a", "App A"], ["b", "App B"]])
pairs = listedit.ListEditor(None, "Apps", model.ListSpec(pr.get, pr.set, free=True, order=False, label=lambda v: v[1],
                                                        ident=lambda v: v[0], make=lambda s: [s, s]), "apps")
lay.addWidget(pairs)
lk = Store(["x", "y"])
locked = listedit.ListEditor(None, "Locked", model.ListSpec(lk.get, None, readonly="edited in the app's own window",
                                                           stored="the app's file"), "locked")
lay.addWidget(locked)
gone = Store([])
gone.refuse = "read"
broken = listedit.ListEditor(None, "Broken", model.ListSpec(gone.get, gone.set, free=True), "broken")
lay.addWidget(broken)
lay.addStretch(1)
frame.show()
QTest.qWaitForWindowExposed(host)
QTest.qWait(200)

check("fixed set: every value has a row, the list's own first and ticked, the rest unticked in their natural order",
      tick.rows() == [("gamma", True), ("alpha", True), ("beta", True), ("delta", False), ("epsilon", False)], str(tick.rows()))
check("fixed set: no Add / Remove, but Move and Restore defaults", not tick.add_row.isVisible() and not tick.remove.isVisible()
      and tick.up.isVisible() and tick.down.isVisible() and tick.restore.isVisible() and tick.restore.isEnabled())
check("rows are 36 px, the list shows all five without scrolling", tick.list.height() == 5 * listedit.ROW_H + 2)
check("showing wrote nothing", t.writes == [] and f.writes == [])
QTest.mouseClick(tick.list.viewport(), Qt.MouseButton.LeftButton, pos=box_point(tick, 3))
check("a click on the box ticks: the value joins the list where its row stands", t.values == ["gamma", "alpha", "beta", "delta"]
      and t.writes == [["gamma", "alpha", "beta", "delta"]] and tick.msg.text() == "Saved." and tick.msg.objectName() == "ok", str(t.values))
QTest.mouseClick(tick.list.viewport(), Qt.MouseButton.LeftButton, pos=box_point(tick, 1))
check("a click on a ticked box hides the value; its row stays where it was", t.values == ["gamma", "beta", "delta"]
      and tick.rows()[1] == ("alpha", False), str(tick.rows()))
QTest.mouseClick(tick.list.viewport(), Qt.MouseButton.LeftButton, pos=row_point(tick, 0))
n = len(t.writes)
check("a click on the row's text only selects", tick.list.currentRow() == 0 and len(t.writes) == n)
tick.list.setFocus()
QTest.keyClick(tick.list, Qt.Key.Key_Down)
QTest.keyClick(tick.list, Qt.Key.Key_Down)
check("arrows move the selection", tick.list.currentRow() == 2 and len(t.writes) == n)
QTest.keyClick(tick.list, Qt.Key.Key_Space)
check("Space ticks / unticks the selected row", t.values == ["gamma", "delta"] and tick.rows()[2] == ("beta", False), str(t.values))
QTest.keyClick(tick.list, Qt.Key.Key_Space)
check("Space again brings it back at its place", t.values == ["gamma", "beta", "delta"])
QTest.keyClick(tick.list, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
QTest.keyClick(tick.list, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
check("Alt+Up moves the row (twice: to the top), the selection goes with it", t.values == ["beta", "gamma", "delta"]
      and tick.list.currentRow() == 0 and labels(tick)[0] == "Beta", "%s %s" % (t.values, labels(tick)))
QTest.keyClick(tick.list, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
check("Alt+Down moves it down; passing a hidden row writes nothing new", labels(tick)[:2] == ["Gamma", "Beta"])
n = len(t.writes)
QTest.keyClick(tick.list, Qt.Key.Key_Delete)
check("Del does nothing in a fixed set", len(t.writes) == n and len(tick.rows()) == 5)
tick.list.setCurrentRow(4)
QTest.mouseClick(tick.up, Qt.MouseButton.LeftButton)
check("Move up button", labels(tick)[3] == "Epsilon" and tick.list.currentRow() == 3)
check("Move down is off on the last row, Move up on the first", (tick.list.setCurrentRow(4), tick.down.isEnabled())[1] is False
      and (tick.list.setCurrentRow(0), tick.up.isEnabled())[1] is False)
# drag: press on a row, move over others, release
before = labels(tick)
vp = tick.list.viewport()
QTest.mousePress(vp, Qt.MouseButton.LeftButton, pos=row_point(tick, 0))
for y in range(row_point(tick, 0).y(), row_point(tick, 2).y() + 1, 6):
    QTest.mouseMove(vp, QPoint(120, y))
    QTest.qWait(5)
QTest.mouseMove(vp, row_point(tick, 2))
QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, pos=row_point(tick, 2))
QTest.qWait(50)
check("drag: the row follows the pointer and is written where it is dropped", labels(tick) == before[1:3] + before[:1] + before[3:]
      and tick.list.currentRow() == 2 and t.values == [v for v, on in tick.rows() if on], "%s -> %s" % (before, labels(tick)))
n = len(t.writes)
QTest.mousePress(vp, Qt.MouseButton.LeftButton, pos=row_point(tick, 1))
QTest.mouseMove(vp, row_point(tick, 1) + QPoint(3, 2))
QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, pos=row_point(tick, 1) + QPoint(3, 2))
check("a click with a small wobble is not a drag", len(t.writes) == n)
host.grab().save(os.path.join(SHOTS, "listedit-dark.png"))
QTest.mouseClick(tick.restore, Qt.MouseButton.LeftButton)
check("Restore defaults writes the default list and shows it", t.values == ["alpha", "beta", "gamma"]
      and tick.rows() == [("alpha", True), ("beta", True), ("gamma", True), ("delta", False), ("epsilon", False)]
      and not tick.restore.isEnabled(), str(tick.rows()))
t.refuse = "tiles: unknown tile id"
QTest.mouseClick(vp, Qt.MouseButton.LeftButton, pos=box_point(tick, 4))
check("a refused change: the app's own line, the list as it really is", tick.msg.text() == "tiles: unknown tile id"
      and tick.msg.objectName() == "err" and tick.rows()[4] == ("epsilon", False) and t.values == ["alpha", "beta", "gamma"], tick.msg.text())
t.refuse, t.twist = None, lambda new: [v for v in new if v != "epsilon"]
QTest.mouseClick(vp, Qt.MouseButton.LeftButton, pos=box_point(tick, 4))
check("a change the app does not keep is reported, the real list is shown", "did not stick" in tick.msg.text()
      and tick.rows()[4] == ("epsilon", False), tick.msg.text())
t.twist = None

# ---- free list
check("free list: rows without ticks, Add / Remove / Move shown", free.rows() == [("/one", True), ("/two", True), ("/three", True)]
      and free.add_row.isVisible() and free.remove.isVisible() and free.up.isVisible() and not free.ticks)
free.entry.setFocus()
QTest.keyClicks(free.entry, "/four/")
QTest.keyClick(free.entry, Qt.Key.Key_Return)
check("Add (Enter): the made value is appended, selected, the box is cleared", f.values == ["/one", "/two", "/three", "/four"]
      and free.entry.text() == "" and free.list.currentRow() == 3 and free.msg.text() == "Saved.", str(f.values))
QTest.keyClicks(free.entry, "relative")
QTest.mouseClick(free.add, Qt.MouseButton.LeftButton)
check("Add: a value the list's rule refuses is not written; the text stays to be corrected", f.values[-1] == "/four"
      and free.msg.text() == "A path must start with /." and free.entry.text() == "relative")
free.entry.clear()
QTest.keyClicks(free.entry, "/two")
QTest.mouseClick(free.add, Qt.MouseButton.LeftButton)
check("Add: no doubles", f.values.count("/two") == 1 and free.msg.text() == "Already in the list.")
free.entry.clear()
free.list.setFocus()
free.list.setCurrentRow(1)
QTest.keyClick(free.list, Qt.Key.Key_Delete)
check("Del removes the selected row; the next one is selected", f.values == ["/one", "/three", "/four"] and free.list.currentRow() == 1)
QTest.mouseClick(free.remove, Qt.MouseButton.LeftButton)
check("Remove button", f.values == ["/one", "/four"])
QTest.keyClick(free.list, Qt.Key.Key_Space)
check("Space does nothing without ticks", f.values == ["/one", "/four"])
QTest.keyClick(free.list, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
check("Alt+Up reorders a free list", f.values == ["/four", "/one"])
QTest.mouseClick(free.restore, Qt.MouseButton.LeftButton)
check("Restore defaults (an empty list): the '(none)' line replaces the rows", f.values == [] and free.empty.isVisible()
      and not free.list.isVisible() and not free.remove.isVisible())
QTest.keyClicks(free.entry, "/again")
QTest.keyClick(free.entry, Qt.Key.Key_Return)
check("Add into an empty list", f.values == ["/again"] and free.list.isVisible() and not free.empty.isVisible())

# ---- pairs, locked, broken
check("values may be pairs: the name is shown; no Move buttons when the order means nothing", labels(pairs) == ["App A", "App B"]
      and not pairs.up.isVisible() and pairs.remove.isVisible())
pairs.list.setFocus()
pairs.list.setCurrentRow(0)
QTest.keyClick(pairs.list, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
QTest.keyClick(pairs.list, Qt.Key.Key_Delete)
check("... Alt+Up does nothing there, Del removes the whole pair", pr.values == [["b", "App B"]] and len(pr.writes) == 1)
check("a list without a setter is locked: rows shown, no buttons, the line says where it is edited",
      labels(locked) == ["x", "y"] and not locked.list.isEnabled() and not locked.up.isVisible() and not locked.add_row.isVisible()
      and not locked.restore.isVisible() and any("Read-only: edited in the app's own window" in w_.text()
                                                 for w_ in locked.findChildren(type(locked.title))))
locked.toggle(0)
locked.move(1)
locked.remove_selected()
locked.commit(["z"])
check("... and no call changes it", lk.writes == [] and lk.values == ["x", "y"])
check("a list that cannot be read: one line, nothing to click", broken.na.isVisible() and "does not answer" in broken.na.text()
      and not broken.list.isVisible() and not broken.add_row.isVisible() and not broken.remove.isVisible() and not broken.up.isVisible())
broken.add_typed()
check("... and nothing is written", gone.writes == [])

# ---- light
look.stop(qapp)
os.environ["NFUA_SHELL_THEME"] = "light"
look.start(qapp, sheet=appmod.SHEET)
QTest.qWait(250)
img = tick.list.grab().toImage()
check("light: the list is white with a dark tick box and text", look.MODE[0] == "light" and
      "#%06x" % (img.pixel(img.width() - 120, 12) & 0xffffff) == "#ffffff", "#%06x" % (img.pixel(img.width() - 120, 12) & 0xffffff))
host.grab().save(os.path.join(SHOTS, "listedit-light.png"))
look.stop(qapp)
frame.close()
print("listedit: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
QTest.qWait(100)
leave.leave(1 if fails else 0)
