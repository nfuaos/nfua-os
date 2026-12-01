#!/usr/bin/python3
"""Fixed unit names (units.toml) and the one restart helper (units.py), against a STAND-IN user manager:
fake `systemctl` / `systemd-run` scripts over a JSON file in a temp folder. The real session's units
are never listed, stopped or started here."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import units  # noqa: E402

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok    " + name)
    else:
        failed += 1
        print("FAIL  %s  %s" % (name, detail))


FAKE_SYSTEMCTL = r'''#!/usr/bin/python3
import json, os, sys
db = os.environ["FAKE_SD"]
st = json.load(open(db))
a = [x for x in sys.argv[1:] if x != "--user"]
st["calls"].append(["systemctl"] + a)
out = ""
if a[0] == "list-units":
    for n, u in sorted(st["units"].items()):
        out += "%s.service loaded %s %s %s\n" % (n, u["active"], "running" if u["active"] == "active" else "dead", u["desc"])
elif a[0] == "stop":
    st["units"].get(a[1][:-8], {})["active"] = "inactive"
elif a[0] == "reset-failed":
    st["units"].pop(a[1][:-8], None)          # --collect: an inactive transient unit goes away
elif a[0] == "is-active":
    out = st["units"].get(a[1][:-8], {}).get("active", "inactive") + "\n"
json.dump(st, open(db, "w"))
sys.stdout.write(out)
'''

FAKE_RUN = r'''#!/usr/bin/python3
import json, os, sys
db = os.environ["FAKE_SD"]
st = json.load(open(db))
st["calls"].append(["systemd-run"] + sys.argv[1:])
unit = next(x.split("=", 1)[1] for x in sys.argv if x.startswith("--unit="))
desc = next(x.split("=", 1)[1] for x in sys.argv if x.startswith("--description="))
if unit in st["units"] and st["units"][unit]["active"] == "active":
    sys.exit("Failed to start transient service unit: Unit %s.service was already loaded" % unit)
st["units"][unit] = {"active": "active", "desc": desc}
json.dump(st, open(db, "w"))
'''

# ---- the table itself
table = units.load()
names = [u["name"] for u in table]
check("every name is nfua-<app>, no numbers", all(units.NAME_RX.match(n) for n in names), names)
check("no description has a path, [systemd-run] or an old brand word",
      not [u for u in table if units.BAD_DESC.search(u["description"])])
check("explorer, startmenu, taskmgr are in the table", {"nfua-explorer", "nfua-startmenu", "nfua-taskmgr"} <= set(names))
for bad in ("win10explorer-1795119022", "nfua-edge-grab-034056", "nfua-explorer-2"):
    with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
        f.write('[[unit]]\nname = "%s"\ndescription = "x"\nexec = ["true"]\n' % bad)
    try:
        units.load(f.name)
        ok = False
    except SystemExit:
        ok = True
    os.remove(f.name)
    check("a numbered / old-style name is refused: %s" % bad, ok)
with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
    f.write('[[unit]]\nname = "nfua-x"\ndescription = "[systemd-run] /usr/bin/python3 /home/u/x.py"\nexec = ["true"]\n')
try:
    units.load(f.name)
    check("a raw description is refused", False)
except SystemExit:
    check("a raw description is refused", True)
os.remove(f.name)

ex = next(u for u in table if u["name"] == "nfua-explorer")
sm = next(u for u in table if u["name"] == "nfua-startmenu")
check("old: numbered leftover", units.is_old("win10explorer-1795119022", ex))
check("old: the plain old name", units.is_old("win10explorer", ex) and units.is_old("win7startmenu", sm))
check("not old: the fixed name itself", not units.is_old("nfua-explorer", ex))
check("not old: a named sibling (only numbers count after -*)", not units.is_old("win10explorer-fmproxy", ex)
      and not units.is_old("nfua-startmenu-reload", sm))
check("numbered nfua leftover is old", units.is_old("nfua-startmenu-1795102752", sm))

# ---- the helper against the stand-in manager
with tempfile.TemporaryDirectory(prefix="w10s-units-") as tmp:
    sc, sr, db = os.path.join(tmp, "systemctl"), os.path.join(tmp, "systemd-run"), os.path.join(tmp, "sd.json")
    for p, text in ((sc, FAKE_SYSTEMCTL), (sr, FAKE_RUN)):
        open(p, "w").write(text)
        os.chmod(p, 0o755)
    os.environ["FAKE_SD"] = db

    def setup(units_now):
        json.dump({"units": units_now, "calls": []}, open(db, "w"))

    def st():
        return json.load(open(db))
    setup({"win10explorer-1795088039": {"active": "inactive", "desc": "[systemd-run] /usr/bin/python3 x"},
           "win10explorer-1795119022": {"active": "active", "desc": "[systemd-run] /usr/bin/python3 x"},
           "win10explorer-fmproxy": {"active": "active", "desc": "someone else's"},
           "win7startmenu": {"active": "active", "desc": "Windows 7 start menu"}})
    tbl = units.list_units((sc,))
    check("stand-in list read", set(tbl) == {"win10explorer-1795088039", "win10explorer-1795119022",
                                             "win10explorer-fmproxy", "win7startmenu"}, tbl)
    s = units.state(ex, tbl)
    check("state: not loaded + 2 old names", s["state"] == "not loaded" and [n for n, _a in s["old"]] ==
          ["win10explorer-1795088039", "win10explorer-1795119022"], s)

    said = []
    argv_of = lambda words: [w.replace("nfua-explorer/", "/apps/win10explorer/") for w in words]
    ok = units.restart(ex, {"DISPLAY": ":0", "HOME": "/h"}, argv_of, dry=True, say=said.append,
                       systemctl=(sc,), systemd_run=(sr,))
    check("dry run changes nothing", ok and st()["calls"] == [c for c in st()["calls"] if c[1] == "list-units"], st()["calls"])
    check("dry run says both old names and the start", sum("old name" in l for l in said) == 2
          and any("--unit=nfua-explorer" in l for l in said), said)

    gone_called = []
    ok = units.restart(ex, {"DISPLAY": ":0", "HOME": "/h"}, argv_of, say=said.append, systemctl=(sc,),
                       systemd_run=(sr,), wait_gone=lambda: gone_called.append(1) or True, timeout=3)
    now = st()
    check("restart: active under the fixed name", ok and now["units"].get("nfua-explorer", {}).get("active") == "active", now)
    check("restart: description is the plain one", now["units"]["nfua-explorer"]["desc"] == "File Explorer (background)")
    check("restart: both old explorer units stopped and cleared", not any(n.startswith("win10explorer-1") for n in now["units"]),
          sorted(now["units"]))
    check("restart: the named sibling and other apps untouched", now["units"]["win10explorer-fmproxy"]["active"] == "active"
          and now["units"]["win7startmenu"]["active"] == "active")
    run = next(c for c in now["calls"] if c[0] == "systemd-run")
    check("systemd-run: --collect, KillMode=process, env as -E, exec last",
          "--collect" in run and "KillMode=process" in run and "DISPLAY=:0" in run
          and run[-3:] == ["/usr/bin/python3", "/apps/win10explorer/run.py", "--background"], run)
    check("wait_gone asked between stop and start", gone_called == [1])
    order = [c[1] for c in now["calls"] if c[0] == "systemctl" and c[1] in ("stop", "reset-failed")]
    check("each old name: stop then reset-failed", order == ["stop", "reset-failed", "stop", "reset-failed"], order)

    st0 = st()
    ok = units.restart(ex, {}, argv_of, say=said.append, systemctl=(sc,), systemd_run=(sr,), timeout=3)
    now = st()
    check("a stand-in systemctl never pairs with the real manager bus (no busctl given: none asked)",
          not [l for l in said if "moved " in l or "could not be moved" in l], said)
    stops = [c[2] for c in now["calls"][len(st0["calls"]):] if c[0] == "systemctl" and c[1] == "stop"]
    check("second restart: stops the fixed name, starts it again, one copy", ok and stops == ["nfua-explorer.service"]
          and sum(1 for n in now["units"] if "explorer" in n and n != "win10explorer-fmproxy") == 1, (stops, sorted(now["units"])))

    setup({"win7startmenu": {"active": "active", "desc": "Windows 7 start menu"}})
    ok = units.restart(sm, {}, argv_of, say=said.append, systemctl=(sc,), systemd_run=(sr,),
                       wait_gone=lambda: False, timeout=3)
    check("wait_gone False: nothing started", not ok and "nfua-startmenu" not in st()["units"])

    ok = units.restart(sm, {}, argv_of, say=said.append, systemctl=(sc,), systemd_run=("/bin/false",), timeout=1)
    check("systemd-run failing is a failure", not ok)

# the library's copy of the table (nfua_common/data/units.json, 0.2.16+) says the same
lib_dirs = [os.environ.get("NFUA_COMMON"), os.environ.get("WIN10COMMON")] + \
    [os.path.join(os.path.dirname(HERE), d) for d in ("nfua-common", "win10common")]
lib_json = next((os.path.join(d, "nfua_common", "data", "units.json") for d in lib_dirs if d
                 and os.path.isfile(os.path.join(d, "nfua_common", "data", "units.json"))), None)
if lib_json is None:
    print("SKIP  the library has no units.json (before 0.2.16)")
else:
    lib = {u["name"]: u for u in json.load(open(lib_json))["units"]}
    lib_legacy = {}
    lib_legacy_path = os.path.join(os.path.dirname(lib_json), "legacy-names.txt")
    if os.path.isfile(lib_legacy_path):
        for line in open(lib_legacy_path, encoding="utf-8"):
            words = line.split("#", 1)[0].split()
            if len(words) >= 3 and words[0] == "name" and words[1] in lib:
                olds = lib_legacy.setdefault(words[1], [])
                for old in words[2:]:
                    for g in (old, old + "-*"):
                        if g not in olds:
                            olds.append(g)

    def _lib_old(n):
        base = list(lib[n].get("old") or [])
        for g in lib_legacy.get(n, ()):
            if g not in base:
                base.append(g)
        return base

    mine = {u["name"]: u for u in table}
    check("units.toml and the library's units.json name the same units", set(lib) == set(mine),
          (sorted(set(lib) - set(mine)), sorted(set(mine) - set(lib))))
    diff = ["%s.%s" % (n, k) for n in set(lib) & set(mine) for k in ("app", "description", "exec", "old", "main")
            if (_lib_old(n) if k == "old" else lib[n].get(k, False if k == "main" else "")) != mine[n].get(k)]
    # units.toml leads after an app's rename; the library's copy follows in its next commit (named here,
    # so it shows up until then and the check stays strict for everything else)
    pending = {"nfua-taskmgr.exec", "nfua-settings-display-switcher.exec"}   # 2026-11-21: started by nfua-taskmgr / nfua-settings (library 0.2.27)
    check("every shared row agrees (app, description, exec, old, main)", not (set(diff) - pending), sorted(set(diff) - pending))
    if set(diff) & pending:
        print("NOTE  the library's units.json still has the old command of: %s" % ", ".join(sorted(set(diff) & pending)))
check("keys / scroll are listed but keep their own --restart", all(u.get("restart") == "own" for u in table
                                                                   if u["name"] in ("nfua-keys", "nfua-scroll")))

# ---- _legacy_old_map() with clean units.json + legacy-names.txt, packaged (no legacy-names.txt), and absent
with tempfile.TemporaryDirectory(prefix="w10s-legacy-") as tmp:
    data_dir = os.path.join(tmp, "nfua_common", "data")
    os.makedirs(data_dir)
    json.dump({"units": [
        {"name": "nfua-explorer"},
        {"name": "nfua-startmenu", "old": ["nfua-startmenu-*"]},
    ]}, open(os.path.join(data_dir, "units.json"), "w"))
    legacy_p = os.path.join(data_dir, "legacy-names.txt")
    open(legacy_p, "w").write(
        "# comment\n\n"
        "env NFUA_COMMON WIN10COMMON\n"
        "launcher nfua-explorer win10explorer\n"
        "name nfua-common win10common\n"
        "name nfua-explorer win10explorer # inline comment\n"
        "name nfua-explorer win10explorer\n"
        "name nfua-startmenu win7startmenu\n"
    )
    saved = os.environ.get("NFUA_COMMON")
    os.environ["NFUA_COMMON"] = tmp
    try:
        m = units._legacy_old_map()
        check("_legacy_old_map merges legacy-names.txt name rows with units.json (deduped)",
              m == {
                  "nfua-explorer": ["win10explorer", "win10explorer-*"],
                  "nfua-startmenu": ["nfua-startmenu-*", "win7startmenu", "win7startmenu-*"],
              }, m)
        os.remove(legacy_p)
        m_pkg = units._legacy_old_map()
        check("_legacy_old_map degrades cleanly when legacy-names.txt is absent",
              m_pkg == {"nfua-explorer": [], "nfua-startmenu": ["nfua-startmenu-*"]}, m_pkg)

        # corrupt units.json + legacy-names.txt present: all name rows must survive (including after non-unit rows)
        open(legacy_p, "w").write(
            "name NFUA Windows10-Toss\n"
            "name nfua-explorer win10explorer\n"
            "name nfua-startmenu win7startmenu\n"
        )
        open(os.path.join(data_dir, "units.json"), "w").write("{corrupt")
        m_corrupt = units._legacy_old_map()
        check("_legacy_old_map keeps all name rows when units.json is corrupt",
              m_corrupt == {
                  "NFUA": ["Windows10-Toss", "Windows10-Toss-*"],
                  "nfua-explorer": ["win10explorer", "win10explorer-*"],
                  "nfua-startmenu": ["win7startmenu", "win7startmenu-*"],
              }, m_corrupt)

        # missing units.json (_lib_data("units.json") is None) + legacy-names.txt present
        orig = units._lib_data
        units._lib_data = lambda rel: legacy_p if rel == "legacy-names.txt" else None
        try:
            m_nolib = units._legacy_old_map()
        finally:
            units._lib_data = orig
        check("_legacy_old_map keeps all name rows when units.json is missing",
              m_nolib == {
                  "NFUA": ["Windows10-Toss", "Windows10-Toss-*"],
                  "nfua-explorer": ["win10explorer", "win10explorer-*"],
                  "nfua-startmenu": ["win7startmenu", "win7startmenu-*"],
              }, m_nolib)
    finally:
        if saved is None:
            os.environ.pop("NFUA_COMMON", None)
        else:
            os.environ["NFUA_COMMON"] = saved

orig_lib_data = units._lib_data
units._lib_data = lambda _rel: None
try:
    check("_legacy_old_map returns {} when no library data exists", units._legacy_old_map() == {})
finally:
    units._lib_data = orig_lib_data

# the CLI's read-only table (the real manager is only LISTED; skipped without a user manager)
r = subprocess.run([sys.executable, os.path.join(HERE, "nfua_shell.py"), "--units", "--json"], capture_output=True, text=True)
rows = json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip().startswith("[") else None
check("--units --json lists every unit of the table", rows is not None and [x["name"] for x in rows] == names,
      (r.returncode, r.stderr[-200:]))

print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
