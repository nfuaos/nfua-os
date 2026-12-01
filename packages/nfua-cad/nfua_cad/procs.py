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
from nfua_common import protected as shared        # noqa: E402  the shell-wide list (0.1.28)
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
STEAM_NAMES = {"steam", "steamwebhelper", "steam-runtime-l", "srt-logger"}
GAME_ROOT_NAMES = {"reaper", "pressure-vessel", "pv-adverb", "pressure-vessel-"}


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


def names_of(pid):
    """Every name the protected list may match: comm, argv[0]'s base name, and for a script
    (python3 <apps folder>/<folder>/…/x.py) the script's base name and its project folder."""
    st = stat(pid)
    out = set()
    if st:
        out.add(st["comm"])
    argv = cmdline(pid)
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


# ---------------------------------------------------------------- Proton / Wine game groups
def children_map():
    kids = {}
    for p in pids():
        st = stat(p)
        if st:
            kids.setdefault(st["ppid"], []).append(p)
    return kids


def descendants(pid, kids=None):
    kids = kids if kids is not None else children_map()
    out, todo = [], [pid]
    while todo:
        p = todo.pop()
        for c in kids.get(p, []):
            out.append(c)
            todo.append(c)
    return out


def game_root(pid):
    """The outermost process that starts the game for Steam (reaper SteamLaunch, else
    pressure-vessel / pv-adverb), below Steam itself; None for anything else."""
    p, seen, best = pid, 0, None
    while p > 1 and seen < 64:
        st = stat(p)
        if not st or st["comm"] in STEAM_NAMES:
            break
        if st["comm"] in GAME_ROOT_NAMES:
            argv = cmdline(p)
            if st["comm"] != "reaper" or any("SteamLaunch" in a for a in argv):
                best = p
        p, seen = st["ppid"], seen + 1
    return best


def game_group(pid):
    """(root or None, [pids]) of the game `pid` belongs to; [] when it is no Proton / Wine
    game. The group: the Steam launch's descendants (never the reaper's parent, never Steam,
    a protected member is listed but never ended: see send()) + every process of the same WINEPREFIX."""
    env = environ(pid)
    prefix = env.get("WINEPREFIX") or (os.path.join(env["STEAM_COMPAT_DATA_PATH"], "pfx")
                                       if env.get("STEAM_COMPAT_DATA_PATH") else "")
    root = game_root(pid)
    if not root and not prefix:
        return None, []
    group = set()
    kids = children_map()
    if root:
        group.update(descendants(root, kids))
        group.add(root)
    if prefix:
        for p in pids():
            e = environ(p)
            pp = e.get("WINEPREFIX") or (os.path.join(e["STEAM_COMPAT_DATA_PATH"], "pfx")
                                         if e.get("STEAM_COMPAT_DATA_PATH") else "")
            if pp and os.path.normpath(pp) == os.path.normpath(prefix):
                group.add(p)
    group.add(pid)
    out = []
    for p in sorted(group):
        st = stat(p)
        if not st or st["comm"] in STEAM_NAMES:
            continue
        out.append(p)                      # protected members stay in the list: shown, never ended
    return root, out


# ---------------------------------------------------------------- Wine programs
# Wine's own background processes of a prefix (Proton's steam.exe stub included): ended with
# the game only when no other Wine program of that prefix is left.
WINE_HELPERS = {"wineserver", "services.exe", "winedevice.exe", "plugplay.exe", "explorer.exe", "rpcss.exe",
                "svchost.exe", "tabtip.exe", "conhost.exe", "start.exe", "steam.exe", "winedbg.exe",
                "wineboot.exe", "rundll32.exe", "mscorsvw.exe"}


def exe_name(pid):
    """The .exe name of a Wine process ("GTAIV.exe" for `Z:\\...\\GTAIV.exe`), else ""."""
    argv = cmdline(pid)
    a0 = argv[0] if argv else ""
    if "\\" in a0 or a0.lower().endswith(".exe"):
        return a0.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    st = stat(pid)
    if st and st["comm"].lower().endswith(".exe"):
        return st["comm"]
    return ""


def prefix_of(pid):
    """The Wine prefix a process runs in (WINEPREFIX, else Proton's compat data path + /pfx), or ""."""
    e = environ(pid)
    p = e.get("WINEPREFIX") or (os.path.join(e["STEAM_COMPAT_DATA_PATH"], "pfx")
                                if e.get("STEAM_COMPAT_DATA_PATH") else "")
    return os.path.normpath(p) if p else ""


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
def send(pid, sig):
    """Signal one process; never a protected one. True when sent."""
    if pid <= 1 or protection(pid) == "critical":
        return False
    try:
        os.kill(pid, sig)
        return True
    except OSError:
        return False


def alive(pid):
    st = stat(pid)
    return bool(st) and st["state"] != "Z"


def wait_gone(pids_, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if not any(alive(p) for p in pids_):
            return True
        time.sleep(0.05)
    return not any(alive(p) for p in pids_)


SIGTERM, SIGKILL, SIGCONT = signal.SIGTERM, signal.SIGKILL, signal.SIGCONT
