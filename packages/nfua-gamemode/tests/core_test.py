#!/usr/bin/env python3
"""Game Mode core on stand-ins only: a windowed 'app' with a busy child, a 'game' (SteamGameId),
a 'steam' process. NFUA_GAMEMODE_TEST_ROOT = this test's pid, so nothing outside its own
children is ever listed, stopped or moved. Runs on the harness's hidden screen with xfwm4."""
import json, os, signal, subprocess, sys, time
HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (finds the shared library)
from nfua_common.testing import require_harness, check
require_harness()

t = check.Checks("core")
W = os.environ.get("W") or os.environ["HOME"]
os.environ["NFUA_GAMEMODE_LOGS"] = os.path.join(W, "logs")

import core

kids = []


def spawn(argv, **kw):
    p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, **kw)
    kids.append(p)
    return p


def state_of(pid):
    with open("/proc/%d/stat" % pid) as f:
        s = f.read()
    return s[s.rindex(")") + 2]


def mask(pid):
    return set(os.sched_getaffinity(pid))


# --- gate first: without a test root inside the harness nothing may act
os.environ.pop("NFUA_GAMEMODE_TEST_ROOT", None)
t.ok(not core.may_act(), "harness without a test root: may not act")
r = core.on()
t.ok(r.get("dry_run") and not r.get("ok"), "on() without a test root is a dry run", r.get("say"))
for marker in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_ACCOUNT"):
    os.environ[marker] = "1"
    t.ok(not core.may_act(), "Agent session (%s): may not act" % marker)
    os.environ.pop(marker)

os.environ["NFUA_GAMEMODE_TEST_ROOT"] = str(os.getpid())
t.ok(core.may_act(), "test root set: may act on its own children")

FREEZE_APP = dict(core.DEFAULTS, tiers={"standinapp": "freeze"})

# --- stand-ins
APP_SRC = r'''
import subprocess, sys
from PyQt6.QtWidgets import QApplication, QLabel
from PyQt6.QtCore import QTimer
child = subprocess.Popen([sys.executable, "-c", "while True: pass"])
a = QApplication(["standinapp"]); w = QLabel("stand-in app"); w.setWindowTitle("Stand-in"); w.show()
a.exec(); child.kill()
'''
app_dir = os.path.join(W, "standin")
os.makedirs(app_dir, exist_ok=True)
with open(os.path.join(app_dir, "standinapp.py"), "w") as f:
    f.write(APP_SRC)
appp = spawn([sys.executable, os.path.join(app_dir, "standinapp.py")], env=dict(os.environ, QT_QPA_PLATFORM="xcb"))
game = spawn([sys.executable, "-c", "while True: pass"], env=dict(os.environ, SteamGameId="999"))
steam_link = os.path.join(W, "steam")      # a script: its comm is "steam"
with open(steam_link, "w") as f:
    f.write("#!/usr/bin/python3\nimport time, sys\ntime.sleep(float(sys.argv[1]))\n")
os.chmod(steam_link, 0o755)
steam = spawn([steam_link, "300"])

deadline = time.time() + 15
plan = None
while time.time() < deadline:
    plan = core.plan(FREEZE_APP)
    if any(appp.pid in a["pids"] and len(a["pids"]) >= 2 for a in plan["apps"]):
        break
    time.sleep(0.3)

def sec_plan():
    al = plan["apps"]
    mine = [a for a in al if appp.pid in a["pids"]]
    t.eq(len(mine), 1, "the windowed stand-in is listed as one app", [a["key"] for a in al])
    a = mine[0]
    pr = core.processes()
    t.ok(len(a["pids"]) >= 2, "its busy child belongs to it",
         (a["pids"], appp.pid, [(x.pid, x.ppid, x.comm, x.game, core.kept(x), x.argv[:3]) for x in pr.values()]))
    t.eq(a["key"], "standinapp", "a python app is named by its script")
    t.eq(a["default_tier"], "lower", "its default is Lower priority")
    t.ok(a["key"] in plan["freeze"], "the user's choice Freeze is used")
    t.ok(game.pid in plan["game_pids"], "the SteamGameId stand-in is the game")
    t.ok(all(game.pid not in x["pids"] for x in al), "the game is never offered for freezing")
    t.ok(all(steam.pid not in x["pids"] for x in al), "steam is never offered for freezing")
    allp = {p for x in al for p in x["pids"]}
    t.ok(all(core._descends(p, os.getpid(), core.processes()) for p in allp),
         "everything listed descends from the test root")
    notes = core.Proc(1, 0, "notesapp", [], "/usr/bin/notesapp", "S", False)
    t.ok(core.kept(core.Proc(2, 0, "steamwebhelper", [], "", "S", False)), "steamwebhelper kept")
    t.ok(not core.kept(notes), "normal app may be offered")
    t.eq(core.tiers.default_tier(["obs"]), "leave", "obs is left alone by default")
    t.eq(core.chosen([{"key": "x", "default_tier": "freeze"}], {"tiers": {"x": "leave"}}), [],
         "the user's Leave alone wins over the default")
t.section(sec_plan)

app_pids = next(a["pids"] for a in plan["apps"] if appp.pid in a["pids"])
busy = [p for p in app_pids if p != appp.pid][0]
before_masks = {p: mask(p) for p in app_pids + [game.pid, steam.pid]}

