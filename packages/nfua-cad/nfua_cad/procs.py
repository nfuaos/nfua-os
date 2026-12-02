"""Processes: who owns a window, what may be ended, Proton / Wine game groups, /proc hints.

Standard library only (no Qt, no X): tested against a fake /proc tree.
"""
import os
import signal
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The folder holding the shell's app folders (this repo's parent, whatever the user / home is called).
APPS_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
from nfua_cad import lib  # noqa: E402,F401  (library path first)
from nfua_common import automation, protected as shared  # noqa: E402  the shell-wide list (0.1.28)
from nfua_cad import env as cadenv  # noqa: E402

# Task Manager's sessionParts() (nfua-taskmgr/src/apps.cpp): offered, with a warning.
SESSION_PARTS = {
    "xfsettingsd", "xfconfd", "xfce4-panel", "wrapper-2.0", "xfdesktop", "xfce4-notifyd", "xfce4-power-man",
    "xfce4-screensav", "light-locker", "xiccd", "xfce-polkit", "polkit-gnome-au", "dbus-broker-lau",
    "pipewire", "pipewire-pulse", "wireplumber", "pulseaudio", "gvfsd", "gvfsd-fuse", "gvfsd-trash",
    "gvfsd-metadata", "at-spi-bus-laun", "at-spi2-registr", "xdg-desktop-por", "xdg-document-po",
    "xdg-permission-", "gnome-keyring-d", "ssh-agent", "gpg-agent", "dconf-service", "tumblerd",
    "ibus-daemon", "xsettingsd", "upowerd", "udisksd", "colord",
}
STEAM_NAMES = {"steam", "steam.sh", "steamwebhelper", "steam-runtime-l", "srt-logger", "steamerrorrepor"}
GAME_ROOT_NAMES = {"reaper", "pressure-vessel", "pv-adverb", "pressure-vessel-", "gamescope", "gamescope-wl"}
GAME_WRAPPER_NAMES = GAME_ROOT_NAMES | {
    "proton", "wine", "wine64", "wine-preloader", "wine64-preloade", "wine64-preloader",
    "bwrap", "srt-bwrap", "steam-launch-wr", "steam-launch-wrapper", "bash", "sh", "python3", "python",
}
APPID_ENV_KEYS = ("STEAM_GAME", "SteamAppId", "SteamGameId", "STEAM_COMPAT_APP_ID")


def proc_root():
    return cadenv("PROC") or "/proc"


def protected_file():
    """The shell-wide list (nfua_common/data/protected.txt). Tests only (NFUA_CAD_TEST=1) may
    point at a stand-in file with NFUA_CAD_PROTECTED_FILE."""
    if cadenv("TEST") == "1" and cadenv("PROTECTED_FILE"):
        return cadenv("PROTECTED_FILE")
    return shared.FILE


def is_protected(pid):
    """The library's rule: pid 1, kernel threads, and every process the shared list names
    (comm, or a Python resident's project folder). Read from our /proc root so the fake-/proc
    tests use the same rule."""
    path = protected_file()
    if proc_root() == "/proc":
        return shared.is_protected(pid, path)
    if pid == 1 or is_kernel(pid):
        return True
    st = stat(pid)
    return bool(st) and shared.matches(st["comm"], cmdline(pid), path)


def _read(pid, name, binary=False):
    try:
        with open(os.path.join(proc_root(), str(pid), name), "rb" if binary else "r") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def stat(pid):
    """dict(comm, state, ppid, utime+stime ticks, starttime) or None."""
    s = _read(pid, "stat")
    if not s:
        return None
    l, r = s.find("("), s.rfind(")")
    if l < 0 or r < 0:
        return None
    rest = s[r + 2:].split()
    try:
        return {"comm": s[l + 1:r], "state": rest[0], "ppid": int(rest[1]),
                "cpu": int(rest[11]) + int(rest[12]), "start": int(rest[19]), "flags": int(rest[6])}
    except (IndexError, ValueError):
        return None


def cmdline(pid):
    b = _read(pid, "cmdline", binary=True)
    return [a.decode("utf-8", "replace") for a in b.split(b"\0") if a] if b else []


