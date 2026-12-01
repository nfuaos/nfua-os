"""Unit and integration tests for nfua_common.lockwatch (0.2.51). Runs under nfua_noscreen."""
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from nfua_common import lockwatch  # noqa: E402
from nfua_common.testing import require_harness  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

require_harness()
t = Checks("nfua_common.lockwatch")
BASE = tempfile.mkdtemp(prefix="nfua-lockwatch-test-")


def w(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(path, mode)
    return path


FAKE_LOGIND_SRC = """#!/usr/bin/env python3
import sys
import threading
import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

ADDR = sys.argv[1]
XML = '''<node>
  <interface name="org.freedesktop.login1.Manager">
    <method name="GetSession"><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
    <method name="GetSessionByPID"><arg type="u" direction="in"/><arg type="o" direction="out"/></method>
    <signal name="PrepareForSleep"><arg type="b"/></signal>
  </interface>
  <interface name="org.freedesktop.DBus.Properties">
    <method name="Get">
      <arg type="s" direction="in"/>
      <arg type="s" direction="in"/>
      <arg type="v" direction="out"/>
    </method>
  </interface>
</node>'''

conn = Gio.DBusConnection.new_for_address_sync(
    ADDR,
    Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
    None,
    None,
)
LOCKED_HINT = [False]

def on_call(_c, _s, _p, _i, method, params, inv):
    if method == "GetSession":
        inv.return_value(GLib.Variant("(o)", ("/org/freedesktop/login1/session/" + params.unpack()[0],)))
    elif method == "GetSessionByPID":
        inv.return_value(GLib.Variant("(o)", ("/org/freedesktop/login1/session/bypid",)))
    elif method == "Get":
        iface, prop = params.unpack()
        if iface == "org.freedesktop.login1.Session" and prop == "LockedHint":
            inv.return_value(GLib.Variant("(v)", (GLib.Variant("b", LOCKED_HINT[0]),)))
        else:
            inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownProperty", prop)

info = Gio.DBusNodeInfo.new_for_xml(XML)
conn.register_object("/org/freedesktop/login1", info.interfaces[0], on_call, None, None)
for sp in ("/org/freedesktop/login1/session/t1", "/org/freedesktop/login1/session/bypid",
           "/org/freedesktop/login1/session/other", "/org/freedesktop/login1/session/auto"):
    conn.register_object(sp, info.interfaces[1], on_call, None, None)

conn.call_sync(
    "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
    GLib.Variant("(su)", ("org.freedesktop.login1", 4)), None, 0, 3000, None,
)
loop = GLib.MainLoop()

def handle(line):
    parts = line.split()
    if not parts:
        return False
    cmd = parts[0]
    if cmd == "sleep":
        conn.emit_signal(None, "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                         "PrepareForSleep", GLib.Variant("(b)", (parts[1] == "true",)))
    elif cmd == "lock":
        conn.emit_signal(None, parts[1], "org.freedesktop.login1.Session", "Lock", None)
    elif cmd == "unlock":
        conn.emit_signal(None, parts[1], "org.freedesktop.login1.Session", "Unlock", None)
    elif cmd == "hint":
        val = parts[2] == "true"
        LOCKED_HINT[0] = val
        conn.emit_signal(
            None, parts[1], "org.freedesktop.DBus.Properties", "PropertiesChanged",
            GLib.Variant("(sa{sv}as)", ("org.freedesktop.login1.Session", {"LockedHint": GLib.Variant("b", val)}, [])),
        )
    elif cmd == "sethint":
        LOCKED_HINT[0] = parts[1] == "true"
    conn.flush_sync(None)
    print("ok", flush=True)
    return False

def reader():
    for line in sys.stdin:
        GLib.idle_add(handle, line)
    GLib.idle_add(loop.quit)

threading.Thread(target=reader, daemon=True).start()
print("ready", flush=True)
loop.run()
"""


def test_stdlib_only_import():
    code = (
        "import sys; sys.path.insert(0, %r); "
        "import nfua_common.lockwatch as lw; "
        "assert 'gi' not in sys.modules; "
        "print(lw.is_session_locked(env={'NFUA_HARNESS': 'noscreen', 'NFUA_LOCK_STATE': '1'}))"
    ) % ROOT
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=10)
    t.eq((r.returncode, r.stdout.strip()), (0, "True"), "lockwatch imports and checks without gi", r.stderr)


