#!/usr/bin/env python3
"""The taskbar and xfwm4's compositor (F12 turns it on and off), on a hidden screen whose xfwm4 can
composite (TB_COMPOSITOR=1 tests/hidden.sh <dir> python3 tests/compositor.py).

Part 1, old-style (XEmbed) tray icons (2026-11-25 desktop hang, Bug 1): the taskbar held a
MANUAL Composite redirect on each icon's holder window, a direct child of the root window. When
compositing was turned on, xfwm4's CompositeRedirectSubwindows(root, Manual) got BadAccess and
xfwm4 quit, again at every respawn: no window manager. Now the holder is redirected automatically
(Composite allows any number of those next to the compositor's manual one). Checked: with an icon
docked, use_compositing false -> true -> false (the sandbox's xfconf, as F12 does) leaves the
same xfwm4 running, _NET_WM_CM_S0 comes and goes, the icon keeps its picture and clicks still
reach the program with the compositor on and off.

Part 2, geometry.json at a fractional shell scale (H-21): a taskbar signed in at 150 % (shell scale
1.5 pinned, GTK at its whole scale 1) writes "scale": 1.5 (was GTK's 1), "gtk_scale": 1, a 60 px
classic bar (40 x 1.5) and no old "style" value.

Never :0; xfconf changes only reach the sandbox's own xfconfd (private bus, throwaway HOME)."""
import json
import os
import subprocess
import sys
import time

DISPLAY = os.environ.get("DISPLAY")
assert DISPLAY not in (":0", ":0.0", None, ""), "never :0"
W = os.environ["W"]
HERE = os.path.dirname(os.path.realpath(__file__))
TASKBAR = os.path.join(HERE, "..", "taskbar.py")
XDO = "/usr/bin/xdotool"            # mouse only
results = []
procs = []


def sh(*argv, **kw):
    return subprocess.run(argv, capture_output=True, text=True, **kw).stdout.strip()


def spawn(*argv, **kw):
    p = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
    procs.append(p)
    return p


def wait(cond, timeout=6.0, step=0.1):
    end = time.time() + timeout
    v = None
    while time.time() < end:
        try:
            v = cond()
        except Exception:
            v = None
        if v:
            return v
        time.sleep(step)
    return v


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, ("   [%s]" % (detail,)) if detail and not ok else ""), flush=True)
    return bool(ok)


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def state(env=None):
    out = sh(sys.executable, TASKBAR, "--status", env=env)
    return json.loads(out)


def click(rect, button=1):
    x, y = rect[0] + rect[2] // 2, rect[1] + rect[3] // 2
    sh(XDO, "mousemove", str(x), str(y))
    time.sleep(0.1)
    sh(XDO, "click", str(button))
    time.sleep(0.3)


def own_pids(comm):
    """Pids of processes named COMM on THIS hidden screen (DISPLAY in their environment): the real
    desktop and other test screens run the same programs."""
    out = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open("/proc/%s/comm" % pid) as f:
                if f.read().strip() != comm:
                    continue
            with open("/proc/%s/environ" % pid, "rb") as f:
                env = f.read().split(b"\0")
        except OSError:
            continue
        if ("DISPLAY=" + DISPLAY).encode() in env:
            out.append(int(pid))
    return sorted(out)


def cm_owner():
    """The window holding _NET_WM_CM_S0 (the compositing manager's selection), 0 = none."""
    import ctypes
    x = ctypes.CDLL("libX11.so.6")
    x.XOpenDisplay.restype = ctypes.c_void_p
    x.XInternAtom.restype = ctypes.c_ulong
    x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    x.XGetSelectionOwner.restype = ctypes.c_ulong
    x.XGetSelectionOwner.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    x.XCloseDisplay.argtypes = [ctypes.c_void_p]
    d = x.XOpenDisplay(DISPLAY.encode())
    try:
        return x.XGetSelectionOwner(d, x.XInternAtom(d, b"_NET_WM_CM_S0", 0))
    finally:
        x.XCloseDisplay(d)


def compositing(on):
    sh("xfconf-query", "-c", "xfwm4", "-p", "/general/use_compositing", "-s", "true" if on else "false")


def start(env):
    p = spawn(sys.executable, TASKBAR, env=env)
    ok = wait(lambda: state(env).get("rect"), 15)
    return p, ok


def stop(p, env):
    sh(sys.executable, TASKBAR, "--quit", env=env)
    if not wait(lambda: p.poll() is not None, 6):
        p.terminate()
        wait(lambda: p.poll() is not None, 3)


def write_config(extra=None):
    cfg = {"items": ["start", "tasks", "tray", "volume", "actioncenter", "peek"],
           "start": {"command": "true"}, "actioncenter": {"command": "true"},
           "tray": {"shown": ["legacyapp"]}, "volume": {"media_keys": False, "osd": False},
           "search": {"mode": "hidden"}, "taskview": {"shown": False}}
    cfg.update(extra or {})
    d = os.environ["NFUA_TASKBAR_CONFIG_DIR"]
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "config.json"), "w") as f:
        json.dump(cfg, f)


