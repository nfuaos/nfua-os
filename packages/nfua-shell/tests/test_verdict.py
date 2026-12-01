#!/usr/bin/env python3
"""A suite is not ok when its command fails, when it crashed part-way (traceback / segfault at the
start of a line) or when it printed no summary line: output_problems() and real stand-in suites."""
import os, shutil, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nfua_shell as S

fails = total = 0


def check(name, ok, detail=""):
    global fails, total
    total += 1
    fails += not ok
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "  (%s)" % (detail,) if not ok else ""))


P = S.output_problems
check("a clean pass: nothing", P("PASS a\\n3 passed, 0 failed\\n".replace("\\\\n", "\\n"), 0) == [], P("PASS a\n3 passed, 0 failed\n", 0))
check("other summary styles count", P("ALL OK\n", 0) == [] and P("12 checks, ALL OK\n", 0) == [] and P("0 failed\n", 0) == []
      and P("176 checks (120 engine), errors 0 -> ALL OK\n", 0) == [])
check("non-zero exit code", any("exit code 2" in x for x in P("1 passed, 0 failed\n", 2)))
check("a traceback at the start of a line", any("crash text" in x for x in P(
    "PASS a\nTraceback (most recent call last):\n  File x\nValueError: y\n1 passed, 0 failed\n", 0)))
check("a quoted traceback inside a check's text does not count", P(
    "PASS a traceback counts  (['Traceback (most recent call last):'])\n1 passed, 0 failed\n", 0) == [])
check("a segmentation fault / core dump", any("crash text" in x for x in P("Segmentation fault (core dumped)\n1 passed, 0 failed\n", 0)))
check("no summary line at all", any("no summary line" in x for x in P("PASS a\nPASS b\n", 0)))

work = tempfile.mkdtemp(prefix="w10shell-verdict-")
try:
    app = {"id": "standin", "path": work}
    env = {"PATH": "/usr/bin:/bin", "HOME": work}
    cases = {
        "exit": ("echo 'PASS a'; echo '1 passed, 0 failed'; exit 3", "exit code 3"),
        "traceback": ("echo 'PASS a'; python3 -c 'raise ValueError(\"part-way\")'; echo '1 passed, 0 failed'", "crash text"),
        "nosummary": ("echo 'PASS a'; echo 'PASS b'", "no summary line"),
    }
    for name, (cmd, want) in cases.items():
        r = S.run_suite(app, {"name": name, "timeout": 60, "cmd": cmd}, work, env=env)
        check("stand-in suite '%s' is not ok: %s" % (name, want), not r["ok"] and any(want in b for b in r["broken"]), r.get("broken"))
    r = S.run_suite(app, {"name": "clean", "timeout": 60, "cmd": "echo 'PASS a'; echo '1 passed, 0 failed'"}, work, env=env)
    check("a clean stand-in suite stays ok", r["ok"] and not r["broken"], r.get("broken"))
finally:
    shutil.rmtree(work, ignore_errors=True)
# the doctor's list of summary count helper calls without the exit status
A = S.summary_count_args
check("nfua_count / w10_count \"$out\" has no status", A('echo "$out"; w10_count "$out"') == [["$out"]] and A('nfua_count "$out"') == [["$out"]])
check("w10_count \"$out\" \"$rc\" has one", A('w10_count "$out" "$rc"') == [["$out", "$rc"]])
check("-f FILE / -f FILE RC", A('w10_count -f "$LOG"') == [["-f", "$LOG"]] and A('w10_count -f "$LOG" $rc') == [["-f", "$LOG", "$rc"]])
check("the function definition and comments are not calls", A("w10_count() {") == [] and A("# w10_count \"$out\"") == [])
d = tempfile.mkdtemp(prefix="w10shell-count-")
try:
    os.makedirs(os.path.join(d, "projx", "tests"))
    open(os.path.join(d, "projx", "tests", "all.sh"), "w").write('w10_count "$out"\nw10_count "$out" "$rc"\nnfua_count -f "$L"\n')
    got = S.summary_count_without_status(d)
    check("per project, the calls without status by file:line", got == {"projx": ["tests/all.sh:1", "tests/all.sh:3"]}, got)
finally:
    shutil.rmtree(d, ignore_errors=True)
print("%d passed, %d failed" % (total - fails, fails))
sys.exit(1 if fails else 0)
