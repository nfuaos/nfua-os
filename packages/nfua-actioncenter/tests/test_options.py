"""Outside settings hook: run.py --status / --get / --set, with the daemon stopped and running
(offscreen, no D-Bus, everything private), plus the private-bus start guard.
python3 tests/test_options.py"""
import common
from common import check
import json
import os
import subprocess
import sys
import time

ROOT = common.ROOT
RUN = [sys.executable, os.path.join(ROOT, "run.py")]
ENV = dict(os.environ)
CFG = os.environ["NFUA_AC_CONFIG"]

import options
import tiles
check([c.id for c in tiles.ALL] == options.TILE_IDS and tiles.DEFAULT_ORDER == options.DEFAULT_TILES,
      "options.py tile list matches tiles.py")


def run(*a, env=None, timeout=10):
    return subprocess.run(RUN + list(a), env=env or ENV, capture_output=True, text=True, timeout=timeout)


def status():
    return json.loads(run("--status").stdout)


# ---------------------------------------------------------------- not running
t0 = time.time()
st = status()
check(time.time() - t0 < 1.0 and st["running"] is False and st["toast_ms"] == 0 and st["focus_assist"]["on"] is False,
      "--status without a daemon: fast, defaults", st)
check(not os.path.exists(CFG), "--status writes nothing")
r = run("--set", "toast_ms", "7000")
check(r.returncode == 0 and json.load(open(CFG))["toast_ms"] == 7000, "offline --set writes config.json", r.stderr)
r = run("--set", "low_urgency_toasts=on")
check(r.returncode == 0 and run("--get", "low_urgency_toasts").stdout.strip() == "true", "KEY=VALUE form, --get")
for key, bad in (("toast_ms", "50"), ("toast_ms", "x"), ("tray_icon", "maybe"), ("tiles", "dnd,nope"),
                 ("tiles", "dnd,dnd"), ("focus_assist", "25:00"), ("muted", "{}"), ("nokey", "1")):
    r = run("--set", key, bad)
    check(r.returncode == 1 and r.stderr.strip() and "\n" not in r.stderr.strip(), f"bad value refused: {key}={bad}", r.stderr)
check(run("--get", "nokey").returncode == 1, "--get unknown key fails")
check(json.load(open(CFG))["toast_ms"] == 7000, "bad values leave the file alone")

