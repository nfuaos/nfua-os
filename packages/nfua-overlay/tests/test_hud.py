"""The Performance overlay (argument: dark | light): presets, items and their rows, what a computer
cannot give (stand-in sysfs trees: NVIDIA with a counter built without its management library,
AMD, Intel, nouveau, no card), the MangoHud lines, the block merged into a stand-in MangoHud.conf
where Game Mode's / Presets' / the user's lines stay byte for byte, `--set` / `--hud`, the
settings page (presets, ticks, greyed items with reasons, Custom, Reset, pictures of every
preset), the panel's Performance row (real clicks), and the real in-game counter drawing the
block over a stand-in Vulkan program on the hidden screen (software driver; skipped without it)."""
import json
import os
import shutil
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
t = Checks("hud " + MODE)
W = os.environ["W"]
RUN = os.path.join(HERE, "run.py")
SHOTS = os.path.join(W, "shots")
os.makedirs(SHOTS, exist_ok=True)
for k in [k for k in os.environ if k.startswith("CLAUDE")]:
    del os.environ[k]
os.environ.update({"NFUA_OVERLAY_IDLE_EXIT": "3", "NFUA_OVERLAY_GSR": "/nonexistent/gpu-screen-recorder",
                   "NFUA_SHELL_THEME": MODE, "NFUA_OVERLAY_BENCH": os.path.join(W, "Benchmarks"),
                   "NFUA_OVERLAY_ENCODER": "libx264", "NFUA_OVERLAY_RING": os.path.join(W, "ring")})
from nfua_overlay import hotkeys, hud, settings, stats  # noqa: E402

PSOCK = hotkeys.panel_sock()
CONF = stats.mango_conf()
REAL_CONF = os.path.join(os.environ.get("REAL_HOME", "/nonexistent"), ".config/MangoHud/MangoHud.conf")
real_before = os.path.exists(REAL_CONF) and open(REAL_CONF, "rb").read()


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


# ---------------------------------------------------------------- stand-in computers
def tree(name, vendor=None, driver=None, hwmon=(), battery=False, swap=True, rapl=False):
    root = os.path.join(W, "sys-" + name)
    if vendor:
        dev = os.path.join(root, "sys/class/drm/card0/device")
        os.makedirs(os.path.join(dev, "drm", "renderD128"))
        with open(os.path.join(dev, "vendor"), "w") as f:
            f.write(vendor + "\n")
        with open(os.path.join(dev, "uevent"), "w") as f:
            f.write("DRIVER=%s\nPCI_SLOT_NAME=0000:01:00.0\n" % driver)
        with open(os.path.join(dev, "boot_vga"), "w") as f:
            f.write("1\n")
    for i, n in enumerate(hwmon):
        d = os.path.join(root, "sys/class/hwmon/hwmon%d" % i)
        os.makedirs(d)
        with open(os.path.join(d, "name"), "w") as f:
            f.write(n + "\n")
    if battery:
        os.makedirs(os.path.join(root, "sys/class/power_supply/BAT0"))
    if rapl:
        d = os.path.join(root, "sys/class/powercap/intel-rapl:0")
        os.makedirs(d)
        with open(os.path.join(d, "energy_uj"), "w") as f:
            f.write("1\n")
    os.makedirs(os.path.join(root, "proc"), exist_ok=True)
    with open(os.path.join(root, "proc/swaps"), "w") as f:
        f.write("Filename Type Size Used Priority\n" + ("/dev/zram0 partition 1 0 100\n" if swap else ""))
    return root


LIB_NO_NVML = os.path.join(W, "libMangoHud-dfsg.so")
LIB_NVML = os.path.join(W, "libMangoHud-full.so")
with open(LIB_NO_NVML, "wb") as f:
    f.write(b"\x7fELF ... libXNVCtrl.so.0 ...")
with open(LIB_NVML, "wb") as f:
    f.write(b"\x7fELF ... libXNVCtrl.so.0 ... libnvidia-ml.so.1 ...")
NV = tree("nvidia", "0x10de", "nvidia", hwmon=("k10temp", "nvme"))
AMD = tree("amd", "0x1002", "amdgpu", hwmon=("amdgpu", "zenpower"), battery=True, swap=False)
INTEL = tree("intel", "0x8086", "i915", hwmon=("coretemp",), rapl=True)
NOUV = tree("nouveau", "0x10de", "nouveau", hwmon=())
NONE = tree("none")


def caps(root, lib=LIB_NO_NVML):
    return hud.caps({"NFUA_GPU_ROOT": root, "NFUA_OVERLAY_MANGOHUD_LIB": lib})


c = caps(NV)
t.ok(set(c) >= {"gpu_hotspot", "gpu_mem_temp", "gpu_power", "throttling", "cpu_power"}, "NVIDIA, counter without the "
     "management library: hotspot, memory temperature, power, throttling, processor power greyed", sorted(c))
t.ok("built without" in c["gpu_power"] and "Not" not in c["gpu_power"], "with the reason", c["gpu_power"])
t.ok("gpu_temp" not in c and "gpu_load" not in c and "vram" not in c and "cpu_temp" not in c and "battery" in c,
     "load, temperature, memory, processor temperature stay; no battery on a desktop", sorted(c))
c = caps(NV, LIB_NVML)
t.ok("gpu_power" not in c and "throttling" not in c and "gpu_hotspot" in c, "a counter with the library: power and "
     "throttling given", sorted(c))
c = caps(AMD)
t.ok(not any(i.startswith("gpu") for i in c) and "cpu_power" not in c and "battery" not in c and "swap" in c,
     "AMD laptop: every card number, processor power (zenpower), battery; no swap set up", sorted(c))
c = caps(INTEL)
t.ok({"gpu_fan", "gpu_hotspot", "vram"} <= set(c) and "gpu_load" not in c and "cpu_power" not in c,
     "Intel: no fan / hotspot / own video memory; processor power readable here", sorted(c))
t.ok("system memory" in c["vram"], "video memory reason", c["vram"])
c = caps(NOUV)
t.ok(all(i in c for i in hud.GPU_ITEMS) and "cpu_temp" in c, "nouveau: no card numbers; no processor sensor", sorted(c))
c = caps(NONE)
t.ok(c.get("gpu_load") == "no graphics card with numbers found", "no card at all", c.get("gpu_load"))

