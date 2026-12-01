"""Pure parts without a screen: hotkey text, the capture plan, the ring, clip names, the gate."""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
from nfua_overlay import wire  # noqa: E402,F401
from nfua_common import automation, testing  # noqa: E402

testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402
from nfua_overlay import games, gate, keys, plan, ring, settings  # noqa: E402

t = Checks("units")
W = os.environ["W"]

# ---------------------------------------------------------------- hotkeys
print("--", "hotkeys")
for given, want in (("alt+f10", "Alt+F10"), ("<Alt>F9", "Alt+F9"), ("Shift+Alt+z", "Shift+Alt+Z"),
                    ("ctrl + shift + r", "Ctrl+Shift+R"), ("Win+pgup", "Super+Prior"), ("", ""), ("F9", "F9"),
                    ("Primary+Alt+Home", "Ctrl+Alt+Home")):
    t.eq(keys.normal(given), want, "hotkey %r" % given)
for bad in ("z", "Alt+", "Alt+F10+F11", "Alt+%%"):
    t.raises(ValueError, lambda b=bad: keys.normal(b), "refused hotkey %r" % bad)
t.eq(keys.parts("Alt+Shift+Z"), (9, "z"), "parts of Alt+Shift+Z: Shift|Mod1, keysym z")
t.eq(keys.parts("Alt+Z"), (8, "z"), "parts of Alt+Z (the panel key)")
t.eq(settings.HOTKEY_DEFAULTS["panel"], "Alt+Z", "default panel hotkey: Alt+Z")
t.eq(settings.HOTKEY_DEFAULTS["fps"], "Alt+R", "Alt+R FPS / statistics")
t.eq(settings.HOTKEY_DEFAULTS["screenshot"], "Alt+F1", "Alt+F1 screenshot")
t.eq(settings.HOTKEY_DEFAULTS["bench"], "Alt+Shift+F2", "Alt+Shift+F2 benchmark (never collides with Shift+F2)")
t.eq(keys.parts("Alt+Shift+F2"), (9, "F2"), "parts of Alt+Shift+F2: Shift|Mod1, keysym F2")
t.eq(keys.parts("Alt+F10"), (8, "F10"), "parts of Alt+F10")
t.eq(keys.parts(""), None, "no key, no parts")
c = keys.conflicts({"a": "Alt+F10", "b": "Alt+F10", "c": "Alt+Q", "d": ""})
t.ok(("b", "a") in c and ("c", "brightness") in c and len(c) == 2, "conflicts: shared key and a taken key", c)
t.eq(len(keys.conflicts(settings.HOTKEY_DEFAULTS)), 0, "default hotkeys: no conflict, none taken")

# ---------------------------------------------------------------- settings
print("--", "settings")
s = settings.load()
t.eq(s["replay_seconds"], 120, "default replay length 2 min")
t.eq(s["fps"], "60", "default 60 fps")
t.eq(s["key_save_replay"], "Alt+F10", "default save key")
t.eq(s["key_bench"], "Alt+Shift+F2", "default benchmark key")
t.eq(s["hotkeys_enabled"], False, "global hotkeys are opt-in (False by default)")
t.eq(settings.defaults()["hotkeys_enabled"], False, "hotkeys_enabled default is False")
t.raises(Exception, lambda: settings.KEYS["key_record"].parse("q"), "a bare letter is refused as a hotkey")

# ---------------------------------------------------------------- plan
print("--", "plan")
t.eq(plan.out_size((3840, 2160), "native"), (3840, 2160), "native size")
t.eq(plan.out_size((3840, 2160), "1440"), (2560, 1440), "4K -> 1440p")
t.eq(plan.out_size((1920, 1080), "2160"), (1920, 1080), "never scaled up")
t.eq(plan.out_size((1366, 768), "720"), (1280, 720), "even sizes")
env0 = {}
t.eq(plan.choose_encoder("hevc", env0, have={"hevc_nvenc", "libx264"}, gpu=True)[0], "hevc_nvenc", "card encoder first")
t.eq(plan.choose_encoder("hevc", env0, have={"hevc_nvenc", "libx264"}, gpu=False)[:2], ("libx264", "h264"),
     "no card: H.264 on the processor")
