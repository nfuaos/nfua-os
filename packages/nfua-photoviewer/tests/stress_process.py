#!/usr/bin/env python3
"""Start / quit / signal stress of the real viewer process on a private hidden screen
(private Xvfb of tests/gui.sh, own socket, config, Recycle Bin; never :0).  Every run is started with
PYTHONDEVMODE=1 and faulthandler; a fatal error, traceback, hang or core dump fails.

    tests/gui.sh stress_process [rounds]"""

import os
import random
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)
ROOT = os.path.join(os.environ.get("REAL_HOME") or os.path.expanduser("~"), ".cache", "nfua-photoviewer-test")
ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 10
DISP = os.environ.get("DISPLAY", "")      # the private screen of nfua_common's harness (tests/gui.sh)
if not os.environ.get("NFUA_COMMON_HIDDEN") or DISP in ("", ":0", ":0.0"):
    sys.exit("run this through tests/gui.sh (private screen); never on the real desktop")
sys.path.insert(0, HERE)
sys.path.insert(0, PROJ)
import pids  # noqa: E402
import wire  # noqa: E402,F401  (finds nfua_common)
from nfua_common.testing import keys  # noqa: E402
BOX = os.path.join(ROOT, "proc")
os.makedirs(BOX, exist_ok=True)
SOCK = os.path.join(BOX, "viewer.sock")
env = dict(os.environ)
env.update({"DISPLAY": DISP, "QT_QPA_PLATFORM": "xcb", "QT_SCALE_FACTOR": "2", "PYTHONDEVMODE": "1",
            "PYTHONFAULTHANDLER": "1", "NFUA_PHOTOVIEWER_SERVER": SOCK, "NFUA_PHOTOVIEWER_LOG": os.path.join(BOX, "error.log"),
            "NFUA_PHOTOVIEWER_CONFIG": os.path.join(BOX, "config.json"),
            "XDG_DATA_HOME": os.path.join(BOX, "xdg-data"), "XDG_CACHE_HOME": os.path.join(BOX, "xdg-cache"),
            "LIBGL_ALWAYS_SOFTWARE": "1", "PULSE_SERVER": "unix:/nonexistent"})
env.pop("QT_SCREEN_SCALE_FACTORS", None)
env.pop("CLAUDECODE", None)
assert env["DISPLAY"] != ":0"
RUN = [sys.executable, os.path.join(PROJ, "run.py")]
C = os.path.join(ROOT, "corpus")
F = os.path.join(ROOT, "flip")
HUGE = os.path.join(ROOT, "huge", "huge_tiff_20000x14000.tif")
rnd = random.Random(3)
problems, stats = [], {}
BAD = ("Fatal Python error", "Traceback", "Segmentation fault", "Aborted", "QPainter::", "QThread: Destroyed",
       "QObject::killTimer", "QObject::startTimer", "has been deleted")


checks = [0]


def note(name, ok, detail=""):
    checks[0] += 1
    s = stats.setdefault(name, [0, 0])
    s[0 if ok else 1] += 1
    if not ok:
        problems.append(f"{name}: {detail}")


def ping():
    import socket
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(0.5)
        s.connect(SOCK)
        s.sendall(b"PING\n")
        ok = s.recv(8).startswith(b"OK")
        s.close()
        return ok
    except OSError:
        return False


class Viewer:
    """One viewer process started through run.py (stderr kept for inspection)."""

    def __init__(self, *args):
        self.err = os.path.join(BOX, f"err-{time.time_ns()}.log")
        self.p = subprocess.Popen(RUN + list(args), env=env, stdout=subprocess.DEVNULL,
                                  stderr=open(self.err, "w"), start_new_session=True)

    def wait_ready(self, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            if ping():
                return True
            if self.p.poll() is not None:
                return False
            time.sleep(0.02)
        return False

    def wait_exit(self, timeout=8):
        try:
            return self.p.wait(timeout)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()
            return "hang"

    def bad_output(self):
        try:
            txt = open(self.err, errors="replace").read()
        except OSError:
            return ""
        hits = [l for l in txt.splitlines() if any(b in l for b in BAD)]
        return "\n".join(hits[:6])


def send(*args, timeout=10):
    return subprocess.run(RUN + list(args), env=env, timeout=timeout, capture_output=True)


def check_run(name, v, code, allowed=(0,)):
    bad = v.bad_output()
    ok = code in allowed and not bad
    note(name, ok, f"exit {code}; {bad or open(v.err, errors='replace').read()[-800:]}")
    if ok:
        os.remove(v.err)


def kill_leftovers():
    if ping():
        send("--quit")
        time.sleep(0.4)
    left = pids.kill_mine(SOCK, DISP)             # our own leftovers, by pid (never by name)
    note("no viewer left behind", not left, f"had to end pids {left}")


def wait_windows(cond, seconds):
    """The viewer's visible windows once `cond(list)` holds (a fixed sleep raced the slow dev-mode start-up)."""
    end = time.time() + seconds
    while True:
        w = subprocess.run(["xdotool", "search", "--onlyvisible", "--class", "nfua-photoviewer"], env=env,
                           capture_output=True, text=True).stdout.split()
        if cond(w) or time.time() >= end:
            return w
        time.sleep(0.1)


def cores_since(t):
    """Core dumps since `t` of THIS viewer only: other sessions' crash tests (python processes of
    other programs) also land in the system's coredump list and must not count."""
    import json
    r = subprocess.run(["coredumpctl", "--json=short", "list", "--no-pager", "--since",
                        time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))], capture_output=True, text=True)
    try:
        entries = json.loads(r.stdout or "[]")
    except ValueError:
        entries = []
    mine = []
    for e in entries:
        if "python" not in str(e.get("exe", "")):
            continue
        info = subprocess.run(["coredumpctl", "info", "--no-pager", str(e["pid"])], capture_output=True, text=True).stdout
        cmd = next((l.split(":", 1)[1].strip() for l in info.splitlines() if l.strip().startswith("Command Line:")), "")
        if os.path.join(PROJ, "run.py") in cmd or os.path.join(PROJ, "viewer.py") in cmd:
            mine.append(f"pid {e['pid']} {cmd}")
    return mine


