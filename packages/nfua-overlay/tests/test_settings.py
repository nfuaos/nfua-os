"""The settings window on the harness's hidden 4K screen at 2x (argument: dark | light): every page
opens and is pictured; options apply at once (settings file), the live texts (memory, MB per
minute, capture method and why), Reset to defaults, the microphone meter (stand-in tone), the
clips usage, `--settings PAGE`, the Claude gate. Hotkey conflicts (own keys, the desktop's,
a stand-in Key Binder) and the clean-up of old clips (stand-in Trash) are checked too."""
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
from nfua_common.testing.check import Checks  # noqa: E402

MODE = sys.argv[1] if len(sys.argv) > 1 else "dark"
t = Checks("settings " + MODE)
W = os.environ["W"]
RUN = os.path.join(HERE, "run.py")
SHOTS = os.path.join(W, "shots")
os.makedirs(SHOTS, exist_ok=True)
for k in [k for k in os.environ if k.startswith("CLAUDE")]:
    del os.environ[k]
TONE = "exec ffmpeg -hide_banner -loglevel quiet -re -f lavfi -i sine=f=%d:sample_rate=48000 -ac %d -f s16le -"
CLIPS = os.path.join(W, "clips")
BIN = os.path.join(W, "kb-bin")
os.makedirs(BIN)
with open(os.path.join(BIN, "nfua-keybinder"), "w") as f:
    f.write("#!/bin/sh\necho '%s'\n" % json.dumps({"bindings": [
        {"id": "xfconf-commands:custom:<Alt>F6", "combo": "Alt+F6", "label": "Test launcher", "state": "active",
         "source": {"id": "xfconf-commands"}},
        {"id": "watchers:overlay", "combo": "Alt+F10", "label": "NFUA Overlay: save replay", "state": "active",
         "source": {"id": "watchers"}}]}))
os.chmod(os.path.join(BIN, "nfua-keybinder"), 0o755)
TRASHLOG = os.path.join(W, "trash.log")
with open(os.path.join(BIN, "trash"), "w") as f:
    f.write('#!/bin/sh\nfor p in "$@"; do echo "$p" >> "%s"; rm -f -- "$p"; done\n' % TRASHLOG)
os.chmod(os.path.join(BIN, "trash"), 0o755)
os.environ.update({
    "PATH": BIN + ":" + os.environ["PATH"], "NFUA_OVERLAY_TRASH": os.path.join(BIN, "trash"),
    "NFUA_OVERLAY_ENCODER": "libx264", "NFUA_OVERLAY_RING": os.path.join(W, "ring"),
    "NFUA_OVERLAY_AUDIO_DESKTOP": TONE % (440, 2), "NFUA_OVERLAY_AUDIO_MIC": TONE % (880, 1),
    "NFUA_OVERLAY_IDLE_EXIT": "3", "NFUA_OVERLAY_GSR": "/nonexistent/gpu-screen-recorder",
    "NFUA_SHELL_THEME": MODE, "NFUA_OVERLAY_BENCH": os.path.join(W, "Benchmarks"),
})
from nfua_overlay import engine, hotkeys, settings, storage  # noqa: E402

PSOCK = hotkeys.panel_sock()


def run(*args, env=None):
    r = subprocess.run([sys.executable, RUN] + list(args), capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, **(env or {})))
    return r.returncode, r.stdout.strip(), r.stderr.strip()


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


def dbg(**cmd):
    r = instance.ask(PSOCK, "SETTINGSDEBUG " + json.dumps(cmd), timeout=10)
    try:
        return json.loads(r) if r and r.startswith("{") else {}
    except ValueError:
        return {}


