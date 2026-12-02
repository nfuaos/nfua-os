#!/usr/bin/env python3
"""Snip - a small snipping tool for X11 (PyQt6).

    Left-drag       snip that rectangle
    Middle-click    snip the whole screen
    Right-drag      open the rectangle in the marker editor
    Esc             cancel

Every snip is saved as ~/Desktop/Screenshots/Snip_YYYYMMDD_HHMMSS_N.png and
put on the clipboard. On X11 the program that owns the clipboard has to stay
alive to hand the image over, so after a snip this process waits in the
background (no windows) until something else is copied, at most 12 hours.

Resident mode (`snip --daemon`, autostart): Qt stays loaded and listens on
$XDG_RUNTIME_DIR/snip<DISPLAY>.sock, so a press shows the overlay in a few ms
instead of ~250 ms (a drag started right after Print used to land in the app
underneath and needed a second try). `snip` hands the press to the daemon and
only runs on its own when no daemon answers. SNIP_NO_DAEMON=1 forces that.
The overlay reads the mouse with XQueryPointer instead of Qt events, so a
drag that began before it appeared, or while another app holds the mouse (an
open menu), still counts on the first try.

Overlay keys: W window mode (hover highlights a window, click captures it with
its title bar; right-click opens it in the editor), T text mode (the next drag
copies the recognised text, English + Ukrainian when installed, instead of the
picture), 3 / 5 / 9 snip again after 3 / 5 / 9 s (a small countdown in the
corner, not in the shot; click it or press Print to shoot at once).

Editor: click a colour or press 1-6, drag to draw, Ctrl+Z undo, Ctrl+T copy text,
Ctrl+S / Enter save, Ctrl+E save and open in Paint, Esc close without saving.
"""
import math
import os
import re
import sys
import time

def _library_dir():
    """The shared library (nfua_common): $NFUA_COMMON first, else sibling nfua-common, else None
    (use Python's installed nfua_common package)."""
    apps = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    for d in (os.environ.get("NFUA_COMMON"), os.path.join(apps, "nfua-common")):
        if d and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py")):
            return d
    return None


_lib = _library_dir()
if _lib and _lib not in sys.path:
    sys.path.insert(0, _lib)
from nfua_common import cli as hooks, config, instance, lockwatch, recent   # noqa: E402  (standard library only)

LOG = os.environ.get("SNIP_LOG") or os.path.expanduser("~/.cache/snip.log")
RUNTIME = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
# ":0.0" (XFCE) and plain ":0" are the same display: one name for the socket
# and locks, or a launcher with the other spelling wouldn't find the daemon
DISPLAY_TAG = re.sub(r"(:\d+)\.\d+$", r"\1", os.environ.get("DISPLAY", "")).replace("/", "_")
PAINTED = os.path.join(RUNTIME, f"snip{DISPLAY_TAG}.painted")   # touched when an overlay is up
# who started us: a desktop shortcut, the Print watcher (works while apps grab
# the keyboard) or the start menu (passes SNIP_READY_FILE)
SOCK = os.path.join(RUNTIME, f"snip{DISPLAY_TAG}.sock")
DAEMON_MODE = __name__ == "__main__" and "--daemon" in sys.argv[1:]
NO_DAEMON = os.environ.get("SNIP_NO_DAEMON") == "1"
LAUNCHER = "daemon" if DAEMON_MODE else (os.environ.pop("SNIP_LAUNCHER", "") or
                                         ("menu" if os.environ.get("SNIP_READY_FILE") else "shortcut"))

# --- Settings (2026-11-14 hook round) -------------------------------------
# ~/.config/snip/settings.json, only the keys that differ from the defaults
# need to be there; the defaults are exactly the behaviour before the file
# existed. Re-read (mtime check) at every snip and on the socket's `reload`.
# Front end: snip --status | --get KEY | --set KEY VALUE (also KEY=VALUE).
CONFIG = os.environ.get("SNIP_CONFIG") or os.path.join(
    os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "snip", "settings.json")
COLOR_NAMES = ["red", "yellow", "green", "blue", "black", "white"]


def _save_dir_value(value):
    v = str(value).strip()
    full = os.path.abspath(os.path.expanduser(v))
    if not (v.startswith("/") or v.startswith("~")):
        raise ValueError("must be an absolute path or start with ~")
    home = os.path.expanduser("~")
    if not (full == home or full.startswith(home + "/") or full.startswith(("/run/media/", "/mnt/", "/media/"))):
        raise ValueError("must be inside your home folder or a mounted drive")
    if os.path.exists(full) and not os.path.isdir(full):
        raise ValueError("exists and is not a folder")
    return v


def _prefix_value(value):
    v = str(value).strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", v):
        raise ValueError("1-32 letters, digits, _ or -")
    return v


def _ocr_value(value):
    v = str(value).strip()
    if v != "auto" and not re.fullmatch(r"[a-z_]{3,16}(\+[a-z_]{3,16}){0,4}", v):
        raise ValueError('"auto" or tesseract codes joined by +, e.g. eng+ukr')
    return v


# the defaults are exactly the behaviour before the settings file existed
KEYS = {
    "save_dir": hooks.Custom("~/Desktop/Screenshots", _save_dir_value, "folder for the PNGs (created when missing)",
                             takes="path under ~ or a mounted drive"),
    "file_prefix": hooks.Custom("Snip", _prefix_value, "<prefix>_YYYYMMDD_HHMMSS_N.png", takes="1-32 of A-Za-z0-9_-"),
    "default_delay": hooks.Int(0, 0, 30, "seconds before every Print snip (0 = none)"),
    "long_delay": hooks.Int(9, 1, 60, "seconds for the overlay key 9 (3 and 5 are fixed)"),
    "ocr_langs": hooks.Custom("auto", _ocr_value, '"auto" = eng+ukr as installed, or e.g. eng, eng+ukr',
                              takes="auto or e.g. eng+ukr"),
    "marker_width": hooks.Int(4, 1, 20, "editor marker, logical px"),
    "marker_color": hooks.Word("red", COLOR_NAMES, "colour the editor starts with"),
    "png_quality": hooks.Int(80, 0, 100, "Qt PNG quality: 80 = fast zlib level 1, 100 = smallest"),
    "post_capture_bar": hooks.Bool(False, "show floating micro-bar after snip (Pin, Copy text, Annotate, Show in folder)"),
}
DEFAULTS = {k: spec.default for k, spec in KEYS.items()}

_SETTINGS = {"mtime": None, "values": dict(DEFAULTS)}


def load_settings():
    """Current settings (file re-read only when it changed). A broken file or
    a bad value falls back to the default for that key, never a crash."""
    try:
        mtime = os.stat(CONFIG).st_mtime_ns
    except OSError:
        mtime = None
    if mtime != _SETTINGS["mtime"]:
        vals = dict(DEFAULTS)
        if mtime is not None:
            data, err = config.read_checked(CONFIG)
            if err:
                log(f"settings: cannot read {err}")
            for k, v in data.items():
                try:
                    vals[k] = hooks.parse(KEYS, k, v)
                except ValueError as e:
                    log(f"settings: ignored {k}: {e}")
        _SETTINGS.update(mtime=mtime, values=vals)
    return _SETTINGS["values"]


def setting(key):
    return load_settings()[key]


def save_dir():
    return os.environ.get("SNIP_DIR") or os.path.expanduser(setting("save_dir"))   # env: tests


def write_setting(key, value):
    """Store one checked value; a value equal to the default is removed from the file."""
    if value == DEFAULTS[key]:
        config.merge_write(CONFIG, {}, remove=[key], replace_broken=True)
    else:
        config.merge_write(CONFIG, {key: value}, replace_broken=True)
    _SETTINGS["mtime"] = -1                  # re-read at the next use


def _watcher_pids():
    pids = []
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                with open(f"/proc/{d}/comm") as f:
                    if f.read().strip() == "snip-print-watc" and os.stat(f"/proc/{d}").st_uid == os.getuid():
                        pids.append(int(d))
            except OSError:
                pass
    return pids


def status_extra():
    """Fields of `snip --status` besides running / pid / settings, daemon or not.
    theme: the editor window follows the shell-wide app mode (theme-mode.md); the
    selection overlay, countdown and toasts stay dark by design."""
    from nfua_common import theme
    d = {"watcher_pids": _watcher_pids(), "socket": SOCK, "config": CONFIG,
         "config_exists": os.path.exists(CONFIG), "save_dir_effective": save_dir()}
    d.update(theme.status_fields("apps", has_light=True))
    return d


# Editor window colours, one value per mode (the rest comes from the library's table
# through qmode.palette). "canvas" is the grey around the snip (a classic snipping editor's).
EDITOR_COLOURS = {"dark": {"canvas": "#505050"}, "light": {"canvas": "#d4d4d4"}}


def _daemon_env(pid):
    """The environment of the running daemon (pid from its STATUS), cleaned, or None when it cannot
    be read, belongs to another display or carries agent-session markers."""
    from nfua_common import automation, restart
    if not isinstance(pid, int) or pid <= 0:
        return None
    env = restart.proc_env(pid)
    if not env or automation.in_environ(env):
        return None
    if re.sub(r"(:\d+)\.\d+$", r"\1", env.get("DISPLAY", "")).replace("/", "_") != DISPLAY_TAG:
        return None
    return restart.clean_env(env, drop_prefixes=("SNIP_READY_FILE", "SNIP_LAUNCHER"))


# The resident daemon's fixed unit (shell table notes/briefs/fixed-unit-names.md); old name it replaces.
UNIT = "nfua-snip"
UNIT_DESCRIPTION = "Screenshot tool (Print, Win+Shift+S)"
OLD_UNITS = ("snip-daemon",)


def _stop_old_units(restart, env):
    """Stop + reset the old unit names (a daemon still running under one of them included)."""
    for u in OLD_UNITS:
        try:
            restart.stop_unit(u, env=env, settle=1.0)
        except Exception:         # never let a leftover block the new start
            pass


def restart_daemon():
    """snip --restart: the resident daemon again as the user unit nfua-snip. The environment is
    the running daemon's own (/proc/<pid>/environ), else the desktop session's (nfua_common.restart:
    xfce4-session / xfsettingsd / xfwm4); never ours from an agent session, never an agent marker.
    The new daemon's environment is checked afterwards. Refused while a snip is open."""
    import json
    from nfua_common import restart
    reply = instance.ask(SOCK, "STATUS")
    try:
        st = json.loads(reply) if reply else {}
    except ValueError:
        st = {}
    busy = [k for k in ("overlay_open", "editor_open", "countdown") if st.get(k)]
    if busy:
        print(f"snip: not restarted, a snip is open ({', '.join(busy)}); try again when it is closed",
              file=sys.stderr)
        return 1
    env = _daemon_env(st.get("pid"))
    donor = f"the running daemon (pid {st.get('pid')})"
    if env is None:
        env, donor = restart.session_env(drop_prefixes=("SNIP_READY_FILE", "SNIP_LAUNCHER"))
    if env is None:
        print("snip: no desktop session found to take the environment from", file=sys.stderr)
        return 1
    env = restart.clean_env(env)            # once more: no agent markers travel, whatever the donor
    ok, detail = restart.restart([sys.executable, os.path.abspath(__file__), "--daemon"], UNIT,
                                 quit=lambda: instance.ask(SOCK, "QUIT"),
                                 alive=lambda: instance.ask(SOCK, instance.PING) is not None,
                                 env=env, description=UNIT_DESCRIPTION)
    _stop_old_units(restart, env)           # an old snip-daemon unit left over (its daemon quit above)
    if ok:                                  # check what really runs now
        try:
            pid = json.loads(instance.ask(SOCK, "STATUS") or "{}").get("pid")
        except ValueError:
            pid = None
        penv = restart.proc_env(pid) if isinstance(pid, int) else None
        bad = restart.agent_env_vars(penv or {})
        if bad:
            ok, detail = False, f"the new daemon (pid {pid}) carries {len(bad)} agent-session variables ({', '.join(bad[:3])}...)"
    print(f"snip: {'restarted' if ok else 'restart failed'}: {detail}; environment from {donor}",
          file=None if ok else sys.stderr)
    return 0 if ok else 1


def start_daemon_unit():
    """snip --start-daemon (autostart, and the first snip without a daemon): the resident daemon as
    the user unit nfua-snip, unless one already answers. Environment: this process's (the session's,
    when autostart runs it), or the desktop session's when the caller is an agent session; no markers."""
    from nfua_common import automation, restart
    if instance.ask(SOCK, instance.PING) is not None:
        print("snip: the daemon is already running")
        return 0
    env, donor = restart.clean_env(os.environ, drop_prefixes=("SNIP_READY_FILE", "SNIP_LAUNCHER")), "this session"
    if automation.in_environ(os.environ):
        env, donor = restart.session_env(drop_prefixes=("SNIP_READY_FILE", "SNIP_LAUNCHER"))
        if env is None:
            print("snip: no desktop session found to take the environment from", file=sys.stderr)
            return 1
        env = restart.clean_env(env)
    _stop_old_units(restart, env)
    ok, detail = restart.start_unit([sys.executable, os.path.abspath(__file__), "--daemon"], UNIT, env=env,
                                    description=UNIT_DESCRIPTION)
    if ok and not restart.wait_until(lambda: instance.ask(SOCK, instance.PING) is not None, 10.0):
        ok, detail = False, "started (%s) but not answering" % detail
    print(f"snip: {'daemon started' if ok else 'daemon not started'}: {detail}; environment from {donor}",
          file=None if ok else sys.stderr)
    return 0 if ok else 1


