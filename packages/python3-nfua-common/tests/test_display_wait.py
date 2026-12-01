#!/usr/bin/python3
"""0.2.38 / 0.2.40: the X display wait at a resident's start (`x11.wait_for_display`, `x11.require_display`,
the display gate in `instance.lock()`).

Stand-in X servers (a socket that answers the connection setup the way we tell it) and private
Xvfb servers on a free display number from :900 up, started by this file and ended by pid. No
real display is ever named: the harness rule in `probe()` refuses :0 to :99, and every child gets
its DISPLAY from this file. Children inherit the harness's RLIMIT_CORE of 1 byte."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702
import io
import random
import resource
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import os
import contextlib

from nfua_common import instance, x11  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
from nfua_common.testing.hidden import Session  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
t = Checks("display wait")
BASE = os.path.join(os.environ.get("XDG_CACHE_HOME") or tempfile.gettempdir(), "display-wait-test")
os.makedirs(BASE, exist_ok=True)
TMP = tempfile.mkdtemp(prefix="dw-", dir=BASE)
COOKIE = bytes(range(16))


class FakeX:
    """A stand-in X server on a socket path: MODE "ok" answers the setup with Success, "refuse"
    with Failed + a reason, "silent" reads and never answers. Keeps every request it got."""

    def __init__(self, path, mode="ok"):
        self.path, self.mode = path, mode
        self.requests = []
        self.sock = None

    def start(self):
        if os.path.exists(self.path):
            os.unlink(self.path)
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(self.path)
        self.sock.listen(16)
        threading.Thread(target=self._loop, daemon=True).start()
        return self

    def _loop(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(c,), daemon=True).start()

    def _one(self, c):
        try:
            c.settimeout(3)
            head = c.recv(12)
            n, d = struct.unpack("<HH", head[6:10]) if len(head) >= 10 else (0, 0)
            rest = b""
            need = (n + (-n % 4)) + (d + (-d % 4))
            while len(rest) < need:
                chunk = c.recv(need - len(rest))
                if not chunk:
                    break
                rest += chunk
            self.requests.append(head + rest)
            if self.mode == "ok":
                c.sendall(struct.pack("<BxHHH", 1, 11, 0, 0))
            elif self.mode == "refuse":
                why = b"No protocol specified\n"
                c.sendall(struct.pack("<BBHHH", 0, len(why), 11, 0, (len(why) + 3) // 4) + why + b"\0" * (-len(why) % 4))
            else:
                time.sleep(2.5)
        except OSError:
            pass
        finally:
            c.close()

    def stop(self):
        if self.sock:
            self.sock.close()
        try:
            os.unlink(self.path)
        except OSError:
            pass


@contextlib.contextmanager
def stderr_lines():
    buf = io.StringIO()
    old = sys.stderr
    sys.stderr = buf
    out = []
    try:
        yield out
    finally:
        sys.stderr = old
        out.extend(line for line in buf.getvalue().splitlines() if line.strip())


def xauth_file(path, entries):
    with open(path, "wb") as f:
        for fam, addr, num, name, data in entries:
            f.write(struct.pack(">H", fam))
            for part in (addr, num, name, data):
                f.write(struct.pack(">H", len(part)) + part)
    return path


def test_parse():
    t.eq(x11.parse_display(":905"), ("", 905, ""), "parse :905")
    t.eq(x11.parse_display(":905.0"), ("", 905, ""), "parse :905.0 (screen dropped)")
    t.eq(x11.parse_display("unix:7"), ("", 7, ""), "parse unix:7 = this machine")
    t.eq(x11.parse_display("box.lan:3.1"), ("box.lan", 3, ""), "parse host:N.S")
    t.eq(x11.parse_display(""), None, "parse empty = None")
    t.eq(x11.parse_display("garbage"), None, "parse without a colon = None")
    t.eq(x11.parse_display("host::0"), None, "parse DECnet = None")
    t.eq(x11.parse_display("/nonexistent/sock:4"), ("", 4, "/nonexistent/sock"), "parse a socket path with :N")


def test_cookie():
    me = socket.gethostname().encode()
    p = xauth_file(os.path.join(TMP, "xa1"), [
        (256, b"other-host", b"905", x11._COOKIE, b"\1" * 16),          # another machine: skipped
        (256, me, b"904", x11._COOKIE, b"\2" * 16),                     # another display: skipped
        (256, me, b"905", x11._COOKIE, COOKIE),                         # this one
        (65535, b"", b"", x11._COOKIE, b"\3" * 16)])
    t.eq(x11._cookie("", 905, p), (x11._COOKIE, COOKIE), "Xauthority: the entry for this host and number")
    t.eq(x11._cookie("", 77, p), (x11._COOKIE, b"\3" * 16), "Xauthority: a wildcard entry for any other number")
    t.eq(x11._cookie("", 905, os.path.join(TMP, "none")), (b"", b""), "no Xauthority file: no cookie")
    trunc = os.path.join(TMP, "xa-trunc")
    with open(p, "rb") as f, open(trunc, "wb") as g:
        g.write(f.read()[:7])
    t.eq(x11._cookie("", 905, trunc), (b"", b""), "a cut-off Xauthority file: no cookie, no error")


def test_probe():
    path = os.path.join(TMP, "fx-ok")
    s = FakeX(path).start()
    xa = xauth_file(os.path.join(TMP, "xa2"), [(65535, b"", b"", x11._COOKIE, COOKIE)])
    os.environ["XAUTHORITY"] = xa
    try:
        ok, why = x11.probe(path)
        t.ok(ok and why == "", "probe: a server that accepts = (True, '')", why)
        req = s.requests[-1] if s.requests else b""
        t.eq(req[:1], b"l", "probe: the setup request is little-endian")
        t.ok(x11._COOKIE in req and COOKIE in req, "probe: the Xauthority cookie is sent")
    finally:
        os.environ.pop("XAUTHORITY", None)
        s.stop()
    path = os.path.join(TMP, "fx-no")
    s = FakeX(path, "refuse").start()
    try:
        ok, why = x11.probe(path)
        t.ok(not ok and "No protocol specified" in why, "probe: a refusal gives the server's reason", why)
    finally:
        s.stop()
    path = os.path.join(TMP, "fx-silent")
    s = FakeX(path, "silent").start()
    try:
        t0 = time.monotonic()
        ok, why = x11.probe(path, timeout=0.3)
        dt = time.monotonic() - t0
        t.ok(not ok and "no answer" in why and dt < 1.0,
             "probe: a server that accepts but never answers costs one timeout, not for ever", "%s %.2f s" % (why, dt))
    finally:
        s.stop()
    ok, why = x11.probe(os.path.join(TMP, "nothing-here"))
    t.ok(not ok and why.startswith("cannot connect"), "probe: no server = cannot connect", why)
    for real in (":0", ":1", ":99", "unix:0"):
        t0 = time.monotonic()
        ok, why = x11.probe(real)
        t.ok(not ok and "never connects" in why and time.monotonic() - t0 < 0.05,
             "probe: inside a harness %s is never tried" % real, why)


def test_wait_late_standin():
    path = os.path.join(TMP, "fx-late")
    s = FakeX(path)
    threading.Timer(1.0, s.start).start()
    try:
        with stderr_lines() as lines:
            t0 = time.monotonic()
            ok = x11.wait_for_display(path, timeout=5, interval=0.05)
            dt = time.monotonic() - t0
        t.ok(ok and 0.9 <= dt < 3.0, "wait: a display that comes after 1 s is waited for", "%s %.2f s" % (ok, dt))
        t.eq(len(lines), 2, "wait: about 20 retries log 2 lines (waiting, answered), not one per try", lines)
        t.ok(any("answered after" in x for x in lines), "wait: the success after retries is logged", lines)
    finally:
        s.stop()


def test_wait_never():
    path = os.path.join(TMP, "fx-never")
    with stderr_lines() as lines:
        t0 = time.monotonic()
        ok = x11.wait_for_display(path, timeout=1.2, interval=0.05)
        dt = time.monotonic() - t0
    t.ok(not ok and 1.1 <= dt < 2.0, "wait: no display = False within the timeout", "%s %.2f s" % (ok, dt))
    t.eq(len(lines), 2, "wait: giving up after many tries logs 2 lines", lines)
    t.ok(x11.last_problem.startswith("cannot connect"), "wait: last_problem says why", x11.last_problem)
    with stderr_lines() as lines:
        t0 = time.monotonic()
        ok = x11.wait_for_display(":0", timeout=5)
    t.ok(not ok and time.monotonic() - t0 < 0.05 and not lines,
         "wait: :0 inside a harness = False at once, silent, never tried", lines)
    t.ok(not x11.wait_for_display("", timeout=5), "wait: no DISPLAY = False at once")


def test_wait_ready_costs_nothing():
    path = os.path.join(TMP, "fx-ready")
    s = FakeX(path).start()
    try:
        with stderr_lines() as lines:
            times = []
            for _i in range(20):
                t0 = time.monotonic()
                ok = x11.wait_for_display(path)
                times.append(time.monotonic() - t0)
        times.sort()
        end = time.monotonic() + 2
        while len(s.requests) < 20 and time.monotonic() < end:      # the stand-in's threads note them late
            time.sleep(0.01)
        t.ok(ok and times[10] < 0.02, "wait: a display that is there = one connection setup (median %.2f ms)" % (times[10] * 1000))
        t.eq(len(s.requests), 20, "wait: one connection per call when the display is there")
        t.ok(all(r[:1] == b"l" for r in s.requests),
             "0.2.40: the first try is the full connection setup (a server that would refuse us is never taken)")
        t.eq(lines, [], "wait: nothing is logged when the display is there")
    finally:
        s.stop()


def test_require_and_gate_inprocess():
    env = dict(os.environ)
    try:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        os.environ["DISPLAY"] = os.path.join(TMP, "nothing")
        t0 = time.monotonic()
        t.ok(x11.require_display("t") is True and time.monotonic() - t0 < 0.05,
             "require_display: a non-X program (offscreen) never waits")
        os.environ["QT_QPA_PLATFORM"] = "xcb"
        os.environ["NFUA_DISPLAY_WAIT"] = "0"
        t.ok(x11.require_display("t") is True, "require_display: NFUA_DISPLAY_WAIT=0 switches it off")
        os.environ["NFUA_DISPLAY_WAIT"] = "0.4"
        with stderr_lines() as lines:
            try:
                x11.require_display("standin-app")
                rc = None
            except SystemExit as e:
                rc = e.code
        t.eq(rc, 75, "require_display: no display = SystemExit(75)")
        t.ok(any(x.startswith("standin-app: no X display") and "exit 75" in x for x in lines),
             "require_display: one clear line names the app, the display and the exit code", lines)
        t.eq(x11.wait_seconds(), 0.4, "wait_seconds follows NFUA_DISPLAY_WAIT")
        os.environ["NFUA_DISPLAY_WAIT"] = "junk"
        t.eq(x11.wait_seconds(), 8.0, "wait_seconds: a bad value = the default 8 s")
    finally:
        os.environ.clear()
        os.environ.update(env)


CHILD = r"""
import os, sys, time
sys.path.insert(0, sys.argv[1])
order = sys.argv[2]
from nfua_common import instance
if order == "qt-first":
    from PyQt6.QtWidgets import QApplication, QWidget
