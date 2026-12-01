"""Game Mode core: no Qt, standard library plus the shell library's neutral modules.

Two things, both undone exactly by `off()`:

  freeze  SIGSTOP the process trees of the apps the user ticked (a window's owner, climbed up
          while the parent runs the same program, plus every descendant). A frozen app uses no
          CPU at all and comes back exactly where it was (SIGCONT). Memory stays as it is.
  split   the 5950X has two 8-core halves (CCD0 = CPUs 0-7, CCD1 = 8-15, separate L3). The game
          tree gets CCD0, every other process of the user gets CCD1 (sched_setaffinity per
          thread; no root, so root processes such as Xorg stay where they are). Old masks are
          saved and put back; threads made during game mode get all CPUs back.

Never frozen: the game tree (SteamGameId != 0 or WINEPREFIX in its environment, or comm cs2),
Steam (the game is its child), the shell (every program of the shell's app table, everything
run from the apps folder, the library's protected list, xfce / xfwm4), sound, this program.
Apps whose sessions drop when frozen are offered unticked by default.

Safety:
  - state in $XDG_RUNTIME_DIR/nfua/gamemode/state.json (gone at log-out, when the processes
    are gone too); `off` works from any process, also after a crash of the one that turned it
    on. During the rename the state is also written to the old runtime folder (the taskbar's
    Start logo watches it) and `off` also undoes a state found only there.
  - an automation session only plans: nothing is stopped or moved
    unless NFUA_GAMEMODE_TEST_ROOT is set, and then ONLY descendants of that pid are touched
    (the tests' own stand-in processes).
"""

import fcntl
import json
import os
import pwd
import shutil
import signal
import subprocess
import sys
import time

import wire          # noqa: F401  (finds the shared library)
import tiers
import topo
from nfua_common import apps as shell_apps, automation, legacy, paths, protected

APP = "nfua-gamemode"            # command, window class, socket, menu entry
ID = "gamemode"                  # ~/.config/nfua/gamemode and the other XDG folders
HOME = pwd.getpwuid(os.getuid()).pw_dir
UID = os.getuid()
NCPU = os.cpu_count() or 1
ALL_CPUS = set(range(NCPU))
TOPO = topo.read(NCPU)              # the CPU layout: which CPUs the game gets (topo.py)
ALL_CPUS = set(TOPO.cpus) or ALL_CPUS
GAME_CPUS = set(TOPO.game)
REST_CPUS = set(TOPO.rest)
LOW_CPUS = set(TOPO.low)             # "Lower priority" apps: the last two cores of the rest

# comm names never frozen (first 15 bytes, as /proc/<pid>/comm); the shell's own programs come
# from the shell's app table and the library's protected list (shell_names())
KEEP_COMM = {
    "steam", "steamwebhelper", "reaper", "pressure-vessel", "steam-runtime-l", "srt-bwrap",
    "Xorg", "X", "xfwm4", "xfce4-session", "xfsettingsd", "xfdesktop", "xfconfd",
    "xfce4-panel", "xfce4-notifyd", "xfce4-settings-", "xfce4-power-man",
    "pipewire", "pipewire-pulse", "wireplumber", "pulseaudio",
    "dbus-daemon", "dbus-broker", "systemd", "gnome-keyring-d", "at-spi-bus-laun",
    "at-spi2-registr", "xdg-desktop-por", "xdg-document-po", "xdg-permission-",
    "gamescope", "gamemoded", "edge-grab", "snip-print-watc", "xsecurelock",
}
# argv fragments of Steam and its runtime never frozen
KEEP_ARGV = ("/.steam/", "/.local/share/Steam/", "pressure-vessel", "steam-runtime", "steamrt")
KEEP_COMM_PREFIX = ("srt-", "pv-", "steam")
# ------------------------------------------------------------------ places
def old_names():
    """The app's names before the rename (its old command = its old folder names)."""
    try:
        return shell_apps.names(APP, "folder")[1:]
    except Exception:                       # noqa: BLE001 - no transition table: nothing old
        return []


def _old_dir(kind):
    """[old XDG folder of KIND] for each old name (the app used <base>/<old name>)."""
    return [os.path.join(paths.base(kind), o) for o in old_names()]


_MIGRATED = set()


def _migrate(kind):
    """Copy the old folder of KIND to the new one, once (copy, never move)."""
    if kind in _MIGRATED:
        return
    _MIGRATED.add(kind)
    for old in _old_dir(kind):
        try:
            fence(old)
            fence(paths.app_dir(kind, ID))
            if paths.migrate(ID, old, kind=kind)["why"] != "no old":
                return
        except OSError:
            _MIGRATED.discard(kind)         # try again next time
            return


def test_env():
    """A test is running: a test root, the harness's markers, or a HOME that is not the
    account's own."""
    return (test_root() is not None or in_harness()
            or os.path.realpath(os.environ.get("HOME") or HOME) != os.path.realpath(HOME))


def fence(path):
    """In a test, Game Mode's files must live in the test's own HOME / runtime folder, never in
    the account's real ones (2026-11-19: an old version wrote test journal lines into the real
    modes.log because it took the state folder from the password database)."""
    if not test_env():
        return path
    real = os.path.realpath(HOME)
    home = os.path.realpath(os.environ.get("HOME") or "")
    p = os.path.realpath(path)
    allowed = [x for x in (os.environ.get("XDG_RUNTIME_DIR"), os.environ.get("W")) if x]
    if home and home != real:
        allowed.append(home)
    if any((p + os.sep).startswith(os.path.realpath(a) + os.sep) for a in allowed):
        return path
    if (p + os.sep).startswith(real + os.sep) or not allowed:
        raise RuntimeError("%s: a test must not use the real folder %s" % (APP, path))
    return path


def _dir(kind):
    _migrate(kind)
    d = fence(paths.app_dir(kind, ID))
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def runtime_dir():
    return _dir("runtime")


def state_dir():
    return _dir("state")


def data_dir():
    return _dir("data")


def config_dir():
    return _dir("config")


def logs_dir():
    d = fence(legacy.getenv("NFUA_GAMEMODE_LOGS") or os.path.join(data_dir(), "logs"))
    os.makedirs(d, exist_ok=True)
    if not legacy.getenv("NFUA_GAMEMODE_LOGS"):
        _adopt_old_logs(d)
    return d


def _adopt_old_logs(d):
    """Recordings that MangoHud still writes to the old logs folder (a launch option copied
    before the rename) are copied into the new one, so every run shows. Copy, never move."""
    import shutil
    for old in _old_dir("data"):
        od = os.path.join(old, "logs")
        try:
            names = os.listdir(od)
        except OSError:
            continue
        for n in names:
            if n.endswith(".csv") and not os.path.exists(os.path.join(d, n)):
                try:
                    shutil.copy2(os.path.join(od, n), os.path.join(d, n))
                except OSError:
                    pass


CODE_DIR = os.path.dirname(os.path.realpath(__file__))
PACKAGED_COMMAND = "/usr/bin/" + APP           # the package's wrapper (nfua-gamemode on NFUA OS)


def _launcher_for(home, code_dir):
    """The command for HOME when this copy runs from CODE_DIR: the user install's
    ~/.local/bin/nfua-gamemode (this PC: unchanged), or the package's /usr/bin/nfua-gamemode when
    the code runs from the package folder (/usr/lib/nfua/nfua-gamemode) and the account has no own
    launcher (an installed NFUA OS: ~/.local/bin/nfua-gamemode does not exist there)."""
    own = os.path.join(home, ".local", "bin", APP)
    packaged = os.path.realpath(code_dir) == os.path.join(legacy.INSTALLED_APPS_DIR, APP)
    if packaged and not os.path.lexists(own):
        return PACKAGED_COMMAND
    return own


def launcher_path():
    """The installed command (absolute: Steam's PATH may lack ~/.local/bin): the launch option's
    wrapper and the automatic mode's sign-in entry name it."""
    return _launcher_for(HOME, CODE_DIR)


def state_path():
    return os.path.join(runtime_dir(), "state.json")


def old_state_paths():
    return [os.path.join(o, "state.json") for o in _old_dir("runtime")]


