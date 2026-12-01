#!/usr/bin/env python3
"""Taskbar on any edge (notes/taskbar-geometry.md): saved spots stay inside the work area.

Screenless: no DISPLAY (no screen size: spots are only kept inside the taskbar's work area), a
throwaway state folder and stand-in geometry files through NFUA_TASKBAR_GEOMETRY_FILE (and the old names as fallbacks). Runs the
real `nfua-window-memory mpv-geometry` / `browser-args` (`chrome-args`) commands, which use the same load() as
`track --restore`.  Usage: python3 tests/edges_test.py   (prints `N passed, M failed`)
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
WM = os.path.join(os.path.dirname(HERE), "nfua-window-memory")
W = tempfile.mkdtemp(prefix="wm-edges-")
SPOT_DIR = os.path.join(W, "state", "nfua", "window-memory", "spots")       # the new state folder
LOGF = os.path.join(W, "state", "nfua", "window-memory", "nfua-window-memory.log")
passed, failed = 0, []

BAR = 92
EDGES = {   # stand-in files as the taskbar writes them at 200 % on the 4K screen
    "bottom": ([0, 2160 - BAR, 3840, BAR], [0, 0, 3840, 2160 - BAR]),
    "top": ([0, 0, 3840, BAR], [0, BAR, 3840, 2160 - BAR]),
    "left": ([0, 0, 124, 2160], [124, 0, 3840 - 124, 2160]),
    "right": ([3840 - 124, 0, 124, 2160], [0, 0, 3840 - 124, 2160]),
}


def check(name, cond, detail=""):
    global passed
    if cond:
        passed += 1
        print("PASS", name)
    else:
        failed.append(name)
        print("FAIL", name, detail)


DROP = ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "QT_SCREEN_SCALE_FACTORS", "QT_SCALE_FACTOR",
        "GDK_SCALE") + tuple(p + k for p in ("NFUA_WINDOW_MEMORY_", "WINDOW_MEMORY_")
                             for k in ("SCALE", "SCREEN", "XDOTOOL", "MONITORS", "XRANDR"))


def env(geofile, lib=None, **extra):
    """No display, no session bus, no scale variables, a throwaway HOME: only what a check sets."""
    e = {k: v for k, v in os.environ.items() if k not in DROP and not k.endswith("_SCALE")}
    for k in ("NFUA_COMMON", "NFUA_TASKBAR_GEOMETRY_FILE"):
        e.pop(k, None)
    if geofile:
        e["NFUA_TASKBAR_GEOMETRY_FILE"] = geofile
    e.update(XDG_STATE_HOME=os.path.join(W, "state"),
             XDG_RUNTIME_DIR=os.path.join(W, "run"), NFUA_COMMON=lib or os.path.join(W, "no-library"),
             HOME=os.path.join(W, "home"), XDG_CONFIG_HOME=os.path.join(W, "home", ".config"))
    e.update(extra)
    return e


def save(name, line):
    d = SPOT_DIR
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, name), "w") as f:
        f.write(line + "\n")


def mpv(name, geofile, lib=None, **extra):
    out = subprocess.run([sys.executable, WM, "mpv-geometry", name], env=env(geofile, lib, **extra),
                         capture_output=True, text=True, timeout=20).stdout.strip()
    if not out:
        return None
    wh, x, y = out.split("+")
    w, h = wh.split("x")
    return int(x), int(y), int(w), int(h)


def write_bar(edge, path=None, edges=None, monitor=(0, 0, 3840, 2160)):
    rect, wa = (edges or EDGES)[edge]
    path = path or os.path.join(W, "geometry-%s.json" % edge)
    with open(path, "w") as f:
        json.dump({"version": 1, "edge": edge, "rect": rect, "shown_rect": rect, "workarea": wa,
                   "scale": 2, "monitor": list(monitor), "future_key": {"kept": True}}, f)
    return path


def inside(geo, wa, frame=(2, 60)):
    x, y, w, h = geo
    l, t = frame
    return x >= wa[0] and y >= wa[1] and x + w + 2 * l <= wa[0] + wa[2] and y + h + t + l <= wa[1] + wa[3]


# spots that touch every edge of the screen (frame borders 2 px, title 60 px, as at 200 %)
SPOTS = {"topleft": "0 0 1600 1000 2 60", "bottomright": "2200 1090 1636 1000 2 60",
         "full": "0 0 3836 2098 2 60", "middle": "1000 600 1600 900 2 60"}
for n, line in SPOTS.items():
    save(n, line)
missing = os.path.join(W, "no-such-file.json")

# ---- no taskbar file: exactly the old result
for n, line in SPOTS.items():
    v = [int(x) for x in line.split()]
    check("no file: %s spot unchanged" % n, mpv(n, missing) == tuple(v[:4]), str(mpv(n, missing)))
# ---- every edge, the bottom too (H-25): inside the work area, size kept where it fits, middle spot untouched
f = write_bar("bottom")
g = mpv("bottomright", f)
check("bottom bar: a spot reaching under the bar is pulled above it (H-25)",
      g and inside(g, EDGES["bottom"][1]) and g[1] + g[3] + 62 == 2160 - BAR and g[2:] == (1636, 1000), str(g))
for edge in ("bottom", "top", "left", "right"):
    f = write_bar(edge)
    wa = EDGES[edge][1]
    for n in SPOTS:
        g = mpv(n, f)
        check("%s bar: %s spot inside the work area %s" % (edge, n, wa), g and inside(g, wa), str(g))
    check("%s bar: a spot already inside is not moved" % edge, mpv("middle", f) == (1000, 600, 1600, 900))
    g = mpv("topleft", f)
    check("%s bar: a spot that fits keeps its size" % edge, g and g[2:] == (1600, 1000), str(g))
    g = mpv("full", f)
    check("%s bar: a too-big spot shrinks to the work area" % edge,
          g and g[2] + 4 <= wa[2] and g[3] + 62 <= wa[3] and (g[2] < 3836 or g[3] < 2098), str(g))
# ---- chrome-args uses the same spot (logical px = screen px / the desktop's REAL scale)
f = write_bar("left")


def chrome(name, geofile, lib=None, **extra):
    return subprocess.run([sys.executable, WM, "chrome-args", name], env=env(geofile, lib, **extra),
                          capture_output=True, text=True, timeout=20).stdout.split()


out = chrome("topleft", f, QT_SCREEN_SCALE_FACTORS="2")
check("left bar at 200 %: chrome-args starts right of the bar", "--window-position=62,0" in out
      and "--window-size=800,500" in out, str(out))
out = chrome("topleft", f, QT_SCREEN_SCALE_FACTORS="HDMI-0=1;")
check("left bar at 100 %: chrome-args in screen px", "--window-position=124,0" in out
      and "--window-size=1600,1000" in out, str(out))
out = chrome("topleft", f, GDK_SCALE="2")
check("GDK_SCALE=2 is read too", "--window-position=62,0" in out, str(out))
out = chrome("middle", missing, NFUA_WINDOW_MEMORY_SCALE="1.5")
# 150 %: each edge to the logical number Chrome maps nearest to it (1000 -> 667 = 1000.5 -> floor 1000;
# until 2026-11-26 666 = 999, one px off; the right edge 2600 -> 1733 -> ceil 2599.5 = 2600)
check("a 150 % scale: 1000 600 1600 900 -> 667,400 / 1066x600", "--window-position=667,400" in out
      and "--window-size=1066,600" in out, str(out))
out = chrome("middle", f)
check("no variable, no Xfce answer: the taskbar file's scale (2)", "--window-position=500,300" in out, str(out))
out = chrome("middle", missing)
check("nothing says a scale: 1 (screen px)", "--window-position=1000,600" in out, str(out))
import glob   # noqa: E402
REAL_LIB = os.environ.get("NFUA_COMMON") or next(
    (os.path.dirname(os.path.dirname(p)) for p in sorted(glob.glob(os.path.join(
        os.path.dirname(os.path.dirname(HERE)), "*", "nfua_common", "scale.py"))) if "-dev" not in p), "")
if REAL_LIB and os.path.isdir(os.path.join(REAL_LIB, "nfua_common")):
    out = chrome("middle", missing, REAL_LIB, QT_SCREEN_SCALE_FACTORS="2")
    check("through the shared library's desktop_scale: 2", "--window-position=500,300" in out, str(out))
# ---- fractional scales (Wave B, 2026-11-26): Chrome's logical px back to the same screen px, launch after launch.
# Chrome turns --window-position / --window-size into screen px as the enclosing rectangle: left / top =
# floor(L x k), right / bottom = ceil((L + size) x k) (measured with Chrome on a private screen at
# Xft DPI 120 / 144 / 168, factor 1: 803,400 801x600 at 125 % -> 1003 500 1002x750; 571,343 914x514 at
# 175 % -> 999 600 1600x900). Each launch saves what Chrome made, so the next one starts from it.
import math   # noqa: E402


def chrome_px(lx, ly, lw, lh, k):
    x, y = math.floor(lx * k), math.floor(ly * k)
    return x, y, math.ceil((lx + lw) * k) - x, math.ceil((ly + lh) * k) - y


def args(out):
    pos = next(a for a in out if a.startswith("--window-position="))
    size = next(a for a in out if a.startswith("--window-size="))
    x, y = (int(v) for v in pos.split("=")[1].split(","))
    w, h = (int(v) for v in size.split("=")[1].split(","))
    return x, y, w, h


FRACTIONAL_SPOTS = ("1003 601 1597 899", "998 597 1603 905", "1201 333 1405 777", "999 1001 1001 999")
for k in ("1.25", "1.5", "1.75"):
    worst, trail = 0, []
    for i, spot in enumerate(FRACTIONAL_SPOTS):
        name = "frac-%s-%d" % (k, i)
        want = tuple(int(v) for v in spot.split())
        geo = want
        for _launch in range(6):
            save(name, "%d %d %d %d 2 60" % geo)
            geo = chrome_px(*args(chrome(name, missing, NFUA_WINDOW_MEMORY_SCALE=k)), float(k))
            edges = (geo[0] - want[0], geo[1] - want[1], geo[0] + geo[2] - want[0] - want[2],
                     geo[1] + geo[3] - want[1] - want[3])
            worst = max(worst, max(abs(e) for e in edges))
        trail.append((spot, geo))
    check("%s %%: Chrome's window comes back with every edge within 1 px, for 6 launches in a row (no creep)"
          % int(float(k) * 100), worst <= 1, "worst %d px: %s" % (worst, trail))
# whole scales: exactly the old numbers (each divided and cut), odd ones too: nothing changes on this PC (2.0)
for spot in ("1001 601 1599 899", "1000 600 1600 900", "3 7 1601 1003"):
    save("whole", spot + " 2 60")
    v = [int(n) for n in spot.split()]
    for k in ("2", "1", "3"):
        got = args(chrome("whole", missing, NFUA_WINDOW_MEMORY_SCALE=k))
        check("%s00 %%: %s -> each number divided and cut, as before" % (k, spot),
              got == tuple(int(n / int(k)) for n in v), str(got))
save("middle", SPOTS["middle"])
# no Qt / GDK variable (a program started outside the session): Xfce's window scaling factor is the
# WHOLE part only (1 at 150 %); the font DPI says the rest. A stand-in xfconf-query answers.
fakebin = os.path.join(W, "fakebin")
os.makedirs(fakebin, exist_ok=True)


def fake_xfconf(factor, dpi=None):
    with open(os.path.join(fakebin, "xfconf-query"), "w") as fh:
        fh.write("#!/bin/sh\ncase \"$*\" in\n"
                 "  *WindowScalingFactor*) echo %s;;\n" % factor +
                 ("  */Xft/DPI*) echo %s;;\n" % dpi if dpi else "") +
                 "  *) echo 'Property does not exist' >&2; exit 1;;\nesac\n")
    os.chmod(os.path.join(fakebin, "xfconf-query"), 0o755)


PATHX = fakebin + os.pathsep + os.environ.get("PATH", "")
for k, dpi in (("1.25", 120), ("1.5", 144), ("1.75", 168)):
    fake_xfconf(1, dpi)
    want = args(chrome("middle", missing, NFUA_WINDOW_MEMORY_SCALE=k))
    for lib_name, lib_dir in (("no library", None), ("the shared library", REAL_LIB or None)):
        if lib_name != "no library" and not lib_dir:
            continue
        out = chrome("middle", missing, lib_dir, PATH=PATHX)
        check("%s %%, %s, no Qt variable: Xfce's factor 1 x %d dpi / 96 = %s (not the factor alone)"
              % (int(float(k) * 100), lib_name, dpi, k), out and args(out) == want, (out, want))
    # a taskbar file at that scale (its `scale` is the scale in force) wins over Xfce's factor
    fake_xfconf(1)
    bf = write_bar("bottom", os.path.join(W, "bar-%s.json" % k))
    with open(bf) as fh:
        d = json.load(fh)
    d.update(scale=float(k), gtk_scale=1)
    with open(bf, "w") as fh:
        json.dump(d, fh)
    out = chrome("middle", bf, PATH=PATHX)
    check("%s %%, no Qt variable: the taskbar file's scale %s wins over Xfce's whole factor 1"
          % (int(float(k) * 100), k), out and args(out) == want, (out, want))
# 200 % (this PC): Xfce's factor 2 and no DPI set -> 2, as before
fake_xfconf(2)
out = chrome("middle", missing, PATH=PATHX)
check("200 %, no Qt variable: Xfce's factor 2, no DPI set -> 500,300 / 800x450 as before",
      "--window-position=500,300" in out and "--window-size=800,450" in out, str(out))
fake_xfconf(2, 96)
out = chrome("middle", missing, REAL_LIB or None, PATH=PATHX)
check("200 %, no Qt variable: Xfce's factor 2 x 96 dpi -> 2", "--window-position=500,300" in out, str(out))
out = chrome("middle", missing, REAL_LIB or None, PATH=PATHX, QT_SCREEN_SCALE_FACTORS="2")
check("200 % with the session's Qt variable (this PC's sign-in): 500,300 / 800x450",
      "--window-position=500,300" in out and "--window-size=800,450" in out, str(out))
# ---- Wave C: with the shared library (0.2.37 or newer) Xfce's scale is the library's scale.from_xfconf,
# not this file's fallback (kept only for running without the library); an older library is not trusted.
def stand_in_lib(folder, version, xfconf_answer):
    os.makedirs(os.path.join(folder, "nfua_common"), exist_ok=True)
    with open(os.path.join(folder, "nfua_common", "__init__.py"), "w") as fh:
        fh.write("__version__ = %r\n"
                 "def require(api=1, version=None):\n"
                 "    if version and tuple(map(int, version.split('.'))) > tuple(map(int, __version__.split('.'))):\n"
                 "        raise SystemExit('nfua_common %%s is too old: this app needs %%s' %% (__version__, version))\n"
                 "    return __version__\n" % version)
    with open(os.path.join(folder, "nfua_common", "scale.py"), "w") as fh:
        fh.write("def from_qt_env(env=None):\n    return None\n"
                 "def from_gdk_env(env=None):\n    return None\n"
                 "def from_xfconf(timeout=1.0):\n    return %r\n"
                 "def shell_scale_if_set():\n    return None\n" % xfconf_answer)
    return folder


fake_xfconf(2)                                   # this file's fallback would say 2
want175 = args(chrome("middle", missing, NFUA_WINDOW_MEMORY_SCALE="1.75"))
new_lib = stand_in_lib(os.path.join(W, "lib-0237"), "0.2.37", 1.75)
out = chrome("middle", missing, new_lib, PATH=PATHX)
check("library 0.2.37: Xfce's scale is the library's scale.from_xfconf (1.75), not the app's own reading (2)",
      out and args(out) == want175, (out, want175))
old_lib = stand_in_lib(os.path.join(W, "lib-0236"), "0.2.36", 1.75)
out = chrome("middle", missing, old_lib, PATH=PATHX)
check("library 0.2.36 (too old, nfua_common.require refuses): the plain fallback (2), the launch still works",
      "--window-position=500,300" in out and "--window-size=800,450" in out, str(out))
_logf = LOGF
logged = open(_logf).read() if os.path.exists(_logf) else ""
check("... and the too-old library is logged", "too old" in logged, logged[-300:])
import ast   # noqa: E402
_src = open(WM, encoding="utf-8").read()
_fn = {n.name: n for n in ast.walk(ast.parse(_src)) if isinstance(n, ast.FunctionDef)}
check("nfua-window-memory asks for nfua_common 0.2.37 (nfua_common.require)",
      'LIB_VERSION = "0.2.37"' in _src and "nfua_common.require(1, LIB_VERSION)" in ast.unparse(_fn["_scale_lib"]))
check("with the library, scale() calls scale.from_xfconf (the app's xfce_scale only in the no-library branch)",
      "lib.from_xfconf()" in ast.unparse(_fn["scale"]))
# ---- the real screen size (no fixed 3840 x 2160): an off-screen spot comes back inside it
save("away", "5000 3000 2400 1400 2 60")
check("no display: the spot is kept as saved (no guessed screen)",
      mpv("away", missing) == (5000, 3000, 2400, 1400), str(mpv("away", missing)))
g = mpv("away", missing, NFUA_WINDOW_MEMORY_SCREEN="1920x1080")
check("a 1920 x 1080 screen: the spot is pulled inside it", g == (1720, 880, 1920, 1080), str(g))
g = mpv("away", missing, NFUA_WINDOW_MEMORY_SCREEN="3840x2160")
check("a 3840 x 2160 screen: as before", g == (3640, 1960, 2400, 1400), str(g))
# ---- no X display / no libX11 (Wave B2: no xdotool any more): a friendly message, logged once, nothing crashes
r = subprocess.run([sys.executable, WM, "track", "t", "--class", "x", "--timeout", "1"],
                   env=env(missing), capture_output=True, text=True, timeout=20)
check("track without a display: exit 1 + a friendly sentence", r.returncode == 1
      and "cannot open the X display" in r.stderr and "neither put back nor remembered" in r.stderr
      and "Traceback" not in r.stderr, (r.returncode, r.stderr))
logged = open(LOGF).read() if os.path.exists(LOGF) else ""
check("... and it is logged in the new log file", logged.count("cannot open the X display") == 1, logged[-300:])
r = subprocess.run([sys.executable, WM, "mpv-geometry", "middle"],
                   env=env(missing, DISPLAY=":100999"), capture_output=True, text=True, timeout=20)
check("mpv-geometry with a display nobody serves still prints the spot", r.stdout.strip() == "1600x900+1000+600"
      and "Traceback" not in r.stderr, (r.stdout, r.stderr[-300:]))
probe = r"""
import ctypes, ctypes.util, importlib.machinery, importlib.util, sys
ctypes.util.find_library = lambda name: None                  # libX11 not installed
_real = ctypes.CDLL
class _NoX11(_real):
    def __init__(self, name, *a, **k):
        if name and "X11" in str(name):
            raise OSError("%s: cannot open shared object file" % name)
        _real.__init__(self, name, *a, **k)
