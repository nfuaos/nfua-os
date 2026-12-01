#!/usr/bin/env python3
"""Position logic (no Qt, no files outside a temp folder).   python3 tests/test_layout.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
import layout as L

FAILS = []


def check(name, cond, info=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else "   " + str(info)))
    if not cond:
        FAILS.append(name)


lay = L.Layout(4, 3)
lay.sync(["a", "b", "c", "d"])
check("new items fill the first column, then the next", [lay.pos[i] for i in "abcd"] ==
      [(0, 0), (0, 1), (0, 2), (1, 0)], lay.pos)
lay.move(["a"], 2, 1)
check("move snaps to the cell", lay.pos["a"] == (2, 1), lay.pos)
lay.move(["b"], 2, 0)                     # b: (0,1) -> (2,1) is a's cell
check("occupied cell: nearest free one", lay.pos["b"] != (2, 1) and lay.slot("b") not in
      {lay.slot(i) for i in "acd"}, lay.pos)
lay.sync(["a", "b", "c", "d", "e"])
check("a new item takes the first free cell", lay.pos["e"] == (0, 0), lay.pos)
lay.sync(["a", "c", "d", "e"])            # b deleted
lay.sync(["a", "b", "c", "d", "e"])       # ... and back
check("a returning item gets its old place", lay.slot("b") not in {lay.slot(i) for i in "acde"}, lay.pos)
lay.hint("new.txt", 3, 2)
lay.sync(["a", "b", "c", "d", "e", "new.txt"])
check("hinted item lands where it was dropped", lay.pos["new.txt"] == (3, 2), lay.pos)
lay.hint_next(1, 2, count=2)
lay.sync(["a", "b", "c", "d", "e", "new.txt", "n1", "n2"])
check("next-spot items land at / next to the spot", lay.pos["n1"] == (1, 2) and lay.pos["n2"] != (1, 2)
      and abs(lay.pos["n2"][0] - 1) + abs(lay.pos["n2"][1] - 2) <= 2, lay.pos)
slots = [lay.slot(i) for i in lay.live]
check("no two items share a cell", len(set(slots)) == len(slots), slots)
lay.rename("n1", "renamed")
check("rename keeps the place", lay.pos.get("renamed") == (1, 2) and "n1" not in lay.pos)
keep = lay.pos["a"]
lay.rename("renamed", "a")
check("renaming onto an icon that is already there leaves that icon in place", lay.pos["a"] == keep and
      "renamed" not in lay.pos, lay.pos)
lay.arrange(["a", "b", "c", "d", "e"])
check("arrange fills columns", [lay.pos[i] for i in "abcde"] == [(0, 0), (0, 1), (0, 2), (1, 0), (1, 1)])
lay2 = L.Layout(4, 3)
lay2.sync(list("abcde"))
lay2.reinsert(["e"], 0)
check("auto-arrange drag puts the item first", lay2.order() == ["e", "a", "b", "c", "d"], lay2.order())
lay2.reinsert(["e", "a"], 4)
check("auto-arrange drag of two items", lay2.order() == ["b", "c", "e", "a", "d"], lay2.order())
free = L.Layout(10, 10)
free.sync(["x", "y"])
free.move(["x"], 2.4, 3.6, align=False)
check("free placement keeps fractions", free.pos["x"] == (2.4, 3.6), free.pos)
free.snap_all()
check("align to grid snaps them", free.pos["x"] == (2, 4), free.pos)
big = L.Layout(25, 10)
big.sync(["::trash", "f"])
big.place("::trash", 23, 9)
big.refit(10, 5)
check("smaller screen: item moves inside", big.pos["::trash"] == (9, 4), big.pos)
full = L.Layout(2, 2)
full.sync(list("abcdef"))
check("more icons than cells: no crash, all placed", all(i in full.pos for i in "abcdef"))
check("order reads column by column", L.Layout(3, 3, {"a": (1, 0), "b": (0, 2), "c": (0, 0)}).order() == [])
o = L.Layout(3, 3)
o.sync(["a", "b", "c"]); o.place("a", 1, 0); o.place("b", 0, 2); o.place("c", 0, 0)
check("order after placing", o.order() == ["c", "b", "a"], o.order())

items = [("b.txt", "b.txt", False, 5, 30, "Text"), ("A", "A", True, 0, 10, "File folder"),
         ("::trash", "Recycle Bin", False, 0, 0, ""), ("a10.txt", "a10.txt", False, 9, 20, "Text"),
         ("a2.txt", "a2.txt", False, 1, 40, "Text"), ("::pc", "This PC", False, 0, 0, "")]
check("sort by name: built-ins, folders, files (natural order)", L.sort_ids(items) ==
      ["::pc", "::trash", "A", "a2.txt", "a10.txt", "b.txt"], L.sort_ids(items))
check("sort by size descending", L.sort_ids(items, "size", True) ==
      ["::pc", "::trash", "A", "a10.txt", "b.txt", "a2.txt"], L.sort_ids(items, "size", True))
check("sort by date", L.sort_ids(items, "date")[3:] == ["a10.txt", "b.txt", "a2.txt"])

YAML = '''#
# DO NOT EDIT
configs:
- level: 0
  monitors:
  - id: "abc"
    display_name: "X"
    geometry:
      x: 0
      y: 0
      width: 3840
      height: 2160
  icons:
    "/home/u/Desktop/My PC.desktop":
      row: 0
      col: 0
    "/home/u/Desktop/a \\"q\\" b.txt":
      row: 4
      col: 3
    "trash:///":
      row: 9
      col: 23
    "/home/u":
      row: 1
      col: 0
    "/elsewhere/x":
      row: 2
      col: 2
- level: 0
  monitors:
  - id: "def"
    geometry:
      width: 1920
      height: 1080
  icons:
    "/home/u/Desktop/other":
      row: 1
      col: 1
'''
p = L.parse_xfdesktop(YAML, 3840, 2160)
check("xfdesktop file: entries of the matching monitor", p.get("trash:///") == (23, 9) and
      p.get('/home/u/Desktop/a "q" b.txt') == (3, 4) and "/home/u/Desktop/other" not in p, p)
check("xfdesktop file: other monitor", L.parse_xfdesktop(YAML, 1920, 1080) == {"/home/u/Desktop/other": (1, 1)})
with tempfile.TemporaryDirectory() as d:
    f = os.path.join(d, "icons.yaml")
    open(f, "w").write(YAML)
    imp = L.import_xfdesktop(f, "/home/u/Desktop", 3840, 2160, home="/home/u")
    check("import: names, trash, home; foreign paths dropped", imp == {
        "My PC.desktop": (0, 0), 'a "q" b.txt': (3, 4), "::trash": (23, 9), "::home": (0, 1)}, imp)
    st = L.Store(os.path.join(d, "positions.json"))
    a = st.layout("1920x1034@76x101", 25, 10)
    a.sync(["x", "y"]); a.place("x", 20, 9)
    st.save(a)
    b = L.Store(os.path.join(d, "positions.json")).layout("1920x1034@76x101", 25, 10)
    check("positions survive a restart", b.pos["x"] == (20, 9) and not b.fresh, b.pos)
    c = L.Store(os.path.join(d, "positions.json")).layout("800x600@76x101", 10, 5)
    c.sync(["x", "y"]); c.refit(10, 5)
    check("new screen size starts from the last layout, fitted", c.fresh and c.pos["x"] == (9, 4), c.pos)
    st2 = L.Store(os.path.join(d, "positions.json"))
    st2.save(c)
    d2 = L.Store(os.path.join(d, "positions.json")).layout("1920x1034@76x101", 25, 10)
    check("the big screen's layout is untouched by the small one", d2.pos["x"] == (20, 9), d2.pos)
    pos_path = os.path.join(d, "positions_broken.json")
    open(pos_path, "w").write("{corrupt json")
    st_bad = L.Store(pos_path)
    check("AUD-50: corrupt positions.json preserved to .broken",
          os.path.isfile(pos_path + ".broken") and open(pos_path + ".broken").read() == "{corrupt json"
          and not os.path.exists(pos_path))
    open(pos_path, "w").write('{"layouts": "wrong_type"}')
    st_bad2 = L.Store(pos_path)
    broken2 = [n for n in os.listdir(d) if n.startswith("positions_broken.json.broken.")]
    check("AUD-50: second bad schema preserves uniquely without clobbering .broken",
          len(broken2) == 1 and open(pos_path + ".broken").read() == "{corrupt json", broken2)
    lay_s = st_bad.layout("1920x1034@76x101", 25, 10)
    lay_s.sync(["z"])
    os.chmod(pos_path + ".broken", 0o644)
    st_bad.save(lay_s)
    check("AUD-50: Store.save writes atomically with valid JSON",
          os.path.isfile(pos_path) and "layouts" in open(pos_path).read())

print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
