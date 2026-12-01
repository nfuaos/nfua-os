#!/usr/bin/env python3
"""A small screen (rule X5, Wave B2 G6): on a 1366 x 768 screen at 100 % with a 40 px taskbar (the stand-in
dock tests/strut.c reserves the strip, so the window manager's work area is 1366 x 728) every window and
dialog fits the work area, frame and title bar included: the main window fresh and with a size saved on a
bigger screen, Fewer details and back, Run new task, Properties, Analyze wait chain, and Set affinity of a
256-processor computer (the processor list scrolls)."""
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *  # noqa: E402,F403

W, H, BAR = 1366, 768, 40


def inside(frame, area):
    x, y, w, h = frame
    ax, ay, aw, ah = area
    return x >= ax and y >= ay and x + w <= ax + aw and y + h <= ay + ah


def workarea(s):
    out = subprocess.run(["xprop", "-root", "_NET_WORKAREA"], env=s.env, capture_output=True, text=True).stdout
    nums = [int(v) for v in out.split("=")[-1].replace(",", " ").split()] if "=" in out else []
    return nums[:4]


def frame_ok(s, label, frame):
    area = [0, 0, W, H - BAR]
    check(f"1366x768: {label} fits the work area (frame {frame})", frame is not None and inside(frame, area), (frame, area))


def x_frame(s, title):
    """The window's frame as the X server has it (the client window from xwininfo plus the window
    manager's _NET_FRAME_EXTENTS: frame and title bar included), by its title on the test's own screen."""
    out = subprocess.run(["xwininfo", "-name", title], env=s.env, capture_output=True, text=True).stdout
    vals = {}
    for line in out.splitlines():
        k, _, v = line.strip().partition(":")
        vals[k] = v.strip()
    try:
        wid = out.split("Window id:")[1].split()[0]
        x, y, w, h = (int(vals[k]) for k in ("Absolute upper-left X", "Absolute upper-left Y", "Width", "Height"))
    except (IndexError, KeyError, ValueError):
        return None
    ext = subprocess.run(["xprop", "-id", wid, "_NET_FRAME_EXTENTS"], env=s.env, capture_output=True, text=True).stdout
    try:
        left, right, top, bottom = (int(v) for v in ext.split("=")[1].split(","))
    except (IndexError, ValueError):
        return None                                   # no frame extents: not placed by the window manager yet
    return [x - left, y - top, w + left + right, h + top + bottom]


def dialog_frame(s, name):
    d = s.wait_dialog(name, 6)
    if d:
        time.sleep(0.5)                               # mapped and placed by the window manager
        d = dict(next((x for x in s.dialogs() if x["name"] == name), d))
        d["frame"] = x_frame(s, d["title"])
    return d


def main_frame(s):
    time.sleep(0.4)
    return x_frame(s, "Task Manager")


def main():
    s = Session(scale="1", screen=f"{W}x{H}", extra_env={"NFUA_TASKMGR_TEST_CPUS": "256"})
    try:
        s.spawn([os.path.join(BUILD, "tm-strut"), str(BAR)])
        ok = wait_for(lambda: workarea(s) == [0, 0, W, H - BAR], 6)
        check("stand-in taskbar: the window manager's work area is 1366 x 728", ok, workarea(s))
        cfg = os.path.join(s.env["XDG_CONFIG_HOME"], "nfua", "taskmgr")
        os.makedirs(cfg, exist_ok=True)
        s.start()
        s.client("--show", "processes")
        time.sleep(0.6)
        d = s.dump()
        check("the app sees the work area", d.get("workArea") == [0, 0, W, H - BAR], d.get("workArea"))
        frame_ok(s, "main window, fresh start", main_frame(s))
        # a size saved on a 4K screen (Fewer details' and More details' own sizes)
        s.tm("fewer", 1)
        time.sleep(0.4)
        frame_ok(s, "Fewer details", main_frame(s))
        s.client("--quit")
        s.app.wait(5)
        ini = os.path.join(cfg, "config.ini")
        text = open(ini).read() if os.path.exists(ini) else ""
        text = "\n".join(l for l in text.splitlines() if not l.startswith(("moreSize", "fewerSize", "geometry")))
        if "[window]" not in text:
            text += "\n[window]\n"
        text = text.replace("[window]\n", "[window]\nmoreSize=@Size(2120 1400)\nfewerSize=@Size(840 1500)\n", 1)
        open(ini, "w").write(text)
        s.start()
        s.client("--show", "processes")
        time.sleep(0.5)
        frame_ok(s, "Fewer details with a size saved on a big screen", main_frame(s))
        s.tm("fewer", 0)
        time.sleep(0.5)
        frame_ok(s, "More details with a size saved on a big screen", main_frame(s))

        s.tm("run")
        d = dialog_frame(s, "runTask")
        frame_ok(s, "Run new task", d and d.get("frame"))
        s.tm("answer", "runTask", "no")

        s.tab("details")
        s.refresh()
        time.sleep(1.2)
        s.tm("tabcmd", "properties", s.app.pid)
        d = dialog_frame(s, "properties")
        frame_ok(s, "Properties", d and d.get("frame"))
        if d:
            s.tm("answer", d["name"], "yes")
            s.tm("answer", d["name"], "close")
        s.tm("tabcmd", "waitchain", s.app.pid)
        d = dialog_frame(s, "waitChain")
        frame_ok(s, "Analyze wait chain", d and d.get("frame"))
        s.tm("answer", "waitChain", "yes")
        s.tm("tabcmd", "affinity", s.app.pid)
        d = dialog_frame(s, "affinity")
        check("Set affinity lists 256 processors (test count)", d and sum(1 for c in d.get("checks", []) if c["name"].startswith("cpu")) == 256,
              d and len(d.get("checks", [])))
        frame_ok(s, "Set affinity with 256 processors", d and d.get("frame"))
        s.tm("answer", "affinity", "no")
    finally:
        s.close()
    return summary("screen")


if __name__ == "__main__":
    sys.exit(main())
