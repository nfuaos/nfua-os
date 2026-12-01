#!/usr/bin/env python3
"""The watcher is started once by its autostart entry: after exit 75 (no X display within the wait) it
starts itself again, a bounded number of times (displayretry.py, same rule as the taskbar's launcher).
- a stand-in program on displayretry.call: 75, 75, then 0 -> started again in the same process (same pid),
  the pause is kept, the count does not reach later programs; always 75 -> gives up after TRIES + 1 starts
  with a log line and exit 75; TRIES=0 -> no second start; other exit codes and a plain return are never
  retried; a quit signal during the pause ends it with 0; unreadable settings = 5 tries, 2 s;
- the real watcher.py on a display that never answers (DISPLAY=:987, NFUA_DISPLAY_WAIT short): starts
  TRIES + 1 times, then exit 75 with the give-up line in its log; its one-copy lock is free during the pause
  and after the last 75; a copy that took the lock during the pause makes the next start end with 0 (one
  copy); SIGTERM during the pause ends it with 0; no core, no traceback.
Private data folder and settings, throwaway HOME; nothing reaches the real watcher, tray or screen.
    python3 tests/displayretry_test.py      (or via tests/all.sh)"""
import fcntl
import json
import os
import resource
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WATCHER = os.path.join(ROOT, "watcher.py")
DEAD = ":987"                     # never :0-:99; nothing serves it
PREFIX = "NFUA_EVENTVIEWER"
CHECKS, FAILS = 0, []

sys.path.insert(0, ROOT)
import libpath  # noqa: E402,F401  (the shared library)
from nfua_common.testing import offscreen  # noqa: E402
offscreen.setup(app="nfua-eventviewer")    # throwaway HOME, no DISPLAY, no core dumps, NFUA_HARNESS


def check(cond, what, detail=""):
    global CHECKS
    CHECKS += 1
    print(("ok   " if cond else "FAIL ") + what + ("" if cond else "   " + repr(detail)[:700]), flush=True)
    if not cond:
        FAILS.append(what)


def no_core():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def lock_free(path):
    try:
        with open(path, "a+") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(f, fcntl.LOCK_UN)
        return True
    except OSError:
        return False


TMP = tempfile.mkdtemp(prefix="evtv-dispretry-", dir=os.environ.get("TMPDIR"))
STANDIN = os.path.join(TMP, "standin.py")
with open(STANDIN, "w") as f:
    f.write('''import json, os, signal, sys, time
sys.path.insert(0, %r)
import displayretry
starts, plan, log = sys.argv[1], sys.argv[2].split(","), sys.argv[3]
QUIT = []
signal.signal(signal.SIGTERM, lambda *a: QUIT.append(1))

def step():
    with open(starts, "a") as f:
        f.write(json.dumps({"pid": os.getpid(), "t": time.monotonic(),
                            "count_env": [k for k in os.environ if k.endswith("_DISPLAY_RETRY")]}) + "\\n")
    n = sum(1 for _ in open(starts))
    code = plan[min(n, len(plan)) - 1]
    if code == "return":
        return "returned"
    raise SystemExit(int(code))

r = displayretry.call(step, "standin", "NFUA_STANDIN", log_path=log, stop=lambda: bool(QUIT))
print("result", r)
''' % ROOT)


def standin(plan, tries=None, pause=None, timeout=60, popen=False):
    d = tempfile.mkdtemp(dir=TMP)
    starts, log = os.path.join(d, "starts"), os.path.join(d, "log")
    env = dict(os.environ)
    for k, v in (("NFUA_STANDIN_DISPLAY_TRIES", tries), ("NFUA_STANDIN_DISPLAY_PAUSE", pause)):
        env.pop(k, None)
        if v is not None:
            env[k] = str(v)
    argv = [sys.executable, STANDIN, starts, plan, log]
    if popen:
        return subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                preexec_fn=no_core), starts, log
    t0 = time.monotonic()
    r = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=timeout, preexec_fn=no_core)
    took = time.monotonic() - t0
    rows = [json.loads(ln) for ln in open(starts)] if os.path.exists(starts) else []
    text = open(log).read() if os.path.exists(log) else ""
    return r, rows, text, took


# ------------------------------------------------------------------ the stand-in program
r, rows, log, took = standin("75,75,return", tries=5, pause=0.6)
check(r.returncode == 0 and "result returned" in r.stdout, "75, 75, then a normal start: the third start goes on normally (its result)",
      (r.returncode, r.stdout, r.stderr[-400:]))
