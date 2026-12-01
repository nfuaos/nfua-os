"""The status pill and the toast on the game's monitor (resident helper on the harness's hidden
screen, no window manager): one monitor = the root window's corners as before (exact pixels), two
monitors side by side and a smaller monitor above a larger one with an offset ($NFUA_OVERLAY_MONITORS
stands in for RandR: a hidden screen has one monitor); a stand-in game window decides the monitor."""
import json
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
from nfua_overlay import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("monitors")
W = os.environ["W"]
RUN = os.path.join(HERE, "run.py")
for k in [k for k in os.environ if k.startswith("CLAUDE")]:
    del os.environ[k]
os.environ.pop("NFUA_OVERLAY_MONITORS", None)
STAND = os.path.join(W, "standin-overlay")
with open(STAND, "w") as f:
    f.write("#!/bin/sh\nexit 0\n")
os.chmod(STAND, 0o755)
os.environ["NFUA_OVERLAY_HOTKEY_CMD"] = STAND
os.environ["NFUA_OVERLAY_KEYS_UNIT"] = "1"         # as inside its unit: the helper runs in this process
from nfua_overlay import hotkeys  # noqa: E402


def wait(cond, limit=5.0, step=0.05):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        v = cond()
        if v:
            return v
        time.sleep(step)
    return cond()


def geometry(name):
    r = subprocess.run(["xwininfo", "-name", name], capture_output=True, text=True)
    g = {}
    for line in r.stdout.splitlines():
        line = line.strip()
        for k, short in (("Absolute upper-left X", "x"), ("Absolute upper-left Y", "y"), ("Width", "w"), ("Height", "h")):
            if line.startswith(k + ":"):
                g[short] = int(line.split(":")[1])
        if "Map State:" in line:
            g["viewable"] = "IsViewable" in line
    return g


SW, SH = (int(v) for v in subprocess.run(["xdpyinfo"], capture_output=True, text=True).stdout
          .split("dimensions:")[1].split()[0].split("x"))
STATE = hotkeys.rt("state.json")
os.makedirs(os.path.dirname(STATE), exist_ok=True)
SEQ = [100]


def write_state(**kw):
    SEQ[0] += 1
    d = {"replay": True, "recording": False, "capturing": True, "mic_muted": False, "seq": SEQ[0], "event": None}
    d.update(kw)
    with open(STATE + ".tmp", "w") as f:
        json.dump(d, f)
    os.replace(STATE + ".tmp", STATE)


class Helper:
    def __init__(self, monitors=None):
        env = dict(os.environ)
        if monitors:
            env["NFUA_OVERLAY_MONITORS"] = monitors
        self.p = subprocess.Popen([sys.executable, RUN, "--key-helper"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  text=True, env=env)
        self.lines = []
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            self.lines.append(line.strip())

    def seen(self, text, limit=5.0):
        return wait(lambda: any(text in ln for ln in self.lines), limit)

    def stop(self):
        if self.p.poll() is None:
            self.p.terminate()
            self.p.wait(timeout=5)


class Game:
    def __init__(self, x, y, w, h):
        self.p = subprocess.Popen([sys.executable, os.path.join(HERE, "tests", "xwin.py"), "steam_app_7", "120"],
                                  stdout=subprocess.PIPE, text=True, env=dict(os.environ, XWIN_GEOMETRY="%d,%d,%d,%d" % (x, y, w, h)))
        self.wid = self.p.stdout.readline().strip()

    def stop(self):
        self.p.terminate()
        self.p.wait(timeout=5)


def pill_and_toast(h, text):
    """Show the pill and a toast; their geometries."""
    write_state(event={"text": text})
    h.seen("TOAST " + text)
    wait(lambda: geometry("nfua-overlay dot").get("viewable") and geometry("nfua-overlay toast").get("viewable"), 3)
    return geometry("nfua-overlay dot"), geometry("nfua-overlay toast")


def run():
    t.ok(SW == 3840 and SH == 2160, "hidden screen 3840x2160", (SW, SH))
    # ---- one monitor: the root window's corners, exact pixels (the old formula)
    h = Helper()
    t.ok(h.seen("READY"), "helper ready")
    g = Game(100, 100, 800, 600)
    p, q = pill_and_toast(h, "One monitor")
    m = p.get("y", -1)
    t.ok(0 < m < 200 and p["x"] + p["w"] == SW - m, "one monitor: pill at the root's top-right corner", (p, m))
    t.ok(q["x"] + q["w"] == SW - m and q["y"] > p["y"] + p["h"] - 1, "one monitor: toast under it at the root's edge", q)
    MARGIN = m
    g.stop()
    h.stop()

    # ---- two monitors side by side: the game on the left one
    h = Helper("1920x1080+0+0,1920x1080+1920+0")
    t.ok(h.seen("READY"), "helper ready (two monitors)")
    g = Game(200, 150, 1200, 700)
    p, q = pill_and_toast(h, "Left monitor")
    t.eq((p["x"] + p["w"], p["y"]), (1920 - MARGIN, MARGIN), "side by side: pill in the left monitor's top-right corner", p)
    t.eq(q["x"] + q["w"], 1920 - MARGIN, "side by side: toast on the left monitor", q)
    g.stop()
    g = Game(1800, 100, 1000, 600)                       # straddles; most of it on the right one
    p, q = pill_and_toast(h, "Right monitor")
    t.eq((p["x"] + p["w"], p["y"]), (3840 - MARGIN, MARGIN), "straddling game: pill on the right monitor", p)
    g.stop()
    h.stop()

    # ---- a smaller monitor above a larger one, offset to the right (no negative coordinates)
    h = Helper("1920x1080+960+0,3840x900+0+1080")
    t.ok(h.seen("READY"), "helper ready (monitor above)")
    g = Game(1000, 100, 1600, 900)
    p, q = pill_and_toast(h, "Upper monitor")
    t.eq((p["x"] + p["w"], p["y"]), (960 + 1920 - MARGIN, MARGIN), "monitor above: its own top-right corner", p)
    g.stop()
    write_state(replay=False, capturing=False)
    t.ok(h.seen("DOT off"), "sign off")
    g = Game(100, 1300, 3000, 600)
    r = subprocess.run([sys.executable, RUN, "--set", "dot=bottom-left"], capture_output=True, text=True, timeout=20)
    t.eq(r.returncode, 0, "corner set to bottom-left", r.stderr)
    t.ok(wait(lambda: sum(1 for ln in h.lines if ln.startswith("READY")) >= 2, 8), "helper reloaded")
    p, q = pill_and_toast(h, "Lower monitor")
    t.eq((p["x"], p["y"] + p["h"]), (MARGIN, 1980 - MARGIN), "lower monitor: its own bottom-left corner", p)
    t.ok(q["y"] + q["h"] <= p["y"] and q["y"] >= 1080 and q["x"] == MARGIN, "toast above the pill, on the lower monitor", q)
    g.stop()
    h.stop()


t.section(run)
sys.exit(t.finish())
