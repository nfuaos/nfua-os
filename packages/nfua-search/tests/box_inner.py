#!/usr/bin/env python3
"""Runs inside nfua_hidden (no window manager) at one screen scale: protocol P1, the taskbar's own search
box driving the flyout (`BOX x y w h`, `BOXTEXT`, `BOXKEY`, `BOXCLOSE`, "CLOSED"; README "Taskbar search
box (protocol P1)").  A stand-in taskbar in this process holds a real text field with the keyboard
focus; real keys are typed into it and every change goes to the flyout as BOXTEXT, the way the taskbar
does it.  Checked: the panel sits flush above (below / beside) the box rectangle, has no input field of
its own, never takes the focus (also not when clicked), Return launches (dry run) and the connection
hears CLOSED, Escape / BOXCLOSE / the taskbar hanging up end the box mode, lines sent before the OK
are not lost, Win+S still opens the normal flyout.  No searchd (offline engine), a throwaway sandbox.

    python3 tests/box_inner.py      (inside nfua_hidden --no-wm --scale S)
"""
import json
import os
import re
import socket
import subprocess
import sys
import time

TESTS = os.path.dirname(os.path.realpath(__file__))
W = os.path.dirname(TESTS)
sys.path.insert(0, TESTS)
sys.path.insert(0, W)
from harness import Check
from test_place import qt_px

check = Check()
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "refusing to run on the real display"
assert os.environ["HOME"] != os.environ.get("REAL_HOME"), "refusing the real HOME"
K = float(os.environ.get("QT_SCREEN_SCALE_FACTORS") or 1)
SB = os.path.join(os.environ.get("W") or os.environ["HOME"], "box-sandbox")
for d in ("cfg", "cache", "data", "run", "apps/applications"):
    os.makedirs(os.path.join(SB, d), exist_ok=True)
with open(os.path.join(SB, ".nfua-search-sandbox"), "w"):
    pass
with open(os.path.join(SB, "cfg", "config.json"), "w") as f:
    json.dump({"locations": [], "pause": {"fullscreen": False, "cpu_percent": 0}, "nightly": ""}, f)
with open(os.path.join(SB, "apps", "applications", "boxprobe.desktop"), "w") as f:
    f.write("[Desktop Entry]\nType=Application\nName=Boxprobe Editor\nExec=/bin/true --boxprobe\n")
with open(os.path.join(SB, "apps", "applications", "boxprobe-two.desktop"), "w") as f:
    f.write("[Desktop Entry]\nType=Application\nName=Boxprobe Viewer\nExec=/bin/true --boxprobe-two\n")
env = dict(os.environ, NFUA_SEARCH_CONFIG_DIR=SB + "/cfg", NFUA_SEARCH_CACHE_DIR=SB + "/cache",
           NFUA_SEARCH_DATA_DIR=SB + "/data", NFUA_SEARCH_LOG=SB + "/log.txt", NFUA_SEARCH_DRYRUN="1",
           NFUA_SEARCH_FENCE=SB, NFUA_SEARCH_RUNTIME_DIR=SB + "/run",
           NFUA_SEARCH_SOCKET=SB + "/run/no-searchd.sock",              # never a searchd: the offline engine
           NFUA_TASKBAR_GEOMETRY_FILE=SB + "/no-taskbar.json", XDG_DATA_HOME=SB + "/apps",
           XDG_DATA_DIRS=SB + "/none")
env.pop("QT_SCALE_FACTOR", None)
PY = sys.executable
SOCK = os.path.join(SB, "run", "nfua-search-flyout-%d.sock" % os.getuid())


def run(*argv, timeout=20):
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)


def stats():
    out = run(PY, os.path.join(W, "run.py"), "--stats").stdout.strip()
    return json.loads(out[3:]) if out.startswith("OK ") else {}


