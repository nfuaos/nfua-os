"""Writing the Game Library's launch option into Steam (opt-in): only on stand-in Steam folders
under $W. Exact edits (every other byte kept; undo gives the original file back), every account,
chained with what is there and never twice, a text edited by hand, Steam running (refused / closed
with its own -shutdown / written when it has closed), backups and records, the gate and the fence,
and the real Steam files of this account left alone."""
import glob
import hashlib
import json
import os
import random
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_games import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402
import fixtures  # noqa: E402

W = os.environ["W"]


def real_files():
    """(path, size, mtime, sha) of this account's real localconfig files: read only, for the check
    at the end that nothing here wrote them."""
    import pwd
    home = pwd.getpwuid(os.getuid()).pw_dir
    out = []
    for f in sorted(glob.glob(os.path.join(home, ".steam", "steam", "userdata", "*", "config", "localconfig.vdf"))):
        try:
            with open(f, "rb") as fh:
                out.append((f, hashlib.sha256(fh.read()).hexdigest()))
        except OSError:
            pass
    return out


def real_marks():
    """When the live Game Library (the user's own clicks) or the real Steam last wrote: their own
    record file and Steam's pid file (read only)."""
    import pwd
    home = pwd.getpwuid(os.getuid()).pw_dir
    out = []
    for f in (os.path.join(home, ".local", "state", "nfua", "games", "steam-launch-options.json"),
              os.path.join(home, ".steam", "steam.pid")):
        try:
            out.append(os.stat(f).st_mtime_ns)
        except OSError:
            out.append(None)
    return out


REAL_BEFORE = real_files()
REAL_MARKS = real_marks()
P = fixtures.build(os.path.join(W, "lib-so"))
fixtures.apply(P)
from nfua_games import launch, library, profiles, steam, steamopts, store, vdf, vdfedit  # noqa: E402
from nfua_common import config  # noqa: E402

t = Checks("steamopts")
RUN = [sys.executable, os.path.join(HERE, "run.py")]
U1 = os.path.join(P["steam"], "userdata", "1", "config", "localconfig.vdf")
U2 = os.path.join(P["steam"], "userdata", "2", "config", "localconfig.vdf")
ORIG = {U1: open(U1, "rb").read(), U2: open(U2, "rb").read()}


def lo(path, appid):
    return vdf.get(vdf.load(path), "UserLocalConfigStore", "Software", "Valve", "Steam", "apps", appid, "LaunchOptions")


def cli(*args, env=None):
    e = dict(os.environ)
    e.update(env or {})
    return subprocess.run(RUN + list(args), capture_output=True, text=True, env=e, timeout=60)


def set_all(on):
    config.merge_write(store.settings_path(), {"steam_options_all": on})


def big_file():
    """A real-shaped localconfig (hundreds of apps, nested blocks, escapes, odd text)."""
    rnd = random.Random(7)
    apps = {}
    for i in range(400):
        aid = str(10 + i * 37)
        a = {"LastPlayed": str(1700000000 + rnd.randint(0, 9 ** 7)), "Playtime": str(rnd.randint(0, 99999))}
        if i % 3 == 0:
            a["cloud"] = {"last_sync_state": "synchronized", "quota_bytes": str(rnd.randint(0, 9 ** 9))}
        if i % 5 == 0:
            a["LaunchOptions"] = rnd.choice(["", "-novid", 'A=1 %command% -x "quoted"', "PROTON_LOG=1 %command%"])
        apps[aid] = a
    d = {"UserLocalConfigStore": {
        "Broadcast": {"Permissions": "1"}, "friends": {"PersonaName": "jdoe", "Ünïcödé": "名前 \\\\ \"x\""},
        "Software": {"Valve": {"Steam": {"SomeKey": "1", "apps": apps, "LastPlayedTimesSyncTime": "1"}}},
        "WebStorage": {"x": "y // not a comment"}}}
    return fixtures.kv(d).encode()


