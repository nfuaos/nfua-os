"""Taskbar Wall (R25): keep vanished windows whose process is still alive reachable on the taskbar.

Games (Steam / Proton / Wine / gamescope / nfua-games launches) and occasional GUI apps withdraw
or unmap their X11 window (WM_STATE: Withdrawn, vanishing from _NET_CLIENT_LIST) while their
process stays alive. Without a taskbar button the user cannot bring them back or close them.

When a tracked taskbar window disappears from _NET_CLIENT_LIST:
  1. Wait a short grace period (default 2500 ms; configurable via tasks.wall_grace_ms or
     NFUA_TASKBAR_WALL_GRACE_MS) so normal fast exits, splash transitions, and minimize-to-tray
     never flicker.
  2. If the tracked PID (or Steam reaper process group) is still alive with no live window:
     - Keep pinned for ALL games (STEAM_GAME, steam_app_*, reaper AppId=..., Wine/Proton/.exe,
       gamescope, nfua-games launches).
     - Otherwise skip ONLY apps currently owning a live tray icon (SNI or XEmbed) and known
       resident NFUA shell daemons / --background helpers.
     - Keep pinned for all other non-tray GUI apps.
  3. While pinned, poll liveness ONLY while active entries exist (zero idle wakeups when empty)
     and remove the placeholder automatically once the process exits, or seamlessly promote it
     back to the normal live button if the app re-maps a window (zero duplicates).
  4. Right-click actions: Bring to front (sibling window activation or XMapWindow +
     _NET_ACTIVE_WINDOW) and Force close (SIGTERM -> escalating SIGKILL after verifying PID
     start-time, UID, non-protected identity, and the nfua_common.automation gate).
"""
import os
import re
import signal
import time

from gi.repository import GLib

TOOLTIP = "Window hidden — process still running"
DEFAULT_GRACE_MS = 2500
DEFAULT_POLL_MS = 1000
DEFAULT_KILL_ESCALATE_MS = 1500

RESIDENT_FLAGS = frozenset({
    "--background", "--daemon", "--hidden", "--resident", "--watch",
    "--agent", "--steam-watch", "--in-unit", "--portal", "--service",
})

# NFUA shell UI components that intentionally hide their windows instead of exiting.
RESIDENT_NFUA_APPS = frozenset({
    "nfua-explorer", "nfua-photoviewer", "nfua-taskmgr", "nfua-settings",
    "nfua-games", "nfua-actioncenter", "nfua-startmenu", "nfua-search",
    "nfua-clipboard", "nfua-alttab", "nfua_alttab", "nfua-cad", "nfua-osd",
    "nfua-power", "nfua-lockscreen", "nfua-presets", "nfua-phonelink",
    "nfua-polkit-agent", "nfua-network", "nfua-devices", "nfua-desktop",
    "nfua-taskbar", "nfua-overlay", "nfua-overlay-x", "nfua-filedialog",
    "nfua-eventviewer", "nfua-dictate", "nfua-voice", "nfua-tray",
})

# Session-critical processes that Force close must NEVER signal.
PROTECTED_COMMS = frozenset({
    "systemd", "init", "xfce4-session", "xfwm4", "xfdesktop", "xfsettingsd",
    "xfconfd", "xorg", "xwayland", "xvfb", "lightdm", "dbus-daemon",
    "dbus-broker", "pipewire", "pipewire-pulse", "wireplumber", "pulseaudio",
    "gnome-keyring-daemon", "polkitd", "login", "sshd",
    "nfua-taskbar", "nfua-desktop", "nfua-lockscreen", "nfua-power",
    "nfua-cad", "nfua-polkit-agent",
})
# Kernel /proc/<pid>/comm is truncated to 15 bytes (TASK_COMM_LEN - 1).
_PROTECTED_COMM_KEYS = frozenset(c[:15] for c in PROTECTED_COMMS) | PROTECTED_COMMS

_SESSION_STOP_COMMS = frozenset({
    "systemd", "init", "xfce4-session", "lightdm", "login", "sshd",
    "dbus-daemon", "dbus-broker",
})

_GENERIC_TOKENS = frozenset({
    "", "python", "python3", "sh", "bash", "dash", "zsh", "fish", "env",
    "node", "nodejs", "electron", "java", "javaw", "perl", "ruby",
    "run", "main", "app", "gui", "bin", "usr", "lib", "local", "opt",
    "com", "org", "net", "io", "desktop", "application", "default",
})

_WINE_PROTON_BINS = frozenset({
    "wine", "wine64", "wine-preloader", "wine64-preloader", "wineserver",
    "proton", "pressure-vessel-wrap", "pressure-vessel-adverb",
})

_STEAM_APP_CLASS_RE = re.compile(r"^steam_app_(\d+)$", re.IGNORECASE)
_REAPER_APPID_RE = re.compile(r"(?:^|\b)AppId=(\d+)\b")
_NFUA_SEG_RE = re.compile(r"^nfua[-_][a-z0-9][a-z0-9._-]*$")


def log(text):
    print("taskbar-wall: %s" % text, flush=True)


# ------------------------------------------------------------------ /proc helpers (injectable proc_root)
def read_stat(pid, proc_root="/proc"):
    """Parse /proc/<pid>/stat safely (handles spaces/parens in comm). Returns dict or None."""
    if not isinstance(pid, int) or pid <= 0:
        return None
    try:
        with open(os.path.join(proc_root, str(pid), "stat"), "rb") as f:
            raw = f.read()
        lp = raw.index(b"(")
        rp = raw.rindex(b")")
        if rp < lp:
            return None
        comm = raw[lp + 1:rp].decode("utf-8", "replace")
        fields = raw[rp + 1:].split()
        if len(fields) <= 19:
            return None
        return {
            "pid": pid,
            "comm": comm,
            "state": fields[0].decode("ascii", "replace"),
            "ppid": int(fields[1]),
            "pgrp": int(fields[2]),
            "sid": int(fields[3]),
            "starttime": int(fields[19]),
        }
    except (OSError, ValueError, IndexError):
        return None


