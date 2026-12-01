#!/usr/bin/python3
"""The environment a restarted app gets (`win10shell --restart`, how = "systemd-run").
Starts one real transient user unit that only runs /usr/bin/env (no window, nothing restarted)
and reads what arrived. Run: python3 tests/test_env.py"""
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
import nfua_shell as W

n_fail = n_pass = 0


def check(name, ok, why=""):
    global n_pass, n_fail
    n_pass, n_fail = n_pass + bool(ok), n_fail + (not ok)
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "  (%s)" % why if why else ""), flush=True)


KEEP = {"__GL_SYNC_TO_VBLANK": "1", "__GL_SHADER_DISK_CACHE_SIZE": "123", "__NV_PRIME_RENDER_OFFLOAD": "0",
        "__GLX_VENDOR_LIBRARY_NAME": "nvidia", "_JAVA_OPTIONS": "-Dx=1", "DISPLAY": ":0", "MANAGER": "kept",
        "W10SH_TEST_MARK": "mark %d" % os.getpid()}
DROP = {"CLAUDE_CODE_ENTRYPOINT": "x", "CLAUDECODE": "1", "ANTIGRAVITY_AGENT": "1", "ANTIGRAVITY_CLI": "x",
        "AGY_ACCOUNT": "x", "INVOCATION_ID": "x", "JOURNAL_STREAM": "8:1",
        "NOTIFY_SOCKET": "/x", "SYSTEMD_EXEC_PID": "1", "MANAGERPID": "1", "MANAGERPIDFDID": "1",
        "MEMORY_PRESSURE_WATCH": "/x", "MEMORY_PRESSURE_WRITE": "x", "_": "/usr/bin/env", "SNIP_DIR": "/x"}

# 1 the filter itself
for k in KEEP:
    check("filter keeps %s" % k, W.keep_env(k))
for k in DROP:
    if k != "SNIP_DIR":
        check("filter drops %s" % k, not W.keep_env(k))
check("an app's own drop_env prefix is dropped only for that app",
      W.keep_env("SNIP_DIR") and not W.keep_env("SNIP_DIR", ["SNIP_"]))

saved_env = dict(os.environ)
try:
    os.environ.update({"CLAUDECODE": "1", "ANTIGRAVITY_AGENT": "1", "AGY_ACCOUNT": "x", "DISPLAY": ":0"})
    ce = W.clean_env(["SNIP_"])
    check("clean_env drops CLAUDE*, ANTIGRAVITY_* and AGY_* while keeping DISPLAY",
          not any(W.is_agent_env_key(k) for k in ce) and ce.get("DISPLAY") == ":0",
          [k for k in ce if W.is_agent_env_key(k)])
finally:
    os.environ.clear()
    os.environ.update(saved_env)

# 2 the real session environment loses nothing but the listed names
env, source = W.session_env()
if env is None:
    check("session environment can be read", False, "no session process found")
else:
    raw = W.proc_env(int(source.split("pid ")[1].rstrip(")")))
    lost = sorted(k for k in raw if k not in env)
    wrong = [k for k in lost if W.keep_env(k)]
    check("session environment (%s): only listed variables are left out" % source, not wrong,
          "%d variables, left out: %s" % (len(raw), ", ".join(lost) or "none"))

# 3 a real unit built by the same code as --restart gets them
app = {"path": "/w10sh-envtest", "restart": {"exec": ["/usr/bin/env"], "drop_env": ["SNIP_"]}}
session = {k: v for k, v in {**KEEP, **DROP}.items() if W.keep_env(k)}
unit, cmd = W.unit_command(app, session, int(time.time()))
cmd = cmd[:cmd.index("--quiet")] + ["--quiet", "--wait", "--pipe"] + cmd[cmd.index("--quiet") + 1:]
try:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    got = dict(l.split("=", 1) for l in r.stdout.splitlines() if "=" in l)
    check("test unit %s ran" % unit, r.returncode == 0 and got, r.stderr.strip()[:100])
    missing = [k for k, v in KEEP.items() if got.get(k) != v]
    check("the restarted unit keeps __GL_* / __NV_* and the other session variables", not missing,
          "missing or changed: %s" % ", ".join(missing) if missing else "%d of %d arrived" % (len(KEEP), len(KEEP)))
    # INVOCATION_ID and friends are set by systemd for the NEW unit: they must not carry our values
    carried = [k for k, v in DROP.items() if got.get(k) == v]
    check("no dropped variable is carried into the unit", not carried, ", ".join(carried))
    check("no agent-session variable (CLAUDE* / ANTIGRAVITY_* / AGY_*) in the unit",
          not [k for k in got if W.is_agent_env_key(k)])
except (OSError, subprocess.TimeoutExpired) as e:
    check("test unit ran", False, str(e))