ctypes.CDLL = _NoX11
loader = importlib.machinery.SourceFileLoader("wm", sys.argv[1])
spec = importlib.util.spec_from_loader("wm", loader); wm = importlib.util.module_from_spec(spec); loader.exec_module(wm)
print("RC", wm.main(["track", "t", "--pid", "1", "--timeout", "1"]))
print("SIZE", wm.screen_size())
"""
r = subprocess.run([sys.executable, "-c", probe, WM], capture_output=True, text=True, timeout=20,
                   env=env(missing, DISPLAY=":100999"))
check("track without libX11: exit 1 + a friendly sentence", "RC 1" in r.stdout
      and "libX11 is not installed" in r.stderr and "Traceback" not in r.stderr, (r.stdout, r.stderr[-300:]))
check("screen_size() without libX11 = unknown (None), no crash", "SIZE None" in r.stdout, r.stdout)
_src_wm = open(WM, encoding="utf-8").read()
check("the recorder runs no helper program: no xdotool / xprop in nfua-window-memory's code",
      not re.search(r"run\((XDOTOOL|\"xprop\"|\"xdotool\")", _src_wm) and "XDOTOOL" not in _src_wm, "")
# ---- a broken file = no taskbar
bad = os.path.join(W, "broken.json")
with open(bad, "w") as fh:
    fh.write("{not json")
check("broken file: spot unchanged", mpv("topleft", bad) == (0, 0, 1600, 1000))
# ---- a library with nfua_common.taskbar is asked first (the stand-in says top; the file says left)
lib = os.path.join(W, "lib")
os.makedirs(os.path.join(lib, "nfua_common"), exist_ok=True)
open(os.path.join(lib, "nfua_common", "__init__.py"), "w").close()
with open(os.path.join(lib, "nfua_common", "taskbar.py"), "w") as fh:
    fh.write("def geometry():\n    return {'edge': 'top', 'workarea': %r}\n" % (EDGES["top"][1],))
g = mpv("topleft", write_bar("left"), lib)
check("library's taskbar.geometry() is used when present", g and g[1] == BAR and g[0] == 0, str(g))

# ---- without the library: $NFUA_TASKBAR_GEOMETRY_FILE, else <runtime>/nfua/taskbar/geometry.json
run = os.path.join(W, "run")
newf = os.path.join(run, "nfua", "taskbar", "geometry.json")
os.makedirs(os.path.dirname(newf), exist_ok=True)
write_bar("left", newf)
g = mpv("topleft", None)
check("no library: <runtime>/nfua/taskbar/geometry.json is read when env var is unset (left bar)", g and g[0] == 124, str(g))
g = mpv("topleft", write_bar("top"))
check("no library: $NFUA_TASKBAR_GEOMETRY_FILE wins over the runtime file (top bar)", g and g[1] == BAR and g[0] == 0, str(g))
os.remove(newf)
g = mpv("topleft", None)
check("no library, no file: spot unchanged", g == (0, 0, 1600, 1000), str(g))

# ---- two monitors (H-25): each spot stays on its own monitor, clamped to that monitor's work area.
# Stand-in monitor list through NFUA_WINDOW_MEMORY_MONITORS (and a stand-in xrandr for the parser), the
# bar on monitor 1 (1920 x 1080 at 0,0, 40 px bar), monitor 2 at 1920,0 has no bar.
TB = 40
DUAL = {"bottom": ([0, 1080 - TB, 1920, TB], [0, 0, 1920, 1080 - TB]),
        "top": ([0, 0, 1920, TB], [0, TB, 1920, 1080 - TB]),
        "left": ([0, 0, TB, 1080], [TB, 0, 1920 - TB, 1080]),
        "right": ([1920 - TB, 0, TB, 1080], [0, 0, 1920 - TB, 1080])}
MON1, MON2 = (0, 0, 1920, 1080), (1920, 0, 1920, 1080)
MONS = "1920x1080+0+0 1920x1080+1920+0"
save("second", "2400 200 1000 600 2 60")         # well inside monitor 2
save("second-low", "2400 600 1000 600 2 60")     # monitor 2, bottom edge 1262 > 1080
save("first-low", "300 500 1000 600 2 60")       # monitor 1, bottom edge 1162 > 1080
save("first-left", "10 100 800 600 2 60")        # monitor 1, at its left edge
for edge in ("bottom", "top", "left", "right"):
    f = write_bar(edge, os.path.join(W, "dual-%s.json" % edge), DUAL, MON1)
    wa1 = DUAL[edge][1]
    g = mpv("second", f, NFUA_WINDOW_MEMORY_MONITORS=MONS, NFUA_WINDOW_MEMORY_SCREEN="3840x1080")
    check("two monitors, %s bar on monitor 1: a spot on monitor 2 stays where it was" % edge,
          g == (2400, 200, 1000, 600), str(g))
    g = mpv("second-low", f, NFUA_WINDOW_MEMORY_MONITORS=MONS, NFUA_WINDOW_MEMORY_SCREEN="3840x1080")
    check("two monitors, %s bar: a spot hanging off monitor 2 comes back inside monitor 2, not monitor 1" % edge,
          g and inside(g, MON2) and g[0] == 2400 and g[2:] == (1000, 600), str(g))
    for n in ("first-low", "first-left"):
        g = mpv(n, f, NFUA_WINDOW_MEMORY_MONITORS=MONS, NFUA_WINDOW_MEMORY_SCREEN="3840x1080")
        check("two monitors, %s bar: %s spot inside monitor 1's work area %s" % (edge, n, wa1),
              g and inside(g, wa1), str(g))
# monitors unknown (no display): a spot off the bar's monitor is left alone, one on it is clamped
f = write_bar("left", os.path.join(W, "dual-left.json"), DUAL, MON1)
g = mpv("second", f, NFUA_WINDOW_MEMORY_SCREEN="3840x1080")
check("monitors unknown: a spot off the bar's monitor is not dragged onto it", g == (2400, 200, 1000, 600), str(g))
g = mpv("first-left", f, NFUA_WINDOW_MEMORY_SCREEN="3840x1080")
check("monitors unknown: a spot on the bar's monitor is kept right of a left bar", g and g[0] == TB, str(g))
# the xrandr parser, through a stand-in xrandr (DISPLAY set to a display nobody serves)
fake = os.path.join(W, "fake-xrandr")
with open(fake, "w") as fh:
    fh.write("#!/bin/sh\n[ \"$1\" = --listmonitors ] || exit 1\n"
             "echo 'Monitors: 2'\necho ' 0: +*OUT-1 1920/527x1080/296+0+0  OUT-1'\n"
             "echo ' 1: +OUT-2 1920/527x1080/296+1920+0  OUT-2'\n")
os.chmod(fake, 0o755)
f = write_bar("bottom", os.path.join(W, "dual-bottom.json"), DUAL, MON1)
g = mpv("second-low", f, DISPLAY=":100999", NFUA_WINDOW_MEMORY_XRANDR=fake, NFUA_WINDOW_MEMORY_SCREEN="3840x1080")
check("xrandr --listmonitors is read: a monitor-2 spot stays on monitor 2", g and inside(g, MON2) and g[0] == 2400, str(g))
g = mpv("first-low", f, DISPLAY=":100999", NFUA_WINDOW_MEMORY_XRANDR=fake, NFUA_WINDOW_MEMORY_SCREEN="3840x1080")
check("xrandr --listmonitors is read: a monitor-1 spot is pulled above the bottom bar",
      g and inside(g, DUAL["bottom"][1]), str(g))
g = mpv("second", f, NFUA_WINDOW_MEMORY_MONITORS="", NFUA_WINDOW_MEMORY_SCREEN="3840x1080")
check("an empty monitor list = monitors unknown", g == (2400, 200, 1000, 600), str(g))

# --- Wave B1 G13: NAME must be a plain file name; a temp file per process; XGetClassHint freed ---
outside = os.path.join(W, "state", "outside")
with open(outside, "w") as fh:
    fh.write("700 300 1200 800\n")       # a spot file OUTSIDE the state folder: ../outside must not reach it
for bad in ("../outside", outside, "..", ".", "a/b", ""):
    for cmd in ("mpv-geometry", "chrome-args"):
        r = subprocess.run([sys.executable, WM, cmd, bad], capture_output=True, text=True, env=env(None))
        check("NAME %r refused by %s (exit 2, nothing printed)" % (bad, cmd),
              r.returncode == 2 and not r.stdout.strip() and "plain file name" in r.stderr,
              (r.returncode, r.stdout, r.stderr[-200:]))
r = subprocess.run([sys.executable, WM, "track", "../evil", "--pid", "1"], capture_output=True, text=True,
                   env=env(None))
check("track ../evil refused before anything runs (exit 2)", r.returncode == 2, (r.returncode, r.stderr[-200:]))
check("nothing written outside the state folder", not any(os.path.exists(os.path.join(d, "evil")) for d in
      (os.path.join(W, "state"), os.path.dirname(SPOT_DIR), os.path.join(W, "state", "nfua"))))
save("plain.name-1", "900 500 1600 1000 2 62")
check("a plain name with dots / dashes still works", mpv("plain.name-1", None) == (900, 500, 1600, 1000),
      str(mpv("plain.name-1", None)))

# save(): this process's own NAME.tmp<pid>; another recorder's half-written NAME.tmp is left alone
probe = r"""
import importlib.machinery, importlib.util, json, os, sys
loader = importlib.machinery.SourceFileLoader("wm", sys.argv[1])
spec = importlib.util.spec_from_loader("wm", loader); wm = importlib.util.module_from_spec(spec); loader.exec_module(wm)
os.makedirs(wm.STATE, exist_ok=True)
other = os.path.join(wm.STATE, "same.tmp")
open(other, "w").write("half written by another recorder")
seen = []
real = os.replace
def rec(a, b):
    seen.append(os.path.basename(a)); real(a, b)