def one(line):
    """One command on its own connection (the normal form); the reply line."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(3)
        s.connect(SOCK)
        s.sendall(line.encode() + b"\n")
        data = b""
        while not data.endswith(b"\n"):
            c = s.recv(4096)
            if not c:
                break
            data += c
    return data.decode().strip()


os.environ["QT_QPA_PLATFORMTHEME"] = "generic"                 # this stand-in needs no desktop theme / portal
from PyQt6.QtCore import Qt                                   # noqa: E402
from PyQt6.QtWidgets import QApplication, QLineEdit, QWidget  # noqa: E402

app = QApplication(sys.argv[:1])


def pump(secs=0.0):
    end = time.monotonic() + secs
    while True:
        app.processEvents()
        if time.monotonic() >= end:
            return
        time.sleep(0.01)


def wait(fn, secs=10):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        try:
            if fn():
                return True
        except Exception:
            pass
        pump(0.05)
    return False


class Box:
    """The taskbar's side of P1: the open BOX connection and the lines the flyout writes on it."""

    def __init__(self, rect, extra=b""):
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.settimeout(3)
        self.s.connect(SOCK)
        self.s.sendall(("BOX %d %d %d %d\n" % tuple(rect)).encode() + extra)
        self.buf, self.lines, self.eof = b"", [], False
        self.first = self._line(3)
        self.s.setblocking(False)

    def _line(self, secs):
        end = time.monotonic() + secs
        while b"\n" not in self.buf and time.monotonic() < end:
            try:
                c = self.s.recv(4096)
            except (BlockingIOError, socket.timeout):
                pump(0.02)
                continue
            if not c:
                self.eof = True
                break
            self.buf += c
        if b"\n" not in self.buf:
            return None
        line, self.buf = self.buf.split(b"\n", 1)
        return line.decode()

    def drain(self):
        while True:
            try:
                c = self.s.recv(4096)
            except (BlockingIOError, socket.timeout):
                break
            except OSError:
                c = b""
            if not c:
                self.eof = True
                break
            self.buf += c
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            self.lines.append(line.decode())
        return self.lines

    def send(self, line):
        self.s.setblocking(True)
        self.s.sendall(line.encode() + b"\n")
        self.s.setblocking(False)

    def closed(self, secs=5):
        return wait(lambda: "CLOSED" in self.drain() and (self.eof or not self.drain() or True), secs)

    def hang_up(self):
        self.s.close()


def xrect(pid):
    ids = subprocess.run(["xdotool", "search", "--onlyvisible", "--pid", str(pid)], capture_output=True,
                         text=True, timeout=5).stdout.split()
    for wid in ids:
        out = subprocess.run(["xwininfo", "-id", wid], capture_output=True, text=True, timeout=5).stdout
        v = {k: int(n) for k, n in re.findall(r"(Absolute upper-left [XY]|Width|Height):\s+(-?\d+)", out)}
        if len(v) == 4 and v["Width"] > 200 and v["Height"] > 200:
            return [v["Absolute upper-left X"], v["Absolute upper-left Y"], v["Width"], v["Height"]]
    return None


def x_focus():
    out = subprocess.run(["xdotool", "getwindowfocus"], capture_output=True, text=True, timeout=5).stdout.strip()
    return int(out) if out.isdigit() else 0


# ------------------------------------------------------------------ the stand-in taskbar with its own box
scr = app.primaryScreen()
LW, LH = scr.geometry().width(), scr.geometry().height()       # logical screen size
BAR_H = 40
bar = QWidget(None, Qt.WindowType.FramelessWindowHint)
bar.setGeometry(0, LH - BAR_H, LW, BAR_H)
edit = QLineEdit(bar)
edit.setGeometry(48, 4, 300, BAR_H - 8)
sent = []
state = {"box": None}


def on_text(t):                     # the taskbar: every change of its entry goes to the flyout
    if state["box"] is not None:
        state["box"].send("BOXTEXT " + t)
        sent.append(t)


edit.textChanged.connect(on_text)
bar.show()
bar.activateWindow()
edit.setFocus()
pump(0.5)
bar_wid = int(bar.winId())


def edit_rect():
    """The entry's rectangle in root px (Qt: screen px = logical x scale on a screen at 0, 0)."""
    g = edit.mapToGlobal(edit.rect().topLeft())
    x, y = qt_px(g.x(), K), qt_px(g.y(), K)
    return [x, y, qt_px(g.x() + edit.width(), K) - x, qt_px(g.y() + edit.height(), K) - y]


check.section("P1 box mode at scale %g" % K)
log = open(os.path.join(SB, "flyout.log"), "w")
p = subprocess.Popen([PY, os.path.join(W, "run.py"), "--daemon"], stdout=log, stderr=subprocess.STDOUT, env=env)
check(wait(lambda: "geometry" in stats(), 20), "the flyout daemon answers")
check(wait(lambda: x_focus() == bar_wid, 5), "the stand-in taskbar holds the keyboard focus", (x_focus(), bar_wid))
check(one("BOX 1 2 3").startswith("ERR") and one("BOX a b c d").startswith("ERR"), "BOX with a wrong rectangle: ERR")
check(one("BOXTEXT x") == "ERR no box open" and one("BOXKEY Down") == "ERR no box open",
      "BOXTEXT / BOXKEY without an open box: ERR no box open")
check(not stats().get("visible"), "... and nothing opened")