def log(msg):
    try:
        if os.path.getsize(LOG) > 1_000_000:
            os.replace(LOG, LOG + ".old")
    except OSError:
        pass
    try:
        with open(LOG, "a") as f:
            ms = f".{int(time.time() * 1000) % 1000:03d}" if os.environ.get("SNIP_LOG_MS") else ""
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}{ms} [{os.getpid()} {LAUNCHER}] {msg}\n")
    except OSError:
        pass


def touch(path):
    try:
        open(path, "a").close()
        os.utime(path)
    except OSError:
        pass


def _session_locked(lw=None):
    if os.environ.get("SNIP_TEST") == "1" and "SNIP_LOCKED" in os.environ:
        return lockwatch.is_session_locked(
            override_var="SNIP_LOCKED", allow_test_override=True
        )
    if lw is not None and lw.locked:
        return True
    return lockwatch.is_session_locked()


if __name__ == "__main__" and sys.argv[1:2] == ["--restart"]:
    sys.exit(restart_daemon())
if __name__ == "__main__" and sys.argv[1:2] == ["--start-daemon"]:
    sys.exit(start_daemon_unit())
if __name__ == "__main__":       # --status / --get / --set: no Qt, no lock, a few ms
    _rc = hooks.run_hooks(sys.argv[1:], "snip", KEYS, SOCK, load_settings, write=write_setting,
                          stopped=status_extra, strict=True)
    if _rc is not None:
        sys.exit(_rc)


HELP = """usage: snip                    the snipping overlay (drag / middle-click / right-drag)
       snip --pick-color     zoomed screen color picker (click copies #RRGGBB, right-click toggles rgb/hsl)
       snip --bar            snip with post-capture micro-bar (Pin, OCR, Annotate, Show in folder)
       snip --full [--at X,Y | --monitor NAME] --output FILE
                             the whole monitor, at once, as a PNG: no overlay, no editor, no
                             countdown, nothing on the clipboard, nothing in Screenshots (unless
                             FILE is there). X,Y are real (physical) root-window pixels, as
                             xdotool / xwininfo report them; the monitor holding that point is
                             taken (the nearest one if none holds it). Without --at / --monitor:
                             the monitor under the pointer. FILE is written atomically, its
                             folders made; prints FILE's absolute path. Exit 0, or 1 with one
                             line on stderr (no display, unknown monitor, unwritable path);
                             2 = usage. Served by the daemon when it runs, else one-shot.
       snip --daemon         resident mode (autostart)
       snip --restart        restart the daemon (the user unit nfua-snip, "Screenshot tool (Print,
                             Win+Shift+S)"; the old snip-daemon unit is stopped)
       snip --start-daemon   start the daemon as that unit unless one answers (autostart)
       snip --status | --get KEY | --set KEY VALUE   settings (see README)
       snip --help"""
FULL = None             # --full: (at "X,Y" or None, monitor name or None, absolute output path)
PICK_COLOR = __name__ == "__main__" and "--pick-color" in sys.argv[1:]
FORCE_BAR = __name__ == "__main__" and "--bar" in sys.argv[1:]


def parse_full(args):
    """snip --full [--at X,Y] [--monitor NAME] --output FILE  ->  FULL tuple; usage errors exit 2."""
    at = name = out = None
    i = 0
    try:
        while i < len(args):
            a = args[i]
            if a == "--full":
                pass
            elif a in ("--at", "--monitor", "--output"):
                i += 1
                v = args[i]
                if a == "--at":
                    if not re.fullmatch(r"-?\d+,-?\d+", v):
                        raise ValueError(f"--at wants X,Y (real pixels), got {v!r}")
                    at = v
                elif a == "--monitor":
                    name = v
                else:
                    out = v
            elif a.startswith(("--at=", "--monitor=", "--output=")):
                k, v = a.split("=", 1)
                args = args[:i] + [k, v] + args[i + 1:]
                continue
            else:
                raise ValueError(f"unknown option {a!r}")
            i += 1
        if not out:
            raise ValueError("--output FILE is needed")
        if at and name:
            raise ValueError("--at and --monitor exclude each other")
    except IndexError:
        sys.stderr.write(f"snip: {args[-1]} needs a value\n")
        sys.exit(2)
    except ValueError as e:
        sys.stderr.write(f"snip: {e}\n")
        sys.exit(2)
    return at, name, os.path.abspath(os.path.expanduser(out))


def full_via_daemon(full):
    """Ask the resident snip for the grab. Exit code, or None = no daemon (or one without
    --full yet): run one-shot."""
    from urllib.parse import quote
    at, name, out = full
    reply = instance.ask(SOCK, f"full {at or '-'} {quote(name, safe='') if name else '-'} {quote(out, safe='/')}",
                         timeout=20, connect_timeout=0.3)
    if reply is None or reply.startswith("ERR unknown command"):
        return None
    if reply.startswith("ok "):
        print(reply[3:])
        return 0
    sys.stderr.write("snip: " + (reply[4:] if reply.startswith("ERR ") else reply or "no answer from the daemon") + "\n")
    return 1


if __name__ == "__main__" and sys.argv[1:2] in (["-h"], ["--help"]):
    print(HELP)
    sys.exit(0)
if __name__ == "__main__" and "--full" in sys.argv[1:]:
    FULL = parse_full(sys.argv[1:])
    if not NO_DAEMON:
        _rc = full_via_daemon(FULL)
        if _rc is not None:
            sys.exit(_rc)


def lost_lock():
    """Another snip is already up: one Print press can start two (a desktop
    shortcut and the watcher), the first one wins. A launcher waiting on SNIP_READY_FILE (the
    start menu) still gets its signal once the running snip has painted."""
    ready = os.environ.get("SNIP_READY_FILE")
    if ready:
        start = time.time()
        while time.time() - start < 3:
            try:
                if os.path.getmtime(PAINTED) >= start - 2:
                    break
            except OSError:
                pass
            time.sleep(0.05)
        touch(ready)
    log("another snip is already open, this start ignored")
    sys.exit(0)


def ask_daemon():
    """Hand this press to the resident snip. Returns once its overlay is
    painted (the start menu drops its frozen frame when we exit). False = no
    daemon answered, run on our own."""
    verb = "pickcolor" if PICK_COLOR else ("snipbar" if FORCE_BAR else "snip")
    reply = instance.ask(SOCK, f"{verb} {LAUNCHER} {os.environ.get('SNIP_READY_FILE') or '-'}",
                         timeout=3, connect_timeout=0.3)
    if reply is None:                # nobody listens
        return False
    if reply.startswith("ERR locked"):
        log("daemon refused press: session locked")
        return True
    if not reply.startswith("ok"):
        log("daemon did not answer, running on my own")
        return False
    return True


