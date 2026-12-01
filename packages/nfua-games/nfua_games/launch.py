"""Starting a game and the prefix tools, as a plan first (`plan`, `tool_plan`: plain data, read
only, allowed everywhere) and then the run (`play`, `wrap`, `run_tool`: gated).

A game's choices are carried out through the other programs' own command lines (`links`):
before the start (Game Mode CPUs, the overlay's HUD preset, a Performance Presets preset), at
the start (Game Mode's `--run` wrapper, frame cap and MangoHud through the environment), and
after the game quits (what was changed for it is put back).

Steam games are started by Steam (`steam steam://rungameid/<id>`), so the environment of the
start reaches them only through Steam's launch option `nfua-games --run %command%` (the
`wrap` path; the Game Library never writes Steam's files, the user pastes the line).

Gate: refused in an automation session (nfua_common.automation), with $NFUA_GAMES_READONLY, and in a
test harness unless $NFUA_GAMES_FENCE names a folder that holds every program that would run.
"""
import ctypes
import os
import re
import select
import shlex
import shutil
import signal
import subprocess
import sys
import time

from nfua_common import apps, automation, paths, scale

from . import APP, SHORT, library, links, local, profiles, sessions, steam

GATE_TEXT = ("This is an %s: the Game Library only lists and plans here. Starting a game, a "
             "prefix tool or changing a setting of another program is refused." % automation.label())
WRAP_MARK = "nfua-games --run"
STEP_TIMEOUT = 30
WAIT_START = 180          # a Steam game may take this long to appear after rungameid
OWN_RUN = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "run.py")


class Refused(Exception):
    pass


def gate(env=None):
    """None when actions may run, else the reason they are refused."""
    env = os.environ if env is None else env
    if automation.in_environ(env):
        return GATE_TEXT
    if env.get("NFUA_GAMES_READONLY"):
        return "Read-only mode ($NFUA_GAMES_READONLY): nothing is started or changed."
    if paths.in_test(env) and not env.get("NFUA_GAMES_FENCE"):
        return "Test harness without $NFUA_GAMES_FENCE: nothing is started."
    return None


def fenced(argv, env=None):
    """In a test: every program must lie inside $NFUA_GAMES_FENCE (stand-ins only)."""
    env = os.environ if env is None else env
    fence = env.get("NFUA_GAMES_FENCE")
    if not paths.in_test(env):
        return None
    if not fence:
        return "no fence"
    prog = argv[0] if argv else ""
    path = prog if os.path.isabs(prog) else shutil.which(prog, path=env.get("PATH", "")) or ""
    f = os.path.realpath(fence)
    if path and (os.path.realpath(path) + os.sep).startswith(f + os.sep):
        return None
    if path == sys.executable and len(argv) > 1 and (
            (os.path.realpath(argv[1]) + os.sep).startswith(f + os.sep) or os.path.realpath(argv[1]) == OWN_RUN):
        return None
    return "%s is outside the test fence" % (prog or "(nothing)")


def steam_cmd():
    return shutil.which("steam") or "steam"


def own_command():
    """How Steam's launch option calls the Game Library."""
    c = apps.command(APP)
    return c if c else APP


ENV_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
MANGO_IN_LINE = re.compile(r"(^|\s)MANGOHUD=1(\s|$)|(^|[\s/])mangohud(\s|$)|nfua-gamemode\s+--run")


def launch_option(game=None):
    """Steam's launch option for the per-game choices. With GAME: built from its current launch
    options, so nothing of the user's is lost: leading NAME=value words stay in front (they are
    for the whole chain), other wrappers of the game (a settings keeper ...) go after
    `--run --`, the words after %command% stay after it."""
    me = "%s --run" % own_command()
    lo = ((game or {}).get("launch_options") or "").strip()
    if not lo or has_wrapper(game or {}):
        return "%s %%command%%" % me
    try:
        words = shlex.split(lo)
    except ValueError:
        return "%s %%command%%" % me
    if "%command%" not in words:
        # options without %command% are the game's own arguments
        return "%s %%command%% %s" % (me, lo)
    i = words.index("%command%")
    pre, post = words[:i], words[i + 1:]
    env = []
    while pre and ENV_WORD.match(pre[0]):
        env.append(pre.pop(0))
    parts = [shlex.quote(w) for w in env] + [me] + (["--"] + [shlex.quote(w) for w in pre] if pre else []) + \
        ["%command%"] + [shlex.quote(w) for w in post]
    return " ".join(parts)


