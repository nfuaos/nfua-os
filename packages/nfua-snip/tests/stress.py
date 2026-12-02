#!/usr/bin/env python3
"""Stress test: every Print press must open exactly one overlay that takes the
very first drag.

Runs itself on the library's hidden harness (nfua_common) (private Xvfb + private D-Bus
+ throwaway HOME, ~/.cache/snip-test/run-<pid>) with its own save folder and
log, so it never reaches the real desktop or the real snip daemon. Keys go
through the harness's key sender (nfua_common.testing.keys), never xdotool key.

    tests/stress.py [--keep] [--standalone] [--only NAME]   (NAME e.g. full = snip --full)

Uses the working copies: ../snip.py and ../snip-print-watch.new (or
../snip-print-watch). Exit code 0 = all checks passed.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

def _restart_file():
    """The library's restart test record ($NFUA_COMMON_RESTART_TEST; the old name read as a fallback)."""
    return os.environ.get("NFUA_COMMON_RESTART_TEST") or os.environ.get("WIN10COMMON_RESTART_TEST", "")


_APPS = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
# the library: $NFUA_COMMON first, then nfua-common; the old $WIN10COMMON / folder only as read fallbacks
LIB = next((d for d in (os.environ.get("NFUA_COMMON"), os.path.join(_APPS, "nfua-common"),
                        os.environ.get("WIN10COMMON"), os.path.join(_APPS, "win10common"))
            if d and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))), os.path.join(_APPS, "nfua-common"))
sys.path.insert(0, LIB)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SNIP = os.path.join(ROOT, "snip.py")
WATCH = next((p for p in (os.path.join(ROOT, "snip-print-watch.new"),
                          os.path.join(ROOT, "snip-print-watch")) if os.path.exists(p)), None)


def _watch_bin(dest_dir):
    if WATCH is not None:
        return WATCH
    out = os.path.join(dest_dir, "snip-print-watch")
    subprocess.run(["gcc", "-O2", "-Wall", "-Wno-format-truncation", "-o", out,
                    os.path.join(ROOT, "snip-print-watch.c"), "-lX11", "-lXi"], check=True)
    return out
XDOTOOL = "/usr/bin/xdotool"
PY = sys.executable

KEEP = "--keep" in sys.argv
STANDALONE = "--standalone" in sys.argv
ONLY = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None

PATTERN = r'''
import sys
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtWidgets import QApplication, QWidget
W, H = 3840, 2160   # pixel (x,y) = R x&255, G y&255, B (x>>8)<<4|(y>>8)
Bv = [bytes(((x >> 8) << 4) | yh for x in range(W)) for yh in range(9)]
row = bytearray(W * 4); row[2::4] = bytes(x & 255 for x in range(W)); row[3::4] = b"\xff" * W
data = bytearray(W * H * 4)
for y in range(H):
    row[0::4] = Bv[y >> 8]; row[1::4] = bytes([y & 255]) * W
    data[y * W * 4:(y + 1) * W * 4] = row
img = QImage(bytes(data), W, H, QImage.Format.Format_RGB32).copy()
app = QApplication(sys.argv)
class P(QWidget):
    def paintEvent(self, e): QPainter(self).drawImage(0, 0, img)
w = P(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.X11BypassWindowManagerHint)
w.setGeometry(0, 0, W, H); w.show(); print("up", flush=True); app.exec()
'''

POPUP = r'''
import sys
from PyQt6.QtCore import QPoint, QTimer
from PyQt6.QtWidgets import QApplication, QMenu
app = QApplication(sys.argv)
m = QMenu(); [m.addAction(f"Item {i}") for i in range(6)]
QTimer.singleShot(300, lambda: print("open", flush=True))
m.exec(QPoint(300, 300)); print("closed", flush=True)
'''

DECODE = r'''
import sys
from PyQt6.QtGui import QImage
for f in sys.argv[1:]:
    i = QImage(f)
    def d(c): return ((c.blue() >> 4) << 8 | c.red(), (c.blue() & 15) << 8 | c.green())
    print(i.width(), i.height(), *d(i.pixelColor(0, 0)), *d(i.pixelColor(i.width() - 1, i.height() - 1)))
'''


