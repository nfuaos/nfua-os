#!/usr/bin/python3
"""The doctor's file scans: which lines count as a CALL of `xdotool key` / `xdotool type`, and
which test files count as reached by a suite.  Temp files only.  Run: python3 tests/test_scan.py"""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
import nfua_shell as W

T = tempfile.mkdtemp(prefix="w10scan-", dir=os.path.join(os.path.expanduser("~"), ".cache"))
n_fail = n_pass = 0


def check(name, ok, why=""):
    global n_pass, n_fail
    n_pass, n_fail = n_pass + bool(ok), n_fail + (not ok)
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "  (%s)" % why if why else ""), flush=True)


def scan(name, text):
    p = os.path.join(T, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)
    return W.xdotool_key_calls(p)


# the cases live in scan_cases.json: this file is scanned by the doctor too and must not hold
# anything that looks like a key command
with open(os.path.join(os.path.dirname(os.path.realpath(__file__)), "scan_cases.json")) as f:
    CASES = json.load(f)
PY = [(a, b, [tuple(h) for h in c]) for a, b, c in CASES["python"]]
for what, code, want in PY:
    got = scan("p/%d.py" % PY.index((what, code, want)), code)
    check("Python: %s -> %s" % (what, "counted" if want else "not counted"), got == want, str(got))
SH = [(a, b, [tuple(h) for h in c]) for a, b, c in CASES["shell"]]
for what, code, want in SH:
    got = scan("s/%d.sh" % SH.index((what, code, want)), code)
    check("shell: %s -> %s" % (what, "counted" if want else "not counted"), got == want, str(got))

# kill by name (the word itself is only in scan_cases.json, as above)
ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
def kscan(name, text):
    p = os.path.join(T, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)
    return W.kill_by_name_calls(p)


for kind, ext in (("kill_python", "py"), ("kill_shell", "sh")):
    for n, (what, code, want) in enumerate(CASES[kind]):
        got = kscan("k%s/%d.%s" % (ext, n, ext), code)
        check("kill by name, %s: %s -> %s" % ("Python" if ext == "py" else "shell", what,
              "listed exception" if want and want[0][2] else "counted" if want else "not counted"),
              got == [tuple(h) for h in want], str(got))
check("this project's own code kills by pid only", not any(
    W.kill_by_name_calls(os.path.join(ROOT, f)) for f in
    ("nfua_shell.py", "snapshot.py", "tests/shell.sh", "tests/shell_inner.py", "tests/test_scan.py", "tests/test_snapshot.py")))

# the guard in front of the two commands: asked with a stand-in guard folder
gh = os.path.join(T, "guardhome")
os.makedirs(os.path.join(gh, ".local", "bin"))
real_home, real_path = W.HOME, os.environ["PATH"]
W.HOME = gh
os.environ["PATH"] = os.path.join(gh, ".local", "bin") + ":/usr/bin:/bin"
try:
    bad = W.kill_guard()
    check("no guard: both commands are reported", len(bad) == 2 and "missing" in bad[0], str(bad))
    g = os.path.join(gh, ".local", "bin", CASES["guard_names"][0])
    with open(g, "w") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(g, 0o755)
    os.symlink(os.path.basename(g), os.path.join(gh, ".local", "bin", CASES["guard_names"][1]))
    bad = W.kill_guard()
    check("a guard that lets a session-critical name through is reported", len(bad) == 2 and "did not refuse" in bad[0], str(bad))
    with open(g, "w") as f:
        f.write('#!/bin/sh\n[ "$CLAUDECODE" = 1 ] && exit 3\nexit 0\n')
    check("a guard that refuses is accepted", W.kill_guard() == [], str(W.kill_guard()))
    os.environ["PATH"] = "/usr/bin:/bin:" + os.path.join(gh, ".local", "bin")
    bad = W.kill_guard()
    check("a guard that is not first in PATH is reported", len(bad) == 2 and "in PATH" in bad[0], str(bad))
finally:
    W.HOME, os.environ["PATH"] = real_home, real_path

# test files reached by a suite
root = os.path.join(T, "proj")
os.makedirs(os.path.join(root, "tests"))
os.makedirs(os.path.join(root, "tests", "inner"))
with open(os.path.join(root, "tests", "inner", "wrap.sh"), "w") as f:      # same name as the wrapper, one folder down
    f.write("python3 tests/driver_test.py\n")
