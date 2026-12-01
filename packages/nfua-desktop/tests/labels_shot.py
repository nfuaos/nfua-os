#!/usr/bin/env python3
"""Long names at every icon size, on the private screen (inside tests/hidden.sh):
    tests/hidden.sh <dir> python3 tests/labels_shot.py [out.png]
Checks the label rules on a real desktop and saves a picture (several long names, one selected)."""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import drive as D
from drive import st, click, xy, wait, item, check, key, W, DESK, HERE
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(W, "labels.png")
NAMES = ["DE-benchmark-results-2026.txt", "TOP_100_ACTIVE_TRADERS.txt", "Оченьдлинноеимяфайлабезпробелов.txt",
         "Новый текстовый документ с длинным именем.txt", "DesktopConceptsAndIdeasFolder", "New Text Document.txt",
         "screenshot.2026.11.14.final.tar.gz", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.log", "IMG20261114_153000.jpg",
         "a b c d e f g h i j k l m n o p q.txt", "notes.md", "Home Assistant"]
D.fake_bin(); fake = D.FakeExplorer(); fake.start()
os.makedirs(DESK, exist_ok=True)
for n in NAMES:
    if "." in n:
        D.write(n, "x")
    else:
        os.mkdir(os.path.join(DESK, n))
proc = D.start_desktop()
cfgp = os.path.join(os.environ["NFUA_DESKTOP_CONFIG_DIR"], "config.json")
def overlap(a, b):
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]
try:
    wait(lambda: len(st()["items"]) >= len(NAMES), 6)
    for size in (32, 48, 64, 96, 128, 256):
        os.makedirs(os.path.dirname(cfgp), exist_ok=True)
        json.dump({"icon_size": size}, open(cfgp, "w"))
        wait(lambda: st()["icon_size"] == size, 5)
        click(D.empty_spot())
        time.sleep(0.5)
        s = st()
        its = [i for i in s["items"]]
        check("%d px: no name has more than two lines" % size, all(len(i["lines"]) <= 2 for i in its),
              [i["lines"] for i in its if len(i["lines"]) > 2])
        check("%d px: no name is cut on its first line" % size,
              not [i for i in its if len(i["lines"]) and "…" in i["lines"][0] and len(i["lines"]) == 1 and len(i["label"]) > 3
                   and i["lines"][0] != i["label"]] and not [i for i in its if len(i["lines"]) == 2 and "…" in i["lines"][0]],
              [i["lines"] for i in its])
        fr = [i["frame"] for i in its]
        check("%d px: no label reaches into a neighbour" % size,
              not [(a, b) for n, a in enumerate(fr) for b in fr[n + 1:] if overlap(a, b)])
        long = "Новый текстовый документ с длинным именем.txt"
        click(xy(long))
        time.sleep(0.4)
        i = item(long)
        check("%d px: the selected icon shows its whole name" % size,
              "".join(i["lines"]).replace(" ", "") == long.replace(" ", "") and "…" not in "".join(i["lines"]), i["lines"])
        if len(i["lines"]) > 2:
            f = i["frame"]
            click((f[0] + f[2] // 2, f[1] + f[3] - 12))             # on its last line
            time.sleep(0.3)
            check("%d px: a click on the last line of the whole name is on that icon" % size,
                  st()["selected"] == [long], st()["selected"])
        if size == 48:
            click(D.empty_spot())
            click(xy("Оченьдлинноеимяфайлабезпробелов.txt"))
            time.sleep(0.5)
            D.sh(sys.executable, os.path.join(HERE, "shot.py"), OUT, "0", "0", "700", "2160")
            print("picture:", OUT)
finally:
    D.cmd("--quit", "--force")
    for p in D.procs:
        try: p.terminate()
        except OSError: pass
bad = [n for n, ok in D.results if not ok]
print("%d checks, %d failed" % (len(D.results), len(bad)))
sys.exit(1 if bad else 0)
