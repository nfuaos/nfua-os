#!/usr/bin/env python3
"""The real viewer under XFCE's window manager (xfwm4) on a private hidden screen
(private Xvfb of tests/gui.sh; never :0): window class/title/frame, full screen via F11, Esc, double-click
and xfwm4's own Alt+F11, info panel + filmstrip, right-click menu.  Skipped when xfwm4
is not installed.

    tests/gui.sh xfce_check      (the harness starts xfwm4, compositor off)"""

import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)
ROOT = os.path.join(os.environ.get("REAL_HOME") or os.path.expanduser("~"), ".cache", "nfua-photoviewer-test")
DISP = os.environ.get("DISPLAY", "")      # the private screen of nfua_common's harness (tests/gui.sh)
if not os.environ.get("NFUA_COMMON_HIDDEN") or DISP in ("", ":0", ":0.0"):
    sys.exit("run this through tests/gui.sh (private screen); never on the real desktop")
BOX = os.path.join(ROOT, "xfce")
shutil.rmtree(BOX, ignore_errors=True)
os.makedirs(BOX)
sys.path.insert(0, PROJ)
import wire  # noqa: E402,F401  (finds nfua_common)
from nfua_common.testing import hidden, keys  # noqa: E402
env = dict(os.environ)
env.update({"DISPLAY": DISP, "QT_QPA_PLATFORM": "xcb", "QT_SCREEN_SCALE_FACTORS": "2",
            "XDG_CURRENT_DESKTOP": "XFCE", "NFUA_PHOTOVIEWER_SERVER": os.path.join(BOX, "v.sock"),
            "NFUA_PHOTOVIEWER_CONFIG": os.path.join(BOX, "cfg.json"),
            "NFUA_PHOTOVIEWER_LOG": os.path.join(BOX, "error.log"),
            "XDG_DATA_HOME": os.path.join(BOX, "xdg-data"), "PYTHONFAULTHANDLER": "1"})
env.pop("CLAUDECODE", None)
assert env["DISPLAY"] not in (":0", ":0.0")
fails = []
ok_count = [0]


def run(*cmd, **kw):
    return subprocess.run(list(cmd), env=env, capture_output=True, text=True, **kw)


def state(wid):
    return run("xprop", "-id", wid, "_NET_WM_STATE").stdout


def place(wid):
    out = run("xwininfo", "-id", wid).stdout
    return tuple(int(next(l.split()[-1] for l in out.splitlines() if k in l))
                 for k in ("Absolute upper-left X", "Absolute upper-left Y", "Width:", "Height:"))


def height(wid):
    out = run("xwininfo", "-id", wid).stdout
    return int(next(l.split()[-1] for l in out.splitlines() if "Height:" in l))


def check(cond, msg):
    print(("ok    " if cond else "FAIL  ") + msg, flush=True)
    if not cond:
        fails.append(msg)
    else:
        ok_count[0] += 1


REAL_BUS = "/run/user/%d/bus" % os.getuid()


def no_real_bus():
    """Everything this test starts (xfwm4, xfconf-query, the viewer) inherits `env`: it must carry the harness's
    private bus and runtime folder, never the user's real ones (/run/user/<uid>/bus)."""
    addr = env.get("DBUS_SESSION_BUS_ADDRESS", "")
    check(bool(addr) and REAL_BUS not in addr, f"test environment has a private session bus ({addr[:60]})")
    check(env.get("XDG_RUNTIME_DIR", "") not in ("", "/run/user/%d" % os.getuid()),
          f"test environment has a private runtime folder ({env.get('XDG_RUNTIME_DIR')})")
    bad = []
    for d in os.listdir("/proc"):                       # any process of this test's screen that holds the real bus
        if not d.isdigit():
            continue
        try:
            e = open(f"/proc/{d}/environ", "rb").read().split(b"\0")
        except OSError:
            continue
        if f"DISPLAY={DISP}".encode() in e and any(REAL_BUS.encode() in x for x in e if x.startswith(b"DBUS_SESSION_BUS_ADDRESS=")):
            bad.append(d)
    check(not bad, f"no process on this test's screen carries the real session bus {bad}")


