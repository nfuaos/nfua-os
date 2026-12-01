"""The resident wheel on a private hidden 4K screen at 200 % (run through nfua_hidden):
opening time, place under the pointer, round shape, mouse / key / cancel paths, the apply
process on stand-ins, Normal, idle cost, pictures.   wheel_test.py dark|light"""
import json
import math
import os
import signal
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
PASS = sys.argv[1] if len(sys.argv) > 1 else "dark"
os.environ["NFUA_SHELL_THEME"] = PASS
from nfua_presets import wire  # noqa: E402,F401
from nfua_common import automation, instance, testing  # noqa: E402
for k in [k for k in os.environ if automation.is_marker(k)]:
    del os.environ[k]
testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402
from nfua_common.testing import hidden, keys, mouse  # noqa: E402
from nfua_presets import APP  # noqa: E402
from nfua_presets.ui.wheel import OUTER_BOUND, R_BLADE_IN, R_BLADE_OUT, R_IN, R_OUT, R_RIM, index_for_angle, short, slice_angles_for  # noqa: E402
import standins  # noqa: E402

t = Checks("wheel-" + PASS)
SHOTS = os.path.join(HERE, "shots")
os.makedirs(SHOTS, exist_ok=True)
TOP = os.path.join(os.environ["HOME"], "presets-test")
os.makedirs(TOP)
env = standins.make(TOP)
UNIT_ENV = dict(env)                          # --daemon as autostart starts it (outside its unit)
env["NFUA_PRESETS_IN_UNIT"] = "1"             # the wheel itself is tested as if inside its unit
SOCK = instance.socket_path(APP)
SCALE = 2
# the frame cap probe: GE-Proton's user_settings.py (environment.d no longer gets the cap, 2026-11-20)
ENVD = os.path.join(TOP, "home", ".steam/debian-installation/compatibilitytools.d/GE-Proton-test/user_settings.py")
ORIG_ENVD = open(ENVD).read()


def status():
    r = instance.ask(SOCK, "STATUS")
    return json.loads(r) if r else {}


def wait(cond, secs=5.0, step=0.01):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        v = cond()
        if v:
            return v
        time.sleep(step)
    return cond()


def state():
    try:
        return json.load(open(os.path.join(TOP, "home", ".local/state/nfua/presets/state.json")))
    except (OSError, ValueError):
        return {}


def open_wheel():
    t0 = time.time()
    instance.ask(SOCK, "WHEEL")
    st = wait(lambda: (lambda s: s if s.get("wheel", {}).get("painted_at") else None)(status()), 5)
    t1 = time.time()
    w = (st or {}).get("wheel", {})
    return w, (t1 - t0) * 1000


def grabbed():
    return wait(lambda: all(status().get("wheel", {}).get("grabbed", {}).values()) or None, 3)


def centre_dev(w):
    x, y, ww, hh = w["geometry"]
    return (x + ww / 2) * SCALE, (y + hh / 2) * SCALE


