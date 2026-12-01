#!/usr/bin/env python3
"""Window-manager test: the real app (run.py, ×2 metrics, Qt scaling off) under a real xfwm4 with
the user's xfwm4 settings and theme, on the private Xvfb of the shared harness (tests/all.sh). Mouse only (xdotool
mousemove/mousedown/up, never `xdotool key`). Checks the size hints xfwm4 gets, edge and corner
drags against the minimum, the dock appearing and going without jumps, a mode switch while
docked followed by a narrow drag, maximise/restore, half-screen snap, the Programmer layouts at
those sizes, and the saved size/place/maximised state across a restart."""

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time

D = os.environ.get("DISPLAY", "")
if D in ("", ":0", ":0.0") or not os.environ.get("W"):
    sys.exit("refusing: run through tests/all.sh (shared hidden-screen harness) (DISPLAY=%r)" % D)

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
W = os.environ["W"]
X = "/usr/bin/xdotool"
PASS = 0
FAIL = []


def ok(cond, what):
    global PASS
    if cond:
        PASS += 1
    else:
        FAIL.append(what)
        print("FAIL", what, flush=True)


def eq(got, want, what):
    ok(got == want, "%s: got %r, want %r" % (what, got, want))


def sh(*a):
    return subprocess.run(a, capture_output=True, text=True).stdout


# ---- xfwm4 with the user's settings (copied into the sandbox, read only from the real home)
xml = os.path.join(os.environ["REAL_HOME"], ".config/xfce4/xfconf/xfce-perchannel-xml/xfwm4.xml")
dst = os.path.join(os.environ["HOME"], ".config/xfce4/xfconf/xfce-perchannel-xml")
os.makedirs(dst, exist_ok=True)
if os.path.exists(xml):
    shutil.copy(xml, dst)
# the user's xfwm4 theme lives in ~/.local/share/themes: link it into the sandbox data dir
# (without it xfwm4 silently falls back to its Default theme with 5 px borders)
def current_theme():
    """The window theme the user's xfwm4 settings name (else the shell's own theme name)."""
    try:
        with open(xml, encoding="utf-8") as fh:
            m = re.search(r'name="theme"\s+type="string"\s+value="([^"]+)"', fh.read())
        if m:
            return m.group(1)
    except OSError:
        pass
    from nfua_common import signin
    return signin.OUR_THEME


THEME = current_theme()
real_theme = os.path.join(os.environ["REAL_HOME"], ".local/share/themes", THEME)
if not os.path.isdir(real_theme):
    real_theme = os.path.join("/usr/share/themes", THEME)
tdir = os.path.join(os.environ["XDG_DATA_HOME"], "themes")
os.makedirs(tdir, exist_ok=True)
if os.path.isdir(real_theme) and not os.path.exists(os.path.join(tdir, THEME)):
    os.symlink(real_theme, os.path.join(tdir, THEME))


def png_size(path):
    with open(path, "rb") as fh:
        head = fh.read(24)
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


XW = os.path.join(real_theme, "xfwm4")
WANT_EXTENTS = (png_size(os.path.join(XW, "left-active.png"))[0], png_size(os.path.join(XW, "right-active.png"))[0],
                png_size(os.path.join(XW, "title-1-active.png"))[1], png_size(os.path.join(XW, "bottom-active.png"))[1])
wm = subprocess.Popen(["xfwm4", "--replace"], stdout=open(os.path.join(W, "xfwm4.log"), "w"),
                      stderr=subprocess.STDOUT)
time.sleep(1.5)
theme = sh("xfconf-query", "-c", "xfwm4", "-p", "/general/theme").strip()
print("xfwm4 theme setting:", theme or "(default)", "- expected frame extents", WANT_EXTENTS)

env = dict(os.environ)
env.pop("NFUA_CALC_SCALE", None)
env["QT_SCREEN_SCALE_FACTORS"] = "2"
RUN = [sys.executable, os.path.join(ROOT, "run.py")]
cfg = os.path.join(os.environ["XDG_CONFIG_HOME"], "nfua", "calc", "settings.json")
if os.path.exists(cfg):
    os.unlink(cfg)


def start(*args):
    p = subprocess.Popen(RUN + list(args), env=env, stdout=subprocess.DEVNULL,
                         stderr=open(os.path.join(W, "app.log"), "a"))
    for _ in range(60):
        if win():
            break
        time.sleep(0.1)
    time.sleep(0.8)
    return p


def state():
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(3)
    s.connect(os.environ["NFUA_CALC_SERVER"])
    s.sendall(b"STATE\n")
    data = b""
    while True:
        part = s.recv(4096)
        if not part:
            break
        data += part
    s.close()
    return json.loads(data.decode())


