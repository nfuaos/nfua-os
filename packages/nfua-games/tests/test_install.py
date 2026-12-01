"""Adding games from setup files, step 2: the steps for real, on stand-ins only. A stand-in
compatibility tool acts out tiny fake Inno / Nullsoft / MSI / own-window setups (the payload in
each synthetic file says which files it makes), stand-in bwrap and gio trash; the Games folder,
HOME and Steam are throwaway trees under $W. Never a real setup, never the real ~/Games."""
import json
import os
import signal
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
import pebuild as B  # noqa: E402

W = os.environ["W"]
P = fixtures.build(os.path.join(W, "lib-i"))
fixtures.apply(P)
HOME = os.path.expanduser("~")
GAMES = os.environ["NFUA_GAMES_DIR"]
CALLS = P["calls"]
STANDIN = os.path.join(HERE, "tests", "standin_setup.py")
FILES = os.path.join(W, "files")
os.makedirs(FILES, exist_ok=True)


def wrapper(path, which):
    fixtures.write(path, "#!/bin/sh\nNFUA_STANDIN_ARGV0=\"$0\" exec %s '%s' %s \"$@\"\n" % (sys.executable, STANDIN,
                                                                                          which), 0o755)


TOOL = os.path.join(P["steam"], "compatibilitytools.d", "GE-Proton10-99")
fixtures.write(os.path.join(TOOL, "compatibilitytool.vdf"), fixtures.kv({"compatibilitytools": {"compat_tools": {
    "GE-Proton10-99": {"install_path": ".", "display_name": "GE-Proton10-99", "from_oslist": "windows",
                       "to_oslist": "linux"}}}}))
wrapper(os.path.join(TOOL, "proton"), "proton")
wrapper(os.path.join(P["bin"], "bwrap"), "bwrap")
wrapper(os.path.join(P["bin"], "gio"), "gio")
os.makedirs(os.path.join(HOME, "Desktop"), exist_ok=True)
os.makedirs(os.path.join(HOME, "Downloads"), exist_ok=True)

from nfua_games import local, wow64  # noqa: E402
from nfua_games.setup import job, pick, plan, write  # noqa: E402

t = Checks("install-steps")
RUN = [sys.executable, os.path.join(HERE, "run.py")]


def cli(*args, env=None, timeout=90):
    e = dict(os.environ)
    if env:
        e.update(env)
    return subprocess.run(RUN + list(args), capture_output=True, text=True, env=e, timeout=timeout)