def mango_in_options(game):
    """MangoHud is already loaded by the game's own Steam launch options."""
    return bool(MANGO_IN_LINE.search((game or {}).get("launch_options") or ""))


def default_mango(env_now, gm_env=None):
    """MangoHud for a game started without any MangoHud setting: loaded, hidden, reading the shared
    file (Game Mode's settings when known, else read_cfg); {} when the start already decides."""
    if "MANGOHUD" in env_now:
        return {}
    cfg = dict(gm_env or []).get("MANGOHUD_CONFIG") or "read_cfg"
    return {"MANGOHUD": "1", "MANGOHUD_CONFIG": cfg}


def has_wrapper(game):
    lo = game.get("launch_options") or ""
    return bool(re.search(r"(^|[\s/])nfua-games\s+--run\b", lo))


def find_tool(game, sroot=None):
    """The folder of the Proton build that runs this game's prefix (with its `proton` script), or None."""
    sroot = sroot or steam.root()
    tools = steam.compat_tools(sroot) if sroot else {}
    want = game.get("tool_internal") or ""
    if want and want in tools:
        return tools[want]["path"]
    names = [game.get("tool_last") or "", game.get("tool") or ""]
    folders = {os.path.basename(t["path"]): t["path"] for t in tools.values()}
    for n in names:
        if not n:
            continue
        if n in folders:
            return folders[n]
        if n.lower().startswith("ge-proton (newest)") or n.lower() == "ge-proton":
            ge = sorted((p for f, p in folders.items() if f.lower().startswith("ge-proton")),
                        key=lambda p: _ver_key(os.path.basename(p)), reverse=True)
            if ge:
                return ge[0]
        for f, p in folders.items():
            if f.lower().startswith(n.lower()) or n.lower().startswith(f.lower()):
                return p
        for t in tools.values():
            if t["name"].lower() == n.lower():
                return t["path"]
    return None


def _ver_key(name):
    return [int(x) for x in re.findall(r"\d+", name)]


def _step(what, argv, kind="before"):
    return {"what": what, "argv": argv, "kind": kind}


def _global_hud(prof, snap, av, restore):
    """Steps that switch the overlay's global HUD layout for the game and back (the way for a game
    the environment cannot reach), and notes."""
    before, after, notes = [], [], []
    if av.get(links.OVERLAY) and snap.get("hud"):
        if snap["hud"] != prof["hud"]:
            before.append(_step("Performance overlay: %s" % prof["hud"],
                                links.argv(links.OVERLAY, "--set", "hud_preset=" + prof["hud"])))
            if restore:
                after.append(_step("Performance overlay back to %s" % snap["hud"],
                                   links.argv(links.OVERLAY, "--set", "hud_preset=" + snap["hud"]), "after"))
    elif av.get(links.OVERLAY):
        notes.append("This NFUA Overlay has no Performance overlay setting yet: the layout choice is skipped.")
    else:
        notes.append("NFUA Overlay is not installed: the Performance overlay choice is skipped.")
    return before, after, notes


