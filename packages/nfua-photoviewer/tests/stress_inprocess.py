#!/usr/bin/env python3
"""Close/teardown stress inside one process (offscreen): windows closed while decodes,
animations, slide shows, panels, rotations and moves are still running; rapid open/close
cycles; files deleted / renamed / folders removed while shown.  Any exception (also in
worker threads) or a growing RSS / thread count fails the run.

    PYTHONDEVMODE=1 python3 -X faulthandler tests/stress_inprocess.py [cycles]"""

import os
import random
import shutil
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
CYCLES = int(sys.argv[1]) if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else 300
sys.argv = [sys.argv[0], "-k", "nothing-to-run"]
src = open(os.path.join(HERE, "test_viewer.py")).read().split("# ---------------------------------------------------------------- run")[0]
exec(compile(src.replace("HERE = os.path.dirname(os.path.abspath(__file__))", f"HERE = {HERE!r}"), "test_viewer.py", "exec"))

errors = []
sys.excepthook = lambda t, v, tb: errors.append("main: " + "".join(traceback.format_exception(t, v, tb)))
threading.excepthook = lambda a: errors.append(f"thread {a.thread.name}: " +
                                               "".join(traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback)))
_orig_qt = D.qt_message


def qt_msg(mode, ctx, msg):                  # Qt warnings about deleted objects / painters are bugs too
    if any(w in msg for w in ("QPainter", "deleted", "QObject::", "QThread", "Timers cannot")):
        if getattr(D._tls, "sink", None) is None:
            errors.append("qt: " + msg)
    _orig_qt(mode, ctx, msg)


from PyQt6.QtCore import qInstallMessageHandler
qInstallMessageHandler(qt_msg)

rnd = random.Random(5)
box = os.path.join(SANDBOX, "life")
shutil.copytree(CORPUS, box)
os.remove(os.path.join(box, "manifest.json"))
huge = [os.path.join(ROOT, "huge", n) for n in ("huge_tiff_20000x14000.tif", "huge_png_16000x10000.png",
                                                 "huge_jpeg_12000x9000.jpg")]
pics = sorted(os.path.join(box, n) for n in os.listdir(box))
target = os.path.join(SANDBOX, "life-target")
os.makedirs(target, exist_ok=True)
explorer_cfg(sort=[0, 0], show_hidden=False)
APP.cfg["slideshow_speed"] = 150


def rss():
    with open("/proc/self/statm") as f:
        return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") // (1 << 20)


def busy_close(i):
    """Open a window, start something long, close it at a random moment."""
    p = rnd.choice(pics + huge[:1])
    APP.cfg["info_panel"] = rnd.random() < 0.4
    APP.cfg["filmstrip"] = rnd.random() < 0.4
    w = APP.open(p)
    what = rnd.choice(["decode", "zoom", "anim", "slides", "turn", "move", "full", "region", "relist", "flip"])
    try:
        if what == "zoom":
            w.canvas.zoom_by(3)
        elif what == "anim":
            w.open_path(os.path.join(box, rnd.choice(["gif_anim.gif", "webp_anim.webp", "apng_anim.png", "avif_anim.avif"])))
        elif what == "slides":
            w.start_slideshow()
        elif what == "turn":
            pump(0.03)
            w.rotate(rnd.choice([1, -1]))
        elif what == "move":
            pump(0.03)
            if w.path and os.path.exists(w.path):
                w.transfer(target, rnd.random() < 0.5)
        elif what == "full":
            w.open_path(huge[2])
            pump(0.02)
            w.canvas.set_zoom(1.0)
        elif what == "region":
            w.open_path(os.path.join(box, "svg.svg"))
            pump(0.02)
            w.canvas.set_zoom(6)
        elif what == "relist":
            w.relist()
        elif what == "flip":
            for _ in range(5):
                w.navigate(1)
    except Exception:
        errors.append(f"cycle {i} {what}:\n" + traceback.format_exc())
    pump(rnd.choice([0, 0.003, 0.02, 0.08, 0.2]))
    w.close()
    pump(rnd.choice([0, 0.01, 0.05]))
    return what


