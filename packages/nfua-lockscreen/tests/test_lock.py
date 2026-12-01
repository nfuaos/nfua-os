#!/usr/bin/env python3
"""End to end on a private hidden screen: the REAL xsecurelock + saver_nfua + auth_nfua +
the REAL authproto_pam against a stand-in PAM service (pam_wrapper, test password only).
Run only inside nfua_hidden (tests/all.sh does). Keys and clicks are XTest events on the
hidden screen; nothing touches :0."""
import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, ROOT)
import lockscreen  # noqa: E402,F401  (first: finds the library)
from nfua_common.testing.check import Checks          # noqa: E402
from nfua_common.testing import keys, mouse, hidden  # noqa: E402
import pamstub                                         # noqa: E402

DISPLAY = os.environ.get("DISPLAY", "")
if DISPLAY.split(".")[0] in (":0", "") or not os.environ.get("W"):
    sys.exit("test_lock: only inside nfua_hidden")
W = os.environ["W"]
SHOTS = os.environ.get("SHOTS") or os.path.join(W, "shots")
os.makedirs(SHOTS, exist_ok=True)
ONLY = set(sys.argv[1:])
t = Checks("nfua-lockscreen lock")
PW = pamstub.TEST_PASSWORD
os.environ.update(pamstub.setup(os.path.join(W, "pam")))
os.environ["NFUA_LOCKSCREEN_NO_LOGIND"] = "1"
os.environ["NFUA_LOCKSCREEN_CANSUSPEND"] = "no"
BIN = os.path.join(W, "lockbin")                 # stand-in dm-tool (switch user)
os.makedirs(BIN, exist_ok=True)
with open(os.path.join(BIN, "dm-tool"), "w") as f:
    # records the call; "switches" the VT only while W/dm-switch-works exists (lightdm OK)
    f.write("#!/bin/sh\necho \"dm-tool $*\" >> {w}/dm-calls\n"
            "[ -e {w}/dm-switch-works ] && echo tty8 > {w}/active-vt\nexit 0\n".format(w=W))
os.chmod(os.path.join(BIN, "dm-tool"), 0o755)
os.environ["PATH"] = BIN + ":" + os.environ["PATH"]
from lockscreen import settings as S, locker  # noqa: E402

UI_STATE = os.path.join(S.runtime_dir(), "ui-state.json")
keys.target(0)
keys.layouts("us,ua")


