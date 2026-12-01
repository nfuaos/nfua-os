"""Starting things for the search flyout: apps, files, folders, "Open file location", web
searches, "Run as administrator".  Also the icon look-up shared by the flyout and the settings
window.

NFUA_SEARCH_DRYRUN=1 (tests): nothing is started; every command is printed as `RUN [...]` and
kept in LAUNCHED.
"""
import os
import shutil
import subprocess
import sys

import config as C
import others

HOME = os.path.expanduser("~")
DRYRUN = C.env("DRYRUN") == "1"
LAUNCHED = []
EXPLORER = os.path.join(others.folder("explorer") or os.path.join(others.APPS, "nfua-explorer"), "run.py")
TASKBAR_BIN = others.command("taskbar")


def _startmenu_script():
    d = others.folder("startmenu") or os.path.join(others.APPS, "nfua-startmenu")
    cands = ["nfua-startmenu.py", "startmenu.py"] + [n + ".py" for n in others.names("startmenu", "folder")]
    for n in cands:   # its script, new name first
        if os.path.exists(os.path.join(d, n)):
            return os.path.join(d, n)
    return os.path.join(d, cands[-1])


STARTMENU = _startmenu_script()
_children = {}
_in_service = None


def _service_cgroup():
    """True when this process runs inside a systemd service (restarted with systemd-run): programs
    started from here must get a scope of their own, or stopping the flyout would take them down."""
    global _in_service
    if _in_service is None:
        try:
            with open("/proc/self/cgroup") as f:
                cg = f.read()
            last = cg.strip().rsplit("/", 1)[-1]
            _in_service = last.endswith(".service") and shutil.which("systemd-run") is not None
        except OSError:
            _in_service = False
    return _in_service


def _agent_prefixes():
    try:
        import libpath  # noqa: F401
        from nfua_common import automation
        return automation.prefixes()
    except Exception:
        return ()


def _agent_keys(env):
    p = _agent_prefixes()
    return sorted(k for k in env if k.startswith(p)) if p else []


def _agent_label():
    try:
        import libpath  # noqa: F401
        from nfua_common import automation
        return automation.label()
    except Exception:
        return "automation session"


def _agent_in_tree(proc="/proc", pid=None):
    try:
        import libpath  # noqa: F401
        from nfua_common import automation
        return automation.in_tree(os.getppid() if pid is None else pid, proc=proc)
    except Exception:
        return -1


