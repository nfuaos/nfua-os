"""Not a test: a cold-start benchmark (prints timings, asserts nothing); run by hand.

Cold start: process launch -> first painted canvas, on a private X display.

    HIDDEN_DISPLAY=:88 hidden-screen; python3 tests/startup.py :88"""
import os
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SANDBOX = os.path.expanduser("~/.cache/nfua-paint-test/startup")


def run(display, args, n=7):
    os.makedirs(SANDBOX, exist_ok=True)
    env = dict(os.environ, DISPLAY=display, QT_QPA_PLATFORM="xcb", QT_SCREEN_SCALE_FACTORS="2",
               NFUA_PAINT_CONFIG=os.path.join(SANDBOX, "config.json"))
    env.pop("QT_SCALE_FACTOR", None)
    times = []
    for _ in range(n):
        ready = os.path.join(SANDBOX, "ready")
        try:
            os.unlink(ready)
        except OSError:
            pass
        env["NFUA_PAINT_READY_FILE"] = ready
        t0 = time.time()
        p = subprocess.Popen([sys.executable, os.path.join(ROOT, "paint.py")] + args, env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        while not os.path.exists(ready) and time.time() - t0 < 20:
            time.sleep(0.002)
        time.sleep(0.01)
        with open(ready) as f:
            t1 = float(f.read().split()[0])
        times.append((t1 - t0) * 1000)
        p.terminate()
        p.wait()
    return times


def main():
    display = sys.argv[1] if len(sys.argv) > 1 else ":88"
    if display in (":0", ":0.0"):
        sys.exit("refusing to use the real desktop")
    shot = os.path.join(SANDBOX, "screenshot-4k.png")
    if not os.path.exists(shot):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PyQt6.QtGui import QColor, QImage, QPainter
        from PyQt6.QtWidgets import QApplication
        app = QApplication([])
        img = QImage(3840, 2160, QImage.Format.Format_RGB32)
        img.fill(QColor("#202020"))
        p = QPainter(img)
        for i in range(40):
            p.fillRect(100 + i * 90, 100 + i * 40, 600, 300, QColor.fromHsv(i * 9, 90, 220))
        p.end()
        img.save(shot)
        del app
    big = os.path.expanduser("~/.cache/nfua-paint-test/run/8k.png")
    for label, args in (("blank canvas", []), ("4K screenshot PNG", [shot]),
                        ("8K PNG", [big] if os.path.exists(big) else None)):
        if args is None:
            continue
        t = run(display, args)
        print(f"cold start, {label:20s} median {statistics.median(t):6.0f} ms   min {min(t):6.0f}   max {max(t):6.0f}")


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # noqa: E402
import wire  # noqa: E402,F401  (puts the library on sys.path)
from nfua_common.testing import qt_exit  # noqa: E402


if __name__ == "__main__":
    main()
    qt_exit(0)
