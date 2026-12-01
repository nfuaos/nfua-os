"""Adding games from setup files, step 1 (read only): the file reader (PE version info, icons,
setup kinds, MSI summary), names / publisher / origin, quiet arguments, the plan and the command
line's --inspect / --setup --dry-run. Every file is a small synthetic one built by pebuild (never
a real setup), the Steam tree and the Games folder are stand-ins under $W; nothing runs."""
import json
import os
import subprocess
import sys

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
P = fixtures.build(os.path.join(W, "lib-s"))
fixtures.apply(P)
HOME = os.path.expanduser("~")
FILES = os.path.join(W, "files")
os.makedirs(FILES, exist_ok=True)

from nfua_games import pe  # noqa: E402
from nfua_games.setup import detect, plan  # noqa: E402

t = Checks("setup")
RUN = [sys.executable, os.path.join(HERE, "run.py")]


def f(name, data, folder=FILES):
    os.makedirs(folder, exist_ok=True)
    return B.write(os.path.join(folder, name), data)


def cli(*args, env=None):
    e = dict(os.environ)
    if env:
        e.update(env)
    return subprocess.run(RUN + list(args), capture_output=True, text=True, env=e, timeout=60)


def tool(name, steam_common=False):
    """One more stand-in compatibility tool (custom like GE-Proton, or Steam's own)."""
    S = P["steam"]
    if steam_common:
        d = os.path.join(S, "steamapps", "common", name)
    else:
        d = os.path.join(S, "compatibilitytools.d", name)
        fixtures.write(os.path.join(d, "compatibilitytool.vdf"), fixtures.kv({"compatibilitytools": {"compat_tools": {
            name: {"install_path": ".", "display_name": name, "from_oslist": "windows", "to_oslist": "linux"}}}}))
    fixtures.write(os.path.join(d, "proton"), "#!/bin/sh\nexit 0\n", 0o755)
    return d


GOG = {"ProductName": "Max Payne 2: The Fall of Max Payne", "CompanyName": "GOG.com", "ProductVersion": "1.0.0.6",
       "FileDescription": "Max Payne 2 Setup"}


# ------------------------------------------------------------------------------- PE reader
def test_pe():
    p32 = f("plain32.exe", B.pe(32, {"ProductName": "Alpha", "CompanyName": "Alpha Works"}))
    p64 = f("plain64.exe", B.pe(64, {"ProductName": "Beta", "CompanyName": "Beta Ltd", "FileVersion": "2.1"}))
    t.eq(pe.PE(p32).arch, "32-bit", "PE32: 32-bit")
    t.eq(pe.PE(p64).arch, "64-bit", "PE32+: 64-bit")
    t.eq(pe.PE(p64).subsystem, 2, "window program (GUI subsystem)")
    t.eq(pe.PE(f("con.exe", B.pe(64, None, icon=False, console=True))).subsystem, 3, "console program")
    info = pe.version_info(pe.PE(p64))
    t.eq((info.get("ProductName"), info.get("CompanyName"), info.get("FileVersion")), ("Beta", "Beta Ltd", "2.1"),
         "version info strings")
    t.eq(info.get("fixed"), "1.2.3.4", "fixed file version")
    t0 = pe.version_info(pe.PE(f("type0.exe", B.pe(32, {"ProductName": "Python 3.99 (64-bit)", "CompanyName": "PSF"},
                                                  type0=True))))
    t.eq(t0.get("ProductName"), "Python 3.99 (64-bit)", "text written as type 0 with a byte length (setup bundles)")
    t.eq(pe.version_info(pe.PE(f("nover.exe", B.pe(32, None)))), {}, "no version info -> {}")
    imgs = pe.icons(pe.PE(p32))
    t.eq([(w, h) for w, h, _b, _d in imgs], [(64, 64), (16, 16)], "icon group: biggest first")
    fmt, data = pe.best_icon(pe.PE(p32))
    t.eq((fmt, data[:8]), ("png", b"\x89PNG\r\n\x1a\n"), "biggest image stored as PNG -> PNG bytes")
    ico = pe.ico_file(imgs[1:])
    t.eq(ico[:6], b"\0\0\1\0\1\0", ".ico header (one image)")
    t.eq(int.from_bytes(ico[18:22], "little"), 22, ".ico: image right after the header")
    t.eq(pe.best_icon(pe.PE(f("noicon.exe", B.pe(64, None, icon=False)))), (None, b""), "no icon -> (None, b'')")
    t.eq(pe.icon_bytes(os.path.join(FILES, "missing.exe")), (None, b""), "icon_bytes of a missing file")
    named = pe.PE(f("named.exe", B.pe(32, None, rcdata={"CUSTOM": b"abc", 5: b"defg"})))
    t.eq(pe.PE.resource(named, pe.RT_RCDATA, "CUSTOM"), b"abc", "resources with string names")
    t.eq(named.resource(pe.RT_RCDATA, 5), b"defg", "resources with number ids")