def test_is_session_locked_overrides_and_markers():
    stub_bin = os.path.join(BASE, "stub-bin")
    busctl = w(os.path.join(stub_bin, "busctl"), "#!/bin/sh\necho 'b false'\n", 0o755)
    gdbus = w(os.path.join(stub_bin, "gdbus"), "#!/bin/sh\necho '(false,)'\n", 0o755)
    assert busctl and gdbus
    run_dir = os.path.join(BASE, "run-lockscreen")
    os.makedirs(run_dir, mode=0o700, exist_ok=True)
    base_env = {
        "PATH": stub_bin + ":/usr/bin:/bin",
        "XDG_RUNTIME_DIR": os.path.join(BASE, "xdg-run"),
        "NFUA_LOCKSCREEN_RUNTIME_DIR": run_dir,
        "NFUA_HARNESS": "noscreen",
    }

    # Test overrides only apply in test/harness mode
    t.eq(lockwatch.is_session_locked(env=dict(base_env, NFUA_LOCK_STATE="1")), True, "NFUA_LOCK_STATE=1 in harness -> True")
    t.eq(lockwatch.is_session_locked(env=dict(base_env, NFUA_LOCK_STATE="0")), False, "NFUA_LOCK_STATE=0 in harness -> False")
    t.eq(lockwatch.is_session_locked(env={"PATH": base_env["PATH"], "NFUA_LOCKSCREEN_RUNTIME_DIR": run_dir, "NFUA_LOCK_STATE": "1"}),
         False, "NFUA_LOCK_STATE=1 ignored in non-test env when logind says false")
    t.eq(lockwatch.is_session_locked(env={"PATH": base_env["PATH"], "NFUA_LOCKSCREEN_RUNTIME_DIR": run_dir, "NFUA_LOCK_STATE": "0"},
                                     allow_test_override=True),
         False, "allow_test_override=True forces override honor")

    # Live marker vs dead PID vs zombie vs symlink
    live_marker = os.path.join(run_dir, "locked-%d" % os.getpid())
    w(live_marker, "")
    t.eq(lockwatch.is_session_locked(env=base_env), True, "live locked-<pid> marker -> True")
    os.unlink(live_marker)

    dead_marker = os.path.join(run_dir, "locked-9999999")
    w(dead_marker, "")
    t.eq(lockwatch.is_session_locked(env=base_env), False, "dead PID marker ignored -> False")
    os.unlink(dead_marker)

    # Zombie PID marker ignored
    zproc = subprocess.Popen([sys.executable, "-c", "pass"])
    deadline = time.monotonic() + 2.0
    z_state = ""
    while time.monotonic() < deadline:
        with open("/proc/%d/stat" % zproc.pid, encoding="utf-8", errors="replace") as f:
            z_state = f.read().rsplit(")", 1)[1].split()[0]
        if z_state == "Z":
            break
        time.sleep(0.01)
    z_marker = os.path.join(run_dir, "locked-%d" % zproc.pid)
    w(z_marker, "")
    try:
        if z_state == "Z":
            t.eq(lockwatch.is_session_locked(env=base_env), False, "zombie PID marker ignored -> False")
        else:
            t.ok(True, "zombie state check skipped (process exited state %r)" % z_state)
    finally:
        os.unlink(z_marker)
        zproc.wait()

    # Symlink marker ignored
    real_target = w(os.path.join(BASE, "target"), "")
    sym_marker = os.path.join(run_dir, "locked-%d" % os.getpid())
    os.symlink(real_target, sym_marker)
    t.eq(lockwatch.is_session_locked(env=base_env), False, "symlink locked-<pid> marker ignored -> False")
    os.unlink(sym_marker)

    # $XDG_RUNTIME_DIR/nfua/lockscreen fallback when NFUA_LOCKSCREEN_RUNTIME_DIR is unset
    xdg_lock = os.path.join(base_env["XDG_RUNTIME_DIR"], "nfua", "lockscreen")
    os.makedirs(xdg_lock, mode=0o700, exist_ok=True)
    xm = w(os.path.join(xdg_lock, "locked-%d" % os.getpid()), "")
    env_no_override_dir = {"PATH": base_env["PATH"], "XDG_RUNTIME_DIR": base_env["XDG_RUNTIME_DIR"], "NFUA_HARNESS": "noscreen"}
    t.eq(lockwatch.is_session_locked(env=env_no_override_dir), True, "$XDG_RUNTIME_DIR/nfua/lockscreen marker -> True")
    os.unlink(xm)