def environ(pid):
    b = _read(pid, "environ", binary=True)
    out = {}
    for item in (b or b"").split(b"\0"):
        k, eq, v = item.partition(b"=")
        if eq:
            out[k.decode("utf-8", "replace")] = v.decode("utf-8", "replace")
    return out


def pids():
    try:
        return [int(p) for p in os.listdir(proc_root()) if p.isdigit()]
    except OSError:
        return []


def names_of(pid, st=None, argv=None):
    """Every name the protected list may match: comm, argv[0]'s base name, and for a script
    (python3 <apps folder>/<folder>/…/x.py) the script's base name and its project folder."""
    st = st if st is not None else stat(pid)
    out = set()
    if st:
        out.add(st["comm"])
    argv = argv if argv is not None else cmdline(pid)
    if argv:
        out.add(os.path.basename(argv[0]))
        if os.path.basename(argv[0]).startswith("python") and len(argv) > 1:
            script = next((a for a in argv[1:] if not a.startswith("-")), "")
            if script:
                out.add(os.path.basename(script))
                parts = os.path.normpath(script).split(os.sep)
                rel = os.path.relpath(os.path.normpath(script), APPS_ROOT).split(os.sep) \
                    if os.path.isabs(script) else []
                if len(rel) >= 2 and rel[0] not in ("..", "."):
                    out.add(rel[0])
                elif len(parts) >= 2:
                    out.add(parts[-2])
    return out


def is_nfua_app(pid, st=None, argv=None):
    """True when `pid` belongs to any NFUA shell app (never misclassified as a killable game)."""
    return any(n.startswith("nfua-") for n in names_of(pid, st=st, argv=argv))


def is_steam_client(pid, st=None, argv=None):
    """True for the game launcher client itself and its runtime helpers (never a game)."""
    st = st if st is not None else stat(pid)
    if not st:
        return False
    if st["comm"] in STEAM_NAMES:
        return True
    argv = argv if argv is not None else cmdline(pid)
    if argv:
        b0 = os.path.basename(argv[0])
        if b0 in STEAM_NAMES:
            return True
        if b0 in ("sh", "bash") and len(argv) > 1:
            for a in argv[1:]:
                if not a.startswith("-"):
                    if os.path.basename(a) in STEAM_NAMES:
                        return True
                    break
    return False


def is_kernel(pid):
    st = stat(pid)
    return bool(st) and (st["ppid"] == 2 or pid == 2 or (st["flags"] & 0x00200000) != 0)


def protection(pid):
    """None = may be ended; else the reason it is never offered ("critical") or the warning to
    show first ("session")."""
    if pid in (0, 1) or pid == os.getpid() or is_kernel(pid) or is_protected(pid):
        return "critical"
    names = names_of(pid)
    if names & SESSION_PARTS:
        return "session"
    return None


def describe(pid):
    st = stat(pid) or {}
    argv = cmdline(pid)
    return {"pid": pid, "comm": st.get("comm", ""), "state": st.get("state", ""),
            "exe": os.path.basename(argv[0]) if argv else st.get("comm", ""), "argv": argv[:6]}


# ---------------------------------------------------------------- Proton / Wine / gamescope groups
def _valid_appid(val):
    if not val:
        return ""
    s = str(val).strip()
    return s if s.isdigit() and int(s) > 0 else ""


def _appid_from_argv(argv):
    for a in argv or ():
        if a.lower().startswith("appid="):
            v = _valid_appid(a.split("=", 1)[1])
            if v:
                return v
    return ""


def _is_game_reaper(st, argv):
    if not st:
        return False
    b0 = os.path.basename(argv[0]) if argv else ""
    if st["comm"] != "reaper" and b0 != "reaper":
        return False
    return bool(_appid_from_argv(argv)) or any("SteamLaunch" in a for a in (argv or ()))


def _is_gamescope(st, argv):
    if not st:
        return False
    b0 = os.path.basename(argv[0]) if argv else ""
    return st["comm"] in ("gamescope", "gamescope-wl") or b0 in ("gamescope", "gamescope-wl")


