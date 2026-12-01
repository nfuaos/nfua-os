"""Single instance + command socket (standard library only).

One line in, one line out, UTF-8 (surrogateescape both ways, so any file name survives), over
a Unix socket. A socket path longer than the kernel's 107 bytes works too (it is reached
through its folder, `/proc/self/fd/N/name`), as long as the file NAME itself is short:

    path = instance.socket_path("nfua-calc")           # $NFUA_CALC_SERVER overrides (tests)
    reply = instance.ask(path, "SHOW\tprogrammer")      # None = nobody there, "" = no answer
    if reply is None:                                   # we are the first: become the instance
        lock = instance.lock("nfua-calc")               # None = another copy is starting
        srv = instance.SelectLineServer(path, handler)  # or qt.instance / gtk.instance servers

    def handler(line, peer_pid):                        # -> reply text, or (reply, after)
        return "OK"

Model: nfua-clipboard/sockserver.py (plain non-blocking sockets instead of QLocalServer, which
was seen to stop handing over connections under load; stale socket removed only when nobody
answers on it; 0600 from the start; SO_PEERCRED), nfua-explorer/hooks.py `ask` (None vs ""),
nfua-clipboard `_single_instance` (flock held for the whole life, so two racing starts can
never both remove the socket).
"""

import fcntl
import os
import select
import socket
import struct
import threading
import time

MAX_LINE = 65536           # longest command line taken
IDLE_S = 5.0               # a client that sends no full line for this long is dropped
REPLY_TIMEOUT = 2.0
PING = "PING"              # answered by every LineServer ("PONG" unless the handler has its own answer)


def runtime_dir():
    """$XDG_RUNTIME_DIR, else /tmp (the convention of every existing copy)."""
    return os.environ.get("XDG_RUNTIME_DIR") or "/tmp"


def env_name(app, what):
    return "%s_%s" % ("".join(c if c.isalnum() else "_" for c in app).upper(), what)


def socket_path(app, per_display=False):
    """`$<APP>_SERVER` when set (a full path, or a bare name placed in the runtime folder),
    else `<runtime>/<app>-<uid>.sock`. per_display=True adds the display number, for programs
    that own a screen (desktop, taskbar): `<app>-<uid>-<n>.sock`."""
    name = os.environ.get(env_name(app, "SERVER"))
    if name:
        return name if name.startswith("/") else os.path.join(runtime_dir(), name + ".sock")
    name = "%s-%d" % (app, os.getuid())
    if per_display:
        name += "-" + display_id()
    return os.path.join(runtime_dir(), name + ".sock")


def display_id(display=None):
    """':0', ':0.0', 'host:0.0' -> '0'; no display -> 'none'."""
    d = os.environ.get("DISPLAY", "") if display is None else display
    d = d.rpartition(":")[2].split(".")[0]
    return d if d.isdigit() else "none"


def lock_path(app):
    """`<runtime>/<app>-<uid>.lock`; with `$<APP>_SERVER` set, next to that socket
    (`x.sock` -> `x.lock`), so a test or second profile with its own socket also has its own
    lock (since 0.1.1; before, the override moved the socket but not the lock)."""
    if os.environ.get(env_name(app, "SERVER")):
        p = socket_path(app)
        return (p[:-5] if p.endswith(".sock") else p) + ".lock"
    return os.path.join(runtime_dir(), "%s-%d.lock" % (app, os.getuid()))


LOCK_WAIT = 0.06           # how long lock() retries when the lock is taken without a holder's mark

# The holder's mark (since 0.1.13): besides the flock, the holder keeps an open-file-description
# lock on byte 0 of the lock file. It can be ASKED for without taking anything (F_OFD_GETLK), so
# a probe never stands in a start's way, and a start can tell a real holder from a probe.
_F_OFD_GETLK = getattr(fcntl, "F_OFD_GETLK", 36)
_F_OFD_SETLK = getattr(fcntl, "F_OFD_SETLK", 37)
_FLOCK = "hhqqi4x"         # struct flock (64-bit Linux): type, whence, start, len, pid


def _mark(fd):
    """Set the holder's mark on an fd that already holds the flock. False when it cannot be set
    (a file system without such locks): the flock alone still works, as before 0.1.13."""
    try:
        fcntl.fcntl(fd, _F_OFD_SETLK, struct.pack(_FLOCK, fcntl.F_WRLCK, os.SEEK_SET, 0, 1, 0))
        return True
    except (OSError, ValueError):
        return False