def test_bad_files():
    t.eq(pe.inspect(f("text.exe", b"hello, not a program"))["error"], "not a program or setup file", "plain text")
    t.ok("not a program file" in pe.inspect(f("mz.exe", b"MZ" + b"\0" * 100))["error"], "MZ without PE header")
    big = bytearray(B.pe(32, {"ProductName": "X"}))
    big[0x3C:0x40] = (0x7FFFFFF0).to_bytes(4, "little")
    t.ok(pe.inspect(f("badoff.exe", bytes(big)))["error"], "PE offset outside the file")
    t.ok(pe.inspect(os.path.join(FILES, "nope.exe"))["error"], "missing file -> error, no exception")
    good = B.pe(64, GOG, overlay=B.INNO_OVERLAY)
    crashed = []
    for n in list(range(0, len(good), 97)) + [len(good) - 1]:
        try:
            pe.inspect(f("cut.exe", good[:n]))
        except Exception as e:                       # noqa: BLE001
            crashed.append((n, repr(e)))
    t.eq(crashed, [], "a file cut at any length never raises")
    junk = bytearray(good)
    for i in range(0x200, len(junk), 13):
        junk[i] = (junk[i] * 7 + 3) % 256
    try:
        pe.inspect(f("junk.exe", bytes(junk)))
        t.ok(True, "a damaged resource section never raises")
    except Exception as e:                           # noqa: BLE001
        t.ok(False, "a damaged resource section never raises", repr(e))
    t.eq(pe.msi_info(f("bad.msi", pe.OLE_MAGIC + b"\0" * 600)), {}, "damaged MSI -> {}")


# ---------------------------------------------------------------------------------- kinds
def test_kinds():
    k = lambda name, data: pe.inspect(f(name, data))["kind"]   # noqa: E731
    t.eq(k("inno.exe", B.pe(32, {"ProductName": "Gamma"}, overlay=B.INNO_OVERLAY)), "inno", "Inno Setup (mark)")
    t.eq(k("inno2.exe", B.pe(32, {"ProductName": "Gamma", "Comments": "This installation was built with Inno Setup."})),
         "inno", "Inno Setup (version comment)")
    t.eq(k("gog.exe", B.pe(32, GOG, overlay=B.INNO_OVERLAY)), "gog", "GOG setup (Inno + GOG.com)")
    t.eq(k("setup_delta_force_2.1_(4711).exe", B.pe(32, {"ProductName": "Delta"}, overlay=B.INNO_OVERLAY)), "gog",
         "GOG setup (Inno + GOG's file name)")
    t.eq(k("nsis.exe", B.pe(32, {"ProductName": "Delta"}, overlay=B.NSIS_OVERLAY)), "nsis", "Nullsoft (header)")
    t.eq(k("nsis2.exe", B.pe(32, {"ProductName": "Delta", "Comments": "Nullsoft Install System v3"})), "nsis",
         "Nullsoft (version text)")
    t.eq(k("wix.exe", B.pe(32, {"ProductName": "Epsilon"}, sections=(".text", ".wixburn"))), "wix", "WiX bundle")
    t.eq(k("is.exe", B.pe(32, {"ProductName": "Zeta", "Comments": "InstallShield (R)"})), "installshield",
         "InstallShield")
    sfx = pe.inspect(f("tool v1.0.exe", B.pe(32, {"ProductName": "7-Zip", "CompanyName": "Igor Pavlov"},
                                             overlay=B.SFX7Z_OVERLAY)))
    t.eq((sfx["kind"], sfx["info"]), ("sfx", {}), "7-Zip self-extractor: the stub's own facts are dropped")
    t.eq(k("eta_setup.exe", B.pe(64, None)), "setup", "unknown setup (by its name)")
    t.eq(k("Eta Installer.exe", B.pe(64, None)), "setup", "unknown setup (installer in the name)")
    t.eq(k("eta.exe", B.pe(64, {"ProductName": "Eta"})), "program", "plain program")
    t.eq(k("settings.exe", B.pe(64, None)), "program", "'settings' is not 'setup'")
    m = pe.inspect(f("theta.msi", B.msi({3: "Theta Game", 4: "Theta Studio"})))
    t.eq((m["kind"], m["info"].get("ProductName"), m["info"].get("CompanyName")), ("msi", "Theta Game", "Theta Studio"),
         "MSI: product and maker from the summary (mini stream)")
    m = pe.inspect(f("theta2.msi", B.msi({3: "Theta Two", 4: "Theta Studio"}, big=True)))
    t.eq(m["info"].get("ProductName"), "Theta Two", "MSI: summary in normal sectors")
    m = pe.inspect(f("iota.msi", B.msi({2: "Iota Package"})))
    t.eq(m["info"].get("ProductName"), "Iota Package", "MSI without a subject: the title")
    t.eq(pe.inspect(f("kappa.msi", B.msi({})))["info"], {}, "MSI without names -> {}")


