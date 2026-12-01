#!/usr/bin/env python3
"""The start when the X display is not there (yet), on the hidden screen (tests/hidden.sh):
- taskbar.py with a display that never answers (DISPLAY=:987, a number no harness hands out) waits
  briefly (nfua_common.x11.require_display, NFUA_DISPLAY_WAIT=1 here) and exits 75 with one clear line:
  no GTK abort, no core (run with RLIMIT_CORE 0);
- the launcher (`launch`) takes 75 as "the display is not there yet": it waits and starts it again a
  bounded number of times (NFUA_TASKBAR_DISPLAY_TRIES / _PAUSE), then gives up with exit 0 and a log
  line, never starting the fallback panel; a start that works after a 75 runs on as usual; any other
  code keeps the old rule (display gone = the session ended, exit 0);
- with the harness display the taskbar starts as before (a window, --status answers).
Stand-ins: a fake python for the launcher's loop, a fake `xset`, `xfce4-panel`, `logger`, `notify-send`
in a private bin folder. Run through hidden.sh only; never :0."""
import json
import os
import resource
import subprocess
import sys
import tempfile
import time

if not os.environ.get("NFUA_HIDDEN_DISPLAY"):
    print("run through tests/hidden.sh (private screen)")
    sys.exit(2)
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
TASKBAR = os.path.join(ROOT, "taskbar.py")
LAUNCH = os.path.join(ROOT, "launch")
DEAD = ":987"                     # never :0-:99; nothing serves it

count = fails = 0


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)[:600]))


def no_core():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def run(argv, env, timeout=60):
    t0 = time.monotonic()
    p = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=timeout, preexec_fn=no_core)
    return p.returncode, p.stdout, p.stderr, time.monotonic() - t0


def write(path, text, mode=0o755):
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode)


W = tempfile.mkdtemp(prefix="tb-display-wait-", dir=os.environ.get("W"))
BIN = os.path.join(W, "bin")
os.makedirs(BIN)
for name in ("xfce4-panel", "logger", "notify-send"):        # only note that they were called
    write(os.path.join(BIN, name), "#!/bin/sh\necho \"%s $*\" >> %s/calls\n" % (name, W))
write(os.path.join(BIN, "xset"), "#!/bin/sh\necho \"xset $*\" >> %s/calls\nexit 1\n" % W)   # the display is gone


def calls():
    try:
        with open(os.path.join(W, "calls")) as f:
            return f.read().split("\n")
    except OSError:
        return []


def fresh():
    for name in ("calls", "tries", "taskbar.log"):
        try:
            os.remove(os.path.join(W, name))
        except OSError:
            pass


def log_text():
    try:
        with open(os.path.join(W, "taskbar.log")) as f:
            return f.read()
    except OSError:
        return ""


# ------------------------------------------------------------------ 1. the program itself
dead = dict(os.environ, DISPLAY=DEAD, NFUA_DISPLAY_WAIT="1", NFUA_TASKBAR_LOG=os.path.join(W, "taskbar.log"))
dead.pop("WAYLAND_DISPLAY", None)
rc, out, err, took = run([sys.executable, TASKBAR], dead)
check("no display: taskbar.py exits 75 (EX_TEMPFAIL), not a GTK abort", rc == 75, (rc, err[-400:]))
check("no display: one clear line names the app and the display",
      "nfua-taskbar: no X display %s" % DEAD in err and "exit 75" in err, err[-400:])
check("no display: GTK never tried to open it", "cannot open display" not in err.lower(), err[-400:])
check("no display: it waited about NFUA_DISPLAY_WAIT (1 s), not for ever", 0.8 <= took < 15, took)
check("no display: no core (no signal)", rc >= 0, rc)

# ------------------------------------------------------------------ 2. the launcher's loop (stand-in python)
# The fake python ends with the codes in $W/codes (one per start, the last one repeats) and counts its starts.
write(os.path.join(W, "fakepy"), """#!/bin/sh
n=$(cat %(w)s/tries 2>/dev/null || echo 0); n=$((n + 1)); echo $n > %(w)s/tries
code=$(sed -n "${n}p" %(w)s/codes); [ -n "$code" ] || code=$(tail -n 1 %(w)s/codes)
exit $code
""" % {"w": W})


