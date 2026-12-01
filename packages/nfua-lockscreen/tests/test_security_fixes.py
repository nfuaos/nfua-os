#!/usr/bin/env python3
"""Unit tests for E-1, E-3, and E-4 security fixes:
- E-1: lockui power actions write persistent was-locked marker before running systemctl;
       Daemon locks immediately on startup when marker exists (and never creates it on restart
       when unlocked); marker is cleared only on password unlock.
- E-3: write_state() catches OSError, logs once, and never prevents locking.
- E-4: auth_nfua.c initializes st = -1 and verifies waitpid() == pid; compiled ELF is current.
"""
import contextlib
import errno
import io
import os
import signal
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import lockscreen  # noqa: E402,F401
from nfua_common.testing import offscreen  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

TMP = offscreen.setup(app="nfua-lockscreen", model="B")

from PyQt6.QtWidgets import QApplication  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "ui"))
import lockui  # noqa: E402
from lockscreen import locker, main, settings as S  # noqa: E402

t = Checks("nfua-lockscreen security fixes")
app = QApplication(sys.argv[:1])


class _DummyView:
    def __init__(self):
        self.state = "signin"
        self.bye_text = ""
        self.power_failed = ""
        self.power_menu = False

    def poke(self):
        pass

    def update(self):
        pass


class _FakeProc:
    def __init__(self, rc, pid=888888, on_poll=None):
        self.pid = pid
        self.returncode = rc
        self._on_poll = on_poll
        self._polled = False

    def poll(self):
        if not self._polled:
            self._polled = True
            if self._on_poll:
                self._on_poll(self)
        return self.returncode

    def terminate(self):
        pass


def test_e1_was_locked_lifecycle():
    locker.clear_was_locked()
    t.ok(not locker.has_was_locked(), "E-1: starts without was-locked marker")

    # Preview mode must never write the marker or spawn commands.
    view = _DummyView()
    preview_acts = lockui.Actions(view, preview=True)
    preview_acts.power("Restart")
    t.ok(not locker.has_was_locked(), "E-1: preview power action does not create was-locked")

    # Every power action in Actions.POWER must atomically write was-locked BEFORE Popen runs.
    saved_popen = lockui.subprocess.Popen
    saved_thread = lockui.threading.Thread
    try:
        lockui.threading.Thread = lambda *a, **kw: type("T", (), {"start": lambda self: None})()
        for what in lockui.Actions.POWER:
            locker.clear_was_locked()
            seen = []

            def fake_popen(cmd, **kw):
                seen.append((list(cmd), locker.has_was_locked()))
                return type("P", (), {"communicate": lambda self, timeout=None: (b"", None), "returncode": 0})()

            lockui.subprocess.Popen = fake_popen
            acts = lockui.Actions(_DummyView(), preview=False)
            acts.power(what)
            t.eq(len(seen), 1, "E-1: %s invokes systemctl once" % what)
            t.ok(seen[0][1] is True, "E-1: was-locked exists BEFORE %s runs (%s)" % (what, seen[0][0]))
            sd = S.state_dir()
            temps = [n for n in os.listdir(sd) if n.startswith("was-locked.tmp.")]
            t.eq(temps, [], "E-1: no leftover temp file after %s" % what, temps)
    finally:
        lockui.subprocess.Popen = saved_popen
        lockui.threading.Thread = saved_thread

    # Daemon startup: without marker (e.g. unlocked restart), must NOT lock or create marker.
    saved_connect = main.Daemon.connect_logind
    saved_start_locker = main.start_locker
    saved_timeout = main.Daemon.__init__
    try:
        from gi.repository import GLib
        saved_sig = GLib.unix_signal_add
        saved_to = GLib.timeout_add_seconds
        GLib.unix_signal_add = lambda *a, **kw: 1
        GLib.timeout_add_seconds = lambda *a, **kw: 1
        main.Daemon.connect_logind = lambda self: None
        started = []
        main.start_locker = lambda env=None: (started.append(env), (True, "stub"))[1]

        locker.clear_was_locked()
        flag = locker.until_locked_flag()
        if os.path.exists(flag):
            os.unlink(flag)
        main.Daemon()
        t.eq(started, [], "E-1: unlocked daemon start/restart does not lock")
        t.ok(not locker.has_was_locked(), "E-1: unlocked daemon start/restart does not create was-locked")
        t.ok(not os.path.exists(flag), "E-1: unlocked daemon start/restart does not write until-locked")

        # Daemon startup WITH marker: immediately triggers must-lock and preserves marker.
        t.ok(locker.mark_was_locked(), "E-1: mark_was_locked succeeds")
        main.Daemon()
        t.eq(len(started), 1, "E-1: daemon startup locks immediately when was-locked exists")
        t.ok(os.path.exists(flag), "E-1: daemon startup lock uses must-lock mode")
        t.ok(locker.has_was_locked(), "E-1: daemon startup does NOT clear was-locked")

        # Second daemon startup (crash/restart before unlock) still sees marker and locks again.
        main.Daemon()
        t.eq(len(started), 2, "E-1: daemon restart before unlock still locks immediately")
        t.ok(locker.has_was_locked(), "E-1: daemon restart does NOT clear was-locked")
    finally:
        from gi.repository import GLib
        GLib.unix_signal_add = saved_sig
        GLib.timeout_add_seconds = saved_to
        main.Daemon.connect_logind = saved_connect
        main.start_locker = saved_start_locker
        main.Daemon.__init__ = saved_timeout

    # locker.run(): failure or logind Unlock must NOT clear marker; only password unlock clears it.
    saved = (
        locker.ensure_built,
        locker.L.take,
        locker.Announcer,
        locker.locked_hint,
        locker.notify,
        locker.time.sleep,
        locker.must_lock,
        locker.subprocess.Popen,
    )
    try:
        locker.ensure_built = lambda: None
        locker.L.take = lambda suffix="": []
        locker.Announcer = lambda: type("A", (), {"send": lambda self: None, "close": lambda self: None})()
        locker.locked_hint = lambda on: None
        locker.notify = lambda msg: None
        locker.time.sleep = lambda sec: None
        locker.must_lock = lambda started: False

        # Failed lock (rc=1, max_wait=0): marker remains.
        saved_disp = os.environ.get("DISPLAY")
        os.environ["DISPLAY"] = ":199"
        try:
            locker.mark_was_locked()
            locker.subprocess.Popen = lambda cmd, env=None, stdin=None: _FakeProc(1)
            rc_fail = locker.run(test=True, max_wait=0)
            t.eq(rc_fail, 1, "E-1: failed lock returns 1")
            t.ok(locker.has_was_locked(), "E-1: failed lock does NOT clear was-locked")

            # logind Unlock (SIGUSR2): marker remains (only password unlock clears it).
            def send_usr2(_proc):
                os.kill(os.getpid(), locker.UNLOCK_SIGNAL)

            locker.subprocess.Popen = lambda cmd, env=None, stdin=None: _FakeProc(-15, on_poll=send_usr2)
            rc_logind = locker.run(test=True, max_wait=1.0)
            t.eq(rc_logind, 0, "E-1: logind Unlock returns 0")
            t.eq(locker.read_state().get("last_unlock_by"), "logind Unlock", "E-1: recorded logind Unlock")
            t.ok(locker.has_was_locked(), "E-1: logind Unlock does NOT clear was-locked")

            # Password unlock (rc=0): marker IS cleared.
            locker.subprocess.Popen = lambda cmd, env=None, stdin=None: _FakeProc(0)
            rc_pw = locker.run(test=True, max_wait=1.0)
            t.eq(rc_pw, 0, "E-1: password unlock returns 0")
            t.eq(locker.read_state().get("last_unlock_by"), "password", "E-1: recorded password unlock")
            t.ok(not locker.has_was_locked(), "E-1: password unlock clears was-locked")
        finally:
            if saved_disp is None:
                os.environ.pop("DISPLAY", None)
            else:
                os.environ["DISPLAY"] = saved_disp
    finally:
        (locker.ensure_built, locker.L.take, locker.Announcer, locker.locked_hint,
         locker.notify, locker.time.sleep, locker.must_lock, locker.subprocess.Popen) = saved


