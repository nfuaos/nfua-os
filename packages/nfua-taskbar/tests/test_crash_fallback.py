#!/usr/bin/env python3
"""The launcher's crash rule (`launch`), with stand-ins only (no display, no taskbar, no real panel):

- a checkout on a PC with xfce4-panel (this PC): after 3 quick crashes in a row it starts the panel
  instead, with the same log line and notification as before (the rule since 2026-11-13);
- a checkout without xfce4-panel, NFUA_TASKBAR_FALLBACK=restart, and the PACKAGED launch (staged by
  install.py --system, FALLBACK_DEFAULT=restart) even with a panel on PATH: never the panel; one
  notification, then starts again after 5, 10, 20, 40, 60, 60 s (NFUA_TASKBAR_BACKOFF / _BACKOFF_MAX),
  until the taskbar exits 0;
- a run of 30 s or more starts the count afresh (pause and notification too);
- the display going away during the pauses still ends the launcher (exit 0);
- bad numbers in the environment fall back to the defaults.
The stand-ins (in a private bin folder that is the whole PATH): a python that exits with the codes
of a list and moves a stand-in clock, `date +%s` reading that clock, `sleep` / `logger` /
`notify-send` / `xfce4-panel` that only note their call, `xset` answering from a file."""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
LAUNCH = os.path.join(ROOT, "launch")
sys.path.insert(0, ROOT)
import wire  # noqa: E402,F401
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("taskbar crash fallback")
W = tempfile.mkdtemp(prefix="tb-crash-", dir=os.environ.get("W") or None)


def write(path, text, mode=0o755):
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode)


def make_bin(name, panel):
    b = os.path.join(W, name)
    os.makedirs(b)
    for tool in ("dirname", "readlink", "mkdir", "cat", "sed", "tail"):
        real = next(p for p in ("/usr/bin/" + tool, "/bin/" + tool) if os.path.exists(p))
        os.symlink(real, os.path.join(b, tool))
    note = "#!/bin/sh\necho \"%s $*\" >> " + W + "/calls\n"
    for tool in ("sleep", "logger", "notify-send") + (("xfce4-panel",) if panel else ()):
        write(os.path.join(b, tool), note % tool)
    # xset: exit 0 while $W/xset-ok has lines left (one used per call), then 1 (the display is gone)
    write(os.path.join(b, "xset"), """#!/bin/sh
n=$(cat %(w)s/xset-n 2>/dev/null || echo 0); n=$((n + 1)); echo $n > %(w)s/xset-n
lim=$(cat %(w)s/xset-limit 2>/dev/null || echo 1000)
[ "$n" -le "$lim" ]
""" % {"w": W})
    write(os.path.join(b, "date"), """#!/bin/sh
if [ "$1" = "+%%s" ]; then cat %(w)s/clock; else exec /bin/date "$@"; fi
""" % {"w": W})
    return b


WITH_PANEL = make_bin("bin-panel", True)
NO_PANEL = make_bin("bin-nopanel", False)
# the stand-in taskbar: exit code n of $W/codes (the last repeats); each run moves the clock by line n of $W/steps (else 1)
FAKEPY = os.path.join(W, "fakepy")
write(FAKEPY, """#!/bin/sh
n=$(cat %(w)s/tries 2>/dev/null || echo 0); n=$((n + 1)); echo $n > %(w)s/tries
step=$(sed -n "${n}p" %(w)s/steps 2>/dev/null); [ -n "$step" ] || step=1
echo $(( $(cat %(w)s/clock) + step )) > %(w)s/clock
code=$(sed -n "${n}p" %(w)s/codes); [ -n "$code" ] || code=$(tail -n 1 %(w)s/codes)
exit $code
""" % {"w": W})


def launcher(codes, bin_dir, script=LAUNCH, steps=(), env=None, xset_limit=1000):
    for n in ("calls", "tries", "taskbar.log", "xset-n"):
        p = os.path.join(W, n)
        if os.path.exists(p):
            os.remove(p)
    write(os.path.join(W, "codes"), "\n".join(str(c) for c in codes) + "\n", 0o644)
    write(os.path.join(W, "steps"), "\n".join(str(s) for s in steps) + "\n", 0o644)
    write(os.path.join(W, "clock"), "1000000\n", 0o644)
    write(os.path.join(W, "xset-limit"), "%d\n" % xset_limit, 0o644)
    e = {"PATH": bin_dir, "HOME": os.path.join(W, "home"), "DISPLAY": ":987", "LANG": "C.UTF-8",
         "NFUA_TASKBAR_PYTHON": FAKEPY, "NFUA_TASKBAR_LOG": os.path.join(W, "taskbar.log")}
    e.update(env or {})
    r = subprocess.run(["/bin/sh", script], env=e, capture_output=True, text=True, timeout=60)
    try:
        with open(os.path.join(W, "tries")) as f:
            n = int(f.read())
    except (OSError, ValueError):
        n = 0
    try:
        with open(os.path.join(W, "calls")) as f:
            calls = [c for c in f.read().split("\n") if c]
    except OSError:
        calls = []
    try:
        with open(os.path.join(W, "taskbar.log")) as f:
            log = f.read()
    except OSError:
        log = ""
    return {"rc": r.returncode, "starts": n, "calls": calls, "log": log, "err": r.stderr,
            "sleeps": [c.split()[1] for c in calls if c.startswith("sleep ")],
            "notes": [c for c in calls if c.startswith("notify-send")],
            "panel": [c for c in calls if c.startswith("xfce4-panel")]}


BACKOFF = ["1", "1", "5", "10", "20", "40", "60", "60"]