fd = instance.lock("standin-resident-" + order)
print("LOCKED", fd is not None, round(time.monotonic() - float(sys.argv[3]), 2), flush=True)
if order in ("lock-first", "headless"):
    if order == "headless":
        print("HEADLESS-RUNNING", flush=True)
        sys.exit(0)
    from PyQt6.QtWidgets import QApplication, QWidget
app = QApplication(["standin-resident"])
w = QWidget(); w.resize(120, 80); w.show(); app.processEvents()
print("UP", app.platformName(), os.environ.get("DISPLAY"), int(w.winId()) > 0, flush=True)
"""


def child(order, display, wait=None, extra=None):
    env = {k: v for k, v in os.environ.items() if k not in ("WAYLAND_DISPLAY",)}
    env.update(DISPLAY=display, QT_QPA_PLATFORM="xcb", QT_ENABLE_HIGHDPI_SCALING="0",
               XAUTHORITY=os.path.join(TMP, "no-xauthority"))
    if display is None:
        env.pop("DISPLAY")
    env.pop("QT_SCREEN_SCALE_FACTORS", None)
    if wait is not None:
        env["NFUA_DISPLAY_WAIT"] = str(wait)
    env.update(extra or {})
    script = os.path.join(TMP, "child.py")
    with open(script, "w") as f:
        f.write(CHILD)
    t0 = time.monotonic()
    p = subprocess.Popen([sys.executable, script, ROOT, order, repr(t0)], env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return p, t0


def free_display():
    nums = list(range(900, 1000))
    random.shuffle(nums)
    for n in nums:
        if not Session.display_taken(n):
            return n
    raise RuntimeError("no free display number in :900-:999")


def start_xvfb(n, extra=()):
    r, w = os.pipe()
    p = subprocess.Popen(["Xvfb", ":%d" % n, "-nolisten", "tcp", "-screen", "0", "320x240x24", "-displayfd", str(w)]
                         + list(extra),
                         pass_fds=(w,), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.close(w)
    got = b""
    end = time.monotonic() + 10
    while time.monotonic() < end and not got.endswith(b"\n"):
        import select
        if select.select([r], [], [], 0.2)[0]:
            chunk = os.read(r, 16)
            if not chunk:
                break
            got += chunk
    os.close(r)
    return p, got.strip().decode() == str(n)


def stop(p):
    if p and p.poll() is None:
        p.send_signal(signal.SIGTERM)
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def test_late_xvfb(order):
    n = free_display()
    p, t0 = child(order, ":%d" % n, wait=12)
    time.sleep(2.5)
    t.ok(p.poll() is None, "late X (%s): the resident is still waiting 2.5 s in, not aborted" % order)
    xv, ready = start_xvfb(n)
    try:
        t.ok(ready, "late X (%s): private Xvfb :%d came up" % (order, n))
        try:
            out, err = p.communicate(timeout=20)
        except subprocess.TimeoutExpired:
            p.kill()
            out, err = p.communicate()
        dt = time.monotonic() - t0
        t.eq(p.returncode, 0, "late X (%s): the resident ends normally" % order, err[-400:])
        t.ok("UP xcb :%d True" % n in out, "late X (%s): the resident came up on the late display (%.1f s)" % (order, dt),
             out + err[-300:])
        waits = [x for x in err.splitlines() if x.startswith("nfua_common.x11:")]
        t.eq(len(waits), 2, "late X (%s): the wait is logged once (+ the answer), not per try" % order, waits)
    finally:
        stop(p)
        stop(xv)


def test_no_x_ever():
    n = free_display()
    p, t0 = child("qt-first", ":%d" % n, wait=2)
    out, err = p.communicate(timeout=30)
    dt = time.monotonic() - t0
    t.eq(p.returncode, 75, "no X ever: exit 75 (EX_TEMPFAIL), not SIGABRT", err[-400:])
    t.ok(1.9 <= dt < 5.0, "no X ever: it gives up within the timeout (%.1f s for 2 s)" % dt)
    t.ok("standin-resident-qt-first: no X display :%d after 2 s" % n in err, "no X ever: one clear line", err[-400:])
    t.ok("could not connect to display" not in err and "core dumped" not in err, "no X ever: no Qt abort text")
    soft, hard = resource.getrlimit(resource.RLIMIT_CORE)
    t.ok(soft <= 1, "no X ever: core dumps are off for the children (RLIMIT_CORE %d)" % soft)
    p, t0 = child("lock-first", ":%d" % n, wait=1)
    out, err = p.communicate(timeout=30)
    t.eq(p.returncode, 75, "no X ever, lock before the Qt import: exit 75 at the import", err[-400:])
    t.ok("LOCKED True" in out and "UP" not in out, "no X ever, lock first: the lock was taken, no GUI built", out)


def test_headless_holder():
    n = free_display()
    p, t0 = child("headless", ":%d" % n, wait=6)
    out, err = p.communicate(timeout=30)
    dt = time.monotonic() - t0
    t.ok(p.returncode == 0 and "HEADLESS-RUNNING" in out and dt < 3,
         "a headless lock holder (no Qt GUI, no GTK) never waits for the display (%.1f s)" % dt, err[-300:])
    t.ok(not [x for x in err.splitlines() if "nfua_common.x11" in x], "a headless lock holder logs nothing", err)


def test_ready_xvfb():
    n = free_display()
    xv, ready = start_xvfb(n)
    try:
        t.ok(ready, "ready X: private Xvfb :%d came up" % n)
        lib = x11._x()
        wm = lib.XOpenDisplay(b":%d" % n)          # a running session always has clients (the window manager)
        times = []
        for _i in range(20):
            t0 = time.monotonic()
            ok = x11.wait_for_display(":%d" % n)
            times.append(time.monotonic() - t0)
        times.sort()
        t.ok(ok and times[10] < 0.005, "ready X: a real server answers the first try (full setup) at once "
             "(median %.2f ms, worst %.2f ms)" % (times[10] * 1000, times[-1] * 1000))
        if wm:
            lib.XCloseDisplay(wm)

        def app_connect(before):
            out = []
            for _i in range(6):
                time.sleep(0.15)
                if before:
                    before()
                t0 = time.perf_counter()
                d = lib.XOpenDisplay(b":%d" % n)
                out.append(time.perf_counter() - t0)
                if d:
                    lib.XCloseDisplay(d)
            return sorted(out)[3]
        lone = app_connect(lambda: x11.wait_for_display(":%d" % n))
        wm = lib.XOpenDisplay(b":%d" % n)          # a running session always has clients (the window manager)
        try:
            bare = app_connect(None)
            gated = app_connect(lambda: x11.wait_for_display(":%d" % n))
        finally:
            if wm:
                lib.XCloseDisplay(wm)
        t.ok(wm and gated - bare < 0.005, "ready X with another client (as in a session): the app's own connect right "
             "after the full-setup wait is not slowed (%.2f ms vs %.2f ms without the wait)" % (gated * 1000, bare * 1000))
        t.ok(True, "ready X (for the record): with NO other client the server resets after the probe closes, the next "
             "connect takes %.2f ms (a test screen only)" % (lone * 1000))
        p, t0 = child("qt-first", ":%d" % n, wait=8)
        out, err = p.communicate(timeout=30)
        t.ok(p.returncode == 0 and "UP xcb :%d True" % n in out, "ready X: the resident comes up", err[-300:])
        t.ok(not [x for x in err.splitlines() if x.startswith("nfua_common.x11:")], "ready X: nothing logged", err)
        line = [x for x in out.splitlines() if x.startswith("LOCKED")]
        t.ok(line and float(line[0].split()[2]) < 2.0, "ready X: lock + probe at normal speed", line)
        saved = dict(os.environ)
        try:
            os.environ["QT_QPA_PLATFORM"] = "xcb"
            os.environ["DISPLAY"] = ":%d" % n
            wm = lib.XOpenDisplay(b":%d" % n)
            lk = os.path.join(TMP, "gate.lock")
            ts = {}
            for mode in (False, True):
                best = 1e9
                for _i in range(15):
                    t0 = time.perf_counter()
                    fd = instance.lock(path=lk, display=mode)
                    best = min(best, time.perf_counter() - t0)
                    os.close(fd)
                ts[mode] = best
            if wm:
                lib.XCloseDisplay(wm)
            t.ok(ts[True] - ts[False] < 0.01, "ready X: the gate adds %.2f ms to lock() (one connection setup)"
                 % ((ts[True] - ts[False]) * 1000))
        finally:
            os.environ.clear()
            os.environ.update(saved)
    finally:
        stop(xv)


def test_lock_display_false():
    env = dict(os.environ)
    try:
        os.environ["QT_QPA_PLATFORM"] = "xcb"
        os.environ["DISPLAY"] = os.path.join(TMP, "nothing")
        t0 = time.monotonic()
        fd = instance.lock(path=os.path.join(TMP, "f.lock"), display=False)
        t.ok(fd is not None and time.monotonic() - t0 < 0.2, "lock(display=False) never waits")
        os.close(fd)
        os.environ["NFUA_DISPLAY_WAIT"] = "0.3"
        with stderr_lines():
            try:
                instance.lock(path=os.path.join(TMP, "t.lock"), display=True)
                rc = None
            except SystemExit as e:
                rc = e.code
        t.eq(rc, 75, "lock(display=True) waits now and exits 75 without a display")
        fd = instance.lock(path=os.path.join(TMP, "t.lock"), display=False)
        t.ok(fd is not None, "after exit 75 the lock was released (a new holder gets it)")
        os.close(fd)
    finally:
        os.environ.clear()
        os.environ.update(env)


# ---- 0.2.40: the server must accept US; bounded 75s in a row -------------------------------------

def cookie_file(name, cookie, n):
    return xauth_file(os.path.join(TMP, name), [(65535, b"", str(n).encode(), x11._COOKIE, cookie)])


def test_auth_xvfb():
    """A private Xvfb with access control (-auth: only the cookie in its file): the state at a relog /
    user switch, when :N's socket belongs to a server that does not serve this user. 0.2.38 took a
    bare socket connect on its first try, so Qt's xcb got "Authorization required" and aborted."""
    n = free_display()
    good = bytes(range(100, 116))
    server = cookie_file("server-auth-%d" % n, good, n)
    xv, ready = start_xvfb(n, ["-auth", server])
    try:
        t.ok(ready, "auth X: private Xvfb :%d with -auth came up" % n)
        cases = (("wrong cookie", cookie_file("wrong-%d" % n, b"\x07" * 16, n)),
                 ("no cookie", os.path.join(TMP, "no-xauthority-%d" % n)))
        for label, xa in cases:
            os.environ["XAUTHORITY"] = xa
            try:
                ok, why = x11.probe(":%d" % n)
            finally:
                os.environ.pop("XAUTHORITY", None)
            t.ok(not ok and why.startswith("refused"), "auth X, %s: probe = refused (the server's reason)" % label, why)
            for order in ("qt-first", "lock-first"):
                p, t0 = child(order, ":%d" % n, wait=1, extra={"XAUTHORITY": xa})
                out, err = p.communicate(timeout=30)
                t.eq(p.returncode, 75, "auth X, %s, %s: exit 75, not Qt's SIGABRT (rc -6)" % (label, order), err[-400:])
                t.ok("no X display :%d after 1 s (refused" % n in err and "exit 75" in err,
                     "auth X, %s, %s: the one clear line says refused" % (label, order), err[-400:])
                t.ok("could not connect to display" not in err and "UP" not in out,
                     "auth X, %s, %s: no Qt abort text, no GUI built" % (label, order), (out + err)[-400:])
        right = cookie_file("right-%d" % n, good, n)
        p, t0 = child("qt-first", ":%d" % n, wait=4, extra={"XAUTHORITY": right})
        out, err = p.communicate(timeout=30)
        t.ok(p.returncode == 0 and "UP xcb :%d True" % n in out, "auth X, the right cookie: the resident comes up",
             (out + err)[-400:])
        t.ok(not [x for x in err.splitlines() if x.startswith("nfua_common.x11:")], "auth X, right cookie: nothing logged", err)
    finally:
        stop(xv)