def read_cmdline(pid, proc_root="/proc"):
    """Return argv list from /proc/<pid>/cmdline, or []."""
    if not isinstance(pid, int) or pid <= 0:
        return []
    try:
        with open(os.path.join(proc_root, str(pid), "cmdline"), "rb") as f:
            raw = f.read()
        return [a.decode("utf-8", "replace") for a in raw.split(b"\0") if a]
    except OSError:
        return []


def read_exe(pid, proc_root="/proc"):
    """Return resolved executable path from /proc/<pid>/exe, or ''."""
    if not isinstance(pid, int) or pid <= 0:
        return ""
    try:
        return os.readlink(os.path.join(proc_root, str(pid), "exe"))
    except OSError:
        return ""


def read_environ(pid, proc_root="/proc"):
    """Return dict of environment variables from /proc/<pid>/environ, or {}."""
    if not isinstance(pid, int) or pid <= 0:
        return {}
    out = {}
    try:
        with open(os.path.join(proc_root, str(pid), "environ"), "rb") as f:
            raw = f.read()
        for item in raw.split(b"\0"):
            if b"=" not in item:
                continue
            k, v = item.split(b"=", 1)
            out[k.decode("utf-8", "replace")] = v.decode("utf-8", "replace")
    except OSError:
        return {}
    return out


def read_uid(pid, proc_root="/proc"):
    """Return owning UID of /proc/<pid>, or None."""
    if not isinstance(pid, int) or pid <= 0:
        return None
    try:
        return os.stat(os.path.join(proc_root, str(pid))).st_uid
    except OSError:
        return None


def is_pid_alive(pid, starttime=None, proc_root="/proc"):
    """True when PID exists, is not a zombie/dead process, and matches starttime (if given)."""
    if not isinstance(pid, int) or pid <= 1:
        return False
    st = read_stat(pid, proc_root)
    if st is None:
        return False
    if st["state"] in ("Z", "X", "x"):
        return False
    if starttime is not None and st["starttime"] != starttime:
        return False
    return True


def ancestors(pid, max_depth=16, proc_root="/proc"):
    """Walk from PID upward through ppid. Returns list of (pid, stat, cmdline, exe, environ)."""
    chain = []
    seen = set()
    cur = pid
    for _ in range(max_depth):
        if not isinstance(cur, int) or cur <= 1 or cur in seen:
            break
        seen.add(cur)
        st = read_stat(cur, proc_root)
        if st is None:
            break
        chain.append((
            cur,
            st,
            read_cmdline(cur, proc_root),
            read_exe(cur, proc_root),
            read_environ(cur, proc_root),
        ))
        if st["comm"].lower() in _SESSION_STOP_COMMS:
            break
        cur = st["ppid"]
    return chain


def taskbar_ancestors(my_pid=None, proc_root="/proc"):
    """Set of PIDs in our own ancestor chain (including my_pid) — never signal any of these."""
    cur = os.getpid() if my_pid is None else my_pid
    out = set()
    for _ in range(64):
        if not isinstance(cur, int) or cur <= 1 or cur in out:
            break
        out.add(cur)
        st = read_stat(cur, proc_root)
        if st is None:
            break
        cur = st["ppid"]
    return out


def descendants(root_pid, root_starttime=None, uid=None, proc_root="/proc"):
    """Return [(pid, starttime)] of live processes descended from (root_pid, root_starttime).

    Only called on Force close (never during idle or normal window tracking).
    """
    if not is_pid_alive(root_pid, root_starttime, proc_root):
        return []
    want_uid = os.getuid() if uid is None else uid
    children_map = {}
    stats = {}
    try:
        names = os.listdir(proc_root)
    except OSError:
        return []
    for name in names:
        if not name.isdigit():
            continue
        p = int(name)
        if p <= 1:
            continue
        if want_uid is not None:
            puid = read_uid(p, proc_root)
            if puid is not None and puid != want_uid:
                continue
        st = read_stat(p, proc_root)
        if st is None or st["state"] in ("Z", "X", "x"):
            continue
        stats[p] = st
        children_map.setdefault(st["ppid"], []).append(p)
    found = []
    stack = list(children_map.get(root_pid, ()))
    seen = {root_pid}
    while stack:
        p = stack.pop()
        if p in seen:
            continue
        seen.add(p)
        st = stats.get(p)
        if st is not None:
            found.append((p, st["starttime"]))
            stack.extend(children_map.get(p, ()))
    return found


# ------------------------------------------------------------------ classification
def _clean_basename(path_or_arg):
    if not path_or_arg:
        return ""
    s = str(path_or_arg).replace("\\", "/")
    return os.path.basename(s).lower()


def _has_exe_arg(argv):
    for a in argv or ():
        low = str(a).strip().strip('"').strip("'").lower()
        if low.endswith(".exe"):
            return True
    return False


_INTERPRETERS = frozenset({
    "python", "python3", "sh", "bash", "dash", "zsh", "fish", "env",
    "node", "nodejs", "perl", "ruby",
})


def _clean_nfua_seg(seg):
    s = (seg or "").strip().lower()
    if s.endswith(".py"):
        s = s[:-3]
    if s.endswith("-dev"):
        s = s[:-4]
    return s if _NFUA_SEG_RE.match(s) else ""