def this_pc_rule():
    r = launcher([1, 1, 1], WITH_PANEL)
    t.eq((r["rc"], r["starts"]), (0, 3), "checkout + xfce4-panel installed: 3 starts, then the panel", r)
    t.eq(len(r["panel"]), 1, "checkout + xfce4-panel installed: xfce4-panel started instead (as before)", r["calls"])
    t.ok("giving up, starting xfce4-panel instead" in r["log"], "the old log line", r["log"])
    t.eq(len(r["notes"]), 1, "one notification", r["calls"])
    t.ok("the Xfce panel was started instead" in "".join(r["notes"]), "the old notification text", r["notes"])
    t.eq(r["sleeps"], ["1", "1"], "no back-off pause on the panel path", r["sleeps"])
    r = launcher([1, 1, 1], WITH_PANEL, env={"NFUA_TASKBAR_FALLBACK": "panel"})
    t.eq(len(r["panel"]), 1, "NFUA_TASKBAR_FALLBACK=panel: the panel", r["calls"])


def check_backoff(r, what):
    t.eq((r["rc"], r["starts"]), (0, 9), "%s: started again until it exits 0 (9 starts)" % what, (r["rc"], r["starts"], r["err"][-300:]))
    t.eq(r["panel"], [], "%s: never the Xfce panel" % what, r["calls"])
    t.eq(r["sleeps"], BACKOFF, "%s: pauses 1, 1, then 5, 10, 20, 40, 60, 60 s" % what, r["sleeps"])
    t.eq(len(r["notes"]), 1, "%s: one notification for the whole run of crashes" % what, r["notes"])
    t.ok("started again in 5 s" in "".join(r["notes"]) and "-u critical" in "".join(r["notes"]),
         "%s: the notification says when it starts again" % what, r["notes"])
    t.eq(r["log"].count("starting it again in"), 6, "%s: each pause is in the log" % what, r["log"][-600:])
    t.ok("starting it again in 60 s" in r["log"] and "starting it again in 120 s" not in r["log"],
         "%s: the pause stops growing at 60 s" % what)
    t.ok(not any(c.startswith("logger") for c in r["calls"]), "%s: (stand-in python: no journal line)" % what)


def restart_rule():
    codes = [1] * 8 + [0]
    check_backoff(launcher(codes, NO_PANEL), "checkout without xfce4-panel")
    check_backoff(launcher(codes, WITH_PANEL, env={"NFUA_TASKBAR_FALLBACK": "restart"}),
                  "NFUA_TASKBAR_FALLBACK=restart beside an installed panel")
    run = stage.run(os.path.join(ROOT, "install.py"))
    try:
        t.eq(run.rc, 0, "install.py --system staged the package", run.err[-300:])
        staged = os.path.join(run.dest, "usr/lib/nfua/nfua-taskbar/launch")
        check_backoff(launcher(codes, WITH_PANEL, script=staged), "the packaged launch, a panel on PATH")
        r = launcher([1, 1, 1, 0], WITH_PANEL, script=staged, env={"NFUA_TASKBAR_FALLBACK": "panel"})
        t.eq(len(r["panel"]), 1, "the packaged launch: an explicit NFUA_TASKBAR_FALLBACK=panel is still obeyed", r["calls"])
    finally:
        run.cleanup()


def reset_and_end():
    # 3 quick crashes (pause 5), then one that ran 40 s (count afresh), then 2 quick ones: a new run of 3
    r = launcher([1, 1, 1, 1, 1, 1, 0], NO_PANEL, steps=[1, 1, 1, 40, 1, 1, 1])
    t.eq(r["sleeps"], ["1", "1", "5", "1", "1", "5"], "a run of 30 s or more starts the count and the pause afresh", r["sleeps"])
    t.eq(len(r["notes"]), 2, "a new run of 3 crashes notifies again", r["notes"])
    t.eq(r["rc"], 0, "it ends with the taskbar's exit 0")
    r = launcher([1] * 20, NO_PANEL, xset_limit=4)
    t.eq((r["rc"], r["starts"]), (0, 5), "the display gone during the pauses: the launcher stops (exit 0)", (r["rc"], r["starts"]))
    r = launcher([1] * 5 + [0], NO_PANEL, env={"NFUA_TASKBAR_BACKOFF": "junk", "NFUA_TASKBAR_BACKOFF_MAX": "x"})
    t.eq(r["sleeps"], ["1", "1", "5", "10", "20"], "bad NFUA_TASKBAR_BACKOFF / _MAX: the defaults", r["sleeps"])
    r = launcher([1] * 6 + [0], NO_PANEL, env={"NFUA_TASKBAR_BACKOFF": "2", "NFUA_TASKBAR_BACKOFF_MAX": "1"})
    t.eq(r["sleeps"], ["1", "1", "2", "2", "2", "2"], "a maximum below the first pause is raised to it", r["sleeps"])
    r = launcher([1] * 6 + [0], NO_PANEL, env={"NFUA_TASKBAR_BACKOFF": "3", "NFUA_TASKBAR_BACKOFF_MAX": "20"})
    t.eq(r["sleeps"], ["1", "1", "3", "6", "12", "20"], "own first pause and maximum", r["sleeps"])
    r = launcher([1, 0], NO_PANEL)
    t.eq((r["rc"], r["sleeps"], r["notes"]), (0, ["1"], []), "one crash: started again after 1 s, no notification", r)


t.section(this_pc_rule, "this PC's rule")
t.section(restart_rule, "restart rule")
t.section(reset_and_end, "reset and end")
if os.path.basename(W).startswith("tb-crash-"):
    import shutil
    shutil.rmtree(W, ignore_errors=True)
sys.exit(t.finish())