def appid_of(pid, st=None, argv=None, env=None):
    """Positive numeric AppId associated with `pid` (from reaper argv, STEAM_GAME / SteamAppId /
    SteamGameId / STEAM_COMPAT_APP_ID, or numeric STEAM_COMPAT_DATA_PATH basename), or ''."""
    argv = argv if argv is not None else cmdline(pid)
    v = _appid_from_argv(argv)
    if v:
        return v
    env = env if env is not None else environ(pid)
    for k in APPID_ENV_KEYS:
        v = _valid_appid(env.get(k))
        if v:
            return v
    cdp = env.get("STEAM_COMPAT_DATA_PATH") or ""
    if cdp:
        v = _valid_appid(os.path.basename(os.path.normpath(cdp)))
        if v:
            return v
    return ""


def children_map(all_pids=None, stats=None):
    kids = {}
    for p in (pids() if all_pids is None else all_pids):
        st = stats.get(p) if stats is not None else stat(p)
        if st:
            kids.setdefault(st["ppid"], []).append(p)
    return kids


def descendants(pid, kids=None):
    kids = kids if kids is not None else children_map()
    out, seen, todo = [], {pid}, [pid]
    while todo:
        p = todo.pop()
        for c in kids.get(p, []):
            if c not in seen:
                seen.add(c)
                out.append(c)
                todo.append(c)
    return out


def game_root(pid, stats=None, argvs=None):
    """The outermost process that starts the game (reaper AppId=... / SteamLaunch, gamescope,
    else pressure-vessel / pv-adverb), below the game launcher itself; None for anything else."""
    p, seen, best = pid, 0, None
    while p > 1 and seen < 64:
        st = stats.get(p) if stats is not None else stat(p)
        if not st:
            break
        argv = argvs.get(p) if argvs is not None else cmdline(p)
        if is_steam_client(p, st, argv):
            break
        if _is_game_reaper(st, argv) or _is_gamescope(st, argv):
            best = p
        elif st["comm"] in GAME_ROOT_NAMES and st["comm"] != "reaper":
            best = p
        p, seen = st["ppid"], seen + 1
    return best


def _group_display_matches(root, members, envs, display):
    """When `display` (e.g. ':0' or ':100') is known, skip games explicitly bound to a different
    X display (e.g. host ':0' games during a ':100' test). Gamescope's inner Xwayland child uses
    a nested display while its root has the host display, so check the root's DISPLAY first."""
    if not display:
        return True
    want = display.split(".")[0]
    if root and root in envs:
        rd = envs[root].get("DISPLAY", "")
        if rd:
            return rd.split(".")[0] == want
    seen_disp = [envs[p].get("DISPLAY", "") for p in members if p in envs and envs[p].get("DISPLAY")]
    if not seen_disp:
        return True
    return any(d.split(".")[0] == want for d in seen_disp)


def game_group(pid):
    """(root or None, [pids]) of the game `pid` belongs to; [] when it is no Steam / Proton /
    Wine / gamescope game. The group: the game root's descendants (never the launcher client
    itself; protected members stay in the list so confirm UI can show them as not ended, and
    send() never signals them) + every process of the same WINEPREFIX or positive AppId."""
    if not pid or is_steam_client(pid) or is_nfua_app(pid) or protection(pid) in ("critical", "session"):
        return None, []
    env = environ(pid)
    prefix = prefix_of(pid, env)
    root = game_root(pid)
    appid = appid_of(pid, env=env)
    if not appid and root:
        appid = appid_of(root)
    if not root and not prefix and not appid:
        return None, []
    group = set()
    all_pids = pids()
    kids = children_map(all_pids)
    if root:
        group.update(descendants(root, kids))
        group.add(root)
    group.add(pid)
    prefixes = {prefix} if prefix else set()
    appids = {appid} if appid else set()
    for p in list(group):
        e = environ(p)
        pp = prefix_of(p, e)
        if pp:
            prefixes.add(pp)
        aid = appid_of(p, env=e)
        if aid:
            appids.add(aid)
    if prefixes or appids:
        for p in all_pids:
            if p in group:
                continue
            st = stat(p)
            if not st or st["state"] in ("Z", "X"):
                continue
            argv = cmdline(p)
            if is_steam_client(p, st, argv) or is_nfua_app(p, st, argv) or protection(p) == "session":
                continue
            e = environ(p)
            pp = prefix_of(p, e)
            aid = appid_of(p, st=st, argv=argv, env=e)
            if (pp and pp in prefixes) or (aid and aid in appids):
                group.add(p)
                if root is None:
                    r2 = game_root(p)
                    if r2:
                        root = r2
                        group.add(r2)
                        group.update(descendants(r2, kids))
    out = []
    for p in sorted(group):
        st = stat(p)
        if not st or st["state"] in ("Z", "X"):
            continue
        argv = cmdline(p)
        if is_steam_client(p, st, argv) or is_nfua_app(p, st, argv) or protection(p) == "session":
            continue
        out.append(p)                      # protected members stay in the list: shown, never ended
    return root, out