def stored():
    try:
        with open(settings.path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def shot(name):
    from nfua_common.testing import hidden
    p = os.path.join(SHOTS, "%s-%s.png" % (name, MODE))
    hidden.shot(p)
    return os.path.exists(p)


# ---------------------------------------------------------------- pure parts
t.eq(settings.complete({"replay_minutes": 5})["replay_seconds"], 300, "an older file's replay_minutes carries over")
c = settings.complete({"bitrate": 50})
t.ok(c["quality"] == "custom" and c["bitrate_now"] == 50, "an older file's bit rate stays (custom)", c["quality"])
c = settings.complete({})
t.ok(c["quality"] == "balanced" and c["bitrate_now"] == 35 and c["replay_seconds"] == 120, "defaults: balanced, 2 min")
t.eq(settings.complete({"quality": "high"})["bitrate_now"], 60, "high = 60 Mbit/s")
s0 = settings.load()
t.eq(s0["hotkeys_enabled"], False, "global hotkeys opt-in (False by default)")
t.eq(s0["key_bench"], "Alt+Shift+F2", "benchmark default hotkey is Alt+Shift+F2")
t.ok(hotkeys.conflict("record", "Alt+F10", s0, taken={}).startswith("already used here"), "conflict with own key")
t.ok(hotkeys.conflict("record", "Alt+Q", s0, taken={}).startswith("used by the desktop"), "conflict with the desktop")
t.eq(hotkeys.conflict("record", "Alt+F9", s0, taken={}), "", "its own key is fine")
taken = hotkeys.keybinder_taken(refresh=True)
t.eq(taken, {"Alt+F6": "Test launcher"}, "Key Binder list read; the overlay's own watcher left out", taken)
t.eq(hotkeys.conflict("record", "Alt+F6", s0), "used by: Test launcher", "conflict from the Key Binder")

# ---------------------------------------------------------------- storage and clean-up
G = os.path.join(CLIPS, "Test Game")
os.makedirs(G)
old_clip = os.path.join(G, "Test Game 2026-01-01 10-00-00 replay.mkv")
new_clip = os.path.join(G, "Test Game 2026-11-19 10-00-00.mkv")
other = os.path.join(G, "my own video.mkv")
for p, age in ((old_clip, 40), (new_clip, 1), (other, 400)):
    with open(p, "wb") as f:
        f.write(b"x" * 1000)
    os.utime(p, (time.time() - age * 86400, time.time() - age * 86400))
u = storage.usage(CLIPS)
t.ok(u["count"] == 2 and u["bytes"] == 2000 and u["games"] == 1, "usage counts only the overlay's clips", u)
run("--set", "folder=" + CLIPS)
eng = engine.Engine(display=os.environ.get("DISPLAY"))
t.eq(eng.cleanup(), 0, "clean-up off by default: nothing moved")
run("--set", "cleanup_days=30")
eng = engine.Engine(display=os.environ.get("DISPLAY"))
t.eq(eng.cleanup(), 1, "clean-up on (30 days): one old clip to the Trash")
t.ok(not os.path.exists(old_clip) and os.path.exists(new_clip) and os.path.exists(other),
     "only the old clip with the overlay's name went; the user's own file stayed")
run("--set", "cleanup_days=0")

# ---------------------------------------------------------------- the window, every page
run("--set", "folder=/home/jdoe/Videos")                # a neutral path in the pictures
before = stored()
p = subprocess.Popen([sys.executable, RUN, "--settings"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
t.ok(wait(lambda: state().get("settings_open"), 20), "--settings opens the window", p.poll())
time.sleep(0.5)
t.eq(stored(), before, "opening the window changes no setting")
time.sleep(0.8)
pages = ("start", "replay", "recording", "capture", "sound", "hotkeys", "fps", "storage")
for pg in pages:
    d = dbg(page=pg)
    t.ok(d.get("page") == pg and d.get("nav") == [pg], "page %s shown, its row marked" % pg, (d.get("page"), d.get("nav")))
    time.sleep(0.4)
    t.ok(shot("settings-" + pg), "picture of %s" % pg)
d = dbg(page="start")
lab = d.get("labels", {})
t.ok(lab.get("state", "").startswith("Instant replay: OFF"), "Getting started: replay OFF", lab.get("state"))
t.ok("screen grab" in lab.get("method", "") and "not installed" in lab.get("method", ""),
     "capture method and why (no gpu-screen-recorder here)", lab.get("method"))
t.ok("Alt+F10" in lab.get("howto", "") and "2 min" in lab.get("howto", ""), "how to save, with the key", lab.get("howto"))

# ---------------------------------------------------------------- apply at once
dbg(page="recording", set=["folder", CLIPS])
t.eq(stored().get("folder"), CLIPS, "folder saved at once")
d = dbg(page="replay", set=["replay_seconds", 300])
t.eq(stored().get("replay_seconds"), 300, "replay length saved at once")
t.ok("5 min" in d["labels"]["ram"], "memory text follows", d["labels"]["ram"])
d = dbg(set=["quality", "high"])
t.ok(stored().get("quality") == "high" and "60 Mbit/s" in d["labels"]["mbmin"], "quality preset: 60 Mbit/s per minute text",
     d["labels"]["mbmin"])
t.eq(d["enabled"]["bitrate"], False, "custom bit rate only for Custom")
d = dbg(page="recording", set=["quality", "custom"])
t.eq(d["enabled"]["bitrate"], True, "Custom enables the bit rate")
d = dbg(set=["bitrate", 80])
t.ok(stored().get("bitrate") == 80 and "80 Mbit/s" in d["labels"]["mbmin"], "custom bit rate used", d["labels"]["mbmin"])
d = dbg(page="hotkeys", set=["hotkeys_enabled", True])
t.eq(stored().get("hotkeys_enabled"), True, "hotkeys_enabled toggle saved at once")
dbg(page="hotkeys", reset="hotkeys")
t.eq(stored().get("hotkeys_enabled"), False, "Reset to defaults (Hotkeys page) restores hotkeys_enabled=False")
dbg(page="capture", set=["backend", "ffmpeg"])
t.eq(stored().get("backend"), "ffmpeg", "capture method saved")
d = dbg(page="replay", reset="replay")
st = stored()
t.ok(st.get("replay_seconds") == 120 and st.get("quality") == "balanced", "Reset to defaults (Instant Replay page)", st)
t.eq(st.get("backend"), "ffmpeg", "reset leaves other pages alone")
dbg(page="capture", reset="capture")
t.eq(stored().get("backend"), "auto", "Capture page reset")

# ---------------------------------------------------------------- try it, microphone, storage
d = dbg(page="start")
instance.ask(PSOCK, "SETTINGSDEBUG " + json.dumps({"page": "start"}), timeout=5)
rc, out, err = run("--replay", "on")
t.ok(wait(lambda: dbg().get("labels", {}).get("state", "").startswith("Instant replay: ON"), 10),
     "Getting started shows the replay ON", dbg().get("labels", {}).get("state"))
run("--replay", "off")
d = dbg(page="sound", test_mic=1)
t.ok(wait(lambda: dbg().get("meter", 0) > 5, 4), "the meter moves while the microphone test runs")
t.ok(wait(lambda: dbg()["labels"]["meter"].startswith("Loudest:"), 6), "test result shown", dbg()["labels"]["meter"])
d = dbg(page="storage")
t.ok("1 file" in d["labels"]["used"], "Storage page: clips used", d["labels"]["used"])

# ---------------------------------------------------------------- --settings PAGE on the running window
rc, out, err = run("--settings", "hotkeys")
t.ok(wait(lambda: state().get("settings_page") == "hotkeys", 5), "--settings hotkeys opens that page", state().get("settings_page"))
instance.ask(PSOCK, "QUIT", timeout=3)
try:
    p.wait(timeout=10)
except subprocess.TimeoutExpired:
    p.kill()

# ---------------------------------------------------------------- Claude gate
p = subprocess.Popen([sys.executable, RUN, "--settings", "replay"], env=dict(os.environ, CLAUDECODE="1"),
                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
t.ok(wait(lambda: state().get("settings_open"), 20), "window opens from a Claude session (to read)")
d = dbg()
t.ok(d and not any(d.get("enabled", {}).values()), "every option is disabled there", d.get("enabled"))
instance.ask(PSOCK, "QUIT", timeout=3)
try:
    p.wait(timeout=10)
except subprocess.TimeoutExpired:
    p.kill()

keep = os.environ.get("NFUA_OVERLAY_SHOTS")
if keep and os.path.isdir(keep):
    import shutil
    for n in os.listdir(SHOTS):
        shutil.copy(os.path.join(SHOTS, n), keep)
sys.exit(t.finish())