def start_daemon_later():
    """No daemon was running: start one for the next press, after this snip
    has loaded (so the two don't compete for the CPU now)."""
    import subprocess
    from nfua_common import restart
    env = restart.clean_env(os.environ, drop_prefixes=("SNIP_READY_FILE", "SNIP_LAUNCHER"))   # no agent markers
    # setsid -f forks and returns at once: nothing left for us to reap (a plain
    # Popen would stay a zombie, and a ResourceWarning, once it exits)
    subprocess.run(["setsid", "-f", "sh", "-c", 'sleep 4; exec "$0" "$1" --start-daemon', sys.executable,
                    os.path.abspath(__file__)], env=env,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    if DAEMON_MODE:             # one daemon per display
        LOCK_FD = instance.lock(path=os.path.join(RUNTIME, f"snip{DISPLAY_TAG}.daemon.lock"))
        if LOCK_FD is None:
            sys.exit(0)
    elif FULL is not None:      # one-shot --full: no overlay, so no snip lock and no daemon start
        LOCK_FD = None
    else:
        if not NO_DAEMON and ask_daemon():
            sys.exit(0)
        # one snip at a time per display; before importing Qt: a duplicate costs ~20 ms
        LOCK_FD = instance.lock(path=os.path.join(RUNTIME, f"snip{DISPLAY_TAG}.lock"))
        if LOCK_FD is None:
            lost_lock()
        if not NO_DAEMON:
            start_daemon_later()

# Memory (2026-11-13): a 4K frame is 3840x2160x4 = 33.2 MB, just under glibc's
# 32 MiB ceiling for its self-raising mmap threshold, so after the first freed
# frame every later one landed in the brk heap / per-thread arenas and freed
# frames stayed mapped: the resident daemon reached 641 MB RssAnon after ~70
# snips, while malloc_trim(0) gave back 520 MB (no Python leak). A fixed
# threshold keeps big buffers in mmap (returned to the system at free), and
# _malloc_trim() after each snip hands back the rest.
def _libc():
    try:
        import ctypes
        return ctypes.CDLL("libc.so.6")
    except OSError:
        return None


_LIBC = _libc()
if _LIBC is not None and os.environ.get("SNIP_NO_MALLOPT") != "1":
    _LIBC.mallopt(-3, 1 << 20)      # M_MMAP_THRESHOLD = 1 MiB, also stops the dynamic raise


def _malloc_trim():
    if _LIBC is not None:
        _LIBC.malloc_trim(0)


from PyQt6.QtCore import (QBuffer, QByteArray, QIODevice, QMimeData, QObject, QPointF,  # noqa: E402
                          QRect, QRectF, Qt, QTimer, pyqtSignal)
from PyQt6.QtGui import (QColor, QCursor, QGuiApplication, QImage,  # noqa: E402
                         QKeySequence, QPainter, QPainterPath, QPalette, QPen, QPixmap,
                         QShortcut)
from PyQt6.QtWidgets import (QAbstractButton, QApplication, QButtonGroup,  # noqa: E402
                             QHBoxLayout, QMessageBox, QPushButton,
                             QVBoxLayout, QWidget)

COLORS = [("Red", "#e81123"), ("Yellow", "#ffd800"), ("Green", "#16c60c"),
          ("Blue", "#0063e1"), ("Black", "#000000"), ("White", "#ffffff")]
MARKER_WIDTH = 4        # logical px (8 real pixels at 200 % scale)
DRAG_MIN = 4            # logical px the mouse must move to count as a drag
HOLD_MAX_MS = 12 * 3600 * 1000
QUICK = QColor("#3daee9")   # selection border: plain snip
EDIT = QColor("#ffd800")    # selection border: will open the editor
TEXT = QColor("#16c60c")    # selection border: text recognition


def _record_recent(path):
    """Record a saved snip image in freedesktop recently-used.xbel."""
    if not path or not os.path.isfile(path):
        return False
    try:
        return bool(recent.record(path, app_name="nfua-snip"))
    except Exception:
        return False


def write_new_file(png):
    """Write to <prefix>_YYYYMMDD_HHMMSS_N.png, N counting up through the day."""
    folder, prefix = save_dir(), setting("file_prefix")
    os.makedirs(folder, exist_ok=True)
    now = time.localtime()
    day, stamp = time.strftime("%Y%m%d", now), time.strftime("%Y%m%d_%H%M%S", now)
    pat = re.compile(rf"^{re.escape(prefix)}_{day}_\d{{6}}_(\d+)\.png$")
    n = 1
    for name in os.listdir(folder):
        m = pat.match(name)
        if m:
            n = max(n, int(m.group(1)) + 1)
    while True:
        path = os.path.join(folder, f"{prefix}_{stamp}_{n}.png")
        try:
            f = open(path, "xb")
        except FileExistsError:
            n += 1
            continue
        try:                    # disk full etc.: never leave a truncated PNG behind
            with f:
                f.write(png)
            _record_recent(path)
            return path
        except OSError:
            try:
                os.unlink(path)
            except OSError:
                pass
            raise


def _clean_launch_env():
    from nfua_common import restart
    return restart.clean_env(os.environ, drop_prefixes=("SNIP_READY_FILE", "SNIP_LAUNCHER"))


def show_in_folder(path):
    """Open the folder containing `path` with the file selected where supported."""
    import shutil
    import subprocess
    from urllib.parse import quote
    env = _clean_launch_env()
    quiet = dict(env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if path and os.path.exists(path) and shutil.which("gdbus"):
        uri = "file://" + quote(os.path.abspath(path))
        cmd = ["gdbus", "call", "--session", "--dest", "org.freedesktop.FileManager1",
               "--object-path", "/org/freedesktop/FileManager1",
               "--method", "org.freedesktop.FileManager1.ShowItems", f"['{uri}']", ""]
        try:
            subprocess.run(["setsid", "-f", *cmd], timeout=5, **quiet)
            log(f"show in folder: {path}")
            return
        except (OSError, subprocess.SubprocessError) as e:
            log(f"show in folder gdbus failed: {e}")
    folder = os.path.dirname(os.path.abspath(path)) if path else save_dir()
    try:
        subprocess.run(["setsid", "-f", "xdg-open", folder], timeout=5, **quiet)
        log(f"open folder: {folder}")
    except (OSError, subprocess.SubprocessError) as e:
        log(f"could not open folder: {e}")


def open_in_paint_app(path):
    """Start Paint on the saved snip as its own systemd user service: started
    from the resident daemon, a plain child would live in the daemon's cgroup
    and be killed (unsaved edits too) whenever the daemon is stopped or
    restarted. Falls back to a detached child if systemd-run isn't usable."""
    import shutil
    import subprocess
    from nfua_common import apps
    # Paint by its command (new name first: nfua-paint, then the plain `paint`), else its folder by the library
    exe = apps.command("nfua-paint") or shutil.which("paint")
    folder = apps.folder("nfua-paint") or os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "nfua-paint")
    cmd = [exe] if exe else [sys.executable, os.path.join(folder, "paint.py")]
    env = _clean_launch_env()
    quiet = dict(env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    run = shutil.which("systemd-run")
    # systemd-run can print "Failed to connect to user scope bus" and still exit 0,
    # so only use it when the user manager's socket is there, and check its output
    if run and os.path.exists(os.path.join(RUNTIME, "systemd", "private")):
        pass_env = [f"--setenv={k}={env[k]}" for k in ("DISPLAY", "XAUTHORITY", "QT_SCREEN_SCALE_FACTORS",
                                                        "QT_SCALE_FACTOR", "QT_QPA_PLATFORM") if k in env]
        try:
            r = subprocess.run([run, "--user", "--collect", *pass_env, "--", *cmd, path], timeout=5,
                               env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
            msg = " ".join(r.stderr.split())[:200]
            if r.returncode == 0 and "Failed" not in msg:
                log(f"opened in Paint ({msg}): {path}")
                return
            log(f"systemd-run failed ({msg}), starting Paint directly")
        except (OSError, subprocess.SubprocessError) as e:
            log(f"systemd-run failed ({e}), starting Paint directly")
    try:                    # setsid -f: detached and nothing to reap (no zombie in the daemon)
        subprocess.run(["setsid", "-f", *cmd, path], timeout=5, **quiet)
        log(f"opened in Paint (detached): {path}")
    except (OSError, subprocess.SubprocessError) as e:
        log(f"could not start Paint: {e}")


class SnipMime(QMimeData):
    """Clipboard data whose PNG is encoded once, on first need."""

    def __init__(self, img):
        super().__init__()
        self.img = img
        self._png = None
        self.setImageData(img)

    def png(self):
        if self._png is None:
            buf = QBuffer()
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            # quality 80 = zlib level 1: a busy 4K screen in ~0.4 s instead
            # of 2.6 s at the default, for ~15 % bigger files
            self.img.save(buf, "PNG", setting("png_quality"))
            self._png = bytes(buf.data())
        return self._png

    def formats(self):
        return ["image/png"] + [f for f in super().formats() if f != "image/png"]

    def hasFormat(self, fmt):
        return fmt == "image/png" or super().hasFormat(fmt)

    def retrieveData(self, fmt, kind):
        if fmt == "image/png":
            return QByteArray(self.png())
        return super().retrieveData(fmt, kind)


_X_ERR_HANDLER = None


class XPointer:
    """XQueryPointer on our own Xlib connection: where the mouse is and which
    buttons are down, even while another app holds the pointer grab."""

    def __init__(self):
        import ctypes
        import ctypes.util
        c = ctypes
        x = c.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        global _X_ERR_HANDLER
        err_cb_type = c.CFUNCTYPE(c.c_int, c.c_void_p, c.c_void_p)
        if _X_ERR_HANDLER is None:
            _X_ERR_HANDLER = err_cb_type(lambda _dpy, _ev: 0)
        self._x_err_handler = _X_ERR_HANDLER
        x.XSetErrorHandler.argtypes = [err_cb_type]
        x.XSetErrorHandler.restype = c.c_void_p
        x.XSetErrorHandler(self._x_err_handler)
        x.XOpenDisplay.restype = c.c_void_p
        x.XOpenDisplay.argtypes = [c.c_char_p]
        x.XDefaultRootWindow.restype = c.c_ulong
        x.XDefaultRootWindow.argtypes = [c.c_void_p]
        x.XQueryPointer.argtypes = [c.c_void_p, c.c_ulong] + [c.POINTER(c.c_ulong)] * 2 + \
            [c.POINTER(c.c_int)] * 4 + [c.POINTER(c.c_uint)]
        self.c, self.x = c, x
        self.d = x.XOpenDisplay(None)
        self.root = x.XDefaultRootWindow(self.d) if self.d else 0

    KEYSYMS = {"esc": 0xff1b, "w": 0x77, "t": 0x74, "c": 0x63, "b": 0x62, "3": 0x33, "5": 0x35, "9": 0x39}

    def keys_down(self):
        """Names of the overlay's keys that are physically down right now
        (XQueryKeymap: works while another app holds the keyboard, and by key
        position, so W and T also work on the Ukrainian layout)."""
        c = self.c
        if not self.d:
            return set()
        if not hasattr(self, "keycodes"):
            self.x.XKeysymToKeycode.argtypes = [c.c_void_p, c.c_ulong]
            self.x.XKeysymToKeycode.restype = c.c_ubyte
            self.x.XQueryKeymap.argtypes = [c.c_void_p, c.c_char * 32]
            # a layout without Latin letters (Ukrainian only) has no "w" keysym:
            # fall back to the standard PC (evdev) key positions
            std = {"esc": 9, "w": 25, "t": 28, "c": 54, "b": 56, "3": 12, "5": 14, "9": 18}
            self.keycodes = {n: self.x.XKeysymToKeycode(self.d, ks) or std[n] for n, ks in self.KEYSYMS.items()}
        buf = (c.c_char * 32)()
        self.x.XQueryKeymap(self.d, buf)
        raw = buf.raw
        return {n for n, kc in self.keycodes.items() if kc and raw[kc >> 3] & (1 << (kc & 7))}

    def root_size(self):
        """(width, height) of the root window in real pixels, or None."""
        if not self.d:
            return None
        self.x.XDisplayWidth.argtypes = self.x.XDisplayHeight.argtypes = [self.c.c_void_p, self.c.c_int]
        return self.x.XDisplayWidth(self.d, 0), self.x.XDisplayHeight(self.d, 0)

    def grab_root(self):
        """The whole root window in real pixels as a QImage (RGB32), or None. Used when the
        monitors have different scale factors: Qt's grab rectangle is scaled by ONE screen's
        factor, which does not describe a desktop of mixed monitors."""
        c, x = self.c, self.x
        size = self.root_size()
        if not size:
            return None

        class XImage(c.Structure):
            _fields_ = [("width", c.c_int), ("height", c.c_int), ("xoffset", c.c_int), ("format", c.c_int),
                        ("data", c.c_void_p), ("byte_order", c.c_int), ("bitmap_unit", c.c_int),
                        ("bitmap_bit_order", c.c_int), ("bitmap_pad", c.c_int), ("depth", c.c_int),
                        ("bytes_per_line", c.c_int), ("bits_per_pixel", c.c_int)]
        x.XGetImage.restype = c.POINTER(XImage)
        x.XGetImage.argtypes = [c.c_void_p, c.c_ulong, c.c_int, c.c_int, c.c_uint, c.c_uint, c.c_ulong, c.c_int]
        x.XDestroyImage.argtypes = [c.POINTER(XImage)]
        im = x.XGetImage(self.d, self.root, 0, 0, size[0], size[1], 0xFFFFFFFF, 2)   # ZPixmap
        if not im:
            return None
        try:
            i = im.contents
            if i.bits_per_pixel != 32 or i.byte_order != 0:      # 24/32-bit TrueColor, LSBFirst
                return None
            buf = c.string_at(i.data, i.bytes_per_line * i.height)
            return QImage(buf, i.width, i.height, i.bytes_per_line, QImage.Format.Format_RGB32).copy()
        finally:
            x.XDestroyImage(im)          # a macro in Xlib.h; libX11 exports the function too

    def geometry(self, wid):
        """(x, y, w, h) of a window in real pixels (relative to its parent), or None."""
        c, x = self.c, self.x
        x.XGetGeometry.argtypes = [c.c_void_p, c.c_ulong, c.POINTER(c.c_ulong)] + \
            [c.POINTER(c.c_int)] * 2 + [c.POINTER(c.c_uint)] * 4
        r = c.c_ulong()
        gx, gy = c.c_int(), c.c_int()
        gw, gh, b, d = c.c_uint(), c.c_uint(), c.c_uint(), c.c_uint()
        if not self.d or not x.XGetGeometry(self.d, wid, c.byref(r), c.byref(gx), c.byref(gy), c.byref(gw),
                                            c.byref(gh), c.byref(b), c.byref(d)):
            return None
        return gx.value, gy.value, gw.value, gh.value

    def move_resize(self, wid, gx, gy, gw, gh):
        """Place our own override-redirect window exactly, in real pixels."""
        c, x = self.c, self.x
        x.XMoveResizeWindow.argtypes = [c.c_void_p, c.c_ulong, c.c_int, c.c_int, c.c_uint, c.c_uint]
        x.XSync.argtypes = [c.c_void_p, c.c_int]
        x.XMoveResizeWindow(self.d, wid, gx, gy, gw, gh)
        x.XSync(self.d, 0)

    def query(self):
        """((x, y) in real pixels on the root window, button mask) or None."""
        if not self.d:
            return None
        c = self.c
        r, ch = c.c_ulong(), c.c_ulong()
        rx, ry, wx, wy = c.c_int(), c.c_int(), c.c_int(), c.c_int()
        mask = c.c_uint()
        if not self.x.XQueryPointer(self.d, self.root, c.byref(r), c.byref(ch), c.byref(rx),
                                    c.byref(ry), c.byref(wx), c.byref(wy), c.byref(mask)):
            return None
        return (rx.value, ry.value), mask.value


def window_rects(skip=()):
    """Top-level windows as (x, y, w, h) in real pixels, topmost first: the
    window manager's frame windows, so the title bar is included and the
    compositor's shadow is not. Popups (menus, the Action Center, Search, the
    start menu: override-redirect) count too; `skip` = our own window ids."""
    import ctypes
    c = ctypes
    xp = xpointer()
    if xp is None:
        return []
    x = xp.x

    class Attr(c.Structure):
        _fields_ = [("x", c.c_int), ("y", c.c_int), ("width", c.c_int), ("height", c.c_int),
                    ("border_width", c.c_int), ("depth", c.c_int), ("visual", c.c_void_p),
                    ("root", c.c_ulong), ("klass", c.c_int), ("bit_gravity", c.c_int),
                    ("win_gravity", c.c_int), ("backing_store", c.c_int),
                    ("backing_planes", c.c_ulong), ("backing_pixel", c.c_ulong),
                    ("save_under", c.c_int), ("colormap", c.c_ulong), ("map_installed", c.c_int),
                    ("map_state", c.c_int), ("all_event_masks", c.c_long),
                    ("your_event_mask", c.c_long), ("do_not_propagate_mask", c.c_long),
                    ("override_redirect", c.c_int), ("screen", c.c_void_p)]
    x.XQueryTree.argtypes = [c.c_void_p, c.c_ulong, c.POINTER(c.c_ulong), c.POINTER(c.c_ulong),
                             c.POINTER(c.POINTER(c.c_ulong)), c.POINTER(c.c_uint)]
    x.XGetWindowAttributes.argtypes = [c.c_void_p, c.c_ulong, c.POINTER(Attr)]
    x.XFree.argtypes = [c.c_void_p]
    root, parent = c.c_ulong(), c.c_ulong()
    kids, n = c.POINTER(c.c_ulong)(), c.c_uint()
    if not x.XQueryTree(xp.d, xp.root, c.byref(root), c.byref(parent), c.byref(kids), c.byref(n)):
        return []
    out = []
    for i in range(n.value):                # bottom to top
        a = Attr()
        if not x.XGetWindowAttributes(xp.d, kids[i], c.byref(a)):
            continue
        if kids[i] in skip or a.map_state != 2 or a.klass != 1 or a.width < 24 or a.height < 24:
            continue                        # IsViewable, InputOutput only
        out.append((a.x, a.y, a.width + 2 * a.border_width, a.height + 2 * a.border_width))
    if n.value:
        x.XFree(kids)
    return out[::-1]


OCR_LANGS = None


def ocr_langs():
    """'eng+ukr' when both are installed (checked only when OCR is used; cached
    once Ukrainian is there)."""
    global OCR_LANGS
    if setting("ocr_langs") != "auto":
        return setting("ocr_langs")
    if OCR_LANGS is None:
        import shutil
        import subprocess
        have = []
        if shutil.which("tesseract"):
            try:
                r = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=5)
                have = r.stdout.split()
            except (subprocess.TimeoutExpired, OSError) as e:
                log(f"OCR: tesseract --list-langs failed: {e}")
        langs = "+".join(lang for lang in ("eng", "ukr") if lang in have)
        if "ukr" not in langs:      # not cached: a later install is picked up without a restart
            return langs
        OCR_LANGS = langs
    return OCR_LANGS


def ocr_input(img):
    """PNG bytes for tesseract: grey, light background (screens are often dark),
    small text scaled up 2x (tesseract wants ~20+ px letters)."""
    g = img.convertToFormat(QImage.Format.Format_Grayscale8)
    w, h = g.width(), g.height()
    step = max(1, (w * h) // 40000)        # mean brightness from a sample
    ptr = g.constBits()
    ptr.setsize(g.sizeInBytes())
    data = bytes(ptr)
    bpl = g.bytesPerLine()
    sample = [data[(i * 7919) % h * bpl + (i * 104729) % w] for i in range(0, w * h, step)][:40000]
    if sample and sum(sample) / len(sample) < 128:
        g.invertPixels()
    if h < 600:
        g = g.scaled(w * 2, h * 2, Qt.AspectRatioMode.IgnoreAspectRatio,
                     Qt.TransformationMode.SmoothTransformation)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    g.save(buf, "PNG", 90)
    return bytes(buf.data())


class Toast(QWidget):
    """A short note near the pointer ("Text copied"). It keeps itself alive until it ends: callers
    do not hold it, and PyQt holds a timer's bound method only weakly, so a toast nobody referred
    to was deleted at once, never shown, and its `done` (the one-shot's quit after "No text found"
    or a failed OCR) never ran."""
    LIVE = set()

    def __init__(self, text, ms=1800, done=None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.X11BypassWindowManagerHint | Qt.WindowType.Tool)
        self.text, self.done = text, done
        fm = self.fontMetrics()
        pad = fm.height() // 2
        self.resize(fm.horizontalAdvance(text) + 4 * pad, fm.height() + 2 * pad)
        pos = QCursor.pos()
        scr = (QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()).geometry()
        self.move(min(pos.x() + 16, scr.right() - self.width()), min(pos.y() + 16, scr.bottom() - self.height()))
        self.show()
        Toast.LIVE.add(self)
        QTimer.singleShot(ms, self._end)

    def _end(self):
        Toast.LIVE.discard(self)
        self.hide()
        self.deleteLater()
        if self.done:
            self.done()

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(32, 32, 32))
        p.setPen(QColor(90, 90, 90))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        p.setPen(QColor("white"))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text)


class Countdown(QWidget):
    """Delay timer in the top-right corner; hidden before the screen is grabbed.
    Click it to shoot at once."""

    def __init__(self, seconds, fire):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.X11BypassWindowManagerHint | Qt.WindowType.Tool)
        self.left, self.fire = seconds, fire
        fm = self.fontMetrics()
        self.resize(fm.height() * 5, fm.height() * 2)
        scr = QGuiApplication.primaryScreen().geometry()
        self.move(scr.right() - self.width() - fm.height(), scr.top() + fm.height())
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(1000)
        self.show()

    def _tick(self):
        self.left -= 1
        if self.left <= 0:
            self.now()
        else:
            self.update()

    def now(self):
        if self.fire is None:
            return
        fire, self.fire = self.fire, None
        self.timer.stop()
        self.hide()
        self.deleteLater()
        QGuiApplication.sync()
        QTimer.singleShot(150, fire)        # the countdown is off screen before the grab

    def mousePressEvent(self, e):
        self.now()

    def cancel(self):
        self.fire = None
        self.timer.stop()
        self.hide()
        self.deleteLater()

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(32, 32, 32))
        p.setPen(QColor("#3daee9"))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        p.setPen(QColor("white"))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, f"Snip in {self.left} s")