# ---------------------------------------------------------------- Wine programs
# Wine's own background processes of a prefix (Proton's steam.exe stub included): ended with
# the game only when no other Wine program of that prefix is left.
WINE_HELPERS = {"wineserver", "services.exe", "winedevice.exe", "plugplay.exe", "explorer.exe", "rpcss.exe",
                "svchost.exe", "tabtip.exe", "conhost.exe", "start.exe", "steam.exe", "winedbg.exe",
                "wineboot.exe", "rundll32.exe", "mscorsvw.exe"}


def exe_name(pid, st=None, argv=None):
    """The .exe name of a Wine process ("GTAIV.exe" for `Z:\\...\\GTAIV.exe`), else ""."""
    argv = argv if argv is not None else cmdline(pid)
    a0 = argv[0] if argv else ""
    if "\\" in a0 or a0.lower().endswith(".exe"):
        return a0.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    st = st if st is not None else stat(pid)
    if st and st["comm"].lower().endswith(".exe"):
        return st["comm"]
    return ""


def prefix_of(pid, env=None):
    """The Wine prefix a process runs in (WINEPREFIX, else Proton's compat data path + /pfx), or ""."""
    e = env if env is not None else environ(pid)
    p = e.get("WINEPREFIX") or (os.path.join(e["STEAM_COMPAT_DATA_PATH"], "pfx")
                                if e.get("STEAM_COMPAT_DATA_PATH") else "")
    return os.path.normpath(p) if p else ""