def exact_edits():
    raw = big_file()
    doc = vdfedit.Doc(raw)
    apps = doc.find("UserLocalConfigStore", "Software", "Valve", "Steam", "apps")
    t.ok(apps is not None and len(apps.items) == 400, "a real-shaped file is read (400 apps)")
    a0 = apps.block("10")                            # has LaunchOptions (i % 5 == 0)
    a1 = apps.block("47")                            # has none
    old0 = a0.value("LaunchOptions")
    doc.set_value(a0, "LaunchOptions", "/x/nfua-games --run " + old0)
    doc.set_value(a1, "LaunchOptions", 'say "hi" \\ there')
    nb = doc.add_block(apps, "999999")
    doc.set_value(nb, "LaunchOptions", "nfua-games --run %command%")
    new = doc.result()
    a, b = raw.decode().split("\n"), new.decode().split("\n")
    t.eq(len(b) - len(a), 5, "one key line and a 4-line block added, nothing else")
    changed = [x for x in b if x not in a]
    t.eq(len(changed), 4, "exactly the edited lines differ (two values, the new key, the new block's key)")
    d = vdf.loads(new.decode())
    ap = vdf.get(d, "UserLocalConfigStore", "Software", "Valve", "Steam", "apps")
    t.eq(ap["47"]["LaunchOptions"], 'say "hi" \\ there', "quotes and backslashes written escaped, read back the same")
    t.eq(ap["999999"], {"LaunchOptions": "nfua-games --run %command%"}, "a new app block")
    t.eq(len(ap), 401, "every other app still there")
    t.eq(vdf.get(d, "UserLocalConfigStore", "friends"), vdf.get(vdf.loads(raw.decode()), "UserLocalConfigStore", "friends"),
         "unicode and escaped text elsewhere untouched")
    line = [x for x in b if '"LaunchOptions"' in x and "say" in x][0]
    sib = [x for x in b if '"Playtime"' in x][0]
    t.eq(line[:len(line) - len(line.lstrip("\t"))], sib[:len(sib) - len(sib.lstrip("\t"))], "added key indented like its siblings")
    doc2 = vdfedit.Doc(new)
    apps2 = doc2.find("UserLocalConfigStore", "Software", "Valve", "Steam", "apps")
    doc2.set_value(apps2.block("10"), "LaunchOptions", old0)
    doc2.remove_key(apps2.block("47"), "LaunchOptions")
    doc2.remove_block(apps2, "999999")
    t.eq(doc2.result(), raw, "undo of all three: the file is byte for byte the original")
    t.eq(vdfedit.Doc(raw).result(), raw, "no edit: the same bytes")
    odd = b'"A"\n{\n\t"b"\t\t"1"\n\t"x"\t\t"\xff\xfe raw"\n}\n'
    d3 = vdfedit.Doc(odd)
    d3.set_value(d3.find("A"), "b", "2")
    t.eq(d3.result(), odd.replace(b'"1"', b'"2"'), "bytes that are not UTF-8 survive an edit")


def compose():
    t.eq(steamopts.compose(""), "nfua-games --run %command%", "empty -> the plain line")
    t.eq(steamopts.compose("/k/keep-game-settings %command%"), "nfua-games --run -- /k/keep-game-settings %command%",
         "another wrapper stays in the chain")
    t.eq(steamopts.compose("MANGOHUD=1 /k/keep %command%"), "MANGOHUD=1 nfua-games --run -- /k/keep %command%",
         "variables stay in front")
    t.eq(steamopts.compose("nfua-games --run %command%"), None, "never twice")
    t.eq(steamopts.compose("/h/.local/bin/nfua-games --run -- x %command%"), None, "... also with a full path")
    t.eq(steamopts.strip_ours("MANGOHUD=1 /h/bin/nfua-games --run -- /k/keep %command%"), "MANGOHUD=1 /k/keep %command%",
         "taking our part out of a hand-edited text")
    t.eq(steamopts.strip_ours("nfua-games --run %command% -novid"), "%command% -novid", "... plain line with arguments")


