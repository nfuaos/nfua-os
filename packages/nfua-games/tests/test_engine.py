"""Readers, choices, plans, starts and the command line on stand-in libraries (no screen needed;
runs in nfua_hidden for the throwaway HOME and $W). Nothing real is read or started: Steam,
the Games folder and the menu entries are trees under $W, the other programs are stand-ins."""
import json
import os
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
P = fixtures.build(os.path.join(W, "lib-a"))
fixtures.apply(P)
before = fixtures.steam_files(P)

from nfua_games import launch, library, links, local, profiles, steam, vdf  # noqa: E402

t = Checks("engine")
RUN = [sys.executable, os.path.join(HERE, "run.py")]


def cli(*args, env=None, check=False):
    e = dict(os.environ)
    if env:
        e.update(env)
    r = subprocess.run(RUN + list(args), capture_output=True, text=True, env=e, timeout=60)
    return r


# ---------------------------------------------------------------------------------------- vdf
def test_vdf():
    d = vdf.loads('"A"\n{\n  "b"  "1" // note\n  "C" { "x" "q\\"uote" "path" "C:\\\\Games" }\n'
                  '  "cond" "y" [$WIN32]\n  bare value\n}\n')
    t.eq(vdf.get(d, "a", "B"), "1", "text form: keys found without case")
    t.eq(vdf.get(d, "A", "c", "x"), 'q"uote', "escaped quote")
    t.eq(vdf.get(d, "A", "C", "path"), "C:\\Games", "escaped backslash")
    t.eq(vdf.get(d, "A", "cond"), "y", "a [$WIN32] condition is skipped")
    t.eq(vdf.get(d, "A", "bare"), "value", "unquoted tokens")
    t.eq(vdf.loads('"A" { "b" { "c" "1"'), {"A": {"b": {"c": "1"}}}, "an unclosed file gives what was read")
    t.eq(vdf.get({}, "x", default=5), 5, "missing key -> default")
    t.eq(vdf.load(os.path.join(W, "nope.vdf")), {}, "missing file -> {}")
    data = {"shortcuts": {"0": {"appid": 3000000001, "AppName": "Ä game", "tags": {"0": "x"}}}}
    back = vdf.loads_binary(vdf.dumps_binary(data))
    t.eq(vdf.get(back, "shortcuts", "0", "AppName"), "Ä game", "binary form: strings round trip")
    t.eq(vdf.get(back, "shortcuts", "0", "appid") & 0xFFFFFFFF, 3000000001, "binary form: 32-bit app id")
    t.eq(vdf.loads_binary(b"\x00a\x00\x09"), {}, "binary form: unknown type -> {}")
    t.eq(vdf.loads_binary(b"\x01k\x00no-end"), {}, "binary form: cut short -> {}")


# -------------------------------------------------------------------------------------- steam
def test_steam():
    t.eq(steam.root(), os.path.realpath(P["steam"]), "Steam folder from $NFUA_GAMES_STEAM_ROOT")
    libs = steam.libraries(steam.root())
    t.eq([l["available"] for l in libs], [True, True, False], "three libraries, the USB drive not connected")
    t.eq(os.path.basename(steam.current_user(steam.root())), "2", "the account that signed in last (MostRecent)")
    games = steam.games()
    ids = sorted(g["id"] for g in games)
    t.eq(ids, ["shortcut:3000000001", "steam:100", "steam:200", "steam:300", "steam:400", "steam:700", "steam:730"],
         "games found (installed + owned not installed); Proton and the redistributables are left out")
    g = {x["id"]: x for x in games}
    a = g["steam:100"]
    t.eq((a["name"], a["playtime"], a["playtime_2wks"]), ("Alpha Strike", 754, 95), "name and play time (minutes)")
    t.eq(a["launch_options"], "PROTON_LOG=1 %command%", "launch options from the user's localconfig")
    t.eq(a["tool"], "GE-Proton10-1", "Proton: Steam's default for titles that need it")
    t.eq(a["tool_why"], "Steam's default for other titles", "why that Proton")
    t.eq(a["tool_last"], "GE-Proton10-1", "the Proton last used (config_info)")
    t.ok(a["prefix"].endswith(os.path.join("compatdata", "100", "pfx")), "the prefix folder")
    t.eq(a["size"], 12 * 1024 ** 3, "size on disk")
    t.ok(a["covers"].get("portrait", "").endswith("library_600x900.jpg"), "portrait cover from the hashed cache folder")
    t.ok(a["covers"].get("hero", "").endswith("library_hero.jpg"), "hero picture")
    t.ok(a["covers"].get("logo", "").endswith("logo.png"), "logo")
    t.ok(a["covers"].get("icon", "").endswith("c" * 40 + ".jpg"), "icon")
    t.eq(a["launch"], ["steam", "steam://rungameid/100"], "started through Steam")
    b = g["steam:200"]
    t.eq((b["tool"], b["tool_why"], b["prefix"]), ("", "native", ""), "a native game (empty compat folder)")
    t.ok(b["covers"]["portrait"].endswith("200p.png"), "the user's own Steam grid picture wins")
    t.ok(b["covers"].get("header", "").endswith("library_header.jpg"), "wide header picture")
    c = g["steam:300"]
    t.eq(c["tool"], "Proton - Experimental", "a per-game Proton choice")
    t.eq(c["tool_why"], "chosen for this game", "why")
    t.eq(c["library_label"], "Second", "second library")
    t.ok(c["covers"]["portrait"].endswith("300_library_600x900.jpg"), "old flat cache layout")
    o = g["steam:400"]
    t.ok(not o["available"] and o["name"] == "Delta Drive", "a game on a drive that is not connected (name from Steam's cache)")
    s = g["shortcut:3000000001"]
    t.eq((s["name"], s["launch_options"]), ("Delta Arcade", "-windowed"), "non-Steam shortcut (shortcuts.vdf)")
    t.eq(s["launch"], ["steam", "steam://rungameid/%d" % ((3000000001 << 32) | 0x02000000)], "shortcut game id")
    tools = steam.compat_tools(steam.root())
    t.eq(sorted(v["name"] for v in tools.values()), ["GE-Proton10-1", "Proton - Experimental"], "Proton builds")
    t.eq(steam._steam_tool_id("Proton 11.0"), "proton_11", "Steam's internal tool names")
    t.eq(steam._steam_tool_id("Proton 5.13"), "proton_513", "... old ones")
    t.eq(steam._steam_tool_id("Proton - Experimental"), "proton_experimental", "... experimental")
    os.environ["NFUA_GAMES_STEAM_ROOT"] = os.path.join(W, "no-steam-here")
    t.eq(steam.games(), [], "no Steam: no Steam games, no error")
    os.environ["NFUA_GAMES_STEAM_ROOT"] = P["steam"]


def test_local():
    games, links_ = local.games()
    g = {x["id"]: x for x in games}
    t.eq(sorted(g), ["desktop:theta-legends", "local:epsilon", "local:eta-setup", "local:zeta-sandbox"],
         "Games folder + menu entries; shell apps, remote tools, hidden and non-game entries left out")
    e = g["local:epsilon"]
    t.eq(e["tool"], "GE-Proton (newest)", "launcher's Proton (comment lines ignored)")
    t.ok(e["launcher"].endswith("Epsilon.sh"), "launcher next to the folder")
    t.ok(e["prefix"].endswith(os.path.join("prefix", "pfx")), "prefix in the folder")
    t.eq(e["fixes"], ["scripts/Epsilon.WidescreenFix.asi"], "widescreen fix found (settings files left out)")
    t.ok(e["covers"].get("portrait", "").endswith("cover.png"), "cover.png in the game folder")
    t.ok(e.get("desktop", "").endswith("epsilon.desktop"), "its menu entry is remembered, no second tile")
    z = g["local:zeta-sandbox"]
    t.ok(z["sandboxed"], "a bwrap launcher is shown as sandboxed")
    t.eq(z["tool"], "GE-Proton10-1", "its Proton build")
    t.eq(z["compat"].endswith("Zeta Sandbox/pfx") and z["prefix"].endswith("pfx/pfx"), True, "pfx/pfx layout")
    eta = g["local:eta-setup"]
    t.ok(eta["exe"].endswith("Eta.exe") and not eta["launch"], "folder with a program only (uninstaller ignored)")
    th = g["desktop:theta-legends"]
    t.ok(th["launch"][0].endswith("run.sh") and "%u" not in th["launch"], "menu entry command without field codes")
    t.eq(links_, {"100": os.path.join(P["apps"], "alpha-link.desktop")}, "a Steam shortcut entry links to its game")