# --------------------------------------------------------------------------------- detect
def test_names():
    n = lambda name, data=None: detect.inspect(f(name, data or B.pe(32, None)))["name"]   # noqa: E731
    t.eq(n("gog.exe", B.pe(32, GOG)), "Max Payne 2: The Fall of Max Payne", "name: product name")
    t.eq(n("x.exe", B.pe(32, {"ProductName": "Python 3.12.0 (64-bit)"})), "Python", "name: no (64-bit), no version")
    t.eq(n("x.exe", B.pe(32, {"ProductName": "Lambda Setup"})), "Lambda", "name: no trailing 'Setup'")
    t.eq(n("x.exe", B.pe(32, {"ProductName": "Lambda™ Racing®"})), "Lambda Racing", "name: no ™ / ®")
    t.eq(n("setup_mu_quest_2_1.0.0.6_(12345).exe", B.pe(32, {"ProductName": "Setup"})), "Mu Quest 2",
         "generic product name -> from GOG's file name")
    t.eq(n("nu_runner_5.2.1_x64_setup.exe"), "Nu Runner", "file name: version, x64, setup dropped")
    t.eq(n("Xi.Racer.v1.2.exe"), "Xi Racer", "file name: dots between words")
    t.eq(n("Omicron Tactics [repack].exe"), "Omicron Tactics", "file name: [brackets] dropped")
    t.eq(n("setup.exe"), "New game", "nothing to go on -> New game")
    facts = detect.inspect(f("pub.exe", B.pe(32, {"ProductName": "Pi", "CompanyName": "Pi Studio (EU)",
                                                    "ProductVersion": "1, 0, 2, 0"})))
    t.eq((facts["publisher"], facts["version"]), ("Pi Studio", "1.0.2.0"), "publisher and version")
    t.eq(detect.inspect(f("anon.exe", B.pe(32, None)))["publisher"], None, "no maker -> None (Unknown publisher)")
    t.eq(detect.folder_name('a/b:c*?"<>|d.'), "a b c d", "folder name: forbidden characters")
    root = os.path.join(W, "uniq")
    os.makedirs(os.path.join(root, "Rho"))
    os.makedirs(os.path.join(root, "Rho (2)"))
    t.eq(detect.unique_folder(root, "Rho"), os.path.join(root, "Rho (3)"), "folder taken -> (3)")
    t.eq(detect.unique_folder(root, "Sigma"), os.path.join(root, "Sigma"), "free folder")
    t.eq(detect.win_path("/home/u/Games/A B/game"), "Z:\\home\\u\\Games\\A B\\game", "path as seen inside (Z:)")