daemon = subprocess.Popen([sys.executable, os.path.join(HERE, "run.py"), "--daemon"], env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
try:
    t.ok(wait(lambda: instance.ask(SOCK, "PING") is not None, 15), "the resident wheel answers")
    st = status()
    t.eq(st.get("wheel", {}).get("visible"), False, "starts hidden")
    t.eq(st.get("theme"), PASS, "follows the %s mode" % PASS)

    # -- opening time and place --------------------------------------------------------------
    mouse.move(1920, 1080)
    times, client = [], []
    for _ in range(6):
        w, ms = open_wheel()
        times.append(w.get("open_ms") or 9999)
        client.append(ms)
        instance.ask(SOCK, "CANCEL")
        wait(lambda: not status()["wheel"]["visible"], 2)
    med = statistics.median(times[1:])
    print("open times (ms, request to first paint):", times, "client round trip:", [round(c) for c in client])
    t.ok(med < 100, "opens in under 100 ms (median %.1f ms)" % med)
    w, _ms = open_wheel()
    cx, cy = centre_dev(w)
    t.ok(abs(cx - 1920) <= 2 and abs(cy - 1080) <= 2, "centred under the pointer (%d, %d)" % (cx, cy))
    t.eq(w.get("presets"), ["max-fps", "smooth", "normal"], "three fixed Beta 1 slices, from the top clockwise")
    grabbed()
    mouse.move(cx, cy)                                      # pointer on the centre: no slice highlighted
    wait(lambda: status()["wheel"]["hover"] == "centre", 2)
    time.sleep(0.1)
    shot = os.path.join(SHOTS, "wheel-%s.png" % PASS)
    hidden.shot(shot)
    from PyQt6.QtGui import QColor, QImage  # noqa: E402
    img = QImage(shot)
    # -- the three Split Arc Blades: 60 deg CCW orientation, true resting colours, transparent gaps (at 2x) --
    from nfua_presets.ui.wheel import _mix  # noqa: E402
    far_col = img.pixelColor(200, 200)
    far = far_col.name()
    want_col = {"max-fps": "#ff374b", "smooth": "#a855f7", "normal": "#48515d"}
    for pid, axis, where in (("max-fps", 150, "top-left"), ("smooth", 30, "top-right"), ("normal", 270, "bottom")):
        exp = QColor(want_col[pid])
        got = []
        for off in (-30, 30):                               # beside the label, inside the blade
            a = math.radians(axis + off)
            r = (R_BLADE_IN + 14) * SCALE
            px = img.pixelColor(int(cx + r * math.cos(a)), int(cy - r * math.sin(a)))
            got.append(max(abs(px.red() - exp.red()), abs(px.green() - exp.green()), abs(px.blue() - exp.blue())))
        t.ok(max(got) <= 8, "%s blade: %s in its true colour %s (off by %s)" % (where, pid, want_col[pid], got))
    # 12 o'clock vertical seam gap & hub gap show the screen behind (no opaque background circle)
    seam_top = img.pixelColor(int(cx), int(cy - (R_BLADE_IN + 20) * SCALE)).name()
    t.eq(seam_top, far, "12 o'clock vertical seam gap shows transparent background behind wheel")
    hub_gap = img.pixelColor(int(cx), int(cy - ((R_IN + R_BLADE_IN) / 2.0) * SCALE)).name()
    t.eq(hub_gap, far, "hub gap shows transparent background behind wheel")
    x0, y0 = int(cx - OUTER_BOUND * SCALE), int(cy - OUTER_BOUND * SCALE)
    corner = img.pixelColor(x0 + 6, y0 + 6).name()
    t.eq(corner, far, "round: the box corner shows what is behind (XShape)")
    a150 = math.radians(150)
    inside = img.pixelColor(int(cx + (R_BLADE_IN + 14) * SCALE * math.cos(a150)),
                             int(cy - (R_BLADE_IN + 14) * SCALE * math.sin(a150))).name()
    t.ok(inside != far, "a blade is drawn inside the circle (%s)" % inside)
    img.copy(x0 - 20, y0 - 20, 2 * OUTER_BOUND * SCALE + 40, 2 * OUTER_BOUND * SCALE + 40).save(shot)

    # -- hover by direction (60 deg CCW 3-slice) and click ------------------------------------
    r_mid = (R_BLADE_IN + R_BLADE_OUT) / 2.0 * SCALE
    top_left_slice = (cx + r_mid * math.cos(math.radians(150)), cy - r_mid * math.sin(math.radians(150)))
    mouse.move(*top_left_slice)
    t.ok(wait(lambda: status()["wheel"]["hover"] == 0, 2), "pointer on top-left blade (150 deg): Max FPS highlighted")
    mouse.move(cx + 3 * R_OUT * SCALE, cy + 30)              # far to the right, outside the wheel
    t.ok(wait(lambda: status()["wheel"]["hover"] is None, 2), "far outside: nothing highlighted")
    mouse.move(cx + 1.4 * R_OUT * SCALE * math.cos(math.radians(30)),
               cy - 1.4 * R_OUT * SCALE * math.sin(math.radians(30)))    # flick top-right
    t.ok(wait(lambda: status()["wheel"]["hover"] == 1, 2), "a flick to top-right: Max smoothness highlighted")
    mouse.move(*top_left_slice)
    wait(lambda: status()["wheel"]["hover"] == 0, 2)
    img2 = os.path.join(SHOTS, "wheel-%s-hover.png" % PASS)
    hidden.shot(img2)
    full = QImage(img2)
    full.copy(x0 - 20, y0 - 20, 2 * OUTER_BOUND * SCALE + 40, 2 * OUTER_BOUND * SCALE + 40).save(img2)
    hot_exp = _mix("#ff374b", "#ffffff", 0.14)
    hot_px = full.pixelColor(int(cx + (R_BLADE_IN + 14) * SCALE * math.cos(math.radians(170))),
                             int(cy - (R_BLADE_IN + 14) * SCALE * math.sin(math.radians(170))))
    t.ok(max(abs(hot_px.red() - hot_exp.red()), abs(hot_px.green() - hot_exp.green()),
             abs(hot_px.blue() - hot_exp.blue())) <= 8,
         "the highlighted top-left blade is brightened (%s vs %s)" % (hot_px.name(), hot_exp.name()))
    mouse.move(cx, cy + 1.4 * R_OUT * SCALE)                 # a flick straight down (270 deg)
    t.ok(wait(lambda: status()["wheel"]["hover"] == 2, 2), "a flick down: Normal highlighted")
    mouse.move(*top_left_slice)
    wait(lambda: status()["wheel"]["hover"] == 0, 2)
    mouse.click(*top_left_slice)
    t.ok(wait(lambda: status()["wheel"]["last"] == ["chosen", "max-fps"], 3), "click: Max FPS chosen")
    t.eq(status()["wheel"]["visible"], False, "the wheel closes at once")
    t.ok(wait(lambda: state().get("active") == "max-fps", 20), "the apply process ran: Max FPS in force")
    t.eq(standins.state(TOP, "nfua-gamemode")["on"], False, "Max FPS leaves Game Mode untouched (decoupled)")
    t.eq(standins.state(TOP, "nfua-power")["active"], "performance", "M-201: Max FPS switched nfua-power to performance")
    t.ok('"DXVK_FRAME_RATE": "0"' in open(ENVD).read(), "frame cap file changed (stand-in home)")
    t.ok(wait(lambda: any(c[:3] == ["nfua-osd", "text", "Max FPS"] for c in standins.calls(TOP)), 5),
         "on-screen confirmation shown")
    t.eq(standins.state(TOP, "nfua-taskbar")["on"], ["preset-max-fps"], "Start logo state: preset-max-fps on")

    # -- keys ------------------------------------------------------------------------------------
    mouse.move(1920, 1080)
    open_wheel()
    t.ok(grabbed(), "pointer and keyboard grabbed")
    keys.press("2")
    t.ok(wait(lambda: status()["wheel"]["last"] == ["chosen", "smooth"], 3), "key 2: Max smoothness chosen")
    t.ok(wait(lambda: state().get("active") == "smooth", 20), "Max smoothness in force")
    t.ok('"DXVK_FRAME_RATE": "157"' in open(ENVD).read(), "cap 157 at the stand-in's 160 Hz (Hz - 3)")
    n_apply = len(status()["applied"])

    for how, act in (("escape", lambda w: keys.press("Escape")),
                     ("centre", lambda w: mouse.click(*centre_dev(w))),
                     ("right button", lambda w: mouse.click(*top_left_slice, button=3)),
                     ("outside", lambda w: mouse.click(150, 150))):
        mouse.move(1920, 1080)
        w, _ms = open_wheel()
        grabbed()
        act(w)
        t.ok(wait(lambda: status()["wheel"]["last"] == ["cancelled", how], 3), "cancel by %s" % how)
        if how == "right button":
            t.ok(wait(lambda: (status().get("editor") or {}).get("tab") == "wheel" and status()["visible"], 5),
                 "the right button opens Start button & wheel on its Wheel tab")
            instance.ask(SOCK, "CLOSE-EDITOR")
            t.ok(wait(lambda: not status()["visible"], 3), "...closed again (test)")
    t.eq(len(status()["applied"]), n_apply, "cancelling applies nothing")

    mouse.move(1920, 1080)
    open_wheel()
    grabbed()
    for k in ("Right", "Right", "Right", "Return"):
        keys.press(k)
    t.ok(wait(lambda: status()["wheel"]["last"] == ["chosen", "normal"], 3), "arrows + Enter: Normal chosen")
    t.ok(wait(lambda: state().get("active") == "normal", 20), "Normal in force")
    t.eq(open(ENVD).read(), ORIG_ENVD, "Normal: the frame cap file is as before the first preset")
    t.eq(standins.state(TOP, "nfua-gamemode")["on"], False, "Normal: Game Mode back off")
    t.eq(standins.state(TOP, "nfua-power")["active"], "balanced", "M-201: Normal restored nfua-power to balanced")
    t.eq(standins.state(TOP, "nfua-taskbar")["on"], [], "Normal: no Start logo glow")

    # -- M-196: Max beauty is hidden from the wheel; key 4 does nothing on 3-slice Beta 1 wheel ---
    mouse.move(1920, 1080)
    w, _ms = open_wheel()
    grabbed()
    keys.press("4")
    time.sleep(0.2)
    t.eq(status()["wheel"]["visible"], True, "key 4 ignored on 3-slice Beta 1 wheel (no Max beauty)")
    instance.ask(SOCK, "CANCEL")
    wait(lambda: not status()["wheel"]["visible"], 2)

    # -- edge of the screen, pointer held by another client -----------------------------------
    mouse.move(4, 4)
    w, _ms = open_wheel()
    t.eq(w["geometry"][:2], [0, 0], "at the screen corner the wheel stays on screen")
    instance.ask(SOCK, "CANCEL")
    mouse.move(1920, 1080)
    mouse.down(2)                                  # as the desktop's middle press: the button is still down
    w, _ms = open_wheel()
    time.sleep(0.15)
    mouse.up(2)
    t.ok(grabbed(), "grabs succeed once the middle button is released")
    instance.ask(SOCK, "CANCEL")

    # -- the rim over a white page: blends into what is under it, no opaque background circle --------
    from nfua_common import theme  # noqa: E402
    subprocess.run(["xsetroot", "-solid", "white"], env=dict(os.environ))   # this hidden screen only
    mouse.move(1920, 1080)
    w, _ms = open_wheel()
    grabbed()
    cx, cy = centre_dev(w)
    mouse.move(cx, cy)
    wait(lambda: status()["wheel"]["hover"] == "centre", 2)
    time.sleep(0.1)
    shot = os.path.join(SHOTS, "wheel-%s-white.png" % PASS)
    hidden.shot(shot)
    img = QImage(shot)
    win = theme.named(PASS)["window"].lower()
    # Outside the resting detached rim (R_RIM + 6) and in the 3 seam gaps (90, 210, 330), background is white
    outside_ok = 0
    angles = range(0, 360, 3)
    r_clear = (R_RIM + 8) * SCALE
    for deg in angles:
        a = math.radians(deg + 0.5)
        px = img.pixelColor(int(round(cx + r_clear * math.cos(a))), int(round(cy - r_clear * math.sin(a)))).name()
        if px == "#ffffff":
            outside_ok += 1
    t.eq(outside_ok, len(angles), "white page: past the detached rim it is white all around (%d of %d)" % (outside_ok, len(angles)))
    seams_white = all(img.pixelColor(int(round(cx + (R_BLADE_IN + 20) * SCALE * math.cos(math.radians(a)))),
                                     int(round(cy - (R_BLADE_IN + 20) * SCALE * math.sin(math.radians(a))))).name() == "#ffffff"
                      for a in (90, 210, 330))
    t.ok(seams_white, "white page: seam gaps show pure white page (no opaque window circle)")
    # Verify slice geometry helper across 2..6 slices and short() formatting
    t.eq([slice_angles_for(3, i)[0] for i in range(3)], [90.0, -30.0, -150.0], "3-slice 60 deg CCW angles")
    t.eq([index_for_angle(3, a) for a in (150, 30, 270)], [0, 1, 2], "3-slice index_for_angle")
    t.eq([index_for_angle(4, a) for a in (90, 0, 270, 180)], [0, 1, 2, 3], "4-slice index_for_angle unchanged")
    t.eq(short({"restore": True, "settings": {}}), "Restore Settings", "short() restore label")
    t.eq(short({"restore": False, "settings": {"fps_cap": "auto", "vsync": True}}, hz=160, vrr=True),
         "157 FPS · V-Sync on", "short() auto cap uses Hz - 3 when VRR is active")
    t.eq(short({"restore": False, "settings": {"fps_cap": "auto", "vsync": True}}, hz=160, vrr=False),
         "No cap · V-Sync on", "P1-28: short() auto cap shows No cap when VRR is off")
    x0, y0 = int(cx - OUTER_BOUND * SCALE), int(cy - OUTER_BOUND * SCALE)
    img.copy(x0 - 20, y0 - 20, 2 * OUTER_BOUND * SCALE + 40, 2 * OUTER_BOUND * SCALE + 40).save(shot)
    instance.ask(SOCK, "CANCEL")
    wait(lambda: not status()["wheel"]["visible"], 2)

    # -- idle cost ---------------------------------------------------------------------------------
    def switches(pid):
        n = 0
        for tid in os.listdir("/proc/%d/task" % pid):
            try:
                for line in open("/proc/%d/task/%s/status" % (pid, tid)):
                    if line.startswith("voluntary_ctxt_switches"):
                        n += int(line.split()[1])
            except OSError:
                pass
        return n
    time.sleep(1.0)
    a = switches(daemon.pid)
    time.sleep(4.0)
    b = switches(daemon.pid)
    t.ok(b - a <= 4, "idle: no timers while hidden (%d wake-ups in 4 s)" % (b - a))
    rss = int([l for l in open("/proc/%d/status" % daemon.pid) if l.startswith("VmRSS")][0].split()[1]) // 1024
    print("resident memory: %d MB" % rss)
    t.ok(rss < 200, "resident memory %d MB" % rss)
finally:
    instance.ask(SOCK, "QUIT")
    try:
        daemon.wait(10)
    except subprocess.TimeoutExpired:
        daemon.kill()
    out = daemon.stdout.read() if daemon.stdout else ""
    if "Traceback" in out:
        print("FAIL daemon output:\n" + out[-2000:])
        t.ok(False, "the daemon ran without a traceback")
t.ok(daemon.returncode == 0, "the daemon quit cleanly (exit %s)" % daemon.returncode)

# -- autostart: --daemon outside its unit moves into the fixed unit (library restart helper, test mode)
from nfua_common import restart  # noqa: E402
RT = os.path.join(TOP, "restart-calls.jsonl")
UNIT_ENV["NFUA_COMMON_RESTART_TEST"] = RT
os.environ["NFUA_COMMON_RESTART_TEST"] = RT
restart.test_calls(clear=True)
r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--daemon"], env=UNIT_ENV,
                   capture_output=True, text=True, timeout=30)