def test_owned():
    from nfua_games import appinfo
    info = appinfo.load(os.path.join(P["steam"], "appcache", "appinfo.vdf"))
    t.eq(len(info), 8, "Steam's app cache read (format 29)")
    for v in (27, 28):
        d = appinfo.parse(appinfo.dumps({5: {"common": {"name": "Five", "type": "game"}}}, v))
        t.eq(d, {"5": {"name": "Five", "type": "game", "oslist": "", "assets": {}, "exes": []}}, "format %d read too" % v)
    t.eq(appinfo.parse(b"junk"), {}, "not an app cache: empty, no error")
    lib = library.scan()
    g = {x["id"]: x for x in lib["games"]}
    o = g["steam:700"]
    t.eq((o["installed"], o["available"], o["origin"], o["oslist"]), (False, False, "local", "windows"),
         "an owned game that is not installed (known from this PC only)")
    t.eq((o["playtime"], o["launch"]), (5, ["steam", "steam://rungameid/700"]), "... its play time and Steam id")
    t.ok("steam:710" not in g and "steam:750" not in g, "DLC and tools are left out")
    t.ok("steam:740" not in g, "an app the account never had is not listed")
    t.ok(g["steam:730"]["covers"].get("portrait", "").endswith("library_600x900.jpg"), "cover from Steam's cache")
    t.eq(lib["counts"]["not_installed"], 2, "count: not installed")
    t.eq(lib["counts"]["all"], 9, "count: installed games unchanged")
    t.ok(library.matches(o, "all", "", "not_installed") and not library.matches(o, "all", "", "installed"),
         "filter: not installed")
    t.ok(library.matches(o, "steam", "owned", "all"), "filter: all + search")
    r = cli("--list", "--not-installed", "--json")
    t.eq(sorted(x["id"] for x in json.loads(r.stdout)["games"]), ["steam:700", "steam:730"], "--list --not-installed")
    # installing: an appmanifest with bytes still to download
    fixtures.manifest(P["steam"], "800", "Being Installed", "Being", flags=1026)
    acf = os.path.join(P["steam"], "steamapps", "appmanifest_800.acf")
    txt = open(acf).read().replace('"SizeOnDisk"', '"BytesToDownload"\t\t"1000"\n\t"BytesDownloaded"\t\t"250"\n\t"SizeOnDisk"')
    open(acf, "w").write(txt)
    b = library.find(library.scan(), "steam:800")
    t.eq((b["installed"], b["installing"], b["progress"]), (False, True, 0.25), "installing: progress from Steam's manifest")
    t.ok(library.is_installed(b), "... shown with the installed games")
    os.remove(acf)
    fixtures.clear_calls(P)
    r = cli("--install", "steam:700")
    t.eq(r.returncode, 0, "--install opens Steam's install dialog")
    end = time.monotonic() + 5
    while time.monotonic() < end and "steam steam://install/700" not in fixtures.calls(P):
        time.sleep(0.05)
    t.ok("steam steam://install/700" in fixtures.calls(P), "... steam://install/<id>")
    r = cli("--uninstall", "steam:100")
    end = time.monotonic() + 5
    while time.monotonic() < end and "steam steam://uninstall/100" not in fixtures.calls(P):
        time.sleep(0.05)
    t.ok(r.returncode == 0 and "steam steam://uninstall/100" in fixtures.calls(P), "--uninstall: Steam's own dialog")
    t.eq(cli("--install", "local:epsilon").returncode, 1, "only Steam games are installed through Steam")
    t.eq(cli("--install", "steam:700", env={"CLAUDECODE": "1"}).returncode, 1, "--install from a Claude session: refused")


def test_wow64():
    from nfua_games import wow64
    d = os.path.join(W, "pe")
    fixtures.pe(os.path.join(d, "a32.exe"), 0x14C)
    fixtures.pe(os.path.join(d, "a64.exe"), 0x8664)
    fixtures.write(os.path.join(d, "text.exe"), "MZ but not a program")
    open(os.path.join(d, "short.exe"), "wb").write(b"MZ")
    t.eq([wow64.pe_arch(os.path.join(d, n)) for n in ("a32.exe", "a64.exe", "text.exe", "short.exe", "none.exe")],
         ["32-bit", "64-bit", None, None, None], "PE header: 32-bit, 64-bit, not a program, cut short, missing")
    lib = library.scan()
    a = library.find(lib, "steam:100")
    t.ok(a["main_exe"].endswith("alpha.exe") and a["arch"] == "32-bit",
         "Steam game: its program from Steam's launch entry (not the bigger launcher)")
    t.eq(library.find(lib, "steam:300")["arch"], "64-bit", "a 64-bit Steam game")
    t.eq(library.find(lib, "steam:200")["arch"], None, "a native game is not looked at")
    e = library.find(lib, "local:epsilon")
    t.ok(e["main_exe"] and e["main_exe"].endswith("Epsilon.exe") and e["arch"] == "32-bit", "local game: 32-bit program found")
    t.eq(wow64.mangohud_32bit(), False, "only the 64-bit MangoHud layer is installed (stand-in folder)")
    snap = links.snapshot()
    pl = launch.plan(e, dict(profiles.DEFAULTS), snap)
    t.eq(pl["start"]["env"].get("PROTON_USE_WOW64"), "1", "32-bit game, overlay wanted, no 32-bit MangoHud: 64-bit mode")
    t.eq(pl["wow64"], {"set": True, "why": "runs in 64-bit mode so the overlay works"}, "... in plain words")
    pl = launch.plan(e, dict(profiles.DEFAULTS, wow64="off"), snap)
    t.ok("PROTON_USE_WOW64" not in pl["start"]["env"], "switched off for the game: not set")
    pl = launch.plan(e, dict(profiles.DEFAULTS, hud="off"), snap)
    t.ok("PROTON_USE_WOW64" not in pl["start"]["env"], "overlay off for the game: not needed")
    pl = launch.plan(e, dict(profiles.DEFAULTS), snap, environ=dict(os.environ, PROTON_USE_WOW64="0"))
    t.ok("PROTON_USE_WOW64" not in pl["start"]["env"] and pl["wow64"]["why"] == "your own setting is used",
         "the user's own PROTON_USE_WOW64 wins")
    fixtures.write(os.path.join(P["layers"], "MangoHud.x86.json"), json.dumps({"layer": {
        "library_path": "/usr/lib/i386-linux-gnu/mangohud/libMangoHud.so"}}))
    pl = launch.plan(e, dict(profiles.DEFAULTS), snap)
    t.ok("PROTON_USE_WOW64" not in pl["start"]["env"] and "32-bit overlay is installed" in pl["wow64"]["why"],
         "a 32-bit MangoHud installed: not needed")
    pl = launch.plan(e, dict(profiles.DEFAULTS, wow64="on"), snap)
    t.eq(pl["start"]["env"].get("PROTON_USE_WOW64"), "1", "switched on for the game: always")
    txt = open(e["launcher"]).read()
    fixtures.write(e["launcher"], txt.replace("#!/bin/sh\n", '#!/bin/sh\nexport PROTON_USE_WOW64="${PROTON_USE_WOW64:-1}"\n'), 0o755)
    pl = launch.plan(e, dict(profiles.DEFAULTS), snap)
    t.ok("PROTON_USE_WOW64" not in pl["start"]["env"] and "launcher decides" in pl["wow64"]["why"],
         "a launcher that sets it itself decides")
    fixtures.write(e["launcher"], txt, 0o755)
    os.remove(os.path.join(P["layers"], "MangoHud.x86.json"))
    c = dict(library.find(lib, "steam:300"), arch="32-bit")         # Proton - Experimental stand-in: no switch
    pl = launch.plan(c, dict(profiles.DEFAULTS), snap, wrapped_cmd=["/bin/true"])
    t.ok("PROTON_USE_WOW64" not in pl["start"]["env"] and "no 64-bit mode" in pl["wow64"]["why"],
         "a Proton build without the switch: not set, and why")
    pl = launch.plan(a, dict(profiles.DEFAULTS), snap, wrapped_cmd=["/bin/true"], environ={"SteamAppId": "100"})
    t.eq(pl["start"]["env"].get("PROTON_USE_WOW64"), "1", "Steam game behind the launch option: set in its environment")
    pl = launch.plan(dict(a, launch_options="MANGOHUD=1 %command%"), dict(profiles.DEFAULTS), snap)
    t.ok(any("Use Game Library settings" in n for n in pl["notes"]), "Steam start without the launch option: the switch is suggested")
    pl = launch.plan(library.find(lib, "steam:300"), dict(profiles.DEFAULTS), snap, wrapped_cmd=["/bin/true"])
    t.ok("PROTON_USE_WOW64" not in pl["start"]["env"], "a 64-bit game: never")
    p = profiles.set_fields("local:epsilon", {"wow64": "off"})
    t.eq(p["wow64"], "off", "per-game field wow64")
    profiles.set_fields("local:epsilon", {"wow64": "auto"})
    t.raises(ValueError, lambda: profiles.set_fields("local:epsilon", {"wow64": "maybe"}), "wow64: auto / on / off only")


