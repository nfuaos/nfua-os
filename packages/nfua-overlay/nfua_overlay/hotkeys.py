"""The resident helper (`build/nfua-overlay-x`): its command line from the settings and the
shell's look, and what a hotkey does (`nfua-overlay --hotkey ACTION`)."""
import json
import os
import signal
import sys

from nfua_common import instance, paths, theme

from . import APP, SHORT, keys, settings

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
_PACKAGED_HELPER = os.path.join(HERE, "nfua-overlay-x")
_LOCAL_HELPER = os.path.join(HERE, "build", "nfua-overlay-x")
HELPER = _PACKAGED_HELPER if os.path.isfile(_PACKAGED_HELPER) else _LOCAL_HELPER


def rt(*parts):
    return paths.runtime_dir(SHORT, *parts)


def toast_path():
    return rt("toast")


def panel_flag():
    return rt("panel.open")


def splash_flag():
    return rt("splash.open")


def panel_sock():
    return instance.socket_path(APP + "-panel")


def splash(kind, **data):
    """If the Qt panel process is running, ask it to show a corner splash card."""
    sock = panel_sock()
    if not os.path.exists(sock):
        return False
    payload = dict(data, kind=kind)
    r = instance.ask(sock, "SPLASH " + json.dumps(payload, ensure_ascii=False), timeout=0.4)
    return bool(r and r.startswith("OK"))


