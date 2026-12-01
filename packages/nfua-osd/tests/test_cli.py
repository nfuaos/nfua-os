#!/usr/bin/env python3
"""Volume rules, the lock, and the command line, with no screen at all (nfua_noscreen).
The panel is switched off here (enabled=false), so nothing tries to show; the stand-in wpctl
holds the "sink"."""

import concurrent.futures
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import common as c  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

import audio  # noqa: E402
import wire  # noqa: E402

t = Checks("nfua-osd cli")

print("==", "classic steps")
nl = audio.next_level
t.eq([nl(37, 2, True), nl(38, 2, True), nl(99, 2, True), nl(100, 2, True), nl(120, 2, True)],
     [38, 40, 100, 100, 120], "up: to the next multiple of 2, never past 100, never lowers 120")
t.eq([nl(37, 2, False), nl(38, 2, False), nl(1, 2, False), nl(0, 2, False), nl(120, 2, False)],
     [36, 36, 0, 0, 118], "down: to the multiple below, stops at 0")
t.eq([nl(33, 5, True), nl(33, 5, False)], [35, 30], "other step sizes")
t.eq(audio.parse("Volume: 0.40 [MUTED]"), (40, True), "wpctl text with mute")
t.eq(audio.parse("Volume: 1.25"), (125, False), "wpctl text over 100 %")
t.eq(audio.parse("garbage"), None, "no number: None")

print("==", "keys on the stand-in sink")
c.sink(37)
t.eq(audio.key("up", 2), (38, False), "up from 37")
t.eq(c.sink(), (38, False), "the sink has 38")
c.sink(50, True)
t.eq(audio.key("up", 2), (52, False), "up unmutes (classic)")
t.eq(c.sink(), (52, False), "sink unmuted")
c.sink(50, True)
t.eq(audio.key("down", 2), (48, True), "down keeps the mute")
t.eq(audio.key("mute"), (48, False), "mute toggles off")
t.eq(audio.key("mute"), (48, True), "mute toggles on")
c.sink(100)
before = len(c.calls())
t.eq(audio.key("up", 2), (100, False), "up at 100 stays")
t.ok(not any("set-volume" in l for l in c.calls()[before:]), "no write when nothing changes")
t.eq(audio.set_level(64), (64, False), "the panel's bar sets 64")
c.sink(30, True)
t.eq(audio.set_level(20), (20, False), "dragging unmutes (classic)")

print("==", "command line")
rc, out, err = c.run("--set", "enabled=false")
t.eq(rc, 0, "--set enabled=false")
c.sink(40)
rc, out, err = c.run("volume", "up")
t.eq((rc, c.sink()), (0, (42, False)), "nfua-osd volume up: 40 -> 42")
rc, out, err = c.run("volume", "down")
t.eq((rc, c.sink()), (0, (40, False)), "volume down: 42 -> 40")
rc, out, err = c.run("volume", "mute")
t.eq((rc, c.sink()), (0, (40, True)), "volume mute")
rc, out, err = c.run("--set", "step=5")
rc, out, err = c.run("volume", "up")
t.eq(c.sink(), (45, False), "step=5: 40 -> 45 and unmuted")
c.run("--set", "step=2")
t.eq(c.run("volume", "sideways")[0], 2, "unknown action: usage, exit 2")
t.eq(c.run("brightness", "101")[0], 2, "brightness 101: exit 2")
t.eq(c.run("brightness", "x")[0], 2, "brightness x: exit 2")
t.eq(c.run("brightness", "60")[0], 0, "brightness 60 with the panel off: exit 0, nothing shown")
t.eq(c.run("bogus")[0], 2, "unknown word: exit 2")
t.eq(c.run("text", "--help")[0], 0, "text --help: exit 0 (Game Mode probes it)")
t.eq(c.run("text")[0], 2, "text with no TEXT: exit 2")
t.eq(c.run("text", "  ")[0], 2, "blank TEXT: exit 2")
t.eq(c.run("text", "Hi", "--ms", "x")[0], 2, "--ms x: exit 2")
t.eq(c.run("text", "Hi", "--ms", "50")[0], 2, "--ms 50 (under 200): exit 2")
t.eq(c.run("text", "Hi", "--sub")[0], 2, "--sub with no value: exit 2")
t.eq(c.run("text", "Hi", "--colour", "red")[0], 2, "unknown option: exit 2")
t.eq(c.run("text", "A", "B")[0], 2, "two titles: exit 2")
t.eq(c.run("text", "Game Mode on", "--sub", "x", "--icon", "nfua-gamemode", "--ms", "1500")[0], 1,
     "text with the panel off: exit 1 (not shown)")
rc, out, err = c.run("--keys")
t.ok(rc == 0 and all("`%s`" % k in out for k in wire.KEYS), "--keys lists every key")
st = c.status()
t.eq((st["running"], st["visible"], st["theme_which"]), (False, False, "shell"),
     "--status without a panel: not running, follows the dark / light mode")
