#!/usr/bin/env python3
"""Runs inside tests/desktop_apps.sh: Snip against the Taskbar, Desktop, Action Center, Search
and Task Manager test instances on a private screen.

For each app: Print while its popup / panel is open (overlay appears, the very first drag is
saved and shows what was on screen), window mode (W) picks its window exactly, the app is still
alive afterwards and logged no error.  Sections: taskbar desktop ac search taskmgr editor
"""
import json
import os
import subprocess
import sys
import time

from nfua_common.testing import keys     # the harness's key sender (never xdotool key)

W, C = os.environ["W"], os.environ["C"]


def app(new):
    """Another app's folder under C: the new name first (the library's apps.folder), the old one while it is there."""
    from nfua_common import apps
    return apps.folder(new, apps_dir=C) or os.path.join(C, new)
assert os.environ.get("DISPLAY") not in (None, ":0", ":0.0") and os.environ["HOME"] == os.path.join(W, "home")
PY = sys.executable
XDO = "/usr/bin/xdotool"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # this checkout
SNIP = os.path.join(ROOT, "snip.py")
OUT = os.environ["SNIP_DIR"]
SECTIONS = ["taskbar", "desktop", "ac", "search", "taskmgr", "editor"]
ONLY = [a for a in sys.argv[1:] if a in SECTIONS] or SECTIONS
results, procs, notes = [], {}, []


def sh(*argv, **kw):
    try:
        return subprocess.run([str(a) for a in argv], capture_output=True, text=True, timeout=kw.pop("timeout", 30), **kw).stdout.strip()
    except subprocess.TimeoutExpired:
        return ""


def spawn(name, *argv, **kw):
    err = open(os.path.join(W, f"stderr-{name}.txt"), "w")
    out = open(os.path.join(W, f"stdout-{name}.txt"), "w")
    p = subprocess.Popen(argv, stdout=out, stderr=err, **kw)
    procs[name] = p
    return p


def wait(cond, timeout=8.0, step=0.1):
    end = time.time() + timeout
    v = None
    while time.time() < end:
        try:
            v = cond()
        except Exception:
            v = None
        if v:
            return v
        time.sleep(step)
    return v


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"  {'ok  ' if ok else 'FAIL'} {name}" + (f"  ({detail})" if detail and not ok else ""), flush=True)
    return bool(ok)


def note(text):
    notes.append(text)
    print(f"  note {text}", flush=True)


