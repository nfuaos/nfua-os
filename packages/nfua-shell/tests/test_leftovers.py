#!/usr/bin/env python3
"""Processes tests leave behind: left_behind() (per suite in --test) and test_leftovers() (doctor).
Stand-ins only: shell scripts named ssh-agent / helper-x, killed by pid at the end."""
import os, shutil, signal, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nfua_shell as S
S.KEEP_DISPLAYS = {":99"}      # as a config.toml keep_displays would set it

fails = total = 0


def check(name, ok, detail=""):
    global fails, total
    total += 1
    fails += not ok
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "  (%s)" % detail if detail and not ok else ""))


# 1 left_behind() on tables
T0 = 1000.0
before = {1: {"name": "systemd", "ppid": 0, "started": 1}, 50: {"name": "systemd", "ppid": 1, "started": 2},
          60: {"name": "chrome", "ppid": 50, "started": 5}, 70: {"name": "ssh-agent", "ppid": 1, "started": 3}}
after = dict(before)
after.update({
    101: {"name": "ssh-agent", "ppid": 1, "started": 1010},      # orphan of the suite: known
    102: {"name": "ssh-agent", "ppid": 1, "started": 1011},
    103: {"name": "dbus-daemon", "ppid": 50, "started": 1012},   # reparented to the user manager: known
    104: {"name": "helper", "ppid": 1, "started": 1013},         # unknown name, detached: listed only
    105: {"name": "chrome", "ppid": 60, "started": 1014},        # the browser's own child: not the suite's
    106: {"name": "Xvfb", "ppid": 104, "started": 1015},         # child of a new process: its parent is listed
    107: {"name": "xfwm4", "ppid": 1, "started": 900},           # older than the suite: not ours
})
g = {n: (v, k) for n, v, k in S.left_behind(before, after, T0)}
check("orphaned ssh-agents of the suite are listed, as known", g.get("ssh-agent") == ([101, 102], True), g)
check("the real agent from before the suite is not listed", 70 not in (g.get("ssh-agent") or ([],))[0], g)
check("a dbus-daemon reparented to the user manager is listed", g.get("dbus-daemon") == ([103], True), g)
check("an unknown detached name is listed only", g.get("helper") == ([104], False), g)
check("a browser's child (old parent, not a reaper) is not listed", "chrome" not in g, g)
check("a child of a new process is not listed on its own", "Xvfb" not in g, g)
check("a process older than the suite is not listed", "xfwm4" not in g, g)
check("nothing new = nothing listed", S.left_behind(before, before, T0) == [])

# 2 test_leftovers() on tables
NOW = 10000.0
old, young = 100.0, NOW - 60
procs = {1: {"name": "systemd", "ppid": 0, "started": 1}, 50: {"name": "systemd", "ppid": 1, "started": 2},
         200: {"name": "ssh-agent", "ppid": 1, "started": old},    # the real session's
         201: {"name": "ssh-agent", "ppid": 1, "started": old},    # orphan
         202: {"name": "ssh-agent", "ppid": 1, "started": young},  # young: a test may still use it
         203: {"name": "ssh-agent", "ppid": 300, "started": old},  # has a live parent
         300: {"name": "bash", "ppid": 1, "started": old},
         210: {"name": "Xvfb", "ppid": 1, "started": old},         # a kept display (config.toml)
         211: {"name": "Xvfb", "ppid": 1, "started": old},
         220: {"name": "dbus-daemon", "ppid": 50, "started": old},
         221: {"name": "dbus-daemon", "ppid": 50, "started": old},
         222: {"name": "xfconfd", "ppid": 1, "started": old},
         230: {"name": "lightdm", "ppid": 1, "started": old},       # greeter suite leftover
         231: {"name": "lightdm", "ppid": 1, "started": old}}       # (no --test-mode: never ours)
envs = {220: {"DISPLAY": ":0", "XDG_RUNTIME_DIR": "/run/user/%d" % os.getuid()},
        221: {"DISPLAY": ":7", "XDG_RUNTIME_DIR": "/tmp/w10-test/run"},
        222: {"DISPLAY": ":12"}}
argv = {210: ["Xvfb", ":99", "-screen", "0"], 211: ["Xvfb", "-displayfd", "4"],
        230: ["lightdm", "--test-mode", "--config", "/tmp/x/lightdm.conf"], 231: ["lightdm"]}
got = S.test_leftovers(procs, NOW, envs.get, argv.get, {200})
ids = sorted(int(x.split()[1]) for x in got)
check("doctor lists the orphaned agent, the test Xvfb, the test bus, xfconfd and lightdm --test-mode",
      ids == [201, 211, 221, 222, 230], got)