def sec_on():
    r = core.on(FREEZE_APP)
    t.ok(r.get("ok") and r.get("on"), "on() works with a test root", r)
    time.sleep(0.3)
    t.ok(all(state_of(p) == "T" for p in app_pids), "every process of the app is stopped",
         {p: state_of(p) for p in app_pids})
    t.ok(state_of(game.pid) != "T", "the game runs on")
    t.ok(state_of(steam.pid) != "T", "steam runs on")
    j0 = core.cpu_jiffies([busy]); time.sleep(0.6); j1 = core.cpu_jiffies([busy])
    t.eq(j1 - j0, 0, "a frozen busy loop uses no CPU")
    if core.NCPU >= 4:
        t.eq(mask(game.pid), core.GAME_CPUS, "the game is on the game half")
        t.eq(mask(steam.pid), core.REST_CPUS, "other processes are on the other half")
    st = core.status()
    t.ok(st["on"] and st["frozen"] >= 2 and st["split"] == core.cpu_choice(FREEZE_APP).split, "status says on, frozen, split", st)
    t.ok(core.toggle().get("on") is False, "toggle turns it off")
    t.ok(all(state_of(p) != "T" for p in app_pids), "all running again after off")
    j0 = core.cpu_jiffies([busy]); time.sleep(0.6); j1 = core.cpu_jiffies([busy])
    t.ok(j1 - j0 > 10, "the busy loop runs again", j1 - j0)
    t.ok(all(mask(p) == before_masks[p] for p in before_masks), "every CPU mask is back",
         {p: (sorted(mask(p)), sorted(before_masks[p])) for p in before_masks})
    t.ok(not core.read_state().get("on"), "state file says off")
t.section(sec_on)

def sec_new_proc_after():
    core.on(FREEZE_APP)
    late = spawn([steam_link, "300"])           # made during game mode: inherits the rest half
    time.sleep(0.2)
    core.tick()
    core.off()
    t.eq(mask(late.pid), core.ALL_CPUS, "a process started during Game Mode gets all CPUs back")
    pinned = spawn([steam_link, "300"])
    time.sleep(0.2)
    os.sched_setaffinity(pinned.pid, core.REST_CPUS)      # the user pinned it there before
    time.sleep(1.1)
    core.on(FREEZE_APP)
    core.off()
    t.eq(mask(pinned.pid), core.REST_CPUS, "a process the user pinned before Game Mode keeps its own mask")
    prot = spawn([sys.executable, "-c", "import ctypes, time; ctypes.CDLL(None).prctl(15, b'xfwm4', 0, 0, 0); time.sleep(300)"])
    time.sleep(0.3)
    before = mask(prot.pid)
    core.on(FREEZE_APP)
    during = mask(prot.pid)
    core.off()
    t.ok(core.cpu_choice(FREEZE_APP).split is False or during == before,
         "a protected shell process (comm xfwm4) is never pinned", (sorted(before), sorted(during)))
t.section(sec_new_proc_after)

def sec_game_quit():
    core.on(FREEZE_APP)
    t.ok(core.read_state().get("game_seen"), "the game is seen at on()")
    game.kill(); game.wait()
    st = core.tick()
    t.ok(not st.get("on"), "tick() turns Game Mode off when the game quit")
    t.ok(all(state_of(p) != "T" for p in app_pids), "the app runs again after the game quit")
    t.eq(core.mode_at(time.time() + 1), "normal", "the journal ends on normal")
t.section(sec_game_quit)

def sec_off_from_other_process():
    core.on(FREEZE_APP)
    env = dict(os.environ)
    r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--off"], env=env,
                       capture_output=True, text=True, timeout=30)
    t.eq(r.returncode, 0, "run.py --off from another process", r.stderr[-300:])
    t.ok(all(state_of(p) != "T" for p in app_pids), "it thaws what this process froze")
t.section(sec_off_from_other_process)

def sec_shell_never_frozen():
    from nfua_common import apps as shell_apps, legacy
    top = os.path.realpath(legacy.apps_dir())
    P = core.Proc
    t.ok(core.kept(P(3, 0, "python3", ["/usr/bin/python3", os.path.join(top, "someapp", "run.py")], "/usr/bin/python3", "S", False)),
         "a program run from the apps folder is the shell")
    t.ok(core.kept(P(4, 0, "nfua-keys", [], "", "S", False)), "an nfua-* program is the shell")
    t.ok(core.kept(P(5, 0, "xfwm4", [], "", "S", False)), "the window manager is kept")
    olds = shell_apps.names("nfua-keys", "folder")[1:]
    if olds:
        t.ok(core.kept(P(6, 0, olds[0][:15], [], "", "S", False)), "a shell program under its old name is kept")
        t.ok(core.kept(P(7, 0, "python3", ["/usr/bin/python3", os.path.join(HOME_BIN, olds[0])], "", "S", False)),
             "an old launcher in ~/.local/bin is the shell")
        vp = shell_apps.names("nfua-voice", "folder")
        t.eq(core.voice_scope_prefixes(), [n + "-" for n in vp], "voice scopes: new name, then old ones")
    else:
        t.ok(True, "no transition table any more: old names not checked")
    t.ok(not core.kept(P(8, 0, "python3", ["/usr/bin/python3", "/opt/other/run.py"], "", "S", False)),
         "another python program may be frozen")
    t.ok(not core.kept(P(9, 0, "firefox", ["/usr/lib/firefox/firefox"], "/usr/lib/firefox/firefox", "S", False)),
         "a browser may be frozen")
HOME_BIN = os.path.join(os.path.expanduser("~"), ".local", "bin")
t.section(sec_shell_never_frozen)


def sec_fence():
    import pwd
    real = pwd.getpwuid(os.getuid()).pw_dir
    env = {k: v for k, v in os.environ.items() if not k.startswith("XDG_") or k == "XDG_RUNTIME_DIR"}
    env.update(HOME=real, NFUA_GAMEMODE_LOGS="")
    env.pop("W", None)
    for what in ("modes_path()", "settings_path()", "data_dir()"):
        r = subprocess.run([sys.executable, "-c", "import core; print(core.%s)" % what], cwd=HERE, env=env,
                           capture_output=True, text=True, timeout=60)
        t.ok(r.returncode != 0 and "must not use the real folder" in r.stderr,
             "a test with the real HOME is refused: %s" % what, (r.returncode, r.stdout, r.stderr[-200:]))
