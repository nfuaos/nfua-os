#!/usr/bin/env python3
"""Runs inside nfua_hidden at one screen scale (tests/all.sh scale: 1.25, 1.5, 1.75, 2), Qt scaled by
QT_SCREEN_SCALE_FACTORS as the sign-in step does: the real flyout window next to a stand-in taskbar on
every edge (Wave B, 2026-11-26). The flyout's X window (xwininfo) must touch the bar without covering
it (a 1 px gap only where no logical px reaches the corner at that scale), sit at the Search button
and be W x H logical x S. No searchd (the flyout runs offline), a throwaway sandbox, dry run.

    python3 tests/scale_inner.py      (inside nfua_hidden --scale S)
"""
import json
import os
import re
import subprocess
import sys
import time

TESTS = os.path.dirname(os.path.realpath(__file__))
W = os.path.dirname(TESTS)
sys.path.insert(0, TESTS)
sys.path.insert(0, W)
from harness import Check
from test_place import bar_at, qt_px

check = Check()
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "refusing to run on the real display"
assert os.environ["HOME"] != os.environ.get("REAL_HOME"), "refusing the real HOME"
K = float(os.environ["QT_SCREEN_SCALE_FACTORS"])
SB = os.path.join(os.environ.get("W") or os.environ["HOME"], "scale-sandbox")
for d in ("cfg", "cache", "data", "run"):
    os.makedirs(os.path.join(SB, d), exist_ok=True)
with open(os.path.join(SB, ".nfua-search-sandbox"), "w"):
    pass
with open(os.path.join(SB, "cfg", "config.json"), "w") as f:
    json.dump({"locations": [], "pause": {"fullscreen": False, "cpu_percent": 0}, "nightly": ""}, f)
GEO = os.path.join(SB, "taskbar-geometry.json")
env = dict(os.environ, NFUA_SEARCH_CONFIG_DIR=SB + "/cfg", NFUA_SEARCH_CACHE_DIR=SB + "/cache",
           NFUA_SEARCH_DATA_DIR=SB + "/data", NFUA_SEARCH_LOG=SB + "/log.txt", NFUA_SEARCH_DRYRUN="1",
           NFUA_SEARCH_FENCE=SB, NFUA_SEARCH_RUNTIME_DIR=SB + "/run", NFUA_TASKBAR_GEOMETRY_FILE=GEO)
env.pop("QT_SCALE_FACTOR", None)
PY = sys.executable


def run(*argv, timeout=20):
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)


def stats():
    out = run(PY, os.path.join(W, "run.py"), "--stats").stdout.strip()
    return json.loads(out[3:]) if out.startswith("OK ") else {}


def wait(fn, secs=10):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.1)
    return False


def xrect(pid):
    ids = subprocess.run(["xdotool", "search", "--onlyvisible", "--pid", str(pid)], capture_output=True,
                         text=True, timeout=5).stdout.split()
    for wid in ids:
        out = subprocess.run(["xwininfo", "-id", wid], capture_output=True, text=True, timeout=5).stdout
        v = {k: int(n) for k, n in re.findall(r"(Absolute upper-left [XY]|Width|Height):\s+(-?\d+)", out)}
        if len(v) == 4 and v["Width"] > 200 and v["Height"] > 200:
            return [v["Absolute upper-left X"], v["Absolute upper-left Y"], v["Width"], v["Height"]]
    return None


check.section("the flyout at scale %g" % K)
log = open(os.path.join(SB, "flyout.log"), "w")
p = subprocess.Popen([PY, os.path.join(W, "run.py"), "--daemon"], stdout=log, stderr=subprocess.STDOUT, env=env)
check(wait(lambda: "geometry" in stats(), 20), "the flyout daemon answers")
st = stats()
check(abs((st.get("scale") or 0) - K) < 1e-6, "Qt's device pixel ratio is %g" % K, st.get("scale"))
for edge in ("bottom", "top", "left", "right"):
    g = bar_at(edge, K)
    with open(GEO + ".tmp", "w") as f:
        json.dump(g, f)
    os.replace(GEO + ".tmp", GEO)
    run(PY, os.path.join(W, "run.py"), "--show")
    opened = wait(lambda: stats().get("visible"), 5)
    time.sleep(0.5)
    st = stats()
    r = xrect(p.pid)
    check(opened and r is not None, "%s bar: opened" % edge, (opened, r))
    if r:
        x, y, w, h = r
        lw, lh = st["geometry"][2], st["geometry"][3]
        bx, by, bw, bh = g["rect"]
        gap = {"bottom": by - (y + h), "top": y - (by + bh), "left": x - (bx + bw), "right": bx - (x + w)}[edge]
        corner = {"bottom": by - h, "top": by + bh, "left": bx + bw, "right": bx - w}[edge]
        reach = corner in {qt_px(n, K) for n in range(0, int(3840 / K) + 2)}
        check(gap == (0 if reach else 1), "%s bar: flush, never covering the bar (gap %d px; bar %s, flyout %s)"
              % (edge, gap, g["rect"], r), (gap, reach))
        sx, sy = g["parts"]["search"][:2]
        along = x - sx if edge in ("bottom", "top") else y - sy
        check(abs(along) <= 1, "%s bar: at the Search button (%+d px)" % (edge, along), r)
        check([w, h] == [qt_px(lw, K), qt_px(lh, K)], "%s bar: %d x %d logical x %g" % (edge, lw, lh, K), r)
        check(st.get("bar_edge") == edge, "%s bar: the flyout knows the edge" % edge, st.get("bar_edge"))
    run(PY, os.path.join(W, "run.py"))                # TOGGLE closes it
    wait(lambda: not stats().get("visible"), 5)
run(PY, os.path.join(W, "run.py"), "--quit")
try:
    p.wait(10)
except subprocess.TimeoutExpired:
    p.kill()
text = open(os.path.join(SB, "flyout.log")).read()
check("Traceback" not in text, "no tracebacks", text[-600:])
sys.exit(check.done())