XPTR = None


def xpointer():
    global XPTR
    if XPTR is None:
        try:
            XPTR = XPointer()
        except OSError:
            XPTR = False
    return XPTR or None


def mixed_screens():
    """True when Qt's screens do not share one plain scale: two or more monitors and any of them
    scaled. Qt keeps each screen's top-left corner in real pixels and divides only its size, so
    the logical desktop then has gaps / overlaps and one grab rectangle or window geometry cannot
    describe it. One monitor (this PC), or every monitor at 100 %: False, the plain path."""
    ss = QGuiApplication.screens()
    return len(ss) > 1 and any(abs(sc.devicePixelRatio() - 1.0) > 1e-6 for sc in ss)


def logical_rect_for(gx, gy, gw, gh):
    """(screen, logical QRect) whose real-pixel rectangle is exactly (gx, gy, gw, gh): Qt maps a
    window by the factor f and top-left corner O (real px) of the screen it is on:
    real = O + (logical - O) * f. The screen is the one holding the rectangle's centre (that is
    the one Qt picks); none (a gap in an L-shaped layout): the primary."""
    cx, cy = gx + gw / 2, gy + gh / 2
    pick = None
    for sc in QGuiApplication.screens():
        g, f = sc.geometry(), sc.devicePixelRatio()
        if g.x() <= cx < g.x() + g.width() * f and g.y() <= cy < g.y() + g.height() * f:
            pick = sc
            break
    sc = pick or QGuiApplication.primaryScreen()
    g, f = sc.geometry(), sc.devicePixelRatio()
    ox, oy = g.x(), g.y()
    return sc, QRect(round(ox + (gx - ox) / f), round(oy + (gy - oy) / f), round(gw / f), round(gh / f))