def plan_and_apply():
    pl = steamopts.plan()
    t.eq(pl["changes"], 0, "nothing chosen: nothing to write")
    set_all(True)
    pl = steamopts.plan()
    rows = {(a["account"], r["appid"]): r for a in pl["accounts"] for r in a["games"]}
    t.eq(sorted({a["account"] for a in pl["accounts"]}), ["1", "2"], "every Steam account")
    t.eq(rows[("2", "100")]["after"], "PROTON_LOG=1 nfua-games --run %command%", "plan: chained after the variables")
    t.eq(rows[("2", "200")]["before"], None, "plan: a game without launch options")
    t.eq(rows[("2", "300")]["action"], "already", "plan: a game that has it already is left alone")
    t.ok(("2", "3000000001") not in rows, "non-Steam shortcuts are not touched")
    t.eq(pl["changes"], 7, "seven changes over two accounts")
    r = cli("--steam-options", "--plan", env={"CLAUDECODE": "1"})
    t.eq((r.returncode, json.loads(r.stdout)["changes"]), (0, 7), "--plan works from a Claude session (read only)")
    r = cli("--steam-options", "--apply", env={"CLAUDECODE": "1"})
    t.eq(r.returncode, 1, "--apply from a Claude session: refused")
    t.eq((open(U1, "rb").read(), open(U2, "rb").read()), (ORIG[U1], ORIG[U2]), "... and nothing was written")
    res = steamopts.apply()
    t.eq(len(res["written"]), 7, "apply: seven changes")
    t.eq(lo(U2, "100"), "PROTON_LOG=1 nfua-games --run %command%", "account 2, game 100")
    t.eq(lo(U2, "200"), "nfua-games --run %command%", "account 2, game 200 (key added)")
    t.eq(lo(U2, "300"), "nfua-games --run %command%", "account 2, game 300 unchanged (had it)")
    t.eq(lo(U2, "400"), "nfua-games --run %command%", "account 2, game 400 (block added)")
    t.eq(lo(U1, "100"), "nfua-games --run %command%", "account 1 too")
    t.eq(vdf.get(vdf.load(U2), "UserLocalConfigStore", "SharedAuth", "token"), fixtures.SECRET, "the rest of the file is kept")
    bk = sorted(os.listdir(steamopts.backup_dir()))
    t.ok("1-localconfig.original.vdf" in bk and "2-localconfig.original.vdf" in bk, "a backup of each file before the first write")
    t.eq(open(os.path.join(steamopts.backup_dir(), "2-localconfig.original.vdf"), "rb").read(), ORIG[U2], "... the original bytes")
    recs = steamopts.records()
    t.eq(recs["2:100"]["old"], "PROTON_LOG=1 %command%", "the old text of each game is recorded")
    lib = library.scan()
    t.ok(launch.has_wrapper(library.find(lib, "steam:100")), "the library reads the new launch option")
    before = (open(U1, "rb").read(), open(U2, "rb").read())
    res = steamopts.apply()
    t.eq(res["written"], [], "apply again: nothing (never twice)")
    t.eq((open(U1, "rb").read(), open(U2, "rb").read()), before, "... the files are not even rewritten")
    # a new game installed later gets it at the next apply
    fixtures.manifest(P["steam"], "500", "Omega Late", "Omega", last=0)
    res = steamopts.apply()
    t.eq(sorted((w["account"], w["appid"]) for w in res["written"]), [("1", "500"), ("2", "500")],
         "a newly installed game gets it at the next apply")
    # undo all: byte for byte
    os.remove(os.path.join(P["steam"], "steamapps", "appmanifest_500.acf"))
    r = cli("--steam-options", "--undo", "all")
    t.eq(r.returncode, 0, "--undo all")
    t.eq(store.settings()["steam_options_all"], False, "... turns the all-games setting off")
    t.eq(steamopts.records(), {}, "... no records left")
    t.eq(lo(U2, "500"), None, "a game that is gone keeps no line (its block removed)")
    t.eq((open(U1, "rb").read(), open(U2, "rb").read()), (ORIG[U1], ORIG[U2]),
         "after undo both files are byte for byte the originals")