def test_library():
    lib = library.scan()
    ids = [g["id"] for g in lib["games"]]
    t.eq(ids[0], "steam:100", "newest played first")
    t.eq(lib["counts"]["all"], 9, "all games counted")
    t.eq(lib["counts"]["steam"], 5, "Steam games + shortcut")
    a = library.find(lib, "steam:100")
    t.ok(a["desktop"].endswith("alpha-link.desktop"), "the desktop entry is attached to the Steam game")
    t.eq(library.find(lib, "100")["id"], "steam:100", "find by app id")
    t.eq(library.find(lib, "gamma quest")["id"], "steam:300", "find by name, any case")
    t.ok(library.find(lib, "local:eta-setup")["needs_setup"], "a folder without launcher needs setting up")
    t.ok(not library.find(lib, "local:epsilon")["needs_setup"], "a folder with a launcher does not")
    out = json.dumps(lib)
    t.ok(fixtures.SECRET not in out, "sign-in data of localconfig.vdf never appears in the output")
    t.ok("SharedAuth" not in out and "apptickets" not in out, "... not even the key names")
    library.add_session("local:epsilon", 3600 * 2 + 125, end=fixtures.NOW - 10)
    lib = library.scan()
    e = library.find(lib, "local:epsilon")
    t.eq(e["playtime"], 122, "own play time of local games (minutes)")
    t.eq(e["last_played"], fixtures.NOW - 10, "own last played")
    t.ok(library.matches(e, "local") and not library.matches(e, "steam"), "views: local / steam")
    t.ok(library.matches(e, "all", "EPS") and not library.matches(e, "all", "zzz"), "search")


def test_profiles():
    t.eq(profiles.get("steam:100"), profiles.DEFAULTS, "defaults for an unknown game")
    p = profiles.set_fields("steam:100", {"game_mode": "on", "fps_cap": "141", "favourite": "yes"})
    t.eq((p["game_mode"], p["fps_cap"], p["favourite"]), ("on", 141, True), "fields stored, typed")
    with open(profiles.path()) as f:
        stored = json.load(f)["games"]["steam:100"]
    t.eq(stored, {"game_mode": "on", "fps_cap": 141, "favourite": True}, "only changed fields are stored")
    t.raises(ValueError, lambda: profiles.set_fields("steam:100", {"fps_cap": 5, "hud": "pro"}), "cap below 10 refused")
    t.eq(profiles.get("steam:100")["hud"], "default", "all or nothing: the good field of a bad call was not stored")
    t.raises(ValueError, lambda: profiles.set_fields("steam:100", {"hud": "huge"}), "unknown HUD preset")
    t.raises(ValueError, lambda: profiles.set_fields("steam:100", {"bogus": 1}), "unknown field")
    t.raises(ValueError, lambda: profiles.set_fields("steam:100", {"env": "1BAD=x"}), "bad environment name")
    t.raises(ValueError, lambda: profiles.set_fields("steam:100", {"cover": "relative.png"}), "cover needs a full path")
    p = profiles.set_fields("steam:100", {"game_mode": "default", "fps_cap": 0, "favourite": False})
    t.eq(p, profiles.DEFAULTS, "back to defaults")
    with open(profiles.path()) as f:
        t.eq(json.load(f)["games"], {}, "a game with only defaults is removed from the file")
    t.eq(profiles.parse_env('A=1 B="two words"'), [("A", "1"), ("B", "two words")], "environment parsing")


def test_links():
    snap = links.snapshot()
    t.eq(snap["available"], {links.GAMEMODE: True, links.PRESETS: True, links.OVERLAY: True}, "the three programs found")
    t.eq(snap["cpu_mode"], "auto", "Game Mode CPUs read")
    t.eq([p["id"] for p in snap["presets"]], ["max-fps", "smooth", "normal"], "presets listed")
    t.eq(snap["hud"], "pro", "overlay HUD preset read")
    env, wrap = links.split_line(snap["gamemode_line"])
    t.eq([k for k, _v in env], ["MANGOHUD", "MANGOHUD_CONFIG"], "Game Mode's line: environment part")
    t.ok(wrap[-1] == "--run" and wrap[0].endswith("nfua-gamemode"), "Game Mode's line: wrapper part")
    line = links.hud_env("detailed")
    t.ok(line and "fps_metrics=avg+0.01+0.001" in line and line.endswith("custom_text_center=detailed"),
         "per-game HUD line from --hud-env ('+' lists kept)")
    t.ok(snap["hud_env"], "the snapshot knows --hud-env is there")
    t.eq(links.hud_env("huge"), None, "an unknown preset: None")
    set_state(leaky_hud_env=True)
    line = links.hud_env("pro")
    t.ok("no_display" not in line and "fps_limit" not in line and "toggle_hud" not in line and line.endswith("=pro"),
         "keys of others (hiding, frame cap, keys) are dropped from the line")
    set_state(leaky_hud_env=False, old_overlay=True)
    t.eq(links.overlay_hud(), None, "an overlay without the HUD key: None, no error")
    t.eq(links.hud_env("pro"), None, "an overlay without --hud-env: None, no error")
    t.eq(links.snapshot()["hud_env"], False, "... and the snapshot says so")
    set_state(old_overlay=False)


def set_state(**kw):
    st = json.load(open(P["state"])) if os.path.exists(P["state"]) else {}
    st.update(kw)
    json.dump(st, open(P["state"], "w"))


def lib_game(gid):
    return library.find(library.scan(with_running=False), gid)