def x(*a):
    """xdotool for the mouse; keys go through nfua_common.testing.keys (XTest, hidden screen only)."""
    a = [str(v) for v in a]
    if a[0] == "key":
        return keys.press(a[1])
    if a[0] == "keydown":
        return keys.hold(a[1])
    if a[0] == "keyup":
        return keys.release(a[1])
    subprocess.run([XDO, *a], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def snip_windows():
    """[(id, w, h)] of visible Snip windows."""
    out = []
    for wid in sh(XDO, "search", "--onlyvisible", "--class", "snip").split():
        g = sh(XDO, "getwindowgeometry", wid)
        if "Geometry:" in g:
            w, h = g.split("Geometry:")[1].split()[0].split("x")
            out.append((wid, int(w), int(h)))
    return out


def overlay_up():
    return any(w >= 3800 for _, w, _h in snip_windows())


def files():
    return sorted(os.listdir(OUT))


SHOT = r"""
import sys
from PyQt6.QtGui import QGuiApplication
a = QGuiApplication(sys.argv)
a.primaryScreen().grabWindow(0).save(sys.argv[1])
"""
CMP = r"""
import sys
from PyQt6.QtGui import QImage
ref, snip = QImage(sys.argv[1]), QImage(sys.argv[2])
x0, y0 = int(sys.argv[3]), int(sys.argv[4])
w, h = snip.width(), snip.height()
same = total = 0
step = max(1, min(w, h) // 120)
for y in range(0, h, step):
    for x in range(0, w, step):
        total += 1
        same += snip.pixel(x, y) == ref.pixel(x0 + x, y0 + y)
print(w, h, same, total)
"""


def reference():
    path = os.path.join(W, "shots", f"ref-{time.time():.3f}.png")
    subprocess.run([PY, "-c", SHOT, path], env=dict(os.environ, QT_SCREEN_SCALE_FACTORS="", QT_SCALE_FACTOR="1"),
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return path


def press_print():
    x("key", "Print")
    return wait(overlay_up, 3, 0.01)


def drag_snip(label, rect, ref=None, min_same=0.97):
    """Left-drag rect = (x0, y0, x1, y1) in real pixels on the overlay; checks the saved file."""
    x0, y0, x1, y1 = rect
    before = files()
    # human pace (40 ms steps): while another app's menu holds the mouse, Snip reads
    # the pointer every 6 ms, and xdotool would otherwise finish the drag within 1 ms
    x("mousemove", x0, y0)
    time.sleep(0.04)
    x("mousedown", 1)
    time.sleep(0.04)
    x("mousemove", (x0 + x1) // 2, (y0 + y1) // 2)
    time.sleep(0.04)
    x("mousemove", x1, y1)
    time.sleep(0.04)
    x("mouseup", 1)
    new = wait(lambda: [f for f in files() if f not in before], 4)
    if not check(f"{label}: first drag saved", new and len(new) == 1, f"{new}"):
        return None
    path = os.path.join(OUT, new[0])
    time.sleep(0.2)
    if ref:
        out = sh(PY, "-c", CMP, ref, path, x0, y0, env=dict(os.environ, QT_QPA_PLATFORM="offscreen")).split()
        ok = len(out) == 4 and (int(out[0]), int(out[1])) == (x1 - x0 + 1, y1 - y0 + 1) and int(out[2]) / int(out[3]) >= min_same
        check(f"{label}: the snip shows what was on screen (popup included)", ok, f"{out}")
    wait(lambda: not overlay_up(), 3)
    return path


def window_snip(label, px, py, want_size, button=1):
    """Print, W, click at (px, py): the saved picture must be exactly want_size."""
    before = files()
    if not check(f"{label}: Print opens the overlay", press_print()):
        return
    x("keydown", "w")                   # a human-length tap: while a panel holds the keyboard
    time.sleep(0.05)                    # Snip reads the keys every 6 ms (xdotool's tap is < 1 ms)
    x("keyup", "w")
    x("mousemove", px, py)
    time.sleep(0.25)
    x("mousedown", button)
    time.sleep(0.05)
    x("mouseup", button)
    new = wait(lambda: [f for f in files() if f not in before], 4)
    size = None
    if new:
        time.sleep(0.2)
        size = tuple(map(int, sh(PY, "-c", "import sys\nfrom PyQt6.QtGui import QImage\ni=QImage(sys.argv[1]);print(i.width(),i.height())",
                                 os.path.join(OUT, new[0]), env=dict(os.environ, QT_QPA_PLATFORM="offscreen")).split()))
    check(f"{label}: window mode captures exactly that window", size == tuple(want_size), f"got {size}, want {want_size}")
    if overlay_up():
        x("key", "Escape")
    wait(lambda: not overlay_up(), 3)


def frame_rect(wid):
    """Outer (xfwm4 frame) rect of a client window in real pixels."""
    geo = dict(l.split("=") for l in sh(XDO, "getwindowgeometry", "--shell", wid).split() if "=" in l)
    ext = sh("xprop", "-id", wid, "_NET_FRAME_EXTENTS")
    l = r = t = b = 0
    if "=" in ext:
        l, r, t, b = [int(v) for v in ext.split("=")[1].replace(",", " ").split()]
    return int(geo["X"]) - l, int(geo["Y"]) - t, int(geo["WIDTH"]) + l + r, int(geo["HEIGHT"]) + t + b


def alive(name):
    return procs[name].poll() is None


def errors_in(path, words=("Traceback", "Fatal Python error", "Segmentation fault")):
    try:
        t = open(path, errors="replace").read()
    except OSError:
        return ""
    for w_ in words:
        if w_ in t:
            return t[t.index(w_):][:300].replace("\n", " | ")
    return ""


def take_clipboard():
    subprocess.run([PY, "-c", "import sys\nfrom PyQt6.QtCore import QTimer\nfrom PyQt6.QtGui import QGuiApplication\n"
                    "a=QGuiApplication(sys.argv);a.clipboard().setText('x');QTimer.singleShot(200,a.quit);a.exec()"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ------------------------------------------------------------------ start everything
def start_all():
    DESKTOP = os.path.join(app("nfua-desktop"), "desktop.py")
    TASKBAR = os.path.join(app("nfua-taskbar"), "taskbar.py")
    spawn("desktop", PY, DESKTOP)
    check("Desktop starts", wait(lambda: sh(PY, DESKTOP, "--status").startswith("{"), 15))
    spawn("taskbar", PY, TASKBAR)
    check("Taskbar starts", wait(lambda: json.loads(sh(PY, TASKBAR, "--status")).get("rect"), 15))
    spawn("ac", PY, os.path.join(app("nfua-actioncenter"), "run.py"), "--daemon")
    sys.path.insert(0, app("nfua-actioncenter"))
    import run as acrun
    globals()["acrun"] = acrun
    check("Action Center starts", wait(lambda: acrun.ask("STATS"), 15))
    S = app("nfua-search")
    spawn("searchd", PY, os.path.join(S, "searchd.py"))
    last = {}

    def sd(cmd):
        last[cmd] = sh(PY, os.path.join(S, "searchd.py"), cmd)
        return last[cmd]
    ok = (wait(lambda: "pid" in sd("ping"), 15)
          and wait(lambda: '"state": "idle"' in sd("status"), 180))   # sweeps run suites side by side
    detail = ""
    if not ok:              # say why: what searchd answered and the end of its stderr
        try:
            tail = open(os.path.join(W, "stderr-searchd.txt")).read()[-600:]
        except OSError:
            tail = ""
        detail = (f"ping {last.get('ping', '')[:200]!r} status {last.get('status', '')[:400]!r}"
                  f" stderr {tail!r}").replace("\n", " ")
    check("searchd starts and indexes", ok, detail)
    spawn("flyout", PY, os.path.join(S, "run.py"), "--daemon")
    check("Search flyout starts", wait(lambda: sh(PY, os.path.join(S, "run.py"), "--stats").startswith("OK"), 20))
    TM = os.path.join(app("nfua-taskmgr"), "build", "nfua-taskmgr")
    spawn("taskmgr", TM)
    check("Task Manager starts", wait(lambda: sh(TM, "--test", "dump"), 15))
    spawn("snipd", PY, SNIP, "--daemon")
    sock = os.path.join(os.environ["XDG_RUNTIME_DIR"], f"snip{os.environ['DISPLAY']}.sock")
    check("Snip daemon starts", wait(lambda: os.path.exists(sock), 10))
    watch = os.path.join(ROOT, "snip-print-watch")
    if not os.path.exists(watch):
        watch = os.path.join(W, "snip-print-watch")
        subprocess.run(["gcc", "-O2", "-Wall", "-Wno-format-truncation", "-o", watch,
                        os.path.join(ROOT, "snip-print-watch.c"), "-lX11", "-lXi"], check=True)
    spawn("watch", watch)
    time.sleep(1.0)


def ac_stats():
    r = acrun.ask("STATS")
    return json.loads(r) if r else None


def fly_stats():
    out = sh(PY, os.path.join(app("nfua-search"), "run.py"), "--stats")
    return json.loads(out[3:]) if out.startswith("OK ") else {}


# ------------------------------------------------------------------ sections
def taskbar():
    print("Taskbar:")
    TASKBAR = os.path.join(app("nfua-taskbar"), "taskbar.py")
    x("mousemove", 1900, 2110, "click", 3)             # context menu on an empty part of the bar
    time.sleep(0.7)
    ref = reference()
    if check("Print works while a taskbar menu is open", press_print()):
        drag_snip("taskbar menu", (1500, 1500, 2700, 2159), ref)
    x("key", "Escape")
    time.sleep(0.3)
    # the bar's size from the taskbar itself (its height is a setting and changed 92 -> 80)
    bar = json.loads(sh(PY, os.path.join(app("nfua-taskbar"), "taskbar.py"), "--status") or "{}").get("rect") or [0, 0, 3840, 92]
    window_snip("taskbar", 1900, 2159 - bar[3] // 2, (bar[2], bar[3]))
    check("Taskbar still running, no error logged", alive("taskbar") and not errors_in(os.environ["NFUA_TASKBAR_LOG"])
          and not errors_in(os.path.join(W, "stderr-taskbar.txt")), errors_in(os.environ["NFUA_TASKBAR_LOG"]))
    st = json.loads(sh(PY, TASKBAR, "--status"))
    check("Taskbar still answers", bool(st.get("rect")))


def desktop():
    print("Desktop:")
    DESKTOP = os.path.join(app("nfua-desktop"), "desktop.py")
    x("mousemove", 2600, 900, "click", 3)              # desktop context menu
    time.sleep(0.7)
    ref = reference()
    if check("Print works while the desktop menu is open", press_print()):
        drag_snip("desktop menu", (2300, 700, 3500, 1700), ref)
    x("key", "Escape")
    time.sleep(0.3)
    window_snip("desktop", 3000, 400, (3840, 2160))
    n0 = len(json.loads(sh(PY, DESKTOP, "--status"))["items"])
    check("Desktop still running, no error logged", alive("desktop") and not errors_in(os.environ["NFUA_DESKTOP_LOG"])
          and not errors_in(os.path.join(W, "stderr-desktop.txt")), errors_in(os.environ["NFUA_DESKTOP_LOG"]))
    # a right-drag on the overlay (editor) must not leave a context menu / selection on the desktop
    press_print()
    x("mousemove", 2500, 600, "mousedown", 3, "mousemove", 2800, 800, "mousemove", 3000, 1000, "mouseup", 3)
    time.sleep(0.9)
    x("key", "Escape")
    wait(lambda: not snip_windows(), 3)
    time.sleep(0.4)
    st = json.loads(sh(PY, DESKTOP, "--status"))
    menus = sh(XDO, "search", "--onlyvisible", "--class", "desktop.py").split()
    check("snipping over the desktop leaves it untouched (no menu, same icons)",
          len(st["items"]) == n0 and len(menus) <= 1, f"items {n0}->{len(st['items'])}, windows {menus}")
    take_clipboard()


def ac():
    print("Action Center:")
    acrun.ask("SHOW")
    st = wait(lambda: (lambda s: s if s and s["visible"] else None)(ac_stats()), 4)
    if not check("panel opens", st):
        return
    gx, gy, gw, gh = [v * 2 for v in st["geometry"]]
    ref = reference()
    if check("Print works while the Action Center is open", press_print()):
        drag_snip("action center", (gx - 300, gy + 200, min(3839, gx + gw - 1), gy + 1200), ref)
    st2 = ac_stats()
    note(f"Action Center after a snip: {'still open' if st2 and st2['visible'] else 'closed'}")
    if not (st2 and st2["visible"]):
        acrun.ask("SHOW")
        wait(lambda: (lambda s: s and s["visible"])(ac_stats()), 4)
    window_snip("action center panel", gx + gw // 2, gy + gh // 2, (gw, gh))
    # the Screen snip tile: the panel must be gone before Snip grabs the screen
    acrun.ask("SHOW")
    st = wait(lambda: (lambda s: s if s and s["visible"] else None)(ac_stats()), 4)
    if st and "snip" in st["geom"]["tiles"]:
        tx, ty, tw, th = st["geom"]["tiles"]["snip"]
        t0 = time.time()
        x("mousemove", (st["geometry"][0] + tx + tw // 2) * 2 + 1, (st["geometry"][1] + ty + th // 2) * 2 + 1)
        time.sleep(0.05)
        x("click", 1)
        log = os.path.join(os.environ["NFUA_AC_STUB"], "actions.log")
        ran = wait(lambda: "snip" in open(log).read(), 3, 0.01)
        hidden = not (ac_stats() or {}).get("visible", True)
        check("Screen snip tile: panel is hidden before Snip is started", ran and hidden,
              f"ran={bool(ran)} hidden={hidden} after {time.time() - t0:.2f} s")
        # what the tile runs for real: the snip command, right now
        ref = reference()
        subprocess.Popen([PY, SNIP], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if check("  the snip command opens the overlay", wait(overlay_up, 3, 0.01)):
            drag_snip("  tile snip (no panel in the picture)", (gx - 200, gy + 300, min(3839, gx + gw - 1), gy + 900), ref)
    else:
        check("Screen snip tile exists", False, f"{st and list(st['geom']['tiles'])}")
    check("Action Center still running, no error logged", alive("ac") and not errors_in(os.environ["NFUA_AC_LOG"])
          and not errors_in(os.path.join(W, "stderr-ac.txt")), errors_in(os.environ["NFUA_AC_LOG"]))
    acrun.ask("HIDE")
    take_clipboard()


def search():
    print("Search:")
    RUN = os.path.join(app("nfua-search"), "run.py")
    sh(PY, RUN, "--show")
    st = wait(lambda: (lambda s: s if s.get("visible") else None)(fly_stats()), 5)
    if not check("flyout opens", st):
        return
    keys.type_text("snip", step=0.04)
    time.sleep(0.8)
    st = fly_stats()
    k = st.get("scale", 2)
    gx, gy, gw, gh = [int(v * k) for v in st["geometry"]]
    text = json.dumps(st)
    check("typing 'snip' finds the Snip app", "net.local.snip.desktop" in text or '"Snip"' in text, text[:300])
    ref = reference()
    if check("Print works while Search is open", press_print()):
        drag_snip("search flyout", (gx + 10, gy + 10, gx + gw - 10, gy + gh - 10), ref)
    st2 = fly_stats()
    note(f"Search after a snip: {'still open' if st2.get('visible') else 'closed'}")
    if not st2.get("visible"):
        sh(PY, RUN, "--show")
        wait(lambda: fly_stats().get("visible"), 5)
    window_snip("search flyout", gx + gw // 2, gy + gh // 2, (gw, gh))
    # Enter on the Snip result: the flyout must be gone before Snip grabs the screen (dry run: logged only)
    if not fly_stats().get("visible"):
        sh(PY, RUN, "--query", "snip")
        time.sleep(0.8)
    x("key", "Return")
    time.sleep(0.6)
    check("Enter on the Snip result closes the flyout", not fly_stats().get("visible"))
    ran = open(os.path.join(W, "stdout-flyout.txt")).read()
    check("  and would run the snip command (dry run)", "RUN" in ran and ".local/bin/snip" in ran, ran[-300:])
    check("Search still running, no error logged", alive("flyout") and alive("searchd")
          and not errors_in(os.path.join(W, "stderr-flyout.txt")), errors_in(os.path.join(W, "stderr-flyout.txt")))
    sh(PY, RUN, "--quit") if False else None
    x("key", "Escape")
    take_clipboard()


def taskmgr():
    print("Task Manager:")
    TM = os.path.join(app("nfua-taskmgr"), "build", "nfua-taskmgr")
    wid = wait(lambda: sh(XDO, "search", "--onlyvisible", "--class", "nfua-taskmgr").split(), 8)
    if not check("window is up", wid):
        return
    wid = wid[-1]
    fx, fy, fw, fh = frame_rect(wid)
    x("mousemove", fx + fw // 2, fy + fh // 2, "click", 3)      # row context menu
    time.sleep(0.7)
    ref = reference()
    if check("Print works while a Task Manager menu is open", press_print()):
        drag_snip("task manager menu", (max(0, fx), max(0, fy), min(3839, fx + fw - 1), min(2159, fy + fh - 1)), ref, 0.90)
    x("key", "Escape")
    time.sleep(0.4)
    window_snip("task manager", fx + fw // 2, fy + 20, (fw, fh))
    dump = sh(TM, "--test", "dump")
    check("Task Manager still running and answering", alive("taskmgr") and bool(dump))
    err = errors_in(os.path.join(W, "stderr-taskmgr.txt"), ("ASSERT", "Segmentation", "terminate called"))
    check("Task Manager logged no error", not err, err)
    # how it lists Snip's own processes
    try:
        d = json.loads(dump)
        hits = []

        def walk(o, path=""):
            if isinstance(o, dict):
                if any(isinstance(v, str) and "snip" in v.lower() for v in o.values()):
                    hits.append({k: v for k, v in o.items() if isinstance(v, (str, int, float, bool))})
                for k_, v in o.items():
                    walk(v, path + "/" + str(k_))
            elif isinstance(o, list):
                for v in o:
                    walk(v, path)
        walk(d)
        note("Task Manager lists Snip as: " + json.dumps(hits[:4])[:500])
    except ValueError:
        note("Task Manager dump is not JSON: " + dump[:200])
    take_clipboard()


def editor():
    print("Snip editor window with the taskbar and Task Manager:")
    TASKBAR = os.path.join(app("nfua-taskbar"), "taskbar.py")
    press_print()
    x("mousemove", 600, 500, "mousedown", 3, "mousemove", 900, 700, "mousemove", 1200, 900, "mouseup", 3)
    ed = wait(lambda: [w_ for w_ in snip_windows() if w_[1] < 3800], 4)
    if not check("editor opens", ed):
        return
    time.sleep(1.0)
    st = json.loads(sh(PY, TASKBAR, "--status"))
    text = json.dumps(st)
    i = text.lower().find("snip")
    check("editor window shows up on the taskbar", i >= 0, text[:300])
    if i >= 0:
        note("taskbar entry: " + text[max(0, i - 200):i + 200])
    fx, fy, fw, fh = frame_rect(ed[-1][0])
    check("editor has a normal title bar (xfwm4 frame)", fh > ed[-1][2], f"frame {fw}x{fh}, client {ed[-1][1]}x{ed[-1][2]}")
    check("editor is fully on screen, above the taskbar", fx >= 0 and fy >= 0 and fy + fh <= 2068 and fx + fw <= 3840,
          f"{fx},{fy} {fw}x{fh}")
    x("key", "Escape")
    check("editor closes", wait(lambda: not snip_windows(), 3))
    take_clipboard()


def main():
    print(f"display {os.environ['DISPLAY']}, workdir {W}")
    start_all()
    try:
        for s in ONLY:
            globals()[s]()
            if overlay_up():
                x("key", "Escape")
                time.sleep(0.3)
        print("Snip:")
        log = open(os.environ["SNIP_LOG"]).read() if os.path.exists(os.environ["SNIP_LOG"]) else ""
        check("Snip daemon and watcher still running", alive("snipd") and alive("watch"))
        check("no crash in snip.log / stderr", "crash:" not in log and not errors_in(os.path.join(W, "stderr-snipd.txt")),
              log[log.find("crash:"):][:300] if "crash:" in log else errors_in(os.path.join(W, "stderr-snipd.txt")))
        held = log.count("keyboard still held")
        note(f"snip.log: {log.count('overlay on screen')} overlays, {log.count('saved ')} saved, "
             f"{held} 'keyboard still held', {log.count('keyboard grabbed after')} late keyboard grabs")
    finally:
        for p in procs.values():
            if p.poll() is None:
                p.terminate()
        time.sleep(0.5)
        for p in procs.values():
            if p.poll() is None:
                p.kill()
    bad = results.count(False)
    print(f"\n{len(results) - bad}/{len(results)} checks passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
