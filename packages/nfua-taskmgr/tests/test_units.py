#!/usr/bin/env python3
"""The kept-ready copy's fixed unit (shell brief fixed-unit-names): `--restart` and `--resident` start
the user unit nfua-taskmgr, "Task Manager (kept ready)", after stopping + resetting it and the old
numbered win10taskmgr-<ms> units; never a number, never CLAUDE* in its environment. Checked through the
read-only `--unit-plan` and with stand-in systemctl / systemd-run on PATH that only record their
arguments; the real systemd user manager is never called and no window opens."""
import json
import os
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *  # noqa: E402,F403

HERE = os.path.dirname(os.path.abspath(__file__))
OLD = "win10taskmgr-[0-9]*.service"


# Everything this suite writes lives in one folder of its own (WORK), removed at the end: the throwaway HOME
# (never the real one: its folders must not be touched), the stand-in commands, their log and runtime folder.
# Before 2026-11-26 the HOME was a second temp folder made at import and never removed (14 were left in /tmp).
PREFIX = "nfua-taskmgr-units."
OLD_PREFIXES = ("w10tm-units-home.", "w10tm-units.")
WORK = ""
SANDBOX_HOME = ""


def leftovers():
    tmp = tempfile.gettempdir()
    return {n for n in os.listdir(tmp) if n.startswith((PREFIX,) + OLD_PREFIXES)}


def base_env(**extra):
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "NFUA_TASKMGR_INSTANCE", "NFUA_TASKMGR_TEST",
                                                           "NFUA_TASKMGR_NO_UNIT", "SESSION_MANAGER", "XDG_CONFIG_HOME",
                                                           "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME")}
    env["HOME"] = SANDBOX_HOME
    env["QT_QPA_PLATFORM"] = "offscreen"
    env.update(extra)
    return env


def plan(*args, **extra):
    r = subprocess.run([BIN, "--unit-plan", *args], env=base_env(**extra), capture_output=True, text=True, timeout=10)
    return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else None


def main():
    global WORK, SANDBOX_HOME
    before = leftovers()
    WORK = tempfile.mkdtemp(prefix=PREFIX)
    SANDBOX_HOME = os.path.join(WORK, "home")
    os.makedirs(SANDBOX_HOME)
    try:
        checks()
    finally:
        if WORK.startswith(os.path.join(tempfile.gettempdir(), PREFIX)):
            subprocess.run(["rm", "-rf", "--", WORK])
    new = leftovers() - before
    check("the suite leaves no folder behind (its own temp root is gone, no new units folder in the temp dir)",
          not os.path.exists(WORK) and not new, sorted(new))
    return summary("units")


