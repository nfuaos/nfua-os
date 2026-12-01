"""The capture daemon end to end on the harness's hidden screen: stand-in sound tracks (tone
generators, never a real device), the processor encoder (no graphics card needed), the ring and
the clips folder inside the test's own folder. Signals only to our own processes, by pid, after
checking that their DISPLAY is the hidden screen."""
import json
import os
import signal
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
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("daemon")
W = os.environ["W"]
RUN = os.path.join(HERE, "run.py")
HIDDEN = os.environ["NFUA_HIDDEN_DISPLAY"]
REAL_HOME = os.environ.get("REAL_HOME", "")
real_before = os.path.exists(os.path.join(REAL_HOME, ".config/nfua/overlay")) if REAL_HOME else None
SHM = "/dev/shm/nfua-overlay-%d" % os.getuid()
shm_before = os.path.exists(SHM)

for k in [k for k in os.environ if k.startswith("CLAUDE")]:
    del os.environ[k]
TONE = "exec ffmpeg -hide_banner -loglevel quiet -re -f lavfi -i sine=f=%d:sample_rate=48000 -ac %d -f s16le -"
STEAM = os.path.join(W, "steam")
os.makedirs(os.path.join(STEAM, "steamapps"), exist_ok=True)
with open(os.path.join(STEAM, "steamapps", "appmanifest_4242.acf"), "w") as f:
    f.write('"AppState"\n{\n "appid" "4242"\n "name" "Test Game"\n}\n')
CLIPS = os.path.join(W, "clips")
os.environ.update({
    "NFUA_OVERLAY_ENCODER": "libx264", "NFUA_OVERLAY_GSR": "/nonexistent/gpu-screen-recorder", "NFUA_OVERLAY_RING": os.path.join(W, "ring"),
    "NFUA_OVERLAY_AUDIO_DESKTOP": TONE % (440, 2), "NFUA_OVERLAY_AUDIO_MIC": TONE % (880, 1),
    "NFUA_OVERLAY_IDLE_EXIT": "3", "NFUA_OVERLAY_STEAM": STEAM,
})
SOCK = instance.socket_path("nfua-overlay")


def run(*args, env=None, timeout=60):
    e = dict(os.environ, **(env or {}))
    r = subprocess.run([sys.executable, RUN] + list(args), capture_output=True, text=True, env=e, timeout=timeout)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def js(text):
    try:
        return json.loads(text)
    except ValueError:
        return None


def status():
    return js(run("--status")[1]) or {}


def wait(cond, limit=20.0, step=0.2):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        v = cond()
        if v:
            return v
        time.sleep(step)
    return cond()


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type:stream_tags=title:format=duration",
                        "-of", "json", path], capture_output=True, text=True)
    return js(r.stdout) or {}


def volume(path, stream, band=None):
    """mean volume (dB) of one sound track (with `band`: only around that frequency in Hz; the
    stand-in desktop plays 440 Hz, the stand-in microphone 880 Hz)."""
    af = ("bandpass=f=%d:width_type=q:w=8," % band if band else "") + "volumedetect"
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", path, "-map", "0:a:%d" % stream,
                        "-af", af, "-f", "null", "-"], capture_output=True, text=True)
    for line in r.stderr.splitlines():
        if "mean_volume:" in line:
            return float(line.split("mean_volume:")[1].split()[0])
    return None


def on_hidden(pid):
    try:
        with open("/proc/%d/environ" % pid, "rb") as f:
            env = dict(e.split(b"=", 1) for e in f.read().split(b"\0") if b"=" in e)
        return env.get(b"DISPLAY", b"").decode().split(".")[0] == HIDDEN.split(".")[0]
    except OSError:
        return False


def daemon_pid():
    return status().get("pid") if status().get("running") else None


def alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().split(")")[1].split()[0] != "Z"
    except OSError:
        return False


# ---------------------------------------------------------------- read-only paths
rc, out, err = run("--status")
st = js(out) or {}
t.ok(rc == 0 and st.get("running") is False and st.get("replay") is False, "status while nothing runs", out + err)
rc, out, err = run("--set", "folder=" + CLIPS, "fps=30", "resolution=720", "bitrate=5")
t.eq(rc, 0, "settings written while the daemon is not running", err)
rc, out, err = run("--plan")
pl = js(out) or {}
t.ok(pl.get("encoder") == "libx264" and pl.get("fps") == 30 and pl.get("display") == HIDDEN,
     "plan: processor encoder, 30 fps, the hidden screen", out[:300])