def win():
    for wid in sh(X, "search", "--class", "nfua-calc").split():
        if "IsViewable" in sh("xwininfo", "-id", wid):
            return wid
    return None


def geo(wid):
    d = {}
    for line in sh("xwininfo", "-id", wid).splitlines():
        line = line.strip()
        for k in ("Absolute upper-left X", "Absolute upper-left Y", "Width", "Height"):
            if line.startswith(k + ":"):
                d[k.split()[-1]] = int(line.split(":")[1])
    return d["X"], d["Y"], d["Width"], d["Height"]


def frame(wid):
    return sh("xwininfo", "-id", wid, "-tree").split("Parent window id: ")[1].split()[0]


def extents(wid):
    out = sh("xprop", "-id", wid, "_NET_FRAME_EXTENTS")
    return tuple(int(v) for v in out.split("=")[1].split(",")) if "=" in out else None


B = [2]   # border width, set from the frame once the window is mapped


def left(fx):
    return fx + (B[0] - 1) // 2          # inside the left border


def right(fx, fw):
    return fx + fw - 1 - (B[0] - 1) // 2  # inside the right border


def bottom(fy, fh):
    return fy + fh - 1 - (B[0] - 1) // 2


def wmstate(wid):
    return sh("xprop", "-id", wid, "_NET_WM_STATE")


def hints(wid):
    out = sh("xprop", "-id", wid, "WM_NORMAL_HINTS")
    for line in out.splitlines():
        if "minimum size" in line:
            a = line.split(":")[1].split("by")
            return int(a[0]), int(a[1])
    return None


def at(x, y):
    sh(X, "mousemove", str(x), str(y))
    time.sleep(0.05)
    sh(X, "mousemove_relative", "0", "1")
    sh(X, "mousemove_relative", "--", "0", "-1")
    time.sleep(0.12)