def test_silent_child():
    """A socket that takes the connection and never answers: 0.2.38's socket-only first try said
    True and Qt's own connect then hung on the silent server."""
    path = os.path.join(TMP, "fx-silent-child")
    s = FakeX(path, "silent").start()
    try:
        p, t0 = child("qt-first", path, wait=1.5)
        try:
            out, err = p.communicate(timeout=20)
        except subprocess.TimeoutExpired:
            p.kill()
            out, err = p.communicate()
        dt = time.monotonic() - t0
        t.eq(p.returncode, 75, "silent server: exit 75 in bounded time (%.1f s), no hang" % dt, err[-400:])
        t.ok("no answer within" in err and dt < 8, "silent server: the line says no answer", err[-300:])
    finally:
        s.stop()


def test_no_display_child():
    """DISPLAY not set at all: a GUI lock holder ends with the line + 75 at its first window toolkit
    import (0.2.38's gate did nothing; Qt aborted)."""
    for order in ("qt-first", "lock-first"):
        p, t0 = child(order, None, wait=3)
        out, err = p.communicate(timeout=30)
        t.eq(p.returncode, 75, "no DISPLAY, %s: exit 75, not SIGABRT" % order, err[-400:])
        t.ok("no X display (DISPLAY not set)" in err and "could not connect" not in err and "UP" not in out,
             "no DISPLAY, %s: one clear line, no Qt abort" % order, (out + err)[-400:])
        t.ok(time.monotonic() - t0 < 5, "no DISPLAY, %s: at once (no wait can help)" % order)
    p, t0 = child("headless", None, wait=3)
    out, err = p.communicate(timeout=30)
    t.ok(p.returncode == 0 and "HEADLESS-RUNNING" in out, "no DISPLAY, a headless lock holder runs on", err[-300:])
    code = ("import sys; sys.path.insert(0, %r)\nfrom nfua_common import instance\nfd = instance.lock('standin-qtgui-only')\n"
            "from PyQt6.QtGui import QColor\nprint('COLOUR', QColor('#123456').name(), flush=True)\n" % ROOT)
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
    env["QT_QPA_PLATFORM"] = "xcb"
    r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=30)
    t.ok(r.returncode == 0 and "COLOUR #123456" in r.stdout,
         "no DISPLAY, a lock holder that only uses Qt's colour / image classes is untouched", r.stderr[-300:])
    env["WAYLAND_DISPLAY"] = "standin-wayland-0"
    code2 = code.replace("from PyQt6.QtGui import QColor", "import PyQt6.QtWidgets\nfrom PyQt6.QtGui import QColor")
    r = subprocess.run([sys.executable, "-c", code2], env=env, capture_output=True, text=True, timeout=30)
    t.ok(r.returncode == 0 and "COLOUR" in r.stdout, "no DISPLAY but a Wayland display: the gate stays out", r.stderr[-300:])