def per_game_and_hand_edit():
    profiles.set_fields("steam:100", {"steam_option": "on"})
    res = steamopts.apply()
    t.eq(sorted((w["account"], w["appid"]) for w in res["written"]), [("1", "100"), ("2", "100")],
         "one game ticked: only that game, in every account")
    # the user edits the text by hand afterwards (adds a variable in front)
    raw = open(U2, "rb").read()
    doc = vdfedit.Doc(raw)
    app = doc.find("UserLocalConfigStore", "Software", "Valve", "Steam", "apps", "100")
    doc.set_value(app, "LaunchOptions", "MANGOHUD=1 PROTON_LOG=1 nfua-games --run %command%")
    open(U2, "wb").write(doc.result())
    r = cli("--steam-options", "--undo", "steam:100")
    t.eq(r.returncode, 0, "--undo GAME")
    t.eq(lo(U2, "100"), "MANGOHUD=1 PROTON_LOG=1 %command%", "a hand-edited text: only our part is taken out")
    t.eq(lo(U1, "100"), None, "the other account: the key the Game Library added is gone again")
    t.eq(profiles.get("steam:100")["steam_option"], "off", "--undo GAME unticks the game")
    set_all(True)
    pl = steamopts.plan()
    t.ok(not any(r["appid"] == "100" for a in pl["accounts"] for r in a["games"] if r["action"] == "set"),
         "a game unticked on its own (after 'all' was on) stays out")
    set_all(False)
    r = cli("--steam-options", "--all", "on")
    t.eq(r.returncode, 0, "--all on")
    t.eq(profiles.get("steam:100")["steam_option"], "default", "turning 'all games' on clears the games' own choices")
    t.eq(lo(U1, "100"), "nfua-games --run %command%", "... so it means all games")
    r = cli("--steam-options", "--all", "off")
    t.eq(r.returncode, 0, "--all off undoes them")
    t.eq(lo(U2, "100"), "MANGOHUD=1 PROTON_LOG=1 %command%", "... back to the user's own text")


def steam_running():
    start = (open(U1, "rb").read(), open(U2, "rb").read())      # 100 keeps the user's hand edit from before
    profiles.set_fields("steam:200", {"steam_option": "on"})
    fake = fixtures.fake_steam(P)
    t.ok(steam.steam_running(), "a running Steam is seen")
    t.ok(steamopts.plan()["steam_running"], "plan says Steam runs")
    t.raises(launch.Refused, lambda: steamopts.apply(), "Steam running: apply refused")
    t.eq((open(U1, "rb").read(), open(U2, "rb").read()), start, "... nothing written")
    fixtures.clear_calls(P)
    res = steamopts.apply(close=True)
    fake.wait(timeout=5)
    t.ok("steam -shutdown" in fixtures.calls(P), "Steam closed with its own -shutdown (never killed)")
    t.ok(res["steam_closed"] and len(res["written"]) == 2, "then written")
    t.eq(lo(U2, "200"), "nfua-games --run %command%", "game 200 set")
    t.ok(not res["steam_reopened"], "not opened again unless asked")
    # closing Steam is refused while a Steam game runs (it would end the game)
    profiles.set_fields("steam:200", {"steam_option": "off"})
    fake = fixtures.fake_steam(P)
    game = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "AppId=200",
                             os.environ["NFUA_GAMES_APPID_MARKER"]], start_new_session=True)
    time.sleep(0.3)
    t.raises(steamopts.GameRunning, lambda: steamopts.apply(close=True), "a Steam game runs: Steam is not closed")
    game.terminate()
    game.wait(timeout=5)
    # the watcher: written right after Steam has closed
    r = cli("--steam-options", "--apply", "--when-closed")
    t.ok(r.returncode == 0 and json.loads(r.stdout).get("waiting"), "--when-closed with Steam running: the watcher starts")
    calls = [json.loads(l) for l in open(os.environ["NFUA_COMMON_RESTART_TEST"])]
    st = [c for c in calls if c["op"] == "start"]
    t.ok(st and st[-1]["unit"] == "nfua-games-watch" and st[-1]["fixed"] and
         st[-1]["description"] == "Game Library (Steam watcher)", "... as the user unit nfua-games-watch (fixed name, plain description)")
    t.ok(any(c["op"] == "stop" and c["unit"] == "nfua-games-watch" for c in calls),
         "... the old unit and its numbered leftovers are stopped first (the library's helper)")
    t.ok(all("-" not in c["unit"].replace("nfua-games-watch", "") for c in calls), "... never a numbered name")
    time.sleep(1.0)
    t.eq(lo(U2, "200"), "nfua-games --run %command%", "... nothing written while Steam runs")
    r2 = cli("--steam-options", "--apply", "--when-closed")
    fake.terminate()
    fake.wait(timeout=5)
    end = time.monotonic() + 15
    while time.monotonic() < end and lo(U2, "200") is not None:
        time.sleep(0.1)
    t.eq(lo(U2, "200"), None, "... and written (here: undone) right after Steam has closed")
    t.eq(r2.returncode, 0, "a second request while one waits is fine (one watcher)")
    profiles.set_fields("steam:200", {"steam_option": "default"})
    end = time.monotonic() + 10
    while time.monotonic() < end and watcher_running():
        time.sleep(0.1)
    t.ok(not watcher_running(), "the watcher ends by itself when nothing is enabled any more")
    t.eq((open(U1, "rb").read(), open(U2, "rb").read()), start, "back to the files as they were before this part")


