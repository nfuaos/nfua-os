#!/usr/bin/env python3
"""Crashed test processes: suite_crashes() (a suite is not ok), crash_project(), coredumps() parsing,
and one real suite whose stand-in dies by SIGSEGV (name on the deliberate list: the doctor skips it)."""
import json, os, shutil, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nfua_shell as S

fails = total = 0


def check(name, ok, detail=""):
    global fails, total
    total += 1
    fails += not ok
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "  (%s)" % detail if not ok else ""))


C = S.ROOT = "/nonexistent/apps"       # a stand-in apps folder: the checks never depend on where this copy runs
lines = [json.dumps(d) for d in [
    {"COREDUMP_PID": "11", "COREDUMP_SIGNAL_NAME": "SIGSEGV", "COREDUMP_CMDLINE": "python3 tests/visual.py out",
     "COREDUMP_CWD": C + "/win10paint", "COREDUMP_TIMESTAMP": "1794800000000000"},
    {"COREDUMP_PID": "12", "COREDUMP_SIGNAL_NAME": "SIGSEGV", "COREDUMP_CMDLINE": "/usr/bin/python3 /x/w10shell-crash-dummy",
     "COREDUMP_CWD": C + "/win10shell", "COREDUMP_TIMESTAMP": "1794800001000000"},
    {"COREDUMP_PID": "13", "COREDUMP_SIGNAL_NAME": "SIGABRT", "COREDUMP_CMDLINE": "python3 tests/gui_test.py",
     "COREDUMP_CWD": "/elsewhere", "COREDUMP_TIMESTAMP": "1794800002000000"},
    {"COREDUMP_PID": "14", "COREDUMP_SIGNAL_NAME": "SIGSEGV", "COREDUMP_CMDLINE": "python3 tests/theme_test.py light",
     "COREDUMP_CWD": S.CACHE + "/committed-77/projects/win10programs", "COREDUMP_TIMESTAMP": "1794800003000000"},
    {"COREDUMP_PID": "15", "COREDUMP_SIGNAL_NAME": "SIGSEGV", "COREDUMP_CMDLINE": "python3 tests/expected_crash.py",
     "COREDUMP_CWD": C + "/win10paint", "COREDUMP_TIMESTAMP": "1794800004000000"}]]
dumps = S.coredumps(0, reader=lambda: lines)
check("journal entries are read (pid, signal, command line, folder, time)",
      len(dumps) == 5 and dumps[0]["signal"] == "SIGSEGV" and dumps[0]["pid"] == 11 and dumps[0]["time"] == 1794800000, dumps[:1])
got = S.suite_crashes(dumps, tree={13}, cwd=C + "/win10paint", expected=[r"expected_crash"])
pids = sorted(d["pid"] for d in got)
check("a crash in the suite's folder or tree counts", 11 in pids and 13 in pids, pids)
check("a deliberate crash (crash dummy) does not", 12 not in pids, pids)
check("a suite's expected_crashes pattern is left out", 15 not in pids, pids)
check("another project's crash is not this suite's", 14 not in pids, pids)
check("project from the folder: <apps>/<p>", S.crash_project(C + "/win10paint/tests") == "win10paint")
check("project from a commit export", S.crash_project(S.CACHE + "/committed-77/projects/win10programs") == "win10programs")
check("project of a -dev worktree", S.crash_project(C + "/win10devmgr-dev") == "win10devmgr-dev")

# a real suite run, with a STAND-IN core-dump record (no real dump: since 2026-11-16 no test crashes for real,
# the shared journal feeds the user's Event Viewer watcher). The stand-in process does die by SIGSEGV, but
# with core limit 1 (a pipe core_pattern then skips systemd-coredump) and PR_SET_DUMPABLE 0.
import subprocess
def real_dumps(since):
    out = subprocess.run(["journalctl", "--user", "-o", "json", "--no-pager", "MESSAGE_ID=" + S.COREDUMP_ID,
                          "--since", "@%d" % int(since)], capture_output=True, text=True).stdout
    return [l for l in out.splitlines() if "w10shell-crash-" in l]
work = tempfile.mkdtemp(prefix="w10shell-crash-")
t_start = time.time()
try:
    exe = os.path.join(work, "w10shell-crash-standin")
    with open(exe, "w") as f:
        f.write("#!/usr/bin/python3\nimport os, signal, resource, ctypes\n"
                "resource.setrlimit(resource.RLIMIT_CORE, (1, 1))\n"
                "ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)\n"
                "os.kill(os.getpid(), signal.SIGSEGV)\n")
    os.chmod(exe, 0o755)
    app = {"id": "standin", "path": work}
    env = {"PATH": "/usr/bin:/bin", "HOME": work}
    keep_dumps, keep_rule = S.coredumps, S.DELIBERATE_CRASH
    S.coredumps = lambda since, until=None, reader=None: [{"pid": 4242, "signal": "SIGSEGV", "time": time.time(),
                                                          "cmdline": "./w10shell-crash-standin", "cwd": work}]
    S.DELIBERATE_CRASH = __import__("re").compile(r"w10shell-crash-dummy")
    try:
        r = S.run_suite(app, {"name": "crash", "timeout": 60, "cmd":
                              "{ ./w10shell-crash-standin; } 2>/dev/null; echo '3 passed, 0 failed'"}, work, env=env)
    finally:
        S.DELIBERATE_CRASH = keep_rule
    check("a suite with a crash record of its folder is not ok, though its checks passed",
          not r["ok"] and r["failed"] == 0 and r["crashes"], r.get("crashes"))
    check("the crash is named (signal, command line)", r["crashes"] and r["crashes"][0]["signal"] == "SIGSEGV"
          and "w10shell-crash-standin" in r["crashes"][0]["cmdline"], r.get("crashes"))
    r2 = S.run_suite(app, {"name": "crash2", "timeout": 60, "cmd":
                           "{ ./w10shell-crash-standin; } 2>/dev/null; echo '3 passed, 0 failed'"}, work, env=env)
    check("on the deliberate list it does not count", r2["ok"] and not r2["crashes"], r2.get("crashes"))
    S.coredumps = keep_dumps
    time.sleep(2)
    check("the stand-in's real SIGSEGV made no core dump in the journal", real_dumps(t_start) == [], real_dumps(t_start))
finally:
    S.coredumps = keep_dumps
    shutil.rmtree(work, ignore_errors=True)
print("%d passed, %d failed" % (total - fails, fails))
sys.exit(1 if fails else 0)
