"""Paint under a real window manager (run by tests/hidden_xfce.sh with xfwm4 on a private
display): frame, icon and class for the taskbar, start maximized, F11 full screen, the
save prompt on top with keyboard focus, the toast never taking focus, a screenshot.

    python3 tests/xfce_window.py :86 OUTDIR"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DISPLAY = sys.argv[1] if len(sys.argv) > 1 else ":86"
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.expanduser("~/.cache/nfua-paint-test/xfce")
if DISPLAY in (":0", ":0.0"):
    sys.exit("refusing to use the real desktop")
os.makedirs(OUT, exist_ok=True)
ENV = dict(os.environ, DISPLAY=DISPLAY, QT_QPA_PLATFORM="xcb", QT_SCREEN_SCALE_FACTORS="2",
           NFUA_PAINT_CONFIG=os.path.join(OUT, "paint-config.json"), HOME=os.path.join(OUT, "home"))
ENV.pop("QT_SCALE_FACTOR", None)
XENV = dict(ENV, HOME=os.environ.get("REAL_HOME") or os.path.expanduser("~"))
os.makedirs(ENV["HOME"], exist_ok=True)
FAILS = []


PASSES = [0]


def check(name, ok, info=""):
    PASSES[0] += ok is True or bool(ok)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else "  " + str(info)), flush=True)
    if not ok:
        FAILS.append(name)


def run(*cmd):
    return subprocess.run(cmd, env=XENV, capture_output=True, text=True, timeout=20).stdout.strip()


import xkeys  # noqa: E402  (real key presses: the common library's sender)
xkeys.use(DISPLAY)


def xdo(*args):
    return run("xdotool", *args)


def prop(wid, name):
    return run("xprop", "-id", str(wid), name)


def active():
    out = run("xprop", "-root", "_NET_ACTIVE_WINDOW")     # "... # 0x60000e, 0x0" under xfwm4
    try:
        return int(out.split("#")[1].split(",")[0].strip(), 16)
    except (ValueError, IndexError):
        return 0


def frame_of(wid):
    """The WM frame (parent below the root) of a client window."""
    w = int(wid)
    while True:
        out = run("xwininfo", "-children", "-id", str(w))
        parent = [ln for ln in out.splitlines() if "Parent window id:" in ln]
        if not parent:
            return w
        pid = int(parent[0].split("Parent window id:")[1].split()[0], 16)
        if "(the root window)" in parent[0]:
            return w
        w = pid


def wait_for(fn, t=8.0):
    t0 = time.time()
    while time.time() - t0 < t:
        v = fn()
        if v:
            return v
        time.sleep(0.1)
    return None


def real_bus_users():
    """Processes of THIS test (those whose environment names our private display) that carry the
    real session bus address: none may."""
    real = f"unix:path=/run/user/{os.getuid()}/bus"
    bad = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            env = dict(kv.split(b"=", 1) for kv in open(f"/proc/{pid}/environ", "rb").read().split(b"\0") if b"=" in kv)
            comm = open(f"/proc/{pid}/comm").read().strip()
        except (OSError, ValueError):
            continue
        if env.get(b"DISPLAY", b"").decode() == DISPLAY and env.get(b"DBUS_SESSION_BUS_ADDRESS", b"").decode() == real:
            bad.append(f"{pid} {comm}")
    return bad


def activate(wid, t=8.0):
    """Make `wid` the active window and wait (bounded) until _NET_ACTIVE_WINDOW says so: right
    after the window is mapped the WM may still be focusing a window of an earlier step of the
    session.  Returns "" when it is, else a description of what is active instead."""
    wid = int(wid)
    t0 = time.time()
    while time.time() - t0 < t:
        if active() == wid:
            return ""
        xdo("windowactivate", str(wid))
        wait_for(lambda: active() == wid, 0.6)
    a = active()
    return f"{a:#x} {prop(a, 'WM_CLASS')} {prop(a, 'WM_NAME')}" if a else "none"


def main():
    pic = os.path.join(OUT, "xfce-test.png")
    from PyQt6.QtGui import QColor, QImage, QPainter
    img = QImage(1200, 700, QImage.Format.Format_RGB32)
    img.fill(QColor("#ffffff"))
    p = QPainter(img)
    p.fillRect(100, 100, 600, 300, QColor("#2a6f97"))
    p.end()
    img.save(pic)
    proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "paint.py"), pic], env=ENV,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    wid = wait_for(lambda: (xdo("search", "--pid", str(proc.pid), "--onlyvisible", "--name", "Paint").split() or [None])[-1])
    check("window appears", wid is not None)
    if wid is None:
        proc.kill()
        return 1
    time.sleep(1.0)
    wm_class = prop(wid, "WM_CLASS")
    check("WM_CLASS nfua-paint (matches the launcher's StartupWMClass)", '"nfua-paint"' in wm_class, wm_class)
    icon = prop(wid, "_NET_WM_ICON")
    check("window icon set (taskbar / Alt+Tab)", "_NET_WM_ICON(CARDINAL)" in icon and len(icon) > 1000, icon[:80])
    ext = prop(wid, "_NET_FRAME_EXTENTS")
    check("xfwm4 frame around the window", "=" in ext and ext.split("=")[1].strip() != "0, 0, 0, 0", ext)
    state = prop(wid, "_NET_WM_STATE")
    check("starts maximized", "MAXIMIZED_VERT" in state and "MAXIMIZED_HORZ" in state, state)
    bad = real_bus_users()
    check("no process of the test carries the real session bus", not bad and os.environ.get(
        "DBUS_SESSION_BUS_ADDRESS", "") != f"unix:path=/run/user/{os.getuid()}/bus", bad)
    other = activate(wid)
    check("Paint has the keyboard focus", other == "", f"active instead: {other}")
    shot = os.path.join(OUT, "xfce-paint.png")
    run(os.path.join(os.environ.get("REAL_HOME") or os.path.expanduser("~"), ".local/bin/hidden-shot"), shot, DISPLAY)                 # this private display only
    if os.path.exists(shot):
        print("saved", shot)
    # F11 full screen and back.  Sent as keycode 95: in Xvfb's keymap the F11 keysym also
    # sits on the Ctrl+Alt level, and `xdotool key F11` picks a level that needs Alt, so Paint
    # got Alt then F11 (the Alt tap opens Qt's menu bar keyboard navigation, F11 goes there).
    xkeys.press(wid, "F11")
    ok = wait_for(lambda: "FULLSCREEN" in prop(wid, "_NET_WM_STATE"), 4)
    check("F11 = full screen", bool(ok), prop(wid, "_NET_WM_STATE"))
    xkeys.press(wid, "F11")
    ok = wait_for(lambda: "FULLSCREEN" not in prop(wid, "_NET_WM_STATE"), 4)
    check("F11 again leaves full screen", bool(ok))
    # toast never takes the focus
    xkeys.press(wid, "ctrl+shift+c")
    time.sleep(0.4)
    check("toast leaves the focus on Paint", active() == int(wid), f"{active():#x}")
    # save prompt: on top, focused, transient for Paint; Esc = Cancel
    xkeys.press(wid, "ctrl+r")          # rotate = a change
    time.sleep(0.3)
    xkeys.press(wid, "ctrl+q")
    dlg = wait_for(lambda: [x for x in xdo("search", "--pid", str(proc.pid), "--onlyvisible", "--class", "nfua-paint").split()
                            if x != wid] or None, 4)
    check("save prompt shown", bool(dlg))
    if dlg:
        d = dlg[-1]
        check("save prompt has the keyboard focus", active() == int(d), f"{active():#x} vs {int(d):#x}")
        tr = prop(d, "WM_TRANSIENT_FOR")
        check("save prompt belongs to the Paint window", f"{int(wid):#x}" in tr, tr)
        xkeys.press(d, "Escape")
        time.sleep(0.5)
        check("Esc = Cancel: Paint stays", proc.poll() is None and active() == int(wid))
    # Ctrl+Enter finishes: save + copy + window gone, Paint keeps the clipboard, exits after another copy
    xkeys.press(wid, "ctrl+Return")
    gone = wait_for(lambda: not xdo("search", "--pid", str(proc.pid), "--onlyvisible", "--class", "nfua-paint").split(), 6)
    check("Ctrl+Enter saves, copies and closes the window", bool(gone) and QImage(pic).width() == 700)
    subprocess.run([sys.executable, "-c", "import time\nfrom PyQt6.QtWidgets import QApplication\n"
                    "a=QApplication([])\na.clipboard().setText('next')\nt=time.time()\n"
                    "while time.time()-t<1.5: a.processEvents(); time.sleep(0.02)"], env=ENV, timeout=20)
    try:
        proc.wait(8)
    except subprocess.TimeoutExpired:
        proc.kill()
    check("exits with code 0", proc.returncode == 0, proc.returncode)
    err = proc.stderr.read().decode(errors="replace")
    check("no traceback", "Traceback" not in err, err[-600:])
    fh = os.path.join(ENV["HOME"], ".cache", "nfua", "paint", "faulthandler.log")
    check("no faulthandler output", not os.path.exists(fh) or os.path.getsize(fh) == 0)
    print(f"xfce window: {PASSES[0]} passed, {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ.pop("DISPLAY", None)
    from PyQt6.QtWidgets import QApplication
    _app = QApplication(["x"])
    rc = main()
    sys.stdout.flush()
    os._exit(rc)