def calls(prog=None):
    out = []
    try:
        with open(CALLS, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("{"):
                    d = json.loads(line)
                    if prog is None or d.get("prog") == prog:
                        out.append(d)
    except OSError:
        pass
    return out


def reset_calls():
    open(CALLS, "w").close()


def exe(bits=32, product=None, pad=0, icon=True, console=False):
    return {"pe": {"bits": bits, "version": {"ProductName": product} if product else None, "pad": pad,
                   "icon": icon, "console": console}}


def setup_file(name, kind, files, folder=None, **extra):
    over = {"inno": B.INNO_OVERLAY, "gog": B.INNO_OVERLAY, "nsis": B.NSIS_OVERLAY, "own": b""}.get(kind, b"")
    pl = dict(extra, files=files)
    version = {"ProductName": extra.pop("product", None) or name}
    if kind == "gog":
        version["CompanyName"] = "GOG.com"
    if kind == "msi":
        data = B.msi({3: version["ProductName"], 4: "Test Maker"}) + B.payload(pl)
    else:
        data = B.pe(32, version, overlay=over + B.payload(pl))
    fname = {"own": "%s_setup.exe", "msi": "%s.msi"}.get(kind, "setup_%s.exe") % name.lower().replace(" ", "_")
    os.makedirs(folder or FILES, exist_ok=True)
    return B.write(os.path.join(folder or FILES, fname), data)


def games_now():
    return {g["id"]: g for g in local.folder_games()}


def listing(d):
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


# -------------------------------------------------------------------------------- picker
def test_picker():
    root = os.path.join(W, "pick")
    gd, pfx = os.path.join(root, "game"), os.path.join(root, "prefix")
    os.makedirs(os.path.join(pfx, "pfx", "drive_c", "windows"), exist_ok=True)
    B.write(os.path.join(pfx, "pfx", "drive_c", "windows", "notepad.exe"), B.pe(64, None))
    os.makedirs(gd, exist_ok=True)
    B.write(os.path.join(gd, "old.exe"), B.pe(64, {"ProductName": "Old"}))
    before = pick.snapshot(gd, pfx)
    t.eq(sorted(os.path.basename(p) for p in before), ["old.exe"], "snapshot: drive C's system folder left out")
    from standin_setup import make_files
    make_files(gd, {
        "Rho Racer.exe": exe(64, "Rho Racer", pad=900000),
        "Rho Racer_Data": {"dir": True},
        "unins000.exe": exe(32, pad=2000000),
        "_CommonRedist/vcredist_x64.exe": exe(64, pad=3000000),
        "CrashReporter.exe": exe(64, pad=50000),
        "RhoLauncher.exe": exe(64, "Rho Racer", pad=1500000),
        "tools/server.exe": exe(64, console=True, pad=4000000),
        "UnityCrashHandler64.exe": exe(64),
        "readme.txt": "x"})
    c = pick.candidates(before, gd, pfx, "Rho Racer")
    names = [os.path.basename(x["path"]) for x in c]
    t.eq(names[0], "Rho Racer.exe", "Unity game next to its _Data folder wins over a bigger launcher", names)
    for bad in ("unins000.exe", "vcredist_x64.exe", "CrashReporter.exe", "UnityCrashHandler64.exe", "old.exe"):
        t.ok(bad not in names, "%s left out" % bad, names)
    t.ok(names.index("RhoLauncher.exe") < names.index("server.exe"), "a console server ranks last", names)
    t.eq(c[0]["arch"], "64-bit", "candidate facts: 32 / 64-bit")
    t.ok(c[0]["product"] == "Rho Racer" and c[0]["size"] > 900000, "candidate facts: product and size")
    root2 = os.path.join(W, "pick2")
    gd2 = os.path.join(root2, "game")
    make_files(gd2, {"Sigma.exe": exe(64, "Sigma", pad=100000),
                     "Sigma/Binaries/Win64/Sigma-Win64-Shipping.exe": exe(64, "Sigma", pad=900000)})
    c = pick.candidates(set(), gd2, "", "Sigma")
    t.eq(len(c), 2, "two candidates for a typical Unreal game")
    t.ok(all(x["score"] > 0 for x in c), "both are fair choices", c)
    t.eq(pick.candidates(set(), os.path.join(W, "nothing"), "", "X"), [], "no folder -> no candidates")


# ---------------------------------------------------------------------------- full installs
def test_inno():
    reset_calls()
    f = setup_file("Max Payne 2", "gog", {
        "MaxPayne2.exe": exe(32, "Max Payne 2", pad=600000),
        "MaxPayne2Config.exe": exe(32, "Max Payne 2 Setup Tool", pad=100000),
        "unins000.exe": exe(32, pad=900000),
        "_CommonRedist/vcredist_x86.exe": exe(32, pad=900000),
        "readme.txt": "hello"}, os.path.join(W, "local-files"))
    r = cli("--setup", f)
    t.eq(r.returncode, 0, "GOG setup: done", r.stderr[-500:])
    folder = os.path.join(GAMES, "Max Payne 2")
    t.ok(os.path.isfile(os.path.join(folder, "game", "MaxPayne2.exe")), "the setup's files are in game/")
    t.ok(os.path.isdir(os.path.join(folder, "prefix", "pfx", "drive_c")), "own prefix in prefix/")
    pr = calls("proton")
    t.eq([c["args"][1] for c in pr], ["wineboot", f], "prefix first, then the setup")
    t.ok(all(c["tool"] == "GE-Proton10-99" for c in pr), "through the newest GE-Proton", [c["tool"] for c in pr])
    t.ok(all(c["compat"] == os.path.join(folder, "prefix") for c in pr), "STEAM_COMPAT_DATA_PATH = prefix/")
    t.ok("/VERYSILENT" in pr[1]["args"] and "/DIR=Z:" + os.path.join(folder, "game").replace("/", "\\")
         in pr[1]["args"], "quiet into game/", pr[1]["args"])
    t.eq(calls("bwrap"), [], "a local file: no sandbox")
    launch_sh = os.path.join(folder, "launch.sh")
    text = open(launch_sh).read()
    t.ok(os.access(launch_sh, os.X_OK), "launch.sh is executable")
    t.ok('GAME_EXE="$DIR"/game/MaxPayne2.exe' in text, "launch.sh starts the game (not the config tool)")
    t.ok(os.path.join(TOOL, "proton") in text, "launch.sh names the chosen tool")
    t.ok("bwrap" not in text, "no sandbox line")
    t.eq(open(os.path.join(folder, "icon.png"), "rb").read()[:8], b"\x89PNG\r\n\x1a\n", "icon.png from the program")
    rec = write.read_record(folder)
    t.eq((rec["state"], rec["game_id"], rec["exe"]), ("done", "local:max-payne-2",
                                                       os.path.join(folder, "game", "MaxPayne2.exe")), "record: done")
    log = open(os.path.join(folder, "install.log")).read()
    t.ok("setup: done" in log and "wineboot: prefix ready" in log, "install.log has the programs' lines")
    desk = os.path.join(HOME, "Desktop", "nfua-game-max-payne-2.desktop")
    menu = os.path.join(HOME, ".local", "share", "applications", "nfua-game-max-payne-2.desktop")
    t.ok(os.path.isfile(desk) and os.path.isfile(menu), "desktop shortcut + menu entry")
    e = local.parse_desktop(menu)
    t.eq(e.get("Exec"), "nfua-games --play local:max-payne-2", "the shortcut starts it through the Game Library")
    t.eq(e.get("Icon"), os.path.join(folder, "icon.png"), "the shortcut uses icon.png")
    t.ok("Game" in e.get("Categories", ""), "menu entry in Games")
    g = games_now().get("local:max-payne-2")
    t.ok(g is not None, "the game is in the library at once (folder of ~/Games)")
    if g:
        t.eq((g["launcher"], g["prefix"], g["tool"]), (launch_sh, os.path.join(folder, "prefix", "pfx"),
                                                       "GE-Proton10-99"), "library: launcher, prefix, tool")
        t.eq(wow64.main_exe(g), os.path.join(folder, "game", "MaxPayne2.exe"), "library: the game's program")
    reset_calls()
    r = subprocess.run(["bash", launch_sh, "-windowed"], capture_output=True, text=True, timeout=30,
                       env=dict(os.environ, MANGOHUD="0"))
    pr = calls("proton")
    t.ok(r.returncode == 0 and pr and pr[0]["args"] == ["run", os.path.join(folder, "game", "MaxPayne2.exe"),
                                                       "-windowed"], "launch.sh runs the game with its arguments",
         (r.stderr, pr))
    if pr:
        t.eq((pr[0]["cwd"], pr[0]["compat"], pr[0]["mangohud"]),
             (os.path.join(folder, "game"), os.path.join(folder, "prefix"), "0"),
             "launch.sh: game folder, prefix, a variable set before it wins")


def test_nsis_msi_own():
    reset_calls()
    f = setup_file("Tau Rally", "nsis", {"bin/TauRally.exe": exe(64, "Tau Rally", pad=500000),
                                         "uninstall.exe": exe(32, pad=900000)}, os.path.join(W, "f2"))
    r = cli("--setup", f, "--no-desktop")
    t.eq(r.returncode, 0, "Nullsoft setup: done", r.stderr[-400:])
    pr = calls("proton")
    t.eq(pr[-1]["args"][-2:], ["/S", "/D=Z:" + os.path.join(GAMES, "Tau Rally", "game").replace("/", "\\")],
         "Nullsoft: /S /D= last")
    rec = write.read_record(os.path.join(GAMES, "Tau Rally"))
    t.eq(rec["exe"], os.path.join(GAMES, "Tau Rally", "game", "bin", "TauRally.exe"), "Nullsoft: the game found")
    t.eq([os.path.dirname(s) for s in rec["shortcuts"]], [os.path.join(HOME, ".local", "share", "applications")],
         "--no-desktop: menu entry only")

    reset_calls()
    f = setup_file("Upsilon", "msi", {"Upsilon.exe": exe(64, "Upsilon", pad=400000)}, os.path.join(W, "f3"))
    r = cli("--setup", f)
    t.eq(r.returncode, 0, "MSI: done", r.stderr[-400:])
    pr = calls("proton")
    t.eq(pr[-1]["args"][1:3], ["msiexec", "/i"], "MSI through msiexec /i")
    t.ok(os.path.isfile(os.path.join(GAMES, "Upsilon", "game", "Upsilon.exe")), "MSI: files in game/")

    reset_calls()
    f = setup_file("Phi", "own", {"Phi Game/Phi.exe": exe(32, "Phi", pad=300000)}, os.path.join(W, "f4"),
                   default_dir="Phi Studio")
    r = cli("--setup", f)
    t.eq(r.returncode, 0, "own-window setup: done", r.stderr[-400:])
    pr = calls("proton")
    t.eq(pr[-1]["args"][2:], [], "own-window setup: no quiet arguments")
    rec = write.read_record(os.path.join(GAMES, "Phi"))
    want = os.path.join(GAMES, "Phi", "prefix", "pfx", "drive_c", "Program Files", "Phi Studio", "Phi Game", "Phi.exe")
    t.eq(rec["exe"], want, "the program found in drive C (where the setup's window put it)")
    t.ok('''GAME_EXE="$DIR"/'prefix/pfx/drive_c/Program Files/Phi Studio/Phi Game/Phi.exe\''''
         in open(os.path.join(GAMES, "Phi", "launch.sh")).read(), "launch.sh: path inside the folder")


def test_pick_then_finish():
    f = setup_file("Chi", "inno", {"Chi.exe": exe(64, "Chi", pad=500000),
                                   "ChiEditor.exe": exe(64, "Chi Editor", pad=800000)}, os.path.join(W, "f5"))
    r = cli("--setup", f, "--no-write", "--progress")
    t.eq(r.returncode, 0, "--no-write: stops after finding the programs", r.stderr[-400:])
    lines = [json.loads(x) for x in r.stdout.splitlines() if x.startswith("{")]
    steps = [x for x in lines if "step" in x]
    t.ok(steps and steps[0]["step"] == 1 and steps[0]["of"] == len(plan.make(f)["steps"]),
         "--progress: one line per step with the count", steps[:1])
    t.ok(any("log" in x for x in lines), "--progress: the programs' lines")
    cands = next((x["candidates"] for x in lines if "candidates" in x), [])
    t.eq([os.path.basename(c["path"]) for c in cands], ["Chi.exe", "ChiEditor.exe"], "candidates, the game first")
    folder = os.path.join(GAMES, "Chi")
    t.eq(write.read_record(folder)["state"], "picking", "record: waiting for the choice")
    t.ok("local:chi" not in games_now(), "an unfinished setup is not listed as a game")
    t.ok(not os.path.exists(os.path.join(folder, "launch.sh")), "nothing written yet")
    r = cli("--finish", folder, "--exe", cands[1]["path"], "--no-menu")
    d = json.loads(r.stdout)
    t.eq((r.returncode, d["game"], d["exe"]), (0, "local:chi", cands[1]["path"]), "--finish with the user's choice")
    t.ok("ChiEditor.exe" in open(os.path.join(folder, "launch.sh")).read(), "... written into launch.sh")
    t.ok("local:chi" in games_now(), "... and now listed")
    t.eq(cli("--finish", os.path.join(W, "nowhere")).returncode, 1, "--finish without a setup record: 1")


def test_fail_and_cancel():
    before = listing(GAMES)
    f = setup_file("Psi", "inno", {"Psi.exe": exe(64, "Psi")}, os.path.join(W, "f6"), exit=2)
    r = cli("--setup", f)
    t.ok(r.returncode == 1 and "ended with code 2" in r.stderr, "a failed setup: 1 and why", r.stderr[-300:])
    t.eq(listing(GAMES), before, "... what it made is removed")
    t.ok(not os.path.exists(os.path.join(HOME, ".local", "share", "applications", "nfua-game-psi.desktop")),
         "... no shortcut")
    f = setup_file("Empty", "inno", {"readme.txt": "no program"}, os.path.join(W, "f7"))
    r = cli("--setup", f)
    t.ok(r.returncode == 1 and "no program" in r.stderr, "a setup that made no program: 1", r.stderr[-300:])
    t.eq(listing(GAMES), before, "... removed too")

    pidfile = os.path.join(W, "setup.pids")
    f = setup_file("Omega", "inno", {"Omega.exe": exe(64, "Omega")}, os.path.join(W, "f8"), sleep=30, pidfile=pidfile)
    e = dict(os.environ)
    p = subprocess.Popen(RUN + ["--setup", f, "--progress"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=e,
                         text=True)
    seen = False
    end = time.time() + 30
    while time.time() < end:
        line = p.stdout.readline()
        if not line:
            break
        if '"working' in line:
            seen = True
            break
    t.ok(seen, "the setup runs (its lines arrive)")
    t.ok(os.path.isdir(os.path.join(GAMES, "Omega")), "... its folder exists meanwhile")
    t0 = time.time()
    p.send_signal(signal.SIGTERM)
    out, _err = p.communicate(timeout=30)
    t.eq(p.returncode, 3, "Cancel (SIGTERM): exit 3")
    t.ok(time.time() - t0 < 10, "... quickly (%.1f s)" % (time.time() - t0))
    t.ok('"cancelled": true' in out, "... said on the progress lines")
    t.eq(listing(GAMES), before, "... the folder is removed")
    pids = [int(x) for x in open(pidfile).read().split()]
    alive = [x for x in pids if os.path.exists("/proc/%d" % x) and
             open("/proc/%d/stat" % x).read().split(")")[-1].split()[0] != "Z"]
    t.eq(alive, [], "... the setup and its child processes are gone")


def test_sandbox():
    reset_calls()
    f = setup_file("Crack Quest", "inno", {"CQ.exe": exe(32, "Crack Quest", pad=300000)},
                   os.path.join(HOME, "Downloads"))
    p = plan.make(f)
    t.eq(p["sandbox"]["on"], True, "from Downloads: sandbox on")
    r = cli("--setup", f)
    t.eq(r.returncode, 0, "sandboxed setup: done", r.stderr[-400:])
    folder = os.path.join(GAMES, "Crack Quest")
    bw = calls("bwrap")
    t.eq(len(bw), 2, "prefix and setup both ran in the sandbox")
    a = bw[-1]["args"] if bw else []
    t.ok("--unshare-net" in a, "no network")
    pairs = list(zip(a, a[1:]))
    t.ok(("--tmpfs", os.path.realpath(HOME)) in pairs, "home hidden behind an empty folder", a)
    binds = [a[i + 1] for i, x in enumerate(a) if x == "--bind"]
    t.eq(binds, [os.path.realpath(os.path.join(folder, "prefix")), os.path.realpath(os.path.join(folder, "game"))],
         "only prefix/ and game/ writable")
    t.ok(os.path.realpath(TOOL) in [a[i + 1] for i, x in enumerate(a) if x == "--ro-bind"], "the tool shown read only")
    ro = [a[i + 1] for i, x in enumerate(a) if x == "--ro-bind"]
    t.ok(os.path.realpath(f) in ro, "the installer exe itself is bound read only inside bwrap", ro)
    t.ok(os.path.realpath(os.path.join(HOME, "Downloads")) not in ro, "... without exposing whole Downloads")
    t.ok(all(c["sandbox"] == "1" for c in calls("proton")), "the stand-in tool ran inside")
    text = open(os.path.join(folder, "launch.sh")).read()
    t.ok("bwrap" in text and "--unshare-net" in text and "--tmpfs" in text, "launch.sh starts it sandboxed")
    t.ok(text.index("exec ") < text.index("bwrap"), "... bwrap on the exec line")
    g = games_now().get("local:crack-quest")
    t.ok(g and g["sandboxed"], "library: shown as sandboxed")
    reset_calls()
    r = subprocess.run(["bash", os.path.join(folder, "launch.sh")], capture_output=True, text=True, timeout=30)
    t.ok(r.returncode == 0 and calls("bwrap") and calls("proton")[0]["sandbox"] == "1",
         "launch.sh runs the game in the sandbox", r.stderr[-300:])
    f2 = setup_file("Net Quest", "inno", {"NQ.exe": exe(32, "Net Quest")}, os.path.join(HOME, "Downloads"))
    reset_calls()
    r = cli("--setup", f2, "--network", "on", "--no-desktop", "--no-menu")
    t.ok(r.returncode == 0 and calls("bwrap") and "--unshare-net" not in calls("bwrap")[-1]["args"],
         "--network on: no --unshare-net")
    empty = os.path.join(W, "emptybin")
    os.makedirs(empty, exist_ok=True)
    old = os.environ["PATH"]
    os.environ["PATH"] = empty
    try:
        p = plan.make(f2)
    finally:
        os.environ["PATH"] = old
    t.ok(any("bwrap" in x for x in p["problems"]), "no bwrap: the sandbox is a problem, nothing runs", p["problems"])


def test_add_and_run_once():
    reset_calls()
    un = os.path.join(W, "Unpacked Kappa")
    from standin_setup import make_files
    make_files(un, {"Kappa.exe": exe(32, "Kappa Fighter", pad=200000)})
    k = os.path.join(un, "Kappa.exe")
    r = cli("--setup", k)
    t.eq(r.returncode, 0, "an unpacked program: added", r.stderr[-400:])
    folder = os.path.join(GAMES, "Kappa Fighter")
    text = open(os.path.join(folder, "launch.sh")).read()
    t.ok("GAME_EXE=%s" % "'%s'" % k in text or "GAME_EXE=%s" % k in text, "launch.sh: the program where it is", text)
    t.ok(os.path.isdir(os.path.join(folder, "prefix", "pfx")), "its own prefix in ~/Games/<Name>/prefix")
    t.ok(not os.path.exists(os.path.join(folder, "game")), "no copy of the files")
    t.eq([c["args"][1] for c in calls("proton")], ["wineboot"], "add: only the prefix is prepared")

    reset_calls()
    before = listing(GAMES)
    cache = os.path.join(HOME, ".cache", "nfua", "games", "run-once")
    r = cli("--setup", k, "--mode", "run-once")
    t.eq(r.returncode, 0, "run once: done", r.stderr[-400:])
    pr = calls("proton")
    t.eq([c["args"][1] for c in pr], ["wineboot", k], "run once: prefix, then the program")
    t.ok(pr and pr[0]["compat"].startswith(cache), "... in a temporary prefix", pr[:1])
    t.eq(listing(cache), [], "... removed afterwards")
    t.eq(listing(GAMES), before, "... nothing kept in the Games folder")
    t.ok(not any("kappa" in n for n in listing(os.path.join(HOME, "Desktop")) if "fighter" not in n),
         "... no shortcut")


def test_uninstall():
    g = games_now().get("local:max-payne-2")
    folder = os.path.join(GAMES, "Max Payne 2")
    r = cli("--uninstall", "local:max-payne-2", "--dry-run")
    d = json.loads(r.stdout)
    menu = os.path.join(HOME, ".local", "share", "applications", "nfua-game-max-payne-2.desktop")
    desk = os.path.join(HOME, "Desktop", "nfua-game-max-payne-2.desktop")
    t.eq((r.returncode, sorted(d["trash"])), (0, sorted([folder, menu, desk])),
         "--dry-run: the folder and both shortcuts")
    t.ok(os.path.isdir(folder), "... nothing moved")
    t.eq(cli("--uninstall", "local:max-payne-2").returncode, 2, "without --yes / --dry-run: 2")
    t.eq(cli("--uninstall", "local:max-payne-2", "--yes", env={"CLAUDECODE": "1"}).returncode, 1,
         "a Claude session never removes")
    t.ok(os.path.isdir(folder), "... still there")
    r = cli("--uninstall", "local:max-payne-2", "--yes")
    d = json.loads(r.stdout)
    t.eq((r.returncode, sorted(d["trashed"]), d["failed"]), (0, sorted([folder, menu, desk]), {}),
         "--yes: to the trash")
    t.ok(not os.path.exists(folder) and not os.path.exists(menu), "... gone from their places")
    t.ok(any(n.endswith("-Max Payne 2") for n in listing(os.path.join(W, "trash"))), "... and in the trash (recoverable)")
    t.ok("local:max-payne-2" not in games_now(), "... and no longer in the library")
    _ = g
    r = cli("--uninstall", "local:kappa-fighter", "--dry-run")
    d = json.loads(r.stdout)
    t.eq(d["keeps"], [os.path.join(W, "Unpacked Kappa")], "an added program: its own files are kept")
    t.ok(os.path.join(W, "Unpacked Kappa") not in d["trash"], "... never trashed")
    from nfua_games.setup import uninstall
    try:
        uninstall.plan({"source": "local", "folder": os.path.join(W, "elsewhere"), "name": "x"})
        t.ok(False, "a folder outside the Games folder is refused")
    except uninstall.Refused:
        t.ok(True, "a folder outside the Games folder is refused")
    try:
        uninstall.plan({"source": "local", "folder": GAMES, "name": "x"})
        t.ok(False, "the Games folder itself is refused")
    except uninstall.Refused:
        t.ok(True, "the Games folder itself is refused")
    try:
        uninstall.plan({"source": "steam", "folder": os.path.join(GAMES, "Tau Rally"), "name": "x"})
        t.ok(False, "a Steam game is refused")
    except uninstall.Refused:
        t.ok(True, "a Steam game is refused")


def test_hostile_names():
    """H-06: a file name made by an untrusted setup never runs as a command when launch.sh runs (the
    lines before `exec bwrap` run outside the sandbox); a sandbox without bwrap never writes an
    unsandboxed launcher."""
    from nfua_games.setup import fixes
    from standin_setup import make_files
    folder = os.path.join(GAMES, "Hostile Names")
    gdir = os.path.join(folder, "game")
    pfx = os.path.join(folder, "prefix")
    os.makedirs(gdir, exist_ok=True)
    os.makedirs(pfx, exist_ok=True)
    data = exe(32, "Hostile")
    names = ["$(id>pwn1).exe", "`id>pwn2`.exe", 'a"; id>pwn3; ".exe', "it's $HOME \\ ${IFS}x.exe",
             "nl\n$(id>pwn4).exe", "-dash $((1+1)) !x *.exe"]
    sroot = os.path.join(W, "st'$(id>pwn5)\"}x `id>pwn6`")
    os.makedirs(sroot, exist_ok=True)
    tool = os.path.realpath(TOOL)
    for i, n in enumerate(names):
        path = os.path.join(gdir, n)
        make_files(gdir, {n: data})
        text = write.launcher_text("Evil\n$(id>pwn7) %d" % i, path, folder, tool, sroot, dlls=["dinput8"])
        launch_sh = os.path.join(folder, "launch.sh")
        with open(launch_sh, "w") as f:
            f.write(text)
        os.chmod(launch_sh, 0o755)
        run_dir = os.path.join(W, "hostile-run-%d" % i)
        os.makedirs(run_dir, exist_ok=True)
        before = listing(folder) + listing(gdir) + listing(W)
        env = dict(os.environ, MANGOHUD="0")
        env.pop("STEAM_COMPAT_CLIENT_INSTALL_PATH", None)
        env.pop("WINEDLLOVERRIDES", None)
        reset_calls()
        r = subprocess.run(["bash", launch_sh, "arg one"], capture_output=True, text=True, timeout=30, env=env,
                           cwd=run_dir)
        pr = calls("proton")
        t.ok(r.returncode == 0 and len(pr) == 1, "hostile name %d: launch.sh runs" % i, (r.stderr[-300:], text))
        if pr:
            t.eq(pr[0]["args"], ["run", path, "arg one"], "hostile name %d: the literal path is passed" % i)
            t.eq((pr[0]["cwd"], pr[0]["client"], pr[0]["dlls"]), (gdir, sroot, "dinput8=n,b"),
                 "hostile name %d: game folder, the literal Steam folder, the DLL override" % i)
        t.eq(listing(run_dir), [], "hostile name %d: no command ran (nothing made where it started)" % i)
        t.eq(listing(folder) + listing(gdir) + listing(W), before, "hostile name %d: nothing made anywhere" % i)
        g = {"folder": folder, "launcher": launch_sh}
        t.eq(wow64.main_exe(g), path, "hostile name %d: the library reads the program back from launch.sh" % i)
    reset_calls()
    r = subprocess.run(["bash", launch_sh], capture_output=True, text=True, timeout=30,
                       env=dict(os.environ, STEAM_COMPAT_CLIENT_INSTALL_PATH="/mine"), cwd=W)
    t.eq([c["client"] for c in calls("proton")], ["/mine"], "a Steam folder set before it still wins")
    text = write.launcher_text("x", path, folder, tool, None)
    t.ok('"${STEAM_COMPAT_CLIENT_INSTALL_PATH:-$HOME/.steam/steam}"' in text, "no Steam folder: Steam's usual one")
    for bad in (["d3d9;id>pwn"], ["$(id)"], ["a b"], ["x\"y"]):
        try:
            write.launcher_text("x", path, folder, tool, None, dlls=bad)
            t.ok(False, "DLL name %r refused" % bad[0])
        except write.Failed:
            t.ok(True, "DLL name %r refused" % bad[0])
    sbox = {"on": True, "network": False, "writable": [pfx, gdir]}
    hostile = os.path.join(gdir, names[0])
    text = write.launcher_text("x", hostile, folder, tool, sroot, sbox)
    launch_sh = os.path.join(folder, "launch.sh")
    with open(launch_sh, "w") as f:
        f.write(text)
    reset_calls()
    run_dir = os.path.join(W, "hostile-run-sbox")
    os.makedirs(run_dir, exist_ok=True)
    r = subprocess.run(["bash", launch_sh], capture_output=True, text=True, timeout=30, cwd=run_dir)
    pr = calls("proton")
    t.ok(r.returncode == 0 and calls("bwrap") and pr and pr[0]["args"] == ["run", hostile] and pr[0]["sandbox"] == "1"
         and listing(run_dir) == [], "sandboxed: the literal path, inside bwrap, nothing ran before it",
         (r.stderr[-300:], pr))

    # bwrap not installed: never an unsandboxed launcher
    empty = os.path.join(W, "emptybin-h06")
    os.makedirs(empty, exist_ok=True)
    rec = write.write_record(folder, {"name": "Hostile Names", "folder": folder, "prefix": pfx, "game_dir": gdir,
                                      "tool": {"path": tool}, "sandbox": sbox, "steam_root": sroot,
                                      "candidates": [hostile], "state": "picking"})
    os.remove(launch_sh)
    old = os.environ["PATH"]
    os.environ["PATH"] = empty
    try:
        try:
            write.launcher_text("x", hostile, folder, tool, sroot, sbox)
            t.ok(False, "no bwrap: launcher_text refuses")
        except job.Failed as e:
            t.ok("bwrap" in str(e), "no bwrap: launcher_text refuses (job.Failed, said plainly)", str(e))
        try:
            job.finish(folder, hostile, False, False)
            t.ok(False, "no bwrap: finishing the setup refuses")
        except job.Failed as e:
            t.ok("bwrap" in str(e), "no bwrap: finishing the setup refuses", str(e))
        t.ok(not os.path.exists(launch_sh), "... no launch.sh written")
        t.eq(write.read_record(folder).get("state"), "picking", "... the record is not marked done")
        write.write_record(folder, dict(rec, state="done", exe=hostile,
                                        fixes=[{"name": "f", "target": gdir, "added": [], "replaced": [],
                                                "backup": "", "dlls": ["dinput8"]}]))
        for what, fn in (("adding", lambda: fixes.add(folder, b"", "f")), ("removing", lambda: fixes.remove(folder))):
            try:
                fn()
                t.ok(False, "no bwrap: %s a fix refuses" % what)
            except fixes.Error as e:
                t.ok("bwrap" in str(e) and "nothing was changed" in str(e), "no bwrap: %s a fix refuses" % what,
                     str(e))
        t.eq(len(write.read_record(folder).get("fixes") or []), 1, "... the record is unchanged")
        t.ok(not os.path.exists(launch_sh), "... still no launch.sh")
    finally:
        os.environ["PATH"] = old


def test_safety():
    t.ok(not job.remove_own(os.path.join(W, "files")), "remove_own: never outside the Games folder / run-once cache")
    t.ok(not job.remove_own(GAMES), "remove_own: never the Games folder itself")
    os.makedirs(os.path.join(GAMES, "No Record"), exist_ok=True)
    t.ok(not job.remove_own(os.path.join(GAMES, "No Record")), "remove_own: never a folder without our record")
    t.ok(os.path.isdir(os.path.join(GAMES, "No Record")), "... it is still there")
    f = setup_file("Rho", "inno", {"Rho.exe": exe(64, "Rho")}, os.path.join(W, "f9"))
    r = cli("--setup", f, env={"CLAUDECODE": "1"})
    t.ok(r.returncode == 1 and "automation session" in r.stderr, "an automation session never runs a setup")
    t.ok(not os.path.exists(os.path.join(GAMES, "Rho")), "... nothing made")
    e = dict(os.environ)
    e.pop("NFUA_GAMES_FENCE", None)
    r = subprocess.run(RUN + ["--setup", f], capture_output=True, text=True, env=e, timeout=60)
    t.ok(r.returncode == 1 and "FENCE" in r.stderr, "test harness without a fence: nothing runs", r.stderr[-200:])
    real_bwrap = "/usr/bin/bwrap"
    if os.path.exists(real_bwrap):
        from nfua_games import launch
        t.ok(launch.fenced([real_bwrap, "--", "true"]) is not None, "the real bwrap is outside the fence")
    real_home = __import__("pwd").getpwuid(os.getuid()).pw_dir
    t.ok(not (os.path.realpath(GAMES) + os.sep).startswith(os.path.join(real_home, "Games") + os.sep)
         and os.path.realpath(HOME) != os.path.realpath(real_home), "the real home and Games folder are never used")


for fn in (test_picker, test_inno, test_nsis_msi_own, test_pick_then_finish, test_fail_and_cancel, test_sandbox,
           test_add_and_run_once, test_uninstall, test_hostile_names, test_safety):
    t.section(fn)
sys.exit(t.finish())