def drag(x0, y0, dx, dy, steps=12):
    at(x0, y0)
    sh(X, "mousedown", "1")
    time.sleep(0.12)
    for i in range(1, steps + 1):
        sh(X, "mousemove", str(x0 + dx * i // steps), str(y0 + dy * i // steps))
        time.sleep(0.025)
    time.sleep(0.15)
    sh(X, "mouseup", "1")
    time.sleep(0.5)


def double_click_title(f):
    fx, fy, fw, _fh = geo(f)
    at(fx + fw // 2, fy + 12)
    sh(X, "click", "--repeat", "2", "--delay", "100", "1")
    time.sleep(0.9)


app = start()
w = win()
ok(w is not None, "window mapped under xfwm4")
f = frame(w)
x, y, cw, ch = geo(w)
ext = extents(w)
eq(theme, THEME, "xfwm4 theme setting")
eq(ext, WANT_EXTENTS, "xfwm4 really draws %s (frame extents l,r,t,b)" % THEME)
if ext:
    B[0] = ext[0]
eq(hints(w), (640, 1000), "size hint: Standard minimum in device pixels (320x500 logical x2)")
st = state()
eq((st["mode"], st["min"]), ("standard", [640, 1000]), "app reports the same minimum")

# ---- edges and corners
fx, fy, fw, fh = geo(f)
drag(right(fx, fw), fy + fh // 2, -800, 0)
eq(geo(w)[2], 640, "right edge drag stops at the minimum width")
fx, fy, fw, fh = geo(f)
drag(fx + fw // 2, bottom(fy, fh), 0, -900)
eq(geo(w)[3], 1000, "bottom edge drag stops at the minimum height")
fx, fy, fw, fh = geo(f)
drag(right(fx, fw), bottom(fy, fh), 700, 300)
x, y, cw, ch = geo(w)
ok(cw >= 1300 and ch >= 1290, "corner drag grows both (%dx%d)" % (cw, ch))
st = state()
ok(st["docked"], "history docked when wide (%d)" % cw)
eq(st["size"], [cw, ch], "app size = X size")
fx, fy, fw, fh = geo(f)
drag(left(fx), fy + fh // 2, 300, 0)
x2, _y2, cw2, _ = geo(w)
ok(cw2 < cw and x2 > x, "left edge drag (%d -> %d)" % (cw, cw2))
# slow drag across the dock threshold: the window follows the pointer, no jump
fx, fy, fw, fh = geo(f)
start_w = geo(w)[2]
at(right(fx, fw), fy + fh // 2)
sh(X, "mousedown", "1")
time.sleep(0.1)
jumps = []
for i in range(1, 25):
    sh(X, "mousemove", str(right(fx, fw) - i * 30), str(fy + fh // 2))
    time.sleep(0.05)
    got = geo(w)[2]
    want = max(640, start_w - i * 30)
    if abs(got - want) > 36:      # sampling may be one step behind; a jump is bigger
        jumps.append((want, got))
sh(X, "mouseup", "1")
time.sleep(0.4)
ok(not jumps, "width follows the pointer across the dock threshold %s" % jumps[:3])

# ---- the reported bug: switch mode while docked, then make the window narrow
fx, fy, fw, fh = geo(f)
drag(right(fx, fw), fy + fh // 2, 1500 - geo(w)[2], 0)
ok(state()["docked"], "docked again")
subprocess.run(RUN + ["--mode", "programmer"], env=env, timeout=20)
time.sleep(0.6)
eq(hints(w), (680, 1040), "size hint after switching to Programmer while docked")
fx, fy, fw, fh = geo(f)
drag(right(fx, fw), fy + fh // 2, -1200, 0)
st = state()
eq((geo(w)[2], st["docked"], st["layout"]), (680, False, "narrow"), "Programmer can be made narrow again")
subprocess.run(RUN + ["--mode", "standard"], env=env, timeout=20)
time.sleep(0.5)
eq(hints(w), (640, 1000), "Standard minimum again")
subprocess.run(RUN + ["--mode", "programmer"], env=env, timeout=20)
time.sleep(0.5)

# ---- Programmer layouts by width (window dragged)
for target, want in ((1150, "wide"), (1500, "narrow"), (1750, "wide")):
    fx, fy, fw, fh = geo(f)
    drag(right(fx, fw), fy + fh // 2, target - geo(w)[2], 0)
    st = state()
    eq(st["layout"], want, "layout at %d px (page %d, docked %s)" % (geo(w)[2], st["page_width"], st["docked"]))

# ---- maximise / restore
before = geo(w)
double_click_title(f)
ok("MAXIMIZED_HORZ" in wmstate(w), "maximised")
mx = geo(w)
ok(mx[2] >= 3800 and mx[3] >= 2000, "maximised size %s" % (mx,))
st = state()
eq((st["layout"], st["docked"], st["maximized"]), ("bits", True, True), "maximised Programmer: bit keypad beside keys, memory docked")
double_click_title(f)
ok("MAXIMIZED" not in wmstate(w), "restored")
eq(geo(w), before, "restore brings back the exact size and place")

# ---- half-screen snap (xfwm4 tile_on_move): title bar dragged to the left screen edge
fx, fy, fw, fh = geo(f)
at(fx + 300, fy + 12)
sh(X, "mousedown", "1")
time.sleep(0.1)
for i in range(1, 13):
    sh(X, "mousemove", str(fx + 300 - (fx + 300) * i // 12), str(fy + 12 + 200 * i // 12))
    time.sleep(0.03)
sh(X, "mousemove", "0", str(fy + 400))
time.sleep(0.4)
sh(X, "mouseup", "1")
time.sleep(0.9)
sx, sy, sw, shh = geo(w)
if sw >= 1800 and shh >= 2000:
    st = state()
    ok(sx <= 10, "snapped to the left half (%d,%d %dx%d)" % (sx, sy, sw, shh))
    eq(st["layout"], "wide", "half screen Programmer layout")
else:
    print("note: xfwm4 did not tile (tile_on_move off in these settings?) -> %s" % ((sx, sy, sw, shh),))

# ---- maximised state survives a restart, with the normal size behind it
fx, fy, fw, fh = geo(f)
drag(fx + 400, fy + 12, 300 - fx, 300 - fy)   # unsnap by moving
time.sleep(0.3)
normal = geo(f)[:2] + geo(w)[2:]
double_click_title(f)
subprocess.run(RUN + ["--quit"], env=env, timeout=20)
try:
    app.wait(timeout=15)
except subprocess.TimeoutExpired:
    app.kill()
with open(cfg) as fh_:
    saved = json.load(fh_)
eq(saved["maximized"], True, "saved maximised")
eq(saved["geometry"], list(normal), "saved normal frame place and size behind the maximised window")
app = start()
w = win()
f = frame(w)
ok("MAXIMIZED_HORZ" in wmstate(w), "starts maximised again")
double_click_title(f)
eq(geo(f)[:2] + geo(w)[2:], normal, "restore after restart gives the saved normal size and place")
subprocess.run(RUN + ["--quit"], env=env, timeout=20)
try:
    app.wait(timeout=15)
except subprocess.TimeoutExpired:
    app.kill()
app = start()
w = win()
f = frame(w)
eq(geo(f)[:2] + geo(w)[2:], normal, "plain restart: same place and size")
subprocess.run(RUN + ["--quit"], env=env, timeout=20)
try:
    app.wait(timeout=15)
except subprocess.TimeoutExpired:
    app.kill()

with open(os.path.join(W, "app.log")) as lf:
    log = lf.read()
ok("Traceback" not in log, "no traceback: %s" % log[-400:])
wm.terminate()
print("wm: %d passed, %d failed" % (PASS, len(FAIL)))
sys.exit(1 if FAIL else 0)