t.eq(sorted(st["settings"]), sorted(wire.KEYS), "--status carries every setting")
t.eq(c.run("--set", "position=middle")[0], 1, "bad value: refused, exit 1")
t.eq(c.run("--set", "nothing=1")[0], 1, "unknown key: refused, exit 1")
t.eq(c.run("--get", "timeout")[1].strip(), "3000", "--get timeout")
t.eq(c.run("--quit")[1].strip(), "nfua-osd: not running", "--quit with nothing running")
with open(wire.config_file()) as f:
    t.eq(json.load(f).get("enabled"), False, "settings file in the throwaway folder")

print("==", "a panel of the old build (old socket name) is asked to quit")
import socket as _socket
import threading as _threading
t.ok(wire.OLD_SOCK and os.path.dirname(wire.OLD_SOCK) == os.environ["XDG_RUNTIME_DIR"]
     and os.path.basename(wire.OLD_SOCK).startswith(wire.OLD_APP + "-"), "old socket in the private runtime folder")
got = []
srv = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
srv.bind(wire.OLD_SOCK)
srv.listen(4)


def _old_panel():
    while True:
        conn, _ = srv.accept()
        line = conn.makefile().readline().strip()
        got.append(line)
        conn.sendall(b"OK\n" if line in ("QUIT", "PING") else b"ERR\n")
        conn.close()
        if line == "QUIT":
            return


th = _threading.Thread(target=_old_panel, daemon=True)
th.start()
t.eq(c.run("--quit")[1].strip(), "nfua-osd: stopped", "--quit ends an old-build panel too")
th.join(3)
srv.close()
os.unlink(wire.OLD_SOCK)
t.eq(got, ["QUIT"], "the old panel got QUIT")

print("==", "repeated keys under the lock")
c.sink(20)
with concurrent.futures.ThreadPoolExecutor(12) as ex:
    rcs = list(ex.map(lambda _: c.run("volume", "up")[0], range(24)))
t.eq((set(rcs), c.sink()), ({0}, (68, False)), "24 parallel presses from 20: exactly 68, none lost")

print("==", "PulseAudio (no wpctl) and no audio device")
t.eq(audio.parse_pactl("Volume: front-left: 26214 /  40% / -23 dB,   front-right: 32768 /  50% / -18 dB\n balance 0.10", "Mute: yes"),
     (45, True), "pactl text: channels averaged, mute")
t.eq(audio.parse_pactl("", "Mute: no"), None, "pactl with no volume: None")
stub = os.environ["NFUA_OSD_STUB"]
open(os.path.join(stub, "nosink"), "w").close()
rc, out, err = c.run("volume", "up")
t.eq(rc, 1, "no wpctl sink, no pactl sink: exit 1")
t.ok("no audio output device" in err and "Traceback" not in err, "said plainly, no traceback")
with open(os.path.join(stub, "psink"), "w") as f:
    f.write("30 1\n")
t.eq(c.run("volume", "up")[0], 0, "PulseAudio only: volume up works")
with open(os.path.join(stub, "psink")) as f:
    t.eq(f.read().split(), ["32", "0"], "pactl sink 30 muted -> 32 unmuted")
c.run("volume", "mute")
with open(os.path.join(stub, "psink")) as f:
    t.eq(f.read().split(), ["32", "1"], "pactl mute")
os.environ["NFUA_OSD_AUDIO"] = "pactl"
audio._chosen.clear()
t.eq(audio.read(), (32, True), "NFUA_OSD_AUDIO=pactl forces pactl")
del os.environ["NFUA_OSD_AUDIO"]
os.remove(os.path.join(stub, "nosink"))
os.remove(os.path.join(stub, "psink"))
audio._chosen.clear()

print("==", "screen-off")
xset = os.path.join(c.STUBS, "xset")
rc, out, err = c.run("screen-off", "--dry-run")
t.eq((rc, out.strip()), (0, "xset dpms force off"), "default: DPMS force off")
from nfua_common import automation  # noqa: E402
if automation.in_environ(os.environ):
    t.eq(c.run("screen-off")[0], 1, "refused from an automation session (no stand-in xset)")
os.environ.update(NFUA_OSD_XSET=xset, NFUA_OSD_SCREEN_OFF_DELAY="0")
t.eq(c.run("screen-off")[0], 0, "screen-off with the stand-in xset")
t.eq(c.calls()[-1], "xset dpms force off", "... ran xset dpms force off")
marker = os.path.join(stub, "own-ran")
t.eq(c.run("--set", "screen_off_command=touch %s" % marker)[0], 0, "per-user override set")
t.eq(c.run("screen-off", "--dry-run")[1].strip(), "touch %s" % marker, "--dry-run shows the override")
t.eq(c.run("screen-off")[0], 0, "screen-off runs the override")
t.ok(c.wait(lambda: os.path.exists(marker)), "... the override ran (detached)")
c.run("--set", "screen_off_command=/nonexistent/cmd")
t.eq(c.run("screen-off")[0], 1, "a missing override: exit 1, no traceback")
c.run("--set", "screen_off_command=")
t.eq(c.run("screen-off", "--now")[0], 2, "unknown option: exit 2")

