"""nfua-lockscreen: command line and resident daemon (standard library + GLib; no Qt here).

  nfua-lockscreen --lock            lock now (the daemon does it; without a daemon this process does)
  nfua-lockscreen --preview         the lock screen in an ordinary window: no grab, no PAM
  nfua-lockscreen --status          JSON: settings in force, the core, last lock / unlock, errors
  nfua-lockscreen --get KEY | --set KEY VALUE | --set K1=V1 K2=V2
  nfua-lockscreen --daemon          resident: logind Lock (Win+L, loginctl lock-session), idle lock,
                                    lock before sleep (logind delay inhibitor, PrepareForSleep)
  nfua-lockscreen --restart         restart the daemon (never touches a lock that is up)
On the live USB session (`boot=casper`) --lock and --daemon do nothing (exit 0).
Exit codes: 0 done, 1 refused / failed, 2 wrong usage.
"""
import json
import os
import signal
import subprocess
import sys

import lockscreen as L
from lockscreen import APP, settings as S, locker
from nfua_common import cli, config, restart  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SCRIPT = os.path.join(ROOT, "nfua-lockscreen")
UNIT = "nfua-lockscreen"          # the daemon's user unit
LOCKUI = os.path.join(ROOT, "ui", "lockui.py")
VERSION = "1.0"
SLEEP_WAIT = 4.5                  # seconds the sleep is held back at most while the lock comes up:
SLEEP_WAIT_MAX = 8.0              # logind's InhibitDelayMaxSec - 0.5 s (5 s by default), 0.5..8 s
SLEEP_WHY = "Lock the screen before the PC sleeps"


def daemon_pid():
    """The daemon's pid (also an older copy's, under the old lock name), else None."""
    return L.holder()


def locker_pid():
    return L.holder("-locker")


def proc_alive(pid):
    try:
        with open("/proc/%d/stat" % int(pid)) as f:
            return f.read().rsplit(")", 1)[1].split()[0] not in ("Z", "X")
    except (OSError, ValueError, IndexError):
        return False


def descends(pid, ancestor, depth=6):
    """pid is ancestor or one of its descendants (xsecurelock > saver_multiplex > saver_nfua)."""
    for _ in range(depth):
        if pid == ancestor:
            return True
        try:
            with open("/proc/%d/stat" % pid) as f:
                pid = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            return False
        if pid <= 1:
            return False
    return False


def core_info():
    v = None
    try:
        v = subprocess.run(["dpkg-query", "-W", "-f=${Version}", "xsecurelock"], capture_output=True,
                           text=True, timeout=3).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        pass
    problem = locker.check_core()
    return {"name": "xsecurelock", "version": v, "binary": locker.XSECURELOCK,
            "auth_module": locker.AUTH, "saver_module": locker.SAVER,
            "authproto": os.path.join(locker.HELPERS, "authproto_pam"), "pam_service": locker.PAM_SERVICE,
            "ok": problem is None, "problem": problem}


def ui_state():
    try:
        with open(os.path.join(S.runtime_dir(), "ui-state.json")) as f:
            d = json.load(f)
        d.pop("rects", None)
        return d if d.get("pid") and os.path.exists("/proc/%d" % d["pid"]) else None
    except (OSError, ValueError, TypeError):
        return None


def power_file():
    try:
        return S.power_config_path()
    except Exception:  # noqa: BLE001
        return None


def status_extra():
    st = locker.read_state()
    lp = locker_pid()
    installed = None
    try:
        with open(S.install_state_file()) as f:
            installed = json.load(f).get("installed")
    except (OSError, ValueError, AttributeError):
        pass
    return {"version": VERSION, "core": core_info(), "locked": bool(lp), "locker_pid": lp,
            "last_lock": st.get("last_lock"), "last_unlock": st.get("last_unlock"),
            "last_unlock_by": st.get("last_unlock_by"),
            "last_error": st.get("last_error"), "ui": ui_state(), "installed": installed,
            "packaged": locker.packaged(),
            "lock_before_sleep": S.wakeup_password(), "lock_before_sleep_from": power_file(),
            "config_file": S.path()}


# ---------------------------------------------------------------- locking
def start_locker(env=None):
    """Start the lock runner in its OWN unit, so a daemon restart can never end a lock."""
    if locker_pid():
        return True, "already locked"
    argv = [sys.executable, SCRIPT, "--run-locker"]
    env = dict(env or os.environ)
    return restart.start_unit(argv, UNIT + "-lock", env=env, fixed=False,
                              description="Lock screen (xsecurelock)")


