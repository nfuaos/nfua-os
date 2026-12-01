"""Instant replay only while a game runs (the default) and the microphone only when wanted, on
the hidden screen with stand-in game windows (a Steam app id in the process environment), the
stand-in gpu-screen-recorder and a stand-in microphone loopback (marked argv; only looked at with
pgrep): armed without a game = nothing runs; a game in front = capture + microphone; the game
quits = everything stops and the microphone is free; "always" on the desktop = no microphone; a
recording opens it; the reminder after a while with no game in front, and its turn-off action."""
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
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("game replay")
W = os.environ["W"]
RUN = os.path.join(HERE, "run.py")
for k in [k for k in os.environ if k.startswith("CLAUDE") or k.startswith("Steam")]:
    del os.environ[k]
FAKE = os.path.join(HERE, "tests", "fake_gsr.py")
GLOG = os.path.join(W, "gsr.log")
MARK = os.path.join(W, "nfua-test-loopback-marker")
LOOP = os.path.join(W, "standin-pw-loopback")
with open(LOOP, "w") as f:
    f.write("#!/bin/sh\nexec python3 -c 'import time; time.sleep(600)' %s\n" % MARK)
os.chmod(LOOP, 0o755)
PACTL = os.path.join(W, "standin-pactl")
with open(PACTL, "w") as f:
    f.write("#!/bin/sh\nexit 0\n")
os.chmod(PACTL, 0o755)
STEAM = os.path.join(W, "steam")
os.makedirs(os.path.join(STEAM, "steamapps"))
with open(os.path.join(STEAM, "steamapps", "appmanifest_4242.acf"), "w") as f:
    f.write('"AppState"\n{\n "appid" "4242"\n "name" "Test Game"\n}\n')
os.environ.update({"NFUA_OVERLAY_GSR": FAKE, "FAKE_GSR_LOG": GLOG, "NFUA_OVERLAY_IDLE_EXIT": "3",
                   "NFUA_OVERLAY_PW_LOOPBACK": LOOP, "NFUA_OVERLAY_PACTL": PACTL, "NFUA_OVERLAY_GSR_SETTLE": "0.6",
                   "NFUA_OVERLAY_RING": os.path.join(W, "ring"), "NFUA_OVERLAY_STEAM": STEAM,
                   "NFUA_OVERLAY_IDLE_WARN": "3"})


def run(*args, env=None):
    r = subprocess.run([sys.executable, RUN] + list(args), capture_output=True, text=True, timeout=90,
                       env=dict(os.environ, **(env or {})))
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def status():
    try:
        return json.loads(run("--status")[1])
    except ValueError:
        return {}


def wait(cond, limit=10.0):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        v = cond()
        if v:
            return v
        time.sleep(0.1)
    return cond()


def pids(pattern):
    r = subprocess.run(["pgrep", "-f", pattern], capture_output=True, text=True)
    return [int(x) for x in r.stdout.split()]


def events():
    try:
        return json.loads(run("--events", "0")[1])
    except ValueError:
        return []


def last_argv():
    try:
        with open(GLOG) as f:
            return [json.loads(ln)["argv"] for ln in f if '"argv"' in ln][-1]
    except (OSError, IndexError, ValueError):
        return []


def statefile():
    from nfua_overlay import hotkeys
    try:
        with open(hotkeys.rt("state.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def window(cls, game):
    env = dict(os.environ)
    if game:
        env["SteamAppId"] = "4242"
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "tests", "xwin.py"), cls], env=env,
                         stdout=subprocess.PIPE, text=True)
    p.stdout.readline()
    return p


run("--set", "folder=" + os.path.join(W, "clips"), "fps=30", "resolution=720")
st = status()
t.eq(st.get("settings", {}).get("replay_mode"), "game", "default: the replay runs only with a game")
t.eq(st.get("settings", {}).get("replay_mic"), "game", "default: the microphone only with a game")