def test_is_session_locked_logind_and_fail_closed():
    stub_dir = os.path.join(BASE, "logind-stubs")
    run_dir = os.path.join(BASE, "empty-run")
    os.makedirs(run_dir, mode=0o700, exist_ok=True)
    log_file = os.path.join(BASE, "cmd.log")
    w(os.path.join(stub_dir, "busctl"),
      "#!/bin/sh\necho \"busctl $*\" >> %s\nexit ${BUSCTL_RC:-0}\n" % log_file, 0o755)
    w(os.path.join(stub_dir, "gdbus"),
      "#!/bin/sh\necho \"gdbus $*\" >> %s\necho \"${GDBUS_OUT:-(false,)}\"\nexit ${GDBUS_RC:-0}\n" % log_file, 0o755)

    real_env = {
        "PATH": stub_dir + ":/usr/bin:/bin",
        "NFUA_LOCKSCREEN_RUNTIME_DIR": run_dir,
        "XDG_SESSION_ID": "c1-2",
    }

    # busctl outputs true -> True
    w(os.path.join(stub_dir, "busctl"),
      "#!/bin/sh\necho \"busctl $*\" >> %s\necho 'b true'\n" % log_file, 0o755)
    t.eq(lockwatch.is_session_locked(env=real_env), True, "busctl b true -> True")

    # busctl outputs false -> False, and checks session ID encoding
    w(os.path.join(stub_dir, "busctl"),
      "#!/bin/sh\necho \"busctl $*\" >> %s\necho 'b false'\n" % log_file, 0o755)
    t.eq(lockwatch.is_session_locked(env=real_env), False, "busctl b false -> False")
    logged = open(log_file, encoding="utf-8").read()
    t.ok("/org/freedesktop/login1/session/c1_2d2" in logged, "XDG_SESSION_ID encoded in busctl object path", logged)

    # busctl fails -> gdbus fallback returns (false,) -> False; returns (true,) -> True
    w(os.path.join(stub_dir, "busctl"), "#!/bin/sh\nexit 1\n", 0o755)
    t.eq(lockwatch.is_session_locked(env=dict(real_env, GDBUS_OUT="(false,)")), False, "gdbus fallback (false,) -> False")
    t.eq(lockwatch.is_session_locked(env=dict(real_env, GDBUS_OUT="(true,)")), True, "gdbus fallback (true,) -> True")

    # Both fail -> fail closed in real env (True), False when fail_closed=False, False in test harness unless fail_closed_in_test=True
    fail_env = dict(real_env, GDBUS_RC="1", GDBUS_OUT="")
    t.eq(lockwatch.is_session_locked(env=fail_env), True, "both fail in real env -> fail-closed True")
    t.eq(lockwatch.is_session_locked(env=fail_env, fail_closed=False), False, "fail_closed=False -> False")
    t.eq(lockwatch.is_session_locked(env=dict(fail_env, NFUA_HARNESS="noscreen")), False, "both fail in test harness -> False")
    t.eq(lockwatch.is_session_locked(env=dict(fail_env, NFUA_HARNESS="noscreen"), fail_closed_in_test=True),
         True, "fail_closed_in_test=True -> True")
    t.eq(lockwatch.is_session_locked(env=dict(fail_env, NFUA_HARNESS="noscreen", NFUA_LOCKWATCH_FORCE_REAL="1")),
         True, "NFUA_LOCKWATCH_FORCE_REAL=1 enforces fail-closed in test harness")