def plan(game, prof=None, snap=None, wrapped_cmd=None, environ=None, lookup=True):
    """What starting GAME would do, as data (nothing runs). `snap` is links.snapshot() (read
    now when None); `wrapped_cmd` = the command Steam handed to `nfua-games --run`; lookup=False
    (the window) asks no program for the per-game HUD line and only says what will happen."""
    env_now = os.environ if environ is None else environ
    prof = prof or profiles.get(game["id"])
    snap = snap if snap is not None else links.snapshot()
    av = snap.get("available") or {}
    before, after, notes = [], [], []
    env, unset = {}, []
    is_steam = game["source"] in ("steam", "shortcut") and game["launch"][:1] == ["steam"]
    via_wrapper = wrapped_cmd is not None
    # a Steam game whose launch option already has our wrapper: the wrapper does the work
    delegate = is_steam and not via_wrapper and has_wrapper(game)
    restore = prof["restore_after"]

    if prof["cpu_mode"] != "default" and not delegate:
        if av.get(links.GAMEMODE):
            before.append(_step("Game Mode CPUs: %s" % prof["cpu_mode"],
                                links.argv(links.GAMEMODE, "--set", "cpu_mode=" + prof["cpu_mode"])))
            old = snap.get("cpu_mode")
            if restore and old and old != prof["cpu_mode"]:
                after.append(_step("Game Mode CPUs back to %s" % old,
                                   links.argv(links.GAMEMODE, "--set", "cpu_mode=" + old), "after"))
        else:
            notes.append("Game Mode is not installed: the CPU choice is skipped.")
    # the HUD layout: per game through MANGOHUD_CONFIG when the start's environment reaches the game
    # (decided below, once that environment is known); else the overlay's global choice and back
    hud_on = prof["hud"] not in ("default", "off") and not delegate
    env_reaches = not (is_steam and not via_wrapper)
    hud_at = (len(before), len(after))
    if hud_on and not env_reaches:
        b, a, n = _global_hud(prof, snap, av, restore)
        before += b
        after += a
        notes += n
    if prof["preset"] and not delegate:
        known = snap.get("presets")
        if av.get(links.PRESETS) and known is not None:
            ids = {p["id"]: p for p in known}
            names = {p["name"].lower(): p for p in known}
            p = ids.get(prof["preset"]) or names.get(prof["preset"].lower())
            if p:
                before.append(_step("Preset: %s" % p["name"], links.argv(links.PRESETS, "--apply", p["id"], "--quiet")))
                if restore:
                    after.append(_step("Preset: back to Normal", links.argv(links.PRESETS, "--restore", "--quiet"), "after"))
            else:
                notes.append("Performance Presets has no preset %r: skipped." % prof["preset"])
        else:
            notes.append("Performance Presets is not installed: the preset is skipped.")
    gm = snap.get("gamemode") or {}
    # already a child of `nfua-gamemode --run` (Game Mode's own launch line around ours): Game Mode
    # marks its children with NFUA_GAMEMODE_GAME=1; never wrap twice, never switch it off from inside
    inside_gm = env_now.get("NFUA_GAMEMODE_GAME") == "1"
    if prof["game_mode"] == "off" and not delegate and gm.get("on"):
        if inside_gm:
            notes.append("Started through Game Mode's own launch line: Game Mode stays as that line set it.")
        else:
            before.append(_step("Game Mode off (it is off for this game)", links.argv(links.GAMEMODE, "--off")))
            if restore:
                after.append(_step("Game Mode back on", links.argv(links.GAMEMODE, "--on"), "after"))

    # --- the start itself
    wow = {"set": False, "why": ""}
    cwd = game.get("folder") or None
    argv = []
    refused = None
    gm_env, gm_wrap = links.split_line(snap.get("gamemode_line") or "")
    if is_steam and not via_wrapper:
        argv = [steam_cmd()] + game["launch"][1:]
        from . import wow64
        wow_set, _why = wow64.decide(game, prof, env_now, find_tool(game) if game.get("arch") == "32-bit" else None)
        wow = {"set": wow_set, "why": _why}
        needs_env = (prof["fps_cap"] or prof["hud"] == "off" or prof["game_mode"] == "on" or prof["env"] or wow_set
                     or (prof["hud"] != "off" and not mango_in_options(game)))
        if needs_env and not has_wrapper(game):
            notes.append("Steam starts this game: switch on \u201cUse Game Library settings for this game\u201d "
                         "so the overlay (Alt+R), Game Mode and its settings reach it.")
        cwd = None
    else:
        if via_wrapper:
            argv = list(wrapped_cmd)
        elif game.get("launch"):
            argv = list(game["launch"])
        elif game.get("exe") and game.get("tool"):
            tp = find_tool(game)
            if tp:
                argv = [os.path.join(tp, "proton"), "run", game["exe"]] + shlex.split(game.get("launch_options") or "")
                compat = game.get("compat") or os.path.join(os.path.dirname(game["exe"]), "prefix")
                env["STEAM_COMPAT_DATA_PATH"] = compat
                env["STEAM_COMPAT_CLIENT_INSTALL_PATH"] = steam.root() or ""
                cwd = os.path.dirname(game["exe"])
            else:
                refused = "The Proton build %r is not installed." % game.get("tool")
        else:
            refused = "This game needs setting up: choose its program and Proton build first."
        if not refused:
            # MangoHud is loaded in every game the Game Library starts (hidden until the HUD key,
            # the shared file applies); only "off" for the game leaves it out
            mango = prof["hud"] != "off"
            wrapped_gm = inside_gm or (via_wrapper and any("nfua-gamemode" in a for a in argv[:3]))
            if prof["game_mode"] == "on" and wrapped_gm:
                notes.append("Already started through Game Mode: it is not added a second time.")
            elif prof["game_mode"] == "on" and av.get(links.GAMEMODE):
                wrap = gm_wrap or links.argv(links.GAMEMODE, "--run") or []
                argv = list(wrap) + argv
                if mango:
                    for k, v in gm_env:
                        env.setdefault(k, v)
            elif prof["game_mode"] == "on":
                notes.append("Game Mode is not installed: the game starts without it.")
            if mango and "MANGOHUD" not in env and env_now.get("MANGOHUD") != "1" and (
                    prof["hud"] != "default" or "MANGOHUD" not in env_now):
                # MangoHud's settings from Game Mode's line (the one launch line: hidden until the
                # HUD key, benchmark logging), else only the shared file
                env["MANGOHUD"] = "1"
                env.setdefault("MANGOHUD_CONFIG", env_now.get("MANGOHUD_CONFIG") or dict(gm_env).get("MANGOHUD_CONFIG")
                               or "read_cfg")
            if hud_on:
                mc = env.get("MANGOHUD_CONFIG", env_now.get("MANGOHUD_CONFIG", ""))
                reads_file = env.get("MANGOHUD", env_now.get("MANGOHUD")) == "1" and "read_cfg" in mc.split(",")
                line = None
                if reads_file and av.get(links.OVERLAY):
                    line = links.hud_env(prof["hud"]) if lookup else ("" if snap.get("hud_env") else None)
                if line is not None:
                    if line:
                        env["MANGOHUD_CONFIG"] = mc + "," + line
                    notes.append("Performance overlay: %s for this game only (the overlay's own choice stays)."
                                 % prof["hud"])
                else:
                    b, a, n = _global_hud(prof, snap, av, restore)
                    before[hud_at[0]:hud_at[0]] = b
                    after[hud_at[1]:hud_at[1]] = a
                    notes += n
            if prof["hud"] == "off":
                env["MANGOHUD"] = "0"
                unset.append("MANGOHUD_CONFIG")
            from . import wow64
            tp = find_tool(game) if game.get("arch") == "32-bit" else None
            wow_set, why = wow64.decide(game, prof, env_now, tp)
            wow = {"set": wow_set, "why": why}
            if wow_set:
                env["PROTON_USE_WOW64"] = "1"            # the 64-bit MangoHud loads in the 32-bit game
            if prof["fps_cap"]:
                n = str(prof["fps_cap"])
                if env.get("MANGOHUD", env_now.get("MANGOHUD")) == "1":
                    mc = env.get("MANGOHUD_CONFIG", env_now.get("MANGOHUD_CONFIG", ""))
                    mc = ",".join(x for x in mc.split(",") if x and not x.startswith("fps_limit="))
                    env["MANGOHUD_CONFIG"] = (mc + "," if mc else "") + "fps_limit=" + n
                    for k in ("DXVK_FRAME_RATE", "VKD3D_FRAME_RATE"):
                        env.pop(k, None)
                        if k not in unset:
                            unset.append(k)
                else:
                    env["DXVK_FRAME_RATE"] = n
                    env["VKD3D_FRAME_RATE"] = n
            try:
                for k, v in profiles.parse_env(prof["env"]):
                    env[k] = v
            except ValueError as e:
                notes.append(str(e))
    return {"game": game["id"], "name": game["name"], "source": game["source"], "before": before,
            "start": {"argv": argv, "env": env, "unset": unset, "cwd": cwd}, "after": after,
            "notes": notes, "refused": refused, "wait": bool(after) or game["source"] == "local",
            "launch_option": launch_option(game) if is_steam else None, "delegated": delegate, "wow64": wow}