def ui():
    try:
        with open(UI_STATE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def state():
    return locker.read_state()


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


def children(pid):
    out = []
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                st = open("/proc/%s/stat" % d).read()
                ppid = int(st.rsplit(")", 1)[1].split()[1])
            except (OSError, ValueError, IndexError):
                continue
            if ppid == pid:
                out.append(int(d))
    return out


def tree(pid):
    todo, seen = [pid], []
    while todo:
        p = todo.pop()
        seen.append(p)
        todo += children(p)
    return seen


def cmdline(pid):
    try:
        return open("/proc/%d/cmdline" % pid, "rb").read().replace(b"\0", b" ").decode(errors="replace")
    except OSError:
        return ""


class Lock:
    def __init__(self, extra_env=None):
        env = dict(os.environ)
        env.update(extra_env or {})
        self.log = open(os.path.join(W, "locker-%d.log" % time.monotonic_ns()), "w+")
        code = "import sys; sys.path.insert(0, %r); from lockscreen import locker; sys.exit(locker.run(test=True))" % ROOT
        self.p = subprocess.Popen([sys.executable, "-c", code], env=env, stdout=self.log, stderr=self.log)
        need_ui = not (extra_env or {}).get("NFUA_LOCK_TEST_SAVER")
        if os.path.exists(UI_STATE) and need_ui:
            os.unlink(UI_STATE)
        self.up = wait(lambda: state().get("locked") and state().get("locker_pid") == self.p.pid
                       and (ui().get("pid") or not need_ui), 15)
        time.sleep(0.3)

    def xsl(self):
        return state().get("xsecurelock_pid")

    def saver_pid(self):
        for pid in tree(self.p.pid):
            if "lockui.py --saver" in cmdline(pid):
                return pid
        return None

    def done(self, seconds=8):
        try:
            return self.p.wait(seconds)
        except subprocess.TimeoutExpired:
            return None

    def stop(self):
        """Test cleanup only: end the runner first, then its xsecurelock."""
        if self.p.poll() is None:
            pids = tree(self.p.pid)
            for pid in pids:
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
            self.p.wait(5)
        wait(lambda: not os.path.exists(UI_STATE) or not ui().get("pid") or
             not os.path.exists("/proc/%d" % ui().get("pid")), 3)

    def logtext(self):
        self.log.flush()
        self.log.seek(0)
        return self.log.read()


def type_pw(text=PW, enter=True):
    keys.type_text(text)
    if enter:
        keys.press("Return")


def click(name):
    r = wait(lambda: ui().get("rects", {}).get(name), 3)
    if not r:
        return False
    mouse.move(r[0] + r[2] // 2, r[1] + r[3] // 2)
    time.sleep(0.1)
    mouse.click()
    time.sleep(0.2)
    return True


def want(name):
    return not ONLY or name in ONLY


# ------------------------------------------------------------ 1. basic: lock view, wrong, right
if want("basic"):
    L = Lock()
    t.ok(L.up, "locked: xsecurelock up, saver drawing")
    t.ok(ui().get("state") == "lock", "starts on the lock view", ui().get("state"))
    hidden.shot(os.path.join(SHOTS, "live-lock.png"))
    keys.press("space")
    t.ok(wait(lambda: ui().get("state") == "signin" and ui().get("slide") == 1.0, 3), "Space slides up to sign-in", ui())
    t.eq(ui().get("dots"), 0, "Space typed nothing")
    hidden.shot(os.path.join(SHOTS, "live-signin.png"))
    type_pw("not-the-password")
    t.ok(wait(lambda: ui().get("state") == "wrong", 8), "wrong password: message shown", ui().get("state"))
    t.ok(L.p.poll() is None, "wrong password: still locked")
    t.eq(ui().get("wrong_text"), "", "a plain wrong password: no PAM text (the usual words)")
    hidden.shot(os.path.join(SHOTS, "live-wrong.png"))
    keys.press("Return")
    t.ok(wait(lambda: ui().get("state") == "signin", 3), "Enter = OK, back to the box")
    type_pw()
    t.eq(L.done(), 0, "right password unlocks (runner exit 0)")
    st = state()
    t.ok(st.get("locked") is False and st.get("last_unlock"), "state: unlocked, time written", st)
    t.ok(PW not in L.logtext(), "password not in any log line")
    L.stop()

# ------------------------------------------------------------ 2. first letter goes into the box; Esc
if want("keys"):
    L = Lock()
    keys.type_text("a")
    t.ok(wait(lambda: ui().get("state") == "signin" and ui().get("dots") == 1, 3), "a first letter goes into the box", ui())
    keys.press("Escape")
    t.ok(wait(lambda: ui().get("state") == "lock", 3), "Esc returns to the lock view")
    t.ok(L.p.poll() is None, "Esc: still locked")
    keys.type_text("x")
    wait(lambda: ui().get("dots") == 1, 3)
    keys.press("BackSpace")
    t.ok(wait(lambda: ui().get("dots") == 0, 3), "Backspace removes a dot")
    type_pw()
    t.eq(L.done(), 0, "unlocks after Esc / retry")
    L.stop()

# ------------------------------------------------------------ 3. mouse: arrow button, OK button, power, other user
if want("mouse"):
    VT = os.path.join(W, "active-vt")
    with open(VT, "w") as f:
        f.write("tty7\n")
    open(os.path.join(W, "dm-switch-works"), "w").close()
    L = Lock({"XDG_VTNR": "7", "NFUA_LOCK_TEST_ACTIVE_VT": VT})
    mouse.move(400, 400)
    mouse.click()
    t.ok(wait(lambda: ui().get("state") == "signin", 3), "a click slides up")
    type_pw("bad", enter=False)
    t.ok(click("arrow"), "arrow button found")
    t.ok(wait(lambda: ui().get("state") == "wrong", 8), "arrow click submits")
    t.ok(click("ok"), "OK button found")
    t.ok(wait(lambda: ui().get("state") == "signin", 3), "OK click returns to the box")
    t.ok(click("power") and wait(lambda: ui().get("power_menu"), 2), "power button opens the menu")
    hidden.shot(os.path.join(SHOTS, "live-power.png"))
    r = ui().get("rects", {})
    t.ok("menu:Shut down" in r and "menu:Restart" in r and "menu:Sleep" not in r,
         "menu: Shut down, Restart, no Sleep when the PC cannot sleep", sorted(r))
    click("power")
    t.ok(wait(lambda: not ui().get("power_menu"), 2), "power button again closes the menu")
    t.ok(click("user:other"), "Other user found")
    t.ok(wait(lambda: os.path.exists(os.path.join(W, "dm-calls")), 3) and
         "switch-to-greeter" in open(os.path.join(W, "dm-calls")).read(), "Other user runs dm-tool switch-to-greeter")
    t.ok(L.p.poll() is None, "after Other user the session stays locked")
    t.ok(wait(lambda: "lockui: switched to the login screen (tty8)" in L.logtext(), 4),
         "log: click, dm-tool start, exit 0, VT switched", L.logtext()[-600:])
    lt = L.logtext()
    t.ok("lockui: Other user clicked" in lt and "lockui: dm-tool switch-to-greeter started" in lt
         and "lockui: dm-tool switch-to-greeter exited 0" in lt, "log has the click and the dm-tool call")
    # lightdm accepts the request but its X server fails (a test Xvfb on :1, 2026-11-16): no switch
    os.unlink(os.path.join(W, "dm-switch-works"))
    with open(VT, "w") as f:
        f.write("tty7\n")
    t.ok(click("user:other"), "Other user clicked again (switch will fail)")
    t.ok(wait(lambda: "the login screen did NOT come up: still on tty7" in L.logtext(), 9),
         "log: a switch that did not happen is reported", L.logtext()[-600:])
    t.ok(wait(lambda: ui().get("note") == "Couldn't open the sign-in screen", 2),
         "the lock screen shows \"Couldn't open the sign-in screen\"", ui().get("note"))
    hidden.shot(os.path.join(SHOTS, "live-switch-failed.png"))
    t.ok(wait(lambda: not ui().get("note"), 11), "the note goes away by itself")
    t.ok(L.p.poll() is None, "still locked after the failed switch")
    click("power")
    click("menu:Restart")
    t.ok(wait(lambda: "reboot" in hidden.power_calls() if hasattr(hidden, "power_calls") else
              "reboot" in open(os.path.join(W, "power-calls")).read(), 3), "Restart calls systemctl reboot (stand-in)")
    t.ok(L.p.poll() is None, "still locked after the power action")
    keys.press("Escape")
    wait(lambda: ui().get("state") == "lock", 3)
    type_pw()
    t.eq(L.done(), 0, "unlocks after the mouse round")
    L.stop()

# ------------------------------------------------------------ 4. layouts: Ctrl+Shift (ctrl-shift-layout), Ctrl+Tab, click
if want("layout"):
    csl = os.path.join(os.environ.get("REAL_HOME", ""), ".local/bin/ctrl-shift-layout")
    helper = subprocess.Popen([csl], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) \
        if os.access(csl, os.X_OK) else None
    time.sleep(0.5)
    keys.group(0)
    L = Lock()
    keys.press("space")
    wait(lambda: ui().get("state") == "signin", 3)
    t.eq(wait(lambda: ui().get("layout"), 2), "ENG", "layout indicator ENG")
    if helper:
        keys.down("ctrl")
        keys.down("shift")
        time.sleep(0.05)
        keys.up("shift")
        keys.up("ctrl")
        t.ok(wait(lambda: ui().get("layout") == "УКР", 3), "Ctrl+Shift switches to УКР while locked", ui().get("layout"))
        hidden.shot(os.path.join(SHOTS, "live-layout-ua.png"))
    else:
        t.ok(False, "ctrl-shift-layout not found at %s" % csl)
    keys.press("ctrl+Tab")
    t.ok(wait(lambda: ui().get("layout") == "ENG", 3), "Ctrl+Tab switches the layout", ui().get("layout"))
    click("layout")
    t.ok(wait(lambda: ui().get("layout") == "УКР", 3), "a click on the indicator switches it")
    click("layout")
    wait(lambda: ui().get("layout") == "ENG", 3)
    type_pw()
    t.eq(L.done(), 0, "unlocks with the password typed in ENG")
    L.stop()
    if helper:
        helper.kill()
        helper.wait()

# ------------------------------------------------------------ 5. fail-closed
if want("failclosed"):
    L = Lock()
    sp = L.saver_pid()
    old_ui = ui().get("pid")
    t.ok(sp, "saver process found")
    os.kill(sp, signal.SIGKILL)
    time.sleep(0.3)
    t.ok(L.p.poll() is None and os.path.exists("/proc/%d" % L.xsl()), "saver killed: still locked")
    t.ok(wait(lambda: ui().get("pid") not in (None, old_ui) and os.path.exists("/proc/%d" % ui()["pid"]), 6),
         "saver killed: xsecurelock's multiplexer starts it again")
    keys.press("space")
    wait(lambda: ui().get("connected"), 4)
    type_pw()
    t.eq(L.done(10), 0, "the restarted UI works: the password unlocks")
    L.stop()

    L = Lock({"NFUA_LOCK_TEST_SAVER": "/usr/libexec/xsecurelock/saver_blank"})
    t.ok(L.p.poll() is None and state().get("locked"), "UI never starts (blank saver): still locks")
    keys.press("space")
    fb = wait(lambda: [p for p in tree(L.xsl()) if "auth_x11" in cmdline(p)], 4)
    t.ok(fb, "no UI: the stock auth_x11 prompt takes over")
    hidden.shot(os.path.join(SHOTS, "live-fallback-prompt.png"))
    type_pw()
    t.eq(L.done(10), 0, "fallback prompt: the right password unlocks")
    L.stop()

    L = Lock()
    old = L.xsl()
    old_saver = L.saver_pid()
    os.kill(old, signal.SIGKILL)
    t0 = time.monotonic()
    new = wait(lambda: L.xsl() != old and L.xsl() and ui().get("pid") and
               os.path.exists("/proc/%d" % ui()["pid"]) and L.xsl(), 5)
    t.ok(new and time.monotonic() - t0 < 3, "xsecurelock killed: locked again (%.2f s)" % (time.monotonic() - t0))
    t.ok("locked again" in (state().get("last_error") or ""), "the relock is in the state file")
    t.ok(old_saver and wait(lambda: not os.path.exists("/proc/%d" % old_saver) or
                            "(Z)" in open("/proc/%d/stat" % old_saver).read(), 4),
         "the killed xsecurelock's saver does not stay behind (it would hold the lock-screen lock)")
    t.ok(wait(lambda: ui().get("pid") != old_saver and ui().get("pid") in tree(L.xsl() or 0), 6),
         "the new xsecurelock's saver is the one in charge", (old_saver, ui().get("pid")))
    keys.press("space")
    wait(lambda: ui().get("state") == "signin", 3)
    type_pw(enter=False)
    t.ok(wait(lambda: ui().get("connected") and ui().get("dots") == len(PW), 4),
         "after the relock the password goes through the lock screen's UI (not the plain prompt)", ui())
    keys.press("Return")
    t.eq(L.done(), 0, "after the relock the password unlocks")
    L.stop()

    L = Lock()                                     # the same with the old saver frozen: it cannot leave by itself
    old = L.xsl()
    old_saver = L.saver_pid()
    os.kill(old_saver, signal.SIGSTOP)
    os.kill(old, signal.SIGKILL)
    t.ok(wait(lambda: L.xsl() not in (None, old), 5), "frozen saver, xsecurelock killed: locked again")
    t.ok(wait(lambda: ui().get("pid") not in (None, old_saver) and ui().get("pid") in tree(L.xsl() or 0), 8),
         "the new saver ends the frozen holder of the lock (SIGTERM, then SIGKILL) and takes charge",
         (old_saver, ui().get("pid")))
    t.ok("held by saver %d of an earlier xsecurelock: SIGKILL" % old_saver in L.logtext(), "logged by pid")
    keys.press("space")
    wait(lambda: ui().get("state") == "signin", 3)
    type_pw(enter=False)
    t.ok(wait(lambda: ui().get("connected") and ui().get("dots") == len(PW), 4), "the password goes through the UI")
    keys.press("Return")
    t.eq(L.done(), 0, "unlocks")
    L.stop()

    L = Lock()
    keys.press("space")
    wait(lambda: ui().get("connected"), 3)
    auth = [p for p in tree(L.xsl()) if "auth_nfua" in cmdline(p)]
    t.ok(auth, "auth module found")
    if auth:
        os.kill(auth[0], signal.SIGKILL)
    t.ok(wait(lambda: ui().get("state") == "lock", 3) and L.p.poll() is None, "auth killed: still locked, lock view")
    keys.press("space")
    t.ok(wait(lambda: ui().get("connected"), 3), "next key starts a new auth module")
    type_pw()
    t.eq(L.done(), 0, "then the password unlocks")
    L.stop()

# ------------------------------------------------------------ 5b. the picture frozen while it starts
# (Real-Hardware Polish 6 A: systemd-sleep freezes the session while the lock screen's picture starts;
# the key that wakes the PC starts auth_nfua before the thawed picture listens). The REAL saver_nfua
# writes its pid file first; auth_nfua waits for it instead of falling back to the plain prompt.
if want("freeze"):
    L = Lock()
    sp = L.saver_pid()
    PIDFILE = S.ui_socket() + ".pid"
    try:
        written = open(PIDFILE).read().strip()
    except OSError:
        written = None
    t.ok(sp and written == str(sp), "saver_nfua wrote its pid file (%s)" % PIDFILE)
    os.kill(sp, signal.SIGKILL)                 # xsecurelock's multiplexer starts a new picture ...
    frozen = None
    end = time.monotonic() + 8
    while time.monotonic() < end and not frozen:
        try:
            pid = int(open(PIDFILE).read())
            if pid != sp and os.path.exists("/proc/%d" % pid):
                os.kill(pid, signal.SIGSTOP)    # ... and it is frozen while it starts
                frozen = pid
        except (OSError, ValueError):
            pass
        time.sleep(0.003)
    t.ok(frozen and ui().get("pid") != frozen, "new picture frozen before it listens", frozen)
    keys.press("space")                         # the key that wakes the PC
    time.sleep(2.5)
    xs = L.xsl()
    t.ok(not [p for p in tree(xs) if "auth_x11" in cmdline(p)] and [p for p in tree(xs) if "auth_nfua" in cmdline(p)],
         "frozen picture: auth_nfua waits for it, no plain prompt")
    if frozen:
        os.kill(frozen, signal.SIGCONT)         # thawed
    t.ok(wait(lambda: ui().get("pid") == frozen and ui().get("connected"), 10),
         "thawed: the picture comes up and auth_nfua connects to it")
    type_pw()
    t.eq(L.done(10), 0, "the password unlocks through the lock screen (not the plain prompt)")
    L.stop()

# ------------------------------------------------------------ 6. hostile environment is ignored
if want("env"):
    flag = os.path.join(W, "pwned")
    L = Lock({"XSECURELOCK_KEY_F1_COMMAND": "touch " + flag, "XSECURELOCK_SWITCH_USER_COMMAND": "touch " + flag,
              "XSECURELOCK_AUTH": "/bin/true", "NFUA_LOCK_UI_SOCK": "/tmp/evil.sock",
              "XSECURELOCK_DEBUG_ALLOW_LOCKING_IF_INEFFECTIVE": "1"})
    keys.press("F1")
    keys.press("super+o")
    time.sleep(0.6)
    t.ok(not os.path.exists(flag), "XSECURELOCK_*_COMMAND from outside never runs")
    t.ok(L.p.poll() is None, "XSECURELOCK_AUTH=/bin/true from outside does not unlock")
    env = open("/proc/%d/environ" % L.xsl(), "rb").read()
    t.ok(b"evil.sock" not in env and b"DEBUG_ALLOW" not in env, "outside NFUA_LOCK_/XSECURELOCK_ values scrubbed")
    keys.press("Escape")
    keys.press("space")
    wait(lambda: ui().get("state") == "signin", 3)
    keys.type_text(PW)
    wait(lambda: ui().get("dots") == len(PW), 3)
    leak = []
    for pid in tree(L.p.pid):
        for f in ("environ", "cmdline"):
            try:
                if PW.encode() in open("/proc/%d/%s" % (pid, f), "rb").read():
                    leak.append((pid, f))
            except OSError:
                pass
    t.ok(not leak, "typed password in no process's environ / cmdline", leak)
    st_txt = open(UI_STATE).read() + json.dumps(state())
    t.ok(PW not in st_txt, "password not in the UI state or the state file")
    keys.press("Return")
    t.eq(L.done(), 0, "unlocks")
    L.stop()

# ------------------------------------------------------------ 7. idle back to the lock view; settings live
if want("idle"):
    S_FILE = S.path()
    os.makedirs(os.path.dirname(S_FILE), exist_ok=True)
    with open(S_FILE, "w") as f:
        json.dump({"signin_idle_seconds": 10, "show_switch_user": False}, f)
    L = Lock()
    keys.press("space")
    wait(lambda: ui().get("state") == "signin", 3)
    t.ok("user:other" not in ui().get("rects", {}), "show_switch_user=false hides Other user")
    t.ok(wait(lambda: ui().get("state") == "lock", 14), "10 s without a key: back to the lock view")
    with open(S_FILE, "w") as f:
        json.dump({"signin_idle_seconds": 10, "show_switch_user": True}, f)
    time.sleep(2.5)
    keys.press("space")
    t.ok(wait(lambda: "user:other" in ui().get("rects", {}), 4), "settings apply live while locked")
    type_pw()
    t.eq(L.done(), 0, "unlocks")
    L.stop()
    os.unlink(S_FILE)

# ------------------------------------------------------------ 8. covers every window; slide speed
if want("cover"):
    red = subprocess.Popen([sys.executable, "-c", """
import sys
from PyQt6.QtWidgets import QApplication, QWidget
from PyQt6.QtCore import Qt
a = QApplication([]); w = QWidget(); w.setStyleSheet("background:#ff0000")
w.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint); w.setGeometry(0, 0, 3000, 1800); w.show(); a.exec()
"""], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.5)
    L = Lock()
    for name, act in (("lock view", None), ("sign-in view", "space")):
        if act:
            keys.press(act)
            wait(lambda: ui().get("slide") == 1.0, 3)
            time.sleep(0.3)
        f = os.path.join(SHOTS, "cover-%s.png" % name.replace(" ", "-"))
        hidden.shot(f)
        r = subprocess.run([sys.executable, "-c", """
import sys
from PyQt6.QtGui import QImage
im = QImage(sys.argv[1]); n = 0
for y in range(0, im.height(), 16):
    for x in range(0, im.width(), 16):
        c = im.pixelColor(x, y)
        if c.red() > 230 and c.green() < 30 and c.blue() < 30: n += 1
print(n)""", f], capture_output=True, text=True, env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
        t.eq(r.stdout.strip(), "0", "a stay-on-top window is fully covered (%s)" % name)
    stats = wait(lambda: ui().get("slide_stats"), 3)
    t.ok(stats and stats[0] >= 8, "slide-up drew %s frames in %s ms (budget: 8+ frames)" % tuple(stats or (0, 0)))
    type_pw()
    t.eq(L.done(), 0, "unlocks")
    L.stop()
    red.kill()
    red.wait()

# ------------------------------------------------------------ 9. another program holds the keyboard
if want("grab"):
    holder = subprocess.Popen([sys.executable, "-c", """
import ctypes, time
x = ctypes.cdll.LoadLibrary("libX11.so.6"); x.XOpenDisplay.restype = ctypes.c_void_p
x.XOpenDisplay.argtypes = [ctypes.c_char_p]; x.XDefaultRootWindow.restype = ctypes.c_ulong
x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
x.XGrabKeyboard.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
d = x.XOpenDisplay(None); r = x.XGrabKeyboard(d, x.XDefaultRootWindow(d), 0, 1, 1, 0)
x.XFlush.argtypes = [ctypes.c_void_p]; x.XFlush(d); print(r, flush=True); time.sleep(30)
"""], stdout=subprocess.PIPE, text=True)
    t.eq(holder.stdout.readline().strip(), "0", "stand-in game holds the keyboard grab")
    t0 = time.monotonic()
    code = "import sys; sys.path.insert(0, %r); from lockscreen import locker; sys.exit(locker.run(test=True))" % ROOT
    rc = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=60).returncode
    t.ok(rc == 1 and 9 < time.monotonic() - t0 < 30, "cannot lock while grabbed: gives up after ~10 s with exit 1 (%.1f s)"
         % (time.monotonic() - t0))
    t.ok("could not lock" in (state().get("last_error") or ""), "the reason is in the state file")
    holder.kill()
    holder.wait()
    L = Lock()
    t.ok(L.up, "after the grab ends, locking works")
    type_pw()
    t.eq(L.done(), 0, "unlocks")
    L.stop()

# ------------------------------------------------------------ 11. two monitors: one primary serves auth_nfua
SAVER_TAG = "lockui.py --saver"


def savers(L):
    return sorted(p for p in tree(L.p.pid) if SAVER_TAG in cmdline(p))


def region_stats(x, y, w, h):
    """(white pixels, a coarse fingerprint) of a part of the hidden screen (all monitors, root pixels)."""
    r = subprocess.run([sys.executable, "-c", """
import sys
from PyQt6.QtGui import QGuiApplication
app = QGuiApplication([])
x, y, w, h = map(int, sys.argv[1:5])
scr = next(s for s in app.screens() if s.geometry().contains(x + w // 2, y + h // 2))
g = scr.geometry()
im = scr.grabWindow(0, x - g.x(), y - g.y(), w, h).toImage()
white, fp = 0, []
for yy in range(0, im.height(), 8):
    for xx in range(0, im.width(), 8):
        c = im.pixelColor(xx, yy)
        if c.red() > 235 and c.green() > 235 and c.blue() > 235:
            white += 1
        if xx % 64 == 0 and yy % 64 == 0:
            fp.append(c.blue() // 8)
print(white, sum(fp))
""", str(x), str(y), str(w), str(h)], capture_output=True, text=True,
        env={k: v for k, v in dict(os.environ, QT_QPA_PLATFORM="xcb", QT_ENABLE_HIGHDPI_SCALING="0").items()
             if not k.startswith(("QT_SCREEN_SCALE", "QT_SCALE"))})
    try:
        a, b = r.stdout.split()
        return int(a), int(b)
    except ValueError:
        return None


class Monitors:
    """Two RandR monitors on the hidden Xvfb (xrandr --setmonitor; xsecurelock's saver_multiplex and Qt see
    them): L = the Xvfb's own output, R = primary, right. A held X connection keeps them (Xvfb drops user
    monitors when its last client leaves). restore() goes back to the single screen."""

    def __init__(self):
        import ctypes
        self.x = ctypes.cdll.LoadLibrary("libX11.so.6")
        self.x.XOpenDisplay.restype = ctypes.c_void_p
        self.x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self.x.XCloseDisplay.argtypes = [ctypes.c_void_p]
        self.d = self.x.XOpenDisplay(None)

    @staticmethod
    def xrandr(*a):
        return subprocess.run(["xrandr"] + list(a), capture_output=True, text=True, timeout=10)

    def two(self, w, h):
        self.xrandr("--setmonitor", "L", "%d/500x%d/560+0+0" % (w, h), "screen")
        self.xrandr("--setmonitor", "*R", "%d/500x%d/560+%d+0" % (w, h, w), "none")
        return self.xrandr("--listactivemonitors").stdout

    def restore(self):
        for m in ("R", "L"):
            self.xrandr("--delmonitor", m)
        out = self.xrandr("--listactivemonitors").stdout
        if self.d:
            self.x.XCloseDisplay(self.d)
            self.d = None
        return out


if want("monitors"):
    import stat as _stat
    M = Monitors()
    SW, SH = (int(n) for n in M.xrandr("--current").stdout.split("current ", 1)[1].split(",")[0].split(" x "))
    HW = SW // 2
    try:
        mons = M.two(HW, SH)
        t.ok("*R " in mons and "L " in mons, "stand-in: two RandR monitors, the primary on the right", mons)
        L = Lock()
        t.ok(L.up and wait(lambda: len(savers(L)) == 2, 8), "locked: one saver per monitor", savers(L))
        u = ui()
        pids = savers(L)
        prim = u.get("pid")
        t.eq(u.get("monitor"), [HW, 0, HW, SH], "ui-state.json is the primary monitor's saver (right, not index 0)",
             u.get("monitor"))
        lt = L.logtext()
        t.ok("role primary" in lt and "role secondary" in lt, "one saver says primary, the other secondary",
             [l for l in lt.splitlines() if "saver ready" in l])
        sec = [p for p in pids if p != prim]
        seen = set()
        for _ in range(10):
            seen.add(ui().get("pid"))
            time.sleep(0.1)
        t.eq(seen, {prim}, "ui-state.json is written by the primary only (not overwritten by the other saver)")
        st0 = os.stat(S.ui_socket())
        clock_l, fp_lock = region_stats(0, SH // 2, HW // 2, SH // 2) or (-1, -1)
        clock_r, _ = region_stats(HW, SH // 2, HW // 2, SH // 2) or (-1, -1)
        t.ok(clock_r > 0 and clock_l == 0, "the clock on the primary monitor only (white pixels left %d, right %d)"
             % (clock_l, clock_r))
        hidden.shot(os.path.join(SHOTS, "monitors-primary-lock.png"))
        keys.press("space")
        t.ok(wait(lambda: ui().get("state") == "signin" and ui().get("slide") == 1.0, 3), "Space: sign-in on the primary")
        time.sleep(0.8)
        _, fp_up = region_stats(0, SH // 2, HW // 2, SH // 2) or (-1, -1)
        t.ok(fp_up != fp_lock, "the other monitor follows (its picture turns into the blurred sign-in background)",
             (fp_lock, fp_up))
        if sec:
            os.kill(sec[0], signal.SIGTERM)            # the other monitor's saver ends (unplugged, restarted)
            wait(lambda: not os.path.exists("/proc/%d" % sec[0]), 3)
            time.sleep(0.5)
        st1 = os.stat(S.ui_socket()) if os.path.exists(S.ui_socket()) else None
        t.ok(st1 is not None and _stat.S_ISSOCK(st1.st_mode) and st1.st_ino == st0.st_ino,
             "the other saver ending leaves the primary's socket alone (it used to unlink it)")
        t.eq(ui().get("pid"), prim, "... and ui-state.json too")
        os.kill(prim, signal.SIGKILL)                  # the primary dies without cleaning up
        newp = wait(lambda: ui().get("pid") if ui().get("pid") not in (None, prim) and
                    os.path.exists("/proc/%d" % ui().get("pid")) and os.path.exists(S.ui_socket()) else None, 10)
        t.ok(newp, "the primary killed: a saver serves again within 10 s (restarted or taken over)", ui())
        keys.press("Escape")
        wait(lambda: ui().get("state") == "lock", 4)
        keys.press("space")
        t.ok(wait(lambda: ui().get("state") == "signin" and ui().get("connected"), 5),
             "the next key: auth_nfua talks to the lock screen's UI (no plain prompt)", ui())
        type_pw(enter=False)
        t.ok(wait(lambda: ui().get("dots") == len(PW), 3), "dots on the serving saver", ui().get("dots"))
        keys.press("Return")
        t.eq(L.done(), 0, "unlocks with two monitors")
        L.stop()
        t.ok(not os.path.exists(S.ui_socket()), "no socket left after the unlock")
    finally:
        out = M.restore()
        t.ok("L " not in out and "R " not in out, "monitors restored", out)

# ------------------------------------------------------------ 12. PAM's own words: a lockout (real pam_faillock)
if want("pammsg"):
    pam = os.path.join(W, "pam-faillock")
    svc = os.path.join(pam, "services")
    tally = os.path.join(pam, "tally")
    os.makedirs(svc, exist_ok=True)
    os.makedirs(tally, exist_ok=True)
    sec = "/usr/lib/x86_64-linux-gnu/security/pam_faillock.so"
    passdb = os.path.join(W, "pam", "passdb")
    opts = "deny=1 unlock_time=600 dir=%s" % tally
    with open(os.path.join(svc, pamstub.SERVICE), "w") as f:
        f.write("auth required %s preauth %s\nauth [success=1 default=bad] %s passdb=%s\n"
                "auth [default=die] %s authfail %s\nauth sufficient %s authsucc %s\n"
                % (sec, opts, pamstub.MATRIX, passdb, sec, opts, sec, opts))
        for kind in ("account", "password", "session"):
            f.write("%s required %s passdb=%s\n" % (kind, pamstub.MATRIX, passdb))
    L = Lock({"PAM_WRAPPER_SERVICE_DIR": svc})
    keys.press("space")
    wait(lambda: ui().get("state") == "signin", 3)
    type_pw("not-the-password")
    t.ok(wait(lambda: ui().get("state") == "wrong", 8), "wrong password: the wrong view")
    wt = ui().get("wrong_text") or ""
    t.ok("The account is locked due to 1 failed logins." in wt and "minutes left to unlock" in wt,
         "the wrong view says why: PAM's lockout lines instead of 'The password is incorrect'", wt)
    hidden.shot(os.path.join(SHOTS, "live-locked-out.png"))
    keys.press("Return")
    t.ok(wait(lambda: ui().get("state") == "signin" and not ui().get("wrong_text"), 5),
         "OK: back to the box, the text of the last attempt gone", ui())
    type_pw()
    t.ok(wait(lambda: ui().get("state") == "wrong" and "locked" in (ui().get("wrong_text") or ""), 8),
         "the right password while locked out: still the lockout text", ui().get("wrong_text"))
    t.ok(L.p.poll() is None, "still locked (PAM said no)")
    t.ok(PW not in L.logtext(), "password not in any log line")
    L.stop()

# ------------------------------------------------------------ 13. Shut down / Restart that do not happen
if want("powerfail"):
    def power_bin(name, body):
        d = os.path.join(W, name)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "systemctl"), "w") as f:
            f.write("#!/bin/sh\necho \"systemctl $*\" >> %s/%s-calls\n%s\n" % (W, name, body))
        os.chmod(os.path.join(d, "systemctl"), 0o755)
        return d
    refuse = power_bin("power-refused", 'echo "Call to PowerOff failed: Access denied" >&2; exit 1')
    L = Lock({"PATH": refuse + ":" + os.environ["PATH"]})
    keys.press("space")
    wait(lambda: ui().get("state") == "signin", 3)
    click("power")
    wait(lambda: ui().get("power_menu"), 2)
    t.ok(click("menu:Shut down"), "Shut down clicked (stand-in systemctl refuses)")
    u = wait(lambda: ui() if ui().get("state") == "signin" and ui().get("info") else None, 6)
    t.ok(u and u["info"] == "Couldn't shut down. Call to PowerOff failed: Access denied",
         "refused: back to the sign-in view with the reason (not stuck on 'Shutting down')", ui())
    t.ok("poweroff" in open(os.path.join(W, "power-refused-calls")).read(), "systemctl poweroff was called")
    hidden.shot(os.path.join(SHOTS, "live-power-refused.png"))
    keys.type_text("abc")
    t.ok(wait(lambda: ui().get("dots") == 3 and ui().get("state") == "signin", 3), "typing shows in the box again")
    keys.press("ctrl+u")
    type_pw()
    t.eq(L.done(), 0, "unlocks after the refused shutdown")
    L.stop()
    quiet = power_bin("power-silent", "exit 0")        # accepted, but nothing goes down
    L = Lock({"PATH": quiet + ":" + os.environ["PATH"], "NFUA_LOCK_TEST_POWER_WAIT": "2"})
    keys.press("space")
    wait(lambda: ui().get("state") == "signin", 3)
    click("power")
    wait(lambda: ui().get("power_menu"), 2)
    t.ok(click("menu:Restart"), "Restart clicked (stand-in systemctl says yes, nothing happens)")
    t.ok(wait(lambda: ui().get("state") == "bye" and ui().get("bye_text") == "Restarting", 3), "'Restarting' shown")
    u = wait(lambda: ui() if ui().get("state") == "signin" and ui().get("info") else None, 8)
    t.ok(u and u["info"] == "Couldn't restart. The PC is still running.",
         "still running after the wait: back to the sign-in view", ui())
    type_pw()
    t.eq(L.done(), 0, "unlocks after the restart that did not happen")
    L.stop()

# ------------------------------------------------------------ 14. the primary election itself (savers on plain windows)
if want("takeover"):
    WIN = """
import ctypes, sys, time
x = ctypes.cdll.LoadLibrary("libX11.so.6"); x.XOpenDisplay.restype = ctypes.c_void_p
x.XOpenDisplay.argtypes = [ctypes.c_char_p]; x.XDefaultRootWindow.restype = ctypes.c_ulong
x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]; x.XCreateSimpleWindow.restype = ctypes.c_ulong
x.XCreateSimpleWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_int] * 2 + [ctypes.c_uint] * 3 + [ctypes.c_ulong] * 2
x.XMapWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]; x.XFlush.argtypes = [ctypes.c_void_p]
d = x.XOpenDisplay(None)
w = x.XCreateSimpleWindow(d, x.XDefaultRootWindow(d), *[int(a) for a in sys.argv[1:5]], 0, 0, 0)
x.XMapWindow(d, w); x.XFlush(d); print(w, flush=True); time.sleep(120)
"""
    holders, procs = [], []

    def window(*geo):
        h = subprocess.Popen([sys.executable, "-c", WIN] + [str(g) for g in geo], stdout=subprocess.PIPE, text=True)
        holders.append(h)
        return int(h.stdout.readline())

    def saver(wid, name):
        log = open(os.path.join(W, "saver-%s.log" % name), "w+")
        env = dict(os.environ, XSCREENSAVER_WINDOW=str(wid), NFUA_LOCK_UI_SOCK=S.ui_socket())
        p = subprocess.Popen([os.path.join(ROOT, "ui", "saver_nfua")], env=env, stdout=log, stderr=log)
        procs.append(p)
        return p, log

    def text(log):
        log.flush()
        log.seek(0)
        return log.read()

    sock = S.ui_socket()
    for f in (sock, UI_STATE):                         # left by an earlier section's killed lock
        if os.path.exists(f):
            os.unlink(f)
    cur = subprocess.run(["xrandr", "--current"], capture_output=True, text=True).stdout
    SW, SH = (int(n) for n in cur.split("current ", 1)[1].split(",")[0].split(" x "))
    try:
        small = window(0, 0, 400, 300)                  # holds no part of the primary screen's centre
        a, alog = saver(small, "off-centre")
        t.ok(wait(lambda: "role secondary" in text(alog), 15), "a saver off the primary monitor starts as secondary",
             text(alog)[-300:])
        time.sleep(1.0)
        t.ok(not os.path.exists(sock), "a secondary does not create the socket")
        t.ok(wait(lambda: "no primary left, this one serves" in text(alog) and os.path.exists(sock) and
                  ui().get("pid") == a.pid, 8), "nobody else serves: it takes over after a few seconds", text(alog)[-300:])
        ino = os.stat(sock).st_ino
        whole = window(0, 0, SW, SH)
        b, blog = saver(whole, "centre")
        t.ok(wait(lambda: "role secondary" in text(blog), 15),
             "a saver on the primary monitor finds the lock held: secondary, no second server", text(blog)[-300:])
        time.sleep(0.5)
        t.ok(os.stat(sock).st_ino == ino and ui().get("pid") == a.pid, "the serving saver's socket and state stay")
        b.terminate()
        b.wait(5)
        t.ok(os.path.exists(sock) and os.stat(sock).st_ino == ino and ui().get("pid") == a.pid,
             "the secondary ends: it removes nothing of the primary's")
        a.terminate()
        a.wait(5)
        t.ok(not os.path.exists(sock) and not ui(), "the primary ends: it removes its own socket and ui-state.json")
    finally:
        for p in procs + holders:
            if p.poll() is None:
                p.kill()
                p.wait()

# ------------------------------------------------------------ 15. idle cost of the picture (Wave B2 G7)
# `nfua-shell --doctor` judges a resident by the voluntary context switches of its main thread in 10 s while
# nobody touches anything (limit 5). The picture used to poll the pointer every 8 ms (125 Hz) for the whole
# lock, plus 10 Hz state dumps and a 5 Hz signal timer: ~1400 wake-ups in 10 s on the lock view.
def main_wakes(pid, secs):
    def vol():
        with open("/proc/%d/task/%d/status" % (pid, pid)) as f:
            for line in f:
                if line.startswith("voluntary_ctxt_switches"):
                    return int(line.split()[1])
        return 0
    a = vol()
    time.sleep(secs)
    return vol() - a


if want("idlewake"):
    LIMIT = 5
    mouse.move(5, 5)
    L = Lock()
    sp = ui().get("pid")
    t.ok(sp, "picture up (pid %s)" % sp)
    time.sleep(1.5)
    n = main_wakes(sp, 10) if sp else 999
    print("info: lock view, idle: %d main-thread wake-ups in 10 s" % n)
    t.ok(n <= LIMIT, "lock view, nobody touches anything: %d wake-ups in 10 s (limit %d)" % (n, LIMIT))
    keys.press("space")
    t.ok(wait(lambda: ui().get("state") == "signin" and ui().get("slide") == 1.0, 3), "Space: sign-in view")
    time.sleep(1.5)
    n = main_wakes(sp, 10) if sp else 999
    print("info: sign-in view, idle: %d main-thread wake-ups in 10 s" % n)
    t.ok(n <= LIMIT, "sign-in view, pointer at rest: %d wake-ups in 10 s (limit %d)" % (n, LIMIT))
    r = ui().get("rects", {}).get("power")
    if r:
        t0 = time.monotonic()
        mouse.move(r[0] + r[2] // 2, r[1] + r[3] // 2)
        t.ok(wait(lambda: ui().get("hover") == "power", 2, 0.01),
             "the pointer is still followed at once: hover on the power button after %.0f ms"
             % ((time.monotonic() - t0) * 1000), ui().get("hover"))
        mouse.move(r[0] + r[2] // 2 - 400, r[1] + r[3] // 2 - 300)
        t.ok(wait(lambda: ui().get("hover") is None, 2, 0.01), "pointer away: hover gone", ui().get("hover"))
    else:
        t.ok(False, "power button rect in ui-state.json")
    caps0 = ui().get("caps")
    keys.press("Caps_Lock")
    t.ok(wait(lambda: ui().get("caps") is (not caps0), 2, 0.01), "Caps Lock shows without polling (XKB state event)",
         ui().get("caps"))
    keys.press("Caps_Lock")
    t.ok(wait(lambda: ui().get("caps") is caps0, 2, 0.01), "Caps Lock off again", ui().get("caps"))
    keys.press("ctrl+u")
    type_pw()
    t.eq(L.done(), 0, "unlocks")
    L.stop()

    # a server without XInput 2 raw events: the pointer is polled, but only while the sign-in view shows
    L = Lock({"NFUA_LOCKSCREEN_TEST_NO_XI2": "1"})
    sp = ui().get("pid")
    t.ok(wait(lambda: "no XInput 2 raw events" in L.logtext(), 3), "no XI2: the fallback says so in the log")
    time.sleep(1.0)
    n = main_wakes(sp, 5) if sp else 999
    t.ok(n <= 3, "no XI2, lock view: no poll (%d wake-ups in 5 s)" % n)
    keys.press("space")
    wait(lambda: ui().get("state") == "signin" and ui().get("slide") == 1.0, 3)
    type_pw("bad", enter=False)
    t.ok(click("arrow") and wait(lambda: ui().get("state") == "wrong", 8), "no XI2: a click on the arrow still submits")
    t.ok(click("ok") and wait(lambda: ui().get("state") == "signin", 3), "no XI2: OK click")
    type_pw()
    t.eq(L.done(), 0, "unlocks")
    L.stop()

    # the clock's minute timer: an absolute wall-clock deadline at the next minute, re-armed after it fires
    r = subprocess.run([sys.executable, "-c", """
import os, sys, time
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, os.path.dirname(sys.argv[1]))
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication
app = QApplication([])
import lockui
c = lockui.MinuteClock()
c.start()
left, every = os.timerfd_gettime(c.fd)
want = 60 - time.time() % 60
hits = []
c.timeout.connect(lambda: hits.append(os.timerfd_gettime(c.fd)[0]))
os.timerfd_settime(c.fd, initial=0.05)
QTimer.singleShot(400, app.quit)
app.exec()
print(round(left - want, 2), every, len(hits), 0 < hits[0] <= 60.1 if hits else None)
""", os.path.join(ROOT, "ui")], capture_output=True, text=True, timeout=30,
        env={k: v for k, v in dict(os.environ, QT_QPA_PLATFORM="offscreen").items() if k != "DISPLAY"})
    out = r.stdout.split()
    t.ok(len(out) == 4 and abs(float(out[0])) < 0.2 and out[1] == "0.0",
         "the clock waits for the next wall-clock minute (no 1 s timer)", r.stdout + r.stderr[-300:])
    t.ok(out[2:] == ["1", "True"], "it fires once and arms the next minute", r.stdout)

# ------------------------------------------------------------ 10. preview: ordinary window, no grab, no PAM
if want("preview"):
    pv = subprocess.Popen([sys.executable, os.path.join(ROOT, "nfua-lockscreen"), "--preview"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wid = None
    try:
        wid = keys.find_window("Lock screen preview", 10)
    except Exception:  # noqa: BLE001
        pass
    t.ok(wid, "preview window opens")
    time.sleep(1.0)
    probe = subprocess.run([sys.executable, "-c", """
import ctypes
x = ctypes.cdll.LoadLibrary("libX11.so.6"); x.XOpenDisplay.restype = ctypes.c_void_p
x.XOpenDisplay.argtypes = [ctypes.c_char_p]; x.XDefaultRootWindow.restype = ctypes.c_ulong
x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
x.XGrabKeyboard.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
x.XGrabPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
d = x.XOpenDisplay(None); r = x.XDefaultRootWindow(d)
print(x.XGrabKeyboard(d, r, 0, 1, 1, 0), x.XGrabPointer(d, r, 0, 0, 1, 1, 0, 0, 0))
"""], capture_output=True, text=True)
    t.eq(probe.stdout.strip(), "0 0", "preview holds no keyboard or pointer grab")
    if wid:
        hidden.shot(os.path.join(SHOTS, "preview-lock.png"))
        keys.target(wid)
        keys.press("space")
        time.sleep(0.6)
        keys.type_text("abc")
        time.sleep(0.3)
        hidden.shot(os.path.join(SHOTS, "preview-signin.png"))
        keys.press("Return")
        time.sleep(0.3)
        hidden.shot(os.path.join(SHOTS, "preview-wrong.png"))
        keys.target(0)
        a = open(os.path.join(SHOTS, "preview-lock.png"), "rb").read()
        b = open(os.path.join(SHOTS, "preview-signin.png"), "rb").read()
        t.ok(a != b, "preview reacts to keys (slides up)")
    procs = [p for p in tree(pv.pid) if "authproto" in cmdline(p) or "xsecurelock" in cmdline(p)]
    t.ok(not procs and not os.path.exists("/proc/%s" % (state().get("xsecurelock_pid") or 0)) or
         not state().get("locking"), "preview starts no xsecurelock and no PAM")
    pv.kill()
    pv.wait()

sys.exit(t.finish())
