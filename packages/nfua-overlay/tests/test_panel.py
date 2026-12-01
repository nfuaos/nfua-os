"""The overlay panel and the settings window on the harness's hidden 4K screen at 2x (argument:
dark | light): compact strip placement (~820x<=240 logical px collapsed), inline drawers, Esc
two-step close, live FPS cap and V-Sync toggles, keyboard and raw-key navigation, starting the
replay from the panel (stand-in sound, processor encoder), Screenshot and Clips folder (stand-in
programs), the settings window, the Claude gate. Pictures go to $W/shots for the report."""
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
from nfua_overlay import wire  # noqa: E402,F401
from nfua_overlay import gate  # noqa: E402
from nfua_common import testing  # noqa: E402

testing.require_harness()
from nfua_common import instance  # noqa: E402
from nfua_common.testing import keys  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

MODE = sys.argv[1] if len(sys.argv) > 1 else "dark"
t = Checks("panel " + MODE)
W = os.environ["W"]
RUN = os.path.join(HERE, "run.py")
SHOTS = os.path.join(W, "shots")
os.makedirs(SHOTS, exist_ok=True)
for k in [k for k in os.environ if k.startswith("CLAUDE")]:
    del os.environ[k]
TONE = "exec ffmpeg -hide_banner -loglevel quiet -re -f lavfi -i sine=f=%d:sample_rate=48000 -ac %d -f s16le -"
GPU = os.path.join(W, "gpu.json")
with open(GPU, "w") as f:
    json.dump({"name": "Test Graphics 1000", "temp": 54, "load": 37, "vram_used": 3_300_000_000,
               "vram_total": 12_884_901_888, "clock": 2610, "fan": 30, "power": 120, "power_limit": 240}, f)
LOG = os.path.join(W, "programs.log")
for name in ("snip", "opener"):
    p = os.path.join(W, name)
    with open(p, "w") as f:
        f.write('#!/bin/sh\necho "%s $*" >> "%s"\n' % (name, LOG))
    os.chmod(p, 0o755)
os.environ.update({
    "NFUA_OVERLAY_ENCODER": "libx264", "NFUA_OVERLAY_GSR": "/nonexistent/gpu-screen-recorder", "NFUA_OVERLAY_RING": os.path.join(W, "ring"),
    "NFUA_OVERLAY_AUDIO_DESKTOP": TONE % (440, 2), "NFUA_OVERLAY_AUDIO_MIC": TONE % (880, 1),
    "NFUA_OVERLAY_IDLE_EXIT": "3", "NFUA_OVERLAY_GPU_FAKE": GPU, "NFUA_OVERLAY_SNIP": os.path.join(W, "snip"),
    "NFUA_OVERLAY_OPEN": os.path.join(W, "opener"), "NFUA_SHELL_THEME": MODE,
    "NFUA_OVERLAY_BENCH": os.path.join(W, "Benchmarks"),
})
from nfua_overlay import hotkeys  # noqa: E402

PSOCK = hotkeys.panel_sock()
subprocess.run([sys.executable, RUN, "--set", "folder=" + os.path.join(W, "clips"), "replay_mode=always", "fps=30", "resolution=720",
                "bitrate=5"], capture_output=True, timeout=20)


def wait(cond, limit=10.0, step=0.1):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        v = cond()
        if v:
            return v
        time.sleep(step)
    return cond()


def state():
    r = instance.ask(PSOCK, "STATE", timeout=3)
    try:
        return json.loads(r) if r else {}
    except ValueError:
        return {}


def logged():
    try:
        with open(LOG) as f:
            return f.read().split("\n")
    except OSError:
        return []


def shot(name):
    from nfua_common.testing import hidden
    p = os.path.join(SHOTS, "%s-%s.png" % (name, MODE))
    hidden.shot(p)
    return os.path.exists(p)


