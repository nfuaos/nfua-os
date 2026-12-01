#!/usr/bin/env python3
"""Daemon + installer in a throwaway Xfce session (inside nfua_hidden: private screen, private bus,
sandbox HOME; xfconfd of the sandbox).
- a stand-in logind on the PRIVATE bus sends Lock: the daemon locks; the password unlocks; logind
  Unlock (lightdm after a greeter sign-in) ends the lock;
- lock before sleep: the daemon holds a delay inhibitor for "sleep"; on PrepareForSleep(true) the
  lock is up BEFORE the inhibitor fd closes (at most ~3 s when it cannot come up); it is taken again
  on PrepareForSleep(false); Power Options' wakeup_password=off releases it at once without a lock;
- `nfua-lockscreen --lock` (signal to the daemon), idle lock (test seconds), --status fields;
- install.py --trial / switch / --undo against stand-in xfce4-screensaver commands; xfconf
  LockCommand set and restored; files put back exactly.
Nothing here reaches the real session: HOME, bus, screen and units (test mode) are the sandbox's."""
import json
import os
import signal
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, ROOT)
import lockscreen  # noqa: E402,F401  (first: finds the library)
from nfua_common.testing.check import Checks          # noqa: E402
from nfua_common.testing import keys                   # noqa: E402
import pamstub                                         # noqa: E402

if os.environ.get("DISPLAY", "").split(".")[0] in (":0", "") or not os.environ.get("W"):
    sys.exit("test_session: only inside nfua_hidden")
W = os.environ["W"]
t = Checks("nfua-lockscreen session")
PW = pamstub.TEST_PASSWORD
os.environ.update(pamstub.setup(os.path.join(W, "pam")))
os.environ.update({"NFUA_LOCKSCREEN_NO_LOGIND": "1", "NFUA_LOCKSCREEN_CANSUSPEND": "no",
                   "NFUA_LOCKSCREEN_TEST_LOCK": "1", "NFUA_COMMON_INSTALL_FENCE": W})
os.environ.pop("XDG_SESSION_ID", None)
from lockscreen import settings as S, locker  # noqa: E402
CMD = os.path.join(ROOT, "nfua-lockscreen")
import lockscreen as L  # noqa: E402
OLDN = L.old_names()[0]                        # the app's old name (command, folders, lock), from the library's table
keys.target(0)


def wait(cond, seconds=8.0, step=0.05):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            v = cond()
        except Exception:  # noqa: BLE001
            v = None
        if v:
            return v
        time.sleep(step)
    return None


def run(*args, env=None):
    return subprocess.run([sys.executable, CMD] + list(args), capture_output=True, text=True, timeout=30,
                          env=env)


def status():
    r = run("--status")
    return json.loads(r.stdout) if r.returncode == 0 else {}