# ---------------------------------------------------------------- armed, no game
rc, out, err = run("--replay", "on")
t.ok(rc == 0 and json.loads(out).get("waiting"), "replay on without a game: armed, waiting", out)
time.sleep(2)
st = status()
t.ok(st.get("replay") and st.get("waiting") and not st.get("capturing"), "nothing captures while waiting", st.get("capturing"))
t.ok(not pids(FAKE) and not pids(MARK), "no capture program, no microphone")
t.ok(statefile().get("capturing") is False, "the sign stays hidden (state: not capturing)")

# ---------------------------------------------------------------- a game comes to the front
game = window("testgame", True)
t.ok(wait(lambda: status().get("capturing") and pids(FAKE), 8), "a game in front starts the capture", status().get("last_error"))
st = status()
t.ok(st.get("game") == "Test Game" and st.get("mic_open"), "for that game, microphone open", (st.get("game"), st.get("mic_open")))
t.ok(pids(MARK) and "nfua-overlay-mic" in " ".join(last_argv()), "the microphone loopback runs", last_argv())
t.ok(statefile().get("mic_open") is True and statefile().get("capturing") is True, "the sign gets MIC (state file)")
t.ok(any("Test Game · instant replay running" in e["text"] for e in events()), "a message says it runs for the game")

# ---------------------------------------------------------------- the game goes to the back; the reminder
desk = window("someapp", False)
time.sleep(1.5)
t.ok(status().get("capturing"), "a game still running in the back keeps the replay")
t.ok(wait(lambda: any(e["kind"] == "reminder" for e in events()), 8), "reminder after a while with no game in front")
rem = next((e for e in events() if e["kind"] == "reminder"), {})
t.ok(rem.get("action") == "replay_off" and "microphone in use" in rem.get("text", ""), "it says the microphone is in use and offers to turn off", rem)

# ---------------------------------------------------------------- the game quits
game.kill()
game.wait()
t.ok(wait(lambda: not pids(FAKE) and not pids(MARK), 6), "the game quits: capture and microphone stop", (pids(FAKE), pids(MARK)))
st = status()
t.ok(st.get("replay") and st.get("waiting") and not st.get("mic_open"), "still armed, waiting for the next game", st.get("waiting"))
t.ok(any("closed · instant replay paused, microphone free" in e["text"] for e in events()), "a message says so")

# ---------------------------------------------------------------- always mode on the desktop: no microphone
run("--set", "replay_mode=always")
t.ok(wait(lambda: status().get("capturing") and pids(FAKE), 8), "always: the capture runs on the desktop too")
a = last_argv()
t.ok("nfua-overlay-mic" not in " ".join(a) and "default_input" not in " ".join(a) and not pids(MARK),
     "but without the microphone", a)
t.eq(status().get("mic_open"), False, "status: microphone not in use")

# ---------------------------------------------------------------- a recording opens the microphone, then closes it
rc, out, err = run("--record", "start")
t.ok(rc == 0 and wait(lambda: pids(MARK), 6), "a recording opens the microphone", out + err)
t.ok(status().get("recording") and status().get("mic_open"), "recording with the microphone")
time.sleep(1.5)
run("--record", "stop")
t.ok(wait(lambda: not pids(MARK) and status().get("capturing") and not status().get("mic_open"), 12),
     "after the recording: replay goes on without the microphone", (pids(MARK), status().get("mic_open")))

# ---------------------------------------------------------------- never
run("--set", "replay_mode=game", "replay_mic=never")
game = window("testgame", True)
t.ok(wait(lambda: status().get("capturing") and status().get("game"), 8), "game again: capture")
time.sleep(1)
t.ok(not pids(MARK) and not status().get("mic_open"), "replay_mic=never: no microphone")

# ---------------------------------------------------------------- the reminder's action turns it off
rc, out, err = run("--hotkey", "replay_off")
t.ok(rc == 0 and wait(lambda: not status().get("replay") and not pids(FAKE), 6), "the reminder's action turns the replay off")
game.kill()
game.wait()
desk.kill()
desk.wait()
run("--quit")
sys.exit(t.finish())