# ---------------------------------------------------------------- running daemon
d = subprocess.Popen(RUN + ["--daemon"], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
end = time.time() + 15
while time.time() < end and not status()["running"]:
    time.sleep(0.1)
st = status()
check(st["running"] and st["pid"] == d.pid and st["toast_ms"] == 7000 and st["low_urgency_toasts"] is True,
      "--status from the running daemon (picked up the offline changes)", st)
cases = [("toast_ms", "3000", 3000), ("keep_low_urgency", "false", False), ("toasts_over_fullscreen", "true", True),
         ("tray_icon", "false", False), ("tiles", "dnd,mic,taskmgr", ["dnd", "mic", "taskmgr"]),
         ("muted", '[["org.test.a", "A"], "b.c"]', [["org.test.a", "A"], ["b.c", "b.c"]]),
         ("quiet", "org.test.q", [["org.test.q", "org.test.q"]])]
for key, text, want in cases:
    r = run("--set", key, text)
    got = status()[key]
    disk = json.load(open(CFG)).get(key)
    check(r.returncode == 0 and got == want and disk == want, f"--set {key} applied and saved", (r.stderr, got, disk))
r = run("--set", "muted", '["b.c"]')
check(status()["muted"] == [["b.c", "b.c"]], "muted: removing one turns it back on")
r = run("--set", "focus_assist", "+30")
fa = status()["focus_assist"]
check(r.returncode == 0 and fa["on"] and 1700 < fa["until"] - time.time() <= 1800, "focus assist for 30 min", fa)
r = run("--set", "focus_assist", "off")
check(status()["focus_assist"] == {"on": False, "until": 0}, "focus assist off")
r = run("--set", "tiles", "dnd,bogus")
check(r.returncode == 1 and status()["tiles"] == ["dnd", "mic", "taskmgr"], "running: bad value refused, nothing changed")
# new with the library: only changed keys are saved, several keys at once, exit codes
with open(CFG) as f:
    data = json.load(f)
data["outside_key"] = "kept"
data["toast_ms"] = 4000                                   # written by someone else meanwhile
with open(CFG, "w") as f:
    json.dump(data, f)
run("--set", "low_urgency_toasts", "false")               # the daemon saves its own change
disk = json.load(open(CFG))
check(disk.get("outside_key") == "kept" and disk.get("toast_ms") == 4000 and disk.get("low_urgency_toasts") is False,
      "a save writes only the changed key: an outside change survives", disk)
r = run("--set", "toast_ms=2000", "tray_icon=false")
check(r.returncode == 0 and status()["toast_ms"] == 2000 and json.load(open(CFG))["toast_ms"] == 2000,
      "--set K1=V1 K2=V2 applied by the running daemon", r.stderr)
r = run("--set", "toast_ms=2500", "tiles=dnd,nope")
check(r.returncode == 1 and status()["toast_ms"] == 2000, "--set K1=V1 K2=V2: one bad value, nothing changed", r.stderr)
check(run("--get").returncode == 2 and run("--set", "toast_ms").returncode == 2, "usage errors exit 2")
st = status()
check(st.get("toast_ms") == 2000 and isinstance(st.get("settings"), dict) and st["settings"].get("toast_ms") == 2000
      and all(st[k] == v for k, v in st["settings"].items()),
      "--status: flat keys (the Settings app) and the same values in a \"settings\" object (Studio presets)", st)
# look keys (presets)
r = run("--set", "panel_width=480", "tile_columns=5", "tile_height=50", "accent_tiles=false", "toast_corner=Top-Left")
s2 = status()["settings"]
disk = json.load(open(CFG))
check(r.returncode == 0 and s2["panel_width"] == 480 and s2["tile_columns"] == 5 and s2["tile_height"] == 50
      and s2["accent_tiles"] is False and s2["toast_corner"] == "top-left" and disk["panel_width"] == 480,
      "look keys set in one call, saved, shown in settings", (r.stderr, s2))
check(run("--set", "tile_columns=9").returncode == 1 and run("--set", "toast_corner=middle").returncode == 1
      and status()["settings"]["tile_columns"] == 5, "look keys: bad values refused")
run("--set", "panel_width=396", "tile_columns=4", "tile_height=58", "accent_tiles=true", "toast_corner=auto")

# ---------------------------------------------------------------- the installed launcher (client.c)
CLIENT = os.path.join(common.TMP, "client")
subprocess.run(["cc", "-O2", "-Wall", "-o", CLIENT, os.path.join(ROOT, "client.c")], check=True)
CENV = dict(ENV, NFUA_AC_RUN=os.path.join(ROOT, "run.py"))


def client(*a):
    return subprocess.run([CLIENT] + list(a), env=CENV, capture_output=True, text=True, timeout=10)


vis0 = status()["visible"]
for bad in (["--get-focus"], ["--bogus"], ["focus_assist"], ["--toggle", "x"], ["--show", "--bogus"]):
    r = client(*bad)
    check(r.returncode == 2 and "nfua-actioncenter:" in r.stderr and r.stdout == "", f"launcher {bad}: error, exit 2", r)
for bad in (["--bogus"], ["--show", "--bogus"], ["nope"]):
    r = run(*bad)
    check(r.returncode == 2 and r.stderr, f"run.py {bad}: error, exit 2", r)
time.sleep(0.3)
check(status()["visible"] == vis0 is False, "an unknown option never opens the panel")
r = client("--set", "focus_assist", "+15")
fa = json.loads(client("--get", "focus_assist").stdout)
check(r.returncode == 0 and fa["on"] and 800 < fa["until"] - time.time() <= 900, "launcher --set/--get focus_assist", (r, fa))
r = client("--set", "focus_assist", "off")
check(json.loads(client("--get", "focus_assist").stdout) == {"on": False, "until": 0}
      and client("--status").returncode == 0 and client("--help").returncode == 0, "launcher: off, --status, --help")
check(client("--set", "focus_assist", "maybe").returncode == 1, "launcher: bad value exit 1")
# --keys (audit H-30): through the launcher too, without a screen, without the daemon, at once
NOSCREEN = {k: v for k, v in CENV.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
NOBODY = os.path.join(common.TMP, "nobody.sock")
NOSCREEN["NFUA_AC_SERVER"] = NOBODY            # no daemon behind it
for argv in ([CLIENT, "--keys"], [sys.executable, os.path.join(ROOT, "run.py"), "--keys"]):
    t0 = time.time()
    r = subprocess.run(argv, env=NOSCREEN, capture_output=True, text=True, timeout=10)
    check(r.returncode == 0 and time.time() - t0 < 1.0 and "| `toast_ms` |" in r.stdout and "| `focus_assist` |" in r.stdout,
          "%s --keys: the key table, exit 0 in < 1 s, no screen" % os.path.basename(argv[-2]), (r, time.time() - t0))
r = subprocess.run([CLIENT, "--keys", "--json"], env=NOSCREEN, capture_output=True, text=True, timeout=10)
try:
    kj = json.loads(r.stdout)
except ValueError:
    kj = {}
check(r.returncode == 0 and set(kj) == set(options.KEYS) and kj["toast_ms"]["default"] == 0,
      "launcher --keys --json: every key with its default", r)
check(not os.path.exists(NOBODY), "--keys started no daemon")
# no personal path baked in: the run.py path comes from install.sh's -DRUN_PY (or NFUA_AC_RUN)
NOENV = {k: v for k, v in CENV.items() if k != "NFUA_AC_RUN"}
r = subprocess.run([CLIENT, "--help"], env=NOENV, capture_output=True, text=True, timeout=10)
check(r.returncode == 1 and "-DRUN_PY" in r.stderr, "launcher without -DRUN_PY / NFUA_AC_RUN: clear error", r)
CLIENT2 = os.path.join(common.TMP, "client-installed")
subprocess.run(["cc", "-O2", "-Wall", '-DRUN_PY="%s"' % os.path.join(ROOT, "run.py"), "-o", CLIENT2,
                os.path.join(ROOT, "client.c")], check=True)
r = subprocess.run([CLIENT2, "--get", "toast_ms"], env=NOENV, capture_output=True, text=True, timeout=10)
check(r.returncode == 0 and r.stdout.strip().isdigit(), "launcher built like install.sh finds run.py", r)
with open(os.path.join(ROOT, "client.c")) as f:
    check("/home/" not in f.read(), "client.c names no home folder")
run("--quit")
d.wait(10)

# ---------------------------------------------------------------- --restart (recorded, never systemd)
from nfua_common import restart as rs
rs.test_calls(clear=True)
d = subprocess.Popen(RUN + ["--daemon"], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
end = time.time() + 15
while time.time() < end and not status()["running"]:
    time.sleep(0.1)
old_pid = status()["pid"]
r = run("--restart", timeout=40)
d.wait(10)
calls = rs.test_calls()
start = [c for c in calls if c["op"] == "start"]
new = status()
check(r.returncode == 0 and d.returncode == 0 and new["running"] and new["pid"] != old_pid
      and len(start) == 1 and start[0]["unit"] == "nfua-actioncenter" and start[0]["argv"][-1] == "--daemon"
      and start[0]["argv"][-2].endswith("/run.py") and start[0]["restart_on_failure"],
      "--restart: old daemon quit, unit nfua-actioncenter recorded, new daemon answers", (r.stdout, r.stderr, calls))
run("--quit")
end = time.time() + 10
while time.time() < end and status()["running"]:
    time.sleep(0.1)

# ---------------------------------------------------------------- four starts at once: one daemon
ps = [subprocess.Popen(RUN + ["--daemon"], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for _ in range(4)]
time.sleep(4)
alive = [p for p in ps if p.poll() is None]
check(len(alive) == 1 and status()["pid"] == alive[0].pid, "four starts at once leave one daemon", [p.poll() for p in ps])
run("--quit")
for p in ps:
    p.wait(10)

# ---------------------------------------------------------------- private-bus start guard
fake_home = os.path.join(common.TMP, "home")
os.makedirs(fake_home)
env = {k: v for k, v in ENV.items() if not k.startswith("NFUA_AC_")}
env.update(HOME=fake_home, XDG_RUNTIME_DIR=os.path.join(common.TMP, "rt"), XDG_DATA_HOME=os.path.join(fake_home, "share"),
           XDG_CONFIG_HOME=os.path.join(fake_home, "cfg"), DBUS_STARTER_ADDRESS="unix:path=/tmp/dbus-private,guid=1",
           DBUS_SESSION_BUS_ADDRESS="unix:path=/tmp/dbus-private,guid=1")
os.makedirs(env["XDG_RUNTIME_DIR"], mode=0o700)
r = run("--daemon", env=env)
check(r.returncode == 3 and "refusing" in r.stderr and os.listdir(fake_home) == [],
      "activated on a private bus without private data: refuses, touches nothing", (r.returncode, r.stderr, os.listdir(fake_home)))
sys.exit(common.done("options"))