def main():
    t_start = time.time()
    flips = sorted(os.path.join(F, n) for n in os.listdir(F))[:60]
    for r in range(ROUNDS):
        # A: quit during start-up
        v = Viewer(os.path.join(C, "jpeg_exif_thumb_big.jpg"))
        time.sleep(rnd.uniform(0.0, 0.4))
        send("--quit")
        code = v.wait_exit(6)
        if code is None or code == "hang":
            v.p.send_signal(signal.SIGTERM)
            code = v.wait_exit(5)
        check_run("quit during start-up", v, code, (0,))
        # B: --quit while busy (huge decode, many windows, flipping)
        v = Viewer(HUGE)
        v.wait_ready()
        for p in rnd.sample(flips, 6):
            send(p)
        time.sleep(rnd.uniform(0.05, 0.6))
        t = time.time()
        send("--quit")
        code = v.wait_exit(8)
        stats.setdefault("quit while busy: seconds", []).append(round(time.time() - t, 2))
        check_run("--quit while busy", v, code)
        time.sleep(0.3)
        # C: close the last window (Ctrl+W): stays resident, opens again
        v = Viewer(os.path.join(C, "png_rgba.png"))
        v.wait_ready()
        wid = wait_windows(lambda w: bool(w), 10)
        time.sleep(0.4)
        if wid:
            subprocess.run(["xdotool", "windowfocus", "--sync", wid[-1]], env=env, capture_output=True)
            keys.press("ctrl+w")         # a real key: a key sent with XSendEvent (`xdotool key --window`) closed the NEXT window too
        left = wait_windows(lambda w: not w, 3)
        alive = v.p.poll() is None and ping()
        note("close last window keeps it resident", bool(wid) and not left and alive,
             f"windows before {wid}, after {left}, alive {alive}")
        send(os.path.join(C, "jpeg_basic.jpg"))
        again = []
        for _ in range(80):
            time.sleep(0.1)
            tree = subprocess.run(["xwininfo", "-root", "-tree"], env=env, capture_output=True, text=True).stdout
            again = [l for l in tree.splitlines() if "jpeg_basic.jpg - Photo Viewer" in l]
            if again:
                break
        note("opens again after the last window closed", bool(again),
             "no window; tree: " + " | ".join(l.strip() for l in tree.splitlines() if "0x" in l)[:600])
        # D: a second launch while the first is quitting
        send("--quit")
        v2 = Viewer(os.path.join(C, "webp_lossy.webp"))
        code = v.wait_exit(8)
        check_run("old process quits while a new one starts", v, code)
        ok = v2.wait_ready(8)
        note("new launch during quit serves", ok, "no answer")
        # E: Ctrl+C (SIGINT) and SIGTERM, idle and busy
        for sig in (signal.SIGINT, signal.SIGTERM):
            for busy in (False, True):
                if busy:
                    send(HUGE)
                    time.sleep(rnd.uniform(0.05, 0.4))
                t = time.time()
                v2.p.send_signal(sig)
                code = v2.wait_exit(6)
                stats.setdefault(f"{sig.name} exit seconds", []).append(round(time.time() - t, 2))
                check_run(f"{sig.name} {'busy' if busy else 'idle'}", v2, code, (0,))
                v2 = Viewer(os.path.join(C, "gif_anim.gif"))
                v2.wait_ready(8)
        send("--quit")
        v2.wait_exit(8)
        print(f"round {r + 1}/{ROUNDS}: {len(problems)} problems", flush=True)
    kill_leftovers()
    cores = cores_since(t_start)
    note("no core dumps", not cores, "\n".join(cores))
    for k, v in stats.items():
        if k.endswith("seconds"):
            print(f"  {k}: max {max(v)} median {sorted(v)[len(v) // 2]}")
        else:
            print(f"  {k}: {v[0]} ok, {v[1]} failed")
    for p in problems[:12]:
        print("PROBLEM", p[:1500])
    print(f"{len(problems)} problems")
    print(f"{checks[0] - len(problems)} passed, {len(problems)} failed")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
