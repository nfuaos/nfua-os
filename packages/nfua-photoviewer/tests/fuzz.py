#!/usr/bin/env python3
"""Random actions on a viewer window (offscreen) over a sandbox copy of the corpus:
flip, zoom, pan, turn, pages, full screen, slide show, resize, delete / undo, reopen.
Any exception fails the run.  All file changes are fenced into the sandbox.

    tests/fuzz.py [steps] [seed]"""

import os
import random
import shutil
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
STEPS = int(sys.argv[1]) if len(sys.argv) > 1 else 1500
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 7
sys.argv = [sys.argv[0], "-k", "nothing-to-run"]
src = open(os.path.join(HERE, "test_viewer.py")).read().split("# ---------------------------------------------------------------- run")[0]
src = src.replace("HERE = os.path.dirname(os.path.abspath(__file__))", f"HERE = {HERE!r}")
exec(compile(src, "test_viewer.py", "exec"))

errors = []
sys.excepthook = lambda t, v, tb: errors.append("".join(traceback.format_exception(t, v, tb)))
d = os.path.join(SANDBOX, "fuzz")
shutil.copytree(CORPUS, d)
os.remove(os.path.join(d, "manifest.json"))
rnd = random.Random(SEED)
TARGET = os.path.join(SANDBOX, "fuzz-target")
os.makedirs(TARGET, exist_ok=True)
explorer_cfg(sort=[0, 0], show_hidden=False)
ANSWER["lossy"] = "Rotate and save"
w = window(os.path.join(d, "jpeg_basic.jpg"))
counts = {}


def act(name, fn):
    counts[name] = counts.get(name, 0) + 1
    fn()


actions = [
    ("next", 30, lambda: w.navigate(1, user=True)),
    ("prev", 12, lambda: w.navigate(-1, user=True)),
    ("goto", 4, lambda: w.go_to(rnd.randrange(max(1, len(w.items))))),
    ("wheel", 10, lambda: w.canvas.zoom_by(1.2 ** rnd.choice([-3, -1, 1, 2, 4]),
                                            (rnd.uniform(0, 2000), rnd.uniform(0, 1300)))),
    ("pan", 8, lambda: w.canvas.pan(rnd.uniform(-900, 900), rnd.uniform(-900, 900))),
    ("fit", 3, w.fit),
    ("actual", 3, w.actual_size),
    ("turn", 4, lambda: w.rotate(rnd.choice([1, -1]))),
    ("page", 3, lambda: w.set_page(w.page + rnd.choice([1, -1]))),
    ("full", 2, w.toggle_full),
    ("slides", 1, lambda: (w.start_slideshow(), pump(0.05), w.leave_full())),
    ("resize", 3, lambda: w.resize(rnd.randrange(500, 1800), rnd.randrange(400, 1100))),
    ("delete", 1, w.delete_current),
    ("undo", 2, w.undo_last),
    ("info", 2, lambda: w.toggle_panel("info_panel")),
    ("strip", 2, lambda: w.toggle_panel("filmstrip")),
    ("move", 1, lambda: w.transfer(TARGET, True)),
    ("copyto", 1, lambda: w.transfer(TARGET, False)),
    ("zoomz", 2, lambda: w.canvas.toggle_fit_actual()),
    ("stripclick", 2, lambda: w.go_to(rnd.randrange(max(1, len(w.items))))),
    ("space", 2, w.space),
    ("copy", 1, w.copy),
    ("keys", 4, lambda: QTest.keyClick(w, rnd.choice([Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up,
                                                       Qt.Key.Key_Down, Qt.Key.Key_PageDown, Qt.Key.Key_Home]))),
]
weights = [a[1] for a in actions]
t0 = time.time()
for i in range(STEPS):
    name, _, fn = rnd.choices(actions, weights)[0]
    try:
        act(name, fn)
    except Exception:
        errors.append(f"step {i} {name}:\n" + traceback.format_exc())
    pump(rnd.choice([0, 0, 0.005, 0.02, 0.08]))
    if errors:
        break
pump(1.0)
for k in list(APP.store.jobs):
    pass
print(f"{STEPS} steps in {time.time() - t0:.1f} s, actions: {counts}")
print(f"cache {APP.store.total_bytes() / D.MB:.0f} MB, jobs left {len(APP.store.jobs)}, rss {_rss_mb()} MB")
if os.path.exists(V.LOG):
    print("error log exists:", V.LOG)
for e in errors[:3]:
    print("ERROR", e)
print(f"{0 if errors else 1} passed, {1 if errors else 0} failed")      # last line: one run = one check
sys.stdout.flush()
os._exit(1 if errors else 0)