t.ok([x["name"] for x in pl.get("tracks", [])] == ["desktop", "mic"], "plan: two sound tracks")
t.ok(pl.get("readers", {}).get("mic", [""])[0] == "sh", "plan: stand-in microphone reader")
rc, out, err = run("--replay", "on", env={"CLAUDECODE": "1"})
t.ok(rc == 1 and gate.GATE_TEXT in out and not os.path.exists(SOCK), "an agent session cannot start the replay", out)
rc, out, err = run("--save-replay")
t.ok(rc == 1 and "not running" in out, "saving with nothing running: refused", out)

rc, out, err = run("--hotkey", "save_replay")
from nfua_overlay import hotkeys  # noqa: E402
try:
    with open(hotkeys.toast_path()) as f:
        toast = f.read()
    os.unlink(hotkeys.toast_path())
except OSError:
    toast = ""
t.ok(rc == 1 and toast.startswith("Instant replay is off"), "save hotkey with the replay off: a toast says why", (rc, toast))
rc, out, err = run("--hotkey", "save_replay", env={"CLAUDECODE": "1"})
t.ok(rc == 1 and gate.GATE_TEXT in err, "hotkeys refused from an agent session", err)

# ---------------------------------------------------------------- the stand-in game window
game = subprocess.Popen([sys.executable, os.path.join(HERE, "tests", "xwin.py"), "testgame"],
                        env=dict(os.environ, SteamAppId="4242"), stdout=subprocess.PIPE, text=True)
game.stdout.readline()

# ---------------------------------------------------------------- screenshot through Snip (stand-ins)
from nfua_overlay import hotkeys as hk  # noqa: E402
SNIPLOG = os.path.join(W, "snip.log")
OLD_SNIP = os.path.join(W, "snip-old")
with open(OLD_SNIP, "w") as f:
    f.write('#!/bin/sh\necho "snip $*" >> "%s"\n[ "$1" = --help ] && echo "usage: snip [--daemon]"\nexit 0\n' % SNIPLOG)
os.chmod(OLD_SNIP, 0o755)
NEW_SNIP = os.path.join(W, "snip-new")
with open(NEW_SNIP, "w") as f:
    f.write('#!/usr/bin/env python3\nimport sys, os, zlib, struct\nopen(%r, "a").write("snip " + " ".join(sys.argv[1:]) + "\\n")\n'
            'a = sys.argv[1:]\nif a[:1] == ["--help"]:\n    print("usage: snip [--full [--at X,Y] --output FILE]"); sys.exit(0)\n'
            'out = a[a.index("--output") + 1]\n'
            'def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))\n'
            'png = b"\\x89PNG\\r\\n\\x1a\\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + '
            'chunk(b"IDAT", zlib.compress(b"\\x00\\x00\\x00\\x00")) + chunk(b"IEND", b"")\n'
            'os.makedirs(os.path.dirname(out), exist_ok=True)\nopen(out, "wb").write(png)\nprint(out)\n' % SNIPLOG)
os.chmod(NEW_SNIP, 0o755)
rc, out, err = run("--hotkey", "screenshot", env={"NFUA_OVERLAY_SNIP": OLD_SNIP})
with open(hk.toast_path()) as f:
    tt = f.read()
t.ok(rc == 1 and "needs snip --full" in tt, "a Snip without a full-screen command: the toast says what is missing", tt)
rc, out, err = run("--hotkey", "screenshot", env={"NFUA_OVERLAY_SNIP": NEW_SNIP})
shots = [os.path.join(dp, n) for dp, _d, ns in os.walk(CLIPS) for n in ns if n.endswith(".png")]
t.ok(rc == 0 and len(shots) == 1 and "/Test Game/Screenshots/Test Game " in shots[0], "Alt+F1: full screen saved under the game's Screenshots", (rc, err, shots))
with open(SNIPLOG) as f:
    sl = f.read()
t.ok("--full --at 160,100 --output " in sl, "Snip asked for the screen the game is on (its window's middle)", sl[-200:])
with open(hk.toast_path()) as f:
    tl = f.read().splitlines()
t.ok(tl[0].startswith("Screenshot saved \u00b7 Test Game ") and tl[1] == "open_last", "toast with the name; its click opens it", tl)
OPENER = os.path.join(W, "opener")
with open(OPENER, "w") as f:
    f.write('#!/bin/sh\necho "$*" >> "%s"\n' % os.path.join(W, "open.log"))
os.chmod(OPENER, 0o755)
run("--hotkey", "open_last", env={"NFUA_OVERLAY_OPEN": OPENER})
t.ok(wait(lambda: os.path.exists(os.path.join(W, "open.log")) and shots[0] in open(os.path.join(W, "open.log")).read(), 5),
     "open last clip opens the screenshot")
