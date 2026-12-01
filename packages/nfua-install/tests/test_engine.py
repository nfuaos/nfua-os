"""Helper 1.1 parts of the update engine: the automatic-updates switch (SetAuto, the timer's schedule, a
stand-in systemctl), the timer's run (every skip reason, notify, install as an update set, never a removal),
update sets (old .debs kept from apt's cache or downloaded, Undo with its red plan, not undoable cases, keep N)
and Remove old (kernels, cache, sets, autoremove with its exact list). Stand-in helper on a private bus,
stand-in apt / dpkg / systemctl on a fake world; nothing real is touched.
"""
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
sys.path.insert(1, os.path.join(REPO, "service"))
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.testing.check import Checks       # noqa: E402

import busfix                                      # noqa: E402
import fixture                                     # noqa: E402
import install_helper as ih                        # noqa: E402
from nfua_install import autocfg, client, rollback  # noqa: E402

t = Checks("engine")
W = tempfile.mkdtemp(prefix="nfua-install-eng-")
fx = fixture.build(W)
fx.apply_env()
bus = busfix.start(fx)
ENV = fx.env(NFUA_INSTALL_BUS_ADDRESS=bus.address)
R = fx.root


def run(*args, **env):
    e = dict(ENV)
    e.update(env)
    r = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--updates"] + list(args),
                       capture_output=True, text=True, env=e, timeout=180)
    return r.returncode, r.stdout, r.stderr


def prog(*args, **env):
    rc, out, err = run(*(list(args) + ["--json-progress"]), **env)
    rows = []
    for x in out.splitlines():
        try:
            rows.append(json.loads(x))
        except ValueError:
            rows.append({"_bad": x, "phase": "?"})
    return rc, rows, err


def js(*args):
    rc, out, err = run(*(list(args) + ["--json"]))
    try:
        return rc, json.loads(out)
    except ValueError:
        return rc, {"_out": out, "_err": err}


def helper_file(version):
    d = os.path.join(R, "usr/local/libexec/nfua-install")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "nfua-install-helper"), "w") as f:
        f.write('VERSION = "%s"\n' % version)


def units():
    d = os.path.join(R, "etc/systemd/system")
    os.makedirs(d, exist_ok=True)
    for u in ("nfua-update.timer", "nfua-update.service"):
        shutil.copy(os.path.join(REPO, "system", u), d)


def systemd():
    try:
        with open(os.path.join(R, "standin/systemd.json")) as f:
            return json.load(f)
    except OSError:
        return {"enabled": [], "active": []}


def cache_deb(package, version):
    d = os.path.join(R, "var/cache/apt/archives")
    os.makedirs(d, exist_ok=True)
    src = fx.deb(package, version)
    dest = os.path.join(d, "%s_%s_amd64.deb" % (package, version.replace(":", "%3a")))
    shutil.copy(src, dest)
    return dest


def wipe_store():
    shutil.rmtree(os.path.join(R, "var/lib/nfua-install/rollback"), ignore_errors=True)


