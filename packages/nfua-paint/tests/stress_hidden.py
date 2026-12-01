"""Stress the real paint.py process on a private X display (never :0): start it, throw
random real mouse / keyboard / wheel input at it with xdotool, close it (also with unsaved
changes: the prompt is answered "Don't Save"), many rounds.  Every exit must be clean
(code 0, no core dump, nothing in the error log).

    HIDDEN_DISPLAY=:88 hidden-screen; python3 tests/stress_hidden.py :88 [rounds]"""
import os
import random
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DISPLAY = sys.argv[1] if len(sys.argv) > 1 else ":88"
ROUNDS = int(sys.argv[2]) if len(sys.argv) > 2 else 25
if DISPLAY in (":0", ":0.0"):
    sys.exit("refusing to use the real desktop")
SANDBOX = os.path.expanduser("~/.cache/nfua-paint-test/stress-hidden")
os.makedirs(SANDBOX, exist_ok=True)
ERRLOG = os.path.join(SANDBOX, "home", ".cache", "nfua", "paint", "error.log")
try:
    os.unlink(ERRLOG)  # only this run's errors count, not an earlier run's
except OSError:
    pass
ENV = dict(os.environ, DISPLAY=DISPLAY, QT_QPA_PLATFORM="xcb", QT_SCREEN_SCALE_FACTORS="2",
           NFUA_PAINT_CONFIG=os.path.join(SANDBOX, "config.json"))
ENV.pop("QT_SCALE_FACTOR", None)


SETTER = r"""
import sys, time
from PyQt6.QtWidgets import QApplication
a = QApplication([])
a.clipboard().setText(sys.argv[1])
t = time.time()
while time.time() - t < 1.5:
    a.processEvents(); time.sleep(0.02)
"""


import xkeys  # noqa: E402  (real key presses: the common library's sender)
xkeys.use(DISPLAY)


def xdo(*args):
    return subprocess.run(["xdotool", *args], env=ENV, capture_output=True, text=True, timeout=20).stdout.strip()


def cores_since(t):
    out = subprocess.run(["coredumpctl", "list", "--no-pager", "--since", time.strftime("%Y-%m-%d %H:%M:%S",
                         time.localtime(t))], capture_output=True, text=True).stdout
    mine = []
    for ln in out.splitlines():
        if "python" not in ln and "paint" not in ln:
            continue
        pid = ln.split()[5] if len(ln.split()) > 5 else ""
        # other chats' python tests crash on purpose: count only Paint's own cores
        info = subprocess.run(["coredumpctl", "info", "--no-pager", pid], capture_output=True, text=True).stdout
        if "paint" in info.lower():
            mine.append(ln)
    return mine


