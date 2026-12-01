"""End / End tree / Suspend / Resume on the tests' own stand-ins only (by pid), the Claude-session
gate, the harness fence (a process without the stand-in mark is never signalled), pid reuse,
protected names, and the wait chain."""
import json
import os
import shutil
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_resmon import wire   # noqa: E402,F401
from nfua_common import automation   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import standins   # noqa: E402
from nfua_resmon import actions, details   # noqa: E402

t = Checks("actions")
RUN = [sys.executable, os.path.join(HERE, "run.py")]
CLEAN = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
for k in automation.keys():
    del os.environ[k]                    # the harness may carry the caller's: the gate is tested below


def run(*args, env=None):
    r = subprocess.run(RUN + [str(a) for a in args], capture_output=True, text=True, timeout=30,
                       env=env or CLEAN)
    try:
        return r.returncode, json.loads(r.stdout)
    except ValueError:
        return r.returncode, {"raw": r.stdout + r.stderr}


t.ok(actions.in_harness(), "the test runs inside a harness (the stand-in fence is on)")
try:
    # ------------------------------------------------------------- gate
    p, _ = standins.start("sleep")
    for marker in ("CLAUDE_CODE_TEST", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
        rc, out = run("--suspend", p.pid, env=dict(CLEAN, **{marker: "1"}))
        t.eq((rc, out.get("done")), (1, False), "an agent session (%s) --suspend is refused" % marker)
        t.ok("automation session" in out.get("why", ""), "with the reason (%s)" % marker, out)
        t.eq(standins.state(p.pid), "S", "and the process was not touched (%s)" % marker)
        os.environ[marker] = "1"
        t.raises(actions.Refused, lambda: actions.end(p.pid), "actions.end refuses in %s" % marker)
        del os.environ[marker]
        rc, out = run("--plan", "end", p.pid, env=dict(CLEAN, **{marker: "1"}))
        t.ok(rc == 0 and out.get("gate") and out.get("targets") == [p.pid],
             "--plan works (dry run) and names the gate (%s)" % marker, out)

    # ------------------------------------------------------------- suspend / resume / end
    rc, out = run("--suspend", p.pid)
    time.sleep(0.2)
    t.eq((rc, out.get("done"), standins.state(p.pid)), (0, True, "T"), "Suspend stops the stand-in")
    rc, out = run("--resume", p.pid)
    time.sleep(0.2)
    t.ok(rc == 0 and standins.state(p.pid) in ("S", "R"), "Resume lets it run again", standins.state(p.pid))
    rc, out = run("--end", p.pid)
    t.ok(rc == 0 and standins.gone(p.pid), "End process ends it", out)

    # stopped process: SIGTERM waits, the 2 s follow-up SIGKILL ends it
    q, _ = standins.start("sleep")
    os.kill(q.pid, signal.SIGSTOP)
    rc, out = run("--end", q.pid)
    t.ok(rc == 0 and standins.gone(q.pid, 6), "End process also ends a suspended process (kill after 2 s)", out)

    # ------------------------------------------------------------- end tree
    tr, kids = standins.start("tree", 3)
    kids = [int(k) for k in kids]
    rc, out = run("--end-tree", tr.pid)
    t.ok(rc == 0 and set(kids) <= set(out.get("targets", [])), "End process tree names the children", out)
    t.ok(standins.gone(tr.pid) and all(standins.gone(k) for k in kids), "and ends them all")

    # ------------------------------------------------------------- fence: not a stand-in
    env = {k: v for k, v in CLEAN.items() if k != "NFUA_RESMON_STANDIN"}
    plain = subprocess.Popen(["sleep", "60"], env=env)
    time.sleep(0.2)
    rc, out = run("--suspend", plain.pid)
    t.eq((rc, out.get("done")), (1, False), "inside the harness a process without the stand-in mark is refused")
    t.eq(standins.state(plain.pid), "S", "and stays untouched")
    plain.kill()
    plain.wait()

    # ------------------------------------------------------------- pid reuse
    r, _ = standins.start("sleep")
    start = actions.identity(r.pid)[0]
    t.raises(actions.Refused, lambda: actions.suspend(r.pid, start + 1),
             "a pid whose start time differs (used again) is never signalled")
    t.eq(standins.state(r.pid), "S", "the stand-in was not touched")
    t.raises(actions.Refused, lambda: actions.end(1), "pid 1 is a hard block")

    # ------------------------------------------------------------- protected names
    from nfua_common import protected
    names = sorted(n for n in protected.names() if len(n) <= 15 and n[0].isalpha())
    pname = "lightdm" if "lightdm" in names else names[0]
    folder = os.path.join(os.environ.get("W") or "/tmp", "resmon-prot-%d" % os.getpid())
    os.makedirs(folder, exist_ok=True)
    fake = os.path.join(folder, pname)              # a script's comm is its file name
    with open(fake, "w") as f:
        f.write("#!%s\nimport time\ntime.sleep(60)\n" % sys.executable)
    os.chmod(fake, 0o755)
    pp = subprocess.Popen([fake], env=dict(CLEAN, NFUA_RESMON_STANDIN="1"))
    time.sleep(0.5)
    rc, out = run("--end", pp.pid)
    t.ok(rc == 1 and out.get("warning") and standins.state(pp.pid) == "S",
         "a protected name (%s) needs --yes after the warning" % pname, out)
    # protected session process must NEVER be suspended even with --yes
    rc, out = run("--suspend", pp.pid, "--yes")
    t.eq((rc, out.get("done"), standins.state(pp.pid)), (1, False, "S"),
         "a protected name (%s) is hard-blocked from suspend even with --yes" % pname, out)
    t.raises(actions.Refused, lambda: actions.suspend(pp.pid),
             "actions.suspend refuses protected name %s" % pname)
    rc, out = run("--plan", "suspend", pp.pid)
    t.ok(rc == 0 and out.get("hard_block") and out.get("ok") is False,
         "--plan suspend reports hard_block for protected name %s" % pname, out)
    rc, out = run("--end", pp.pid, "--yes")
    t.ok(rc == 0 and standins.gone(pp.pid), "with --yes the user's choice is done", out)
    pp.wait()
    os.remove(fake)

    # ------------------------------------------------------------- suspend hard-blocks (self + desktop/audio daemons)
    t.raises(actions.Refused, lambda: actions.suspend(os.getpid()),
             "Resource Monitor hard-blocks suspending itself")
    for daemon in ("pipewire", "wireplumber", "pulseaudio", "nfua-taskbar", "nfua-desktop",
                   "nfua-lockscreen", "nfua-polkit-agent", "xfwm4"):
        fake = os.path.join(folder, daemon)
        with open(fake, "w") as f:
            f.write("#!%s\nimport time\ntime.sleep(60)\n" % sys.executable)
        os.chmod(fake, 0o755)
        dp = subprocess.Popen([fake], env=dict(CLEAN, NFUA_RESMON_STANDIN="1"))
        time.sleep(0.3)
        rc, out = run("--suspend", dp.pid, "--yes")
        t.eq((rc, out.get("done"), standins.state(dp.pid)), (1, False, "S"),
             "daemon %s is hard-blocked from --suspend" % daemon, out)
        t.raises(actions.Refused, lambda pid=dp.pid: actions.suspend(pid),
                 "actions.suspend refuses %s" % daemon)
        rc, out = run("--plan", "suspend", dp.pid)
        t.ok(rc == 0 and out.get("hard_block") and out.get("ok") is False,
             "--plan suspend reports hard_block for %s" % daemon, out)
        # End is still permitted with confirmation / --yes
        rc, out = run("--end", dp.pid, "--yes")
        t.ok(rc == 0 and standins.gone(dp.pid), "%s can still be ended with --yes" % daemon, out)
        dp.wait()
        os.remove(fake)

    # Python resident invocation (`python3 .../nfua-polkit-agent/run.py`) is also blocked from suspend
    py_dir = os.path.join(folder, "nfua-polkit-agent")
    os.makedirs(py_dir, exist_ok=True)
    py_run = os.path.join(py_dir, "run.py")
    with open(py_run, "w") as f:
        f.write("import time\ntime.sleep(60)\n")
    pyp = subprocess.Popen([sys.executable, py_run], env=dict(CLEAN, NFUA_RESMON_STANDIN="1"))
    time.sleep(0.3)
    t.raises(actions.Refused, lambda: actions.suspend(pyp.pid),
             "actions.suspend refuses python3 resident nfua-polkit-agent/run.py")
    pyp.kill()
    pyp.wait()
    os.remove(py_run)
    os.rmdir(py_dir)
    os.rmdir(folder)

    # ------------------------------------------------------------- wait chain
    rfd, wfd = os.pipe()
    w, _ = standins.start("pipe", stdin=rfd)
    os.close(rfd)
    time.sleep(0.3)
    ch = details.wait_chain(w.pid)
    main_t = ch["threads"][0]
    t.eq(ch["state"], "Waiting (sleeping)", "wait chain: the process state", ch)
    t.ok(main_t["syscall"] == "read" and str(main_t["on"]).startswith("pipe:["), "waits in read on a pipe", main_t)
    t.ok(any(h[0] == os.getpid() for h in main_t["holders"]), "and names the process holding the other end",
         main_t["holders"])
    os.write(wfd, b"x")
    os.close(wfd)
    w.wait(5)
    t.ok("error" in details.wait_chain(w.pid), "wait chain of an ended process says so")
finally:
    standins.stop_all()
sys.exit(t.finish())
