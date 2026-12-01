#!/usr/bin/env python3
"""Game Library (NFUA OS): one launcher for the Steam library and the games in ~/Games.

    nfua-games                         open the library (or bring the open window up)
    nfua-games --game GAME             open it at one game
    nfua-games --list [--json] [--all | --not-installed]
                                       the installed games (or all / the owned ones not installed: the
                                       Steam games this PC knows): name, source, play time, Proton (read only)
    nfua-games --show GAME             one game as JSON (read only); GAME = id, Steam app id or name
    nfua-games --plan GAME             what Play would do: steps before, the start, steps after (read only)
    nfua-games --play GAME [--yes]     start the game with its choices (Game Mode, CPUs, overlay, preset,
                                       frame cap); the Game Library waits in the background to put
                                       things back when the game quits. With confirm_play on (Ask before
                                       starting a game) it asks "Start GAME?" first (exit 1 on Cancel or
                                       with no screen); --yes = already asked / no question
    nfua-games --install GAME | --uninstall GAME
                                       Steam's own install / uninstall dialog for a Steam game
    nfua-games --inspect FILE          what a setup file or program is: kind (Inno / GOG / Nullsoft / MSI /
                                       ...), name, maker, version, 32- / 64-bit, icon, origin (read only)
    nfua-games --setup FILE [--dry-run] [--mode install|add|run-once] [--name NAME] [--dir FOLDER]
                     [--tool PROTON] [--sandbox on|off] [--network on|off] [--interactive]
                     [--no-desktop] [--no-menu]
                                       add a game from a setup file (install into ~/Games/<Name>), an
                                       unpacked program (add), or run a program once in a temporary
                                       prefix; --dry-run prints the plan (choices + steps) only.
                                       --install FILE (an existing .exe / .msi) is the same as --setup FILE.
                     [--exe PROGRAM] [--no-write] [--progress]
                                       runs the steps: the best new program is taken unless --exe names
                                       it; --no-write stops after listing the candidates (then --finish);
                                       --progress prints one JSON line per event (the install window);
                                       SIGTERM / SIGINT = Cancel: what was made is removed
    nfua-games --open FILE [--mode install|run-once]
    nfua-games FILE                    the install window for a setup file or program (a double-click,
                                       the right-click menu): what to do with it (unless remembered for
                                       this file), are you sure, the install page ...; never in a
                                       automation session (there: --setup FILE --dry-run)
    nfua-games --fix GAME --look | --add TAG | --remove
                                       widescreen / 4K fixes (ThirteenAG's release list, read only when
                                       asked): --look lists the matches (network), --add downloads the
                                       match TAG only with GitHub's sha256 and checks it, backs up what it
                                       replaces, sets the loader DLL in launch.sh; --remove undoes it
    nfua-games --pick [N] [--installed] [--seed S]
                                       What to play: N games (default 4) drawn at random, games not installed
                                       included (the first pick installed when there is one; --installed:
                                       installed ones only; --all is accepted and changes nothing), never
                                       played / long-left games more often, recently played ones and games
                                       played to death seldom or never (read only)
    nfua-games --finish FOLDER [--exe PROGRAM] [--no-desktop] [--no-menu]
                                       write the game of a setup stopped with --no-write (launch.sh,
                                       icon.png, shortcuts)
    nfua-games --uninstall GAME --dry-run | --yes
                                       a game of the Games folder: its folder and shortcuts to the trash
                                       (--dry-run lists them; --yes = the user confirmed)
    nfua-games --tool GAME folder|prefix|winecfg|logs [--plan]
                                       open the game folder / the prefix's drive C / Wine settings / the log
    nfua-games --profile GAME [FIELD=VALUE ...]
                                       show or change one game's choices (see --profile-fields)
    nfua-games --profile-fields        the per-game fields and their values
    nfua-games --launch-option [GAME]  Steam's launch option for the per-game choices (read only); with
                                       GAME: built from that game's own launch options, nothing lost
    nfua-games --steam-options [--plan]
                                       what writing the launch option into Steam would change, per
                                       account and game: before / after (read only)
    nfua-games --steam-options --apply [--close-steam | --when-closed]
                                       write it for the chosen games (Steam must be closed: Steam's own
                                       -shutdown first, or wait until it has closed); backup + record
    nfua-games --steam-options --all on|off [--close-steam | --when-closed]
                                       every Steam game (new ones too) / only games ticked one by one
    nfua-games --steam-options --undo GAME|all
                                       put a game's (every game's) original text back exactly
    nfua-games --steam-library status | --save-key | refresh | forget
                                       the optional full owned list through Steam's Web API: the user's
                                       own key (read from standard input, kept in the keyring, never
                                       shown), refresh, forget the key
    nfua-games --shader-precaching [status | on | off [--close-steam]]
                                       Steam's shader pre-caching state in config.vdf (disabled once
                                       automatically when Steam is closed; --get/--set steam_shader_precaching)
    nfua-games --steam-watch [--start | --status | --stop]
                                       the automatic setup at sign-in: sets up Steam games whenever Steam
                                       is closed (waits on Steam's process / its pid file, no polling);
                                       ends by itself when the setup is off; --start = as the user unit
                                       nfua-games-watch (sign-in step), --status (JSON: running, pid,
                                       enabled, log), --stop (SIGTERM to its own pid)
    nfua-games --run [--game ID] [--] COMMAND...
                                       Steam's launch option: nfua-games --run %command%
    nfua-games --recover               replay leftover restore steps from crashed game sessions
    nfua-games --status | --get KEY | --set KEY=VALUE | --keys
    nfua-games --version

Steam's files are only read, except the launch options the user asks for (--steam-options: opt-in,
with Steam closed, a backup and an exact undo). An automation session only lists and plans: everything
that starts a program or changes a setting is refused there.
Exit codes: 0 done, 1 refused / failed, 2 usage.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_games import wire  # noqa: E402,F401  (finds the library)
from nfua_games import APP, VERSION  # noqa: E402
from nfua_common import cli, instance  # noqa: E402

SOCK = instance.socket_path(APP)


def fail(text, rc=cli.USAGE):
    print("%s: %s" % (APP, text), file=sys.stderr)
    return rc


def say(d):
    print(json.dumps(d, indent=1, ensure_ascii=False, default=str))


def _game(name):
    from nfua_games import library
    lib = library.scan()
    g = library.find(lib, name)
    if g is None:
        raise SystemExit(fail("no game %r (see --list)" % name, cli.REFUSED))
    return g


def listing(as_json, show="installed"):
    from nfua_games import library
    from nfua_common import fmt
    lib = library.scan()
    lib["games"] = [g for g in lib["games"] if show == "all" or (show == "installed") == library.is_installed(g)]
    if as_json:
        say(lib)
        return 0
    for g in lib["games"]:
        if g["hidden"]:
            continue
        pt = "%d h %02d min" % divmod(g["playtime"], 60) if g["playtime"] else "-"
        last = fmt.date(g["last_played"]) if g["last_played"] else "never"
        tool = g["tool"] or ("native" if g["tool_why"] == "native" else "-")
        print("%-28s %-15s %-12s %-12s %-22s %s" % (g["id"][:28], library.SOURCES.get(g["source"], g["source"]),
                                                    pt, last, tool[:22], g["name"]))
    c = lib["counts"]
    print("\n%d games (%d Steam, %d local, %d hidden); %d not installed" % (
        c["all"], c["steam"], c["local"], c["hidden"], c.get("not_installed", 0)))
    return 0


def profile_cmd(args):
    from nfua_games import launch, profiles
    if not args:
        return fail("--profile GAME [FIELD=VALUE ...]")
    g = _game(args[0])
    if len(args) == 1:
        say(dict(profiles.get(g["id"]), game=g["id"]))
        return 0
    changes = {}
    for a in args[1:]:
        k, eq, v = a.partition("=")
        if not eq:
            return fail("--profile GAME FIELD=VALUE ...")
        changes[k] = v
    try:
        p = launch.set_choice(g, changes)
    except launch.Refused as e:
        return fail(str(e), cli.REFUSED)
    except ValueError as e:
        return fail(str(e), cli.REFUSED)
    say(dict(p, game=g["id"]))
    return 0


def play_cmd(name, wait, asked=False):
    from nfua_games import launch, store
    g = _game(name)
    why = launch.gate()
    if why:
        return fail(why, cli.REFUSED)
    if not wait and not asked and store.settings()["confirm_play"]:
        # Settings: Ask before starting a game (a shortcut, the install window's Play): "Start <game>?"
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):     # offscreen: nobody sees it
            return fail("Ask before starting a game is on and there is no screen to ask on: "
                        "--play GAME --yes starts it anyway", cli.REFUSED)
        from nfua_games.ui import app
        if not app.ask_play_main(g):
            say({"cancelled": g["id"], "name": g["name"]})
            return cli.REFUSED
    if not wait:
        # the waiting part lives in its own detached process: the caller (window, menu) returns now
        from nfua_common import restart, scale
        env = scale.child_env() if not os.environ.get("NFUA_GAMES_FENCE") else dict(os.environ)
        argv = [sys.executable, os.path.join(HERE, "run.py"), "--play-wait", g["id"]]
        why = launch.fenced(argv)
        if why:
            return fail(why, cli.REFUSED)
        restart.start_detached(argv, env)
        say({"started": g["id"], "name": g["name"]})
        return 0
    try:
        say(launch.play(g))
    except launch.Refused as e:
        return fail(str(e), cli.REFUSED)
    return 0


def steam_options(rest):
    """--steam-options [--plan] | --apply [--close-steam | --when-closed] | --undo GAME|all | --wait-and-apply"""
    from nfua_games import launch, profiles, steamopts
    op = rest[0] if rest else "--plan"
    try:
        if op == "--plan" and len(rest) <= 1:
            say(steamopts.plan())
            return 0
        if op == "--apply" and len(rest) <= 2:
            mode = rest[1] if len(rest) == 2 else ""
            if mode not in ("", "--close-steam", "--when-closed"):
                return fail("--steam-options --apply [--close-steam | --when-closed]")
            if mode == "--when-closed" and steamopts.steam.steam_running():
                if launch.gate():
                    return fail(launch.gate(), cli.REFUSED)
                steamopts.start_waiter()
                say({"waiting": True, "note": "written as soon as Steam has closed"})
                return 0
            say(steamopts.apply(close=mode == "--close-steam", reopen=mode == "--close-steam"))
            return 0
        if op == "--undo" and len(rest) == 2:
            if launch.gate():
                return fail(launch.gate(), cli.REFUSED)
            if rest[1] == "all":
                steamopts.undo_all()
            else:
                g = _game(rest[1])
                profiles.set_fields(g["id"], {"steam_option": "off"})
            say(steamopts.apply())
            return 0
        if op == "--all" and len(rest) >= 2 and rest[1] in ("on", "off"):
            steamopts.set_all(rest[1] == "on")
            mode = rest[2] if len(rest) == 3 else ""
            if mode == "--when-closed" and steamopts.steam.steam_running():
                steamopts.start_waiter()
                say({"waiting": True, "all": rest[1]})
                return 0
            say(steamopts.apply(close=mode == "--close-steam"))
            return 0
        if op == "--wait-and-apply" and len(rest) == 1:
            say(steamopts.wait_and_apply() or {"waiting": "another waiter runs"})
            return 0
    except launch.Refused as e:
        return fail(str(e), cli.REFUSED)
    return fail("--steam-options [--plan] | --apply [--close-steam | --when-closed] | --all on|off | --undo GAME|all")


def steam_library(rest):
    """--steam-library status | --save-key (the key on stdin) | refresh | forget"""
    from nfua_games import launch, store, webapi
    from nfua_common import config
    op = rest[0] if rest else "status"
    try:
        if op == "status" and len(rest) <= 1:
            c = webapi.cached_owned() or {}
            say({"connected": bool(store.settings()["steam_online"]), "owned_cached": len(c.get("games") or []),
                 "fetched": c.get("fetched"), "key_saved": None if launch.gate() else webapi.has_key()})
            return 0
        if op == "--save-key" and len(rest) == 1:
            if sys.stdin.isatty():
                return fail("the key is read from standard input (never from the command line)")
            webapi.save_key(sys.stdin.readline())
            config.merge_write(store.settings_path(), {"steam_online": True})
            res = webapi.refresh(force=True)
            say({"saved": True, "owned": len(res["games"])})
            return 0
        if op == "refresh" and len(rest) == 1:
            res = webapi.refresh(force=True)
            say({"owned": len(res["games"]), "fetched": res["fetched"]})
            return 0
        if op == "forget" and len(rest) == 1:
            webapi.forget_key()
            config.merge_write(store.settings_path(), {"steam_online": False})
            say({"forgotten": True})
            return 0
    except launch.Refused as e:
        return fail(str(e), cli.REFUSED)
    except webapi.Error as e:
        return fail(str(e), cli.REFUSED)
    return fail("--steam-library status | --save-key (key on stdin) | refresh | forget")


SETUP_FLAGS = {"--mode": "mode", "--name": "name", "--dir": "folder", "--tool": "tool", "--sandbox": "sandbox",
               "--network": "network", "--exe": "exe"}
SETUP_SWITCHES = {"--dry-run", "--interactive", "--no-desktop", "--no-menu", "--no-write", "--progress"}


def setup_cmd(rest):
    """--setup FILE [options]: the plan (--dry-run) or the steps."""
    from nfua_games import launch
    from nfua_games.setup import plan
    if not rest or rest[0].startswith("--"):
        return fail("--setup FILE [--dry-run] [options] (see --help)")
    path, opts, flags, i = rest[0], {}, set(), 1
    while i < len(rest):
        a = rest[i]
        if a in SETUP_SWITCHES:
            flags.add(a)
            i += 1
        elif a in SETUP_FLAGS and i + 1 < len(rest):
            opts[SETUP_FLAGS[a]] = rest[i + 1]
            i += 2
        else:
            return fail("--setup: unknown or incomplete option %s" % a)
    if not os.path.isfile(path):
        return fail("no file %s" % path, cli.REFUSED)
    for k in ("sandbox", "network"):
        if k in opts:
            if opts[k] not in ("on", "off"):
                return fail("--%s on|off" % k)
            opts[k] = opts[k] == "on"
    if opts.get("mode") and opts["mode"] not in plan.MODES:
        return fail("--mode %s" % "|".join(plan.MODES))
    exe = opts.pop("exe", None)
    p = plan.make(path, desktop="--no-desktop" not in flags, menu="--no-menu" not in flags,
                  quiet=False if "--interactive" in flags else None, **opts)
    if "--dry-run" in flags:
        say(p)
        return 0 if not p["problems"] else cli.REFUSED
    if launch.gate():
        return fail(launch.gate(), cli.REFUSED)
    if p["problems"]:
        return fail("; ".join(p["problems"]), cli.REFUSED)
    return run_job(p, exe, "--no-write" not in flags, "--progress" in flags)


def run_job(p, exe, write_game, progress):
    import signal
    from nfua_games.setup import job

    def emit(d):
        if progress:
            print(json.dumps(d, ensure_ascii=False, default=str), flush=True)
        elif "what" in d:
            print("[%d/%d] %s" % (d["step"], d["of"], d["what"]), flush=True)
        elif d.get("candidates") is not None and not write_game:
            for c in d["candidates"]:
                print("  %6.2f  %s" % (c["score"], c["path"]), flush=True)
    j = job.Job(p, emit)
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda _s, _f: j.cancel())
    res = j.run(exe=exe, write_game=write_game)
    if not progress:
        if res["ok"]:
            rec = res.get("record") or {}
            print("Done: %s%s" % (p["name"], (" (%s)" % rec.get("game_id")) if rec.get("game_id") else ""))
        else:
            print("%s: %s" % ("Cancelled" if res["cancelled"] else "Failed", res["error"]), file=sys.stderr)
    if res["cancelled"]:
        return 3
    return 0 if res["ok"] else cli.REFUSED


def open_cmd(rest):
    """--open FILE [--mode install|run-once] (also a bare FILE: the menu entry's %f)."""
    from nfua_games import launch
    mode = None
    if "--mode" in rest:
        i = rest.index("--mode")
        if i + 1 >= len(rest) or rest[i + 1] not in ("install", "run-once"):
            return fail("--open FILE [--mode install|run-once]")
        mode = rest[i + 1]
        rest = rest[:i] + rest[i + 2:]
    if len(rest) != 1:
        return fail("--open FILE [--mode install|run-once]")
    path = rest[0]
    if path.startswith("file://"):
        from urllib.parse import unquote, urlparse
        path = unquote(urlparse(path).path)
    if not os.path.isfile(path):
        return fail("no file %s" % path, cli.REFUSED)
    if launch.gate():
        return fail("%s (plan it with: --setup FILE --dry-run)" % launch.gate(), cli.REFUSED)
    from nfua_common import scale
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    from nfua_games.ui import app
    return app.open_main(os.path.abspath(path), mode)


def fix_cmd(rest):
    from nfua_games import launch
    from nfua_games.setup import fixes, write
    if len(rest) < 2 or rest[1] not in ("--look", "--add", "--remove") or (rest[1] == "--add") != (len(rest) == 3) \
            or (rest[1] != "--add" and len(rest) != 2):
        return fail("--fix GAME --look | --add TAG | --remove")
    g = _game(rest[0])
    rec = write.read_record(g.get("folder") or "") if g.get("folder") else None
    try:
        if rest[1] == "--remove":
            say(fixes.remove(g["folder"]))
            return 0
        found = fixes.match(g["name"], (rec or {}).get("exe") or g.get("exe"), fixes.releases())
        if rest[1] == "--look":
            say({"game": g["id"], "matches": found, "wiki": fixes.wiki_url(g["name"])})
            return 0
        m = next((x for x in found if x["tag"] == rest[2] or x["asset"]["name"] == rest[2]), None)
        if m is None:
            return fail("no match %r for %s (see --fix GAME --look)" % (rest[2], g["name"]), cli.REFUSED)
        entry = fixes.add(g["folder"], fixes.download(m["asset"]), m["release"])
        say(entry)
        return 0
    except launch.Refused as e:
        return fail(str(e), cli.REFUSED)
    except fixes.Error as e:
        return fail(str(e), cli.REFUSED)


def finish_cmd(rest):
    from nfua_games import launch
    from nfua_games.setup import job
    if not rest or rest[0].startswith("--"):
        return fail("--finish FOLDER [--exe PROGRAM] [--no-desktop] [--no-menu]")
    folder, exe, flags, i = rest[0], None, set(), 1
    while i < len(rest):
        if rest[i] == "--exe" and i + 1 < len(rest):
            exe, i = rest[i + 1], i + 2
        elif rest[i] in ("--no-desktop", "--no-menu"):
            flags.add(rest[i])
            i += 1
        else:
            return fail("--finish: unknown option %s" % rest[i])
    if launch.gate():
        return fail(launch.gate(), cli.REFUSED)
    try:
        rec = job.finish(folder, exe, "--no-desktop" not in flags, "--no-menu" not in flags)
    except job.Failed as e:
        return fail(str(e), cli.REFUSED)
    say({"done": True, "game": rec.get("game_id"), "folder": rec.get("folder"), "exe": rec.get("exe")})
    return 0


def uninstall_local(g, rest):
    from nfua_games.setup import uninstall
    if rest not in (["--dry-run"], ["--yes"]):
        return fail("--uninstall GAME --dry-run | --yes (a game of the Games folder goes to the trash)")
    try:
        pl = uninstall.plan(g)
        if rest == ["--dry-run"]:
            say(pl)
            return 0
        res = uninstall.run(pl)
    except uninstall.Refused as e:
        return fail(str(e), cli.REFUSED)
    say(res)
    return 0 if not res["failed"] else cli.REFUSED


def steam_watch(rest):
    """--steam-watch [--status | --stop]"""
    from nfua_games import launch, shaders, steamopts
    if rest == ["--status"]:
        say(steamopts.watcher_status())
        return 0
    if rest == ["--start"]:
        if not launch.gate():
            try:
                launch.recover()
            except Exception:
                pass
            try:
                shaders.apply_default_once()
            except Exception:
                pass
        # the sign-in step and the window: start the unit nfua-games-watch (fixed name) when needed
        if not steamopts.enabled():
            return 0
        try:
            started = steamopts.start_watcher()
        except launch.Refused as e:
            return fail(str(e), cli.REFUSED)
        say({"started": started, "unit": steamopts.UNIT})
        return 0
    if rest == ["--stop"]:
        try:
            say(steamopts.stop_watcher())
        except launch.Refused as e:
            return fail(str(e), cli.REFUSED)
        return 0
    if rest:
        return fail("--steam-watch [--start | --status | --stop]")
    if not steamopts.enabled():
        return 0                             # the setup is off: nothing to keep up (the sign-in case)
    if launch.gate():
        return fail(launch.gate(), cli.REFUSED)
    steamopts.watch()
    return 0


def shader_precaching_cmd(rest):
    """--shader-precaching [status | on | off [--close-steam]]"""
    from nfua_games import launch, shaders
    op = rest[0] if rest else "status"
    if op == "status" and len(rest) <= 1:
        say(shaders.read_config())
        return 0
    if op in ("on", "off") and len(rest) <= 2:
        close = False
        if len(rest) == 2:
            if rest[1] != "--close-steam":
                return fail("--shader-precaching [status | on | off [--close-steam]]")
            close = True
        try:
            say(shaders.set_enabled(op == "on", close=close, reopen=close))
            return 0
        except launch.Refused as e:
            return fail(str(e), cli.REFUSED)
    return fail("--shader-precaching [status | on | off [--close-steam]]")


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] in (["-h"], ["--help"]):
        print(__doc__.strip())
        return 0
    if args[:1] == ["--version"]:
        print("%s %s" % (APP, VERSION))
        return 0
    if args[:1] == ["--steam-watch"]:
        return steam_watch(args[1:])         # before the hook words: it has its own --status / --stop
    from nfua_games import store
    rc = cli.run_hooks(args, APP, store.KEYS, SOCK, store.hook_settings,
                       write=store.apply_hook, write_many=store.apply_many_hook)
    if rc is not None:
        return rc
    a0 = args[0] if args else ""
    if a0 == "--list":
        show = "all" if "--all" in args[1:] else ("not_installed" if "--not-installed" in args[1:] else "installed")
        return listing("--json" in args[1:], show)
    if a0 == "--show":
        if len(args) != 2:
            return fail("--show GAME")
        say(_game(args[1]))
        return 0
    if a0 == "--plan":
        if len(args) != 2:
            return fail("--plan GAME")
        from nfua_games import launch
        say(launch.plan(_game(args[1])))
        return 0
    if a0 == "--play" and len(args) == 3 and args[2] == "--yes":
        return play_cmd(args[1], False, asked=True)
    if a0 in ("--play", "--play-wait"):
        if len(args) != 2:
            return fail("--play GAME [--yes] | --play-wait GAME" if a0 == "--play" else "--play-wait GAME")
        return play_cmd(args[1], a0 == "--play-wait")
    if a0 == "--inspect":
        if len(args) != 2:
            return fail("--inspect FILE")
        if not os.path.isfile(args[1]):
            return fail("no file %s" % args[1], cli.REFUSED)
        from nfua_games.setup import detect
        facts = detect.inspect(args[1])
        facts["origin"], facts["origin_why"] = detect.origin(args[1])
        say(facts)
        return 0 if not facts.get("error") else cli.REFUSED
    if a0 == "--setup" or (a0 == "--install" and len(args) >= 2 and os.path.isfile(args[1])
                           and args[1].lower().endswith((".exe", ".msi"))):
        return setup_cmd(args[1:])
    if a0 == "--open" or (len(args) == 1 and not a0.startswith("-") and os.path.isfile(a0)):
        return open_cmd(args[1:] if a0 == "--open" else args)
    if a0 == "--finish":
        return finish_cmd(args[1:])
    if a0 == "--fix":
        return fix_cmd(args[1:])
    if a0 == "--pick":
        from nfua_games import library, picks
        rest, n, seed, every = args[1:], 4, None, True
        try:
            while rest:
                if rest[0] == "--all":                  # the old word: not installed games are in by default now
                    rest = rest[1:]
                elif rest[0] == "--installed":
                    every, rest = False, rest[1:]
                elif rest[0] == "--seed" and len(rest) > 1:
                    seed, rest = rest[1], rest[2:]
                elif rest[0].isdigit():
                    n, rest = max(1, min(20, int(rest[0]))), rest[1:]
                else:
                    raise ValueError(rest[0])
        except ValueError:
            return fail("--pick [N] [--installed] [--seed S]")
        lib = library.scan()
        say(picks.pick(lib["games"], n=n, seed=seed, include_not_installed=every))
        return 0
    if a0 == "--uninstall" and len(args) >= 2:
        g = _game(args[1])
        if g["source"] == "local":
            return uninstall_local(g, args[2:])
    if a0 in ("--install", "--uninstall"):
        from nfua_games import launch
        if len(args) != 2:
            return fail("%s GAME" % a0)
        try:
            say(launch.steam_action(_game(args[1]), a0[2:]))
        except launch.Refused as e:
            return fail(str(e), cli.REFUSED)
        return 0
    if a0 == "--tool":
        from nfua_games import launch
        rest = [x for x in args[1:] if x != "--plan"]
        if len(rest) != 2:
            return fail("--tool GAME %s [--plan]" % "|".join(launch.TOOLS))
        g = _game(rest[0])
        if "--plan" in args:
            say(launch.tool_plan(g, rest[1]))
            return 0
        try:
            say(launch.run_tool(g, rest[1]))
        except launch.Refused as e:
            return fail(str(e), cli.REFUSED)
        return 0
    if a0 == "--profile":
        return profile_cmd(args[1:])
    if a0 == "--profile-fields":
        from nfua_games import profiles
        for k, d in profiles.DEFAULTS.items():
            print("%-14s default %-8s %s" % (k, json.dumps(d), profiles.WORDS[k]))
        return 0
    if a0 == "--launch-option":
        from nfua_games import launch
        if len(args) > 2:
            return fail("--launch-option [GAME]")
        print(launch.launch_option(_game(args[1]) if len(args) == 2 else None))
        return 0
    if a0 == "--steam-options":
        return steam_options(args[1:])
    if a0 == "--steam-library":
        return steam_library(args[1:])
    if a0 == "--shader-precaching":
        return shader_precaching_cmd(args[1:])
    if a0 == "--recover":
        if len(args) != 1:
            return fail("--recover")
        from nfua_games import launch
        try:
            say({"recovered": launch.recover()})
        except launch.Refused as e:
            return fail(str(e), cli.REFUSED)
        return 0
    if a0 == "--run":
        from nfua_games import launch
        rest = args[1:]
        gid = None
        if rest[:1] == ["--game"]:
            if len(rest) < 2:
                return fail("--run --game ID COMMAND...")
            gid, rest = rest[1], rest[2:]
        if rest[:1] == ["--"]:
            rest = rest[1:]
        if not rest:
            return fail("--run COMMAND... (Steam: nfua-games --run %command%)")
        return launch.wrap(rest, gid)
    game = None
    if a0 == "--game":
        if len(args) != 2:
            return fail("--game GAME")
        game = args[1]
    elif args:
        return fail("unknown argument %s (see --help)" % a0)
    reply = instance.ask(SOCK, "SHOW\t" + (game or ""), timeout=5)
    if reply:
        return 0
    if reply == "":
        return fail("the open Game Library does not answer", 1)
    from nfua_common import scale
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    from nfua_games.ui import app
    return app.main(game)


if __name__ == "__main__":
    sys.exit(main())