t.section(sec_fence)


def sec_new_places():
    t.ok(core.state_path().endswith(os.path.join("nfua", "gamemode", "state.json")), "state in .../nfua/gamemode", core.state_path())
    t.ok(core.settings_path().endswith(os.path.join(".config", "nfua", "gamemode", "settings.json")), "settings in ~/.config/nfua/gamemode")
    t.ok(core.modes_path().endswith(os.path.join("nfua", "gamemode", "modes.log")), "journal in the state folder")
    t.eq(core.APP, "nfua-gamemode", "command / class name")
t.section(sec_new_places)


def sec_old_state_mirror_and_off():
    olds = core.old_state_paths()
    if not olds:
        t.ok(True, "no transition table any more: nothing to mirror")
        return
    core.write_state({"on": False})
    with open(olds[0]) as f:
        t.eq(json.load(f), {"on": False}, "the state is also written to the old runtime folder (Start logo watches it)")
    sl = spawn([steam_link, "300"])          # a stand-in frozen by "an old copy" of the app
    time.sleep(0.2)
    os.kill(sl.pid, signal.SIGSTOP)
    time.sleep(0.1)
    with open(olds[0], "w") as f:
        json.dump({"on": True, "frozen": [sl.pid], "masks": {}}, f)
    t.ok(bool(core.old_states_on()), "a state that is on only in the old folder is seen")
    r = core.toggle()
    t.ok(r.get("on") is False, "toggle turns it off (not on) while an old state is on", r)
    time.sleep(0.1)
    t.ok(state_of(sl.pid) != "T", "off thaws what the old copy froze")
    t.ok(not core.old_states_on(), "the old state says off afterwards")
t.section(sec_old_state_mirror_and_off)


def sec_migration():
    """A first start after the rename copies the old folders (config, data with logs, state,
    runtime); the old copies stay; a second start changes nothing. Own XDG folders under W."""
    from nfua_common import apps as shell_apps
    olds = shell_apps.names(core.APP, "folder")[1:]
    if not olds:
        t.ok(True, "no transition table any more: nothing to migrate")
        return
    old = olds[0]
    base = os.path.join(W, "mig")
    env = dict(os.environ, XDG_CONFIG_HOME=os.path.join(base, "config"), XDG_DATA_HOME=os.path.join(base, "data"),
               XDG_STATE_HOME=os.path.join(base, "state"), XDG_RUNTIME_DIR=os.path.join(base, "run"))
    env.pop("NFUA_GAMEMODE_LOGS", None)
    for k in ("config", "data", "state", "run"):
        os.makedirs(os.path.join(base, k, old), exist_ok=True)
    with open(os.path.join(base, "config", old, "settings.json"), "w") as f:
        json.dump({"split": False, "ticked": ["obs"]}, f)
    os.makedirs(os.path.join(base, "data", old, "logs"), exist_ok=True)
    with open(os.path.join(base, "data", old, "logs", "cs2_2026-11-17_20-00-00.csv"), "w") as f:
        f.write("fps,frametime\n250,4\n")
    with open(os.path.join(base, "state", old, "modes.log"), "w") as f:
        f.write("1.0 on {}\n")
    with open(os.path.join(base, "run", old, "state.json"), "w") as f:
        json.dump({"on": False}, f)
    code = ("import core, json; core.logs_dir(); print(json.dumps({'s': core.read_settings(), "
            "'p': core.settings_path(), 'l': core.logs_dir(), 'm': core.modes_path(), 'r': core.state_path()}))")
    r = subprocess.run([sys.executable, "-c", code], cwd=HERE, env=env, capture_output=True, text=True, timeout=60)
    t.eq(r.returncode, 0, "first start after the rename", r.stderr[-400:])
    d = json.loads(r.stdout or "{}")
    t.eq((d.get("s") or {}).get("cpu_mode"), "off", "settings copied to the new folder (old split off = CPU mode Off)", d)
    t.ok(d.get("p", "").startswith(os.path.join(base, "config", "nfua", "gamemode")), "new settings path", d.get("p"))
    t.ok(os.path.isfile(os.path.join(d.get("l", "/nonexistent"), "cs2_2026-11-17_20-00-00.csv")), "logs copied")
    t.ok(os.path.isfile(d.get("m", "/nonexistent")), "mode journal copied")
    t.ok(os.path.isfile(d.get("r", "/nonexistent")), "runtime state copied")
    t.ok(os.path.isfile(os.path.join(base, "config", old, "settings.json")), "the old settings stay (copy, never move)")
    with open(d["p"], "w") as f:
        json.dump({"cpu_mode": "manual"}, f)
    # MangoHud still writes into the old logs folder (launch option copied before the rename)
    with open(os.path.join(base, "data", old, "logs", "cs2_2026-11-19_20-00-00.csv"), "w") as f:
        f.write("fps,frametime\n250,4\n")
    r = subprocess.run([sys.executable, "-c", code], cwd=HERE, env=env, capture_output=True, text=True, timeout=60)
    d2 = json.loads(r.stdout or "{}")
    t.eq((d2.get("s") or {}).get("cpu_mode"), "manual", "second start: the new settings are kept, not copied over", d2)
    t.ok(os.path.isfile(os.path.join(d2.get("l", "/nonexistent"), "cs2_2026-11-19_20-00-00.csv")),
         "a recording made in the old logs folder shows in the new one")
t.section(sec_migration)