def lock_now():
    pid = daemon_pid()
    if pid:
        try:
            os.kill(pid, signal.SIGUSR1)
            return 0
        except OSError:
            pass
    return locker.run()


# ---------------------------------------------------------------- daemon
class Daemon:
    def __init__(self):
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib
        self.Gio, self.GLib = Gio, GLib
        self.loop = GLib.MainLoop()
        self.bus = None
        self.session_path = None
        self.idle_since_lock = 0
        self.sleep_fd = None              # logind delay inhibitor for "sleep" (held while awake)
        self.sleep_poll = None            # (GLib source, deadline) while a sleep waits for the lock
        self.sleep_error = None
        self.sleeping = False             # between PrepareForSleep(true) and (false)
        self.sleep_missed = False         # the lock was not up when the sleep went on
        self.sleep_wait = SLEEP_WAIT      # from logind's InhibitDelayMaxUSec (connect_logind)
        self.probe = None                 # X grab probe (lock verification), opened on first use
        self.connect_logind()
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, self.on_usr1)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self.quit)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, self.quit)
        self.idle_unit = 60000
        tick = 15
        if L.env("TEST_LOCK") == "1" and L.env("IDLE_SECONDS"):
            self.idle_unit, tick = 1000, 1          # tests: "minutes" count as seconds
        GLib.timeout_add_seconds(tick, self.idle_tick)
        self.xss = None
        if locker.has_was_locked():
            self.log("was-locked marker present at startup: locking immediately")
            self.lock("was-locked on startup", must=True)

    def log(self, text):
        print("nfua-lockscreen: " + text, file=sys.stderr, flush=True)

    def connect_logind(self):
        Gio = self.Gio
        addr = L.env("LOGIND_BUS")
        try:
            if addr:
                self.bus = Gio.DBusConnection.new_for_address_sync(
                    addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                    Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
            else:
                self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            sid = os.environ.get("XDG_SESSION_ID")
            if sid:
                r = self.bus.call_sync("org.freedesktop.login1", "/org/freedesktop/login1",
                                       "org.freedesktop.login1.Manager", "GetSession",
                                       self.GLib.Variant("(s)", (sid,)), None, 0, 3000, None)
            else:
                r = self.bus.call_sync("org.freedesktop.login1", "/org/freedesktop/login1",
                                       "org.freedesktop.login1.Manager", "GetSessionByPID",
                                       self.GLib.Variant("(u)", (os.getpid(),)), None, 0, 3000, None)
            self.session_path = r.unpack()[0]
            for member in ("Lock", "Unlock"):
                self.bus.signal_subscribe("org.freedesktop.login1", "org.freedesktop.login1.Session",
                                          member, self.session_path, None, 0, self.on_signal)
            self.log("listening for logind Lock on %s" % self.session_path)
            self.bus.signal_subscribe("org.freedesktop.login1", "org.freedesktop.login1.Manager",
                                      "PrepareForSleep", "/org/freedesktop/login1", None, 0,
                                      self.on_prepare_sleep)
            self.sleep_wait = self.inhibit_budget()
            self.take_sleep()
        except Exception as e:  # noqa: BLE001
            self.log("logind not reachable (%s): Win+L via loginctl will not lock; --lock still works" % e)
            locker.write_state(last_error="%s logind: %s" % (locker.now_text(), e))

    def on_signal(self, conn, sender, path, iface, member, params):
        if member == "Lock":
            self.lock("logind Lock")
        elif member == "Unlock":
            # lightdm sends it after the user signed in at the login screen and it returned to
            # this session; only root or this session's own user can make logind send it
            # (docs/DESIGN.md 2.5)
            self.unlock("logind Unlock")

    # ---- lock before sleep: Power Options' "Require a password on wakeup" (H-01)
    def take_sleep(self):
        """Hold logind's delay inhibitor for "sleep": logind then waits (at most its
        InhibitDelayMaxSec) after PrepareForSleep(true) until this fd is closed. Held whatever the
        setting says, so a change in Power Options applies at the next sleep; with the setting off
        it is released at once when the sleep comes."""
        if self.sleep_fd is not None or self.bus is None:
            return
        Gio, GLib = self.Gio, self.GLib
        try:
            r, fdl = self.bus.call_with_unix_fd_list_sync(
                "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "Inhibit",
                GLib.Variant("(ssss)", ("sleep", APP, SLEEP_WHY, "delay")), GLib.VariantType("(h)"),
                Gio.DBusCallFlags.NONE, 3000, None, None)
            fds = fdl.steal_fds() if fdl is not None else []     # ours alone: no copy left in the list
            idx = r.unpack()[0]
            fd = fds[idx]
            for i, other in enumerate(fds):
                if i != idx:
                    os.close(other)
            os.set_inheritable(fd, False)
            self.sleep_fd = fd
            self.sleep_error = None
            self.log("lock before sleep: delay inhibitor held (fd %d)" % fd)
        except Exception as e:  # noqa: BLE001
            text = "lock before sleep: no delay inhibitor (%s); a sleep will lock without waiting" % e
            if text != self.sleep_error:
                self.sleep_error = text
                self.log(text)
                locker.write_state(last_error="%s %s" % (locker.now_text(), text))

    def inhibit_budget(self):
        """How long a sleep may be held back: logind's InhibitDelayMaxUSec minus 0.5 s (logind
        goes on by itself after that), within 0.5..8 s; 4.5 s when logind does not say."""
        try:
            r = self.bus.call_sync("org.freedesktop.login1", "/org/freedesktop/login1",
                                   "org.freedesktop.DBus.Properties", "Get",
                                   self.GLib.Variant("(ss)", ("org.freedesktop.login1.Manager",
                                                              "InhibitDelayMaxUSec")),
                                   self.GLib.VariantType("(v)"), 0, 2000, None)
            usec = int(r.unpack()[0])
            wait = min(SLEEP_WAIT_MAX, max(0.5, usec / 1e6 - 0.5))
        except Exception as e:  # noqa: BLE001
            self.log("lock before sleep: logind's InhibitDelayMaxUSec unknown (%s); waiting at most %.1f s"
                     % (e, SLEEP_WAIT))
            return SLEEP_WAIT
        self.log("lock before sleep: a sleep waits at most %.1f s for the lock" % wait)
        return wait

    # ---- did the lock take? (Real-Hardware Polish 6)
    def lock_verified(self):
        """The lock is really up: xsecurelock's "locked" marker exists, that xsecurelock still runs,
        and the keyboard and pointer grabs are held (a probe grab is refused). Without an X
        connection only the first two count."""
        pid = locker_pid()
        if not locker.is_up(pid):
            return False
        xpid = locker.read_state().get("xsecurelock_pid")
        if not xpid or not proc_alive(xpid):
            return False
        if self.probe is None:
            try:
                from lockscreen import xprobe
                self.probe = xprobe.Probe()
            except Exception as e:  # noqa: BLE001
                self.log("grab probe unavailable: %s" % e)
                self.probe = False
        held = self.probe.held() if self.probe else None
        return held is None or all(held)

    def end_ineffective_lock(self):
        """After a sleep that went on unlocked: an xsecurelock whose marker says "locked" but whose
        grabs are not held is not a lock; end it (SIGTERM, only a process named xsecurelock) so the
        runner locks again at once (it relocks every xsecurelock that ends after the marker)."""
        pid = locker_pid()
        if not locker.is_up(pid) or self.lock_verified():
            return False
        xpid = locker.read_state().get("xsecurelock_pid")
        try:
            with open("/proc/%d/cmdline" % int(xpid), "rb") as f:
                head = f.read().split(b"\0")[:2]          # the program (or the script a shell runs)
            if not any(os.path.basename(a) == b"xsecurelock" for a in head):
                return False
            os.kill(int(xpid), signal.SIGTERM)
        except (OSError, ValueError, TypeError):
            return False
        self.log("after waking: xsecurelock %s said locked but holds no grab; ended so the runner locks again" % xpid)
        return True

    def ui_ready(self):
        """The lock screen's picture is up and its socket listens, so the key that wakes the PC
        reaches it: ui-state.json (written from the UI's event loop, after the socket listens)
        names a live lockui.py of THIS xsecurelock, and the socket file exists."""
        xpid = locker.read_state().get("xsecurelock_pid")
        try:
            with open(os.path.join(S.runtime_dir(), "ui-state.json")) as f:
                upid = int(json.load(f)["pid"])
            with open("/proc/%d/cmdline" % upid, "rb") as f:
                if b"lockui.py" not in f.read():
                    return False
        except (OSError, ValueError, KeyError, TypeError):
            return False
        return bool(xpid) and descends(upid, xpid) and os.path.exists(S.ui_socket())

    def release_sleep(self, why):
        if self.sleep_poll is not None:
            self.GLib.source_remove(self.sleep_poll[0])
            self.sleep_poll = None
        if self.sleep_fd is not None:
            os.close(self.sleep_fd)
            self.sleep_fd = None
            self.log("sleep may go on: %s" % why)

    def on_prepare_sleep(self, conn, sender, path, iface, member, params):
        try:
            going = bool(params.unpack()[0])
        except Exception:  # noqa: BLE001
            return
        self.sleeping = going
        if not going:                                  # woke up (or the sleep failed): ready for the next one
            self.release_sleep("awake again")
            if self.sleep_missed and S.wakeup_password():
                self.end_ineffective_lock()
                # the runner (must-lock mode) keeps trying; a new one starts if it is gone
                self.lock("after waking (the lock was not up before the sleep)", must=True)
            self.sleep_missed = False
            self.take_sleep()
            return
        self.sleep_missed = False
        if not S.wakeup_password():
            self.release_sleep("no password on wakeup (Power Options)")
            return
        if self.lock_verified():
            self.release_sleep("already locked")
            return
        self.lock("before sleep", must=True)
        if self.sleep_fd is None:
            self.sleep_missed = not self.lock_verified()
            return
        if self.sleep_poll is not None:
            self.GLib.source_remove(self.sleep_poll[0])
        deadline = self.GLib.get_monotonic_time() + int(self.sleep_wait * 1e6)
        self.sleep_poll = (self.GLib.timeout_add(25, self.sleep_tick), deadline)

    def sleep_tick(self):
        """Holds the sleep until the lock took (verified) AND its picture listens for the waking key,
        at most sleep_wait s. Lock up but picture still starting at the deadline: the sleep goes on
        (locked; auth_nfua waits for a starting picture after the wake-up). Lock not up: the sleep
        goes on too (logind would not wait longer), loudly: log, last_error, notification; the runner
        is in must-lock mode and keeps trying; after waking the daemon checks again."""
        if self.sleep_poll is None:
            return False
        up = self.lock_verified()
        if up and self.ui_ready():
            self.sleep_poll = None
            self.release_sleep("the lock and the lock screen are up")
            return False
        if self.GLib.get_monotonic_time() >= self.sleep_poll[1]:
            self.sleep_poll = None
            if up:
                self.release_sleep("the lock is up (the lock screen's picture was still starting)")
                return False
            self.sleep_missed = True
            text = ("the lock was not up %.1f s after the sleep began; the sleep went on (the lock keeps "
                    "trying and comes up as soon as the other program lets go)" % self.sleep_wait)
            locker.write_state(last_error="%s %s" % (locker.now_text(), text))
            self.log("NOT LOCKED before sleep: " + text)
            locker.notify("The PC went to sleep NOT locked: another program held the keyboard or mouse. "
                          "It locks as soon as it can.")
            self.release_sleep("the lock was not up after %.1f s" % self.sleep_wait)
            return False
        return True

    def unlock(self, why):
        pid = locker_pid()
        if not pid:
            return
        try:
            os.kill(pid, locker.UNLOCK_SIGNAL)
            self.log("unlock (%s): lock runner %d told to stop" % (why, pid))
        except OSError as e:
            self.log("unlock (%s): %s" % (why, e))

    def on_usr1(self):
        self.lock("--lock")
        return True

    def lock(self, why, must=False):
        """must: a lock for a sleep or idle; the runner (running or new) does not give up (must-lock mode)."""
        if must:
            try:
                locker.ask_until_locked()
            except OSError as e:
                self.log("lock (%s): no must-lock flag (%s)" % (why, e))
        env = dict(os.environ)
        if self.session_path:
            env["NFUA_LOCKSCREEN_SESSION_PATH"] = self.session_path    # the runner's Session.Lock
        ok, detail = start_locker(env)
        self.log("lock (%s): %s" % (why, detail))

    def idle_ms(self):
        if self.xss is None:
            import ctypes
            import ctypes.util

            class Info(ctypes.Structure):
                _fields_ = [("window", ctypes.c_ulong), ("state", ctypes.c_int), ("kind", ctypes.c_int),
                            ("til_or_since", ctypes.c_ulong), ("idle", ctypes.c_ulong),
                            ("eventMask", ctypes.c_ulong)]
            x = ctypes.cdll.LoadLibrary(ctypes.util.find_library("X11") or "libX11.so.6")
            xss = ctypes.cdll.LoadLibrary(ctypes.util.find_library("Xss") or "libXss.so.1")
            x.XOpenDisplay.restype = ctypes.c_void_p
            x.XOpenDisplay.argtypes = [ctypes.c_char_p]
            x.XDefaultRootWindow.restype = ctypes.c_ulong
            x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            xss.XScreenSaverAllocInfo.restype = ctypes.POINTER(Info)
            xss.XScreenSaverQueryInfo.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(Info)]
            d = x.XOpenDisplay(None)
            if not d:
                return 0
            self.xss = (xss, d, x.XDefaultRootWindow(d), xss.XScreenSaverAllocInfo())
        xss, d, root, info = self.xss
        if not xss.XScreenSaverQueryInfo(d, root, info):
            return 0
        return info.contents.idle

    def idle_tick(self):
        if self.sleep_fd is None and not self.sleeping and self.session_path:
            self.take_sleep()                          # a failed take (logind restarted) is tried again
        try:
            minutes = S.load()["idle_minutes"]
            if minutes > 0 and not locker_pid() and self.idle_ms() >= minutes * self.idle_unit:
                self.lock("idle %d min" % minutes, must=True)
        except Exception as e:  # noqa: BLE001
            self.log("idle check: %s" % e)
        return True

    def quit(self):
        self.loop.quit()
        return False

    def run(self):
        self.loop.run()