def _nfua_components_from_args(argv, comm="", exe="", wm_class=("", ""), desktop_hint=""):
    """Extract nfua-* / nfua_* component names belonging to THIS process itself.

    Checks comm, exe basename, wm_class, desktop_hint, argv[0], and (when argv[0] is an
    interpreter) the script's own filename and immediate parent folder — never arbitrary
    data-file arguments or test fixtures under a /tests/ subfolder.
    """
    found = set()
    for raw in (comm, _clean_basename(exe), wm_class[0] if wm_class else "",
                wm_class[1] if len(wm_class) > 1 else "", desktop_hint):
        if not raw:
            continue
        s = os.path.basename(str(raw)).lower()
        if s.endswith(".desktop"):
            s = s[:-8]
        hit = _clean_nfua_seg(s)
        if hit:
            found.add(hit)

    args = [str(a) for a in (argv or ()) if a]
    if args:
        bin0 = _clean_basename(args[0])
        hit = _clean_nfua_seg(bin0)
        if hit:
            found.add(hit)
        bin0_bare = bin0.rstrip("0123456789.")
        if bin0 in _INTERPRETERS or bin0_bare in _INTERPRETERS:
            # Find the script path (first non-flag arg after the interpreter, skipping env VAR=VAL)
            idx = 1
            if bin0 == "env":
                while idx < len(args) and (args[idx].startswith("-") or "=" in args[idx]):
                    idx += 1
                if idx < len(args) and _clean_basename(args[idx]).rstrip("0123456789.") in _INTERPRETERS:
                    idx += 1
            while idx < len(args) and args[idx].startswith("-"):
                idx += 1
            if idx < len(args):
                script = args[idx].replace("\\", "/")
                base = _clean_nfua_seg(os.path.basename(script))
                parent = _clean_nfua_seg(os.path.basename(os.path.dirname(script)))
                if base:
                    found.add(base)
                if parent:
                    found.add(parent)
    return found


def classify_game(pid, wm_class=("", ""), cmdline=None, environ=None, exe=None,
                  proc_root="/proc", session_environ=None):
    """Detect whether a window/process belongs to a game (Steam, Proton/Wine, gamescope, nfua-games).

    Returns dict: {is_game, reason, steam_app_id, reaper_pid, reaper_starttime}.
    """
    is_game = False
    reason = ""
    steam_app_id = None
    reaper_pid = None
    reaper_starttime = None
    sess_env = os.environ if session_environ is None else session_environ
    session_wineprefix = (sess_env.get("WINEPREFIX") or "").strip()

    # 1. WM_CLASS signals
    for raw in (wm_class or ()):
        s = (raw or "").strip()
        low = s.lower()
        if not low:
            continue
        m = _STEAM_APP_CLASS_RE.match(low)
        if m:
            is_game = True
            steam_app_id = steam_app_id or m.group(1)
            reason = reason or "wm_class:steam_app"
        elif low == "gamescope":
            is_game = True
            reason = reason or "wm_class:gamescope"
        elif low.endswith(".exe"):
            is_game = True
            reason = reason or "wm_class:exe"
        elif low in ("steam_proton", "wine"):
            is_game = True
            reason = reason or "wm_class:%s" % low

    # 2. Walk process + ancestors (up to 12 levels, stopping at session daemon)
    chain = ancestors(pid, max_depth=12, proc_root=proc_root) if pid and pid > 1 else []
    if not chain and (cmdline or environ or exe):
        chain = [(pid or 0, {"comm": _clean_basename(exe or (cmdline[0] if cmdline else "")), "starttime": 0},
                  list(cmdline or ()), exe or "", dict(environ or {}))]
    elif chain:
        # Merge any caller-supplied overrides for depth 0
        p0, st0, cmd0, exe0, env0 = chain[0]
        if cmdline is not None:
            cmd0 = list(cmdline)
        if exe is not None:
            exe0 = exe
        if environ is not None:
            env0 = dict(environ)
        chain[0] = (p0, st0, cmd0, exe0, env0)

    self_nfua = set()
    if chain:
        _p0, st0, cmd0, exe0, _e0 = chain[0]
        self_nfua = _nfua_components_from_args(cmd0, st0.get("comm", ""), exe0, wm_class)

    for depth, (ap, st, argv, aexe, aenv) in enumerate(chain):
        comm = (st.get("comm") or "").lower()
        bin0 = _clean_basename(argv[0]) if argv else ""
        exeb = _clean_basename(aexe)

        # Steam game environment variables (never set on Steam client itself)
        for key in ("STEAM_GAME", "SteamAppId", "SteamGameId", "STEAM_COMPAT_APP_ID"):
            val = (aenv.get(key) or "").strip()
            if val and val != "0":
                is_game = True
                if val.isdigit():
                    steam_app_id = steam_app_id or val
                reason = reason or ("env:%s" % key)

        for key in ("PROTON_VERB", "STEAM_COMPAT_DATA_PATH", "WINELOADER",
                    "NFUA_GAME", "NFUA_GAME_ID", "NFUA_GAMES_LAUNCH",
                    "GAMESCOPE_WAYLAND_DISPLAY"):
            if (aenv.get(key) or "").strip():
                is_game = True
                reason = reason or ("env:%s" % key)

        # Per-game WINEPREFIX (never treat a session-inherited WINEPREFIX as a standalone game trigger)
        wpfx = (aenv.get("WINEPREFIX") or "").strip()
        if wpfx and wpfx != session_wineprefix:
            is_game = True
            reason = reason or "env:WINEPREFIX"

        # Steam reaper wrapper: `reaper SteamLaunch AppId=12345 -- ...`
        if "reaper" in (comm, bin0, exeb):
            joined = " ".join(argv)
            m = _REAPER_APPID_RE.search(joined)
            if m or "SteamLaunch" in argv:
                is_game = True
                if reaper_pid is None:
                    reaper_pid = ap
                    reaper_starttime = st.get("starttime")
                if m:
                    steam_app_id = steam_app_id or m.group(1)
                reason = reason or "reaper"

        # gamescope
        if "gamescope" in (comm, bin0, exeb):
            is_game = True
            reason = reason or "gamescope"

        # Wine / Proton binaries or .exe argument
        if comm in _WINE_PROTON_BINS or bin0 in _WINE_PROTON_BINS or exeb in _WINE_PROTON_BINS:
            is_game = True
            reason = reason or "wine_proton"
        elif _has_exe_arg(argv):
            is_game = True
            reason = reason or "cmdline:exe"

        # Launched by nfua-games (strictly an ancestor, NOT nfua-games itself)
        if depth >= 1 and "nfua-games" not in self_nfua:
            anc_nfua = _nfua_components_from_args(argv, comm, aexe)
            if "nfua-games" in anc_nfua:
                is_game = True
                reason = reason or "nfua-games"

    return {
        "is_game": bool(is_game),
        "reason": reason,
        "steam_app_id": steam_app_id,
        "reaper_pid": reaper_pid,
        "reaper_starttime": reaper_starttime,
    }