def sec_aud84_and_dedup():
    """AUD-84: planned PIDs persisted & fsynced before SIGSTOP; --off thaws T-state ticked apps
    even when state.json is missing or corrupt. Also tests app deduplication & friendly names."""
    # 1. Verify planned_frozen is already persisted to state.json BEFORE the first SIGSTOP
    seen_before_stop = []
    real_kill = core.os.kill

    def spy_kill(pid, sig):
        if sig == signal.SIGSTOP:
            st = core.read_state()
            seen_before_stop.append((pid, bool(st.get("on")), list(st.get("planned_frozen") or [])))
        return real_kill(pid, sig)

    core.os.kill = spy_kill
    try:
        r = core.on(FREEZE_APP)
        t.ok(r.get("on"), "AUD-84: on() succeeds with spy")
    finally:
        core.os.kill = real_kill
    t.ok(seen_before_stop and all(on and pid in planned for pid, on, planned in seen_before_stop),
         "AUD-84: planned PIDs written to state.json before SIGSTOP", seen_before_stop)
    t.ok(not core.read_state().get("planned_frozen"), "AUD-84: planned_frozen cleared after freeze completes")

    # 2. Missing state.json: --off still thaws T-state processes of ticked apps
    t.ok(all(state_of(p) == "T" for p in app_pids), "AUD-84: stand-in app is stopped")
    for sp in [core.state_path()] + core.old_state_paths():
        if os.path.exists(sp):
            os.unlink(sp)
    core.write_settings(FREEZE_APP)
    r_off = core.off()
    t.ok(r_off.get("thawed", 0) >= len(app_pids), "AUD-84: off() with missing state thaws stopped ticked app", r_off)
    t.ok(all(state_of(p) != "T" for p in app_pids), "AUD-84: all processes resumed after missing state")

    # 3. Corrupt state.json: run.py --off from another process still thaws stopped ticked apps
    core.on(FREEZE_APP)
    t.ok(all(state_of(p) == "T" for p in app_pids), "AUD-84: stand-in app stopped again")
    with open(core.state_path(), "w") as f:
        f.write("{corrupt json")
    r_cli = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--off"],
                           capture_output=True, text=True, timeout=30)
    t.eq(r_cli.returncode, 0, "AUD-84: run.py --off succeeds with corrupt state.json", r_cli.stderr)
    t.ok(all(state_of(p) != "T" for p in app_pids), "AUD-84: all processes resumed after corrupt state")

    # 4. Deduplication: windowed app + background scope of same app merge cleanly
    fake_d = os.path.join(W, "fake-apps-xdg")
    fake_apps = os.path.join(fake_d, "applications")
    os.makedirs(fake_apps, exist_ok=True)
    with open(os.path.join(fake_apps, "com.example.Demo.desktop"), "w") as f:
        f.write("[Desktop Entry]\nName=Demo App\nIcon=demo-icon\nStartupWMClass=DemoApp\nExec=demoapp\n")
    old_xdg_dirs = os.environ.get("XDG_DATA_DIRS")
    os.environ["XDG_DATA_DIRS"] = fake_d
    core.tiers._INDEX.clear()
    try:
        p1 = core.Proc(9001, 1, "demoapp", ["/usr/bin/demoapp"], "/usr/bin/demoapp", "S", False)
        p2 = core.Proc(9002, 1, "demoapp", ["/usr/bin/demoapp", "--type=helper"], "/usr/bin/demoapp", "S", False)
        procs = {9001: p1, 9002: p2}
        wins = {9001: [("DemoApp", "Demo Window")]}
        orig_scope = core.scope_name
        orig_unit = core.tiers.own_unit
        core.scope_name = lambda pid: "demoapp" if pid == 9002 else ""
        core.tiers.own_unit = lambda app_pids, all_pids: ""
        try:
            res = core.apps(procs=procs, wins=wins, busy={})
        finally:
            core.scope_name = orig_scope
            core.tiers.own_unit = orig_unit
        t.eq(len(res), 1, "dedup: background scope merges into windowed app", res)
        if res:
            t.eq(res[0]["name"], "Demo App", "friendly name resolved from .desktop", res[0])
            t.eq(res[0]["icon_name"], "demo-icon", "icon name resolved from .desktop", res[0])
            t.eq(res[0]["pids"], [9001, 9002], "both pids merged into one app entry", res[0])
    finally:
        core.tiers._INDEX.clear()
        if old_xdg_dirs is None:
            os.environ.pop("XDG_DATA_DIRS", None)
        else:
            os.environ["XDG_DATA_DIRS"] = old_xdg_dirs

    # 5. AUD-84 edge cases: stale/recycled PID start time check, busy={} during off,
    #    normalized Chrome/background keys, kept/game ancestor stop, and cgroup unit thaw with missing state
    # 5a. Recycled PID / non-T state never receives SIGCONT in thaw()
    recycled = spawn([sys.executable, "-c", "import time; time.sleep(300)"])
    time.sleep(0.1)
    os.kill(recycled.pid, signal.SIGSTOP)
    time.sleep(0.1)
    bad_st = {"frozen": [recycled.pid], "frozen_times": {str(recycled.pid): "999999999"}}
    t.eq(core.thaw(bad_st), 0, "AUD-84: thaw skips PID whose start time mismatches (recycled PID)")
    t.eq(state_of(recycled.pid), "T", "AUD-84: recycled-PID guard did not send SIGCONT")
    os.kill(recycled.pid, signal.SIGCONT)
    time.sleep(0.1)
    t.eq(core.thaw({"frozen": [recycled.pid]}), 0, "AUD-84: thaw skips process that is not in T state")

    # 5b. Normalized keys + kept/game ancestor boundary + busy={} in thaw_stopped_apps
    norm_keys = core._normalize_freeze_keys(["google-chrome-canary", "demo (background)"])
    t.ok({"google-chrome-canary", "demo (background)", "demo"} <= norm_keys, "normalized background keys", norm_keys)
    chrome_p = core.Proc(9101, 1, "chrome", ["/opt/google/chrome-canary/chrome"], "/opt/google/chrome-canary/chrome", "T", False)
    t.ok(core._proc_matches_key(chrome_p, norm_keys), "Chrome binary matches google-chrome-canary key")
    kept_anc = core.Proc(9102, 1, "xfwm4", ["/usr/bin/demo"], "/usr/bin/demo", "S", False)
    child_of_kept = core.Proc(9103, 9102, "helper", ["/usr/bin/helper"], "/usr/bin/helper", "T", False)
    t.ok(not core._matches_ticked_app(child_of_kept, {9102: kept_anc, 9103: child_of_kept}, norm_keys, set()),
         "ancestor walk stops at kept() parent")

    busy_called = []
    orig_busy = core.busy_pids
    core.busy_pids = lambda: busy_called.append(1) or {}
    try:
        core.thaw_stopped_apps(procs={recycled.pid: core.Proc(recycled.pid, 1, "x", [], "", "S", False)},
                               settings=FREEZE_APP)
    finally:
        core.busy_pids = orig_busy
    t.eq(busy_called, [], "AUD-84: thaw_stopped_apps never blocks on busy_pids()")

    # 5c. Missing state.json still thaws cgroup unit of ticked app
    cg_proc = spawn([sys.executable, "-c", "import time; time.sleep(300)"])
    cg_file = os.path.join(W, "aud84-cgroups.json")
    unit_name = "app-standinapp-777.scope"
    u_path = "/user.slice/user-%d.slice/user@%d.service/app.slice/%s" % (os.getuid(), os.getuid(), unit_name)
    with open(cg_file, "w") as f:
        json.dump({str(cg_proc.pid): u_path}, f)
    thawed_units = []
    orig_cg = os.environ.get("NFUA_GAMEMODE_FAKE_CGROUPS")
    orig_thaw_unit = core.tiers.thaw_unit
    os.environ["NFUA_GAMEMODE_FAKE_CGROUPS"] = cg_file
    core.tiers.thaw_unit = lambda u: thawed_units.append(u) or 1
    try:
        procs_cg = {cg_proc.pid: core.Proc(cg_proc.pid, 1, "standinapp", ["/usr/bin/standinapp"], "/usr/bin/standinapp", "S", False)}
        n_cg = core.thaw_stopped_apps(procs=procs_cg, settings=FREEZE_APP)
    finally:
        core.tiers.thaw_unit = orig_thaw_unit
        if orig_cg is None:
            os.environ.pop("NFUA_GAMEMODE_FAKE_CGROUPS", None)
        else:
            os.environ["NFUA_GAMEMODE_FAKE_CGROUPS"] = orig_cg
    t.ok(unit_name in thawed_units and n_cg >= 1, "AUD-84: missing state thaws ticked app cgroup unit", (thawed_units, n_cg))