# --------------------------------------------------------------------------- the switch
def s_auto_switch():
    helper_file("1.0")
    rc, d = js("auto")
    t.ok(rc == 0 and d["enabled"] is False and d["installed"] is False and d["day"] == 0, "auto: off by default, "
         "the timer not installed", d)
    t.eq(set(d) >= {"enabled", "installed", "schedule", "day", "time", "what", "mode", "timer", "last_run"}, True,
         "auto: every key Settings shows")
    bus_old = busfix.start(fx, version="1.0", name="bus10")
    try:
        rc, rows, err = prog("auto", "on", NFUA_INSTALL_BUS_ADDRESS=bus_old.address)
        t.ok(rc == 4 and rows[-1]["kind"] == "Outdated", "helper 1.0: auto on says the helper is too old", rows[-1:])
    finally:
        bus_old.stop()
    helper_file("1.1")
    rc, rows, err = prog("auto", "on")
    t.ok(rc == 1 and "not installed" in rows[-1].get("detail", "") + rows[-1]["message"],
         "no timer unit: SetAuto fails, nothing written", rows[-1:])
    units()
    n = len(bus.polkit_calls())
    rc, rows, err = prog("auto", "on")
    t.eq(rc, 0, "auto on", rows[-2:])
    t.eq(bus.polkit_calls()[n]["action"], ih.ACTION_AUTO, "it asks the auto action (password)")
    t.ok("nfua-update.timer" in systemd()["enabled"] and "nfua-update.timer" in systemd()["active"],
         "the timer is enabled and started", systemd())
    t.eq(json.load(open(os.path.join(R, "etc/nfua-install/auto.json")))["enabled"], True, "settings written")
    drop = open(os.path.join(R, "etc/systemd/system/nfua-update.timer.d/10-schedule.conf")).read()
    t.ok("OnCalendar=\nOnCalendar=*-*-* 03:30:00" in drop, "the schedule drop-in (daily 03:30)", drop)
    t.ok(rows[-1]["auto"]["timer"]["enabled"] and rows[-1]["auto"]["timer"]["next"], "done line: the new state")
    rc, rows, err = prog("auto", "set", "schedule=weekly", "day=sun", "time=04:15", "what=all", "mode=install",
                         "keep_sets=2")
    t.eq(rc, 0, "auto set several keys (one password)", rows[-1:])
    drop = open(os.path.join(R, "etc/systemd/system/nfua-update.timer.d/10-schedule.conf")).read()
    t.ok("OnCalendar=Sun *-*-* 04:15:00" in drop, "weekly on Sunday at 04:15", drop)
    rc, d = js("auto")
    t.eq((d["schedule"], d["day"], d["time"], d["what"], d["mode"], d["keep_sets"], d["enabled"]),
         ("weekly", 6, "04:15", "all", "install", 2, True), "auto get after set")
    n = len(bus.polkit_calls())
    for bad in (["set", "time=25:00"], ["set", "what=everything"], ["set", "nope=1"], ["set", "day=9"],
                ["set", "mode=yes"], ["sideways"]):
        rc, rows, err = prog("auto", *bad)
        t.eq(rc, 2, "refused before the helper: auto %s" % " ".join(bad))
    t.eq(len(bus.polkit_calls()), n, "no password prompt for refused settings")
    rc, rows, err = prog("auto", "off", CLAUDE_X="1")
    t.ok(rc == 4 and rows[-1]["kind"] == "AutomationSession", "an automation session cannot switch it")
    bus.polkit(auto="no")
    rc, rows, err = prog("auto", "off")
    t.ok(rc == 4 and rows[-1]["kind"] == "NotAuthorized", "polkit no: not switched", rows[-1:])
    t.ok("nfua-update.timer" in systemd()["enabled"], "still on after the refusal")
    bus.polkit()
    rc, rows, err = prog("auto", "off")
    t.ok(rc == 0 and "nfua-update.timer" not in systemd()["enabled"] and "nfua-update.timer" not in systemd()["active"],
         "auto off: disabled and stopped", systemd())
    rc, d = js("list")
    t.ok(d["auto"]["enabled"] is False and d["helper"]["can"]["auto"], "list: auto block and can.auto", d["auto"])
    t.eq((autocfg.on_calendar(dict(autocfg.DEFAULTS, schedule="weekly", day=2, time="00:05"))), "Wed *-*-* 00:05:00",
         "OnCalendar for weekly Wednesday")


def s_auto_concurrent():
    """Two SetAuto calls at once (both past polkit together): one writer at a time, each on top of what the
    other saved (no lost change), no torn or shared .tmp file. In-process helper on the fake root, a slow
    os.replace widens the window the old code raced in."""
    import threading
    import time
    units()
    gate = threading.Barrier(2, timeout=20)

    class Both:
        def check(self, sender, action, interactive):
            gate.wait()                                   # both answers arrive together
            return "yes", ""
    svc = ih.Service(None, Both(), root=R, env=fx.env(NFUA_STANDIN_AS_ROOT="1"))
    real = os.replace

    def slow(a, b, *k, **kw):
        if str(b).startswith(os.path.join(R, "etc")):
            time.sleep(0.4)
        return real(a, b, *k, **kw)
    out = {}

    def call(name, settings):
        try:
            out[name] = svc.set_auto(":1.9", {"token": client.new_token(), "settings": settings}, ME, os.getpid())
        except Exception as e:                            # noqa: BLE001 (the old race raised here)
            out[name] = e
    os.replace = slow
    try:
        a = threading.Thread(target=call, args=("a", {"time": "04:10"}))
        b = threading.Thread(target=call, args=("b", {"what": "all"}))
        a.start()
        b.start()
        a.join(30)
        b.join(30)
    finally:
        os.replace = real
    t.ok(isinstance(out.get("a"), dict) and out["a"]["ok"] and isinstance(out.get("b"), dict) and out["b"]["ok"],
         "both SetAuto calls finish", out)
    cfg = json.load(open(os.path.join(R, "etc/nfua-install/auto.json")))
    t.eq((cfg["time"], cfg["what"]), ("04:10", "all"), "neither change is lost (the second is applied on top of the "
         "first)")
    drop = open(os.path.join(R, "etc/systemd/system/nfua-update.timer.d/10-schedule.conf")).read()
    t.ok("04:10:00" in drop, "the schedule drop-in matches the saved settings", drop)
    left = [n for d in ("etc/nfua-install", "etc/systemd/system/nfua-update.timer.d")
            for n in os.listdir(os.path.join(R, d)) if n.endswith(".tmp")]
    t.eq(left, [], "no temporary file left behind")
    svc.authority = type("Yes", (), {"check": lambda self, *a: ("yes", "")})()
    svc.set_auto(":1.9", {"token": client.new_token(), "settings": {"time": "03:30", "what": "security",
                                                                    "enabled": False}}, ME, os.getpid())