def settings_path():
    return os.path.join(config_dir(), "settings.json")


def modes_path():
    return os.path.join(state_dir(), "modes.log")


# ------------------------------------------------------------------ guard
def test_root():
    v = legacy.getenv("NFUA_GAMEMODE_TEST_ROOT") or ""
    return int(v) if v.isdigit() else None


def agent_session():
    """True when running inside an automation session."""
    return automation.in_environ()


def _syscheck_cmd():
    override = (legacy.getenv("NFUA_GAMEMODE_SYSCHECK") or "").strip()
    if override:
        return [override]
    exe = shutil.which("nfua-syscheck")
    if exe:
        return [exe]
    if os.path.isfile("/usr/bin/nfua-syscheck"):
        return ["/usr/bin/nfua-syscheck"]
    return None


def preflight(timeout=0.22):
    """Fast (<=0.25s) System Check preflight advisory hook (M-55). Clean fallback if uninstalled; never blocks."""
    cmd = _syscheck_cmd()
    if not cmd:
        return None
    try:
        r = subprocess.run(cmd + ["--preflight", "--json"], capture_output=True, text=True, timeout=timeout)
        if r.returncode == 0 and r.stdout.strip():
            data = json.loads(r.stdout)
            if isinstance(data, dict):
                return data
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return None


def in_harness():
    return any(legacy.getenv(k) for k in ("NFUA_TEST_NO_ROOT", "NFUA_TEST_SUDO_SHIM"))


def may_act():
    """True when changes are allowed: the user's own start, or a test bound to its stand-ins.
    A test harness without a test root and an automation session only plan."""
    if test_root() is not None:
        return True
    return not agent_session() and not in_harness()


# ------------------------------------------------------------------ settings
DEFAULTS = {"cpu_mode": "auto", "manual_game": {}, "tiers": {}, "stop_with_game": True,
            "off_on_lock": True, "remind_after_min": 60, "auto_on": False, "bench": None,
            "osd": True, "focus_assist": True,
            "jobs": {"timers": [], "search": False, "qbittorrent": False}}


def read_settings():
    """The settings; the old tick lists become tiers (ticked = Freeze, unticked = Leave alone)."""
    try:
        with open(settings_path()) as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    if not isinstance(d, dict):
        d = {}
    out = dict(DEFAULTS, **{k: v for k, v in d.items() if k in DEFAULTS})
    t = dict(out.get("tiers") or {})
    for k in d.get("ticked", []) or []:
        t.setdefault(k, tiers.FREEZE)
    for k in d.get("unticked", []) or []:
        t.setdefault(k, tiers.LEAVE)
    out["tiers"] = {k: v for k, v in t.items() if v in tiers.TIERS}
    if "cpu_mode" not in d and d.get("split") is False:      # the old switch "split" off = Off
        out["cpu_mode"] = "off"
    if out.get("cpu_mode") not in topo.MODES:
        out["cpu_mode"] = "auto"
    return out


SETTABLE = {"cpu_mode": ("CPUs for the game: auto (by the CPU's layout), manual (your CPU map), off (no split)",
                         topo.MODES)}


def get_setting(key):
    if key not in SETTABLE:
        raise KeyError(key)
    return read_settings().get(key)


def set_setting(key, value):
    """Change one setting from the command line (other programs, e.g. Performance Presets).
    Returns the note on when it takes effect. KeyError / ValueError when not allowed."""
    if key not in SETTABLE:
        raise KeyError(key)
    if value not in SETTABLE[key][1]:
        raise ValueError("%s: one of %s" % (key, ", ".join(SETTABLE[key][1])))
    d = read_settings()
    d[key] = value
    write_settings(d)
    if read_state().get("on"):
        return "Game Mode is on: the new CPU choice applies the next time it turns on"
    return "applies when Game Mode turns on"


def cpu_choice(settings=None):
    """The CPU layout chosen for these settings (topo.choose: auto / manual / off)."""
    return topo.choose(settings if settings is not None else read_settings(), NCPU)


def write_settings(d):
    p = settings_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(dict(DEFAULTS, **d), f, indent=1)
    os.replace(tmp, p)


# Wine / Proton infrastructure and crash helpers: never count as an active game on their own
GAME_HELPER_COMM = frozenset((
    "wineserver", "wineboot.exe", "services.exe", "winedevice.exe",
    "plugplay.exe", "svchost.exe", "rpcss.exe", "explorer.exe",
    "conhost.exe", "tabtip.exe", "crashreporter", "crashpad_handler",
    "breakpad", "bugsplat", "wine-crash",
))
AUDIO_EXEMPT = frozenset(("pipewire", "pipewire-pulse", "wireplumber"))

# ------------------------------------------------------------------ processes
class Proc:
    __slots__ = ("pid", "ppid", "comm", "argv", "exe", "state", "game", "jiffies")

    def __init__(self, pid, ppid, comm, argv, exe, state, game, jiffies=0):
        self.pid, self.ppid, self.comm, self.argv = pid, ppid, comm, argv
        self.exe, self.state, self.game, self.jiffies = exe, state, game, jiffies


STATS = {"reads": 0, "affinity": 0}       # counters for the watcher's cost (tests)


def _read(path, binary=False):
    STATS["reads"] += 1
    try:
        with open(path, "rb" if binary else "r") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def _is_game_env(env):
    for item in env.split(b"\0"):
        if item.startswith(b"SteamGameId="):
            v = item[12:]
            if v and v != b"0":
                return True
        elif item.startswith(b"WINEPREFIX=") and len(item) > 11:
            return True
        elif item == b"NFUA_GAMEMODE_GAME=1":       # started through `nfua-gamemode --run`
            return True
    return False


def is_game_helper(comm, argv=None):
    """True for Wine/Proton background daemons and crash reporters that can outlive the game."""
    c = (comm or "").strip().lower()
    if c in GAME_HELPER_COMM or any(len(h) > 15 and h[:15] == c for h in GAME_HELPER_COMM):
        return True
    if argv:
        base = os.path.basename(str(argv[0]).replace("\\", "/")).lower()
        if base in GAME_HELPER_COMM or base.removesuffix(".exe") in GAME_HELPER_COMM:
            return True
    return False


_PCACHE = {}          # pid -> (start time, Proc): a known process costs one read of its stat line
_PROT_CACHE = {"names": None, "at": 0.0}
YOUNG_S = 10.0        # a process this young is read in full every time: exec keeps the start time,
                      # so a child seen between fork and exec would keep its parent's environment


def processes(cached=False):
    """{pid: Proc} of this user's processes (in test mode: only descendants of the test root).
    `cached` (the watcher): a process seen before (same pid and start time) is not read again,
    only its stat line (parent and state); its name, command line and environment stay."""
    out = {}
    live = set()
    young = None
    if cached:                     # processes younger than this are read in full (exec after fork)
        try:
            up = float((_read("/proc/uptime") or "0").split()[0])
        except (ValueError, IndexError):
            up = 0.0
        young = (up - YOUNG_S) * (os.sysconf("SC_CLK_TCK") or 100)
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        pid = int(name)
        try:
            if os.stat("/proc/%d" % pid).st_uid != UID:
                continue
        except OSError:
            continue
        stat = _read("/proc/%d/stat" % pid)
        if not stat:
            continue
        try:
            rest = stat[stat.rindex(")") + 2:].split()
            st, ppid, start = rest[0], int(rest[1]), rest[19]
            jiffies = int(rest[11]) + int(rest[12])
        except (ValueError, IndexError):
            continue
        live.add(pid)
        if cached and pid in _PCACHE and _PCACHE[pid][0] == start and start.isdigit() and int(start) < young:
            p = _PCACHE[pid][1]
            p.state, p.ppid, p.jiffies = st, ppid, jiffies
            out[pid] = p
            continue
        comm = (_read("/proc/%d/comm" % pid) or "").strip()
        raw = _read("/proc/%d/cmdline" % pid, binary=True) or b""
        argv = [a.decode("utf-8", "replace") for a in raw.split(b"\0") if a]
        try:
            exe = os.readlink("/proc/%d/exe" % pid)
        except OSError:
            exe = ""
        env = _read("/proc/%d/environ" % pid, binary=True) or b""
        game = comm == "cs2" or _is_game_env(env)
        out[pid] = Proc(pid, ppid, comm, argv, exe, st, game, jiffies)
        if cached:
            _PCACHE[pid] = (start, out[pid])
            _TIDS.pop(pid, None)
    if cached:
        for gone in set(_PCACHE) - live:
            _PCACHE.pop(gone, None)
            _TIDS.pop(gone, None)
    root = test_root()
    if root is not None:
        out = {p: v for p, v in out.items() if p != root and _descends(p, root, out)}
    return out