os.replace = rec
wm.save("same", (10, 20, 300, 400), (2, 62))
os.replace = real
try:
    wm.save("../escape", (1, 2, 300, 400))
    esc = "saved"
except ValueError:
    esc = "refused"
print(json.dumps({"tmp": seen, "pid": os.getpid(), "other": open(other).read(),
                  "spot": open(os.path.join(wm.STATE, "same")).read(), "escape": esc,
                  "left": sorted(n for n in os.listdir(wm.STATE) if n.startswith("same.tmp"))}))
"""
r = subprocess.run([sys.executable, "-c", probe, WM], capture_output=True, text=True, env=env(None))
try:
    d = json.loads(r.stdout)
except ValueError:
    d = {}
check("save() renames its own NAME.tmp<pid>", d.get("tmp") == ["same.tmp%d" % d.get("pid", -1)], r.stdout + r.stderr[-300:])
check("save() leaves another recorder's NAME.tmp alone", d.get("other") == "half written by another recorder", str(d))
check("save() wrote the spot", d.get("spot") == "10 20 300 400 2 62\n", str(d))
check("save() leaves no temp file of its own", d.get("left") == ["same.tmp"], str(d))
check("save() refuses a ../ name itself", d.get("escape") == "refused", str(d))

# PreMap._class frees both XGetClassHint strings: a stand-in libX11 object (screenless) ...
probe = r"""
import ctypes, importlib.machinery, importlib.util, json, sys
loader = importlib.machinery.SourceFileLoader("wm", sys.argv[1])
spec = importlib.util.spec_from_loader("wm", loader); wm = importlib.util.module_from_spec(spec); loader.exec_module(wm)
libc = ctypes.CDLL(None); libc.strdup.restype = ctypes.c_void_p; libc.strdup.argtypes = [ctypes.c_char_p]
libc.free.argtypes = [ctypes.c_void_p]
made, freed = [], []
class FakeX:
    def XGetClassHint(self, dpy, win, hint):
        h = ctypes.cast(hint, ctypes.POINTER(ctypes.c_void_p))
        h[0] = libc.strdup(b"wmtest"); h[1] = libc.strdup(b"Wmtest"); made.extend([h[0], h[1]]); return 1
    def XFree(self, p):
        p = p if isinstance(p, int) else p.value
        freed.append(p); libc.free(p); return 1