def _start_daemon(tag):
    sock_dir = os.path.join(BASE, "dbus-" + tag)
    os.makedirs(sock_dir, mode=0o700, exist_ok=True)
    proc = subprocess.Popen(
        ["dbus-daemon", "--session", "--nofork", "--nopidfile", "--print-address=1", "--address=unix:tmpdir=" + sock_dir],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        text=True,
    )
    addr = proc.stdout.readline().strip()
    if not addr:
        err = proc.stderr.read()
        proc.kill()
        raise RuntimeError("dbus-daemon failed: " + err)
    return proc, addr


def _run_lockwatch_backend(backend):
    sys_bus, sys_addr = _start_daemon(backend + "-sys")
    sess_bus, sess_addr = _start_daemon(backend + "-sess")
    fake_path = w(os.path.join(BASE, "fakelogind.py"), FAKE_LOGIND_SRC, 0o755)
    fake = subprocess.Popen(
        [sys.executable, fake_path, sys_addr],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    watch = None
    try:
        ready = fake.stdout.readline().strip()
        t.eq(ready, "ready", "[%s] fakelogind ready" % backend)

        def cmd(line):
            fake.stdin.write(line + "\n")
            fake.stdin.flush()
            return fake.stdout.readline().strip()

        events = queue.Queue()
        run_dir = os.path.join(BASE, "lw-run-" + backend)
        os.makedirs(run_dir, mode=0o700, exist_ok=True)
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "XDG_SESSION_ID": "t1",
            "NFUA_LOGIND_BUS": sys_addr,
            "DBUS_SESSION_BUS_ADDRESS": sess_addr,
            "NFUA_LOCKSCREEN_RUNTIME_DIR": run_dir,
            "NFUA_HARNESS": "noscreen",
        }
        watch = lockwatch.LockWatch(
            on_lock=lambda why: events.put(("lock", why)),
            on_unlock=lambda why: events.put(("unlock", why)),
            env=env,
            backend=backend,
        )
        t.ok(watch.wait_ready(timeout=5.0), "[%s] LockWatch wait_ready succeeds" % backend, watch.state())
        t.eq(watch.backend, backend, "[%s] selected expected backend" % backend)
        t.eq(watch.session_path, "/org/freedesktop/login1/session/t1", "[%s] resolved session_path" % backend)
        t.eq(watch.locked, False, "[%s] starts unlocked" % backend)
        t.eq(watch.is_locked(), False, "[%s] is_locked() starts False" % backend)

        def next_event(timeout=2.0):
            try:
                return events.get(timeout=timeout)
            except queue.Empty:
                return None

        # 1. PrepareForSleep(true) -> lock("sleep")
        t.eq(cmd("sleep true"), "ok", "[%s] emit PrepareForSleep(true)" % backend)
        t.eq(next_event(), ("lock", "sleep"), "[%s] PrepareForSleep(true) triggers on_lock('sleep')" % backend)
        t.eq(watch.locked, True, "[%s] watch.locked is True after sleep" % backend)

        # 2. PrepareForSleep(false) while LockedHint is True -> does NOT unlock
        cmd("sethint true")
        cmd("sleep false")
        t.eq(next_event(timeout=0.35), None, "[%s] PrepareForSleep(false) ignored while LockedHint=true" % backend)
        t.eq(watch.locked, True, "[%s] watch.locked stays True" % backend)

        # 3. PrepareForSleep(false) while LockedHint is False -> triggers on_unlock("wake")
        cmd("sethint false")
        cmd("sleep false")
        t.eq(next_event(), ("unlock", "wake"), "[%s] PrepareForSleep(false) triggers on_unlock('wake') when unlocked" % backend)
        t.eq(watch.locked, False, "[%s] watch.locked becomes False" % backend)

        # 4. Session.Lock on another session -> ignored
        cmd("lock /org/freedesktop/login1/session/other")
        t.eq(next_event(timeout=0.3), None, "[%s] other session Lock ignored" % backend)

        # 5. Session.Lock on own session -> lock("logind Lock")
        cmd("lock /org/freedesktop/login1/session/t1")
        t.eq(next_event(), ("lock", "logind Lock"), "[%s] own Session.Lock triggers on_lock('logind Lock')" % backend)
        t.eq(watch.locked, True, "[%s] watch.locked is True after Session.Lock" % backend)

        # 6. Session.Unlock on own session -> unlock("logind Unlock")
        cmd("unlock /org/freedesktop/login1/session/t1")
        t.eq(next_event(), ("unlock", "logind Unlock"), "[%s] own Session.Unlock triggers on_unlock('logind Unlock')" % backend)
        t.eq(watch.locked, False, "[%s] watch.locked is False after Session.Unlock" % backend)

        # 7. PropertiesChanged(LockedHint=true / false)
        cmd("hint /org/freedesktop/login1/session/t1 true")
        t.eq(next_event(), ("lock", "LockedHint"), "[%s] PropertiesChanged LockedHint=true triggers on_lock" % backend)
        cmd("hint /org/freedesktop/login1/session/t1 false")
        t.eq(next_event(), ("unlock", "LockedHint"), "[%s] PropertiesChanged LockedHint=false triggers on_unlock" % backend)

        # 8. Session bus io.github.nfuaos.LockScreen.Locking
        subprocess.run(
            ["gdbus", "emit", "--session", "--object-path", "/io/github/nfuaos/LockScreen",
             "--signal", "io.github.nfuaos.LockScreen.Locking"],
            env=dict(os.environ, DBUS_SESSION_BUS_ADDRESS=sess_addr),
            check=True, capture_output=True, timeout=3,
        )
        t.eq(next_event(), ("lock", "lock screen"), "[%s] session LockScreen.Locking triggers on_lock('lock screen')" % backend)
        t.eq(watch.locked, True, "[%s] watch.locked True after LockScreen.Locking" % backend)
        t.eq(watch.is_locked(), True, "[%s] watch.is_locked() True after LockScreen.Locking" % backend)
    finally:
        if watch is not None:
            watch.close()
        try:
            fake.stdin.close()
            fake.wait(timeout=2)
        except Exception:
            fake.kill()
        for p in (sys_bus, sess_bus):
            p.terminate()
            try:
                p.wait(timeout=2)
            except Exception:
                p.kill()


