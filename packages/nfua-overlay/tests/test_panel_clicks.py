"""Real clicks on the panel (X input through the harness's mouse helper on the hidden screen,
never widget.click()), while the panel holds keyboard and pointer: hover, Instant Replay drawer &
toggle, Record drawer & start/stop, Save-replay length, FPS Cap & V-Sync 1-click toggles,
Settings, outside click. Then a stand-in game that holds the pointer grab: clicks go to the game,
keys still work through the raw-key path."""
import ctypes
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
from nfua_overlay import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

testing.require_harness()
from nfua_common import instance  # noqa: E402
from nfua_common.testing import mouse  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("panel clicks")
W = os.environ["W"]
RUN = os.path.join(HERE, "run.py")
for k in [k for k in os.environ if k.startswith("CLAUDE")]:
    del os.environ[k]
TONE = "exec ffmpeg -hide_banner -loglevel quiet -re -f lavfi -i sine=f=%d:sample_rate=48000 -ac %d -f s16le -"
CLIPS = os.path.join(W, "clips")
os.environ.update({
    "NFUA_OVERLAY_ENCODER": "libx264", "NFUA_OVERLAY_RING": os.path.join(W, "ring"),
    "NFUA_OVERLAY_AUDIO_DESKTOP": TONE % (440, 2), "NFUA_OVERLAY_AUDIO_MIC": TONE % (880, 1),
    "NFUA_OVERLAY_IDLE_EXIT": "3", "NFUA_OVERLAY_GSR": "/nonexistent/gpu-screen-recorder",
    "NFUA_OVERLAY_BENCH": os.path.join(W, "Benchmarks"),
})
from nfua_overlay import hotkeys  # noqa: E402

PSOCK = hotkeys.panel_sock()
subprocess.run([sys.executable, RUN, "--set", "folder=" + CLIPS, "replay_mode=always", "fps=30", "resolution=720",
                "replay_seconds=60"], capture_output=True, timeout=30)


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


def status():
    try:
        return json.loads(subprocess.run([sys.executable, RUN, "--status"], capture_output=True, text=True,
                                         timeout=30).stdout)
    except ValueError:
        return {}


def centre(tile):
    x, y, w, h = state()["tile_geometry"][tile]
    return x + w // 2, y + h // 2


def click_tile(tile):
    x, y = centre(tile)
    mouse.click(x, y)


def open_panel():
    instance.ask(PSOCK, "SHOW", timeout=3)
    return wait(lambda: state().get("open") and state().get("mouse_grabbed") is not None, 5)