print("==", "never the real tools")
t.ok(all(l.split()[0] in ("wpctl", "pactl", "xset") for l in c.calls()), "only the stand-ins were called")
t.ok(not any(l.startswith("ddcutil") for l in c.calls()), "ddcutil never called")
# ---------------------------------------------------------------------------- taskbar edges (pure)
import bar  # noqa: E402
S, M, P = (3840, 2160), (112, 120), (130, 280)
WA = {"bottom": (0, 0, 3840, 2068), "top": (0, 92, 3840, 2068),
      "left": (92, 0, 3748, 2160), "right": (0, 0, 3748, 2160)}
for edge, want in (("bottom", (112, 120)), ("top", (112, 212)), ("left", (204, 120)), ("right", (112, 120))):
    area = bar.workarea({"version": 1, "edge": edge, "workarea": list(WA[edge])}, (0, 0) + S)
    t.eq(bar.place("top-left", P, area, M), want, "top-left with a %s bar" % edge)
t.eq(bar.place("top-right", P, WA["right"], M), (3840 - 92 - 112 - 130, 120), "top-right left of a right bar")
t.eq(bar.place("bottom-left", P, WA["bottom"], M), (112, 2068 - 120 - 280), "bottom-left above a bottom bar")
t.eq(bar.place("top-center", P, WA["left"], M), (92 + (3748 - 130) // 2, 120), "top-center of the work area")
t.eq(bar.place("nonsense", P, WA["top"], M), (112, 212), "unknown position = top-left")
fb = (0, 0, 3840, 2068)
for bad in (None, {}, {"workarea": "x"}, {"workarea": [0, 0, 0, 10]}, {"workarea": [1, 2, 3]}):
    t.eq(bar.workarea(bad, fb), fb, "no usable work area -> the old one: %r" % (bad,))
os.makedirs(os.path.dirname(c.TASKBAR_FILE), exist_ok=True)
t.eq(bar.geometry(), None, "no file -> None")
for content, why in (('{"version": 2, "workarea": [0,92,3840,2068]}', "incompatible version"),
                     ("{not json", "unreadable"),
                     ('{"version": 1, "pid": 999999999, "workarea": [0,92,3840,2068]}', "writer gone"),
                     ('[1, 2]', "not a dict")):
    with open(c.TASKBAR_FILE, "w") as f:
        f.write(content)
    t.eq(bar.geometry(), None, "ignored: %s" % why)
with open(c.TASKBAR_FILE, "w") as f:
    json.dump({"version": 1, "pid": os.getpid(), "edge": "top", "workarea": [0, 92, 3840, 2068],
               "future_key": {"x": 1}}, f)
t.eq((bar.geometry() or {}).get("edge"), "top", "a live writer's file is read (unknown keys kept)")
os.remove(c.TASKBAR_FILE)
t.eq(bar.watch(lambda g: None), None, "test file set: no library watch")

print("==", "P1-3 key batching + C socket dispatcher")
c.sink(20)
before_calls = len(c.calls())
t.eq(audio.key_batch(["up"] * 10, 2), (40, False), "key_batch coalesces 10 steps (20 -> 40)")
batch_calls = c.calls()[before_calls:]
t.eq(sum(1 for l in batch_calls if "get-volume" in l), 1, "key_batch runs only 1 get-volume", batch_calls)
t.eq(sum(1 for l in batch_calls if "set-volume" in l), 1, "key_batch runs only 1 set-volume", batch_calls)

import subprocess  # noqa: E402
import install as _inst  # noqa: E402
cli_bytes = _inst._compile_cli_binary()
cli_bin = os.path.join(c.ROOT, "build", "nfua-osd")
t.ok(cli_bytes and cli_bytes.startswith(b"\x7fELF") and os.access(cli_bin, os.X_OK),
     "C CLI launcher builds cleanly to build/nfua-osd")
mock_sock = os.path.join(os.environ["XDG_RUNTIME_DIR"], "mock-osd.sock")
mock_srv = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
mock_srv.bind(mock_sock)
mock_srv.listen(4)
mock_got = []


def _mock_osd():
    for _ in range(3):
        conn, _ = mock_srv.accept()
        mock_got.append(conn.makefile().readline().strip())
        conn.sendall(b"OK\n")
        conn.close()


mth = _threading.Thread(target=_mock_osd, daemon=True)
mth.start()
menv = dict(os.environ, NFUA_OSD_SERVER=mock_sock)
rcs = [subprocess.run([cli_bin, "volume", act], env=menv, capture_output=True).returncode
       for act in ("up", "down", "mute")]
mth.join(3)
mock_srv.close()
os.unlink(mock_sock)
t.eq((rcs, mock_got), ([0, 0, 0], ["KEY up", "KEY down", "KEY mute"]),
     "C CLI launcher sends KEY lines directly over Unix socket without Python")

sys.exit(t.finish())
