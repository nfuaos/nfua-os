"""The finish key on a private X display (never :0), with the real X11 clipboard:
Ctrl+Enter saves, copies (picture + file URL) and closes, and the picture must still be on
the clipboard after Paint's window is gone.

A  no clipboard manager: Paint stays alive without windows as the clipboard owner until
   something else is copied, then exits with code 0;
B  the real Win+V clipboard history daemon (the clipboard-history app, private runtime /
   data / config folders and D-Bus session, no tray) on the same display: it records the
   copy, the picture + file URL stay pasteable after the window closed, Paint exits when
   something else is copied.

    HIDDEN_DISPLAY=:88 hidden-screen; python3 tests/hidden_clipboard.py :88"""
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DISPLAY = sys.argv[1] if len(sys.argv) > 1 else ":88"
if DISPLAY in (":0", ":0.0"):
    sys.exit("refusing to use the real desktop")
SANDBOX = os.path.expanduser("~/.cache/nfua-paint-test/hidden-clipboard")
shutil.rmtree(SANDBOX, ignore_errors=True)
os.makedirs(SANDBOX)
REAL_HOME = os.environ.get("REAL_HOME") or os.path.expanduser("~")      # the harness gives a throwaway HOME
sys.path.insert(0, ROOT)
import wire  # noqa: E402,F401  (puts the library on sys.path)
from nfua_common import apps  # noqa: E402
_CLIP = apps.folder("nfua-clipboard")
CLIPD = os.path.join(_CLIP, "run.py") if _CLIP else ""
ENV = dict(os.environ, DISPLAY=DISPLAY, QT_QPA_PLATFORM="xcb", QT_SCREEN_SCALE_FACTORS="2",
           NFUA_PAINT_CONFIG=os.path.join(SANDBOX, "config.json"), HOME=os.path.join(SANDBOX, "home"),
           NFUA_PAINT_SAVE_DIR=os.path.join(SANDBOX, "shots"))
ENV.pop("QT_SCALE_FACTOR", None)
os.makedirs(ENV["HOME"], exist_ok=True)
XENV = dict(ENV, HOME=os.environ.get("REAL_HOME") or os.path.expanduser("~"))      # xdotool (and its guard) with the real HOME
FAILS = []
READER = r"""
import sys, time
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QImage
a = QApplication([])
time.sleep(0.2)
md = a.clipboard().mimeData()
img = a.clipboard().image()
img.save(sys.argv[1])
print("URLS", [u.toLocalFile() for u in md.urls()] if md is not None else [])
"""
SETTER = r"""
import sys, time
from PyQt6.QtWidgets import QApplication
a = QApplication([])
a.clipboard().setText(sys.argv[1])
t = time.time()
while time.time() - t < 3:
    a.processEvents(); time.sleep(0.02)
"""


PASSES = [0]


def check(name, ok, info=""):
    PASSES[0] += ok is True or bool(ok)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else "  " + str(info)), flush=True)
    if not ok:
        FAILS.append(name)


import xkeys  # noqa: E402  (real key presses: the common library's sender)
xkeys.use(DISPLAY)


def xdo(*args):
    r = subprocess.run(["xdotool", *args], env=XENV, capture_output=True, text=True, timeout=20)
    if r.stderr.strip() and os.environ.get("PAINT_TEST_VERBOSE"):
        print("xdotool", args, r.stderr.strip()[:300])
    return r.stdout.strip()


def visible_windows(pid):
    return xdo("search", "--pid", str(pid), "--onlyvisible", "--class", "nfua-paint").split()


def read_clipboard(name, env=None):
    out = os.path.join(SANDBOX, name)
    r = subprocess.run([sys.executable, "-c", READER, out], env=env or ENV, capture_output=True, text=True, timeout=30)
    from PyQt6.QtGui import QImage
    urls = [ln for ln in r.stdout.splitlines() if ln.startswith("URLS")]
    return QImage(out).convertToFormat(QImage.Format.Format_RGB32), (urls[0] if urls else "")


