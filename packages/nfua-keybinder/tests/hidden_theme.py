#!/usr/bin/python3
"""Both looks on a hidden screen (inside nfua_hidden only): the window and the key overlay in
dark and light, chosen by the shell's apps mode (follow) and by the app's own pinned choice;
pixel checks on screen shots; --status reports the theme."""
import json
import os
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, REPO)
from nfua_keybinder import lib  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402
from nfua_common.testing import hidden, keys  # noqa: E402
from nfua_common import instance  # noqa: E402

t = Checks("theme")
DISPLAY = os.environ.get("DISPLAY", "")
num = DISPLAY.split(":")[-1].split(".")[0]
if not num.isdigit() or int(num) < 100:
    print("FAIL not on a hidden screen (%r): nothing done" % DISPLAY)
    sys.exit(t.finish() or 1)
os.environ.pop("NFUA_KEYBINDER_XKB", None)
from nfua_keybinder import look, overlay  # noqa: E402
from PyQt6.QtGui import QColor, QImage  # noqa: E402

W = os.environ["W"]
SHOTS = os.environ.get("NFUA_KEYBINDER_SHOTS") or os.path.join(W, "shots")
os.makedirs(SHOTS, exist_ok=True)
RUN = [sys.executable, os.path.join(REPO, "run.py")]
subprocess.run(["setxkbmap", "-display", DISPLAY, "-layout", "us,ua", "-option", "", "-option", "caps:menu"])


def env_for(apps_mode):
    return dict(os.environ, NFUA_SHELL_THEME=apps_mode)


def wait_for(fn, seconds=8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.05)
    return None


def near(a, b, tol=40):
    return abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue()) <= tol


def stats(img, rect=None, step=4):
    """{"light": share of pixels with lightness > 200, "dark": share < 60, "colours": {name: count}}
    (names of both tables; the dark one's with "d_" in front)."""
    x0, y0, w, h = rect or (0, 0, img.width(), img.height())
    want = []
    for pre, tab in (("", look.TABLES["light"]), ("d_", look.TABLES["dark"])):
        for k, v in tab.items():
            if isinstance(v, str) and v.startswith("#"):
                q = QColor(v)
                want.append((pre + k, q.red(), q.green(), q.blue()))
    n = light = dark = 0
    counts = dict.fromkeys((k for k, *_ in want), 0)
    for y in range(max(0, y0), min(img.height(), y0 + h), step):
        for x in range(max(0, x0), min(img.width(), x0 + w), step):
            px = img.pixel(x, y)
            r, g, b = (px >> 16) & 255, (px >> 8) & 255, px & 255
            n += 1
            li = (max(r, g, b) + min(r, g, b)) / 2
            light += li > 200
            dark += li < 60
            for k, wr, wg, wb in want:
                if abs(r - wr) + abs(g - wg) + abs(b - wb) <= 24:
                    counts[k] += 1
    return {"light": light / max(1, n), "dark": dark / max(1, n), "colours": counts, "n": n}