def toast(text, action=""):
    """One line under the status sign (shown by the resident helper); with `action` (open_last,
    replay_off) a click on it runs that."""
    try:
        d = paths.runtime_dir(SHORT, create=True)
        tmp = os.path.join(d, "toast.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text.replace("\n", " ") + "\n" + (action + "\n" if action else ""))
        os.replace(tmp, os.path.join(d, "toast"))
    except OSError:
        pass


def scale():
    try:
        from nfua_common import scale as sc
        return float(sc.shell_scale() or 1)
    except Exception:                                    # noqa: BLE001
        return 1.0


def run_prefix():
    """How the helper starts this program again (the installed launcher when it exists)."""
    launcher = os.environ.get("NFUA_OVERLAY_SELF")
    if launcher:
        return [launcher]
    return [sys.executable, os.path.join(HERE, "run.py")]


def helper_argv(s=None, colours=None, factor=None):
    s = settings.load() if s is None else s
    for d in (os.path.dirname(settings.path()), paths.runtime_dir(SHORT)):
        os.makedirs(d, mode=0o700, exist_ok=True)       # the helper watches both folders
    c = colours or theme.colours_now("shell")
    f = factor or scale()
    argv = [os.environ.get("NFUA_OVERLAY_HELPER", HELPER)]
    if s.get("hotkeys_enabled", False):
        for action in settings.HOTKEY_ACTIONS:
            p = keys.parts(s.get("key_" + action, ""))
            if p:
                argv += ["--bind", "%s=%d:%s" % (action, p[0], p[1])]
    run = os.environ.get("NFUA_OVERLAY_HOTKEY_CMD")          # tests: a stand-in that only logs
    for a in ([run] if run else run_prefix()):
        argv += ["--run", a]
    for a in run_prefix() + ["--key-helper"]:
        argv += ["--reload", a]
    try:
        from nfua_common import fonts
        family = fonts.family("ui")
    except Exception:                                    # noqa: BLE001
        family = "sans"
    argv += ["--state", rt("state.json"), "--toast", toast_path(), "--settings", settings.path(),
             "--panel-flag", panel_flag(), "--panel-sock", panel_sock(), "--splash-flag", splash_flag(),
             "--lock", rt("keys.lock"),
             "--corner", s["dot"], "--dot", str(int(round(7 * f))), "--margin", str(int(round(6 * f))),
             "--font", family, "--font-px", str(int(round(12 * f))),
             "--bg", c.get("window", "#2b2b2b"), "--fg", c.get("text", "#ffffff"),
             "--rec", "#e81123", "--replay", c.get("text_dim", "#8a8a8a"),
             "--open-key", s.get("key_open_last", ""),
             "--mic-on", s.get("mic_on_colour", "#4cd37a"), "--mic-off", s.get("mic_off_colour", "#8a8a8a")]
    return argv


# ---------------------------------------------------------------- what a hotkey does
def dispatch(action, send):
    """`send(line)` -> (rc, result) talks to the capture daemon (started on demand)."""
    from nfua_common import lockwatch
    if lockwatch.is_session_locked():
        return 1
    if action == "panel":
        from . import panel_entry
        return panel_entry.toggle()
    if action == "save_replay":
        rc, res = send("SAVE", start=False)
        if rc != 0:
            toast("Instant replay is off: nothing to save (%s)" % (keys_text("replay") or "turn it on in the panel"))
        return rc
    if action == "replay":
        rc, res = send("REPLAY toggle")
        if rc != 0:
            toast("Instant replay did not start")
        return rc
    if action == "record":
        rc, res = send("RECORD toggle")
        if rc != 0:
            toast("Recording did not start")
        return rc
    if action == "mic":
        return send("MIC toggle")[0]
    if action == "open_last":
        return open_last()
    if action == "screenshot":
        return screenshot()
    if action == "replay_off":                           # the reminder toast's button
        rc, res = send("REPLAY off", start=False)
        return rc
    if action == "hud_reset":                            # MangoHud starts its lows again itself
        return 0
    if action == "fps":
        # MangoHud shows / hides its counter on the same key inside the game (toggle_hud);
        # here only the file is kept right (a game started before a key change gets it on reload)
        # and a game started without MangoHud is named (the key would do nothing there)
        from . import stats
        try:
            stats.write_mango()
        except OSError:
            pass
        check_hud()
        return 0
    if action == "hud_help":                             # the "no overlay in this game" toast's click
        launch(run_prefix() + ["--settings", "perf"])
        return 0
    if action == "bench":
        from . import bench
        return bench.hotkey(toast)
    return 2


HUD_HOW = ("Start it from the Game Library, or with the launch option nfua-games --run %command%, or put "
           "MANGOHUD=1 before its Steam launch option")


def mango_loaded(pid):
    """True when the process has MangoHud loaded (libMangoHud* in its memory map), False when not,
    None when it cannot be told (gone, not ours). Read only; reads /proc/<pid>/maps in pieces."""
    try:
        with open("/proc/%d/maps" % int(pid), "rb") as f:
            tail = b""
            while True:
                chunk = f.read(1 << 16)
                if not chunk:
                    return False
                if b"libMangoHud" in tail + chunk:
                    return True
                tail = chunk[-16:]
    except (OSError, ValueError, TypeError):
        return None


def elf_bits(path):
    """32 or 64 for an ELF file (its class byte), None when it is not one or cannot be read."""
    try:
        with open(path, "rb") as f:
            head = f.read(5)
    except OSError:
        return None
    if len(head) < 5 or head[:4] != b"\x7fELF":
        return None
    return {1: 32, 2: 64}.get(head[4])


def check_hud(display=None):
    """On the overlay key: when the window in front is a game whose process has no MangoHud, say
    so in a toast (a click opens the Performance overlay page). Returns mango_loaded's answer, or
    None when no game is in front. Only on the key press: two xprop calls and one maps file."""
    from . import games
    g = games.focused_game(display)
    if not g or not g.get("pid"):
        return None
    loaded = mango_loaded(g["pid"])
    if loaded is False:
        g = dict(g, name=games.display_name(g))          # "Grand Theft Auto IV", not the class Steam_proton
        # MANGOHUD=1 set but nothing loaded in a 32-bit process: the distribution ships MangoHud
        # for 64-bit programs only (no i386 package), so only Proton's 64-bit mode can load it
        if elf_bits("/proc/%d/exe" % g["pid"]) == 32 and games.proc_env(g["pid"]).get("MANGOHUD") == "1":
            toast("%s is a 32-bit game: the overlay needs Proton's 64-bit mode (the Game Library does this for "
                  "you; click: how)" % g["name"], "hud_help")
        else:
            toast("No Performance overlay in %s: start it from the Game Library or put MANGOHUD=1 before its "
                  "launch option (click: how)" % g["name"], "hud_help")
    return loaded


# ---------------------------------------------------------------- the helper's fixed unit
UNIT = "nfua-overlay-keys"                    # one name, no number (user: "tidy the services", 2026-11-20)
UNIT_TEXT = "Overlay hotkeys"
IN_UNIT = "NFUA_OVERLAY_KEYS_UNIT"            # set in the unit's environment: run the helper right here


def cgroup_unit():
    """The unit this process runs in (the last part of its cgroup path), "" when unknown.
    $NFUA_OVERLAY_CGROUP_FILE stands in for /proc/self/cgroup in tests."""
    try:
        with open(os.environ.get("NFUA_OVERLAY_CGROUP_FILE") or "/proc/self/cgroup") as f:
            return f.read().strip().rsplit("/", 1)[-1]
    except OSError:
        return ""


def inside_unit():
    """True for a copy running inside the helper's own unit: marked by $NFUA_OVERLAY_KEYS_UNIT, or started by
    any other path (nfua-shell --restart overlay, a units table) whose cgroup is nfua-overlay-keys.service or a
    numbered nfua-overlay-keys-<n>.service. Such a copy runs the helper right there and never starts the unit
    again: systemd would stop the very unit it runs in (live 2026-11-20 14:40)."""
    if os.environ.get(IN_UNIT):
        return True
    unit = cgroup_unit()
    return unit == UNIT + ".service" or (unit.startswith(UNIT + "-") and unit.endswith(".service"))


def lock_path():
    return rt("keys.lock")


def helper_pid():
    """Pid of the running helper: the holder of its lock (/proc/locks by the lock file's inode),
    checked to be our helper program; None when none runs."""
    try:
        st = os.stat(lock_path())
    except OSError:
        return None
    want = ":%d" % st.st_ino
    try:
        with open("/proc/locks") as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    for ln in lines:
        parts = ln.split()
        if len(parts) >= 6 and parts[1] == "FLOCK" and parts[5].endswith(want) and \
                parts[5].split(":")[:2] == ["%02x" % os.major(st.st_dev), "%02x" % os.minor(st.st_dev)]:
            try:
                pid = int(parts[4])
                exe = os.path.basename(os.readlink("/proc/%d/exe" % pid))
            except (ValueError, OSError):
                continue
            if exe.startswith("nfua-overlay-x") or exe == os.path.basename(
                    os.environ.get("NFUA_OVERLAY_HELPER", HELPER)):
                return pid
    return None


def start_helper_unit(restart_running=False):
    """Run the key helper as the fixed user unit nfua-overlay-keys ("Overlay hotkeys") with the
    session's environment, through the library's restart helper (it also stops and clears
    numbered leftovers like nfua-overlay-keys-011525). A helper that already runs is left alone,
    unless `restart_running`: then it is asked to quit (SIGTERM to the lock holder) first.
    (ok, detail); detail "running" when nothing was done."""
    from nfua_common import restart
    pid = helper_pid()
    if pid and not restart_running:
        return True, "running"
    env, _donor = restart.session_env()
    if env is None:
        return False, "no desktop session found to take the environment from"
    env = dict(env, **{IN_UNIT: "1"})

    def quit_old():
        p = helper_pid()
        if p:
            os.kill(p, signal.SIGTERM)
    return restart.restart(run_prefix() + ["--key-helper"], UNIT, quit=quit_old,
                           alive=lambda: helper_pid() is not None, ready=lambda: helper_pid() is not None,
                           env=env, restart_on_failure=True,
                           properties=("RestartSec=2", "StartLimitIntervalSec=60", "StartLimitBurst=5"),
                           description=UNIT_TEXT)


def keys_text(action):
    return settings.load().get("key_" + action, "")


def status_json():
    r = instance.ask(instance.socket_path(APP), "STATUS", timeout=2)
    try:
        return json.loads(r) if r else {}
    except ValueError:
        return {}


def last_clip():
    """The newest saved clip or screenshot (the daemon's, or the one remembered on disk), or None."""
    cands = [status_json().get("last_saved")]
    try:
        from . import engine
        with open(os.path.join(engine.state_dir(), "last-clip"), encoding="utf-8") as f:
            cands.append(f.read().strip())
    except OSError:
        pass
    cands = [p for p in cands if p and os.path.isfile(p)]
    return max(cands, key=os.path.getmtime) if cands else None


def remember(path):
    try:
        from . import engine
        with open(os.path.join(engine.state_dir(), "last-clip"), "w", encoding="utf-8") as f:
            f.write(path)
    except OSError:
        pass


# ---------------------------------------------------------------- screenshot through Snip
_SNIP = {}


def snip_command():
    from nfua_common import apps
    return os.environ.get("NFUA_OVERLAY_SNIP") or apps.command("nfua-snip") or apps.command("snip") or "snip"


def snip_can_full(cmd):
    """Does this Snip take a full-screen picture by command (`--full ... --output FILE`)?"""
    if cmd not in _SNIP:
        import subprocess
        try:
            r = subprocess.run([cmd, "--help"], capture_output=True, text=True, timeout=10)
            _SNIP[cmd] = "--full" in (r.stdout + r.stderr)
        except (OSError, subprocess.SubprocessError):
            _SNIP[cmd] = False
    return _SNIP[cmd]


def screenshot_path(s=None, game=None):
    from . import engine, games
    s = settings.load() if s is None else s
    g = game or games.current()["name"]
    folder = os.path.join(settings.clips_root(s), g, "Screenshots")
    return engine._unique(os.path.join(folder, "%s %s.png" % (g, engine.stamp())))


def game_point():
    """The middle of the window in front (so Snip takes the monitor the game is on), or None."""
    from . import games
    wid = games.active_window()
    if not wid:
        return None
    import re
    import subprocess
    try:
        r = subprocess.run(["xwininfo", "-id", hex(wid)], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    v = {}
    for k in ("Absolute upper-left X", "Absolute upper-left Y", "Width", "Height"):
        m = re.search(r"%s:\s+(-?\d+)" % k, r.stdout)
        if not m:
            return None
        v[k] = int(m.group(1))
    return (v["Absolute upper-left X"] + v["Width"] // 2, v["Absolute upper-left Y"] + v["Height"] // 2)


def screenshot():
    """The whole screen the game is on, through Snip (the shell's only screenshot tool), into
    <clips>/<Game>/Screenshots/; a toast with the name, its click opens it."""
    import subprocess
    cmd = snip_command()
    if not snip_can_full(cmd):
        toast("Snip cannot take a full-screen picture by command yet (needs snip --full)")
        return 1
    out = screenshot_path()
    os.makedirs(os.path.dirname(out), exist_ok=True)
    argv = [cmd, "--full", "--output", out]
    pt = game_point()
    if pt:
        argv[2:2] = ["--at", "%d,%d" % pt]
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=20)
        ok = r.returncode == 0 and os.path.isfile(out)
        why = (r.stderr.strip().splitlines() or ["Snip failed"])[-1] if not ok else ""
    except (OSError, subprocess.SubprocessError) as e:
        ok, why = False, str(e)
    if not ok:
        toast("Screenshot not taken: %s" % why)
        return 1
    remember(out)
    splash("screenshot_saved", path=out)
    toast("Screenshot saved \u00b7 %s" % os.path.basename(out), action="open_last")
    return 0


def launch(argv):
    from nfua_common import restart, scale
    try:
        restart.launch(argv, env=scale.child_env())
    except Exception:                                    # noqa: BLE001
        import subprocess
        subprocess.Popen(argv, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)


def open_last(folder=False):
    """Open the last clip in the default player (or its folder)."""
    p = last_clip()
    if not p:
        toast("No clip saved yet")
        return 1
    opener = os.environ.get("NFUA_OVERLAY_OPEN", "xdg-open")
    launch([opener, os.path.dirname(p) if folder else p])
    return 0


def table(s=None):
    """Every hotkey of the overlay (for the Key Binder): action, key text, X parts, label."""
    s = settings.load() if s is None else s
    enabled = bool(s.get("hotkeys_enabled", False))
    out = []
    for a in settings.HOTKEY_ACTIONS:
        k = s.get("key_" + a, "")
        p = keys.parts(k) if k else None
        mods = [m.lower() for m, b in keys.MODS if p and p[0] & b]
        out.append({"action": a, "key": k, "mods": mods, "keysym": p[1] if p else None,
                    "enabled": enabled,
                    "label": "NFUA Overlay: " + settings.HOTKEY_TEXTS[a],
                    "where": "in the game (MangoHud)" if a in settings.IN_GAME else "raw key watcher (also over full-screen games)"})
    return out


_KB = {}


def keybinder_taken(refresh=False):
    """{combo: label} of the keys other programs use, from the Key Binder's list (active bindings
    that are not the overlay's own); {} without the Key Binder."""
    if "v" in _KB and not refresh:
        return _KB["v"]
    out = {}
    try:
        from nfua_common import apps
        argv = apps.run_args("nfua-keybinder", "--list", "--json")
        if argv:
            import subprocess
            r = subprocess.run(argv, capture_output=True, text=True, timeout=10)
            for b in json.loads(r.stdout or "{}").get("bindings", []):
                src = json.dumps(b.get("source", {})) + b.get("id", "")
                if b.get("state") != "active" or "overlay" in src or not b.get("combo"):
                    continue
                try:
                    out[keys.normal(b["combo"])] = b.get("label") or b["combo"]
                except ValueError:
                    continue
    except Exception:                                    # noqa: BLE001
        out = {}
    _KB["v"] = out
    return out


def conflict(action, combo, s=None, taken=None):
    """Why `combo` cannot be the key of `action` ('' = it can)."""
    if not combo:
        return ""
    s = settings.load() if s is None else s
    for a in settings.HOTKEY_ACTIONS:
        if a != action and s.get("key_" + a) == combo:
            return "already used here for: " + settings.HOTKEY_TEXTS[a]
    if combo in keys.TAKEN:
        return "used by the desktop for: " + keys.TAKEN[combo]
    taken = keybinder_taken() if taken is None else taken
    if combo in taken:
        return "used by: " + taken[combo]
    return ""
