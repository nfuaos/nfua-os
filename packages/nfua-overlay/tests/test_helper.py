"""The resident helper (build/nfua-overlay-x) on the harness's hidden screen, no window manager:
raw-key hotkeys (also while a stand-in game holds the keyboard grab), exact modifiers, the
status dot and toasts from the state / toast files, navigation keys to the panel socket while
the panel is open, reload when the settings change, the Claude gate, one copy only."""
import ctypes
import json
import os
import socket
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
from nfua_overlay import wire  # noqa: E402,F401
from nfua_overlay import gate  # noqa: E402
from nfua_common import testing  # noqa: E402

testing.require_harness()
from nfua_common.testing import keys  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("helper")
W = os.environ["W"]
RUN = os.path.join(HERE, "run.py")
for k in [k for k in os.environ if k.startswith("CLAUDE")]:
    del os.environ[k]
LOG = os.path.join(W, "hotkeys.log")
STAND = os.path.join(W, "standin-overlay")
with open(STAND, "w") as f:
    f.write('#!/bin/sh\necho "$*" >> "%s"\n' % LOG)
os.chmod(STAND, 0o755)
os.environ["NFUA_OVERLAY_HOTKEY_CMD"] = STAND     # hotkeys run the stand-in, not the real program
os.environ["NFUA_OVERLAY_KEYS_UNIT"] = "1"         # as inside its unit: the helper runs in this process
os.environ["NFUA_OVERLAY_TEST"] = "1"
os.environ["NFUA_OVERLAY_LOCKED"] = "0"


def logged():
    try:
        with open(LOG) as f:
            return [ln.strip() for ln in f if ln.strip()]
    except OSError:
        return []


def wait(cond, limit=5.0, step=0.05):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        v = cond()
        if v:
            return v
        time.sleep(step)
    return cond()


class Helper:
    def __init__(self, extra_env=None):
        from nfua_overlay import hotkeys
        self.argv = hotkeys.helper_argv()
        env = dict(os.environ)
        for k, v in (extra_env or {}).items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = v
        self.p = subprocess.Popen([sys.executable, RUN, "--key-helper"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True, env=env)
        self.lines = []
        self.th = threading.Thread(target=self._read, daemon=True)
        self.th.start()

    def _read(self):
        for line in self.p.stdout:
            self.lines.append(line.strip())

    def seen(self, text, limit=5.0):
        return wait(lambda: any(text in ln for ln in self.lines), limit)

    def stop(self):
        if self.p.poll() is None:
            self.p.terminate()
            self.p.wait(timeout=5)


from nfua_overlay import hotkeys, settings  # noqa: E402

# ---------------------------------------------------------------- gate
r = subprocess.run([sys.executable, RUN, "--key-helper"], capture_output=True, text=True, env=dict(os.environ, CLAUDECODE="1"),
                   timeout=20)
t.ok(r.returncode == 1 and gate.GATE_TEXT in r.stderr, "an agent session cannot start the helper", r.stderr)
r = subprocess.run([sys.executable, RUN, "--keys"], capture_output=True, text=True, env=dict(os.environ, CLAUDECODE="1"),
                   timeout=20)
t.ok(r.returncode == 1 and gate.GATE_TEXT in r.stderr, "a bare --keys (older sign-in steps) is still the helper", r.stderr)
r = subprocess.run([sys.executable, RUN, "--keys", "--json"], capture_output=True, text=True, timeout=20)
t.ok(r.returncode == 0 and "hud_preset" in r.stdout and "hotkeys_enabled" in r.stdout,
     "--keys --json is the library's key table (incl. hotkeys_enabled)", r.stdout[:200])
r_def = subprocess.run([sys.executable, RUN, "--get", "hotkeys_enabled"], capture_output=True, text=True, timeout=20)
t.ok(r_def.returncode == 0 and r_def.stdout.strip() == "false",
     "hotkeys_enabled defaults to false (opt-in)", r_def.stdout)
argv_off = hotkeys.helper_argv()
t.ok("--bind" not in argv_off, "default config (hotkeys_enabled=False): no --bind flags passed to helper", argv_off)

# Verify default fresh config does NOT grab/trigger global X11 hotkeys
h_off = Helper()
t.ok(h_off.seen("READY"), "helper ready (default opt-out hotkeys)")
for combo in ("alt+z", "alt+F10", "alt+F9", "alt+r"):
    keys.press(combo)
time.sleep(0.6)
t.eq(logged(), [], "default config does NOT trigger global hotkeys (Alt+Z/F9/F10/R)", logged())
h_off.stop()

# Explicitly opt in to global hotkeys for hotkey-grabbing tests
r_on = subprocess.run([sys.executable, RUN, "--set", "hotkeys_enabled=true"], capture_output=True, text=True, timeout=20)
t.eq(r_on.returncode, 0, "--set hotkeys_enabled=true", r_on.stderr)
r_get = subprocess.run([sys.executable, RUN, "--get", "hotkeys_enabled"], capture_output=True, text=True, timeout=20)
t.ok(r_get.returncode == 0 and r_get.stdout.strip() == "true", "--get hotkeys_enabled returns true", r_get.stdout)

argv = hotkeys.helper_argv()
j = " ".join(argv)
t.ok("--bind save_replay=8:F10" in j and "--bind panel=8:z" in j and "--bind screenshot=8:F1" in j and "--bind record=8:F9" in j
     and "--bind bench=9:F2" in j,
     "bindings passed to the helper once hotkeys_enabled=true", j[:400])
t.ok("--run %s" % STAND in j and "--reload %s --reload %s --reload --key-helper" % (sys.executable, RUN) in j,
     "run (stand-in) and reload (the program itself) commands", j[-600:])

# ---------------------------------------------------------------- start
h = Helper()
t.ok(h.seen("READY"), "helper ready", h.lines)
h2 = subprocess.run([sys.executable, RUN, "--key-helper"], capture_output=True, text=True, timeout=20)
t.ok(h2.returncode == 0 and "already running" in h2.stderr, "a second copy leaves at once", h2.stderr)

# ---------------------------------------------------------------- hotkeys
keys.press("alt+F10")
t.ok(wait(lambda: "--hotkey save_replay" in logged()), "Alt+F10 -> save_replay", logged())
keys.press("alt+z")
t.ok(wait(lambda: "--hotkey panel" in logged()), "Alt+Z -> panel", logged())
keys.press("alt+shift+F10")
t.ok(wait(lambda: "--hotkey replay" in logged()), "Alt+Shift+F10 -> replay", logged())
n = len(logged())
for combo in ("F10", "ctrl+alt+F10", "alt+shift+z", "shift+F10"):
    keys.press(combo)
time.sleep(0.6)
t.eq(len(logged()), n, "other modifier sets do nothing (F10, Ctrl+Alt+F10, Alt+Shift+Z, Shift+F10)", logged()[n:])

# a stand-in game takes the keyboard: raw events still come
X = ctypes.CDLL("libX11.so.6")
X.XOpenDisplay.restype = ctypes.c_void_p
X.XOpenDisplay.argtypes = [ctypes.c_char_p]
X.XDefaultRootWindow.restype = ctypes.c_ulong
X.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
X.XCreateSimpleWindow.restype = ctypes.c_ulong
X.XCreateSimpleWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_int] * 5 + [ctypes.c_ulong] * 2
X.XMapWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
X.XGrabKeyboard.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
X.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
X.XUngrabKeyboard.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
gd = X.XOpenDisplay(None)
gw = X.XCreateSimpleWindow(gd, X.XDefaultRootWindow(gd), 0, 0, 400, 300, 0, 0, 0)
X.XMapWindow(gd, gw)
X.XSync(gd, 0)
time.sleep(0.2)
g = X.XGrabKeyboard(gd, gw, 0, 1, 1, 0)
X.XSync(gd, 0)
t.eq(g, 0, "the stand-in game holds the keyboard (GrabSuccess)")
keys.press("alt+F9")
t.ok(wait(lambda: "--hotkey record" in logged()), "Alt+F9 works while a game holds the keyboard", logged()[-3:])
X.XUngrabKeyboard(gd, 0)
X.XSync(gd, 0)