def main():
    if not shutil.which("xfwm4"):
        print("xfwm4 not installed: skipped")
        return 0
    err = open(os.path.join(BOX, "viewer.err"), "w")
    v = subprocess.Popen([sys.executable, os.path.join(PROJ, "run.py"),
                          os.path.join(ROOT, "corpus", "jpeg_exif_thumb_big.jpg")], env=env, stdout=subprocess.DEVNULL,
                         stderr=err)
    try:
        wid = ""
        for _ in range(60):
            time.sleep(0.1)
            ids = run("xdotool", "search", "--onlyvisible", "--class", "nfua-photoviewer").stdout.split()
            if ids:
                wid = ids[-1]
                break
        check(bool(wid), "window shown under xfwm4")
        no_real_bus()
        if not wid:
            return 1
        time.sleep(1.0)
        props = run("xprop", "-id", wid, "WM_CLASS", "_NET_WM_NAME", "_NET_FRAME_EXTENTS").stdout
        check('"nfua-photoviewer"' in props and "jpeg_exif_thumb_big.jpg - Photo Viewer" in props,
              "class and title")
        check("_NET_FRAME_EXTENTS" in props, "xfwm4 framed the window")
        normal = height(wid)
        home = place(wid)
        run("xdotool", "windowactivate", "--sync", wid)
        # xfwm4's own Alt+F11 is not bound in the harness (its shortcut file is emptied): bind it, as in a session
        run("xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", "/xfwm4/custom/<Alt>F11", "-n", "-t", "string",
            "-s", "fullscreen_key")
        time.sleep(1.0)
        # real keys through nfua_common.testing.keys (`xdotool key` presses Alt_L with every function key here)
        keys.target(int(wid))
        steps = [("F11", True, "F11"), ("F11", False, "F11 again"),
                 ("F11", True, "F11 (before Esc)"), ("Escape", False, "Esc leaves it"),
                 ("alt+F11", True, "xfwm4's own full-screen key (Alt+F11)"),
                 ("alt+F11", False, "Alt+F11 again")]
        for key, full, what in steps:
            keys.press(key)
            time.sleep(0.8)
            s = state(wid)
            h = height(wid)
            check(("FULLSCREEN" in s) == full and (h == 2160) == full, f"{what}: full screen {full} (height {h})")
            if not full:
                check(place(wid) == home, f"{what}: back at the old place {place(wid)} vs {home}")
        for full in (True, False):
            run("xdotool", "mousemove", "--window", wid, "600", "500", "click", "--repeat", "2", "--delay", "80", "1")
            time.sleep(0.8)
            check(("FULLSCREEN" in state(wid)) == full and (height(wid) == 2160) == full,
                  f"double-click: full screen {full} (height {height(wid)})")
        check(place(wid) == home, f"window place back ({place(wid)} vs {home})")
        keys.press("i")
        keys.press("f")
        time.sleep(1.2)
        hidden.shot(os.path.join(BOX, "panels.png"))
        run("xdotool", "mousemove", "--window", wid, "600", "500", "click", "3")
        time.sleep(0.6)
        menus = [m for m in run("xdotool", "search", "--onlyvisible", "--class", "nfua-photoviewer").stdout.split()
                 if m != wid]
        check(bool(menus), "right-click menu opens")
        hidden.shot(os.path.join(BOX, "menu.png"))
        keys.press("Escape")
    finally:
        run(sys.executable, os.path.join(PROJ, "run.py"), "--quit")
        try:
            v.wait(8)
        except subprocess.TimeoutExpired:
            v.kill()
            fails.append("viewer did not quit")
    err.close()
    bad = [l for l in open(os.path.join(BOX, "viewer.err"), errors="replace")
           if any(w in l for w in ("Traceback", "Fatal Python", "Segmentation"))]
    check(v.returncode == 0 and not bad and not os.path.exists(os.path.join(BOX, "error.log")),
          f"clean exit {v.returncode}, no errors {bad[:2]}")
    print(f"{ok_count[0]} passed, {len(fails)} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