def ui():
    try:
        with open(os.path.join(S.runtime_dir(), "ui-state.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def locked():
    s = status()
    return s.get("locked") and (s.get("ui") or {}).get("state") is not None


def unlock():
    wait(lambda: (status().get("ui") or {}).get("pid"), 5)
    keys.press("space")
    wait(lambda: ui().get("connected"), 4)
    keys.type_text(PW)
    keys.press("Return")
    return wait(lambda: not status().get("locked"), 10)


# ------------------------------------------------------------ stand-in logind on the private bus
import gi  # noqa: E402
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

XML = """<node>
<interface name='org.freedesktop.login1.Manager'>
 <method name='GetSession'><arg type='s' direction='in'/><arg type='o' direction='out'/></method>
 <method name='GetSessionByPID'><arg type='u' direction='in'/><arg type='o' direction='out'/></method>
 <method name='Inhibit'><arg type='s' direction='in'/><arg type='s' direction='in'/><arg type='s' direction='in'/>
  <arg type='s' direction='in'/><arg type='h' direction='out'/></method>
 <signal name='PrepareForSleep'><arg type='b'/></signal>
 <property name='InhibitDelayMaxUSec' type='t' access='read'/>
</interface></node>"""
SESSION_XML = """<node><interface name='org.freedesktop.login1.Session'>
 <method name='Lock'/>
 <signal name='Lock'/><signal name='Unlock'/>
</interface></node>"""
SESSION = "/org/freedesktop/login1/session/_3test"
DELAY_MAX_USEC = 3000000            # the stand-in's InhibitDelayMaxSec: 3 s -> the daemon waits 2.5 s
SLEEP_WAIT = DELAY_MAX_USEC / 1e6 - 0.5


PROBE = """
import ctypes, sys
x = ctypes.cdll.LoadLibrary("libX11.so.6"); x.XOpenDisplay.restype = ctypes.c_void_p
x.XOpenDisplay.argtypes = [ctypes.c_char_p]; x.XDefaultRootWindow.restype = ctypes.c_ulong
x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
x.XGrabKeyboard.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
d = x.XOpenDisplay(None); print(x.XGrabKeyboard(d, x.XDefaultRootWindow(d), 0, 1, 1, 0))
"""


def grabs_held():
    """Another client holds the keyboard grab (a probe grab is refused), in a separate process."""
    r = subprocess.run([sys.executable, "-c", PROBE], capture_output=True, text=True, timeout=10)
    return r.stdout.strip() == "1"


def ui_listening():
    """The lock screen's picture runs (a live lockui.py named in ui-state.json, written from its
    event loop after the socket listens) and its socket exists: the waking key reaches it."""
    try:
        pid = ui().get("pid")
        return bool(pid) and b"lockui.py" in open("/proc/%d/cmdline" % pid, "rb").read() and \
            os.path.exists(S.ui_socket())
    except OSError:
        return False


class FakeLogind:
    def __init__(self):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        node = Gio.DBusNodeInfo.new_for_xml(XML)
        self.bus.register_object("/org/freedesktop/login1", node.interfaces[0], self.call, self.prop, None)
        snode = Gio.DBusNodeInfo.new_for_xml(SESSION_XML)
        self.bus.register_object(SESSION, snode.interfaces[0], self.session_call, None, None)
        self.lock_calls = []          # Session.Lock method calls (= loginctl lock-session): monotonic times
        self.owned = threading.Event()
        Gio.bus_own_name_on_connection(self.bus, "org.freedesktop.login1", 0,
                                       lambda *a: self.owned.set(), None)
        self.loop = GLib.MainLoop()
        threading.Thread(target=self.loop.run, daemon=True).start()

        self.inhibits = []            # [{what, who, why, mode, taken, released, up_at_release}]

    def prop(self, conn, sender, path, iface, name):
        return GLib.Variant("t", DELAY_MAX_USEC) if name == "InhibitDelayMaxUSec" else None

    def session_call(self, conn, sender, path, iface, method, params, inv):
        """Like logind: Session.Lock makes logind broadcast the Lock signal for that session."""
        self.lock_calls.append(time.monotonic())
        inv.return_value(None)
        self.emit("Lock")

    def call(self, conn, sender, path, iface, method, params, inv):
        if method == "Inhibit":
            return self.inhibit(params.unpack(), inv)
        inv.return_value(GLib.Variant("(o)", (SESSION,)))

    def inhibit(self, args, inv):
        """Like logind: the caller gets one end of a pipe; the inhibitor ends when every copy of
        that end is closed (EOF here). At that moment: is the lock up (xsecurelock's marker)?"""
        r, w = os.pipe()
        entry = dict(zip(("what", "who", "why", "mode"), args), taken=time.monotonic(), released=None,
                     up_at_release=None, fd=r)
        fdl = Gio.UnixFDList.new()
        fdl.append(w)
        os.close(w)
        inv.return_value_with_unix_fd_list(GLib.Variant("(h)", (0,)), fdl)
        self.bus.flush_sync(None)
        for fd in fdl.steal_fds():    # our copy of the caller's end goes: only the caller holds it now
            os.close(fd)

        def watch():
            while os.read(r, 64):
                pass
            entry["up_at_release"] = locker.is_up(L.holder("-locker"))
            entry["grabbed_at_release"] = grabs_held()
            entry["ui_at_release"] = ui_listening()
            entry["released"] = time.monotonic()
            os.close(r)
        threading.Thread(target=watch, daemon=True).start()
        self.inhibits.append(entry)

    def emit(self, member):
        self.bus.emit_signal(None, SESSION, "org.freedesktop.login1.Session", member, None)
        self.bus.flush_sync(None)

    def sleep(self, going):
        self.bus.emit_signal(None, "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                             "PrepareForSleep", GLib.Variant("(b)", (going,)))
        self.bus.flush_sync(None)
        return time.monotonic()

    def held(self):
        """The sleep delay inhibitors held now."""
        return [e for e in self.inhibits if e["what"] == "sleep" and e["mode"] == "delay" and e["released"] is None]


# stand-ins the daemon's runner uses in test mode, each switched by a file in W (absent = the real one):
#  - saver: W/ui-delay = seconds before the real saver_nfua starts (a slow lock-screen picture)
#  - xsecurelock: W/fake-xsl = "locks" without grabbing anything (runs its locked command, then idles)
STANDIN = os.path.join(W, "standin")
os.makedirs(STANDIN, exist_ok=True)
SLOW_SAVER, FAKE_XSL = os.path.join(STANDIN, "saver_slow"), os.path.join(STANDIN, "xsecurelock")
with open(SLOW_SAVER, "w") as f:
    f.write("#!/bin/sh\nd=$(cat %s/ui-delay 2>/dev/null); [ -n \"$d\" ] && sleep \"$d\"\nexec %s\n"
            % (W, os.path.join(ROOT, "ui", "saver_nfua")))
with open(FAKE_XSL, "w") as f:
    f.write("#!/bin/sh\nif [ -e %s/fake-xsl ]; then shift; \"$@\"; while :; do sleep 1; done; fi\n"
            "exec /usr/bin/xsecurelock \"$@\"\n" % W)
for f in (SLOW_SAVER, FAKE_XSL):
    os.chmod(f, 0o755)

fake = FakeLogind()
t.ok(fake.owned.wait(5), "stand-in logind owns its name on the private bus")
run("--set", "idle_minutes=0")
denv = dict(os.environ, NFUA_LOCKSCREEN_LOGIND_BUS=os.environ["DBUS_SESSION_BUS_ADDRESS"],
            NFUA_LOCKSCREEN_IDLE_SECONDS="1", NFUA_LOCK_TEST_SAVER=SLOW_SAVER, NFUA_LOCK_TEST_XSECURELOCK=FAKE_XSL)
denv.pop("NFUA_LOCKSCREEN_NO_LOGIND")
dlog = open(os.path.join(W, "daemon.log"), "w")
d = subprocess.Popen([sys.executable, CMD, "--daemon"], env=denv, stdout=dlog, stderr=dlog)
t.ok(wait(lambda: status().get("running"), 6), "daemon runs (--status running)")
t.eq(open("/proc/%d/comm" % d.pid).read().strip(), "nfua-lockscreen", "process name (Task Manager): nfua-lockscreen")
time.sleep(0.5)
t.ok("listening for logind Lock on %s" % SESSION in open(os.path.join(W, "daemon.log")).read(),
     "daemon listens to Lock on its session")

fake.emit("Lock")
t.ok(wait(locked, 15), "logind Lock (= Win+L / loginctl lock-session) locks")
st = status()
t.ok((st.get("ui") or {}).get("state") == "lock" and st.get("core", {}).get("ok"), "--status shows the UI state and the core", st.get("ui"))
def lock_procs():
    """xsecurelock / UI / auth processes of THIS test (W in their environment)."""
    out = []
    for p in os.listdir("/proc"):
        try:
            if not p.isdigit():
                continue
            cmd = open("/proc/%s/cmdline" % p, "rb").read()
            if (b"xsecurelock" in cmd or b"lockui.py" in cmd or b"auth_nfua" in cmd) and \
                    ("W=" + W).encode() in open("/proc/%s/environ" % p, "rb").read():
                out.append(p)
        except OSError:
            pass
    return out


fake.emit("Unlock")
t.ok(wait(lambda: not status().get("locked"), 5),
     "logind Unlock for our session ends the lock (lightdm after a greeter sign-in)")
st = status()
t.eq(st.get("last_unlock_by"), "logind Unlock", "--status: last_unlock_by = logind Unlock")
t.ok(wait(lambda: not lock_procs(), 5), "no xsecurelock / UI / auth process left", lock_procs())
t.ok("lock runner" in open(os.path.join(W, "daemon.log")).read(), "daemon logged the Unlock")
fake.emit("Unlock")
time.sleep(0.5)
t.ok(not status().get("locked") and status().get("running"), "Unlock while not locked: nothing happens")
fake.emit("Lock")
t.ok(wait(locked, 15), "Lock again after the Unlock")
fake.emit("Lock")
time.sleep(0.5)
def runners():
    out = []
    for p in os.listdir("/proc"):
        try:
            if p.isdigit() and b"--run-locker" in open("/proc/%s/cmdline" % p, "rb").read() and \
                    ("W=" + W).encode() in open("/proc/%s/environ" % p, "rb").read():
                out.append(p)
        except OSError:
            pass
    return out


pids = runners()
t.eq(len(pids), 1, "a second Lock while locked starts no second locker")
t.ok(unlock(), "password unlocks the daemon's lock")
t.ok(status().get("last_unlock"), "--status has the last unlock time")
t.eq(status().get("last_unlock_by"), "password", "--status: last_unlock_by = password")

r = run("--lock")
t.eq(r.returncode, 0, "--lock with the daemon: exit 0")
t.ok(wait(locked, 15), "--lock locks (through the daemon)")
t.ok(unlock(), "and unlocks with the password")

run("--set", "idle_minutes=3")
t0 = time.monotonic()
t.ok(wait(locked, 15), "idle lock after 3 'minutes' (seconds in test mode)")
t.ok(time.monotonic() - t0 >= 2.0, "idle lock not too early (%.1f s)" % (time.monotonic() - t0))
run("--set", "idle_minutes=0")
t.ok(unlock(), "unlock after the idle lock")
time.sleep(5)
t.ok(not status().get("locked"), "idle_minutes=0: no idle lock")

# --set / --get round trip, exit codes
t.eq(run("--set", "background=slideshow").returncode, 0, "--set background=slideshow")
t.eq(json.loads(run("--get", "background").stdout), "slideshow", "--get background")
t.eq(run("--set", "background=nonsense").returncode, 1, "a bad value: exit 1")
t.eq(run("--set").returncode, 2, "--set without a value: exit 2")
t.eq(run("--nonsense").returncode, 2, "unknown option: exit 2")
run("--set", "background=blue")

# ------------------------------------------------------------ lock before sleep (audit H-01)
def _readlink(p):
    try:
        return os.readlink(p)
    except OSError:
        return None


def pipe_ends(fd):
    """How many fds of THIS process point at the pipe of fd (1 = only the stand-in's own end)."""
    ino = os.readlink("/proc/self/fd/%d" % fd)
    return sum(1 for f in os.listdir("/proc/self/fd") if _readlink("/proc/self/fd/" + f) == ino)


held = wait(lambda: fake.held(), 5)
t.ok(held and len(held) == 1 and held[0]["who"] == "nfua-lockscreen",
     "daemon holds logind's delay inhibitor for sleep", [(e["what"], e["who"], e["mode"]) for e in fake.inhibits])
t.ok(held and pipe_ends(held[0]["fd"]) == 1, "stand-in: only the daemon holds the inhibitor's end")
t.ok(not locker.is_up(L.holder("-locker")), "not locked before the sleep")
first = held[0] if held else {}
t0 = fake.sleep(True)
t.ok(wait(lambda: first.get("released"), 6), "PrepareForSleep(true): the delay inhibitor is released")
t.ok(first.get("up_at_release") is True, "the lock was up BEFORE the inhibitor closed (xsecurelock holds the screen)")
took = (first.get("released") or t0 + 99) - t0
t.ok(took <= SLEEP_WAIT + 0.6, "released within the bounded wait (%.2f s)" % took)
t.ok(wait(locked, 10), "the PC is locked while it sleeps")
fake.sleep(False)
again = wait(lambda: fake.held(), 5)
t.ok(again and again[0] is not first, "PrepareForSleep(false): the inhibitor is taken again for the next sleep")
t.ok(locked(), "still locked after waking: the password is needed")
t.ok(unlock(), "the password unlocks after waking")
t.ok("a sleep waits at most %.1f s" % SLEEP_WAIT in open(os.path.join(W, "daemon.log")).read(),
     "the bounded wait comes from logind's InhibitDelayMaxUSec (3 s here -> %.1f s)" % SLEEP_WAIT)


def daemon_log():
    return open(os.path.join(W, "daemon.log")).read()


# Polish 6 A: the sleep waits until the lock screen's PICTURE listens, not only until xsecurelock
# grabbed (a key on waking otherwise starts auth_nfua before the thawed picture listens -> the plain
# prompt). A slow picture (1.2 s before it even starts) shows the difference.
with open(os.path.join(W, "ui-delay"), "w") as f:
    f.write("1.2")
cur = wait(lambda: fake.held(), 5)
cur = cur[0] if cur else {}
t0 = fake.sleep(True)
t.ok(wait(lambda: cur.get("released"), 6), "slow lock-screen picture: the inhibitor is released")
took = (cur.get("released") or t0 + 99) - t0
t.ok(cur.get("up_at_release") is True and cur.get("ui_at_release") is True,
     "  ... only once the lock AND its picture (socket listening) are up (%.2f s)" % took,
     {k: cur.get(k) for k in ("up_at_release", "grabbed_at_release", "ui_at_release")})
t.ok(1.2 <= took <= SLEEP_WAIT + 0.6, "  ... still within the bounded wait (%.2f s)" % took)
os.unlink(os.path.join(W, "ui-delay"))
fake.sleep(False)
wait(lambda: fake.held(), 5)
t.ok(unlock(), "unlock")

# the picture never comes in time: the sleep goes on at the deadline anyway, but only with the lock up
with open(os.path.join(W, "ui-delay"), "w") as f:
    f.write("30")
cur = fake.held()[0] if fake.held() else {}
t0 = fake.sleep(True)
t.ok(wait(lambda: cur.get("released"), 6), "picture stuck: the inhibitor is still released")
took = (cur.get("released") or t0 + 99) - t0
t.ok(SLEEP_WAIT - 0.3 <= took <= SLEEP_WAIT + 0.8 and cur.get("up_at_release") is True and
     cur.get("grabbed_at_release") is True,
     "  ... at the deadline (%.2f s), locked (grabs held)" % took)
os.unlink(os.path.join(W, "ui-delay"))
fake.sleep(False)
wait(lambda: fake.held(), 5)
x = locker.read_state().get("xsecurelock_pid")
if x:                                            # test cleanup: the runner relocks with the real picture
    os.kill(x, signal.SIGTERM)
t.ok(wait(lambda: ui_listening(), 10) and unlock(), "unlock")

# Polish 6 B: verify the lock really took. A stand-in xsecurelock that runs its "locked" command
# but grabs nothing must not count as locked: the sleep is held to the deadline and reported loudly;
# on waking the ineffective xsecurelock is ended and the runner locks for real.
open(os.path.join(W, "fake-xsl"), "w").close()
cur = fake.held()[0] if fake.held() else {}
t0 = fake.sleep(True)
t.ok(wait(lambda: cur.get("released"), 6), "marker without grabs: the inhibitor is released")
took = (cur.get("released") or t0 + 99) - t0
t.ok(cur.get("up_at_release") is True and cur.get("grabbed_at_release") is False and took >= SLEEP_WAIT - 0.3,
     "  ... not as 'locked': the marker alone does not count, held to the deadline (%.2f s)" % took)
t.ok("NOT LOCKED before sleep" in daemon_log() and "not up" in (status().get("last_error") or ""),
     "  ... and said loudly (daemon log, --status last_error)", status().get("last_error"))
os.unlink(os.path.join(W, "fake-xsl"))
fake.sleep(False)
t.ok(wait(lambda: "holds no grab; ended" in daemon_log(), 5), "after waking the ineffective xsecurelock is ended")
t.ok(wait(lambda: locked() and grabs_held(), 15), "  ... and the runner locks for real (grabs held)")
wait(lambda: fake.held(), 5)
t.ok(unlock(), "unlock")

# Polish 6 B: a shell flyout holds the keyboard + pointer grab (override-redirect popup).
FLYOUT = r"""
import ctypes, sys, threading, time
coop = sys.argv[1] == "coop"
x = ctypes.cdll.LoadLibrary("libX11.so.6")
x.XInitThreads()
x.XOpenDisplay.restype = ctypes.c_void_p; x.XOpenDisplay.argtypes = [ctypes.c_char_p]
x.XDefaultRootWindow.restype = ctypes.c_ulong; x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
class SWA(ctypes.Structure):
    _fields_ = [("bp", ctypes.c_ulong), ("bg", ctypes.c_ulong), ("bdp", ctypes.c_ulong), ("bd", ctypes.c_ulong),
                ("bitg", ctypes.c_int), ("wing", ctypes.c_int), ("bs", ctypes.c_int), ("bpl", ctypes.c_ulong),
                ("bpx", ctypes.c_ulong), ("su", ctypes.c_int), ("em", ctypes.c_long), ("dnp", ctypes.c_long),
                ("override_redirect", ctypes.c_int), ("cm", ctypes.c_ulong), ("cur", ctypes.c_ulong)]
x.XCreateWindow.restype = ctypes.c_ulong
x.XCreateWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint,
                            ctypes.c_uint, ctypes.c_int, ctypes.c_uint, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(SWA)]
for n in ("XMapRaised", "XUnmapWindow"):
    getattr(x, n).argtypes = [ctypes.c_void_p, ctypes.c_ulong]
x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
x.XUngrabKeyboard.argtypes = x.XUngrabPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
x.XGrabKeyboard.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
x.XGrabPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_uint, ctypes.c_int, ctypes.c_int,
                           ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
d = x.XOpenDisplay(None); root = x.XDefaultRootWindow(d)
a = SWA(); a.override_redirect = 1; a.bg = 0xff0000
w = x.XCreateWindow(d, root, 100, 100, 400, 300, 0, 0, 1, None, (1 << 9) | (1 << 1), ctypes.byref(a))
x.XMapRaised(d, w); x.XSync(d, 0); time.sleep(0.3)
print(x.XGrabKeyboard(d, w, 0, 1, 1, 0), x.XGrabPointer(d, w, 0, 0, 1, 1, 0, 0, 0), flush=True)
if coop:   # what the taskbar does on logind's Session.Lock: close the flyout, drop the grabs
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    loop = GLib.MainLoop()
    def on_lock(*_):
        x.XUngrabKeyboard(d, 0); x.XUngrabPointer(d, 0); x.XUnmapWindow(d, w); x.XSync(d, 0)
        print("dismissed on Session.Lock", flush=True)
        loop.quit()
    bus.signal_subscribe("org.freedesktop.login1", "org.freedesktop.login1.Session", "Lock", None, None, 0, on_lock)
    GLib.timeout_add_seconds(40, loop.quit)
    loop.run()
    time.sleep(1)
else:
    time.sleep(40)
"""


def flyout(mode):
    p = subprocess.Popen([sys.executable, "-c", FLYOUT, mode], stdout=subprocess.PIPE, text=True)
    return p, p.stdout.readline().strip()


# a flyout that closes on logind's Session.Lock: `nfua-lockscreen --lock` (xflock4 / LockCommand, no
# logind Lock of its own) must announce Session.Lock before it grabs, else it cannot lock for 10 s
fly, grabbed = flyout("coop")
t.eq(grabbed, "0 0", "stand-in flyout holds the keyboard and pointer grabs")
n0 = len(fake.lock_calls)
t0 = time.monotonic()
run("--lock")
t.ok(wait(locked, 8), "--lock with a flyout open: the lock comes up (%.1f s)" % (time.monotonic() - t0))
t.ok(len(fake.lock_calls) > n0 and fake.lock_calls[n0] - t0 < 3,
     "  ... the runner asked logind for Session.Lock first (the signal the shell's flyouts close on)",
     fake.lock_calls[n0:])
try:
    fly_out = fly.communicate(timeout=10)[0] or ""
except subprocess.TimeoutExpired:
    fly.kill()
    fly_out = fly.communicate()[0] or ""
t.ok("dismissed on Session.Lock" in fly_out, "  ... and the flyout closed on it")
t.eq(len(runners()), 1, "  ... one runner (the echoed Lock started no second one)")
t.ok(unlock(), "unlock")

# a flyout that does NOT close (a program that ignores Session.Lock and PrepareForSleep): before a
# sleep the runner uses xsecurelock's forced grab (unmaps the grabbing window) so the PC still
# sleeps locked
fly, grabbed = flyout("deaf")
t.eq(grabbed, "0 0", "stand-in flyout (ignores every signal) holds the keyboard and pointer grabs")
cur = fake.held()[0] if fake.held() else {}
t0 = fake.sleep(True)
t.ok(wait(lambda: cur.get("released"), 6), "deaf flyout: the inhibitor is released")
took = (cur.get("released") or t0 + 99) - t0
t.ok(cur.get("up_at_release") is True and cur.get("grabbed_at_release") is True,
     "  ... with the lock up before it closed (forced grab, %.2f s)" % took,
     {k: cur.get(k) for k in ("up_at_release", "grabbed_at_release", "ui_at_release")})
fake.sleep(False)
wait(lambda: fake.held(), 5)
t.ok(locked(), "  ... still locked after waking")
t.ok(unlock(), "unlock")
fly.kill()
fly.wait()

# the lock cannot come up at all (a full-screen game holds a ROOT grab, which nothing can break): the
# sleep waits at most the bounded time, loudly; the runner does NOT give up after 10 s (the old
# runner did, so the PC stayed unlocked after waking): it locks as soon as the grab ends
GRABBER = """
import ctypes, time
x = ctypes.cdll.LoadLibrary("libX11.so.6"); x.XOpenDisplay.restype = ctypes.c_void_p
x.XOpenDisplay.argtypes = [ctypes.c_char_p]; x.XDefaultRootWindow.restype = ctypes.c_ulong
x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
x.XGrabKeyboard.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
d = x.XOpenDisplay(None); r = x.XGrabKeyboard(d, x.XDefaultRootWindow(d), 0, 1, 1, 0)
x.XFlush.argtypes = [ctypes.c_void_p]; x.XFlush(d); print(r, flush=True); time.sleep(40)
"""
holder = subprocess.Popen([sys.executable, "-c", GRABBER], stdout=subprocess.PIPE, text=True)
t.eq(holder.stdout.readline().strip(), "0", "stand-in game holds the keyboard grab (root window)")
cur = fake.held()[0] if fake.held() else {}
t0 = fake.sleep(True)
t.ok(wait(lambda: cur.get("released"), 6), "lock cannot come up: the inhibitor is still released")
took = (cur.get("released") or t0 + 99) - t0
t.ok(SLEEP_WAIT - 0.3 <= took <= SLEEP_WAIT + 0.8 and cur.get("up_at_release") is False,
     "  ... after the bounded wait (%.2f s)" % took)
t.ok("not up" in (status().get("last_error") or "") and "NOT LOCKED before sleep" in daemon_log(),
     "  ... said loudly: --status last_error, daemon log", status().get("last_error"))
fake.sleep(False)
wait(lambda: t0 + 13 < time.monotonic(), 15)  # the grab outlasts the old runner's 10 s give-up
t.ok(not locked() and len(runners()) == 1, "13 s later, grab still held: not locked, the runner still tries")
holder.kill()
holder.wait()
t.ok(wait(locked, 8), "the grab ends: the lock comes up at once (must-lock mode never gave up)")
t.ok(wait(lambda: fake.held(), 5), "the inhibitor is taken again")
t.ok(unlock(), "unlock")
t.ok(not os.path.exists(locker.until_locked_flag()), "the must-lock flag is gone once the runner ended")

# already locked when the sleep comes: released at once, no second locker
run("--lock")
wait(lambda: locker.is_up(L.holder("-locker")), 10)
cur = fake.held()[0] if fake.held() else {}
t0 = fake.sleep(True)
t.ok(wait(lambda: cur.get("released"), 3) and cur["released"] - t0 < 1.0,
     "already locked: the inhibitor is released at once")
t.eq(len(runners()), 1, "already locked: no second locker")
fake.sleep(False)
wait(lambda: fake.held(), 5)
t.ok(unlock(), "unlock")

# Power Options' "Require a password on wakeup" off: no lock, the sleep goes on at once
PCFG = S.power_config_path()
assert os.path.realpath(PCFG).startswith(os.path.realpath(os.environ["HOME"]) + "/"), PCFG
os.makedirs(os.path.dirname(PCFG), exist_ok=True)
with open(PCFG, "w") as f:
    json.dump({"wakeup_password": False}, f)
t.eq(status().get("lock_before_sleep"), False, "--status: lock_before_sleep follows Power Options (off)")
cur = fake.held()[0] if fake.held() else {}
t0 = fake.sleep(True)
t.ok(wait(lambda: cur.get("released"), 3) and cur["released"] - t0 < 1.0,
     "wakeup_password off: the inhibitor is released at once")
time.sleep(2)
t.ok(not runners() and not status().get("locked"), "wakeup_password off: no lock before sleep")
fake.sleep(False)
t.ok(wait(lambda: fake.held(), 5), "wakeup_password off: the inhibitor is taken again (a change applies at the next sleep)")
for bad in ("{broken", json.dumps({"wakeup_password": "maybe"})):
    with open(PCFG, "w") as f:
        f.write(bad)
    t.eq(status().get("lock_before_sleep"), True, "a broken Power Options file / value counts as on (fail closed): %s" % bad)
os.unlink(PCFG)
t.eq(status().get("lock_before_sleep"), True, "no Power Options file: on (default)")

d.send_signal(signal.SIGTERM)
t.ok(d.wait(5) is not None, "daemon ends on SIGTERM")

# ------------------------------------------------------------ installer
BIN = os.path.join(W, "ssbin")
os.makedirs(BIN, exist_ok=True)
os.makedirs(os.path.join(BIN, "real"), exist_ok=True)
import shutil  # noqa: E402
os.symlink(os.path.realpath(sys.executable), os.path.join(BIN, "real", "xfce4-screensaver"))   # comm = xfce4-screensav
with open(os.path.join(BIN, "xfce4-screensaver"), "w") as f:
    f.write("#!/bin/sh\necho $$ > %s/ss.pid\nexec %s/real/xfce4-screensaver -c 'import time; time.sleep(600)'\n" % (W, BIN))
with open(os.path.join(BIN, "xfce4-screensaver-command"), "w") as f:
    f.write("#!/bin/sh\n[ \"$1\" = --exit ] && kill $(cat %s/ss.pid)\n" % W)
for n in ("xfce4-screensaver", "xfce4-screensaver-command"):
    os.chmod(os.path.join(BIN, n), 0o755)
ienv = dict(os.environ, PATH=BIN + ":" + os.environ["PATH"],
            NFUA_LOCKSCREEN_LOGIND_BUS=os.environ["DBUS_SESSION_BUS_ADDRESS"])
ienv.pop("NFUA_LOCKSCREEN_NO_LOGIND")
UNITS_LOG = os.path.join(W, "unit-calls.jsonl")      # library test mode: unit calls recorded, programs started detached
ienv["NFUA_COMMON_RESTART_TEST"] = UNITS_LOG


def unit_calls():
    out = []
    try:
        for line in open(UNITS_LOG):
            out.append(json.loads(line))
    except (OSError, ValueError):
        pass
    return out


def stopped_after_start(unit="nfua-lockscreen"):
    """The recorded calls after the last start of UNIT that stop it (each one = the new daemon killed)."""
    calls = unit_calls()
    starts = [i for i, c in enumerate(calls) if c.get("op") == "start" and c.get("real_unit") == unit]
    if not starts:
        return ["no start of %s recorded" % unit]
    return [c for c in calls[starts[-1] + 1:] if c.get("op") == "stop" and c.get("real_unit") == unit]


ss = subprocess.Popen([os.path.join(BIN, "xfce4-screensaver")], env=ienv)
# the stand-in's comm is the script name: "xfce4-screensav" after the kernel's 15-character cut
INST = [sys.executable, os.path.join(ROOT, "install.py")]
HOME = os.environ["HOME"]
auto_ss = os.path.join(HOME, ".config/autostart/xfce4-screensaver.desktop")
NEW_BIN, OLD_BIN = os.path.join(HOME, ".local/bin/nfua-lockscreen"), os.path.join(HOME, ".local/bin", OLDN)
NEW_AUTO = os.path.join(HOME, ".config/autostart/nfua-lockscreen.desktop")
OLD_AUTO = os.path.join(HOME, ".config/autostart/%s.desktop" % OLDN)
OLD_CFG, OLD_STATE = os.path.join(HOME, ".config", OLDN), os.path.join(HOME, ".local/state", OLDN)
before_files = {p: os.path.lexists(p) for p in (auto_ss, NEW_BIN, OLD_BIN, NEW_AUTO, OLD_AUTO)}
xq0 = subprocess.run(["xfconf-query", "-c", "xfce4-session", "-p", "/general/LockCommand"], capture_output=True, text=True)
# The live state before this version: the install record, settings and state under the OLD folder names
# (the new folders do not exist yet: the ones the daemon test above made go first, sandbox only)
import shutil as _sh  # noqa: E402
REAL_HOME = __import__("pwd").getpwuid(os.getuid()).pw_dir
for d in (os.path.realpath(S.config_dir()), os.path.realpath(S.state_dir())):
    assert HOME != REAL_HOME and d.startswith(os.path.realpath(HOME) + "/") and "/nfua/lockscreen" in d, d
    _sh.rmtree(d)
from nfua_common import installer as _inst  # noqa: E402
_old = _inst.Installer(OLDN, quiet=True, state_file=os.path.join(OLD_CFG, "install-state.json"))
_old.link(NEW_BIN, CMD)
_old.link(OLD_BIN, NEW_BIN)                    # the old command: a link to the new one (2a)
_old.autostart(OLDN, Name="Lock screen", Exec="%s --daemon" % OLD_BIN, Comment="old")
_old.finish()
with open(os.path.join(OLD_CFG, "config.json"), "w") as f:
    json.dump({"clock_24h": False}, f)
os.makedirs(OLD_STATE, exist_ok=True)
with open(os.path.join(OLD_STATE, "state.json"), "w") as f:
    json.dump({"last_lock": "2026-11-01 08:00:00", "last_unlock_by": "password"}, f)
# an older daemon: holds only the OLD lock name, runs in the unit nfua-lockscreen (as live on 2026-11-20)
from nfua_common import instance as _instance  # noqa: E402
LIBDIR = os.path.dirname(os.path.dirname(_inst.__file__))
subprocess.run([sys.executable, "-c", "import sys; sys.path[:0] = [sys.argv[1]]; from nfua_common import restart; "
                "print(restart.start_unit([sys.executable, '-c', 'import sys, time; sys.path[:0] = [sys.argv[1]]; "
                "from nfua_common import instance; fd = instance.lock(sys.argv[2], wait=0); "
                "time.sleep(600 if fd is not None else 0)', sys.argv[1], sys.argv[2]], 'nfua-lockscreen'))",
                LIBDIR, OLDN], env=ienv, timeout=30)
old_pid = wait(lambda: _instance.lock_pid(OLDN), 6)
t.ok(old_pid, "an older daemon (old lock name) runs in the unit nfua-lockscreen before the switch", unit_calls()[-1:])
t.ok(L.holder() == old_pid, "the new code sees the older daemon as the running one")
r = subprocess.run([sys.executable, CMD, "--daemon"], env=ienv, capture_output=True, text=True, timeout=20)
t.ok(r.returncode == 1 and "already runs" in r.stderr, "no second daemon beside the older one", r.stderr[-200:])

r = subprocess.run(INST, env=ienv, capture_output=True, text=True, timeout=60)
t.ok(r.returncode == 1 and "trial first" in r.stdout, "switch refused before a trial", r.stdout[-200:])


def trial_and_unlock(env):
    p = subprocess.Popen(INST + ["--trial"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    ok = wait(locked, 20)
    if ok:
        unlock()
    out = p.communicate(timeout=30)[0]
    return ok, p.returncode, out


ok, rc, out = trial_and_unlock(ienv)
t.ok(ok and rc == 0 and "trial passed" in out, "--trial: locks, the password unlocks, trial passed", out[-300:])

r = subprocess.run(INST, env=ienv, capture_output=True, text=True, timeout=60)
t.eq(r.returncode, 0, "switch: exit 0", )
t.ok("Hidden=true" in open(auto_ss).read(), "xfce4-screensaver autostart hidden")
t.ok(os.path.realpath(NEW_BIN) == os.path.realpath(CMD), "launcher linked: nfua-lockscreen")
t.ok(not os.path.lexists(OLD_BIN), "old command link removed (no caller left)")
t.ok(os.path.isfile(S.install_state_file()) and json.load(open(S.install_state_file())).get("installed"),
     "install record now in ~/.config/nfua/lockscreen")
t.ok(os.path.isfile(os.path.join(S.config_dir(), ".migrated-from")) and os.path.isdir(OLD_CFG),
     "settings copied once from the old folder (the old folder stays)")
t.eq(run("--get", "clock_24h").stdout.strip(), "false", "the old settings are in force after the copy")
t.ok(os.path.isfile(os.path.join(S.state_dir(), ".migrated-from")) and os.path.isdir(OLD_STATE),
     "state copied once from the old folder")
t.ok(not os.path.lexists(OLD_AUTO), "old autostart file removed")
auto = open(NEW_AUTO).read() if os.path.exists(NEW_AUTO) else ""
t.ok("Name=Lock screen (Win+L)" in auto and "nfua-lockscreen --daemon" in auto, "new autostart: name + command", auto)
xq = subprocess.run(["xfconf-query", "-c", "xfce4-session", "-p", "/general/LockCommand"], capture_output=True, text=True)
t.ok("nfua-lockscreen --lock" in xq.stdout, "LockCommand set", xq.stdout)
t.ok(wait(lambda: not os.path.exists("/proc/%d" % old_pid) or
          open("/proc/%d/stat" % old_pid).read().split()[2] == "Z", 6), "the old daemon was ended by the switch")
t.eq(stopped_after_start(), [], "switch: nothing stops the unit nfua-lockscreen after its new start")
t.ok("daemon runs (pid" in r.stdout, "switch: install.py checked that the daemon answers", r.stdout[-300:])
t.ok(ss.wait(5) is not None, "the running xfce4-screensaver stopped through its own --exit")
t.ok(wait(lambda: status().get("running"), 8), "daemon started by the switch")
t.ok(status().get("installed"), "--status says installed")
time.sleep(2)
newpid = L.holder()
t.ok(newpid and newpid != old_pid and open("/proc/%d/comm" % newpid).read().strip() == "nfua-lockscreen",
     "new daemon runs as nfua-lockscreen", newpid)
t.eq(_instance.lock_pid(OLDN), None, "H-29: the new daemon holds no lock under the old name")
t.ok(not os.path.lexists(_instance.lock_path(OLDN)),
     "H-29: the old lock file the older daemon left is removed at the new start (none is created)",
     _instance.lock_path(OLDN))
# xflock4's path: LockCommand
lc = xq.stdout.strip()
subprocess.Popen(lc.split(), env=ienv)
t.ok(wait(locked, 15), "LockCommand (xflock4 / Ctrl+Alt+L) locks")
t.ok(_instance.lock_pid(OLDN + "-locker") is None and not os.path.lexists(_instance.lock_path(OLDN + "-locker"))
     and not os.path.lexists(_instance.lock_path(OLDN)),
     "H-29: while locked no runtime lock file of the old name exists (runner and daemon)")
t.ok(unlock(), "and unlocks")

# install.py again while its own daemon runs in the unit nfua-lockscreen (the coordinator's re-run)
r = subprocess.run(INST, env=ienv, capture_output=True, text=True, timeout=60)
t.ok(r.returncode == 0 and "daemon runs (pid" in r.stdout, "second switch: exit 0, daemon answers", r.stdout[-300:])
t.eq(stopped_after_start(), [], "second switch: nothing stops the new unit after its start")
time.sleep(2)
p2 = L.holder()
t.ok(p2 and p2 != newpid, "second switch: a new daemon took over and stays up", (newpid, p2))

r = subprocess.run(INST + ["--undo"], env=ienv, capture_output=True, text=True, timeout=60)
t.eq(r.returncode, 0, "--undo: exit 0")
after = {p: os.path.lexists(p) for p in before_files}
t.eq(after, before_files, "--undo: every file back as before")
xq = subprocess.run(["xfconf-query", "-c", "xfce4-session", "-p", "/general/LockCommand"], capture_output=True, text=True)
t.eq((xq.returncode, xq.stdout), (xq0.returncode, xq0.stdout), "--undo: LockCommand as before")
t.ok(wait(lambda: os.path.exists(os.path.join(W, "ss.pid")) and
          os.path.exists("/proc/" + open(os.path.join(W, "ss.pid")).read().strip()), 5),
     "--undo: xfce4-screensaver started again")
t.ok(wait(lambda: not status().get("running"), 6), "--undo: daemon stopped")

# --kill-lock recovery path (as from a text console)
p = subprocess.Popen([sys.executable, CMD, "--run-locker"], env=ienv)
wait(locked, 15)
r = subprocess.run(INST + ["--undo", "--kill-lock"], env=ienv, capture_output=True, text=True, timeout=60)
t.ok(p.wait(5) is not None and not status().get("locked"), "--undo --kill-lock ends a stuck lock (recovery)")
try:
    os.kill(int(open(os.path.join(W, "ss.pid")).read()), signal.SIGTERM)
except (OSError, ValueError):
    pass
fake.loop.quit()
sys.exit(t.finish())