for name, text in {"all.sh": "for t in tests/test_*.py; do python3 $t; done\nbash tests/wrap.sh\n",
                   "wrap.sh": 'harness -- bash "$HERE/tests/inner/wrap.sh" "$OUT"\n', "test_a.py": "", "test_b.py": "",
                   "driver_test.py": "", "named_test.py": "", "left_test.sh": "", "new_test.py": "",
                   "helper.py": "", "runner.py": "import mod_test\n", "mod_test.py": ""}.items():
    with open(os.path.join(root, "tests", name), "w") as f:
        f.write(text)
app = {"path": root, "test": [{"cmd": "bash tests/all.sh"}, {"cmd": "X=1 python3 tests/named_test.py"},
                              {"cmd": "python3 tests/runner.py"}],
       "not_run": [{"file": "left_test.sh", "why": "old"}]}
n, missing = W.unlisted_tests([app])
check("every script under tests/ is counted, also one folder down", n == 12, str(n))
check("reached: by pattern, by a wrapper and its inner script, by name, by import; listed as not run; "
      "missing: the new test and a helper nothing uses", missing == ["helper.py", "new_test.py"], str(missing))
# scripts that slipped through the old name rule (xfce_session.sh), built names, helpers of helpers
for name, text in {"xfce_session.sh": "bash \"$ROOT/tests/xfce_session_inner.sh\"\n", "xfce_session_inner.sh": "",
                   "parts.sh": 'for t in a b; do python3 "tests/${t}_inner.py"; done\n', "a_inner.py": "import drive\n",
                   "b_inner.py": "", "drive.py": "from fakewin import W\n", "fakewin.py": "", "bench.py": "",
                   "old.sh": ". tests/old_inner.sh\n", "old_inner.sh": "", "tool": "#!/bin/sh\n", "notes.txt": ""}.items():
    with open(os.path.join(root, "tests", name), "w") as f:
        f.write(text)
os.chmod(os.path.join(root, "tests", "tool"), 0o755)
n, missing = W.unlisted_tests([app])
check("a session rehearsal, its inner script, a benchmark and an executable tool no suite runs are all missing; a text file is not a script",
      n == 23 and missing == ["a_inner.py", "b_inner.py", "bench.py", "drive.py", "fakewin.py", "helper.py", "new_test.py",
                              "old.sh", "old_inner.sh", "parts.sh", "tool", "xfce_session.sh", "xfce_session_inner.sh"],
      "%d %s" % (n, missing))
app["test"] += [{"cmd": "bash tests/xfce_session.sh"}, {"cmd": "bash tests/parts.sh"}]
app["not_run"] += [{"file": "old.sh", "why": "old"}, {"file": "bench.py", "why": "a measurement"}]
n, missing = W.unlisted_tests([app])
check("reached now: the rehearsal and its inner script, names built from a variable, a module imported by one of those and "
      "the module that one imports; a not-run script covers its own helper",
      missing == ["helper.py", "new_test.py", "tool"], str(missing))
# the listener for window property changes, on a private X screen (never the real one)
import subprocess
import time
# a display number from :100 up: -displayfd takes the lowest free one (:1), which the real LightDM
# needs for its Switch user greeter (2026-11-16)
def _free_display(start=100):
    for n in range(start, start + 400):
        if not os.path.exists("/tmp/.X%d-lock" % n) and not os.path.exists("/tmp/.X11-unix/X%d" % n):
            return n
    raise SystemExit("no free display from :%d" % start)
xvfb = None
for _try in range(5):
    n = _free_display()
    xvfb = subprocess.Popen(["Xvfb", ":%d" % n, "-screen", "0", "640x480x24", "-nolisten", "tcp"],
                            stderr=subprocess.DEVNULL)
    for _ in range(50):
        if os.path.exists("/tmp/.X11-unix/X%d" % n) or xvfb.poll() is not None:
            break
        time.sleep(0.1)
    if xvfb.poll() is None:
        break                                   # another test took the number at the same moment: next one
