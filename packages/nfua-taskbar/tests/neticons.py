#!/usr/bin/env python3
"""Measure the network icon against its neighbours in the tray, in every state, on the hidden screen.

    tests/hidden.sh <workdir> python3 tests/neticons.py <outdir>

Starts a taskbar with the live part order (tray, network, volume, layout, clock, Action Center),
two stand-in tray applications and the fake nmcli, walks through the network states and writes
    <outdir>/<state>.png    the right end of the bar, 1:1 (screen px)
    <outdir>/measure.json   per state: the ink box of the network icon, of the volume icon, of the
                            tray icons and of the Action Center icon (screen px, y from the bar's top)
Never :0 (hidden.sh).
Not run by the test sweep: a measuring tool for redrawing the icons (the suite checks the ink boxes
itself, section `network` of tests/drive.py).
"""
import json
import os
import subprocess
import sys
import time

from PIL import Image

HERE = os.path.dirname(os.path.realpath(__file__))
TASKBAR = os.path.join(os.path.dirname(HERE), "taskbar.py")
W = os.environ["W"]
OUT = os.path.realpath(sys.argv[1])
assert os.environ.get("DISPLAY") not in (":0", ":0.0", None), "never :0"

WIRED = ("eth0:ethernet:connected:Wired connection 1:/org/freedesktop/NetworkManager/Devices/2\n"
         "lo:loopback:connected (externally):lo:/org/freedesktop/NetworkManager/Devices/1\n")
WLAN = "wlan0:wifi:%s:%s:/org/freedesktop/NetworkManager/Devices/4\n"
AP = "*:Home_5G:%d:WPA2:wlan0:/org/freedesktop/NetworkManager/AccessPoint/5\n"
# state name -> (general, devices, wifi list)
STATES = [
    ("wired", "connected:full:missing:enabled", WIRED, ""),
    ("wired-warn", "connected:limited:missing:enabled", WIRED, ""),
    ("disconnected", "disconnected:none:missing:enabled", "eth0:ethernet:unavailable::/org/x/3\n", ""),
    ("wifi-4", "connected:full:enabled:enabled", WLAN % ("connected", "Home_5G"), AP % 90),
    ("wifi-3", "connected:full:enabled:enabled", WLAN % ("connected", "Home_5G"), AP % 60),
    ("wifi-2", "connected:full:enabled:enabled", WLAN % ("connected", "Home_5G"), AP % 30),
    ("wifi-1", "connected:full:enabled:enabled", WLAN % ("connected", "Home_5G"), AP % 10),
    ("wifi-4-warn", "connected:limited:enabled:enabled", WLAN % ("connected", "Home_5G"), AP % 90),
    ("airplane", "disconnected:none:enabled:disabled", WLAN % ("unavailable", ""), ""),
]


def sh(*argv):
    return subprocess.run(argv, capture_output=True, text=True).stdout.strip()


def state():
    for _ in range(3):
        try:
            return json.loads(sh(sys.executable, TASKBAR, "--status"))
        except ValueError:
            time.sleep(0.3)
    return {}


def wait(cond, seconds=8.0):
    end = time.time() + seconds
    while time.time() < end:
        v = cond()
        if v:
            return v
        time.sleep(0.1)
    return cond()


def ink(im, rect, bar_y, back):
    """Box of the pixels inside `rect` (screen px) that are not the bar's colour: [x, y, w, h]
    with x from the part's left edge and y from the bar's top; plus the count of such pixels."""
    x0, y0, w, h = rect
    xs, ys, n = [], [], 0
    for y in range(y0, y0 + h):
        if im.getpixel((2, y - bar_y)) != back:      # the bar's own top line
            continue
        for x in range(x0, x0 + w):
            if im.getpixel((x, y - bar_y)) != back:
                xs.append(x)
                ys.append(y)
                n += 1
    if not xs:
        return None
    return {"x": min(xs) - x0, "y": min(ys) - bar_y, "w": max(xs) - min(xs) + 1, "h": max(ys) - min(ys) + 1,
            "pixels": n, "part": [w, h]}


def main():
    os.makedirs(OUT, exist_ok=True)
    cfgdir = os.environ["NFUA_TASKBAR_CONFIG_DIR"]
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "config.json"), "w") as f:
        json.dump({"glyphs": "pictures",          # the user's Tray-Net pictures are what this compares
                   "items": ["start", "tasks", "tray", "network", "volume", "layout", "clock", "actioncenter", "peek"],
                   "start": {"command": "true"}, "actioncenter": {"command": "true"},
                   "tray": {"shown": ["alpha", "beta"], "order": ["alpha", "beta"]},
                   "network": {"settings": "true"}}, f)

    def net(general, devices, wifi):
        for name, text in (("general", general + "\n"), ("devices", devices), ("wifi", wifi), ("connections", "")):
            with open(os.path.join(W, "nm-" + name + ".tmp"), "w") as f:
                f.write(text)
            os.replace(os.path.join(W, "nm-" + name + ".tmp"), os.path.join(W, "nm-" + name))
        with open(os.path.join(W, "nm-events"), "a") as f:
            f.write("something changed\n")

    net(*STATES[0][1:])
    procs = [subprocess.Popen([sys.executable, os.path.join(HERE, "fakesni.py"), ident, icon],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
             for ident, icon in (("alpha", "utilities-terminal"), ("beta", "accessories-calculator"))]
    procs.append(subprocess.Popen([sys.executable, TASKBAR], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    result = {}
    try:
        if not wait(lambda: len(state().get("tray", {}).get("icons", {})) == 2, 15):
            print("the taskbar or its tray icons did not come up")
            return 1
        time.sleep(1.0)
        for name, general, devices, wifi in STATES:
            net(general, devices, wifi)
            if not wait(lambda: state().get("network", {}).get("icon") == name, 8):
                print("state %s was not reached (icon %s)" % (name, state().get("network", {}).get("icon")))
                return 1
            time.sleep(0.6)
            st = state()
            bar = st["rect"]
            parts = st["parts"]
            left = min(r[0] for r in st["tray"]["icons"].values()) - 16
            right = parts["actioncenter"][0] + parts["actioncenter"][2]
            shot = os.path.join(OUT, name + ".png")
            sh(sys.executable, os.path.join(HERE, "shot.py"), shot, str(left), str(bar[1]), str(right - left), str(bar[3]))
            im = Image.open(shot).convert("RGB")
            back = im.getpixel((2, bar[3] // 2))

            def box(rect):
                return ink(im, [rect[0] - left, rect[1], rect[2], rect[3]], bar[1], back)
            result[name] = {"crop": [left, bar[1], right - left, bar[3]], "background": back,
                            "network": box(parts["network"]), "volume": box(parts["volume"]),
                            "actioncenter": box(parts["actioncenter"]),
                            "tray": {k: box(r) for k, r in st["tray"]["icons"].items()},
                            "network_x": parts["network"][0] - left, "volume_x": parts["volume"][0] - left}
            n, v = result[name]["network"], result[name]["volume"]
            print("%-13s network ink %sx%s at y %s (part %s)   volume ink %sx%s at y %s" % (
                name, n and n["w"], n and n["h"], n and n["y"], n and n["part"], v and v["w"], v and v["h"], v and v["y"]))
        with open(os.path.join(OUT, "measure.json"), "w") as f:
            json.dump(result, f, indent=1)
        return 0
    finally:
        sh(sys.executable, TASKBAR, "--quit")
        for p in procs:                              # only what this script started, by its own handle
            if p.poll() is None:
                p.terminate()
        for p in procs:
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()


if __name__ == "__main__":
    sys.exit(main())
