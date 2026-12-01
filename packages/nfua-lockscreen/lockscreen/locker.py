"""The lock runner: starts xsecurelock with a clean environment and keeps the PC locked.

- xsecurelock (proven) holds the grabs and decides; it exits 0 only after our auth module
  exited 0, which happens only when authproto_pam (PAM) said yes.
- Exit 0 = unlocked: done.
- Any other end AFTER the lock was up (a crash, a signal) = lock again at once.
- logind's Unlock for our own session (lightdm sends it after you signed in at the login
  screen and it returned to this session): the daemon sends SIGUSR2 to the runner, which ends
  xsecurelock and stops, as after a good password. See docs/DESIGN.md 2.5.
- Could not lock at all (another program holds a grab: a game, an open menu): try again every
  0.5 s for 10 s, then give up with an error in the state file and a notification.
- Before the first attempt (and again at most every 2 s while xsecurelock cannot grab) the runner
  asks logind to send Session.Lock for its own session (what `loginctl lock-session` does): shell
  programs close their flyouts / dialogs and drop their grabs on that signal (and on
  PrepareForSleep(true)). See the README, "Signals for other programs".
- Must-lock mode (a lock for a sleep or idle, or a sleep happened while this runner tried): never
  give up. It retries with backoff (0.25 s up to 2 s) until locked, and its first attempts after
  each wake-up (at most 2) escalate xsecurelock's own last resort: XSECURELOCK_FORCE_GRAB=1 on
  attempt 1 (unmaps the window holding the grab) and XSECURELOCK_FORCE_GRAB=2 on retry (attempt 2+).
  A grab on the root window cannot be broken that way; then it waits until that grab ends.
"""
import json
import os
import signal
import subprocess
import sys
import time

import lockscreen as L
from lockscreen import settings as S

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
AUTH = os.path.join(ROOT, "auth", "auth_nfua")
SAVER = os.path.join(ROOT, "ui", "saver_nfua")
XSECURELOCK = "/usr/bin/xsecurelock"
HELPERS = "/usr/libexec/xsecurelock"
PAM_SERVICE_LOCAL = "xfce4-screensaver"      # a checkout (this PC): the PAM file from before the switch
PAM_SERVICE_PACKAGED = "nfua-lockscreen"     # the package's own /etc/pam.d/nfua-lockscreen
PAM_DIR = "/etc/pam.d"
INSTALLED_ROOT = "/usr/lib/nfua/"            # where the package puts the code (read-only for users)


def packaged(root=None):
    """True for the package's copy under /usr/lib/nfua: the auth module was built when the package
    was made (never rebuilt here: the folder is read-only and has no build script or C source),
    and the PAM service is the package's own file."""
    return (os.path.normpath(root or ROOT) + "/").startswith(INSTALLED_ROOT)


def pam_service(root=None, pam_dir=PAM_DIR):
    """The PAM service xsecurelock's authproto_pam runs: the package's own service when this is the
    packaged copy and its file is there, else xfce4-screensaver's (unchanged on a checkout)."""
    if packaged(root) and os.path.exists(os.path.join(pam_dir, PAM_SERVICE_PACKAGED)):
        return PAM_SERVICE_PACKAGED
    return PAM_SERVICE_LOCAL


PAM_SERVICE = pam_service()
UI_GRACE_MS = 10000                 # auth_nfua waits this long for a UI that is still starting
ANNOUNCE_EVERY = 2.0                # Session.Lock again at most this often while it cannot grab
FORCE_TRIES = 2                     # forced-grab attempts per waking period (must-lock: 1="1", 2+="2")
SESSION_PREFIX = "/org/freedesktop/login1/session/"
# removed from every environment we pass on (so nothing outside can set xsecurelock's hooks,
# its debug switches, our own socket path or a preloaded library)
SCRUB_PREFIXES = ("XSECURELOCK_", "NFUA_LOCK_", "LD_", "PAM_WRAPPER")
TEST_KEEP = ("LD_PRELOAD", "PAM_WRAPPER", "PAM_WRAPPER_SERVICE_DIR", "PAM_WRAPPER_DEBUGLEVEL")