# ---------------------------------------------------------------- repeats and double presses count once
n = len(logged())
keys.press("alt+F10")
keys.press("alt+F10")                                    # a second press within 400 ms
t.ok(h.seen("IGNORED save_replay"), "a double press within 400 ms is taken once", h.lines[-4:])
time.sleep(0.6)
t.eq(logged()[n:], ["--hotkey save_replay"], "one action for the double press", logged()[n:])
n = len(logged())
keys.hold("alt")
keys.down("F9")
time.sleep(0.5)
keys.down("F9")                                          # a key repeat: another press without a release
keys.down("F9")
time.sleep(0.6)
keys.up("F9")
keys.release("alt")
time.sleep(0.6)
t.eq(logged()[n:], ["--hotkey record"], "a held key (repeat presses, no release) toggles once", logged()[n:])
time.sleep(0.5)
keys.press("alt+F9")
t.ok(wait(lambda: logged()[n:] == ["--hotkey record", "--hotkey record"]), "after the release the key works again",
     logged()[n:])

# ---------------------------------------------------------------- dot and toasts
state = os.path.join(hotkeys.rt("state.json"))
os.makedirs(os.path.dirname(state), exist_ok=True)


def write_state(**kw):
    d = {"replay": False, "recording": False, "mic_muted": False, "seq": kw.pop("seq", 0), "event": None}
    d.update(kw)
    with open(state + ".tmp", "w") as f:
        json.dump(d, f, ensure_ascii=False)
    os.replace(state + ".tmp", state)


def mapped(name):
    r = subprocess.run(["xwininfo", "-name", name], capture_output=True, text=True)
    return "IsViewable" in r.stdout


def geometry(name):
    r = subprocess.run(["xwininfo", "-name", name], capture_output=True, text=True)
    g = {}
    for line in r.stdout.splitlines():
        line = line.strip()
        for k in ("Absolute upper-left X", "Absolute upper-left Y", "Width", "Height"):
            if line.startswith(k + ":"):
                g[k] = int(line.split(":")[1])
    return g