# ------------------------------------------------------------------ part 1: XEmbed icons and the compositor
def xembed_part():
    env = dict(os.environ)
    write_config()
    wm = wait(lambda: own_pids("xfwm4"), 8)
    if not check("xfwm4 runs on the hidden screen, able to composite", wm and cm_owner(), (wm, cm_owner())):
        return
    wm = wm[0]
    compositing(False)
    check("compositing off: _NET_WM_CM_S0 has no owner", wait(lambda: cm_owner() == 0, 6), cm_owner())
    tb, up = start(env)
    if not check("taskbar starts", up, read(os.environ["NFUA_TASKBAR_LOG"])[-800:]):
        return stop(tb, env)
    xlog = os.path.join(W, "xembed-comp.log")
    app = spawn(sys.executable, os.path.join(HERE, "fakexembed.py"), "legacyapp", "dialog-information", xlog)
    tr = wait(lambda: "legacyapp" in state()["tray"]["shown"] and state()["tray"], 10)
    check("an old-style icon docks (compositor off)", bool(tr) and "embedded True" in read(xlog),
          tr and tr.get("xembed"))
    check("... and its picture is read", wait(lambda: state()["tray"]["xembed"]["icons"][0]["picture"], 8),
          state()["tray"]["xembed"])

    def clicks(when):
        r = wait(lambda: state()["tray"]["icons"].get("legacyapp"), 5)
        if not check("the icon is on the bar (%s)" % when, r, state()["tray"]):
            return
        n = read(xlog).count("legacyapp activate")
        click(r)
        check("a left click still reaches the program (%s)" % when,
              wait(lambda: read(xlog).count("legacyapp activate") > n, 5), read(xlog)[-300:])

    clicks("compositor off")
    compositing(True)
    check("compositing on with an icon docked: xfwm4 takes _NET_WM_CM_S0", wait(lambda: cm_owner() != 0, 6), cm_owner())
    time.sleep(1.0)                                     # xfwm4 died within ~2 ms of the request before the fix
    check("... and the same xfwm4 keeps running (no BadAccess exit)", own_pids("xfwm4") == [wm], (wm, own_pids("xfwm4")))
    check("the icon is still docked with its picture (compositor on)",
          wait(lambda: state()["tray"]["xembed"]["icons"] and state()["tray"]["xembed"]["icons"][0]["picture"], 6),
          state()["tray"]["xembed"])
    clicks("compositor on")
    compositing(False)
    check("compositing off again: _NET_WM_CM_S0 goes", wait(lambda: cm_owner() == 0, 6), cm_owner())
    time.sleep(0.5)
    check("... the same xfwm4 still runs", own_pids("xfwm4") == [wm], (wm, own_pids("xfwm4")))
    clicks("compositor off again")
    compositing(True)                                   # and once more on: the holder of an icon
    check("on once more: _NET_WM_CM_S0 back, same xfwm4",  # docked while composited is no problem either
          wait(lambda: cm_owner() != 0, 6) and own_pids("xfwm4") == [wm], (cm_owner(), own_pids("xfwm4")))
    app2 = spawn(sys.executable, os.path.join(HERE, "fakexembed.py"), "secondapp", "dialog-warning", xlog)
    check("an icon docked while the compositor runs gets its picture",
          wait(lambda: any(i["id"] == "secondapp" and i["picture"] for i in state()["tray"]["xembed"]["icons"]), 10),
          state()["tray"]["xembed"])
    compositing(False)
    check("... and turning the compositor off then leaves xfwm4 running",
          wait(lambda: cm_owner() == 0, 6) and own_pids("xfwm4") == [wm], (cm_owner(), own_pids("xfwm4")))
    for p in (app, app2):
        p.terminate()
    check("the icons go when their programs quit", wait(lambda: not state()["tray"]["xembed"]["icons"], 8),
          state()["tray"]["xembed"])
    stop(tb, env)


# ------------------------------------------------------------------ part 2: geometry.json at 150 %
def geometry_part():
    env = dict(os.environ, NFUA_SHELL_SCALE="1.5", GDK_SCALE="1",
               NFUA_TASKBAR_GEOMETRY_FILE=os.path.join(W, "geometry-150.json"))
    try:
        os.remove(env["NFUA_TASKBAR_GEOMETRY_FILE"])
    except OSError:
        pass
    write_config()
    tb, up = start(env)
    if not check("taskbar starts signed in at 150 % (shell scale 1.5, GTK 1)", up, read(os.environ["NFUA_TASKBAR_LOG"])[-800:]):
        return stop(tb, env)
    g = wait(lambda: json.loads(read(env["NFUA_TASKBAR_GEOMETRY_FILE"]) or "null"), 8) or {}
    check("geometry.json: \"scale\" is the shell scale in force, 1.5 (H-21: was GTK's 1)", g.get("scale") == 1.5, g.get("scale"))
    check("geometry.json: \"gtk_scale\" 1", g.get("gtk_scale") == 1, g.get("gtk_scale"))
    check("geometry.json: the classic bar is 60 logical px high (40 x 1.5, H-20)", g.get("height") == 60, g.get("height"))
    check("... and 60 screen px on the screen", (g.get("rect") or [0, 0, 0, 0])[3] == 60, g.get("rect"))
    check("geometry.json: look classic, no old \"style\" value", g.get("look") == "classic" and "style" not in g, g)
    stop(tb, env)


def main():
    try:
        xembed_part()
        geometry_part()
    finally:
        compositing(False)
        for p in procs:
            if p.poll() is None:
                p.terminate()
    log = read(os.environ["NFUA_TASKBAR_LOG"])
    bad = [ln for ln in log.split("\n") if "Traceback" in ln or "unhandled error" in ln]
    check("no errors in the taskbar log", not bad, "; ".join(bad[:3]))
    failed = [n for n, ok in results if not ok]
    print("\n%d checks, %d failed" % (len(results), len(failed)))
    for n in failed:
        print("  FAILED:", n)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