def hand_made():
    """A line the user put into Steam by hand: left alone unless the game is switched off here."""
    start = open(U2, "rb").read()
    t.eq(lo(U2, "300"), "nfua-games --run %command%", "game 300 has the line from the user's own hand")
    t.eq(steamopts.plan()["changes"], 0, "not chosen here: left alone")
    r = cli("--steam-options", "--undo", "steam:300")
    t.eq(r.returncode, 0, "switched off here")
    t.eq(lo(U2, "300"), "%command%", "... only the Game Library's part is taken out")
    profiles.set_fields("steam:300", {"steam_option": "on"})
    steamopts.apply()
    t.eq(lo(U2, "300"), "nfua-games --run %command%", "switched on again")
    raw = open(U2, "rb").read()
    doc = vdfedit.Doc(raw)
    doc.set_value(doc.find("UserLocalConfigStore", "Software", "Valve", "Steam", "apps", "300"), "LaunchOptions",
                  "nfua-games --run %command%")
    open(U2, "wb").write(doc.result())
    profiles.set_fields("steam:300", {"steam_option": "default"})
    steamopts._save_records({k: v for k, v in steamopts.records().items() if not k.endswith(":300")})
    t.eq(open(U2, "rb").read(), start, "back as the user had it")


def watcher_running():
    import fcntl
    lf = os.path.join(steamopts.paths.runtime_dir("games", create=True), "steam-watch.lock")
    fd = os.open(lf, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


def automatic():
    """The automatic setup: a resident watcher that sets up new games right after Steam exits and
    while Steam is closed, with no polling (Steam's start seen through its pid file)."""
    start = (open(U1, "rb").read(), open(U2, "rb").read())
    piddir = os.environ["NFUA_GAMES_STEAM_PIDDIR"]
    r = cli("--steam-options", "--all", "on")
    t.eq(r.returncode, 0, "automatic setup on (--all on)")
    w = subprocess.Popen(RUN + ["--steam-watch"], env=dict(os.environ), start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.0)
    t.ok(watcher_running() and w.poll() is None, "the watcher runs (Steam closed: waits for Steam to start)")
    fake = fixtures.fake_steam(P)
    with open(os.path.join(piddir, "steam.pid"), "w") as f:
        f.write(str(fake.pid))
    time.sleep(0.8)
    fixtures.manifest(P["steam"], "600", "Sigma New", "Sigma", last=0)        # installed while Steam runs
    time.sleep(0.5)
    t.eq(lo(U2, "600"), None, "a game installed while Steam runs: not written yet")
    t0 = time.monotonic()
    fake.terminate()
    fake.wait(timeout=5)
    while time.monotonic() - t0 < 10 and lo(U2, "600") is None:
        time.sleep(0.1)
    t.eq(lo(U2, "600"), "nfua-games --run %command%", "... set up right after Steam exited (%.1f s)" % (time.monotonic() - t0))
    st = open("/proc/%d/stat" % w.pid).read().split(")")[-1].split()
    t.eq(st[0], "S", "the watcher sleeps (no busy loop) while waiting for Steam")
    utime = int(st[11]) + int(st[12])
    time.sleep(2.0)
    st = open("/proc/%d/stat" % w.pid).read().split(")")[-1].split()
    t.ok(int(st[11]) + int(st[12]) - utime <= 2, "... and uses no CPU meanwhile")
    os.remove(os.path.join(P["steam"], "steamapps", "appmanifest_600.acf"))
    cli("--steam-options", "--undo", "all")                      # wakes the watcher: nothing enabled -> it ends
    try:
        w.wait(timeout=10)
    except subprocess.TimeoutExpired:
        w.terminate()
        w.wait(timeout=5)
    t.ok(w.returncode is not None and not watcher_running(), "the watcher ends when the setup is off")
    t.eq((open(U1, "rb").read(), open(U2, "rb").read()), start, "undo: the files are as before")
    # --status / --stop
    cli("--steam-options", "--all", "on")
    w = subprocess.Popen(RUN + ["--steam-watch"], env=dict(os.environ), start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.monotonic() + 5
    while time.monotonic() < end and not watcher_running():
        time.sleep(0.05)
    st = json.loads(cli("--steam-watch", "--status").stdout)
    t.eq((st["running"], st["pid"], st["enabled"]), (True, w.pid, True), "--steam-watch --status: running, its pid")
    t.eq(cli("--steam-watch", "--stop", env={"CLAUDECODE": "1"}).returncode, 1, "--stop from a Claude session: refused")
    t0 = time.monotonic()
    r = cli("--steam-watch", "--stop")
    t.ok(r.returncode == 0 and json.loads(r.stdout)["stopped"], "--steam-watch --stop (SIGTERM to its own pid)")
    w.wait(timeout=5)
    t.ok(time.monotonic() - t0 < 3, "... gone at once")
    st = json.loads(cli("--steam-watch", "--status").stdout)
    t.eq(st["running"], False, "--status: not running")
    cli("--steam-options", "--undo", "all")
    r = cli("--steam-watch", env={"CLAUDECODE": "1"})
    t.eq(r.returncode, 0, "--steam-watch with the setup off: ends at once (also from a Claude session)")
    r = cli("--steam-watch", "--start")
    t.eq((r.returncode, r.stdout.strip()), (0, ""), "--steam-watch --start with the setup off: nothing")
    cli("--steam-options", "--all", "on")
    open(os.environ["NFUA_COMMON_RESTART_TEST"], "w").close()
    r = cli("--steam-watch", "--start")
    t.ok(r.returncode == 0 and json.loads(r.stdout) == {"started": True, "unit": "nfua-games-watch"},
         "--steam-watch --start (the sign-in step): the unit nfua-games-watch")
    end = time.monotonic() + 5
    while time.monotonic() < end and not watcher_running():
        time.sleep(0.05)
    r = cli("--steam-watch", "--start")
    t.ok(json.loads(r.stdout)["started"] is False, "... a second start while it runs: nothing")
    t.eq(cli("--steam-watch", "--start", env={"CLAUDECODE": "1"}).returncode, 1, "--start from a Claude session: refused")
    e = dict(os.environ)
    e.pop("NFUA_COMMON_RESTART_TEST")
    cli("--steam-watch", "--stop")
    r = subprocess.run(RUN + ["--steam-watch", "--start"], capture_output=True, text=True, env=e, timeout=30)
    t.ok(r.returncode == 1 and "RESTART_TEST" in r.stderr, "in a test without the helper's test mode: no unit at all")
    cli("--steam-options", "--undo", "all")
    cli("--steam-options", "--all", "on")
    r = cli("--steam-watch", env={"CLAUDECODE": "1"})
    t.eq(r.returncode, 1, "--steam-watch with the setup on, from a Claude session: refused")
    cli("--steam-options", "--undo", "all")


def steam_busy_and_downloads():
    """R23: active Steam download detection (StateUpdateRunning=256, excludes paused=512 /
    uninstalling=2048 / queued=4|2), steam_busy() with lib= and Steam-not-running guard."""
    t.eq(steam.active_downloads(), [], "no active downloads in clean stand-in Steam")
    acf_dl = os.path.join(P["steam"], "steamapps", "appmanifest_620.acf")
    acf_run = os.path.join(P["steam"], "steamapps", "appmanifest_623.acf")
    acf_paused = os.path.join(P["steam"], "steamapps", "appmanifest_621.acf")
    acf_uninst = os.path.join(P["steam"], "steamapps", "appmanifest_624.acf")
    acf_queued = os.path.join(P["steam"], "steamapps", "appmanifest_622.acf")
    try:
        fixtures.write(acf_dl, fixtures.kv({"AppState": {
            "appid": "620", "name": "Active Download Game", "StateFlags": "1026",
            "BytesToDownload": "1000000", "BytesDownloaded": "250000", "installdir": "ActiveDl",
        }}))
        fixtures.write(acf_run, fixtures.kv({"AppState": {
            "appid": "623", "name": "Update Running Game", "StateFlags": "256",
            "installdir": "UpRun",
        }}))
        fixtures.write(acf_paused, fixtures.kv({"AppState": {
            "appid": "621", "name": "Paused Download Game", "StateFlags": str(1024 | 512),
            "BytesToDownload": "1000000", "BytesDownloaded": "100000", "installdir": "PausedDl",
        }}))
        fixtures.write(acf_uninst, fixtures.kv({"AppState": {
            "appid": "624", "name": "Uninstalling Game", "StateFlags": str(1024 | 2048),
            "BytesToDownload": "1000000", "BytesDownloaded": "0", "installdir": "Uninst",
        }}))
        fixtures.write(acf_queued, fixtures.kv({"AppState": {
            "appid": "622", "name": "Queued Update Game", "StateFlags": str(4 | 2),
            "installdir": "QueuedUp",
        }}))
        dls = steam.active_downloads()
        t.eq(dls, [("620", "Active Download Game"), ("623", "Update Running Game")],
             "active_downloads detects 1026 + StateUpdateRunning(256) and ignores paused(512)/uninstalling(2048)/queued")
        lib_now = library.scan()
        # Bug 2: when Steam is NOT running, steam_busy() returns empty even with manifests on disk
        busy_stopped = steamopts.steam_busy(lib=lib_now, exclude_appid="200")
        t.eq(busy_stopped, {"running": [], "downloads": []},
             "steam_busy returns empty when Steam is not running")
        # Now with Steam running: paused(512) must NOT be re-added from lib['games'] installing flag
        profiles.set_fields("steam:200", {"steam_option": "on"})
        fake = fixtures.fake_steam(P)
        game = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "AppId=100",
                                 os.environ["NFUA_GAMES_APPID_MARKER"]], start_new_session=True)
        try:
            time.sleep(0.3)
            busy = steamopts.steam_busy(lib=lib_now, exclude_appid="200")
            t.eq(busy["downloads"], [("620", "Active Download Game"), ("623", "Update Running Game")],
                 "steam_busy(lib=...) reports active downloads and still excludes paused(1024|512) and uninstalling(2048)")
            t.eq([a for a, _n in busy["running"]], ["100"], "steam_busy detects running game 100 while Steam runs")
            busy_ex = steamopts.steam_busy(lib=lib_now, exclude_appid="620")
            t.eq(busy_ex["downloads"], [("623", "Update Running Game")], "exclude_appid skips the target app itself")
            t.raises(steamopts.GameRunning, lambda: steamopts.apply(close=True),
                     "default apply(close=True) still refuses while a Steam game runs")
            fixtures.clear_calls(P)
            res = steamopts.apply(close=True, allow_running=True)
            fake.wait(timeout=5)
            t.ok(res["steam_closed"] and "steam -shutdown" in fixtures.calls(P),
                 "apply(close=True, allow_running=True) shuts down Steam cleanly after explicit confirmation")
            t.eq(lo(U2, "200"), "nfua-games --run %command%", "... and writes pending VDF")
        finally:
            if fake.poll() is None:
                fake.terminate()
                fake.wait(timeout=5)
            game.terminate()
            game.wait(timeout=5)
            profiles.set_fields("steam:200", {"steam_option": "default"})
            steamopts.apply()
    finally:
        for p in (acf_dl, acf_run, acf_paused, acf_uninst, acf_queued):
            if os.path.exists(p):
                os.remove(p)


