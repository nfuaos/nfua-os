"""Graphics card numbers; the overlay's block in MangoHud's own MangoHud.conf (merged with the
user's lines: FPS key, frame cap, V-Sync), Game Mode's launch line through a stand-in
nfua-gamemode command (its log folder and log key are used); benchmark runs: stand-in frame logs
written the way MangoHud writes them, measured with Game Mode's engine and compared with the
built-in reader; a log MangoHud ended by itself; forgetting never deletes Game Mode's files."""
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

t = Checks("bench")
W = os.environ["W"]
RUN = os.path.join(HERE, "run.py")
for k in [k for k in os.environ if k.startswith("CLAUDE")]:
    del os.environ[k]
BR = os.path.join(W, "Benchmarks")
os.environ["NFUA_OVERLAY_BENCH"] = BR
GPU = os.path.join(W, "gpu.json")
with open(GPU, "w") as f:
    json.dump({"name": "GeForce Test 1000", "power_limit": 240, "temp": 50}, f)
os.environ["NFUA_OVERLAY_GPU_FAKE"] = GPU
GM_LOGS = os.path.join(W, "gamemode-logs")
GM_LINE = ("MANGOHUD=1 MANGOHUD_CONFIG=read_cfg,no_display,output_folder=%s,log_duration=60,toggle_logging=Shift_L+F2,"
           "log_interval=0 /opt/x/nfua-gamemode --run %%command%%" % GM_LOGS)
GMBIN = os.path.join(W, "gm-bin")
os.makedirs(GMBIN)
with open(os.path.join(GMBIN, "nfua-gamemode"), "w") as f:
    f.write("#!/bin/sh\n[ \"$1\" = --launch-option ] && echo '%s'\n" % GM_LINE)
os.chmod(os.path.join(GMBIN, "nfua-gamemode"), 0o755)
os.environ["PATH"] = GMBIN + ":" + os.environ["PATH"]
from nfua_overlay import bench, hotkeys, stats  # noqa: E402
REAL_CONF = os.path.join(os.environ.get("REAL_HOME", "/nonexistent"), ".config/MangoHud/MangoHud.conf")
real_before = os.path.exists(REAL_CONF)
CONF = stats.mango_conf()
t.ok(CONF.startswith(W + "/"), "MangoHud.conf of the test home", CONF)


def run(*args, env=None):
    r = subprocess.run([sys.executable, RUN] + list(args), capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, **(env or {})))
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def mango():
    with open(CONF) as f:
        return f.read().splitlines()


def block():
    m = mango()
    return m[m.index(stats.BEGIN) + 1:m.index(stats.END)] if stats.BEGIN in m else []


def outside():
    m = mango()
    if stats.BEGIN not in m:
        return m
    return m[:m.index(stats.BEGIN)] + m[m.index(stats.END) + 1:]


def write_log(name, frames):
    """A frame log as MangoHud writes it (two header blocks, then fps,frametime,...)."""
    os.makedirs(stats.bench_logs_dir(), exist_ok=True)
    p = os.path.join(stats.bench_logs_dir(), name)
    with open(p, "w") as f:
        f.write("os,cpu,gpu,ram,kernel,driver,cpuscheduler\nLinux,CPU,GPU,64,6,595,\n")
        f.write("fps,frametime,cpu_load,gpu_load,cpu_temp,gpu_temp,gpu_core_clock,gpu_mem_clock,elapsed\n")
        el = 0
        for v in frames:
            el += int(v * 1e6)
            f.write("%.1f,%.3f,10,90,50,60,2600,10000,%d\n" % (1000.0 / v, v, el))
    return p


# ---------------------------------------------------------------- graphics card
t.eq(stats.gpu()["power_limit"], 240, "stand-in card numbers")
BIN = os.path.join(W, "smi-bin")
os.makedirs(BIN)
with open(os.path.join(BIN, "nvidia-smi"), "w") as f:
    f.write("#!/bin/sh\necho 'NVIDIA GeForce Test 2000, 61, 45, 2048, 12282, 2700, 35, 150.5, 240.00'\n")
os.chmod(os.path.join(BIN, "nvidia-smi"), 0o755)
os.environ["PATH"] = BIN + ":" + os.environ["PATH"]
g = stats._smi()
t.ok(g and g["name"] == "GeForce Test 2000" and g["temp"] == 61 and g["vram_total"] == 12282 * 1024 * 1024
     and g["power"] == 150.5, "nvidia-smi fallback read", g)