try:
    disp = ":%d" % n
    assert disp not in (":", ":0")
    env = {"DISPLAY": disp, "PATH": os.environ["PATH"]}
    win = subprocess.Popen(["xmessage", "-timeout", "20", "x"], env=env, stderr=subprocess.DEVNULL)
    wid = ""
    for _ in range(50):
        wid = subprocess.run(["xdotool", "search", "--class", "xmessage"], env=env, capture_output=True,
                             text=True).stdout.split()[:1]
        if wid:
            break
        time.sleep(0.1)
    wid = wid[0] if wid else ""
    subprocess.run(["xprop", "-root", "-f", "_NET_CLIENT_LIST", "32x", "-set", "_NET_CLIENT_LIST", hex(int(wid or 0))], env=env)
    watch = W.XWatch(display=disp)
    check("the listener connects to the private screen", bool(watch.dpy))
    for i in range(3):
        subprocess.run(["xprop", "-root", "-f", "W10_T", "8s", "-set", "W10_T", "v%d" % i], env=env)
    for i in range(2):
        subprocess.run(["xprop", "-id", wid, "-f", "WM_NAME", "8s", "-set", "WM_NAME", "title %d" % i], env=env)
    got = watch.stop()
    check("it counts 3 changes on the root window and 2 title changes of a listed window", got == (3, 2), str(got))
    quiet = W.XWatch(display=disp)
    time.sleep(0.3)
    check("no change, no count", quiet.stop() == (0, 0))
    win.terminate()
finally:
    xvfb.terminate()
    xvfb.wait()
# an app's own status: "running" comes from the field, not from the exit code
def own(script):
    return W.own_status({"id": "x", "path": T, "status": ["/bin/sh", "-c", script], "status_kind": "json"})
check("not running as JSON with exit 0 is down", own("""echo '{"running": false, "pid": 0, "settings": {}}'""")[0] == "down")
got = own("""echo '{"running": false, "pid": 0, "note": "an instance holds the socket but did not answer"}'""")
check("running false with a note is 'silent' (never down), the note is kept",
      got[0] == "silent" and got[2].startswith("an instance holds"), str(got))
got = own("""echo '{"running": true, "pid": 4242, "settings": {}}'; exit 3""")
check("running true counts even with a bad exit code, pid is read", got[:2] == ("up", [4242]), str(got))
check("the old form (text on stderr, exit 1) is still down", own("echo 'not running' >&2; exit 1")[0] == "down")

# counts of a suite that prints "ok  name" lines and no total
got = W.parse_counts("ok    first thing\nok    second thing (0.15 s)\nall passed\n")
check("'ok  name' lines are counted when there is no summary line", got[:2] == (2, 0), str(got))
got = W.parse_counts("ok    first\nFAIL  second   'x'\n1 failed\n")
check("…and a FAIL line among them", got[1] == 1, str(got))

# a step's own result line plus w10_summary's line counts once (library 0.1.27; startmenu:sandbox showed 138 for 69)
got = W.parse_counts("PASS a\n69 passed, 0 failed\n69 passed, 0 failed\n")
check("an inner result line + the same total from w10_summary counts once", got[:2] == (69, 0), str(got))
got = W.parse_counts("x: 10 passed, 0 failed\ny: 5 passed, 1 failed\n15 passed, 1 failed\n")
check("two steps + their summary: the summary alone", got[:2] == (15, 1), str(got))
got = W.parse_counts("gui (dark): 81 passed, 0 failed\ngui (light): 81 passed, 0 failed\n")
check("two labelled parts with no summary are added", got[:2] == (162, 0), str(got))

# what a failed suite prints under its line
out = W.failing_lines("ok 1\nPASS a\n  FAIL: wheel step is 3 lines (got 2)\nPASS b\n38 passed, 1 failed\n")
check("the failing check is named, the summary line is not", out == ["FAIL: wheel step is 3 lines (got 2)"], str(out))
out = W.failing_lines("\n".join("FAIL check %d: x" % i for i in range(12)))
check("at most %d lines, then how many more" % W.FAIL_SHOWN, len(out) == W.FAIL_SHOWN + 1 and out[-1].startswith("… and 4 more"), str(out))
out = W.failing_lines("start\nTraceback (most recent call last):\n  File x\nAssertionError: boom\n")
check("a traceback and its error line count", out == ["Traceback (most recent call last):", "AssertionError: boom"], str(out))
out = W.failing_lines("a\nb\nc\nd\ne\nexit\n")
check("no such line: the end of the output is shown", out[0].startswith("(no line names") and out[1:] == ["c", "d", "e", "exit"], str(out))
shutil.rmtree(T)
print("\n%d checks passed, %d failed" % (n_pass, n_fail))
sys.exit(1 if n_fail else 0)