t.section(sec_aud84_and_dedup)


def sec_preflight_hook():
    # Missing syscheck returns None cleanly without blocking
    orig_env = os.environ.get("NFUA_GAMEMODE_SYSCHECK")
    os.environ["NFUA_GAMEMODE_SYSCHECK"] = os.path.join(W, "missing-syscheck")
    try:
        t.eq(core.preflight(), None, "missing syscheck returns None cleanly")
    finally:
        if orig_env is None:
            os.environ.pop("NFUA_GAMEMODE_SYSCHECK", None)
        else:
            os.environ["NFUA_GAMEMODE_SYSCHECK"] = orig_env

    # Mock fast preflight script returning advisory + verify core.on() attaches it without blocking
    pf_script = os.path.join(W, "mock-syscheck")
    with open(pf_script, "w") as f:
        f.write('#!/usr/bin/python3\nimport json, sys\nprint(json.dumps({"ok": False, "elapsed_ms": 4.2, '
                '"critical": [{"id": "disk_low", "severity": "critical", "title": "Root disk low"}], '
                '"advisories": [], "summary": "Root disk low"}))\n')
    os.chmod(pf_script, 0o755)
    os.environ["NFUA_GAMEMODE_SYSCHECK"] = pf_script
    try:
        pf = core.preflight()
        t.ok(isinstance(pf, dict) and pf["critical"][0]["id"] == "disk_low", "preflight parses syscheck JSON", pf)
        r = core.on(FREEZE_APP)
        t.ok(r.get("ok") and r.get("on") and r.get("preflight", {}).get("critical"),
             "core.on() includes preflight advisory without blocking launch", r)
        core.off()
    finally:
        if orig_env is None:
            os.environ.pop("NFUA_GAMEMODE_SYSCHECK", None)
        else:
            os.environ["NFUA_GAMEMODE_SYSCHECK"] = orig_env

    # Slow/hanging syscheck exceeding 0.25s budget times out cleanly without blocking
    slow_script = os.path.join(W, "slow-syscheck")
    with open(slow_script, "w") as f:
        f.write('#!/usr/bin/python3\nimport time\ntime.sleep(1.5)\n')
    os.chmod(slow_script, 0o755)
    os.environ["NFUA_GAMEMODE_SYSCHECK"] = slow_script
    try:
        t0 = time.monotonic()
        pf_slow = core.preflight(timeout=0.20)
        dt = time.monotonic() - t0
        t.eq(pf_slow, None, "slow syscheck falls back to None")
        t.ok(dt < 0.5, "slow syscheck timeout guard prevents launch stall", dt)
    finally:
        if orig_env is None:
            os.environ.pop("NFUA_GAMEMODE_SYSCHECK", None)
        else:
            os.environ["NFUA_GAMEMODE_SYSCHECK"] = orig_env


t.section(sec_preflight_hook)