def test_lockwatch_backends():
    _run_lockwatch_backend("gio")
    _run_lockwatch_backend("gdbus")


def _run_seed_and_zero_fork(backend):
    sys_bus, sys_addr = _start_daemon("seed-" + backend)
    fake_path = w(os.path.join(BASE, "fakelogind.py"), FAKE_LOGIND_SRC, 0o755)
    fake = subprocess.Popen(
        [sys.executable, fake_path, sys_addr],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    watch = None
    try:
        t.eq(fake.stdout.readline().strip(), "ready", "[%s] seed fakelogind ready" % backend)

        def cmd(line):
            fake.stdin.write(line + "\n")
            fake.stdin.flush()
            return fake.stdout.readline().strip()

        # Seed LockedHint=True BEFORE LockWatch starts
        t.eq(cmd("sethint true"), "ok", "[%s] preset LockedHint=true" % backend)
        run_dir = os.path.join(BASE, "lw-seed-" + backend)
        os.makedirs(run_dir, mode=0o700, exist_ok=True)
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "XDG_SESSION_ID": "t1",
            "NFUA_LOGIND_BUS": sys_addr,
            "DBUS_SESSION_BUS_ADDRESS": lockwatch._NO_BUS,
            "NFUA_LOCKSCREEN_RUNTIME_DIR": run_dir,
            "NFUA_HARNESS": "noscreen",
        }
        events = queue.Queue()
        watch = lockwatch.LockWatch(
            on_lock=lambda why: events.put(("lock", why)),
            on_unlock=lambda why: events.put(("unlock", why)),
            env=env,
            backend=backend,
        )
        t.ok(watch.wait_ready(timeout=5.0), "[%s] seed LockWatch wait_ready" % backend, watch.state())
        t.eq(watch.locked, True, "[%s] startup seed LockedHint=True -> .locked True" % backend)
        t.eq(watch.is_locked(), True, "[%s] startup seed LockedHint=True -> .is_locked() True" % backend)

        # Verify zero subprocess calls after startup during is_locked() and signal updates
        orig_run = subprocess.run
        orig_popen = subprocess.Popen
        orig_run_cmd = lockwatch._run_cmd
        forks = []

        def deny_run(*a, **kw):
            forks.append(("run", a))
            raise AssertionError("unexpected subprocess.run after startup: %r" % (a,))

        def deny_popen(*a, **kw):
            forks.append(("popen", a))
            raise AssertionError("unexpected subprocess.Popen after startup: %r" % (a,))

        def deny_cmd(*a, **kw):
            forks.append(("_run_cmd", a))
            raise AssertionError("unexpected lockwatch._run_cmd after startup: %r" % (a,))

        subprocess.run = deny_run
        subprocess.Popen = deny_popen
        lockwatch._run_cmd = deny_cmd
        try:
            for _ in range(5):
                t.eq(watch.is_locked(), True, "[%s] cached is_locked() True with zero forks" % backend)

            cmd("unlock /org/freedesktop/login1/session/t1")
            t.eq(events.get(timeout=2.0), ("unlock", "logind Unlock"), "[%s] Unlock event received" % backend)
            t.eq((watch.locked, watch.is_locked()), (False, False), "[%s] Unlock updates cached state" % backend)

            cmd("lock /org/freedesktop/login1/session/t1")
            t.eq(events.get(timeout=2.0), ("lock", "logind Lock"), "[%s] Lock event received" % backend)
            t.eq((watch.locked, watch.is_locked()), (True, True), "[%s] Lock updates cached state" % backend)

            cmd("hint /org/freedesktop/login1/session/t1 false")
            t.eq(events.get(timeout=2.0), ("unlock", "LockedHint"), "[%s] LockedHint=false received" % backend)
            t.eq((watch.locked, watch.is_locked()), (False, False), "[%s] LockedHint=false updates cached state" % backend)

            cmd("hint /org/freedesktop/login1/session/t1 true")
            t.eq(events.get(timeout=2.0), ("lock", "LockedHint"), "[%s] LockedHint=true received" % backend)
            t.eq((watch.locked, watch.is_locked()), (True, True), "[%s] LockedHint=true updates cached state" % backend)
        finally:
            subprocess.run = orig_run
            subprocess.Popen = orig_popen
            lockwatch._run_cmd = orig_run_cmd
        t.eq(forks, [], "[%s] zero subprocess calls during cached checks and signal updates" % backend)
    finally:
        if watch is not None:
            watch.close()
        try:
            fake.stdin.close()
            fake.wait(timeout=2)
        except Exception:
            fake.kill()
        sys_bus.terminate()
        try:
            sys_bus.wait(timeout=2)
        except Exception:
            sys_bus.kill()