pm = object.__new__(wm.PreMap); pm.ct = ctypes; pm.X = FakeX(); pm.dpy = None
name = pm._class(1)
print(json.dumps({"name": name, "made": made, "freed": freed}))
"""
r = subprocess.run([sys.executable, "-c", probe, WM], capture_output=True, text=True, env=env(None))
try:
    d = json.loads(r.stdout)
except ValueError:
    d = {}
check("PreMap._class reads the instance name", d.get("name") == "wmtest", r.stdout + r.stderr[-300:])
check("PreMap._class XFree()s res_name and res_class", d and sorted(d["made"]) == sorted(d["freed"]), str(d))

# ... and on a private Xvfb (:100 and up, never :0): 40000 lookups of a real window's WM_CLASS must not grow
# the process (two leaked strings per lookup were about 2.5 MB here)
probe = r"""
import ctypes, importlib.machinery, importlib.util, json, sys
loader = importlib.machinery.SourceFileLoader("wm", sys.argv[1])
spec = importlib.util.spec_from_loader("wm", loader); wm = importlib.util.module_from_spec(spec); loader.exec_module(wm)
pm = wm.PreMap("^wmtest$"); X = pm.X
X.XCreateSimpleWindow.restype = ctypes.c_ulong
X.XCreateSimpleWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_int] * 2 + [ctypes.c_uint] * 3 + [ctypes.c_ulong] * 2
class Hint(ctypes.Structure):
    _fields_ = [("res_name", ctypes.c_char_p), ("res_class", ctypes.c_char_p)]
