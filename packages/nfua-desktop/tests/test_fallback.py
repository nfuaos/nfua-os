#!/usr/bin/env python3
"""The launcher (`launch`) after 3 crashes in a row, with no screen at all:
- with the fallback desktop installed (this PC: xfdesktop) it is started instead, as before;
- with the fallback NOT installed (NFUA OS ships no xfdesktop) the launcher never runs a missing
  program: it starts the desktop again after a pause that doubles per crash (NFUA_DESKTOP_RETRY_PAUSE,
  at most NFUA_DESKTOP_RETRY_MAX), with one notification and one log line per run of crashes, and
  ends with exit 0 as soon as a start ends normally; bad values fall back to the defaults (5 / 60 s).
Stand-ins only: a fake python for the loop, fake `xset` (the X session is there), fallback, `logger`,
`notify-send` in a private bin folder; throwaway HOME and runtime folder. Nothing real is started.
        tests/all.sh runs it under nfua_noscreen"""
import os
import pwd
import resource
import shutil
import subprocess
import tempfile
import time

REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAUNCH = os.path.join(ROOT, "launch")
W = tempfile.mkdtemp(prefix="nfd-fallback-", dir=os.path.join(REAL_HOME, ".cache"))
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
    resource.setrlimit(resource.RLIMIT_CORE, (1, 1))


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


for name in ("fallback-desktop", "logger", "notify-send", "sleep"):     # only note that they were called
    write(os.path.join(BIN, name), "#!/bin/sh\necho \"%s $*\" >> %s/calls\n" % (name, W))
write(os.path.join(BIN, "xset"), "#!/bin/sh\nexit 0\n")                 # the X session is there
write(os.path.join(W, "fakepy"), """#!/bin/sh
n=$(cat %(w)s/tries 2>/dev/null || echo 0); n=$((n + 1)); echo $n > %(w)s/tries
code=$(sed -n "${n}p" %(w)s/codes); [ -n "$code" ] || code=$(tail -n 1 %(w)s/codes)
exit $code
""" % {"w": W})

base = {k: v for k, v in os.environ.items()
        if not k.startswith(("WIN10DESKTOP_", "NFUA_DESKTOP_", "XDG_", "NFUA_DISPLAY_"))
        and k not in ("DISPLAY", "WAYLAND_DISPLAY", "SESSION_MANAGER")}
base.update(HOME=H, XDG_CONFIG_HOME=H + "/.config", XDG_CACHE_HOME=H + "/.cache", XDG_RUNTIME_DIR=RUN,
            DISPLAY=":987", PATH=BIN + ":" + os.environ.get("PATH", "/usr/bin:/bin"))


def calls(prefix=""):
    return [c for c in read("calls").split("\n") if c and c.startswith(prefix)]


def launcher(codes, fallback, timeout=60, **extra):
    for name in ("calls", "tries", "desktop.log"):
        try:
            os.remove(os.path.join(W, name))
        except OSError:
            pass
    write(os.path.join(W, "codes"), "\n".join(str(c) for c in codes) + "\n", 0o644)
    env = dict(base, NFUA_DESKTOP_PYTHON=os.path.join(W, "fakepy"), NFUA_DESKTOP_LOG=LOG,
               NFUA_DESKTOP_FALLBACK=fallback)
    env.update(extra)
    t0 = time.monotonic()
    p = subprocess.run(["/bin/sh", LAUNCH], env=env, capture_output=True, text=True, timeout=timeout,
                       preexec_fn=no_core)
    try:
        n = int(read("tries"))
    except ValueError:
        n = 0
    return p.returncode, n, time.monotonic() - t0, p.stderr


try:
    # this PC: the fallback is installed -> started after the 3rd crash in a row, as before
    rc, n, took, err = launcher([1, 1, 1, 0], os.path.join(BIN, "fallback-desktop"))
    check("fallback installed: 3 crashes in a row, then the fallback is started (exec, exit of the stand-in)",
          rc == 0 and n == 3 and calls("fallback-desktop") != [], (rc, n, calls(), err))
    check("... with the old notice and log line", len(calls("notify-send")) == 1 and "starting %s instead"
          % os.path.join(BIN, "fallback-desktop") in read("desktop.log"), (calls(), read("desktop.log")))
    check("... and no back-off pause", not calls("sleep 5") and not calls("sleep 10"), calls("sleep"))

    # NFUA OS: no fallback program -> our desktop again with growing pauses, never the missing program
    missing = "nfua-no-such-desktop-%d" % os.getpid()
    rc, n, took, err = launcher([1, 1, 1, 1, 1, 1, 0], missing, NFUA_DESKTOP_RETRY_PAUSE="3",
                                NFUA_DESKTOP_RETRY_MAX="10")
    log = read("desktop.log")
    check("fallback missing: the desktop is started again until a start ends normally (7 starts, exit 0)",
          rc == 0 and n == 7, (rc, n, err, log))
    check("... the missing program is never run (no 'not found' from the shell)",
          "not found" not in err and missing not in calls() and "starting %s instead" % missing not in log, (err, log))
    pauses = [c.split()[1] for c in calls("sleep") if c.split()[1] != "1"]
    check("... pauses after crash 3, 4, 5, 6: 3, 6, 10, 10 s (doubled, at most RETRY_MAX)",
          pauses == ["3", "6", "10", "10"], calls("sleep"))
    check("... crashes 1 and 2 keep the old 1 s pause", calls("sleep").count("sleep 1") == 2, calls("sleep"))
    check("... one notification and one logger line for the whole run of crashes",
          len(calls("notify-send")) == 1 and len(calls("logger")) == 0, calls())    # logger is off with a test python
    check("... the log says it once and notes each pause",
          log.count("is not installed: starting it again") == 1 and log.count("start again in") == 4, log)

    # bad values = the defaults
    rc, n, took, err = launcher([1, 1, 1, 0], missing, NFUA_DESKTOP_RETRY_PAUSE="x", NFUA_DESKTOP_RETRY_MAX="-1")
    check("bad RETRY_PAUSE / RETRY_MAX: default pause 5 s", rc == 0 and n == 4 and calls("sleep 5") != [],
          (rc, n, calls("sleep")))
    rc, n, took, err = launcher([1, 1, 1, 1, 0], missing, NFUA_DESKTOP_RETRY_PAUSE="40", NFUA_DESKTOP_RETRY_MAX="7")
    check("RETRY_MAX below RETRY_PAUSE: the pause stays RETRY_PAUSE", [c for c in calls("sleep") if c != "sleep 1"]
          == ["sleep 40", "sleep 40"], calls("sleep"))
finally:
    real = os.path.realpath(W)
    if os.path.basename(real).startswith("nfd-fallback-") and not fails:
        shutil.rmtree(real, ignore_errors=True)
print("test_fallback: %d checks, %d failed%s" % (count[0], len(fails), "" if not fails else " (work dir %s)" % W))
raise SystemExit(1 if fails else 0)