t.eq(plan.choose_encoder("h264", env0, have=set(), gpu=False)[0], None, "no encoder at all: None")
t.eq(plan.choose_encoder("hevc", {"NFUA_OVERLAY_ENCODER": "libx264"})[:2], ("libx264", "h264"), "forced encoder")
s2 = dict(s, mic=True, desktop_audio=True)
tl = [{"name": "desktop", "title": "Desktop sound", "channels": 2}, {"name": "mic", "title": "Microphone", "channels": 1}]
argv = plan.build(s2, ":5", (3840, 2160), "/R", "hevc_nvenc", ["/R/desktop.pcm", "/R/mic.pcm"], tl, env={})
j = " ".join(argv)
t.ok("-f x11grab" in j and "-i :5+0,0" in j and "-video_size 3840x2160" in j, "x11grab of the whole screen", j)
t.ok("hwupload_cuda" in j and "-c:v hevc_nvenc" in j and "-init_hw_device cuda=cu" in j, "upload + card encoder", j)
t.ok("-filter_complex [2:a]aformat=channel_layouts=stereo,volume=0dB[mic];[1:a][mic]amix=inputs=2:duration=longest:normalize=0[mix]" in j,
     "desktop and microphone mixed (the microphone first through its boost)", j)
t.ok("-map 0:v -map [mix] -vf" in j and "-map 1:a" not in j, "one video and ONE sound track: the mix", j)
t.ok("title=Desktop sound + microphone" in j, "mixed track title")
sep = " ".join(plan.build(dict(s2, separate_tracks=True, mic_gain_db=12), ":5", (3840, 2160), "/R", "hevc_nvenc",
                          ["/R/desktop.pcm", "/R/mic.pcm"], tl, env={}))
t.ok("volume=12dB,asplit=2[mic][mic2]" in sep and "[1:a]asplit=2[desk][desk2]" in sep
     and "-map [mix] -map [desk2] -map [mic2]" in sep, "separate tracks: mix, desktop, microphone; boost 12 dB", sep)
t.ok("title=Desktop sound + microphone" in sep and "title=Desktop sound" in sep and "title=Microphone" in sep,
     "three titles")
t.eq(plan.output_titles(dict(s2, separate_tracks=False), ["desktop", "mic"]), ["Desktop sound + microphone"], "titles: mix")
t.eq(plan.output_titles(dict(s2, separate_tracks=True), ["desktop", "mic"]),
     ["Desktop sound + microphone", "Desktop sound", "Microphone"], "titles: separate")
t.eq(plan.output_titles(s2, ["desktop"]), ["Desktop sound"], "titles: desktop only")
t.eq(plan.output_titles(dict(s2, mic_gain_db=6), ["mic"]), ["Microphone"], "titles: microphone only")
t.ok("[1:a]volume=6dB[mic]" in " ".join(plan.build(dict(s2, mic_gain_db=6), ":5", (640, 360), "/R", "libx264",
                                                     ["/R/mic.pcm"], [tl[1]], env={})), "microphone alone: boosted")
t.ok("-segment_time 2" in j and "/R/seg%08d.ts" in j and "-segment_list /R/list.csv" in j, "2 s segments in the ring")
t.ok("-b:v 35M" in j and "-g 120" in j, "bit rate (Balanced: 35 Mbit/s) and key frame every 2 s at 60 fps", j)
argv = plan.build(dict(s2, resolution="1080", fps="30"), ":5", (3840, 2160), "/R", "libx264", [], [], env={})
j = " ".join(argv)
t.ok("scale=1920:1080,format=yuv420p" in j and "-c:v libx264" in j and "1:a" not in j, "processor path, scaled, no sound", j)
t.ok("-g 60" in j and "-framerate 30" in j, "30 fps plan")
t.ok("seg%08d.mkv" in " ".join(plan.build(s2, ":5", (640, 360), "/R", "av1_nvenc", [], [], env={})),
     "AV1 segments in Matroska")