def run_daemon():
    fds = L.take()                     # an older copy (old lock name) and this one never run together
    if fds is None:
        print("nfua-lockscreen: the daemon already runs (pid %s)" % daemon_pid(), file=sys.stderr)
        return 1
    locker.ensure_built()              # an update's new auth module is built before the first lock
    Daemon().run()
    return 0


def restart_daemon():
    old = daemon_pid()
    ok, detail = restart.restart([sys.executable, SCRIPT, "--daemon"], UNIT,
                                 quit=(lambda: os.kill(old, signal.SIGTERM)) if old else None,
                                 alive=lambda: daemon_pid() is not None, restart_on_failure=True,
                                 description="Lock screen (Win+L, idle)")
    print(detail)
    return 0 if ok else 1


# ---------------------------------------------------------------- command line
def preview():
    from nfua_common import scale
    env = scale.child_env()
    os.execve(sys.executable, [sys.executable, LOCKUI, "--preview"], env)


def live_session():
    """True on the live USB session (`boot=casper`, nfua_common.session.is_live)."""
    try:
        from nfua_common import session
    except ImportError:                  # a library older than 0.2.42: no live image used it
        return False
    return session.is_live()


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        print("\nSettings:")
        for key, takes, default, help_ in cli.table(S.KEYS):
            print("  %-20s %-28s default %-8s %s" % (key, takes, default, help_))
        return 0 if argv else 2
    rc = cli.run_hooks(argv, app=APP, keys=S.KEYS, sock=None, cfg=S.load,
                       write=lambda k, v: config.merge_write(S.path(), {k: v}),
                       write_many=lambda values: config.merge_write(S.path(), values),
                       running=daemon_pid, stopped=status_extra, strict=True)
    if rc is not None:
        return rc
    cmd = argv[0]
    if len(argv) != 1:
        print("nfua-lockscreen: %s takes no arguments" % cmd, file=sys.stderr)
        return 2
    if cmd in ("--lock", "--daemon") and live_session():
        # the live USB session: its user has no password to type, so nothing ever locks (plan 2.5)
        print("nfua-lockscreen: the live session is never locked (%s does nothing here)" % cmd, file=sys.stderr)
        return 0
    if cmd == "--lock":
        return lock_now()
    if cmd == "--run-locker":
        # test mode (keeps the stand-in PAM) is refused by locker.lock_env on the real screen
        return locker.run(test=L.env("TEST_LOCK") == "1")
    if cmd == "--preview":
        preview()
    if cmd == "--daemon":
        return run_daemon()
    if cmd == "--restart":
        return restart_daemon()
    if cmd == "--version":
        print(VERSION)
        return 0
    print("nfua-lockscreen: unknown option %s (see --help)" % cmd, file=sys.stderr)
    return 2