def test_lockwatch_startup_seed_and_zero_fork():
    _run_seed_and_zero_fork("gio")
    _run_seed_and_zero_fork("gdbus")

    # Marker file seed synchronously at __init__ even with auto_start=False and no bus
    run_dir = os.path.join(BASE, "lw-marker-sync")
    os.makedirs(run_dir, mode=0o700, exist_ok=True)
    mfile = w(os.path.join(run_dir, "locked-%d" % os.getpid()), "")
    try:
        w_sync = lockwatch.LockWatch(
            on_lock=lambda _r: None,
            auto_start=False,
            env={"NFUA_LOCKSCREEN_RUNTIME_DIR": run_dir, "DBUS_SESSION_BUS_ADDRESS": lockwatch._NO_BUS, "NFUA_HARNESS": "noscreen"},
        )
        t.eq((w_sync.locked, w_sync.is_locked()), (True, True), "marker file seeds locked synchronously at __init__")
        w_sync.close()
    finally:
        os.unlink(mfile)


def test_lockwatch_zero_arg_callback():
    sys_bus, sys_addr = _start_daemon("zeroarg")
    fake_path = w(os.path.join(BASE, "fakelogind.py"), FAKE_LOGIND_SRC, 0o755)
    fake = subprocess.Popen(
        [sys.executable, fake_path, sys_addr],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    watch = None
    try:
        fake.stdout.readline()
        hits = queue.Queue()
        watch = lockwatch.LockWatch(
            on_lock=lambda: hits.put("locked0"),
            on_unlock=lambda: hits.put("unlocked0"),
            bus_env=sys_addr,
            env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "DBUS_SESSION_BUS_ADDRESS": lockwatch._NO_BUS, "NFUA_HARNESS": "noscreen"},
        )
        t.ok(watch.wait_ready(timeout=3.0), "zero-arg LockWatch ready")
        fake.stdin.write("lock /org/freedesktop/login1/session/bypid\n")
        fake.stdin.flush()
        fake.stdout.readline()
        t.eq(hits.get(timeout=2.0), "locked0", "zero-arg on_lock called")
        fake.stdin.write("unlock /org/freedesktop/login1/session/bypid\n")
        fake.stdin.flush()
        fake.stdout.readline()
        t.eq(hits.get(timeout=2.0), "unlocked0", "zero-arg on_unlock called")
    finally:
        if watch is not None:
            watch.close()
        try:
            fake.stdin.close()
            fake.wait(timeout=2)
        except Exception:
            fake.kill()
        sys_bus.terminate()
        try:
            sys_bus.wait(timeout=2)
        except Exception:
            sys_bus.kill()