def main():
    from PyQt6.QtGui import QColor, QImage
    pic = os.path.join(SANDBOX, "pic.png")
    img = QImage(900, 600, QImage.Format.Format_RGB32)
    img.fill(QColor("#3070b0"))
    img.save(pic)
    r = random.Random(7)
    t_start = time.time() - 1
    bad = []
    # error log of the app under test: keep it private
    env = dict(ENV, HOME=os.path.join(SANDBOX, "home"))
    os.makedirs(os.path.join(env["HOME"], ".cache"), exist_ok=True)
    keys = ["Left", "Right", "Up", "Down", "Return", "Escape", "Tab", "Delete", "BackSpace", "space", "a", "c", "b", "p",
            "s", "f", "r", "o", "l", "t", "g", "u", "m", "x", "d", "ctrl+z", "ctrl+y", "ctrl+a", "ctrl+c", "ctrl+v",
            "ctrl+x", "ctrl+shift+x", "ctrl+shift+t", "ctrl+r", "ctrl+0", "ctrl+1", "ctrl+plus", "ctrl+minus",
            "alt+Left", "shift+Right"]
    big = os.path.join(SANDBOX, "big8k.png")
    if not os.path.exists(big):
        from PyQt6.QtGui import QPainter
        b8 = QImage(7680, 4320, QImage.Format.Format_RGB32)
        b8.fill(QColor("#000000"))
        pp = QPainter(b8)
        for i in range(80):
            pp.fillRect(200 + (i % 10) * 720, 300 + (i // 10) * 480, 600, 380, QColor.fromHsv(i * 13 % 360, 150, 220))
        pp.end()
        b8.save(big)
    fh_log = os.path.join(SANDBOX, "home", ".cache", "nfua", "paint", "faulthandler.log")
    for rnd in range(ROUNDS):
        if rnd % 4 == 3:
            # crop mode on an 8K picture, quit while the snapping edge finder still runs
            p = subprocess.Popen([sys.executable, os.path.join(ROOT, "paint.py"), "--crop", big], env=env,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            wid = None
            for _ in range(200):
                ids = xdo("search", "--pid", str(p.pid), "--onlyvisible", "--name", "Paint").split()
                if ids:
                    wid = ids[-1]
                    break
                time.sleep(0.02)
            if wid:
                time.sleep(0.05)
                xkeys.press(wid, "ctrl+q")
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                bad.append(f"round {rnd} (8K crop, quit during snapping): did not exit")
                p.kill()
                p.wait()
            err = p.stderr.read().decode(errors="replace")
            print(f"round {rnd} (8K crop + snapping job): exit {p.returncode}", flush=True)
            if p.returncode != 0 or "Traceback" in err or "Fatal Python error" in err:
                bad.append(f"round {rnd} (8K crop): exit {p.returncode}\n{err[-1500:]}")
            continue
        args = [pic] if r.random() < 0.6 else (["--crop", pic] if r.random() < 0.5 else [])
        p = subprocess.Popen([sys.executable, os.path.join(ROOT, "paint.py"), *args], env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        wid = None
        for _ in range(100):
            ids = xdo("search", "--pid", str(p.pid), "--onlyvisible", "--name", "Paint").split()
            if ids:
                wid = ids[-1]
                break
            time.sleep(0.05)
        if wid is None:
            bad.append(f"round {rnd}: no window")
            p.kill()
            continue
        time.sleep(0.3)
        xdo("windowfocus", "--sync", wid)
        geo = xdo("getwindowgeometry", wid)
        try:
            w, h = [int(v) for v in geo.split("Geometry: ")[1].split("x")]
        except (IndexError, ValueError):
            w, h = 1600, 1000
        for _ in range(r.randint(30, 120)):
            a = r.random()
            x, y = r.randint(0, w - 1), r.randint(0, h - 1)
            if a < 0.45:
                b = r.choice(["1", "1", "1", "3", "2"])
                xdo("mousemove", "--window", wid, str(x), str(y), "mousedown", b)
                for _ in range(r.randint(1, 5)):
                    xdo("mousemove", "--window", wid, str(r.randint(0, w - 1)), str(r.randint(0, h - 1)))
                xdo("mouseup", b)
            elif a < 0.6:
                xdo("mousemove", "--window", wid, str(x), str(y), "click", r.choice(["4", "5", "4", "5", "1"]))
            else:
                # real key presses (XTest) to the focused window; --window would send
                # synthetic events, which Qt ignores
                xkeys.press(wid, r.choice(keys))
            # a dialog may have opened (Save as, colours ...): close any extra window
            for extra in xdo("search", "--pid", str(p.pid), "--onlyvisible", "--class", "nfua-paint").split():
                if extra != wid:
                    xkeys.press(extra, "Escape")
            if p.poll() is not None:
                break
        if p.poll() is None:
            # Ctrl+Q = File > Exit, the same close path as the title bar X (xdotool's windowclose
            # destroys the X window instead of asking the app to close)
            xkeys.press(wid, "ctrl+q")   # unsaved changes -> prompt
            time.sleep(0.6)
            for extra in xdo("search", "--pid", str(p.pid), "--onlyvisible", "--class", "nfua-paint").split():
                if extra != wid:
                    # "Don't Save" is the second button: Tab once from the default, Enter
                    xkeys.press(extra, "Tab", "Return")
            time.sleep(1.8)                       # a toast may still be showing
            if p.poll() is None and not xdo("search", "--pid", str(p.pid), "--onlyvisible", "--class", "nfua-paint").split():
                # no windows left: Paint is holding what it copied on the clipboard (by design)
                # until something else is copied
                subprocess.run([sys.executable, "-c", SETTER, f"round {rnd}"], env=ENV, timeout=20)
            try:
                p.wait(8)
            except subprocess.TimeoutExpired:
                bad.append(f"round {rnd}: did not exit after close")
                p.kill()
                p.wait()
        err = p.stderr.read().decode(errors="replace")
        print(f"round {rnd}: exit {p.returncode}", flush=True)
        if p.returncode != 0:
            bad.append(f"round {rnd}: exit code {p.returncode}\n{err[-1500:]}")
        elif "Traceback" in err:
            bad.append(f"round {rnd}: traceback\n{err[-1500:]}")
    time.sleep(2)
    cores = cores_since(t_start)
    if cores:
        bad.append("core dumps: " + "; ".join(cores))
    if os.path.exists(fh_log) and os.path.getsize(fh_log):
        bad.append("faulthandler: " + open(fh_log).read()[-2000:])
    if os.path.exists(ERRLOG) and os.path.getsize(ERRLOG):
        bad.append("error log: " + open(ERRLOG).read()[-2000:])
    for b in bad:
        print("FAIL", b)
    print(f"hidden stress: {ROUNDS} rounds, {len(bad)} problems")
    return 1 if bad else 0


if __name__ == "__main__":
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ.pop("DISPLAY", None)
    from PyQt6.QtWidgets import QApplication
    _app = QApplication(["x"])
    rc = main()
    sys.stdout.flush()
    os._exit(rc)
