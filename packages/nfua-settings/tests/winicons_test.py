#!/usr/bin/env python3
"""Every Settings window as the taskbar sees it (user bug 2026-11-20: the Control Panel's taskbar button was blurry):
each separate window (Settings, Control Panel, System, Mouse Properties) is started as its own process on a private
screen with a window manager; its _NET_WM_ICON must carry a picture of at least 64 px (the taskbar's Large button at
200 %), and its WM_CLASS must be the StartupWMClass of a launcher install.py writes (then the taskbar takes the theme
icon). Sandbox HOME; install.py runs in the sandbox only."""
import os
import re
import subprocess
import sys
import time

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import fixtures  # noqa: E402
fixtures.seed(W)

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


r = subprocess.run([sys.executable, os.path.join(ROOT, "install.py")], capture_output=True, text=True, timeout=60)
check("install.py (sandbox HOME)", r.returncode == 0, r.stdout + r.stderr)
apps = os.path.join(os.environ["HOME"], ".local", "share", "applications")
classes = {}
for n in os.listdir(apps) if os.path.isdir(apps) else []:
    m = re.search(r"^StartupWMClass=(.+)$", open(os.path.join(apps, n)).read(), re.M)
    if m:
        classes[m.group(1).strip()] = n


def windows_of(pid):
    """{wid: (WM_CLASS instance, [icon sizes])} of the viewable windows of process PID."""
    out = subprocess.run(["xwininfo", "-root", "-tree"], capture_output=True, text=True, timeout=10).stdout
    found = {}
    for wid in re.findall(r"^\s+(0x[0-9a-f]+) ", out, re.M):
        pr = subprocess.run(["xprop", "-id", wid, "_NET_WM_PID", "WM_CLASS", "_NET_WM_ICON"], capture_output=True,
                            text=True, timeout=10).stdout
        if ("_NET_WM_PID(CARDINAL) = %d" % pid) not in pr:
            continue
        vis = subprocess.run(["xwininfo", "-id", wid], capture_output=True, text=True, timeout=5).stdout
        if "IsViewable" not in vis:
            continue
        m = re.search(r'WM_CLASS\(STRING\) = "([^"]*)"', pr)
        found[wid] = (m.group(1) if m else "", [int(x) for x in re.findall(r"Icon \((\d+) x \d+\)", pr)])
    return found


run = [sys.executable, os.path.join(ROOT, "run.py")]
for label, args in (("Settings", ["--page", "display"]), ("Control Panel", ["--control"]),
                    ("System", ["--system"]), ("Mouse Properties", ["--mouse"])):
    p = subprocess.Popen(run + args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        found = {}
        end = time.monotonic() + 25
        while time.monotonic() < end and not found:
            time.sleep(0.5)
            found = windows_of(p.pid)
        check("%s: a window is shown" % label, bool(found), str(found))
        for wid, (cls, sizes) in found.items():
            check("%s (%s): its icon reaches X in a size of 64 px or more (%s)" % (label, cls, sizes),
                  sizes and max(sizes) >= 64, str(sizes))
            check("%s: WM_CLASS %s has its own launcher (StartupWMClass)" % (label, cls), cls in classes,
                  "%s not in %s" % (cls, sorted(classes)))
    finally:
        p.terminate()                                    # our own child, by pid
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait(5)
print("winicons: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
sys.stdout.flush()
os._exit(1 if fails else 0)