def test_lockwatch_immediate_close_no_proc_leak():
    sys_bus, sys_addr = _start_daemon("immclose-sys")
    sess_bus, sess_addr = _start_daemon("immclose-sess")
    try:
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "NFUA_LOGIND_BUS": sys_addr,
            "DBUS_SESSION_BUS_ADDRESS": sess_addr,
            "NFUA_HARNESS": "noscreen",
        }
        for _i in range(5):
            w_imm = lockwatch.LockWatch(on_lock=lambda _r: None, env=env, backend="gdbus")
            w_imm.close()
            t.ok(all(p.poll() is not None for p in w_imm._procs), "immediate close leaves zero live gdbus/dbus-monitor procs")
            t.ok(w_imm._thread is not None and not w_imm._thread.is_alive(), "immediate close joins gdbus thread")
    finally:
        for b in (sys_bus, sess_bus):
            b.terminate()
            try:
                b.wait(timeout=2)
            except Exception:
                b.kill()


for fn in (
    test_stdlib_only_import,
    test_is_session_locked_overrides_and_markers,
    test_is_session_locked_logind_and_fail_closed,
    test_lockwatch_backends,
    test_lockwatch_startup_seed_and_zero_fork,
    test_lockwatch_zero_arg_callback,
    test_lockwatch_immediate_close_no_proc_leak,
):
    t.section(fn)

rc = t.finish()
if rc == 0:
    shutil.rmtree(BASE, ignore_errors=True)
else:
    print("kept:", BASE)
sys.exit(rc)
