#!/usr/bin/env python3
"""run.py --restart: quits the running copy, waits until it is gone, starts the background copy
again, waits until it answers.  Runs only on nfua_common's hidden harness, where the session has
no systemd user manager (so the detached start is used and the fixed unit name is not touched):

    tests/gui.sh test_restart
"""
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RUN = os.path.join(os.path.dirname(HERE), "run.py")
if not os.environ.get("NFUA_COMMON_HIDDEN") or os.environ.get("DISPLAY", "") in ("", ":0", ":0.0") \
        or os.path.exists(os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/nonexistent"), "systemd", "private")):
    sys.exit("run this through tests/gui.sh (private screen, no user manager): --restart would touch the real unit")
box = os.path.join(os.environ["W"], "pv-restart")
os.makedirs(box, exist_ok=True)
env = dict(os.environ, NFUA_PHOTOVIEWER_SERVER=os.path.join(box, "v.sock"),
           NFUA_PHOTOVIEWER_CONFIG=os.path.join(box, "config.json"), NFUA_PHOTOVIEWER_LOG=os.path.join(box, "err.log"),
           QT_SCALE_FACTOR="2")
env.pop("QT_SCREEN_SCALE_FACTORS", None)
fails = []
passed = [0]


def run(*a, timeout=60):
    r = subprocess.run([sys.executable, RUN, *a], env=env, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def check(c, m):
    print(("ok   " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
    else:
        passed[0] += 1


def pid():
    return json.loads(run("--status")[1]).get("pid") or 0


def alive(p):
    try:
        os.kill(p, 0)
        return True
    except OSError:
        return False


try:
    check(pid() == 0, "nothing running at first")
    rc, out, err = run("--restart")
    check(rc == 0 and pid() > 0, f"--restart with nothing running starts the copy ({rc} {out!r} {err!r})")
    old = pid()
    rc, out, err = run("--restart")
    new = pid()
    check(rc == 0 and new > 0 and new != old, f"--restart replaces the running copy ({old} -> {new})")
    time.sleep(0.5)
    check(not alive(old), "the old process is gone")
    st = json.loads(run("--status")[1])
    check(st["running"] and st["windows"] == 0, "the new copy is the background copy (no window)")
    rc, _, _ = run("--quit")
    time.sleep(1)
    check(pid() == 0, "--quit ends it")
finally:
    run("--quit")
    shutil.rmtree(box, ignore_errors=True)
print(f"{passed[0]} passed, {len(fails)} failed")
sys.exit(1 if fails else 0)