t.eq(plan.ring_bytes(dict(s2, bitrate_now=50, replay_seconds=120)), int((50e6 / 8 + 20000 + 12000) * 122),
     "ring size estimate")
rd = plan.reader("mic", "src", 1, {"NFUA_OVERLAY_AUDIO_MIC": "echo hi"})
t.eq(rd, ["sh", "-c", "echo hi"], "stand-in reader wins")
rd = plan.reader("mic", "alsa_input.x", 1, {})
t.ok(rd and ("--device=alsa_input.x" in rd or "alsa_input.x" in rd), "real reader names the device", rd)
t.eq(plan.reader("mic", None, 1, {}), None, "no device, no reader")

# ---------------------------------------------------------------- ring
print("--", "ring")
R = os.path.join(W, "ringtest")
rg = ring.Ring(R)
rg.prepare()
t.eq(oct(os.stat(R).st_mode & 0o777), "0o700", "ring folder is private")


def seg(i, size=188 * 100):
    with open(os.path.join(R, "seg%08d.ts" % i), "wb") as f:
        f.write(b"G" * size)


for i in range(5):
    seg(i)
with open(os.path.join(R, "list.csv"), "w") as f:
    f.write("seg00000000.ts,0.0,2.0\nseg00000001.ts,2.0,4.0\nseg00000002.ts,4.0,6.0\nseg000000")
t.eq(rg.refresh(), 3, "three finished segments read (half line left)")
with open(os.path.join(R, "list.csv"), "a") as f:
    f.write("03.ts,6.0,8.0\n")
t.eq(rg.refresh(), 1, "the rest of the line read next time")
t.eq(rg.current()[0], 4, "segment 4 is being written")
t.eq(rg.seconds(), 8.0, "8 s in the ring")
t.eq(rg.pick(3), [2, 3], "newest 3 s = segments 2, 3")
t.eq(rg.pick(100), [0, 1, 2, 3], "everything when asked for more")
t.eq(rg.next_number(), 5, "next number after the files")
t.eq(rg.prune(4, protect_from=0), 0, "protected segments stay")
t.eq(rg.prune(4, protect_from=1), 1, "only the unprotected old one goes")
t.eq(rg.prune(4), 1, "then the next old one beyond 4 s")
t.ok(not os.path.exists(os.path.join(R, "seg00000000.ts")) and os.path.exists(os.path.join(R, "seg00000004.ts")),
     "files removed, the current one kept")
seg(9, 188 * 10 + 50)
part = os.path.join(R, "p.ts")
t.ok(not ring.copy_partial(os.path.join(R, "seg00000009.ts"), part), "too short a partial segment is skipped")
seg(9, 188 * 100 + 50)
t.ok(ring.copy_partial(os.path.join(R, "seg00000009.ts"), part) and os.path.getsize(part) == 188 * 100,
     "partial copy cut at whole packets")
os.unlink(part)
stray = os.path.join(R, "keep-me.dat")
open(stray, "w").close()
rg.remove_all()
t.ok(os.path.exists(stray) and not os.path.exists(os.path.join(R, "list.csv")), "only our own files removed")
os.unlink(stray)
rg.remove_all()
t.ok(not os.path.exists(R), "empty ring folder removed")
t.eq(ring.ram_dir({"NFUA_OVERLAY_RING": "/x"}), "/x", "ring place from the environment")
t.ok(ring.ram_dir({}).startswith("/dev/shm/nfua-overlay-"), "ring in /dev/shm by default")

# real join of generated segments (stand-in pictures and tones)
JR = os.path.join(W, "jointest")
os.makedirs(JR)
r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30",
                    "-f", "lavfi", "-i", "sine=f=440:sample_rate=48000", "-f", "lavfi", "-i", "sine=f=880:sample_rate=48000",
                    "-t", "6", "-map", "0:v", "-map", "1:a", "-map", "2:a", "-c:v", "libx264", "-preset", "ultrafast",
                    "-g", "60", "-force_key_frames", "expr:gte(t,n_forced*2)", "-c:a", "aac",
                    "-f", "segment", "-segment_time", "2", "-segment_format", "mpegts", os.path.join(JR, "seg%08d.ts")],
                   capture_output=True, text=True)