check(len(rows) == 3, "75, 75, then a normal start: three starts", rows)
check(len({x["pid"] for x in rows}) == 1, "75, 75, then a normal start: started again in the same process (same pid)", rows)
gaps = [b["t"] - a["t"] for a, b in zip(rows, rows[1:])]
check(len(gaps) == 2 and all(0.6 <= g < 5 for g in gaps), "75, 75, then a normal start: the pause (0.6 s) is kept between starts", gaps)
check(log.count("not there yet") == 2 and "start 2 of 6" in log and "start 3 of 6" in log and "giving up" not in log,
      "75, 75, then a normal start: one log line per new start, no give-up line", log)
check(rows and rows[-1]["count_env"] == [], "75, 75, then a normal start: the start count is taken out of the environment again", rows)

r, rows, log, took = standin("75", tries=2, pause=0.2)
check(r.returncode == 75, "always 75: ends with 75", (r.returncode, r.stderr[-400:]))
check(len(rows) == 3, "always 75, TRIES=2: gives up after 3 starts (bounded)", rows)
check("standin: no X display" in log and "after 3 start(s), giving up" in log,
      "always 75: the give-up line is in the log", log)
check("giving up" in r.stderr, "always 75: the give-up line is on stderr too", r.stderr[-400:])

r, rows, log, took = standin("75", tries=0, pause=0.2)
check(r.returncode == 75 and len(rows) == 1 and "giving up" in log, "TRIES=0: no second start, give-up line",
      (r.returncode, rows, log))

for code in ("3", "1", "0", "return"):
    r, rows, log, took = standin(code, tries=5, pause=0.2)
    want = 0 if code == "return" else int(code)
    check(r.returncode == want and len(rows) == 1 and log == "",
          "exit %s: passed through, never started again, no log line" % code, (r.returncode, rows, log))

p, starts, logp = standin("75", tries=5, pause=5, popen=True)
end = time.monotonic() + 15
while time.monotonic() < end and not (os.path.exists(logp) and "not there yet" in open(logp).read()):
    time.sleep(0.05)
time.sleep(0.3)
t0 = time.monotonic()
p.send_signal(signal.SIGTERM)                 # our own child, by pid
try:
    rc = p.wait(10)
except subprocess.TimeoutExpired:
    p.kill()
    rc = p.wait(5)
check(rc == 0 and time.monotonic() - t0 < 2 and sum(1 for _ in open(starts)) == 1,
      "a quit signal during the pause: ends with 0 at once, no new start", (rc, time.monotonic() - t0))

import displayretry  # noqa: E402
check(displayretry.settings("X", {}) == (5, 2.0), "defaults: 5 tries, 2 s pause", displayretry.settings("X", {}))
check(displayretry.settings("X", {"X_DISPLAY_TRIES": "many", "X_DISPLAY_PAUSE": "-1"}) == (5, 2.0),
      "unreadable or negative settings: the defaults")
check(displayretry.settings("X", {"X_DISPLAY_TRIES": "3", "X_DISPLAY_PAUSE": "0.5"}) == (3, 0.5),
      "settings from <PREFIX>_DISPLAY_TRIES / _PAUSE")


# ------------------------------------------------------------------ the real watcher, no display
def private_files(base):
    os.makedirs(base, exist_ok=True)
    env = {"NFUA_EVENTVIEWER_DATA": os.path.join(base, "data"),
           "NFUA_EVENTVIEWER_WATCHER_CONFIG": os.path.join(base, "watcher.json"),
           "NFUA_EVENTVIEWER_CONFIG": os.path.join(base, "viewer.json")}
    with open(env["NFUA_EVENTVIEWER_WATCHER_CONFIG"], "w") as f:
        json.dump({"show_icon": "always", "notify_critical": False, "lookback_hours": 0, "inbox_levels": []}, f)
    return env


def watcher_env(base, tries, pause):
    env = dict(os.environ, QT_QPA_PLATFORM="xcb", DISPLAY=DEAD, NFUA_DISPLAY_WAIT="0.5", **private_files(base))
    env.pop("WAYLAND_DISPLAY", None)
    env[PREFIX + "_DISPLAY_TRIES"] = str(tries)
    env[PREFIX + "_DISPLAY_PAUSE"] = str(pause)
    return env