# 4 restart verification flags leaked agent-session variables (CLAUDECODE, ANTIGRAVITY_AGENT, AGY_ACCOUNT)
# and fails closed when /proc/<pid>/environ is unreadable
check("proc_agent_leaks flags CLAUDECODE=1, ANTIGRAVITY_AGENT=1, AGY_ACCOUNT=x identically and None when unreadable",
      W.proc_agent_leaks(1, env_of=lambda _p: {"CLAUDECODE": "1"}) == ["CLAUDECODE"]
      and W.proc_agent_leaks(2, env_of=lambda _p: {"ANTIGRAVITY_AGENT": "1"}) == ["ANTIGRAVITY_AGENT"]
      and W.proc_agent_leaks(3, env_of=lambda _p: {"AGY_ACCOUNT": "x"}) == ["AGY_ACCOUNT"]
      and W.proc_agent_leaks(4, env_of=lambda _p: {"DISPLAY": ":0"}) == []
      and W.proc_agent_leaks(5, env_of=lambda _p: None) is None)

saved_fns = (W.run, W.scan, W.proc_env, W.is_live, W.own_status, time.sleep, W.fixed_units.restart)
try:
    import contextlib, io
    fake_envs = {}
    fake_app = {"id": "demo", "name": "Demo", "path": "/tmp/demo", "kind": "resident",
                "procs": [{"script": "/tmp/demo/run.py", "role": "main"},
                          {"script": "/tmp/demo/helper.py", "role": "helper"}],
                "restart": {"how": "own", "cmd": ["/bin/true"]}}
    W.run = lambda *a, **k: (0, "", "")
    W.scan = lambda: [
        {"pid": 424242, "files": {"/tmp/demo/run.py"}, "argv": ["/tmp/demo/run.py"], "rss": 0, "started": 1.0},
        {"pid": 424243, "files": {"/tmp/demo/helper.py"}, "argv": ["/tmp/demo/helper.py"], "rss": 0, "started": 1.0},
    ]
    W.proc_env = lambda pid: dict(fake_envs[pid]) if fake_envs.get(pid) is not None else None
    W.is_live = lambda _pid: True
    W.own_status = lambda _app: (None, None, "")
    time.sleep = lambda _s: None
    W.fixed_units.restart = lambda *a, **k: True
    for marker in ({"CLAUDECODE": "1"}, {"ANTIGRAVITY_AGENT": "1"}, {"AGY_ACCOUNT": "x"}):
        fake_envs.clear()
        fake_envs[424242] = {"DISPLAY": ":0", **marker}
        fake_envs[424243] = {"DISPLAY": ":0"}
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            ok = W.restart_one(fake_app, {}, False)
        k = next(iter(marker))
        check("restart_one fails verification when restarted process leaks %s" % k,
              ok is False and ("leaked agent-session variable(s): %s" % k) in buf.getvalue(), buf.getvalue())
    # non-main role leaking is also caught by both restart_one and restart_units
    fake_envs.clear()
    fake_envs[424242] = {"DISPLAY": ":0"}
    fake_envs[424243] = {"DISPLAY": ":0", "ANTIGRAVITY_AGENT": "1"}
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        ok_helper = W.restart_one(fake_app, {}, False)
    check("restart_one catches leaked agent var on non-main role (helper)",
          ok_helper is False and "helper" in buf.getvalue() and "ANTIGRAVITY_AGENT" in buf.getvalue(), buf.getvalue())
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        ok_units = W.restart_units(fake_app, [{"name": "nfua-demo", "description": "Demo", "main": True}], {}, False)
    check("restart_units catches leaked agent var on non-main role (helper)",
          ok_units is False and "helper" in buf.getvalue() and "ANTIGRAVITY_AGENT" in buf.getvalue(), buf.getvalue())
    # unreadable /proc/<pid>/environ fails closed on restart_one and restart_units
    fake_envs.clear()
    fake_envs[424242] = None
    fake_envs[424243] = {"DISPLAY": ":0"}
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        ok_unreadable = W.restart_one(fake_app, {}, False)
    check("restart_one fails closed when /proc/<pid>/environ is unreadable",
          ok_unreadable is False and "unreadable" in buf.getvalue(), buf.getvalue())
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        ok_units_unreadable = W.restart_units(fake_app, [{"name": "nfua-demo", "description": "Demo", "main": True}], {}, False)
    check("restart_units fails closed when /proc/<pid>/environ is unreadable",
          ok_units_unreadable is False and "unreadable" in buf.getvalue(), buf.getvalue())
    fake_envs.clear()
    fake_envs[424242] = {"DISPLAY": ":0"}
    fake_envs[424243] = {"DISPLAY": ":0"}
    with contextlib.redirect_stdout(io.StringIO()):
        ok = W.restart_one(fake_app, {}, False)
        ok_u = W.restart_units(fake_app, [{"name": "nfua-demo", "description": "Demo", "main": True}], {}, False)
    check("restart_one and restart_units succeed when all roles are readable and clean", ok is True and ok_u is True)
finally:
    W.run, W.scan, W.proc_env, W.is_live, W.own_status, time.sleep, W.fixed_units.restart = saved_fns

print("\n%d checks passed, %d failed" % (n_pass, n_fail))
sys.exit(1 if n_fail else 0)