rc, out, err = run("--hotkey", "screenshot", env={"NFUA_OVERLAY_SNIP": NEW_SNIP, "CLAUDECODE": "1"})
t.ok(rc == 1 and gate.GATE_TEXT in err, "screenshots refused from an agent session", err)
for pth in shots:
    os.unlink(pth)

# ---------------------------------------------------------------- replay
rc, out, err = run("--replay", "on")
t.ok(rc == 0 and (js(out) or {}).get("replay") is True, "replay on (daemon started on demand)", out + err)
st = wait(lambda: status() if status().get("capturing") else None, 10) or {}
t.ok(st.get("capturing"), "the capture runs", st)
cap = st.get("capture", {})
t.ok(cap.get("encoder") == "libx264" and cap.get("tracks") == ["desktop", "mic"], "capture: encoder and tracks", cap)
fpid = cap.get("pid")
t.ok(fpid and on_hidden(fpid), "the capture process works on the hidden screen")
ok = wait(lambda: status().get("ring_seconds", 0) >= 6, 20)
t.ok(ok, "6 s in the ring", status().get("ring_seconds"))
rc, out, err = run("--replay", "on")
t.ok(rc == 0, "replay on twice: no change")
rc, out, err = run("--save-replay", "--wait")
res = js(out) or {}
path = res.get("saving", "")
t.ok(rc == 0 and path.startswith(os.path.join(CLIPS, "Test Game") + "/") and path.endswith(" replay.mkv"),
     "replay saved under the game's name", out + err)
t.ok(os.path.isfile(path), "the clip exists")
info = probe(path)
kinds = [s["codec_type"] for s in info.get("streams", [])]
titles = [s.get("tags", {}).get("title") for s in info.get("streams", [])][1:]
dur = float(info.get("format", {}).get("duration", 0))
t.eq(kinds, ["video", "audio"], "clip: picture + one sound track (desktop and microphone mixed)")
t.eq(titles, ["Desktop sound + microphone"], "clip: track title")
mix_desk, mix_mic = volume(path, 0, 440), volume(path, 0, 880)
t.ok(mix_desk is not None and mix_desk > -45 and mix_mic is not None and mix_mic > -45,
     "the mixed track has the desktop sound AND the voice", (mix_desk, mix_mic))
t.ok(dur >= 6, "clip: at least 6 s", dur)
t.ok(not [n for n in os.listdir(os.path.dirname(path)) if n.endswith(".part")], "no part file left")
ev = js(run("--events", "0")[1]) or []
t.ok(any(e["kind"] == "saved" and e.get("path") == path for e in ev), "event: replay saved", ev[-2:])
rc, out, err = run("--save-replay", "3", "--wait")
p3 = (js(out) or {}).get("saving", "")
d3 = float(probe(p3).get("format", {}).get("duration", 0)) if p3 else 0
t.ok(rc == 0 and 2.5 <= d3 <= 6.5 and p3 != path, "a 3 s replay is about 3 s (+ the segment being written)", d3)

# ---------------------------------------------------------------- microphone mute
rc, out, err = run("--mic", "mute")
t.ok(rc == 0 and (js(out) or {}).get("mic_muted") is True, "microphone muted", out)
ev = js(run("--events", "0")[1]) or []
t.eq(ev[-1]["text"] if ev else None, "Microphone OFF", "the toast says the new state")
from nfua_overlay import settings as osettings, hotkeys as ohk  # noqa: E402
t.ok("mic_muted" not in open(osettings.path()).read(), "the switch never writes settings.json (no helper reload)")
with open(ohk.rt("state.json")) as f:
    t.ok(json.load(f).get("mic_muted") is True, "the sign gets MIC OFF (state file)")
time.sleep(9)                           # the 3 s asked for + up to 2 s being written + the pipeline
rc, out, err = run("--save-replay", "3", "--wait")
pm = (js(out) or {}).get("saving", "")
v_desk, v_mic = volume(pm, 0, 440), volume(pm, 0, 880)
t.ok(v_desk is not None and v_desk > -45, "the desktop sound is still in the mix", v_desk)
t.ok(v_mic is not None and mix_mic is not None and v_mic < mix_mic - 15, "the voice is gone from the mix while muted "
     "(what is left at 880 Hz is the desktop tone leaking through the band filter)",
     (v_mic, mix_mic))
t.eq(status().get("mic_muted"), True, "status: the microphone is off")
rc, out, err = run("--mic", "toggle")
t.ok((js(out) or {}).get("mic_muted") is False, "microphone back on")
ev = js(run("--events", "0")[1]) or []
t.eq(ev[-1]["text"] if ev else None, "Microphone ON", "and the toast says so")