check("doctor leaves out the real agent, a young one and one with a live parent",
      not {200, 202, 203} & set(ids), got)
check("doctor leaves out Xvfb :99 and the real session bus", not {210, 220} & set(ids), got)

# 2b the REAL session: its own services are never leftovers; activations a suite caused on its bus are
real = "/run/user/%d" % os.getuid()
renv = {301: {"XDG_RUNTIME_DIR": real, "DBUS_SESSION_BUS_ADDRESS": "unix:path=%s/bus" % real, "DISPLAY": ":0.0"},
        302: {"XDG_RUNTIME_DIR": "/tmp/w10-x/run", "DISPLAY": ":5"}}
check("the real session's xfconfd is a real-session service", S.real_session_service(301, renv.get))
check("a test bus's xfconfd is not", not S.real_session_service(302, renv.get))
b4 = {1: {"name": "systemd", "ppid": 0, "started": 1}, 50: {"name": "systemd", "ppid": 1, "started": 2}}
af = dict(b4)
af.update({301: {"name": "xfconfd", "ppid": 50, "started": 1010}, 302: {"name": "xfconfd", "ppid": 50, "started": 1011}})

class Clock:                                   # no real waiting in table tests
    t = 1000.0
    def time(self): return self.t
    def sleep(self, n): self.t += n
g = S.settle_left_behind(b4, 1000.0, 1000.0, procs_now=lambda: af, env_of=renv.get, clock=Clock())
check("settle: the real xfconfd re-activated meanwhile is not left behind; the test one is",
      g == [("xfconfd", [302], True)], g)
line = ("[session uid=1000 pid=1366 pidfd=5] Activating via systemd: service name='org.xfce.Xfconf' "
        "unit='xfconfd.service' requested by ':1.5135' (uid=1000 pid=%d comm=\"xfconf-query -c xfwm4\" label=\"x\")")
journal = [(1366, line % 4000),                 # a process of the suite (new): counts
           (1366, line % 1477),                 # an app that ran before the suite: not the suite
           (777, line % 4001)]                  # a private test bus's own log: not the real bus
hits = S.real_bus_activations({1477: {}}, 0, 1, {1366}, journal)
check("an activation on the real bus by a process new in the suite is reported",
      hits == [("xfconf-query", 4000, "org.xfce.Xfconf")], hits)
check("a private bus's activations are not", all(h[1] != 4001 for h in hits), hits)
acts = S.real_bus_activations({}, 0, 1, {1366}, [(1366, line % 4000), (1366, line % 4100)])
bad, listed = S.split_activations(acts, tree={4000, 3999})
check("a requester seen in the suite's tree makes the suite not ok", [a[1] for a in bad] == [4000], bad)
check("a requester not seen in its tree (a live app's xfconf-query) is listed only",
      [a[1] for a in listed] == [4100], listed)
check("a parse of the journal's real format finds service, pid and command",
      bool(S.ACTIVATING.search(line % 5)), line % 5)

# 2c X servers on low display numbers (the doctor's LightDM check)
xs = S.user_x_servers(procs=[
    {"pid": 1, "name": "Xvfb", "cmdline": ["Xvfb", "-displayfd", "4"]},
    {"pid": 2, "name": "Xvfb", "cmdline": ["Xvfb", ":99", "-screen", "0"]},
    {"pid": 3, "name": "Xephyr", "cmdline": ["Xephyr", ":105"]},
    {"pid": 4, "name": "bash", "cmdline": ["bash"]}],
    sockets_of=lambda pid: {1: ["@/tmp/.X11-unix/X1"]}.get(pid, []))
check("X servers: display from -displayfd's socket and from :N", sorted((x["pid"], x["display"]) for x in xs) == [(1, 1), (2, 99), (3, 105)], xs)