def _child_env(add, unset=()):
    e = scale.child_env(drop_prefixes=("NFUA_GAMES_",)) if not paths.in_test() else dict(os.environ)
    for k in unset:
        e.pop(k, None)
    e.update(add)
    return e


def _check(argv, what):
    if not argv:
        raise Refused("%s: nothing to run" % what)
    why = fenced(argv)
    if why:
        raise Refused("%s: %s" % (what, why))


def run_steps(steps, log=None):
    """Run before / after steps one by one; a failing step is reported, the rest still run."""
    out = []
    for s in steps:
        try:
            _check(s["argv"], s["what"])
            r = subprocess.run(s["argv"], env=_child_env({}), capture_output=True, text=True,
                               timeout=STEP_TIMEOUT, stdin=subprocess.DEVNULL)
            ok = r.returncode == 0
            out.append({"what": s["what"], "ok": ok, "rc": r.returncode,
                        "error": "" if ok else (r.stderr or r.stdout).strip()[-300:]})
        except (OSError, subprocess.SubprocessError, Refused) as e:
            out.append({"what": s["what"], "ok": False, "rc": None, "error": str(e)})
        if log:
            log(out[-1])
    return out


def log_file(game):
    return os.path.join(paths.state_dir(SHORT, "logs"), "%s.log" % local.slug(game["id"].split(":", 1)[-1]))