def start(env=None):
    e = dict(os.environ, **(env or {}))
    p = subprocess.Popen([sys.executable, RUN], env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    ok = wait(lambda: state().get("open"), 20)
    return p, ok


sw, sh = [int(v) for v in subprocess.run(["xdpyinfo"], capture_output=True, text=True).stdout
          .split("dimensions:")[1].split()[0].split("x")]

# ---------------------------------------------------------------- open (compact strip)
panel, ok = start()
t.ok(ok, "the panel opens", panel.poll())
time.sleep(0.6)
st = state()
x, y, w, h = st.get("geometry", [0, 0, 0, 0])
t.ok(0 < w < sw and abs((x + w / 2) - sw / 2) <= 4 and 0 <= y < 60, "panel at the top centre, inside the screen", (x, y, w, h, sw))
t.ok(1550 <= w <= 1720 and h <= 480, "compact strip ~820x<=240 logical px at 2x", (w, h))
t.eq(st.get("drawer"), None, "starts collapsed with no open drawer")
tg = st.get("tile_geometry", {})
overlaps = []
keys_tg = list(tg)
for i, k1 in enumerate(keys_tg):
    x1, y1, w1, h1 = tg[k1]
    t.ok(x1 >= x and y1 >= y and x1 + w1 <= x + w and y1 + h1 <= y + h, "tile %s inside panel" % k1, (tg[k1], st["geometry"]))
    for k2 in keys_tg[i + 1:]:
        x2, y2, w2, h2 = tg[k2]
        if x1 < x2 + w2 and x2 < x1 + w1 and y1 < y2 + h2 and y2 < y1 + h1:
            overlaps.append((k1, k2))
t.eq(overlaps, [], "no overlapping tile controls in the panel", overlaps)
t.ok(st.get("grabbed") is True, "the panel holds keyboard and pointer (no game here)")
tiles = st.get("tiles", {})
t.eq(tiles.get("replay", [""])[0], "Instant Replay\nOff", "replay tile says Off")
t.eq(tiles.get("record", [""])[0], "Record\nOff", "record tile says Off")
t.eq(tiles.get("fps_cap", [""])[0], "FPS Cap\nOff", "fps_cap tile says Off")
t.eq(tiles.get("vsync", [""])[0], "V-Sync\nGame", "vsync tile says Game")
t.ok(all(tiles.get(k, [0, True])[1] is False for k in ("s30", "s60", "s120", "s300", "sall")),
     "the save buttons are off while the replay is off")
t.eq(tiles.get("open", [0, None])[1], False, "Open Last Clip is off: no clip yet")
t.ok("54 \u00b0C" in st.get("stats", "") and "37 %" in st.get("stats", "") and "120 W" in st.get("stats", "")
     and "Test Graphics 1000" in st.get("stats", ""),
     "compact GPU stat pill", st.get("stats"))
t.ok("Replay off" in st.get("status", ""), "status line", st.get("status"))
t.ok(os.path.exists(hotkeys.panel_flag()), "panel.open marker written")
t.ok(shot("panel"), "picture of the panel")

# Verify live X11 Corner Splash Card: XShape click-through + auto-dismiss
r_sp = instance.ask(PSOCK, "SPLASH " + json.dumps({"kind": "recording_started", "game": "Test Game"}), timeout=3)
t.eq(r_sp, "OK", "SPLASH command accepted on panel socket")
st_sp = wait(lambda: state().get("splash") if (state().get("splash") or {}).get("visible") else None, 3) or {}
t.ok(st_sp.get("visible") and st_sp.get("x11_shaped") and st_sp.get("title") == "Recording started",
     "live X11 corner splash card mapped with XShape click-through", st_sp)
t.ok(state().get("open") and state().get("grabbed"), "splash card did not steal focus/grab from panel")
t.ok(wait(lambda: not (state().get("splash") or {}).get("visible"), 4.5),
     "live corner splash card auto-dismisses within ~2.5 s")

# ---------------------------------------------------------------- keys while it holds the keyboard + inline drawers
t.eq(state().get("focus"), "replay", "focus starts on Instant Replay")
keys.press("Right")
t.ok(wait(lambda: state().get("focus") == "record", 3), "Right moves the focus", state().get("focus"))
keys.press("Left")
t.ok(wait(lambda: state().get("focus") == "replay", 3), "Left moves it back")
keys.press("Return")
t.ok(wait(lambda: state().get("drawer") == "replay", 3), "Enter on Instant Replay opens inline replay drawer")
t.ok(state()["geometry"][3] > h, "opening inline drawer expands panel downward", (h, state()["geometry"][3]))
keys.press("Down")
t.ok(wait(lambda: state().get("focus") == "replay_toggle", 3), "Down enters the open replay drawer", state().get("focus"))
keys.press("Return")
t.ok(wait(lambda: state().get("tiles", {}).get("replay", [""])[0].startswith("Instant Replay\nOn"), 20),
     "Enter on Turn On turns replay ON", state().get("tiles", {}).get("replay"))
t.ok(state().get("open") is True, "the panel stays open on a toggle")
tl = state().get("tiles", {})
t.ok(tl["s30"][1] and tl["s60"][1] and tl["s120"][1] and tl["s300"][1] is False and tl["sall"][1],
     "save lengths up to the replay length (2 min)", {k: tl[k][1] for k in ("s30", "s60", "s120", "s300", "sall")})
t.eq(tl["sall"][0], "All (2 min)", "All says how long")
t.ok(wait(lambda: "Replay (screen):" in state().get("status", ""), 10), "status shows the replay in memory", state().get("status"))
time.sleep(1.5)
t.ok(shot("panel-replay-on"), "picture with the replay on and drawer open")

# Two-step Esc: closes drawer first, then closes panel
keys.press("Escape")
t.ok(wait(lambda: state().get("drawer") is None and state().get("open") is True, 3), "first Esc closes drawer only")
keys.press("Escape")
t.ok(wait(lambda: state().get("open") is False, 3), "second Esc closes the panel")
t.ok(not os.path.exists(hotkeys.panel_flag()), "panel.open marker removed")

# ---------------------------------------------------------------- raw keys + live FPS cap & V-Sync
instance.ask(PSOCK, "TOGGLE", timeout=3)
t.ok(wait(lambda: state().get("open") is True, 3), "TOGGLE opens it again (same process)")
t.eq(state().get("drawer"), None, "reopened panel starts collapsed")
instance.ask(PSOCK, "KEY Right", timeout=3)
instance.ask(PSOCK, "KEY Right", timeout=3)
t.eq(state().get("focus"), "fps_cap", "raw Right Right -> FPS Cap")
instance.ask(PSOCK, "KEY Return", timeout=3)
t.ok(wait(lambda: state().get("fps_limit", 0) > 0, 5), "1-click FPS Cap toggles live cap on", state().get("fps_limit"))
instance.ask(PSOCK, "KEY Right", timeout=3)
instance.ask(PSOCK, "KEY Right", timeout=3)
t.eq(state().get("focus"), "vsync", "raw -> V-Sync")
instance.ask(PSOCK, "KEY Return", timeout=3)
t.ok(wait(lambda: state().get("vsync") == "off", 5), "1-click V-Sync cycles game -> off", state().get("vsync"))

# Save replay via raw keys
time.sleep(4)                                            # 3 s more in the ring
instance.ask(PSOCK, "KEY Escape", timeout=3)
t.ok(wait(lambda: state().get("open") is False, 3), "raw Esc closes the panel")
instance.ask(PSOCK, "SHOW", timeout=3)
wait(lambda: state().get("open"), 3)
instance.ask(PSOCK, "KEY Return", timeout=3)             # opens replay drawer
wait(lambda: state().get("drawer") == "replay", 3)
instance.ask(PSOCK, "KEY Down", timeout=3)
instance.ask(PSOCK, "KEY Right", timeout=3)
t.eq(state().get("focus"), "s30", "focus on Save 30 s")
instance.ask(PSOCK, "KEY Return", timeout=3)
t.ok(wait(lambda: state().get("open") is False, 3), "saving closes the panel (back to the game)")
clip = wait(lambda: next((os.path.join(dp, n) for dp, _d, ns in os.walk(os.path.join(W, "clips"))
                          for n in ns if n.endswith(" replay.mkv")), None), 20)
t.ok(clip, "the replay was saved", clip)

# Clips drawer: Open Last Clip & Show in Folder
instance.ask(PSOCK, "SHOW", timeout=3)
wait(lambda: state().get("open"), 3)
for _ in range(6):
    instance.ask(PSOCK, "KEY Right", timeout=3)
t.eq(state().get("focus"), "clips", "focus on Clips")
instance.ask(PSOCK, "KEY Return", timeout=3)
wait(lambda: state().get("drawer") == "clips", 3)
t.ok(wait(lambda: state().get("tiles", {}).get("open", [0, False])[1] is True, 5), "Open Last Clip is on now")
instance.ask(PSOCK, "KEY Down", timeout=3)
t.eq(state().get("focus"), "open", "focus on Open Last Clip")
instance.ask(PSOCK, "KEY Return", timeout=3)
t.ok(wait(lambda: any(ln == "opener " + clip for ln in logged()), 5), "Open Last Clip opens the clip", logged())

instance.ask(PSOCK, "SHOW", timeout=3)
wait(lambda: state().get("open"), 3)
for _ in range(6):
    instance.ask(PSOCK, "KEY Right", timeout=3)
instance.ask(PSOCK, "KEY Return", timeout=3)
wait(lambda: state().get("drawer") == "clips", 3)
instance.ask(PSOCK, "KEY Down", timeout=3)
instance.ask(PSOCK, "KEY Right", timeout=3)
t.eq(state().get("focus"), "folder", "focus on Show in Folder")
instance.ask(PSOCK, "KEY Return", timeout=3)
t.ok(wait(lambda: any(ln == "opener " + os.path.dirname(clip) for ln in logged()), 5),
     "Show in Folder opens the last clip's folder", logged())

# Screenshot square utility button
instance.ask(PSOCK, "SHOW", timeout=3)
wait(lambda: state().get("open"), 3)
for _ in range(8):
    instance.ask(PSOCK, "KEY Right", timeout=3)
t.eq(state().get("focus"), "shot", "focus on Screenshot")
instance.ask(PSOCK, "KEY Return", timeout=3)
t.ok(wait(lambda: any(ln.startswith("snip") for ln in logged()), 5), "Screenshot runs Snip", logged())
t.ok(wait(lambda: state().get("open") is False, 3), "the panel is closed before the picture")

# ---------------------------------------------------------------- settings window
instance.ask(PSOCK, "SETTINGS", timeout=5)
t.ok(wait(lambda: state().get("settings_open"), 5), "settings window opens")
time.sleep(0.8)
t.ok(shot("settings"), "picture of the settings window")

# ---------------------------------------------------------------- benchmark results window
from nfua_overlay import stats  # noqa: E402
os.makedirs(stats.bench_logs_dir(), exist_ok=True)
for name, ft in (("TestGame_2026-11-19_12-00-00.csv", [6.9, 7.1, 6.8, 7.3, 14.0] * 300),
                 ("TestGame_2026-11-19_12-05-00.csv", [5.0, 5.2, 4.9, 5.1, 11.0] * 300)):
    with open(os.path.join(stats.bench_logs_dir(), name), "w") as f:
        f.write("os,cpu\nLinux,CPU\nfps,frametime,elapsed\n")
        f.write("".join("%.1f,%.3f,0\n" % (1000 / v, v) for v in ft))
instance.ask(PSOCK, "BENCH", timeout=5)
t.ok(wait(lambda: state().get("bench_open"), 5), "benchmark window opens")
st = state()
t.eq(st.get("bench_rows"), 2, "two runs listed")
t.eq(st.get("bench_chart"), 2, "both ticked runs in the chart")
time.sleep(0.8)
t.ok(shot("benchmarks"), "picture of the benchmark window")

# ---------------------------------------------------------------- replay off again, quit
subprocess.run([sys.executable, RUN, "--replay", "off"], capture_output=True, timeout=30)
instance.ask(PSOCK, "QUIT", timeout=3)
try:
    panel.wait(timeout=10)
except subprocess.TimeoutExpired:
    panel.kill()
t.ok(panel.returncode == 0, "the panel process quits cleanly", (panel.returncode, (panel.stderr.read() or "")[-500:]))

# ---------------------------------------------------------------- LockWatch hides panel & releases grabs
panel, ok = start()
st = state()
t.ok(ok and st.get("open") and st.get("grabbed") and st.get("mouse_grabbed"),
     "panel open with keyboard and mouse grabs before lock signal", st)
t.ok(os.path.exists(hotkeys.panel_flag()), "panel.open exists before lock signal")
time.sleep(0.6)
subprocess.run(["gdbus", "emit", "--session", "--object-path", "/io/github/nfuaos/LockScreen",
                "--signal", "io.github.nfuaos.LockScreen.Locking"],
               check=True, capture_output=True, timeout=5)
t.ok(wait(lambda: state().get("open") is False, 5.0),
     "LockScreen.Locking immediately hides the panel", state())
st_after = state()
t.ok(st_after.get("mouse_grabbed") is False and not os.path.exists(hotkeys.panel_flag()),
     "LockScreen.Locking releases grabs and removes panel.open", st_after)
instance.ask(PSOCK, "QUIT", timeout=3)
try:
    panel.wait(timeout=10)
except subprocess.TimeoutExpired:
    panel.kill()

# Locked startup refused
p_locked = subprocess.Popen([sys.executable, RUN], env=dict(os.environ, NFUA_LOCK_STATE="1"),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
t.ok(p_locked.wait(timeout=10) == 1 and not state().get("open"),
     "opening panel refused while NFUA_LOCK_STATE=1")

# ---------------------------------------------------------------- Claude gate
panel, ok = start({"CLAUDECODE": "1"})
st = state()
tl = st.get("tiles", {})
t.ok(ok and tl.get("replay_toggle", [0, True])[1] is False and tl.get("record_toggle", [0, True])[1] is False
     and tl.get("fps_cap", [0, True])[1] is False and tl.get("vsync", [0, True])[1] is False
     and tl.get("mic", [0, True])[1] is False and tl.get("shot", [0, True])[1] is False,
     "from a Claude session write/capture actions are disabled", tl)
t.ok(gate.GATE_TEXT in st.get("note", ""), "and the panel says why", st.get("note"))
instance.ask(PSOCK, "QUIT", timeout=3)
try:
    panel.wait(timeout=10)
except subprocess.TimeoutExpired:
    panel.kill()

keep = os.environ.get("NFUA_OVERLAY_SHOTS")
if keep and os.path.isdir(keep):
    for n in os.listdir(SHOTS):
        shutil.copy(os.path.join(SHOTS, n), keep)
sys.exit(t.finish())