# --------------------------------------------------------------------------- the timer's run
class Notes(list):
    def __call__(self, title, body):
        self.append((title, body))


ME = os.getuid()                                   # the fake seat's user: the files of the fake root are ours


def auto_run(metered=False, seat=ME, **settings):
    cfg = autocfg.check(settings, autocfg.load(R))
    os.makedirs(os.path.join(R, "etc/nfua-install"), exist_ok=True)
    with open(os.path.join(R, "etc/nfua-install/auto.json"), "w") as f:
        json.dump(cfg, f)
    notes = Notes()
    rec = ih.AutoRun(root=R, env=fx.env(NFUA_STANDIN_AS_ROOT="1"), metered=lambda: metered, notify=notes,
                     seat=lambda: seat).run()
    return rec, notes


def s_auto_run():
    wipe_store()
    fx.reset()
    rec, notes = auto_run(enabled=False)
    t.eq((rec["result"], rec["reason"]), ("skipped", "automatic updates are off"), "off: the run only records")
    gm = os.path.join(R, "run/user/%d/nfua/gamemode" % ME)
    os.makedirs(gm, exist_ok=True)
    with open(os.path.join(gm, "state.json"), "w") as f:
        json.dump({"on": True}, f)
    rec, notes = auto_run(enabled=True)
    t.eq((rec["result"], rec["reason"]), ("skipped", "Game Mode is on"), "skipped while Game Mode is on")
    rec, notes = auto_run(enabled=True, seat=None, mode="notify")
    t.ok(rec["result"] != "skipped", "no active seat: Game Mode of a user without the seat holds nothing back", rec)
    rec, notes = auto_run(enabled=True, seat=ME + 1, mode="notify")
    t.ok(rec["result"] != "skipped", "another user has the seat: this user's Game Mode holds nothing back", rec)
    with open(os.path.join(gm, "state.json"), "w") as f:
        json.dump({"on": False}, f)
    other = os.path.join(R, "run/user/%d/nfua/gamemode" % (ME + 7))
    os.makedirs(other, exist_ok=True)
    with open(os.path.join(other, "state.json"), "w") as f:
        json.dump({"on": True}, f)
    rec, notes = auto_run(enabled=True, mode="notify")
    t.ok(rec["result"] != "skipped", "another (unprivileged) user's Game Mode file cannot suppress the run", rec)
    shutil.rmtree(os.path.join(R, "run/user/%d" % (ME + 7)))
    pd = os.path.join(R, "proc/4242")
    os.makedirs(pd, exist_ok=True)
    open(os.path.join(pd, "comm"), "w").write("Game.exe\n")
    open(os.path.join(pd, "environ"), "wb").write(b"HOME=/x\0SteamGameId=730\0")
    rec, notes = auto_run(enabled=True)
    t.ok(rec["result"] == "skipped" and "game is running (Game.exe)" in rec["reason"], "skipped while a game runs",
         rec)
    rec, notes = auto_run(enabled=True, seat=ME + 1, mode="notify")
    t.ok(rec["result"] != "skipped", "a game of a user who does not have the seat holds nothing back", rec)
    open(os.path.join(pd, "environ"), "wb").write(b"HOME=/x\0SteamGameId=0\0")
    rec, notes = auto_run(enabled=True, mode="notify")
    t.ok(rec["result"] != "skipped", "SteamGameId=0 is not a game (Steam itself)", rec)
    shutil.rmtree(os.path.join(R, "proc"))
    bat = os.path.join(R, "sys/class/power_supply/BAT0")
    os.makedirs(bat, exist_ok=True)
    open(os.path.join(bat, "type"), "w").write("Battery\n")
    open(os.path.join(bat, "status"), "w").write("Discharging\n")
    rec, notes = auto_run(enabled=True)
    t.eq((rec["result"], rec["reason"]), ("skipped", "the PC runs on battery"), "skipped on battery")
    ac = os.path.join(R, "sys/class/power_supply/AC")
    os.makedirs(ac, exist_ok=True)
    open(os.path.join(ac, "type"), "w").write("Mains\n")
    open(os.path.join(ac, "online"), "w").write("1\n")
    rec, notes = auto_run(enabled=True, metered=True)
    t.eq((rec["result"], rec["reason"]), ("skipped", "the connection is metered"),
         "plugged in again; skipped on a metered connection")
    lockp = os.path.join(R, "var/lib/nfua-install/job.lock")
    os.makedirs(os.path.dirname(lockp), exist_ok=True)
    with open(lockp, "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        rec, notes = auto_run(enabled=True)
    t.eq((rec["result"], rec["reason"]), ("skipped", "another package job was running"),
         "skipped while another job holds the lock")
    t.eq(fx.pkgs()["libfoo1"]["installed"], "1.0-1", "no skipped run changed anything")

    fx.reset(pending={"editor-classic": "1.1-1"})
    rec, notes = auto_run(enabled=True, mode="notify", what="all")
    t.ok(rec["result"] == "waiting" and rec["count"] == 5 and rec["security"] == 1, "notify: checked and counted",
         rec)
    t.ok(notes and notes[0][0] == "5 updates ready" and "Settings > Update" in notes[0][1], "a notification", notes)
    t.eq(fx.pkgs()["editor-classic"]["candidate"], "1.1-1", "the run checked for updates (the lists)")
    t.eq((fx.pkgs()["libfoo1"]["installed"], fx.pkgs()["editor-classic"]["installed"]), ("1.0-1", "1.0-1"),
         "notify installs nothing")

    cache_deb("libfoo1", "1.0-1")
    rec, notes = auto_run(enabled=True, mode="install", what="security")
    t.ok(rec["result"] == "installed" and rec["count"] == 1 and rec["set"], "install, security only", rec)
    t.eq((fx.pkgs()["libfoo1"]["installed"], fx.pkgs()["barview"]["installed"]), ("1.1-1", "2.0-1"),
         "only the security update")
    st = rollback.read(rec["set"], R)
    t.ok(st and st["source"] == "automatic" and st["hooks_pending"] and st["state"] == "installed",
         "an automatic update set, hooks pending", st)
    t.ok(notes and "installed" in notes[-1][0] and "undo" in notes[-1][1], "told, with the way back", notes)
    rc, d = js("list")
    t.eq(d["hooks_pending"], [rec["set"]], "list: the hooks are pending for that set")
    t.eq(d["auto"]["last_run"]["result"], "installed", "list: the last run")
    rc, rows, err = prog("hooks")
    t.ok(rc == 0 and rows[-1]["hooks"], "hooks run as the user", rows[-1:])
    rc, d = js("list")
    t.eq(d["hooks_pending"], [], "... and are no longer pending")

    fx.reset()
    w = fx.world()
    w["packages"]["barview"]["new_conflicts"] = ["editor-classic"]
    fx._write(w)
    rec, notes = auto_run(enabled=True, mode="install", what="all")
    t.eq(rec["result"], "needs you", "a removal: nothing installed, the user is asked", rec)
    t.eq((fx.pkgs()["editor-classic"]["installed"], fx.pkgs()["libfoo1"]["installed"]), ("1.0-1", "1.0-1"),
         "nothing changed")
    t.ok(notes and notes[-1][0] == "Updates need you", "notified", notes)
    with open(os.path.join(R, autocfg.STATE_DIR.lstrip("/"), "runs.jsonl")) as f:
        runs = [json.loads(x) for x in f]
    t.ok(len(runs) >= 10 and all("time" in r and "result" in r for r in runs), "every run recorded", len(runs))
    t.eq(oct(os.stat(os.path.join(R, autocfg.STATE_DIR.lstrip("/"), "last.json")).st_mode & 0o777), "0o644",
         "the record is world-readable (Settings reads it)")
    shutil.rmtree(os.path.join(R, "sys"))
    shutil.rmtree(os.path.join(R, "run"))
    os.unlink(os.path.join(R, "etc/nfua-install/auto.json"))
    fx.reset()


# --------------------------------------------------------------------------- update sets and Undo
def s_sets_undo():
    wipe_store()
    fx.reset()
    w = fx.world()
    w["packages"]["foo-tools"]["archive"] = ["1.0-1"]      # its old version can still be downloaded
    fx._write(w)
    cache_deb("libfoo1", "1.0-1")
    rc, rows, err = prog("install", "libfoo1", "foo-tools")
    t.eq(rc, 0, "update two packages", rows[-1:])
    sid = rows[-1].get("set")
    st = rollback.read(sid, R)
    t.ok(st and st["source"] == "manual" and st["state"] == "installed" and not st["missing"], "a manual update set",
         st)
    debs = sorted(os.listdir(rollback.set_dir(sid, R)))
    t.eq(debs, ["foo-tools_1.0-1_amd64.deb", "libfoo1_1.0-1_amd64.deb", "set.json"],
         "old versions kept: one from apt's cache, one downloaded")
    t.eq(os.stat(os.path.join(rollback.set_dir(sid, R), "libfoo1_1.0-1_amd64.deb")).st_nlink, 2,
         "the cache copy is a hard link (no space twice)")
    rc, d = js("history")
    s0 = d["sets"][0]
    t.ok(s0["id"] == sid and s0["undoable"] and {(c["name"], c["from"], c["to"]) for c in s0["changes"]} ==
         {("libfoo1", "1.0-1", "1.1-1"), ("foo-tools", "1.0-1", "1.1-1")}, "history: the set, undoable", s0)
    t.ok(set(s0) >= {"id", "time", "source", "changes", "undoable"}, "the keys Settings reads")
    rc, rows, err = prog("undo", sid, "--plan")
    plan = rows[-1].get("plan", {})
    t.ok(rc == 0 and sorted(r[1] for r in plan.get("red", [])) == ["foo-tools", "libfoo1"] and
         all(r[0] == "downgrade" for r in plan["red"]), "undo --plan: two downgrades in red", plan)
    n = len(bus.polkit_calls())
    rc, rows, err = prog("undo", sid)
    t.ok(rc == 3 and rows[-1]["phase"] == "confirm" and sorted(rows[-1]["unaccepted"]["downgrade"]) ==
         ["foo-tools", "libfoo1"], "undo without the accepted downgrades: confirm first", rows[-1:])
    t.eq(len(bus.polkit_calls()), n, "no password before the confirm")
    rc, rows, err = prog("undo", sid, "--accept-downgrade", "libfoo1,foo-tools")
    t.eq(rc, 0, "undo with the downgrades accepted", rows[-2:])
    t.eq((fx.pkgs()["libfoo1"]["installed"], fx.pkgs()["foo-tools"]["installed"]), ("1.0-1", "1.0-1"),
         "both back at the old version")
    t.ok(any(r["phase"] == "hooks" for r in rows), "hooks ran after the undo")
    real = [c["args"] for c in fx.calls("apt-get") if "-s" not in c["args"]][-1]
    t.ok("--allow-downgrades" in real and "--no-remove" in real and all(
        a.startswith(os.path.join(R, "var/lib/nfua-install/rollback", sid)) for a in real if a.endswith(".deb")),
        "the real undo: the store's files, --allow-downgrades, --no-remove", real)
    t.eq(rollback.read(sid, R)["state"], "undone", "the set is marked undone")
    lab = [c for c in fx.calls("apt-get") if "-s" not in c["args"]][-1]["restore"]
    t.ok(lab.get("NFUA_RESTORE_DESCRIPTION", "").startswith("Undo of the update of ") and
         "NFUA_RESTORE_TYPE" not in lab, "Undo labels the restore point", lab)
    rc, rows, err = prog("undo", sid)
    t.ok(rc == 1 and rows[-1]["kind"] == "NotUndoable" and "already undone" in rows[-1]["message"],
         "undone twice: refused", rows[-1:])

    # a set that added a package: undo removes it (red) and downgrades barview
    fx.reset()
    w = fx.world()
    w["packages"]["barview"]["archive"] = ["2.0-1"]
    fx._write(w)
    rc, rows, err = prog("install", "barview")
    sid2 = rows[-1].get("set")
    t.ok(rc == 0 and fx.pkgs()["libbar-extra"]["installed"] == "2.1-1", "barview updated with a new package", rows[-1:])
    rc, rows, err = prog("undo", sid2)
    red = rows[-1].get("red", [])
    t.ok(rc == 3 and ["remove", "libbar-extra", "2.1-1"] in red and any(r[0] == "downgrade" and r[1] == "barview"
                                                                        for r in red),
         "undo: remove the added package and downgrade, both red", red)
    rc, rows, err = prog("undo", sid2, "--accept-remove", "libbar-extra", "--accept-downgrade", "barview")
    t.eq(rc, 0, "accepted: undone", rows[-1:])
    t.eq((fx.pkgs()["barview"]["installed"], fx.pkgs()["libbar-extra"]["installed"]), ("2.0-1", None),
         "barview back, its new package gone")

    # no old copy anywhere: kept as a record, cannot be undone
    fx.reset()
    rc, rows, err = prog("install", "foo-tools")
    sid3 = rows[-1].get("set")
    st = rollback.read(sid3, R)
    t.eq(st["missing"], ["foo-tools"], "no copy of the old version: named")
    rc, rows, err = prog("undo", sid3)
    t.ok(rc == 1 and "no copy of the old version of foo-tools" in rows[-1]["message"], "not undoable, said why",
         rows[-1:])
    # changed since
    fx.reset()
    cache_deb("libfoo1", "1.0-1")
    rc, rows, err = prog("install", "libfoo1")
    sid4 = rows[-1]["set"]
    w = fx.world()
    w["packages"]["libfoo1"]["installed"] = "1.2-1"
    fx._write(w)
    rc, d = js("history")
    s4 = [s_ for s_ in d["sets"] if s_["id"] == sid4][0]
    t.ok(not s4["undoable"] and "libfoo1 changed since (1.2-1 now)" == s4["why"], "changed since: not undoable", s4)
    n = len(bus.polkit_calls())
    try:
        client.Client(bus.address).job("Undo", {"set": sid4, "accept": {"remove": [], "downgrade": ["libfoo1"]}})
        e = None
    except client.ServiceError as ex:
        e = ex
    t.ok(e and e.kind == "Invalid" and "cannot be undone" in e.message, "the helper checks again (no password)",
         e and e.message)
    t.eq(len(bus.polkit_calls()), n, "... before polkit")
    for bad in ({"set": "../../etc"}, {"set": "20261119-120000", "packages": ["x"]}, {"set": "x; rm"}):
        try:
            client.Client(bus.address).job("Undo", bad)
            e = None
        except client.ServiceError as ex:
            e = ex
        t.eq(e and e.kind, "Invalid", "undo request refused: %s" % json.dumps(bad))
    # keep N: the default 3
    ids_before = rollback.ids(R)
    for _i in range(3):
        fx.reset()
        cache_deb("libfoo1", "1.0-1")
        prog("install", "libfoo1")
    t.eq(len(rollback.ids(R)), 3, "only the newest 3 sets are kept", rollback.ids(R))
    t.ok(not set(ids_before) & set(rollback.ids(R)), "the oldest went first")
    # a job stopped before dpkg leaves no set
    fx.reset(slow=1)
    cache_deb("libfoo1", "1.0-1")
    p = subprocess.Popen([sys.executable, os.path.join(REPO, "run.py"), "--updates", "install", "--json-progress"],
                         stdout=subprocess.PIPE, text=True, env=ENV)
    before = rollback.ids(R)
    import signal as sg
    for line in p.stdout:
        if json.loads(line)["phase"] == "download":
            p.send_signal(sg.SIGTERM)
    p.wait(60)
    t.eq(rollback.ids(R), before, "a job cancelled while downloading keeps no set")
    fx.reset()


# --------------------------------------------------------------------------- Remove old
def s_clean():
    wipe_store()
    fx.reset()
    w = fx.world()
    for v in ("41", "42", "43"):
        for n in ("linux-image-7.0.0-%s-generic", "linux-modules-7.0.0-%s-generic", "linux-headers-7.0.0-%s"):
            w["packages"][n % v] = fixture.pkg("7.0.0-%s.%s" % (v, v), "7.0.0-%s.%s" % (v, v), "kernel", isize=50000)
    w["packages"]["linux-image-generic"] = fixture.pkg("7.0.0-43.43", "7.0.0-43.43", "meta",
                                                       depends=["linux-image-7.0.0-43-generic"])
    fx._write(w)
    os.makedirs(os.path.join(R, "proc/sys/kernel"), exist_ok=True)
    open(os.path.join(R, "proc/sys/kernel/osrelease"), "w").write("7.0.0-42-generic\n")
    cache_deb("libfoo1", "0.9-1")                          # superseded: goes
    cache_deb("libfoo1", "1.0-1")                          # the installed version: stays
    cache_deb("editor-classic", "1.0-1")                   # installed version: stays
    cache_deb("libfoo1", "1.0-1")
    prog("install", "libfoo1")                             # makes a set (with the hard-linked 1.0-1)
    cache_deb("libfoo1", "1.1-1")                          # now installed
    cache_deb("libfoo1", "1.0-1")
    rc, d = js("clean", "--plan")
    kinds = {}
    for i in d["items"]:
        kinds.setdefault(i["kind"], []).append(i["name"])
    t.eq(kinds.get("kernel"), ["7.0.0-41-generic"], "kernels: running 42 and the newest other (43) stay", d["kernels"])
    t.eq(sorted(kinds.get("cache", [])), ["libfoo1_0.9-1_amd64.deb", "libfoo1_1.0-1_amd64.deb"],
         "cache: superseded versions go, installed versions stay")
    t.eq(kinds.get("autoremove"), ["oldlib"], "autoremove: its exact list")
    t.eq(kinds.get("set"), None, "the newest undoable set stays")
    t.ok(d["bytes"] == sum(i["bytes"] for i in d["items"]) and d["bytes"] > 50000 * 1024 * 3, "space freed, summed",
         d["bytes"])
    kern = [i for i in d["items"] if i["kind"] == "kernel"][0]
    t.eq(kern["packages"], ["linux-headers-7.0.0-41", "linux-image-7.0.0-41-generic", "linux-modules-7.0.0-41-generic"],
         "the kernel's packages")
    n = len(bus.polkit_calls())
    rc, rows, err = prog("clean")
    t.ok(rc == 3 and rows[-1]["unaccepted"]["remove"] == ["oldlib"] and rows[-1]["red"] == [["remove", "oldlib", "0.5-1"]],
         "clean with unneeded packages: confirm their list first", rows[-1:])
    t.eq(len(bus.polkit_calls()), n, "nothing asked, nothing removed before that")
    rc, rows, err = prog("clean", "--accept-remove", "oldlib,extra")
    t.eq(rc, 3, "an accepted list that is not exactly the list: confirm again")
    rc, rows, err = prog("clean", "--accept-remove", "oldlib")
    t.eq(rc, 0, "clean with the exact list accepted", rows[-2:])
    p = fx.pkgs()
    t.ok(p["linux-image-7.0.0-41-generic"]["installed"] is None and p["linux-image-7.0.0-42-generic"]["installed"] and
         p["linux-image-7.0.0-43-generic"]["installed"], "the old kernel purged, 42 (running) and 43 kept")
    t.eq(p["oldlib"]["installed"], None, "the unneeded package removed")
    left = sorted(os.listdir(os.path.join(R, "var/cache/apt/archives")))
    t.eq(left, ["editor-classic_1.0-1_amd64.deb", "libfoo1_1.1-1_amd64.deb"], "cache: only installed versions left",
         left)
    t.ok(rollback.ids(R), "the newest set (with its hard link) is still there and complete")
    st = rollback.read(rollback.ids(R)[-1], R)
    t.ok(os.path.isfile(os.path.join(rollback.set_dir(st["id"], R), "libfoo1_1.0-1_amd64.deb")),
         "deleting apt's copy did not touch the kept one")
    t.ok(rows[-1]["ok"] and rows[-1].get("tail") is not None, "done")
    rc, rows, err = prog("clean", "cache")
    t.ok(rc == 0 and rows[-1].get("nothing"), "nothing left in the cache to remove", rows[-1:])
    for bad, what in (({"kernels": ["linux-image-7.0.0-42-generic"]}, "the running kernel"),
                      ({"kernels": ["linux-image-7.0.0-43-generic"]}, "the newest fallback"),
                      ({"kernels": ["bash"]}, "a package that is not a kernel"),
                      ({"cache": ["../../etc/passwd"]}, "a path out of the cache"),
                      ({"sets": ["../x"]}, "a set id that is a path"), ({}, "nothing")):
        try:
            client.Client(bus.address).job("Clean", bad)
            e = None
        except client.ServiceError as ex:
            e = ex
        t.eq(e and e.kind, "Invalid", "Clean refuses %s" % what, e and e.message)
    t.ok(p["linux-image-7.0.0-42-generic"]["installed"], "the running kernel was never touched")
    shutil.rmtree(os.path.join(R, "proc"))
    fx.reset()


def s_clean_validates_first():
    """H-17: a kernel purge that fails its simulation leaves the update sets and apt's cache untouched (the helper
    checks the purge before it deletes anything), for both refusals: apt-get cannot plan it, or it would take other
    packages with it."""
    wipe_store()
    fx.reset()
    w = fx.world()
    for v in ("41", "42", "43"):
        w["packages"]["linux-image-7.0.0-%s-generic" % v] = fixture.pkg("7.0.0-%s.%s" % (v, v), "7.0.0-%s.%s" % (v, v),
                                                                         "kernel", isize=50000)
    fx._write(w)
    os.makedirs(os.path.join(R, "proc/sys/kernel"), exist_ok=True)
    open(os.path.join(R, "proc/sys/kernel/osrelease"), "w").write("7.0.0-42-generic\n")
    cache_deb("libfoo1", "1.0-1")
    prog("install", "libfoo1")                             # makes a set (with the hard-linked 1.0-1)
    old = cache_deb("libfoo1", "0.9-1")                    # superseded: offered for removal
    sets_ = rollback.ids(R)
    t.ok(sets_, "a set to keep exists before the refused Clean")
    kernel = "linux-image-7.0.0-41-generic"
    for how, change in (("would also remove another package", {"kernel-tool": fixture.pkg(
                            "1.0-1", "1.0-1", "utils", depends=[kernel])}),
                        ("apt-get cannot plan it", {kernel: dict(fixture.pkg("7.0.0-41.41", "7.0.0-41.41", "kernel"),
                                                                 essential=True)})):
        w = fx.world()
        w["packages"].update(change)
        fx._write(w)
        try:
            client.Client(bus.address).job("Clean", {"kernels": [kernel], "cache": [os.path.basename(old)],
                                                     "sets": list(sets_)})
            e = None
        except client.ServiceError as ex:
            e = ex
        t.ok(e is not None and e.kind == "Failed" and "nothing was removed" in e.message,
             "Clean refused: the purge %s" % how, e and (e.kind, e.message))
        t.eq(rollback.ids(R), sets_, "refused Clean (%s): every update set kept" % how)
        t.ok(all(os.path.isdir(rollback.set_dir(i, R)) for i in sets_),
             "refused Clean (%s): the set folders are still there" % how)
        t.ok(os.path.isfile(old), "refused Clean (%s): apt's cached file not deleted" % how)
        t.ok(fx.pkgs()[kernel]["installed"], "refused Clean (%s): the kernel stays installed" % how)
    shutil.rmtree(os.path.join(R, "proc"))
    fx.reset()


def s_info():
    info = client.Client(bus.address).info()
    t.ok(info["version"] == ih.VERSION and set(info["methods"]) >= {"Run", "Undo", "Clean", "SetAuto"},
         "GetInfo: the helper's version with the new methods", info)
    pol = open(os.path.join(REPO, "system/io.github.nfuaos.install.policy")).read()
    t.ok('id="%s"' % ih.ACTION_AUTO in pol and "<allow_active>auth_admin</allow_active>" in pol.split(ih.ACTION_AUTO)[1],
         "the auto action asks for the password every time")
    timer = open(os.path.join(REPO, "system/nfua-update.timer")).read()
    svc = open(os.path.join(REPO, "system/nfua-update.service")).read()
    t.ok("Persistent=true" in timer and "WantedBy=timers.target" in timer, "timer unit")
    t.ok("--auto-run" in svc and "unattended" not in svc.lower(), "the service runs the helper's --auto-run")


def s_wave_b1_engine():
    # P1-2: rollback.prepare() avoids apt-get download spam for prior versions missing from APT indices
    fx.reset()
    calls_before = len(fx.calls("apt-get"))
    plan_missing = {"install": [], "downgrade": [], "remove": [], "upgrade": [
        {"name": "libfoo1", "from": "0.9-missing", "version": "1.1-1", "arch": "amd64"},
        {"name": "foo-tools", "from": "0.9-missing", "version": "1.1-1", "arch": "amd64"},
    ]}
    installed = {"libfoo1": {"installed": "0.9-missing", "arch": "amd64"},
                 "foo-tools": {"installed": "0.9-missing", "arch": "amd64"}}
    prep = rollback.prepare(plan_missing, installed, "upgrade", [], os.getuid(), "manual", root=R, env=fx.env())
    try:
        calls_after = fx.calls("apt-get")[calls_before:]
        dl_calls = [c for c in calls_after if "download" in c["args"]]
        t.eq(dl_calls, [], "P1-2: no apt-get download spawned when prior versions are absent from apt-cache madison", dl_calls)
        t.eq(prep["missing"], ["libfoo1", "foo-tools"],
             "P1-2: missing prior versions recorded cleanly", prep)
    finally:
        rollback.delete(prep["id"], R)

    # Cached prior version still works without calling apt-get download
    cache_deb = fx.deb("libfoo1", "1.0-1")
    shutil.copy2(cache_deb, os.path.join(R, "var/cache/apt/archives/libfoo1_1.0-1_amd64.deb"))
    calls_before2 = len(fx.calls("apt-get"))
    plan_mix = {"install": [], "downgrade": [], "remove": [], "upgrade": [
        {"name": "libfoo1", "from": "1.0-1", "version": "1.1-1", "arch": "amd64"},
        {"name": "foo-tools", "from": "0.9-missing", "version": "1.1-1", "arch": "amd64"},
    ]}
    installed2 = {"libfoo1": {"installed": "1.0-1", "arch": "amd64"},
                  "foo-tools": {"installed": "0.9-missing", "arch": "amd64"}}
    prep2 = rollback.prepare(plan_mix, installed2, "upgrade", [], os.getuid(), "manual", root=R, env=fx.env())
    try:
        dl_calls2 = [c for c in fx.calls("apt-get")[calls_before2:] if "download" in c["args"]]
        t.eq(dl_calls2, [], "P1-2: cached deb picked up locally without apt-get download")
        t.ok(any(c["name"] == "libfoo1" and c.get("deb") for c in prep2["changes"]) and
             prep2["missing"] == ["foo-tools"],
             "P1-2: mixes cached deb + cleanly missing prior version", prep2)
    finally:
        rollback.delete(prep2["id"], R)

    # I-1: AutoRun.run_notify() off by default, notifies when enabled, respects 24h cooldown, never installs
    notices = []
    ar = ih.AutoRun(root=R, env=fx.env(NFUA_STANDIN_AS_ROOT="1"), metered=lambda: False,
                    notify=lambda title, body: notices.append((title, body)), seat=lambda: os.getuid())
    r_off = ar.run_notify(now=100000.0)
    t.eq((r_off["result"], notices), ("skipped", []), "I-1 helper: run_notify skipped when notify config off", r_off)

    cfg_p = os.path.join(R, autocfg.NOTIFY_CONF.lstrip("/"))
    os.makedirs(os.path.dirname(cfg_p), exist_ok=True)
    with open(cfg_p, "w") as f:
        json.dump({"enabled": True, "interval_hours": 24}, f)
    r_on = ar.run_notify(now=100000.0)
    t.eq((r_on["result"], notices[0][0]), ("waiting", "Security updates are available"),
         "I-1 helper: run_notify notifies on waiting security updates without installing", r_on)
    t.eq(fx.pkgs()["libfoo1"]["installed"], "1.0-1", "I-1 helper: run_notify installed nothing")

    r_cd = ar.run_notify(now=100500.0)
    t.eq((r_cd["result"], len(notices)), ("cooldown", 1), "I-1 helper: 24h cooldown avoids duplicate notice", r_cd)
    os.unlink(cfg_p)


try:
    for s in (s_info, s_auto_switch, s_auto_concurrent, s_auto_run, s_sets_undo, s_clean, s_clean_validates_first, s_wave_b1_engine):
        try:
            s()
        except Exception as ex:
            import traceback
            t.ok(False, "%s raised %r" % (s.__name__, ex), traceback.format_exc())
finally:
    bus.stop()
    fixture.remove(W)
sys.exit(t.finish())