write_state(replay=True, seq=1, event={"text": "Instant replay on"})
t.ok(h.seen("DOT replay"), "dot: replay armed", h.lines[-3:])
t.ok(h.seen("TOAST Instant replay on"), "toast from the daemon's event")
t.ok(wait(lambda: mapped("nfua-overlay dot")), "the dot is on screen")
geo = geometry("nfua-overlay dot")
sw = int(subprocess.run(["xdpyinfo"], capture_output=True, text=True).stdout.split("dimensions:")[1].split("x")[0])
t.ok(geo.get("Absolute upper-left X", 0) + geo.get("Width", 0) <= sw and geo.get("Absolute upper-left X", 0) > sw / 2
     and geo.get("Absolute upper-left Y", 99) < 40, "dot in the top right corner", geo)
t.ok(h.seen("PILL REPLAY"), "the pill says REPLAY", [ln for ln in h.lines if ln.startswith("PILL")][-2:])
write_state(replay=True, recording=True, seq=2, rec_since=time.time() - 65, event={"text": "Recording started"})
t.ok(h.seen("DOT recording"), "dot: recording")
t.ok(h.seen("PILL REC 1:05") or h.seen("PILL REC 1:06"), "the pill shows REC with the time", [ln for ln in h.lines if ln.startswith("PILL")][-2:])
t.ok(h.seen("PILL REC 1:07", 4) or h.seen("PILL REC 1:08", 1), "the REC time runs (1 s steps)", [ln for ln in h.lines if ln.startswith("PILL")][-3:])
write_state(replay=False, recording=False, seq=3, event={"text": "Recording saved: Test Game é 2026.mkv"})
t.ok(h.seen("DOT off") and h.seen("TOAST Recording saved: Test Game é 2026.mkv"), "dot off + UTF-8 toast")
t.ok(wait(lambda: not mapped("nfua-overlay dot")), "the dot is gone")
t.ok(wait(lambda: mapped("nfua-overlay toast"), 2), "the toast is on screen")
t.ok(wait(lambda: not mapped("nfua-overlay toast"), 5), "the toast goes after about 3 s")
# a saved clip: the toast takes a click, which opens it
n = len(logged())
write_state(replay=True, seq=10, event={"text": "Replay saved (0:30) \u00b7 Test Game.mkv", "path": "/tmp/x.mkv"})
t.ok(h.seen("TOAST Replay saved (0:30) \u00b7 Test Game.mkv  \u00b7  click or Alt+F7: open"), "the saved toast says how to open it",
     [ln for ln in h.lines if ln.startswith("TOAST")][-1:])
g = geometry("nfua-overlay toast")
from nfua_common.testing import mouse  # noqa: E402
mouse.click(g["Absolute upper-left X"] + 5, g["Absolute upper-left Y"] + 5)
t.ok(wait(lambda: "--hotkey open_last" in logged()[n:]), "a click on it opens the last clip", logged()[n:])
t.ok(wait(lambda: not mapped("nfua-overlay toast"), 2), "and the toast goes")
write_state(replay=True, capturing=True, mic_open=True, seq=12, event={"text": "Test Game \u00b7 instant replay running"})
t.ok(h.seen("PILL REPLAY \u00b7 MIC"), "the sign says MIC while the microphone is open",
     [ln for ln in h.lines if ln.startswith("PILL")][-2:])
write_state(replay=True, capturing=True, mic_open=True, mic_muted=True, seq=13,
            event={"text": "Microphone OFF"})
t.ok(h.seen("PILL REPLAY \u00b7 MIC OFF") and h.seen("TOAST Microphone OFF"), "switched off: the sign says MIC OFF, a toast says so",
     [ln for ln in h.lines if ln.startswith(("PILL", "TOAST"))][-3:])
write_state(replay=True, capturing=True, mic_open=True, mic_muted=False, seq=14,
            event={"text": "Microphone ON"})
write_state(replay=True, capturing=False, seq=15, event={"text": "Instant replay ON \u00b7 starts when a game is in front"})
t.ok(h.seen("DOT off"), "armed but nothing captured: no sign")
n = len(logged())
write_state(replay=True, capturing=True, mic_open=True, seq=16,
            event={"text": "Instant replay is still on (microphone in use) \u00b7 click to turn it off", "action": "replay_off"})
t.ok(h.seen("TOAST Instant replay is still on (microphone in use) \u00b7 click to turn it off"), "the reminder toast")
g = geometry("nfua-overlay toast")
mouse.click(g["Absolute upper-left X"] + 5, g["Absolute upper-left Y"] + 5)
t.ok(wait(lambda: "--hotkey replay_off" in logged()[n:]), "its click turns the replay off", logged()[n:])
# ---------------------------------------------------------------- the mic on the sign, by pixels
from nfua_common.testing import hidden as _hidden  # noqa: E402
from PIL import Image  # noqa: E402
SHOT = os.path.join(W, "pill.png")