def test_quiet():
    a, q = detect.quiet_args("inno", "/g/game", "/g/s.log")
    t.ok(q and "/VERYSILENT" in a and "/DIR=Z:\\g\\game" in a and "/LOG=Z:\\g\\s.log" in a and "/SP-" in a,
         "Inno: very silent into the folder, own log", a)
    t.eq(detect.quiet_args("gog", "/g/game", "/g/s.log"), (a, True), "GOG = Inno's arguments")
    a, q = detect.quiet_args("nsis", "/g/my game", "/g/s.log")
    t.eq((a, q), (["/S", "/D=Z:\\g\\my game"], True), "Nullsoft: /S and /D= last, unquoted")
    a, q = detect.quiet_args("msi", "/g/game", "/g/s.log")
    t.ok(q and "/qb" in a and "TARGETDIR=Z:\\g\\game" in a, "MSI: basic UI, target folder", a)
    for kind in ("installshield", "wix", "sfx", "setup", "program"):
        t.eq(detect.quiet_args(kind, "/g", "/l"), ([], False), "%s: no quiet mode (its own window)" % kind)


def test_origin():
    dl = os.path.join(HOME, "Downloads")
    t.eq(detect.origin(f("o1.exe", B.pe(32, None), dl))[0], "downloads", "file in ~/Downloads")
    cfgdir = os.path.join(HOME, ".config", "qBittorrent")
    os.makedirs(cfgdir, exist_ok=True)
    qdir = os.path.join(W, "qsave")
    with open(os.path.join(cfgdir, "qBittorrent.conf"), "w") as fh:
        fh.write("[BitTorrent]\nSession\\DefaultSavePath=%s\n" % qdir)
    t.eq(detect.origin(f("o2.exe", B.pe(32, None), os.path.join(qdir, "Game")))[0], "torrent",
         "file in qBittorrent's save folder")
    t.eq(detect.origin(f("o3.exe", B.pe(32, None), os.path.join(W, "Torrent", "x")))[0], "torrent", "a Torrent folder")
    cr = os.path.join(W, "cracked-game")
    f("o4.exe", B.pe(32, None), cr)
    os.makedirs(os.path.join(cr, "Crack"), exist_ok=True)
    t.eq(detect.origin(os.path.join(cr, "o4.exe")), ("torrent", "next to Crack"), "next to a crack folder")
    t.eq(detect.origin(f("o5.exe", B.pe(32, None), os.path.join(W, "plainfolder")))[0], "local", "any other folder")
    os.remove(os.path.join(cfgdir, "qBittorrent.conf"))


# ----------------------------------------------------------------------------------- plans
def test_tools():
    tool("GE-Proton9-27")
    tool("GE-Proton10-12")
    tool("Proton 9.0", steam_common=True)
    names = [x["name"] for x in plan.tools()]
    t.eq(names, ["GE-Proton10-12", "GE-Proton10-1", "GE-Proton9-27", "Proton 9.0", "Proton - Experimental"],
         "tools: newest GE-Proton first, Experimental last")
    t.eq(plan.pick_tool()["name"], "GE-Proton10-12", "default tool = newest GE-Proton")
    t.eq(plan.pick_tool("proton 9")["name"], "Proton 9.0", "tool by the start of its name")
    t.eq(plan.pick_tool("ge-proton9-27")["name"], "GE-Proton9-27", "tool by its folder name")
    t.eq(plan.pick_tool("nonesuch"), None, "unknown tool -> None")


def step_ops(p):
    return [s["op"] for s in p["steps"]]


