"""Where the taskbar is: one shared reader of its geometry file (0.1.24).

Contract: <apps>/notes/taskbar-geometry.md (owner: the taskbar chat), sections 2 and 4.

    $XDG_RUNTIME_DIR/nfua-taskbar/geometry.json     (tests: $NFUA_TASKBAR_GEOMETRY_FILE)

The taskbar writes it in one step (temp file + rename) whenever something in it changes and removes
it when it quits: no file = no taskbar. All rectangles are [x, y, width, height] in screen pixels.

    from nfua_common import taskbar
    g = taskbar.geometry()          # the dict, or None (no taskbar / unreadable)
    wa = taskbar.workarea()         # [x, y, w, h]: the file's, else _NET_WORKAREA, else the screen
    h = taskbar.watch(cb)           # cb(geometry_or_None) after every change; h.close()

`watch` uses inotify on the taskbar's folder for the file's name (the file is replaced, so a watch
on the file itself would end with every write), never polling; a quiet file wakes nothing. Two
flavours: "qt" (QSocketNotifier, needs a running Q(Core)Application on this thread) and "glib"
(GLib.unix_fd_add_full on the default main context); the default picks Qt when a Qt application
exists, else GLib. When the folder does not exist yet (no taskbar has run since sign-in) the
nearest existing folder above it is watched for its creation only (IN_CREATE / IN_MOVED_TO).
Standard library only (Qt / GLib imported when used).
"""
import ctypes
import json
import os
import struct
import subprocess
from nfua_common import legacy

ENV_FILE = "NFUA_TASKBAR_GEOMETRY_FILE"
EDGES = ("bottom", "top", "left", "right")
POPUPS_OPEN = {"bottom": "up", "top": "down", "left": "right", "right": "left"}

IN_MODIFY, IN_ATTRIB, IN_CLOSE_WRITE = 0x2, 0x4, 0x8
IN_MOVED_FROM, IN_MOVED_TO, IN_CREATE, IN_DELETE = 0x40, 0x80, 0x100, 0x200
IN_DELETE_SELF, IN_MOVE_SELF, IN_IGNORED, IN_ONLYDIR = 0x400, 0x800, 0x8000, 0x01000000
FOLDER_MASK = IN_CLOSE_WRITE | IN_MOVED_TO | IN_MOVED_FROM | IN_DELETE | IN_CREATE | IN_DELETE_SELF | IN_MOVE_SELF | IN_ONLYDIR
WAIT_MASK = IN_CREATE | IN_MOVED_TO | IN_DELETE_SELF | IN_MOVE_SELF | IN_ONLYDIR


def geometry_file():
    """`$NFUA_TASKBAR_GEOMETRY_FILE`, else `$XDG_RUNTIME_DIR/nfua/taskbar/geometry.json` (the
    taskbar's old runtime folder while it is not moved yet: nfua_common.legacy folder rule)."""
    p = legacy.getenv(ENV_FILE)
    if p:
        return p
    env = dict(os.environ)
    env.setdefault("XDG_RUNTIME_DIR", "/run/user/%d" % os.getuid())
    if not env["XDG_RUNTIME_DIR"]:
        env["XDG_RUNTIME_DIR"] = "/run/user/%d" % os.getuid()
    return os.path.join(legacy.xdg_dir("runtime", "nfua/taskbar", env), "geometry.json")


def _rect(v):
    if isinstance(v, (list, tuple)) and len(v) == 4 and all(isinstance(n, (int, float)) and not isinstance(n, bool) for n in v):
        return [int(n) for n in v]
    return None


