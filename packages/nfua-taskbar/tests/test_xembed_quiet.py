#!/usr/bin/env python3
"""An old-style (XEmbed) tray icon that repaints only when it is cleared, and then never the same twice
(tests/restlessicon.py), docked in a real taskbar on the hidden screen (tests/hidden.sh): after docking
the taskbar must leave it alone. Before 2026-11-27 each repaint the taskbar caused itself (the black /
white photos that find the icon's transparent parts clear the icon window) was taken for a change of the
icon, so it looked again a second later, cleared it again, and so on: a 1 Hz XDamageNotify loop for as
long as the icon lived. Last line: "N checks, M failed"."""
import json
import os
import subprocess
import sys
import time

if not os.environ.get("NFUA_HIDDEN_DISPLAY") or os.environ.get("DISPLAY") != os.environ["NFUA_HIDDEN_DISPLAY"]:
    print("run through tests/hidden.sh (private screen)")
    sys.exit(2)
HERE = os.path.dirname(os.path.realpath(__file__))
TASKBAR = os.path.join(HERE, "..", "taskbar.py")
W = os.environ["W"]
count = fails = 0
procs = []


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)[:500]), flush=True)
    return ok


def state():
    for _ in range(5):
        try:
            return json.loads(subprocess.run([sys.executable, TASKBAR, "--status"], capture_output=True, text=True,
                                             timeout=15).stdout)
        except (ValueError, subprocess.TimeoutExpired):
            time.sleep(0.3)
    return {}


def wait(cond, timeout=6.0, step=0.1):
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


def icon():
    icons = ((state().get("tray") or {}).get("xembed") or {}).get("icons") or []
    return icons[0] if icons else None


def repaints():
    try:
        with open(os.path.join(W, "restless.log")) as f:
            return int(f.read().strip() or 0)
    except (OSError, ValueError):
        return 0


try:
    cfg_dir = os.environ["NFUA_TASKBAR_CONFIG_DIR"]
    os.makedirs(cfg_dir, exist_ok=True)
    with open(os.path.join(cfg_dir, "config.json"), "w") as f:
        json.dump({"items": ["start", "tasks", "tray", "clock"], "start": {"command": "true"},
                   "tray": {"shown": ["restlessicon"]}}, f)
    tb = subprocess.Popen([sys.executable, TASKBAR], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(tb)
    check("taskbar up on the hidden screen", wait(lambda: state().get("rect"), 15))
    ic = subprocess.Popen([sys.executable, os.path.join(HERE, "restlessicon.py"), os.path.join(W, "restless.log")],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(ic)
    got = wait(lambda: icon() and icon()["picture"] and icon(), 10)
    check("the icon docks and gets a picture", bool(got), state().get("tray"))
    time.sleep(3.0)                                   # docking's own three looks (0.12 / 0.4 / 1.2 s) are over
    a, r0 = icon() or {}, repaints()
    time.sleep(6.0)
    b, r1 = icon() or {}, repaints()
    looks = (b.get("looks") or 0) - (a.get("looks") or 0)
    check("left alone it is left alone: no picture read in 6 s (was one a second: the loop)", looks == 0,
          (a, b))
    check("... and the taskbar made it repaint no more (%d repaints in 6 s)" % (r1 - r0), r1 - r0 <= 1, (r0, r1))
    check("the repaints the taskbar caused itself were recognised as such", (b.get("own_repaints") or 0) >= 1, b)
finally:
    for p in procs:
        p.terminate()
    for p in procs:
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
print("\n%d checks, %d failed" % (count, fails))
sys.exit(1 if fails else 0)
