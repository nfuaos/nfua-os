"""Shared session-lock detection and D-Bus lock/sleep watcher (0.2.51).

Toolkit-neutral (standard library only at import time): works in PyQt6 apps, GTK 3 apps, and
headless Python daemons without depending on which main loop the caller runs.

  is_session_locked(env=None, refresh=False, fail_closed=True,
                    override_var="NFUA_LOCK_STATE", allow_test_override=None) -> bool
      Checks (in order):
        1. Test override ($NFUA_LOCK_STATE / override_var), allowed ONLY in test/harness mode
           (or when allow_test_override=True); never honored in a normal desktop session.
        2. Live lockscreen marker (`$XDG_RUNTIME_DIR/nfua/lockscreen/locked-<pid>` or
           `/tmp/nfua-lockscreen-<uid>/locked-<pid>`; overridden by $NFUA_LOCKSCREEN_RUNTIME_DIR):
           verifies directory and file ownership, live PID (`os.kill(pid, 0)`), `/proc/<pid>`
           UID, and non-zombie/non-dead state.
        3. logind `org.freedesktop.login1.Session.LockedHint` via `busctl get-property` with
           `gdbus call` fallback (or `gdbus call --address $NFUA_LOGIND_BUS` in tests).
           Fail-closed by default in real sessions when neither confirms `false`.

  LockWatch(on_lock, on_unlock=None, bus_env=None, auto_start=True)
      Watches system-bus logind (`PrepareForSleep`, `Session.Lock`, `Session.Unlock`,
      `PropertiesChanged` for `LockedHint`) and session-bus `io.github.nfuaos.LockScreen.Locking`.
      Uses `Gio.DBusConnection` on a dedicated background `GLib.MainContext` + `GLib.MainLoop`
      thread when PyGObject (`gi.repository.Gio`/`GLib`) is available, or falls back to a
      `gdbus monitor` / `dbus-monitor` thread using the standard library alone.

      Thread-safety: `on_lock(reason)` and `on_unlock(reason)` are invoked from the watcher's
      background thread (or GLib thread). Qt callers should marshal UI/window work onto the main
      thread via a QObject `pyqtSignal` (queued connection) or `QMetaObject.invokeMethod`; GTK
      callers via `GLib.idle_add`. (Note: bare `QTimer.singleShot(0, fn)` without a main-thread
      receiver does not dispatch from a Python `threading.Thread`.)
"""

import inspect
import os
import re
import shutil
import stat
import subprocess
import threading
import time

from nfua_common import automation, legacy

LOGIND = "org.freedesktop.login1"
MANAGER = "/org/freedesktop/login1"
SESSION_PREFIX = "/org/freedesktop/login1/session/"
SHELL_IFACE = "io.github.nfuaos.LockScreen"
SHELL_SIGNAL = "Locking"

_NO_BUS = "unix:path=/nonexistent/nfua-common-no-bus"
_QUERY_TIMEOUT = 0.20
_CACHE_TTL = 0.15
_cache_lock = threading.Lock()
_logind_cache = {"key": None, "locked": False, "ts": 0.0}


def _env_dict(env):
    return os.environ if env is None else env


def _is_truthy(val):
    return str(val or "").strip().lower() in ("1", "true", "yes", "on")


def _in_test_harness(env):
    if _is_truthy(env.get("NFUA_LOCKWATCH_FORCE_REAL")):
        return False
    if legacy.getenv("NFUA_HARNESS", "", env):
        return True
    if env.get("NFUA_HIDDEN_DISPLAY") or env.get("NFUA_LOCK_TEST"):
        return True
    for k, v in env.items():
        if k.startswith("NFUA_") and k.endswith("_TEST") and v:
            return True
    if env.get("DBUS_SESSION_BUS_ADDRESS") == _NO_BUS:
        return True
    return False


def _allow_override(env, allow_test_override):
    if allow_test_override is not None:
        return bool(allow_test_override)
    if _in_test_harness(env):
        return True
    if automation.in_environ(env):
        return True
    if env.get("NFUA_LOCK_TEST"):
        return True
    return any(k.startswith("NFUA_") and k.endswith("_TEST") and v for k, v in env.items())