# Intel iGPU-only 0.0 W / 0 C guard
INTEL_BARE = tree("intel-bare", "0x8086", "i915", hwmon=("coretemp",), rapl=False)
c_bare = caps(INTEL_BARE)
t.eq(c_bare.get("gpu_temp"), "this integrated graphics card does not report temperature",
     "Intel without DRM hwmon temp blocks gpu_temp")
t.eq(c_bare.get("g_gpu_temp"), "this integrated graphics card does not report temperature",
     "Intel without DRM hwmon temp blocks g_gpu_temp")
t.eq(c_bare.get("gpu_power"), "integrated graphics power counter can be read only as root",
     "Intel without readable RAPL or hwmon power blocks gpu_power")
t.eq(c_bare.get("gpu_power_limit"), "integrated graphics power counter can be read only as root",
     "Intel without readable RAPL or hwmon power blocks gpu_power_limit")

INTEL_UNREADABLE = tree("intel-unreadable", "0x8086", "i915", hwmon=("coretemp",), rapl=True)
_rapl_file = os.path.join(INTEL_UNREADABLE, "sys/class/powercap/intel-rapl:0/energy_uj")
os.chmod(_rapl_file, 0o000)
_hw_unr = os.path.join(INTEL_UNREADABLE, "sys/class/drm/card0/device/hwmon/hwmon2")
os.makedirs(_hw_unr)
with open(os.path.join(_hw_unr, "temp1_input"), "w") as f:
    f.write("42000\n")
os.chmod(os.path.join(_hw_unr, "temp1_input"), 0o000)
c_unr = caps(INTEL_UNREADABLE)
t.ok({"gpu_temp", "g_gpu_temp", "gpu_power", "gpu_power_limit"} <= set(c_unr),
     "Intel with unreadable hwmon temp and unreadable RAPL blocks gpu_temp/g_gpu_temp/gpu_power/gpu_power_limit",
     sorted(c_unr))
os.chmod(_rapl_file, 0o644)
os.chmod(os.path.join(_hw_unr, "temp1_input"), 0o644)

s_det = settings.complete({"hud_preset": "detailed"})
ln_bare = hud.lines(s_det, c_bare)
t.ok("gpu_temp=0" in ln_bare and "gpu_power=0" in ln_bare and "gpu_power_limit=0" in ln_bare,
     "hud.lines disables gpu_temp/gpu_power/gpu_power_limit on guarded Intel iGPU", ln_bare)
t.ok("gpu_temp" not in ln_bare and "gpu_power" not in ln_bare and "gpu_power_limit" not in ln_bare,
     "hud.lines does not enable gpu_temp/gpu_power/gpu_power_limit on guarded Intel iGPU")
t.ok("gpu_temp" not in next((x for x in ln_bare if x.startswith("graphs=")), ""),
     "hud.lines excludes gpu_temp from graphs= on guarded Intel iGPU")
blk_bare = stats.block_lines(s_det, env={"NFUA_GPU_ROOT": INTEL_BARE, "NFUA_OVERLAY_MANGOHUD_LIB": LIB_NO_NVML})
t.ok("gpu_temp=0" in blk_bare and "gpu_power=0" in blk_bare and "gpu_temp" not in blk_bare and "gpu_power" not in blk_bare,
     "stats.block_lines(env=...) respects Intel iGPU guard via hud.caps(env)", blk_bare)

INTEL_FULL = tree("intel-full", "0x8086", "xe", hwmon=("coretemp",), rapl=True)
_hw_full = os.path.join(INTEL_FULL, "sys/class/drm/card0/device/hwmon/hwmon3")
os.makedirs(_hw_full)
with open(os.path.join(_hw_full, "temp1_input"), "w") as f:
    f.write("45000\n")
c_full = caps(INTEL_FULL)
t.ok(not ({"gpu_temp", "g_gpu_temp", "gpu_power", "gpu_power_limit"} & set(c_full)),
     "Intel with readable hwmon temp1_input and RAPL keeps gpu_temp and gpu_power available", sorted(c_full))
ln_full = hud.lines(s_det, c_full)
t.ok("gpu_temp" in ln_full and "gpu_power" in ln_full,
     "hud.lines enables gpu_temp and gpu_power when Intel sensors are readable", ln_full)
blk_full = stats.block_lines(s_det, env={"NFUA_GPU_ROOT": INTEL_FULL, "NFUA_OVERLAY_MANGOHUD_LIB": LIB_NO_NVML})
t.ok("gpu_temp" in blk_full and "gpu_power" in blk_full,
     "stats.block_lines(env=...) enables gpu_temp and gpu_power when Intel sensors are readable", blk_full)

INTEL_HWMON_PWR = tree("intel-hwmon-pwr", "0x8086", "xe", hwmon=("coretemp",), rapl=False)
_hw_pwr = os.path.join(INTEL_HWMON_PWR, "sys/class/drm/card0/device/hwmon/hwmon4")
os.makedirs(_hw_pwr)
with open(os.path.join(_hw_pwr, "temp1_input"), "w") as f:
    f.write("48000\n")
with open(os.path.join(_hw_pwr, "energy1_input"), "w") as f:
    f.write("12345\n")
c_hpwr = caps(INTEL_HWMON_PWR)
t.ok(not ({"gpu_temp", "g_gpu_temp", "gpu_power", "gpu_power_limit"} & set(c_hpwr)),
     "Intel with readable DRM hwmon energy1_input keeps gpu_power available without RAPL", sorted(c_hpwr))

INTEL_SUBZONE = tree("intel-subzone", "0x8086", "i915", hwmon=("coretemp",), rapl=False)
_sub_rapl = os.path.join(INTEL_SUBZONE, "sys/class/powercap/intel-rapl:0:1")
os.makedirs(_sub_rapl)
with open(os.path.join(_sub_rapl, "energy_uj"), "w") as f:
    f.write("99\n")
t.ok("gpu_power" not in caps(INTEL_SUBZONE) and "gpu_power_limit" not in caps(INTEL_SUBZONE),
     "Intel with readable intel-rapl:0:1/energy_uj subzone keeps gpu_power available")

HYBRID_NV = tree("hybrid-intel-nv", "0x8086", "i915", hwmon=("coretemp",), rapl=False)
_nv_dev = os.path.join(HYBRID_NV, "sys/class/drm/card1/device")
os.makedirs(os.path.join(_nv_dev, "drm", "renderD129"))
with open(os.path.join(_nv_dev, "vendor"), "w") as f:
    f.write("0x10de\n")
with open(os.path.join(_nv_dev, "uevent"), "w") as f:
    f.write("DRIVER=nvidia\nPCI_SLOT_NAME=0000:02:00.0\n")
