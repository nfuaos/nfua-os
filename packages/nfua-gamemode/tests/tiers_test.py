#!/usr/bin/env python3
"""Freeze / Lower priority / Leave alone on stand-ins only (NFUA_GAMEMODE_TEST_ROOT = this pid):

  - defaults from what the app is (a desktop file's Categories in the test HOME, well-known
    names), the user's choice per app, the old tick lists turned into tiers;
  - Lower priority = the app's threads on the two "low" CPUs (also children made later), put
    back exactly; an app alone in its own unit also gets CPUWeight=idle, put back;
  - Freeze through the unit's cgroup freezer when the app is alone in its unit, SIGSTOP when it
    shares its unit or the freezer fails.
Units come from a fake cgroup map ($NFUA_GAMEMODE_FAKE_CGROUPS); `systemctl` is a stub that
records its calls and stops / continues the mapped stand-ins for freeze / thaw.
"""
import json, os, signal, subprocess, sys, time
HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (finds the shared library)
from nfua_common.testing import require_harness, check
require_harness()

t = check.Checks("tiers")
W = os.environ.get("W") or os.environ["HOME"]
os.environ["NFUA_GAMEMODE_LOGS"] = os.path.join(W, "logs")
os.environ["NFUA_GAMEMODE_TEST_ROOT"] = str(os.getpid())
os.environ["NFUA_GAMEMODE_NO_SYSTEMD"] = "1"
BIN = os.path.join(W, "bin")
os.makedirs(BIN, exist_ok=True)
CG = os.path.join(W, "cgroups.json")
CALLS = os.path.join(W, "systemctl.log")
os.environ["NFUA_GAMEMODE_FAKE_CGROUPS"] = CG
with open(os.path.join(BIN, "pactl"), "w") as f:
    f.write("#!/bin/sh\necho '[]'\n")
with open(os.path.join(BIN, "systemctl"), "w") as f:
    f.write('''#!/usr/bin/python3
import json, os, signal, sys
a = sys.argv[1:]
with open(%r, "a") as f:
    f.write(" ".join(a) + "\\n")
if a[:1] == ["--user"]:
    a = a[1:]
cg = json.load(open(%r))
def pids(unit):
    return [int(p) for p, c in cg.items() if c.rstrip("/").endswith("/" + unit)]
if a and a[0] in ("freeze", "thaw"):
    if "broken" in a[1]:
        sys.exit(1)
    for p in pids(a[1]):
        os.kill(p, signal.SIGSTOP if a[0] == "freeze" else signal.SIGCONT)
elif a and a[0] == "show":
    print("[not set]")
''' % (CALLS, CG))
for n in ("pactl", "systemctl"):
    os.chmod(os.path.join(BIN, n), 0o755)
os.environ["PATH"] = BIN + os.pathsep + os.environ["PATH"]
# a desktop file in the test HOME: "musicapp" is a music player
apps_dir = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(os.environ["HOME"], ".local", "share"), "applications")
os.makedirs(apps_dir, exist_ok=True)
with open(os.path.join(apps_dir, "test-music.desktop"), "w") as f:
    f.write("[Desktop Entry]\nType=Application\nName=Music\nExec=musicapp\nStartupWMClass=musicapp\n"
            "Categories=AudioVideo;Audio;Player;\n")

import core, tiers  # noqa: E402

kids = []


def spawn(argv, **kw):
    p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, **kw)
    kids.append(p)
    return p


