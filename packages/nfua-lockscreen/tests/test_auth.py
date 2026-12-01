#!/usr/bin/env python3
"""auth_nfua against the REAL authproto_pam with a stand-in PAM service (pam_wrapper) and a
stand-in UI socket. No X needed. Checks the verdicts, the messages to the UI, the fallback and
that the password never shows up in environment / command line / UI messages."""
import os
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
import lockscreen  # noqa: E402,F401  (first: finds the library)
from nfua_common.testing.check import Checks   # noqa: E402
import pamstub                                  # noqa: E402
import coredumps                                # noqa: E402

AUTH = os.path.join(ROOT, "auth", "auth_nfua")
t = Checks("nfua-lockscreen auth")
work = tempfile.mkdtemp(prefix="nfua-lk-auth-")
PAMENV = pamstub.setup(os.path.join(work, "pam"))
PW = pamstub.TEST_PASSWORD


class Run:
    """One auth_nfua with a stand-in UI server."""

    def __init__(self, ui=True, extra=None):
        self.sock_path = os.path.join(work, "ui-%d.sock" % time.monotonic_ns())
        self.srv = None
        if ui:
            self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.srv.bind(self.sock_path)
            self.srv.listen(1)
        env = {"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", "/tmp"),
               "NFUA_LOCK_UI_SOCK": self.sock_path, "NFUA_LOCK_IDLE": "5",
               "XSECURELOCK_PAM_SERVICE": pamstub.SERVICE}
        env.update(PAMENV)
        env.update(extra or {})
        self.p = subprocess.Popen([AUTH], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, env=env)
        self.conn, self.buf = None, b""
        self.seen = 0                       # lines already handed out by next()
        if ui:
            self.srv.settimeout(3)
            self.conn, _ = self.srv.accept()
            self.conn.settimeout(0.2)

    def keys(self, data):
        self.p.stdin.write(data.encode() if isinstance(data, str) else data)
        self.p.stdin.flush()

    def ui(self, line):
        self.conn.sendall((line + "\n").encode())

    def lines(self, until=None, timeout=4.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if until and any(l.startswith(until) for l in self.buf.decode(errors="replace").splitlines()):
                break
            try:
                d = self.conn.recv(4096)
                if not d:
                    break
                self.buf += d
            except socket.timeout:
                pass
        return self.buf.decode(errors="replace").splitlines()

    def next(self, n, timeout=6.0):
        """Exactly the next n lines after the ones already taken (waits for all n; no early
        match on an older line). Fewer only when the timeout or EOF comes first."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            got = self.buf.decode(errors="replace").splitlines()
            complete = got if self.buf.endswith(b"\n") else got[:-1]
            if len(complete) - self.seen >= n:
                break
            try:
                d = self.conn.recv(4096)
                if not d:
                    break
                self.buf += d
            except socket.timeout:
                pass
        got = self.buf.decode(errors="replace").splitlines()
        complete = got if self.buf.endswith(b"\n") else got[:-1]
        out = complete[self.seen:self.seen + n]
        self.seen += len(out)
        return out

    def wait(self, timeout=6):
        try:
            return self.p.wait(timeout)
        except subprocess.TimeoutExpired:
            self.p.kill()
            return "timeout"

    def proc_text(self):
        try:
            return (open("/proc/%d/environ" % self.p.pid, "rb").read() +
                    open("/proc/%d/cmdline" % self.p.pid, "rb").read())
        except OSError:
            return b""


# 1. right password -> exit 0, dots counted per character, "unlocked"
r = Run()
r.keys("x")                                    # the waking key is text: it goes into the box
r.keys("\b")
r.keys(PW)
ls = r.lines(until="dots %d" % len(PW))
t.ok("dots %d" % len(PW) in ls, "dots follow the typing", ls[-3:])
t.ok(PW.encode() not in r.proc_text(), "password not in environ / cmdline of auth_nfua")
r.keys("\n")
ls = r.lines(until="unlocked")
t.eq(r.wait(), 0, "right password: exit 0")
t.ok("busy" in ls and "unlocked" in ls, "UI told busy, unlocked", ls)
t.ok(not any(PW in l for l in ls), "password never sent to the UI")

# 2. wrong password -> wrong, OK, then right -> exit 0
r = Run()
r.keys("wrong-one\n")
ls = r.lines(until="wrong")
t.ok("wrong" in ls, "wrong password: UI shows wrong", ls)
t.ok(r.p.poll() is None, "wrong password: still running (still locked)")
r.keys("x")                                    # text while the message shows is ignored
r.keys("\n")                                   # Enter = OK
r.lines(until="again")
r.keys(PW + "\n")
t.eq(r.wait(), 0, "after OK the right password unlocks")

# 3. OK from the UI (a click), submit from the UI (the arrow button)
r = Run()
r.keys("bad\n")
r.lines(until="wrong")
r.ui("ok")
r.lines(until="again")
r.keys(PW)
r.lines(until="dots %d" % len(PW))
r.ui("submit")
t.eq(r.wait(), 0, "UI ok + UI submit work")

# 4. Esc cancels -> exit 1; first Esc only lifts the curtain
r = Run()
r.keys("\033")
time.sleep(0.3)
t.ok(r.p.poll() is None, "the waking Esc only lifts the curtain")
r.keys("ab\033")
t.eq(r.wait(), 1, "Esc cancels: exit 1")

# 5. Backspace / Ctrl-U / Ctrl-Tab
r = Run()
t.eq(r.next(1), ["hello %d" % r.p.pid], "UI greeted first")
t.eq(r.next(1), ["prompt"], "then the password prompt")
r.keys("abc\b")
t.eq(r.next(4), ["dots 1", "dots 2", "dots 3", "dots 2"], "Backspace removes one (exact order)")
r.keys("é")
t.eq(r.next(1), ["dots 3"], "é counts as one character")
r.keys("\b")
t.eq(r.next(1), ["dots 2"], "Backspace removes a whole UTF-8 character")
r.keys("\x15")
t.eq(r.next(1), ["dots 0"], "Ctrl-U clears")
r.keys("\b")                          # empty box: nothing changes, no message
r.keys("\x13")
t.eq(r.next(1), ["layoutnext"], "Ctrl-Tab asks the UI for the next layout")
r.keys("x" * 40 + "\b" * 40)
seq = r.next(80)
t.eq(seq, ["dots %d" % i for i in range(1, 41)] + ["dots %d" % i for i in range(39, -1, -1)],
     "40 fast keys + 40 Backspaces: every count in order")
r.ui("cancel")
t.eq(r.wait(), 1, "UI cancel: exit 1")

# 6. idle -> exit 1 (back to the lock view)
r = Run()
r.keys("abc")
t0 = time.monotonic()
rc = r.wait(10)
t.ok(rc == 1 and 4 < time.monotonic() - t0 < 8, "idle 5 s: exit 1", rc)

# 7. UI dies while typing -> exit 1 (still locked)
r = Run()
r.keys("abc")
r.lines(until="dots 3")
r.conn.close()
r.keys("d")
t.eq(r.wait(), 1, "UI gone: exit 1, never 0")

# 8. no UI -> exec the stock prompt (stand-in that reports itself)
fb = os.path.join(work, "auth_fallback")
with open(fb, "w") as f:
    f.write("#!/bin/sh\necho FALLBACK-RAN; exit 7\n")
os.chmod(fb, 0o755)
r = Run(ui=False, extra={"NFUA_LOCK_FALLBACK": fb})
out = r.p.communicate(timeout=5)[0]
t.ok(b"FALLBACK-RAN" in out and r.p.returncode == 7, "no UI: the stock prompt takes over", out)
r = Run(ui=False, extra={"NFUA_LOCK_FALLBACK": "/nonexistent/auth_x11"})
t.eq(r.wait(), 1, "no UI and no fallback: exit 1 (locked)")

# 9. authproto missing or crashing -> never 0
r = Run(extra={"XSECURELOCK_AUTHPROTO": "/nonexistent/authproto"})
r.keys(PW + "\n")
r.lines(until="wrong")
r.keys("\033")
t.eq(r.wait(), 1, "authproto missing: wrong, then exit 1")
crash = os.path.join(work, "authproto_crash")
with open(crash, "w") as f:
    # a real SIGSEGV, but RLIMIT_CORE = exactly 1 byte: the kernel then skips the core_pattern
    # pipe, so systemd-coredump logs nothing (ulimit -c 1 would be 1 KB and still dump)
    f.write("#!/bin/sh\nprintf 'P 9\\nPassword:\\n'; read x; echo $$ > %s.pid\n"
            "prlimit --pid $$ --core=1:1 || exit 3\nkill -SEGV $$\n" % crash)
os.chmod(crash, 0o755)
t_crash = time.time() - 1
r = Run(extra={"XSECURELOCK_AUTHPROTO": crash})
r.keys(PW + "\n")
ls = r.lines(until="wrong")
t.ok("wrong" in ls, "authproto crash = wrong password, not unlock")
r.ui("cancel")
t.eq(r.wait(), 1, "authproto crash: exit 1")
time.sleep(2)                                   # systemd-coredump would log within this
dumps = coredumps.ours(t_crash)
t.ok(dumps == [], "authproto crash: no core dump in the journal", dumps)
c = subprocess.run([crash], input=b"x\n", capture_output=True, timeout=10)
t.eq(c.returncode, -11, "the stand-in still dies by SIGSEGV (core limit 1 byte)")

# 10. kill -9 of auth_nfua itself: non-zero for xsecurelock
r = Run()
r.keys("abc")
r.lines(until="dots 3")
r.p.kill()
t.ok(r.wait() != 0, "killed auth module: non-zero status")

# 11. a hostile UI cannot unlock: "unlocked"-style lines from the UI are ignored
r = Run()
for line in ("unlocked", "ok", "submit", "exit 0", "x" * 1000):
    r.ui(line)
time.sleep(0.5)
t.ok(r.p.poll() is None, "UI lines cannot end the lock")
r.ui("cancel")
t.eq(r.wait(), 1, "and cancel still exits 1")

# 12. no core dumps possible
r = Run()
r.lines(until="hello")
st = open("/proc/%d/status" % r.p.pid).read()
t.ok("VmLck:" in st and not st.split("VmLck:")[1].strip().startswith("0 "), "password page is mlocked",
     st.split("VmLck:")[1].split("\n")[0])
r.ui("cancel")
r.wait()

# 13. a UI that is still starting (frozen by the sleep, then thawed): auth_nfua waits for it
#     instead of falling back to the plain prompt (Real-Hardware Polish 6, finding A)
import signal  # noqa: E402
STANDIN_UI = os.path.join(work, "standin", "lockui.py")     # the name auth_nfua looks for
os.makedirs(os.path.dirname(STANDIN_UI), exist_ok=True)
with open(STANDIN_UI, "w") as f:
    f.write("""import os, socket, sys, time
sock, log, delay = sys.argv[1], sys.argv[2], float(sys.argv[3])
with open(sock + ".pid", "w") as f:          # what saver_nfua writes before Python starts
    f.write("%d\\n" % os.getpid())
time.sleep(delay)                            # "starting" (Qt, pictures)
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.bind(sock); s.listen(1)
c, _ = s.accept()
with open(log, "ab") as out:
    while True:
        d = c.recv(4096)
        if not d:
            break
        out.write(d); out.flush()
""")


def standin(delay):
    sock = os.path.join(work, "late-%d.sock" % time.monotonic_ns())
    log = sock + ".log"
    p = subprocess.Popen([sys.executable, STANDIN_UI, sock, log, str(delay)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.monotonic() + 5
    while not os.path.exists(sock + ".pid") and time.monotonic() < end:
        time.sleep(0.005)
    os.kill(p.pid, signal.SIGSTOP)           # systemd-sleep freezes it while it starts
    return p, sock, log


def logtext(log):
    try:
        return open(log, "rb").read().decode(errors="replace")
    except OSError:
        return ""


ui_p, sock, log = standin(0.5)
r = Run(ui=False, extra={"NFUA_LOCK_UI_SOCK": sock, "NFUA_LOCK_FALLBACK": fb})
try:
    r.keys("x")                                # the key that woke the PC
except OSError:
    pass
time.sleep(2.0)                                # frozen far past the old 300 ms wait
t.ok(r.p.poll() is None, "UI still starting (frozen 2 s): auth waits, no fallback to the plain prompt",
     r.p.poll())
os.kill(ui_p.pid, signal.SIGCONT)              # thawed: the UI comes up and listens
end = time.monotonic() + 5
while "hello" not in logtext(log) and time.monotonic() < end:
    time.sleep(0.05)
t.ok("hello %d" % r.p.pid in logtext(log), "after the thaw auth connects to the lock screen's UI")
try:
    r.keys("\b" + PW + "\n")
except OSError:                                # the old module: already gone to the fallback
    pass
t.eq(r.wait(), 0, "and the password unlocks through it")
t.ok("unlocked" in logtext(log), "the UI was told: unlocked")
try:
    ui_p.wait(5)
except subprocess.TimeoutExpired:
    ui_p.kill()
    ui_p.wait()

# 14. the grace is bounded: a UI that never comes up -> the plain prompt after NFUA_LOCK_UI_GRACE
ui_p, sock, log = standin(60)
t0 = time.monotonic()
r = Run(ui=False, extra={"NFUA_LOCK_UI_SOCK": sock, "NFUA_LOCK_FALLBACK": fb, "NFUA_LOCK_UI_GRACE": "1500"})
out = r.p.communicate(timeout=10)[0]
took = time.monotonic() - t0
t.ok(b"FALLBACK-RAN" in out and 1.3 < took < 4, "a UI stuck while starting: plain prompt after the grace (%.1f s)" % took)
ui_p.kill()
ui_p.wait()

# 15. no fallback delay without a starting UI: stale pid file (dead pid), foreign process, none
for name, pid in (("a stale pid file (the UI is gone)", ui_p.pid), ("a pid that is not the lock UI", os.getpid())):
    sock = os.path.join(work, "stale-%d.sock" % time.monotonic_ns())
    with open(sock + ".pid", "w") as f:
        f.write("%d\n" % pid)
    t0 = time.monotonic()
    r = Run(ui=False, extra={"NFUA_LOCK_UI_SOCK": sock, "NFUA_LOCK_FALLBACK": fb})
    out = r.p.communicate(timeout=15)[0]
    took = time.monotonic() - t0
    t.ok(b"FALLBACK-RAN" in out and took < 1.5, "%s: plain prompt at once (%.2f s)" % (name, took))

# 16. an update brings a newer auth_nfua.c (the binary is git-ignored, a fast-forward leaves the old
#     one): the next lock / daemon start rebuilds it; an up-to-date module is left alone
from lockscreen import locker  # noqa: E402
before = os.stat(AUTH).st_mtime
t.ok(not locker.auth_stale(), "freshly built module: not stale")
locker.ensure_built()
t.eq(os.stat(AUTH).st_mtime, before, "up to date: not rebuilt")
old_t = os.stat(AUTH + ".c").st_mtime - 60        # as if the source came after the build
os.utime(AUTH, (old_t, old_t))
t.ok(locker.auth_stale(), "source newer than the module: stale")
t.eq(locker.ensure_built(), None, "ensure_built rebuilds it")
t.ok(os.stat(AUTH).st_mtime > old_t + 60 and not locker.auth_stale(), "  ... the module is new again")
sys.exit(t.finish())