def run_runs(app, display, runs, run_dir, tries=None, wait=0.3, extra=None, via_shell=False):
    """RUNS starts of a stand-in resident on DISPLAY, one after another as a restarter would; their exit codes."""
    script = os.path.join(TMP, "require.py")
    with open(script, "w") as f:
        f.write("import sys\nsys.path.insert(0, sys.argv[1])\nfrom nfua_common import x11\n"
                "x11.require_display(sys.argv[2])\nprint('UP', flush=True)\n")
    env = {k: v for k, v in os.environ.items() if k not in ("WAYLAND_DISPLAY",)}
    env.update(QT_QPA_PLATFORM="xcb", NFUA_DISPLAY_WAIT=str(wait), XDG_RUNTIME_DIR=run_dir,
               XAUTHORITY=os.path.join(TMP, "no-xauthority"))
    if display is None:
        env.pop("DISPLAY", None)
    else:
        env["DISPLAY"] = display
    if tries is not None:
        env[instance.env_name(app, "DISPLAY_TRIES")] = str(tries)
    env.update(extra or {})
    out = []
    for _i in range(runs):
        argv = [sys.executable, script, ROOT, app]
        if via_shell:                       # another parent: sh runs it (and stays, as a launcher does)
            argv = ["sh", "-c", '"$0" "$@"; exit $?'] + argv
        r = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=30)
        out.append((r.returncode, r.stderr))
    return out