def _descends(pid, root, procs):
    seen = 0
    while pid in procs and seen < 512:
        pid = procs[pid].ppid
        if pid == root:
            return True
        seen += 1
    return False


def children_map(procs):
    kids = {}
    for p in procs.values():
        kids.setdefault(p.ppid, []).append(p.pid)
    return kids


def tree(pid, kids):
    out, todo = [], [pid]
    while todo:
        p = todo.pop()
        out.append(p)
        todo.extend(kids.get(p, ()))
    return out


def _game_roots(procs, kids):
    """Top-most p.game process PIDs whose subtree contains at least one non-helper game process."""
    roots = []
    for p in procs.values():
        if not p.game:
            continue
        anc = procs.get(p.ppid)
        is_sub = False
        seen = 0
        while anc is not None and seen < 512:
            if anc.game:
                is_sub = True
                break
            anc = procs.get(anc.ppid)
            seen += 1
        if is_sub:
            continue
        t = tree(p.pid, kids)
        if any(procs[x].game and not is_game_helper(procs[x].comm, procs[x].argv) for x in t if x in procs):
            roots.append((p.pid, t))
    return roots


def game_pids(procs=None):
    procs = procs if procs is not None else processes()
    kids = children_map(procs)
    out = set()
    for _root, t in _game_roots(procs, kids):
        out.update(t)
    return out


NO_WINDOW_GRACE_S = 600.0      # never count a process tree with no window for 10 minutes
IDLE_AFTER_WINDOW_S = 15.0     # once a window closes, drop an idle lingering launcher after 15 s
IDLE_NO_WINDOW_S = 120.0       # drop a tree that never opened a window and stays idle after 2 min
ACTIVE_CPU_RATIO = 0.02        # 2% of 1 core counts as active CPU use
WINDOW_POLL_S = 10.0
_GAME_WATCH = {"trees": {}, "wins": {}, "win_at": 0.0, "roots": set()}


def _proc_start_key(pid):
    st = _PCACHE.get(pid)
    if st:
        return st[0]
    _s, start = _proc_state_and_start(pid)
    return start or ""


def active_game_pids(procs=None, wins=None, now=None):
    """(active_pids, has_window, cpu_active): filters out lingering Wine helpers / tray launchers
    using window ownership, CPU activity, and the 10-minute no-window limit."""
    procs = procs if procs is not None else processes()
    now = time.time() if now is None else now
    kids = children_map(procs)
    roots = _game_roots(procs, kids)
    if not roots:
        _GAME_WATCH["trees"].clear()
        _GAME_WATCH["roots"] = set()
        return set(), False, False
    root_keys = {(r, _proc_start_key(r)) for r, _t in roots}
    if wins is None:
        if now - _GAME_WATCH["win_at"] >= WINDOW_POLL_S or root_keys != _GAME_WATCH["roots"]:
            _GAME_WATCH["wins"] = window_pids()
            _GAME_WATCH["win_at"] = now
            _GAME_WATCH["roots"] = root_keys
        wins = _GAME_WATCH["wins"]
    else:
        _GAME_WATCH["roots"] = root_keys
    win_pids = set(wins)
    hz = float(os.sysconf("SC_CLK_TCK") or 100)
    active = set()
    any_win = False
    any_cpu = False
    live_keys = set()
    for root_pid, t in roots:
        key = (root_pid, _proc_start_key(root_pid))
        live_keys.add(key)
        real_pids = [x for x in t if x in procs and not is_game_helper(procs[x].comm, procs[x].argv)]
        has_win = bool(set(real_pids) & win_pids)
        jiffies = sum(procs[x].jiffies for x in real_pids)
        info = _GAME_WATCH["trees"].get(key)
        cpu_busy = False
        if info is None:
            info = {"first_seen": now, "had_window": has_win,
                    "last_window": now if has_win else None,
                    "last_cpu": now, "prev_jiffies": jiffies, "prev_t": now}
            _GAME_WATCH["trees"][key] = info
            cpu_busy = jiffies > 0
        else:
            dt = now - info["prev_t"]
            if dt >= 0.5:
                dj = jiffies - info["prev_jiffies"]
                if dj >= 0 and (dj / (hz * dt)) >= ACTIVE_CPU_RATIO:
                    info["last_cpu"] = now
                    cpu_busy = True
                info["prev_jiffies"] = jiffies
                info["prev_t"] = now
            elif now - info["last_cpu"] < 3.0:
                cpu_busy = True
            if has_win:
                info["had_window"] = True
                info["last_window"] = now
        win_ref = info["last_window"] if info["last_window"] is not None else info["first_seen"]
        if not has_win and (now - win_ref) >= NO_WINDOW_GRACE_S:
            continue
        if has_win:
            tree_active = True
        elif info["had_window"]:
            tree_active = (now - max(info["last_cpu"], info["last_window"])) < IDLE_AFTER_WINDOW_S
        else:
            tree_active = (now - info["last_cpu"]) < IDLE_NO_WINDOW_S
        if tree_active:
            active.update(t)
            if has_win:
                any_win = True
            if cpu_busy:
                any_cpu = True
    for gone in set(_GAME_WATCH["trees"]) - live_keys:
        _GAME_WATCH["trees"].pop(gone, None)
    return active, any_win, any_cpu


_SHELL = {}


def shell_names():
    """comm names (first 15 bytes) of the shell's own programs: every new and old name of the
    shell's app table, plus the library's protected list."""
    if "names" not in _SHELL:
        names = set()
        try:
            for rows in shell_apps.table().values():
                for new, olds in rows.items():
                    names.add(new)
                    names.update(olds)
        except Exception:                   # noqa: BLE001 - no table: the protected list only
            pass
        try:
            names.update(protected.names())
        except Exception:                   # noqa: BLE001
            pass
        _SHELL["names"] = {n[:15] for n in names} | {(n + "-watch")[:15] for n in names}
        try:
            _SHELL["dir"] = os.path.realpath(legacy.apps_dir()) + os.sep
        except Exception:                   # noqa: BLE001
            _SHELL["dir"] = None
    return _SHELL["names"]


def shell_program(p):
    """True for a program of the shell: its name is in the shell's table (or starts with the
    new prefix), or its script / executable lives in the apps folder."""
    names = shell_names()
    if p.comm in names or p.comm.startswith("nfua-"):
        return True
    top = _SHELL.get("dir")
    for a in list(p.argv[:3]) + [p.exe]:
        if not a.startswith("/"):
            continue
        if top and (a + os.sep).startswith(top):
            return True
        if os.path.basename(a) in names and os.path.basename(os.path.dirname(a)) == "bin":
            return True
    return False


def kept(p):
    if p.pid == os.getpid() or p.comm in KEEP_COMM or p.game or p.comm.startswith(KEEP_COMM_PREFIX):
        return True
    a = " ".join(p.argv[:3]) + " " + p.exe
    return any(k in a for k in KEEP_ARGV) or shell_program(p)