def _encode_session_id(sid):
    enc = "".join(
        c if c.isalnum() and c.isascii() and not (i == 0 and c.isdigit()) else "_%02x" % ord(c)
        for i, c in enumerate(sid)
    )
    return SESSION_PREFIX + enc


def _session_object_path(env):
    sid = env.get("XDG_SESSION_ID")
    if sid:
        return _encode_session_id(sid)
    sp = env.get("NFUA_LOCKSCREEN_SESSION_PATH", "")
    if sp.startswith(SESSION_PREFIX) and len(sp) > len(SESSION_PREFIX):
        return sp
    return SESSION_PREFIX + "auto"


def _marker_dirs(env):
    override = env.get("NFUA_LOCKSCREEN_RUNTIME_DIR")
    if override:
        return [override]
    dirs = []
    xdg = env.get("XDG_RUNTIME_DIR")
    if xdg:
        dirs.append(os.path.join(xdg, "nfua", "lockscreen"))
    dirs.append("/tmp/nfua-lockscreen-%d" % os.geteuid())
    return dirs


def _dir_has_live_marker(rdir, uid):
    try:
        st_dir = os.lstat(rdir)
    except OSError:
        return False
    if not stat.S_ISDIR(st_dir.st_mode) or st_dir.st_uid != uid:
        return False
    try:
        entries = os.listdir(rdir)
    except OSError:
        return False
    for name in entries:
        if not name.startswith("locked-"):
            continue
        try:
            pid = int(name[7:])
        except ValueError:
            continue
        if pid <= 0:
            continue
        try:
            mst = os.lstat(os.path.join(rdir, name))
            if not stat.S_ISREG(mst.st_mode) or mst.st_uid != uid:
                continue
            os.kill(pid, 0)
            pst = os.stat("/proc/%d" % pid)
            if pst.st_uid != uid:
                continue
            with open("/proc/%d/stat" % pid, encoding="utf-8", errors="replace") as f:
                proc_state = f.read().rsplit(")", 1)[1].split()[0]
            if proc_state not in ("Z", "X"):
                return True
        except (OSError, ValueError, IndexError):
            continue
    return False


def _lockscreen_marker_up(env):
    uid = os.geteuid()
    return any(_dir_has_live_marker(d, uid) for d in _marker_dirs(env))


def _run_cmd(argv, env, timeout=_QUERY_TIMEOUT):
    try:
        r = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            env=env,
        )
        if r.returncode == 0:
            return r.stdout
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def _parse_bool_output(out):
    if out is None:
        return None
    low = out.strip().lower()
    if not low:
        return None
    # busctl: "b false" / "b true"; gdbus: "(false,)" / "(<false>,)"
    tokens = [t.strip("(),<>\"'") for t in low.split()]
    for tok in reversed(tokens):
        if tok == "true":
            return True
        if tok == "false":
            return False
    m = re.search(r"\b(true|false)\b", low)
    if m:
        return m.group(1) == "true"
    return None


def _query_logind_locked(env, fail_closed=True, fail_closed_in_test=False, session_path=None):
    obj = session_path or _session_object_path(env)
    addr = env.get("NFUA_LOGIND_BUS")
    if addr:
        cmds = [
            [
                "gdbus", "call", "--address", addr, "--dest", LOGIND,
                "--object-path", obj, "--method", "org.freedesktop.DBus.Properties.Get",
                "org.freedesktop.login1.Session", "LockedHint",
            ],
        ]
    else:
        cmds = [
            ["busctl", "get-property", LOGIND, obj, "org.freedesktop.login1.Session", "LockedHint"],
            [
                "gdbus", "call", "--system", "--dest", LOGIND,
                "--object-path", obj, "--method", "org.freedesktop.DBus.Properties.Get",
                "org.freedesktop.login1.Session", "LockedHint",
            ],
        ]
    for argv in cmds:
        parsed = _parse_bool_output(_run_cmd(argv, env))
        if parsed is not None:
            return parsed
    if not fail_closed:
        return False
    if _in_test_harness(env) and not fail_closed_in_test:
        return False
    return True