def state_of(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            s = f.read()
        return s[s.rindex(")") + 2]
    except OSError:
        return "gone"


def wait_for(cond, secs=15):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return False


def standin(name):
    src = os.path.join(W, name + ".py")
    with open(src, "w") as f:
        f.write("import subprocess, sys\nfrom PyQt6.QtWidgets import QApplication, QLabel\n"
                "a = QApplication([%r]); w = QLabel(%r); w.setWindowTitle(%r); w.show()\n"
                "a.exec()\n" % (name, name, name))
    return spawn([sys.executable, src], env=dict(os.environ, QT_QPA_PLATFORM="xcb"))


def mask(pid):
    try:
        return set(os.sched_getaffinity(pid))
    except OSError:
        return None


U = "/user.slice/user-%d.slice/user@%d.service/app.slice/" % (os.getuid(), os.getuid())
names = ("alone", "shared", "lowly", "musicapp", "broken")
st = {n: standin(n) for n in names}
other = spawn([sys.executable, "-c", "import time; time.sleep(600)"])          # shares "shared"'s unit
with open(CG, "w") as f:
    json.dump({str(st["alone"].pid): U + "app-alone-11.scope", str(st["shared"].pid): U + "app-shared-12.scope",
               str(other.pid): U + "app-shared-12.scope", str(st["lowly"].pid): U + "app-lowly-13.scope",
               str(st["broken"].pid): U + "app-broken-14.scope",
               str(st["musicapp"].pid): "/user.slice/user-1000.slice/session-2.scope"}, f)


def listed(settings):
    return {a["key"]: a for a in core.plan(settings)["apps"]}


ok = wait_for(lambda: set(names) <= set(listed(core.DEFAULTS)), 25)
t.ok(ok, "all stand-ins listed", sorted(listed(core.DEFAULTS)))


def sec_defaults():
    al = listed(core.DEFAULTS)
    t.eq(al["musicapp"]["default_tier"], "leave", "a music player (desktop file Categories) is left alone")
    t.eq(al["musicapp"]["note"], "sound / music", "...and says why")
    t.eq(al["alone"]["default_tier"], "lower", "an ordinary app is lowered by default")
    t.eq(tiers.default_tier(["discord"]), "leave", "voice chat by name")
    t.eq(tiers.default_tier(["obs"]), "leave", "recording by name")
    t.eq(tiers.default_tier(["qbittorrent"]), "leave", "downloads by name")
    t.eq(al["alone"]["unit"], "app-alone-11.scope", "an app alone in its unit owns it")
    t.eq(al["shared"]["unit"], "", "an app sharing its unit with another process has none")
    t.eq(al["musicapp"]["unit"], "", "a process in the session scope has no unit of its own")
    t.eq(core._flatpak_id("app-flatpak-com.obsproject.Studio-2231.scope"), "com.obsproject.Studio",
         "a Flatpak's id from its unit name")
    t.eq(tiers.default_tier(["com.obsproject.Studio"]), "leave", "the Flatpak id is matched as well")
    with open(core.settings_path(), "w") as f:
        json.dump({"ticked": ["alone"], "unticked": ["shared"], "split": True}, f)
    s = core.read_settings()
    t.eq(s["tiers"], {"alone": "freeze", "shared": "leave"}, "old tick lists become tiers")
    core.write_settings(dict(core.DEFAULTS))
t.section(sec_defaults)

SET = dict(core.DEFAULTS, cpu_mode="off", tiers={"alone": "freeze", "shared": "freeze", "broken": "freeze", "lowly": "lower",
                                              "musicapp": "leave"})


def sec_apply():
    if os.path.exists(CALLS):
        os.unlink(CALLS)
    before = {n: mask(p.pid) for n, p in st.items()}
    r = core.on(SET)
    t.ok(r.get("on"), "on()", r)
    time.sleep(0.3)
    calls = open(CALLS).read() if os.path.exists(CALLS) else ""
    t.ok("--user freeze app-alone-11.scope" in calls, "an app alone in its unit: the unit's freezer", calls)
    t.eq(state_of(st["alone"].pid), "T", "...and it is stopped")
    t.ok("freeze app-shared" not in calls, "an app sharing its unit is never frozen through the unit")
    t.eq(state_of(st["shared"].pid), "T", "...it gets SIGSTOP instead")
    t.ok(state_of(other.pid) != "T", "the other process of that unit runs on")
    t.eq(state_of(st["broken"].pid), "T", "the unit freezer failed: SIGSTOP instead")
    t.ok(state_of(st["lowly"].pid) != "T", "a lowered app keeps running")
    t.eq(mask(st["lowly"].pid), core.LOW_CPUS, "a lowered app runs on the low CPUs")
    t.ok("set-property --runtime app-lowly-13.scope CPUWeight=idle" in calls, "...and its own unit gets CPUWeight=idle", calls)
    t.eq(mask(st["musicapp"].pid), before["musicapp"], "Leave alone: untouched (no split)")
    s = core.status()
    t.eq(s["lowered"], ["lowly"], "status lists the lowered app")
    t.eq(s["frozen_units"], ["app-alone-11.scope"], "status lists the frozen unit")
    # a child the lowered app starts later gets the low CPUs on the next tick
    child = spawn([sys.executable, "-c", "import time; time.sleep(600)"])
    st["lowly_child"] = child
    core.tick()
    r = core.off()
    t.ok(r.get("ok"), "off()", r)
    time.sleep(0.2)
    calls = open(CALLS).read()
    t.ok("--user thaw app-alone-11.scope" in calls, "off thaws the unit", calls)
    t.ok("set-property --runtime app-lowly-13.scope CPUWeight=\n" in calls, "off puts the weight back to 'not set'", calls)
    for n in ("alone", "shared", "broken"):
        t.ok(state_of(st[n].pid) != "T", "%s runs again" % n)
    t.eq(mask(st["lowly"].pid), before["lowly"], "the lowered app has its CPUs back")
t.section(sec_apply)


def sec_split_and_low():
    s2 = dict(SET, cpu_mode="auto")
    if not core.cpu_choice(s2).split:
        t.ok(True, "this machine has no automatic split: section skipped")
        return
    before = mask(st["lowly"].pid)
    core.on(s2)
    t.eq(mask(st["lowly"].pid), core.LOW_CPUS, "with the split too, a lowered app is on the low CPUs")
    t.eq(mask(other.pid), core.REST_CPUS, "other processes on the rest half")
    t.ok(core.LOW_CPUS <= core.REST_CPUS or core.NCPU < 4,
         "the low CPUs are part of the background CPUs", sorted(core.LOW_CPUS))
    core.off()
    t.eq(mask(st["lowly"].pid), before, "back after off")
    t.eq(mask(other.pid), core.ALL_CPUS, "the other process back too")
t.section(sec_split_and_low)


def sec_busy_never_lowered():
    with open(os.path.join(BIN, "pactl"), "w") as f:
        f.write("#!/bin/sh\ncase \"$4\" in sink-inputs) echo '[{\"corked\": false, \"properties\": "
                "{\"application.process.id\": \"%d\"}}]';; *) echo '[]';; esac\n" % st["lowly"].pid)
    before = mask(st["lowly"].pid)
    core.on(SET)
    t.eq(mask(st["lowly"].pid), before, "an app playing sound is not lowered either")
    core.off()
    with open(os.path.join(BIN, "pactl"), "w") as f:
        f.write("#!/bin/sh\necho '[]'\n")
t.section(sec_busy_never_lowered)

core.off()
for p in kids:
    try:
        p.send_signal(signal.SIGCONT)
        p.kill()
    except OSError:
        pass
sys.exit(t.finish())