def hidden_games(mapped_pids=(), display=None, protect=None):
    """Scan `/proc` for live game process groups (reaper AppId=..., STEAM_GAME / SteamAppId env,
    Wine/Proton game .exe trees, gamescope sessions) that have NO mapped/considered X11 window.

    Never misclassifies the game launcher client itself (`steam`, `steamwebhelper`, ...),
    protected/critical system processes, session parts, or `nfua-*` shell apps as games."""
    protect = protect or protection
    mapped = {p for p in (mapped_pids or ()) if p}
    own = os.getpid()
    all_pids = sorted(pids())
    stats, argvs, envs = {}, {}, {}
    for p in all_pids:
        if p <= 1 or p == own:
            continue
        st = stat(p)
        if not st or st["state"] in ("Z", "X"):
            continue
        if st["ppid"] == 2 or p == 2 or (st["flags"] & 0x00200000) != 0:
            continue
        stats[p] = st
        argvs[p] = cmdline(p)
        envs[p] = environ(p)

    live_pids = sorted(stats)
    kids = children_map(live_pids, stats=stats)
    prot_cache = {}

    def _prot(p):
        if p not in prot_cache:
            prot_cache[p] = protect(p)
        return prot_cache[p]

    def _excluded_seed(p):
        if _prot(p) in ("critical", "session"):
            return True
        if is_steam_client(p, stats[p], argvs[p]) or is_nfua_app(p, stats[p], argvs[p]):
            return True
        return False

    # 1. Identify game seeds
    seeds = []
    for p in live_pids:
        if _excluded_seed(p):
            continue
        st, argv, env = stats[p], argvs[p], envs[p]
        if _is_game_reaper(st, argv) or _is_gamescope(st, argv):
            seeds.append(p)
            continue
        if appid_of(p, st=st, argv=argv, env=env):
            seeds.append(p)
            continue
        if prefix_of(p, env):
            exe = exe_name(p, st=st, argv=argv)
            if exe and exe.lower() not in WINE_HELPERS:
                seeds.append(p)

    if not seeds:
        return []

    # Precompute prefix and appid maps for fast grouping
    by_prefix = {}
    by_appid = {}
    for p in live_pids:
        if is_steam_client(p, stats[p], argvs[p]) or is_nfua_app(p, stats[p], argvs[p]):
            continue
        pp = prefix_of(p, envs[p])
        if pp:
            by_prefix.setdefault(pp, []).append(p)
        aid = appid_of(p, st=stats[p], argv=argvs[p], env=envs[p])
        if aid:
            by_appid.setdefault(aid, []).append(p)

    # 2. Merge connected seeds into distinct game groups
    assigned = set()
    results = []
    for seed in seeds:
        if seed in assigned:
            continue
        group = set()
        roots = set()
        todo = [seed]
        seen_prefixes, seen_appids = set(), set()
        while todo:
            cur = todo.pop()
            if cur in group or cur not in stats:
                continue
            if is_steam_client(cur, stats[cur], argvs[cur]) or is_nfua_app(cur, stats[cur], argvs[cur]):
                continue
            group.add(cur)
            r = game_root(cur, stats=stats, argvs=argvs)
            if r and r in stats and not _excluded_seed(r):
                roots.add(r)
                if r not in group:
                    todo.append(r)
                for c in descendants(r, kids):
                    if c not in group and c in stats:
                        todo.append(c)
            pp = prefix_of(cur, envs[cur])
            if pp and pp not in seen_prefixes:
                seen_prefixes.add(pp)
                for q in by_prefix.get(pp, ()):
                    if q not in group:
                        todo.append(q)
            aid = appid_of(cur, st=stats[cur], argv=argvs[cur], env=envs[cur])
            if aid and aid not in seen_appids:
                seen_appids.add(aid)
                for q in by_appid.get(aid, ()):
                    if q not in group:
                        todo.append(q)

        # Keep live non-Steam, non-nfua members; drop critical/session from killable targets
        members = sorted(q for q in group if q in stats and _prot(q) not in ("critical", "session"))
        assigned.update(group)
        if not members:
            continue
        # If any member already has a mapped/considered X11 window, this game is NOT hidden
        if mapped and (mapped & set(members)):
            continue
        # Pick outermost game root (reaper preferred over gamescope/pv-adverb)
        root = None
        if roots:
            valid_roots = [r for r in roots if r in members]
            if valid_roots:
                valid_roots.sort(key=lambda r: (
                    0 if _is_game_reaper(stats[r], argvs[r]) else 1 if _is_gamescope(stats[r], argvs[r]) else 2,
                    r,
                ))
                root = valid_roots[0]
        if not _group_display_matches(root, members, envs, display):
            continue

        # Choose the best lead PID for display
        def _lead_rank(q):
            st, argv = stats[q], argvs[q]
            exe = exe_name(q, st=st, argv=argv)
            if exe and exe.lower() not in WINE_HELPERS:
                return (0, q)
            comm = st["comm"]
            b0 = os.path.basename(argv[0]) if argv else comm
            if not exe and comm not in GAME_WRAPPER_NAMES and b0 not in GAME_WRAPPER_NAMES and comm != "wineserver":
                return (1, q)
            if _is_gamescope(st, argv):
                return (2, q)
            if _is_game_reaper(st, argv):
                return (3, q)
            return (4, q)

        lead = min(members, key=_lead_rank)
        tier = _lead_rank(lead)[0]
        # Find AppId (prefer root, then lead, then any member)
        appid = ""
        for q in ([root] if root else []) + [lead] + members:
            if q and q in stats:
                aid = appid_of(q, st=stats[q], argv=argvs[q], env=envs[q])
                if aid:
                    appid = aid
                    break
        exe = exe_name(lead, st=stats[lead], argv=argvs[lead])
        comm = stats[lead]["comm"]
        if exe:
            app = exe
        elif _is_gamescope(stats[lead], argvs[lead]):
            app = "gamescope"
        elif _is_game_reaper(stats[lead], argvs[lead]):
            app = "reaper"
        else:
            app = comm or ("process %d" % lead)
        if tier in (0, 1, 2):
            title = "%s (AppId %s)" % (app, appid) if appid else app
        else:
            title = "Game (AppId %s)" % appid if appid else app
        results.append({
            "pid": lead,
            "pid_start": stats[lead]["start"],
            "root": root,
            "root_start": stats[root]["start"] if root and root in stats else None,
            "members": members,
            "starts": {q: stats[q]["start"] for q in members},
            "appid": appid,
            "app": app,
            "title": title,
            "comm": comm,
            "state": stats[lead]["state"],
            "exe_name": exe,
            "hint": hint(lead),
            "protection": _prot(lead),
            "window_hidden": True,
        })
    results.sort(key=lambda g: (0 if g["appid"] else 1, g["pid"]))
    return results