# ---------------------------------------------------------------- recording beside the replay
rc, out, err = run("--record", "start")
rec = js(out) or {}
rfile = rec.get("file", "")
t.ok(rc == 0 and rec.get("recording") and rfile.endswith(".mkv") and "/Test Game/" in rfile, "recording started", out + err)
parts = [n for n in os.listdir(os.path.dirname(rfile)) if n.startswith(".nfua-overlay-rec-")]
t.eq(len(parts), 1, "a hidden parts folder next to the recording")
time.sleep(6)
st = status()
t.ok(st.get("recording") and st.get("record", {}).get("bytes", 0) > 0, "recording copies segments as they finish", st.get("record"))
t.ok(st.get("replay"), "the replay keeps running during the recording")
rc, out, err = run("--record", "stop")
t.ok(rc == 0 and (js(out) or {}).get("recording") is False, "recording stopped", out)
ok = wait(lambda: os.path.exists(rfile) and rfile not in status().get("busy", {}), 30)
info = probe(rfile)
dur = float(info.get("format", {}).get("duration", 0))
t.ok(ok and 5 <= dur <= 10.5, "recording joined: about 6 s (+ up to 2 s pre-roll)", dur)
t.eq([s["codec_type"] for s in info.get("streams", [])], ["video", "audio"], "recording: the mixed sound track")
t.ok(not [n for n in os.listdir(os.path.dirname(rfile)) if n.startswith(".nfua-overlay-rec-")], "parts folder removed")
t.ok(status().get("capturing"), "capture still on for the replay")

# ---------------------------------------------------------------- crash of the capture
st = status()
fpid = st.get("capture", {}).get("pid")
if fpid and on_hidden(fpid):
    os.kill(fpid, signal.SIGKILL)
new = wait(lambda: (status().get("capture", {}).get("pid") not in (None, fpid)) and status().get("capturing"), 15)
t.ok(new, "a killed capture is started again")
ev = js(run("--events", "0")[1]) or []
t.ok(any(e["kind"] == "warning" for e in ev), "event: the capture stopped and was started again")
ok = wait(lambda: status().get("ring_seconds", 0) >= 4, 15)
rc, out, err = run("--save-replay", "--wait")
pc = (js(out) or {}).get("saving", "")
t.ok(rc == 0 and float(probe(pc).get("format", {}).get("duration", 0)) > 4, "replay across the restart saves", out)

# ---------------------------------------------------------------- gate on the socket
r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); from nfua_overlay import wire; "
                    "from nfua_common import instance; print(instance.ask(%r, 'REPLAY off')); "
                    "print(instance.ask(%r, 'SET bitrate 9')); print(instance.ask(%r, 'STATUS')[:20])"
                    % (HERE, SOCK, SOCK, SOCK)], capture_output=True, text=True, env=dict(os.environ, CLAUDECODE="1"))
lines = r.stdout.splitlines()
t.ok(len(lines) == 3 and lines[0].startswith("ERR") and lines[1].startswith("ERR") and lines[2].startswith("{"),
     "socket: a Claude client may only read", r.stdout + r.stderr)
t.ok(status().get("replay"), "replay still on after the refused client")

# ---------------------------------------------------------------- errors
os.makedirs(os.path.join(W, "ro", "Test Game"))
os.chmod(os.path.join(W, "ro", "Test Game"), 0o500)
run("--set", "folder=" + os.path.join(W, "ro"))
rc, out, err = run("--save-replay", "--wait")
ev = js(run("--events", "0")[1]) or []
t.ok(rc == 1 or any(e["kind"] == "error" and "failed" in e["text"] for e in ev), "saving into a read-only folder: an error event, no crash",
     (out, ev[-1:] if ev else None))
t.ok(status().get("running") and status().get("capturing"), "the daemon lives on after the failed save")
os.chmod(os.path.join(W, "ro", "Test Game"), 0o700)
run("--set", "folder=" + CLIPS, "min_free_gb=99999")
rc, out, err = run("--record", "start")
t.ok(rc == 1 and "free" in out, "recording refused when the disk is too full", out)
run("--set", "min_free_gb=2")

# ---------------------------------------------------------------- boost, separate tracks, muted start
run("--replay", "off")
run("--set", "mic_gain_db=12")
run("--replay", "on")
time.sleep(7)
rc, out, err = run("--save-replay", "3", "--wait")
pb = (js(out) or {}).get("saving", "")
v_boost = volume(pb, 0, 880)
t.ok(v_boost is not None and mix_mic is not None and 8 <= v_boost - mix_mic <= 16, "a 12 dB boost raises the voice by about 12 dB",
     (v_boost, mix_mic))