X.XSetClassHint.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(Hint)]
win = X.XCreateSimpleWindow(pm.dpy, pm.root, 0, 0, 100, 100, 0, 0, 0)
X.XSetClassHint(pm.dpy, win, ctypes.byref(Hint(b"wmtest", b"Wmtest"))); X.XSync(pm.dpy, 0)
def rss():
    return int(open("/proc/self/statm").read().split()[1]) * 4096
for _ in range(2000):
    pm._class(win)
a = rss()
for _ in range(40000):
    n = pm._class(win)
print(json.dumps({"name": n, "grew": rss() - a}))
"""
xvfb = shutil.which("Xvfb")
if not xvfb:
    print("NOT TESTED PreMap._class on a private Xvfb (no Xvfb)")
else:
    xp = disp = None
    for n in range(100, 200):
        if os.path.exists("/tmp/.X%d-lock" % n) or os.path.exists("/tmp/.X11-unix/X%d" % n):
            continue
        rfd, wfd = os.pipe()
        xp = subprocess.Popen([xvfb, ":%d" % n, "-displayfd", str(wfd), "-screen", "0", "800x600x24",
                               "-nolisten", "tcp"], pass_fds=(wfd,), stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL)
        os.close(wfd)
        with os.fdopen(rfd) as fh:
            disp = fh.read().strip()
        if disp:
            break
        xp.wait()
        xp = None
    try:
        if not disp or int(disp) < 100:
            check("a private Xvfb :100 or up", False, repr(disp))
        else:
            r = subprocess.run([sys.executable, "-c", probe, WM], capture_output=True, text=True, timeout=120,
                               env=env(None, DISPLAY=":" + disp))
            try:
                d = json.loads(r.stdout)
            except ValueError:
                d = {}
            check("Xvfb :%s: PreMap._class reads the real WM_CLASS" % disp, d.get("name") == "wmtest",
                  r.stdout + r.stderr[-300:])
            check("Xvfb :%s: 40000 WM_CLASS lookups grow the process by < 512 KB" % disp,
                  d.get("grew") is not None and d["grew"] < 512 * 1024, str(d))
    finally:
        if xp:
            xp.terminate()
            try:
                xp.wait(5)
            except subprocess.TimeoutExpired:
                xp.kill()
                xp.wait()

# the screenless naming suite (tests/names_test.py) rides along here until apps.toml gives it a row of its own
# (that row and this one then set NFUA_WM_SPLIT=1); its own summary line is counted by the harness
names_failed = False
if not os.environ.get("NFUA_WM_SPLIT"):
    r = subprocess.run([sys.executable, os.path.join(HERE, "names_test.py")], capture_output=True, text=True, timeout=300)
    sys.stdout.write(r.stdout + r.stderr[-2000:])
    names_failed = r.returncode != 0
print("%d passed, %d failed%s" % (passed, len(failed), (": " + "; ".join(failed)) if failed else ""))
sys.exit(1 if failed or names_failed else 0)