def test_counter_runs():
    """The restart loop of a systemd unit (Restart=on-failure): consecutive 75s are counted per app in
    the runtime folder; the (TRIES + 2)th failure in a row exits 0 (the unit leaves it alone)."""
    app = "nfua-standin-restarted"
    run_dir = tempfile.mkdtemp(prefix="run-", dir=TMP)
    os.chmod(run_dir, 0o700)
    nothing = os.path.join(TMP, "no-server-here")
    res = run_runs(app, nothing, 5, run_dir, tries=2)
    t.eq([rc for rc, _e in res], [75, 75, 75, 0, 75],
         "counter, TRIES 2: 75 75 75, then exit 0 at the 4th failure in a row; a later start has a fresh budget")
    t.ok("after 4 tries in a row" in res[3][1] and "giving up: exit 0" in res[3][1], "counter: the give-up line", res[3][1])
    t.ok(all("exit 75 so it can be started again" in e for rc, e in res if rc == 75),
         "counter: every 75 keeps 0.2.38's one line", [e for _r, e in res])
    fp = x11.fails_path(app, {"XDG_RUNTIME_DIR": run_dir})
    t.ok(fp.startswith(run_dir + "/nfua/display-wait/") and fp.endswith(".fails"), "counter file in the runtime folder", fp)
    t.eq(len(open(fp).read().split()), 4, "counter file: count, time, display, restarter")
    # a success in between clears the count
    srv = os.path.join(TMP, "fx-counter-ok")
    s = FakeX(srv).start()
    try:
        res = run_runs(app, srv, 1, run_dir, tries=2)
        t.ok(res[0][0] == 0 and not os.path.exists(fp), "counter: a successful connect clears it", res[0][1])
    finally:
        s.stop()
    res = run_runs(app, nothing, 4, run_dir, tries=2)
    t.eq([rc for rc, _e in res], [75, 75, 75, 0], "counter: after a success, again 3 x 75 then exit 0")
    # the default (TRIES 5): 6 x 75, the 7th is exit 0 (the apps' loops give up at the 6th themselves)
    app2 = "nfua-standin-default"
    res = run_runs(app2, nothing, 7, run_dir, wait=0.1)
    t.eq([rc for rc, _e in res], [75] * 6 + [0], "counter, default TRIES 5: the 7th failure in a row exits 0")
    # TRIES 0: no counting at all (an outside restarter decides), exit 75 every time
    app3 = "nfua-standin-restarted"
    res = run_runs(app3, nothing, 5, run_dir, tries=0, wait=0.1)
    t.eq([rc for rc, _e in res], [75] * 5, "counter, TRIES 0: always 75, never counted")
    # no DISPLAY: the same counting
    res = run_runs("nfua-standin-nodisplay", None, 4, run_dir, tries=2)
    t.eq([rc for rc, _e in res], [75, 75, 75, 0], "counter, no DISPLAY: 75 75 75 then exit 0")
    # no runtime folder: nothing counted (0.2.38's 75)
    res = run_runs("nfua-standin-norun", nothing, 4, os.path.join(TMP, "no-runtime-folder"), tries=1, wait=0.1)
    t.eq([rc for rc, _e in res], [75] * 4, "counter: without a runtime folder nothing is counted (exit 75)")
    # failures for ANOTHER restarter (a new launcher run, another unit, a start by hand) are not "in a row"
    # with these (the taskbar's and the desktop's launcher tests: their earlier one-off starts had
    # used up the budget of the launcher run that followed)
    res = run_runs(app, nothing, 2, run_dir, tries=2)
    t.eq([rc for rc, _e in res], [75, 75], "counter: two failures of this restarter")
    res_sh = run_runs(app, nothing, 1, run_dir, tries=2, via_shell=True)
    t.eq(res_sh[0][0], 75, "counter: a start from another parent (sh) begins its own count: 75, not a give-up")
    res = run_runs(app, nothing, 1, run_dir, tries=2)
    t.eq(res[0][0], 75, "...and back with the first restarter the count starts again (the file holds one restarter)")
    r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); from nfua_common import x11; "
                        "print(x11.restarter())" % ROOT], capture_output=True, text=True, timeout=30)
    chain = r.stdout.strip()
    t.ok(chain.startswith("%d." % os.getpid()) and "@" in chain, "restarter(): the parent's pid + start time @ the cgroup", chain)
    # a stale count does not count as "in a row"
    with open(fp, "w") as f:
        f.write("9 %.3f :x %s\n" % (time.time() - x11.STALE_AFTER - 5, chain))
    t.eq(x11.failures(app, {"XDG_RUNTIME_DIR": run_dir}, chain=chain), 0, "counter: a count older than STALE_AFTER is forgotten")
    with open(fp, "w") as f:
        f.write("2 %.3f :x %s\n" % (time.time(), chain))
    t.eq(x11.failures(app, {"XDG_RUNTIME_DIR": run_dir}, chain=chain), 2, "counter: a fresh count of the same restarter counts")
    res = run_runs(app, nothing, 1, run_dir, tries=2)
    t.eq(res[0][0], 75, "counter: after a stale count the first failure is a 75 again")