# ---- open at the taskbar's box
R = edit_rect()
b = Box(R)
state["box"] = b
check(b.first == "OK", "BOX x y w h: OK", b.first)
check(wait(lambda: stats().get("visible"), 5), "the results panel is shown")
pump(0.4)
st = stats()
check((st.get("box") or {}).get("rect") == R and st["box"]["edge"] == "bottom" and st["box"]["connected"],
      "box mode on, at the given rectangle, bottom edge (no taskbar file: the nearest edge), connection held",
      st.get("box"))
check(st.get("window_kind") == "box" and not st.get("blinking"), "a no-focus panel, no caret timer",
      (st.get("window_kind"), st.get("blinking")))
check(not any(h[0] == "box" for h in st.get("hits") or []), "no input field of its own (nothing to click to type)")
r = xrect(p.pid)
if r:
    x, y, w, h = r
    gap = R[1] - (y + h)
    check(gap in (0, 1) and abs(x - R[0]) <= 1, "flush above the box, left edges lined up (gap %d, x %+d; box %s, "
          "panel %s)" % (gap, x - R[0], R, r), (gap, x - R[0]))
    check(h == qt_px(st["geometry"][3], K), "the panel's height is its logical height x %g" % K, (h, st["geometry"]))
    full_h = 646 if st.get("layout") == "full" else None
    if full_h:
        check(st["geometry"][3] == full_h - 44, "Full: the normal height minus the box row (602)", st["geometry"])
else:
    check(False, "the panel's X window is found", r)
check(x_focus() == bar_wid, "the taskbar keeps the keyboard focus after BOX", (x_focus(), bar_wid))

# ---- real typing into the taskbar's entry
from nfua_common.testing import keys, mouse   # noqa: E402

keys.type_text("boxprobe")
check(wait(lambda: stats().get("text") == "boxprobe", 5), "typed into the taskbar's entry: the flyout searches its text",
      (stats().get("text"), edit.text()))
check(wait(lambda: (stats().get("selected_name") or "").startswith("Boxprobe"), 5), "results for it (Best match)",
      stats().get("selected_name"))
check(edit.text() == "boxprobe" and x_focus() == bar_wid, "the text stayed in the entry, which keeps the focus",
      (edit.text(), x_focus()))
check(all(l == "OK" for l in b.drain()), "every BOXTEXT answered OK on the box connection", b.lines)
first = stats().get("selected_name")
b.send("BOXKEY Down")
check(wait(lambda: stats().get("selected_name") not in (None, first), 5), "BOXKEY Down moves the selection",
      (first, stats().get("selected_name")))
b.send("BOXKEY Up")
check(wait(lambda: stats().get("selected_name") == first, 5), "BOXKEY Up moves it back")
b.send("BOXKEY Tab")
check(wait(lambda: stats().get("tab") == "apps", 5), "BOXKEY Tab: the next category", stats().get("tab"))
b.send("BOXKEY Shift+Tab")
check(wait(lambda: stats().get("tab") == "all", 5), "BOXKEY Shift+Tab: back", stats().get("tab"))
b.send("BOXKEY Right")
check(wait(lambda: stats().get("pane_focus"), 5), "BOXKEY Right: the actions pane")
b.send("BOXKEY Left")
check(wait(lambda: not stats().get("pane_focus"), 5), "BOXKEY Left: back to the list")
b.drain()
b.lines.clear()
b.send("BOXKEY Nonsense")
wait(lambda: b.drain(), 3)
check(b.lines[:1] == ["ERR unknown key Nonsense"], "an unknown key: ERR on the box connection", b.lines)