sys.path.insert(0, ROOT)
import crashlog  # noqa: E402   (LOG_DIR follows the throwaway HOME)
WLOG = os.path.join(crashlog.LOG_DIR, "watcher-display.log")

base = os.path.join(TMP, "w1")
env = watcher_env(base, 2, 0.3)
t0 = time.monotonic()
r = subprocess.run([sys.executable, WATCHER], env=env, capture_output=True, text=True, timeout=90, preexec_fn=no_core)
took = time.monotonic() - t0
check(r.returncode == 75, "watcher, no display, TRIES=2: ends with 75 in the end", (r.returncode, r.stderr[-700:]))
check(r.stderr.count("nfua-eventviewer-watcher: no X display %s after 0.5 s" % DEAD) == 3,
      "watcher: three starts, each waited for the display (2 more starts, bounded)", r.stderr[-1200:])
check(r.stderr.count("not there yet") == 2 and "after 3 start(s), giving up" in r.stderr,
      "watcher: a line per new start, then the give-up line", r.stderr[-1200:])
wlog = open(WLOG).read() if os.path.exists(WLOG) else ""
check("nfua-eventviewer-watcher: no X display %s after 3 start(s), giving up" % DEAD in wlog,
      "watcher: the give-up line is in its log (cache folder watcher-display.log)", wlog[-600:])
check(1.5 + 0.6 <= took < 40, "watcher: 3 waits of 0.5 s + 2 pauses of 0.3 s, not for ever", took)
check("Traceback" not in r.stderr and "could not connect to display" not in r.stderr and r.returncode >= 0,
      "watcher: no traceback, no Qt abort, no core", r.stderr[-700:])
check(lock_free(os.path.join(base, "data", "watcher.lock")), "watcher: its one-copy lock is free after the last 75")

# the lock during the pause; SIGTERM during the pause
base = os.path.join(TMP, "w2")
env = watcher_env(base, 5, 4)
lockp = os.path.join(base, "data", "watcher.lock")
errf = os.path.join(base, "stderr")
p = subprocess.Popen([sys.executable, WATCHER], env=env, stdout=subprocess.DEVNULL, stderr=open(errf, "w"),
                     preexec_fn=no_core)
err = ""
end = time.monotonic() + 20
while time.monotonic() < end and "not there yet" not in err and p.poll() is None:
    time.sleep(0.05)
    err = open(errf).read()
time.sleep(0.3)
check(p.poll() is None and "not there yet" in err, "watcher: waits in the pause after a 75", (p.poll(), err[-500:]))
check(lock_free(lockp), "watcher: its lock is free during the pause (another copy may start)")
t0 = time.monotonic()
p.send_signal(signal.SIGTERM)                 # our own child, by pid
try:
    rc = p.wait(10)
except subprocess.TimeoutExpired:
    p.kill()
    rc = p.wait(5)
err = open(errf).read()
check(rc == 0 and time.monotonic() - t0 < 2 and err.count("exit 75 so it can be started again") == 1,
      "watcher: SIGTERM during the pause ends it with 0, no new start", (rc, err[-600:]))

# another copy takes the lock during the pause: the next start ends with 0 (one copy)
base = os.path.join(TMP, "w3")
env = watcher_env(base, 5, 1.5)
lockp = os.path.join(base, "data", "watcher.lock")
errf = os.path.join(base, "stderr")
p = subprocess.Popen([sys.executable, WATCHER], env=env, stdout=subprocess.DEVNULL, stderr=open(errf, "w"),
                     preexec_fn=no_core)
err = ""
end = time.monotonic() + 20
while time.monotonic() < end and "not there yet" not in err and p.poll() is None:
    time.sleep(0.05)
    err = open(errf).read()
held = open(lockp, "a+")
try:
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    took_it = True
except OSError:
    took_it = False
try:
    rc = p.wait(20)
except subprocess.TimeoutExpired:
    p.kill()
    rc = p.wait(5)
err = open(errf).read()
held.close()
check(took_it and rc == 0 and err.count("exit 75 so it can be started again") == 1,
      "watcher: a copy that took the lock during the pause makes the next start end with 0 (one copy)",
      (took_it, rc, err[-600:]))

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
print("displayretry: %d checks, %d failed%s" % (CHECKS, len(FAILS), (": " + "; ".join(FAILS)) if FAILS else ""))
sys.exit(1 if FAILS else 0)