def external_changes():
    """Files changing under an open window."""
    d = os.path.join(SANDBOX, "ext")
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    for n in ("jpeg_basic.jpg", "png_rgb.png", "webp_lossy.webp", "gif_anim.gif"):
        shutil.copy2(os.path.join(CORPUS, n), d)
    w = window(os.path.join(d, "jpeg_basic.jpg"))
    os.remove(os.path.join(d, "png_rgb.png"))              # next one vanished
    w.navigate(1)
    pump(0.3)
    w.open_path(os.path.join(d, "webp_lossy.webp"))
    pump(0.3)
    os.rename(w.path, w.path + ".renamed")                  # the shown one renamed
    w.reload_if_changed()
    w.navigate(1)
    w.navigate(-1)
    pump(0.3)
    w.delete_current()
    w.copy()
    w.rotate(1)
    w.properties = lambda: None
    shutil.rmtree(d)                                        # the whole folder gone ("drive unmounted")
    for _ in range(6):
        w.navigate(1)
        pump(0.05)
    w.relist()
    w.reload_if_changed()
    w.toggle_panel("info_panel")
    w.toggle_panel("filmstrip")
    pump(0.4)
    w.toggle_panel("info_panel")
    w.toggle_panel("filmstrip")
    w.undo_last()
    w.close()
    pump(0.2)


def cancelled_dialogs():
    """Every dialog answered with Cancel / closed half-way."""
    from PyQt6.QtWidgets import QDialog
    d = os.path.join(SANDBOX, "dlg")
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    for n in ("jpeg_basic.jpg", "webp_lossy.webp", "png_rgb.png"):
        shutil.copy2(os.path.join(CORPUS, n), d)
    FD.ask = lambda *a, **k: FD.Result(via="qt", cancelled=True)     # Copy to / Move to: cancelled
    w = window(os.path.join(d, "jpeg_basic.jpg"))
    before = sorted(os.listdir(d))
    w.make_copy()                                   # save dialog cancelled
    w.open_dialog()                                 # open dialog cancelled
    w.transfer(None, True)                          # choose folder cancelled
    w.transfer(None, False)
    ANSWER["lossy"], ANSWER["conflict"] = "Cancel", "Cancel"
    w.open_path(os.path.join(d, "webp_lossy.webp"))
    wait(lambda: shown(w))
    w.rotate(1)                                     # lossy question cancelled
    shutil.copy2(os.path.join(d, "webp_lossy.webp"), os.path.join(target, "webp_lossy.webp"))
    w.transfer(target, True)                        # name conflict cancelled
    ANSWER["lossy"], ANSWER["conflict"] = "Rotate and save", "Keep both"
    QDialog.exec = lambda self: (self.show(), pump(0.05), self.reject())[2]
    w.properties()                                  # properties opened and closed
    w.zoom_menu()
    w.show_zoom_popup()
    w.zoom_popup.close()
    pump(0.3)
    if sorted(os.listdir(d)) != before or w.canvas.pic.width != 300:
        errors.append(f"cancelled dialogs changed something: {sorted(os.listdir(d))} {w.canvas.pic.width}")
    w.close()
    pump(0.2)


t0 = time.time()
print(f"start: rss {rss()} MB, threads {threading.active_count()}", flush=True)
samples = []
kinds = {}
for i in range(CYCLES):
    k = busy_close(i)
    kinds[k] = kinds.get(k, 0) + 1
    if i % 50 == 49:
        end = time.time() + 20                       # let running decodes finish (they hold memory)
        while time.time() < end and (APP.store.pool.pending() or (APP.thumbs.pool and APP.thumbs.pool.pending())):
            pump(0.05)
        pump(0.3)
        APP.trim_memory()
        samples.append((rss(), threading.active_count()))
        print(f"  cycle {i + 1}: rss {samples[-1][0]} MB, threads {samples[-1][1]}, errors {len(errors)}", flush=True)
    if errors:
        break
try:
    cancelled_dialogs()
except Exception:
    errors.append("cancelled dialogs:\n" + traceback.format_exc())
try:
    external_changes()
except Exception:
    errors.append("external changes:\n" + traceback.format_exc())
pump(1.0)
print(f"{CYCLES} close cycles {kinds} in {time.time() - t0:.0f} s; windows left {len(APP.windows)}, "
      f"jobs left {len(APP.store.jobs)}")
if len(samples) >= 3:
    growth = samples[-1][0] - samples[1][0]
    print(f"rss growth after warm-up: {growth} MB; threads {samples[1][1]} -> {samples[-1][1]}")
    if growth > 150:
        errors.append(f"memory grows: {samples}")
    if samples[-1][1] > samples[1][1] + 4:
        errors.append(f"threads grow: {samples}")
seen = set()
for e in errors:
    key = e.splitlines()[-1][:120]
    if key in seen:
        continue
    seen.add(key)
    print("ERROR", e[-1800:])
print(f"{len(errors)} errors")
print(f"{0 if errors else 1} passed, {1 if errors else 0} failed")      # last line: one run = one check
sys.stdout.flush()
os._exit(1 if errors else 0)
