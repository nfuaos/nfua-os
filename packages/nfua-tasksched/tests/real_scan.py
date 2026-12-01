#!/usr/bin/python3
"""BY HAND ONLY, never from tests/all.sh or the shell tool's apps.toml: one read-only pass of
model.scan() over THIS machine (user and system timers, cron, log-on items), as the window
would read them. It talks to the real user manager (`systemctl --user`, read-only), which a test
run must never do, so it is not part of the suite.

    python3 <repo>/tests/real_scan.py

Every change is refused ($NFUA_TASKSCHED_READONLY); nothing is written."""

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (as run.py: finds the library)
from nfua_common.testing.check import Checks   # noqa: E402

if any(os.environ.get(k) for k in ("NFUA_COMMON_RESTART_TEST", "NFUA_HIDDEN_DISPLAY", "NFUA_NO_BUS", "W")):
    sys.exit("real_scan.py: by hand only, not inside a test harness")

t = Checks("real scan")


def real():
    e = dict(os.environ, NFUA_TASKSCHED_READONLY="1")
    for k in ("NFUA_TASKSCHED_BIN", "NFUA_TASKSCHED_FAKE", "NFUA_TASKSCHED_UNIT_DIR", "NFUA_TASKSCHED_ETC"):
        e.pop(k, None)
    code = ("import json,sys; sys.path[:0] = [%r, %r]; import model; s = model.scan(); "
            "print(json.dumps({'counts': s.counts(), 'errors': s.errors, 'took': s.took, "
            "'tasks': [x.as_json() for x in s.tasks]}))" % (HERE, LIB))
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=e, timeout=60)
    t.eq(p.returncode, 0, "real scan runs", p.stderr[-500:])
    if p.returncode:
        return
    r = json.loads(p.stdout)
    c = r["counts"]
    print("real machine: %s (%.2f s)" % (c, r["took"]))
    t.eq(r["errors"], [], "real scan without errors")
    t.ok(c["System timers"] >= 3, "system timers found", c)
    t.ok(c["At log on"] >= 1, "log-on entries found", c)
    t.ok(r["took"] < 5, "real scan under 5 s", r["took"])
    for x in r["tasks"]:
        if x["kind"] == "timer" and x["status"] != "Disabled" and x["triggers"]:
            t.ok(x["triggers"][0]["text"], "trigger text for %s" % x["name"])
    t.ok(all(x["allowed"] == [] for x in r["tasks"] if x["scope"] == "system" and x["kind"] == "timer"),
         "real system timers are read-only")


t.section(real, "real machine (read-only)")
sys.exit(t.finish())
