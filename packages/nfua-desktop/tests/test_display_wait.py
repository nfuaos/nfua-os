#!/usr/bin/env python3
"""The start when the X display is not there (yet), with no screen at all:
- the launcher (`launch`) takes exit 75 (EX_TEMPFAIL, nfua_common.x11: the display did not answer) as
  "the display is not there yet": it waits NFUA_DESKTOP_DISPLAY_PAUSE and starts the desktop again, at
  most NFUA_DESKTOP_DISPLAY_TRIES times in a row, then gives up with exit 0 and a log line, never
  starting the fallback desktop; a start that works after a 75 runs on as usual; any other code keeps
  the old rule (display gone = the session ended; display there = a crash, fallback after 3 in a row);
  bad TRIES / PAUSE values fall back to the defaults (5 / 2 s);
- desktop.py itself on a display that never answers (DISPLAY=:987, a number no harness hands out)
  waits briefly (the library's display gate in instance.lock, NFUA_DISPLAY_WAIT=1 here) and exits 75
  with one clear line: no Qt abort, no core (RLIMIT_CORE 0).
Stand-ins only: a fake python for the launcher's loop and a fake `xset`, fallback desktop, `logger`,
`notify-send` in a private bin folder; throwaway HOME and runtime folder. Never :0, nothing real started.
        tests/all.sh runs it under nfua_noscreen"""
import os
import pwd
import resource
import shutil
import subprocess
import sys
import tempfile
import time

REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import wire  # noqa: E402
wire.setup()
LAUNCH = os.path.join(ROOT, "launch")
DESKTOP = os.path.join(ROOT, "desktop.py")
DEAD = ":987"                     # never :0-:99; nothing serves it

W = tempfile.mkdtemp(prefix="nfd-display-wait-", dir=os.path.join(REAL_HOME, ".cache"))
BIN = os.path.join(W, "bin")
H = os.path.join(W, "home")
RUN = os.path.join(W, "run")
LOG = os.path.join(W, "desktop.log")
os.makedirs(BIN)
os.makedirs(H + "/.config")
os.makedirs(RUN, mode=0o700)
fails, count = [], [0]


def check(name, cond, extra=""):
    count[0] += 1
    if not cond or os.environ.get("V"):
        print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  " + repr(extra)[:600]), flush=True)
    if not cond:
        fails.append(name)


def no_core():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def write(path, text, mode=0o755):
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode)


def read(name):
    try:
        with open(os.path.join(W, name)) as f:
            return f.read()
    except OSError:
        return ""


for name in ("fallback-desktop", "logger", "notify-send"):          # only note that they were called
    write(os.path.join(BIN, name), "#!/bin/sh\necho \"%s $*\" >> %s/calls\n" % (name, W))
# xset answers as $W/xset says: "gone" (exit 1, the session ended) or "there" (exit 0)
write(os.path.join(BIN, "xset"), "#!/bin/sh\necho \"xset $*\" >> %(w)s/calls\n"
      "[ \"$(cat %(w)s/xset 2>/dev/null)\" = there ] && exit 0\nexit 1\n" % {"w": W})
# the fake python ends with the codes in $W/codes (one per start, the last one repeats) and counts its starts
write(os.path.join(W, "fakepy"), """#!/bin/sh
n=$(cat %(w)s/tries 2>/dev/null || echo 0); n=$((n + 1)); echo $n > %(w)s/tries
code=$(sed -n "${n}p" %(w)s/codes); [ -n "$code" ] || code=$(tail -n 1 %(w)s/codes)
exit $code
""" % {"w": W})

base = {k: v for k, v in os.environ.items()
        if not k.startswith(("WIN10DESKTOP_", "NFUA_DESKTOP_", "XDG_", "NFUA_DISPLAY_"))
        and k not in ("DISPLAY", "WAYLAND_DISPLAY", "SESSION_MANAGER")}
base.update(HOME=H, XDG_CONFIG_HOME=H + "/.config", XDG_CACHE_HOME=H + "/.cache", XDG_RUNTIME_DIR=RUN,
            DISPLAY=DEAD, PATH=BIN + ":" + os.environ.get("PATH", "/usr/bin:/bin"),
            NFUA_DESKTOP_FALLBACK=os.path.join(BIN, "fallback-desktop"))


def calls():
    return [c for c in read("calls").split("\n") if c]


