#!/usr/bin/python3
"""--restart of a KillMode=process unit whose old control group still holds programs it started
(nfua-explorer, 2026-11-27: `udevadm monitor`, `pactl subscribe`, hidden settings helpers kept the unit
loaded, so `systemd-run --unit=nfua-explorer` failed with "Unit nfua-explorer.service was already loaded").
units.restart() must move them, unkilled, into `<unit>-leftovers-<time>.scope` and then start.

Everything runs against a STAND-IN user manager: a private dbus-daemon (own config without any service
folder, so nothing can be activated; own runtime folder) on which tests/ owns org.freedesktop.systemd1 with
GetUnitProcesses + StartTransientUnit, plus stand-in `systemctl` / `systemd-run` scripts over one JSON file.
The real `busctl` talks to it through --address (never --user): the arguments and the JSON answer are
checked for real. The leftovers are real `sleep` processes of this test, ended by pid at the end. The real
session's user manager is never asked anything."""
import inspect
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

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


BUS_CONFIG = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>session</type>
  <listen>unix:path=%s</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow send_destination="*" eavesdrop="true"/>
    <allow eavesdrop="true"/>
    <allow own="*"/>
  </policy>
</busconfig>
"""

# the stand-in user manager on the private bus (state in $FAKE_SD, shared with the scripts below)
FAKE_MANAGER = r'''#!/usr/bin/python3
import json, os, sys
import gi, warnings
warnings.filterwarnings("ignore", category=DeprecationWarning)
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib
DB = os.environ["FAKE_SD"]
XML = """<node><interface name="org.freedesktop.systemd1.Manager">
<method name="GetUnitProcesses"><arg type="s" direction="in"/><arg type="a(sus)" direction="out"/></method>
<method name="StartTransientUnit"><arg type="s" direction="in"/><arg type="s" direction="in"/>
<arg type="a(sv)" direction="in"/><arg type="a(sa(sv))" direction="in"/><arg type="o" direction="out"/></method>
</interface></node>"""

def alive(pid):
    try:
        return open("/proc/%d/stat" % pid).read().split(") ")[-1][0] not in "ZX"
    except OSError:
        return False

def comm(pid):
    try:
        return open("/proc/%d/comm" % pid).read().strip()
    except OSError:
        return "?"

def call(conn, sender, path, iface, method, params, inv):
    st = json.load(open(DB))
    if method == "GetUnitProcesses":
        name = params.unpack()[0]
        u = st["units"].get(name[:-8] if name.endswith(".service") else name)
        if u is None:
            inv.return_dbus_error("org.freedesktop.systemd1.NoSuchUnit", "Unit %s not loaded." % name)
            return
        rows = [("/app.slice/" + name, p, comm(p)) for p in u.get("pids", []) if alive(p)]
        inv.return_value(GLib.Variant("(a(sus))", (rows,)))
        return
    name, mode, props, aux = params.unpack()
    st["calls"].append(["StartTransientUnit", name, mode, {k: v for k, v in props}, aux])
    if st.get("refuse"):
        st["refuse"] -= 1
        json.dump(st, open(DB, "w"))
        inv.return_dbus_error(st.get("refuse_error", "org.freedesktop.DBus.Error.AccessDenied"),
                              st.get("refuse_text", "Access denied"))
        return
    if name in st["scopes"]:
        json.dump(st, open(DB, "w"))
        inv.return_dbus_error("org.freedesktop.systemd1.UnitExists", "Unit %s already exists." % name)
        return
    moved = [int(p) for p in dict(props).get("PIDs", [])]
    for u in st["units"].values():
        u["pids"] = [p for p in u.get("pids", []) if p not in moved]
    st["scopes"][name] = {"pids": moved, "desc": dict(props).get("Description", "")}
    for n in [n for n, u in st["units"].items() if u["active"] != "active" and not [p for p in u.get("pids", []) if alive(p)]]:
        del st["units"][n]              # an emptied inactive unit is dropped (as the manager's GC does)
    json.dump(st, open(DB, "w"))
    inv.return_value(GLib.Variant("(o)", ("/org/freedesktop/systemd1/job/1",)))

conn = Gio.DBusConnection.new_for_address_sync(sys.argv[1], Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
                                               | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
node = Gio.DBusNodeInfo.new_for_xml(XML)
conn.register_object("/org/freedesktop/systemd1", node.interfaces[0], call, None, None)
r = conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                   GLib.Variant("(su)", ("org.freedesktop.systemd1", 4)), None, 0, -1, None)
print("READY %d" % r.unpack()[0], flush=True)
GLib.MainLoop().run()
'''

FAKE_SYSTEMCTL = r'''#!/usr/bin/python3
import json, os, signal, sys
db = os.environ["FAKE_SD"]
st = json.load(open(db))
a = [x for x in sys.argv[1:] if x != "--user"]
st["calls"].append(["systemctl"] + a)
def alive(pid):
    try:
        return open("/proc/%d/stat" % pid).read().split(") ")[-1][0] not in "ZX"
    except OSError:
        return False
out = ""
if a[0] == "list-units":
    for n, u in sorted(st["units"].items()):
        out += "%s.service loaded %s %s %s\n" % (n, u["active"], "running" if u["active"] == "active" else "dead", u["desc"])
elif a[0] == "stop":                          # KillMode=process: only the main process is ended
    u = st["units"].get(a[1][:-8])
    if u:
        u["active"] = "inactive"
        if u.get("main"):
            try:
                os.kill(u["main"], signal.SIGTERM)
                os.waitpid(u["main"], 0)
            except OSError:
                pass
            u["main"] = 0
elif a[0] == "reset-failed":                  # --collect: an inactive unit goes once its group is empty
    u = st["units"].get(a[1][:-8])
    if u and u["active"] != "active" and not [p for p in u.get("pids", []) if alive(p)]:
        del st["units"][a[1][:-8]]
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
json.dump(st, open(db, "w"))
if unit in st["units"]:                       # loaded at all (also inactive with programs left in its group)
    sys.exit("Failed to start transient service unit: Unit %s.service was already loaded or has a fragment file." % unit)
st["units"][unit] = {"active": "active", "desc": desc, "pids": [], "main": 0}
json.dump(st, open(db, "w"))
'''

procs = []


def sleeper(secs):
    p = subprocess.Popen(["sleep", str(secs)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    procs.append(p)
    return p.pid


def alive(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().split(") ")[-1][0] not in "ZX"
    except OSError:
        return False


tmp = tempfile.mkdtemp(prefix="nfua-shell-leftovers-")
run_dir = os.path.join(tmp, "run")
os.mkdir(run_dir, 0o700)
db = os.path.join(tmp, "sd.json")
sock = os.path.join(run_dir, "bus")
conf = os.path.join(tmp, "bus.conf")
open(conf, "w").write(BUS_CONFIG % sock)
for name, text in (("manager.py", FAKE_MANAGER), ("systemctl", FAKE_SYSTEMCTL), ("systemd-run", FAKE_RUN)):
    p = os.path.join(tmp, name)
    open(p, "w").write(text)
    os.chmod(p, 0o755)
# the children see only the private runtime folder and the private bus; no display, no portal
env = {k: v for k, v in os.environ.items() if not k.startswith(("DBUS_", "DISPLAY", "WAYLAND", "XDG_RUNTIME"))}
env.update(XDG_RUNTIME_DIR=run_dir, QT_NO_XDG_DESKTOP_PORTAL="1", FAKE_SD=db)
os.environ.clear()
os.environ.update(env)
daemon = manager = None
try:
    daemon = subprocess.Popen(["dbus-daemon", "--config-file=" + conf, "--nofork", "--print-address=1"],
                              stdout=subprocess.PIPE, text=True, env=env)
    addr = daemon.stdout.readline().strip()
    check("private bus up on the test's own socket", addr.startswith("unix:path=" + sock), addr)
    os.environ["DBUS_SESSION_BUS_ADDRESS"] = addr
    json.dump({"units": {}, "scopes": {}, "calls": []}, open(db, "w"))
    manager = subprocess.Popen([sys.executable, os.path.join(tmp, "manager.py"), addr], stdout=subprocess.PIPE,
                               text=True, env=dict(env, DBUS_SESSION_BUS_ADDRESS=addr))
    ready = manager.stdout.readline().strip()
    check("stand-in user manager owns org.freedesktop.systemd1 on the private bus", ready == "READY 1", ready)

    SC, SR, BUS = (os.path.join(tmp, "systemctl"),), (os.path.join(tmp, "systemd-run"),), ("busctl", "--address=" + addr)
    check("busctl goes to the private bus only (never --user)", "--user" not in BUS and sock in BUS[1], BUS)

    def setup(**units_now):
        json.dump({"units": units_now, "scopes": {}, "calls": []}, open(db, "w"))

    def st():
        return json.load(open(db))
    ex = next(u for u in units.load() if u["name"] == "nfua-explorer")
    argv_of = lambda words: list(words)

    takes = inspect.signature(units.restart).parameters

    def restart(**kw):
        said = []
        kw = {k: v for k, v in dict(kw, busctl=BUS).items() if k in takes}
        ok = units.restart(ex, {"DISPLAY": ":0"}, argv_of, say=said.append, systemctl=SC, systemd_run=SR,
                           timeout=3, **kw)
        return ok, said

    # ---- the case of 2026-11-27: main + two programs it started, KillMode=process
    main, l1, l2 = sleeper(301), sleeper(302), sleeper(303)
    setup(**{"nfua-explorer": {"active": "active", "desc": "File Explorer (background)", "main": main, "pids": [main, l1, l2]}})
    new = hasattr(units, "unit_processes")     # an older units.py (before 2026-11-27) runs the rest of the checks
    rows = units.unit_processes("nfua-explorer", BUS) if new else []
    check("GetUnitProcesses read through the real busctl (--json=short)", sorted(p for p, _c in rows) == sorted([main, l1, l2])
          and all(c == "sleep" for _p, c in rows), rows)
    check("a unit the manager does not know has no programs", new and units.unit_processes("nfua-nothing", BUS) == [])

    ok, said = restart(dry=True)
    check("dry run: says the leftovers would move, asks nothing", ok and any("leftovers-<time>.scope" in l for l in said)
          and not [c for c in st()["calls"] if c[0] == "StartTransientUnit"], (said, st()["calls"]))

    ok, said = restart(app_name="Explorer")
    now = st()
    tu = [c for c in now["calls"] if c[0] == "StartTransientUnit"]
    check("restart succeeds although the old group still held two programs", ok, said)
    check("one StartTransientUnit call", len(tu) == 1, tu)
    if tu:
        _w, name, mode, props, aux = tu[0]
        check("scope name <unit>-leftovers-<date>-<time>.scope", re.match(r"^nfua-explorer-leftovers-\d{8}-\d{6}\.scope$", name), name)
        check("mode fail, no aux units", mode == "fail" and aux == [], (mode, aux))
        check("PIDs = exactly the two leftovers (the main process had ended)", sorted(props.get("PIDs", [])) == sorted([l1, l2]), props)
        check("Description names the app", props.get("Description") == "Programs started from the old Explorer (kept running)", props)
        check("the scope is collected once its programs end", props.get("CollectMode") == "inactive-or-failed", props)
    check("both leftovers still run (moved, not killed)", alive(l1) and alive(l2))
    check("the old main process was stopped", not alive(main))
    check("the new unit is active under the fixed name", now["units"].get("nfua-explorer", {}).get("active") == "active", now["units"])
    check("the leftovers are in the scope now", any(sorted(s["pids"]) == sorted([l1, l2]) for s in now["scopes"].values()), now["scopes"])
    moved = [l for l in said if l.strip().startswith("moved ")]
    check("the report says what was moved (count, scope, pid + name)", len(moved) == 1 and "2 programs" in moved[0]
          and "%d sleep" % l1 in moved[0] and "%d sleep" % l2 in moved[0] and ".scope" in moved[0], said)
    order = [c[0] if c[0] != "systemctl" else c[1] for c in now["calls"]]
    check("order: stop, StartTransientUnit, then systemd-run", {"stop", "StartTransientUnit", "systemd-run"} <= set(order)
          and order.index("stop") < order.index("StartTransientUnit") < order.index("systemd-run"), order)

    # ---- nothing left behind: no scope at all
    m2 = sleeper(304)
    setup(**{"nfua-explorer": {"active": "active", "desc": "File Explorer (background)", "main": m2, "pids": [m2]}})
    ok, said = restart(app_name="Explorer")
    check("no leftovers: restart ok, no StartTransientUnit", ok and not [c for c in st()["calls"] if c[0] == "StartTransientUnit"],
          (said, st()["calls"]))

    # ---- not loaded at all: GetUnitProcesses is not even needed
    setup()
    ok, said = restart(app_name="Explorer")
    check("unit not loaded: plain start", ok and not [c for c in st()["calls"] if c[0] == "StartTransientUnit"], said)

    # ---- the manager refuses the scope: clear failure, nothing started, nothing killed
    m3, l3 = sleeper(305), sleeper(306)
    setup(**{"nfua-explorer": {"active": "active", "desc": "File Explorer (background)", "main": m3, "pids": [m3, l3]}})
    s0 = st(); s0["refuse"] = 1; json.dump(s0, open(db, "w"))
    ok, said = restart(app_name="Explorer")
    now = st()
    check("scope refused: restart fails", not ok, said)
    check("... with a clear message (what is held, nothing killed)", any("could not be moved" in l and "%d sleep" % l3 in l
                                                                         and "nothing was killed" in l for l in said), said)
    check("... systemd-run is not tried", not [c for c in now["calls"] if c[0] == "systemd-run"], now["calls"])
    check("... the leftover still runs", alive(l3))

    # ---- a scope name of this second already taken: the next free name
    m4, l4 = sleeper(307), sleeper(308)
    setup(**{"nfua-explorer": {"active": "active", "desc": "File Explorer (background)", "main": m4, "pids": [m4, l4]}})
    s0 = st(); s0.update(refuse=1, refuse_error="org.freedesktop.systemd1.UnitExists", refuse_text="Unit x.scope already exists.")
    json.dump(s0, open(db, "w"))
    ok, said = restart(app_name="Explorer")
    tu = [c[1] for c in st()["calls"] if c[0] == "StartTransientUnit"]
    check("name taken: tried again as <name>-1.scope and started", ok and len(tu) == 2 and tu[1].endswith("-1.scope"), (tu, said))
    check("... leftover still runs", alive(l4))

    # ---- no answer from a manager bus: the start's own error is shown, no crash
    m5, l5 = sleeper(309), sleeper(310)
    setup(**{"nfua-explorer": {"active": "active", "desc": "File Explorer (background)", "main": m5, "pids": [m5, l5]}})
    said = []
    ok = units.restart(ex, {}, argv_of, say=said.append, systemctl=SC, systemd_run=SR, timeout=1,
                       **({"busctl": ("busctl", "--address=unix:path=" + os.path.join(tmp, "no-such-bus"))}
                          if "busctl" in takes else {}))
    check("no manager bus: a clean FAILED line with systemd-run's reason", not ok and any("already loaded" in l for l in said), said)
    check("... leftover still runs", alive(l5))

    # ---- the description of a unit without an app falls back to the unit's own words
    m6, l6 = sleeper(311), sleeper(312)
    setup(**{"nfua-explorer": {"active": "active", "desc": "File Explorer (background)", "main": m6, "pids": [m6, l6]}})
    ok, said = restart()
    tu = [c for c in st()["calls"] if c[0] == "StartTransientUnit"]
    check("no app name: the description uses the unit's description", ok and bool(tu) and tu[0][3].get("Description")
          == "Programs started from the old File Explorer (background) (kept running)", tu)
finally:
    for p in procs:
        try:
            p.send_signal(signal.SIGTERM)
            p.wait(5)
        except (OSError, subprocess.TimeoutExpired):
            pass
    for p in (manager, daemon):
        if p is not None:
            p.terminate()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
    if os.path.basename(tmp).startswith("nfua-shell-leftovers-"):
        shutil.rmtree(tmp, ignore_errors=True)

print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