def test_plans():
    snap = links.snapshot()
    a = lib_game("steam:100")
    pl = launch.plan(a, dict(profiles.DEFAULTS), snap)
    t.eq(pl["start"]["argv"][1:], ["steam://rungameid/100"], "Steam game: started by Steam")
    t.eq((pl["before"], pl["after"]), ([], []), "defaults: nothing before or after")
    t.ok(len(pl["notes"]) == 1 and "Use Game Library settings" in pl["notes"][0] and "%command%" not in pl["notes"][0],
         "Steam game without MangoHud in its options: a plain note (no code) points at the switch")
    t.eq(pl["launch_option"], "PROTON_LOG=1 nfua-games --run %command%", "... the line itself, built from its own options")
    pl = launch.plan(dict(a, launch_options="MANGOHUD=1 %command%", arch="64-bit"), dict(profiles.DEFAULTS), snap)
    t.eq(pl["notes"], [], "MangoHud already in its own options (64-bit game): no note")
    # MangoHud loaded by default (hidden, shared file) in games the Game Library starts
    e0 = lib_game("local:epsilon")
    pl = launch.plan(e0, dict(profiles.DEFAULTS), snap)
    t.eq(pl["start"]["env"].get("MANGOHUD"), "1", "default choices: MangoHud is loaded (Alt+R can show it)")
    t.ok(pl["start"]["env"].get("MANGOHUD_CONFIG", "").startswith("read_cfg,no_display"),
         "... hidden, with Game Mode's settings and the shared file")
    t.ok(pl["start"]["argv"][0].endswith("Epsilon.sh"), "... and without Game Mode's wrapper")
    pl = launch.plan(e0, dict(profiles.DEFAULTS), snap, environ=dict(os.environ, MANGOHUD="0"))
    t.ok("MANGOHUD" not in pl["start"]["env"], "a MANGOHUD=0 of the user's is kept when the game has no layout of its own")
    pl = launch.plan(e0, dict(profiles.DEFAULTS, hud="pro"), snap, environ=dict(os.environ, MANGOHUD="0"))
    t.eq(pl["start"]["env"].get("MANGOHUD"), "1", "... a layout chosen for the game loads it anyway")
    # Steam's launch option built from the game's own options, nothing lost
    lo = lambda text: launch.launch_option(dict(a, launch_options=text))  # noqa: E731
    t.eq(lo(""), "nfua-games --run %command%", "launch option: plain")
    t.eq(lo("/opt/x/keep-game-settings %command%"), "nfua-games --run -- /opt/x/keep-game-settings %command%",
         "launch option: another wrapper stays in the chain, after --run --")
    t.eq(lo("OBS_VKCAPTURE=1 %command%"), "OBS_VKCAPTURE=1 nfua-games --run %command%",
         "launch option: variables stay in front")
    t.eq(lo("A=1 B='x y' gamemoderun %command% -novid"),
         "A=1 'B=x y' nfua-games --run -- gamemoderun %command% -novid", "launch option: variables, wrapper, arguments")
    t.eq(lo("-novid -console"), "nfua-games --run %command% -novid -console", "launch option: plain game arguments")
    t.eq(lo("nfua-games --run -- x %command%"), "nfua-games --run %command%", "launch option: already there")
    prof = dict(profiles.DEFAULTS, cpu_mode="manual", hud="detailed", preset="max-fps", fps_cap=141)
    pl = launch.plan(a, prof, snap)
    whats = [s["what"] for s in pl["before"]]
    t.eq(whats, ["Game Mode CPUs: manual", "Performance overlay: detailed", "Preset: Max FPS"], "steps before the start")
    t.eq([s["what"] for s in pl["after"]], ["Game Mode CPUs back to auto", "Performance overlay back to pro",
                                            "Preset: back to Normal"], "steps after the game quits")
    t.ok(pl["before"][2]["argv"][-3:] == ["--apply", "max-fps", "--quiet"], "preset applied quietly")
    t.ok(any("Use Game Library settings" in n for n in pl["notes"]), "frame cap on a Steam game: the note points at the switch")
    t.ok(pl["wait"], "with steps after: the Game Library waits for the game")
    pl = launch.plan(a, dict(prof, restore_after=False), snap)
    t.eq(pl["after"], [], "nothing put back when 'put back' is off")
    c = lib_game("steam:300")
    pl = launch.plan(c, prof, snap)
    t.ok(pl["delegated"] and pl["before"] == [] and pl["after"] == [], "launch option has the wrapper: it does the work")
    e = lib_game("local:epsilon")
    pl = launch.plan(e, dict(profiles.DEFAULTS, game_mode="on", fps_cap=90, env="EXTRA_X=7"), snap)
    argv = pl["start"]["argv"]
    t.ok(argv[0].endswith("nfua-gamemode") and argv[1] == "--run" and argv[2].endswith("Epsilon.sh"),
         "Game Mode on: started through Game Mode's --run")
    env = pl["start"]["env"]
    t.eq((env.get("MANGOHUD"), env.get("DXVK_FRAME_RATE"), env.get("VKD3D_FRAME_RATE"), env.get("EXTRA_X")),
         ("1", None, None, "7"), "MangoHud from Game Mode's line, single frame cap (no DXVK/VKD3D stacking), extra environment")
    t.ok("DXVK_FRAME_RATE" in pl["start"]["unset"] and "VKD3D_FRAME_RATE" in pl["start"]["unset"],
         "DXVK/VKD3D frame rate variables unset when MangoHud limiter is active")
    t.ok(env["MANGOHUD_CONFIG"].startswith("read_cfg,no_display") and env["MANGOHUD_CONFIG"].endswith("fps_limit=90"),
         "MangoHud's own frame cap added to Game Mode's settings")
    pl = launch.plan(e, dict(profiles.DEFAULTS, hud="off", fps_cap=90), snap)
    t.eq((pl["start"]["env"].get("MANGOHUD"), pl["start"]["env"].get("DXVK_FRAME_RATE"),
          pl["start"]["env"].get("VKD3D_FRAME_RATE"), pl["start"]["unset"]),
         ("0", "90", "90", ["MANGOHUD_CONFIG"]), "overlay off: uses DXVK/VKD3D frame cap instead of MangoHud")
    pl = launch.plan(e, dict(profiles.DEFAULTS, hud="off"), snap)
    t.eq((pl["start"]["env"].get("MANGOHUD"), pl["start"]["unset"]), ("0", ["MANGOHUD_CONFIG"]), "overlay off: no MangoHud")
    st = json.load(open(P["state"])) if os.path.exists(P["state"]) else {}
    snap_on = dict(snap, gamemode={"on": True})
    pl = launch.plan(e, dict(profiles.DEFAULTS, game_mode="off"), snap_on)
    t.eq([s["what"] for s in pl["before"]], ["Game Mode off (it is off for this game)"], "Game Mode off for this game")
    t.eq([s["what"] for s in pl["after"]], ["Game Mode back on"], "... and restores Game Mode on exit")
    inner = dict(os.environ, NFUA_GAMEMODE_GAME="1")
    pl = launch.plan(e, dict(profiles.DEFAULTS, game_mode="on", fps_cap=60), snap, environ=inner)
    t.ok(pl["start"]["argv"][0].endswith("Epsilon.sh"), "inside Game Mode's --run (NFUA_GAMEMODE_GAME=1): not wrapped twice")
    t.eq(pl["start"]["env"].get("DXVK_FRAME_RATE"), None, "... no DXVK cap stacked when MangoHud is active")
    t.ok("fps_limit=60" in pl["start"]["env"].get("MANGOHUD_CONFIG", ""), "... MangoHud cap still applies")
    t.ok(any("not added a second time" in n for n in pl["notes"]), "... and the plan says why")
    pl = launch.plan(e, dict(profiles.DEFAULTS, game_mode="off"), snap_on, environ=inner)
    t.eq(pl["before"], [], "inside Game Mode's --run: 'off for this game' does not switch it off from inside")
    eta = lib_game("local:eta-setup")
    t.ok(launch.plan(eta, None, snap)["refused"], "a game that needs setting up is refused with a reason")
    none = {"available": {}, "presets": None}
    pl = launch.plan(e, dict(profiles.DEFAULTS, cpu_mode="auto", hud="pro", preset="max-fps", game_mode="on"), none)
    t.eq(len(pl["notes"]), 4, "missing programs: one note each, the game still starts")
    t.eq(pl["start"]["argv"][0][-10:], "Epsilon.sh", "... without Game Mode's wrapper")
    set_state(old_overlay=True)
    old = dict(snap, hud=None, hud_env=False)
    pl = launch.plan(e, dict(profiles.DEFAULTS, hud="pro"), old)
    t.ok(any("no Performance overlay setting" in n for n in pl["notes"]), "an overlay without the HUD setting is named")
    pl = launch.plan(e, dict(profiles.DEFAULTS, hud="detailed"), snap)
    t.eq([x["what"] for x in pl["before"]], ["Performance overlay: detailed"],
         "an overlay without --hud-env: the global layout is switched for the game ...")
    t.eq([x["what"] for x in pl["after"]], ["Performance overlay back to pro"], "... and back after")
    set_state(old_overlay=False)
    # the per-game HUD line (--hud-env) when the start's environment reaches the game
    pl = launch.plan(e, dict(profiles.DEFAULTS, hud="detailed", fps_cap=90), snap)
    cfg = pl["start"]["env"].get("MANGOHUD_CONFIG", "")
    t.eq((pl["before"], pl["after"]), ([], []), "per-game HUD: the overlay's own choice is not touched")
    t.eq(pl["start"]["env"].get("MANGOHUD"), "1", "... MangoHud is loaded")
    t.ok(cfg.startswith("read_cfg,no_display"), "... with Game Mode's settings (hidden until the HUD key, shared file read)")
    t.ok("fps_metrics=avg+0.01+0.001" in cfg and "custom_text_center=detailed" in cfg, "... plus the layout's line")
    t.ok(cfg.endswith(",fps_limit=90") and cfg.index("custom_text_center") < cfg.index("fps_limit"),
         "... and the game's frame cap after it (only cap in the line)")
    t.ok(any("for this game only" in n for n in pl["notes"]), "... the plan says so")
    fixtures.clear_calls(P)
    pl = launch.plan(e, dict(profiles.DEFAULTS, hud="detailed"), snap, lookup=False)
    t.ok(not any("--hud-env" in c for c in fixtures.calls(P)), "window plans (lookup=False) start no program")
    t.ok(any("for this game only" in n for n in pl["notes"]) and pl["before"] == [], "... and say the same")
    own_cfg = dict(os.environ, MANGOHUD="1", MANGOHUD_CONFIG="fps,frametime")
    pl = launch.plan(e, dict(profiles.DEFAULTS, hud="detailed"), snap, environ=own_cfg)
    t.eq([x["what"] for x in pl["before"]], ["Performance overlay: detailed"],
         "a MangoHud setting without read_cfg is left alone: the global layout is used instead")
    t.eq(pl["start"]["env"].get("MANGOHUD_CONFIG"), None, "... and MANGOHUD_CONFIG is not changed")
    own = {"id": "local:own", "name": "Own", "source": "local", "launch": [], "exe": os.path.join(P["W"], "Other", "delta.exe"),
           "tool": "GE-Proton10-1", "compat": os.path.join(P["W"], "own-prefix"), "launch_options": "-x", "folder": ""}
    pl = launch.plan(own, dict(profiles.DEFAULTS), snap)
    t.ok(pl["start"]["argv"][0].endswith("GE-Proton10-1/proton") and pl["start"]["argv"][1:3] == ["run", own["exe"]],
         "an added game runs through its Proton build")
    t.eq(pl["start"]["env"]["STEAM_COMPAT_DATA_PATH"], own["compat"], "... in its own prefix")
    t.eq(pl["start"]["argv"][-1], "-x", "... with its arguments")