def is_resident_shell_daemon(pid, wm_class=("", ""), desktop_hint="", cmdline=None, comm=None,
                             exe=None, proc_root="/proc"):
    """True when PID itself is a known resident NFUA shell daemon / --background helper."""
    if cmdline is None:
        cmdline = read_cmdline(pid, proc_root) if pid and pid > 1 else []
    if comm is None:
        st = read_stat(pid, proc_root) if pid and pid > 1 else None
        comm = st["comm"] if st else ""
    if exe is None:
        exe = read_exe(pid, proc_root) if pid and pid > 1 else ""

    comps = _nfua_components_from_args(cmdline, comm, exe, wm_class, desktop_hint)
    if comps & RESIDENT_NFUA_APPS:
        return True
    if comps and any(a in RESIDENT_FLAGS for a in cmdline):
        return True
    return False


def _norm_tokens(values):
    """Normalized non-generic identifier tokens for tray/window matching."""
    out = set()
    for raw in values:
        if not raw:
            continue
        s = str(raw).strip().lower()
        if s.endswith(".desktop"):
            s = s[:-8]
        # Strip trailing "#2" from xembed disambiguated IDs
        s = s.split("#", 1)[0].strip()
        if not s:
            continue
        parts = [s]
        if "." in s:
            segs = [p for p in s.split(".") if p]
            parts.extend(segs)
            if len(segs) >= 2:
                parts.append(segs[-2] + segs[-1])
        for p in parts:
            compact = re.sub(r"[^a-z0-9]+", "", p)
            if compact and compact not in _GENERIC_TOKENS and len(compact) >= 3:
                out.add(compact)
                # Strip trailing digits (e.g., "discord1" -> "discord")
                stripped = compact.rstrip("0123456789")
                if stripped and stripped not in _GENERIC_TOKENS and len(stripped) >= 3:
                    out.add(stripped)
    return out


def _short_ancestor_pids(pid, max_depth=4, proc_root="/proc"):
    """Up to max_depth non-session ancestor PIDs (excluding pid itself)."""
    out = set()
    cur = pid
    for _ in range(max_depth):
        st = read_stat(cur, proc_root)
        if st is None:
            break
        ppid = st["ppid"]
        if ppid <= 1 or ppid in out:
            break
        pst = read_stat(ppid, proc_root)
        if pst is None or pst["comm"].lower() in _SESSION_STOP_COMMS | {"bash", "sh", "zsh", "fish", "dash"}:
            break
        out.add(ppid)
        cur = ppid
    return out


def owns_live_tray_icon(pid, wm_class=("", ""), app_id="", comm="", exe="",
                        tray_owners=(), proc_root="/proc"):
    """True when the vanished window's process currently owns a live SNI or XEmbed tray icon."""
    if not tray_owners:
        return False
    win_anc = _short_ancestor_pids(pid, proc_root=proc_root) if pid and pid > 1 else set()
    win_st = read_stat(pid, proc_root) if pid and pid > 1 else None
    win_ppid = win_st["ppid"] if win_st else None
    win_exe = exe or (read_exe(pid, proc_root) if pid and pid > 1 else "")
    win_comm = comm or (win_st["comm"] if win_st else "")
    win_tokens = _norm_tokens([
        wm_class[0] if wm_class else "",
        wm_class[1] if len(wm_class) > 1 else "",
        app_id,
        win_comm,
        _clean_basename(win_exe),
    ])

    for owner in tray_owners:
        opid = owner.get("pid")
        # 1. Exact PID match
        if pid and opid and opid == pid:
            return True
        # 2. Same process tree (multi-process apps: Electron, Discord, Steam, Telegram)
        if pid and opid and opid > 1:
            if opid in win_anc:
                return True
            oanc = _short_ancestor_pids(opid, proc_root=proc_root)
            if pid in oanc:
                return True
            ost = read_stat(opid, proc_root)
            oexe = read_exe(opid, proc_root)
            if (win_ppid and ost and ost["ppid"] == win_ppid
                    and win_ppid in win_anc
                    and win_exe and oexe and win_exe == oexe
                    and _clean_basename(win_exe) not in _GENERIC_TOKENS):
                return True
        else:
            ost = None
            oexe = ""

        # 3. Normalized ID / WM_CLASS / app ID / comm match
        o_vals = [
            owner.get("id") or "",
            owner.get("title") or "",
            owner.get("icon_name") or "",
        ]
        owc = owner.get("wm_class") or ()
        if isinstance(owc, (list, tuple)):
            o_vals.extend(owc)
        elif isinstance(owc, str):
            o_vals.append(owc)
        if ost is not None:
            o_vals.append(ost.get("comm") or "")
        if oexe:
            o_vals.append(_clean_basename(oexe))
        owner_tokens = _norm_tokens(o_vals)
        if win_tokens and owner_tokens and (win_tokens & owner_tokens):
            return True

    return False