def test_e3_write_state_best_effort():
    # 1. write_state catches OSError and logs a warning only once.
    locker._state_warned = False
    saved_replace = locker.os.replace
    buf = io.StringIO()
    try:
        def boom(_src, _dst):
            raise OSError(errno.ENOSPC, "No space left on device")

        locker.os.replace = boom
        with contextlib.redirect_stderr(buf):
            ok1 = locker.write_state(locked=True)
            ok2 = locker.write_state(locked=False)
        t.ok(ok1 is False and ok2 is False, "E-3: write_state returns False on ENOSPC without raising")
        warnings = [ln for ln in buf.getvalue().splitlines() if "warning:" in ln]
        t.eq(len(warnings), 1, "E-3: write_state logs warning exactly once", warnings)
    finally:
        locker.os.replace = saved_replace
        locker._state_warned = False

    # 2. Full locker.run() still locks and unlocks even when state dir is read-only.
    sd = S.state_dir()
    saved = (
        locker.ensure_built,
        locker.L.take,
        locker.Announcer,
        locker.locked_hint,
        locker.notify,
        locker.time.sleep,
        locker.must_lock,
        locker.subprocess.Popen,
    )
    locker._state_warned = False
    hints = []
    on_locked_calls = []
    popen_calls = []
    saved_disp = os.environ.get("DISPLAY")
    os.environ["DISPLAY"] = ":199"
    os.chmod(sd, 0o500)
    try:
        locker.ensure_built = lambda: None
        locker.L.take = lambda suffix="": []
        locker.Announcer = lambda: type("A", (), {"send": lambda self: None, "close": lambda self: None})()
        locker.locked_hint = lambda on: hints.append(on)
        locker.notify = lambda msg: None
        locker.time.sleep = lambda sec: None
        locker.must_lock = lambda started: False

        def fake_popen(cmd, env=None, stdin=None):
            popen_calls.append(list(cmd))
            # Create the marker file on the second poll check by writing it before returning rc=0?
            # locker.run checks os.path.exists(up_file) while p.poll() is None, so return None once!
            p = type("P", (), {})()
            p.pid = 777777
            p.returncode = None
            state = {"n": 0}
            up_file = cmd[-1]

            def poll():
                state["n"] += 1
                if state["n"] == 1:
                    open(up_file, "w").close()
                    return None
                p.returncode = 0
                return 0

            p.poll = poll
            p.terminate = lambda: None
            return p

        locker.subprocess.Popen = fake_popen
        buf2 = io.StringIO()
        with contextlib.redirect_stderr(buf2):
            rc = locker.run(test=True, max_wait=1.0, on_locked=lambda: on_locked_calls.append(True))
        t.eq(rc, 0, "E-3: locker.run succeeds even when state dir is read-only (0500)")
        t.eq(len(popen_calls), 1, "E-3: xsecurelock was started despite write_state OSError")
        t.eq(on_locked_calls, [True], "E-3: on_locked callback still fired")
        t.eq(hints, [True, False], "E-3: locked_hint(True/False) still ran")
        warnings2 = [ln for ln in buf2.getvalue().splitlines() if "warning:" in ln]
        t.eq(len(warnings2), 1, "E-3: read-only state dir warns once during full lock cycle", warnings2)
    finally:
        os.chmod(sd, 0o700)
        if saved_disp is None:
            os.environ.pop("DISPLAY", None)
        else:
            os.environ["DISPLAY"] = saved_disp
        locker._state_warned = False
        (locker.ensure_built, locker.L.take, locker.Announcer, locker.locked_hint,
         locker.notify, locker.time.sleep, locker.must_lock, locker.subprocess.Popen) = saved


