"""Saved icon layouts (snapshots.py): taken before arranging, not twice the same, named ones kept,
pruning (the newest 20 + one per month for a year), the daily one, restore with icons added / gone,
another screen size, a damaged positions.json recovered, export / import.  No Qt, private folders.
        python3 tests/test_layouts.py"""
import json, os, shutil, sys, tempfile, time
SB = tempfile.mkdtemp(prefix="w10d-lay-", dir=os.path.expanduser("~/.cache"))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import layout as L, snapshots as S
fails, count = [], [0]


def check(name, cond, extra=""):
    count[0] += 1
    if not cond or os.environ.get("V"):
        print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  " + repr(extra)), flush=True)
    if not cond:
        fails.append(name)


CFG = SB + "/cfg"
KEY = "25x10@152x202"
T0 = 1_790_000_000.0
lay = L.Layout(25, 10)
ids = ["a.txt", "b.txt", "c.txt", "::pc", "::trash"]
lay.sync(ids)
lay.place("a.txt", 5, 3); lay.place("b.txt", 7, 2)
live = list(lay.live)

p1 = S.take(CFG, KEY, 25, 10, lay.pos, live, "Before Sort by name", now=T0)
check("a snapshot is written (places, screen, count, reason)", p1 and json.load(open(p1))["count"] == 5
      and json.load(open(p1))["reason"] == "Before Sort by name")
check("the same layout again: not written twice", S.take(CFG, KEY, 25, 10, lay.pos, live, "x", now=T0 + 5) is None)
pn = S.take(CFG, KEY, 25, 10, lay.pos, live, "Saved", name="My layout", now=T0 + 10)
check("a named one is written even when equal", pn and S.title(S.all_snapshots(CFG)[0]) == "My layout")

# ---- pruning: 30 more automatic ones over two months; the named one stays
for n in range(30):
    lay.place("c.txt", n % 20, n % 9)
    S.take(CFG, KEY, 25, 10, lay.pos, live, "Before #%d" % n, now=T0 - 50 * 86400 + n * 3600 * 40)
autos = [s for s in S.all_snapshots(CFG) if not s.get("name")]
months = {time.localtime(s["time"])[:2] for s in autos[S.KEEP:]}
check("automatic ones: the newest %d + one per older month" % S.KEEP, len(autos) <= S.KEEP + 3
      and len(autos[S.KEEP:]) == len(months), (len(autos), months))
check("the named one is never removed", any(s.get("name") == "My layout" for s in S.all_snapshots(CFG)))

# ---- the daily one
newest = S.all_snapshots(CFG)[0]["time"]
check("daily: not when the newest is less than a day old", not S.daily_due(CFG, KEY, lay.pos, live, now=newest + 3600))
check("daily: due after a day when something moved", S.daily_due(CFG, KEY, {**lay.pos, "a.txt": (1.0, 1.0)}, live, now=newest + 2 * 86400))

# ---- restore: icons gone and added
snap = {"cols": 25, "rows": 10, "screen": KEY, "pos": {"a.txt": [3, 4], "b.txt": [3, 4], "gone.txt": [9, 9], "::pc": [0, 0]}}
lay2 = L.Layout(25, 10)
lay2.sync(["a.txt", "b.txt", "new.txt", "::pc"])
placed, missing, scaled = S.restore(lay2, snap, lay2.live)
check("restore: the ones it knows back in place (two on one cell: the second next to it)",
      lay2.slot("a.txt") == (3, 4) and lay2.slot("b.txt") != (3, 4) and lay2.slot("::pc") == (0, 0), lay2.pos)
check("... counts: 3 placed, 1 no longer exists, not scaled", (placed, missing, scaled) == (3, 1, False))
check("... an icon added since goes to a free cell", lay2.slot("new.txt") not in {lay2.slot(i) for i in ("a.txt", "b.txt", "::pc")})

# ---- another screen size: scaled to the nearest cells
lay3 = L.Layout(13, 5)
lay3.sync(["a.txt", "::pc"])
_p, _m, scaled = S.restore(lay3, {"cols": 25, "rows": 10, "screen": KEY, "pos": {"a.txt": [24, 9], "::pc": [0, 0]}}, lay3.live)
check("another screen size: fitted (the far corner stays the far corner)", scaled and lay3.slot("a.txt") == (12, 4), lay3.pos)

# ---- a damaged positions.json
pos_file = CFG + "/positions.json"
open(pos_file, "w").write("{ this is not json")
got = S.recover(pos_file, CFG)
d = json.load(open(pos_file))
check("damaged positions.json: rebuilt from the newest snapshot, the broken one kept aside",
      got is not None and d["last"] == got["screen"] and d["layouts"][got["screen"]]["pos"] == got["pos"]
      and any(n.startswith("positions.json.damaged-") for n in os.listdir(CFG)), os.listdir(CFG))
check("a good positions.json is left alone", S.recover(pos_file, CFG) is None)
st = L.Store(pos_file)
check("... and the desktop reads it", st.data["last"] == got["screen"])

# ---- export / import, rename, delete
out = SB + "/exported.json"
S.export(S.all_snapshots(CFG)[0], out)
check("export: one .json of names and places", "file" not in json.load(open(out)) and json.load(open(out))["pos"])
imp = S.import_file(CFG, out)
check("import: kept as a named one", imp is not None and imp.get("name"))
S.rename(imp, "From the old PC")
check("rename", any(s.get("name") == "From the old PC" for s in S.all_snapshots(CFG)))
S.delete([s for s in S.all_snapshots(CFG) if s.get("name") == "From the old PC"][0])
check("delete", not any(s.get("name") == "From the old PC" for s in S.all_snapshots(CFG)))
check("many icons at once: more than 10 come or go", S.moved_many(["x%d" % i for i in range(20)], ["x0"])
      and not S.moved_many(["a", "b"], ["a", "c"]))

shutil.rmtree(SB, ignore_errors=True)
print("%d checks, %s" % (count[0], "ALL OK" if not fails else "%d FAILED" % len(fails)), flush=True)
sys.exit(1 if fails else 0)