def run_paint(path, extra_env):
    ready = os.path.join(SANDBOX, "ready")
    if os.path.exists(ready):
        os.unlink(ready)
    env = dict(ENV, NFUA_PAINT_READY_FILE=ready, **extra_env)
    p = subprocess.Popen([sys.executable, os.path.join(ROOT, "paint.py"), "--crop", path], env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    wid = None
    for _ in range(100):
        ids = xdo("search", "--pid", str(p.pid), "--onlyvisible", "--name", "Paint").split()
        if ids:
            wid = ids[-1]
            break
        time.sleep(0.05)
    t0 = time.time()
    while not os.path.exists(ready) and time.time() - t0 < 15:   # first canvas paint
        time.sleep(0.02)
    time.sleep(0.8)
    return p, wid


def press(wid, *keys):
    xkeys.press(wid, *keys)


def main():
    from PyQt6.QtGui import QColor, QImage, QPainter
    content = QImage(400, 250, QImage.Format.Format_RGB32)
    content.fill(QColor("#2a6f97"))
    p = QPainter(content)
    for i in range(12):
        p.fillRect(i * 33, (i * 41) % 230, 20, 20, QColor.fromHsv(i * 30, 200, 240))
    p.end()
    shot = QImage(600, 420, QImage.Format.Format_RGB32)
    shot.fill(QColor("#000000"))
    p = QPainter(shot)
    p.drawImage(90, 70, content)
    p.end()

    # ---- A: no clipboard manager
    path = os.path.join(SANDBOX, "a.png")
    shot.save(path)
    proc, wid = run_paint(path, {})
    check("A: window", wid is not None)
    press(wid, "ctrl+shift+t", "ctrl+Return")         # auto-crop, then save + copy + close
    time.sleep(1.0)
    check("A: window gone after Ctrl+Enter", not visible_windows(proc.pid) or
          all(xdo("getwindowname", x) != "a.png - Paint" for x in visible_windows(proc.pid)))
    saved = QImage(path).convertToFormat(QImage.Format.Format_RGB32)
    check("A: file saved (cropped, PNG kept)", saved == content, f"{saved.width()}x{saved.height()}")
    time.sleep(1.0)                                  # toast over; Paint keeps the clipboard
    check("A: Paint still alive as the clipboard owner", proc.poll() is None)
    img, urls = read_clipboard("a-clip.png")
    check("A: another program pastes the picture after the window closed", img == content,
          f"{img.width()}x{img.height()}")
    check("A: file URL on the clipboard", path in urls, urls)
    subprocess.run([sys.executable, "-c", SETTER, "something else"], env=ENV, timeout=20)
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        proc.kill()
    check("A: Paint exits once something else is copied (code 0)", proc.returncode == 0, proc.returncode)
    if proc.poll() is None:
        proc.kill()
    err = proc.stderr.read().decode(errors="replace")
    check("A: no traceback", "Traceback" not in err, err[-800:])

    # ---- B: the real clipboard history daemon on the same display
    priv = os.path.join(SANDBOX, "clipd")
    for d in ("data", "config", "cache"):
        os.makedirs(os.path.join(priv, d), exist_ok=True)
    denv = dict(ENV, XDG_DATA_HOME=os.path.join(priv, "data"),
                XDG_CONFIG_HOME=os.path.join(priv, "config"), XDG_CACHE_HOME=os.path.join(priv, "cache"),
                HOME=os.path.join(priv, "home"))
    for prefix in ("NFUA_CLIPBOARD_", "WIN" + "10CLIPBOARD_"):     # the daemon reads its old names until its own move
        denv.update({prefix + "NO_TRAY": "1", prefix + "LOG": os.path.join(SANDBOX, "clipd.log"),
                     prefix + "DEBUG": "1"})
    denv.pop("NFUA_PAINT_CONFIG", None)
    # the harness's private D-Bus session: the real daemon of the desktop is not touched
    daemon = subprocess.Popen([sys.executable, CLIPD, "--daemon"], env=denv,
                              stdout=subprocess.DEVNULL, stderr=open(os.path.join(SANDBOX, "clipd.err"), "w"),
                              start_new_session=True)
    time.sleep(3.0)
    check("B: clipboard daemon running", daemon.poll() is None)
    path = os.path.join(SANDBOX, "b.png")
    shot.save(path)
    proc, wid = run_paint(path, {})
    press(wid, "ctrl+shift+t", "ctrl+Return")
    time.sleep(2.5)
    img, urls = read_clipboard("b-clip.png")
    check("B: picture on the clipboard after the window closed", img == content, f"{img.width()}x{img.height()}")
    check("B: file URL too", path in urls, urls)
    log = open(os.path.join(SANDBOX, "clipd.log"), errors="replace").read()
    check("B: the history daemon recorded the copy", "text/uri-list" in log and "image/png" in log, log[-400:])
    subprocess.run([sys.executable, "-c", SETTER, "next copy"], env=ENV, timeout=20)
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        pass
    check("B: Paint exits once something else is copied (code 0)", proc.poll() == 0, proc.poll())
    if proc.poll() is None:
        proc.kill()                              # never leave a test Paint holding the clipboard
    import signal
    try:
        os.killpg(daemon.pid, signal.SIGTERM)    # the daemon, its bus and what the bus started
        daemon.wait(5)
    except (OSError, subprocess.TimeoutExpired):
        try:
            os.killpg(daemon.pid, signal.SIGKILL)
        except OSError:
            pass
    fh = os.path.join(ENV["HOME"], ".cache", "nfua", "paint", "faulthandler.log")
    check("no faulthandler output", not os.path.exists(fh) or os.path.getsize(fh) == 0)
    print(f"hidden clipboard: {PASSES[0]} passed, {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ.pop("DISPLAY", None)
    from PyQt6.QtWidgets import QApplication
    _app = QApplication(["x"])
    rc = main()
    sys.stdout.flush()
    os._exit(rc)