t.eq(r.returncode, 0, "autostart --daemon: hands off and returns", r.stderr[-400:])
t.ok(wait(lambda: instance.ask(SOCK, "PING") is not None, 15), "...the wheel in its unit answers")
calls = restart.test_calls()
starts = [c for c in calls if c.get("op") == "start"]
t.eq(len(starts), 1, "one unit start", calls)
s0 = starts[0] if starts else {}
t.eq((s0.get("unit"), s0.get("description"), s0.get("fixed"), s0.get("restart_on_failure")),
     ("nfua-presets-wheel", "Performance presets (wheel)", True, True),
     "fixed unit nfua-presets-wheel, description 'Performance presets (wheel)', restarted on failure")
t.ok(s0.get("argv", [""])[-1] == "--daemon" and "NFUA_PRESETS_IN_UNIT" in s0.get("env", []),
     "the unit runs --daemon and knows it is inside its unit", s0)
t.ok("--description=Performance presets (wheel)" in s0.get("command", []) and
     not any("systemd-run]" in x for x in s0.get("command", [])), "systemd-run gets the plain description")
# a second autostart while it runs: nothing new
restart.test_calls(clear=True)
r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--daemon"], env=UNIT_ENV,
                   capture_output=True, text=True, timeout=30)
t.ok(r.returncode == 0 and not [c for c in restart.test_calls() if c.get("op") == "start"],
     "--daemon while the wheel runs: no second unit")