run("--replay", "off")
run("--set", "mic_gain_db=0", "separate_tracks=true")
run("--mic", "mute")
rc, out, err = run("--replay", "on")
ev = js(run("--events", "0")[1]) or []
t.ok(any(e["text"].startswith("Instant replay ON") and e["text"].endswith("\u00b7 mic off") for e in ev[-3:]),
     "a replay that starts muted says 'mic off'", [e["text"] for e in ev[-3:]])
run("--mic", "unmute")
time.sleep(7)
rc, out, err = run("--save-replay", "3", "--wait")
ps = (js(out) or {}).get("saving", "")
info = probe(ps)
t.eq([x.get("tags", {}).get("title") for x in info.get("streams", [])][1:],
     ["Desktop sound + microphone", "Desktop sound", "Microphone"], "separate tracks: mix + desktop + microphone")
d2, m2 = volume(ps, 1, 880), volume(ps, 2, 880)
t.ok(d2 is not None and m2 is not None and m2 > d2 + 15, "track 3 is the voice alone, track 2 has none of it", (d2, m2))
run("--set", "separate_tracks=false")
run("--mic", "mute")
rc, out, err = run("--record", "start")
ev = js(run("--events", "0")[1]) or []
t.ok(ev and ev[-1]["text"].startswith("Recording started") and ev[-1]["text"].endswith("\u00b7 mic off"),
     "a recording that starts muted says 'mic off'", ev[-1]["text"] if ev else None)
run("--record", "stop")
wait(lambda: not status().get("busy"), 20)
run("--mic", "unmute")

# ---------------------------------------------------------------- recording with the replay off
rc, out, err = run("--replay", "off")
t.ok(rc == 0 and wait(lambda: not status().get("capturing"), 10), "replay off stops the capture")
t.ok(not [n for n in os.listdir(os.environ["NFUA_OVERLAY_RING"]) if n.startswith("seg")], "ring emptied")
rc, out, err = run("--record", "start")
rf2 = (js(out) or {}).get("file", "")
t.ok(rc == 0 and status().get("capturing"), "recording alone starts the capture", out + err)
time.sleep(4)
run("--record", "stop")
ok = wait(lambda: os.path.exists(rf2) and not status().get("busy"), 30)
t.ok(ok and float(probe(rf2).get("format", {}).get("duration", 0)) >= 3, "recording alone saved",
     (probe(rf2).get("format"), [e["text"][:200] for e in (js(run("--events", "0")[1]) or [])[-3:]]))
t.ok(wait(lambda: not status().get("capturing"), 10), "capture off again after the recording")

# ---------------------------------------------------------------- the daemon dies: its children too
run("--replay", "on")
st = wait(lambda: status() if status().get("capturing") else None, 10) or {}
dpid, fpid = st.get("pid"), st.get("capture", {}).get("pid")
kids = []
if fpid:
    out = subprocess.run(["pgrep", "-P", str(dpid)], capture_output=True, text=True).stdout.split()
    kids = [int(x) for x in out]
if dpid and on_hidden(dpid):
    os.kill(dpid, signal.SIGKILL)
gone = wait(lambda: not any(alive(p) for p in [fpid] + kids), 10)
t.ok(gone, "kill -9 of the daemon ends the capture and the sound readers", [p for p in [fpid] + kids if alive(p)])

# ---------------------------------------------------------------- quiet exit when idle
run("--replay", "on")
wait(lambda: status().get("capturing"), 10)
run("--replay", "off")
t.ok(wait(lambda: not status().get("running"), 15), "the daemon exits by itself when idle")
t.ok(not os.path.exists(os.environ["NFUA_OVERLAY_RING"]), "ring folder removed at exit")

# ---------------------------------------------------------------- quit saves a running recording
run("--record", "start")
rf3 = (js(run("--status")[1]) or {}).get("record", {}).get("file", "")
time.sleep(3)
rc, out, err = run("--quit")
t.ok(wait(lambda: not status().get("running"), 30) and rf3 and os.path.exists(rf3), "quit finishes the recording first",
     (rf3, out, err, status().get("running"), sorted(os.listdir(os.path.dirname(rf3)))[-4:] if rf3 else None, [e["text"][:150] for e in (js(run("--events", "0")[1]) or [])[-3:]]))

game.kill()
game.wait()
if REAL_HOME:
    t.eq(os.path.exists(os.path.join(REAL_HOME, ".config/nfua/overlay")), real_before, "the real settings folder untouched")
t.eq(os.path.exists(SHM), shm_before, "nothing written to the real ring place")
sys.exit(t.finish())