# ------------------------------------------------------------------ windows -> apps
def window_pids():
    """pids owning a managed top-level window (_NET_CLIENT_LIST), with their titles."""
    env = dict(os.environ)
    try:
        r = subprocess.run(["xprop", "-root", "-notype", "_NET_CLIENT_LIST"], env=env,
                           capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    ids = [w.strip().rstrip(",") for w in r.stdout.split("#", 1)[-1].split()] if "#" in r.stdout else []
    out = {}
    for wid in ids:
        if not wid.startswith("0x"):
            continue
        try:
            q = subprocess.run(["xprop", "-id", wid, "-notype", "_NET_WM_PID", "_NET_WM_NAME", "WM_CLASS"],
                               env=env, capture_output=True, text=True, timeout=3).stdout
        except (OSError, subprocess.TimeoutExpired):
            continue
        pid, title, cls = None, "", ""
        for line in q.splitlines():
            if line.startswith("_NET_WM_PID"):
                v = line.split("=", 1)[-1].strip()
                pid = int(v) if v.isdigit() else None
            elif line.startswith("_NET_WM_NAME"):
                title = line.split("=", 1)[-1].strip().strip('"')
            elif line.startswith("WM_CLASS"):
                parts = [s.strip().strip('"') for s in line.split("=", 1)[-1].split(",")]
                cls = parts[-1] if parts else ""
        if pid:
            out.setdefault(pid, []).append((cls, title))
    return out


# ------------------------------------------------------------------ never frozen right now
def sound_pids():
    """{pid: reason} of programs playing sound (an uncorked output stream) or using a
    microphone / recording (any input stream): voice chat, music, recorders. Freezing them cuts
    the sound or the call, so they are left running."""
    out = {}
    for kind, why in (("sink-inputs", "playing sound"), ("source-outputs", "using the microphone")):
        try:
            r = subprocess.run(["pactl", "-f", "json", "list", kind], capture_output=True, text=True, timeout=5)
            items = json.loads(r.stdout or "[]") if r.returncode == 0 else []
        except (OSError, subprocess.TimeoutExpired, ValueError):
            continue
        for it in items if isinstance(items, list) else []:
            props = it.get("properties") or {}
            if kind == "sink-inputs" and it.get("corked"):
                continue
            pid = str(props.get("application.process.id", ""))
            if pid.isdigit():
                out.setdefault(int(pid), why)
    return out


def clipboard_pids():
    """{pid: reason} of the clipboard owners (a frozen owner makes every paste wait)."""
    try:
        import xowners
        return {pid: "holds the clipboard" for pid in xowners.owner_pids()}
    except Exception:                       # noqa: BLE001
        return {}


def busy_pids():
    out = clipboard_pids()
    out.update(sound_pids())
    return out


INTERPRETERS = ("python", "perl", "ruby", "node", "bash", "sh", "dash", "java", "lua")


def app_key(p):
    """The app's name: the program file, or for an interpreter (python3 x.py) its script
    (run.py / main.py / __main__.py: the script's folder)."""
    base = os.path.basename(p.exe) if p.exe else p.comm
    base = base or p.comm
    if base.rstrip("0123456789.").rstrip("-") in INTERPRETERS or base.startswith("python"):
        script = next((a for a in p.argv[1:] if not a.startswith("-")), "")
        if script and "/" in script or script.endswith((".py", ".pl", ".js", ".sh", ".rb", ".jar")):
            name = os.path.basename(script)
            if name in ("run.py", "main.py", "__main__.py", "app.py", "index.js"):
                name = os.path.basename(os.path.dirname(os.path.abspath(script))) or name
            return os.path.splitext(name)[0] or base
    return base


def _friendly_name(meta, cls, key):
    """Human-friendly deduplicated app name from .desktop metadata or WM_CLASS."""
    name = (meta.get("name") or "").strip()
    if name:
        # e.g. "Google Chrome (canary)" -> "Chrome Canary", "Google Chrome" -> "Google Chrome"
        if name.lower().startswith("google chrome (") and name.endswith(")"):
            tag = name[len("Google Chrome ("):-1].strip().title()
            return "Chrome " + tag if tag else "Google Chrome"
        return name
    if cls and cls != key:
        if "." in cls and cls.split(".")[-1]:
            return cls.split(".")[-1]
        return cls
    return key


def apps(procs=None, wins=None, busy=None):
    """The apps that may be frozen: [{key, name, icon_name, pids, windows, default, note, busy, background}];
    `busy` is why the app is left running right now ("playing sound" ...), "" when it may be frozen."""
    procs = procs if procs is not None else processes()
    wins = wins if wins is not None else window_pids()
    busy = busy if busy is not None else busy_pids()
    kids = children_map(procs)
    games = game_pids(procs)
    found = {}
    for wpid, wl in wins.items():
        if wpid not in procs:
            continue
        top = wpid
        while (procs[top].ppid in procs and procs[top].exe
               and procs[procs[top].ppid].exe == procs[top].exe
               and app_key(procs[procs[top].ppid]) == app_key(procs[top])):
            top = procs[top].ppid
        p = procs[top]
        if kept(p) or top in games:
            continue
        key = app_key(p)
        cls = next((c for c, _t in wl if c), "")
        if key == "chrome" and cls and cls.lower().startswith(("google-chrome", "crx_")):
            key = cls.lower()
        a = found.setdefault(key, {"key": key, "roots": set(), "windows": []})
        a["roots"].add(top)
        a["windows"].extend(wl)
    out = []
    taken = set()
    unit_to_idx = {}
    windowed_units = {}
    name_to_idx = {}
    for key, a in sorted(found.items()):
        pids = set()
        for r in a["roots"]:
            pids.update(x for x in tree(r, kids) if x not in games and not kept(procs[x]))
        taken |= pids
        cls = next((c for c, _t in a["windows"] if c), key)
        entry = _entry(key, cls, pids, len(a["windows"]), busy, procs,
                       next((t for _c, t in a["windows"] if t), ""), [cls, key])
        idx = len(out)
        out.append(entry)
        if entry.get("unit"):
            unit_to_idx[entry["unit"]] = idx
        for r in a["roots"]:
            ru = tiers.unit_of(r)
            if ru:
                windowed_units.setdefault(ru, set()).add(idx)
        name_to_idx[key.lower()] = idx
        name_to_idx[entry["name"].lower()] = idx
        if cls:
            name_to_idx.setdefault(cls.lower(), idx)
    # apps with no window left but still running in their own launch scope (app-<name>-N.scope)
    bg = {}
    for p in procs.values():
        if p.pid in taken or p.pid in games or kept(p):
            continue
        u = tiers.unit_of(p.pid)
        if u and u in unit_to_idx:
            e = out[unit_to_idx[u]]
            if p.pid not in e["pids"]:
                e["pids"] = sorted(set(e["pids"]) | {p.pid})
                e["busy"] = _busy_reason(e["pids"], busy)
            taken.add(p.pid)
            continue
        if u and u in windowed_units:
            matched = [out[i] for i in windowed_units[u] if app_key(p).lower() == out[i]["key"].lower()]
            if matched:
                e = matched[0]
                if p.pid not in e["pids"]:
                    e["pids"] = sorted(set(e["pids"]) | {p.pid})
                    e["busy"] = _busy_reason(e["pids"], busy)
                taken.add(p.pid)
            continue
        scope = scope_name(p.pid)
        if scope:
            bg.setdefault(scope, set()).add(p.pid)
    have = {a["key"] for a in out}
    for scope, pids in sorted(bg.items()):
        sc_l = scope.lower()
        meta = tiers.app_meta([scope])
        disp = _friendly_name(meta, scope, scope)
        match_idx = name_to_idx.get(sc_l)
        if match_idx is None and disp:
            match_idx = name_to_idx.get(disp.lower())
        if match_idx is None and sc_l.startswith("com.google.chrome"):
            for mk, mi in name_to_idx.items():
                if "chrome" in mk:
                    match_idx = mi
                    break
        if match_idx is not None:
            e = out[match_idx]
            same_app_pids = {pid for pid in pids if e.get("unit") or app_key(procs[pid]).lower() == e["key"].lower()}
            if same_app_pids:
                e["pids"] = sorted(set(e["pids"]) | same_app_pids)
                e["busy"] = _busy_reason(e["pids"], busy)
            pids = pids - same_app_pids
            if not pids:
                continue
        bg_key = scope if scope not in have else scope + " (background)"
        have.add(bg_key)
        entry = _entry(bg_key, scope, pids, 0, busy, procs, "running without a window", [scope])
        entry["background"] = True
        idx = len(out)
        out.append(entry)
        name_to_idx.setdefault(sc_l, idx)
        name_to_idx.setdefault(entry["name"].lower(), idx)
    return out


def _entry(key, cls, pids, windows, busy, procs, title, names):
    """One app of the list: what it is (category), its own unit, its default tier."""
    unit = tiers.own_unit(set(pids), [p for p in procs if p not in pids])
    unit_stem = unit.rsplit(".", 1)[0] if unit else ""
    flat_id = _flatpak_id(unit)
    all_names = list(names) + ([unit_stem] if unit_stem else []) + ([flat_id] if flat_id else [])
    cat = tiers.category(all_names)
    meta = tiers.app_meta(all_names)
    display = _friendly_name(meta, cls, key)
    return {"key": key, "name": display, "icon_name": meta.get("icon") or "",
            "desktop_id": meta.get("desktop_id") or "", "pids": sorted(pids), "windows": windows,
            "title": title, "unit": unit, "note": cat,
            "default_tier": tiers.LEAVE if cat else tiers.LOWER,
            "default": False, "busy": _busy_reason(pids, busy), "background": False}


def _flatpak_id(unit):
    """"com.obsproject.Studio" for app-flatpak-com.obsproject.Studio-1234.scope, else ""."""
    if not unit.startswith("app-flatpak-"):
        return ""
    parts = unit[len("app-flatpak-"):].rsplit(".", 1)[0].split("-")
    while parts and parts[-1].isdigit():
        parts.pop()
    return "-".join(parts)


def _busy_reason(pids, busy):
    return next((busy[p] for p in sorted(pids) if p in busy), "")


def voice_scope_prefixes():
    """Voice Commands starts apps in scopes named after itself (new name, then old ones)."""
    try:
        return [n + "-" for n in shell_apps.names("nfua-voice", "folder")]
    except Exception:                       # noqa: BLE001
        return ["nfua-voice-"]


def scope_name(pid):
    """'editor' for a process in .../app-editor-26248.scope, else ''."""
    cg = tiers.cgroup_of(pid)
    last = cg.strip().rsplit("/", 1)[-1]
    if not last.endswith(".scope"):
        return ""
    name = last[:-6]
    if name.startswith("app-"):
        name = name[4:]
    else:
        for v in voice_scope_prefixes():
            if name.startswith(v):
                name = name[len(v):]
                break
        else:
            return ""
    parts = name.split("-")
    while parts and parts[-1].isdigit():         # app-x-26248 / <voice>-x-26171-1794938442
        parts.pop()
    name = "-".join(parts)
    if name.startswith("com.google.Chrome") or name.startswith("steam") or name in ("", "flatpak"):
        return "" if name.startswith("steam") else name
    return name


def tier_map(app_list, settings):
    """{key: tier} the user wants (their choice, else the app's default)."""
    return {a["key"]: tiers.chosen_tier(a, settings) for a in app_list}


def chosen(app_list, settings, tier=tiers.FREEZE):
    """Keys of the apps that get `tier` now: an app playing sound, using the microphone or
    holding the clipboard is left alone whatever was chosen."""
    return [a["key"] for a in app_list
            if not a.get("busy") and tiers.chosen_tier(a, settings) == tier]


def cpu_jiffies(pids):
    t = 0
    for pid in pids:
        s = _read("/proc/%d/stat" % pid)
        if s:
            try:
                f = s[s.rindex(")") + 2:].split()
                t += int(f[11]) + int(f[12])
            except (ValueError, IndexError):
                pass
    return t


# ------------------------------------------------------------------ affinity
def tids(pid):
    try:
        return [int(t) for t in os.listdir("/proc/%d/task" % pid)]
    except OSError:
        return []


def _set(tid, cpus):
    try:
        os.sched_setaffinity(tid, cpus)
        return True
    except OSError:
        return False


def _get(tid):
    STATS["affinity"] += 1
    try:
        return set(os.sched_getaffinity(tid))
    except OSError:
        return None


_TIDS = {}            # pid -> threads the watcher already placed (only new ones are looked at)


def split_now(state, procs=None, only_new=False):
    """With the split: the game tree on GAME_CPUS and everything else of the user on REST_CPUS.
    "Lower priority" apps (and their children) on LOW_CPUS, also without the split. The old mask
    of each thread is remembered the first time it is moved. Returns threads moved."""
    procs = procs if procs is not None else processes()
    games = game_pids(procs)
    kids = children_map(procs)
    leave = set()
    for r in state.get("leave_pids", []):
        if r in procs:
            leave.update(tree(r, kids))
    low = set()
    for r in state.get("low_pids", []):
        if r in procs:
            low.update(tree(r, kids))
    low -= leave
    split = bool(state.get("split"))
    game_cpus = set(state.get("game_cpus") or GAME_CPUS)
    rest_cpus = set(state.get("rest_cpus") or REST_CPUS)
    low_cpus = set(state.get("low_cpus") or LOW_CPUS)
    own_sets = tuple(s for s in (rest_cpus, game_cpus, low_cpus) if s and s != ALL_CPUS)
    since = state.get("since")
    prot_names = _protected_names()
    saved = state.setdefault("masks", {})
    moved = 0
    for pid in procs:
        if pid in games:
            want = game_cpus if split else None
        elif pid in low:
            want = low_cpus
        else:
            want = rest_cpus if split else None
        if want is None or never_pinned(procs[pid], prot_names):
            continue
        done = _TIDS.setdefault(pid, set()) if only_new else None
        for tid in tids(pid):
            if done is not None:
                if tid in done:
                    continue
                done.add(tid)
            cur = _get(tid)
            if cur is None or cur == want:
                continue
            key = str(tid)
            if key not in saved:
                # P0-4: if a thread born after `since` already inherited one of our split masks
                # (e.g. a game launched from Steam while Game Mode is on), remember ALL_CPUS instead.
                if cur in own_sets and started_after(pid, tid, since):
                    saved[key] = sorted(ALL_CPUS)
                else:
                    saved[key] = sorted(cur)
            if _set(tid, want):
                moved += 1
    return moved


_BOOT = {}


def started_after(pid, tid, since):
    """True when thread `tid` was started after `since` (a thread Game Mode never saw: it
    inherited the split). A thread that already ran with such a mask is left as it was."""
    if not since:
        return False
    if "btime" not in _BOOT:
        for line in (_read("/proc/stat") or "").splitlines():
            if line.startswith("btime "):
                _BOOT["btime"] = int(line.split()[1])
        _BOOT.setdefault("btime", 0)
        _BOOT["hz"] = os.sysconf("SC_CLK_TCK") or 100
    st = _read("/proc/%d/task/%d/stat" % (pid, tid))
    if not st or not _BOOT["btime"]:
        return False
    try:
        ticks = int(st[st.rindex(")") + 2:].split()[19])
    except (ValueError, IndexError):
        return False
    return _BOOT["btime"] + ticks / float(_BOOT["hz"]) >= since - 1


def _protected_names():
    now = time.monotonic()
    if _PROT_CACHE["names"] is None or now - _PROT_CACHE["at"] > 30.0:
        try:
            _PROT_CACHE["names"] = protected.names()
        except Exception:                       # noqa: BLE001
            _PROT_CACHE["names"] = frozenset()
        _PROT_CACHE["at"] = now
    return _PROT_CACHE["names"]


def never_pinned(p, prot_names=None):
    """The shell's protected processes (X, the window manager, the session, the lock screen...)
    and the PipeWire audio stack keep their CPUs whatever Game Mode does."""
    if p.comm in AUDIO_EXEMPT or (p.exe and os.path.basename(p.exe) in AUDIO_EXEMPT):
        return True
    try:
        names = prot_names if prot_names is not None else _protected_names()
        if p.comm in names or any(len(n) > protected.COMM_LEN and n[:protected.COMM_LEN] == p.comm for n in names):
            return True
        if p.argv and len(p.argv) > 1 and os.path.basename(p.argv[0] or "").startswith("python"):
            script = p.argv[1]
            if script.startswith("-"):
                return False
            folder = os.path.basename(os.path.dirname(os.path.abspath(script)))
            if folder in names or os.path.splitext(os.path.basename(script))[0] in names:
                return True
        return False
    except Exception:                       # noqa: BLE001
        return False


def unsplit(state):
    sets = [s for s in (set(state.get(k) or d) for k, d in (("rest_cpus", REST_CPUS), ("game_cpus", GAME_CPUS),
                                                            ("low_cpus", LOW_CPUS))) if s and s != ALL_CPUS]
    since = state.get("since")
    saved = state.get("masks", {})
    missing_state = not since and not saved
    if missing_state:
        cpu = cpu_choice()
        for s in (set(cpu.rest), set(cpu.game), set(cpu.low)):
            if s and s != ALL_CPUS and s not in sets:
                sets.append(s)
    prot_names = _protected_names()
    back = 0
    procs = processes()
    for pid, proc in procs.items():
        prot = never_pinned(proc, prot_names)
        for tid in tids(pid):
            cur = _get(tid)
            if cur is None:
                continue
            old = saved.get(str(tid))
            if old is not None:
                target = set(old)
                if target in sets and started_after(pid, tid, since):
                    target = ALL_CPUS
                if cur != target and _set(tid, target):
                    back += 1
            elif cur in sets and not prot and (missing_state or started_after(pid, tid, since)):
                if _set(tid, ALL_CPUS):         # inherited the split, or state.json was lost/corrupt
                    back += 1
    state["masks"] = {}
    return back


# ------------------------------------------------------------------ freeze
def _proc_state_and_start(pid):
    """Read current (state_char, start_ticks_str) from /proc/<pid>/stat, or (None, None)."""
    st = _read("/proc/%d/stat" % pid)
    if not st:
        return None, None
    try:
        rest = st[st.rindex(")") + 2:].split()
        return rest[0], rest[19]
    except (ValueError, IndexError):
        return None, None


def _record_starts(pids, state):
    times = state.setdefault("frozen_times", {})
    for pid in pids:
        key = str(pid)
        if key not in times:
            _st, start = _proc_state_and_start(pid)
            if start:
                times[key] = start


def freeze(pids, state):
    frozen = set(state.get("frozen", []))
    _record_starts(pids, state)
    n = 0
    for _round in range(2):                     # a second pass catches children made meanwhile
        for pid in pids:
            if pid in frozen:
                continue
            try:
                _record_starts([pid], state)
                os.kill(pid, signal.SIGSTOP)
                frozen.add(pid)
                n += 1
            except OSError:
                pass
    state["frozen"] = sorted(frozen)
    return n


def freeze_units(units, state):
    """The cgroup freezer for apps alone in their own unit; [units that failed]."""
    done = set(state.get("frozen_units", []))
    failed = []
    for u in units:
        if u in done:
            continue
        if tiers.freeze_unit(u):
            done.add(u)
        else:
            failed.append(u)
    state["frozen_units"] = sorted(done)
    return failed


def lower_units(units, state):
    saved = state.setdefault("weights", {})
    for u in units:
        if u in saved:
            continue
        prev = tiers.weight_of(u)
        if prev is None:
            continue
        if tiers.set_weight(u, "idle"):
            saved[u] = "" if prev.startswith("[") else prev


def restore_units(state):
    n = 0
    for u in sorted(set(state.get("frozen_units", [])) | set(state.get("planned_units", []))):
        n += tiers.thaw_unit(u)
    for u, prev in (state.get("weights") or {}).items():
        tiers.set_weight(u, prev)
    state["frozen_units"], state["planned_units"], state["weights"] = [], [], {}
    return n


def thaw(state):
    n = 0
    times = state.get("frozen_times") or {}
    pids = sorted(set(state.get("frozen", [])) | set(state.get("planned_frozen", [])))
    for pid in pids:
        cur_state, cur_start = _proc_state_and_start(pid)
        if cur_state != "T":
            continue
        recorded = times.get(str(pid))
        if recorded and cur_start and cur_start != recorded:
            continue
        try:
            os.kill(pid, signal.SIGCONT)
            n += 1
        except OSError:
            pass
    state["frozen"] = []
    state["planned_frozen"] = []
    state["frozen_times"] = {}
    return n


def _normalize_freeze_keys(keys):
    out = set()
    for raw in keys:
        k = (raw or "").strip().lower()
        if not k:
            continue
        out.add(k)
        if k.endswith(" (background)"):
            base = k[:-len(" (background)")].strip()
            if base:
                out.add(base)
    return out


def _proc_matches_key(p, freeze_keys):
    ak = app_key(p).lower()
    if ak in freeze_keys:
        return True
    if ak == "chrome" and any(k == "chrome" or k.startswith(("google-chrome", "crx_")) for k in freeze_keys):
        return True
    sc = scope_name(p.pid).lower()
    if sc:
        if sc in freeze_keys:
            return True
        if sc.startswith("com.google.chrome") and any(
                k == "chrome" or k.startswith(("google-chrome", "crx_")) for k in freeze_keys):
            return True
    u = tiers.unit_of(p.pid)
    if u:
        fid = _flatpak_id(u).lower()
        if fid and fid in freeze_keys:
            return True
        ustem = u.rsplit(".", 1)[0].lower()
        if ustem in freeze_keys:
            return True
    return False


def _matches_ticked_app(p, procs, freeze_keys, games=()):
    """True when process `p` (or a non-kept, non-game ancestor in `procs`) belongs to a ticked `freeze` app."""
    cur = p
    seen = 0
    while cur is not None and seen < 512:
        if cur.pid in games or kept(cur):
            return False
        if _proc_matches_key(cur, freeze_keys):
            return True
        cur = procs.get(cur.ppid)
        seen += 1
    return False


def thaw_stopped_apps(procs=None, settings=None, skip_pids=(), skip_units=(), extra_keys=()):
    """AUD-84: scan for any frozen units or T-state stopped processes belonging to ticked (freeze) apps
    and thaw/SIGCONT them even if the runtime state file is missing or corrupt."""
    procs = procs if procs is not None else processes()
    settings = settings if settings is not None else read_settings()
    freeze_keys = _normalize_freeze_keys(
        [k for k, v in (settings.get("tiers") or {}).items() if v == tiers.FREEZE] + list(extra_keys)
    )
    if not freeze_keys:
        return 0
    games = game_pids(procs)
    kids = children_map(procs)
    target = set()
    units_to_thaw = set()
    try:
        for a in apps(procs, busy={}):
            if a["key"].lower() in freeze_keys or _normalize_freeze_keys([a["key"]]) & freeze_keys \
                    or tiers.chosen_tier(a, settings) == tiers.FREEZE:
                target.update(a["pids"])
                if a.get("unit"):
                    units_to_thaw.add(a["unit"])
    except Exception:                       # noqa: BLE001
        pass
    for p in procs.values():
        if p.pid in games or kept(p):
            continue
        if _matches_ticked_app(p, procs, freeze_keys, games):
            u = tiers.unit_of(p.pid)
            if u and u not in units_to_thaw:
                if all(_matches_ticked_app(q, procs, freeze_keys, games)
                       for q in procs.values() if tiers.unit_of(q.pid) == u):
                    units_to_thaw.add(u)
            if p.state == "T":
                for cp in tree(p.pid, kids):
                    if cp not in games and cp in procs and not kept(procs[cp]):
                        target.add(cp)
    n = 0
    skip_u = set(skip_units)
    for u in sorted(units_to_thaw - skip_u):
        n += tiers.thaw_unit(u)
    skip = set(skip_pids)
    for pid in sorted(target):
        if pid in skip:
            continue
        cur_state, _ = _proc_state_and_start(pid)
        if cur_state == "T":
            try:
                os.kill(pid, signal.SIGCONT)
                n += 1
            except OSError:
                pass
    return n


# ------------------------------------------------------------------ state
class Locked:
    def __enter__(self):
        self.f = open(os.path.join(runtime_dir(), "lock"), "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def read_state():
    try:
        with open(state_path()) as f:
            d = json.load(f)
        if isinstance(d, dict):
            return d
    except (OSError, ValueError):
        pass
    return {"on": False}


def _write_json(p, d):
    fence(p)
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)
    try:
        dfd = os.open(os.path.dirname(p), os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


def write_state(d):
    _write_json(state_path(), d)
    for old in old_state_paths():           # the rename: readers of the old path keep working
        try:
            os.makedirs(os.path.dirname(old), mode=0o700, exist_ok=True)
            _write_json(old, d)
        except OSError:
            pass


def old_states_on():
    """States that say "on" in the old runtime folder (Game Mode turned on by a copy of the
    app from before the rename): `off` undoes them as well."""
    out = []
    for old in old_state_paths():
        try:
            with open(old) as f:
                d = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and d.get("on"):
            out.append(d)
    return out


def journal(on, detail):
    try:
        with open(modes_path(), "a") as f:
            f.write("%.3f %s %s\n" % (time.time(), "on" if on else "off", json.dumps(detail)))
    except OSError:
        pass


def mode_at(t):
    """'game' / 'normal' at time t from the journal."""
    m = "normal"
    try:
        with open(modes_path()) as f:
            for line in f:
                parts = line.split(" ", 2)
                try:
                    when = float(parts[0])
                except (ValueError, IndexError):
                    continue
                if when > t:
                    break
                m = "game" if parts[1] == "on" else "normal"
    except OSError:
        pass
    return m


def mode_between(t0, t1):
    """'game', 'normal', or 'mixed' when Game Mode changed inside (t0, t1]."""
    m = "normal"
    seen = set()
    try:
        with open(modes_path()) as f:
            for line in f:
                parts = line.split(" ", 2)
                try:
                    when = float(parts[0])
                except (ValueError, IndexError):
                    continue
                val = "game" if parts[1] == "on" else "normal"
                if when <= t0:
                    m = val
                elif when <= t1:
                    seen.add(m)
                    seen.add(val)
                    m = val
                else:
                    break
    except OSError:
        pass
    return "mixed" if len(seen) > 1 else m


mode_at.between = mode_between


def watcher_alive(st=None):
    """True while the watcher of the current Game Mode runs (its pid is in the state)."""
    st = st if st is not None else read_state()
    pid = st.get("watcher")
    if not st.get("on") or not isinstance(pid, int):
        return False
    return alive(pid)


def new_watch_token():
    """A new token for the watcher about to start (stored in the state)."""
    tok = "%d-%d" % (os.getpid(), int(time.time() * 1000))
    with Locked():
        st = read_state()
        if st.get("on"):
            st["watch_token"] = tok
            st.pop("watcher", None)
            write_state(st)
    return tok


def off_if_token(token, reason):
    """Off, but only when Game Mode is on with this watcher's token (a newer Game Mode with
    its own watcher is left alone)."""
    if not may_act():
        return {"ok": False, "dry_run": True, "say": f"{automation.label()}: nothing changed"}
    paused = None
    with Locked():
        st = read_state()
        if st.get("on") and st.get("watch_token") == token:
            res, paused = _off_locked(reason)
        else:
            res = {"ok": True, "on": bool(st.get("on")), "say": "not this watcher's Game Mode"}
    if paused:
        _resume_jobs(paused)
    return res


def set_watcher(pid):
    with Locked():
        st = read_state()
        if st.get("on"):
            st["watcher"] = pid
            write_state(st)


def plan(settings=None):
    settings = settings if settings is not None else read_settings()
    procs = processes()
    al = apps(procs)
    keys = chosen(al, settings)
    games = sorted(game_pids(procs))
    cpu = cpu_choice(settings)
    return {"apps": al, "freeze": keys, "lower": chosen(al, settings, tiers.LOWER),
            "tiers": tier_map(al, settings), "split": cpu.split,
            "game_pids": games, "game_running": bool(games),
            "game_cpus": sorted(cpu.game), "rest_cpus": sorted(cpu.rest), "low_cpus": sorted(cpu.low),
            "topology": cpu.as_dict()}


def on(settings=None, freeze_keys=None):
    settings = settings if settings is not None else read_settings()
    if not may_act():
        p = plan(settings)
        return {"ok": False, "dry_run": True, "say": f"{automation.label()}: planned only, nothing changed",
                "plan": p}
    with Locked():
        st = read_state()
        procs = processes()
        al = apps(procs)
        keys = freeze_keys if freeze_keys is not None else chosen(al, settings)
        keys = [k for k in keys if not any(a["key"] == k and a.get("busy") for a in al)]
        by = {a["key"]: a for a in al}
        low_keys = [k for k in chosen(al, settings, tiers.LOWER) if k not in keys]
        leave_keys = [k for k in by if k not in keys and k not in low_keys]
        unit_keys = [k for k in keys if by[k].get("unit")]
        now = time.time()
        cpu = cpu_choice(settings)
        planned_units = [by[k]["unit"] for k in unit_keys]
        non_unit_pids = [p for k in keys if not by[k].get("unit") for p in by[k]["pids"]]
        all_freeze_pids = [p for k in keys for p in by[k]["pids"]]
        since = st["since"] if st.get("on") and st.get("since") else now
        st.update({"on": True, "since": since, "split": cpu.split, "cpu_kind": cpu.kind,
                   "game_cpus": sorted(cpu.game), "rest_cpus": sorted(cpu.rest), "low_cpus": sorted(cpu.low),
                   "apps": keys, "lowered": low_keys,
                   "game_seen": bool(st.get("game_seen")) or bool(game_pids(procs)), "game_last": now,
                   "reminded": now, "kept": {a["key"]: a["busy"] for a in al if a.get("busy")},
                   "low_pids": sorted({p for k in low_keys for p in by[k]["pids"]}),
                   "leave_pids": sorted({p for k in leave_keys for p in by[k]["pids"]})})
        st["planned_units"] = sorted(set(st.get("planned_units", [])) | set(planned_units))
        st["planned_frozen"] = sorted(set(st.get("frozen", [])) | set(st.get("planned_frozen", [])) | set(non_unit_pids))
        _record_starts(all_freeze_pids, st)
        write_state(st)
        lower_units([by[k]["unit"] for k in low_keys if by[k].get("unit")], st)
        moved = split_now(st, procs)
        write_state(st)
        failed = set(freeze_units(planned_units, st))
        sig_pids = [p for k in keys if not by[k].get("unit") or by[k]["unit"] in failed for p in by[k]["pids"]]
        st["planned_frozen"] = sorted(set(st.get("frozen", [])) | set(st.get("planned_frozen", [])) | set(sig_pids))
        _record_starts(sig_pids, st)
        write_state(st)
        n = freeze(sig_pids, st) + sum(len(by[k]["pids"]) for k in unit_keys if by[k]["unit"] not in failed)
        st.pop("planned_frozen", None)
        st.pop("planned_units", None)
        write_state(st)
    paused = _pause_jobs(settings)
    if paused:
        with Locked():
            st2 = read_state()
            if st2.get("on"):
                st2["paused_jobs"] = paused
                write_state(st2)
    journal(True, {"apps": keys, "lowered": low_keys, "split": st["split"], "frozen": n, "moved": moved,
                   "paused": paused})
    parts = ["%d app(s) frozen" % len(keys)]
    if low_keys:
        parts.append("%d lowered" % len(low_keys))
    if st["split"]:
        parts.append("game on its own CPUs")
    pf = preflight()
    out = {"ok": True, "on": True, "frozen": n, "apps": keys, "lowered": low_keys, "moved_threads": moved,
           "say": "Game Mode on: " + ", ".join(parts)}
    if pf is not None:
        out["preflight"] = pf
    return out


def _off_locked(reason="user"):
    st = read_state()
    for old in old_states_on():
        st["frozen"] = sorted(set(st.get("frozen", [])) | set(old.get("frozen", [])))
        st["planned_frozen"] = sorted(set(st.get("planned_frozen", [])) | set(old.get("planned_frozen", [])))
        st["masks"] = dict(old.get("masks", {}), **st.get("masks", {}))
        st["frozen_units"] = sorted(set(st.get("frozen_units", [])) | set(old.get("frozen_units", [])))
        st["planned_units"] = sorted(set(st.get("planned_units", [])) | set(old.get("planned_units", [])))
        st["weights"] = dict(old.get("weights", {}), **st.get("weights", {}))
        st["frozen_times"] = dict(old.get("frozen_times", {}), **st.get("frozen_times", {}))
        st["apps"] = sorted(set(st.get("apps", [])) | set(old.get("apps", [])))
        st["on"] = True
    tracked = set(st.get("frozen", [])) | set(st.get("planned_frozen", []))
    tracked_units = set(st.get("frozen_units", [])) | set(st.get("planned_units", []))
    extra_keys = list(st.get("apps", []))
    n = restore_units(st) + thaw(st)
    n += thaw_stopped_apps(skip_pids=tracked, skip_units=tracked_units, extra_keys=extra_keys)
    back = unsplit(st)
    was = st.get("on", False) or n > 0 or back > 0
    paused = st.get("paused_jobs") or {}
    st = {"on": False}
    write_state(st)
    if was:
        journal(False, {"reason": reason, "thawed": n, "restored": back, "resumed": paused})
    return {"ok": True, "on": False, "thawed": n, "restored_threads": back,
            "reason": "" if reason == "user" else reason,
            "say": "Game Mode off" + (" (%s)" % reason if reason != "user" else "")}, paused


def off(reason="user"):
    if not may_act():
        return {"ok": False, "dry_run": True, "say": f"{automation.label()}: nothing changed"}
    with Locked():
        res, paused = _off_locked(reason)
    if paused:
        _resume_jobs(paused)
    return res


def toggle():
    return off() if read_state().get("on") or old_states_on() else on()


_TICKS = {"n": 0, "games": None}
FULL_EVERY = 15        # ticks (30 s at 2 s): a full pass over every thread


def tick(full=None):
    """While on: give new game threads their half, keep new processes off it, and turn Game
    Mode off when the game that was running has quit. Returns the state.
    Cheap when nothing changes: known processes cost one read each, and only threads not
    placed before are looked at; every FULL_EVERY ticks, or when the set of games changes, all
    threads are checked again."""
    if not may_act():
        return read_state()
    st = read_state()
    if not st.get("on"):
        return st
    procs = processes(cached=True)
    now = time.time()
    games, has_window, cpu_active = active_game_pids(procs, now=now)
    _TICKS["n"] += 1
    if full is None:
        full = _TICKS["n"] % FULL_EVERY == 0 or games != _TICKS["games"]
    _TICKS["games"] = games
    settings = read_settings()
    if games:
        if (not st.get("game_seen")
                or (has_window and now - (st.get("game_window_last") or 0) > 60)
                or ((has_window or cpu_active) and now - (st.get("game_last") or 0) > 60)):
            with Locked():                   # at most once a minute while a game runs
                st = read_state()
                if not st.get("on"):
                    return st
                st["game_seen"] = True
                if has_window:
                    st["game_window_last"] = now
                if has_window or cpu_active or not st.get("game_last"):
                    st["game_last"] = now
                write_state(st)
        if not has_window:
            remind(st, settings, now=now, window_only=True)
    elif st.get("game_seen") and settings.get("stop_with_game", True):
        _feedback(off("the game quit"))
        return read_state()
    else:
        remind(st, settings, now=now)
    if st.get("split") or st.get("low_pids"):
        with Locked():
            st = read_state()
            if st.get("on"):
                if full:
                    _TIDS.clear()
                n = len(st.get("masks", {}))
                split_now(st, procs, only_new=True)
                if len(st.get("masks", {})) != n:      # only when something was moved
                    write_state(st)
    return st


# ------------------------------------------------------------------ games started through --run
def alive(pid):
    """True for a running process (a zombie that has ended but not been reaped counts as gone)."""
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    st = _read("/proc/%d/stat" % pid) or ""
    return not st or st[st.rfind(")") + 2:st.rfind(")") + 3] != "Z"


def bench_next(runs=None, settings=None):
    """The mode the guided comparison wants for the next run ("game" / "normal"), None when no
    guided comparison is running or it is done."""
    settings = settings if settings is not None else read_settings()
    b = settings.get("bench")
    if not isinstance(b, dict) or not b.get("game"):
        return None
    import mangolog
    runs = runs if runs is not None else mangolog.runs(logs_dir(), mode_at)
    return mangolog.next_mode(runs, b["game"], int(b.get("per_mode") or 5), float(b.get("since") or 0))


def run_begin(pid):
    """A `--run` wrapper starts a game: Game Mode on unless it is on already. Returns True when
    this wrapper turned it on (then the last wrapper to end turns it off)."""
    if not may_act():
        return False
    started = False
    if not read_state().get("on") and bench_next() != "normal":     # a guided Normal run stays off
        r = on()
        started = bool(r.get("on"))
        if started:
            _feedback(r)
    with Locked():
        st = read_state()
        if st.get("on"):
            st["runs"] = sorted({p for p in st.get("runs", []) if alive(p)} | {pid})
            if started:
                st["run_started"] = True
            write_state(st)
    return started


def run_end(pid):
    """The wrapper's game ended: the last wrapper ends the Game Mode a wrapper turned on."""
    if not may_act():
        return False
    with Locked():
        st = read_state()
        runs = [p for p in st.get("runs", []) if p != pid and alive(p)]
        last = not runs
        if st.get("on"):
            st["runs"] = runs
            write_state(st)
    if last and st.get("on") and st.get("run_started"):
        _feedback(off("the game quit"))
        return True
    return False


def _pause_jobs(settings):
    j = settings.get("jobs") or {}
    if not (j.get("timers") or j.get("search") or j.get("qbittorrent")):
        return {}
    try:
        import jobs
        return {k: v for k, v in jobs.pause_all(settings).items() if v}
    except Exception:                       # noqa: BLE001
        return {}


def _resume_jobs(paused):
    try:
        import jobs
        jobs.resume_all(paused)
    except Exception:                       # noqa: BLE001
        pass


def _feedback(r):
    try:
        import feedback
        feedback.show(r)
    except Exception:                       # noqa: BLE001
        pass


def remind(st, settings, now=None, window_only=False):
    """While on with no game (or no game window) for `remind_after_min` minutes: one notification,
    then again after the same time (Game Mode left on by mistake keeps apps frozen)."""
    every = float(settings.get("remind_after_min") or 0) * 60
    if every <= 0:
        return False
    now = now if now is not None else time.time()
    if window_only:
        last_game = st.get("game_window_last") or st.get("since") or now
    else:
        last_game = st.get("game_last") or st.get("since") or now
    if now - last_game < every or now - (st.get("reminded") or 0) < every:
        return False
    n = len(st.get("frozen", []))
    mins = int((now - last_game) // 60)
    body = ("No game has run for %d minutes, and %d process(es) are still frozen. "
            "Win+G or `%s --off` turns Game Mode off." % (mins, n, APP))
    notify("Game Mode is still on", body)
    with Locked():
        st2 = read_state()
        if st2.get("on"):
            st2["reminded"] = now
            write_state(st2)
    return True


def notify(title, body):
    """A desktop notification (the notification server of the session); never fails."""
    try:
        subprocess.run(["notify-send", "--app-name=Game Mode", "--icon=" + APP, title, body],
                       capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        pass


def status():
    st = read_state()
    cpu_mode = read_settings().get("cpu_mode", "auto")
    out = {"on": bool(st.get("on")), "since": st.get("since"), "apps": st.get("apps", []),
           "frozen": len(st.get("frozen", [])), "split": bool(st.get("split")),
           "cpu_mode": cpu_mode, "settings": {"cpu_mode": cpu_mode},
           "saved_masks": len(st.get("masks", {})), "may_act": may_act(),
           "kept": st.get("kept", {}), "watcher": watcher_alive(st),
           "lowered": st.get("lowered", []), "frozen_units": st.get("frozen_units", []),
           "game_running": bool(game_pids()), "logs": logs_dir()}
    return out


if __name__ == "__main__":
    print(json.dumps(plan(), indent=1, default=list))
    sys.exit(0)
