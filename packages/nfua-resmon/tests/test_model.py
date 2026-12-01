"""The table model offscreen: rows that come and go are removed / inserted (no reset), the
result always equals the wanted rows in order, the view's current row follows its key, and
the caller's row list is never changed."""
import os
import random
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
from nfua_resmon import wire   # noqa: E402,F401
from nfua_common import testing   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402
from PyQt6.QtCore import Qt   # noqa: E402
from PyQt6.QtWidgets import QApplication   # noqa: E402

os.environ["QT_QPA_PLATFORM"] = "offscreen"
qa = QApplication(["test"])
from nfua_resmon.ui import look, table   # noqa: E402

t = Checks("model")
lk = look.Look(1.0)
cols = [table.Col("name", "Name"), table.Col("v", "Value", str, right=True)]
m = table.RowModel(cols, lambda r: r["name"])
view = table.Table(m, lk)
view.resize(400, 300)
view.sortByColumn(1, Qt.SortOrder.DescendingOrder)
counts = {"ins": 0, "rem": 0, "reset": 0}
m.rowsInserted.connect(lambda *a: counts.__setitem__("ins", counts["ins"] + 1))
m.rowsRemoved.connect(lambda *a: counts.__setitem__("rem", counts["rem"] + 1))
m.modelReset.connect(lambda: counts.__setitem__("reset", counts["reset"] + 1))
rnd = random.Random(7)
pool = ["p%03d" % i for i in range(200)]
live = set(rnd.sample(pool, 60))
first = [{"name": n, "v": rnd.randint(0, 100)} for n in sorted(live)]
m.set_rows(first, view=view)
counts["reset"] = 0
bad = 0
moved_ok = True
sel_bad = []
for step in range(200):
    for n in rnd.sample(sorted(live), 3):
        live.discard(n)
    live |= set(rnd.sample(pool, 3))
    rows = [{"name": n, "v": rnd.randint(0, 100)} for n in sorted(live)]
    snapshot = [dict(r) for r in rows]
    if m.keys:
        view.setCurrentIndex(m.index(rnd.randrange(len(m.keys)), 0))
    cur = m.keys[view.currentIndex().row()] if view.currentIndex().isValid() else None
    m.set_rows(rows, view=view)
    want = sorted(rows, key=lambda r: table._sortable(r["v"]), reverse=True)
    if [r["name"] for r in m.rows] != [r["name"] for r in want] or m.rowCount() != len(want):
        bad += 1
    if rows != snapshot:
        bad += 1
    if cur in m.keys and view.currentIndex().isValid() and m.keys[view.currentIndex().row()] != cur:
        moved_ok = False
    if cur in m.keys and [m.keys[i.row()] for i in view.selectionModel().selectedRows()] != [cur]:
        sel_bad.append((step, cur, [m.keys[i.row()] for i in view.selectionModel().selectedRows()]))
t.eq(bad, 0, "after 200 rounds of rows coming and going the table equals the wanted rows, in order")
t.eq(counts["reset"], 0, "no model reset while rows only came and went")
t.ok(counts["ins"] > 0 and counts["rem"] > 0, "rows were inserted and removed", counts)
t.ok(moved_ok, "the current row follows its key")
t.eq(sel_bad[:3], [], "the selected (highlighted) row follows its key too")
m.sort(0, Qt.SortOrder.AscendingOrder)
t.eq([r["name"] for r in m.rows], sorted(r["name"] for r in m.rows), "a click on a heading sorts")
dup = [{"name": "a", "v": 1}, {"name": "a", "v": 2}]
m.set_rows(dup, view=view)
t.eq(m.rowCount(), 2, "rows with the same key fall back to a reset (no wrong edit)")

# ---- Wave B2: the physical memory bar draws inside its own size and its frame
from nfua_resmon.ui import tabs   # noqa: E402
look.use("dark")
bar = tabs.MemoryBar(lk)
mb_ = 1024 * 1024
t.ok(bar.minimumHeight() >= bar.content_height() and bar.content_height() >= lk.px(178),
     "memory bar: minimum height holds the bar, the legend and the four lines (was 150, they need 178)",
     (bar.minimumHeight(), bar.content_height()))
bar.resize(lk.px(600), bar.minimumHeight())
bar.set_mem({"installed": 8000 * mb_, "total": 7800 * mb_, "reserved": 200 * mb_, "in_use": 6000 * mb_,
             "modified": 100 * mb_, "standby": 2500 * mb_, "free": 900 * mb_, "available": 3400 * mb_,
             "cached": 2600 * mb_, "installed_source": "estimate"})      # parts add up to more than installed
img = bar.grab().toImage()
bg = look.C["table"]
x_out = lk.px(12) + bar.width() - lk.px(24) + 2
t.ok(all(img.pixelColor(x, lk.px(12) + lk.px(15)).name() == bg for x in range(x_out, bar.width())),
     "memory bar: parts that add up to more than installed stay inside the frame")
testing.qt_exit(t)