def watch_lock_and_toctou():
    """Bug 4a: _ApplyLock serializes concurrent VDF passes and _watch_apply_locked() re-checks
    steam.steam_running() inside the lock to prevent TOCTOU writes after Steam restarts."""
    import threading
    # 1. _ApplyLock serializes two threads
    events = []
    acquired = threading.Event()
    release = threading.Event()

    def holder():
        with steamopts._ApplyLock():
            events.append("t1-enter")
            acquired.set()
            release.wait(timeout=5)
            events.append("t1-exit")

    def waiter():
        acquired.wait(timeout=5)
        with steamopts._ApplyLock():
            events.append("t2-enter")

    th1 = threading.Thread(target=holder)
    th2 = threading.Thread(target=waiter)
    th1.start()
    th2.start()
    acquired.wait(timeout=5)
    time.sleep(0.15)
    t.eq(events, ["t1-enter"], "_ApplyLock blocks second waiter while held")
    release.set()
    th1.join(timeout=5)
    th2.join(timeout=5)
    t.eq(events, ["t1-enter", "t1-exit", "t2-enter"], "_ApplyLock serializes access strictly")

    # 2. TOCTOU: Steam starts while _watch_apply_locked() is waiting on _ApplyLock -> writes nothing
    profiles.set_fields("steam:200", {"steam_option": "on"})
    t.eq(lo(U2, "200"), None, "precondition: game 200 has no LaunchOptions yet")
    lock_ready = threading.Event()
    lock_drop = threading.Event()
    out = []

    def hold_then_release():
        with steamopts._ApplyLock():
            lock_ready.set()
            lock_drop.wait(timeout=5)

    def run_watch_pass():
        out.append(steamopts._watch_apply_locked())

    h = threading.Thread(target=hold_then_release)
    h.start()
    lock_ready.wait(timeout=5)
    w_th = threading.Thread(target=run_watch_pass)
    w_th.start()
    time.sleep(0.1)
    fake = fixtures.fake_steam(P)
    try:
        t.ok(steam.steam_running(), "fake Steam started while _watch_apply_locked waits on _ApplyLock")
        lock_drop.set()
        h.join(timeout=5)
        w_th.join(timeout=5)
        t.eq(out, [None], "_watch_apply_locked returns None when Steam started before lock was acquired")
        t.eq(lo(U2, "200"), None, "... and writes nothing while Steam runs (no TOCTOU race)")
    finally:
        fake.terminate()
        fake.wait(timeout=5)
        profiles.set_fields("steam:200", {"steam_option": "default"})
        steamopts.apply()