class Env:
    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="stress-", dir=os.environ["W"])   # the harness's work folder
        self.run = os.path.join(self.dir, "run")
        self.out = os.path.join(self.dir, "out")
        os.makedirs(self.run, mode=0o700)
        os.makedirs(self.out)
        self.log = os.path.join(self.dir, "snip.log")
        self.display = (os.environ.get("NFUA_HIDDEN_DISPLAY") or os.environ["W10_HIDDEN_DISPLAY"])
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("SNIP_", "QT_", "CLAUDE", "ANTIGRAVITY_", "AGY_"))}
        self.env.update(DISPLAY=self.display, XDG_RUNTIME_DIR=self.run, SNIP_DIR=self.out,
                        SNIP_LOG=self.log, QT_QPA_PLATFORM="xcb", QT_SCALE_FACTOR="2",
                        SNIP_BIN=SNIP, PULSE_SERVER="unix:/nonexistent",
                        PYTHONFAULTHANDLER="1", SNIP_LOG_MS="1",
                        SNIP_CONFIG=os.path.join(self.dir, "settings.json"),   # never the real settings
                        QT_NO_XDG_DESKTOP_PORTAL="1")
        # Ctrl+E finds `paint` on PATH as on the desktop (the harness PATH has no real ~/.local/bin)
        self.env["PATH"] += ":" + os.path.join(os.environ["REAL_HOME"], ".local", "bin")               # segfaults print a stack
        if os.environ.get("SNIP_TEST_DEVMODE", "1") != "0":
            self.env["PYTHONDEVMODE"] = "1"   # hidden errors/warnings show (slower start-up)
        if STANDALONE:
            self.env["SNIP_NO_DAEMON"] = "1"
        self.procs = []
        self.pattern()
        self.watch = self.spawn([_watch_bin(self.dir)])
        self.daemon = None
        if not STANDALONE:
            self.start_daemon()
        time.sleep(0.3)

    def pattern(self):
        """The full-screen test picture (every pixel names its own position); again after a
        scenario changed the monitors under it."""
        old = getattr(self, "pat", None)
        self.pat = self.spawn([PY, "-c", PATTERN], stdout=subprocess.PIPE, env_extra={"QT_SCALE_FACTOR": "1"})
        self.pat.stdout.readline()
        if old is not None:
            old.kill()
            old.wait(5)
        time.sleep(0.5)

    def spawn(self, argv, env_extra=None, **kw):
        env = dict(self.env, **(env_extra or {}))
        kw.setdefault("stdout", subprocess.DEVNULL)
        if "stderr" not in kw:              # keep every stderr: tracebacks, faulthandler dumps
            self.nerr = getattr(self, "nerr", 0) + 1
            kw["stderr"] = open(os.path.join(self.dir, f"stderr-{self.nerr:03d}.txt"), "w")
        p = subprocess.Popen(argv, env=env, **kw)
        self.procs.append(p)
        return p

    def start_daemon(self):
        self.daemon = self.spawn([*getattr(self, "daemon_prefix", []), PY, SNIP, "--daemon"])
        sock = os.path.join(self.run, f"snip{self.display}.sock")
        t0 = time.time()                      # a stale socket file from a killed daemon
        while time.time() - t0 < 5:           # is replaced by the new one: wait for that
            try:                              # one stat: the old socket may vanish in between
                fresh = os.stat(sock).st_mtime >= t0 - 0.5
            except FileNotFoundError:
                fresh = False                 # gone (old one removed, new one not bound yet)
            if fresh:
                time.sleep(0.2)
                return
            time.sleep(0.05)
        raise RuntimeError("daemon did not start")
        for _ in range(100):
            if os.path.exists(os.path.join(self.run, f"snip{self.display}.sock")):
                time.sleep(0.2)
                return
            time.sleep(0.05)
        raise RuntimeError("daemon did not start")

    def x(self, *args):
        """xdotool for the mouse; keys go through nfua_common.testing.keys."""
        a = [str(v) for v in args]
        if a[0] == "key":
            return keys.press(a[1])
        if a[0] == "keydown":
            return keys.hold(a[1])
        if a[0] == "keyup":
            return keys.release(a[1])
        subprocess.run([XDOTOOL, *a], env=self.env, check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def overlays(self):
        r = subprocess.run([XDOTOOL, "search", "--onlyvisible", "--class", "snip"], env=self.env,
                           capture_output=True, text=True)
        return len([w for w in r.stdout.split() if w.strip()])

    def files(self):
        return sorted(os.listdir(self.out))

    def decode(self, name):
        r = subprocess.run([PY, "-c", DECODE, os.path.join(self.out, name)],
                           env=dict(self.env, QT_QPA_PLATFORM="offscreen"), capture_output=True, text=True)
        return tuple(map(int, r.stdout.split()))

    def wait_overlay(self, timeout=3.0, want=1):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.overlays() >= want:
                return time.time() - t0
            time.sleep(0.005)
        return None

    def wait_painted(self, since, timeout=3.0):
        """Wait until the daemon marks the overlay painted and notifies its launcher."""
        disp = self.display.rsplit(".", 1)[0] if "." in self.display.rsplit(":", 1)[-1] else self.display
        painted = os.path.join(self.run, f"snip{disp}.painted")
        t0 = time.time()
        while time.time() - t0 < timeout:
            mt = mtime(painted)
            if mt is not None and mt >= since - 0.05:
                time.sleep(0.05)
                return True
            time.sleep(0.005)
        return False

    def wait_gone(self, timeout=3.0):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.overlays() == 0:
                return True
            time.sleep(0.02)
        return False

    def take_clipboard(self):
        code = ("import sys\nfrom PyQt6.QtCore import QTimer\nfrom PyQt6.QtGui import QGuiApplication\n"
                "a=QGuiApplication(sys.argv);a.clipboard().setText('x');QTimer.singleShot(200,a.quit);a.exec()")
        subprocess.run([PY, "-c", code], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def shortcut(self):
        """What a desktop shortcut does: start the snip command."""
        return self.spawn([PY, SNIP], env_extra={"SNIP_LAUNCHER": "shortcut"})

    def close(self):
        for p in reversed(self.procs):
            if p.poll() is None:
                p.terminate()
        time.sleep(0.3)
        for p in self.procs:
            if p.poll() is None:
                p.kill()
        # one-shot snips and daemons started by snip itself, the screen and the bus:
        # the harness ends them and removes the work folder (kept with --keep)


RESULTS = []
T_START = time.time()


def mtime(path):
    """mtime, or None when the file is gone (a socket or file may vanish between calls)."""
    try:
        return os.stat(path).st_mtime
    except FileNotFoundError:
        return None


def check(name, ok, detail=""):
    RESULTS.append(ok)
    print(f"  {'ok  ' if ok else 'FAIL'} {name}" + (f"  ({detail})" if detail else ""), flush=True)


def drag(e, x0, y0, x1, y1, button=1):
    e.x("mousemove", x0, y0, "mousedown", button)
    e.x("mousemove", (x0 + x1) // 2, (y0 + y1) // 2)
    e.x("mousemove", x1, y1, "mouseup", button)


def expect_snip(e, before, rect, label, timeout=3.0):
    """One new file with exactly rect = (x0, y0, x1, y1) in real pixels."""
    t0 = time.time()
    while time.time() - t0 < timeout and len(e.files()) <= len(before):
        time.sleep(0.05)
    new = [f for f in e.files() if f not in before]
    if len(new) != 1:
        check(label, False, f"{len(new)} new files")
        return False
    w, h, tx, ty, bx, by = e.decode(new[0])
    ok = (tx, ty, bx, by) == rect
    check(label, ok, "" if ok else f"got {w}x{h} {tx},{ty}..{bx},{by} want {rect}")
    return ok


def scenario(name):
    def deco(fn):
        fn.scenario = name
        return fn
    return deco


@scenario("rapid")
def rapid(e):
    print("20 presses in a row, shortcut + watcher both firing, drag right away:")
    lat, max_ov, ok = [], 0, 0
    for i in range(20):
        before = e.files()
        e.x("key", "Print")
        e.shortcut()
        t = e.wait_overlay()
        lat.append(t)
        if t is None:
            check(f"press {i + 1}: overlay", False, "never appeared")
            continue
        time.sleep(0.05)
        max_ov = max(max_ov, e.overlays())
        x0, y0 = 200 + i * 40, 300 + i * 20
        drag(e, x0, y0, x0 + 400, y0 + 300)
        ok += expect_snip(e, before, (x0, y0, x0 + 400, y0 + 300), f"press {i + 1}: first drag saved")
        e.wait_gone()
        time.sleep(0.15)             # let the shortcut's copy finish exiting
    good = [x for x in lat if x is not None]
    check("never two overlays at once", max_ov <= 1, f"max {max_ov}")
    if good:
        print(f"  Print -> overlay: median {sorted(good)[len(good) // 2] * 1000:.0f} ms, "
              f"max {max(good) * 1000:.0f} ms")


@scenario("early")
def early(e):
    print("drag begins before the overlay is up:")
    for delay in (0, 0.02, 0.05, 0.1, 0.2):
        before = e.files()
        e.x("key", "Print")
        time.sleep(delay)
        e.x("mousemove", 600, 500, "mousedown", 1)
        time.sleep(0.5)                       # overlay comes up mid-drag
        e.x("mousemove", 900, 800)
        e.x("mousemove", 1100, 900, "mouseup", 1)
        expect_snip(e, before, (600, 500, 1100, 900), f"button down {int(delay * 1000)} ms after Print")
        if not e.wait_gone():
            e.x("key", "Escape")
            e.wait_gone()
        time.sleep(0.2)


@scenario("during")
def during(e):
    print("Print again while an overlay is open, and right after a snip:")
    before = e.files()
    e.x("key", "Print")
    e.wait_overlay()
    for _ in range(3):
        e.x("key", "Print")
        e.shortcut()
        time.sleep(0.15)
    time.sleep(0.5)
    check("still exactly one overlay", e.overlays() == 1, f"{e.overlays()}")
    drag(e, 300, 300, 700, 600)
    expect_snip(e, before, (300, 300, 700, 600), "first drag saved")
    check("overlay closed after the snip", e.wait_gone())
    before = e.files()
    e.x("key", "Print")                       # straight after
    check("next press opens again", e.wait_overlay() is not None)
    drag(e, 1000, 1000, 1300, 1200)
    expect_snip(e, before, (1000, 1000, 1300, 1200), "and takes its first drag")
    e.wait_gone()


@scenario("grab")
def grab(e):
    print("Print while a popup menu holds keyboard and mouse:")
    popup = e.spawn([PY, "-c", POPUP], stdout=subprocess.PIPE, env_extra={"QT_SCALE_FACTOR": "1"})
    popup.stdout.readline()
    before = e.files()
    e.x("key", "Print")
    check("overlay appears over the menu", e.wait_overlay() is not None)
    time.sleep(0.2)
    # While the menu holds the mouse only the 6 ms pointer sampling sees the
    # press, so give it a human-like 40 ms between pressing and moving
    # (xdotool otherwise presses and moves within the same millisecond).
    e.x("mousemove", 1500, 1200, "mousedown", 1)
    time.sleep(0.04)
    e.x("mousemove", 1700, 1350)
    time.sleep(0.04)
    e.x("mousemove", 1900, 1500)
    time.sleep(0.04)
    e.x("mouseup", 1)
    expect_snip(e, before, (1500, 1200, 1900, 1500), "first drag saved (menu had the mouse)")
    e.wait_gone()
    popup.kill()


@scenario("stale")
def stale(e):
    print("stale locks and a dead daemon:")
    lock = os.path.join(e.run, f"snip{e.display}.lock")
    holder = subprocess.Popen(["flock", lock, "sleep", "30"], start_new_session=True)  # hung one-shot snip
    time.sleep(0.3)
    before = e.files()
    e.x("key", "Print")
    if STANDALONE:
        check("hung holder blocks one-shot mode (expected without daemon)", e.wait_overlay(1.5) is None)
    else:
        check("press works with a hung lock holder", e.wait_overlay() is not None)
        drag(e, 400, 400, 800, 700)
        expect_snip(e, before, (400, 400, 800, 700), "first drag saved")
        e.wait_gone()
    os.killpg(holder.pid, 9)              # flock's sleep child holds the lock too
    holder.wait()
    if STANDALONE or e.daemon is None:
        return
    e.daemon.kill()                           # socket file stays behind
    e.daemon.wait()
    time.sleep(0.3)
    before = e.files()
    t0 = time.time()
    e.x("key", "Print")
    t = e.wait_overlay(5)
    check("dead daemon: press still opens (one-shot fallback)", t is not None,
          f"{(t or 0) * 1000:.0f} ms")
    drag(e, 500, 500, 900, 800)
    expect_snip(e, before, (500, 500, 900, 800), "first drag saved")
    e.wait_gone()
    e.take_clipboard()
    time.sleep(5)                             # fallback restarts the daemon after 4 s
    ok = False
    for _ in range(40):
        ok = os.path.exists(os.path.join(e.run, f"snip{e.display}.sock")) and \
            subprocess.run(["pgrep", "-f", f"{SNIP} --daemon"]).returncode == 0
        if ok:
            break
        time.sleep(0.1)
    check("daemon came back by itself", ok)


@scenario("ready")
def ready(e):
    print("start-menu handshake (SNIP_READY_FILE):")
    path = os.path.join(e.run, "ready-test")
    p = e.spawn([PY, SNIP], env_extra={"SNIP_READY_FILE": path})
    t0 = time.time()
    if STANDALONE:                  # the one-shot process IS the overlay: watch the file
        while time.time() - t0 < 5 and not os.path.exists(path):
            time.sleep(0.01)
    else:                           # the client returns once the daemon has painted
        p.wait(5)
    shown = e.overlays()
    check("launcher returns only once the overlay is up", shown == 1 and os.path.exists(path),
          f"{(time.time() - t0) * 1000:.0f} ms, overlays {shown}")
    e.x("key", "Escape")
    e.wait_gone()


@scenario("paint")
def paint(e):
    print("editor (right-drag) -> Ctrl+E: save, copy, open in Paint:")
    before = e.files()
    e.x("key", "Print")
    e.wait_overlay()
    e.x("mousemove", 700, 600, "mousedown", 3)
    e.x("mousemove", 900, 800)
    e.x("mousemove", 1100, 900, "mouseup", 3)
    t0 = time.time()
    while time.time() - t0 < 3 and e.overlays() == 0:
        time.sleep(0.05)
    time.sleep(0.6)                           # editor window up and focused
    wins = subprocess.run([XDOTOOL, "search", "--onlyvisible", "--class", "snip"], env=e.env,
                          capture_output=True, text=True).stdout.split()
    if wins:
        e.x("windowfocus", "--sync", wins[-1])
    e.x("key", "ctrl+e")
    if not expect_snip(e, before, (700, 600, 1100, 900), "Ctrl+E saved the snip"):
        return
    new = [f for f in e.files() if f not in before][0]
    path = os.path.join(e.out, new)
    found = False
    for _ in range(50):
        r = subprocess.run(["pgrep", "-f", path], capture_output=True, text=True)
        if r.stdout.strip():
            found = True
            break
        time.sleep(0.1)
    check("Paint started on that file", found)
    check("editor closed", e.wait_gone())
    for pid in (r.stdout.split() if found else []):
        try:
            os.kill(int(pid), 15)
        except OSError:
            pass


def snip_pids():
    r = subprocess.run(["pgrep", "-f", f"{SNIP}"], capture_output=True, text=True)
    return [int(p) for p in r.stdout.split()]


def daemon_pid(e):
    """The snip daemon of THIS test's display and runtime dir (other tests, or other
    sessions' runs, may have their own `snip.py --daemon` at the same time)."""
    r = subprocess.run(["pgrep", "-f", f"{SNIP} --daemon"], capture_output=True, text=True)
    for p in r.stdout.split():
        try:
            env = open(f"/proc/{p}/environ", "rb").read().split(b"\0")
            stat = open(f"/proc/{p}/stat").read().rsplit(") ", 1)[1][0]
        except OSError:
            continue
        if stat != "Z" and f"XDG_RUNTIME_DIR={e.run}".encode() in env:
            return int(p)
    return None


def stop_daemon(e, sig=15):
    """Stop whatever daemon runs now (maybe one the fallback started, not ours)."""
    d = daemon_pid(e)
    if d is None:
        return None
    os.kill(d, sig)
    for _ in range(100):
        if not os.path.exists(f"/proc/{d}") or open(f"/proc/{d}/stat").read().split()[2] == "Z":
            break
        time.sleep(0.05)
    if e.daemon is not None and e.daemon.pid == d:
        return e.daemon.wait(5)
    return 0


def restart_daemon(e):
    e.start_daemon()
    return daemon_pid(e)


def proc_stats(pid):
    st = open(f"/proc/{pid}/status").read()
    rss = int(next(l for l in st.splitlines() if l.startswith("VmRSS")).split()[1]) // 1024
    thr = int(next(l for l in st.splitlines() if l.startswith("Threads")).split()[1])
    return rss, len(os.listdir(f"/proc/{pid}/fd")), thr


@scenario("lifecycle")
def lifecycle(e):
    print("close / quit paths:")
    if STANDALONE:
        # one-shot: Esc, and quitting as clipboard owner, must exit 0 (no segfault in teardown)
        p = e.shortcut(); e.wait_overlay(); e.x("key", "Escape")
        check("one-shot Esc exits cleanly", p.wait(5) == 0, f"rc {p.returncode}")
        p = e.shortcut(); e.wait_overlay(); before = e.files()
        drag(e, 300, 300, 500, 500)
        expect_snip(e, before, (300, 300, 500, 500), "one-shot snip saved")
        time.sleep(0.5)
        e.take_clipboard()
        check("one-shot clipboard owner exits cleanly when replaced", p.wait(5) == 0, f"rc {p.returncode}")
        p = e.shortcut(); e.wait_overlay()
        e.x("mousemove", 600, 600, "mousedown", 3, "mousemove", 800, 800, "mousemove", 900, 900, "mouseup", 3)
        time.sleep(1.0); e.x("key", "Escape")
        time.sleep(0.8)                       # editor gone, process keeps the clipboard
        e.take_clipboard()
        check("one-shot editor Esc: holds the clipboard, then exits cleanly", p.wait(5) == 0, f"rc {p.returncode}")
        return
    for stage in ("overlay", "editor"):
        for sig in (15, 9):
            d = daemon_pid(e)
            t_press = time.time()
            e.x("key", "Print"); e.wait_overlay(); e.wait_painted(t_press)
            if stage == "editor":
                e.x("mousemove", 600, 600, "mousedown", 3, "mousemove", 800, 800, "mousemove", 900, 900, "mouseup", 3)
                time.sleep(0.8)
            os.kill(d, sig)
            gone = False
            for _ in range(50):
                if not os.path.exists(f"/proc/{d}") or open(f"/proc/{d}/stat").read().split()[2] == "Z":
                    gone = True
                    break
                time.sleep(0.1)
            rc = e.daemon.wait(3) if e.daemon and e.daemon.pid == d else None
            check(f"daemon {'SIGTERM' if sig == 15 else 'SIGKILL'} with {stage} open: exits",
                  gone and rc in (-sig, 0, None), f"rc {rc}")
            check("  its window is gone", e.wait_gone(2))
            restart_daemon(e)
            before = e.files()
            e.x("key", "Print")
            ok = e.wait_overlay() is not None
            drag(e, 400, 400, 700, 600)
            check("  restarted daemon takes the next press",
                  ok and expect_snip(e, before, (400, 400, 700, 600), "  and saves") )
            e.wait_gone()
    # Esc at each stage
    d = daemon_pid(e)
    e.x("key", "Print"); e.wait_overlay(); e.x("key", "Escape")
    check("Esc on the overlay closes it, daemon lives", e.wait_gone() and daemon_pid(e) == d)
    e.x("key", "Print"); e.wait_overlay()
    e.x("mousemove", 600, 600, "mousedown", 3, "mousemove", 800, 800, "mousemove", 900, 900, "mouseup", 3)
    time.sleep(0.8); e.x("key", "Escape")
    check("Esc in the editor closes it, daemon lives", e.wait_gone() and daemon_pid(e) == d)
    # clipboard owner (daemon) replaced, then daemon stopped while owning
    before = e.files()
    e.x("key", "Print"); e.wait_overlay(); drag(e, 200, 200, 400, 400)
    expect_snip(e, before, (200, 200, 400, 400), "snip saved (daemon owns clipboard)")
    e.take_clipboard(); time.sleep(0.3)
    check("clipboard replaced: daemon lives", daemon_pid(e) == d)
    e.x("key", "Print"); e.wait_overlay(); drag(e, 210, 210, 410, 410); e.wait_gone(); time.sleep(0.3)
    os.kill(d, 15)
    rc = e.daemon.wait(5)
    check("SIGTERM while owning the clipboard: clean exit", rc in (0, -15), f"rc {rc}")
    restart_daemon(e)
    # Ctrl+E then immediate daemon restart: Paint must survive
    e.x("key", "Print"); e.wait_overlay()
    e.x("mousemove", 700, 600, "mousedown", 3, "mousemove", 900, 800, "mousemove", 1100, 900, "mouseup", 3)
    time.sleep(0.8)
    wins = subprocess.run([XDOTOOL, "search", "--onlyvisible", "--class", "snip"], env=e.env,
                          capture_output=True, text=True).stdout.split()
    if wins:
        e.x("windowfocus", "--sync", wins[-1])
    before = e.files()
    e.x("key", "ctrl+e")
    t0 = time.time()
    while time.time() - t0 < 3 and len(e.files()) == len(before):
        time.sleep(0.05)
    stop_daemon(e)
    new = [f for f in e.files() if f not in before]
    time.sleep(1.0)
    pids = subprocess.run(["pgrep", "-f", os.path.join(e.out, new[0])], capture_output=True,
                          text=True).stdout.split() if new else []
    check("Paint (Ctrl+E) survives an immediate daemon stop", bool(pids))
    for pid in pids:                    # by pid, only on this hidden screen (never kill by name)
        try:
            env = open(f"/proc/{pid}/environ", "rb").read().split(b"\0")
            if f"DISPLAY={e.display}".encode() in env:
                os.kill(int(pid), 15)
        except OSError:
            pass
    restart_daemon(e)
    # daemon dies mid-press: one-shot fallback
    d = daemon_pid(e)
    e.x("key", "Print"); os.kill(d, 9); e.daemon.wait(3)
    time.sleep(0.3); e.x("key", "Escape"); e.wait_gone(2)
    before = e.files()
    e.x("key", "Print")
    ok = e.wait_overlay(5) is not None
    drag(e, 500, 500, 800, 700)
    check("daemon killed mid-press: next press works (one-shot)",
          ok and expect_snip(e, before, (500, 500, 800, 700), "  and saves"))
    e.wait_gone(); e.take_clipboard(); time.sleep(5.5)     # fallback restarts a daemon after 4 s
    check("daemon restarted by the fallback", daemon_pid(e) is not None)
    if e.daemon is None or e.daemon.poll() is not None:
        e.daemon = None


@scenario("hammer")
def hammer(e):
    print("Print spam, missing/full/read-only save folder, long run:")
    d = daemon_pid(e)
    for _ in range(30):                       # spam without waiting
        e.x("key", "Print")
    time.sleep(1.0)
    check("30 rapid Prints: one overlay", e.overlays() == 1, f"{e.overlays()}")
    e.x("key", "Escape"); e.wait_gone()
    check("  daemon alive after spam", STANDALONE or daemon_pid(e) == d)
    time.sleep(1.0)
    if STANDALONE:
        return
    # save folder trouble: needs a daemon with another SNIP_DIR
    def with_dir(path, label, expect_file, look=None):
        stop_daemon(e)
        e.env["SNIP_DIR"] = path
        restart_daemon(e)
        e.x("key", "Print"); e.wait_overlay(); drag(e, 300, 300, 500, 450)
        e.wait_gone(); time.sleep(0.8)
        alive = daemon_pid(e) is not None
        where = look() if look and alive else path
        files = [n for n in os.listdir(where) if n != "fill"] if os.path.isdir(where) else []
        if look:            # the filler must really be there, or the folder was not full
            ok_fill = alive and os.path.exists(os.path.join(where, "fill"))
            check(label, alive and ok_fill and not files,
                  f"daemon {'up' if alive else 'DOWN'}, fill {ok_fill}, other files {files}")
            check("  no empty/partial PNG left behind", alive and not files, f"{files}")
            return
        check(label, alive and (bool(files) == expect_file), f"files {len(files)}, daemon {'up' if alive else 'DOWN'}")
    missing = os.path.join(e.dir, "not", "yet", "there")
    with_dir(missing, "missing save folder is created", True)
    ro = os.path.join(e.dir, "readonly"); os.makedirs(ro); os.chmod(ro, 0o500)
    with_dir(ro, "read-only folder: daemon survives, no file", False)
    os.chmod(ro, 0o700)
    # full disk, no root: the daemon runs in its own user + mount namespace (unshare -rm)
    # with a 64 KB tmpfs on the save folder, filled up first; the test looks into that
    # mount through /proc/<daemon pid>/root (tests never use sudo to change anything)
    full = os.path.join(e.dir, "full"); os.makedirs(full)
    fill = ('mount -t tmpfs -o size=64k tmpfs "$0" && '
            '{ head -c 70000 /dev/zero > "$0/fill" 2>/dev/null; exec "$@"; }')
    probe = subprocess.run(["unshare", "-rm", "sh", "-c", fill, full, "true"],
                           capture_output=True, text=True)
    if probe.returncode == 0:
        e.daemon_prefix = ["unshare", "-rm", "sh", "-c", fill, full]
        try:
            with_dir(full, "full disk (own mount namespace, no sudo): daemon survives", False,
                     look=lambda: f"/proc/{daemon_pid(e)}/root{full}")
        finally:
            e.daemon_prefix = []
        stop_daemon(e)
    else:
        print(f"  NOT TESTED: full disk needs root or user namespaces ({probe.stderr.strip()[:120]})")
        stop_daemon(e)
    e.env["SNIP_DIR"] = e.out
    d = restart_daemon(e)
    # long run: 150 snips + 150 cancels, watch RSS / fds / threads
    e.x("key", "Print"); e.wait_overlay(); e.x("key", "Escape"); e.wait_gone()
    r0 = proc_stats(d)
    time.sleep(0.2)                           # the watcher ignores a second Print within 80 ms (key bounce)
    trend = []
    for i in range(300):
        e.x("key", "Print")
        if e.wait_overlay() is None:
            check(f"long run press {i}", False, "no overlay"); break
        if i % 2:
            e.x("key", "Escape")
        else:
            drag(e, 100 + i, 100, 300 + i, 260)
        e.wait_gone()
        time.sleep(0.1)          # human pace: the watcher ignores a re-press within 80 ms (key bounce)
        if i % 20 == 19:
            e.take_clipboard()
        if i % 50 == 49:
            trend.append(proc_stats(d))
    time.sleep(1.0)
    r1 = proc_stats(d)
    print(f"  daemon after warm-up: RSS {r0[0]} MB, fds {r0[1]}, threads {r0[2]}; "
          f"after 300 presses: RSS {r1[0]} MB, fds {r1[1]}, threads {r1[2]}")
    print("  every 50 presses (RSS MB, fds, threads): " + ", ".join(f"{a}/{b}/{c}" for a, b, c in trend))
    # leak = still climbing in the second half; a one-time rise to a plateau is the
    # allocator / Qt's thread pool warming up
    mid = trend[len(trend) // 2] if len(trend) >= 4 else r0
    time.sleep(3)                             # let pool threads / clipboard transfers finish
    end = proc_stats(d)
    print(f"  after 3 s idle: RSS {end[0]} MB, fds {end[1]}, threads {end[2]}")
    check("RSS flat over the second half (no leak)", end[0] - mid[0] < 25, f"{mid[0]} -> {end[0]} MB")
    # +1: Qt's thread pool may add one helper thread (and its fd) at any point; a leak grows per press
    check("fds flat over the second half", end[1] <= mid[1] + 1, f"{mid[1]} -> {end[1]}")
    check("threads flat over the second half", end[2] <= mid[2] + 1, f"{mid[2]} -> {end[2]}")


def rss_anon(pid):
    st = open(f"/proc/{pid}/status").read()
    return int(next(l for l in st.splitlines() if l.startswith("RssAnon")).split()[1]) // 1024


@scenario("soak")
def soak(e):
    """Real-life mix at 4K (only with --only soak): big and small snips, full
    screen, editor with a stroke then Save or Esc, cancels, clipboard reads.
    The resident daemon must stay flat (RssAnon), not grow with freed frames."""
    import random
    rounds = int(os.environ.get("SNIP_SOAK_ROUNDS", "200"))
    rnd = random.Random(1113)
    print(f"soak: {rounds} mixed snips at 4K, RssAnon trend:")
    d = daemon_pid(e)
    read_png = ("import sys\nfrom PyQt6.QtGui import QGuiApplication\n"
                "a=QGuiApplication(sys.argv);print(len(bytes(a.clipboard().mimeData().data('image/png'))))")
    trend = [(0, rss_anon(d))]
    for i in range(rounds):
        e.x("key", "Print")
        if e.wait_overlay() is None:
            check(f"soak press {i}", False, "no overlay"); break
        kind = rnd.choice(["small", "big", "big", "full", "editor", "editor", "cancel"])
        if kind == "cancel":
            e.x("key", "Escape")
        elif kind == "full":
            e.x("mousemove", 5, 5, "mousedown", 2); e.x("mouseup", 2)
        elif kind in ("small", "big"):
            w = rnd.randint(50, 400) if kind == "small" else rnd.randint(1200, 3700)
            h = rnd.randint(50, 300) if kind == "small" else rnd.randint(800, 2100)
            x0, y0 = rnd.randint(0, 3839 - w), rnd.randint(0, 2159 - h)
            drag(e, x0, y0, x0 + w, y0 + h)
        else:
            w, h = rnd.randint(400, 2400), rnd.randint(300, 1500)
            x0, y0 = rnd.randint(0, 3839 - w), rnd.randint(0, 2159 - h)
            drag(e, x0, y0, x0 + w, y0 + h, button=3)
            time.sleep(0.8)
            e.x("mousemove", 400, 400, "mousedown", 1, "mousemove", 600, 500, "mousemove", 800, 520, "mouseup", 1)
            time.sleep(0.7)                   # clipboard follows the drawing after 0.5 s
            e.x("key", rnd.choice(["Escape", "ctrl+s"]))
        e.wait_gone(5)
        time.sleep(0.25)
        if i % 10 == 9:
            subprocess.run([PY, "-c", read_png], env=e.env, capture_output=True, timeout=20)
        if i % 25 == 24:
            trend.append((i + 1, rss_anon(d)))
            print(f"  after {i + 1}: RssAnon {trend[-1][1]} MB", flush=True)
    time.sleep(3)
    end = rss_anon(d)
    print(f"  after 3 s idle: RssAnon {end} MB")
    mid = trend[len(trend) // 2][1]
    peak = max(v for _, v in trend)
    check("soak: daemon alive", daemon_pid(e) == d)
    check("soak: RssAnon flat over the second half", end - mid < 40, f"{mid} -> {end} MB (peak {peak})")
    check("soak: RssAnon idle under 200 MB", end < 200, f"{end} MB")


APPWIN = r"""
import sys
from PyQt6.QtCore import Qt, QRect
from PyQt6.QtGui import QPainter, QColor, QFont
from PyQt6.QtWidgets import QApplication, QWidget
x, y, w, h, color, text = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), sys.argv[5], sys.argv[6]
app = QApplication(sys.argv[:1])
class W(QWidget):
    def paintEvent(self, e):
        p = QPainter(self); p.fillRect(self.rect(), QColor(color))
        f = QFont(sys.argv[7] if len(sys.argv) > 7 else "sans-serif"); f.setPixelSize(28); p.setFont(f); p.setPen(QColor("black"))
        p.drawText(self.rect().adjusted(20, 20, -20, -20), Qt.AlignmentFlag.AlignLeft, text.replace("|", "\n"))
win = W(); win.setGeometry(x, y, w, h); win.show(); print("up", flush=True); app.exec()
"""   # a normal (managed) window; no WM on Xvfb, so its geometry is exact


def app_window(e, x, y, w, h, color="#ffffff", text=""):
    from nfua_common import fonts            # the text by the ui font role (OCR tests read it), never by name
    p = e.spawn([PY, "-c", APPWIN, str(x), str(y), str(w), str(h), color, text, fonts.family("ui") or "sans-serif"],
                stdout=subprocess.PIPE, env_extra={"QT_SCALE_FACTOR": "1"})
    p.stdout.readline()
    time.sleep(0.4)
    return p


def clipboard_text(e):
    code = ("import sys\nfrom PyQt6.QtGui import QGuiApplication\n"
            "a=QGuiApplication(sys.argv);sys.stdout.write(a.clipboard().text())")
    return subprocess.run([PY, "-c", code], env=e.env, capture_output=True, text=True).stdout


def expect_window(e, before, w, h, color, label):
    """One new file, w x h, whose border pixels are all the window colour
    (so it is that window and nothing around it)."""
    t0 = time.time()
    while time.time() - t0 < 3 and len(e.files()) <= len(before):
        time.sleep(0.05)
    new = [f for f in e.files() if f not in before]
    if len(new) != 1:
        check(label, False, f"{len(new)} new files")
        return
    code = ("import sys\nfrom PyQt6.QtGui import QImage\ni=QImage(sys.argv[1]);W,H=i.width(),i.height()\n"
            "pts=[(x,0) for x in range(0,W,7)]+[(x,H-1) for x in range(0,W,7)]+[(0,y) for y in range(0,H,7)]+[(W-1,y) for y in range(0,H,7)]\n"
            "print(W,H,len({i.pixelColor(x,y).name() for x,y in pts}),i.pixelColor(0,0).name())")
    out = subprocess.run([PY, "-c", code, os.path.join(e.out, new[0])], capture_output=True, text=True,
                         env=dict(e.env, QT_QPA_PLATFORM="offscreen")).stdout.split()
    ok = out[:4] == [str(w), str(h), "1", color]
    check(label, ok, "" if ok else f"got {out}")


def big_overlays(e):
    """Visible full-screen snip windows (not the countdown / toasts / editor)."""
    r = subprocess.run([XDOTOOL, "search", "--onlyvisible", "--class", "snip"], env=e.env,
                       capture_output=True, text=True)
    n = 0
    for w in r.stdout.split():
        g = subprocess.run([XDOTOOL, "getwindowgeometry", w], env=e.env, capture_output=True, text=True).stdout
        if "Geometry:" in g and int(g.split("Geometry:")[1].split("x")[0]) >= 3800:   # full screen
            n += 1
    return n


@scenario("window")
def window(e):
    print("window mode (W): hover + click captures the window, right-click opens it:")
    app = app_window(e, 900, 500, 1200, 700, "#33aa77")
    before = e.files()
    e.x("key", "Print"); e.wait_overlay(); e.x("key", "w")
    e.x("mousemove", 1300, 800); time.sleep(0.2)
    e.x("click", 1)
    expect_window(e, before, 1200, 700, "#33aa77", "click captured exactly that window")
    e.wait_gone()
    e.x("key", "Print"); e.wait_overlay(); e.x("key", "w")
    e.x("mousemove", 1300, 800); time.sleep(0.2); e.x("click", 3); time.sleep(0.8)
    ed = big_overlays(e) == 0 and e.overlays() == 1
    check("right-click opens the window in the editor", ed)
    before = e.files()
    wins = subprocess.run([XDOTOOL, "search", "--onlyvisible", "--class", "snip"], env=e.env,
                          capture_output=True, text=True).stdout.split()
    if wins:
        e.x("windowfocus", "--sync", wins[-1])
    e.x("key", "Return")
    expect_window(e, before, 1200, 700, "#33aa77", "editor saved that window")
    e.wait_gone()
    app.kill()


@scenario("delay")
def delay(e):
    print("delay (3 / 5 / 9): countdown, fresh grab, countdown not in the shot, Print = now:")
    e.x("key", "Print"); e.wait_overlay(); e.x("key", "3")
    t0 = time.time()                                       # the countdown starts at the key press
    time.sleep(0.4)
    check("overlay closes, countdown shows", big_overlays(e) == 0 and e.overlays() == 1)
    app = app_window(e, 1500, 900, 600, 400, "#ff0000")   # "a menu opened during the countdown"
    while time.time() - t0 < 7 and big_overlays(e) == 0:
        time.sleep(0.05)
    dt = time.time() - t0
    check("overlay back after ~3 s", 2.9 < dt < 4.5, f"{dt:.1f} s")
    before = e.files()
    e.x("mousemove", 2, 2); e.x("mousedown", 2); e.x("mouseup", 2)       # middle = full screen
    t0 = time.time()
    while time.time() - t0 < 3 and len(e.files()) == len(before):
        time.sleep(0.05)
    new = [f for f in e.files() if f not in before]
    ok = False
    if new:
        code = ("import sys\nfrom PyQt6.QtGui import QImage\ni=QImage(sys.argv[1])\n"
                "c=i.pixelColor(1800,1100);print(c.red(),c.green(),c.blue())\n"
                "w=i.width();c2=i.pixelColor(w-60,60);print(c2.red(),c2.green(),c2.blue())")
        out = subprocess.run([PY, "-c", code, os.path.join(e.out, new[0])], capture_output=True, text=True,
                             env=dict(e.env, QT_QPA_PLATFORM="offscreen")).stdout.split("\n")
        ok = out[0].split() == ["255", "0", "0"]
        check("window opened during the countdown is in the shot", ok, out[0])
        # top-right corner (where the countdown was) shows the test pattern: B channel varies, R = x & 255
        r2 = out[1].split()
        check("countdown is not in the shot", r2 and int(r2[0]) == (3840 - 60) & 255, out[1])
    else:
        check("delayed full-screen snip saved", False)
    e.wait_gone()
    app.kill()
    e.x("key", "Print"); e.wait_overlay(); e.x("key", "9")    # 9 s ...
    time.sleep(0.5)
    t0 = time.time()
    e.x("key", "Print")                                        # ... Print = shoot now
    while time.time() - t0 < 3 and big_overlays(e) == 0:
        time.sleep(0.05)
    if STANDALONE:   # one-shot: the countdown lives in another process the next Print can't reach
        check("one-shot: Print during the countdown is ignored, countdown still fires",
              big_overlays(e) == 0)
        t0 = time.time()
        while time.time() - t0 < 12 and big_overlays(e) == 0:
            time.sleep(0.1)
        check("  and the countdown snip opens", big_overlays(e) == 1)
    else:
        check("Print during the countdown shoots at once", big_overlays(e) == 1, f"{time.time() - t0:.1f} s")
    e.x("key", "Escape"); e.wait_gone()


@scenario("ocr")
def ocr(e):
    print("text (T): drag over text -> plain text on the clipboard:")
    if not shutil.which("tesseract"):
        print("  (skipped: tesseract not installed)")
        return
    want = "Snip copies the text|from a screenshot region"
    app = app_window(e, 600, 600, 1400, 300, "#ffffff", want)
    e.take_clipboard()
    e.x("key", "Print"); e.wait_overlay(); e.x("key", "t")
    time.sleep(0.2)
    drag(e, 600, 600, 1999, 899)
    t0 = time.time()
    got = ""
    while time.time() - t0 < 8:
        got = clipboard_text(e)
        if got and got != "x":
            break
        time.sleep(0.2)
    ok = " ".join(got.split()) == want.replace("|", " ")
    check("overlay T: recognised text on the clipboard", ok, f"{got!r} in {time.time() - t0:.1f} s")
    check("  no picture saved for a text snip", not [f for f in e.files() if f.endswith(".png") and
                                                      (mtime(os.path.join(e.out, f)) or 0) > t0 - 2])
    time.sleep(2)
    e.take_clipboard()
    e.x("key", "Print"); e.wait_overlay()
    e.x("mousemove", 600, 600, "mousedown", 3, "mousemove", 1300, 700, "mousemove", 1999, 899, "mouseup", 3)
    time.sleep(0.8)
    wins = subprocess.run([XDOTOOL, "search", "--onlyvisible", "--class", "snip"], env=e.env,
                          capture_output=True, text=True).stdout.split()
    if wins:
        e.x("windowfocus", "--sync", wins[-1])
    e.x("key", "ctrl+t")
    t0 = time.time()
    while time.time() - t0 < 8:
        got = clipboard_text(e)
        if got and got != "x":
            break
        time.sleep(0.2)
    check("editor Ctrl+T: text on the clipboard, editor stays", " ".join(got.split()) == want.replace("|", " ")
          and e.overlays() >= 1, f"{got!r}")
    e.x("key", "Escape"); e.wait_gone()
    app.kill()
    langs = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True).stdout.split()
    if "ukr" not in langs:
        print("  (skipped Ukrainian: tesseract-ocr-ukr not installed)")
        return
    want = "Знімок екрана збережено в папці Скріншоти|Україна, Київ, з'їсти, свіжі, Євген"
    app = app_window(e, 600, 600, 1400, 300, "#ffffff", want)
    e.take_clipboard()
    e.x("key", "Print"); e.wait_overlay(); e.x("key", "t"); time.sleep(0.2)
    drag(e, 600, 600, 1999, 899)
    t0 = time.time()
    while time.time() - t0 < 8:
        got = clipboard_text(e)
        if got and got != "x":
            break
        time.sleep(0.2)
    import difflib
    ratio = difflib.SequenceMatcher(None, " ".join(got.split()), want.replace("|", " ")).ratio() * 100
    letters_ok = all(got.count(ch) == want.count(ch) for ch in "іїє")
    check("Ukrainian text (eng+ukr): >= 95% and і ї є exact", ratio >= 95 and letters_ok,
          f"{ratio:.1f}% {got!r}")
    e.wait_gone()
    app.kill()


CLIPPIX = r"""
import sys
from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QGuiApplication, QImage
a = QGuiApplication(sys.argv)
img = QImage.fromData(bytes(a.clipboard().mimeData().data("image/png")))
if img.isNull():
    print("none"); sys.exit()
x, y = int(sys.argv[1]), int(sys.argv[2])
c = img.pixelColor(x, y)
print(img.width(), img.height(), c.red(), c.green(), c.blue())
"""


def clip_pixel(e, x, y):
    return subprocess.run([PY, "-c", CLIPPIX, str(x), str(y)], env=e.env, capture_output=True,
                          text=True).stdout.split()


@scenario("editclip")
def editclip(e):
    print("editor: the clipboard follows the drawing (no Save needed):")
    def open_editor():
        e.x("key", "Print"); e.wait_overlay()
        e.x("mousemove", 1000, 800, "mousedown", 3, "mousemove", 1300, 1000, "mousemove", 1599, 1199, "mouseup", 3)
        time.sleep(0.9)
        wins = subprocess.run([XDOTOOL, "search", "--onlyvisible", "--class", "snip"], env=e.env,
                              capture_output=True, text=True).stdout.split()
        geo = subprocess.run([XDOTOOL, "search", "--onlyvisible", "--class", "snip", "getwindowgeometry", "--shell", "%@"],
                             env=e.env, capture_output=True, text=True).stdout
        vals = dict(l.split("=") for l in geo.split() if "=" in l)
        return int(vals.get("X", 0)), int(vals.get("Y", 0)), wins
    e.take_clipboard()
    before = e.files()
    wx, wy, wins = open_editor()
    raw = clip_pixel(e, 300, 200)
    check("editor open: the raw snip is already on the clipboard", raw[:2] == ["600", "400"], f"{raw}")
    # canvas starts ~margin below the toolbar; draw a long red stroke across the middle of the snip
    cy = wy + 150 + 200
    e.x("mousemove", wx + 120, cy, "mousedown", 1)
    for k in range(1, 13):
        e.x("mousemove", wx + 120 + k * 40, cy)
    e.x("mouseup", 1)
    time.sleep(1.0)
    got = []
    for dx in range(0, 480, 4):                   # find the stroke row in the clipboard image
        for dy in range(-40, 41, 2):
            pass
    r = subprocess.run([PY, "-c", "import sys\nfrom PyQt6.QtGui import QGuiApplication, QImage\n"
                        "a=QGuiApplication(sys.argv);i=QImage.fromData(bytes(a.clipboard().mimeData().data('image/png')))\n"
                        "n=sum(1 for y in range(i.height()) for x in range(0,i.width(),3) if (lambda c:c.red()>200 and c.green()<60 and c.blue()<60)(i.pixelColor(x,y)))\n"
                        "print(i.width(),i.height(),n)"], env=e.env, capture_output=True, text=True).stdout.split()
    check("after a stroke (no Save): clipboard holds the drawing", len(r) == 3 and int(r[2]) > 50, f"{r} red px")
    e.x("key", "Escape")
    check("Esc closes the editor without a prompt", e.wait_gone(3))
    time.sleep(0.5)
    r2 = subprocess.run([PY, "-c", "import sys\nfrom PyQt6.QtGui import QGuiApplication, QImage\n"
                         "a=QGuiApplication(sys.argv);i=QImage.fromData(bytes(a.clipboard().mimeData().data('image/png')))\n"
                         "print(sum(1 for y in range(i.height()) for x in range(0,i.width(),3) if (lambda c:c.red()>200 and c.green()<60 and c.blue()<60)(i.pixelColor(x,y))))"],
                        env=e.env, capture_output=True, text=True).stdout.strip()
    check("after closing: the drawing is still on the clipboard", r2.isdigit() and int(r2) > 50, r2)
    check("  and no file was written (only Save writes one)", e.files() == before)
    # Save path: file == clipboard
    wx, wy, wins = open_editor()
    e.x("mousemove", wx + 120, wy + 350, "mousedown", 1)
    for k in range(1, 8):
        e.x("mousemove", wx + 120 + k * 40, wy + 350 + k * 10)
    e.x("mouseup", 1)
    if wins:
        e.x("windowfocus", "--sync", wins[-1])
    e.x("key", "Return")
    t0 = time.time()
    while time.time() - t0 < 3 and len(e.files()) == len(before):
        time.sleep(0.05)
    new = [f for f in e.files() if f not in before]
    same = False
    if new:
        code = ("import sys\nfrom PyQt6.QtGui import QGuiApplication, QImage\n"
                "a=QGuiApplication(sys.argv);c=QImage.fromData(bytes(a.clipboard().mimeData().data('image/png')))\n"
                "f=QImage(sys.argv[1]).convertToFormat(c.format());print(c==f, c.width(), c.height())")
        out = subprocess.run([PY, "-c", code, os.path.join(e.out, new[0])], env=e.env, capture_output=True, text=True).stdout
        same = out.startswith("True")
    check("Save: the file and the clipboard are the same drawing", same, f"{new} {out if new else ''}".strip())
    e.wait_gone()


@scenario("dispname")
def dispname(e):
    print("XFCE's DISPLAY=:N.0 and plain :N reach the same daemon:")
    if STANDALONE:
        print("  (daemon only)")
        return
    for spelled in (e.display + ".0",):
        mark = open(e.log).read().count("press from shortcut")
        t0 = time.time()
        p = e.spawn([PY, SNIP], env_extra={"DISPLAY": spelled, "SNIP_LAUNCHER": "shortcut"})
        p.wait(5)
        handed = open(e.log).read().count("press from shortcut") > mark
        check(f"launcher with DISPLAY={spelled} handed the press to the daemon", handed and e.overlays() == 1,
              f"{(time.time() - t0) * 1000:.0f} ms")
        e.x("key", "Escape"); e.wait_gone()
    # and a daemon started with :N.0 serves a :N launcher (the watcher here runs with :N)
    stop_daemon(e)
    e.daemon = e.spawn([PY, SNIP, "--daemon"], env_extra={"DISPLAY": e.display + ".0"})
    sock = os.path.join(e.run, f"snip{e.display}.sock")
    t0 = time.time()
    while time.time() - t0 < 5 and not ((mtime(sock) or 0) >= t0 - 0.5):
        time.sleep(0.05)
    time.sleep(0.3)
    check("daemon started with :N.0 listens on the :N socket", os.path.exists(sock))
    mark = open(e.log).read().count("press from watcher")
    e.x("key", "Print")
    ok = e.wait_overlay() is not None and open(e.log).read().count("press from watcher") > mark
    check("  and takes the watcher's Print", ok)
    e.x("key", "Escape"); e.wait_gone()


KBGRAB = r"""
import ctypes, ctypes.util, sys, time
x = ctypes.CDLL(ctypes.util.find_library("X11"))
x.XOpenDisplay.restype = ctypes.c_void_p; x.XOpenDisplay.argtypes = [ctypes.c_char_p]
x.XDefaultRootWindow.restype = ctypes.c_ulong; x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
x.XGrabKeyboard.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
x.XUngrabKeyboard.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
d = x.XOpenDisplay(None)
end = time.time() + float(sys.argv[1])
while True:                            # 0 = GrabSuccess, 1 = AlreadyGrabbed
    rc = x.XGrabKeyboard(d, x.XDefaultRootWindow(d), 0, 1, 1, 0)
    if rc == 0 or time.time() > end:
        break
    time.sleep(0.01)
x.XUngrabKeyboard(d, 0); x.XSync(d, 0)
print(rc, flush=True)
"""

# Esc on an overlay that something still refers to (as a reference cycle would: the widget then
# outlives the Esc): it must be hidden, give the keyboard back and be deleted all the same
ESCREF = r"""
import os, subprocess, sys, time
sys.path.insert(0, sys.argv[1])
import snip
from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv[:1])
class Host:
    def painted(self, sn): pass
    def ended(self, sn): self.done = True
    def release(self): pass
host = Host()
sn = snip.Snipper(host)
sn.start()
keep = sn.overlay                       # the lingering reference
end = time.time() + 5
while time.time() < end and not keep.painted:
    app.processEvents()
    time.sleep(0.01)
grabbed = subprocess.run([sys.executable, "-c", sys.argv[2], "0"], capture_output=True, text=True).stdout.strip()
keep._key("esc")
for _ in range(30):
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    time.sleep(0.01)
free = subprocess.run([sys.executable, "-c", sys.argv[2], "0.3"], capture_output=True, text=True).stdout.strip()
print(grabbed, free, "deleted" if sip.isdeleted(keep) else ("hidden" if keep.isHidden() else "visible"),
      getattr(host, "done", False), flush=True)
os._exit(0)
"""

# RandR 1.5 monitors made by this process until its stdin closes (then deleted again):
# NAME:WxH+X+Y[:out][:p]  out = takes the screen's output (replaces its own monitor), p = primary
MONITORS = r"""
import ctypes, ctypes.util, sys
c = ctypes
class MI(c.Structure):
    _fields_ = [("name", c.c_ulong), ("primary", c.c_int), ("automatic", c.c_int), ("noutput", c.c_int),
                ("x", c.c_int), ("y", c.c_int), ("width", c.c_int), ("height", c.c_int),
                ("mwidth", c.c_int), ("mheight", c.c_int), ("outputs", c.c_void_p)]
class SR(c.Structure):
    _fields_ = [("timestamp", c.c_ulong), ("configTimestamp", c.c_ulong), ("ncrtc", c.c_int),
                ("crtcs", c.c_void_p), ("noutput", c.c_int), ("outputs", c.POINTER(c.c_ulong))]
x = c.CDLL(c.util.find_library("X11")); r = c.CDLL(c.util.find_library("Xrandr"))
x.XOpenDisplay.restype = c.c_void_p; x.XOpenDisplay.argtypes = [c.c_char_p]
x.XDefaultRootWindow.restype = c.c_ulong; x.XDefaultRootWindow.argtypes = [c.c_void_p]
x.XInternAtom.restype = c.c_ulong; x.XInternAtom.argtypes = [c.c_void_p, c.c_char_p, c.c_int]
x.XSync.argtypes = [c.c_void_p, c.c_int]
r.XRRAllocateMonitor.restype = c.POINTER(MI); r.XRRAllocateMonitor.argtypes = [c.c_void_p, c.c_int]
r.XRRSetMonitor.argtypes = [c.c_void_p, c.c_ulong, c.POINTER(MI)]
r.XRRDeleteMonitor.argtypes = [c.c_void_p, c.c_ulong, c.c_ulong]
r.XRRGetScreenResourcesCurrent.restype = c.POINTER(SR)
r.XRRGetScreenResourcesCurrent.argtypes = [c.c_void_p, c.c_ulong]
d = x.XOpenDisplay(None); root = x.XDefaultRootWindow(d)
OUT = (c.c_ulong * 1)(r.XRRGetScreenResourcesCurrent(d, root).contents.outputs[0])
made = []
for spec in sys.argv[1:]:
    name, geo, *flags = spec.split(":")
    wh, gx, gy = geo.split("+"); gw, gh = wh.split("x")
    m = r.XRRAllocateMonitor(d, 0); i = m.contents
    i.name = x.XInternAtom(d, name.encode(), 0)
    i.x, i.y, i.width, i.height, i.mwidth, i.mheight = int(gx), int(gy), int(gw), int(gh), int(gw) // 4, int(gh) // 4
    i.primary = 1 if "p" in flags else 0
    if "out" in flags:
        i.noutput, i.outputs = 1, c.cast(OUT, c.c_void_p)
    r.XRRSetMonitor(d, root, m)
    made.append(i.name)
x.XSync(d, 0)
print("ready", flush=True)
sys.stdin.read()
for a in made:                         # deleted by hand: the X server need not drop them on exit
    r.XRRDeleteMonitor(d, root, a)
x.XSync(d, 0)
print("gone", flush=True)
"""


@scenario("escgrab")
def escgrab(e):
    print("Esc on the overlay gives the keyboard back at once:")
    for i in range(3):
        e.x("key", "Print")
        if e.wait_overlay() is None:
            check(f"Esc {i + 1}: overlay", False, "never appeared")
            continue
        time.sleep(0.3)
        held = subprocess.run([PY, "-c", KBGRAB, "0"], env=e.env, capture_output=True, text=True).stdout.strip()
        check(f"Esc {i + 1}: (the overlay holds the keyboard while open)", held == "1", held)
        e.x("key", "Escape")
        t0 = time.time()
        got = subprocess.run([PY, "-c", KBGRAB, "0.4"], env=e.env, capture_output=True, text=True).stdout.strip()
        check(f"Esc {i + 1}: another program grabs the keyboard within 0.4 s", got == "0",
              f"{got!r} after {(time.time() - t0) * 1000:.0f} ms")
        check(f"Esc {i + 1}: overlay gone within 0.4 s", e.wait_gone(0.4))
        e.wait_gone()
        time.sleep(0.2)
    out = subprocess.run([PY, "-c", ESCREF, ROOT, KBGRAB], env=dict(e.env, SNIP_NO_DAEMON="1"),
                         capture_output=True, text=True, timeout=30).stdout.split()
    check("Esc with a reference still held: keyboard given back, overlay deleted, snip ended",
          out == ["1", "0", "deleted", "True"], f"{out} (grabbed while open, free after Esc, widget, ended)")


@scenario("ocrfail")
def ocrfail(e):
    print("text (T) when tesseract cannot start, or finds nothing:")
    stub = os.path.join(e.dir, "badocr")
    os.makedirs(stub, exist_ok=True)
    path = e.env["PATH"]

    def logtext():
        try:
            return open(e.log).read()
        except OSError:                      # one-shot runs: no log before the first snip
            return ""
    subprocess.run([PY, SNIP, "--set", "ocr_langs", "eng"], env=e.env, capture_output=True)
    e.env["PATH"] = stub + ":" + path
    try:
        # found on PATH, exec fails (FailedToStart: no finished() follows) / runs, prints nothing
        for label, script, logged in (("cannot start", "#!/nonexistent/interpreter\n", "tesseract failed to start"),
                                      ("finds no text", "#!/bin/sh\ncat >/dev/null\n", "no text")):
            with open(os.path.join(stub, "tesseract"), "w") as f:
                f.write(script)
            os.chmod(os.path.join(stub, "tesseract"), 0o755)
            if not STANDALONE:
                stop_daemon(e)
                e.start_daemon()             # the daemon finds the stand-in first
            mark = len(logtext())
            p = e.shortcut()
            e.wait_overlay()
            e.x("key", "t")
            time.sleep(0.2)
            drag(e, 600, 600, 1200, 900)
            t0 = time.time()
            while time.time() - t0 < 5 and logged not in logtext()[mark:]:
                time.sleep(0.1)
            check(f"tesseract {label}: logged", logged in logtext()[mark:], logtext()[mark:][-300:])
            check("  its note shows", e.wait_overlay(1.0) is not None)
            if STANDALONE:
                try:
                    rc = p.wait(6)
                except subprocess.TimeoutExpired:
                    rc = None
                check("  the one-shot snip ends after the note (no wait for ever)", rc == 0, f"rc {rc}")
            else:
                import json
                time.sleep(2)
                st = subprocess.run([PY, SNIP, "--status"], env=e.env, capture_output=True, text=True).stdout
                try:
                    st = json.loads(st)
                except ValueError:
                    st = {}
                check("  the daemon's snip is over (note gone, nothing open)", e.wait_gone(3)
                      and st.get("overlay_open") is False, str(st)[:200])
                e.x("key", "Print")
                check("  the next Print opens the overlay", e.wait_overlay() is not None)
                e.x("key", "Escape"); e.wait_gone()
    finally:
        e.env["PATH"] = path
        subprocess.run([PY, SNIP, "--set", "ocr_langs", "auto"], env=e.env, capture_output=True)
        if not STANDALONE:
            stop_daemon(e)
            e.start_daemon()


def overlay_geometry(e):
    wins = subprocess.run([XDOTOOL, "search", "--onlyvisible", "--class", "snip"], env=e.env,
                          capture_output=True, text=True).stdout.split()
    if not wins:
        return None
    out = subprocess.run([XDOTOOL, "getwindowgeometry", "--shell", wins[-1]], env=e.env,
                         capture_output=True, text=True).stdout
    v = dict(line.split("=", 1) for line in out.split() if "=" in line)
    return tuple(int(v.get(k, -1)) for k in ("X", "Y", "WIDTH", "HEIGHT"))


@scenario("mixed")
def mixed(e):
    print("two monitors at different scales (left 1920x1080 at 100 %, right 1920x2160 primary):")
    mon = e.spawn([PY, "-c", MONITORS, "LEFT:1920x1080+0+0:out", "RIGHT:1920x2160+1920+0:p"],
                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    check("(two test monitors)", mon.stdout.readline().strip() == "ready")
    time.sleep(0.5)
    base = {k: v for k, v in e.env.items() if k not in ("QT_SCALE_FACTOR", "QT_SCREEN_SCALE_FACTORS")}
    try:
        for label, extra in (("left 100 %, right 200 %", {"QT_SCREEN_SCALE_FACTORS": "LEFT=1;RIGHT=2"}),
                             ("left 200 %, right 100 %", {"QT_SCREEN_SCALE_FACTORS": "LEFT=2;RIGHT=1"}),
                             ("both 200 % (QT_SCALE_FACTOR)", {"QT_SCALE_FACTOR": "2"}),
                             ("left 150 %, right 200 %", {"QT_SCREEN_SCALE_FACTORS": "LEFT=1.5;RIGHT=2"})):
            env = dict(base, SNIP_NO_DAEMON="1", SNIP_LAUNCHER="shortcut", **extra)
            e.nerr = getattr(e, "nerr", 0) + 1
            err = open(os.path.join(e.dir, f"stderr-{e.nerr:03d}.txt"), "w")
            for what in ("drag", "middle"):
                before = e.files()
                p = subprocess.Popen([PY, SNIP], env=env, stdout=subprocess.DEVNULL, stderr=err)
                e.procs.append(p)
                if e.wait_overlay(5) is None:
                    check(f"{label}: overlay", False, "never appeared")
                    p.kill()
                    continue
                time.sleep(0.4)
                if what == "drag":
                    g = overlay_geometry(e)
                    check(f"{label}: the overlay covers the whole desktop in real pixels", g == (0, 0, 3840, 2160), str(g))
                    # across both monitors: from the left one (100 %) into the right one
                    drag(e, 700, 300, 3100, 1700)
                    expect_snip(e, before, (700, 300, 3100, 1700), f"{label}: a drag across both monitors is exact")
                else:
                    e.x("mousemove", 2500, 1500, "click", 2)
                    expect_snip(e, before, (0, 0, 3839, 2159), f"{label}: middle-click = the whole desktop")
                e.wait_gone()
                e.take_clipboard()           # the one-shot holds the clipboard: let it go
                try:
                    p.wait(5)
                except subprocess.TimeoutExpired:
                    p.kill()
            err.close()
        # window mode under mixed scales: the hovered window's real rectangle
        env = dict(base, SNIP_NO_DAEMON="1", SNIP_LAUNCHER="shortcut", QT_SCREEN_SCALE_FACTORS="LEFT=1;RIGHT=2")
        app = app_window(e, 2200, 400, 1000, 600, "#ffffff", "")
        before = e.files()
        p = subprocess.Popen([PY, SNIP], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        e.procs.append(p)
        e.wait_overlay(5)
        time.sleep(0.3)
        e.x("key", "w")
        time.sleep(0.2)
        e.x("mousemove", 2600, 700)
        time.sleep(0.2)
        e.x("click", 1)
        expect_window(e, before, 1000, 600, "#ffffff", "mixed scales, W: the window on the 200 % monitor exactly")
        e.wait_gone()
        e.take_clipboard()
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
        app.kill()
        # snip --full under mixed scales: real physical monitor pixels
        for label, extra in (("left 100 %, right 200 %", {"QT_SCREEN_SCALE_FACTORS": "LEFT=1;RIGHT=2"}),
                             ("left 200 %, right 100 %", {"QT_SCREEN_SCALE_FACTORS": "LEFT=2;RIGHT=1"}),
                             ("left 150 %, right 200 %", {"QT_SCREEN_SCALE_FACTORS": "LEFT=1.5;RIGHT=2"})):
            fenv = dict(base, SNIP_NO_DAEMON="1", **extra)
            for mname, exp_sz, exp_c in (
                ("LEFT", (1920, 1080), (0, 0, 1919, 1079)),
                ("RIGHT", (1920, 2160), (1920, 0, 3839, 2159)),
            ):
                fout = os.path.join(e.dir, f"mixed-full-{mname}.png")
                if os.path.exists(fout):
                    os.remove(fout)
                r = subprocess.run([PY, SNIP, "--full", "--monitor", mname, "--output", fout],
                                   env=fenv, capture_output=True, text=True, timeout=15)
                dec = subprocess.run([PY, "-c", DECODE, fout], env=dict(e.env, QT_QPA_PLATFORM="offscreen"),
                                     capture_output=True, text=True)
                vals = tuple(map(int, dec.stdout.split())) if dec.returncode == 0 else ()
                check(f"{label}: --full --monitor {mname} exact physical pixels",
                      r.returncode == 0 and len(vals) == 6 and tuple(vals[:2]) == exp_sz and tuple(vals[2:]) == exp_c,
                      f"rc={r.returncode} vals={vals} err={r.stderr.strip()}")
    finally:
        mon.stdin.close()
        gone = mon.stdout.readline().strip()
        mon.wait(5)
        mons = subprocess.run(["xrandr", "--listmonitors"], env=e.env, capture_output=True, text=True).stdout
        check("(test monitors removed again: one monitor)", gone == "gone" and mons.startswith("Monitors: 1"), mons)
        time.sleep(0.5)
        # fresh Qt programs for the scenarios after this (the test picture, the daemon: they saw
        # the test monitors come and go)
        e.pattern()
        if not STANDALONE:
            stop_daemon(e)
            e.start_daemon()


QTPOPUP = r"""
import sys
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPainter, QColor
from PyQt6.QtWidgets import QApplication, QWidget
app = QApplication(sys.argv)
class P(QWidget):                      # like the Action Center / Search panel: a Qt popup that
    def paintEvent(self, e):           # holds keyboard + mouse and stays open on key presses
        QPainter(self).fillRect(self.rect(), QColor("#7733cc"))
    def keyPressEvent(self, e):
        print("key", e.key(), flush=True)
w = P(None, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
w.setGeometry(2400, 300, 900, 1200); w.show(); print("up", flush=True); app.exec()
"""


def tap(e, key):
    """A key tap of human length (held 50 ms): a 6 ms key poll must not miss it."""
    keys.hold(key); time.sleep(0.05); keys.release(key)


@scenario("popupkeys")
def popupkeys(e):
    print("overlay keys while a popup panel holds the keyboard (Action Center, Search, start menu):")
    def popup():
        p = e.spawn([PY, "-c", QTPOPUP], stdout=subprocess.PIPE, env_extra={"QT_SCALE_FACTOR": "1"})
        p.stdout.readline()
        time.sleep(0.4)
        return p
    pop = popup()
    e.x("key", "Print")
    check("overlay appears over the panel", e.wait_overlay() is not None)
    time.sleep(0.3)
    tap(e, "Escape")
    check("Esc cancels the overlay although the panel holds the keyboard", e.wait_gone(2))
    pop.kill(); pop.wait()
    pop = popup()
    before = e.files()
    e.x("key", "Print"); e.wait_overlay(); time.sleep(0.2)
    tap(e, "w")
    e.x("mousemove", 2800, 800); time.sleep(0.3)
    e.x("mousedown", 1); time.sleep(0.05); e.x("mouseup", 1)
    expect_window(e, before, 900, 1200, "#7733cc", "W + click snips exactly the panel")
    if not e.wait_gone(2):
        tap(e, "Escape"); e.wait_gone()
    pop.kill(); pop.wait()
    pop = popup()
    e.x("key", "Print"); e.wait_overlay(); time.sleep(0.2)
    tap(e, "3")
    time.sleep(0.5)
    check("3 starts the delay although the panel holds the keyboard", big_overlays(e) == 0 and e.overlays() >= 1)
    t0 = time.time()
    while time.time() - t0 < 6 and big_overlays(e) == 0:
        time.sleep(0.05)
    check("  and the overlay comes back", big_overlays(e) == 1)
    tap(e, "Escape"); e.wait_gone()
    pop.kill(); pop.wait()
    # Ukrainian layout: W and T are found by key position
    keys.layouts("us,ua"); keys.group(1)       # Ukrainian active
    time.sleep(0.3)
    app = app_window(e, 900, 500, 1200, 700, "#33aa77")
    before = e.files()
    e.x("key", "Print"); e.wait_overlay(); time.sleep(0.2)
    tap(e, "w")                                # by position: the physical W key (Cyrillic tse here)
    e.x("mousemove", 1300, 800); time.sleep(0.3)
    e.x("click", 1)
    expect_window(e, before, 1200, 700, "#33aa77", "Ukrainian layout: the W key still switches to window mode")
    if not e.wait_gone(2):
        tap(e, "Escape"); e.wait_gone()
    keys.group(0); keys.layouts("us")
    app.kill()


@scenario("settings")
def settings(e):
    """--status / --get / --set (hook round 2026-11-14), daemon running and not."""
    import json
    print("settings file and --status / --get / --set:")
    def cli(*a):
        return subprocess.run([PY, SNIP, *a], env=e.env, capture_output=True, text=True, timeout=5)
    t0 = time.time(); r = cli("--status"); dt = time.time() - t0
    try:
        st = json.loads(r.stdout)
    except ValueError:
        st = {}
    running = not STANDALONE
    check("--status is JSON and fast", r.returncode == 0 and bool(st) and dt < 1, f"{dt:.2f} s")
    check("  says whether the daemon runs", st.get("running") == running, f"{st.get('running')}")
    check("  shows today's defaults", st.get("settings", {}).get("file_prefix") == "Snip"
          and st.get("settings", {}).get("marker_width") == 4 and st.get("settings", {}).get("default_delay") == 0
          and st.get("settings", {}).get("long_delay") == 9)
    check("  writes nothing", not os.path.exists(e.env["SNIP_CONFIG"]))
    for args, label in ((("--set", "marker_width", "99"), "out of range"), (("--set", "nope", "1"), "unknown key"),
                        (("--set", "save_dir", "/etc"), "save_dir outside home"),
                        (("--set", "file_prefix", "../x"), "prefix with a slash"),
                        (("--set", "ocr_langs", "eng;rm"), "OCR languages with junk"),
                        (("--get", "nope"), "--get unknown key")):
        r = cli(*args)
        check(f"refused: {label}", r.returncode != 0 and r.stderr.strip() and not r.stdout.strip(), r.stderr.strip()[:60])
    check("  nothing saved after refusals", not os.path.exists(e.env["SNIP_CONFIG"]))
    r = cli("--set", "file_prefix=Test")
    check("--set KEY=VALUE", r.returncode == 0 and cli("--get", "file_prefix").stdout.strip() == '"Test"'
          and cli("--get", "marker_width").stdout.strip() == "4")
    if running:
        check("  the daemon got a reload", "settings reloaded" in open(e.log).read())
    before = e.files()
    e.x("key", "Print"); e.wait_overlay(); drag(e, 200, 200, 400, 300)
    t0 = time.time()
    while time.time() - t0 < 3 and len(e.files()) == len(before):
        time.sleep(0.05)
    new = [f for f in e.files() if f not in before]
    check("  next snip uses the new prefix", len(new) == 1 and new[0].startswith("Test_"), f"{new}")
    e.wait_gone(); e.take_clipboard()
    cli("--set", "default_delay", "2")
    e.x("key", "Print")
    t0 = time.time(); time.sleep(0.8)
    early = big_overlays(e)
    while time.time() - t0 < 6 and big_overlays(e) == 0:
        time.sleep(0.05)
    dt = time.time() - t0
    check("default_delay 2: overlay only after ~2 s", early == 0 and 1.8 < dt < 3.5, f"{dt:.1f} s")
    tap(e, "Escape"); e.wait_gone()
    cli("--set", "default_delay", "0"); cli("--set", "long_delay", "1")
    time.sleep(0.2)
    e.x("key", "Print"); e.wait_overlay(); time.sleep(0.2)
    tap(e, "9"); t0 = time.time(); time.sleep(0.3)
    while time.time() - t0 < 6 and big_overlays(e) == 0:
        time.sleep(0.05)
    dt = time.time() - t0
    check("long_delay 1: key 9 waits ~1 s", 0.8 < dt < 2.5, f"{dt:.1f} s")
    tap(e, "Escape"); e.wait_gone()
    for k in ("file_prefix", "long_delay"):
        cli("--set", k, {"file_prefix": "Snip", "long_delay": "9"}[k])
    data = json.load(open(e.env["SNIP_CONFIG"]))
    check("back to defaults: the file holds nothing", data == {}, f"{data}")
    if running:            # snip --restart (nfua_common.restart, the harness's test mode: no systemd)
        e.x("key", "Print"); e.wait_overlay()
        r = cli("--restart")
        check("--restart refused while an overlay is open", r.returncode == 1 and "open" in r.stderr, r.stderr.strip()[:60])
        tap(e, "Escape"); e.wait_gone()
        old = daemon_pid(e)
        r = subprocess.run([PY, SNIP, "--restart"], env=e.env, capture_output=True, text=True, timeout=30)
        new = daemon_pid(e)
        st = json.loads(cli("--status").stdout or "{}")
        calls = [json.loads(l) for l in open(_restart_file())] \
            if os.path.exists(_restart_file()) else []
        check("--restart: old daemon quit, a new one answers", r.returncode == 0 and old and new and new != old
              and st.get("running") is True and st.get("pid") == new, f"{r.returncode} {old}->{new} {r.stderr.strip()[:60]}")
        starts = [c for c in calls if c.get("op") == "start"]
        check("  as the fixed unit nfua-snip, 'Screenshot tool (Print, Win+Shift+S)'",
              starts and all(c.get("unit") == "nfua-snip" and c.get("description") == "Screenshot tool (Print, Win+Shift+S)"
                             and c.get("fixed") for c in starts), f"{starts}")
        check("  the old unit snip-daemon is stopped", any(c.get("op") == "stop" and c.get("unit") == "snip-daemon"
                                                          for c in calls), f"{[c for c in calls if c.get('op') == 'stop']}")
        check("  no number in any started unit", not any(any(ch.isdigit() for ch in c.get("unit", "")) for c in starts))
        def claude_vars(pid):
            try:
                raw = open(f"/proc/{pid}/environ", "rb").read().split(b"\0")
            except (OSError, TypeError):
                return None
            return [kv.split(b"=")[0].decode() for kv in raw
                    if kv.startswith((b"CLAUDE", b"ANTIGRAVITY_", b"AGY_"))]
        # from an agent session: CLAUDE*/ANTIGRAVITY_*/AGY_* in the caller's environment must not reach the new daemon
        claude = dict(e.env, CLAUDECODE="1", CLAUDE_CODE_ENTRYPOINT="test", CLAUDE_TEST_MARK="x",
                      ANTIGRAVITY_AGENT="1", AGY_TOKEN="test")
        old = daemon_pid(e)
        r = subprocess.run([PY, SNIP, "--restart"], env=claude, capture_output=True, text=True, timeout=30)
        new = daemon_pid(e)
        check("--restart from an agent session: a new daemon", r.returncode == 0 and new and new != old,
              f"{r.returncode} {old}->{new} {(r.stdout + r.stderr).strip()[:160]}")
        check("  without any CLAUDE*/ANTIGRAVITY_*/AGY_* variable", claude_vars(new) == [], f"{claude_vars(new)}")
        check("  environment taken from the running daemon", "the running daemon" in r.stdout, r.stdout.strip()[:160])
        # a daemon that itself carries ANTIGRAVITY_* (started by hand from an agent session) is not copied
        stop_daemon(e)
        e.daemon = e.spawn([PY, SNIP, "--daemon"], env_extra={"CLAUDE_TEST_MARK": "x", "ANTIGRAVITY_AGENT": "1", "AGY_X": "1"})
        t0 = time.time()
        while time.time() - t0 < 5 and (daemon_pid(e) is None or not cli("--status").stdout.count('"running": true')):
            time.sleep(0.1)
        old = daemon_pid(e)
        check("  (stand-in: a daemon that carries agent vars)",
              set(claude_vars(old) or []) == {"CLAUDE_TEST_MARK", "ANTIGRAVITY_AGENT", "AGY_X"}, f"{claude_vars(old)}")
        r = subprocess.run([PY, SNIP, "--restart"], env=claude, capture_output=True, text=True, timeout=30)
        new = daemon_pid(e)
        check("--restart of a daemon with CLAUDE* in it: a clean new one", r.returncode == 0 and new and new != old
              and claude_vars(old) is None and claude_vars(new) == [], f"{r.returncode} {old}->{new} {claude_vars(new)} {(r.stdout + r.stderr).strip()[:160]}")
        check("  not from that daemon", "the running daemon" not in r.stdout, r.stdout.strip()[:160])
        before = e.files()
        e.x("key", "Print"); e.wait_overlay(); drag(e, 200, 200, 400, 300)
        t0 = time.time()
        while time.time() - t0 < 3 and len(e.files()) == len(before):
            time.sleep(0.05)
        check("  and takes the watcher's next Print", len(e.files()) == len(before) + 1)
        # snip --start-daemon (autostart): starts the unit only when no daemon answers
        rec = _restart_file()
        if rec:
            open(rec, "w").close()
        old = daemon_pid(e)
        r = subprocess.run([PY, SNIP, "--start-daemon"], env=claude, capture_output=True, text=True, timeout=30)
        calls = [json.loads(l) for l in open(rec)] if rec and os.path.exists(rec) else []
        check("--start-daemon with a daemon running: nothing started", r.returncode == 0 and "already running" in r.stdout
              and daemon_pid(e) == old and not [c for c in calls if c.get("op") == "start"], f"{r.stdout.strip()[:80]} {calls}")
        stop_daemon(e)
        r = subprocess.run([PY, SNIP, "--start-daemon"], env=claude, capture_output=True, text=True, timeout=30)
        new = daemon_pid(e)
        calls = [json.loads(l) for l in open(rec)] if rec and os.path.exists(rec) else []
        starts = [c for c in calls if c.get("op") == "start"]
        check("--start-daemon without one: the unit nfua-snip, a daemon answers", r.returncode == 0 and new
              and len(starts) == 1 and starts[0].get("unit") == "nfua-snip"
              and starts[0].get("description") == "Screenshot tool (Print, Win+Shift+S)",
              f"{r.returncode} {new} {(r.stdout + r.stderr).strip()[:160]} {starts}")
        check("  without any agent variable (caller was an agent session)", claude_vars(new) == [], f"{claude_vars(new)}")
        check("  the old unit snip-daemon is stopped first", any(c.get("op") == "stop" and c.get("unit") == "snip-daemon"
                                                                for c in calls))
        e.wait_gone(); e.take_clipboard()
        stop_daemon(e)
        st = json.loads(cli("--status").stdout or "{}")
        check("--status with no daemon: running false", st.get("running") is False)
        restart_daemon(e)


def crash_report(e):
    """faulthandler / tracebacks in any stderr, and core dumps of our processes."""
    bad = []
    for n in sorted(os.listdir(e.dir)):
        if n.startswith("stderr-"):
            t = open(os.path.join(e.dir, n), errors="replace").read()
            for key in ("Fatal Python error", "Traceback", "Segmentation fault", "Warning:"):
                if key in t:
                    bad.append(f"{n}: {key}: " + t[t.index(key):t.index(key) + 160].replace("\n", " | "))
                    break
    check("no tracebacks / faulthandler dumps / dev-mode warnings in stderr", not bad, "; ".join(bad)[:900])
    r = subprocess.run(["coredumpctl", "list", "--no-pager", "--no-legend", "--since",
                        time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(T_START - 1))],
                       capture_output=True, text=True)
    cores = []
    for line in r.stdout.splitlines():
        pid = line.split()[4] if len(line.split()) > 4 else ""
        info = subprocess.run(["coredumpctl", "info", pid, "--no-pager"], capture_output=True, text=True).stdout
        if SNIP in info or "snip-print-watch" in info or e.dir in info:
            cores.append(pid)
    check("no core dumps from snip / watcher / Paint started here", not cores, f"pids {cores}")
    log = open(e.log).read() if os.path.exists(e.log) else ""
    check("no 'crash:' entries in snip.log", "crash:" not in log,
          log[log.find("crash:"):log.find("crash:") + 300] if "crash:" in log else "")


FAKE_XRANDR = """#!/bin/sh
# stand-in xrandr for the --full test: two 1920x2160 monitors side by side over the 3840x2160 screen
[ "$1" = --listmonitors ] || exit 1
echo "Monitors: 2"
echo " 0: +*LEFT-1 1920/350x2160/390+0+0  LEFT-1"
echo " 1: +RIGHT-1 1920/350x2160/390+1920+0  RIGHT-1"
"""

CLIP_FORMATS = ("import sys\nfrom PyQt6.QtGui import QGuiApplication\n"
                "a=QGuiApplication(sys.argv);m=a.clipboard().mimeData();sys.stdout.write(' '.join(m.formats() if m else []))")


@scenario("full")
def full(e):
    """snip --full [--at X,Y | --monitor NAME] --output FILE (the overlay's Alt+F1)."""
    print("snip --full on two stand-in monitors (LEFT-1 0..1919, RIGHT-1 1920..3839):")
    fake = os.path.join(e.dir, "fakebin")
    os.makedirs(fake, exist_ok=True)
    with open(os.path.join(fake, "xrandr"), "w") as f:
        f.write(FAKE_XRANDR)
    os.chmod(os.path.join(fake, "xrandr"), 0o755)
    plain = e.env
    env = dict(e.env, PATH=fake + ":" + e.env["PATH"])
    if not STANDALONE:                  # the daemon reads the monitors itself: give it the stand-in too
        stop_daemon(e)
        e.env = env
        e.start_daemon()
    try:
        _full(e, env, plain)
    finally:
        if not STANDALONE:
            stop_daemon(e)
            e.env = plain
            e.start_daemon()


def _full(e, env, plain):
    shots = os.path.join(e.dir, "fullcmd")     # not "full": hammer uses that folder
    LEFT, RIGHT = (0, 0, 1919, 2159), (1920, 0, 3839, 2159)

    def run(*a, environ=None):
        t0 = time.time()
        r = subprocess.run([PY, SNIP, *a], env=environ or env, capture_output=True, text=True, timeout=30)
        return r, time.time() - t0

    def corners(path):
        r = subprocess.run([PY, "-c", DECODE, path], env=dict(e.env, QT_QPA_PLATFORM="offscreen"),
                           capture_output=True, text=True)
        v = tuple(map(int, r.stdout.split()))
        return v[2:] if len(v) == 6 and v[:2] == (1920, 2160) else v

    h = subprocess.run([PY, SNIP, "--help"], env=env, capture_output=True, text=True, timeout=10)
    check("--help lists --full", h.returncode == 0 and "--full" in h.stdout and "--output" in h.stdout, h.stdout[:80])
    e.take_clipboard()
    log_before = os.path.getsize(e.log) if os.path.exists(e.log) else 0
    before = e.files()
    out = os.path.join(shots, "new", "deeper", "right.png")
    r, dt = run("--full", "--at", "2500,100", "--output", out)
    check("--at 2500,100: exit 0, prints the path", r.returncode == 0 and r.stdout.strip() == out and not r.stderr,
          f"rc {r.returncode} {dt:.2f} s {r.stdout.strip()} {r.stderr.strip()[:200]}")
    check("  the right monitor, every pixel (folders made)", os.path.exists(out) and corners(out) == RIGHT,
          os.path.exists(out) and corners(out))
    check("  no temporary file left", os.path.isdir(os.path.dirname(out)) and sorted(os.listdir(os.path.dirname(out))) == ["right.png"],
          os.listdir(os.path.dirname(out)) if os.path.isdir(os.path.dirname(out)) else "")
    check("  no overlay", e.overlays() == 0)
    check("  nothing in Screenshots (SNIP_DIR)", e.files() == before, e.files())
    fmts = subprocess.run([PY, "-c", CLIP_FORMATS], env=e.env, capture_output=True, text=True).stdout
    check("  nothing on the clipboard", "image" not in fmts, fmts)
    if not STANDALONE:
        check("  the daemon is still the same one", daemon_pid(e) == e.daemon.pid)
    with open(e.log) as f:
        f.seek(log_before)
        new_log = f.read()
    if STANDALONE:
        check("  one-shot (no daemon), no daemon started", "start (--full)" in new_log and daemon_pid(e) is None,
              new_log.strip()[-200:])
    else:
        check("  served by the daemon (no one-shot start)", "full: RIGHT-1" in new_log and "start (--full)" not in new_log
              and dt < 3, f"{dt:.2f} s")

    r, _ = run("--full", "--at", "100,2000", "--output", os.path.join(shots, "left.png"))
    check("--at 100,2000: the left monitor", r.returncode == 0 and corners(os.path.join(shots, "left.png")) == LEFT,
          r.stderr.strip())
    r, _ = run("--full", "--at=1920,0", "--output=" + os.path.join(shots, "edge.png"))
    check("--at=1920,0 (first pixel of the right one)", r.returncode == 0 and corners(os.path.join(shots, "edge.png")) == RIGHT,
          r.stderr.strip())
    r, _ = run("--full", "--at", "9000,-50", "--output", os.path.join(shots, "far.png"))
    check("--at outside every monitor: the nearest (right)", r.returncode == 0 and corners(os.path.join(shots, "far.png")) == RIGHT,
          r.stderr.strip())
    r, _ = run("--full", "--monitor", "LEFT-1", "--output", os.path.join(shots, "named.png"))
    check("--monitor LEFT-1", r.returncode == 0 and corners(os.path.join(shots, "named.png")) == LEFT, r.stderr.strip())
    e.x("mousemove", 3000, 500)
    r, _ = run("--full", "--output", os.path.join(shots, "pointer.png"))
    check("no --at: the monitor under the pointer (right)", r.returncode == 0
          and corners(os.path.join(shots, "pointer.png")) == RIGHT, r.stderr.strip())
    e.x("mousemove", 400, 400)
    r, _ = run("--full", "--output", os.path.join(shots, "pointer2.png"))
    check("  pointer moved left: the left one", r.returncode == 0 and corners(os.path.join(shots, "pointer2.png")) == LEFT,
          r.stderr.strip())
    # the old file is replaced whole
    r, _ = run("--full", "--at", "100,100", "--output", out)
    check("an existing FILE is replaced", r.returncode == 0 and corners(out) == LEFT, r.stderr.strip())
    r, _ = run("--full", "--output", os.path.join(shots, "one.png"), environ=dict(plain, SNIP_NO_DAEMON="1"))
    check("one monitor (real xrandr on Xvfb): the whole screen", r.returncode == 0
          and corners(os.path.join(shots, "one.png"))[:2] == (3840, 2160), r.stderr.strip())

    # while a menu holds the keyboard and pointer (a full-screen game does the same)
    m = e.spawn([PY, "-c", POPUP], stdout=subprocess.PIPE, env_extra={"QT_SCALE_FACTOR": "1"})
    m.stdout.readline()
    time.sleep(0.3)
    gp = os.path.join(shots, "grabbed.png")
    r, dt = run("--full", "--at", "2000,10", "--output", gp)
    check("works while another app grabs keyboard + pointer", r.returncode == 0 and os.path.exists(gp), f"{dt:.2f} s {r.stderr.strip()}")
    check("  and the menu stays open", m.poll() is None)
    m.terminate()
    m.wait(5)

    print("  failures (one line on stderr, exit 1; usage exit 2):")
    def fails(label, args, code=1, environ=None):
        r, _ = run(*args, environ=environ)
        lines = [l for l in r.stderr.splitlines() if l.strip()]
        check(label, r.returncode == code and len(lines) == 1 and lines[0].startswith("snip: "),
              f"rc {r.returncode} {r.stderr.strip()[:300]}")
    os.makedirs(os.path.join(shots, "ro"), mode=0o500)
    fails("unwritable folder", ["--full", "--output", os.path.join(shots, "ro", "x.png")])
    check("  no file, no temporary file", os.listdir(os.path.join(shots, "ro")) == [])
    fails("FILE is a folder", ["--full", "--output", shots])
    fails("unknown --monitor", ["--full", "--monitor", "HDMI-9", "--output", os.path.join(shots, "u.png")])
    fails("no display", ["--full", "--output", os.path.join(shots, "nd.png")],
          environ=dict(env, DISPLAY="", SNIP_NO_DAEMON="1"))
    fails("no --output", ["--full"], code=2)
    fails("bad --at", ["--full", "--at", "12x4", "--output", os.path.join(shots, "b.png")], code=2)
    check("  none of those wrote a file", not any(os.path.exists(os.path.join(shots, n)) for n in ("u.png", "nd.png", "b.png")))


def harness():
    """Re-run this script on the library's hidden harness (nfua_common) (private Xvfb, private
    D-Bus with its own runtime folder, throwaway HOME; everything ended even on a
    timeout or kill). Inside it NFUA_HIDDEN_DISPLAY is set."""
    if os.environ.get("NFUA_HIDDEN_DISPLAY") or os.environ.get("W10_HIDDEN_DISPLAY"):
        return
    os.execv(sys.executable, [sys.executable, os.path.join(LIB, "nfua_common", "testing", "hidden.py"),
                              "--app", "snip", "--no-wm", "--scale", "0", "--dpi", "192", "--timeout", "2400",
                              *(["--keep"] if KEEP else []), "--",
                              sys.executable, os.path.abspath(__file__), *sys.argv[1:]])


@scenario("theme")
def theme_mode(e):
    """Dark / light (theme-mode.md): the editor follows the app mode, live; overlays stay dark."""
    import json
    from nfua_common import theme
    print("dark / light mode: the editor window follows the app mode:")
    shots = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shots")
    os.makedirs(shots, exist_ok=True)
    grab_code = ("import sys\nfrom PyQt6.QtGui import QGuiApplication\n"
                 "a=QGuiApplication(sys.argv);s=a.primaryScreen();g=s.grabWindow(0)\n"
                 "x,y,w,h=map(int,sys.argv[2:6]);g.copy(x,y,w,h).save(sys.argv[1])\n"
                 "i=g.copy(x,y,w,h).toImage();print(len({i.pixel(px,py) for px in range(0,i.width(),7) for py in range(0,i.height(),7)}))")

    def status():
        r = subprocess.run([PY, SNIP, "--status"], env=e.env, capture_output=True, text=True, timeout=5)
        try:
            return json.loads(r.stdout)
        except ValueError:
            return {}

    def restart(extra):
        if e.daemon and e.daemon.poll() is None:
            e.daemon.terminate()
            e.daemon.wait(3)
        e.env.update(extra)
        e.start_daemon()

    def open_editor():
        e.x("key", "Print"); e.wait_overlay()
        e.x("mousemove", 1000, 800, "mousedown", 3, "mousemove", 1300, 1000,
            "mousemove", 1599, 1199, "mouseup", 3)
        time.sleep(1.0)
        geo = subprocess.run([XDOTOOL, "search", "--onlyvisible", "--class", "snip",
                              "getwindowgeometry", "--shell", "%@"],
                             env=e.env, capture_output=True, text=True).stdout
        v = dict(l.split("=") for l in geo.split() if "=" in l)
        return [int(v.get(k, 0)) for k in ("X", "Y", "WIDTH", "HEIGHT")]

    def shot(name, geo):
        path = os.path.join(shots, name)
        n = subprocess.run([PY, "-c", grab_code, path, *map(str, geo)], env=e.env,
                           capture_output=True, text=True).stdout.strip()
        return path, int(n or 0)

    def contrast_ok(t, label):
        ok = (theme.contrast(t.get("text", "#000"), t.get("window", "#000")) >= 4.5
              and theme.contrast(t.get("button_text", "#000"), t.get("button", "#000")) >= 4.5)
        check(label, ok, f"{t}")

    if STANDALONE:
        print("  (daemon mode only)")
        return
    saved = {k: e.env.get(k) for k in ("NFUA_SHELL_THEME", "NFUA_SHELL_THEME_FILE")}
    st = status()
    check("pinned dark: --status says theme dark, apps",
          st.get("theme") == "dark" and st.get("theme_which") == "apps" and "theme_wanted" not in st, f"{st.get('theme')}")
    geo = open_editor()
    t = status().get("editor_theme", {})
    check("dark editor: dark window, canvas #505050 as before",
          t.get("mode") == "dark" and t.get("canvas") == "#505050" and theme.contrast(t.get("window", "#fff"), "#ffffff") > 4.5, f"{t}")
    contrast_ok(t, "dark editor: text and buttons readable (contrast >= 4.5)")
    path, n = shot("editor-dark.png", geo)
    check("dark editor screenshot is a real picture", n > 3, f"{n} colours, {path}")
    e.x("key", "Escape"); e.wait_gone(3)

    restart({"NFUA_SHELL_THEME": "light"})
    st = status()
    check("NFUA_SHELL_THEME=light: --status says theme light", st.get("theme") == "light", f"{st.get('theme')}")
    geo = open_editor()
    t = status().get("editor_theme", {})
    check("light editor: light window and canvas",
          t.get("mode") == "light" and theme.contrast(t.get("window", "#000"), "#000000") > 10
          and t.get("canvas") == "#d4d4d4", f"{t}")
    contrast_ok(t, "light editor: text and buttons readable (contrast >= 4.5)")
    path, n = shot("editor-light.png", geo)
    check("light editor screenshot is a real picture", n > 3, f"{n} colours, {path}")
    e.x("key", "Escape"); e.wait_gone(3)
    e.x("key", "Print"); e.wait_overlay()
    ov = shot("overlay-light-mode.png", (0, 0, 400, 300))
    e.x("key", "Escape"); e.wait_gone(3)
    print(f"  (overlay in light mode, stays dark: {ov[0]})")

    tf = os.path.join(e.dir, "theme-test", "theme.json")
    os.makedirs(os.path.dirname(tf), exist_ok=True)
    with open(tf, "w") as f:
        json.dump({"apps": "dark", "shell": "dark"}, f)
    restart({"NFUA_SHELL_THEME": "", "NFUA_SHELL_THEME_FILE": tf})
    geo = open_editor()
    m0 = status().get("editor_theme", {}).get("mode")
    e.x("mousemove", geo[0] + 120, geo[1] + 350, "mousedown", 1)
    for k in range(1, 8):
        e.x("mousemove", geo[0] + 120 + k * 40, geo[1] + 350)
    e.x("mouseup", 1)
    time.sleep(0.8)
    with open(tf + ".tmp", "w") as f:
        json.dump({"apps": "light", "shell": "dark"}, f)
    os.replace(tf + ".tmp", tf)
    time.sleep(0.8)
    st = status()
    t = st.get("editor_theme", {})
    check("theme file -> light while the editor is open: it changes at once",
          m0 == "dark" and t.get("mode") == "light" and t.get("canvas") == "#d4d4d4", f"{m0} -> {t}")
    check("  and stays open (state kept)", st.get("editor_open") is True and e.overlays() >= 1)
    r = subprocess.run([PY, "-c", "import sys\nfrom PyQt6.QtGui import QGuiApplication, QImage\n"
                        "a=QGuiApplication(sys.argv);i=QImage.fromData(bytes(a.clipboard().mimeData().data('image/png')))\n"
                        "print(sum(1 for y in range(i.height()) for x in range(0,i.width(),3) if (lambda c:c.red()>200 and c.green()<60 and c.blue()<60)(i.pixelColor(x,y))))"],
                       env=e.env, capture_output=True, text=True).stdout.strip()
    check("  the stroke drawn before the switch is kept", r.isdigit() and int(r) > 20, r)
    with open(tf, "w") as f:
        json.dump({"apps": "dark", "shell": "light"}, f)
    time.sleep(0.8)
    check("file back to apps dark (shell light): the editor follows apps only",
          status().get("editor_theme", {}).get("mode") == "dark")
    e.x("key", "Escape"); e.wait_gone(3)
    for k, v in saved.items():
        if v is None:
            e.env.pop(k, None)
        else:
            e.env[k] = v
    restart({})


@scenario("color")
def color_picker(e):
    print("== color picker (M-123 #2)")
    def clip_text():
        r = subprocess.run([PY, "-c",
                            "import sys\nfrom PyQt6.QtGui import QGuiApplication\n"
                            "a=QGuiApplication(sys.argv);print(a.clipboard().text(),end='')"],
                           env=e.env, capture_output=True, text=True, timeout=10)
        return r.stdout

    def pat_hex(px, py):
        r = px & 0xFF
        g = py & 0xFF
        b = ((px >> 8) & 0xF) << 4 | ((py >> 8) & 0xF)
        return f"#{r:02X}{g:02X}{b:02X}", f"rgb({r}, {g}, {b})"

    before = e.files()
    p = subprocess.Popen([PY, SNIP, "--pick-color"], env=e.env)
    check("--pick-color opens color picker overlay on hidden screen", e.wait_overlay(3) is not None)
    # Right-click toggles #RRGGBB -> rgb(...), then left-click copies rgb(...) at (420, 310)
    e.x("mousemove", 420, 310)
    time.sleep(0.08)
    e.x("click", 3)
    time.sleep(0.08)
    e.x("click", 1)
    check("overlay closes after picking color", e.wait_gone(3))
    time.sleep(0.2)
    _, want_rgb = pat_hex(420, 310)
    got = clip_text()
    check("right-click toggled format and left-click copied exact pixel rgb(...)", got == want_rgb, f"{got!r} != {want_rgb!r}")
    check("no screenshot PNG written when picking color", e.files() == before)
    p.poll()
    if p.returncode is None:
        e.take_clipboard()
        p.wait(5)

    # Also test C key from normal overlay copies #RRGGBB
    before = e.files()
    p2 = e.shortcut()
    check("overlay opens for C-key color picker", e.wait_overlay(3) is not None)
    tap(e, "c")
    time.sleep(0.1)
    e.x("mousemove", 512, 260)
    time.sleep(0.08)
    e.x("click", 1)
    check("C-key color picker closes after click", e.wait_gone(3))
    time.sleep(0.2)
    want_hex, _ = pat_hex(512, 260)
    got2 = clip_text()
    check("C-key color picker copied exact #RRGGBB pixel", got2 == want_hex, f"{got2!r} != {want_hex!r}")
    check("still no PNG written", e.files() == before)
    if p2 is not None:
        e.take_clipboard()
        p2.wait(5)


@scenario("bar")
def post_bar(e):
    import json
    print("== post-capture micro-bar (M-122 #6)")
    if STANDALONE:
        # Test --bar flag in standalone mode: saves PNG, copies to clipboard, shows micro-bar
        before = e.files()
        p = subprocess.Popen([PY, SNIP, "--bar"], env=e.env)
        check("--bar opens overlay in standalone", e.wait_overlay(3) is not None)
        drag(e, 200, 200, 360, 320)
        expect_snip(e, before, (200, 200, 360, 320), "--bar captures and saves immediately")
        e.wait_gone(3)
        time.sleep(0.2)
        e.take_clipboard()
        p.terminate()
        p.wait(5)
        return

    def cli(*args):
        return subprocess.run([PY, SNIP, *args], env=e.env, capture_output=True, text=True, timeout=15)

    r = cli("--set", "post_capture_bar", "true")
    check("--set post_capture_bar true succeeds", r.returncode == 0, r.stderr)
    before = e.files()
    e.x("key", "Print"); e.wait_overlay(3)
    drag(e, 220, 220, 420, 360)
    expect_snip(e, before, (220, 220, 420, 360), "capture saves PNG + clipboard immediately with micro-bar on")
    e.wait_gone(3)
    time.sleep(0.25)
    st = json.loads(cli("--status").stdout or "{}")
    check("daemon --status shows bar_open=true after capture", st.get("bar_open") is True, st)
    # Click 'Pin on screen' (leftmost button of the micro-bar, which is near bottom-right of 420,360)
    # Wait: test clicking the first button via Qt or check format_color unit logic + pin via status
    cli("--set", "post_capture_bar", "false")
    # Dismiss micro-bar by taking another normal snip (auto-dismiss or click close)
    time.sleep(0.2)
    e.x("key", "Print"); e.wait_overlay(3)
    e.x("key", "Escape"); e.wait_gone(3)


@scenario("lock")
def lock_guard(e):
    print("LockWatch cancels active overlay and refuses presses while locked:")
    if STANDALONE:
        print("  (skipped in --standalone)")
        return
    import json
    from nfua_common import instance as _inst
    sock = os.path.join(e.run, f"snip{e.display}.sock")
    t0 = time.monotonic()
    while time.monotonic() - t0 < 5:
        st = json.loads(_inst.ask(sock, "STATUS", timeout=2) or "{}")
        if (st.get("lockwatch") or {}).get("lock_screen_signal"):
            break
        time.sleep(0.05)
    check("lockwatch session-bus subscription ready",
          bool((json.loads(_inst.ask(sock, "STATUS", timeout=2) or "{}").get("lockwatch") or {}).get("lock_screen_signal")))
    e.x("key", "Print")
    check("overlay opens before lock", e.wait_overlay(3) is not None)
    subprocess.run(["gdbus", "emit", "--session", "--object-path", "/io/github/nfuaos/LockScreen",
                    "--signal", "io.github.nfuaos.LockScreen.Locking"], env=e.env, check=True)
    check("LockScreen.Locking immediately cancels active overlay", e.wait_gone(2))
    r_cmd = _inst.ask(sock, "snip test -", timeout=2)
    check("daemon refuses snip command while locked", r_cmd == "ERR locked", r_cmd)
    e.x("key", "Print")
    time.sleep(0.25)
    check("Print press while locked opens no overlay", e.overlays() == 0, e.overlays())
    stop_daemon(e)
    restart_daemon(e)


KBHOLD = r"""
import ctypes, ctypes.util, sys
x = ctypes.CDLL(ctypes.util.find_library("X11"))
x.XOpenDisplay.restype = ctypes.c_void_p; x.XOpenDisplay.argtypes = [ctypes.c_char_p]
x.XDefaultRootWindow.restype = ctypes.c_ulong; x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
x.XGrabKeyboard.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
x.XUngrabKeyboard.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
d = x.XOpenDisplay(None)
rc = x.XGrabKeyboard(d, x.XDefaultRootWindow(d), 0, 1, 1, 0)
x.XSync(d, 0)
print(rc, flush=True)
sys.stdin.read()
x.XUngrabKeyboard(d, 0); x.XSync(d, 0)
"""


@scenario("delaygrab")
def delay_grab(e):
    print("delayed snip while another client holds XGrabKeyboard (no auto-cancel after 1 s) + 9 delay key:")

    def log_tail(mark):
        return open(e.log).read()[mark:] if os.path.exists(e.log) else ""

    mark = len(open(e.log).read()) if os.path.exists(e.log) else 0
    e.x("key", "Print")
    check("overlay opens before delay", e.wait_overlay(3) is not None)
    tap(e, "3")
    time.sleep(0.4)
    check("3 starts countdown", big_overlays(e) == 0 and e.overlays() == 1)

    kb = e.spawn([PY, "-c", KBHOLD], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        rc = kb.stdout.readline().strip()
        check("other client acquired active XGrabKeyboard during countdown", rc == "0", repr(rc))
        t0 = time.monotonic()
        while time.monotonic() - t0 < 6 and big_overlays(e) == 0:
            time.sleep(0.05)
        check("delayed overlay opens while keyboard is grabbed", big_overlays(e) == 1)
        # Wait for the 20 * 50 ms retry cap to complete, then 0.5 s more: must NOT auto-cancel
        t_cap = time.monotonic()
        while time.monotonic() - t_cap < 3.0:
            if "keyboard still held after 20 retries; continuing via XQueryKeymap" in log_tail(mark):
                break
            time.sleep(0.05)
        time.sleep(0.5)
        tail = log_tail(mark)
        check("log records 20-retry cap continuing via XQueryKeymap",
              "keyboard still held after 20 retries; continuing via XQueryKeymap" in tail, tail[-200:])
        check("overlay stays open past 1 s when keyboard is held", big_overlays(e) == 1, big_overlays(e))

        before = e.files()
        e.x("mousemove", 700, 600, "mousedown", 1)
        time.sleep(0.04)
        e.x("mousemove", 950, 750)
        time.sleep(0.04)
        e.x("mousemove", 1200, 900)
        time.sleep(0.04)
        e.x("mouseup", 1)
        expect_snip(e, before, (700, 600, 1200, 900), "drag + save completes via XQueryPointer after 20 retries")
        check("overlay closes after save", e.wait_gone(2))
        e.take_clipboard()

        # Key 9 (default long_delay = 9 s) via XQueryKeymap while XGrabKeyboard is still held past 20 retries
        mark2 = len(open(e.log).read()) if os.path.exists(e.log) else 0
        e.x("key", "Print")
        check("second overlay opens while keyboard still grabbed", e.wait_overlay(3) is not None)
        t_cap2 = time.monotonic()
        while time.monotonic() - t_cap2 < 3.0:
            if "keyboard still held after 20 retries; continuing via XQueryKeymap" in log_tail(mark2):
                break
            time.sleep(0.05)
        time.sleep(0.3)
        check("second overlay stays open past 1 s", big_overlays(e) == 1, big_overlays(e))
        tap(e, "9")
        time.sleep(0.4)
        tail2 = log_tail(mark2)
        check("key 9 starts 9 s delay via XQueryKeymap",
              big_overlays(e) == 0 and e.overlays() == 1 and "delay 9 s" in tail2, tail2[-200:])
        if STANDALONE:
            t0 = time.monotonic()
            while time.monotonic() - t0 < 12 and big_overlays(e) == 0:
                time.sleep(0.1)
            dt = time.monotonic() - t0
            check("9 s delayed overlay reopens", big_overlays(e) == 1 and dt > 7.5, f"{dt:.1f} s")
        else:
            t0 = time.monotonic()
            e.x("key", "Print")
            while time.monotonic() - t0 < 3 and big_overlays(e) == 0:
                time.sleep(0.05)
            check("Print during 9 s countdown shoots at once while keyboard grabbed",
                  big_overlays(e) == 1, f"{time.monotonic() - t0:.1f} s")
        time.sleep(1.3)
        check("9-delayed overlay stays open past 1 s while keyboard held", big_overlays(e) == 1, big_overlays(e))
        tap(e, "Escape")
        check("Esc via XQueryKeymap cancels cleanly", e.wait_gone(2))
    finally:
        try:
            kb.stdin.close()
        except Exception:
            pass
        if kb.poll() is None:
            kb.kill()
        kb.wait()


def main():
    harness()
    global keys
    from nfua_common.testing import keys
    e = Env()
    print(f"private display {e.display}, mode {'one-shot' if STANDALONE else 'daemon'}, dir {e.dir}")
    try:
        for fn in (rapid, early, during, grab, stale, ready, paint, editclip, window, popupkeys, delay, settings, full,
                   theme_mode, ocr, dispname, escgrab, ocrfail, mixed, lifecycle, color_picker, post_bar, lock_guard,
                   delay_grab, hammer, soak):
            if ONLY and fn.scenario != ONLY or (fn.scenario == "soak" and ONLY != "soak"):
                continue
            fn(e)
            e.take_clipboard()
            time.sleep(0.3)
        crash_report(e)
    finally:
        e.close()
    bad = RESULTS.count(False)
    print(f"\n{len(RESULTS) - bad}/{len(RESULTS)} checks passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