def pill_pixels():
    time.sleep(0.4)
    g = geometry("nfua-overlay dot")
    _hidden.shot(SHOT)
    im = Image.open(SHOT).convert("RGB")
    x, y, w, hh = g["Absolute upper-left X"], g["Absolute upper-left Y"], g["Width"], g["Height"]
    return im.crop((x, y, x + w, y + hh)), g


def count(img, rgb, tol=40, x0=0.0, x1=1.0):
    w, hh = img.size
    n = 0
    px = img.load()
    for xx in range(int(w * x0), int(w * x1)):
        for yy in range(hh):
            p = px[xx, yy]
            if all(abs(p[i] - rgb[i]) <= tol for i in range(3)):
                n += 1
    return n


GREEN, RED, GREY = (0x4c, 0xd3, 0x7a), (0xe8, 0x11, 0x23), (0x8a, 0x8a, 0x8a)
now = time.time()
write_state(replay=True, capturing=True, mic_open=True, mic_muted=False, seq=20, event=None)
t.ok(h.seen("PILL REPLAY \u00b7 MIC"), "REPLAY with the mic on")
img, g_on = pill_pixels()
t.ok(count(img, GREEN, x0=0.5) > 20 and count(img, RED) < 3, "REPLAY · MIC: the mic part is green, nothing red",
     (count(img, GREEN, x0=0.5), count(img, RED)))
write_state(replay=True, capturing=True, mic_open=True, mic_muted=True, seq=21, event=None)
t.ok(h.seen("PILL REPLAY \u00b7 MIC OFF"), "REPLAY with the mic off")
img, g_off = pill_pixels()
t.ok(count(img, GREEN) < 3 and count(img, RED, x0=0.45) > 3, "REPLAY · MIC OFF: no green, the icon slashed in red",
     (count(img, GREEN), count(img, RED, x0=0.45)))
write_state(replay=True, recording=True, capturing=True, rec_since=now - 12, mic_open=True, mic_muted=False, seq=22,
            event=None)
t.ok(h.seen("PILL REC 0:1"), "recording")
img, g_rec_on = pill_pixels()
t.ok(count(img, RED, x1=0.45) > 20 and count(img, GREEN, x0=0.5) > 20,
     "REC · MIC: REC red, the mic part green (told apart at a glance)", (count(img, RED, x1=0.45), count(img, GREEN, x0=0.5)))
write_state(replay=True, recording=True, capturing=True, rec_since=now - 12, mic_open=True, mic_muted=True, seq=23,
            event=None)
t.ok(h.seen("MIC OFF", 3), "recording, mic switched off")
img, g_rec_off = pill_pixels()
t.ok(count(img, GREEN) < 3 and count(img, GREY, x0=0.55) > 20, "REC · MIC OFF: no green, MIC OFF grey",
     (count(img, GREEN), count(img, GREY, x0=0.55)))
t.ok(g_rec_off["Width"] > g_rec_on["Width"], "the sign grows for MIC OFF while recording", (g_rec_on["Width"], g_rec_off["Width"]))
t.eq(g_rec_off["Absolute upper-left X"] + g_rec_off["Width"], g_rec_on["Absolute upper-left X"] + g_rec_on["Width"],
     "and keeps its right edge in the corner")