def is_session_locked(
    env=None,
    refresh=False,
    fail_closed=True,
    override_var="NFUA_LOCK_STATE",
    allow_test_override=None,
    fail_closed_in_test=False,
):
    """Return True when the user's session is (or may be) locked."""
    e = _env_dict(env)
    if _allow_override(e, allow_test_override) and override_var:
        raw = e.get(override_var)
        if raw is not None:
            low = raw.strip().lower()
            if low in ("1", "true", "yes", "locked"):
                return True
            if low in ("0", "false", "no", "unlocked"):
                return False

    if _lockscreen_marker_up(e):
        return True

    use_cache = (
        not refresh
        and env is None
        and not _in_test_harness(e)
        and not _is_truthy(e.get("NFUA_LOCKWATCH_FORCE_REAL"))
    )
    if use_cache:
        key = (_session_object_path(e), e.get("NFUA_LOGIND_BUS", ""), fail_closed)
        now = time.monotonic()
        with _cache_lock:
            if _logind_cache["key"] == key and (now - _logind_cache["ts"]) < _CACHE_TTL:
                return _logind_cache["locked"]

    locked = _query_logind_locked(e, fail_closed=fail_closed, fail_closed_in_test=fail_closed_in_test)
    if use_cache:
        with _cache_lock:
            _logind_cache.update(key=key, locked=bool(locked), ts=time.monotonic())
    return bool(locked)


def _accepts_arg(fn):
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return True
    for p in sig.parameters.values():
        if p.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.VAR_POSITIONAL,
        ):
            return True
    return False


def _resolve_bus_addresses(env, bus_env):
    """Return (system_addr_or_None, session_addr_or_None)."""
    session_addr = env.get("DBUS_SESSION_BUS_ADDRESS") or None
    system_addr = env.get("NFUA_LOGIND_BUS") or None
    if isinstance(bus_env, dict):
        system_addr = bus_env.get("NFUA_LOGIND_BUS") or bus_env.get("system") or system_addr
        session_addr = bus_env.get("DBUS_SESSION_BUS_ADDRESS") or bus_env.get("session") or session_addr
    elif isinstance(bus_env, str) and bus_env:
        if ":" in bus_env and ("=" in bus_env or bus_env.startswith(("unix:", "tcp:", "nonce-tcp:"))):
            system_addr = bus_env
        else:
            system_addr = env.get(bus_env) or system_addr
    return system_addr, session_addr


def _load_gio():
    try:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib
        return Gio, GLib
    except (ImportError, ValueError):
        return None, None