def test_plan_install():
    g = f("setup_max_payne_2_1.0.0.6_(12345).exe", B.pe(32, GOG, overlay=B.INNO_OVERLAY), os.path.join(W, "dl1"))
    games = os.environ["NFUA_GAMES_DIR"]
    was = sorted(os.listdir(games)) if os.path.isdir(games) else []
    p = plan.make(g)
    folder = os.path.join(games, "Max Payne 2 The Fall of Max Payne")
    t.eq((p["mode"], p["kind"], p["quiet"], p["problems"]), ("install", "gog", True, []), "GOG setup: quiet install")
    t.eq(p["folder"], folder, "folder ~/Games/<Name> (no ':' in folder names)")
    t.eq((p["prefix"], p["game_dir"]), (os.path.join(folder, "prefix"), os.path.join(folder, "game")),
         "prefix/ and game/ inside it")
    t.eq(step_ops(p), ["mkdir", "run", "run", "pick", "write", "shortcut", "shortcut"], "steps in order")
    run = p["steps"][2]
    t.eq(run["argv"][:3], [os.path.join(P["steam"], "compatibilitytools.d", "GE-Proton10-12", "proton"), "run", g],
         "setup started through the newest GE-Proton")
    t.ok("/DIR=" + detect.win_path(p["game_dir"]) in run["argv"], "quiet into game/", run["argv"])
    t.eq(run["env"]["STEAM_COMPAT_DATA_PATH"], p["prefix"], "own prefix")
    t.eq(run["env"]["STEAM_COMPAT_CLIENT_INSTALL_PATH"], P["steam"], "Steam's folder for Proton")
    t.eq(p["steps"][1]["argv"][1:], ["run", "wineboot", "-u"], "prefix prepared first")
    t.eq((p["sandbox"]["on"], p["sandbox"]["network"]), (False, False), "local file: no sandbox by default")
    t.eq(p["sandbox"]["writable"], [p["prefix"], p["game_dir"]], "sandbox: only prefix/ and game/ writable")
    t.eq(p["confirm"]["publisher"], "GOG.com", "publisher shown in the confirmation")
    t.eq(p["confirm"]["size"], os.path.getsize(g), "size shown in the confirmation")
    t.eq(p["shortcuts"], {"desktop": True, "menu": True}, "shortcuts on by default")
    t.eq(sorted(os.listdir(games)) if os.path.isdir(games) else [], was, "planning creates nothing")

    d = f("nsis.exe", B.pe(64, {"ProductName": "Tau Rally"}, overlay=B.NSIS_OVERLAY), os.path.join(HOME, "Downloads"))
    p = plan.make(d, name="Tau", network=True, desktop=False)
    t.eq(p["steps"][2]["argv"][-1], "/D=" + detect.win_path(p["game_dir"]), "Nullsoft: /D= last")
    t.eq((p["name"], os.path.basename(p["folder"])), ("Tau", "Tau"), "name chosen by the user")
    t.eq((p["sandbox"]["on"], p["sandbox"]["network"]), (True, True), "from Downloads: sandbox ticked; network as asked")
    t.eq(step_ops(p), ["mkdir", "run", "run", "pick", "write", "shortcut"], "no desktop shortcut when unticked")
    t.eq(plan.make(d, sandbox=False)["sandbox"]["on"], False, "sandbox can be unticked")

    m = f("upsilon.msi", B.msi({3: "Upsilon", 4: "Ups Ltd"}), os.path.join(W, "dl2"))
    p = plan.make(m)
    t.eq(p["steps"][2]["argv"][1:5], ["run", "msiexec", "/i", detect.win_path(m)], "MSI through msiexec /i")
    t.ok("/qb" in p["steps"][2]["argv"], "MSI: basic UI")
    u = f("phi_setup.exe", B.pe(32, None), os.path.join(W, "dl3"))
    p = plan.make(u)
    t.eq((p["mode"], p["quiet"], p["steps"][2]["argv"][3:]), ("install", False, []), "unknown setup: its own window")
    t.ok("own window" in p["steps"][2]["what"], "... and the step says so", p["steps"][2]["what"])
    p = plan.make(g, quiet=False)
    t.eq((p["quiet"], p["steps"][2]["argv"][3:]), (False, []), "--interactive: no quiet arguments")


def test_plan_other():
    games = os.environ["NFUA_GAMES_DIR"]
    prog_dir = os.path.join(W, "Unpacked Chi")
    c = f("chi.exe", B.pe(32, {"ProductName": "Chi Fighter"}), prog_dir)
    p = plan.make(c)
    t.eq((p["mode"], p["exe"], p["game_dir"]), ("add", c, prog_dir), "unpacked program: added where it is")
    t.eq(step_ops(p), ["mkdir", "run", "write", "shortcut", "shortcut"], "add: no setup / pick step")
    r = plan.make(c, mode="run-once")
    t.ok(r["folder"].startswith(os.path.join(HOME, ".cache")) and "run-once" in r["folder"], "run once: temporary prefix",
         r["folder"])
    t.eq(step_ops(r), ["mkdir", "run", "run", "remove"], "run once: prepare, run, remove")
    t.eq(r["shortcuts"], {"desktop": False, "menu": False}, "run once: no shortcuts")
    t.eq(r["steps"][-1]["path"], r["folder"], "run once removes only its own folder")
    os.makedirs(os.path.join(games, "Psi"), exist_ok=True)
    with open(os.path.join(games, "Psi", "keep.txt"), "w") as fh:
        fh.write("x")
    s = f("psi_setup.exe", B.pe(32, {"ProductName": "Psi"}, overlay=B.INNO_OVERLAY), os.path.join(W, "dl4"))
    t.eq(os.path.basename(plan.make(s)["folder"]), "Psi (2)", "taken folder -> Psi (2)")
    p = plan.make(s, folder=os.path.join(games, "Psi"))
    t.ok(any("not empty" in x for x in p["problems"]), "a chosen folder that is not empty is a problem", p["problems"])
    p = plan.make(s, tool="nonesuch")
    t.ok(any("not found" in x for x in p["problems"]), "unknown tool is a problem", p["problems"])
    empty = os.path.join(W, "empty-steam")
    os.makedirs(os.path.join(empty, "steamapps"), exist_ok=True)
    p = plan.make(s, environ=dict(os.environ, NFUA_GAMES_STEAM_ROOT=empty))
    t.ok(any("no compatibility tool" in x for x in p["problems"]), "no tool at all is a problem", p["problems"])
    p = plan.make(f("bad.exe", b"not a program", os.path.join(W, "dl5")))
    t.ok(p["problems"], "not a program -> problem")


