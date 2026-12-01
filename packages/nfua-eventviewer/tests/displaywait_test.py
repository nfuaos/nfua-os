#!/usr/bin/env python3
"""The tray watcher's start when the X display is not there (yet) (library 0.2.38,
nfua_common.x11.require_display):
- watcher.py on the xcb platform with a display that never answers (DISPLAY=:987, a number no harness
  hands out) waits briefly (NFUA_DISPLAY_WAIT=1 here) and exits 75 (EX_TEMPFAIL) with one clear line:
  no Qt abort, no core (RLIMIT_CORE 0), no traceback, and its one-copy lock is free again;
- on a private hidden screen (nfua_common.testing.hidden, :100 and up) it starts as before: its icon
  registers with the library's stand-in tray host, it holds the lock, no wait line, SIGTERM ends it.
Private data folder and settings; nothing reaches the real watcher, tray or screen.
    python3 tests/displaywait_test.py      (or via tests/all.sh)"""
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
CHECKS, FAILS = 0, []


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


def private_files(base):
    env = {"NFUA_EVENTVIEWER_DATA": os.path.join(base, "data"),
           "NFUA_EVENTVIEWER_WATCHER_CONFIG": os.path.join(base, "watcher.json"),
           "NFUA_EVENTVIEWER_CONFIG": os.path.join(base, "viewer.json")}
    with open(env["NFUA_EVENTVIEWER_WATCHER_CONFIG"], "w") as f:
        json.dump({"show_icon": "always", "notify_critical": False, "lookback_hours": 0,
                   "inbox_levels": []}, f)
    return env


# ------------------------------------------------------------------ inside the hidden session
if sys.argv[1:2] == ["--inner"]:
    base = tempfile.mkdtemp(prefix="evtv-dispwait-in-", dir=os.environ.get("W"))
    env = dict(os.environ, QT_QPA_PLATFORM="xcb", **private_files(base))
    env.pop("NFUA_DISPLAY_WAIT", None)
    reg = os.path.join(base, "reg.log")
    host = subprocess.Popen([sys.executable, os.path.join(os.environ["NFUA_COMMON"], "nfua_common", "testing",
                                                          "fake_sni_watcher.py"), reg], env=env)
    time.sleep(0.5)
    p = subprocess.Popen([sys.executable, WATCHER], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                         text=True, preexec_fn=no_core)
    end = time.monotonic() + 20
    while time.monotonic() < end and p.poll() is None and not (os.path.exists(reg) and os.path.getsize(reg)):
        time.sleep(0.1)
    check(p.poll() is None and os.path.exists(reg) and os.path.getsize(reg) > 0,
          "harness display %s: the watcher starts as before (its icon registers)" % env.get("DISPLAY"), p.poll())
    check(not lock_free(os.path.join(env["NFUA_EVENTVIEWER_DATA"], "watcher.lock")), "harness display: it holds its lock")
    p.send_signal(signal.SIGTERM)                 # our own child, by pid
    try:
        rc = p.wait(15)
    except subprocess.TimeoutExpired:
        p.kill()
        rc = p.wait(5)
    host.terminate()
    host.wait(5)
    err = p.stderr.read()
    check(rc == 0, "harness display: SIGTERM ends it with 0", (rc, err[-500:]))
    check("does not answer" not in err and "no X display" not in err, "harness display: no display wait was needed", err[-500:])
    print("inner: %d checks, %d failed" % (CHECKS, len(FAILS)), flush=True)
    sys.exit(1 if FAILS else 0)

# ------------------------------------------------------------------ outside: a display that never answers
sys.path.insert(0, ROOT)
import libpath  # noqa: E402,F401  (the shared library)
from nfua_common.testing import offscreen  # noqa: E402
offscreen.setup(app="nfua-eventviewer")    # throwaway HOME, no DISPLAY, no core dumps, NFUA_HARNESS
TMP = tempfile.mkdtemp(prefix="evtv-dispwait-", dir=os.environ.get("TMPDIR"))
env = dict(os.environ, QT_QPA_PLATFORM="xcb", DISPLAY=DEAD, NFUA_DISPLAY_WAIT="1", **private_files(TMP))
env["NFUA_EVENTVIEWER_DISPLAY_TRIES"] = "0"      # one start here; the starts again: tests/displayretry_test.py
env.pop("WAYLAND_DISPLAY", None)
t0 = time.monotonic()
r = subprocess.run([sys.executable, WATCHER], env=env, capture_output=True, text=True, timeout=60, preexec_fn=no_core)
took = time.monotonic() - t0
check(r.returncode == 75, "no display: the watcher exits 75 (EX_TEMPFAIL), not a Qt abort", (r.returncode, r.stderr[-700:]))
check("nfua-eventviewer-watcher: no X display %s" % DEAD in r.stderr and "exit 75" in r.stderr,
      "no display: one clear line names the watcher and the display", r.stderr[-700:])
check("could not connect to display" not in r.stderr, "no display: Qt never tried to connect", r.stderr[-700:])
check("Traceback" not in r.stderr, "no display: no traceback", r.stderr[-700:])
check(0.8 <= took < 20, "no display: it waited about NFUA_DISPLAY_WAIT (1 s), not for ever", took)
check(r.returncode >= 0, "no display: no signal, no core", r.returncode)
check(lock_free(os.path.join(TMP, "data", "watcher.lock")), "no display: its one-copy lock is free again")

from nfua_common.testing import hidden  # noqa: E402
with hidden.Session(app="nfua-eventviewer", wm=False, quiet=True) as s:
    rc = s.run([sys.executable, os.path.abspath(__file__), "--inner"], timeout=120)
check(rc == 0, "harness display part passed", rc)
import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
print("displaywait: %d checks, %d failed%s" % (CHECKS, len(FAILS), (": " + "; ".join(FAILS)) if FAILS else ""))
sys.exit(1 if FAILS else 0)