def called(prefix):
    return any(c.startswith(prefix) for c in calls())


def launcher(codes, tries="3", pause="0.1", xset="gone", log=LOG, timeout=60, **extra):
    for name in ("calls", "tries", "desktop.log"):
        try:
            os.remove(os.path.join(W, name))
        except OSError:
            pass
    write(os.path.join(W, "codes"), "\n".join(str(c) for c in codes) + "\n", 0o644)
    write(os.path.join(W, "xset"), xset + "\n", 0o644)
    env = dict(base, NFUA_DESKTOP_PYTHON=os.path.join(W, "fakepy"), NFUA_DESKTOP_LOG=log)
    if tries is not None:
        env["NFUA_DESKTOP_DISPLAY_TRIES"] = tries
    if pause is not None:
        env["NFUA_DESKTOP_DISPLAY_PAUSE"] = pause
    env.update(extra)
    t0 = time.monotonic()
    p = subprocess.run(["/bin/sh", LAUNCH], env=env, capture_output=True, text=True, timeout=timeout,
                       preexec_fn=no_core)
    took = time.monotonic() - t0
    try:
        n = int(read("tries"))
    except ValueError:
        n = 0
    return p.returncode, n, took, p.stderr


try:
    # ------------------------------------------------------------ 1. the launcher's loop (stand-in python)
    rc, n, took, err = launcher([75, 75, 0])
    check("75 = display not there yet: started again until it runs (3 starts, exit 0)", (rc, n) == (0, 3),
          (rc, n, calls()))
    check("a 75 is no crash: no fallback desktop, no notification",
          not called("fallback-desktop") and not called("notify-send"), calls())
    check("a 75 does not ask xset (the display-gone rule is for other codes)", not called("xset"), calls())
    check("each wait is one log line", read("desktop.log").count("display not there yet (exit 75)") == 2,
          read("desktop.log"))
    check("no crash lines for a 75", "ended with code" not in read("desktop.log"), read("desktop.log"))
    check("the pause is waited (2 x 0.1 s) but short", 0.2 <= took < 10, took)

    rc, n, took, err = launcher([75])
    check("bounded: 3 tries allowed = 1 start + 3 more, then it gives up with exit 0", (rc, n) == (0, 4), (rc, n))
    check("giving up starts no fallback desktop, no notification, no syslog line",
          not called(("fallback-desktop", "notify-send", "logger")), calls())
    check("giving up is in the log with the display's name",
          "no X display %s after 4 starts, giving up" % DEAD in read("desktop.log"), read("desktop.log"))

    rc, n, took, err = launcher([75], xset="there")
    check("75 with xset answering (a race): still bounded, no fallback desktop (the old launcher counted it "
          "as a crash and started the fallback)", (rc, n) == (0, 4) and not called("fallback-desktop"),
          (rc, n, calls()))

    rc, n, took, err = launcher([75], tries="0")
    check("TRIES 0: one start, then it gives up at once", (rc, n) == (0, 1) and "giving up" in read("desktop.log"),
          (rc, n, read("desktop.log")))

    rc, n, took, err = launcher([75, 75, 3, 0], xset="there", tries="2")
    check("a run of 75s is reset by another code (75 75 crash 75-free start: 4 starts, no give-up)",
          (rc, n) == (0, 4) and "giving up" not in read("desktop.log"), (rc, n, read("desktop.log")))

    rc, n, took, err = launcher([75, 1])
    check("after a 75 another code keeps the old rule (display gone = exit 0, xset asked)",
          (rc, n) == (0, 2) and called("xset"), (rc, n, calls()))

    rc, n, took, err = launcher([1])
    check("a crash with the display gone ends it as before (one start, exit 0)", (rc, n) == (0, 1), (rc, n))

    rc, n, took, err = launcher([1, 1, 1, 0], xset="there", timeout=30)
    check("3 quick crashes with the display there still start the fallback desktop (old rule kept)",
          n == 3 and called("fallback-desktop") and "giving up, starting" in read("desktop.log"),
          (rc, n, calls(), read("desktop.log")))
    check("the old rule's notification is still sent", called("notify-send"), calls())

    for bad in ("junk", "-1", "", "2x"):
        rc, n, took, err = launcher([75], tries=bad, pause="0.05")
        check("a bad NFUA_DESKTOP_DISPLAY_TRIES (%r) falls back to the default 5 (6 starts)" % bad,
              (rc, n) == (0, 6), (rc, n))
    rc, n, took, err = launcher([75], tries=None, pause="0.05")
    check("no NFUA_DESKTOP_DISPLAY_TRIES: the default 5 (6 starts)", (rc, n) == (0, 6), (rc, n))

    rc, n, took, err = launcher([75], tries="1", pause="junk")
    check("a bad NFUA_DESKTOP_DISPLAY_PAUSE falls back to the default 2 s", (rc, n) == (0, 2) and 1.8 <= took < 10,
          (rc, n, took))

    rc, n, took, err = launcher([75], tries="1", log="-")
    check("log off (-): the wait and the give-up lines go to stderr instead",
          (rc, n) == (0, 2) and "display not there yet" in err and "giving up" in err
          and not os.path.exists(LOG), (rc, n, err))

    if wire.OLD_APP:
        old_var = wire.OLD_APP.upper() + "_LOG"
        rc, n, took, err = launcher([75], tries="1", pause="0.05", NFUA_DESKTOP_LOG="",
                                    **{old_var: os.path.join(W, "old.log")})
        check("the old %s name still works for the new lines" % old_var,
              (rc, n) == (0, 2) and "giving up" in read("old.log") and not os.path.exists(LOG), (rc, n, read("old.log")))

    # ------------------------------------------------------------ 2. desktop.py itself on a dead display
    dead = dict(base, QT_QPA_PLATFORM="xcb", NFUA_DISPLAY_WAIT="1", NFUA_DESKTOP_LOG=os.path.join(W, "real.log"),
                NFUA_DESKTOP_CONFIG_DIR=os.path.join(W, "cfg"))
    t0 = time.monotonic()
    p = subprocess.run([sys.executable, DESKTOP], env=dead, cwd=ROOT, capture_output=True, text=True, timeout=60,
                       preexec_fn=no_core)
    took = time.monotonic() - t0
    out = p.stdout + p.stderr + read("real.log")          # after the lock its output goes to its log
    check("dead display: desktop.py exits 75 (EX_TEMPFAIL), not a Qt abort", p.returncode == 75,
          (p.returncode, out[-500:]))
    check("dead display: one clear line names the app and the display and exit 75",
          "nfua-desktop: no X display %s" % DEAD in out and "exit 75" in out, out[-500:])
    check("dead display: Qt never tried to open it", "could not connect to display" not in out.lower()
          and "qt.qpa.xcb" not in out, out[-500:])
    check("dead display: it waited about NFUA_DISPLAY_WAIT (1 s), not for ever", 0.8 <= took < 20, took)
    check("dead display: the lock was released (a second try gets 75 again, not 'already running')",
          subprocess.run([sys.executable, DESKTOP], env=dead, cwd=ROOT, capture_output=True, text=True,
                         timeout=60, preexec_fn=no_core).returncode == 75)

    # the real program under the real launcher: 75 twice, then it gives up (no fallback)
    for name in ("calls",):
        try:
            os.remove(os.path.join(W, name))
        except OSError:
            pass
    env = dict(dead, NFUA_DESKTOP_LOG=LOG, NFUA_DESKTOP_DISPLAY_TRIES="1", NFUA_DESKTOP_DISPLAY_PAUSE="0.1")
    try:
        os.remove(LOG)
    except OSError:
        pass
    p = subprocess.run(["/bin/sh", LAUNCH], env=env, capture_output=True, text=True, timeout=90, preexec_fn=no_core)
    out = p.stdout + p.stderr + read("desktop.log")
    check("launcher + desktop.py on a dead display: 2 starts, each exit 75, then a clean exit 0",
          p.returncode == 0 and out.count("nfua-desktop: no X display %s" % DEAD) == 2
          and "no X display %s after 2 starts, giving up" % DEAD in read("desktop.log"),
          (p.returncode, out[-600:], read("desktop.log")))
    check("launcher + desktop.py: no fallback desktop", not called("fallback-desktop"), calls())
finally:
    if not fails and os.path.basename(W).startswith("nfd-display-wait-"):
        shutil.rmtree(W, ignore_errors=True)

print("display-wait: %d checks, %d failed%s" % (count[0], len(fails), "" if not fails else "  (work dir %s)" % W))
sys.exit(1 if fails else 0)