# ------------------------------------------------------------------------------------ CLI
def test_cli():
    g = f("omega_setup.exe", B.pe(64, {"ProductName": "Omega Arena", "CompanyName": "Omega"},
                                  overlay=B.NSIS_OVERLAY), os.path.join(W, "dl6"))
    r = cli("--inspect", g)
    d = json.loads(r.stdout)
    t.eq((r.returncode, d["kind"], d["name"], d["arch"], d["origin"]), (0, "nsis", "Omega Arena", "64-bit", "local"),
         "--inspect")
    t.eq(cli("--inspect", os.path.join(W, "nope.exe")).returncode, 1, "--inspect of a missing file: 1")
    t.eq(cli("--inspect").returncode, 2, "--inspect without a file: 2")
    r = cli("--setup", g, "--dry-run", "--name", "Omega", "--sandbox", "on", "--no-menu", "--tool", "GE-Proton9-27")
    d = json.loads(r.stdout)
    t.eq((r.returncode, d["name"], d["sandbox"]["on"], d["shortcuts"]["menu"], d["tool"]["name"]),
         (0, "Omega", True, False, "GE-Proton9-27"), "--setup --dry-run with choices")
    r = cli("--install", g, "--dry-run")
    t.eq((r.returncode, json.loads(r.stdout)["kind"]), (0, "nsis"), "--install FILE = --setup FILE")
    r = cli("--setup", g, "--dry-run", "--mode", "run-once")
    t.eq(json.loads(r.stdout)["mode"], "run-once", "--mode run-once")
    r = cli("--setup", g, "--dry-run", "--interactive")
    t.eq(json.loads(r.stdout)["quiet"], False, "--interactive")
    t.eq(cli("--setup", g, "--dry-run", "--mode", "bogus").returncode, 2, "bad --mode: 2")
    t.eq(cli("--setup", g, "--dry-run", "--sandbox", "maybe").returncode, 2, "bad --sandbox: 2")
    t.eq(cli("--setup", g, "--bogus").returncode, 2, "unknown option: 2")
    t.eq(cli("--setup").returncode, 2, "--setup without a file: 2")
    t.eq(cli("--setup", os.path.join(W, "nope.exe")).returncode, 1, "--setup of a missing file: 1")
    r = cli("--setup", g, "--dry-run", "--tool", "nonesuch")
    t.eq(r.returncode, 1, "--dry-run with a problem: 1 (plan still printed)")
    t.ok(json.loads(r.stdout)["problems"], "... with the problem listed")
    r = cli("--setup", g, env={"CLAUDECODE": "1"})
    t.ok(r.returncode == 1 and "automation session" in r.stderr, "an automation session only plans", r.stderr)
    r = cli("--setup", g, "--dry-run", env={"CLAUDECODE": "1"})
    t.eq(r.returncode, 0, "... --dry-run works there")
    t.ok(not os.path.exists(os.path.join(os.environ["NFUA_GAMES_DIR"], "Omega Arena")), "... and nothing was made")
    r = cli("--install", "steam:100", "--plan")
    t.eq(r.returncode, 2, "--install GAME (Steam) keeps its own usage")


for fn in (test_pe, test_bad_files, test_kinds, test_names, test_quiet, test_origin, test_tools, test_plan_install,
           test_plan_other, test_cli):
    t.section(fn)
sys.exit(t.finish())