with open(os.path.join(_nv_dev, "boot_vga"), "w") as f:
    f.write("0\n")
_hyb_env = {"NFUA_GPU_ROOT": HYBRID_NV, "NFUA_OVERLAY_MANGOHUD_LIB": LIB_NVML}
t.eq(hud.game_card(_hyb_env)["vendor"], "nvidia", "hybrid Intel + NVIDIA: game_card picks NVIDIA")
c_hyb = hud.caps(_hyb_env)
t.ok(not ({"gpu_temp", "g_gpu_temp", "gpu_power", "gpu_power_limit"} & set(c_hyb)),
     "hybrid Intel + NVIDIA is unaffected by Intel iGPU guard", sorted(c_hyb))

# ---------------------------------------------------------------- presets, rows, lines
s0 = settings.complete({})
t.eq(s0["hud_preset"], "pro", "Pro is the default preset")
m = hud.model(s0)
t.ok({"fps", "low1", "low01", "frametime", "frame_graph", "gpu_load", "gpu_temp", "cpu_load", "cpu_temp", "vram",
      "ram"} <= m["items"], "Pro: FPS, 1 % / 0.1 % lows, frame time + graph, GPU / CPU load + temperature, memory",
     sorted(m["items"]))
t.eq(hud.model(settings.complete({"hud_preset": "minimal"}))["items"], {"fps"}, "Minimal: FPS only")
det = hud.model(settings.complete({"hud_preset": "detailed"}))
t.ok(m["items"] < det["items"] and any(i.startswith("g_") for i in det["items"]) and det["hud_opacity"] > 40,
     "Detailed: all of Pro plus history graphs, more see-through background", sorted(det["items"]))
cu = settings.complete({"hud_preset": "custom", "hud_items": "fps,gpu_temp,low01", "hud_scale": 150})
t.eq(hud.shown(hud.model(cu)), {"fps", "low01"}, "custom: the GPU temperature needs its row (load) on")
t.eq(hud.model(cu)["hud_scale"], 150, "custom takes the look keys")
t.eq(hud.model(settings.complete({"hud_preset": "pro", "hud_scale": 150}))["hud_scale"], 100,
     "a preset's own look wins over the stored custom look")
cf = hud.custom_from(settings.complete({"hud_preset": "minimal"}))
t.ok(cf["hud_preset"] == "custom" and cf["hud_items"] == "fps" and cf["hud_scale"] == 80,
     "turning a preset into Custom keeps its set and look", cf)
t.raises(ValueError, lambda: hud.parse_items("fps,ping"), "an unknown item is refused")
t.eq(hud.parse_items(" low1 ,fps"), "fps,low1", "items in canonical order")

ln = hud.lines(s0, caps(NV), accent="#0078d7", factor=2.0)
t.ok("fps_metrics=avg,0.01,0.001" in ln, "average, 1 % and 0.1 % lows", ln)
t.ok("frame_timing" in ln and "frametime" in ln and "gpu_stats" in ln and "cpu_temp" in ln, "rows on", ln)
t.ok("gpu_power=0" in ln and "throttling_status=0" in ln, "what the counter cannot read here is off (never a 0)", ln)
t.ok("gpu_core_clock=0" in ln and "core_load=0" in ln and "time=0" in ln, "every item that is off is written =0 "
     "(the counter's own defaults would show it)", ln)
t.ok(not any(x == "network" or x.startswith("network=") for x in ln), "network never written as =0 (it takes interface names)")
t.ok("font_size=48" in ln, "24 px text times the desktop scale (4K at 200 %)", [x for x in ln if "font" in x])
t.ok("text_outline" in ln and "background_alpha=0.40" in ln and "no_display" in ln,
     "outline, opacity, hidden at the start", ln)
t.ok({"gpu_color=2ECC71", "cpu_color=38BDF8", "vram_color=F59E0B", "ram_color=C084FC",
      "engine_color=FB7185", "frametime_color=22D3EE", "text_color=F8FAFC",
      "fps_color=E63946,F59E0B,2ECC71", "fps_value=30,60", "fps_color_change"} <= set(ln),
     "Pro defaults to M-203 color-coded palette, crisp white text, and FPS thresholds", ln)
t.ok(not any(x.startswith("graphs=") for x in ln) and "fps_only" not in ln, "no history graphs in Pro")
la = hud.lines(settings.complete(dict(hud.custom_from(s0), hud_labels="accent", hud_text_colour="#ffffff")),
               caps(NV), accent="#0078d7")
t.ok("gpu_color=0078D7" in la and "text_color=FFFFFF" in la and "fps_color_change" not in la,
     "accent labels + #ffffff text compatibility preserved", la)
lm = hud.lines(settings.complete({"hud_preset": "minimal"}), {})
t.ok("fps_only" in lm and "hud_compact" in lm and "fps_metrics" not in " ".join(lm) and "fps_color_change" not in lm,
     "Minimal: the number alone, plain labels", lm)
ld = hud.lines(settings.complete(dict(hud.custom_from(settings.complete({"hud_preset": "detailed"})), hud_start="shown",
                                      hud_position="top-center", hud_labels="classic")), caps(NV))
t.ok(any(x == "graphs=gpu_load,cpu_load,gpu_temp" for x in ld) and "position=top-center" in ld
     and "no_display" not in ld and "gpu_color=2ECC71" in ld and "frametime_color=22D3EE" in ld,
     "Detailed: graphs, top centre, shown, color-coded per row", ld)
t.ok("gpu_junction_temp=0" in ld, "Detailed asks for the hotspot, this card cannot give it: off", ld)
lh = hud.lines(settings.complete(dict(hud.custom_from(s0), hud_layout="horizontal", hud_labels="plain",
                                      hud_text_colour="#ffd75e")), {})
t.ok("horizontal" in lh and "text_color=FFD75E" in lh and "gpu_color=FFD75E" in lh and "fps_color_change" not in lh,
     "one line, yellow, plain labels", lh)
keys_ = [x.split("=")[0] for x in hud.lines(s0, {})]
t.eq(len(keys_), len(set(keys_)), "every key once")

# ---------------------------------------------------------------- one game's choice (--hud-env, Game Library)
el = hud.env_line(s0, "detailed", caps(NV), accent="#0078d7", factor=2.0)
parts = el.split(",")
keys_e = [x.split("=")[0] for x in parts]
t.ok("fps_metrics=avg+0.01+0.001" in parts and "graphs=gpu_load+cpu_load+gpu_temp" in parts,
     "list values joined with '+' (commas split MangoHud's environment options)", el[:300])
