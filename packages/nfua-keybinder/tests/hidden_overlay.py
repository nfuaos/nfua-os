#!/usr/bin/python3
"""The key overlay on a hidden screen (inside nfua_hidden only): shown without taking focus,
keys and clicks reach the window below, layer of the held modifiers, toggle, hold, idle end,
full-screen and game guards, screen shot."""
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
from nfua_common.testing import keys, mouse  # noqa: E402
from nfua_common import instance, x11  # noqa: E402

t = Checks("overlay")
DISPLAY = os.environ.get("DISPLAY", "")
num = DISPLAY.split(":")[-1].split(".")[0]
if not num.isdigit() or int(num) < 100:
    print("FAIL not on a hidden screen (%r): nothing done" % DISPLAY)
    sys.exit(t.finish() or 1)
os.environ.pop("NFUA_KEYBINDER_XKB", None)
from nfua_keybinder import overlay  # noqa: E402

W = os.environ["W"]
SHOTS = os.environ.get("NFUA_KEYBINDER_SHOTS") or os.path.join(W, "shots")
os.makedirs(SHOTS, exist_ok=True)
RUN = [sys.executable, os.path.join(REPO, "run.py")]
LOG = os.path.join(W, "victim.log")
procs = []
subprocess.run(["setxkbmap", "-display", DISPLAY, "-layout", "us,ua", "-option", "", "-option", "caps:menu"])


def victim(title="victim", extra_env=None):
    env = dict(os.environ, VICTIM_LOG=LOG, VICTIM_TITLE=title, QT_QPA_PLATFORMTHEME="generic",
               QT_NO_XDG_DESKTOP_PORTAL="1", **(extra_env or {}))
    p = subprocess.Popen([sys.executable, os.path.join(REPO, "tests", "victim.py")], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True, env=env)
    procs.append(p)
    p.stdout.readline()
    wid = keys.find_window(title, 5.0)
    if wid:
        x11.activate(wid)
        keys.wait_active(wid, 3.0)
    return p, wid


def tell(p, line):
    p.stdin.write(line + "\n")
    p.stdin.flush()


def status():
    r = instance.ask(overlay.socket_path(), "STATUS")
    return json.loads(r) if r else None


def wait_for(fn, seconds=6.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.05)
    return None


def start_overlay():
    p = subprocess.Popen(RUN + ["--overlay"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    procs.append(p)
    st = wait_for(lambda: (status() or {}).get("painted") and status())
    return p, st


def ended(p, seconds):
    try:
        p.wait(seconds)
        return p.stdout.read()
    except subprocess.TimeoutExpired:
        return None


vp, vid = victim()
t.ok(vid, "victim window up and active", vid)


def test_show_and_input():
    t.eq(overlay.guard_reason(), None, "guard: a normal window -> may show")
    p, st = start_overlay()
    t.ok(st and st["visible"] and st["masked"] and not st["compositor"], "overlay shown, shaped to the keys (no compositor)", st)
    if not st:
        return
    t.eq(x11.active_window(), vid, "overlay took no focus: the victim stays active")
    keys.down("alt")
    t.ok(wait_for(lambda: (status() or {}).get("layer") == "Alt", 3), "Alt held -> Alt layer", status())
    time.sleep(0.4)
    shot = os.path.join(SHOTS, "overlay-alt.png")
    rc = subprocess.run(["python3", os.path.join(os.environ["NFUA_COMMON"], "nfua_common", "testing", "hidden.py"), "--shot", shot])
    t.ok(rc.returncode == 0 and os.path.isfile(shot), "screen shot with the Alt layer", shot)
    keys.up("alt")
    t.ok(wait_for(lambda: (status() or {}).get("layer") == "no modifier", 3), "released -> no modifier layer")
    x, y, w, h = st["geometry"]
    open(LOG, "w").close()
    mouse.click(x + w // 2, y + int(h * 0.6))
    time.sleep(0.4)
    keys.target(vid)
    keys.press("x")
    time.sleep(0.4)
    got = open(LOG).read()
    t.ok("click" in got, "a click on the overlay reaches the window below", got)
    t.ok("key x" in got, "a key press reaches the window below", got)
    rc = subprocess.run(RUN + ["--overlay"], capture_output=True, text=True, timeout=30)
    t.eq(rc.returncode, 0, "second --overlay = toggle")
    out = ended(p, 3)
    t.ok(out is not None and "toggle" in out, "overlay closed by the toggle", out)


def test_guards():
    p, st = start_overlay()
    t.ok(st, "overlay shown again")
    tell(vp, "full")
    out = ended(p, 4)
    t.ok(out is not None and "guard" in out and "full-screen" in out, "a full-screen window hides it", out)
    wait_for(lambda: overlay.guard_reason(), 3)
    rc = subprocess.run(RUN + ["--overlay"], capture_output=True, text=True, timeout=30)
    t.ok(rc.returncode == 3 and "full-screen" in rc.stderr, "not shown over a full-screen window", rc.stderr)
    tell(vp, "normal")
    wait_for(lambda: overlay.guard_reason() is None, 3)
    gp, gid = victim("game-like", {"SteamGameId": "4242"})
    rc = subprocess.run(RUN + ["--overlay"], capture_output=True, text=True, timeout=30)
    t.ok(rc.returncode == 3 and "a game is active" in rc.stderr, "not shown over a game with a game id", rc.stderr)
    tell(gp, "quit")
    gp.wait(5)
    x11.activate(vid)
    keys.wait_active(vid, 3.0)


def test_hold_and_idle():
    overlay.save_settings({"mode": "hold", "idle_s": 30})
    keys.down("super")
    p, st = start_overlay()
    st = wait_for(lambda: (status() or {}).get("layer") == "Super" and status(), 3) or st
    t.ok(st and st["mode"] == "hold" and st["layer"] == "Super", "hold mode: shown with the Super layer", st)
    keys.up("super")
    out = ended(p, 3)
    t.ok(out is not None and "released" in out, "hold mode: release closes it", out)
    overlay.save_settings({"mode": "toggle", "idle_s": 3})
    p, st = start_overlay()
    t0 = time.monotonic()
    out = ended(p, 8)
    t.ok(out is not None and "idle" in out and time.monotonic() - t0 < 6, "toggle mode: closes after the idle time", out)
    t.eq(overlay.settings(), {"mode": "toggle", "idle_s": 3}, "settings saved in the stand-in config")
    t.eq(subprocess.run(RUN + ["--overlay-status"], capture_output=True, text=True).stdout.strip(), '{"visible": false}',
         "--overlay-status with none shown")


for fn in (test_show_and_input, test_guards, test_hold_and_idle):
    t.section(fn)
for p in procs:
    if p.poll() is None:
        try:
            if p.stdin:
                tell(p, "quit")
        except Exception:
            pass
        try:
            p.wait(3)
        except subprocess.TimeoutExpired:
            p.kill()
sys.exit(t.finish())