def recover(log=None):
    """Replay leftover restore steps from crashed or killed game sessions (gated)."""
    g = gate()
    if g:
        raise Refused(g)
    return sessions.recover(lambda steps: run_steps(steps, log))


def _wait_pids(pids):
    fds = []
    for pid in pids:
        try:
            fds.append(os.pidfd_open(pid))
        except (OSError, AttributeError):
            pass
    if fds:
        try:
            select.select(fds, [], [])
        finally:
            for fd in fds:
                os.close(fd)
    else:
        time.sleep(1)


def _wait_steam_game(appid, proc):
    """Wait for a Steam game (AppId=<appid>) to appear and then exit without aborting cold start at 60 s."""
    wait_start = os.environ.get("NFUA_GAMES_WAIT_START")
    hard_end = (time.monotonic() + float(wait_start)) if wait_start else None
    gone_at = None
    try:
        while True:
            if steam.running_appid_pids(appid):
                break
            now = time.monotonic()
            if hard_end is not None and now >= hard_end:
                break
            steam_alive = (proc.poll() is None) or steam.steam_running()
            if steam_alive:
                gone_at = None
            else:
                if gone_at is None:
                    gone_at = now
                if now - gone_at >= float(wait_start or 5.0):
                    break
            time.sleep(1)
        while True:
            pids = steam.running_appid_pids(appid)
            if not pids:
                break
            _wait_pids(pids)
    finally:
        if proc.poll() is None:
            _reap(proc)