# 3 a real suite run that leaves a detached stand-in "ssh-agent" behind
work = tempfile.mkdtemp(prefix="w10shell-left-")
started = []
try:
    for n in ("ssh-agent", "helper-x", "Xephyr"):          # a script's process name is its file name
        with open(os.path.join(work, n), "w") as f:
            f.write("#!/bin/sh\nend=$(( $(date +%s) + $1 ))\nwhile [ $(date +%s) -lt $end ]; do sleep 1; done\n")
        os.chmod(os.path.join(work, n), 0o755)
    app = {"id": "standin", "path": work}
    # the stand-ins never see the real session: no bus address, no real HOME or runtime folder
    CLEAN = {"PATH": "/usr/bin:/bin", "HOME": work, "LANG": "C"}
    pidfile = os.path.join(work, "pids")
    cmd = ("setsid -f %s/ssh-agent 120 >/dev/null 2>&1; setsid -f %s/helper-x 120 >/dev/null 2>&1; "
           "sleep 0.3; pgrep -u %d -nx ssh-agent > %s; pgrep -u %d -nx helper-x >> %s; echo '1 passed, 0 failed'"
           % (work, work, os.getuid(), pidfile, os.getuid(), pidfile))
    r = S.run_suite(app, {"name": "leak", "cmd": cmd, "timeout": 30}, work, env=CLEAN)
    started = [int(x) for x in open(pidfile).read().split()]
    names = {n: v for n, v, _k in r["left_behind"]}
    check("a suite that leaves a stand-in ssh-agent is not ok", not r["ok"] and r["failed"] == 0, r)
    check("its left-behind list names the ssh-agent by pid", names.get("ssh-agent") == [started[0]], r["left_behind"])
    check("an unknown detached helper is listed but does not decide", names.get("helper-x") == [started[1]], r["left_behind"])
    for pid in started:                        # by pid, own stand-ins only
        os.kill(pid, signal.SIGTERM)
    started = []
    r2 = S.run_suite(app, {"name": "clean", "cmd": "sleep 0.2; echo '1 passed, 0 failed'", "timeout": 30}, work, env=CLEAN)
    check("a clean suite leaves nothing of its own and stays ok",
          r2["ok"] and not {"ssh-agent", "helper-x", "Xephyr"} & {n for n, _v, _k in r2["left_behind"]}, r2["left_behind"])
    # a stand-in on a private runtime folder that exits by itself 10 s after the suite: not a leftover
    rt = os.path.join(work, "run")
    os.makedirs(rt)
    t = time.time()
    r3 = S.run_suite(app, {"name": "bus", "timeout": 30, "cmd":
        "XDG_RUNTIME_DIR=%s setsid -f %s/Xephyr 10 >/dev/null 2>&1; echo '1 passed, 0 failed'" % (rt, work)}, work, env=CLEAN)
    waited = time.time() - t
    # (other chats' own tests may start processes meanwhile: only the stand-in's name is judged here)
    check("a private-bus stand-in that exits 10 s later is not a leftover",
          "Xephyr" not in {n for n, _v, _k in r3["left_behind"]}, r3["left_behind"])
    check("the suite waited for it (at least 8 s, at most the 30 s grace)", 8 <= waited <= 33, "%.1f s" % waited)
    # the same name on the real runtime folder that stays: counted after 5 s
    t = time.time()
    r4 = S.run_suite(app, {"name": "stay", "timeout": 30, "cmd":
        "setsid -f %s/Xephyr 20 >/dev/null 2>&1; sleep 0.3; pgrep -u %d -nx Xephyr > %s; echo '1 passed, 0 failed'"
        % (work, os.getuid(), pidfile)}, work, env=CLEAN)
    started = [int(x) for x in open(pidfile).read().split()]
    waited = time.time() - t
    check("a stand-in of no private bus still there after 5 s counts", not r4["ok"] and
          {n: v for n, v, _k in r4["left_behind"]}.get("Xephyr") == started, r4["left_behind"])
    check("and is judged without the 30 s wait", waited < 12, "%.1f s" % waited)
    # another chat's test starts a known name meanwhile (not in the suite's tree, no mark): not the suite's
    import subprocess, threading
    other = []
    def outsider():
        q = subprocess.Popen(["setsid", "-f", os.path.join(work, "ssh-agent"), "15"], env=CLEAN,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        q.wait()
    threading.Timer(0.3, outsider).start()
    r5 = S.run_suite(app, {"name": "other", "cmd": "sleep 1.5; echo '1 passed, 0 failed'", "timeout": 30}, work, env=CLEAN)
    other = [int(x) for x in os.popen("pgrep -u %d -f '^/bin/sh %s/ssh-agent 15'" % (os.getuid(), work)).read().split()]
    started += other
    check("a stand-in started meanwhile outside the suite is not the suite's", r5["ok"] and
          "ssh-agent" not in {n for n, _v, _k in r5["left_behind"]}, (r5["left_behind"], other))
    check("(the outsider really ran during the suite)", len(other) == 1, other)
finally:
    for pid in started:                        # by pid, own stand-ins only; then wait until they are gone
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    end = time.time() + 10
    while time.time() < end and any(os.path.exists("/proc/%d" % p) for p in started):
        time.sleep(0.2)
    shutil.rmtree(work, ignore_errors=True)

# ---- the real desktop on another display than :0 (Wave B1 G13): LightDM puts a session it starts from
#      Switch user / Other user on :1 or higher when :0 is taken. Stand-in loginctl answers, stand-in processes.
SESSIONS = {
    ("show-user",): "3 5 7 9 11 13\n",
    ("show-session",): "\n\n".join([
        "Display=:1\nType=x11\nClass=user\nRemote=no\nState=active",          # this user's desktop, now on :1
        "Display=:0\nType=x11\nClass=user\nRemote=no\nState=online",          # an older session of this user
        "Display=:100\nType=x11\nClass=user\nRemote=no\nState=online",        # never: a test display
        "Display=:99\nType=x11\nClass=user\nRemote=no\nState=online",         # never: a kept display
        "Display=localhost:10\nType=x11\nClass=user\nRemote=yes\nState=online",   # never: forwarded / remote
        "Display=\nType=tty\nClass=user\nRemote=no\nState=online"]) + "\n",   # never: no display
}


def fake_loginctl(*a):
    return 0, SESSIONS.get((a[0],), ""), ""


ld = getattr(S, "logind_displays", None)
got = ld(fake_loginctl) if ld else None
check("logind: this user's x11 sessions, the active one first; no :100+, kept, remote or display-less one",
      got == [":1", ":0"], got)
check("logind: no answer -> none", ld and ld(lambda *a: (1, "", "")) == [], None)
saved_rd = getattr(S, "_REAL_DISPLAYS", None)
try:
    S._REAL_DISPLAYS = (":1", ":0")                # what real_displays() keeps from the answer above
    on = getattr(S, "on_real_display", lambda env: env.get("DISPLAY") in (":0", ":0.0", "", None))
    check("on_real_display: :1 and :1.0 are the desktop", on({"DISPLAY": ":1"}) and on({"DISPLAY": ":1.0"}))
    check("on_real_display: :0, none and unix:0 still are", on({"DISPLAY": ":0"}) and on({}) and on({"DISPLAY": "unix:0"}))
    check("on_real_display: :100, :5 and localhost:10 are not", not on({"DISPLAY": ":100"}) and not on({"DISPLAY": ":5"})
          and not on({"DISPLAY": "localhost:10"}))
    # session_env: the desktop on :1 is found; a test session (:100, throwaway HOME) and a CLAUDE* process never
    real_iter, real_env = S.psutil.process_iter, S.proc_env

    class P:
        def __init__(self, pid, name):
            self.info = {"pid": pid, "name": name, "uids": type("U", (), {"real": os.getuid()})()}
    procs = {201: ("xfce4-session", {"DISPLAY": ":100", "HOME": S.HOME, "MARK": "test"}),
             202: ("xfwm4", {"DISPLAY": ":1", "HOME": "/tmp/throwaway", "MARK": "other home"}),
             203: ("xfce4-session", {"DISPLAY": ":1", "HOME": S.HOME, "CLAUDECODE": "1", "MARK": "claude"}),
             206: ("xfce4-session", {"DISPLAY": ":1", "HOME": S.HOME, "ANTIGRAVITY_AGENT": "1", "MARK": "agy1"}),
             207: ("xfce4-session", {"DISPLAY": ":1", "HOME": S.HOME, "AGY_ACCOUNT": "x", "MARK": "agy2"}),
             204: ("xfsettingsd", {"DISPLAY": ":1.0", "HOME": S.HOME, "MARK": "desktop"}),
             205: ("xfce4-session", {"DISPLAY": ":0", "HOME": S.HOME, "MARK": "older"})}
    S.psutil.process_iter = lambda attrs=None: [P(pid, n) for pid, (n, _e) in procs.items()]
    S.proc_env = lambda pid: dict(procs[pid][1]) if pid in procs else None
    try:
        env, src = S.session_env()
        check("session_env: the desktop on :1 (the active session), not :100, another HOME, a CLAUDE*/ANTIGRAVITY_*/AGY_* one or :0",
              (env or {}).get("MARK") == "desktop" and "204" in src, repr((env, src)))
        check("is_live: a copy on :1 with the real HOME is the live app", S.is_live(204) is True, S.is_live(204))
        check("is_live: a copy on :100 is a test copy", S.is_live(201) is False)
        del procs[204]
        env, src = S.session_env()
        check("session_env: with no other :1 process the :0 session is next", (env or {}).get("MARK") == "older", repr((env, src)))
    finally:
        S.psutil.process_iter, S.proc_env = real_iter, real_env
    # resident_env_leaks: CLAUDECODE=1, ANTIGRAVITY_AGENT=1, AGY_ACCOUNT=x and unreadable envs are flagged
    real_env, real_live = S.proc_env, S.is_live
    env_map = {
        401: {"DISPLAY": ":1", "HOME": S.HOME, "CLAUDECODE": "1"},
        402: {"DISPLAY": ":1", "HOME": S.HOME, "ANTIGRAVITY_AGENT": "1"},
        403: {"DISPLAY": ":1", "HOME": S.HOME, "AGY_ACCOUNT": "x"},
        404: {"DISPLAY": ":1", "HOME": S.HOME},
        405: None,
    }
    S.proc_env = lambda pid: env_map.get(pid)
    S.is_live = lambda _pid: True
    try:
        r_apps = [
            {"id": "a1", "kind": "resident", "procs": [{"script": "/tmp/a1.py", "role": "main"}]},
            {"id": "a2", "kind": "resident", "procs": [{"script": "/tmp/a2.py", "role": "main"}]},
            {"id": "a3", "kind": "resident", "procs": [{"script": "/tmp/a3.py", "role": "main"}]},
            {"id": "a4", "kind": "resident", "procs": [{"script": "/tmp/a4.py", "role": "main"}]},
            {"id": "a5", "kind": "resident", "procs": [{"script": "/tmp/a5.py", "role": "main"}]},
        ]
        r_table = [
            {"pid": 401, "files": {os.path.realpath("/tmp/a1.py")}, "argv": ["/tmp/a1.py"], "rss": 0, "started": 1.0},
            {"pid": 402, "files": {os.path.realpath("/tmp/a2.py")}, "argv": ["/tmp/a2.py"], "rss": 0, "started": 1.0},
            {"pid": 403, "files": {os.path.realpath("/tmp/a3.py")}, "argv": ["/tmp/a3.py"], "rss": 0, "started": 1.0},
            {"pid": 404, "files": {os.path.realpath("/tmp/a4.py")}, "argv": ["/tmp/a4.py"], "rss": 0, "started": 1.0},
            {"pid": 405, "files": {os.path.realpath("/tmp/a5.py")}, "argv": ["/tmp/a5.py"], "rss": 0, "started": 1.0},
        ]
        bad, n_proc = S.resident_env_leaks(r_apps, r_table)
        check("resident_env_leaks flags CLAUDECODE=1, ANTIGRAVITY_AGENT=1, AGY_ACCOUNT=x and unreadable env distinctly",
              n_proc == 5 and bad == [
                  "a1 (main, pid 401): CLAUDECODE",
                  "a2 (main, pid 402): ANTIGRAVITY_AGENT",
                  "a3 (main, pid 403): AGY_ACCOUNT",
                  "a5 (main, pid 405): cannot read process environment",
              ], (n_proc, bad))
    finally:
        S.proc_env, S.is_live = real_env, real_live
    # the doctor's leftovers: the real desktop's xfconfd on :1 is not a leftover, one on :5 is
    tbl = {1: {"name": "systemd", "ppid": 0, "started": 0},
           301: {"name": "xfconfd", "ppid": 1, "started": 0}, 302: {"name": "xfconfd", "ppid": 1, "started": 0}}
    envs = {301: {"DISPLAY": ":1", "XDG_RUNTIME_DIR": "/run/user/%d" % os.getuid()},
            302: {"DISPLAY": ":5", "XDG_RUNTIME_DIR": "/run/user/%d" % os.getuid()}}
    left = S.test_leftovers(tbl, 10 ** 6, envs.get, lambda pid: [], set())
    check("leftovers: the desktop's xfconfd on :1 is not listed, a :5 one is",
          left == ["xfconfd 302 (DISPLAY :5)"], left)
    check("real_session_service: a service of the :1 desktop is the real session's",
          S.real_session_service(0, lambda pid: envs[301]) and not S.real_session_service(0, lambda pid: envs[302]))
finally:
    S._REAL_DISPLAYS = saved_rd
rd = getattr(S, "real_displays", None)
if rd:
    S._REAL_DISPLAYS = None
    real = rd()
    check("real_displays() here: :0 is among them, never a test display", ":0" in real
          and all(int(d[1:]) < 100 for d in real), real)

print("%d passed, %d failed" % (total - fails, fails))
sys.exit(1 if fails else 0)
