"""Backend B (gpu-screen-recorder) with a stand-in program (tests/fake_gsr.py): choice and
fallback, its command line, saving through signals and filing the clips by game with track
titles, recording beside the replay, the microphone node (stand-in pw-loopback / pactl), quit
during a recording. Hidden screen, no window manager, a stand-in game window."""
import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
from nfua_overlay import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("gsr")
W = os.environ["W"]
RUN = os.path.join(HERE, "run.py")
for k in [k for k in os.environ if k.startswith("CLAUDE")]:
    del os.environ[k]
FAKE = os.path.join(HERE, "tests", "fake_gsr.py")
GLOG = os.path.join(W, "gsr.log")
PLOG = os.path.join(W, "pw.log")
for name, body in (("pw-loopback", 'echo "loopback $*" >> "%s"; exec sleep 600' % PLOG),
                   ("pactl", 'echo "pactl $*" >> "%s"' % PLOG)):
    p = os.path.join(W, "standin-" + name)
    with open(p, "w") as f:
        f.write("#!/bin/sh\n%s\n" % body)
    os.chmod(p, 0o755)
STEAM = os.path.join(W, "steam")
os.makedirs(os.path.join(STEAM, "steamapps"))
with open(os.path.join(STEAM, "steamapps", "appmanifest_4242.acf"), "w") as f:
    f.write('"AppState"\n{\n "appid" "4242"\n "name" "Test Game"\n}\n')
CLIPS = os.path.join(W, "clips")
os.environ.update({"NFUA_OVERLAY_GSR": FAKE, "FAKE_GSR_LOG": GLOG, "NFUA_OVERLAY_IDLE_EXIT": "3",
                   "NFUA_OVERLAY_STEAM": STEAM, "NFUA_OVERLAY_RING": os.path.join(W, "ring"),
                   "NFUA_OVERLAY_PW_LOOPBACK": os.path.join(W, "standin-pw-loopback"),
                   "NFUA_OVERLAY_PACTL": os.path.join(W, "standin-pactl"), "NFUA_OVERLAY_GSR_SETTLE": "0.8",
                   "NFUA_OVERLAY_ENCODER": "libx264",
                   "NFUA_OVERLAY_AUDIO_DESKTOP": "exec ffmpeg -loglevel quiet -re -f lavfi -i sine=f=440:sample_rate=48000 -ac 2 -f s16le -",
                   "NFUA_OVERLAY_AUDIO_MIC": "exec ffmpeg -loglevel quiet -re -f lavfi -i sine=f=880:sample_rate=48000 -ac 1 -f s16le -"})
from nfua_overlay import engine, gsr, settings  # noqa: E402


def run(*args, env=None):
    r = subprocess.run([sys.executable, RUN] + list(args), capture_output=True, text=True, timeout=90,
                       env=dict(os.environ, **(env or {})))
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def js(x):
    try:
        return json.loads(x)
    except ValueError:
        return {}


def status():
    return js(run("--status")[1])


def wait(cond, limit=20.0):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        v = cond()
        if v:
            return v
        time.sleep(0.2)
    return cond()


def glog():
    try:
        with open(GLOG) as f:
            return [json.loads(ln) for ln in f if ln.strip()]
    except OSError:
        return []


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type:stream_tags=title", "-of", "json",
                        path], capture_output=True, text=True)
    return js(r.stdout).get("streams", [])


# ---------------------------------------------------------------- pure parts
s = settings.load()
t.eq(engine.backend_choice(dict(s, backend="auto")), "gsr", "auto picks gpu-screen-recorder when installed")
t.eq(engine.backend_choice(dict(s, backend="ffmpeg")), "ffmpeg", "the setting can force ffmpeg")
t.eq(engine.backend_choice(dict(s, backend="auto"), env={"NFUA_OVERLAY_GSR": "/nonexistent", "HOME": "/nonexistent"}),
     "ffmpeg", "auto without gpu-screen-recorder: ffmpeg")
a = gsr.argv(dict(s, fps="60", bitrate_now=50, codec="hevc", container="mkv", resolution="1440", cursor=True),
             (3840, 2160), "/o", "/r", ["default_output", "nfua-overlay-mic"], "/bin/gsr", 120)