parts = sorted(os.path.join(JR, n) for n in os.listdir(JR))
t.ok(r.returncode == 0 and len(parts) >= 3, "stand-in segments made", r.stderr[-300:])
for cont in ("mkv", "mp4"):
    out = os.path.join(JR, "clip." + cont)
    ok, res = ring.join(parts, out, cont, workdir=JR)
    pr = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type:format=duration", "-of", "json", out],
                        capture_output=True, text=True)
    info = json.loads(pr.stdout or "{}")
    kinds = [x["codec_type"] for x in info.get("streams", [])]
    t.ok(ok and kinds == ["video", "audio", "audio"], "joined %s has video + 2 sound tracks" % cont, (res, kinds))
    t.ok(abs(float(info.get("format", {}).get("duration", 0)) - 6) < 0.6, "joined %s is 6 s long" % cont, info.get("format"))
ok, res = ring.join([], os.path.join(JR, "none.mkv"), "mkv", workdir=JR)
t.ok(not ok, "nothing to join: refused")
ok, res = ring.join([os.path.join(JR, "missing.ts")], os.path.join(JR, "bad.mkv"), "mkv", workdir=JR)
t.ok(not ok and not os.path.exists(os.path.join(JR, "bad.mkv")) and not os.path.exists(os.path.join(JR, "bad.mkv.part")),
     "a failed join leaves no clip and no part file")

# ---------------------------------------------------------------- games
print("--", "games")
t.eq(games.safe('A/B: "C"?'), "A B C", "folder-safe name")
t.eq(games.safe(""), "Desktop", "empty -> Desktop")
t.eq(games.safe("Example Game\u00ae 2\u2122"), "Example Game 2", "no \u00ae / \u2122 in folder names")
ST = os.path.join(W, "steam")
os.makedirs(os.path.join(ST, "steamapps"))
LIB2 = os.path.join(W, "lib2")
os.makedirs(os.path.join(LIB2, "steamapps"))
with open(os.path.join(ST, "steamapps", "libraryfolders.vdf"), "w") as f:
    f.write('"libraryfolders"\n{\n "0"\n {\n  "path"  "%s"\n }\n "1"\n {\n  "path"  "%s"\n }\n}\n' % (ST, LIB2))
with open(os.path.join(LIB2, "steamapps", "appmanifest_4242.acf"), "w") as f:
    f.write('"AppState"\n{\n "appid" "4242"\n "name" "Test Game: Deluxe"\n}\n')
senv = {"NFUA_OVERLAY_STEAM": ST}
t.eq(len(games.steam_dirs(senv)), 2, "two Steam libraries")
t.eq(games.steam_name("4242", senv), "Test Game: Deluxe", "name from the second library")
t.eq(games.steam_name("1", senv), None, "unknown app id")
SLEEPER = [sys.executable, "-c", "import time; time.sleep(30)"]
p = subprocess.Popen(SLEEPER, env=dict(os.environ, SteamAppId="4242"))
time.sleep(0.3)
t.eq(games.steam_id(p.pid), "4242", "app id from the process environment")
c = subprocess.Popen(SLEEPER, env={k: v for k, v in os.environ.items() if not k.startswith("Steam")})
time.sleep(0.3)
t.eq(games.steam_id(c.pid), None, "no app id")
for x in (p, c):
    x.kill()
    x.wait()