t.ok("fps_color=E63946+F59E0B+2ECC71" in parts and "fps_value=30+60" in parts and "fps_color_change" in parts
     and "text_color=F8FAFC" in parts and "gpu_color=2ECC71" in parts and "frametime_color=22D3EE" in parts,
     "env_line emits color-coded palette and FPS threshold options with '+' separators", parts)
t.ok(not any(k in keys_e for k in ("no_display", "toggle_hud", "reset_fps_metrics", "toggle_logging", "output_folder",
                                   "fps_limit", "vsync", "gl_vsync")),
     "never no_display, keys, the log folder or Presets' frame cap / V-Sync", keys_e)
t.ok({"fps_only=0", "hud_compact=0", "engine_short_names=0", "horizontal=0"} <= set(parts),
     "flags spelled out as =0 (the file's block would leak them in)", [x for x in parts if x.endswith("=0")][-6:])
t.ok("gpu_power=0" in parts and "gpu_junction_temp=0" in parts, "what the card cannot give stays off")
t.eq(len(keys_e), len(set(keys_e)), "every key once in the fragment")
min_env = hud.env_line(s0, "minimal", {}).split(",")
t.ok("fps_only" in min_env and "fps_color_change=0" in min_env, "minimal: fps_only and fps_color_change=0")
cus = settings.complete({"hud_preset": "pro", "hud_items": "fps,low01", "hud_position": "bottom-right"})
t.ok("fps_metrics=0.001" in hud.env_line(cus, "custom", {}).split(",") and
     "position=bottom-right" in hud.env_line(cus, "minimal", {}).split(","),
     "custom = the user's custom set; position stays the user's in every preset")
t.eq(hud.env_line(cus, "current", {}), hud.env_line(cus, "pro", {}), "current = the preset in force")
t.raises(ValueError, lambda: hud.env_line(s0, "rtss"), "an unknown preset is refused")
rc, out, err = run("--hud-env", "pro", env={"CLAUDECODE": "1"})
t.ok(rc == 0 and "\n" not in out and out.startswith("fps,") and "fps_metrics=avg+0.01+0.001" in out,
     "--hud-env pro: one line, read only (also from a Claude session)", out[:120])
rc, out, err = run("--hud-env", "bogus")
t.ok(rc == 2 and not out and "bogus" in err, "--hud-env with an unknown preset: exit 2, nothing on stdout", (rc, err))

# ---------------------------------------------------------------- MangoHud.conf: only our block changes
os.makedirs(os.path.dirname(CONF), exist_ok=True)
OTHERS = ("# Game Mode / Presets / the user\n"
          "fps_limit=157\nvsync=1\ngl_vsync=0\n"
          "# my own\nfont_file=/usr/share/fonts/x.ttf   \n\nposition=bottom-right\n")
with open(CONF, "w") as f:
    f.write(OTHERS)


def outside():
    with open(CONF) as f:
        text = f.read()
    a, b = text.index(stats.BEGIN), text.index(stats.END) + len(stats.END) + 1
    return text[:a] + text[b:]


def block():
    with open(CONF) as f:
        text = f.read()
    return text[text.index(stats.BEGIN):text.index(stats.END)].splitlines()[1:]


rc, out, err = run("--set", "hud_preset=detailed")
t.eq(rc, 0, "--set hud_preset=detailed", err)
t.eq(outside(), OTHERS, "every other line stays byte for byte (frame cap, V-Sync, the user's own lines)")
t.ok(any(x.startswith("graphs=") for x in block()), "--set rewrote the block at once (no daemon running)", block())
t.ok(not any(x.startswith("position=") for x in block()), "a key the user set outside (position) is left to them")
with open(CONF + ".nfua-overlay-backup") as f:
    t.eq(f.read(), OTHERS, "a backup of the file before the first write")
rc, out, err = run("--set", "hud_items=fps,bogus")
t.ok(rc != 0 and "bogus" in (out + err), "an unknown item is refused by --set", out + err)
run("--set", "hud_preset=custom", "hud_items=fps,frametime,frame_graph,low1", "key_hud_reset=Alt+Shift+T")
blk = block()
t.eq(settings.load()["key_hud_reset"], "Shift+Alt+T", "the reset key in its canonical form")
t.ok("fps_metrics=0.01" in blk and "reset_fps_metrics=Shift_L+Alt_L+t" in blk and "toggle_hud=Alt_L+r" in blk,
     "custom set, the reset key and the show / hide key in the block", blk)
t.eq(outside(), OTHERS, "still byte for byte after a second change")
rc, out, err = run("--hud")
d = json.loads(out)
t.ok(rc == 0 and d["preset"] == "custom" and d["items"][:2] == ["fps", "low1"] and d["file"] == CONF,
     "--hud says what is shown and where", out[:300])
rc, out, err = run("--hud-items")
items = json.loads(out)
t.ok(len(items) == len(hud.ITEMS) and all("group" in i and "label" in i for i in items), "--hud-items lists all")
rc, out, err = run("--set", "hud_preset=pro", env={"CLAUDECODE": "1"})
t.ok(rc != 0 and "custom" == run("--get", "hud_preset")[1].strip('"'), "a Claude session cannot change it",
     run("--get", "hud_preset")[1])
run("--set", "key_hud_reset=Alt+Shift+R")
t.eq(hotkeys.conflict("hud_reset", "Alt+R", settings.load(), taken={}), "already used here for: " +
     settings.HOTKEY_TEXTS["fps"], "the reset key cannot take the show / hide key")
row = [r for r in hotkeys.table() if r["action"] == "hud_reset"][0]
t.ok(row["where"].startswith("in the game"), "the reset key is read by the counter in the game", row)

# ---------------------------------------------------------------- the settings page
env_win = {"NFUA_GPU_ROOT": NV, "NFUA_OVERLAY_MANGOHUD_LIB": LIB_NO_NVML}
os.environ.update(env_win)
run("--set", "hud_preset=pro")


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


def shot(name):
    from nfua_common.testing import hidden
    p = os.path.join(SHOTS, "%s-%s.png" % (name, MODE))
    hidden.shot(p)
    return os.path.exists(p)