def fence():
    real = REAL_BEFORE[0][0] if REAL_BEFORE else "/nonexistent/userdata/1/config/localconfig.vdf"
    t.raises(launch.Refused, lambda: steamopts._gate_write(real), "in a test, a real Steam file is never written")
    t.raises(launch.Refused, lambda: steamopts._gate_write(os.path.join(os.path.dirname(W), "x.vdf")),
             "nor any file outside the fence")


def real_untouched():
    after = real_files()
    same = after == REAL_BEFORE
    if not same:
        # the real Steam saves this file while it runs, and the user may use the live Game Library
        # meanwhile; a change is accepted only when one of those two wrote during the test
        real_steam = False
        for p in os.listdir("/proc"):
            if p.isdigit():
                try:
                    with open("/proc/%s/comm" % p) as f:
                        real_steam = real_steam or f.read().strip() == "steam"
                except OSError:
                    pass
        marks = real_marks()
        live_app, steam_started = marks[0] != REAL_MARKS[0], marks[1] != REAL_MARKS[1]
        t.ok(real_steam or live_app or steam_started,
             "the real localconfig.vdf changed during the test: by the real Steam (running %s, started %s) or the "
             "live Game Library (%s), never by the test" % (real_steam, steam_started, live_app))
    else:
        t.ok(True, "the real localconfig.vdf files are unchanged (%d)" % len(after))


for fn in (exact_edits, compose, plan_and_apply, per_game_and_hand_edit, steam_running, automatic, hand_made,
           steam_busy_and_downloads, watch_lock_and_toctou, fence, real_untouched):
    t.section(fn)
sys.exit(t.finish())