p = subprocess.Popen([sys.executable, RUN], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
t.ok(wait(lambda: state().get("open"), 20), "the panel opens")
time.sleep(0.5)
st = state()
t.ok(st.get("grabbed") and st.get("mouse_grabbed"), "it holds keyboard and pointer", (st.get("grabbed"), st.get("mouse_grabbed")))

# ---------------------------------------------------------------- hover
x, y = centre("record")
mouse.move(x, y)
t.ok(wait(lambda: state().get("hover") == ["record"], 3), "hover reaches the tile under the pointer", state().get("hover"))

# ---------------------------------------------------------------- Instant Replay drawer + toggle by real clicks
click_tile("replay")
t.ok(wait(lambda: state().get("drawer") == "replay", 3), "clicking Replay opens its inline drawer")
t.ok(wait(lambda: "replay_toggle" in state().get("tile_geometry", {}), 3), "replay_toggle is visible inside drawer")
click_tile("replay_toggle")
t.ok(wait(lambda: state().get("tiles", {}).get("replay", [""])[0].startswith("Instant Replay\nOn"), 20),
     "a click on Turn On turns replay ON", state().get("tiles", {}).get("replay"))
t.ok(state().get("open"), "the panel stays open on a toggle")
t.ok(wait(lambda: status().get("capturing"), 10), "the capture runs")
time.sleep(3)

# ---------------------------------------------------------------- 1-click FPS Cap & V-Sync
click_tile("fps_cap")
t.ok(wait(lambda: state().get("fps_limit", 0) > 0, 5), "1-click FPS Cap turns cap ON", state().get("fps_limit"))
click_tile("vsync")
t.ok(wait(lambda: state().get("vsync") == "off", 5), "1-click V-Sync cycles game -> off", state().get("vsync"))

# ---------------------------------------------------------------- Record start / stop via drawer
click_tile("record")
t.ok(wait(lambda: state().get("drawer") == "record", 3), "clicking Record opens its inline drawer")
click_tile("record_toggle")
t.ok(wait(lambda: status().get("recording"), 10), "a click on Start Recording starts a recording")
t.ok(wait(lambda: state().get("open") is False, 3), "and gives the game back (panel closed)")
time.sleep(2)
open_panel()
click_tile("record")
t.ok(wait(lambda: state().get("drawer") == "record", 3), "Record drawer opens again")
t.ok(wait(lambda: state().get("tiles", {}).get("record_toggle", [""])[0].startswith("Stop Recording"), 5),
     "button says Stop Recording", state().get("tiles", {}).get("record_toggle"))
click_tile("record_toggle")
t.ok(wait(lambda: not status().get("recording"), 15), "a second click stops it")
rec = wait(lambda: next((os.path.join(dp, n) for dp, _d, ns in os.walk(CLIPS) for n in ns
                         if n.endswith(".mkv") and "replay" not in n), None), 20)
t.ok(rec, "the recording was saved", rec)

# ---------------------------------------------------------------- a Save-replay length
open_panel()
click_tile("replay")
t.ok(wait(lambda: state().get("drawer") == "replay" and state().get("tiles", {}).get("s30", [0, False])[1] is True, 10),
     "Save 30 s is enabled in replay drawer")
click_tile("s30")
clip = wait(lambda: next((os.path.join(dp, n) for dp, _d, ns in os.walk(CLIPS) for n in ns
                          if n.endswith(" replay.mkv")), None), 20)
t.ok(clip, "a click on 30 s saved a replay", clip)
t.ok(state().get("open") is False, "the panel closed after saving")

# ---------------------------------------------------------------- Settings
open_panel()
click_tile("settings")
t.ok(wait(lambda: state().get("settings_open"), 8), "a click on Settings opens the settings window")
t.ok(state().get("open") is False, "and closes the panel")
instance.ask(PSOCK, "SETTINGSDEBUG " + json.dumps({}), timeout=5)

# ---------------------------------------------------------------- outside click
open_panel()
x, y, w, h = state()["geometry"]
mouse.click(x + w // 2, y + h + 200)
t.ok(wait(lambda: state().get("open") is False, 3), "a click outside closes the panel")
t.ok(status().get("replay"), "and changes nothing else")

# ---------------------------------------------------------------- a game holds the pointer
X = ctypes.CDLL("libX11.so.6")
X.XOpenDisplay.restype = ctypes.c_void_p
X.XOpenDisplay.argtypes = [ctypes.c_char_p]
X.XDefaultRootWindow.restype = ctypes.c_ulong
X.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
X.XCreateSimpleWindow.restype = ctypes.c_ulong
X.XCreateSimpleWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_int] * 5 + [ctypes.c_ulong] * 2
X.XMapWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
X.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
X.XGrabPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_uint, ctypes.c_int, ctypes.c_int,
                           ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
X.XUngrabPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
X.XPending.argtypes = [ctypes.c_void_p]
X.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
gd = X.XOpenDisplay(None)
gw = X.XCreateSimpleWindow(gd, X.XDefaultRootWindow(gd), 0, 0, 640, 480, 0, 0, 0)
X.XMapWindow(gd, gw)
X.XSync(gd, 0)
time.sleep(0.3)
BUTTON_PRESS_MASK = 1 << 2
g = X.XGrabPointer(gd, gw, 0, BUTTON_PRESS_MASK, 1, 1, 0, 0, 0)
X.XSync(gd, 0)
t.eq(g, 0, "the stand-in game holds the pointer")
open_panel()
time.sleep(0.5)
st = state()
t.ok(st.get("open"), "the panel opens while the game holds the pointer (Qt's own grab flag: %s)" % st.get("mouse_grabbed"))
before = status().get("replay")
buf = ctypes.create_string_buffer(192)
while X.XPending(gd):
    X.XNextEvent(gd, buf)
click_tile("replay")
time.sleep(0.8)
got = 0
while X.XPending(gd):
    X.XNextEvent(gd, buf)
    if ctypes.c_int.from_buffer(buf).value == 4:
        got += 1
t.ok(got >= 1, "the click went to the game", got)
t.eq(status().get("replay"), before, "the panel did not act on it")
instance.ask(PSOCK, "KEY Right", timeout=3)
t.eq(state().get("focus"), "record", "keys still work through the raw-key path")
instance.ask(PSOCK, "KEY Escape", timeout=3)
t.ok(wait(lambda: state().get("open") is False, 3), "Esc (raw) closes it")
X.XUngrabPointer(gd, 0)
X.XSync(gd, 0)

subprocess.run([sys.executable, RUN, "--replay", "off"], capture_output=True, timeout=30)
instance.ask(PSOCK, "QUIT", timeout=3)
try:
    p.wait(timeout=10)
except subprocess.TimeoutExpired:
    p.kill()
sys.exit(t.finish())