def is_ancestor(anc, pid, limit=64):
    p, n = pid, 0
    while p > 1 and n < limit:
        st = stat(p)
        if not st:
            return False
        if st["ppid"] == anc:
            return True
        p, n = st["ppid"], n + 1
    return False


def resolve(xres_pid, claimed):
    """(program pid, X owner pid) for a window. XRes names the process holding the X connection;
    a wrapper (or a Wine loader) may create the window while _NET_WM_PID names the real program,
    a child of it: then the program is the child and the owner stays the X client."""
    if not xres_pid:
        return (claimed if claimed and alive(claimed) else 0), 0
    if claimed and claimed != xres_pid and alive(claimed) and is_ancestor(xres_pid, claimed):
        return claimed, xres_pid
    return xres_pid, xres_pid


def wine_helpers(pid, also_ending=()):
    """Wine's background processes of `pid`'s prefix that may end with it: [] when the prefix
    still has another Wine program (not one of `also_ending`), or `pid` runs in no prefix.
    Protected processes are never returned. wineserver comes last."""
    prefix = prefix_of(pid)
    if not prefix:
        return []
    ending = {pid, *also_ending}
    helpers = []
    for p in pids():
        if p in ending or not alive(p) or prefix_of(p) != prefix:
            continue
        exe = exe_name(p).lower()
        st = stat(p) or {}
        if exe in WINE_HELPERS or st.get("comm") == "wineserver":
            if protection(p) != "critical":
                helpers.append(p)
        elif exe:
            return []                      # another Wine program still uses the prefix
    return sorted(helpers, key=lambda p: ((stat(p) or {}).get("comm") == "wineserver", p))


# ---------------------------------------------------------------- hints
def hint(pid, before=None, seconds=0.0):
    """A short word about the process: "waiting for the disk" (D), "stopped" (T), "busy"
    (a thread near 100 % over the sample), or ""."""
    st = stat(pid)
    if not st:
        return "gone"
    states = {st["state"]}
    task = os.path.join(proc_root(), str(pid), "task")
    try:
        for t in os.listdir(task):
            s = _read(pid, "task/%s/stat" % t)
            if s:
                r = s.rfind(")")
                if r > 0:
                    states.add(s[r + 2:r + 3])
    except OSError:
        pass
    if "D" in states:
        return "waiting for the disk"
    if st["state"] in ("T", "t"):
        return "stopped"
    if before is not None and seconds > 0:
        ticks = os.sysconf("SC_CLK_TCK")
        if (st["cpu"] - before) / ticks / seconds >= 0.95:
            return "busy"
    return ""


def cpu_ticks(pid):
    st = stat(pid)
    return st["cpu"] if st else None


# ---------------------------------------------------------------- ending
def pid_start(pid):
    """Process start time (field 22 of /proc/<pid>/stat, ticks since boot) or None."""
    st = stat(pid)
    return st["start"] if st and st["state"] not in ("Z", "X") else None


def same_process(pid, expected_start):
    """True when `pid` is still alive and (if `expected_start` is set) has the same start time."""
    st = stat(pid)
    if not st or st["state"] in ("Z", "X"):
        return False
    return expected_start is None or st["start"] == expected_start


def snapshot_identities(pids_):
    """{pid: starttime} for every currently live pid in `pids_`."""
    out = {}
    for p in pids_ or ():
        s = pid_start(p)
        if s is not None:
            out[p] = s
    return out


def automation_blocked():
    """True when running in an AI automation session (nfua_common.automation): never signal
    processes from an agent session."""
    return automation.in_environ()