def _marked(fd):
    """True when ANOTHER open of the lock file holds the holder's mark. Takes nothing."""
    try:
        r = fcntl.fcntl(fd, _F_OFD_GETLK, struct.pack(_FLOCK, fcntl.F_WRLCK, os.SEEK_SET, 0, 1, 0))
        return struct.unpack(_FLOCK, r)[0] != fcntl.F_UNLCK
    except (OSError, ValueError):
        return False


def _held_pid(fd):
    try:
        return int(os.pread(fd, 32, 0).split()[0])
    except (OSError, ValueError, IndexError):
        return 0                             # held, but the holder wrote no pid


def lock(app=None, path=None, wait=LOCK_WAIT, display=None):
    """Take the app's lifetime lock (file: lock_path(app), which follows `$<APP>_SERVER`).
    Returns the open fd (keep it for the whole life of the
    process: it is released when the process ends, also on a crash) or None when another copy
    holds it.

    Since 0.1.13 a lock that is taken for an instant only (a `lock_pid()` probe of a copy older
    than 0.1.13, a status poll) no longer makes a start believe another copy is starting: when
    the lock is taken but carries no holder's mark, the attempt is repeated for up to `wait`
    seconds (0.06). A lock that carries the mark is a real holder: None at once.

    Since 0.2.38 the lock is also the resident start path's display gate (`x11.start_gate`): a
    holder that builds a Qt / GTK GUI waits for the X display (up to `$NFUA_DISPLAY_WAIT` s, 8)
    before its QApplication, and exits 75 (EX_TEMPFAIL, lock released) when the display never
    answers, instead of Qt's SIGABRT + core dump. DISPLAY None = only a GUI process (Qt's GUI
    part or GTK imported now or later) with `$DISPLAY` set; True = wait now; False = never.
    0.2.40: the display must accept this process (its Xauthority cookie), a window toolkit
    imported with no `$DISPLAY` at all is a 75 too, and the 75s in a row are bounded (the
    (TRIES + 2)th failure is an exit 0 + one line; `x11.require_display`)."""
    fd = os.open(path or lock_path(app), os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    end = None
    pause = 0.001
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            pass
        now = time.monotonic()
        if end is None:
            end = now + max(0.0, wait)
        if _marked(fd) or now >= end:
            os.close(fd)
            return None
        time.sleep(min(pause, max(0.0, end - now)))
        pause = min(pause * 2, 0.016)
    _mark(fd)
    try:
        os.ftruncate(fd, 0)
        os.pwrite(fd, b"%d\n" % os.getpid(), 0)
    except OSError:
        pass
    if display is not False:
        from nfua_common import x11
        try:
            x11.start_gate(app or os.path.basename(path or ""), force=display is True)
        except SystemExit:
            os.close(fd)
            raise
    return fd


def lock_pid(app=None, path=None):
    """Pid of the process that holds the app's lifetime lock (0 when it is held but holds no
    pid), or None when nobody does: how an
    app WITHOUT a command socket is found (`cli.run_hooks(..., sock=None, running=lambda:
    instance.lock_pid(app))`).

    Since 0.1.13 it does not take the lock at all when the holder carries the holder's mark
    (every copy that took the lock with 0.1.13 or later): the mark is only asked for. For a
    holder older than that, and when nobody holds the lock, it tries a SHARED lock for the
    instant of the check: two probes never see each other as a holder, and a start that meets
    the probe repeats its attempt (see `lock`)."""
    try:
        fd = os.open(path or lock_path(app), os.O_RDWR | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        if _marked(fd):
            return _held_pid(fd)
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError:
            return _held_pid(fd)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return None
    finally:
        os.close(fd)


SUN_PATH_MAX = 107         # bytes a socket path may have (struct sockaddr_un, without the final NUL)


class _Reach:
    """A socket path the kernel accepts. A path within the limit is used as it is. A longer
    one (a deep test folder, a long $XDG_RUNTIME_DIR) is reached through its folder: the
    folder is opened and the socket is named `/proc/self/fd/<n>/<file name>`, which is short.
    `with _Reach(path) as p: sock.connect(p)`."""

    def __init__(self, path):
        self.path, self.fd = path, None

    def __enter__(self):
        if len(os.fsencode(self.path)) <= SUN_PATH_MAX:
            return self.path
        folder, name = os.path.split(self.path)
        self.fd = os.open(folder or ".", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        short = "/proc/self/fd/%d/%s" % (self.fd, name)
        if len(os.fsencode(short)) > SUN_PATH_MAX:
            os.close(self.fd)
            self.fd = None
            raise OSError(36, "socket file name too long", self.path)
        return short

    def __exit__(self, *exc):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


def ask(path, message, timeout=2.5, connect_timeout=0.3):
    """One line to the running instance, its one-line answer back.
    None = none is running; "" = one took the connection but did not answer in time."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
    try:
        s.settimeout(connect_timeout)
        with _Reach(path) as p:
            s.connect(p)
    except OSError:
        s.close()                            # nobody listens: the socket must not be left to the collector
        return None
    try:
        s.settimeout(timeout)
        s.sendall((message.rstrip("\n") + "\n").encode("utf-8", "surrogateescape"))
        buf = b""
        while b"\n" not in buf:
            part = s.recv(65536)
            if not part:
                break
            buf += part
        return buf.split(b"\n", 1)[0].decode("utf-8", "surrogateescape")
    except OSError:
        return ""
    finally:
        s.close()


class Late(str):
    """A reply that is not the answer to the request itself: the running copy took the request
    while it was busy, and this is its answer to a later PING (the request was handled before
    it, in order). Behaves as the PING reply text; `isinstance(r, instance.Late)` tells."""


def deliver(path, message, wait=10.0, timeout=2.5, ping=PING, starting=False):
    """Give `message` to the running copy EXACTLY ONCE and tell busy from hung.

    A copy that is busy (loading a huge picture, a long file operation) takes the connection
    but cannot answer yet: the line is queued in its socket and will be handled when it is free
    again. Sending it a second time would do the thing twice. So after one unanswered send only
    PING is sent, until the copy answers or `wait` seconds have passed. Returns
      the reply            the copy answered the request,
      instance.Late(text)  it was busy, the request is done by now (text = its PING answer),
      ""                   it took the request and did not answer for `wait` seconds: hung,
      None                 nobody is there (or the copy ended after taking the request).
    starting=True: while NOBODY listens yet (a copy that holds the lock but is still starting)
    the request itself is tried again for the whole `wait`, which is safe because it was never
    taken. Only for a caller that KNOWS a copy is starting (it failed to get the lock): on a
    plain cold start it would wait the whole `wait` before the app shows. That is why the
    default is False since 0.1.14 (it was True; every app passed False by hand)."""
    end = time.monotonic() + wait
    sent = False
    while True:
        r = ask(path, ping if sent else message, timeout=min(timeout, max(0.2, end - time.monotonic())))
        if r:
            return Late(r) if sent else r
        if r is None and (sent or not starting):
            return None
        if r == "":
            sent = True                      # taken: never send it again
        if time.monotonic() >= end:
            return "" if sent else None
        time.sleep(0.05)


def hung_text(app, wait=10.0):
    """The one line every front end prints when `deliver` returned "" (then exit 1)."""
    return "%s is running but did not answer within %g seconds" % (app, wait)


def hand_over(path, message, wait=8.0, ok=lambda r: bool(r), timeout=2.5):
    """Give `message` to the instance that holds the lock but may still be starting: retried
    until `ok(reply)` or `wait` seconds passed. Returns the reply or None.

    Since 0.1.6 a request that was TAKEN but not answered (a busy copy) is not sent again:
    only PING follows, and the PING answer is returned (as `instance.Late`) once the copy is
    free. A request that was answered with something `ok` rejects ("ERR starting") is still
    retried, as before. For the busy / hung / nobody difference use `deliver`."""
    end = time.monotonic() + wait
    sent = False
    while True:
        r = ask(path, PING if sent else message, timeout=timeout)
        if sent and r:
            return Late(r)
        if not sent and r is not None and ok(r):
            return r
        if r == "":
            sent = True
        elif r is None and sent:
            return None                      # the copy ended (a QUIT that was taken, for one)
        if time.monotonic() >= end:
            return None
        time.sleep(0.05)


def listen_socket(path):
    """A listening, non-blocking socket on `path`, or None when someone already answers there.
    A stale file from a crashed process is removed only after a failed connect."""
    if os.path.lexists(path):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as t, _Reach(path) as p:
                t.settimeout(0.3)
                t.connect(p)
            return None
        except OSError:
            try:
                os.unlink(path)
            except OSError:
                pass
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
    old = os.umask(0o177)                    # socket file 0600 from the start
    try:
        with _Reach(path) as p:              # a path over the kernel limit is bound through its folder
            s.bind(p)
    except OSError:
        s.close()
        raise
    finally:
        os.umask(old)
    s.listen(128)
    s.setblocking(False)
    return s


def peer_pid(sock):
    try:
        return struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[0]
    except OSError:
        return 0


class Later:
    """A reply that comes later. The handler returns one when it cannot answer yet (the answer
    is "ok" only once the overlay is painted); the client's connection stays open, the event
    loop goes on, and the app answers when it knows:

        def handler(line, pid):
            if line == "SNIP":
                later = instance.Later(limit=2.5)
                overlay.start(on_painted=lambda: later.reply("ok"))
                return later

    `reply(text, after=None)` sends the answer and closes the connection; True when it was
    sent, False when it was too late (already answered, or the time limit passed). After
    `limit` seconds without an answer the server sends `fallback` ("" = the empty answer a
    client reads as "taken, no answer") and closes. Call `reply` on the server's own loop
    thread. It may be called before the handler has returned."""

    def __init__(self, limit=2.5, fallback=""):
        self.limit, self.fallback = float(limit), fallback
        self.done = False
        self._server = self._sock = None
        self._early = None

    def reply(self, text, after=None):
        if self.done:
            return False
        if self._server is None:                 # the handler has not returned yet
            self._early = (text, after)
            return True
        return self._server._finish(self, text, after)


class LineServer:
    """The server without an event loop. A subclass supplies three things:
    `_watch(fd, callback)` -> handle (call `callback()` when fd is readable),
    `_unwatch(handle)`, and a call to `reap()` about once a second.

    handler(line, peer_pid) returns the reply (str or bytes; a newline is added when missing)
    or (reply, after): `after()` runs once the reply is sent and the client is closed (use it
    for quit / restart, so the client always gets its answer first), or an `instance.Later`
    (the answer comes later, see there).

    PING: a handler should return None for lines it does not know. `PING` is then answered
    with `PONG`; it is also answered with `PONG` when the handler gave an `ERR ...` text for
    it. A handler with its own PING answer ("OK") keeps it."""

    def __init__(self, path, handler):
        self.path = path
        self.handler = handler
        self.clients = {}                    # fd -> [sock, watch handle, buffer, deadline]
        self.sock = None
        self.served = 0
        self._handle = None
        self.pending = {}                    # Later -> deadline (monotonic)
        self._closing = False

    def listen(self):
        """False when another process already answers on the path."""
        s = listen_socket(self.path)
        if s is None:
            return False
        self.sock = s
        self._closing = False
        self._handle = self._watch(s.fileno(), self._accept)
        return True

    def close(self):
        self._closing = True
        for fd in list(self.clients):
            self._drop(fd)
        for later in list(self.pending):
            self._finish(later, later.fallback, None)
        if self.sock is not None:
            self._unwatch(self._handle)
            self.sock.close()
            self.sock = None
            try:
                os.unlink(self.path)
            except OSError:
                pass

    def reap(self):
        now = time.monotonic()
        for fd, ent in list(self.clients.items()):
            if ent[3] < now:
                self._drop(fd)
        self._expire()

    def _expire(self):
        """Answer the deferred replies whose time limit has passed with their fallback."""
        now = time.monotonic()
        for later, deadline in list(self.pending.items()):
            if deadline <= now:
                self._finish(later, later.fallback, None)

    def _finish(self, later, reply, after):
        if later.done or later not in self.pending:
            return False
        del self.pending[later]
        later.done = True
        c, later._sock = later._sock, None
        self._send(c, reply)
        try:
            c.close()
        except OSError:
            pass
        self._activity()
        if after is not None:
            after()
        return True

    def _send(self, c, reply):
        if reply is None:
            reply = ""
        if isinstance(reply, str):
            reply = reply.encode("utf-8", "surrogateescape")
        if not reply.endswith(b"\n"):
            reply += b"\n"
        try:
            c.setblocking(True)
            c.settimeout(REPLY_TIMEOUT)
            c.sendall(reply)
        except OSError:
            pass
        self.served += 1

    def _after(self, seconds, callback):
        """Subclasses with a timer call `callback` after `seconds` (exact time limits for
        deferred replies); without one, `reap()` notices within about a second."""

    def busy(self):
        """True while a client is connected or a deferred reply is open: only then does a
        server need its once-a-second `reap()`. An idle server must not wake up at all."""
        return not self._closing and bool(self.clients or self.pending)

    def next_deadline(self):
        """Monotonic time of the next thing `reap()` has to do (a silent client to drop, a
        deferred reply to time out), or None when there is nothing: the ONE moment a server
        has to wake up by itself. Everything else comes from the sockets' own notifications."""
        if self._closing:
            return None
        times = [ent[3] for ent in self.clients.values()] + list(self.pending.values())
        return min(times) if times else None

    def _activity(self):
        """Called whenever `next_deadline()` may have changed: subclasses re-arm their one-shot
        reaper timer for that moment, or stop it."""

    # ------------------------------------------------------------------ internals
    def _accept(self, *_):
        while self.sock is not None:
            try:
                c, _addr = self.sock.accept()
            except OSError:                  # nothing waiting (or the socket is gone)
                return
            c.setblocking(False)
            fd = c.fileno()
            ent = [c, None, bytearray(), time.monotonic() + IDLE_S]
            self.clients[fd] = ent
            ent[1] = self._watch(fd, lambda *_a, fd=fd: self._readable(fd))
            self._activity()
            self._readable(fd)               # data may already be there

    def _readable(self, fd):
        ent = self.clients.get(fd)
        if ent is None:
            return
        c, _h, buf, _dl = ent
        while b"\n" not in buf:
            try:
                chunk = c.recv(8192)
            except (BlockingIOError, InterruptedError):
                return                       # wait for more
            except OSError:
                chunk = b""
            if not chunk:                    # client went away without a full line
                self._drop(fd)
                return
            buf += chunk
            if len(buf) > MAX_LINE and b"\n" not in buf:
                self._drop(fd)               # not a command
                return
        # surrogateescape on both ends: a file name that is not valid UTF-8 arrives as the
        # same str the sender had (os.fsdecode form), not with replacement characters
        line = bytes(buf.split(b"\n", 1)[0]).decode("utf-8", "surrogateescape").strip("\r")
        self._unwatch(ent[1])
        ent[1] = None
        after = None
        try:
            reply = self.handler(line, peer_pid(c))
            if isinstance(reply, tuple):
                reply, after = reply
        except Exception as e:               # a bad command must never take the server down
            reply = "ERR %s" % (str(e).replace("\n", " ") or type(e).__name__)
        if isinstance(reply, Later):             # the answer comes later: keep the connection, free the loop
            self.clients.pop(fd, None)
            reply._server, reply._sock = self, c
            self.pending[reply] = time.monotonic() + reply.limit
            if reply._early is not None:
                self._finish(reply, *reply._early)
            self._activity()                         # arms the one-shot for its time limit
            return
        if line == PING and (not reply or (isinstance(reply, (str, bytes)) and reply[:3] in ("ERR", b"ERR"))):
            reply = "PONG"                           # every server answers PING (see deliver)
        self._send(c, reply)
        self._drop(fd)
        if after is not None:
            after()

    def _drop(self, fd):
        ent = self.clients.pop(fd, None)
        if ent is None:
            return
        if ent[1] is not None:
            self._unwatch(ent[1])
        try:
            ent[0].close()
        except OSError:
            pass
        self._activity()

    # ------------------------------------------------------------------ for subclasses
    def _watch(self, fd, callback):
        raise NotImplementedError

    def _unwatch(self, handle):
        raise NotImplementedError


class SelectLineServer(LineServer):
    """LineServer with its own select() loop: for daemons without a GUI loop and for tests.
    `serve_forever()` blocks until `stop()`; `start_thread()` runs it in a daemon thread
    (the handler then runs in that thread)."""

    def __init__(self, path, handler):
        super().__init__(path, handler)
        self._watched = {}
        self._stop = False
        self._wake = os.pipe()

    def _watch(self, fd, callback):
        self._watched[fd] = callback
        return fd

    def _unwatch(self, handle):
        self._watched.pop(handle, None)

    def serve_forever(self):
        last = time.monotonic()
        while not self._stop:
            fds = list(self._watched) + [self._wake[0]]
            try:
                due = self.next_deadline()               # idle: sleep until a client or stop() wakes us
                wait = None if due is None else max(0.0, due - time.monotonic()) + 0.01
                ready, _, _ = select.select(fds, [], [], wait)
            except (OSError, ValueError):
                ready = []
            for fd in ready:
                if fd == self._wake[0]:
                    os.read(fd, 64)
                    continue
                cb = self._watched.get(fd)
                if cb:
                    cb()
            due = self.next_deadline()
            if due is not None and due <= time.monotonic():
                self.reap()
        self.close()

    def start_thread(self):
        t = threading.Thread(target=self.serve_forever, name="nfua-common-instance", daemon=True)
        t.start()
        return t

    def stop(self):
        self._stop = True
        try:
            os.write(self._wake[1], b"x")
        except OSError:
            pass