def window_run(apps_mode, label, expect):
    p = subprocess.Popen(RUN + ["--layer", "alt", "--key", "AC02"], env=env_for(apps_mode),
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        try:
            wid = keys.find_window("Key Binder", 15.0)
        except RuntimeError:
            wid = None
        t.ok(wid, "%s: window appears" % label)
        if not wid:
            return
        t.ok(hidden.wait_painted(wid, 10), "%s: window painted" % label)
        time.sleep(0.6)
        path = os.path.join(SHOTS, "theme-window-%s.png" % label)
        t.ok(hidden.shot(path, wid), "%s: window shot" % label, path)
        img = QImage(path)
        t.ok(not img.isNull(), "%s: shot readable" % label)
        if img.isNull():
            return
        c = look.TABLES[expect]
        corner = img.pixelColor(4, 4)
        t.ok(near(corner, QColor(c["bg"]), 6), "%s: window background is the %s one" % (label, expect), (corner.name(), c["bg"]))
        s = stats(img)
        pre = "" if expect == "light" else "d_"
        if expect == "light":
            t.ok(s["light"] > 0.6 and s["dark"] < 0.15, "%s: a light window" % label, (s["light"], s["dark"]))
        else:
            t.ok(s["dark"] > 0.6 and s["light"] < 0.15, "%s: a dark window" % label, (s["light"], s["dark"]))
        cc = s["colours"]
        t.ok(cc[pre + "text"] > 60, "%s: legends / text in the text colour" % label, cc[pre + "text"])
        t.ok(cc[pre + "select"] > 30, "%s: title + selected key in the select colour" % label, cc[pre + "select"])
        t.ok(cc[pre + "key_top"] + cc[pre + "key_bottom"] > 300, "%s: key caps in the cap colours" % label,
             (cc[pre + "key_top"], cc[pre + "key_bottom"]))
        other = "d_" if expect == "light" else ""
        t.ok(cc[other + "bg"] < s["n"] * 0.02, "%s: no background of the other look" % label, cc[other + "bg"])
    finally:
        p.terminate()
        try:
            out = p.communicate(timeout=5)[0]
        except subprocess.TimeoutExpired:
            p.kill()
            out = p.communicate()[0]
        t.ok("Traceback" not in (out or ""), "%s: no traceback" % label, (out or "")[-600:])


def status_theme(apps_mode):
    r = subprocess.run(RUN + ["--status"], capture_output=True, text=True, env=env_for(apps_mode), timeout=60)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {"error": r.stdout + r.stderr}


def overlay_status():
    r = instance.ask(overlay.socket_path(), "STATUS")
    return json.loads(r) if r else None


def overlay_run(apps_mode, label, expect):
    p = subprocess.Popen(RUN + ["--overlay"], env=env_for(apps_mode), stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True)
    try:
        st = wait_for(lambda: (overlay_status() or {}).get("painted") and overlay_status())
        t.ok(st and st.get("theme") == expect, "%s: overlay shown in %s" % (label, expect), st)
        if not st:
            return
        time.sleep(0.5)
        path = os.path.join(SHOTS, "theme-overlay-%s.png" % label)
        t.ok(hidden.shot(path), "%s: overlay shot" % label, path)
        img = QImage(path)
        if img.isNull():
            t.ok(False, "%s: overlay shot readable" % label)
            return
        x, y, w, h = st["geometry"]
        c = look.TABLES[expect]
        pre = "" if expect == "light" else "d_"
        s = stats(img, (x, y + int(h * 0.15), w, int(h * 0.8)))
        cc = s["colours"]
        t.ok(cc[pre + "key_top"] + cc[pre + "key_bottom"] > 400, "%s: overlay key caps in the %s cap colours" % (label, expect),
             (cc[pre + "key_top"], cc[pre + "key_bottom"]))
        t.ok(cc[pre + "text"] > 30, "%s: overlay legends in the text colour" % label, cc[pre + "text"])
        other = "d_" if expect == "light" else ""
        # cap tops only: each look's text colour is close to the other look's cap bottom
        t.ok(cc[other + "key_top"] < 20, "%s: no caps of the other look" % label, cc[other + "key_top"])
        hs = stats(img, (x, y, w, max(10, int(h * 0.11))), step=2)["colours"]
        t.ok(hs[pre + "board"] > 30, "%s: header pill in the board colour %s" % (label, c["board"]), hs[pre + "board"])
    finally:
        subprocess.run(RUN + ["--overlay"], capture_output=True, text=True, env=env_for(apps_mode), timeout=30)
        try:
            out = p.communicate(timeout=5)[0]
        except subprocess.TimeoutExpired:
            p.kill()
            out = p.communicate()[0]
        t.ok("Traceback" not in (out or ""), "%s: overlay without a traceback" % label, (out or "")[-600:])


def test_follow():
    t.eq(look.setting(), "follow", "default choice: follow the apps setting")
    for mode in ("dark", "light"):
        st = status_theme(mode)
        t.ok(st.get("theme") == mode and st.get("theme_setting") == "follow" and st.get("theme_has_light"),
             "--status follows apps=%s" % mode, {k: v for k, v in st.items() if k.startswith("theme")})
        window_run(mode, "follow-" + mode, mode)
        overlay_run(mode, "follow-" + mode, mode)


def test_pinned():
    look.save_setting("light")
    try:
        st = status_theme("dark")
        t.ok(st.get("theme") == "light" and st.get("theme_setting") == "light", "--status: pinned light over apps dark",
             {k: v for k, v in st.items() if k.startswith("theme")})
        window_run("dark", "pinned-light", "light")
        overlay_run("dark", "pinned-light", "light")
        look.save_setting("dark")
        window_run("light", "pinned-dark", "dark")
    finally:
        look.save_setting("follow")


for fn in (test_follow, test_pinned):
    t.section(fn)
print("shots: %s" % SHOTS)
testing.qt_exit(t)