def send(pid, sig, expected_start=None):
    """Signal one process; never a protected one, never in an automation session, and when
    `expected_start` is given only if `/proc/<pid>/stat` still has the same start time.
    True when sent."""
    if pid <= 1 or pid == os.getpid() or protection(pid) == "critical" or automation_blocked():
        return False
    if expected_start is not None and not same_process(pid, expected_start):
        return False
    try:
        os.kill(pid, sig)
        return True
    except OSError:
        return False


def alive(pid):
    st = stat(pid)
    return bool(st) and st["state"] not in ("Z", "X")


def wait_gone(pids_, seconds, starts=None):
    def _up(p):
        if starts and p in starts and starts[p] is not None:
            return same_process(p, starts[p])
        return alive(p)
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if not any(_up(p) for p in pids_):
            return True
        time.sleep(0.05)
    return not any(_up(p) for p in pids_)


def terminate_group(members, starts=None, root=None, root_start=None, grace=0.5, wait=2.5, signal_fn=None):
    """Cleanly terminate a game process tree / reaper group.

    - Refuses all signaling in an automation session (nfua_common.automation).
    - Never signals pid <= 1, critical protected processes, the game launcher client itself, or
      nfua-* shell apps.
    - Verifies each PID's start time before every signal (so a recycled PID is never touched).
    - Re-scans live descendants of a still-verified `root` so newly spawned children end too.
    - Sends SIGTERM first, waits up to `grace` seconds for a clean exit, then sends SIGKILL to
      any verified targets still alive and waits up to `wait` seconds.
    Returns dict(refused, reason, signaled, killed, skipped, remaining, gone).
    """
    starts = dict(starts or {})
    if root and root_start is not None and root not in starts:
        starts[root] = root_start
    if automation_blocked():
        return {"refused": True, "reason": automation.label(), "signaled": [], "killed": [],
                "skipped": list(members), "remaining": list(members), "gone": False}

    def _eligible(p):
        if p <= 1 or p == os.getpid():
            return False
        if protection(p) in ("critical", "session"):
            return False
        st = stat(p)
        if not st or st["state"] in ("Z", "X"):
            return False
        argv = cmdline(p)
        if is_steam_client(p, st, argv) or is_nfua_app(p, st, argv):
            return False
        exp = starts.get(p)
        if exp is not None and st["start"] != exp:
            return False
        return True

    def _collect():
        cand = list(dict.fromkeys(members))
        if root and _eligible(root) and (root_start is None or same_process(root, root_start)):
            kids = children_map()
            for c in descendants(root, kids):
                if c not in starts:
                    s = pid_start(c)
                    if s is not None:
                        starts[c] = s
                if c not in cand:
                    cand.append(c)
        out = []
        for p in cand:
            if _eligible(p):
                if p not in starts:
                    starts[p] = pid_start(p)
                out.append(p)
        # End game/reaper processes first, wineserver last
        return sorted(out, key=lambda p: ((stat(p) or {}).get("comm") == "wineserver", p))

    def _sig(p, sig):
        if not _eligible(p):
            return False
        if signal_fn is not None:
            return bool(signal_fn(p, sig, starts.get(p)))
        return send(p, sig, expected_start=starts.get(p))

    targets = _collect()
    skipped = [p for p in members if p not in targets]
    signaled = []
    for p in targets:
        if _sig(p, SIGTERM):
            signaled.append(p)
    if targets and grace > 0:
        wait_gone(targets, grace, starts=starts)

    survivors = [p for p in _collect() if same_process(p, starts.get(p))]
    killed = []
    for p in survivors:
        if _sig(p, SIGKILL):
            killed.append(p)
    if survivors and wait > 0:
        wait_gone(survivors, wait, starts=starts)

    remaining = [p for p in dict.fromkeys(targets + survivors) if same_process(p, starts.get(p))]
    return {"refused": False, "reason": "", "signaled": signaled, "killed": killed,
            "skipped": skipped, "remaining": remaining, "gone": not remaining}


SIGTERM, SIGKILL, SIGCONT = signal.SIGTERM, signal.SIGKILL, signal.SIGCONT