# --restart: quit, then the same fixed unit + description
restart.test_calls(clear=True)
r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--restart"], env=UNIT_ENV,
                   capture_output=True, text=True, timeout=40)
t.eq(r.returncode, 0, "--restart", r.stdout[-300:] + r.stderr[-300:])
calls = restart.test_calls()
t.ok([c.get("unit") for c in calls if c.get("op") == "stop"][:1] == ["nfua-presets-wheel"] and
     [(c.get("unit"), c.get("description")) for c in calls if c.get("op") == "start"] ==
     [("nfua-presets-wheel", "Performance presets (wheel)")], "--restart: stop + start the fixed unit, plain description", calls)
t.ok(wait(lambda: instance.ask(SOCK, "PING") is not None, 15), "...and the wheel answers again")
# a Claude shell never restarts or hands off for real (test mode off)
cenv = dict(UNIT_ENV, CLAUDE_CODE_ENTRYPOINT="cli")
cenv.pop("NFUA_COMMON_RESTART_TEST")
r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--restart"], env=cenv,
                   capture_output=True, text=True, timeout=30)
t.ok(r.returncode == 1 and "automation session" in r.stderr, "automation session: --restart refused", r.stderr[-300:])
instance.ask(SOCK, "QUIT")
t.ok(wait(lambda: instance.ask(SOCK, "PING") is None, 10), "the unit's wheel quits")
os.environ.pop("NFUA_COMMON_RESTART_TEST")