# ---- a click on the panel: handled, the focus stays with the taskbar
st = stats()
tab = next(((x0 + w0 // 2, y0 + h0 // 2) for k0, v0, x0, y0, w0, h0 in st["hits"] if k0 == "tab" and v0 == 1), None)
gx, gy = st["geometry"][:2]
mouse.click(qt_px(gx + tab[0], K), qt_px(gy + tab[1], K))
check(wait(lambda: stats().get("tab") == "apps", 5), "a click on a tab of the panel works", stats().get("tab"))
pump(0.3)
check(x_focus() == bar_wid and not stats().get("active"), "... and the taskbar keeps the focus (the panel never "
      "takes it)", (x_focus(), bar_wid))
keys.type_text(" ed")
check(wait(lambda: stats().get("text") == "boxprobe ed", 5) and edit.text() == "boxprobe ed",
      "typing goes on in the taskbar's entry after the click", (edit.text(), stats().get("text")))
b.send("BOXTEXT ")
check(wait(lambda: stats().get("text") == "" and stats().get("home", {}).get("apps") is not None, 5),
      "BOXTEXT with an empty text: the start page", stats().get("text"))
b.send("BOXTEXT boxprobe viewer")
check(wait(lambda: stats().get("selected_name") == "Boxprobe Viewer", 5), "BOXTEXT: the whole text each time",
      stats().get("selected_name"))

# ---- Return launches; the connection hears CLOSED
b.send("BOXKEY Return")
check(b.closed(), "BOXKEY Return: launched, the flyout writes CLOSED", b.lines)
check(wait(lambda: not stats().get("visible"), 5), "... and the panel is gone")
launched = stats().get("launched") or []
check(any("--boxprobe-two" in " ".join(a) for a in launched), "the selected app was started (dry run)", launched[-3:])
wait(lambda: b.eof or b.drain() is None, 2)
check(b.eof, "the flyout closes the connection after CLOSED")
check(stats().get("box") is None, "box mode is over")

# ---- Escape, BOXCLOSE on its own connection, the taskbar hanging up
state["box"] = None
edit.clear()
b = Box(edit_rect())
state["box"] = b
check(b.first == "OK" and wait(lambda: stats().get("visible"), 5), "BOX again")
b.send("BOXKEY Escape")
check(b.closed() and wait(lambda: not stats().get("visible"), 5), "BOXKEY Escape: CLOSED, hidden", b.lines)
b = Box(edit_rect())
state["box"] = b
wait(lambda: stats().get("visible"), 5)
check(one("BOXCLOSE") == "OK", "BOXCLOSE on a connection of its own: OK")
check(b.closed() and wait(lambda: not stats().get("visible"), 5), "BOXCLOSE: CLOSED on the box connection, hidden")
b = Box(edit_rect())
state["box"] = None
wait(lambda: stats().get("visible"), 5)
check(one("BOXTEXT boxprobe") == "OK" and wait(lambda: stats().get("text") == "boxprobe", 5),
      "BOXTEXT on a connection of its own works too")
b.hang_up()
check(wait(lambda: not stats().get("visible"), 5) and stats().get("box") is None,
      "the taskbar hangs up: box mode ends, the panel is hidden")

# ---- lines sent before the OK are kept; a second BOX takes over
b = Box(edit_rect(), extra=b"BOXTEXT early\n")
check(b.first == "OK" and wait(lambda: stats().get("text") == "early", 5),
      "a BOXTEXT sent right behind BOX (before its OK) is not lost", stats().get("text"))
b2 = Box(edit_rect())
check(b2.first == "OK" and b.closed(), "a second BOX connection takes over: the first one hears CLOSED")
check(stats().get("visible") and (stats().get("box") or {}).get("connected"), "... the panel stays open for the new one")

# ---- Win+S (SHOW) while the box is open: the normal flyout
run(PY, os.path.join(W, "run.py"), "--show")
check(b2.closed(), "Win+S while the box is open: the box connection hears CLOSED")
check(wait(lambda: stats().get("visible") and stats().get("window_kind") == "normal", 5),
      "... and the normal flyout opens (popup, own box)", stats().get("window_kind"))
st = stats()
check(any(h[0] == "box" for h in st.get("hits") or []) and st.get("blinking"), "the normal flyout has its box again")
run(PY, os.path.join(W, "run.py"))       # TOGGLE closes it
wait(lambda: not stats().get("visible"), 5)

# ---- a top bar: below the box; a left bar: beside it
for edge, rect in (("top", [qt_px(48, K), 4, qt_px(300, K), qt_px(32, K)]),
                   ("left", [4, qt_px(200, K), qt_px(36, K), qt_px(300, K)])):
    b = Box(rect)
    wait(lambda: stats().get("visible"), 5)
    pump(0.4)
    st, r = stats(), xrect(p.pid)
    check((st.get("box") or {}).get("edge") == edge, "%s: the edge is worked out from the rectangle" % edge, st.get("box"))
    if r:
        gap = r[1] - (rect[1] + rect[3]) if edge == "top" else r[0] - (rect[0] + rect[2])
        along = r[0] - rect[0] if edge == "top" else r[1] - rect[1]
        check(gap in (0, 1) and abs(along) <= 1, "%s: flush %s the box (gap %d, %+d px; panel %s)"
              % (edge, "below" if edge == "top" else "beside", gap, along, r), (gap, along))
    b.send("BOXCLOSE")
    b.closed()
    wait(lambda: not stats().get("visible"), 5)

run(PY, os.path.join(W, "run.py"), "--quit")
try:
    p.wait(10)
except subprocess.TimeoutExpired:
    p.kill()
text = open(os.path.join(SB, "flyout.log")).read()
check("Traceback" not in text, "no tracebacks", text[-600:])
import libpath  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
testing.qt_exit(check.done(), app=app)