def list_monitors():
    """[(name, x, y, w, h)] in real pixels (RandR monitors), [] if xrandr has none."""
    import subprocess
    try:
        out = subprocess.run(["xrandr", "--listmonitors"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    mons = []
    for line in out.splitlines():
        m = re.match(r"\s*\d+:\s+[+*]*(\S+)\s+(\d+)/\d+x(\d+)/\d+\+(-?\d+)\+(-?\d+)", line)
        if m:
            mons.append((m.group(1), int(m.group(4)), int(m.group(5)), int(m.group(2)), int(m.group(3))))
    return mons


def full_shot(at, name, out):
    """snip --full: grab the monitor (the same whole-desktop grab as the overlay's middle-click,
    cropped), write it atomically to out. Returns (True, path) or (False, reason)."""
    xp = xpointer()
    root = xp.root_size() if xp else None
    if not root:
        return False, f"cannot open display {os.environ.get('DISPLAY')!r}"
    mons = list_monitors() or [("screen", 0, 0, root[0], root[1])]
    if name:
        mon = next((m for m in mons if m[0] == name), None)
        if mon is None:
            return False, f"no monitor named {name!r} (there are: {', '.join(m[0] for m in mons)})"
    else:
        if at:
            px, py = (int(v) for v in at.split(","))
        else:
            q = xp.query()
            px, py = q[0] if q else (mons[0][1], mons[0][2])

        def dist(m):            # 0 inside; else how far outside (the nearest monitor wins)
            dx = max(m[1] - px, 0, px - (m[1] + m[3] - 1))
            dy = max(m[2] - py, 0, py - (m[2] + m[4] - 1))
            return dx * dx + dy * dy
        mon = min(mons, key=dist)
    if mixed_screens():
        img = xp.grab_root()
        if img is None:
            return False, "screen grab failed"
    else:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return False, "no screen"
        geo = screen.virtualGeometry()
        shot = screen.grabWindow(0, geo.x(), geo.y(), geo.width(), geo.height())
        if shot.isNull():
            return False, "screen grab failed"
        img = shot.toImage()
        shot = None
    kx, ky = img.width() / root[0], img.height() / root[1]     # 1.0 unless Qt scales oddly
    rect = QRect(round(mon[1] * kx), round(mon[2] * ky), round(mon[3] * kx), round(mon[4] * ky))
    img = img.copy(rect.intersected(img.rect()))
    img.setDevicePixelRatio(1.0)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG", setting("png_quality"))
    data = bytes(buf.data())
    folder = os.path.dirname(out)
    tmp = os.path.join(folder, f".{os.path.basename(out)}.{os.getpid()}.tmp")
    try:
        os.makedirs(folder, exist_ok=True)
        if os.path.isdir(out):
            return False, f"{out} is a folder"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, out)
        _record_recent(out)
    except OSError as e:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return False, f"cannot write {out}: {e.strerror or e}"
    finally:
        _malloc_trim()
    log(f"full: {mon[0]} {img.width()}x{img.height()} -> {out}")
    return True, out


def format_color(c, fmt_idx=0):
    """Format QColor in cycle: 0 = #RRGGBB, 1 = rgb(r, g, b), 2 = hsl(h, s%, l%)."""
    r, g, b = c.red(), c.green(), c.blue()
    idx = fmt_idx % 3
    if idx == 0:
        return f"#{r:02X}{g:02X}{b:02X}"
    if idx == 1:
        return f"rgb({r}, {g}, {b})"
    rf, gf, bf = r / 255.0, g / 255.0, b / 255.0
    mx, mn = max(rf, gf, bf), min(rf, gf, bf)
    l = (mx + mn) / 2.0
    d = mx - mn
    if d == 0:
        h = s = 0.0
    else:
        s = d / (1.0 - abs(2.0 * l - 1.0))
        if mx == rf:
            h = ((gf - bf) / d) % 6.0
        elif mx == gf:
            h = (bf - rf) / d + 2.0
        else:
            h = (rf - gf) / d + 4.0
        h *= 60.0
    return f"hsl({round(h) % 360}, {round(s * 100)}%, {round(l * 100)}%)"


class PinnedWindow(QWidget):
    """Floating always-on-top reference window created by 'Pin on screen'."""

    def __init__(self, host, img, dpr=1.0, rect=None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.host = host
        self.img = QImage(img)
        self.img.setDevicePixelRatio(1.0)
        self.scale_k = 1.0 / max(float(dpr or 1.0), 0.5)
        self._drag_off = None
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle("Snip Pin")
        self.setWindowIcon(app_icon())
        self.setMouseTracking(True)
        self._close_btn = QPushButton("×", self)
        self._close_btn.setToolTip("Close pin (Esc)")
        self._close_btn.setFixedSize(22, 22)
        self._close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_btn.setStyleSheet(
            "QPushButton { background: rgba(24,24,24,190); color: #ffffff; border: 1px solid rgba(255,255,255,90);"
            " border-radius: 11px; font-weight: bold; } QPushButton:hover { background: #c42b1c; }"
        )
        self._close_btn.clicked.connect(self.close)
        QShortcut(QKeySequence("Escape"), self, self.close)
        self._apply_size()
        if rect is not None:
            sc = QGuiApplication.screenAt(rect.center()) or QGuiApplication.primaryScreen()
            avail = sc.availableGeometry()
            x = min(max(int(rect.x() / max(dpr, 1.0)), avail.left()), avail.right() - self.width() + 1)
            y = min(max(int(rect.y() / max(dpr, 1.0)), avail.top()), avail.bottom() - self.height() + 1)
            self.move(x, y)
        else:
            avail = QGuiApplication.primaryScreen().availableGeometry()
            self.move(avail.center().x() - self.width() // 2, avail.center().y() - self.height() // 2)
        if hasattr(self.host, "register_window"):
            self.host.register_window(self)
        self.show()
        self.raise_()

    def _apply_size(self):
        w = max(48, min(1800, round(self.img.width() * self.scale_k)))
        h = max(36, min(1200, round(self.img.height() * self.scale_k)))
        self.setFixedSize(w, h)
        self._close_btn.move(w - 26, 4)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.drawImage(self.rect(), self.img)
        p.setPen(QPen(QColor(61, 174, 233), 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_off = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
        elif e.button() == Qt.MouseButton.RightButton:
            self.close()

    def mouseMoveEvent(self, e):
        if self._drag_off is not None and (e.buttons() & Qt.MouseButton.LeftButton):
            self.move(e.globalPosition().toPoint() - self._drag_off)

    def mouseReleaseEvent(self, e):
        self._drag_off = None

    def wheelEvent(self, e):
        d = e.angleDelta().y()
        if d:
            self.scale_k = min(4.0, max(0.25, self.scale_k * (1.1 if d > 0 else 1.0 / 1.1)))
            self._apply_size()
            self.update()

    def closeEvent(self, e):
        if hasattr(self.host, "unregister_window"):
            self.host.unregister_window(self)
        super().closeEvent(e)


class PostCaptureBar(QWidget):
    """Non-focus-stealing floating micro-bar after capture: Pin, Copy text, Annotate, Show in folder."""

    def __init__(self, snipper, img, dpr, path, rect=None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.snipper = snipper
        self.host = snipper.host
        self.img = QImage(img)
        self.dpr = dpr or 1.0
        self.path = path
        self.rect_px = rect
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowTitle("Snip Actions")

        row = QHBoxLayout(self)
        row.setContentsMargins(8, 6, 8, 6)
        row.setSpacing(6)
        self._btns = []
        for label, tip, cb in (
            ("Pin on screen", "Keep floating always-on-top reference window", self._pin),
            ("Copy text (OCR)", "Recognize and copy text using tesseract", self._ocr),
            ("Annotate", "Open in marker editor", self._annotate),
            ("Show in folder", "Reveal saved screenshot in file manager", self._show_folder),
            ("×", "Dismiss", self.close),
        ):
            b = QPushButton(label)
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(cb)
            row.addWidget(b)
            self._btns.append(b)

        from nfua_common import theme
        from nfua_common.qt import mode as qmode
        m = theme.mode("apps")
        self.setPalette(qmode.palette("apps", m))
        bg = "#262626" if m == "dark" else "#f4f4f4"
        fg = "#ffffff" if m == "dark" else "#1a1a1a"
        bd = "#484848" if m == "dark" else "#c0c0c0"
        hv = "#3a3a3a" if m == "dark" else "#e2e2e2"
        self.setStyleSheet(
            f"PostCaptureBar {{ background: {bg}; border: 1px solid {bd}; border-radius: 6px; }}"
            f"QPushButton {{ background: transparent; color: {fg}; border: 1px solid transparent;"
            f" padding: 4px 8px; border-radius: 4px; }}"
            f"QPushButton:hover {{ background: {hv}; border-color: {bd}; }}"
        )
        self.adjustSize()
        pos = QCursor.pos()
        sc = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        avail = sc.availableGeometry()
        if rect is not None:
            lx = int((rect.x() + rect.width()) / self.dpr) - self.width()
            ly = int((rect.y() + rect.height()) / self.dpr) + 8
        else:
            lx = avail.right() - self.width() - 16
            ly = avail.bottom() - self.height() - 16
        x = min(max(lx, avail.left() + 8), avail.right() - self.width() - 8)
        y = min(max(ly, avail.top() + 8), avail.bottom() - self.height() - 8)
        self.move(x, y)
        self._timer = QTimer(self, singleShot=True, interval=8000, timeout=self.close)
        self._timer.start()
        if hasattr(self.host, "register_window"):
            self.host.register_window(self)
        self.show()

    def enterEvent(self, e):
        self._timer.stop()

    def leaveEvent(self, e):
        self._timer.start(4000)

    def _pin(self):
        self._timer.stop()
        PinnedWindow(self.host, self.img, self.dpr, self.rect_px)
        self.close()

    def _ocr(self):
        self._timer.stop()
        img = self.img
        sn = self.snipper
        self.close()
        sn.ocr(img, keep_open=True)

    def _annotate(self):
        self._timer.stop()
        img, dpr, sn = self.img, self.dpr, self.snipper
        self.close()
        sn.edit(img, dpr)

    def _show_folder(self):
        self._timer.stop()
        p = self.path
        self.close()
        show_in_folder(p)

    def closeEvent(self, e):
        self._timer.stop()
        if hasattr(self.host, "unregister_window"):
            self.host.unregister_window(self)
        super().closeEvent(e)


class Snipper:
    """Runs one snip: overlay -> (editor) -> save + clipboard. The host is the
    daemon or the one-shot process (see Standalone / Daemon)."""

    def __init__(self, host):
        self.host = host
        self.overlay = None
        self.editor = None
        self.mime = None
        self.ready_files = []
        self.painted = False
        self.countdown = None
        self.ocr_proc = None
        self.last_proc = None
        self.last_dpr = 1.0
        self.show_bar = None
        self.cancelled = False

    def start(self, color_mode=False, show_bar=None):
        self.countdown = None
        if self.cancelled or (getattr(self.host, "_is_locked", None) and self.host._is_locked()):
            log("snip start aborted: cancelled or session locked")
            self.host.ended(self)
            return
        if show_bar is not None:
            self.show_bar = show_bar
        screen = QGuiApplication.primaryScreen()
        geo = screen.virtualGeometry()
        self.windows = None                 # listed on the first W (costs Print nothing)
        native = None
        if mixed_screens():
            # monitors at different scales (or several scaled ones): everything in real pixels,
            # one window placed exactly over the whole root (see Overlay.place_native)
            xp = xpointer()
            img = xp.grab_root() if xp else None
            native = xp.root_size() if img is not None else None
            shot = QPixmap.fromImage(img) if img is not None else QPixmap()
            if native:
                log(f"mixed scales: {', '.join(f'{sc.name()} {sc.devicePixelRatio():g}' for sc in QGuiApplication.screens())}"
                    f", root {native[0]}x{native[1]}")
        else:
            shot = screen.grabWindow(0, geo.x(), geo.y(), geo.width(), geo.height())
        if shot.isNull():
            log("screen grab failed")
            self.host.ended(self)
            return
        self.overlay = Overlay(self, shot, geo, native, color_mode=color_mode, bar_after=self.show_bar)
        self.overlay.show()

    def add_ready(self, path):
        if self.painted:
            touch(path)
        else:
            self.ready_files.append(path)

    def on_painted(self):
        self.painted = True
        for p in [PAINTED] + self.ready_files:
            touch(p)
        self.host.painted(self)

    def cancel(self):
        self.overlay = self.editor = None
        self.host.ended(self)

    def delay(self, seconds):
        """Overlay closed: count down, then grab the screen again (menus and
        tooltips opened meanwhile end up in the shot)."""
        self.overlay = None
        if self.cancelled or (getattr(self.host, "_is_locked", None) and self.host._is_locked()):
            log("snip delay aborted: cancelled or session locked")
            self.host.ended(self)
            return
        log(f"delay {seconds} s")
        self.countdown = Countdown(seconds, self.start)

    def shoot_now(self):
        if self.countdown is not None:
            self.countdown.now()

    def ocr(self, img, keep_open=False):
        """Recognise text in img (tesseract, in the background) and put it on
        the clipboard as plain text."""
        from PyQt6.QtCore import QProcess
        if not keep_open:
            self.overlay = None
        langs = ocr_langs()
        if not langs:
            log("OCR: tesseract or its English data missing")
            Toast("Text recognition needs tesseract (not installed)", 2500,
                  None if keep_open else lambda: self.host.ended(self))
            return
        t0 = time.monotonic()
        p = QProcess()
        self.ocr_proc = p
        p.setProgram("tesseract")
        p.setArguments(["stdin", "stdout", "-l", langs, "--psm", "6"])
        try:
            timeout_ms = max(20, int(os.environ.get("SNIP_OCR_TIMEOUT_MS") or 15000))
        except ValueError:
            timeout_ms = 15000
        watchdog = QTimer()
        watchdog.setSingleShot(True)

        def done(code, status, failed=None):
            if self.ocr_proc is not p:
                return                  # already answered (an error, timeout, then finished)
            watchdog.stop()
            watchdog.deleteLater()
            text = "" if failed else bytes(p.readAllStandardOutput()).decode("utf-8", "replace")
            lines = [ln.rstrip() for ln in text.splitlines()]
            while lines and not lines[-1]:
                lines.pop()
            text = "\n".join(lines).strip("\n")
            self.ocr_proc = None
            self.last_proc = p          # freeing it inside its own signal could crash
            ms = (time.monotonic() - t0) * 1000
            end = None
            if text.strip():
                QGuiApplication.clipboard().setText(text)
                log(f"OCR ({langs}): {len(text)} chars in {ms:.0f} ms")
                msg = f"Text copied ({len(text)} characters)"
                if not keep_open:           # hand over now (one-shot: lock free at once)
                    self.host.delivered(self, None)
            else:
                if failed == "timed out":
                    log(f"OCR ({langs}): tesseract timed out ({ms:.0f} ms)")
                    msg = "Text recognition timed out"
                elif failed:
                    log(f"OCR ({langs}): tesseract {failed} ({ms:.0f} ms): {p.errorString()}")
                    msg = "Text recognition failed"
                else:
                    log(f"OCR ({langs}): no text ({ms:.0f} ms, exit {code})")
                    msg = "No text found"
                if not keep_open:
                    self.host.release()
                    end = lambda: self.host.ended(self)   # noqa: E731 (one-shot quits after the note)
            Toast(msg, 1600, end)

        def on_timeout():
            if self.ocr_proc is not p:
                return
            p.kill()
            done(-1, None, "timed out")

        def error(err):
            # finished() never comes when tesseract cannot start (missing, not executable, a
            # bad interpreter line): without this the one-shot snip waited forever and the
            # daemon kept the snip open. A crash still ends with finished() (CrashExit).
            if err == QProcess.ProcessError.FailedToStart:
                done(-1, None, "failed to start")
            elif err == QProcess.ProcessError.Crashed:
                log(f"OCR ({langs}): tesseract crashed")

        watchdog.timeout.connect(on_timeout)
        p.finished.connect(done)
        p.errorOccurred.connect(error)
        p.start()
        if self.ocr_proc is p:              # still running (a start failure answered already)
            watchdog.start(timeout_ms)
            p.write(ocr_input(img))
            p.closeWriteChannel()

    def edit(self, img, dpr):
        self.overlay = None
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        self.editor = Editor(self, img, dpr, screen)
        self.editor.show()
        self.editor.raise_()
        self.editor.activateWindow()
        self.put_on_clipboard(img)      # the snip is on the clipboard while you draw

    def put_on_clipboard(self, img):
        """Editor: the clipboard always holds what you see (raw snip at first,
        then the drawing after each stroke/undo), as a classic snipping editor does. The file
        in Screenshots is still written only by Save."""
        img = QImage(img)
        img.setDevicePixelRatio(1.0)
        self.mime = SnipMime(img)
        QGuiApplication.clipboard().setMimeData(self.mime)

    def pick_color(self, color_text):
        """Copy picked color string to clipboard without saving a screenshot file."""
        self.overlay = self.editor = None
        QGuiApplication.clipboard().setText(color_text)
        log(f"color picked: {color_text}")
        self.host.delivered(self, None)
        Toast(f"Copied {color_text}", 1600)

    def deliver(self, img, open_in_paint=False, show_bar=None, rect=None, dpr=1.0, saved_path=None):
        """Save img, put it on the clipboard and stay alive as its owner.
        open_in_paint: then open the saved file in Paint (nfua-paint / `paint` on PATH, else the Paint folder found by the library)."""
        self.overlay = self.editor = None
        img.setDevicePixelRatio(1.0)
        # take the clipboard before encoding: a quick Ctrl+V then waits for
        # this image instead of pasting whatever was copied before
        self.mime = SnipMime(img)
        cb = QGuiApplication.clipboard()
        cb.setMimeData(self.mime)
        QGuiApplication.sync()          # snip window is off screen first
        path = saved_path
        save_err = None
        if path is None:
            png = self.mime.png()
            try:
                path = write_new_file(png)
                log(f"saved {img.width()}x{img.height()} -> {path}")
            except OSError as e:
                save_err = e
                log(f"save failed: {e}")
        if path is not None and open_in_paint:
            open_in_paint_app(path)
        if save_err is not None:
            Toast(f"Could not save screenshot: {save_err.strerror or save_err}", 3500)
        want_bar = (setting("post_capture_bar") if show_bar is None else show_bar) and not open_in_paint
        if want_bar:
            PostCaptureBar(self, img, dpr, path, rect)
        self.host.delivered(self, self.mime)


class Standalone:
    """One-shot process: quits after a cancel, or holds the clipboard after a
    snip until something else is copied."""

    def __init__(self, app, lock_fd, pick_color=False, force_bar=False):
        self.app, self.lock_fd = app, lock_fd
        self.active_windows = set()
        self._clip_lost = False
        self.snipper = Snipper(self)
        ready = os.environ.pop("SNIP_READY_FILE", None)
        if ready:
            self.snipper.ready_files.append(ready)
        if pick_color:
            self.snipper.start(color_mode=True)
            return
        delay = setting("default_delay")
        if delay:                       # settings: every Print waits first
            for p in self.snipper.ready_files:
                touch(p)
            self.snipper.show_bar = True if force_bar else None
            self.snipper.delay(delay)
        else:
            self.snipper.start(show_bar=True if force_bar else None)

    def register_window(self, w):
        self.active_windows.add(w)

    def unregister_window(self, w):
        self.active_windows.discard(w)
        if not self.active_windows and self._clip_lost:
            self.app.quit()

    def painted(self, snipper):
        pass

    def ended(self, snipper):
        if not self.active_windows:
            self.app.quit()

    def release(self):
        if self.lock_fd is not None:    # a new snip may start now
            os.close(self.lock_fd)
            self.lock_fd = None

    def delivered(self, snipper, mime):
        self._clip_lost = False
        QGuiApplication.clipboard().dataChanged.connect(self._clipboard_changed)
        self.release()
        QTimer.singleShot(HOLD_MAX_MS, self._max_hold_quit)

    def _max_hold_quit(self):
        if not self.active_windows:
            self.app.quit()

    def _clipboard_changed(self):
        if not QGuiApplication.clipboard().ownsClipboard():
            self._clip_lost = True
            if not self.active_windows:
                self.app.quit()


class _LockBridge(QObject):
    locked = pyqtSignal(str)


class Daemon:
    """Resident snip: one overlay per request, duplicates (a shortcut + the watcher
    for the same press) are answered once the overlay is painted."""

    def __init__(self, app):
        from nfua_common.qt.instance import QtLineServer
        self.app = app
        self.snipper = None
        self.since = time.strftime("%Y-%m-%d %H:%M:%S")
        self.started_at = 0.0
        self.started_by = ""
        self.mime = None                # what we hold on the clipboard
        self.wait_loop = None           # a press waiting for its overlay to be painted
        self.active_windows = set()
        # the path snip-print-watch connects to (not the library's default name)
        self.server = QtLineServer(SOCK, self._command, parent=app)
        if not self.server.listen():
            log(f"daemon: cannot listen on {SOCK}: another daemon answers there")
            sys.exit(1)
        self._lock_bridge = _LockBridge(app)
        self._lock_bridge.locked.connect(self._on_lock, Qt.ConnectionType.QueuedConnection)
        self.lockwatch = lockwatch.LockWatch(
            on_lock=lambda reason="": self._lock_bridge.locked.emit(str(reason or "")),
            backend="gdbus",
        )
        app.aboutToQuit.connect(self.close)
        QGuiApplication.clipboard().dataChanged.connect(self._clipboard_changed)
        log("daemon ready")

    def close(self):
        lw = getattr(self, "lockwatch", None)
        if lw is not None:
            lw.close()

    def _is_locked(self):
        return _session_locked(getattr(self, "lockwatch", None))

    def _on_lock(self, reason=""):
        log(f"session lock/sleep ({reason or 'signal'}): cancelling active overlay")
        sn = self.snipper
        if sn is not None:
            sn.cancelled = True
            if sn.countdown is not None:
                sn.countdown.cancel()
                sn.countdown = None
            if sn.overlay is not None and not sn.overlay.finished:
                sn.overlay.cancel(f"cancelled on lock ({reason or 'signal'})")
            elif sn.editor is None:
                self.ended(sn)
        if self.wait_loop is not None:
            self.wait_loop.quit()

    def _command(self, line, pid):
        """One line from a client (nfua_common.instance line server)."""
        r = hooks.serve_hook(line, KEYS, settings=load_settings, apply=self._apply, state=self._state)
        if r is not None:
            return r
        parts = line.split()
        if parts[:1] == ["QUIT"]:       # snip --restart
            log("quit asked over the socket")
            return "OK", self.app.quit
        if parts[:1] == ["stats"]:      # debug: memory numbers, `stats trim` trims first
            return self._stats(parts[1:])
        if line == instance.PING:
            return ""
        if self._is_locked():
            log(f"command {parts[:1]} refused: session locked")
            return "ERR locked"
        if parts[:1] == ["full"] and len(parts) == 4:     # snip --full: "full <X,Y|-> <monitor|-> <path>"
            from urllib.parse import unquote
            ok, msg = full_shot(None if parts[1] == "-" else parts[1],
                                None if parts[2] == "-" else unquote(parts[2]), unquote(parts[3]))
            return ("ok " if ok else "ERR ") + msg
        if parts[:1] in (["snip"], ["pickcolor"], ["snipbar"]):
            return self._press(parts[1] if len(parts) > 1 else "?",
                               parts[2] if len(parts) > 2 and parts[2] != "-" else None,
                               color_mode=(parts[0] == "pickcolor"),
                               show_bar=(True if parts[0] == "snipbar" else None))
        return "ERR unknown command"   # "": the library answers PONG

    def register_window(self, w):
        self.active_windows.add(w)

    def unregister_window(self, w):
        self.active_windows.discard(w)

    def _state(self):
        sn = self.snipper
        st = {"since": self.since,
              "overlay_open": bool(sn and sn.overlay is not None and not sn.overlay.finished),
              "color_picker_open": bool(sn and sn.overlay is not None and not sn.overlay.finished and sn.overlay.color_mode),
              "editor_open": bool(sn and sn.editor is not None),
              "countdown": bool(sn and sn.countdown is not None),
              "bar_open": any(isinstance(w, PostCaptureBar) for w in self.active_windows),
              "pinned_count": sum(1 for w in self.active_windows if isinstance(w, PinnedWindow))}
        lw = getattr(self, "lockwatch", None)
        if lw is not None:
            st["lockwatch"] = lw.state()
        st.update(status_extra())
        if sn and sn.editor is not None:
            st["editor_theme"] = sn.editor.theme_info()
        return st

    def _apply(self, key, value):
        """--set while the daemon runs: the same write as without it, then in force at once."""
        write_setting(key, value)
        log(f"settings reloaded: {load_settings()}")

    def _press(self, who, ready, color_mode=False, show_bar=None):
        """The launcher's answer "ok" means: the overlay is painted (the start menu drops
        its frozen frame then). No answer within 2.5 s = the launcher runs on its own."""
        if self._is_locked():
            log(f"press from {who} refused: session locked")
            return "ERR locked"
        if self._busy(who):
            log(f"press from {who}: overlay already open")
            if ready:
                self.snipper.add_ready(ready)
            if not (self.snipper.painted or self.snipper.overlay is None):
                return self._wait_painted()
            return "ok"
        # The one-shot lock is not consulted: a hung one-shot process would
        # otherwise block every press (the "stale lock" trap).
        log(f"press from {who}" + (" (color)" if color_mode else " (bar)" if show_bar else ""))
        self.started_at = time.monotonic()
        self.started_by = who
        self.snipper = Snipper(self)
        if ready:
            self.snipper.ready_files.append(ready)
        if color_mode:
            self.snipper.start(color_mode=True)
            return self._wait_painted()
        delay = setting("default_delay")
        if delay:                       # settings: every Print waits first
            self.snipper.show_bar = show_bar
            self.snipper.delay(delay)
            return "ok"                 # the launcher is answered at once
        self.snipper.start(show_bar=show_bar)
        return self._wait_painted()

    def _wait_painted(self):
        """The line server wants the answer from the handler, so wait here (Qt's loop
        keeps running, other clients wait in the socket's queue) until painted() or the
        snip ended. Before the shared library the answer was sent later from painted()."""
        from PyQt6.QtCore import QEventLoop
        sn = self.snipper
        if sn is None or sn.painted:
            return "ok"
        self.wait_loop = loop = QEventLoop()
        QTimer.singleShot(2500, loop.quit)
        loop.exec(QEventLoop.ProcessEventsFlag.ExcludeSocketNotifiers)
        self.wait_loop = None
        return "ok" if (sn.painted or self.snipper is not sn) else ""

    def _stats(self, args):
        import gc
        import json
        from collections import Counter
        if "trim" in args:
            gc.collect()
            _malloc_trim()
        st = open("/proc/self/status").read()
        val = {k: int(v.split()[0]) // 1024 for k, v in
               (ln.split(":", 1) for ln in st.splitlines()) if k in ("VmRSS", "RssAnon", "Threads")}
        val["Threads"] = int(re.search(r"Threads:\s+(\d+)", st).group(1))
        objs = gc.get_objects()
        val["py_objects"] = len(objs)
        val["top_types"] = Counter(type(o).__name__ for o in objs).most_common(12)
        if "widgets" in args:
            val["top_widgets"] = Counter(type(w).__name__ for w in QApplication.allWidgets()).most_common(10)
        return json.dumps(val)

    def _busy(self, who):
        """A press is a duplicate only while an overlay/editor is really up, or
        when it is the other launcher's copy of the press that opened it (a shortcut's
        arrives up to ~200 ms after the watcher's, or the other way round). A
        snip that is still saving (PNG encode, up to ~0.4 s for 4K) doesn't
        swallow the next Print, and two presses from one launcher are two."""
        sn = self.snipper
        if sn is None:
            return False
        if who != self.started_by and time.monotonic() - self.started_at < 0.4:
            return True
        if sn.countdown is not None:    # Print during a delay: shoot now
            sn.shoot_now()
            return True
        if sn.editor is not None:
            return True
        return sn.overlay is not None and not sn.overlay.finished

    def release(self):
        pass

    def painted(self, snipper=None):
        if self.wait_loop is not None:
            self.wait_loop.quit()

    def ended(self, snipper):
        self.painted()
        if self.snipper is snipper:     # a newer snip may have started meanwhile
            self.snipper = None
        # after the overlay/editor objects are gone (deleteLater) and the PNG is
        # written: give freed frame memory back (see _malloc_trim)
        QTimer.singleShot(2000, self._trim)

    def _trim(self):
        """Closed editors/overlays sit in reference cycles (widget <-> slots,
        snipper <-> editor) that only the cyclic GC frees, and the GC hardly
        runs in an idle daemon: each Esc'd editor kept its snip, drawing layer
        and window buffer (2026-11-13: 9 editors alive after 50 snips). So
        collect, then hand the freed memory back. Waits while a snip is open."""
        if self.snipper is not None:
            QTimer.singleShot(2000, self._trim)
            return
        import gc
        t0 = time.monotonic()
        gc.collect()
        _malloc_trim()
        ms = (time.monotonic() - t0) * 1000
        if ms > 30 or os.environ.get("SNIPDEBUG_TRIM") == "1":
            log(f"memory trim took {ms:.0f} ms")

    def delivered(self, snipper, mime):
        self.mime = mime
        self.ended(snipper)

    def _clipboard_changed(self):
        if not QGuiApplication.clipboard().ownsClipboard() and self.mime is not None:
            self.mime = None
            QTimer.singleShot(500, self._trim)


class Overlay(QWidget):
    """Frozen full-screen picture to drag a rectangle on."""

    def __init__(self, snipper, shot, geo, native=None, color_mode=False, bar_after=None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.X11BypassWindowManagerHint
                         | Qt.WindowType.Tool)
        self.snipper = snipper
        self.shot = shot                    # QPixmap, real pixels, DPR set
        self._shot_img = None               # cached QImage (avoids repeated conversion on mouseMove)
        self.native = native                # (w, h) of the root: mixed scales, see place_native
        self._dpr = shot.devicePixelRatio()
        self.mode = None                    # None / "left" / "right" / "middle"
        self.dragged = False
        self.started = False                # first press hides the hint
        self.finished = False
        self.p0 = self.p1 = QPointF()
        self.grab_tries = 0
        self.painted = False
        self.geo = geo
        self.win_mode = False               # W: pick a window
        self.text_mode = False              # T: next drag copies text
        self.color_mode = bool(color_mode)  # C: zoomed color picker
        self.color_fmt_idx = 0              # 0: #RRGGBB, 1: rgb(...), 2: hsl(...)
        self.bar_after = bar_after
        self._color_btn_rect = None
        self.cursor_pos = QPointF()
        self.hover = None                   # window rect (real px) under the pointer
        self.press_src = None               # "poll" / "qt": who saw the press first
        self.keys_were = set()
        self.key_seen = set()               # presses already handled (poll or Qt)
        self.following = False              # tracking the pointer ourselves
        self.last_mask = 0
        self.last_pos = QPointF()
        self.setWindowTitle("Snip")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if self.color_mode:
            self.setMouseTracking(True)
        if native:
            # local logical = real px / the window's own factor, from the root's corner (0, 0)
            self.geo = QRect(0, 0, native[0], native[1])
            sc, rect = logical_rect_for(0, 0, native[0], native[1])
            self.setScreen(sc)
            self.setGeometry(rect)
        else:
            self.setGeometry(geo)
        self.cursor_pos = self.mapFromGlobal(QCursor.pos()).toPointF()

    @property
    def dpr(self):
        """Real pixels per logical one: the shot's factor; with mixed scales the factor Qt gives
        this window (that of the screen holding its centre; it can change once it is mapped)."""
        if self.native:
            d = self.devicePixelRatioF()
            if abs(self.shot.devicePixelRatio() - d) > 1e-9:
                self.shot.setDevicePixelRatio(d)    # drawn 1:1 into the real pixels
            return d
        return self._dpr

    def place_native(self):
        """Mixed scales: the window must cover the root exactly in real pixels. The logical
        rectangle from logical_rect_for() normally gives that already; a rounding or another
        screen choice by Qt is corrected on the X window itself (Qt follows the move)."""
        xp = xpointer()
        if not self.native or not xp or self.finished:
            return
        QGuiApplication.sync()
        want = (0, 0, self.native[0], self.native[1])
        got = xp.geometry(int(self.winId()))
        if got != want:
            log(f"overlay at {got}, moved to {want}")
            xp.move_resize(int(self.winId()), *want)

    # keyboard: grab it instead of taking focus, so the window you were in
    # keeps focus and Ctrl+V works there right after the snip
    def showEvent(self, e):
        if self.native:
            self.place_native()
        self.grabKeyboard()
        QTimer.singleShot(0, self._grab_keys)
        self._start_follow()

    # Pointer: also read with XQueryPointer every few ms, because Qt's mouse
    # events never arrive for a press that began before the
    # overlay was mapped (that app keeps an implicit grab) or while another app
    # holds the pointer (an open menu). Polling sees the real button state in
    # those cases; Qt events still catch clicks shorter than the poll interval.
    def _start_follow(self):
        q = xpointer() and xpointer().query()
        if q is None:
            log("XQueryPointer unavailable, using Qt mouse events")
            return
        self.following = True
        self.last_mask = 0
        self.keys_were = xpointer().keys_down()     # keys already held don't count
        if q[1] & 0x700:
            log("mouse button already down when the overlay appeared")
        self._follow()

    def _follow(self):
        if self.finished:
            return
        q = xpointer().query()
        if q is None:
            self.following = False
            return
        (rx, ry), mask = q
        down = xpointer().keys_down()
        fresh = down - self.keys_were
        self.keys_were = down
        self.key_seen &= down               # released keys can be pressed again
        if fresh and not mask & 0x4c:       # not with Ctrl / Alt / Win held
            for k in sorted(fresh - self.key_seen):
                self.key_seen.add(k)        # Qt's event for the same press is dropped
                self._key(k)
            if self.finished:
                return
        pos = QPointF(rx / self.dpr - self.geo.x(), ry / self.dpr - self.geo.y())
        mask &= 0x700                       # Button1/2/3
        for bit, name in ((0x100, "left"), (0x400, "right"), (0x200, "middle")):
            if mask & bit and not self.last_mask & bit:
                self._press(name, pos)
        if (mask or self.last_mask) and pos != self.last_pos:
            self._move(pos)                 # also the last spot before a release
        if self.color_mode and pos != self.last_pos:
            self.cursor_pos = pos
            self.update()
        if self.win_mode and pos != self.last_pos:
            self._hover(pos)
        self.last_pos = pos
        for bit, name in ((0x100, "left"), (0x400, "right"), (0x200, "middle")):
            if self.last_mask & bit and not mask & bit:
                self._release(name)
        self.last_mask = mask
        if not self.finished:
            QTimer.singleShot(6, self._follow)

    def cancel(self, reason="cancelled"):
        if self.finished:
            return
        self.finished = True
        log(reason)
        snipper = self.snipper
        # as the other ways out: give the keyboard back and close now (the resident daemon
        # keeps running, so nothing else would end Qt's grab until the widget is collected)
        self.releaseKeyboard()
        self.hide()
        self.deleteLater()
        snipper.cancel()

    def _grab_keys(self):
        # fails while another app holds the keyboard (the hotkey still held, an
        # open menu, a game): retry up to 20 times (~1.0 s), then stop polling
        # and continue via _follow()'s XQueryPointer + XQueryKeymap. Lock-screen
        # cancellation is handled separately by LockWatch + _session_locked().
        h = self.windowHandle()
        if self.finished or h is None:
            return
        if h.setKeyboardGrabEnabled(True):
            if self.grab_tries:
                log(f"keyboard grabbed after {self.grab_tries} retries")
            return
        self.grab_tries += 1
        if self.grab_tries >= 20:
            log(f"keyboard still held after {self.grab_tries} retries; continuing via XQueryKeymap")
            return
        QTimer.singleShot(50, self._grab_keys)

    QT_KEYS = {Qt.Key.Key_Escape: "esc", Qt.Key.Key_W: "w", Qt.Key.Key_T: "t",
               Qt.Key.Key_C: "c", Qt.Key.Key_B: "b",
               Qt.Key.Key_3: "3", Qt.Key.Key_5: "5", Qt.Key.Key_9: "9"}

    def keyPressEvent(self, e):
        # Keys come from two sources feeding _key(): Qt's events (exact, but only
        # while we hold the keyboard) and the 6 ms poll of the physical keys (works
        # while a popup such as the Action Center holds the keyboard, but can miss
        # a tap shorter than 6 ms). Each press is handled by whichever sees it first.
        if e.isAutoRepeat():
            return
        k = None
        if self.following:                  # by key position: W / T also on the Ukrainian layout
            codes = getattr(xpointer(), "keycodes", {})
            k = next((n for n, kc in codes.items() if kc and kc == e.nativeScanCode()), None)
        k = k or self.QT_KEYS.get(e.key())
        if k is None or k in self.key_seen:
            return                          # the poll already handled this press
        if self.following:
            self.key_seen.add(k)            # the poll skips it when it sees it down
        self._key(k)

    def _key(self, k):
        if self.finished or k is None:
            return
        if k == "esc":
            self.cancel("cancelled with Esc")
        elif k == "w":
            if self.snipper.windows is None:    # listed on the first W; our own overlay is skipped
                self.snipper.windows = window_rects(skip=(int(self.winId()),))
                log(f"window mode: {len(self.snipper.windows)} windows")
            self.win_mode, self.text_mode, self.color_mode = not self.win_mode, False, False
            self.setMouseTracking(self.win_mode)
            self._hover(self.mapFromGlobal(QCursor.pos()).toPointF())
            self.update()
        elif k == "t":
            self.text_mode, self.win_mode, self.color_mode = not self.text_mode, False, False
            self.setMouseTracking(False)
            self.hover = None
            self.update()
        elif k == "c":
            self.color_mode, self.win_mode, self.text_mode = not self.color_mode, False, False
            self.hover = None
            self.mode = None
            self.dragged = False
            self.setMouseTracking(self.color_mode)
            self.cursor_pos = self.mapFromGlobal(QCursor.pos()).toPointF()
            self.update()
        elif k == "b":
            cur = setting("post_capture_bar") if self.bar_after is None else self.bar_after
            self.bar_after = not cur
            self.update()
        elif k in ("3", "5", "9"):
            self.finished = True
            secs = {"3": 3, "5": 5, "9": setting("long_delay")}[k]
            snipper = self.snipper
            self.releaseKeyboard()
            self.hide()
            self.deleteLater()
            QTimer.singleShot(0, lambda: snipper.delay(secs))

    def _hover(self, pos):
        """Window mode: the topmost window under the pointer."""
        if not self.win_mode:
            return
        px, py = (pos.x() + self.geo.x()) * self.dpr, (pos.y() + self.geo.y()) * self.dpr
        hit = None
        for (x, y, w, h) in self.snipper.windows:
            if x <= px < x + w and y <= py < y + h:
                W, H = self.shot.width(), self.shot.height()
                x0, y0 = max(0, x), max(0, y)
                hit = QRect(x0, y0, min(W, x + w) - x0, min(H, y + h) - y0)
                break
        if hit != self.hover:
            self.hover = hit
            self.update()

    # geometry helpers
    def sel_px(self):
        """Selection in real pixels, both corner pixels included."""
        W, H = self.shot.width(), self.shot.height()

        def px(v, lim):
            return min(max(math.floor(v * self.dpr), 0), lim - 1)
        x0, x1 = sorted((px(self.p0.x(), W), px(self.p1.x(), W)))
        y0, y1 = sorted((px(self.p0.y(), H), px(self.p1.y(), H)))
        return QRect(x0, y0, x1 - x0 + 1, y1 - y0 + 1)

    def sel_logical(self):
        r, d = self.sel_px(), self.dpr
        return QRectF(r.x() / d, r.y() / d, r.width() / d, r.height() / d)

    def label(self, sel):
        r = self.sel_px()
        txt = f"{r.width()} × {r.height()}"
        fm = self.fontMetrics()
        pad = max(4, fm.height() // 4)
        w, h = fm.horizontalAdvance(txt) + 2 * pad, fm.height() + pad
        x = min(max(sel.left(), 0), self.width() - w)
        y = sel.top() - h - pad
        if y < 0:
            y = sel.top() + pad
            x += pad
        return QRectF(x, y, w, h), txt

    def deco_rect(self):
        """Area the selection, its border and size label paint over."""
        if not (self.mode and self.dragged):
            return QRect()
        sel = self.sel_logical()
        box, _ = self.label(sel)
        return sel.adjusted(-3, -3, 3, 3).united(box).toAlignedRect().adjusted(-2, -2, 2, 2)

    def hint_area(self):
        """Where the hint pill is centred: the whole window; with mixed scales the primary
        monitor (the window spans all of them, its middle may be a gap between two)."""
        if not self.native:
            return QRectF(self.rect())
        sc, d = QGuiApplication.primaryScreen(), self.dpr
        g, f = sc.geometry(), sc.devicePixelRatio()
        return QRectF(g.x() / d, g.y() / d, g.width() * f / d, g.height() * f / d)

    def _shot_image(self):
        if self._shot_img is None:
            self._shot_img = self.shot.toImage()
        return self._shot_img

    def _sample_color(self, pos):
        W, H = self.shot.width(), self.shot.height()
        px = min(max(math.floor(pos.x() * self.dpr), 0), W - 1)
        py = min(max(math.floor(pos.y() * self.dpr), 0), H - 1)
        img = self._shot_image()
        return px, py, img.pixelColor(px, py), img

    def _paint_color_picker(self, p):
        pos = self.cursor_pos
        if pos.isNull():
            pos = self.mapFromGlobal(QCursor.pos()).toPointF()
        px, py, qc, img = self._sample_color(pos)
        txt = format_color(qc, self.color_fmt_idx)
        fm = self.fontMetrics()
        pad = fm.height() // 2
        hint = f"Color picker: click to copy   Right-click: format ({txt})   C: back   Esc: cancel"
        hw, hh = fm.horizontalAdvance(hint) + 4 * pad, fm.height() + 2 * pad
        area = self.hint_area()
        self._pill(p, QRectF(area.x() + (area.width() - hw) / 2, area.y() + 3 * pad, hw, hh), hint)

        # Zoomed 11x11 pixel loupe (10 logical px per source pixel)
        cells = 11
        cell_px = 10
        zoom_sz = cells * cell_px
        foot_h = max(28, fm.height() + 10)
        card_w = max(zoom_sz + 8, fm.horizontalAdvance(txt) + 42)
        card_h = zoom_sz + foot_h + 10
        lx = pos.x() + 20
        ly = pos.y() + 20
        if lx + card_w > self.width() - 8:
            lx = pos.x() - card_w - 20
        if ly + card_h > self.height() - 8:
            ly = pos.y() - card_h - 20
        lx = max(8.0, min(lx, self.width() - card_w - 8))
        ly = max(8.0, min(ly, self.height() - card_h - 8))

        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QPen(QColor(220, 220, 220, 200), 1))
        p.setBrush(QColor(24, 24, 24, 235))
        p.drawRoundedRect(QRectF(lx, ly, card_w, card_h), 6, 6)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        zx = lx + (card_w - zoom_sz) / 2
        zy = ly + 4
        half = cells // 2
        W, H = img.width(), img.height()
        patch = QImage(cells, cells, QImage.Format.Format_RGB32)
        patch.fill(QColor(0, 0, 0))
        for dy in range(-half, half + 1):
            sy = min(max(py + dy, 0), H - 1)
            for dx in range(-half, half + 1):
                sx = min(max(px + dx, 0), W - 1)
                patch.setPixelColor(dx + half, dy + half, img.pixelColor(sx, sy))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        p.drawImage(QRectF(zx, zy, zoom_sz, zoom_sz), patch)
        # Center pixel highlight crosshair
        cx = zx + half * cell_px
        cy = zy + half * cell_px
        lum = 0.299 * qc.red() + 0.587 * qc.green() + 0.114 * qc.blue()
        p.setPen(QPen(QColor(0, 0, 0) if lum > 140 else QColor(255, 255, 255), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(cx, cy, cell_px, cell_px))
        p.setPen(QColor(90, 90, 90))
        p.drawRect(QRectF(zx, zy, zoom_sz, zoom_sz))

        # Swatch + value text in footer
        fy = zy + zoom_sz + 6
        sw = 16
        p.setPen(QColor(200, 200, 200))
        p.setBrush(qc)
        p.drawRect(QRectF(lx + 8, fy + (foot_h - 4 - sw) / 2, sw, sw))
        p.setPen(QColor("white"))
        p.drawText(QRectF(lx + 30, fy, card_w - 36, foot_h - 4),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, txt)
        p.restore()

    def paintEvent(self, e):
        p = QPainter(self)
        if self.native:
            self.dpr                        # noqa: B018 (keeps the shot's factor = this window's)
        p.drawPixmap(0, 0, self.shot)
        if self.color_mode:
            self._color_btn_rect = None
            self._paint_color_picker(p)
            if not self.painted:
                self.painted = True
                QTimer.singleShot(0, self.snipper.on_painted)
                log("color picker overlay on screen")
            return
        dim = QPainterPath()
        dim.addRect(QRectF(self.rect()))
        sel = self.sel_logical() if (self.mode and self.dragged) else None
        if sel is None and self.win_mode and self.hover is not None:
            r, d = self.hover, self.dpr
            sel = QRectF(r.x() / d, r.y() / d, r.width() / d, r.height() / d)
        if sel is not None:
            dim.addRect(sel)                # odd-even fill leaves it clear
        p.fillPath(dim, QColor(0, 0, 0, 110))
        if sel is not None:
            color = TEXT if self.text_mode else EDIT if self.mode == "right" else QUICK
            p.setPen(QPen(color, 2 if self.win_mode and not self.dragged else 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(sel.adjusted(-0.5, -0.5, 0.5, 0.5))
            if self.mode and self.dragged:
                box, txt = self.label(sel)
                self._pill(p, box, txt)
        self._color_btn_rect = None
        if self.win_mode or self.text_mode:
            txt = ("Window: click to snip it, right-click to draw on it     W: back     Esc: cancel"
                   if self.win_mode else "Text: drag over the text to copy it     T: back     Esc: cancel")
            fm = self.fontMetrics()
            pad = fm.height() // 2
            w, h = fm.horizontalAdvance(txt) + 4 * pad, fm.height() + 2 * pad
            area = self.hint_area()
            self._pill(p, QRectF(area.x() + (area.width() - w) / 2, area.y() + 3 * pad, w, h), txt)
        elif not self.started:
            bar_on = setting("post_capture_bar") if self.bar_after is None else self.bar_after
            bar_tag = " [Bar: ON]" if bar_on else ""
            txt = ("Drag: snip     Middle-click: full screen     Right-drag: draw on it     "
                   f"W: window     T: text     B: bar{bar_tag}     3 / 5 / 9: delay     Esc: cancel")
            btn_txt = "Pick color (C)"
            fm = self.fontMetrics()
            pad = fm.height() // 2
            w, h = fm.horizontalAdvance(txt) + 4 * pad, fm.height() + 2 * pad
            bw = fm.horizontalAdvance(btn_txt) + 3 * pad
            gap = pad
            total_w = w + gap + bw
            area = self.hint_area()
            x0 = area.x() + (area.width() - total_w) / 2
            y0 = area.y() + 3 * pad
            self._pill(p, QRectF(x0, y0, w, h), txt)
            btn_rc = QRectF(x0 + w + gap, y0, bw, h)
            self._pill(p, btn_rc, btn_txt)
            self._color_btn_rect = btn_rc
        if not self.painted:
            self.painted = True
            QTimer.singleShot(0, self.snipper.on_painted)    # after the flush
            log("overlay on screen")

    @staticmethod
    def _pill(p, box, txt):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 180))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.drawRoundedRect(box, 4, 4)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.setPen(QColor("white"))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, txt)

    # mouse
    BUTTONS = {Qt.MouseButton.LeftButton: "left", Qt.MouseButton.RightButton: "right",
               Qt.MouseButton.MiddleButton: "middle"}

    # Qt events and the polled pointer both feed the same press/move/release
    # steps; duplicates are ignored there (a second press while a button is
    # active, a release for a button that isn't), so whichever sees it first wins.
    def mousePressEvent(self, e):
        mode = self.BUTTONS.get(e.button())
        if self.press_src == "poll" and mode == self.mode and not self.finished:
            # the 6 ms poll saw it first; X's own event has the exact press spot
            old = self.deco_rect()
            self.p0, self.press_src = e.position(), "qt"
            self.update(old.united(self.deco_rect()))
            return
        self._press(mode, e.position(), "qt")

    def mouseMoveEvent(self, e):
        if self.color_mode:
            self.cursor_pos = e.position()
            self.update()
            return
        self._hover(e.position())
        self._move(e.position())

    def mouseReleaseEvent(self, e):
        if self.color_mode:
            self.cursor_pos = e.position()
            self._release(self.BUTTONS.get(e.button()))
            return
        self._move(e.position())
        self._release(self.BUTTONS.get(e.button()))

    def _press(self, mode, pos, src="poll"):
        if self.finished:
            return
        if not self.started and not self.color_mode and mode == "left" \
                and self._color_btn_rect is not None and self._color_btn_rect.contains(pos):
            self.color_mode = True
            self.win_mode = self.text_mode = False
            self.hover = None
            self.setMouseTracking(True)
            self.cursor_pos = pos
            self.mode = None
            self.update()
            return
        if not self.started:
            self.started = True
            self.update()
        if self.mode is not None or mode is None:   # one button at a time
            return
        self.mode, self.dragged, self.press_src = mode, False, src
        self.p0 = self.p1 = pos

    def _move(self, pos):
        if self.finished or self.color_mode or self.mode not in ("left", "right"):
            return
        old = self.deco_rect()
        self.p1 = pos
        d = self.p1 - self.p0
        if max(abs(d.x()), abs(d.y())) >= DRAG_MIN:
            self.dragged = True
        self.update(old.united(self.deco_rect()))

    def _release(self, mode):
        if self.finished or self.mode is None or mode != self.mode:
            return
        if self.color_mode:
            if self.mode == "right":
                self.color_fmt_idx = (self.color_fmt_idx + 1) % 3
                self.mode = None
                self.update()
                return
            if self.mode == "left":
                _, _, qc, _ = self._sample_color(self.cursor_pos if not self.cursor_pos.isNull() else self.p1)
                txt = format_color(qc, self.color_fmt_idx)
                self.finished = True
                snipper = self.snipper
                self.releaseKeyboard()
                self.hide()
                self.deleteLater()
                QTimer.singleShot(0, lambda: snipper.pick_color(txt))
                return
            self.mode = None
            self.update()
            return
        if self.mode == "middle":
            self.finish(False, None)                        # full screen
        elif self.text_mode and self.dragged:
            self.finish(False, self.sel_px(), text=True)
        elif self.win_mode and not self.dragged and self.hover is not None:
            self.finish(self.mode == "right", QRect(self.hover))   # right = editor
        elif self.dragged:
            self.finish(self.mode == "right", self.sel_px())  # right = editor
        else:                                               # plain click
            self.mode = None
            self.update()

    def closeEvent(self, e):
        if not self.finished:
            self.finished = True
            self.releaseKeyboard()
        super().closeEvent(e)

    def finish(self, edit, rect, text=False):
        self.finished = True
        log(("text: " if text else "editor: " if edit else "snip: ") + ("full screen" if rect is None else
            f"{rect.width()}x{rect.height()} at {rect.x()},{rect.y()}"))
        img = QImage(self._shot_image())
        img.setDevicePixelRatio(1.0)
        if rect is not None:
            img = img.copy(rect)
        dpr, snipper, bar_after = self.dpr, self.snipper, self.bar_after
        self.releaseKeyboard()
        self.hide()
        self.deleteLater()
        if text:
            QTimer.singleShot(0, lambda: snipper.ocr(img))
        elif edit:
            QTimer.singleShot(0, lambda: snipper.edit(img, dpr))
        else:
            QTimer.singleShot(0, lambda: snipper.deliver(img, show_bar=bar_after, rect=rect, dpr=dpr))


class Swatch(QAbstractButton):
    def __init__(self, color, size):
        super().__init__()
        self.color = QColor(color)
        self.setCheckable(True)
        self.setFixedSize(size, size)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        ring = max(2.0, r.width() / 12)
        if self.isChecked():
            p.setPen(QPen(self.palette().color(QPalette.ColorRole.WindowText), ring))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(r.adjusted(ring / 2, ring / 2, -ring / 2, -ring / 2))
        g = ring * 2.2
        p.setPen(QPen(QColor(128, 128, 128), 1))
        p.setBrush(self.color)
        p.drawEllipse(r.adjusted(g, g, -g, -g))


class Canvas(QWidget):
    """The snip at 1:1 (or shrunk to fit) with marker strokes on top."""

    def __init__(self, img, k, pen_w):
        super().__init__()
        self.base = img                     # real pixels, DPR 1
        self.k = k                          # widget px per image px
        self.pen_w = pen_w                  # image px
        self.layer = QImage(img.size(), QImage.Format.Format_ARGB32_Premultiplied)
        self.layer.fill(Qt.GlobalColor.transparent)
        self.color = QColor(COLORS[0][1])
        self.strokes = []                   # [(QColor, [QPointF, ...])]
        self.changed = None                 # called after a stroke / undo
        self.drawing = False
        self.setFixedSize(math.ceil(img.width() * k), math.ceil(img.height() * k))
        self.setCursor(Qt.CursorShape.CrossCursor)

    def pen(self, color):
        return QPen(color, self.pen_w, Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)

    def _segment(self, p, a, b):
        if a == b:
            p.drawPoint(a)
        else:
            p.drawLine(a, b)

    def _add(self, a, b):
        p = QPainter(self.layer)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(self.pen(self.strokes[-1][0]))
        self._segment(p, a, b)
        p.end()
        w, k = self.pen_w, self.k
        r = QRectF(a, b).normalized().adjusted(-w, -w, w, w)
        self.update(QRectF(r.x() * k, r.y() * k, r.width() * k, r.height() * k)
                    .toAlignedRect().adjusted(-2, -2, 2, 2))

    def _to_img(self, pos):
        return QPointF(pos.x() / self.k, pos.y() / self.k)

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        pt = self._to_img(e.position())
        self.drawing = True
        self.strokes.append((QColor(self.color), [pt]))
        self._add(pt, pt)

    def mouseMoveEvent(self, e):
        if not self.drawing:
            return
        pt = self._to_img(e.position())
        pts = self.strokes[-1][1]
        last = pts[-1]
        if pt != last:
            pts.append(pt)
            self._add(last, pt)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.drawing:
            self.drawing = False
            if self.changed:
                self.changed()

    def undo(self):
        if self.drawing or not self.strokes:
            return
        self.strokes.pop()
        self.layer.fill(Qt.GlobalColor.transparent)
        p = QPainter(self.layer)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for color, pts in self.strokes:
            p.setPen(self.pen(color))
            self._segment(p, pts[0], pts[0])
            for a, b in zip(pts, pts[1:]):
                self._segment(p, a, b)
        p.end()
        self.update()
        if self.changed:
            self.changed()

    def result(self):
        out = self.base.convertToFormat(QImage.Format.Format_RGB32)
        p = QPainter(out)
        p.drawImage(0, 0, self.layer)
        p.end()
        return out

    def paintEvent(self, e):
        p = QPainter(self)
        target = QRectF(0, 0, self.base.width() * self.k, self.base.height() * self.k)
        if self.k * self.devicePixelRatioF() < 0.999:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(target, self.base)
        p.drawImage(target, self.layer)


def app_icon():
    """Snip's own icon (slot snip.app): the user's set picture carried in icons/app (appicon.py),
    loaded from this file's real folder (the command is a link to it)."""
    import importlib.util
    m = sys.modules.get("snip_appicon")
    if m is None:
        here = os.path.dirname(os.path.realpath(__file__))
        spec = importlib.util.spec_from_file_location("snip_appicon", os.path.join(here, "appicon.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        sys.modules["snip_appicon"] = m
    return m.qicon()


class Editor(QWidget):
    def __init__(self, snipper, img, dpr, screen):
        super().__init__()
        self.snipper = snipper
        self.saved = False
        self.clip_timer = QTimer(self)      # clipboard follows the drawing, 0.5 s after a stroke
        self.clip_timer.setSingleShot(True)
        self.clip_timer.setInterval(500)
        self.clip_timer.timeout.connect(self._update_clipboard)
        self.setWindowTitle("Snip")
        self.setWindowIcon(app_icon())
        fm = self.fontMetrics()

        bar = QWidget()
        row = QHBoxLayout(bar)
        s = round(fm.height() * 1.7)
        row.setContentsMargins(s // 3, s // 4, s // 3, s // 4)
        row.setSpacing(s // 5)
        self.colors = QButtonGroup(self)
        for i, (name, hexc) in enumerate(COLORS):
            b = Swatch(hexc, s)
            b.setToolTip(f"{name}  ({i + 1})")
            self.colors.addButton(b, i)
            row.addWidget(b)
        self.colors.button(0).setChecked(True)
        self.colors.idClicked.connect(self.pick)
        row.addStretch(1)
        undo = QPushButton("Undo")
        undo.setToolTip("Ctrl+Z")
        save = QPushButton("Save")
        save.setToolTip("Save to Screenshots and copy  (Ctrl+S / Enter)")
        text = QPushButton("Text")
        text.setToolTip("Copy the text in the picture  (Ctrl+T)")
        paint = QPushButton("Paint")
        paint.setToolTip("Save, copy and open in Paint to crop or edit  (Ctrl+E)")
        for b in (undo, text, save, paint):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            row.addWidget(b)

        # show at 1:1 real pixels, shrink only if it doesn't fit the screen
        avail = screen.availableGeometry()
        margin = s // 2
        max_w = avail.width() - 2 * margin - fm.height()
        max_h = avail.height() - bar.sizeHint().height() - 2 * margin - 3 * fm.height()
        k = min(1 / dpr, max_w / img.width(), max_h / img.height())
        self.canvas = Canvas(img, k, setting("marker_width") * dpr)
        self.canvas.changed = self.clip_timer.start
        self.pick(COLOR_NAMES.index(setting("marker_color")))

        self.area = area = QWidget()
        area.setAutoFillBackground(True)
        box = QVBoxLayout(area)
        box.setContentsMargins(margin, margin, margin, margin)
        box.addWidget(self.canvas, 0, Qt.AlignmentFlag.AlignCenter)
        area.setMinimumSize(10 * s, 4 * s)

        main = QVBoxLayout(self)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)
        main.addWidget(bar)
        main.addWidget(area, 1)

        undo.clicked.connect(self.canvas.undo)
        save.clicked.connect(self.save)
        paint.clicked.connect(lambda: self.save(open_in_paint=True))
        text.clicked.connect(self.copy_text)
        for keys, slot in (("Ctrl+Z", self.canvas.undo), ("Ctrl+S", self.save),
                           ("Ctrl+E", lambda: self.save(open_in_paint=True)),
                           ("Ctrl+T", self.copy_text),
                           ("Return", self.save), ("Enter", self.save),
                           ("Escape", self.close)):
            QShortcut(QKeySequence(keys), self, slot)
        for i in range(len(COLORS)):
            QShortcut(QKeySequence(str(i + 1)), self, lambda i=i: self.pick(i))

        # dark / light: the editor alone follows the app mode, live; the app palette is
        # left alone so the overlay, countdown and toasts stay dark
        from nfua_common import theme
        self.theme_mode = None
        self.restyle()
        self.stop_theme = theme.on_change(self.restyle)

        self.resize(self.sizeHint())    # adjustSize() caps at 2/3 of the screen
        fg = self.frameGeometry()
        fg.moveCenter(avail.center())
        self.move(fg.topLeft())
        if hasattr(self.snipper.host, "register_window"):
            self.snipper.host.register_window(self)

    def restyle(self):
        """Palette of the app mode in force on this window and its children (now and on
        every change of theme.json); the drawing and the swatches keep their colours."""
        from nfua_common import theme
        from nfua_common.qt import mode as qmode
        m = theme.mode("apps")
        if m == self.theme_mode:
            return
        self.theme_mode = m
        self.setPalette(qmode.palette("apps", m))
        pal = self.area.palette()
        pal.setColor(QPalette.ColorRole.Window, QColor(EDITOR_COLOURS[m]["canvas"]))
        self.area.setPalette(pal)
        self.update()
        log(f"editor: {m} look")

    def theme_info(self):
        """For --status (tests): the mode shown and the colours really in force."""
        pal = self.palette()
        R = QPalette.ColorRole
        return {"mode": self.theme_mode, "window": pal.color(R.Window).name(),
                "text": pal.color(R.WindowText).name(), "button": pal.color(R.Button).name(),
                "button_text": pal.color(R.ButtonText).name(),
                "canvas": self.area.palette().color(R.Window).name()}

    def pick(self, i):
        self.colors.button(i).setChecked(True)
        self.canvas.color = QColor(COLORS[i][1])

    def copy_text(self):
        if not self.canvas.drawing and self.snipper.ocr_proc is None:
            self.snipper.ocr(self.canvas.base, keep_open=True)

    def _show_save_error(self, err):
        detail = err.strerror or str(err)
        Toast(f"Could not save screenshot: {detail}", 3500)
        QMessageBox.warning(
            self, "Snip",
            f"Could not save screenshot:\n{detail}\n\nYour drawing is still open and on the clipboard.",
        )

    def save(self, open_in_paint=False):
        if self.saved or self.canvas.drawing:
            return False
        img, snipper = self.canvas.result(), self.snipper
        img.setDevicePixelRatio(1.0)
        snipper.put_on_clipboard(img)
        png = snipper.mime.png()
        try:
            path = write_new_file(png)
        except OSError as e:
            log(f"save failed: {e}")
            self._show_save_error(e)
            return False
        log(f"saved {img.width()}x{img.height()} -> {path}")
        self.saved = True
        self.close()
        self.deleteLater()
        QTimer.singleShot(0, lambda: snipper.deliver(img, open_in_paint, saved_path=path))
        return True

    def _update_clipboard(self):
        if not self.saved:
            self.snipper.put_on_clipboard(self.canvas.result())
            log(f"editor: clipboard updated ({len(self.canvas.strokes)} strokes)")

    def closeEvent(self, e):
        if not self.saved:
            # no prompt: the drawing is on the clipboard (the file is only made by Save)
            if self.clip_timer.isActive():
                self.clip_timer.stop()
                self._update_clipboard()
            log("editor closed without saving to Screenshots (drawing stays on the clipboard)")
            snipper = self.snipper
            QTimer.singleShot(0, lambda: snipper.host.delivered(snipper, snipper.mime))
        e.accept()
        if self.stop_theme:
            self.stop_theme()           # the watcher lives only while an editor is open
            self.stop_theme = None
        if hasattr(self.snipper.host, "unregister_window"):
            self.snipper.host.unregister_window(self)
        self.canvas.changed = None      # break the editor <-> canvas cycle
        self.deleteLater()              # a closed top-level widget is only hidden


def log_exception(kind, value, tb):
    import traceback
    log("crash: " + "".join(traceback.format_exception(kind, value, tb)).strip().replace("\n", " | "))
    sys.__excepthook__(kind, value, tb)


def main():
    sys.excepthook = log_exception
    log("start" + (" (--full)" if FULL else ""))
    if not (xpointer() and xpointer().d):     # Qt would abort() and dump core
        log(f"cannot open display {os.environ.get('DISPLAY')!r}, exiting")
        if FULL:
            sys.stderr.write(f"snip: cannot open display {os.environ.get('DISPLAY')!r}\n")
        return 1
    if not DAEMON_MODE and _session_locked():
        log("session locked, exiting")
        if FULL:
            sys.stderr.write("snip: session is locked\n")
        return 1 if FULL else 0
    if FULL:                                  # one-shot full-screen grab: no window, no loop
        app = QGuiApplication(sys.argv)     # noqa: F841  (kept alive while grabbing)
        ok, msg = full_shot(*FULL)
        if ok:
            print(msg)
        else:
            sys.stderr.write(f"snip: {msg}\n")
        return 0 if ok else 1
    app = QApplication(sys.argv)
    app.setApplicationName("snip")
    app.setQuitOnLastWindowClosed(False)
    host = Daemon(app) if DAEMON_MODE else Standalone(app, LOCK_FD, pick_color=PICK_COLOR, force_bar=FORCE_BAR)  # noqa: F841
    return app.exec()


if __name__ == "__main__":
    rc = main()
    # Leave without Python's object teardown: PyQt objects freed in the wrong
    # order there can segfault (Paint did, 2026-11-11). Qt's loop has ended and
    # files are closed, so there is nothing left to clean up.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)