def checks():
    p = plan(CLAUDE_CODE_TEST="1", ANTIGRAVITY_AGENT="1", AGY_SESSION="1", INVOCATION_ID="abc", TM_UNIT_KEEP="kept")
    check("--unit-plan prints three commands", isinstance(p, list) and len(p) == 3, p)
    if p and len(p) == 3:
        stop, reset, run = p
        check("stops the fixed unit and the old numbered ones",
              stop == ["systemctl", "--user", "--quiet", "stop", "nfua-taskmgr.service", OLD], stop)
        check("resets them too", reset == ["systemctl", "--user", "--quiet", "reset-failed", "nfua-taskmgr.service", OLD], reset)
        units = [a for a in run if a.startswith("--unit=")]
        check("systemd-run under the fixed name nfua-taskmgr (no number)",
              run[:4] == ["systemd-run", "--user", "--collect", "--quiet"] and units == ["--unit=nfua-taskmgr"]
              and not re.search(r"\d", units[0]), run[:6])
        check("plain description 'Task Manager (kept ready)'", "--description=Task Manager (kept ready)" in run, run[:6])
        props = [a for a in run if a.startswith("--property=")]
        check("a copy that finds no X display (exit 75) is started again: after 2 s, at most 3 starts a minute; "
              "nothing else is restarted", props == ["--property=RestartForceExitStatus=75", "--property=RestartSec=2",
                                                     "--property=StartLimitIntervalSec=60",
                                                     "--property=StartLimitBurst=3"], props)
        envs = [a[len("--setenv="):] for a in run if a.startswith("--setenv=")]
        check("no agent variable (CLAUDE* / ANTIGRAVITY_* / AGY_*) is handed to the unit",
              not any(e.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) for e in envs),
              [e for e in envs if e.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))])
        check("systemd's per-unit variables are dropped", not any(e.startswith("INVOCATION_ID=") for e in envs))
        check("the session's own variables are kept", "TM_UNIT_KEEP=kept" in envs)
        check("--restart without --hidden opens the window", run[-2:] == [os.path.realpath(BIN), "--show"], run[-3:])
    p = plan("--hidden")
    check("--hidden: the copy starts in the background", p and p[-1][-1] == "--hidden", p and p[-1][-3:])
    p = plan(NFUA_TASKMGR_INSTANCE="t1")
    check("a separate instance gets its own unit and never stops the old numbered ones",
          p and p[0][-1] == "nfua-taskmgr-t1.service" and OLD not in p[0] and "--unit=nfua-taskmgr-t1" in p[2], p and p[0])

    # stand-in systemctl / systemd-run: record and succeed, start nothing
    work = os.path.join(WORK, "standin")
    os.makedirs(work)
    bindir = os.path.join(work, "bin")
    os.makedirs(bindir)
    log = os.path.join(work, "calls.jsonl")
    for name in ("systemctl", "systemd-run"):
        with open(os.path.join(bindir, name), "w") as f:
            f.write("#!/usr/bin/python3\nimport json, sys\nopen(%r, 'a').write(json.dumps(sys.argv) + '\\n')\n" % log)
        os.chmod(os.path.join(bindir, name), 0o755)
    rt = os.path.join(work, "rt")
    os.makedirs(rt, mode=0o700)
    for args, want in ((["--resident"], "--hidden"), (["--restart"], "--show"), (["--restart", "--hidden"], "--hidden")):
        open(log, "w").close()
        env = base_env(PATH=bindir + ":" + os.environ["PATH"], HOME=os.path.join(work, "home"),
                       XDG_RUNTIME_DIR=rt, NFUA_TASKMGR_INSTANCE="unittest%d" % os.getpid(),
                       CLAUDE_CODE_TEST="1", ANTIGRAVITY_AGENT="1", AGY_SESSION="1")
        r = subprocess.run([BIN, *args], env=env, capture_output=True, text=True, timeout=30)
        calls = [json.loads(ln) for ln in open(log) if ln.strip()]
        names = [os.path.basename(c[0]) for c in calls]
        unit = "nfua-taskmgr-unittest%d" % os.getpid()
        run = calls[-1] if calls else []
        check(" ".join(args) + ": stop, reset-failed, then systemd-run under the fixed name",
              names == ["systemctl", "systemctl", "systemd-run"] and calls[0][-1] == unit + ".service"
              and "--unit=" + unit in run and "--description=Task Manager (kept ready)" in run and run[-1] == want,
              [c[:7] for c in calls])
        check(" ".join(args) + ": no CLAUDE* / ANTIGRAVITY_* / AGY_* reaches the unit",
              not any(a.startswith(("--setenv=CLAUDE", "--setenv=ANTIGRAVITY_", "--setenv=AGY_")) for a in run))
        check(" ".join(args) + ": waits for the unit's copy, then says so (the stand-in starts none)",
              r.returncode == 1 and "did not answer within 5 s" in r.stderr, (r.returncode, r.stderr[-200:]))

    # A copy that waits for the X display (xcb): the launcher waits through every try the unit may make
    # (5 s + 3 tries x NFUA_DISPLAY_WAIT + 2 x 2 s between them), then says so; offscreen above: 5 s as before.
    open(log, "w").close()
    env = base_env(PATH=bindir + ":" + os.environ["PATH"], HOME=os.path.join(work, "home"), XDG_RUNTIME_DIR=rt,
                   NFUA_TASKMGR_INSTANCE="unitwait%d" % os.getpid(), DISPLAY=":987", NFUA_DISPLAY_WAIT="0.1")
    env.pop("QT_QPA_PLATFORM", None)
    env.pop("WAYLAND_DISPLAY", None)
    t = time.monotonic()
    r = subprocess.run([BIN, "--resident"], env=env, capture_output=True, text=True, timeout=30)   # (launcher only: starts no Qt)
    took = time.monotonic() - t
    check("--resident on xcb: waits 5 s + the unit's display tries (9.3 s at NFUA_DISPLAY_WAIT=0.1), then says so",
          r.returncode == 1 and "did not answer within 9.3 s" in r.stderr and 9.0 <= took <= 14,
          (r.returncode, round(took, 2), r.stderr[-200:]))

    sys.path.insert(0, os.path.dirname(HERE))
    import install  # noqa: E402
    check("autostart starts the kept-ready copy with --resident",
          "\nExec=" in install.AUTOSTART_TEXT and install.AUTOSTART_TEXT.split("\nExec=")[1].split("\n")[0].endswith(
              "nfua-taskmgr --resident"), install.AUTOSTART_TEXT)


if __name__ == "__main__":
    sys.exit(main())