def should_pin_entry(entry, tray_owners=(), proc_root="/proc"):
    """Decide whether a vanished window entry should be pinned on the Taskbar Wall.

    Returns (keep: bool, reason: str).
    """
    if not entry.is_alive(proc_root):
        return False, "exited"
    # Resident NFUA shell daemons / --background helpers are NEVER games or stuck ghosts
    if is_resident_shell_daemon(
        entry.pid, wm_class=entry.wm_class, desktop_hint=entry.desktop_hint,
        cmdline=entry.cmdline, comm=entry.comm, exe=entry.exe, proc_root=proc_root,
    ):
        return False, "resident-shell"
    # Games ALWAYS stay pinned until their process / reaper exits
    if entry.is_game:
        return True, "game:%s" % (entry.game_reason or "detected")
    # Skip apps currently owning a live tray icon (SNI or XEmbed)
    if owns_live_tray_icon(
        entry.pid, wm_class=entry.wm_class, app_id=entry.app_id,
        comm=entry.comm, exe=entry.exe, tray_owners=tray_owners, proc_root=proc_root,
    ):
        return False, "tray-owner"
    return True, "non-tray-gui"


# ------------------------------------------------------------------ safe termination & automation gate
def _automation_session():
    """True inside an AI coding agent session or test harness (same gate as drives.py)."""
    try:
        __import__("wire")
        from nfua_common import automation, legacy
        if automation.in_environ():
            return True
        if legacy.getenv("NFUA_HIDDEN_DISPLAY"):
            return True
    except Exception:
        return True
    return bool(os.environ.get("NFUA_TASKBAR_POWER_DRYRUN"))


def _is_safe_test_target(pid, proc_root="/proc"):
    """True ONLY for a disposable test child running on our private hidden display."""
    hidden = os.environ.get("NFUA_HIDDEN_DISPLAY")
    disp = os.environ.get("DISPLAY")
    if not hidden or disp != hidden or hidden in (":0", ":0.0"):
        return False
    env = read_environ(pid, proc_root)
    return env.get("NFUA_TASKBAR_WALL_TEST_TARGET") == "1" and env.get("DISPLAY") == hidden


def is_protected_pid(pid, my_pid=None, my_uid=None, proc_root="/proc"):
    """True if PID must NEVER be signaled (init, self, taskbar ancestors, other/unreadable UID, session-critical)."""
    if not isinstance(pid, int) or pid <= 1:
        return True
    me = os.getpid() if my_pid is None else my_pid
    if pid == me or pid in taskbar_ancestors(me, proc_root):
        return True
    uid = read_uid(pid, proc_root)
    want_uid = os.getuid() if my_uid is None else my_uid
    if uid is None or uid != want_uid:
        return True
    st = read_stat(pid, proc_root)
    if st is None:
        return True
    comm = st["comm"].lower()
    if comm in _PROTECTED_COMM_KEYS:
        return True
    exe = read_exe(pid, proc_root)
    if _clean_basename(exe) in PROTECTED_COMMS:
        return True
    cmdline = read_cmdline(pid, proc_root)
    if cmdline and _clean_basename(cmdline[0]) in PROTECTED_COMMS:
        return True
    if _nfua_components_from_args(cmdline, st["comm"], exe) & PROTECTED_COMMS:
        return True
    return False


def collect_kill_targets(entry, proc_root="/proc", my_pid=None, my_uid=None):
    """Build verified [(pid, starttime)] targets for Force close.

    Strictly verifies non-None starttime, UID, non-protected status, and excludes self/ancestors.
    """
    candidates = []
    want_uid = os.getuid() if my_uid is None else my_uid
    if (entry.reaper_pid and entry.reaper_starttime is not None
            and is_pid_alive(entry.reaper_pid, entry.reaper_starttime, proc_root)):
        candidates.extend(descendants(entry.reaper_pid, entry.reaper_starttime, uid=want_uid, proc_root=proc_root))
        candidates.append((entry.reaper_pid, entry.reaper_starttime))
    if (entry.pid and entry.starttime is not None
            and is_pid_alive(entry.pid, entry.starttime, proc_root)):
        candidates.extend(descendants(entry.pid, entry.starttime, uid=want_uid, proc_root=proc_root))
        candidates.append((entry.pid, entry.starttime))

    seen = set()
    targets = []
    for p, st_val in candidates:
        if p in seen or st_val is None:
            continue
        seen.add(p)
        if is_protected_pid(p, my_pid=my_pid, my_uid=want_uid, proc_root=proc_root):
            continue
        if is_pid_alive(p, st_val, proc_root):
            targets.append((p, st_val))
    return targets


# ------------------------------------------------------------------ WallEntry & TaskbarWall
class WallEntry:
    """State for one vanished window whose process is still alive."""

    def __init__(self, *, xid, pid, starttime, comm="", exe="", cmdline=(),
                 wm_class=("", ""), title="", name="", group_key="", group_base="",
                 app=None, app_id="", desktop_hint="", icon_pixbuf=None,
                 is_game=False, game_reason="", steam_app_id=None,
                 reaper_pid=None, reaper_starttime=None, order_hint=None):
        self.xid = int(xid or 0)
        self.pid = int(pid or 0)
        self.starttime = starttime
        self.comm = comm or ""
        self.exe = exe or ""
        self.cmdline = list(cmdline or ())
        self.wm_class = tuple(wm_class or ("", ""))
        self.title = title or ""
        self.name = name or title or (self.wm_class[1] if len(self.wm_class) > 1 and self.wm_class[1] else "") or comm or group_key
        self.group_key = group_key
        self.group_base = group_base or group_key
        self.app = app
        self.app_id = app_id or ""
        self.desktop_hint = desktop_hint or ""
        self.icon_pixbuf = icon_pixbuf
        self.is_game = bool(is_game)
        self.game_reason = game_reason or ""
        self.steam_app_id = steam_app_id
        self.reaper_pid = reaper_pid
        self.reaper_starttime = reaper_starttime
        self.order_hint = order_hint
        self.since = time.monotonic()
        self.tooltip = TOOLTIP

    def is_alive(self, proc_root="/proc"):
        if self.pid and is_pid_alive(self.pid, self.starttime, proc_root):
            return True
        if self.reaper_pid and is_pid_alive(self.reaper_pid, self.reaper_starttime, proc_root):
            return True
        return False

    def matches_window(self, key=None, pid=0, xid=0, game_info=None):
        if xid and self.xid and xid == self.xid:
            return True
        if pid and self.pid and pid == self.pid:
            return True
        gi = game_info or {}
        if self.reaper_pid and gi.get("reaper_pid") == self.reaper_pid:
            return True
        if self.steam_app_id and gi.get("steam_app_id") == self.steam_app_id:
            return True
        if key and key == self.group_key:
            return True
        return False

    def to_dict(self):
        return {
            "key": self.group_key,
            "base": self.group_base,
            "name": self.name,
            "title": self.title,
            "xid": self.xid,
            "pid": self.pid,
            "starttime": self.starttime,
            "comm": self.comm,
            "wm_class": list(self.wm_class),
            "is_game": self.is_game,
            "game_reason": self.game_reason,
            "steam_app_id": self.steam_app_id,
            "reaper_pid": self.reaper_pid,
            "tooltip": self.tooltip,
        }