def sec_cli_contract():
    """M-149(b): --status [--json] exposes both settings.cpu_mode and top-level cpu_mode alongside
    live runtime split state (bool), while keeping kept={} strictly for busy apps."""
    run_py = os.path.join(HERE, "run.py")

    def cli(*argv):
        return subprocess.run([sys.executable, run_py, *argv], capture_output=True, text=True, timeout=30)

    # --keys and --keys --json
    rk = cli("--keys")
    t.eq(rk.returncode, 0, "--keys exits 0", rk.stderr)
    t.ok("cpu_mode" in rk.stdout, "--keys lists cpu_mode", rk.stdout)
    rkj = cli("--keys", "--json")
    t.eq(rkj.returncode, 0, "--keys --json exits 0", rkj.stderr)
    kj = json.loads(rkj.stdout or "{}")
    t.eq(kj.get("cpu_mode", {}).get("choices"), ["auto", "manual", "off"], "--keys --json describes cpu_mode", kj)

    # --set KEY=VALUE and --set KEY VALUE round-trip via --get, --status, and --status --json
    for argv, mode in ((("--set", "cpu_mode=manual"), "manual"),
                       (("--set", "cpu_mode", "off"), "off"),
                       (("--set", "cpu_mode=auto"), "auto")):
        rs = cli(*argv)
        t.eq(rs.returncode, 0, "set %s exits 0" % " ".join(argv), rs.stderr)
        t.eq(json.loads(rs.stdout).get("cpu_mode"), mode, "set echoes cpu_mode=%s" % mode)
        rg = cli("--get", "cpu_mode")
        t.eq((rg.returncode, json.loads(rg.stdout)), (0, mode), "--get cpu_mode matches %s" % mode)
        for st_args in (("--status",), ("--status", "--json")):
            rst = cli(*st_args)
            t.eq(rst.returncode, 0, "%s exits 0" % " ".join(st_args), rst.stderr)
            st = json.loads(rst.stdout)
            t.eq(st.get("cpu_mode"), mode, "%s top-level cpu_mode == %s" % (" ".join(st_args), mode), st)
            t.eq((st.get("settings") or {}).get("cpu_mode"), mode,
                 "%s settings.cpu_mode == %s" % (" ".join(st_args), mode), st)
            t.eq(st.get("split"), False, "%s runtime split remains False while off" % " ".join(st_args), st)
            t.ok("cpu_mode" not in (st.get("kept") or {}), "%s kept does not mix settings" % " ".join(st_args), st)

    # While Game Mode is on, split tracks the active run's CPU split, distinct from cpu_mode setting
    r_on = core.on(dict(core.DEFAULTS, cpu_mode="off"))
    t.ok(r_on.get("on"), "on() with cpu_mode=off succeeds", r_on)
    st_on = json.loads(cli("--status", "--json").stdout)
    t.eq(st_on.get("split"), False, "runtime split is False when active run used cpu_mode=off", st_on)
    t.eq(cli("--set", "cpu_mode=auto").returncode, 0, "--set while on updates pending cpu_mode")
    st_after = json.loads(cli("--status", "--json").stdout)
    t.eq((st_after.get("cpu_mode"), (st_after.get("settings") or {}).get("cpu_mode"), st_after.get("split")),
         ("auto", "auto", False), "status shows updated cpu_mode while active run keeps split=False", st_after)
    core.off()

    # Legacy settings {"split": false} without cpu_mode maps to cpu_mode="off" in --status and --get
    with open(core.settings_path(), "w") as f:
        json.dump({"split": False}, f)
    st_leg = json.loads(cli("--status").stdout)
    t.eq((st_leg.get("cpu_mode"), (st_leg.get("settings") or {}).get("cpu_mode"), json.loads(cli("--get", "cpu_mode").stdout)),
         ("off", "off", "off"), "legacy split=false maps to cpu_mode=off in --status and --get", st_leg)

    # Error handling for invalid key/value/usage
    t.eq(cli("--set", "split=false").returncode, 1, "--set split=false refused (exit 1)")
    t.eq(cli("--set", "cpu_mode=invalid").returncode, 1, "--set cpu_mode=invalid refused (exit 1)")
    t.eq(cli("--set", "cpu_mode").returncode, 2, "--set without value returns usage error (exit 2)")
    t.eq(cli("--set", "cpu_mode=auto").returncode, 0, "restore cpu_mode=auto")


t.section(sec_cli_contract)


