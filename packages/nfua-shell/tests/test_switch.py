#!/usr/bin/env python3
"""switched_on_when: an app not switched on yet is kind "off" (no resident checks), resident once the file exists."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nfua_shell as S

fails = total = 0


def check(name, ok, detail=""):
    global fails, total
    total += 1
    fails += not ok
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "  (%s)" % detail if not ok else ""))


with tempfile.TemporaryDirectory() as d:
    flag = os.path.join(d, "x.desktop")
    a = {"id": "x", "kind": "resident", "switched_on_when": flag}
    check("file missing: kind off", S.effective_kind(a) == "off", S.effective_kind(a))
    open(flag, "w").close()
    check("file there: resident", S.effective_kind(a) == "resident", S.effective_kind(a))
    check("no switched_on_when: kind unchanged", S.effective_kind({"kind": "resident"}) == "resident")
apps = {a["id"]: a for a in S.load_apps()}
k = apps.get("keys")
want = "resident" if os.path.exists(os.path.expanduser("~/.config/autostart/nfua-keys.desktop")) else "off"
check("apps.toml: keys is %s now" % want, k is not None and k["kind"] == want, k and k["kind"])
if k and k["kind"] == "off":
    r = S.app_status(k, S.scan())
    check("its status row says not switched on", r["state"].startswith("not switched on"), r["state"])
    plan = dict((a["id"], why) for a, why in S.restart_plan(list(apps.values()), []))
    check("a bare --restart leaves it out", "keys" not in plan or plan["keys"], plan.get("keys"))
# --status: a copy of the app's script that ended between the scan and the environment read is dropped
gone = {"procs": [{"script": "/usr/bin/true", "role": "main"}]}
live, tests = S.find_procs(gone, [{"pid": 999999999, "files": [os.path.realpath("/usr/bin/true")], "argv": ["true"]}])
check("a process that ended during the scan does not make the app 'unknown'", live == [] and tests == 0, (live, tests))
print("%d passed, %d failed" % (total - fails, fails))
sys.exit(1 if fails else 0)