def test_e4_auth_waitpid_and_binary():
    src = open(os.path.join(ROOT, "auth", "auth_nfua.c")).read()
    t.ok("int st = -1;" in src, "E-4: auth_nfua.c initializes st = -1")
    t.ok("waitpid(pid, &st, 0)" in src and "wr == pid && WIFEXITED(st) && WEXITSTATUS(st) == 0" in src,
         "E-4: auth_nfua.c requires waitpid return value == pid before unlocking")

    auth_bin = os.path.join(ROOT, "auth", "auth_nfua")
    t.ok(os.access(auth_bin, os.X_OK), "E-4: auth/auth_nfua binary exists and is executable")
    t.ok(not locker.auth_stale(), "E-4: auth/auth_nfua binary is up to date relative to auth_nfua.c")
    with open(auth_bin, "rb") as f:
        hdr = f.read(20)
    t.ok(hdr[:4] == b"\x7fELF", "E-4: auth/auth_nfua is an ELF binary")
    e_machine = struct.unpack("<H", hdr[18:20])[0]
    t.eq(e_machine, 62, "E-4: auth/auth_nfua is x86-64 (EM_X86_64=62)")

    # Runtime check: when SIGCHLD is SIG_IGN, the child is auto-reaped so waitpid returns -1 (ECHILD).
    # Even if a child helper exits 0, auth_nfua must fail closed and refuse authentication.
    ok_helper = os.path.join(TMP, "authproto_ok")
    with open(ok_helper, "w") as f:
        f.write("#!/bin/sh\nprintf 'P 9\\nPassword:\\n'\nread line\nexit 0\n")
    os.chmod(ok_helper, 0o755)
    sock_path = os.path.join(TMP, "e4-ui.sock")
    import socket
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(sock_path)
    srv.listen(1)
    srv.settimeout(5)
    env = {"PATH": "/usr/bin:/bin", "HOME": os.environ["HOME"], "NFUA_LOCK_UI_SOCK": sock_path,
           "NFUA_LOCK_IDLE": "5", "XSECURELOCK_AUTHPROTO": ok_helper}
    p = subprocess.Popen([auth_bin], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         env=env, preexec_fn=lambda: signal.signal(signal.SIGCHLD, signal.SIG_IGN))
    try:
        conn, _ = srv.accept()
        conn.settimeout(5)
        p.stdin.write(b"x\bsecret\n")
        p.stdin.flush()
        buf = b""
        while b"\nwrong\n" not in b"\n" + buf:
            d = conn.recv(4096)
            if not d:
                break
            buf += d
        text = buf.decode(errors="replace").splitlines()
        t.ok("wrong" in text and "unlocked" not in text,
             "E-4: waitpid failure (ECHILD under SIG_IGN) fails closed as wrong, never unlocks", text)
        conn.sendall(b"cancel\n")
        conn.close()
        rc = p.wait(5)
        t.eq(rc, 1, "E-4: auth_nfua exits 1 after waitpid failure + cancel")
    finally:
        srv.close()
        if p.poll() is None:
            p.kill()
            p.wait()


t.section(test_e1_was_locked_lifecycle, "e1_was_locked_lifecycle")
t.section(test_e3_write_state_best_effort, "e3_write_state_best_effort")
t.section(test_e4_auth_waitpid_and_binary, "e4_auth_waitpid_and_binary")
sys.exit(t.finish())