def launcher(codes, tries="3", pause="0.1", timeout=60):
    fresh()
    with open(os.path.join(W, "codes"), "w") as f:
        f.write("\n".join(str(c) for c in codes) + "\n")
    env = dict(os.environ, DISPLAY=DEAD, PATH=BIN + ":" + os.environ["PATH"], NFUA_TASKBAR_PYTHON=os.path.join(W, "fakepy"),
               NFUA_TASKBAR_LOG=os.path.join(W, "taskbar.log"), NFUA_TASKBAR_DISPLAY_TRIES=tries,
               NFUA_TASKBAR_DISPLAY_PAUSE=pause)
    rc, out, err, took = run(["/bin/sh", LAUNCH], env, timeout=timeout)
    try:
        with open(os.path.join(W, "tries")) as f:
            n = int(f.read())
    except (OSError, ValueError):
        n = 0
    return rc, n, took


rc, n, took = launcher([75, 75, 0])
check("launcher: 75 = display not there yet: started again until it runs (3 starts)", (rc, n) == (0, 3), (rc, n, calls()))
check("launcher: a 75 is no crash: no fallback panel", not any(c.startswith("xfce4-panel") for c in calls()), calls())
check("launcher: a 75 does not ask xset (the display-gone rule is for other codes)",
      not any(c.startswith("xset") for c in calls()), calls())
check("launcher: each wait is in the log", log_text().count("display not there yet") == 2, log_text())

rc, n, took = launcher([75])
check("launcher: bounded: 3 tries allowed = 1 start + 3 more, then it gives up with exit 0", (rc, n) == (0, 4), (rc, n))
check("launcher: giving up starts no fallback panel and no notification",
      not any(c.startswith(("xfce4-panel", "notify-send")) for c in calls()), calls())
check("launcher: giving up is in the log", "giving up" in log_text() and "no X display" in log_text(), log_text())
check("launcher: the pauses are short and bounded", took < 10, took)

rc, n, took = launcher([75, 1])
check("launcher: after a 75 another code keeps the old rule (display gone = exit 0, xset asked)",
      (rc, n) == (0, 2) and any(c.startswith("xset") for c in calls()), (rc, n, calls()))

rc, n, took = launcher([1])
check("launcher: a crash with the display gone ends it as before (one start, exit 0)", (rc, n) == (0, 1), (rc, n))

rc, n, took = launcher([75], tries="junk")
check("launcher: a bad NFUA_TASKBAR_DISPLAY_TRIES falls back to the default (bounded all the same)",
      rc == 0 and 2 <= n <= 7, (rc, n))

# the real program under the real launcher with the dead display: 75 twice, then it gives up
fresh()
env = dict(dead, PATH=BIN + ":" + os.environ["PATH"], NFUA_TASKBAR_DISPLAY_TRIES="1", NFUA_TASKBAR_DISPLAY_PAUSE="0.1")
env.pop("NFUA_TASKBAR_PYTHON", None)
rc, out, err, took = run(["/bin/sh", LAUNCH], env, timeout=60)
check("launcher + taskbar.py on a dead display: 2 starts, each exit 75, then a clean exit 0",
      rc == 0 and err.count("no X display %s" % DEAD) == 2 and "giving up" in log_text(), (rc, err[-600:], log_text()))
check("launcher + taskbar.py: no fallback panel", not any(c.startswith("xfce4-panel") for c in calls()), calls())

# ------------------------------------------------------------------ 3. the harness display: starts as before
cfgdir = os.path.join(W, "cfg")
os.makedirs(cfgdir)
live = dict(os.environ, NFUA_TASKBAR_CONFIG_DIR=cfgdir, NFUA_TASKBAR_LOG=os.path.join(W, "live.log"))
p = subprocess.Popen([sys.executable, TASKBAR], env=live, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                     text=True, preexec_fn=no_core)
st = {}
end = time.monotonic() + 20
while time.monotonic() < end and p.poll() is None:
    r = subprocess.run([sys.executable, TASKBAR, "--status"], env=live, capture_output=True, text=True, timeout=20)
    try:
        st = json.loads(r.stdout or "{}")
    except ValueError:
        st = {}
    if st.get("rect"):
        break
    time.sleep(0.3)
check("harness display: the taskbar starts and shows its bar as before", bool(st.get("rect")) and p.poll() is None,
      (p.poll(), st.get("running")))
subprocess.run([sys.executable, TASKBAR, "--quit"], env=live, capture_output=True, timeout=20)
try:
    rc = p.wait(15)
except subprocess.TimeoutExpired:
    p.kill()                                 # our own child, by its object (pid)
    rc = p.wait(5)
err = p.stderr.read()
check("harness display: --quit ends it with 0", rc == 0, (rc, err[-400:]))
check("harness display: no display wait was needed (no retry line)", "does not answer" not in err, err[-400:])

print("display-wait: %d checks, %d failed" % (count, fails))
sys.exit(1 if fails else 0)