j = " ".join(a)
t.ok("-w focused -s 2560x1440 -f 60 -k hevc -bm cbr -q 50000 -c mkv -r 120 -o /o -ro /r" in j, "command line", j)
t.ok("-a default_output -a nfua-overlay-mic -ac aac" in j, "one -a per track (own tracks), AAC")
t.eq(gsr.save_signal(None, 120), signal.SIGUSR1, "save all = SIGUSR1")
t.eq(gsr.save_signal(30, 120), signal.SIGRTMIN + 2, "save 30 s = SIGRTMIN+2")
t.eq(gsr.save_signal(45, 120), signal.SIGRTMIN + 3, "save 45 s = the next longer (1 min)")
t.eq(gsr.save_signal(300, 120), signal.SIGUSR1, "longer than the buffer = all")

# ---------------------------------------------------------------- the stand-in game window
game = subprocess.Popen([sys.executable, os.path.join(HERE, "tests", "xwin.py"), "testgame"],
                        env=dict(os.environ, SteamAppId="4242"), stdout=subprocess.PIPE, text=True)
game.stdout.readline()
run("--set", "folder=" + CLIPS, "fps=30", "resolution=720", "bitrate=5")

# ---------------------------------------------------------------- replay with gsr
rc, out, err = run("--replay", "on")
st = wait(lambda: status() if status().get("capturing") else None, 10) or {}
t.ok(rc == 0 and st.get("backend") == "gsr", "replay on runs gpu-screen-recorder", (out, st.get("backend"), st.get("last_error")))
t.eq(st.get("capture", {}).get("source"), "focused window", "it records the focused window")
argv = next((x["argv"] for x in glog() if "argv" in x), [])
t.ok("-w" in argv and argv[argv.index("-w") + 1] == "focused" and "nfua-overlay-mic" in " ".join(argv),
     "started with -w focused and the overlay's microphone node", argv)
with open(PLOG) as f:
    pl = f.read()
t.ok("loopback -n nfua-overlay-mic" in pl and "media.class=Audio/Source" in pl, "microphone node made", pl)
rc, out, err = run("--save-replay", "--wait")
path = js(out).get("saving", "")
t.ok(rc == 0 and path.startswith(os.path.join(CLIPS, "Test Game") + "/") and path.endswith(" replay.mkv")
     and os.path.isfile(path), "replay saved by gpu-screen-recorder, filed under the game", out + err)
streams = probe(path)
t.eq([x["codec_type"] for x in streams], ["video", "audio"], "clip with one sound track (merged by gpu-screen-recorder)")
t.eq([x.get("tags", {}).get("title") for x in streams][1:], ["Desktop sound + microphone"], "track title added")
t.ok("default_output|nfua-overlay-mic" in argv, "desktop and the overlay's microphone node merged into track 1", argv)
incoming = os.path.join(CLIPS, ".nfua-overlay-incoming", "replay")
t.eq(os.listdir(incoming), [], "gpu-screen-recorder's own file is gone from the incoming folder")
rc, out, err = run("--save-replay", "30", "--wait")
t.ok(rc == 0 and os.path.isfile(js(out).get("saving", "")), "a 30 s save")
t.ok({"signal": "SIGUSR1"} in glog() and {"signal": int(signal.SIGRTMIN) + 2} in glog(),
     "signals: SIGUSR1 for all, SIGRTMIN+2 for 30 s", [x for x in glog() if "signal" in x])

# ---------------------------------------------------------------- microphone mute
rc, out, err = run("--mic", "mute")
t.ok(rc == 0 and wait(lambda: "pactl set-source-mute nfua-overlay-mic 1" in open(PLOG).read(), 5),
     "mute = the overlay's node only", open(PLOG).read()[-200:])
