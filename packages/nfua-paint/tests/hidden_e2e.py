"""End to end on a private X display (never :0): the real paint.py process, real X key
presses (xdotool on that display), the X11 clipboard between processes.

    HIDDEN_DISPLAY=:88 hidden-screen; python3 tests/hidden_e2e.py :88"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SANDBOX = os.path.expanduser("~/.cache/nfua-paint-test/e2e")
DISPLAY = sys.argv[1] if len(sys.argv) > 1 else ":88"
if DISPLAY in (":0", ":0.0"):
    sys.exit("refusing to use the real desktop")
ENV = dict(os.environ, DISPLAY=DISPLAY, QT_QPA_PLATFORM="xcb", QT_SCREEN_SCALE_FACTORS="2",
           NFUA_PAINT_CONFIG=os.path.join(SANDBOX, "config.json"))
ENV.pop("QT_SCALE_FACTOR", None)
ENV.pop("CLAUDECODE", None)            # not needed: xdotool's guard only blocks :0
os.environ.update(QT_QPA_PLATFORM="offscreen")
os.environ.pop("DISPLAY", None)

from PyQt6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(["e2e"])
FAILS = []


PASSES = [0]


def check(name, ok, info=""):
    PASSES[0] += ok is True or bool(ok)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else "  " + str(info)))
    if not ok:
        FAILS.append(name)


import xkeys  # noqa: E402  (real key presses: the common library's sender)
xkeys.use(DISPLAY)


def xdo(*args):
    return subprocess.run(["xdotool", *args], env=ENV, capture_output=True, text=True, timeout=20).stdout.strip()


def launch(args, ready):
    try:
        os.unlink(ready)
    except OSError:
        pass
    env = dict(ENV, NFUA_PAINT_READY_FILE=ready)
    p = subprocess.Popen([sys.executable, os.path.join(ROOT, "paint.py"), *args], env=env,
                         stdout=subprocess.DEVNULL, stderr=open(os.path.join(SANDBOX, "stderr.txt"), "a"))
    t0 = time.time()
    while not os.path.exists(ready) and time.time() - t0 < 15:
        time.sleep(0.01)
    time.sleep(0.4)
    return p


def window_id(pid):
    for _ in range(50):
        ids = xdo("search", "--pid", str(pid), "--onlyvisible", "--name", "Paint").split()
        if ids:
            return ids[-1]
        time.sleep(0.1)
    return None


def keys(wid, *combo):
    xkeys.press(wid, *combo)


def wait_file(path, after, timeout=10):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if os.path.getmtime(path) > after:
                time.sleep(0.2)
                return True
        except OSError:
            pass
        time.sleep(0.05)
    return False


def main():
    os.makedirs(SANDBOX, exist_ok=True)
    # 1. a screenshot with black bars: --crop, Ctrl+Shift+T (auto-crop), Enter, Ctrl+S
    content = QImage(500, 300, QImage.Format.Format_RGB32)
    content.fill(QColor("#336699"))
    p = QPainter(content)
    for i in range(20):
        p.fillRect(i * 25, (i * 37) % 280, 20, 20, QColor.fromHsv(i * 18, 200, 230))
    p.end()
    shot = QImage(700, 500, QImage.Format.Format_RGB32)
    shot.fill(QColor("#000000"))
    p = QPainter(shot)
    p.drawImage(100, 120, content)
    p.end()
    path = os.path.join(SANDBOX, "shot.png")
    shot.save(path)
    ready = os.path.join(SANDBOX, "ready")
    proc = launch(["--crop", path], ready)
    wid = window_id(proc.pid)
    check("window appears", wid is not None)
    if wid:
        t = time.time()
        keys(wid, "ctrl+shift+t", "Return", "ctrl+s")
        check("saved after crop", wait_file(path, t))
        out = QImage(path).convertToFormat(QImage.Format.Format_RGB32)
        check("auto-crop + Enter + Ctrl+S: exact content", out == content, f"{out.width()}x{out.height()}")
        # copy the result to the clipboard; another process reads it while Paint owns it
        keys(wid, "ctrl+shift+c")
        time.sleep(0.5)
        got = subprocess.run([sys.executable, "-c",
                              "import sys\nfrom PyQt6.QtWidgets import QApplication\nfrom PyQt6.QtGui import QImage\n"
                              "a=QApplication([])\nimg=a.clipboard().image()\nimg.save(sys.argv[1])",
                              os.path.join(SANDBOX, "clip.png")], env=ENV, timeout=20)
        clip = QImage(os.path.join(SANDBOX, "clip.png")).convertToFormat(QImage.Format.Format_RGB32)
        check("Ctrl+Shift+C -> other process reads the picture", clip == content, f"{clip.width()}x{clip.height()}")
        # undo, then close with unsaved changes -> prompt keeps the window
        keys(wid, "ctrl+z")
        keys(wid, "ctrl+q")                        # File > Exit = the close path of the X button
        time.sleep(0.8)
        dialogs = [x for x in xdo("search", "--pid", str(proc.pid), "--onlyvisible", "--class", "nfua-paint").split() if x != wid]
        check("unsaved changes: close asks (prompt shown, still running)", proc.poll() is None and bool(dialogs),
              f"running={proc.poll() is None} dialogs={dialogs}")
        if dialogs:
            xkeys.press(dialogs[-1], "Escape")                   # Cancel: keep working
            time.sleep(0.4)
        check("Cancel keeps Paint open", proc.poll() is None)
        keys(wid, "ctrl+q")
        time.sleep(0.8)
        dialogs = [x for x in xdo("search", "--pid", str(proc.pid), "--onlyvisible", "--class", "nfua-paint").split() if x != wid]
        if dialogs:
            xkeys.press(dialogs[-1], "Tab", "Return")     # Save -> Don't Save
        time.sleep(1.0)
        check("Don't Save closes the window", not xdo("search", "--pid", str(proc.pid), "--onlyvisible", "--class", "nfua-paint").split())
        # Paint copied the picture earlier (Ctrl+Shift+C): it keeps serving it, windowless,
        # until something else is copied
        subprocess.run([sys.executable, "-c", "import time\nfrom PyQt6.QtWidgets import QApplication\n"
                        "a=QApplication([])\na.clipboard().setText('next')\nt=time.time()\n"
                        "while time.time()-t<1.5: a.processEvents(); time.sleep(0.02)"], env=ENV, timeout=20)
        try:
            proc.wait(8)
        except subprocess.TimeoutExpired:
            pass
        check("then exits cleanly once something else is copied (exit code 0)", proc.poll() == 0, str(proc.poll()))
    proc.terminate()
    proc.wait(5)
    # 2. --clipboard starts with the picture another program put on the clipboard
    holder = subprocess.Popen([sys.executable, "-c",
                               "import sys,time\nfrom PyQt6.QtWidgets import QApplication\nfrom PyQt6.QtGui import QImage\n"
                               "a=QApplication([])\nimg=QImage(sys.argv[1])\na.clipboard().setImage(img)\n"
                               "t=time.time()\nwhile time.time()-t<12: a.processEvents(); time.sleep(0.01)",
                               path], env=ENV)
    time.sleep(1.0)
    out2 = os.path.join(SANDBOX, "from-clip.png")
    if os.path.exists(out2):
        os.unlink(out2)                  # else the dialog asks "replace?"
    proc = launch(["--clipboard"], ready)
    wid = window_id(proc.pid)
    if wid:
        # Save as: the dialog is Qt's own; type the name and Enter
        t = time.time()
        keys(wid, "ctrl+shift+s")
        # wait for the real condition: the Save as dialog is mapped (a fixed sleep raced on a busy machine)
        end = time.time() + 15
        dlg = []
        while not dlg and time.time() < end:
            dlg = [x for x in xdo("search", "--pid", str(proc.pid), "--onlyvisible", "--class", "nfua-paint").split() if x != wid]
            time.sleep(0.1)
        time.sleep(0.3)                           # let the dialog finish building its file list
        target = dlg[-1] if dlg else wid          # the dialog is its own window and has the focus
        xkeys.type_text(target, out2)
        time.sleep(0.2)
        xkeys.press(target, "Return")
        ok = wait_file(out2, t - 1)
        check("--clipboard + Save as", ok)
        if ok:
            got = QImage(out2).convertToFormat(QImage.Format.Format_RGB32)
            check("clipboard picture saved exactly", got == content, f"{got.width()}x{got.height()}")
    proc.terminate()
    proc.wait(5)
    holder.terminate()
    holder.wait(5)
    print(f"hidden e2e: {PASSES[0]} passed, {len(FAILS)} failed")
    return 1 if FAILS else 0


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # noqa: E402
import wire  # noqa: E402,F401  (puts the library on sys.path)
from nfua_common.testing import qt_exit  # noqa: E402


if __name__ == "__main__":
    qt_exit(main())