def stored():
    try:
        with open(settings.path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


p = subprocess.Popen([sys.executable, RUN, "--settings", "perf"], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
t.ok(wait(lambda: state().get("settings_open"), 20), "--settings perf opens the window")
d = wait(lambda: dbg(page="perf", hud_freeze=1).get("hud"), 10)
t.ok(d and d["preset"] == ["pro"], "Pro is marked", d and d["preset"])
t.ok(set(d["greyed"]) >= {"gpu_power", "gpu_hotspot", "cpu_power", "battery"}, "greyed: what this computer cannot "
     "give", d["greyed"])
t.ok(d["tips"]["gpu_power"].startswith("Not on this computer: "), "a greyed item says why", d["tips"]["gpu_power"])
full = dbg()
t.ok("Not here: Power (W), Power limit, Throttling marker" in full["labels"].get("hudwhy_gpu", ""),
     "the reasons are written under the group", full["labels"].get("hudwhy_gpu"))
t.ok("Alt+R" in full["labels"]["hudkeys"] and settings.load()["key_hud_reset"] in full["labels"]["hudkeys"],
     "the keys are named",
     full["labels"]["hudkeys"])
t.ok("gpu_temp" in d["checked"] and "gpu_power" not in d["checked"], "ticks follow the preset", d["checked"])
time.sleep(0.5)
t.ok(shot("perf-pro"), "picture: Pro")
for pre in ("minimal", "detailed"):
    d = dbg(hud_preset=pre)["hud"]
    t.ok(d["preset"] == [pre] and stored().get("hud_preset") == pre, "a click on %s applies it" % pre, d["preset"])
    time.sleep(0.4)
    t.ok(shot("perf-" + pre), "picture: " + pre)
d = dbg(hud_item=["gpu_clock", False])["hud"]
st = stored()
t.ok(d["preset"] == ["custom"] and st.get("hud_preset") == "custom" and "gpu_clock" not in st.get("hud_items", "").split(",")
     and "g_gpu_temp" in st.get("hud_items", "").split(","), "unticking an item makes Custom from Detailed's set",
     (d["preset"], st.get("hud_preset"), st.get("hud_items")))
d = dbg(hud_item=["gpu_load", False])["hud"]
t.ok("gpu_temp" in d["greyed"] and "Graphics card" not in d["tips"]["gpu_temp"] and "Load %" in d["tips"]["gpu_temp"],
     "with the GPU row off its temperature is greyed (tick the row first)", d["tips"]["gpu_temp"])
dbg(hud_item=["gpu_load", True])
dbg(set=["hud_layout", "horizontal"])
dbg(set=["hud_position", "top-center"])
t.ok(stored().get("hud_layout") == "horizontal" and stored().get("hud_position") == "top-center",
     "layout and position apply at once")
time.sleep(0.4)
t.ok(shot("perf-custom-line"), "picture: custom, one line, top centre")
dbg(hud_zoom=0)
time.sleep(0.3)
t.ok(shot("perf-custom-line-whole"), "picture: the same, the whole screen (close-up off)")
dbg(hud_zoom=1)
dbg(set=["hud_layout", "vertical"])
dbg(set=["hud_position", "bottom-right"])
dbg(set=["hud_labels", "classic"])
dbg(set=["hud_opacity", 75])
time.sleep(0.4)
t.ok(shot("perf-custom-corner"), "picture: custom, bottom right, a colour per row, 75 % background")
t.ok("Saved." in dbg()["labels"]["saved_perf"], "it says saved (and how a running game picks it up)",
     dbg()["labels"]["saved_perf"])
t.ok("gpu_color=" in " ".join(block()) and "position=bottom-right" not in block(),
     "the block followed; the user's own position line still wins", [x for x in block() if "position" in x])
dbg(reset="perf")
st = stored()
t.ok(st.get("hud_preset") == "pro" and st.get("hud_position") == "top-left" and st.get("hud_opacity") == 40
     and st.get("hud_text_colour") == "#f8fafc",
     "Reset to defaults: Pro, top left, crisp white", st)
dbg(set=["hud_text_colour", "#ffffff"])
t.eq(stored().get("hud_text_colour"), "#ffffff", "Settings supports #ffffff compatibility")
dbg(reset="perf")
t.eq(outside(), OTHERS, "the other lines are still byte for byte after the window's changes")
instance.ask(PSOCK, "QUIT", timeout=3)
try:
    p.wait(timeout=10)
except subprocess.TimeoutExpired:
    p.kill()

# ---------------------------------------------------------------- the panel's Performance row (real clicks)
from nfua_common.testing import mouse  # noqa: E402

p = subprocess.Popen([sys.executable, RUN], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
t.ok(wait(lambda: state().get("open"), 20), "the panel opens")
time.sleep(0.6)
hx, hy, hw, hh = state()["tile_geometry"]["hud"]
mouse.click(hx + hw // 2, hy + hh // 2)
t.ok(wait(lambda: state().get("drawer") == "hud" and "p_minimal" in state().get("tile_geometry", {}), 5),
     "clicking HUD & Bench opens its inline drawer")
tiles = state().get("tiles", {})
t.ok(tiles.get("p_pro", [0, 0, False])[2] is True and tiles.get("p_minimal", [0, 0, True])[2] is False,
     "the Pro tile is lit", {k: v for k, v in tiles.items() if k.startswith("p_")})
t.ok(shot("panel-perf-row"), "picture: the panel with its Performance row")
x, y, w, h = state()["tile_geometry"]["p_minimal"]
mouse.click(x + w // 2, y + h // 2)
t.ok(wait(lambda: stored().get("hud_preset") == "minimal", 5), "a click on Minimal sets it", stored().get("hud_preset"))
t.ok(wait(lambda: state().get("tiles", {}).get("p_minimal", [0, 0, False])[2], 3) and state().get("open"),
     "the tile is lit and the panel stays open")
t.ok("fps_only" in block(), "the block follows the panel's choice")
x, y, w, h = state()["tile_geometry"]["hud_customise"]
mouse.click(x + w // 2, y + h // 2)
t.ok(wait(lambda: state().get("settings_page") == "perf", 8), "Customise… opens the Performance overlay page",
     state().get("settings_page"))
t.ok(state().get("open") is False, "and closes the panel")
instance.ask(PSOCK, "QUIT", timeout=3)
try:
    p.wait(timeout=10)
except subprocess.TimeoutExpired:
    p.kill()

# ---------------------------------------------------------------- Alt+R in a game started without MangoHud
t.eq(hotkeys.mango_loaded(os.getpid()), False, "this test process has no MangoHud loaded")
t.eq(hotkeys.mango_loaded(2 ** 22 + 7), None, "a process that is not there: cannot tell")
STANDIN_LIB = os.path.join(W, "libMangoHud-standin.so")      # a real library under MangoHud's name
shutil.copy("/usr/lib/x86_64-linux-gnu/libX11.so.6", STANDIN_LIB)


def toast_now():
    try:
        with open(hotkeys.toast_path(), encoding="utf-8") as f:
            return f.read().splitlines()
    except OSError:
        return []


def game_window(cls, extra_env, args=()):
    gp = subprocess.Popen([sys.executable, os.path.join(HERE, "tests", "xwin.py"), cls] + list(args),
                          env=dict(os.environ, **extra_env), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.0)
    return gp


def stop(gp):
    gp.terminate()
    try:
        gp.wait(timeout=5)
    except subprocess.TimeoutExpired:
        gp.kill()


for name, extra, want in (("plain", {"SteamAppId": "4242", "XWIN_TITLE": "Grand Theft Auto IV"}, True),
                          ("mango", {"SteamAppId": "4242", "LD_PRELOAD": STANDIN_LIB}, False),
                          ("desktop", {}, False)):
    try:
        os.unlink(hotkeys.toast_path())
    except OSError:
        pass
    gp = game_window("hudgame" + name, extra)
    rc, out, err = run("--hotkey", "fps")
    tl = toast_now()
    if want:
        t.ok(rc == 0 and tl and tl[0].startswith("No Performance overlay in Grand Theft Auto IV") and "MANGOHUD=1" in tl[0]
             and tl[1:] == ["hud_help"], "Alt+R in a game without MangoHud: a toast says how (click: help)", tl)
    elif name == "mango":
        t.ok(rc == 0 and not tl, "a game with MangoHud loaded: no toast (MangoHud shows / hides itself)", tl)
    else:
        t.ok(rc == 0 and not tl, "not a game in front: no toast", tl)
    stop(gp)
# a 32-bit game with MANGOHUD=1 set (the distribution ships no 32-bit MangoHud)
ELF32 = os.path.join(W, "elf32")
with open(ELF32, "wb") as f:
    f.write(b"\x7fELF\x01\x01\x01" + b"\0" * 57)
t.eq(hotkeys.elf_bits(ELF32), 32, "ELF class 1 = 32-bit")
t.eq(hotkeys.elf_bits(sys.executable), 64, "this Python is 64-bit")
t.eq(hotkeys.elf_bits(os.path.join(HERE, "README.md")), None, "not an ELF file")
real_bits = hotkeys.elf_bits
hotkeys.elf_bits = lambda path: 32 if path.endswith("/exe") else real_bits(path)     # the window's process reads as 32-bit
for mango_env, want in (("1", "Grand Theft Auto IV is a 32-bit game: the overlay needs Proton's 64-bit mode"),
                        ("", "No Performance overlay in Grand Theft Auto IV")):
    try:
        os.unlink(hotkeys.toast_path())
    except OSError:
        pass
    env32 = {"SteamAppId": "4242", "XWIN_TITLE": "Grand Theft Auto IV"}
    if mango_env:
        env32["MANGOHUD"] = mango_env
    gp = game_window("hudgame32" + (mango_env or "x"), env32)
    hotkeys.check_hud()
    tl = toast_now()
    t.ok(tl and tl[0].startswith(want) and tl[1:] == ["hud_help"],
         "32-bit game %s MANGOHUD=1: %s" % ("with" if mango_env else "without", "says so plainly" if mango_env
                                            else "the usual how-to"), tl)
    stop(gp)
hotkeys.elf_bits = real_bits
# the name in the message: Steam's name, else the window title, else the program (not a window class)
STEAMD = os.path.join(W, "steam")
os.makedirs(os.path.join(STEAMD, "steamapps"))
with open(os.path.join(STEAMD, "steamapps", "appmanifest_4343.acf"), "w") as f:
    f.write('"AppState"\n{\n\t"appid"\t"4343"\n\t"name"\t"Test Game\u00ae"\n}\n')
os.environ["NFUA_OVERLAY_STEAM"] = STEAMD
for label, env_, args, want in (
        ("Steam's name", {"SteamAppId": "4343", "XWIN_TITLE": "TG-Win64-Shipping"}, (), "No Performance overlay in Test Game:"),
        ("the program from the command line", {"WINEPREFIX": "/tmp/pfx"}, ("600", "Z:\\Games\\GTA IV\\GTAIV.exe"),
         "No Performance overlay in GTAIV.exe:")):
    try:
        os.unlink(hotkeys.toast_path())
    except OSError:
        pass
    gp = game_window("Steam_proton", env_, args)
    hotkeys.check_hud()
    tl = toast_now()
    t.ok(tl and tl[0].startswith(want), "the toast names the game by %s, not the class Steam_proton" % label, tl[:1])
    stop(gp)
del os.environ["NFUA_OVERLAY_STEAM"]
p = subprocess.Popen([sys.executable, RUN, "--hotkey", "hud_help"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
t.ok(wait(lambda: state().get("settings_page") == "perf", 15), "a click on that toast opens the Performance overlay "
     "page", state().get("settings_page"))
d = dbg()
t.ok("MANGOHUD=1" in d.get("labels", {}).get("hudhow", "") and "nfua-games --run %command%" in d["labels"]["hudhow"]
     and "32-bit" in d["labels"]["hudhow"],
     "the page says how games get the overlay", d.get("labels", {}).get("hudhow"))
instance.ask(PSOCK, "QUIT", timeout=3)
try:
    p.wait(timeout=10)
except subprocess.TimeoutExpired:
    p.kill()

# ---------------------------------------------------------------- the real counter draws the block
LVP = "/usr/share/vulkan/icd.d/lvp_icd.json"
if shutil.which("vkcube") and os.path.exists(LVP) and hud.counter_lib({}) is not None:
    from nfua_common.testing import hidden
    with open(CONF, "w") as f:                           # without the stand-in user's own position line
        f.write(OTHERS.replace("position=bottom-right\n", ""))
    for pre in ("minimal", "pro", "detailed"):
        run("--set", "hud_preset=" + pre, "hud_start=shown")
        log = os.path.join(W, "vk-%s.log" % pre)
        with open(log, "w") as lf:
            vk = subprocess.Popen(["vkcube", "--width", "1280", "--height", "720"], stdout=lf, stderr=lf,
                                  env=dict(os.environ, VK_ICD_FILENAMES=LVP, MANGOHUD="1"))
        time.sleep(6)
        pic = os.path.join(SHOTS, "ingame-%s-%s.png" % (pre, MODE))
        hidden.shot(pic)
        vk.terminate()
        try:
            vk.wait(timeout=5)
        except subprocess.TimeoutExpired:
            vk.kill()
        with open(log) as f:
            text = f.read()
        bad = [ln for ln in text.splitlines() if ("error" in ln.lower() or "unknown" in ln.lower()
                                                   or "invalid" in ln.lower()) and "NVML" not in ln]
        t.ok(os.path.exists(pic) and not bad, "the in-game counter reads the %s block without a complaint" % pre, bad)
    def vk_geo():
        import re as _re
        r = subprocess.run(["xwininfo", "-root", "-tree"], capture_output=True, text=True, timeout=5).stdout
        m = _re.search(r'"Vkcube[^"]*".*?(\d+)x(\d+)\+-?\d+\+-?\d+\s+\+(-?\d+)\+(-?\d+)', r)
        return (int(m.group(3)), int(m.group(4)), int(m.group(1)), int(m.group(2))) if m else (0, 0, 700, 900)

    # one game's choice through the environment: the file says Minimal, the game asks for Pro
    run("--set", "hud_preset=minimal", "hud_start=shown")
    frag = run("--hud-env", "pro")[1]
    pics, geos = {}, {}
    for name, extra in (("file", ""), ("env", "," + frag)):
        log = os.path.join(W, "vk-env-%s.log" % name)
        with open(log, "w") as lf:
            vk = subprocess.Popen(["vkcube", "--width", "1280", "--height", "720"], stdout=lf, stderr=lf,
                                  env=dict(os.environ, VK_ICD_FILENAMES=LVP, MANGOHUD="1",
                                           MANGOHUD_CONFIG="read_cfg" + extra))
        time.sleep(6)
        pics[name] = os.path.join(SHOTS, "ingame-env-%s-%s.png" % (name, MODE))
        hidden.shot(pics[name])
        geos[name] = vk_geo()
        vk.terminate()
        try:
            vk.wait(timeout=5)
        except subprocess.TimeoutExpired:
            vk.kill()
        with open(log) as f:
            bad = [ln for ln in f.read().splitlines() if ("error" in ln.lower() or "unknown" in ln.lower())
                   and "NVML" not in ln]
        t.ok(not bad, "the counter reads %s without a complaint" % ("the --hud-env fragment" if extra else
                                                                    "the Minimal block"), bad)

    def busy_rows(pic, geo):
        """Rows with bright text in the window's left 330 px (the cube turns in the middle)."""
        from PyQt6.QtGui import QImage
        im = QImage(pic)
        x0, y0, w, h = geo
        rows = 0
        for y in range(y0, min(im.height(), y0 + h), 3):
            if sum(1 for x in range(x0, min(im.width(), x0 + 330), 3)
                   if QImage.pixelColor(im, x, y).lightness() > 200) > 3:
                rows += 1
        return rows

    rf, re_ = busy_rows(pics["file"], geos["file"]), busy_rows(pics["env"], geos["env"])
    t.ok(re_ > rf * 3, "the game shows Pro (many rows) while the file still says Minimal (one number)", (rf, re_))
    t.ok("fps_only" in block() and not any(x.startswith("fps_metrics") for x in block()),
         "MangoHud.conf itself was not changed (still Minimal)", block()[:8])
    run("--set", "hud_start=hidden", "hud_preset=pro")
else:
    print("NOT TESTED: the real counter drawing (needs vkcube, the software Vulkan driver and the counter)")

# ---------------------------------------------------------------- M-203 HudPreview colours & thresholds
def _test_hudpreview_colours():
    from PyQt6.QtGui import QColor, QImage
    from PyQt6.QtWidgets import QApplication
    from nfua_common.qt import widgets
    from nfua_overlay.ui import hudpreview, look, settingswin
    t.eq(hudpreview.CLASSIC["gpu"], "#2ECC71", "preview CLASSIC gpu green")
    t.eq(hudpreview.CLASSIC["cpu"], "#38BDF8", "preview CLASSIC cpu sky cyan")
    t.eq(hudpreview.CLASSIC["vram"], "#F59E0B", "preview CLASSIC vram amber")
    t.eq(hudpreview.CLASSIC["ram"], "#C084FC", "preview CLASSIC ram violet")
    t.eq(hudpreview.CLASSIC["engine"], "#FB7185", "preview CLASSIC engine coral red")
    t.eq(hudpreview.CLASSIC["frametime"], "#22D3EE", "preview CLASSIC frametime bright teal")
    t.eq(hudpreview.fps_colour(29).name(), "#e63946", "FPS < 30 -> red")
    t.eq(hudpreview.fps_colour(30).name(), "#f59e0b", "FPS 30 -> amber")
    t.eq(hudpreview.fps_colour(59).name(), "#f59e0b", "FPS < 60 -> amber")
    t.eq(hudpreview.fps_colour(60).name(), "#2ecc71", "FPS >= 60 -> green")
    t.eq(settingswin.TEXT_COLOURS[0], ("#f8fafc", "Crisp white"), "Crisp white is first in TEXT_COLOURS")
    t.ok(("#ffffff", "White") in settingswin.TEXT_COLOURS, "#ffffff kept in TEXT_COLOURS")

    with widgets.plain_platform_theme():
        _app = QApplication.instance() or QApplication([])
    pv = hudpreview.HudPreview(look.Look(1.0), scale=1.0)
    pv.freeze(True)
    pv.resize(960, 540)

    def has_colour(img, hex_col, tol=16):
        want = QColor(hex_col)
        for y in range(img.height()):
            for x in range(img.width()):
                c = img.pixelColor(x, y)
                if (abs(c.red() - want.red()) <= tol and abs(c.green() - want.green()) <= tol
                        and abs(c.blue() - want.blue()) <= tol):
                    return True
        return False

    def render(items, frames, labels="classic"):
        s = settings.complete({"hud_preset": "custom", "hud_items": items, "hud_labels": labels,
                               "hud_text_colour": "#f8fafc", "hud_opacity": 100, "hud_outline": False})
        pv.sample.frames = list(frames)
        pv.set_state(s, {}, "")
        img = QImage(960, 540, QImage.Format.Format_RGB32)
        pv.render(img)
        return img

    m_rows = pv.rows(hud.model(settings.complete({"hud_preset": "pro"})),
                     {"fps", "avg", "low1", "low01", "frametime"})
    t.eq([r[1] for r in m_rows], ["engine", "text", "text", "text"],
         "AVG / 1% / 0.1% rows use text colour while VULKAN uses engine colour", m_rows)
    img_all = render("fps,avg,low1,low01,frametime,frame_graph,gpu_load,cpu_load,vram,ram",
                     [4.0 + (i % 12) for i in range(120)])
    for col, desc in (("#2ecc71", "GPU + >=60 FPS"), ("#38bdf8", "CPU"), ("#f59e0b", "VRAM"),
                      ("#c084fc", "RAM"), ("#fb7185", "VULKAN engine"), ("#22d3ee", "Frametime"),
                      ("#f8fafc", "Crisp white values")):
        t.ok(has_colour(img_all, col), "HudPreview renders %s (%s)" % (desc, col))
    t.ok(not has_colour(img_all, "#00ff00"), "HudPreview no longer draws legacy #00ff00 frametime")
    img_vram = render("g_vram", [6.9] * 120)
    t.ok(has_colour(img_vram, "#f59e0b"), "g_vram history graph draws in amber (#f59e0b)")
    img_ram = render("g_ram", [6.9] * 120)
    t.ok(has_colour(img_ram, "#c084fc"), "g_ram history graph draws in violet (#c084fc)")
    img_low = render("fps", [50.0] * 120)
    t.ok(has_colour(img_low, "#e63946"), "FPS < 30 renders red (#e63946) in HudPreview")
    img_mid = render("fps", [22.0] * 120)
    t.ok(has_colour(img_mid, "#f59e0b"), "FPS 30..59 renders amber (#f59e0b) in HudPreview")


_test_hudpreview_colours()


def _test_mango_auto_init():
    # 1. Fresh XDG_CONFIG_HOME -> creates MangoHud.conf with NFUA block & toggle_hud=Alt_L+r
    xdg1 = os.path.join(W, "xdg-init-fresh")
    env1 = {"XDG_CONFIG_HOME": xdg1}
    p1 = stats.mango_conf(env1)
    t.ok(not os.path.exists(p1), "fresh XDG_CONFIG_HOME starts without MangoHud.conf")
    t.eq(stats.ensure_initialized(env=env1), True, "ensure_initialized returns True on fresh config dir")
    t.ok(os.path.isfile(p1), "MangoHud.conf created")
    txt1 = open(p1, encoding="utf-8").read()
    t.ok(stats.BEGIN in txt1 and stats.END in txt1 and "toggle_hud=Alt_L+r" in txt1,
         "created MangoHud.conf has NFUA block and toggle_hud=Alt_L+r", txt1[:250])

    # 2. Second call -> returns False and leaves mtime & content untouched
    st1 = os.stat(p1)
    time.sleep(0.05)
    t.eq(stats.ensure_initialized(env=env1), False, "second ensure_initialized call returns False (idempotent)")
    st2 = os.stat(p1)
    t.eq(st2.st_mtime_ns, st1.st_mtime_ns, "mtime untouched on second call")
    t.eq(open(p1, encoding="utf-8").read(), txt1, "content untouched on second call")

    # 3. Pre-existing user MangoHud.conf without BEGIN -> merges block, preserves user keys & writes backup
    xdg2 = os.path.join(W, "xdg-init-existing")
    env2 = {"XDG_CONFIG_HOME": xdg2}
    p2 = stats.mango_conf(env2)
    os.makedirs(os.path.dirname(p2), exist_ok=True)
    user_txt = "# user MangoHud config\nfps_limit=144\nposition=bottom-left\n"
    with open(p2, "w", encoding="utf-8") as f:
        f.write(user_txt)
    t.eq(stats.ensure_initialized(env=env2), True, "ensure_initialized merges into existing user MangoHud.conf")
    merged = open(p2, encoding="utf-8").read()
    t.ok(stats.BEGIN in merged and stats.END in merged and "fps_limit=144" in merged
         and "position=bottom-left" in merged,
         "merged config keeps user keys alongside NFUA block", merged)
    bak2 = p2 + ".nfua-overlay-backup"
    t.ok(os.path.isfile(bak2) and open(bak2, encoding="utf-8").read() == user_txt,
         "backup .nfua-overlay-backup written with original user content")

    # 4. Gated automation session -> returns False & run.py --signin writes nothing
    xdg3 = os.path.join(W, "xdg-init-gated")
    p3 = stats.mango_conf({"XDG_CONFIG_HOME": xdg3})
    t.eq(stats.ensure_initialized(env={"XDG_CONFIG_HOME": xdg3, "CLAUDECODE": "1"}), False,
         "gated ensure_initialized returns False")
    t.ok(not os.path.exists(p3), "gated ensure_initialized writes nothing")
    rc, _o, _e = run("--signin", env={"XDG_CONFIG_HOME": xdg3, "CLAUDECODE": "1"})
    t.eq(rc, 0, "gated --signin exits 0")
    t.ok(not os.path.exists(p3), "gated --signin writes nothing")

    # 5. Non-gated --signin with replay_at_signin=False -> initializes MangoHud.conf, exits 0, no daemon
    xdg4 = os.path.join(W, "xdg-init-signin")
    p4 = stats.mango_conf({"XDG_CONFIG_HOME": xdg4})
    rc, _o, _e = run("--signin", env={"XDG_CONFIG_HOME": xdg4})
    t.eq(rc, 0, "non-gated --signin with replay_at_signin=False exits 0")
    t.ok(os.path.isfile(p4), "--signin initializes MangoHud.conf even when replay_at_signin=False")
    txt4 = open(p4, encoding="utf-8").read()
    t.ok(stats.BEGIN in txt4 and stats.END in txt4 and "toggle_hud=Alt_L+r" in txt4,
         "--signin created MangoHud.conf with NFUA block and toggle_hud=Alt_L+r")
    t.eq(instance.ask(instance.socket_path("nfua-overlay"), "STATUS", timeout=0.5), None,
         "--signin with replay_at_signin=False does not start capture daemon")


_test_mango_auto_init()

t.eq(os.path.exists(REAL_CONF) and open(REAL_CONF, "rb").read(), real_before, "the real MangoHud.conf untouched")
keep = os.environ.get("NFUA_OVERLAY_SHOTS")
if keep and os.path.isdir(keep):
    for n in os.listdir(SHOTS):
        shutil.copy(os.path.join(SHOTS, n), keep)
testing.qt_exit(t)