def geometry(path=None):
    """The taskbar's geometry as a dict (unknown keys kept), or None when the file is missing,
    unreadable, not a JSON object, or of an incompatible `version` (> 1)."""
    try:
        with open(path or geometry_file(), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    v = d.get("version", 1)
    if not isinstance(v, int) or isinstance(v, bool) or v > 1:
        return None
    return d


def edge(g=None):
    """"bottom" / "top" / "left" / "right"; "bottom" (today's) without a taskbar or a known edge."""
    g = geometry() if g is None else g
    e = (g or {}).get("edge")
    return e if e in EDGES else "bottom"


def part(name, g=None):
    """The rectangle of a part of the bar ("start", "search", "clock", …), or None."""
    g = geometry() if g is None else g
    return _rect(((g or {}).get("parts") or {}).get(name)) if isinstance((g or {}).get("parts"), dict) else None


# ------------------------------------------------------------------------------ the work area
def _xprop_root(*names):
    if not os.environ.get("DISPLAY"):
        return {}
    try:
        r = subprocess.run(["xprop", "-root"] + list(names), capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return {}
    out = {}
    for line in r.stdout.splitlines():
        k, sep, v = line.partition("=")
        if sep:
            try:
                out[k.split("(")[0].strip()] = [int(x) for x in v.replace(",", " ").split()]
            except ValueError:
                pass
    return out


def x_workarea():
    """_NET_WORKAREA of the current desktop from the root window, or None."""
    p = _xprop_root("_NET_WORKAREA", "_NET_CURRENT_DESKTOP")
    wa, cur = p.get("_NET_WORKAREA"), (p.get("_NET_CURRENT_DESKTOP") or [0])[0]
    if wa and len(wa) >= 4 * (cur + 1):
        return wa[4 * cur:4 * cur + 4]
    if wa and len(wa) >= 4:
        return wa[:4]
    return None


def monitor():
    """The screen in screen pixels: a running Qt application's primary screen, else the root
    window's _NET_DESKTOP_GEOMETRY (one screen here), else None."""
    import sys
    qtgui = sys.modules.get("PyQt6.QtGui")
    if qtgui is not None and qtgui.QGuiApplication.instance() is not None:
        s = qtgui.QGuiApplication.primaryScreen()
        if s is not None:
            g, r = s.geometry(), s.devicePixelRatio()
            return [round(g.x() * r), round(g.y() * r), round(g.width() * r), round(g.height() * r)]
    d = _xprop_root("_NET_DESKTOP_GEOMETRY").get("_NET_DESKTOP_GEOMETRY")
    return [0, 0, d[0], d[1]] if d and len(d) >= 2 else None


def workarea(g=None):
    """[x, y, w, h] in screen pixels: the file's `workarea`, else _NET_WORKAREA of the current
    desktop, else the screen, else None (no display at all)."""
    g = geometry() if g is None else g
    return _rect((g or {}).get("workarea")) or x_workarea() or monitor()


# ------------------------------------------------------------------------------ the watch
class _Inotify:
    """The inotify part, shared by both flavours: arm(), read() -> True when the file may have
    changed (and re-arms itself when the folder came or went)."""

    def __init__(self, path):
        self.path = os.path.abspath(path)
        self.folder = os.path.dirname(self.path)
        self.name = os.fsencode(os.path.basename(self.path))
        self.libc = ctypes.CDLL(None, use_errno=True)
        self.fd = self.libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), "inotify_init1 failed")
        self.wd, self.watching, self.wakes = -1, None, 0
        self.arm()

    def arm(self):
        if self.wd >= 0:
            self.libc.inotify_rm_watch(self.fd, self.wd)
            self.wd = -1
        wd = self.libc.inotify_add_watch(self.fd, os.fsencode(self.folder), FOLDER_MASK)
        if wd >= 0:
            self.wd, self.watching = wd, self.folder
            return
        d = os.path.dirname(self.folder)                 # the folder is missing: wait for it above
        while d and d != os.path.dirname(d) and not os.path.isdir(d):
            d = os.path.dirname(d)
        wd = self.libc.inotify_add_watch(self.fd, os.fsencode(d or "/"), WAIT_MASK)
        self.wd, self.watching = wd, (d or "/") if wd >= 0 else None
        if os.path.isdir(self.folder):                   # it appeared in between
            self.arm()

    def read(self):
        self.wakes += 1
        try:
            data = os.read(self.fd, 65536)
        except OSError:
            return False
        hit, rearm, at = False, False, 0
        waiting = self.watching != self.folder
        want_dir = os.fsencode(os.path.basename(self.folder))
        while at + 16 <= len(data):
            wd, mask, _cookie, length = struct.unpack_from("iIII", data, at)
            name = data[at + 16:at + 16 + length].rstrip(b"\0")
            at += 16 + length
            if wd != self.wd:
                continue                                 # a watch already replaced (its IN_IGNORED after rm_watch)
            if mask & (IN_DELETE_SELF | IN_MOVE_SELF | IN_IGNORED):
                rearm, hit = True, True
            elif waiting:
                rearm = rearm or name == want_dir or os.path.isdir(self.folder) \
                    or os.path.isdir(os.path.join(self.watching, os.fsdecode(name)))   # a folder on the way came
            elif name == self.name:
                hit = True
        if rearm or (waiting and os.path.isdir(self.folder)):
            self.arm()
            hit = True
        return hit

    def close(self):
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1


class Watch:
    """The handle `watch()` returns. `close()` ends it (nothing is called after it); `wakes`
    counts how often the process was woken (the tests check a quiet file wakes nothing);
    `watching` is the folder watched now."""

    def __init__(self, callback, path=None, flavour=None):
        import sys
        self.callback = callback
        self.path = path or geometry_file()
        self.ino = _Inotify(self.path)
        self.last = geometry(self.path)
        self.live = True
        if flavour is None:
            qtcore = sys.modules.get("PyQt6.QtCore")
            flavour = "qt" if qtcore is not None and qtcore.QCoreApplication.instance() is not None else "glib"
        self.flavour = flavour
        if flavour == "qt":
            from PyQt6.QtCore import QCoreApplication, QSocketNotifier
            self._n = QSocketNotifier(self.ino.fd, QSocketNotifier.Type.Read, QCoreApplication.instance())
            self._n.activated.connect(self._ready)
        elif flavour == "glib":
            import gi
            gi.require_version("GLib", "2.0")
            from gi.repository import GLib
            self._GLib = GLib
            self._src = GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, self.ino.fd, GLib.IOCondition.IN, self._glib_ready)
        else:
            self.ino.close()
            raise ValueError("taskbar.watch: flavour 'qt' or 'glib', not %r" % (flavour,))

    @property
    def wakes(self):
        return self.ino.wakes

    @property
    def watching(self):
        return self.ino.watching

    def _glib_ready(self, *_a):
        self._ready()
        return self.live

    def _ready(self, *_a):
        if not self.live:
            return
        if not self.ino.read():
            return
        g = geometry(self.path)
        if g == self.last:
            return
        self.last = g
        try:
            self.callback(g)
        except Exception:
            import traceback
            traceback.print_exc()

    def close(self):
        if not self.live:
            return
        self.live = False
        if self.flavour == "qt":
            try:
                self._n.setEnabled(False)
                self._n.activated.disconnect()
                self._n.deleteLater()
            except (RuntimeError, TypeError):
                pass
            self._n = None
        else:
            try:
                self._GLib.source_remove(self._src)
            except Exception:
                pass
        self.ino.close()


def watch(callback, flavour=None, path=None):
    """Call `callback(geometry_or_None)` on the main loop after the taskbar's geometry changed
    (moved to another edge, resized, a part moved, quit: None, back: the dict). Called only when
    the parsed content differs from the last one seen. Returns a Watch; `close()` it."""
    return Watch(callback, path=path, flavour=flavour)