# ---------------------------------------------------------------- gate
print("--", "gate")
t.ok(gate.gate({"CLAUDECODE": "1"}), "a Claude session is refused")
t.ok(gate.gate({}) is None, "the user is not refused")
t.ok(gate.gate({"NFUA_OVERLAY_READONLY": "1"}), "read-only mode")
q = subprocess.Popen(SLEEPER, env=dict(os.environ, CLAUDE_X="1"))
time.sleep(0.3)
t.ok(gate.peer_gate(q.pid), "a client with CLAUDE* variables is refused")
q.kill()
q.wait()
q = subprocess.Popen(SLEEPER, env={k: v for k, v in os.environ.items() if not automation.is_marker(k)})
time.sleep(0.3)
t.ok(gate.peer_gate(q.pid) is None, "a client without them is not")
q.kill()
q.wait()
henv = dict(os.environ, NFUA_HIDDEN_DISPLAY=":123")
t.ok(gate.harness_problem(":0", {}, henv), "harness: the real screen is refused")
t.ok(gate.harness_problem(":123.0", {}, henv) is None, "harness: the hidden screen is fine")
t.ok(gate.harness_problem(":123", {"mic": ["parec"]}, henv), "harness: a real microphone reader is refused")
t.ok(gate.harness_problem(":123", {"mic": ["sh"]}, dict(henv, NFUA_OVERLAY_AUDIO_MIC="x")) is None,
     "harness: a stand-in reader is fine")
t.ok(gate.harness_problem(":0", {"mic": ["parec"]}, {"HOME": "/home/jdoe"}) is None, "outside a harness: no check")

# ---------------------------------------------------------------- lock-screen guards (Python)
print("--", "lock-screen guards")
from nfua_overlay import hotkeys, panel_entry  # noqa: E402
RUN = os.path.join(HERE, "run.py")
sent = []
old_lock = os.environ.get("NFUA_LOCK_STATE")
os.environ["NFUA_LOCK_STATE"] = "1"
try:
    t.eq(hotkeys.dispatch("replay", lambda line, start=True: (sent.append(line), (0, {}))[1]), 1,
         "hotkeys.dispatch refused when locked")
    t.eq(sent, [], "hotkeys.dispatch did not invoke send when locked")
    t.eq(hotkeys.dispatch("panel", lambda line, start=True: (0, {})), 1,
         "hotkeys.dispatch('panel') refused when locked")
    t.eq(panel_entry.toggle(), 1, "panel_entry.toggle() refused when locked")
    t.eq(panel_entry.main([]), 1, "panel_entry.main() refused when locked")
finally:
    if old_lock is None:
        os.environ.pop("NFUA_LOCK_STATE", None)
    else:
        os.environ["NFUA_LOCK_STATE"] = old_lock

clean_env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
r_hk = subprocess.run([sys.executable, RUN, "--hotkey", "replay"], capture_output=True, text=True,
                      env=dict(clean_env, NFUA_LOCK_STATE="1"), timeout=20)
t.ok(r_hk.returncode == 1 and "locked" in r_hk.stderr.lower(),
     "run.py --hotkey refused when NFUA_LOCK_STATE=1", (r_hk.returncode, r_hk.stderr))

fake_bus = os.path.join(W, "fake-bus-unit")
os.makedirs(fake_bus, exist_ok=True)
for cmd in ("busctl", "gdbus"):
    p_cmd = os.path.join(fake_bus, cmd)
    with open(p_cmd, "w") as f:
        f.write("#!/bin/sh\nexit 1\n")
    os.chmod(p_cmd, 0o755)
fail_env = dict(clean_env, PATH=fake_bus + ":" + clean_env["PATH"], NFUA_LOCKWATCH_FORCE_REAL="1")
fail_env.pop("NFUA_LOCK_STATE", None)
r_fc = subprocess.run([sys.executable, RUN, "--hotkey", "replay"], capture_output=True, text=True,
                      env=fail_env, timeout=20)
t.ok(r_fc.returncode == 1 and "locked" in r_fc.stderr.lower(),
     "run.py --hotkey fails closed when logind is unreachable", (r_fc.returncode, r_fc.stderr))