def play(game, prof=None, snap=None, wait=True, log=None):
    """Start GAME as planned (gated). For a game the Game Library waits for (a local game, or a
    Steam game with steps to put back), this call waits until the game quits, counts play time
    of local games and runs the after steps. Returns the result dict."""
    g = gate()
    if g:
        raise Refused(g)
    recover(log)
    pl = plan(game, prof, snap)
    if pl["refused"]:
        raise Refused(pl["refused"])
    st = pl["start"]
    _check(st["argv"], "start")
    res = {"game": game["id"], "before": [], "after": [], "notes": list(pl["notes"])}
    t0 = time.time()
    lf = log_file(game)
    os.makedirs(os.path.dirname(lf), exist_ok=True)
    if os.path.exists(lf):
        os.replace(lf, lf + ".1")
    header = ("# %s  %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), " ".join(shlex.quote(a) for a in st["argv"]))).encode()
    if not wait or not pl["wait"]:
        res["before"] = run_steps(pl["before"], log)
        with open(lf, "ab") as out:
            out.write(header)
            out.flush()
            if game["source"] == "local":
                p = subprocess.Popen(st["argv"], env=_child_env(st["env"], st["unset"]), cwd=st["cwd"] or None,
                                     stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)
            else:
                p = subprocess.Popen(st["argv"], env=_child_env(st["env"], st["unset"]), cwd=st["cwd"] or None,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     start_new_session=True)
        res["pid"] = p.pid
        if game["source"] == "local":
            library.mark_running(game["id"], p.pid)
        res["waited"] = False
        if not pl["wait"]:
            _reap(p)
        return res

    need_session = bool(pl["before"] or pl["after"] or sessions.has_active())
    if need_session:
        sid, eff_before, other_active = sessions.acquire(game["id"], pl["before"], pl["after"],
                                                         lambda s: run_steps(s, log))
        if other_active and len(eff_before) < len(pl["before"]):
            res["notes"].append("Another game is running: Game Mode stays as it is.")
    else:
        sid, eff_before = None, pl["before"]

    try:
        res["before"] = run_steps(eff_before, log)
        with open(lf, "ab") as out:
            out.write(header)
            out.flush()
            if game["source"] == "local":
                p = subprocess.Popen(st["argv"], env=_child_env(st["env"], st["unset"]), cwd=st["cwd"] or None,
                                     stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)
            else:
                p = subprocess.Popen(st["argv"], env=_child_env(st["env"], st["unset"]), cwd=st["cwd"] or None,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     start_new_session=True)
        res["pid"] = p.pid
        if game["source"] == "local":
            library.mark_running(game["id"], p.pid)
            try:
                res["rc"] = _wait(p)
            finally:
                library.mark_running(game["id"], p.pid, on=False)
                library.add_session(game["id"], time.time() - t0)
        else:
            _wait_steam_game(game["appid"], p)
    finally:
        if sid:
            res["after"] = sessions.release(sid, lambda s: run_steps(s, log))
    res["waited"] = True
    res["seconds"] = int(time.time() - t0)
    return res


def _reap(p):
    import threading
    threading.Thread(target=p.wait, daemon=True).start()


def _wait(p):
    """Wait for the game; SIGTERM / SIGINT / SIGHUP to us go on to the game's process group."""
    def fwd(sig, _f):
        try:
            os.killpg(p.pid, sig)
        except OSError:
            pass
    old = {s: signal.signal(s, fwd) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    try:
        return p.wait()
    finally:
        for s, h in old.items():
            signal.signal(s, h)


def _set_subreaper(on):
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        libc.prctl(36, 1 if on else 0, 0, 0, 0)
        return True
    except (OSError, AttributeError):
        return False


def _wait_subreaper(argv, env):
    """Wait for ARGV and any descendants reparented via PR_SET_CHILD_SUBREAPER."""
    sub = _set_subreaper(True)
    p = subprocess.Popen(argv, env=env, start_new_session=True)

    def fwd(sig, _f):
        try:
            os.killpg(p.pid, sig)
        except OSError:
            pass

    old = {s: signal.signal(s, fwd) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    try:
        rc = p.wait()
        if sub:
            while True:
                try:
                    _wpid, _wst = os.waitpid(-1, 0)
                except ChildProcessError:
                    break
        return rc
    finally:
        for s, h in old.items():
            signal.signal(s, h)
        if sub:
            _set_subreaper(False)


def wrap(cmd, game_id=None, environ=None):
    """`nfua-games --run %command%` (Steam's launch option): find the game from Steam's
    variables, run the before steps, run CMD with the game's environment, wait, run the after
    steps, exit with the game's code. A failing step never stops the game."""
    env = os.environ if environ is None else environ
    gid = game_id or ("steam:" + (env.get("SteamAppId") or env.get("SteamGameId") or "")).rstrip(":")
    lib = library.scan(with_running=False)
    game = library.find(lib, gid) if gid and gid != "steam" else None
    g = gate(env)
    if g or game is None:
        # not allowed: run the command untouched; no game known: only MangoHud (hidden) is added.
        # A launch option must never block a game.
        if not cmd:
            return 2
        why = fenced(cmd, env)
        if why:
            print("%s: %s" % (APP, why), file=sys.stderr)
            return 1
        e = None
        if not g:
            e = dict(env)
            e.update(default_mango(env, links.split_line(links.gamemode_line() or "")[0]))
        return _wait(subprocess.Popen(cmd, env=e, start_new_session=True))
    recover()
    pl = plan(game, wrapped_cmd=cmd, environ=env)
    st = pl["start"]
    why = fenced(st["argv"], env)
    if why:
        print("%s: %s" % (APP, why), file=sys.stderr)
        return 1
    e = dict(env)
    for k in st["unset"]:
        e.pop(k, None)
    e.update(st["env"])
    need_session = bool(pl["before"] or pl["after"] or sessions.has_active())
    if need_session:
        sid, eff_before, _other = sessions.acquire(game["id"], pl["before"], pl["after"], run_steps)
    else:
        sid, eff_before = None, pl["before"]
    try:
        run_steps(eff_before)
        return _wait_subreaper(st["argv"], e)
    finally:
        if sid:
            sessions.release(sid, run_steps)


# ---- install / uninstall through Steam's own dialogs ------------------------------------------
def steam_action(game, which):
    """`steam steam://install/<id>` or `steam://uninstall/<id>`: Steam shows its own dialog (the user
    picks the library folder and confirms there). Gated; Steam games only."""
    g = gate()
    if g:
        raise Refused(g)
    if game.get("source") != "steam" or not game.get("appid"):
        raise Refused("Only Steam games are installed through Steam.")
    if which not in ("install", "uninstall"):
        raise Refused("unknown action %s" % which)
    argv = [steam_cmd(), "steam://%s/%s" % (which, game["appid"])]
    _check(argv, which)
    p = subprocess.Popen(argv, env=_child_env({}), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    _reap(p)
    return {"action": which, "game": game["id"], "argv": argv}


# ---- prefix tools ------------------------------------------------------------------------------

TOOLS = ("folder", "prefix", "winecfg", "logs", "game_folder")


def tool_plan(game, which):
    """{"argv", "env", "refused"} for a prefix tool: folder = open the game folder, prefix = open
    the prefix's drive C, winecfg = Wine settings of the prefix, logs = the start log."""
    if which not in TOOLS:
        return {"argv": [], "env": {}, "refused": "unknown tool %s (one of %s)" % (which, ", ".join(TOOLS))}
    opener = ["xdg-open"]
    if which in ("folder", "game_folder"):
        f = game.get("folder")
        if not f or not os.path.isdir(f):
            return {"argv": [], "env": {}, "refused": "The game folder is not available."}
        return {"argv": opener + [f], "env": {}, "refused": None}
    if which == "prefix":
        p = game.get("prefix")
        if not p:
            return {"argv": [], "env": {}, "refused": "This game has no Proton prefix (native, or not started yet)."}
        d = os.path.join(p, "drive_c")
        return {"argv": opener + [d if os.path.isdir(d) else p], "env": {}, "refused": None}
    if which == "logs":
        cands = [log_file(game)]
        if game.get("appid") and game["source"] == "steam":
            cands.insert(0, os.path.join(os.path.expanduser("~"), "steam-%s.log" % game["appid"]))
        for c in cands:
            if os.path.isfile(c):
                return {"argv": opener + [c], "env": {}, "refused": None, "file": c}
        return {"argv": [], "env": {}, "refused": "No log yet. Proton writes one when PROTON_LOG=1 is in the "
                                                  "game's environment; games started here log their output."}
    # winecfg
    compat = game.get("compat")
    if not game.get("prefix") or not compat:
        return {"argv": [], "env": {}, "refused": "This game has no Proton prefix (native, or not started yet)."}
    tp = find_tool(game)
    if not tp:
        return {"argv": [], "env": {}, "refused": "The Proton build of this prefix was not found."}
    env = {"STEAM_COMPAT_DATA_PATH": compat, "STEAM_COMPAT_CLIENT_INSTALL_PATH": steam.root() or ""}
    if game.get("appid"):
        env["SteamAppId"] = env["SteamGameId"] = game["appid"]
    return {"argv": [os.path.join(tp, "proton"), "run", "winecfg"], "env": env, "refused": None}


def run_tool(game, which):
    g = gate()
    if g:
        raise Refused(g)
    tp = tool_plan(game, which)
    if tp["refused"]:
        raise Refused(tp["refused"])
    _check(tp["argv"], which)
    p = subprocess.Popen(tp["argv"], env=_child_env(tp["env"]), stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    _reap(p)
    return {"tool": which, "pid": p.pid, "argv": tp["argv"]}


def set_choice(game, changes):
    """Change a game's choices (gated: the profile file is the Game Library's own, but an
    automation session never changes anything)."""
    g = gate()
    if g and not g.startswith("Test harness"):
        raise Refused(g)
    return profiles.set_fields(game["id"], changes)