def test_gate():
    t.eq(launch.gate({"CLAUDECODE": "1"}), launch.GATE_TEXT, "a Claude session is refused")
    t.ok(launch.gate({"NFUA_GAMES_READONLY": "1"}), "read-only mode is refused")
    t.ok(launch.gate({"NFUA_TEST": "1"}) is not None or launch.gate({k: v for k, v in os.environ.items()
                                                                       if k != "NFUA_GAMES_FENCE"}) is not None,
         "a test harness without a fence starts nothing")
    t.eq(launch.gate(), None, "in this test: the fence is set")
    t.eq(launch.fenced(["/usr/bin/true"]), "/usr/bin/true is outside the test fence", "a program outside the fence")
    t.eq(launch.fenced([os.path.join(P["bin"], "steam")]), None, "a stand-in inside the fence")
    t.eq(launch.fenced([sys.executable, launch.OWN_RUN, "--play-wait", "x"]), None, "its own run.py may run")
    r = cli("--play", "steam:100", env={"CLAUDE_TEST_GATE": "1"})
    t.eq(r.returncode, 1, "--play from a Claude session: refused (exit 1)")
    t.ok("automation session" in r.stderr, "... with the reason")
    r = cli("--profile", "steam:100", "favourite=true", env={"CLAUDECODE": "1"})
    t.eq(r.returncode, 1, "--profile changes from a Claude session: refused")
    r = cli("--tool", "steam:100", "winecfg", env={"CLAUDECODE": "1"})
    t.eq(r.returncode, 1, "prefix tools from a Claude session: refused")
    r = cli("--plan", "steam:100", env={"CLAUDECODE": "1"})
    t.eq(r.returncode, 0, "--plan is allowed in a Claude session")
    r = cli("--list", "--json", env={"CLAUDECODE": "1"})
    t.eq(r.returncode, 0, "--list is allowed in a Claude session")
    for marker in ("ANTIGRAVITY_AGENT", "AGY_SESSION"):
        t.eq(launch.gate({marker: "1"}), launch.GATE_TEXT, "agent session (%s) is refused" % marker)
        t.eq(cli("--play", "steam:100", env={marker: "1"}).returncode, 1, "--play refused under %s" % marker)
        t.eq(cli("--profile", "steam:100", "favourite=true", env={marker: "1"}).returncode, 1,
             "--profile refused under %s" % marker)
        t.eq(cli("--plan", "steam:100", env={marker: "1"}).returncode, 0, "--plan allowed under %s" % marker)