def state_path():
    return os.path.join(S.state_dir(), "state.json")


def read_state():
    try:
        with open(state_path()) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


_state_warned = False


def _warn_state(msg):
    global _state_warned
    if not _state_warned:
        _state_warned = True
        print("nfua-lockscreen: warning: %s" % msg, file=sys.stderr, flush=True)


def write_state(**changes):
    """Best-effort state persistence: never raise OSError (full disk or read-only state dir)
    so locking and sleep-missed notifications are never blocked."""
    tmp = None
    try:
        path = state_path()
        d = read_state()
        d.update(changes)
        tmp = "%s.tmp.%d" % (path, os.getpid())
        with open(tmp, "w") as f:
            json.dump(d, f, indent=1)
        os.replace(tmp, path)
        return True
    except OSError as e:
        _warn_state("cannot write state.json (%s)" % e)
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        return False


def was_locked_path(create=False):
    if create:
        return os.path.join(S.state_dir(), "was-locked")
    S.migrate(("state",))
    from nfua_common import paths
    return os.path.join(paths.state_dir(S.FILES, create=False), "was-locked")


def mark_was_locked():
    """Atomically write a persistent marker before a lock-screen power action so autologin boot
    re-locks immediately; cleared only after a password unlock."""
    tmp = None
    try:
        p = was_locked_path(create=True)
        d = os.path.dirname(p)
        tmp = "%s.tmp.%d" % (p, os.getpid())
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, (now_text() + "\n").encode("utf-8"))
            try:
                os.fsync(fd)
            except OSError:
                pass
        finally:
            os.close(fd)
        os.replace(tmp, p)
        tmp = None
        try:
            dfd = os.open(d, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        except OSError:
            pass
        return True
    except OSError as e:
        _warn_state("cannot write was-locked marker (%s)" % e)
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        return False


def has_was_locked():
    try:
        return os.path.exists(was_locked_path(create=False))
    except OSError:
        return False


def clear_was_locked():
    try:
        os.unlink(was_locked_path(create=False))
        return True
    except FileNotFoundError:
        return True
    except OSError as e:
        _warn_state("cannot clear was-locked marker (%s)" % e)
        return False


def now_text():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def lock_env(base=None, test=False):
    """The environment for xsecurelock: the caller's, scrubbed, plus exactly our settings."""
    base = dict(os.environ if base is None else base)
    cfg = S.load()
    env = {k: v for k, v in base.items() if not k.startswith(SCRUB_PREFIXES)}
    if test:
        if base.get("DISPLAY", ":0").split(".")[0] in (":0", ""):
            raise SystemExit("nfua-lockscreen: test locks never run on the real screen")
        for k in TEST_KEEP:
            if k in base:
                env[k] = base[k]
        if base.get("NFUA_LOCK_TEST_ACTIVE_VT"):      # stand-in /sys/class/tty/tty0/active
            env["NFUA_LOCK_TEST_ACTIVE_VT"] = base["NFUA_LOCK_TEST_ACTIVE_VT"]
        if base.get("NFUA_LOCK_TEST_POWER_WAIT"):     # seconds until "still running" after an accepted power-off
            env["NFUA_LOCK_TEST_POWER_WAIT"] = base["NFUA_LOCK_TEST_POWER_WAIT"]
        if base.get("NFUA_LOCK_TEST_AUTHPROTO"):
            env["XSECURELOCK_AUTHPROTO"] = base["NFUA_LOCK_TEST_AUTHPROTO"]
    saver = base.get("NFUA_LOCK_TEST_SAVER") if test else None
    env.update({
        "XSECURELOCK_AUTH": AUTH,
        "XSECURELOCK_SAVER": saver or SAVER,
        "XSECURELOCK_PAM_SERVICE": PAM_SERVICE,
        "XSECURELOCK_DISCARD_FIRST_KEYPRESS": "0",     # the first letter goes into the box
        "XSECURELOCK_BLANK_TIMEOUT": "-1",             # the lock never blanks (that is the power settings' job)
        "XSECURELOCK_SAVER_STOP_ON_BLANK": "0",
        "XSECURELOCK_BURNIN_MITIGATION": "0",
        "XSECURELOCK_SHOW_HOSTNAME": "0",              # the stock fallback prompt's look
        "XSECURELOCK_PASSWORD_PROMPT": "asterisks",
        "XSECURELOCK_FONT": "%s:pixelsize=32" % ui_family(),     # the stock fallback prompt
        "NFUA_LOCK_UI_SOCK": S.ui_socket(base.get("DISPLAY")),
        "NFUA_LOCK_IDLE": str(cfg["signin_idle_seconds"]),
        "NFUA_LOCK_UI_GRACE": str(UI_GRACE_MS),
    })
    if test and base.get("NFUA_LOCK_TEST_UI_GRACE", "").isdigit():
        env["NFUA_LOCK_UI_GRACE"] = base["NFUA_LOCK_TEST_UI_GRACE"]
    return env


def ui_family():
    try:
        from nfua_common import fonts
        return fonts.family("ui") or "sans-serif"
    except Exception:  # noqa: BLE001  (never fail a lock over a font name)
        return "sans-serif"


def notify(text):
    try:
        subprocess.Popen(["notify-send", "-a", "Lock screen", "-i", "system-lock-screen", "Lock screen", text],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


def locked_hint(value):
    """Tell logind (best effort; the daemon's own session)."""
    if L.env("NO_LOGIND"):
        return
    sid = os.environ.get("XDG_SESSION_ID")
    if not sid:
        return
    obj = "/org/freedesktop/login1/session/" + "".join(
        c if c.isalnum() and c.isascii() and not (i == 0 and c.isdigit()) else "_%02x" % ord(c)
        for i, c in enumerate(sid))
    try:
        subprocess.run(["gdbus", "call", "--system", "--dest", "org.freedesktop.login1",
                        "--object-path", obj, "--method",
                        "org.freedesktop.login1.Session.SetLockedHint", "true" if value else "false"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2)
    except (OSError, subprocess.SubprocessError):
        pass


def session_object():
    """logind's object for our session: from the daemon (NFUA_LOCKSCREEN_SESSION_PATH), else from
    XDG_SESSION_ID, else logind's "auto" (the caller's session, or this user's display session)."""
    p = L.env("SESSION_PATH")
    if p and p.startswith(SESSION_PREFIX) and len(p) > len(SESSION_PREFIX):
        return p
    sid = os.environ.get("XDG_SESSION_ID")
    if sid:
        return SESSION_PREFIX + "".join(
            c if c.isalnum() and c.isascii() and not (i == 0 and c.isdigit()) else "_%02x" % ord(c)
            for i, c in enumerate(sid))
    return SESSION_PREFIX + "auto"


def announce_argv():
    """gdbus command for logind Session.Lock on our own session (= `loginctl lock-session`): logind
    then broadcasts the Session.Lock signal, on which shell programs drop their grabs. None when
    logind is off (tests without the stand-in)."""
    if L.env("NO_LOGIND"):
        return None
    addr = L.env("LOGIND_BUS")               # tests: the stand-in logind on the private bus
    bus = ["--address", addr] if addr else ["--system"]
    return ["gdbus", "call"] + bus + ["--dest", "org.freedesktop.login1", "--object-path", session_object(),
                                      "--method", "org.freedesktop.login1.Session.Lock"]


class Announcer:
    """Session.Lock, asynchronously (xsecurelock starts at once; its own grab retries give the
    other programs about a second) and at most every ANNOUNCE_EVERY s."""

    def __init__(self):
        self.procs, self.last = [], None

    def send(self):
        self.procs = [p for p in self.procs if p.poll() is None]
        now = time.monotonic()
        if self.last is not None and now - self.last < ANNOUNCE_EVERY:
            return False
        argv = announce_argv()
        if not argv:
            return False
        self.last = now
        try:
            self.procs.append(subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                               stderr=subprocess.DEVNULL))
        except OSError:
            return False
        return True

    def close(self):
        for p in self.procs:
            try:
                p.wait(1)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()


def until_locked_flag():
    return os.path.join(S.runtime_dir(), "until-locked")


def ask_until_locked():
    """The daemon, before a sleep (and after a sleep that came before the lock was up): the runner
    that runs now or starts next must not give up (must-lock mode)."""
    f = until_locked_flag()
    with open(f, "w") as fh:
        fh.write(now_text() + "\n")
    os.utime(f)


def must_lock(started_wall):
    """The flag counts for runners that started at most 5 s before it was written (a stale flag of
    an earlier sleep does not)."""
    try:
        return os.stat(until_locked_flag()).st_mtime >= started_wall - 5
    except OSError:
        return False


def sleep_offset():
    """Seconds the PC has slept since boot: CLOCK_BOOTTIME counts a suspend, CLOCK_MONOTONIC not."""
    return time.clock_gettime(time.CLOCK_BOOTTIME) - time.clock_gettime(time.CLOCK_MONOTONIC)


def check_core():
    """None when everything needed is there, else the reason."""
    if not os.access(XSECURELOCK, os.X_OK):
        return "xsecurelock is not installed (sudo apt install xsecurelock)"
    for h in ("authproto_pam", "auth_x11", "saver_multiplex"):
        if not os.access(os.path.join(HELPERS, h), os.X_OK):
            return "xsecurelock helper %s is missing" % h
    if not os.access(AUTH, os.X_OK):
        if packaged():
            return "auth module %s is missing (reinstall the nfua-lockscreen package)" % AUTH
        return "auth module not built (run %s/build.sh)" % ROOT
    return None


def auth_stale():
    """The built auth module is older than its source (an update brought a new auth_nfua.c: the
    build output is git-ignored, so a fast-forward alone leaves the old binary in place)."""
    try:
        return os.stat(AUTH + ".c").st_mtime > os.stat(AUTH).st_mtime
    except OSError:
        return False


def ensure_built():
    """Builds the auth module when it is missing (a fresh folder, the first lock after an update
    that renamed it) or older than its source, and gcc is there; never fails the caller (a failed
    rebuild keeps the old module: build.sh replaces it only after a good build). Returns check_core().
    The packaged copy is never rebuilt (its module was built with the package)."""
    why = check_core()
    if packaged():
        return why
    if ((why and "not built" in why) or (not why and auth_stale())) and os.access("/usr/bin/gcc", os.X_OK):
        try:
            subprocess.run([os.path.join(ROOT, "build.sh")], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=60, check=False)
        except (OSError, subprocess.SubprocessError):
            pass
        why = check_core()
    return why


UNLOCK_SIGNAL = signal.SIGUSR2      # daemon -> runner: logind said Unlock for this session


def marker(pid):
    """The file xsecurelock's "run when locked" command makes for the runner PID: it exists only
    while xsecurelock holds the grabs and covers the screen (the daemon's "the lock is up")."""
    return os.path.join(S.runtime_dir(), "locked-%d" % pid)


def is_up(pid):
    return bool(pid) and os.path.exists(marker(pid))


def run(test=False, max_wait=10.0, on_locked=None):
    """Lock until a successful sign-in (or logind Unlock). Returns 0 (unlocked) or 1 (could not lock;
    never in must-lock mode, which keeps trying)."""
    asked = {"unlock": False, "p": None}

    def on_unlock(signum, frame):
        asked["unlock"] = True
        p = asked["p"]
        if p is not None and p.poll() is None:
            try:
                p.terminate()
            except OSError:
                pass

    signal.signal(UNLOCK_SIGNAL, on_unlock)     # first thing: the default action would kill us

    def unlocked(by):
        write_state(locked=False, locking=False, last_unlock=now_text(), last_unlock_by=by,
                    xsecurelock_pid=None)
        if by == "password":
            clear_was_locked()
        locked_hint(False)
        return 0

    why = ensure_built()
    if why:
        write_state(last_error="%s %s" % (now_text(), why))
        notify("Couldn't lock the PC: " + why)
        return 1
    fds = L.take("-locker")                          # never two runners (old names asked, not taken)
    if fds is None:
        return 0                                    # a locker already holds the screen
    env = lock_env(test=test)
    xsl = (os.environ.get("NFUA_LOCK_TEST_XSECURELOCK") if test else None) or XSECURELOCK
    up_file = marker(os.getpid())
    start, start_wall = time.monotonic(), time.time()
    slept_at = sleep_offset()
    slept = False                                   # a sleep came while this runner tried
    quick_crashes = 0
    ever_locked = False
    fails = forced = 0
    told = False
    announcer = Announcer()
    write_state(locker_pid=os.getpid(), locking=True, core="xsecurelock")
    announcer.send()                                # shell programs drop their grabs (Session.Lock)
    try:
        while True:
            if asked["unlock"]:
                return unlocked("logind Unlock")
            try:
                os.unlink(up_file)
            except OSError:
                pass
            off = sleep_offset()
            if off - slept_at > 1.0:                # woke up since the last attempt
                slept_at, slept, forced = off, True, 0
            must = slept or must_lock(start_wall)
            force = must and not ever_locked and forced < FORCE_TRIES
            run_env = env
            if force:
                forced += 1
                run_env = dict(env, XSECURELOCK_FORCE_GRAB="1" if forced == 1 else "2")
            t0 = time.monotonic()
            p = subprocess.Popen([xsl, "--", "touch", up_file], env=run_env, stdin=subprocess.DEVNULL)
            asked["p"] = p
            if asked["unlock"]:                       # asked while it was starting
                p.terminate()
            write_state(xsecurelock_pid=p.pid)
            notified = False
            while p.poll() is None:
                if not notified and os.path.exists(up_file):
                    notified = True
                    if not ever_locked:
                        ever_locked = True
                        write_state(locked=True, last_lock=now_text())
                        if told:
                            write_state(last_error="%s locked after %.0f s of trying" %
                                        (now_text(), time.monotonic() - start))
                        locked_hint(True)
                        if on_locked:
                            on_locked()
                time.sleep(0.05)
            rc = p.returncode
            was_up = os.path.exists(up_file) or notified
            asked["p"] = None
            if rc == 0:
                return unlocked("password")
            if asked["unlock"]:
                return unlocked("logind Unlock")
            if was_up or ever_locked:
                # the lock was up and ended without a sign-in: lock again now
                quick_crashes = quick_crashes + 1 if time.monotonic() - t0 < 5 else 0
                write_state(last_error="%s xsecurelock ended (%s) while locked; locked again" % (now_text(), rc))
                time.sleep(min(2.0, 0.05 * (2 ** min(quick_crashes, 6))))
                continue
            fails += 1
            announcer.send()                          # again: a program may have grabbed since
            waited = time.monotonic() - start
            if must:
                if not told and waited >= max_wait:
                    told = True
                    msg = ("could not lock yet: another program holds the keyboard or mouse (rc %s); "
                           "still trying (lock before sleep)" % rc)
                    write_state(last_error="%s %s" % (now_text(), msg))
                    print("nfua-lockscreen: NOT LOCKED: " + msg, file=sys.stderr, flush=True)
                    notify("The PC is NOT locked yet: another program holds the keyboard or mouse. "
                           "It locks as soon as that ends.")
                time.sleep(min(2.0, 0.25 * 2 ** min(fails - 1, 3)))
                continue
            if waited < max_wait:
                time.sleep(0.5)
                continue
            write_state(locking=False, locked=False, xsecurelock_pid=None,
                        last_error="%s could not lock: another program holds the keyboard or mouse (rc %s)"
                        % (now_text(), rc))
            notify("Couldn't lock the PC: another program holds the keyboard or mouse.")
            return 1
    finally:
        signal.signal(UNLOCK_SIGNAL, signal.SIG_IGN)
        announcer.close()
        for f in (up_file,) + ((until_locked_flag(),) if must_lock(start_wall) else ()):
            try:
                os.unlink(f)
            except OSError:
                pass
        for fd in fds:
            os.close(fd)