def test_app_loop_compat():
    """An app's own loop reading the same NFUA_<APP>_DISPLAY_TRIES (the taskbar's and the desktop's
    launchers, the Ctrl+Alt+Del screen, the Event Viewer's re-exec) still sees TRIES + 1 exits 75 and
    gives up first with its own line."""
    run_dir = tempfile.mkdtemp(prefix="run-", dir=TMP)
    os.chmod(run_dir, 0o700)
    res = run_runs("nfua-standin-restarted", os.path.join(TMP, "none-loop"), 3, run_dir, tries=2, wait=0.1)
    t.eq([rc for rc, _e in res], [75, 75, 75], "app loop, TRIES 2: the loop's 3 starts all see 75 (its rule decides)")
    t.eq(x11.retry_settings("nfua-taskbar", environ={"NFUA_TASKBAR_DISPLAY_TRIES": "3", "NFUA_TASKBAR_DISPLAY_PAUSE": "0.5"}),
         (3, 0.5), "retry_settings reads the apps' own names (nfua-taskbar -> NFUA_TASKBAR_DISPLAY_TRIES / _PAUSE)")
    t.eq(x11.retry_settings("nfua-cad", environ={"NFUA_CAD_DISPLAY_TRIES": "junk"}), (5, 2.0),
         "retry_settings: unreadable = the defaults 5 / 2 s (the apps' defaults)")


