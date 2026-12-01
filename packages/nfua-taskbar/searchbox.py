"""The taskbar's own search box (search.mode "box", M-39): real typing in the bar, the results in the Search
flyout right above it. The taskbar side of protocol P1 (the flyout side is nfua-search's, its README
"Taskbar search box (protocol P1)"), over the flyout's socket, one UTF-8 line per message:

    BOX x y w h        open the flyout in box mode against that root-pixel rectangle (the box); the
                       connection stays open, the flyout writes CLOSED on it when it hides
    BOXTEXT <text>     the box's whole text after every change ("" = the start page)
    BOXKEY <name>      Up / Down / Return / Escape / Tab / Right / Left (Shift+ / Ctrl+ in front)
    BOXCLOSE           close it (the box lost the keyboard: a click elsewhere)

Anything but "OK" to BOX (no flyout running, a flyout older than P1): the box falls back to the old click
that opens Search (search.command).

    path()             the flyout's socket ($NFUA_SEARCH_FLYOUT_SOCKET, else $NFUA_SEARCH_RUNTIME_DIR /
                       $XDG_RUNTIME_DIR / nfua-search-flyout-<uid>.sock, else the older name while only
                       it is there): the same rule as nfua-search's run.server_path()
    Link(on_closed)    one open BOX connection: open(rect) -> True when the flyout said OK; text(), key(),
                       close(); on_closed(why) once when the flyout or the socket ends it
No GTK here (GLib only)."""
import os
import socket

from gi.repository import GLib

KEYS = ("Up", "Down", "Return", "Escape", "Tab", "Right", "Left", "PageUp", "PageDown")


def path():
    e = lambda k: os.environ.get("NFUA_SEARCH_" + k)  # noqa: E731
    if e("FLYOUT_SOCKET"):
        return e("FLYOUT_SOCKET")
    rt = e("RUNTIME_DIR") or os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    try:
        __import__("wire")
        from nfua_common import apps as common_apps
        names = common_apps.names("nfua-search", "folder")
    except Exception:
        names = ["nfua-search"]
    ps = [os.path.join(rt, "%s-flyout-%d.sock" % (n, os.getuid())) for n in names]
    return next((p for p in ps if os.path.exists(p)), ps[0])


class Link:
    def __init__(self, on_closed):
        self.on_closed = on_closed
        self.sock = None
        self._watch = 0
        self._buf = b""
        self.sent = []                 # every line sent (tests, --status: the last few)
        self.error = None

    @property
    def open_(self):
        return self.sock is not None

    def open(self, rect, timeout=1.0):
        """BOX x y w h; True once the flyout answered OK (the connection then stays open)."""
        self.close(send=False)
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(timeout)
            s.connect(path())
            line = "BOX %d %d %d %d\n" % tuple(int(v) for v in rect)
            s.sendall(line.encode())
            self._note(line)
            reply = b""
            while not reply.endswith(b"\n") and len(reply) < 4096:
                chunk = s.recv(4096)
                if not chunk:
                    break
                reply += chunk
        except OSError as e:
            self.error = "flyout socket: %s" % (e.strerror or e)
            try:
                s.close()
            except Exception:
                pass
            return False
        first, _sep, rest = reply.partition(b"\n")
        if first.strip() != b"OK":
            self.error = "flyout answered %r (no box mode: the click opens Search)" % first.strip().decode("utf-8", "replace")
            s.close()
            return False
        self.error = None
        s.setblocking(False)
        self.sock = s
        self._buf = rest
        self._watch = GLib.io_add_watch(s.fileno(), GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN | GLib.IOCondition.HUP
                                        | GLib.IOCondition.ERR, self._readable)
        if self._buf:
            self._lines()
        return True

    def _note(self, line):
        self.sent = (self.sent + [line.rstrip("\n")])[-40:]

    def send(self, line):
        if self.sock is None:
            return False
        try:
            self.sock.sendall((line.replace("\n", " ") + "\n").encode("utf-8"))
        except (BlockingIOError, InterruptedError):
            try:                                          # a full socket buffer: wait for it once
                self.sock.setblocking(True)
                self.sock.settimeout(0.5)
                self.sock.sendall((line.replace("\n", " ") + "\n").encode("utf-8"))
                self.sock.setblocking(False)
            except OSError:
                self._end("socket")
                return False
        except OSError:
            self._end("socket")
            return False
        self._note(line)
        return True

    def text(self, text):
        return self.send("BOXTEXT " + text)

    def key(self, name):
        return self.send("BOXKEY " + name)

    def close(self, send=True):
        """BOXCLOSE (when asked) and hang up; no on_closed call (we ended it)."""
        if self.sock is None:
            return
        if send:
            self.send("BOXCLOSE")
        self._drop()

    def _drop(self):
        if self._watch:
            GLib.source_remove(self._watch)
            self._watch = 0
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None
        self._buf = b""

    def _end(self, why):
        if self.sock is None:
            return
        self._drop()
        self.on_closed(why)

    def _readable(self, *_a):
        if self.sock is None:
            self._watch = 0
            return False
        try:
            chunk = self.sock.recv(4096)
        except (BlockingIOError, InterruptedError):
            return True
        except OSError:
            chunk = b""
        if not chunk:
            self._watch = 0                               # (the source goes with this False)
            self._end("hung up")
            return False
        self._buf += chunk
        self._lines()
        return self.sock is not None

    def _lines(self):
        while b"\n" in self._buf and self.sock is not None:
            line, _sep, self._buf = self._buf.partition(b"\n")
            if line.strip() == b"CLOSED":
                self._end("closed")
                return
            if line.strip().startswith(b"ERR no box open"):     # the flyout's box mode ended without a word
                self._end("no box")                              # reaching us: stop typing into nothing
                return
            # OK (and other ERR answers) to BOXTEXT / BOXKEY: nothing to do