def test_play():
    fixtures.clear_calls(P)
    profiles.set_fields("local:epsilon", {"game_mode": "on", "cpu_mode": "manual", "fps_cap": 75})
    e = lib_game("local:epsilon")
    res = launch.play(e)
    calls = fixtures.calls(P)
    t.ok(res["waited"] and res["rc"] == 0, "local game: started and waited for")
    t.ok(any(c.startswith("nfua-gamemode --set cpu_mode=manual") for c in calls), "CPUs set before the start")
    t.ok(any(c.startswith("nfua-gamemode --run") for c in calls), "the game ran through Game Mode's wrapper")
    started = [c for c in calls if c.startswith("epsilon-started")]
    t.ok(started and "MANGOHUD=1" in started[0] and "DXVK_FRAME_RATE= " in started[0] and "fps_limit=75" in started[0],
         "the game got its single frame limiter environment", started)
    t.ok(calls and calls[-1] == "nfua-gamemode --set cpu_mode=auto", "CPUs put back after the game quit")
    lib = library.scan()
    g = library.find(lib, "local:epsilon")
    t.ok(g["last_played"] >= int(time.time()) - 30, "last played updated")
    t.ok(os.path.isfile(launch.log_file(e)) and "Epsilon.sh" in open(launch.log_file(e)).read(), "start log written")
    t.eq(library.running_own(), {}, "not marked running any more")
    profiles.set_fields("local:epsilon", {"game_mode": "default", "cpu_mode": "default", "fps_cap": 0})
    # Steam game with a step after: waits for AppId=<id> to come and go
    fixtures.clear_calls(P)
    profiles.set_fields("steam:100", {"hud": "minimal"})
    a = lib_game("steam:100")
    t0 = time.monotonic()
    res = launch.play(a)
    calls = fixtures.calls(P)
    acts = [c for c in calls if c.startswith(("nfua-overlay --set", "steam "))]
    t.eq(acts[:2], ["nfua-overlay --set hud_preset=minimal", "steam steam://rungameid/100"], "Steam: step, then Steam")
    t.eq(calls[-1], "nfua-overlay --set hud_preset=pro", "after the game left: overlay put back")
    t.ok(res["waited"] and time.monotonic() - t0 >= 1.5, "it waited for the game (AppId process) to end")
    profiles.set_fields("steam:100", {"hud": "default"})
    # Steam game without steps: does not wait
    fixtures.clear_calls(P)
    res = launch.play(a)
    t.ok(not res["waited"], "nothing to put back: the start returns at once")
    # the play-wait path of the command line, detached from the window
    fixtures.clear_calls(P)
    r = cli("--play", "desktop:theta-legends")
    t.eq(r.returncode, 0, "--play returns at once")
    end = time.monotonic() + 10
    while time.monotonic() < end and "theta-started" not in fixtures.calls(P):
        time.sleep(0.1)
    t.ok("theta-started" in fixtures.calls(P), "... and the game starts in the background")
    # Settings: Ask before starting a game (confirm_play) asks "Start <game>?" first
    from nfua_games import store
    store.save("confirm_play", "true")
    try:
        fixtures.clear_calls(P)
        r = cli("--play", "desktop:theta-legends", env={"DISPLAY": "", "WAYLAND_DISPLAY": ""})
        t.eq(r.returncode, 1, "confirm_play on and no screen: --play is refused (exit 1)", r.stderr)
        t.ok("--yes" in r.stderr, "... and says --yes starts it anyway", r.stderr)
        time.sleep(1)
        t.eq(fixtures.calls(P), [], "... nothing started")
        if os.environ.get("DISPLAY"):           # the private Xvfb of this suite
            p = subprocess.Popen(RUN + ["--play", "desktop:theta-legends"], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
            seen, end = False, time.monotonic() + 20
            while time.monotonic() < end and not seen and p.poll() is None:
                tree = subprocess.run(["xwininfo", "-root", "-tree"], capture_output=True, text=True).stdout
                seen = "Start Theta Legends" in tree
                time.sleep(0.2)
            t.ok(seen, "with a screen: the question \"Start Theta Legends\" is shown")
            time.sleep(1)
            t.eq(fixtures.calls(P), [], "... and the game waits for the answer")
            p.terminate()
            p.wait(10)
            time.sleep(0.5)
            t.eq(fixtures.calls(P), [], "... no answer: nothing started")
        r = cli("--play", "desktop:theta-legends", "--yes")
        t.eq(r.returncode, 0, "--play GAME --yes: no question")
        end = time.monotonic() + 10
        while time.monotonic() < end and "theta-started" not in fixtures.calls(P):
            time.sleep(0.1)
        t.ok("theta-started" in fixtures.calls(P), "... and the game starts")
    finally:
        store.save("confirm_play", "false")


def test_wrap():
    fixtures.clear_calls(P)
    profiles.set_fields("steam:300", {"fps_cap": 120, "game_mode": "on", "hud": "detailed"})
    game = os.path.join(P["W"], "fake-game.sh")
    fixtures.write(game, "#!/bin/sh\necho fake-game DXVK=$DXVK_FRAME_RATE MANGO=$MANGOHUD \"$@\" >> '%s'\n"
                   "echo cfg=$MANGOHUD_CONFIG >> '%s'\nexit 7\n" % (P["calls"], P["calls"]), 0o755)
    profiles.set_fields("steam:300", {"cpu_mode": "manual"})
    r = cli("--run", game, "-arg", env={"SteamAppId": "300"})
    calls = fixtures.calls(P)
    t.eq(r.returncode, 7, "the launch option passes the game's exit code on")
    t.ok("nfua-gamemode --set cpu_mode=manual" in calls, "steps before the game")
    t.ok(any(c.startswith("nfua-gamemode --run") for c in calls), "Game Mode's wrapper")
    t.ok("fake-game DXVK= MANGO=1 -arg" in calls, "the game's environment and single frame cap (no DXVK stacking)")
    cfg = [c for c in calls if c.startswith("cfg=")]
    t.ok(cfg and "custom_text_center=detailed" in cfg[0] and cfg[0].endswith("fps_limit=120"),
         "the game's own HUD layout and frame cap in MANGOHUD_CONFIG")
    t.ok(not any(c.startswith("nfua-overlay --set") for c in calls), "the overlay's global layout is never touched")
    t.eq(calls[-1], "nfua-gamemode --set cpu_mode=auto", "steps after the game")
    profiles.set_fields("steam:300", {"cpu_mode": "default"})
    fixtures.clear_calls(P)
    r = cli("--run", game, "-arg", env={"SteamAppId": "300", "NFUA_GAMEMODE_GAME": "1",
                                       "DXVK_FRAME_RATE": "144", "VKD3D_FRAME_RATE": "144"})
    calls = fixtures.calls(P)
    t.eq(r.returncode, 7, "nested in Game Mode's line: exit code passed on")
    t.ok(not any(c.startswith("nfua-gamemode --run") for c in calls), "... Game Mode's wrapper is not added again")
    t.ok("fake-game DXVK= MANGO=1 -arg" in calls, "... inherited DXVK_FRAME_RATE stripped when MangoHud cap is active")
    t.ok(any(c.startswith("cfg=") and "custom_text_center=detailed" in c for c in calls), "... and its HUD layout")
    fixtures.clear_calls(P)
    r = cli("--run", game, env={"SteamAppId": "999999"})
    t.eq((r.returncode, [c for c in fixtures.calls(P) if not c.startswith("nfua-gamemode --launch-option")]),
         (7, ["fake-game DXVK= MANGO=1", "cfg=read_cfg,no_display,output_folder=/tmp/x"]),
         "an unknown game runs, only MangoHud (hidden, Game Mode's settings) is added")
    fixtures.clear_calls(P)
    r = cli("--run", game, env={"SteamAppId": "300", "CLAUDECODE": "1"})
    t.eq((r.returncode, fixtures.calls(P)), (7, ["fake-game DXVK= MANGO=", "cfg="]),
         "from a Claude session: the game runs untouched, nothing is changed")
    profiles.set_fields("steam:300", {"fps_cap": 0, "game_mode": "default", "hud": "default"})
    # a chain with another wrapper of the user's (a settings keeper that needs Steam's variables)
    keeper = os.path.join(P["W"], "keep-settings")
    fixtures.write(keeper, "#!/bin/bash\necho keeper-start app=$SteamAppId compat=$STEAM_COMPAT_DATA_PATH >> '%s'\n"
                   "\"$@\"\nrc=$?\necho keeper-end rc=$rc >> '%s'\nexit $rc\n" % (P["calls"], P["calls"]), 0o755)
    fixtures.clear_calls(P)
    r = cli("--run", "--", keeper, game, "-arg", env={"SteamAppId": "100", "STEAM_COMPAT_DATA_PATH": "/compat/100"})
    calls = fixtures.calls(P)
    t.eq(r.returncode, 7, "chain with a settings keeper: the game's exit code comes through")
    t.ok("keeper-start app=100 compat=/compat/100" in calls, "... the keeper runs with Steam's variables")
    t.ok("fake-game DXVK= MANGO=1 -arg" in calls, "... the game runs inside it with MangoHud loaded")
    t.eq(calls[-1], "keeper-end rc=7", "... and the keeper ends after the game")
    profiles.set_fields("steam:100", {"game_mode": "on"})
    fixtures.clear_calls(P)
    r = cli("--run", "--", keeper, game, env={"SteamAppId": "100"})
    calls = fixtures.calls(P)
    gm = [i for i, c in enumerate(calls) if c.startswith("nfua-gamemode --run")]
    ks = [i for i, c in enumerate(calls) if c.startswith("keeper-start")]
    t.ok(gm and ks and gm[0] < ks[0] and r.returncode == 7, "with Game Mode on: Game Mode, then the keeper, then the game")
    profiles.set_fields("steam:100", {"game_mode": "default"})


def test_tools():
    a = lib_game("steam:100")
    tp = launch.tool_plan(a, "winecfg")
    t.ok(tp["argv"][0].endswith("GE-Proton10-1/proton") and tp["argv"][1:] == ["run", "winecfg"], "Wine settings: its Proton")
    t.eq(tp["env"]["SteamAppId"], "100", "... with the game's id")
    t.ok(tp["env"]["STEAM_COMPAT_DATA_PATH"].endswith("compatdata/100"), "... in its prefix")
    t.ok(launch.tool_plan(lib_game("steam:200"), "winecfg")["refused"], "native game: no Wine settings")
    t.eq(launch.tool_plan(a, "prefix")["argv"][-1][-7:], "drive_c", "open the prefix at drive C")
    t.ok(launch.tool_plan(lib_game("steam:200"), "logs")["refused"], "no log yet: a reason")
    t.ok(launch.tool_plan(a, "logs")["argv"][-1].endswith("100.log"), "the start log of a game started here")
    t.ok(launch.tool_plan(a, "nope")["refused"], "unknown tool")
    fixtures.clear_calls(P)
    launch.run_tool(a, "winecfg")
    end = time.monotonic() + 5
    while time.monotonic() < end and not fixtures.calls(P):
        time.sleep(0.05)
    t.ok(any(c.startswith("ge-proton run winecfg") for c in fixtures.calls(P)), "Wine settings started (stand-in)")


def test_cli():
    r = cli("--list", "--json")
    d = json.loads(r.stdout)
    t.eq((r.returncode, len(d["games"])), (0, 9), "--list --json")
    t.ok(fixtures.SECRET not in r.stdout, "--list never shows sign-in data")
    r = cli("--list")
    t.ok(r.returncode == 0 and "Alpha Strike" in r.stdout and "9 games" in r.stdout, "--list as text")
    r = cli("--show", "Alpha Strike")
    t.eq(json.loads(r.stdout)["appid"], "100", "--show by name")
    r = cli("--show", "nothing-like-this")
    t.eq(r.returncode, 1, "--show of an unknown game: exit 1")
    r = cli("--plan", "local:epsilon")
    t.ok(json.loads(r.stdout)["start"]["argv"][0].endswith("Epsilon.sh"), "--plan")
    r = cli("--profile", "steam:200", "favourite=true", "fps_cap=144")
    t.eq((r.returncode, json.loads(r.stdout)["fps_cap"]), (0, 144), "--profile sets fields")
    r = cli("--profile", "steam:200", "fps_cap=2")
    t.eq(r.returncode, 1, "--profile refuses a bad value")
    r = cli("--profile", "steam:200")
    t.eq(json.loads(r.stdout)["favourite"], True, "--profile shows the fields")
    cli("--profile", "steam:200", "favourite=false", "fps_cap=0")
    r = cli("--profile-fields")
    t.ok("fps_cap" in r.stdout and "game_mode" in r.stdout, "--profile-fields")
    r = cli("--launch-option")
    t.eq(r.stdout.strip(), "nfua-games --run %command%", "--launch-option")
    r = cli("--launch-option", "steam:100")
    t.eq(r.stdout.strip(), "PROTON_LOG=1 nfua-games --run %command%", "--launch-option GAME keeps its own options")
    r = cli("--get", "tile_size")
    t.eq(r.stdout.strip(), '"large"', "--get")
    r = cli("--set", "tile_size=small")
    t.eq(r.returncode, 0, "--set (window not open)")
    t.eq(cli("--get", "tile_size").stdout.strip(), '"small"', "... stored")
    t.eq(cli("--set", "tile_size=giant").returncode, 1, "--set refuses a bad value")
    cli("--set", "tile_size=large")
    r = cli("--version")
    t.ok(r.stdout.startswith("nfua-games "), "--version")
    t.eq(cli("--bogus").returncode, 2, "unknown argument: exit 2")
    t.eq(cli("--tool", "steam:100").returncode, 2, "--tool without a tool: exit 2")
    r = cli("--tool", "steam:100", "winecfg", "--plan")
    t.ok(json.loads(r.stdout)["argv"][1:] == ["run", "winecfg"], "--tool --plan")
    r = cli("--keys")
    t.ok("tile_size" in r.stdout, "--keys")


def test_sessions_and_recovery():
    """Perf P0-7: ref-counted on-disk sessions (overlapping games, first game's originals kept,
    no mid-game restore, crash recovery via --recover / --steam-watch --start, subreaper wait)."""
    from nfua_games import sessions
    fixtures.clear_calls(P)
    set_state(cpu_mode="auto", hud_preset="pro", gm_on=True)
    if os.path.exists(sessions.session_file()):
        os.remove(sessions.session_file())

    # Two overlapping games: A (steam:300) starts first, B (steam:100) starts while A runs,
    # A exits BEFORE B exits -> restore must wait until B exits and restore A's originals ("auto", "pro")!
    profiles.set_fields("steam:300", {"cpu_mode": "manual", "hud": "minimal", "preset": "max-fps"})
    profiles.set_fields("steam:100", {"cpu_mode": "off", "game_mode": "off"})
    g_a = os.path.join(P["W"], "game-a.sh")
    g_b = os.path.join(P["W"], "game-b.sh")
    a_started = os.path.join(P["W"], "a.started")
    a_stop = os.path.join(P["W"], "a.stop")
    b_started = os.path.join(P["W"], "b.started")
    b_stop = os.path.join(P["W"], "b.stop")
    for p in (a_started, a_stop, b_started, b_stop):
        if os.path.exists(p):
            os.remove(p)
    fixtures.write(g_a, "#!/bin/sh\ntouch '%s'\nwhile [ ! -f '%s' ]; do sleep 0.05; done\n" % (a_started, a_stop), 0o755)
    fixtures.write(g_b, "#!/bin/sh\ntouch '%s'\nwhile [ ! -f '%s' ]; do sleep 0.05; done\n" % (b_started, b_stop), 0o755)

    # MANGOHUD_CONFIG without read_cfg forces global hud_preset switch (saved & reverted via sessions)
    env_a = dict(os.environ, SteamAppId="300", MANGOHUD="1", MANGOHUD_CONFIG="fps")
    env_b = dict(os.environ, SteamAppId="100")
    pa = subprocess.Popen(RUN + ["--run", g_a], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env_a, text=True)
    end = time.monotonic() + 10
    while time.monotonic() < end and not os.path.exists(a_started):
        time.sleep(0.05)
    t.ok(os.path.exists(a_started) and os.path.isfile(sessions.session_file()),
         "game A active: session record written on disk")
    pb = subprocess.Popen(RUN + ["--run", g_b], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env_b, text=True)
    end = time.monotonic() + 10
    while time.monotonic() < end and not os.path.exists(b_started):
        time.sleep(0.05)
    t.ok(os.path.exists(b_started), "game B started concurrently while A runs")
    rec_mid = json.load(open(sessions.session_file()))
    t.eq(len(rec_mid["active"]), 2, "two active sessions ref-counted on disk")
    t.ok(any("cpu_mode=auto" in a for a in rec_mid["restore"]["cpu_mode"]["argv"]),
         "first game's original cpu_mode=auto preserved (not overwritten by B)")
    calls_before_a_exit = fixtures.calls(P)
    t.ok(not any(c == "nfua-gamemode --off" for c in calls_before_a_exit),
         "game B does not switch Game Mode off while game A is running")

    # Stop A first while B is still running -> NO restore runs yet
    open(a_stop, "w").close()
    t.eq(pa.wait(timeout=10), 0, "game A exited cleanly")
    calls_after_a = fixtures.calls(P)
    t.ok(not any(c.startswith("nfua-presets --restore") for c in calls_after_a),
         "game A exiting first does NOT restore presets under running game B")
    t.ok(not any(c == "nfua-gamemode --set cpu_mode=auto" for c in calls_after_a),
         "game A exiting first does NOT restore cpu_mode under running game B")
    t.eq(len(json.load(open(sessions.session_file()))["active"]), 1, "one active session remains")

    # Now stop B (last active session) -> all originals revert!
    open(b_stop, "w").close()
    t.eq(pb.wait(timeout=10), 0, "game B exited cleanly")
    calls_end = fixtures.calls(P)
    t.ok("nfua-gamemode --set cpu_mode=auto" in calls_end, "last game exit restores original cpu_mode=auto")
    t.ok("nfua-overlay --set hud_preset=pro" in calls_end, "last game exit restores original hud_preset=pro")
    t.ok("nfua-presets --restore --quiet" in calls_end, "last game exit restores presets")
    t.ok(not os.path.exists(sessions.session_file()), "sessions.json removed once last active game exits")

    # Crash recovery: kill wrapper with SIGKILL mid-game, verify --recover replays restore steps
    for p in (a_started, a_stop):
        if os.path.exists(p):
            os.remove(p)
    fixtures.clear_calls(P)
    pk = subprocess.Popen(RUN + ["--run", g_a], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env_a, text=True)
    end = time.monotonic() + 10
    while time.monotonic() < end and not os.path.exists(a_started):
        time.sleep(0.05)
    pk.kill()
    pk.wait(timeout=5)
    t.ok(os.path.isfile(sessions.session_file()), "after SIGKILL: session record remains on disk for recovery")
    t.ok(not any("cpu_mode=auto" in c for c in fixtures.calls(P)), "... revert did not run yet")
    r = cli("--recover")
    t.eq(r.returncode, 0, "--recover exits 0", r.stderr)
    calls_rec = fixtures.calls(P)
    t.ok("nfua-gamemode --set cpu_mode=auto" in calls_rec and "nfua-overlay --set hud_preset=pro" in calls_rec
         and "nfua-presets --restore --quiet" in calls_rec,
         "--recover replays all saved restore steps after crash", calls_rec)
    t.ok(not os.path.exists(sessions.session_file()), "... sessions.json cleaned up")

    # Recovery via --steam-watch --start (sign-in path)
    fixtures.clear_calls(P)
    with open(sessions.session_file(), "w") as f:
        json.dump({
            "format": 1,
            "active": [{"id": "dead-1", "game": "steam:300", "pid": 999999, "starttime": "1", "boot_id": "dead"}],
            "restore": {"cpu_mode": {"what": "CPUs back", "argv": [os.path.join(P["bin"], "nfua-gamemode"), "--set", "cpu_mode=auto"]}},
        }, f)
    r = cli("--steam-watch", "--start", env={"NFUA_GAMES_STEAM_ROOT": os.path.join(P["W"], "no-steam")})
    t.eq(r.returncode, 0, "--steam-watch --start recovers stale crashed sessions", r.stderr)
    t.ok("nfua-gamemode --set cpu_mode=auto" in fixtures.calls(P), "... replayed restore on sign-in step")
    t.ok(not os.path.exists(sessions.session_file()), "... stale sessions.json removed")

    # Subreaper: a launcher that backgrounds its real game child and exits must still be waited on
    bg_mark = os.path.join(P["W"], "bg.done")
    if os.path.exists(bg_mark):
        os.remove(bg_mark)
    forker = os.path.join(P["W"], "forking-launcher.sh")
    fixtures.write(forker, "#!/bin/sh\n(sleep 0.5; touch '%s') &\nexit 0\n" % bg_mark, 0o755)
    fixtures.clear_calls(P)
    r = cli("--run", forker, env={"SteamAppId": "300"})
    t.eq(r.returncode, 0, "forking native launcher wrapper exits 0")
    t.ok(os.path.exists(bg_mark), "PR_SET_CHILD_SUBREAPER waited until backgrounded game child exited before returning")

    profiles.set_fields("steam:300", {"cpu_mode": "default", "hud": "default", "preset": ""})
    profiles.set_fields("steam:100", {"cpu_mode": "default", "game_mode": "default"})
    set_state(cpu_mode="auto", hud_preset="pro", gm_on=False)


def test_steam_cold_start():
    """Perf P1-23 / G-P0-1: Steam command staying open (cold start) must not abort at 60 s or block game detection."""
    cold_bin = os.path.join(P["W"], "cold-bin")
    os.makedirs(cold_bin, exist_ok=True)
    cold_steam = os.path.join(cold_bin, "steam")
    cold_marker = os.path.join(P["W"], "cold.steam.ran")
    if os.path.exists(cold_marker):
        os.remove(cold_marker)
    # Stand-in cold-start steam client: stays alive for 2.5 s (never exits early like IPC),
    # launches AppId=100 after 0.8 s, and runs AppId=100 for 0.8 s.
    fixtures.write(cold_steam, (
        "#!/usr/bin/python3\n"
        "import os, subprocess, sys, time\n"
        "open(%r, 'w').write('ran\\n')\n"
        "time.sleep(0.8)\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(0.8)', 'AppId=100', %r],\n"
        "                 start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        "time.sleep(2.5)\n"
    ) % (cold_marker, os.environ.get("NFUA_GAMES_APPID_MARKER", "")), 0o755)

    fixtures.clear_calls(P)
    set_state(hud_preset="pro")
    profiles.set_fields("steam:100", {"hud": "minimal"})
    old_path = os.environ["PATH"]
    old_wait = os.environ.pop("NFUA_GAMES_WAIT_START", None)
    os.environ["PATH"] = cold_bin + ":" + old_path
    try:
        a = lib_game("steam:100")
        t0 = time.monotonic()
        res = launch.play(a)
        dt = time.monotonic() - t0
    finally:
        os.environ["PATH"] = old_path
        if old_wait is not None:
            os.environ["NFUA_GAMES_WAIT_START"] = old_wait
        profiles.set_fields("steam:100", {"hud": "default"})
    t.ok(os.path.exists(cold_marker), "cold-start stand-in steam ran")
    t.ok(res["waited"] and dt >= 1.4, "waited through cold start + game duration (%.2fs)" % dt, res)
    calls = fixtures.calls(P)
    t.ok(calls and calls[-1] == "nfua-overlay --set hud_preset=pro",
         "after cold-started game exited, overlay restored", calls)


def test_untouched():
    t.eq(fixtures.steam_files(P), before, "Steam's files: not one written, renamed or touched")


for fn in (test_vdf, test_steam, test_local, test_owned, test_wow64, test_library, test_profiles, test_links, test_plans, test_gate,
           test_play, test_wrap, test_sessions_and_recovery, test_steam_cold_start, test_tools, test_cli, test_untouched):
    t.section(fn)
sys.exit(t.finish())