def run(argv, cwd=None, on_exit=None):
    """Start a program detached from the flyout.  Returns True when it was started.  ON_EXIT(returncode)
    is called on the event loop when it ends (not in a dry run)."""
    argv = [a for a in argv if a is not None]
    if not argv:
        return False
    if DRYRUN:
        LAUNCHED.append(argv)
        print("RUN %r" % (argv,), flush=True)
        return True
    cmd = argv
    if _service_cgroup():
        cmd = ["systemd-run", "--user", "--scope", "--collect", "--quiet", "--"] + argv
    env = {k: v for k, v in os.environ.items() if not k.startswith(C.ENV_PREFIXES + _agent_prefixes())}
    try:
        p = subprocess.Popen(cmd, cwd=cwd if cwd and os.path.isdir(cwd) else HOME, env=env,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
    except OSError as e:
        print("nfua-search: cannot start %r: %s" % (argv, e), file=sys.stderr)
        return False
    _reap_later(p, on_exit)
    return True


def _reap_later(proc, on_exit=None):
    """Collect the child the moment it exits (pidfd + socket notifier; no zombie, no polling)."""
    try:
        from PyQt6.QtCore import QSocketNotifier
        fd = os.pidfd_open(proc.pid)
    except (ImportError, OSError, AttributeError):
        return
    n = QSocketNotifier(fd, QSocketNotifier.Type.Read)

    def done(*_):
        n.setEnabled(False)
        rc = proc.poll()
        try:
            os.close(fd)
        except OSError:
            pass
        _children.pop(proc.pid, None)
        if on_exit is not None:
            on_exit(rc)
    n.activated.connect(done)
    _children[proc.pid] = (proc, n)


def terminal_argv(argv):
    for term, flag in (("xfce4-terminal", "-x"), ("x-terminal-emulator", "-e"), ("xterm", "-e")):
        if shutil.which(term):
            return [term, flag] + argv
    return argv


def open_item(item):
    """Open a result the way a double-click would."""
    t = item.get("type")
    if t in ("app", "setting"):
        argv = list(item.get("argv") or [])
        return run(terminal_argv(argv) if item.get("terminal") else argv)
    if t == "folder":
        return open_folder(item["path"])
    if t == "file":
        return open_file(item["path"])
    if t in ("web", "url"):
        return open_url(item["url"], item.get("argv"))
    return False


def open_folder(path):
    if os.path.exists(EXPLORER):
        return run(["/usr/bin/python3", EXPLORER, path])
    return run(["xdg-open", path])


def open_file(path):
    return run(["xdg-open", path], cwd=os.path.dirname(path))


def open_url(url, command=None):
    cmd = list(command or [])
    if not cmd or not shutil.which(cmd[0]):
        cmd = ["xdg-open"]
    return run(cmd + [url])


def show_in_folder(path):
    """Open the folder holding `path` with it selected (FileManager1 = the Explorer clone here)."""
    uri = "file://" + _quote(path)
    if shutil.which("gdbus"):
        return run(["gdbus", "call", "--session", "--dest", "org.freedesktop.FileManager1",
                    "--object-path", "/org/freedesktop/FileManager1",
                    "--method", "org.freedesktop.FileManager1.ShowItems", "['%s']" % uri.replace("'", "\\'"), ""])
    return open_folder(os.path.dirname(path))


def item_location(item):
    """The path "Open file location" shows for a result, or None."""
    if item.get("type") in ("file", "folder"):
        return item.get("path")
    if item.get("type") in ("app", "setting"):
        d = item.get("desktop")
        return d if d and os.path.exists(d) else None
    return None


def pkexec_path():
    """The polkit launcher: NFUA_SEARCH_PKEXEC (tests: a stand-in), else pkexec on PATH, else None."""
    return C.env("PKEXEC") or shutil.which("pkexec")


def admin_problem(environ=None, *, proc="/proc", pid=None):
    """Why "Run as administrator" must not start anything now, or "".  An automation session
    (marker variables, including ancestor processes on real pkexec) never reaches pkexec
    (read-only rule); no pkexec = no polkit launcher on this system."""
    if not _agent_prefixes():
        return "not from an %s (agent guard unavailable): nothing was started" % _agent_label()
    env = os.environ if environ is None else environ
    marked = _agent_keys(env)
    if marked:
        return "not from an %s (%s is set): nothing was started" % (_agent_label(), marked[0])
    if environ is None and (proc != "/proc" or pid is not None or (not DRYRUN and pkexec_path() and not C.env("PKEXEC"))):
        anc = _agent_in_tree(proc=proc, pid=pid)
        if anc is not None:
            return "not from a %s (ancestor pid %s): nothing was started" % (_agent_label(), anc)
    if not DRYRUN and not pkexec_path():
        return "pkexec (polkit) is not installed: nothing was started"
    return ""


# pkexec's own exit codes (anything else is the program's): 126 = the password prompt was dismissed or
# authorization refused, 127 = no authorization possible (no polkit agent running, or the program is missing)
PKEXEC_REFUSED = {126: "the administrator password prompt was dismissed or the authorization was refused",
                  127: "authorization could not be obtained (is a polkit authentication agent running?)"}


def admin_argv(item):
    """The command that starts ITEM's program as root through polkit: pkexec with the display environment
    (pkexec gives the program a clean environment, so the X display and scaling go along through env).
    Outside a terminal pkexec must use the graphical agent (--disable-internal-agent: no text prompt
    nobody sees); in a terminal its own text prompt is the fallback."""
    argv = list(item.get("argv") or [])
    if not argv:
        return None
    env = ["DISPLAY=%s" % os.environ.get("DISPLAY", ":0"),
           "XAUTHORITY=%s" % (os.environ.get("XAUTHORITY") or os.path.join(HOME, ".Xauthority"))]
    for k in ("WAYLAND_DISPLAY", "QT_QPA_PLATFORMTHEME", "GDK_SCALE", "GDK_DPI_SCALE", "QT_SCALE_FACTOR",
              "QT_SCREEN_SCALE_FACTORS", "QT_AUTO_SCREEN_SCALE_FACTOR", "LANG", "LANGUAGE"):
        if os.environ.get(k):
            env.append("%s=%s" % (k, os.environ[k]))
    flag = [] if item.get("terminal") else ["--disable-internal-agent"]
    return [pkexec_path() or "pkexec"] + flag + ["/usr/bin/env"] + env + argv


def run_as_admin(item, on_fail=None):
    """Start an app as root through polkit (pkexec: the user's polkit agent asks for the administrator
    password); the flyout asks first.  Since Wave B2 (X1), before that `sudo -n`, which fails without a
    word on a normal install (password sudo).  ON_FAIL(message) hears why nothing started: refused here
    (an automation session, no pkexec) or by polkit (prompt dismissed / refused, no agent).  A program in a
    terminal shows pkexec's own words there instead."""
    why = admin_problem()
    cmd = admin_argv(item) if not why else None
    if cmd is None:
        if why and on_fail is not None:
            on_fail(why)
        return False
    name = item.get("name") or os.path.basename(cmd[-1])

    def done(rc):
        if rc in PKEXEC_REFUSED and on_fail is not None:
            on_fail("%s was not started as administrator: %s." % (name, PKEXEC_REFUSED[rc]))
    if item.get("terminal"):
        return run(terminal_argv(cmd))
    return run(cmd, on_exit=done)


def taskbar_pinned(item):
    """None when the shell's taskbar is not in use, else whether this app is pinned there."""
    if not os.path.exists(TASKBAR_BIN) or not item.get("desktop"):
        return None
    import json
    try:
        cfg = others.app_file("taskbar", "config", "config.json")
        with open(cfg, encoding="utf-8") as f:
            pins = json.load(f).get("tasks", {}).get("pinned")
    except (OSError, ValueError):
        pins = None
    if pins is None:
        pins = others.names("explorer", "folder") + ["google-chrome-canary", "google-chrome"]
    name = os.path.basename(item["desktop"])
    name = name[:-8] if name.endswith(".desktop") else name
    return name in pins or item["desktop"] in pins or bool(set(_launcher_names(name)) & set(pins))


def _launcher_names(name):
    """NAME and its other launcher id across the rename (a pin may be saved with either)."""
    for app in ("explorer", "taskbar", "startmenu", "calc"):
        nlist = others.names(app, "folder")
        if name in nlist:
            return nlist
    return [name]


def _has_startmenu():
    cmd = others.command("nfua-startmenu")
    if os.path.basename(cmd) in others.names("startmenu", "folder") and os.path.isfile(cmd) and os.access(cmd, os.X_OK):
        return True
    return os.path.exists(STARTMENU)


def start_pinned(item):
    """None when the start menu is not in use, else whether this app is pinned to it (the
    menu's own list of launcher file names in its config.json, new folder first)."""
    if not item.get("desktop") or not _has_startmenu():
        return None
    import json
    try:
        cfg = others.app_file("startmenu", "config", "config.json")
        with open(cfg, encoding="utf-8") as f:
            pins = json.load(f).get("pinned")
    except (OSError, ValueError):
        pins = None
    return os.path.basename(item["desktop"]) in (pins if isinstance(pins, list) else [])


def _startmenu_display():
    """The DISPLAY name the resident start menu was started with, or None when it is not running.
    Its socket is named after it, and the session uses ":0.0" where this process may have ":0"."""
    rt = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    d = os.environ.get("DISPLAY", "")
    names = [d]
    if d:
        names.append(d[:-2] if d.endswith(".0") else d + ".0")
    for n in names:
        for prefix in others.names("startmenu", "folder"):        # the menu's socket, new name first
            if os.path.exists(os.path.join(rt, "%s%s.sock" % (prefix, n.replace(":", "_").replace("/", "_")))):
                return n
    return None


def start_pin(item, on):
    """Pin a launcher to the start menu, or unpin it.  The menu does it itself (its own
    `--pin` / `--unpin` command talks to the resident menu and returns in a few ms); nothing of
    the menu's is written from here.  True when the menu took the request."""
    if not item.get("desktop"):
        return False
    verb = "--pin" if on else "--unpin"
    cmd = others.command("nfua-startmenu")         # its own command nfua-startmenu, else its script
    if os.path.basename(cmd) in others.names("startmenu", "folder") and os.path.isfile(cmd) and os.access(cmd, os.X_OK):
        argv = [cmd, verb, item["desktop"]]
    else:
        argv = ["/usr/bin/python3", STARTMENU, verb, item["desktop"]]
    if DRYRUN:
        LAUNCHED.append(argv)
        print("RUN %r" % (argv,), flush=True)
        return True
    env = {k: v for k, v in os.environ.items() if not k.startswith(C.ENV_PREFIXES + _agent_prefixes())}
    disp = _startmenu_display()
    if disp:
        env["DISPLAY"] = disp
    try:
        return subprocess.run(argv, env=env, cwd=HOME, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=5).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _quote(path):
    from urllib.parse import quote
    return quote(path)


# ------------------------------------------------------------------------------- icons

_ICON_DIRS = None


def _icon_dirs():
    global _ICON_DIRS
    if _ICON_DIRS is None:
        base = [os.path.join(HOME, ".local", "share", "icons", "hicolor"), "/usr/share/icons/hicolor"]
        _ICON_DIRS = [d for d in base if os.path.isdir(d)]
    return _ICON_DIRS


def app_icon_file(name, px):
    """A picture file for an app icon name at about `px` device pixels, or None (then ask the theme).
    The user's own hicolor folder wins (the system one has a few misleading icons, e.g. steam)."""
    if not name:
        return None
    if os.path.isabs(name):
        if os.path.exists(name):
            base, ext = os.path.splitext(name)
            # launchers that point at one size of a family (..._256.png): take the size that fits
            import re
            m = re.match(r"^(.*_)(\d+)$", base)
            if m:
                best = None
                for s in (px, 2 * px, 64, 96, 128, 256, 48, 32):
                    cand = "%s%d%s" % (m.group(1), s, ext)
                    if s >= px and os.path.exists(cand):
                        best = cand
                        break
                return best or name
            return name
        return None
    sizes = sorted({px, 2 * px, 48, 64, 96, 128, 256, 512, 32, 24, 22, 16}, key=lambda s: (s < px, abs(s - px)))
    for d in _icon_dirs()[:1]:
        for s in sizes:
            for ext in ("png", "svg"):
                p = os.path.join(d, "%dx%d" % (s, s), "apps", "%s.%s" % (name, ext))
                if os.path.exists(p):
                    return p
        p = os.path.join(d, "scalable", "apps", name + ".svg")
        if os.path.exists(p):
            return p
    return None


def pixmaps_file(name):
    for ext in ("png", "svg", "xpm"):
        p = "/usr/share/pixmaps/%s.%s" % (name, ext)
        if os.path.exists(p):
            return p
    return None