run("--mic", "unmute")
t.ok(wait(lambda: "pactl set-source-mute nfua-overlay-mic 0" in open(PLOG).read(), 5), "unmute")
run("--set", "mic_gain_db=9")
t.ok(wait(lambda: "pactl set-source-volume nfua-overlay-mic 9dB" in open(PLOG).read(), 5),
     "the boost is the node's volume, at once (the real microphone's level untouched)", open(PLOG).read()[-200:])
run("--set", "mic_gain_db=0")
t.ok("alsa" not in open(PLOG).read() and "@DEFAULT_SOURCE@" not in open(PLOG).read(), "the real microphone is never muted")

# ---------------------------------------------------------------- recording beside the replay
rc, out, err = run("--record", "start")
rfile = js(out).get("file", "")
t.ok(rc == 0 and rfile.endswith(".mkv") and "/Test Game/" in rfile, "recording started", out + err)
time.sleep(2)
rc, out, err = run("--record", "stop")
t.ok(rc == 0 and wait(lambda: os.path.isfile(rfile), 20), "recording saved under its start name", rfile)
evs = js(run("--events", "0")[1])
ev = [e["text"] for e in evs] if isinstance(evs, list) else []
t.ok(any(x.startswith("Recording stopped \u00b7 saving") for x in ev) and any(x.startswith("Recording stopped \u00b7 saved") for x in ev)
     and sum(1 for x in ev if x.startswith("Recording started")) == 1,
     "stop says stopped (then saved): never a second 'started'", ev[-4:])
t.eq(len(probe(rfile)), 2, "recording has picture + the mixed track")
t.ok(status().get("capturing") and status().get("backend") == "gsr", "the replay keeps running")
t.eq(os.listdir(os.path.join(CLIPS, ".nfua-overlay-incoming", "recording")), [], "incoming recording folder empty")

# ---------------------------------------------------------------- gsr not taking a toggle: nothing is counted
run("--quit")
wait(lambda: not status().get("running"), 30)
rc, out, err = run("--record", "start", env={"FAKE_GSR_IGNORE_RECORD": "1", "NFUA_OVERLAY_GSR_CONFIRM": "1.5"})
t.ok(rc == 1 and "did not start the recording" in out, "a recording gsr did not start is refused, not shown as running", out)
t.ok(status().get("recording") is False, "state: not recording")
run("--quit")
wait(lambda: not status().get("running"), 30)

# ---------------------------------------------------------------- quit during a recording
run("--record", "start")
rf2 = status().get("record", {}).get("file", "")
time.sleep(1.5)
run("--quit")
t.ok(wait(lambda: not status().get("running"), 30) and rf2 and os.path.isfile(rf2), "quit saves the running recording", rf2)
pid_alive = [x for x in subprocess.run(["pgrep", "-f", FAKE], capture_output=True, text=True).stdout.split()]
t.eq(pid_alive, [], "gpu-screen-recorder stopped with the daemon")

# ---------------------------------------------------------------- fallback and forcing ffmpeg
rc, out, err = run("--replay", "on", env={"FAKE_GSR_FAIL": "1"})
st = wait(lambda: status() if status().get("capturing") else None, 15) or {}
t.ok(rc == 0 and st.get("backend") == "ffmpeg", "gpu-screen-recorder fails: the screen grab takes over", (rc, out, err[-300:], status()))
ev = js(run("--events", "0")[1]) or []
t.ok(any(e["kind"] == "warning" and "gpu-screen-recorder did not start" in e["text"] and "NvFBC" in e["text"] for e in ev),
     "a warning says why", [e["text"] for e in ev][-3:])
run("--quit")
wait(lambda: not status().get("running"), 20)
run("--set", "backend=ffmpeg")
run("--replay", "on")
st = wait(lambda: status() if status().get("capturing") else None, 15) or {}
t.eq(st.get("backend"), "ffmpeg", "backend=ffmpeg is honoured")
run("--quit")
wait(lambda: not status().get("running"), 20)
run("--set", "backend=gsr")
rc, out, err = run("--replay", "on", env={"FAKE_GSR_FAIL": "1"})
t.ok(rc == 1 and "gpu-screen-recorder" in out, "backend=gsr does not fall back: it says why", out)
run("--quit")

game.kill()
game.wait()
sys.exit(t.finish())