def sec_audio_leave_inherited_and_linger():
    """P0-3 (PipeWire exemption + Leave alone gets whole rest_cpus), P0-4 (mid-game off after
    inheriting rest_cpus), and P1-2 (lingering Wine helper / tray launcher)."""
    # 1. PipeWire / pipewire-pulse / wireplumber are exempted from affinity moves (never_pinned)
    audio_procs = []
    for cname in ("pipewire", "pipewire-pulse", "wireplumber"):
        t.ok(core.never_pinned(core.Proc(9501, 1, cname, [], "/usr/bin/" + cname, "S", False)),
             "%s is never_pinned" % cname)
        ap = spawn([sys.executable, "-c",
                    "import ctypes, time; ctypes.CDLL(None).prctl(15, %r, 0, 0, 0); time.sleep(300)" % cname.encode()])
        audio_procs.append((cname, ap))
    time.sleep(0.3)

    # 2. Leave alone gets full rest_cpus (even if launched as child of a lowered process), while Lower gets low_cpus
    if core.NCPU >= 4:
        low_p = spawn([sys.executable, "-c", "import time; time.sleep(300)"])
        leave_child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"])
        kids.append(leave_child)
        # Re-parent test via explicit state + synthetic procs tree where leave_child descends from low_p
        st_split = {
            "on": True, "since": time.time() - 10, "split": True,
            "game_cpus": sorted(core.GAME_CPUS), "rest_cpus": sorted(core.REST_CPUS),
            "low_cpus": sorted(core.LOW_CPUS),
            "low_pids": [low_p.pid], "leave_pids": [leave_child.pid], "masks": {},
        }
        fake_procs = {
            low_p.pid: core.Proc(low_p.pid, os.getpid(), "lowerapp", [], "", "S", False),
            leave_child.pid: core.Proc(leave_child.pid, low_p.pid, "obs", [], "", "S", False),
        }
        for cname, ap in audio_procs:
            fake_procs[ap.pid] = core.Proc(ap.pid, os.getpid(), cname, [], "", "S", False)
        before_audio = {cname: mask(ap.pid) for cname, ap in audio_procs}
        core.split_now(st_split, procs=fake_procs)
        t.eq(mask(low_p.pid), core.LOW_CPUS, "Lower priority app gets low_cpus")
        t.eq(mask(leave_child.pid), core.REST_CPUS, "Leave alone app gets full rest_cpus (even under a lowered parent)")
        for cname, ap in audio_procs:
            t.eq(mask(ap.pid), before_audio[cname], "%s affinity mask untouched by split_now" % cname)
        core.unsplit(st_split)
        for p in (low_p, leave_child):
            p.kill(); p.wait()

    # 3. P0-4: game launched from a rest_cpus parent AFTER Game Mode is on inherits rest_cpus,
    #    gets moved to game_cpus by tick(), and MUST get ALL_CPUS when Game Mode turns off mid-game!
    if core.cpu_choice(FREEZE_APP).split:
        core.on(FREEZE_APP)
        st_on = core.read_state()
        t.eq(mask(steam.pid), set(st_on["rest_cpus"]), "P0-4 setup: steam is on rest_cpus")
        # Spawn a child inheriting our process's affinity after temporarily setting it to rest_cpus
        orig_self_mask = os.sched_getaffinity(0)
        os.sched_setaffinity(0, set(st_on["rest_cpus"]))
        try:
            inherited_game = spawn([sys.executable, "-c", "import time; time.sleep(300)"],
                                   env=dict(os.environ, SteamGameId="570"))
        finally:
            os.sched_setaffinity(0, orig_self_mask)
        time.sleep(0.2)
        t.eq(mask(inherited_game.pid), set(st_on["rest_cpus"]), "child started after on() inherited rest_cpus")
        core.tick()
        t.eq(mask(inherited_game.pid), set(st_on["game_cpus"]), "tick() moved inherited game to game_cpus")
        st_after_tick = core.read_state()
        t.eq(set(st_after_tick["masks"].get(str(inherited_game.pid), [])), core.ALL_CPUS,
             "split_now() recorded ALL_CPUS instead of inherited rest_cpus")
        core.off()
        t.eq(mask(inherited_game.pid), core.ALL_CPUS,
             "P0-4: mid-game off() restores ALL_CPUS instead of leaving game stuck on rest_cpus")
        # Also verify unsplit() directly refuses to restore rest_cpus for a thread younger than since
        young_p = spawn([sys.executable, "-c", "import time; time.sleep(300)"])
        time.sleep(0.1)
        os.sched_setaffinity(young_p.pid, set(st_on["game_cpus"]))
        forged_state = {
            "on": True, "since": time.time(), "split": True,
            "game_cpus": sorted(st_on["game_cpus"]), "rest_cpus": sorted(st_on["rest_cpus"]),
            "low_cpus": sorted(st_on["low_cpus"]),
            "masks": {str(young_p.pid): sorted(st_on["rest_cpus"])},
        }
        core.unsplit(forged_state)
        t.eq(mask(young_p.pid), core.ALL_CPUS, "unsplit() never restores rest_cpus for a thread younger than since")
        inherited_game.kill(); inherited_game.wait()
        young_p.kill(); young_p.wait()

    for _cname, ap in audio_procs:
        ap.kill(); ap.wait()

    # 4. P1-2: lingering Wine helpers / crash reporters & idle launchers
    # 4a. Orphaned wineserver / services.exe / crashreporter do not count as active games
    winesrv = spawn([sys.executable, "-c",
                     "import ctypes, time; ctypes.CDLL(None).prctl(15, b'wineserver', 0, 0, 0); time.sleep(300)"],
                    env=dict(os.environ, WINEPREFIX="/tmp/fake-pfx"))
    crashrep = spawn([sys.executable, "-c",
                      "import ctypes, time; ctypes.CDLL(None).prctl(15, b'crashreporter', 0, 0, 0); time.sleep(300)"],
                     env=dict(os.environ, SteamGameId="730"))
    time.sleep(0.3)
    procs_now = core.processes()
    t.ok(winesrv.pid in procs_now and procs_now[winesrv.pid].game, "wineserver carries WINEPREFIX")
    t.eq(core.game_pids(procs_now), set(), "orphaned wineserver and crashreporter do not keep game_pids() non-empty")
    winesrv.kill(); winesrv.wait()
    crashrep.kill(); crashrep.wait()

    # 4b. Windowless idle launcher / post-window launcher expires and turns Game Mode off
    launcher = core.Proc(9901, 1, "Launcher.exe", ["Launcher.exe"], "", "S", True, jiffies=100)
    core._GAME_WATCH["trees"].clear()
    act, has_w, cpu_a = core.active_game_pids({9901: launcher}, wins={9901: [("Launcher", "Game")]}, now=1000.0)
    t.ok(9901 in act and has_w, "launcher with open window counts as active")
    # Idle window stays open for >= 15s (last_cpu stays at 1000.0, last_window updates to 1020.0)
    act_idle_win, has_w_idle, _ = core.active_game_pids(
        {9901: launcher}, wins={9901: [("Launcher", "Game")]}, now=1020.0)
    t.ok(9901 in act_idle_win and has_w_idle, "paused game / idle window at <2% CPU stays active while window open")
    # Window closes at 1021.0: still gets full IDLE_AFTER_WINDOW_S grace anchored to last_window (1020.0)
    act_grace, _, _ = core.active_game_pids({9901: launcher}, wins={}, now=1025.0)
    t.ok(9901 in act_grace, "P1: closed idle window still gets full IDLE_AFTER_WINDOW_S grace")
    # Past IDLE_AFTER_WINDOW_S after window closed: drops
    act2, has_w2, _ = core.active_game_pids({9901: launcher}, wins={}, now=1020.0 + core.IDLE_AFTER_WINDOW_S + 1.0)
    t.eq(act2, set(), "idle launcher whose window closed drops after IDLE_AFTER_WINDOW_S")
    t.ok(not has_w2, "has_window is False after window closes")

    # 4c. Process tree with NO window for >= 10 minutes (NO_WINDOW_GRACE_S) is dropped even if polling CPU
    core._GAME_WATCH["trees"].clear()
    poller = core.Proc(9902, 1, "EADesktop.exe", ["EADesktop.exe"], "", "S", True, jiffies=100)
    core.active_game_pids({9902: poller}, wins={}, now=2000.0)
    poller_busy = core.Proc(9902, 1, "EADesktop.exe", ["EADesktop.exe"], "", "S", True, jiffies=100 + 600 * 10)
    act3, _, _ = core.active_game_pids({9902: poller_busy}, wins={}, now=2000.0 + core.NO_WINDOW_GRACE_S + 1.0)
    t.eq(act3, set(), "windowless process tree never counts past 10-minute NO_WINDOW_GRACE_S")
    core._GAME_WATCH["trees"].clear()

    # 4d. tick() turns Game Mode off when only lingering wineserver remains after game_seen
    linger = spawn([sys.executable, "-c",
                    "import ctypes, time; ctypes.CDLL(None).prctl(15, b'wineserver', 0, 0, 0); time.sleep(300)"],
                   env=dict(os.environ, WINEPREFIX="/tmp/fake-pfx2"))
    time.sleep(0.2)
    core.on(FREEZE_APP)
    with core.Locked():
        st_m = core.read_state()
        st_m["game_seen"] = True
        core.write_state(st_m)
    st_tick = core.tick()
    t.ok(not st_tick.get("on"), "tick() turns Game Mode off when only lingering wineserver remains")
    linger.kill(); linger.wait()

    # 5. Review P2 fixes: missing/corrupt state affinity recovery, on() preserves since, tick() rechecks on inside lock
    if core.cpu_choice(FREEZE_APP).split:
        stuck = spawn([sys.executable, "-c", "import time; time.sleep(300)"])
        prot_stuck = spawn([sys.executable, "-c", "import ctypes, time; ctypes.CDLL(None).prctl(15, b'xfwm4', 0, 0, 0); time.sleep(300)"])
        time.sleep(0.2)
        os.sched_setaffinity(stuck.pid, core.REST_CPUS)
        os.sched_setaffinity(prot_stuck.pid, core.REST_CPUS)
        # Missing state.json: off() recovers pinned non-protected process back to ALL_CPUS
        for sp in [core.state_path()] + core.old_state_paths():
            if os.path.exists(sp):
                os.unlink(sp)
        r_rec = core.off()
        t.ok(r_rec.get("restored_threads", 0) >= 1, "missing state.json: off() recovers pinned thread", r_rec)
        t.eq(mask(stuck.pid), core.ALL_CPUS, "missing state.json: normal process restored to ALL_CPUS")
        t.eq(mask(prot_stuck.pid), core.REST_CPUS, "missing state.json: protected process mask untouched")
        # Corrupt state.json: off() also recovers pinned thread
        os.sched_setaffinity(stuck.pid, core.GAME_CPUS)
        with open(core.state_path(), "w") as f:
            f.write("{corrupt")
        r_cor = core.off()
        t.ok(r_cor.get("restored_threads", 0) >= 1, "corrupt state.json: off() recovers pinned thread", r_cor)
        t.eq(mask(stuck.pid), core.ALL_CPUS, "corrupt state.json: normal process restored to ALL_CPUS")
        os.sched_setaffinity(prot_stuck.pid, core.ALL_CPUS)
        stuck.kill(); stuck.wait()
        prot_stuck.kill(); prot_stuck.wait()

    # core.on() called while already on preserves original `since`
    core.on(FREEZE_APP)
    since1 = core.read_state().get("since")
    time.sleep(0.05)
    core.on(FREEZE_APP)
    since2 = core.read_state().get("since")
    t.eq(since2, since1, "core.on() while already on preserves original since")
    core.off()

    # core.tick() re-checks st.get("on") inside Locked() before writing game_seen
    core.on(FREEZE_APP)
    with core.Locked():
        st_tmp = core.read_state()
        st_tmp.pop("game_seen", None)
        core.write_state(st_tmp)
    # Turn state off just as active_game_pids returns a game (simulate concurrent off() racing before Locked())
    real_active = core.active_game_pids
    def race_active(procs=None, wins=None, now=None):
        core.write_state({"on": False})
        return ({99999}, True, True)
    core.active_game_pids = race_active
    try:
        st_raced = core.tick()
    finally:
        core.active_game_pids = real_active
    t.ok(not st_raced.get("on") and "game_seen" not in core.read_state(),
         "tick() re-checks st.get('on') inside Locked() and does not resurrect off state", core.read_state())
    core.off()


t.section(sec_audio_leave_inherited_and_linger)

for p in kids:
    try:
        p.send_signal(signal.SIGCONT); p.kill()
    except OSError:
        pass
sys.exit(t.finish())
