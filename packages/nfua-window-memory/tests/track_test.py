#!/usr/bin/env python3
"""`nfua-window-memory track` on a private Xvfb (:100 and up) + throwaway xfwm4 with stand-in X clients
(tests/xclient.py): event-driven recording (Wave B2, 2026-11-27).

- no fork, no exec and no wake-up while the window stands still, none while it is moved (strace on the
  recorder; until 2026-11-27 it ran xdotool + xprop twice every 0.5 s: 6 fork + 8 exec per second);
- the saved numbers are exactly what the old recorder saved (xdotool getwindowgeometry X / Y minus the
  _NET_FRAME_EXTENTS border, the rule of tests/app-test.sh's spot());
- moves and resizes are saved, maximized and minimized states are not;
- the recorder ends when its window is destroyed, and when the --pid process ends without a window;
- --pid --restore puts a window at its saved spot; --class --restore --fork catches a new window before it
  is mapped (case of the class ignored) and an older minimized window of the class is never taken.

NFUA_WM_TEST_PROGRAM=<file> runs the same checks against another build (e.g. the old one, to see the
fork / exec checks fail). Usage: python3 tests/track_test.py   (prints `N passed, M failed`)
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from xenv import Screen, _no_core  # noqa: E402

WM = os.environ.get("NFUA_WM_TEST_PROGRAM") or os.path.join(os.path.dirname(HERE), "nfua-window-memory")
CLIENT = os.path.join(HERE, "xclient.py")
W = tempfile.mkdtemp(prefix="wm-track-")
passed, failed = 0, []


def check(name, cond, detail=""):
    global passed
    if cond:
        passed += 1
        print("PASS", name)
    else:
        failed.append(name)
        print("FAIL", name, detail)


class Client:
    def __init__(self, env, instance, geo="800x600+200+150", static=False):
        self.p = subprocess.Popen([sys.executable, CLIENT, instance, geo] + (["static"] if static else []), env=env, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, preexec_fn=_no_core)
        self.win = int(self.p.stdout.readline())
        self.pid = self.p.pid

    def do(self, cmd):
        self.p.stdin.write(cmd + "\n")
        self.p.stdin.flush()
        return self.p.stdout.readline().strip()

    def quit(self):
        if self.p.poll() is None:
            try:
                self.p.stdin.write("quit\n")
                self.p.stdin.flush()
                self.p.wait(5)
            except (OSError, subprocess.TimeoutExpired):
                self.p.kill()
                self.p.wait()


def spot(env, win):
    """frame x, frame y, client w, client h the way the old recorder read them (xdotool + xprop)."""
    xd = shutil.which("xdotool", path="/usr/bin") or "/usr/bin/xdotool"
    out = subprocess.run([xd, "getwindowgeometry", "--shell", str(win)], env=env, capture_output=True,
                         text=True).stdout
    v = dict(l.split("=", 1) for l in out.split() if "=" in l)
    ext = subprocess.run(["xprop", "-id", str(win), "_NET_FRAME_EXTENTS"], env=env, capture_output=True,
                         text=True).stdout
    m = re.search(r"=\s*(\d+), (\d+), (\d+), (\d+)", ext)
    left, top = (int(m.group(1)), int(m.group(3))) if m else (0, 0)
    if "X" not in v:
        return None
    return "%d %d %s %s" % (int(v["X"]) - left, int(v["Y"]) - top, v["WIDTH"], v["HEIGHT"])


def saved(path):
    try:
        return " ".join(open(path).read().split()[:4])
    except OSError:
        return None


def wait_for(fn, want, secs=3.0):
    end = time.time() + secs
    got = fn()
    while got != want and time.time() < end:
        time.sleep(0.05)
        got = fn()
    return got


def start(env, *args, trace=None):
    cmd = [sys.executable, WM, "track"] + list(args)
    if trace:
        cmd = ["strace", "-f", "-qq", "-e", "trace=execve,clone,clone3,fork,vfork,select,pselect6,poll,ppoll",
               "-o", trace] + cmd
    return subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, preexec_fn=_no_core)


def lines(path):
    try:
        return open(path).read().splitlines()
    except OSError:
        return []


CALLS = re.compile(r"\b(execve|clone3?|v?fork|select|pselect6|poll|ppoll)\(|<\.\.\. (execve|clone3?|v?fork|"
                   r"select|pselect6|poll|ppoll) resumed")


def calls(ls):
    out = {}
    for l in ls:
        m = CALLS.search(l)
        if m and "unfinished" not in l:
            k = m.group(1) or m.group(2)
            k = "fork/clone" if k in ("clone", "clone3", "fork", "vfork") else ("exec" if k == "execve" else "wake")
            out[k] = out.get(k, 0) + 1
    return out


def stop(p):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


try:
    scr = Screen(W)
    scr.start()
except Exception as e:                                   # noqa: BLE001
    print("NOT TESTED: no private screen (%s)" % e)
    sys.exit(0 if "no Xvfb" in str(e) else 1)
try:
    env = dict(scr.env)
    check("a private display :100 or up", scr.display >= 100, scr.display)
    spots = os.path.join(env["XDG_STATE_HOME"], "nfua", "window-memory", "spots")
    old_spots = os.path.join(env["XDG_STATE_HOME"], "window-memory")
    # the spots folder the program under test uses (an old build: the old folder)
    sp = lambda n: os.path.join(old_spots if os.path.isdir(old_spots) and not os.path.islink(old_spots) else spots, n)
    have_strace = bool(shutil.which("strace"))

    # ---- 1. record: moves / resizes saved with the old numbers, no fork / exec / wake-up while idle
    c = Client(env, "wmtest")
    trace = os.path.join(W, "strace-1.log")
    t = start(env, "rec", "--pid", str(c.pid), trace=trace if have_strace else None)
    got = wait_for(lambda: saved(sp("rec")), spot(env, c.win))
    check("the window's spot is saved at once", got is not None and got == spot(env, c.win), (got, spot(env, c.win)))
    time.sleep(1.0)
    n0 = len(lines(trace))
    time.sleep(3.0)
    idle = calls(lines(trace)[n0:])
    if have_strace:
        check("idle 3 s: no fork, no exec, no wake-up (was 6 fork + 8 exec per second)", idle == {}, idle)
    else:
        print("NOT TESTED fork / exec counts (no strace)")
    n1 = len(lines(trace))
    for i in range(10):
        c.do("move %d %d" % (300 + 37 * i, 200 + 23 * i))
        time.sleep(0.15)
    want = spot(env, c.win)
    got = wait_for(lambda: saved(sp("rec")), want)
    check("10 moves: the last spot is saved, equal to the old recorder's numbers", got == want, (got, want))
    moved = calls(lines(trace)[n1:])
    if have_strace:
        check("10 moves: no fork, no exec", not moved.get("fork/clone") and not moved.get("exec"), moved)
        check("10 moves: a few wake-ups per move only (the events, not a timer)", moved.get("wake", 0) <= 80, moved)
    c.do("size 900 650")
    want = spot(env, c.win)
    got = wait_for(lambda: saved(sp("rec")), want)
    check("a resize is saved", got == want and got.endswith("900 650"), (got, want))
    keep = saved(sp("rec"))
    c.do("max")
    time.sleep(1.0)
    check("maximized: not saved", saved(sp("rec")) == keep, (saved(sp("rec")), keep))
    c.do("unmax")
    time.sleep(0.8)
    c.do("min")
    time.sleep(1.0)
    check("minimized: not saved", saved(sp("rec")) == keep, (saved(sp("rec")), keep))
    c.do("show")
    time.sleep(0.8)
    c.do("move 640 360")
    want = spot(env, c.win)
    check("after minimize / restore a move is saved again", wait_for(lambda: saved(sp("rec")), want) == want, want)
    t0 = time.time()
    c.quit()
    try:
        t.wait(3)
    except subprocess.TimeoutExpired:
        pass
    check("the recorder ends when its window is destroyed (within 1 s)", t.poll() is not None and time.time() - t0 < 1.5,
          time.time() - t0)
    stop(t)
    if have_strace:
        allc = calls(lines(trace))
        check("the whole run: the recorder never forked or ran a program (one exec = its own start)",
              allc.get("exec", 0) <= 1 and not allc.get("fork/clone"), allc)

    # ---- 2. --pid that ends without a window: the recorder ends too (pidfd), no 30 s wait
    s = subprocess.Popen(["sleep", "0.5"], preexec_fn=_no_core)
    t0 = time.time()
    t = start(env, "gone", "--pid", str(s.pid), "--timeout", "30")
    try:
        t.wait(5)
    except subprocess.TimeoutExpired:
        pass
    check("--pid process ends without a window: the recorder ends at once", t.poll() == 0 and time.time() - t0 < 2.5,
          (t.poll(), time.time() - t0))
    stop(t)
    s.wait()

    # ---- 3. --pid --restore: the window goes to its saved spot
    def put(name, line):
        """A saved spot; also in the old folder when the program under test still uses it (an old build)."""
        for d in [spots] + ([old_spots] if os.path.isdir(old_spots) and not os.path.islink(old_spots) else []):
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, name), "w") as f:
                f.write(line + "\n")

    put("back", "700 420 640 400 5 29")
    c = Client(env, "wmback", "500x300+50+60", static=True)     # static gravity, as browsers / mpv ask
    t = start(env, "back", "--pid", str(c.pid), "--restore")
    got = wait_for(lambda: spot(env, c.win), "700 420 640 400")
    check("--restore puts the window at its saved spot and size", got == "700 420 640 400", got)
    time.sleep(1.0)
    check("... and the spot it was put on is not saved again", saved(sp("back")) == "700 420 640 400")
    c.quit()
    try:
        t.wait(3)
    except subprocess.TimeoutExpired:
        pass
    stop(t)

    # ---- 4. --class --restore --fork: caught before it is mapped; an older minimized window never taken
    put("pre", "1000 500 600 380 5 29")
    old = Client(env, "wmpre", "400x300+20+20", static=True)
    old.do("min")
    time.sleep(0.5)
    # (output to files: the forked listener keeps them open, as it does in a launcher)
    with open(os.path.join(W, "fork.out"), "w") as fo:
        r = subprocess.run([sys.executable, WM, "track", "pre", "--class", "^WMPRE$", "--restore", "--fork",
                            "--timeout", "20"], env=env, stdout=fo, stderr=fo, timeout=20, preexec_fn=_no_core)
    check("--fork returns once listening", r.returncode == 0, (r.returncode, open(os.path.join(W, "fork.out")).read()[-300:]))
    old.do("show")                                   # an older window of the class comes back: not ours
    time.sleep(0.5)
    first = {}
    new = Client(env, "wmpre", "500x300+60+70", static=True)
    first["spot"] = spot(env, new.win)
    check("the new window shows up at its saved spot right away (class case ignored)",
          first["spot"] == "1000 500 600 380", first)
    time.sleep(0.8)
    new.do("move 900 450")
    want = spot(env, new.win)
    check("the new window's moves are saved", wait_for(lambda: saved(sp("pre")), want) == want, want)
    old.do("move 100 100")
    time.sleep(1.0)
    check("the older window's moves are not", saved(sp("pre")) == want, saved(sp("pre")))
    rec = [l for l in subprocess.run(["ps", "-eo", "pid,args"], capture_output=True, text=True).stdout.splitlines()
           if " track pre --class" in l and WM in l]
    new.quit()
    time.sleep(1.0)
    left = [l for l in subprocess.run(["ps", "-eo", "pid,args"], capture_output=True, text=True).stdout.splitlines()
            if " track pre --class" in l and WM in l]
    check("the forked recorder ran and ended with its window", len(rec) == 1 and not left, (rec, left))
    for l in left:                                   # by pid, only our own recorder on this display
        pid = int(l.split()[0])
        try:
            if ("DISPLAY=" + env["DISPLAY"]).encode() in open("/proc/%d/environ" % pid, "rb").read().split(b"\0"):
                os.kill(pid, 15)
        except OSError:
            pass
    old.quit()
finally:
    scr.stop()
    shutil.rmtree(W, ignore_errors=True)

print("%d passed, %d failed%s" % (passed, len(failed), (": " + "; ".join(failed)) if failed else ""))
sys.exit(1 if failed else 0)