class TaskbarWall:
    """Manages grace-period tracking, active Taskbar Wall entries, liveness polling, and actions."""

    def __init__(self, strip):
        self.strip = strip
        self.snapshots = {}       # xid -> snapshot dict
        self.pending = {}         # token -> (timer_id, WallEntry)
        self.active = {}          # entry_key -> WallEntry
        self._poll_timer = 0
        self._kill_timers = set()
        self._seq = 0
        self.last_action = None

    def enabled(self):
        return bool(self.strip.cfg.get("wall", True))

    def grace_ms(self):
        env = os.environ.get("NFUA_TASKBAR_WALL_GRACE_MS")
        if env is not None:
            try:
                return max(0, int(env))
            except ValueError:
                pass
        try:
            return max(0, int(self.strip.cfg.get("wall_grace_ms", DEFAULT_GRACE_MS)))
        except (TypeError, ValueError):
            return DEFAULT_GRACE_MS

    def poll_ms(self):
        env = os.environ.get("NFUA_TASKBAR_WALL_POLL_MS")
        if env is not None:
            try:
                return max(50, int(env))
            except ValueError:
                pass
        return DEFAULT_POLL_MS

    def kill_escalate_ms(self):
        env = os.environ.get("NFUA_TASKBAR_WALL_KILL_MS")
        if env is not None:
            try:
                return max(50, int(env))
            except ValueError:
                pass
        return DEFAULT_KILL_ESCALATE_MS

    def _window_pid(self, w):
        pid = 0
        try:
            pid = int(w.get_pid() or 0)
        except Exception:
            pid = 0
        if pid <= 1 and self.strip.x is not None:
            vals = self.strip.x.get_cardinals(w.get_xid(), "_NET_WM_PID") or []
            if vals:
                pid = int(vals[0])
        return pid

    def note_window(self, w, group, capture_icon=True):
        """Record metadata for a live tracked window, and cancel any pending grace timer."""
        xid = w.get_xid()
        pid = self._window_pid(w)
        prev = self.snapshots.get(xid)
        wm_class = (w.get_class_instance_name() or "", w.get_class_group_name() or "")
        title = w.get_name() or ""
        if prev is not None and "desktop_hint" in prev:
            desktop_hint = prev["desktop_hint"]
        elif self.strip.x is not None:
            desktop_hint = (self.strip.x.get_text(xid, "_KDE_NET_WM_DESKTOP_FILE")
                            or self.strip.x.get_text(xid, "_GTK_APPLICATION_ID") or "")
        else:
            desktop_hint = ""

        icon_pb = prev.get("icon_pixbuf") if prev else None
        if capture_icon and icon_pb is None and group.app is None:
            try:
                if not w.get_icon_is_fallback():
                    icon_pb = w.get_icon()
            except Exception:
                icon_pb = None

        st = prev.get("stat") if (prev and prev.get("pid") == pid) else (read_stat(pid) if pid > 1 else None)
        snap = {
            "xid": xid,
            "pid": pid,
            "stat": st,
            "starttime": st["starttime"] if st else None,
            "comm": st["comm"] if st else "",
            "wm_class": wm_class,
            "title": title,
            "name": group.name,
            "group_key": group.key,
            "group_base": group.base,
            "app": group.app,
            "app_id": group.pin_id() or "",
            "desktop_hint": desktop_hint,
            "icon_pixbuf": icon_pb,
        }
        self.snapshots[xid] = snap

        # Cancel any pending grace timer matching this newly mapped window
        if self.pending:
            gi = classify_game(pid, wm_class=wm_class) if pid > 1 else {}
            self._cancel_pending_for(key=group.key, pid=pid, xid=xid, game_info=gi)

    def update_title(self, w, group):
        """Cheaply update a tracked window's cached title/name without X11 or /proc probes."""
        snap = self.snapshots.get(w.get_xid())
        if snap is not None:
            snap["title"] = w.get_name() or ""
            snap["name"] = group.name

    def match_active_for_window(self, key, w):
        """Return an active WallEntry matching a newly mapped window (or None)."""
        if not self.active:
            return None
        xid = w.get_xid()
        pid = self._window_pid(w)
        wm_class = (w.get_class_instance_name() or "", w.get_class_group_name() or "")
        gi = classify_game(pid, wm_class=wm_class) if pid > 1 else {}
        for entry in list(self.active.values()):
            if entry.matches_window(key=key, pid=pid, xid=xid, game_info=gi):
                return entry
        return None

    def clear_active(self, entry):
        """Remove ENTRY from active tracking and stop liveness poll if empty."""
        self.active.pop(entry.group_key, None)
        if not self.active:
            self._stop_poll()

    def _cancel_pending_for(self, key=None, pid=0, xid=0, game_info=None):
        for tok, (tid, entry) in list(self.pending.items()):
            if entry.matches_window(key=key, pid=pid, xid=xid, game_info=game_info):
                GLib.source_remove(tid)
                self.pending.pop(tok, None)

    def _has_live_window_for(self, entry):
        """True when TaskStrip currently tracks any live window for entry's PID or game."""
        for xid, grp in list(self.strip.by_xid.items()):
            snap = self.snapshots.get(xid) or {}
            wpid = snap.get("pid", 0)
            if entry.pid and wpid == entry.pid:
                return True
            if entry.is_game and wpid > 1 and (entry.reaper_pid or entry.steam_app_id):
                gi = classify_game(wpid, wm_class=snap.get("wm_class", ("", "")))
                if entry.reaper_pid and gi.get("reaper_pid") == entry.reaper_pid:
                    return True
                if entry.steam_app_id and gi.get("steam_app_id") == entry.steam_app_id:
                    return True
        return False

    def on_window_closed(self, w, group, order_hint=None):
        """Called from TaskStrip._untrack after a tracked window leaves _NET_CLIENT_LIST."""
        xid = w.get_xid()
        snap = self.snapshots.pop(xid, None)
        if not self.enabled():
            return
        pid = (snap.get("pid") if snap else 0) or self._window_pid(w)
        if pid <= 1 or pid == os.getpid():
            return
        st = (snap.get("stat") if snap else None) or read_stat(pid)
        starttime = st["starttime"] if st else None
        wm_class = (snap.get("wm_class") if snap else None) or (
            w.get_class_instance_name() or "", w.get_class_group_name() or ""
        )
        cmdline = read_cmdline(pid)
        exe = read_exe(pid)
        environ = read_environ(pid)
        gi = classify_game(pid, wm_class=wm_class, cmdline=cmdline, environ=environ, exe=exe)

        entry = WallEntry(
            xid=xid,
            pid=pid,
            starttime=starttime,
            comm=(st["comm"] if st else (snap.get("comm", "") if snap else "")),
            exe=exe,
            cmdline=cmdline,
            wm_class=wm_class,
            title=(snap.get("title") if snap else "") or (w.get_name() or ""),
            name=(snap.get("name") if snap else "") or (group.name if group else ""),
            group_key=(snap.get("group_key") if snap else "") or (group.key if group else "pid:%d" % pid),
            group_base=(snap.get("group_base") if snap else "") or (group.base if group else "pid:%d" % pid),
            app=(snap.get("app") if snap else None) or (group.app if group else None),
            app_id=(snap.get("app_id") if snap else "") or (group.pin_id() if group else "") or "",
            desktop_hint=(snap.get("desktop_hint") if snap else ""),
            icon_pixbuf=(snap.get("icon_pixbuf") if snap else None),
            is_game=gi["is_game"],
            game_reason=gi["reason"],
            steam_app_id=gi["steam_app_id"],
            reaper_pid=gi["reaper_pid"],
            reaper_starttime=gi["reaper_starttime"],
            order_hint=order_hint,
        )

        # Fast-path: already exited or already has another live window -> schedule nothing
        if not entry.is_alive():
            return
        if self._has_live_window_for(entry):
            return
        # Deduplicate pending timer for the same PID / game / group
        self._cancel_pending_for(key=entry.group_key, pid=entry.pid, xid=entry.xid, game_info=gi)

        self._seq += 1
        tok = self._seq
        delay = self.grace_ms()
        tid = GLib.timeout_add(max(1, delay), self._grace_done, tok)
        self.pending[tok] = (tid, entry)

    def _grace_done(self, tok):
        pair = self.pending.pop(tok, None)
        if pair is None:
            return False
        _tid, entry = pair
        if not self.enabled():
            return False
        if self._has_live_window_for(entry):
            return False
        keep, reason = should_pin_entry(entry, tray_owners=self.strip.tray_owners())
        if not keep:
            return False
        # Already active for this group / PID / game?
        for existing in list(self.active.values()):
            if existing.matches_window(key=entry.group_key, pid=entry.pid, xid=entry.xid,
                                       game_info={"reaper_pid": entry.reaper_pid, "steam_app_id": entry.steam_app_id}):
                return False
        self.active[entry.group_key] = entry
        self.strip.wall_pin(entry)
        self._ensure_poll()
        log("pinned %s (pid=%d, game=%s, reason=%s)" % (entry.name, entry.pid, entry.is_game, reason))
        return False

    def adopt(self, entries):
        """Restore active wall entries across a taskbar reload (dropping any that exited)."""
        if not self.enabled():
            self._stop_poll()
            return
        for entry in entries or ():
            if not entry.is_alive():
                continue
            if self._has_live_window_for(entry):
                continue
            self.active[entry.group_key] = entry
            self.strip.wall_pin(entry)
        if self.active:
            self._ensure_poll()

    def _ensure_poll(self):
        if not self._poll_timer and self.active:
            self._poll_timer = GLib.timeout_add(self.poll_ms(), self._poll_tick)

    def _stop_poll(self):
        if self._poll_timer:
            GLib.source_remove(self._poll_timer)
            self._poll_timer = 0

    def _poll_tick(self):
        if not self.active:
            self._poll_timer = 0
            return False
        tray_owners = self.strip.tray_owners()
        for entry in list(self.active.values()):
            if not entry.is_alive():
                self.active.pop(entry.group_key, None)
                self.strip.wall_unpin(entry)
                log("process exited, removed %s (pid=%d)" % (entry.name, entry.pid))
            elif not entry.is_game and owns_live_tray_icon(
                entry.pid, wm_class=entry.wm_class, app_id=entry.app_id,
                comm=entry.comm, exe=entry.exe, tray_owners=tray_owners,
            ):
                self.active.pop(entry.group_key, None)
                self.strip.wall_unpin(entry)
                log("tray icon appeared, removed %s (pid=%d)" % (entry.name, entry.pid))
        if not self.active:
            self._poll_timer = 0
            return False
        return True

    def bring_to_front(self, entry, timestamp=0):
        """Attempt to restore / map / activate a withdrawn process's window or sibling window."""
        # 1. Check for any live taskbar-wanted sibling window of the same PID (or game)
        for w in self.strip.screen.get_windows():
            if not self.strip._wanted(w):
                continue
            wpid = self._window_pid(w)
            match = bool(entry.pid and wpid == entry.pid)
            if not match and entry.is_game and wpid > 1 and (entry.reaper_pid or entry.steam_app_id):
                gi = classify_game(wpid, wm_class=(w.get_class_instance_name() or "", w.get_class_group_name() or ""))
                match = bool((entry.reaper_pid and gi.get("reaper_pid") == entry.reaper_pid)
                             or (entry.steam_app_id and gi.get("steam_app_id") == entry.steam_app_id))
            if match:
                self.strip.activate_window(w, timestamp, toggle=False)
                self.last_action = {
                    "action": "bring_to_front", "pid": entry.pid, "xid": w.get_xid(),
                    "method": "sibling", "ok": True, "refused": False,
                }
                return True

        # 2. Attempt XMapWindow / XMapRaised + _NET_ACTIVE_WINDOW if original XID still exists
        if entry.xid and self.strip.x is not None and self.strip.x.window_exists(entry.xid):
            ok = self.strip.x.map_and_activate(entry.xid, timestamp)
            self.last_action = {
                "action": "bring_to_front", "pid": entry.pid, "xid": entry.xid,
                "method": "xmap", "ok": bool(ok), "refused": False,
            }
            return bool(ok)

        self.last_action = {
            "action": "bring_to_front", "pid": entry.pid, "xid": entry.xid,
            "method": "none", "ok": False, "refused": False, "reason": "window unavailable",
        }
        return False

    def force_close(self, entry):
        """Cleanly terminate the tracked PID / game process group (SIGTERM -> escalating SIGKILL).

        Verifies PID starttime & non-protected identity before every signal and honors the
        nfua_common.automation gate.
        """
        targets = collect_kill_targets(entry)
        if not targets:
            # Already gone: clean up immediately
            if entry.group_key in self.active and not entry.is_alive():
                self.active.pop(entry.group_key, None)
                self.strip.wall_unpin(entry)
                if not self.active:
                    self._stop_poll()
            self.last_action = {
                "action": "force_close", "pid": entry.pid, "targets": [],
                "signals": [], "ok": False, "refused": False, "reason": "no live eligible targets",
            }
            return False

        if _automation_session():
            if not all(_is_safe_test_target(p) for p, _st in targets):
                log("force close refused in automation session (pid=%d, targets=%s)"
                    % (entry.pid, [p for p, _ in targets]))
                self.last_action = {
                    "action": "force_close", "pid": entry.pid,
                    "targets": [p for p, _ in targets], "signals": [],
                    "ok": False, "refused": True, "reason": "automation session",
                }
                return False

        sent_term = []
        for p, st_val in targets:
            if st_val is not None and not is_protected_pid(p) and is_pid_alive(p, st_val):
                try:
                    os.kill(p, signal.SIGTERM)
                    sent_term.append((p, st_val))
                except ProcessLookupError:
                    pass
                except PermissionError:
                    log("permission denied sending SIGTERM to pid=%d" % p)

        action = {
            "action": "force_close",
            "pid": entry.pid,
            "targets": [p for p, _ in sent_term],
            "signals": ["SIGTERM"] if sent_term else [],
            "ok": bool(sent_term),
            "refused": False,
        }
        self.last_action = action
        log("sent SIGTERM to %s (pid=%d, targets=%s)" % (entry.name, entry.pid, action["targets"]))

        # Schedule quick poll to clear button promptly if SIGTERM worked, plus SIGKILL escalation
        def quick_check():
            self._kill_timers.discard(q_id)
            self._poll_tick()
            return False

        def escalate():
            self._kill_timers.discard(k_id)
            sent_kill = []
            for p, st_val in sent_term:
                if st_val is not None and not is_protected_pid(p) and is_pid_alive(p, st_val):
                    try:
                        os.kill(p, signal.SIGKILL)
                        sent_kill.append(p)
                    except (ProcessLookupError, PermissionError):
                        pass
            if sent_kill:
                if "SIGKILL" not in action["signals"]:
                    action["signals"].append("SIGKILL")
                log("escalated SIGKILL to %s (targets=%s)" % (entry.name, sent_kill))
                # Quick check shortly after SIGKILL to retire the button immediately
                def post_kill():
                    self._kill_timers.discard(pk_id)
                    self._poll_tick()
                    return False
                pk_id = GLib.timeout_add(120, post_kill)
                self._kill_timers.add(pk_id)
            else:
                self._poll_tick()
            return False

        q_id = GLib.timeout_add(150, quick_check)
        k_id = GLib.timeout_add(self.kill_escalate_ms(), escalate)
        self._kill_timers.add(q_id)
        self._kill_timers.add(k_id)
        return bool(sent_term)

    def state(self):
        return {
            "enabled": self.enabled(),
            "grace_ms": self.grace_ms(),
            "poll_ms": self.poll_ms(),
            "items": [e.to_dict() for e in self.active.values()],
            "pending": [{"key": e.group_key, "pid": e.pid, "xid": e.xid, "is_game": e.is_game}
                        for _tid, e in self.pending.values()],
            "last_action": dict(self.last_action) if self.last_action else None,
        }

    def shutdown(self):
        saved = list(self.active.values())
        for tid, _entry in list(self.pending.values()):
            GLib.source_remove(tid)
        self.pending.clear()
        self._stop_poll()
        for tid in list(self._kill_timers):
            GLib.source_remove(tid)
        self._kill_timers.clear()
        self.snapshots.clear()
        return saved