def test_in_process_pause():
    env = dict(os.environ)
    run_dir = tempfile.mkdtemp(prefix="run-", dir=TMP)
    os.chmod(run_dir, 0o700)
    try:
        os.environ.update(QT_QPA_PLATFORM="xcb", XDG_RUNTIME_DIR=run_dir)
        nothing = os.path.join(TMP, "none-inproc")
        with stderr_lines() as lines:
            t0 = time.monotonic()
            try:
                x11.require_display("standin-inproc", timeout=0.2, display=nothing, tries=2, pause=0.1)
                rc = None
            except SystemExit as e:
                rc = e.code
            dt = time.monotonic() - t0
        t.eq(rc, 0, "in-process (pause given): TRIES 2 = 3 waits, then exit 0")
        t.ok(0.75 <= dt < 3, "in-process: 3 waits of 0.2 s + 2 pauses of 0.1 s (%.2f s)" % dt)
        t.eq(len([x for x in lines if "try " in x and " of 3 in 0.1 s" in x]), 2, "in-process: one line per retry", lines)
        t.ok(any("giving up: exit 0" in x for x in lines), "in-process: the give-up line", lines)
        late = os.path.join(TMP, "fx-inproc-late")
        s = FakeX(late)
        threading.Timer(0.5, s.start).start()
        try:
            with stderr_lines():
                ok = x11.require_display("standin-inproc2", timeout=0.2, display=late, tries=5, pause=0.2)
            t.ok(ok is True and x11.failures("standin-inproc2") == 0,
                 "in-process: a display that comes during the retries = True, count cleared")
        finally:
            s.stop()
    finally:
        os.environ.clear()
        os.environ.update(env)


for fn in (test_parse, test_cookie, test_probe, test_wait_late_standin, test_wait_never,
           test_wait_ready_costs_nothing, test_require_and_gate_inprocess, test_lock_display_false,
           test_headless_holder, test_no_x_ever, test_ready_xvfb,
           lambda: test_late_xvfb("qt-first"), lambda: test_late_xvfb("lock-first"),
           test_auth_xvfb, test_silent_child, test_no_display_child, test_counter_runs, test_app_loop_compat,
           test_in_process_pause):
    t.section(fn)
sys.exit(t.finish())
