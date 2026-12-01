"""The name a clip is filed under: the game in front (Steam's name for its app id), else the
program's window class, else "Desktop". Read only: X properties through xprop, /proc, Steam's
appmanifest files."""
import os
import re
import subprocess

DESKTOP = "Desktop"


def _xprop(args, display=None):
    env = dict(os.environ)
    if display:
        env["DISPLAY"] = display
    try:
        r = subprocess.run(["xprop"] + args, capture_output=True, text=True, timeout=3, env=env)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def active_window(display=None):
    m = re.search(r"window id # (0x[0-9a-fA-F]+)", _xprop(["-root", "_NET_ACTIVE_WINDOW"], display))
    if not m or int(m.group(1), 16) == 0:
        return None
    return int(m.group(1), 16)


def window_info(wid, display=None):
    """{'pid', 'class', 'title'} of a window (missing parts left out)."""
    out = {}
    text = _xprop(["-id", hex(wid), "_NET_WM_PID", "WM_CLASS", "_NET_WM_NAME"], display)
    m = re.search(r"_NET_WM_PID\(CARDINAL\) = (\d+)", text)
    if m:
        out["pid"] = int(m.group(1))
    m = re.search(r'WM_CLASS\(STRING\) = "([^"]*)", "([^"]*)"', text)
    if m:
        out["class"] = m.group(2) or m.group(1)
    m = re.search(r'_NET_WM_NAME\(UTF8_STRING\) = "(.*)"', text)
    if m:
        out["title"] = m.group(1)
    return out


def proc_env(pid):
    try:
        with open("/proc/%d/environ" % pid, "rb") as f:
            raw = f.read()
    except OSError:
        return {}
    out = {}
    for e in raw.split(b"\0"):
        k, sep, v = e.partition(b"=")
        if sep:
            out[k.decode("utf-8", "replace")] = v.decode("utf-8", "replace")
    return out


def steam_dirs(env=None):
    """steamapps folders: the main Steam folder and every library from libraryfolders.vdf."""
    env = os.environ if env is None else env
    if env.get("NFUA_OVERLAY_STEAM"):
        roots = env["NFUA_OVERLAY_STEAM"].split(":")
    else:
        home = env.get("HOME") or os.path.expanduser("~")
        roots = [os.path.join(home, ".local/share/Steam"), os.path.join(home, ".steam/steam")]
    out = []
    for r in roots:
        sa = os.path.join(r, "steamapps")
        if os.path.isdir(sa) and os.path.realpath(sa) not in [os.path.realpath(o) for o in out]:
            out.append(sa)
        try:
            with open(os.path.join(sa, "libraryfolders.vdf"), encoding="utf-8", errors="replace") as f:
                for m in re.finditer(r'"path"\s+"([^"]+)"', f.read()):
                    lib = os.path.join(m.group(1).replace("\\\\", "/"), "steamapps")
                    if os.path.isdir(lib) and os.path.realpath(lib) not in [os.path.realpath(o) for o in out]:
                        out.append(lib)
        except OSError:
            pass
    return out


def steam_name(app_id, env=None):
    for d in steam_dirs(env):
        p = os.path.join(d, "appmanifest_%s.acf" % app_id)
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                m = re.search(r'"name"\s+"([^"]+)"', f.read())
            if m:
                return m.group(1)
        except OSError:
            continue
    return None


def steam_id(pid, depth=6):
    """The Steam app id from the process's environment (or a parent's)."""
    for _ in range(depth):
        if not pid or pid <= 1:
            return None
        e = proc_env(pid)
        for k in ("SteamAppId", "SteamGameId", "STEAM_COMPAT_APP_ID"):
            v = e.get(k, "")
            if v.isdigit() and v != "0" and len(v) < 12:
                return v
        try:
            with open("/proc/%d/stat" % pid) as f:
                pid = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            return None
    return None


def safe(name):
    """A name usable as a folder name (no slashes, no control characters, not too long)."""
    n = re.sub("[\u00ae\u2122\u00a9\u2120]", "", name or "")         # ® ™ © ℠ (Steam names have them)
    n = re.sub(r"[\x00-\x1f/\\:*?\"<>|]+", " ", n).strip(" .")
    n = re.sub(r"\s+", " ", n)
    return n[:80] or DESKTOP


def current(display=None, env=None):
    """{'name', 'how'} of what is in front now."""
    wid = active_window(display)
    if not wid:
        return {"name": DESKTOP, "how": "no active window"}
    info = window_info(wid, display)
    pid = info.get("pid")
    if pid:
        sid = steam_id(pid)
        if sid:
            n = steam_name(sid, env)
            if n:
                return {"name": safe(n), "how": "steam", "app_id": sid}
            return {"name": "Steam app %s" % sid, "how": "steam id", "app_id": sid}
    cls = info.get("class")
    if cls:
        if cls.startswith("steam_app_") and cls[10:].isdigit():
            n = steam_name(cls[10:], env)
            return {"name": safe(n or "Steam app " + cls[10:]), "how": "window class"}
        return {"name": safe(cls[:1].upper() + cls[1:]), "how": "window class"}
    return {"name": DESKTOP, "how": "unknown window"}


def game_process(pid, depth=6):
    """True when the process (or a parent) is a game: a Steam app id, or a Wine / Proton prefix."""
    for _ in range(depth):
        if not pid or pid <= 1:
            return False
        e = proc_env(pid)
        if any(e.get(k, "") not in ("", "0") for k in ("SteamAppId", "SteamGameId", "STEAM_COMPAT_APP_ID")):
            return True
        if e.get("WINEPREFIX") or e.get("STEAM_COMPAT_DATA_PATH"):
            return True
        try:
            with open("/proc/%d/stat" % pid) as f:
                pid = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            return False
    return False


def focused_game(display=None, env=None):
    """{'pid', 'name', 'wid', 'how', 'title', 'class'} of the game window in front, or None (the
    desktop, a browser, ...)."""
    wid = active_window(display)
    if not wid:
        return None
    info = window_info(wid, display)
    cls = info.get("class", "")
    pid = info.get("pid")
    if (pid and game_process(pid)) or cls.startswith("steam_app_"):
        cur = current(display, env)
        return {"pid": pid, "name": cur["name"], "wid": wid, "how": cur["how"], "title": info.get("title", ""),
                "class": cls}
    return None


def exe_name(pid):
    """The program a process runs, by its command line: 'GTAIV.exe' for a Wine game (its first
    argument that ends in .exe, a drive-letter or Unix path), else the base name of argv[0]."""
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            argv = [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a]
    except (OSError, TypeError):
        return ""
    for a in argv:
        if a.lower().endswith(".exe"):
            return re.split(r"[\\/]", a)[-1]
    return os.path.basename(argv[0]) if argv else ""


def display_name(g):
    """A name for the game in a message: Steam's name when known, else the window title, else the
    program (GTAIV.exe), else what the clip folder would use (a window class like Steam_proton)."""
    if g.get("how") == "steam":
        return g["name"]
    title = (g.get("title") or "").strip()
    if title:
        return safe(title)
    exe = exe_name(g.get("pid"))
    return exe or g.get("name") or DESKTOP


def alive(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().rsplit(")", 1)[1].split()[0] not in ("Z", "X")
    except (OSError, TypeError):
        return False