# ---------------------------------------------------------------- Perf P1-9: 5% RAM cap & <=8 GB default OFF
print("--", "ram cap & state write-on-change")
GB = 1024 * 1024 * 1024
t.eq(plan.replay_ram_cap_bytes(ram_bytes=8 * GB), int(8 * GB * 0.05), "5% cap on 8 GB RAM")
t.eq(settings.is_low_ram(ram_bytes=8 * GB), True, "8 GB counts as low RAM")
t.eq(settings.is_low_ram(ram_bytes=4 * GB), True, "4 GB counts as low RAM")
t.eq(settings.is_low_ram(ram_bytes=16 * GB), False, "16 GB is not low RAM")
t.eq(settings.default_replay_at_signin(ram_bytes=8 * GB), False, "replay_at_signin defaults OFF on <= 8 GB RAM")
t.eq(settings.defaults(ram_bytes=8 * GB)["replay_at_signin"], False, "defaults() keeps replay_at_signin OFF on 8 GB")

s_bal = settings.complete({"quality": "balanced", "replay_seconds": 120})
eff64, cap64, _ = plan.capped_replay_seconds(s_bal, ram_bytes=64 * GB)
t.ok(not cap64 and eff64 == 120, "64 GB RAM keeps default 120 s @ 35 Mbit/s uncapped", (eff64, cap64))

eff8, cap8, lim8 = plan.capped_replay_seconds(s_bal, ram_bytes=8 * GB)
t.ok(cap8 and eff8 < 120 and int(plan.bytes_per_second(s_bal) * (eff8 + plan.SEGMENT_SECONDS)) <= lim8,
     "8 GB RAM caps 120 s @ 35 Mbit/s within 5% RAM", (eff8, cap8, lim8))

s_max = settings.complete({"quality": "custom", "bitrate": 200, "replay_seconds": 1200})
eff_max, cap_max, lim64 = plan.capped_replay_seconds(s_max, ram_bytes=64 * GB)
t.ok(cap_max and eff_max < 1200 and int(plan.bytes_per_second(s_max) * (eff_max + plan.SEGMENT_SECONDS)) <= lim64,
     "64 GB RAM caps 20 min @ 200 Mbit/s within 5% RAM", (eff_max, cap_max, lim64))

# ring.join single-file fast move without remux when no titles are needed
one_src = os.path.join(JR, "single_fast.mkv")
shutil_src = os.path.join(JR, "clip.mkv")
import shutil as _shutil  # noqa: E402
_shutil.copyfile(shutil_src, one_src)
one_dst = os.path.join(JR, "single_fast_out.mkv")
ok_fast, res_fast = ring.join([one_src], one_dst, "mkv", workdir=JR, titles=None)
t.ok(ok_fast and os.path.isfile(one_dst) and not os.path.exists(one_src),
     "single-file same-container join without titles moves in-place without remux", (ok_fast, res_fast))

# ---------------------------------------------------------------- Perf P1-10: state.json write on change only
from nfua_overlay import engine  # noqa: E402
eng = engine.Engine(display="")
eng._write_state()
st_file = os.path.join(hotkeys.rt("state.json"))
t.ok(os.path.isfile(st_file), "state.json created on first _write_state()")
stat1 = os.stat(st_file)
eng._write_state()
eng._write_state()
stat2 = os.stat(st_file)
t.eq((stat1.st_ino, stat1.st_mtime_ns), (stat2.st_ino, stat2.st_mtime_ns),
     "steady-state _write_state() does NOT rewrite state.json when unchanged", (stat1.st_ino, stat2.st_ino))
eng.seq += 1
eng._write_state()
stat3 = os.stat(st_file)
t.ok(stat3.st_ino != stat2.st_ino or stat3.st_mtime_ns != stat2.st_mtime_ns,
     "_write_state() updates state.json when serialized state changes")

# _stop_capture() resets effective_replay_seconds & replay_capped
eng.effective_replay_seconds = 60
eng.replay_capped = True
eng._stop_capture()
t.ok(eng.effective_replay_seconds is None and eng.replay_capped is False,
     "_stop_capture() resets effective_replay_seconds and replay_capped")

sys.exit(t.finish())