# ---------------------------------------------------------------- Game Mode's line
t.eq(stats.mango_key("Alt+F11"), "Alt_L+F11", "MangoHud key form")
t.eq(stats.mango_key("Ctrl+Shift+B"), "Control_L+Shift_L+b", "MangoHud key with two modifiers (a letter as its keysym)")
t.eq(stats.launch_option(), GM_LINE, "the launch option IS Game Mode's line")
t.eq(stats.bench_logs_dir(), GM_LOGS, "frame logs go to Game Mode's folder (from its line)")
t.eq(stats.logging_key(), "Shift_L+F2", "MangoHud's log key from Game Mode's line")
t.eq(stats.launch_option(env={"PATH": "/nonexistent", "HOME": os.path.join(W, "nohome")}), stats.FALLBACK_LINE,
     "without Game Mode: a plain MangoHud line with read_cfg")
t.ok("read_cfg" in stats.FALLBACK_LINE and "no_display" in stats.FALLBACK_LINE, "fallback reads MangoHud.conf too")
rc, out, err = run("--launch-option", env={"CLAUDECODE": "1"})
t.ok(rc == 0 and out == GM_LINE, "--launch-option is read only (also from a Claude session)", out)
from nfua_overlay import settings as osettings  # noqa: E402
t.eq(osettings.HOTKEY_DEFAULTS["bench"], "Alt+Shift+F2", "the benchmark key is Alt+Shift+F2 (separate from MangoHud's Shift+F2)")

# ---------------------------------------------------------------- MangoHud.conf merge
os.makedirs(os.path.dirname(CONF), exist_ok=True)
USER = "# my settings\nposition=bottom-right\nfps_limit=60\nlegacy_layout=0\n"
with open(CONF, "w") as f:
    f.write(USER)
stats.write_mango()
t.ok(mango()[0] == stats.BEGIN and stats.END in mango(), "our block at the top (the user's lines after it win)")
t.eq(outside(), USER.splitlines(), "the user's lines are kept as they were")
blk = block()
t.ok("toggle_hud=Alt_L+r" in blk and "fps" in blk and "toggle_logging=Alt_L+Shift_L+F2" in blk, "FPS key and layout", blk)
t.ok(not any(ln.startswith("position=") for ln in blk), "a key the user set (position) is not in our block", blk)
with open(CONF + ".nfua-overlay-backup") as f:
    t.eq(f.read(), USER, "a copy of the user's file was kept")
st1 = os.stat(CONF).st_mtime_ns
time.sleep(0.05)
stats.write_mango()
t.eq(os.stat(CONF).st_mtime_ns, st1, "the same text is not written again (MangoHud would reload for nothing)")
rc, out, err = run("--set", "key_fps=Alt+F6")
rc, out, err = run("--hotkey", "fps")
t.ok(rc == 0 and "toggle_hud=Alt_L+F6" in block(), "the FPS key follows the setting", block())
t.ok(not os.path.exists(hotkeys.toast_path()), "no toast: MangoHud shows / hides the counter itself")
run("--set", "key_fps=Alt+R")

# ---------------------------------------------------------------- live changes
b = bench.set_live(fps_limit=141, vsync="off")
t.eq(b, {"fps_limit": 141, "vsync": "off"}, "frame cap 141, V-Sync off")
o = outside()
t.ok("fps_limit=141" in o and "fps_limit=60" not in o and sum(1 for ln in mango() if ln.startswith("fps_limit")) == 1,
     "fps_limit changed where the user had it", o)
t.ok("vsync=1" in o and "gl_vsync=0" in o, "V-Sync off for Vulkan and OpenGL", o)
rc, out, err = run("--bench-live", "0", "game")
t.ok(rc == 0 and not any(ln.startswith(("fps_limit", "vsync", "gl_vsync")) for ln in mango()), "no cap: the lines go", mango())
t.ok("position=bottom-right" in outside() and "legacy_layout=0" in outside(), "other user lines untouched")
bench.set_live(fps_limit=5000)
t.eq(stats.bench_settings()["fps_limit"], 1000, "cap clamped to 1000")
bench.set_live(fps_limit=141, vsync="on")