last_col = max((xx for xx in range(img.size[0]) for yy in range(img.size[1])
                if img.getpixel((xx, yy)) != img.getpixel((img.size[0] // 2, 0)) and count(img.crop((xx, yy, xx + 1, yy + 1)), GREY) == 1),
               default=0)
t.ok(last_col < img.size[0] - 3, "the whole word fits inside the sign", (last_col, img.size[0]))
write_state(replay=True, capturing=True, mic_open=True, mic_muted=False, seq=24, event={"text": "Microphone ON"})
t.ok(h.seen("TOAST Microphone ON"), "toast Microphone ON (its state word in green)")
write_state(replay=True, seq=25, event={"text": "Instant replay ON"})
t.ok(h.seen("TOAST Instant replay ON"), "a plain toast")
g = geometry("nfua-overlay toast")
n = len(logged())
mouse.click(g["Absolute upper-left X"] + 5, g["Absolute upper-left Y"] + 5)
time.sleep(0.6)
t.eq(logged()[n:], [], "a plain toast lets clicks through")
n = len(logged())
hotkeys.toast("Screenshot saved \u00b7 Test Game.png", action="open_last")
t.ok(h.seen("TOAST Screenshot saved \u00b7 Test Game.png  \u00b7  click or Alt+F7: open"), "a toast from the command line can take a click")
g = geometry("nfua-overlay toast")
mouse.click(g["Absolute upper-left X"] + 5, g["Absolute upper-left Y"] + 5)
t.ok(wait(lambda: "--hotkey open_last" in logged()[n:]), "its click opens the last clip", logged()[n:])
hotkeys.toast("Instant replay is off: nothing to save")
t.ok(h.seen("TOAST Instant replay is off: nothing to save"), "toast from the command line's file")
t.ok(not os.path.exists(hotkeys.toast_path()), "the toast file is taken")

# ---------------------------------------------------------------- panel navigation keys
got = []
ps = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
sp = hotkeys.panel_sock()
os.makedirs(os.path.dirname(sp), exist_ok=True)
try:
    os.unlink(sp)
except OSError:
    pass
ps.bind(sp)
ps.listen(5)


def serve():
    while True:
        try:
            c, _ = ps.accept()
        except OSError:
            return
        got.append(c.recv(100).decode().strip())
        c.close()


threading.Thread(target=serve, daemon=True).start()
keys.press("Left")
time.sleep(0.4)
t.eq(got, [], "no panel open: arrow keys are not forwarded")
open(hotkeys.panel_flag(), "w").close()
for k in ("Left", "Return", "Escape"):
    keys.press(k)
t.ok(wait(lambda: got == ["KEY Left", "KEY Return", "KEY Escape"]), "panel open: arrows, Enter, Esc forwarded", got)
keys.press("ctrl+Left")
time.sleep(0.4)
t.eq(len(got), 3, "a modified arrow is not forwarded")
os.unlink(hotkeys.panel_flag())
ps.close()

# ---------------------------------------------------------------- reload on a settings change
pid = h.p.pid
r = subprocess.run([sys.executable, RUN, "--set", "key_save_replay=Alt+F7", "dot=top-left"], capture_output=True,
                   text=True, timeout=20)
t.eq(r.returncode, 0, "settings changed", r.stderr)
t.ok(wait(lambda: sum(1 for ln in h.lines if ln.startswith("READY")) >= 2, 8), "the helper reloaded itself", h.lines[-4:])
t.eq(h.p.pid, pid, "same process (exec), the lock is kept")
n = len(logged())
keys.press("alt+F10")
keys.press("alt+F7")
t.ok(wait(lambda: logged()[n:] == ["--hotkey save_replay"]), "new key works, the old one is free", logged()[n:])
h3 = subprocess.run([sys.executable, RUN, "--key-helper"], capture_output=True, text=True, timeout=20)
t.ok("already running" in h3.stderr, "still one copy after the reload", h3.stderr)
write_state(replay=True, seq=4)
t.ok(h.seen("DOT replay"), "dot after the reload")
geo = geometry("nfua-overlay dot")
t.ok(geo.get("Absolute upper-left X", 999) < 40, "dot moved to the top left", geo)
r = subprocess.run([sys.executable, RUN, "--set", "key_record=q"], capture_output=True, text=True, timeout=20)
t.ok(r.returncode != 0, "a bare letter as a hotkey is refused", r.stdout + r.stderr)

# toggling hotkeys_enabled=false reloads the helper and stops global key grabbing
r_disable = subprocess.run([sys.executable, RUN, "--set", "hotkeys_enabled=false"], capture_output=True, text=True, timeout=20)
t.eq(r_disable.returncode, 0, "--set hotkeys_enabled=false", r_disable.stderr)
t.ok(wait(lambda: sum(1 for ln in h.lines if ln.startswith("READY")) >= 3, 8), "helper reloaded after disabling hotkeys", h.lines[-4:])
n = len(logged())
keys.press("alt+F7")
time.sleep(0.5)
t.eq(logged()[n:], [], "disabling hotkeys_enabled stops global key grabbing", logged()[n:])
subprocess.run([sys.executable, RUN, "--set", "hotkeys_enabled=true"], capture_output=True, text=True, timeout=20)
wait(lambda: sum(1 for ln in h.lines if ln.startswith("READY")) >= 4, 8)

# ---------------------------------------------------------------- the fixed unit (stand-in: the harness's restart test mode)
from nfua_common import restart  # noqa: E402

t.ok(restart.test_file(), "the harness records unit calls instead of touching systemd")
restart.test_calls(clear=True)
NOMARK = {k: v for k, v in os.environ.items() if k != "NFUA_OVERLAY_KEYS_UNIT"}
t.eq(hotkeys.helper_pid(), h.p.pid, "the running helper is found by its lock")
r = subprocess.run([sys.executable, RUN, "--key-helper"], capture_output=True, text=True, timeout=30, env=NOMARK)
t.ok(r.returncode == 0 and "already running" in r.stderr and not [c for c in restart.test_calls() if c["op"] == "start"],
     "the sign-in step leaves a running helper alone (no unit started)", (r.stderr, restart.test_calls()))
old = h.p.pid
r = subprocess.run([sys.executable, RUN, "--key-helper", "--restart"], capture_output=True, text=True, timeout=40,
                   env=NOMARK)
calls = restart.test_calls(clear=True)
starts = [c for c in calls if c["op"] == "start"]
t.ok(r.returncode == 0 and wait(lambda: h.p.poll() is not None, 5), "--restart: the old helper quit", (r.stderr, h.p.poll()))
t.ok(starts and starts[0]["unit"] == "nfua-overlay-keys" and starts[0]["description"] == "Overlay hotkeys"
     and starts[0]["fixed"] and starts[0]["argv"][-1] == "--key-helper" and "NFUA_OVERLAY_KEYS_UNIT" in starts[0]["env"],
     "started as the fixed unit nfua-overlay-keys, \"Overlay hotkeys\", marked to run there", starts)
t.ok([c for c in calls if c["op"] == "stop" and c["unit"] == "nfua-overlay-keys"], "the fixed name is stopped first (the library also stops "
     "numbered leftovers nfua-overlay-keys-<n>)", calls)
t.ok("--unit=nfua-overlay-keys" in starts[0]["command"] and "--description=Overlay hotkeys" in starts[0]["command"],
     "systemd-run line: the fixed name and a plain description", starts[0]["command"][:6] if starts else None)
t.ok(starts[0].get("restart_on_failure") is True and "Restart=on-failure" in starts[0]["command"],
     "Perf P1-11: nfua-overlay-keys unit uses Restart=on-failure with clean backoff", starts[0]["command"])
newpid = wait(hotkeys.helper_pid, 10)
t.ok(newpid and newpid != old, "a new helper runs (from the unit's command)", newpid)


def kill_own(pid):
    """End a helper this test started: by pid, after checking it is on our hidden screen."""
    try:
        with open("/proc/%d/environ" % pid, "rb") as f:
            env = dict(e.split(b"=", 1) for e in f.read().split(b"\0") if b"=" in e)
    except OSError:
        return
    if env.get(b"DISPLAY", b"").decode() == os.environ.get("DISPLAY"):
        os.kill(pid, 15)


kill_own(newpid)
t.ok(wait(lambda: hotkeys.helper_pid() is None, 5), "that helper stopped")
r = subprocess.run([sys.executable, RUN, "--key-helper"], capture_output=True, text=True, timeout=30, env=NOMARK)
starts = [c for c in restart.test_calls(clear=True) if c["op"] == "start"]
t.ok(r.returncode == 0 and starts and starts[0]["unit"] == "nfua-overlay-keys", "the sign-in step with no helper "
     "running starts the fixed unit", (r.stderr, starts))
p2 = wait(hotkeys.helper_pid, 10)
t.ok(p2, "and the helper comes up", p2)
if p2:
    kill_own(p2)
    wait(lambda: hotkeys.helper_pid() is None, 5)

# ---------------------------------------------------------------- a copy inside its own unit, not marked (2026-11-20)
# nfua-shell --restart overlay started the unit with a bare `--key-helper`: that copy handed itself to the
# unit again and systemd stopped the unit it ran in. Its cgroup (stand-in file) now counts as "inside".
CG = os.path.join(W, "cgroup")
for line, inside in (("0::/user.slice/user-1000.slice/user@1000.service/app.slice/nfua-overlay-keys.service", True),
                     ("0::/user.slice/user-1000.slice/user@1000.service/app.slice/nfua-overlay-keys-011525.service", True),
                     ("0::/user.slice/user-1000.slice/session-2.scope", False),
                     ("0::/user.slice/user-1000.slice/user@1000.service/app.slice/nfua-overlay-keysx.service", False),
                     ("0::/user.slice/user-1000.slice/user@1000.service/app.slice/nfua-overlay.service", False)):
    with open(CG, "w") as f:
        f.write(line + "\n")
    os.environ.pop("NFUA_OVERLAY_KEYS_UNIT", None)
    os.environ["NFUA_OVERLAY_CGROUP_FILE"] = CG
    got = hotkeys.inside_unit()
    os.environ["NFUA_OVERLAY_KEYS_UNIT"] = "1"
    del os.environ["NFUA_OVERLAY_CGROUP_FILE"]
    t.eq(got, inside, "cgroup %s counts as inside the helper's unit: %s" % (line.rsplit("/", 1)[-1], inside))
os.environ["NFUA_OVERLAY_CGROUP_FILE"] = os.path.join(W, "no-such-cgroup")
t.ok(not hotkeys.inside_unit() or os.environ.get("NFUA_OVERLAY_KEYS_UNIT"), "an unreadable cgroup is not inside")
del os.environ["NFUA_OVERLAY_CGROUP_FILE"]

with open(CG, "w") as f:
    f.write("0::/user.slice/user-1000.slice/user@1000.service/app.slice/nfua-overlay-keys.service\n")
CGENV = dict(NOMARK, NFUA_OVERLAY_CGROUP_FILE=CG)
for extra in ([], ["--restart"]):
    restart.test_calls(clear=True)
    p3 = subprocess.Popen([sys.executable, RUN, "--key-helper"] + extra, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=CGENV)
    up = wait(hotkeys.helper_pid, 10)
    calls = restart.test_calls(clear=True)
    t.ok(up == p3.pid and p3.poll() is None,
         "unmarked --key-helper %sin the unit's cgroup runs the helper itself (same pid)" % " ".join(extra + [""]),
         (up, p3.pid, p3.poll()))
    t.ok(not [c for c in calls if c["op"] in ("start", "stop")],
         "and never starts or stops its own unit %s" % " ".join(extra), calls)
    if up:
        kill_own(up)
    try:
        p3.wait(5)
    except subprocess.TimeoutExpired:
        p3.kill()
        p3.wait()
    wait(lambda: hotkeys.helper_pid() is None, 5)

h.stop()
t.ok(h.p.returncode is not None, "helper stopped")

# ---------------------------------------------------------------- lock-screen hardening (overlayx.c)
print("--", "lock-screen hardening")
# 1) NFUA_OVERLAY_TEST=1 + NFUA_OVERLAY_LOCKED=1 blocks dot, toast, hotkeys, and panel nav
ps_lock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
sp_lock = hotkeys.panel_sock()
try:
    os.unlink(sp_lock)
except OSError:
    pass
ps_lock.bind(sp_lock)
ps_lock.listen(5)
got_lock = []


def serve_lock():
    while True:
        try:
            c, _ = ps_lock.accept()
        except OSError:
            return
        got_lock.append(c.recv(100).decode().strip())
        c.close()


threading.Thread(target=serve_lock, daemon=True).start()
open(hotkeys.panel_flag(), "w").close()
hl = Helper({"NFUA_OVERLAY_TEST": "1", "NFUA_OVERLAY_LOCKED": "1"})
t.ok(hl.seen("READY"), "locked helper ready")
n = len(logged())
write_state(replay=True, recording=True, capturing=True, seq=90, event={"text": "Suppressed toast"})
hotkeys.toast("Suppressed cli toast", action="open_last")
time.sleep(0.4)
t.ok(not mapped("nfua-overlay dot") and not mapped("nfua-overlay toast"),
     "locked: dot and toast stay unmapped")
for combo in ("alt+F7", "alt+F9", "alt+z", "Left", "Return", "Escape"):
    keys.press(combo)
time.sleep(0.5)
t.eq(logged()[n:], [], "locked: raw hotkeys ignored", logged()[n:])
t.eq(got_lock, [], "locked: panel nav keys ignored", got_lock)
hl.stop()
os.unlink(hotkeys.panel_flag())
ps_lock.close()

# 2) Live lockscreen marker + VisibilityNotify unmap (no NFUA_OVERLAY_LOCKED override)
fake_bin_ok = os.path.join(W, "fake-bus-ok")
os.makedirs(fake_bin_ok, exist_ok=True)
for cmd, body in (("busctl", "#!/bin/sh\necho 'b false'\n"), ("gdbus", "#!/bin/sh\necho '(false,)'\n")):
    p_cmd = os.path.join(fake_bin_ok, cmd)
    with open(p_cmd, "w") as f:
        f.write(body)
    os.chmod(p_cmd, 0o755)

base_unlocked_overrides = {"NFUA_OVERLAY_LOCKED": None, "PATH": fake_bin_ok + ":" + os.environ["PATH"]}
marker_dir = os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua", "lockscreen")
os.makedirs(marker_dir, mode=0o700, exist_ok=True)
hm = Helper(base_unlocked_overrides)
t.ok(hm.seen("READY"), "marker-test helper ready")
write_state(replay=True, capturing=True, seq=91, event=None)
t.ok(wait(lambda: mapped("nfua-overlay dot")), "unlocked: dot mapped before lock")
sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
marker_file = os.path.join(marker_dir, "locked-%d" % sleeper.pid)
with open(marker_file, "w") as f:
    f.write(str(sleeper.pid))
# Raise a window over the screen to trigger VisibilityNotify on dotw
cov = X.XCreateSimpleWindow(gd, X.XDefaultRootWindow(gd), 0, 0, 1920, 1080, 0, 0, 0)
X.XMapRaised(gd, cov)
X.XSync(gd, 0)
t.ok(wait(lambda: not mapped("nfua-overlay dot"), 3.0),
     "VisibilityNotify while lockscreen marker is live unmaps dot instead of raising")
n = len(logged())
keys.press("alt+F7")
time.sleep(0.5)
t.eq(logged()[n:], [], "live lockscreen marker blocks raw hotkeys", logged()[n:])
X.XDestroyWindow(gd, cov)
X.XSync(gd, 0)
hm.stop()

# Spoofed NFUA_OVERLAY_LOCKED=0 without NFUA_OVERLAY_TEST=1 must NOT bypass marker
spoof_overrides = dict(base_unlocked_overrides, NFUA_OVERLAY_LOCKED="0", NFUA_OVERLAY_TEST=None)
hs = Helper(spoof_overrides)
t.ok(hs.seen("READY"), "spoof-test helper ready")
n = len(logged())
write_state(replay=True, capturing=True, seq=92, event=None)
keys.press("alt+F7")
time.sleep(0.5)
t.ok(not mapped("nfua-overlay dot") and logged()[n:] == [],
     "NFUA_OVERLAY_LOCKED=0 without NFUA_OVERLAY_TEST=1 does not bypass lockscreen marker")
hs.stop()
os.unlink(marker_file)
sleeper.terminate()
sleeper.wait(timeout=5)

# 3) Fail-closed when D-Bus LockedHint query errors (and no override/marker)
fake_bin_fail = os.path.join(W, "fake-bus-fail")
os.makedirs(fake_bin_fail, exist_ok=True)
for cmd in ("busctl", "gdbus"):
    p_cmd = os.path.join(fake_bin_fail, cmd)
    with open(p_cmd, "w") as f:
        f.write("#!/bin/sh\nexit 1\n")
    os.chmod(p_cmd, 0o755)
fail_overrides = {"NFUA_OVERLAY_LOCKED": None, "PATH": fake_bin_fail + ":" + os.environ["PATH"]}
hf = Helper(fail_overrides)
t.ok(hf.seen("READY"), "fail-closed helper ready")
n = len(logged())
write_state(replay=True, capturing=True, seq=93, event={"text": "Should fail closed"})
hotkeys.toast("Should also fail closed", action="open_last")
keys.press("alt+F7")
time.sleep(0.6)
t.ok(not mapped("nfua-overlay dot") and not mapped("nfua-overlay toast") and logged()[n:] == [],
     "D-Bus error fails closed: dot/toast unmapped and hotkeys ignored")
hf.stop()

# ---------------------------------------------------------------- Perf P0-1 & P1-11: zero hot-path busctl + X error handler
print("--", "Perf P0-1 zero hot-path busctl + inotify lock + X error handler")
bus_log = os.path.join(W, "busctl-calls.log")
fake_bin_count = os.path.join(W, "fake-bus-count")
os.makedirs(fake_bin_count, exist_ok=True)
for cmd, out in (("busctl", "b false"), ("gdbus", "(false,)")):
    p_cmd = os.path.join(fake_bin_count, cmd)
    with open(p_cmd, "w") as f:
        f.write('#!/bin/sh\necho "%s $*" >> "%s"\necho "%s"\n' % (cmd, bus_log, out))
    os.chmod(p_cmd, 0o755)


def bus_calls():
    try:
        with open(bus_log) as f:
            return [ln.strip() for ln in f if ln.strip()]
    except OSError:
        return []


hp = Helper({"NFUA_OVERLAY_LOCKED": None, "PATH": fake_bin_count + ":" + os.environ["PATH"]})
t.ok(hp.seen("READY"), "perf helper ready")
t.eq(len(bus_calls()), 1, "exactly 1 startup logind seed call", bus_calls())

# Unbound key presses (e.g. game movement keys) and state writes trigger ZERO busctl forks
for _ in range(5):
    keys.press("w")
    keys.press("a")
    keys.press("space")
write_state(replay=True, capturing=True, seq=101, event=None)
write_state(replay=True, recording=True, capturing=True, rec_since=time.time() - 5, seq=102, event=None)
time.sleep(0.6)
t.eq(len(bus_calls()), 1, "Perf P0-1: unbound keys & state updates trigger ZERO busctl forks", bus_calls())

# Bound hotkey triggers action with ZERO busctl forks (lock state tracked via inotify)
n_act = len(logged())
keys.press("alt+F7")
t.ok(wait(lambda: "--hotkey save_replay" in logged()[n_act:]), "bound hotkey works without busctl fork")
t.eq(len(bus_calls()), 1, "Perf P0-1: bound hotkey uses cached/inotify lock state (0 extra busctl calls)", bus_calls())

# Creating lockscreen marker inotify-unmaps dot and blocks bound hotkey with 0 busctl calls
sleeper2 = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
marker2 = os.path.join(marker_dir, "locked-%d" % sleeper2.pid)
with open(marker2, "w") as f:
    f.write(str(sleeper2.pid))
t.ok(wait(lambda: not mapped("nfua-overlay dot"), 3.0), "inotify marker creation unmaps dot immediately")
n_act = len(logged())
keys.press("alt+F7")
time.sleep(0.4)
t.eq(logged()[n_act:], [], "inotify marker blocks bound hotkey")
t.eq(len(bus_calls()), 1, "still 0 extra busctl calls on lock marker", bus_calls())
os.unlink(marker2)
sleeper2.terminate()
sleeper2.wait(timeout=5)
time.sleep(0.3)
n_act = len(logged())
keys.press("alt+F7")
t.ok(wait(lambda: "--hotkey save_replay" in logged()[n_act:]), "inotify marker removal unlocks without restart")

# Perf P1-11: transient BadWindow (dead _NET_ACTIVE_WINDOW) never crashes overlayx
dead_w = X.XCreateSimpleWindow(gd, X.XDefaultRootWindow(gd), 0, 0, 100, 100, 0, 0, 0)
X.XSync(gd, 0)
atom_act = X.XInternAtom(gd, b"_NET_ACTIVE_WINDOW", 0)
atom_win = X.XInternAtom(gd, b"WINDOW", 0)
X.XChangeProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong,
                              ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
X.XDestroyWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
val = ctypes.c_ulong(dead_w)
X.XChangeProperty(gd, X.XDefaultRootWindow(gd), atom_act, atom_win, 32, 0, ctypes.byref(val), 1)
X.XDestroyWindow(gd, dead_w)
X.XSync(gd, 0)
write_state(replay=True, capturing=True, seq=103, event={"text": "After BadWindow"})
t.ok(hp.seen("TOAST After BadWindow") and hp.p.poll() is None,
     "Perf P1-11: transient BadWindow does not crash overlayx", hp.p.poll())
hp.stop()

sys.exit(t.finish())