class LockWatch:
    """Background watcher for logind sleep/lock/unlock signals and LockScreen.Locking.

    Works identically in Qt, GTK, and headless Python processes:
      - With PyGObject: runs a dedicated `GLib.MainContext` + `GLib.MainLoop` thread.
      - Without PyGObject (or `backend="gdbus"`): runs `gdbus monitor` / `dbus-monitor` threads.

    Thread-safety: `on_lock(reason)` and `on_unlock(reason)` run on the watcher's background
    thread. Qt callers should bridge via a `QObject` `pyqtSignal` (or `QMetaObject.invokeMethod`);
    GTK callers via `GLib.idle_add`.
    """

    def __init__(self, on_lock, on_unlock=None, bus_env=None, auto_start=True, env=None, backend="auto"):
        self.on_lock = on_lock
        self.on_unlock = on_unlock
        self._on_lock_arg = _accepts_arg(on_lock) if on_lock is not None else False
        self._on_unlock_arg = _accepts_arg(on_unlock) if on_unlock is not None else False
        self._env = dict(os.environ if env is None else env)
        self._system_addr, self._session_addr = _resolve_bus_addresses(self._env, bus_env)
        self._backend_pref = (self._env.get("NFUA_LOCKWATCH_BACKEND") or backend or "auto").lower()

        self._state_lock = threading.Lock()
        self._signal_seen = False
        self._locked = _lockscreen_marker_up(self._env)
        self.alive = False
        self.error = None
        self.session_path = None
        self.backend = None
        self.system_connected = False
        self.session_connected = False

        self._ready_event = threading.Event()
        self._thread = None
        self._closed = False

        # Gio backend state
        self._gio = None
        self._glib = None
        self._ctx = None
        self._loop = None
        self._subs = []
        self._system_conn = None
        self._session_conn = None
        self._system_own_conn = False
        self._session_own_conn = False
        self._system_done = False
        self._session_done = False

        # gdbus/CLI fallback state
        self._procs = []
        self._subthreads = []

        if auto_start:
            self.start()

    @property
    def locked(self):
        with self._state_lock:
            return self._locked

    def is_locked(self):
        """Return cached session-lock state from memory without spawning subprocesses."""
        with self._state_lock:
            return bool(self._locked)

    def _set_locked(self, value, from_signal=False):
        with self._state_lock:
            self._locked = bool(value)
            if from_signal:
                self._signal_seen = True

    def _emit_lock(self, reason):
        self._set_locked(True, from_signal=True)
        if self.on_lock is None or not self.alive:
            return
        if self._on_lock_arg:
            self.on_lock(reason)
        else:
            self.on_lock()

    def _emit_unlock(self, reason):
        self._set_locked(False, from_signal=True)
        if self.on_unlock is None or not self.alive:
            return
        if self._on_unlock_arg:
            self.on_unlock(reason)
        else:
            self.on_unlock()

    def _handle_prepare_for_sleep(self, going):
        if going:
            self._emit_lock("sleep")
        else:
            check_env = dict(self._env)
            if self._system_addr:
                check_env["NFUA_LOGIND_BUS"] = self._system_addr
            if self.session_path and not check_env.get("XDG_SESSION_ID"):
                check_env["NFUA_LOCKSCREEN_SESSION_PATH"] = self.session_path
            if not is_session_locked(env=check_env):
                self._emit_unlock("wake")
            else:
                self._set_locked(True, from_signal=True)

    def _handle_session_lock(self, path):
        if self.session_path is None or path == self.session_path:
            self._emit_lock("logind Lock")

    def _handle_session_unlock(self, path):
        if self.session_path is None or path == self.session_path:
            self._emit_unlock("logind Unlock")

    def _handle_locked_hint_change(self, path, hint):
        if self.session_path is not None and path != self.session_path:
            return
        if hint:
            self._emit_lock("LockedHint")
        else:
            self._emit_unlock("LockedHint")

    def start(self):
        if self._thread is not None or self._closed:
            return self
        if _lockscreen_marker_up(self._env):
            with self._state_lock:
                if not self._signal_seen:
                    self._locked = True
        self.alive = True
        Gio, GLib = (None, None) if self._backend_pref == "gdbus" else _load_gio()
        if Gio is not None and GLib is not None:
            self._gio = Gio
            self._glib = GLib
            self.backend = "gio"
            self._thread = threading.Thread(target=self._run_gio, name="nfua-lockwatch", daemon=True)
        else:
            self.backend = "gdbus"
            self._thread = threading.Thread(target=self._run_gdbus, name="nfua-lockwatch", daemon=True)
        self._thread.start()
        return self

    def wait_ready(self, timeout=2.0):
        return self._ready_event.wait(timeout)

    def state(self):
        return {
            "backend": self.backend,
            "logind": self.system_connected,
            "session_path": self.session_path,
            "lock_screen_signal": self.session_connected,
            "locked": self.locked,
            "error": self.error,
        }

    # ------------------------------------------------------------------ Gio backend
    def _mark_gio_ready(self):
        if self._system_done and self._session_done:
            self._ready_event.set()

    def _gio_sub(self, conn, sender, iface, member, path, cb, arg0=None):
        sid = conn.signal_subscribe(
            sender, iface, member, path, arg0, self._gio.DBusSignalFlags.NONE, cb
        )
        self._subs.append((conn, sid))

    def _gio_flush_match(self, conn, done_attr):
        def _after(_c, _res):
            setattr(self, done_attr, True)
            self._mark_gio_ready()

        conn.call(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "GetId",
            None,
            self._glib.VariantType("(s)"),
            self._gio.DBusCallFlags.NONE,
            1000,
            None,
            _after,
        )

    def _run_gio(self):
        Gio, GLib = self._gio, self._glib
        ctx = GLib.MainContext()
        loop = GLib.MainLoop(ctx)
        self._ctx = ctx
        self._loop = loop
        ctx.push_thread_default()
        try:
            flags = (
                Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
                | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
            )
            if self._system_addr:
                self._system_own_conn = True
                Gio.DBusConnection.new_for_address(
                    self._system_addr, flags, None, None, self._gio_system_up
                )
            else:
                Gio.bus_get(Gio.BusType.SYSTEM, None, self._gio_system_up)

            if self._session_addr == _NO_BUS:
                self._session_done = True
            elif self._session_addr:
                self._session_own_conn = True
                Gio.DBusConnection.new_for_address(
                    self._session_addr, flags, None, None, self._gio_session_up
                )
            else:
                Gio.bus_get(Gio.BusType.SESSION, None, self._gio_session_up)

            self._mark_gio_ready()
            if self.alive:
                loop.run()
        finally:
            self._cleanup_gio()
            self._ready_event.set()
            ctx.pop_thread_default()

    def _gio_system_up(self, _src, res):
        Gio, GLib = self._gio, self._glib
        try:
            conn = (
                Gio.DBusConnection.new_for_address_finish(res)
                if self._system_own_conn
                else Gio.bus_get_finish(res)
            )
        except GLib.Error as e:
            self.error = "logind not reachable: %s" % e.message
            self._system_done = True
            self._mark_gio_ready()
            return
        if not self.alive:
            self._system_done = True
            self._mark_gio_ready()
            return
        self._system_conn = conn
        self.system_connected = True
        self._gio_sub(conn, LOGIND, LOGIND + ".Manager", "PrepareForSleep", MANAGER, self._gio_sleep)
        sid = self._env.get("XDG_SESSION_ID")
        method, args = (
            ("GetSession", GLib.Variant("(s)", (sid,)))
            if sid
            else ("GetSessionByPID", GLib.Variant("(u)", (os.getpid(),)))
        )
        conn.call(
            LOGIND, MANAGER, LOGIND + ".Manager", method, args,
            GLib.VariantType("(o)"), Gio.DBusCallFlags.NONE, 2000, None, self._gio_got_session,
        )

    def _gio_got_session(self, conn, res):
        GLib = self._glib
        try:
            self.session_path = conn.call_finish(res).unpack()[0]
        except GLib.Error:
            self.session_path = None
        if self.alive:
            self._gio_sub(conn, LOGIND, LOGIND + ".Session", "Lock", self.session_path, self._gio_lock)
            self._gio_sub(conn, LOGIND, LOGIND + ".Session", "Unlock", self.session_path, self._gio_unlock)
            self._gio_sub(
                conn, LOGIND, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                self.session_path, self._gio_props, arg0=LOGIND + ".Session",
            )
            if self.session_path:
                conn.call(
                    LOGIND,
                    self.session_path,
                    "org.freedesktop.DBus.Properties",
                    "Get",
                    GLib.Variant("(ss)", (LOGIND + ".Session", "LockedHint")),
                    GLib.VariantType("(v)"),
                    self._gio.DBusCallFlags.NONE,
                    2000,
                    None,
                    self._gio_got_locked_hint,
                )
            else:
                self._gio_flush_match(conn, "_system_done")
        else:
            self._system_done = True
            self._mark_gio_ready()

    def _gio_got_locked_hint(self, conn, res):
        GLib = self._glib
        hint = None
        try:
            hint = bool(conn.call_finish(res).unpack()[0])
        except (GLib.Error, TypeError, ValueError, IndexError):
            pass
        if hint is not None and self.alive and not self._closed:
            with self._state_lock:
                if not self._signal_seen:
                    self._locked = bool(hint) or _lockscreen_marker_up(self._env)
        if self.alive and not self._closed:
            self._gio_flush_match(conn, "_system_done")
        else:
            self._system_done = True
            self._mark_gio_ready()

    def _gio_sleep(self, _conn, _sender, _path, _iface, _member, params):
        try:
            going = bool(params.unpack()[0])
        except (TypeError, IndexError, ValueError):
            return
        self._handle_prepare_for_sleep(going)

    def _gio_lock(self, _conn, _sender, path, _iface, _member, _params):
        self._handle_session_lock(path)

    def _gio_unlock(self, _conn, _sender, path, _iface, _member, _params):
        self._handle_session_unlock(path)

    def _gio_props(self, _conn, _sender, path, _iface, _member, params):
        try:
            iface, changed, _invalidated = params.unpack()
        except (TypeError, ValueError):
            return
        if iface == LOGIND + ".Session" and isinstance(changed, dict) and "LockedHint" in changed:
            self._handle_locked_hint_change(path, bool(changed["LockedHint"]))

    def _gio_session_up(self, _src, res):
        Gio, GLib = self._gio, self._glib
        try:
            conn = (
                Gio.DBusConnection.new_for_address_finish(res)
                if self._session_own_conn
                else Gio.bus_get_finish(res)
            )
        except GLib.Error:
            self._session_done = True
            self._mark_gio_ready()
            return
        if not self.alive:
            self._session_done = True
            self._mark_gio_ready()
            return
        self._session_conn = conn
        self.session_connected = True
        self._gio_sub(conn, None, SHELL_IFACE, SHELL_SIGNAL, None, self._gio_shell_locking)
        self._gio_flush_match(conn, "_session_done")

    def _gio_shell_locking(self, *_args):
        self._emit_lock("lock screen")

    def _cleanup_gio(self):
        for conn, sid in self._subs:
            try:
                conn.signal_unsubscribe(sid)
            except Exception:
                pass
        self._subs = []
        if self._system_own_conn and self._system_conn is not None:
            try:
                self._system_conn.close_sync(None)
            except Exception:
                pass
        if self._session_own_conn and self._session_conn is not None:
            try:
                self._session_conn.close_sync(None)
            except Exception:
                pass
        self._system_conn = None
        self._session_conn = None

    # ------------------------------------------------------------------ gdbus monitor fallback
    def _wrap_unbuffered(self, argv):
        stdbuf = shutil.which("stdbuf", path=self._env.get("PATH"))
        return [stdbuf, "-oL"] + argv if stdbuf else argv

    def _resolve_session_cli(self):
        bus = ["--address", self._system_addr] if self._system_addr else ["--system"]
        sid = self._env.get("XDG_SESSION_ID")
        if sid:
            method, arg = "org.freedesktop.login1.Manager.GetSession", sid
        else:
            method, arg = "org.freedesktop.login1.Manager.GetSessionByPID", str(os.getpid())
        out = _run_cmd(
            ["gdbus", "call"] + bus + ["--dest", LOGIND, "--object-path", MANAGER, "--method", method, arg],
            self._env,
            timeout=1.0,
        )
        if out:
            m = re.search(r"(/org/freedesktop/login1/session/[A-Za-z0-9_]+)", out)
            if m:
                return m.group(1)
        return None

    def _spawn_monitor(self, argv):
        with self._state_lock:
            if not self.alive or self._closed:
                return None
            proc = subprocess.Popen(
                self._wrap_unbuffered(argv),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                text=True,
                bufsize=1,
                env=self._env,
            )
            self._procs.append(proc)
            return proc

    def _terminate_procs(self):
        with self._state_lock:
            procs = list(self._procs)
        for p in procs:
            if p.poll() is None:
                try:
                    p.terminate()
                except OSError:
                    pass
        for p in procs:
            try:
                p.wait(0.5)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    p.kill()
                    p.wait(0.5)
                except OSError:
                    pass

    def _run_gdbus(self):
        try:
            self.session_path = self._resolve_session_cli()
            with self._state_lock:
                if not self.alive or self._closed:
                    return
            sys_bus = ["--address", self._system_addr] if self._system_addr else ["--system"]
            sys_ready = threading.Event()
            sess_ready = threading.Event()

            try:
                sys_proc = self._spawn_monitor(["gdbus", "monitor"] + sys_bus + ["--dest", LOGIND])
                if sys_proc is None:
                    sys_ready.set()
                else:
                    t_sys = threading.Thread(
                        target=self._read_gdbus_login,
                        args=(sys_proc, sys_ready),
                        name="nfua-lockwatch-sys",
                        daemon=True,
                    )
                    with self._state_lock:
                        self._subthreads.append(t_sys)
                    t_sys.start()
            except OSError as e:
                self.error = "gdbus monitor failed: %s" % e
                sys_ready.set()

            if self._session_addr == _NO_BUS or not self.alive or self._closed:
                sess_ready.set()
            else:
                sess_bus = ["--address", self._session_addr] if self._session_addr else ["--session"]
                rule = "type='signal',interface='%s',member='%s'" % (SHELL_IFACE, SHELL_SIGNAL)
                dbus_mon = shutil.which("dbus-monitor", path=self._env.get("PATH"))
                try:
                    if dbus_mon:
                        sess_proc = self._spawn_monitor([dbus_mon] + sess_bus + ["--profile", rule])
                    else:
                        sess_proc = self._spawn_monitor(["gdbus", "monitor"] + sess_bus + ["--dest", SHELL_IFACE])
                    if sess_proc is None:
                        sess_ready.set()
                    else:
                        t_sess = threading.Thread(
                            target=self._read_session_monitor,
                            args=(sess_proc, sess_ready, bool(dbus_mon)),
                            name="nfua-lockwatch-sess",
                            daemon=True,
                        )
                        with self._state_lock:
                            self._subthreads.append(t_sess)
                        t_sess.start()
                except OSError:
                    sess_ready.set()

            sys_ready.wait(2.5)
            sess_ready.wait(2.0)
            if self.alive and not self._closed:
                seed_env = dict(self._env)
                if self._system_addr:
                    seed_env["NFUA_LOGIND_BUS"] = self._system_addr
                hint = _query_logind_locked(seed_env, fail_closed=False, session_path=self.session_path)
                with self._state_lock:
                    if not self._signal_seen:
                        self._locked = bool(hint) or _lockscreen_marker_up(self._env)
        finally:
            self._ready_event.set()

        try:
            with self._state_lock:
                subs = list(self._subthreads)
            for t in subs:
                t.join()
        finally:
            self._terminate_procs()

    def _read_gdbus_login(self, proc, ready_evt):
        marked = False
        try:
            for raw in proc.stdout:
                if not self.alive:
                    break
                line = raw.strip()
                if not marked:
                    self.system_connected = True
                    marked = True
                    ready_evt.set()
                if not line:
                    continue
                if re.search(r"\borg\.freedesktop\.login1\.Manager\.PrepareForSleep\b", line):
                    m = re.search(r"\(\s*(true|false)", line, re.I)
                    if m:
                        self._handle_prepare_for_sleep(m.group(1).lower() == "true")
                    continue
                m_obj = re.match(r"^([^:\s]+):\s+(.+)$", line)
                if not m_obj:
                    continue
                obj_path, rest = m_obj.group(1), m_obj.group(2)
                if re.search(r"\borg\.freedesktop\.login1\.Session\.Lock\s*\(", rest):
                    self._handle_session_lock(obj_path)
                elif re.search(r"\borg\.freedesktop\.login1\.Session\.Unlock\s*\(", rest):
                    self._handle_session_unlock(obj_path)
                elif (
                    re.search(r"\borg\.freedesktop\.DBus\.Properties\.PropertiesChanged\b", rest)
                    and "org.freedesktop.login1.Session" in rest
                    and "LockedHint" in rest
                ):
                    mh = re.search(r"['\"]LockedHint['\"]\s*:\s*<(true|false)>", rest, re.I)
                    if mh:
                        self._handle_locked_hint_change(obj_path, mh.group(1).lower() == "true")
        finally:
            if not marked:
                ready_evt.set()

    def _read_session_monitor(self, proc, ready_evt, is_dbus_monitor):
        # Give dbus-monitor a tiny beat to finish AddMatch if it didn't print a header yet
        timer = threading.Timer(0.15, ready_evt.set)
        timer.daemon = True
        timer.start()
        try:
            for raw in proc.stdout:
                if not self.alive:
                    break
                line = raw.strip()
                if not self.session_connected:
                    self.session_connected = True
                    ready_evt.set()
                if not line or line.startswith("#"):
                    continue
                if is_dbus_monitor:
                    if line.startswith("sig") and SHELL_IFACE in line and SHELL_SIGNAL in line:
                        self._emit_lock("lock screen")
                else:
                    if SHELL_IFACE + "." + SHELL_SIGNAL in line:
                        self._emit_lock("lock screen")
        finally:
            timer.cancel()
            ready_evt.set()

    def close(self):
        with self._state_lock:
            if self._closed:
                return
            self._closed = True
            self.alive = False
        if self._ctx is not None and self._loop is not None:
            try:
                src = self._glib.Idle()
                src.set_callback(lambda *_a: (self._loop.quit(), False)[1])
                src.attach(self._ctx)
            except Exception:
                try:
                    self._loop.quit()
                except Exception:
                    pass
        self._terminate_procs()
        if self._thread is not None and threading.current_thread() is not self._thread:
            self._thread.join(timeout=1.5)
        self._terminate_procs()
        with self._state_lock:
            subs = list(self._subthreads)
        for t in subs:
            if threading.current_thread() is not t:
                t.join(timeout=0.5)

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()