# ---------------------------------------------------------------- a run
toasts = []
t.ok(bench.running() is None, "no run yet")
bench.hotkey(toasts.append)
r0 = bench.running()
t.ok(r0 and r0["label"] == "cap 141 · V-Sync on · 240 W", "run started, labelled by the settings", r0)
t.ok(toasts and "Alt+Shift+F2 again" in toasts[-1], "toast tells how to end it", toasts)
frames_a = [6.9] * 990 + [20.0] * 10
write_log("TestGame_2026-11-19_12-00-00.csv", frames_a)
bench.hotkey(toasts.append)
t.ok(bench.running() is None, "run ended")
t.ok("Benchmark saved:" in toasts[-1], "toast with the result", toasts[-1])
runs = bench.runs()
t.eq(len(runs), 1, "one run saved")
r = runs[0]
t.eq(r["label"], "cap 141 · V-Sync on · 240 W", "label kept")
t.eq(r["settings"]["fps_limit"], 141, "settings snapshot kept")
ge = bench.engine()
t.ok(ge is not None and bench.engine_name().startswith("Game Mode"), "Game Mode's engine is used", bench.engine_name())
own = dict(bench._ENGINE)
bench._ENGINE["m"] = None
mine = bench.measures(bench.read_frames(r["path"]))
bench._ENGINE.clear()
bench._ENGINE.update(own)
theirs = bench.measures(bench.read_frames(r["path"]))
t.ok(mine and theirs and all(mine[k] == theirs[k] for k in ("avg_fps", "low1_fps", "low01_fps", "worst_ms", "frames")),
     "the built-in reader gives the same measures", (mine, theirs))
t.ok(abs(r["avg_fps"] - 1000 * 1000 / sum(frames_a)) < 0.2 and r["low1_fps"] == 50.0, "average and 1 % low", r)

# a second run without a frame log
bench.hotkey(toasts.append)
bench.stop(wait=0.5)
t.eq(len(bench.runs()), 1, "a run without a frame log saves nothing")
bench.hotkey(toasts.append)
t.ok(bench.running(), "started again")
rc, out, err = run("--bench", "stop")
t.ok(rc == 0 and json.loads(out)["running"] is False, "--bench stop ends it")
with open(hotkeys.toast_path()) as f:
    t.ok("No frame log came" in f.read(), "and says no frame log came")

# a log MangoHud ended by itself (Game Mode's line logs 60 s): the next press notes it and starts anew
bench.start()
with open(bench.state_path()) as f:
    stx = json.load(f)
stx["since"] -= 120
with open(bench.state_path(), "w") as f:
    json.dump(stx, f)
p_auto = write_log("TestGame_2026-11-19_12-03-00.csv", [8.0] * 500)
os.utime(p_auto, (time.time() - 60, time.time() - 60))
toasts.clear()
bench.hotkey(toasts.append)
t.ok(toasts and "a new run started" in toasts[-1] and bench.running(), "auto-ended log noted, new run marked", toasts)
t.ok(any(r["id"] == "TestGame_2026-11-19_12-03-00.csv" and r["label"].startswith("cap 141") for r in bench.runs()),
     "it got the label of its mark")
bench.stop(wait=0.3)

# second real run, other settings, labels and chart data
bench.set_live(fps_limit=0, vsync="game")
bench.start()
write_log("TestGame_2026-11-19_12-05-00.csv", [5.0] * 1000)
bench.stop()
runs = bench.runs()
t.eq(len(runs), 3, "three runs")
t.eq(runs[0]["label"], "no cap · 240 W", "newest first, its own label")
bench.set_label(runs[0]["id"], "uncapped test")
t.eq(bench.runs()[0]["label"], "uncapped test", "label changed")
s = bench.frame_series(runs[0], points=100)
t.ok(90 <= len(s) <= 110 and abs(s[-1][0] - 5.0) < 0.1, "chart series thinned, time axis in seconds", (len(s), s[-1]))
rc, out, err = run("--results")
res = json.loads(out)
t.ok(rc == 0 and len(res) == 3 and "path" not in res[0], "--results lists the runs", out[:200])
bench.remove(runs[1]["id"])
t.eq(len(bench.runs()), 2, "a run forgotten")
t.ok(os.path.exists(os.path.join(GM_LOGS, runs[1]["id"])), "Game Mode's frame log is NOT deleted")

# ---------------------------------------------------------------- undo of the block
t.ok(stats.remove_block(), "block removed")
t.ok(stats.BEGIN not in "\n".join(mango()) and "position=bottom-right" in mango(), "the user's lines stay", mango())
os.unlink(CONF)
stats.write_mango()
stats.remove_block()
t.ok(not os.path.exists(CONF), "a file that held only our block is removed")
t.eq(os.path.exists(REAL_CONF), real_before, "the real MangoHud.conf untouched")
sys.exit(t.finish())