# in_unit: the fixed unit's cgroup, the shell's numbered leftovers, a session scope
import importlib.util  # noqa: E402
spec = importlib.util.spec_from_file_location("presets_run", os.path.join(HERE, "run.py"))
prun = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prun)
for line, want in (("0::/user.slice/user-1000.slice/user@1000.service/app.slice/nfua-presets-wheel.service", True),
                   ("0::/user.slice/user-1000.slice/session-1.scope", False),
                   ("0::/user.slice/user-1000.slice/user@1000.service/app.slice/nfua-explorer.service", False)):
    cg = os.path.join(TOP, "cgroup")
    open(cg, "w").write(line + "\n")
    t.eq(prun.in_unit(cg, {}), want, "in_unit: %s" % line.rsplit("/", 1)[-1])

# -- signals: a unit stop reaches the resident wheel while its loop sleeps (hidden, no timers) --
STATE = os.path.join(TOP, "home", ".local/state/nfua/presets/state.json")
for sig in (signal.SIGTERM, signal.SIGINT):
    before = open(STATE).read() if os.path.exists(STATE) else None
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "run.py"), "--daemon"], env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    t.ok(wait(lambda: instance.ask(SOCK, "PING") is not None, 15), "resident wheel up for %s" % sig.name)
    time.sleep(3.0)                                # the loop falls asleep: nothing at all to do
    t0 = time.monotonic()
    os.kill(p.pid, sig)                            # our own child, by pid
    try:
        p.wait(10)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait(5)
    took = time.monotonic() - t0
    t.ok(took < 2.0, "%s on the idle hidden wheel: ends in %.2f s (< 2 s)" % (sig.name, took))
    t.eq(p.returncode, 0, "cleanly")
    out = p.stdout.read()
    t.ok("Traceback" not in out, "no traceback", out[-800:])
    t.eq(open(STATE).read() if os.path.exists(STATE) else None, before, "state file intact")
    t.eq(open(ENVD).read(), ORIG_ENVD, "the FPS limit file untouched")
testing.qt_exit(t)
