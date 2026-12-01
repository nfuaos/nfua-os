"""The Performance overlay (the in-game HUD): which numbers it shows, how it looks, and the
MangoHud lines that make it.

Model: a preset (minimal / pro / detailed / custom) gives the item set and the look; `custom` takes
both from the settings (`hud_items` + the look keys). Position, offset, start shown / hidden and
the sampling period are always the user's own. Items the computer cannot give (a sensor that is
not there, a driver that does not report it) are left out of the lines and greyed in the menu
with the reason (`caps`), never shown as 0.

MangoHud keeps some rows on by default (fps, frame time, the graph, the GPU / CPU rows), so every
boolean item that is off is written as `key=0`. Rows: the GPU row needs `gpu_stats` (its load);
temperature, clocks, power and fan are shown IN that row, so they need it (`needs`); memory clock
and memory temperature are shown in the video-memory row. Pure except `caps` (reads sysfs / proc
under `$NFUA_GPU_ROOT`)."""
import glob
import os

ACCENT = "#0078d7"

GROUPS = (
    ("frame", "Frame rate"),
    ("graph", "Frame-time graph"),
    ("gpu", "Graphics card"),
    ("cpu", "Processor"),
    ("mem", "Memory"),
    ("session", "Session info"),
    ("history", "History graphs"),
)

# id: (group, label, MangoHud key (None = a fps_metrics / graphs= part), needs, help)
ITEMS = {
    "fps": ("frame", "FPS", "fps", None, "frames per second, big"),
    "avg": ("frame", "Average FPS", None, "fps", "average since the start (or the last reset)"),
    "low1": ("frame", "1 % low", None, "fps", "the FPS of the slowest 1 % of frames: stutter shows here first"),
    "low01": ("frame", "0.1 % low", None, "fps", "the slowest 0.1 % of frames: the worst hitches"),
    "frametime": ("frame", "Frame time (ms)", "frametime", None, "milliseconds per frame"),
    "fps_limit": ("frame", "FPS limit", "show_fps_limit", None, "the frame cap in force"),
    "frame_graph": ("graph", "Frame-time graph", "frame_timing", None, "a live line of the frame times"),
    "histogram": ("graph", "As bars (histogram)", "histogram", "frame_graph", "bars instead of a line"),
    "throttle_graph": ("graph", "Throttling on the graph", "throttling_status_graph", "frame_graph",
                       "marks power / heat throttling on the graph"),
    "gpu_load": ("gpu", "Load %", "gpu_stats", None, "the graphics card row (load)"),
    "gpu_temp": ("gpu", "Temperature", "gpu_temp", "gpu_load", "core temperature"),
    "gpu_hotspot": ("gpu", "Hotspot temperature", "gpu_junction_temp", "gpu_load", "the hottest point of the chip"),
    "gpu_clock": ("gpu", "Core clock", "gpu_core_clock", "gpu_load", "MHz"),
    "gpu_power": ("gpu", "Power (W)", "gpu_power", "gpu_load", "watts drawn now"),
    "gpu_power_limit": ("gpu", "Power limit", "gpu_power_limit", "gpu_power", "watts drawn / the limit"),
    "gpu_fan": ("gpu", "Fan", "gpu_fan", "gpu_load", "fan speed"),
    "vram": ("gpu", "Video memory", "vram", None, "used video memory"),
    "gpu_mem_clock": ("gpu", "Memory clock", "gpu_mem_clock", "vram", "MHz, in the video-memory row"),
    "gpu_mem_temp": ("gpu", "Memory temperature", "gpu_mem_temp", "vram", "in the video-memory row"),
    "throttling": ("gpu", "Throttling marker", "throttling_status", None,
                   "shows Power / Temp / Current only while the card is throttled"),
    "gpu_name": ("gpu", "Card name", "gpu_name", None, "the model name above the numbers"),
    "cpu_load": ("cpu", "Load %", "cpu_stats", None, "the processor row (total load)"),
    "cpu_temp": ("cpu", "Temperature", "cpu_temp", "cpu_load", "package temperature"),
    "cpu_clock": ("cpu", "Clock", "cpu_mhz", "cpu_load", "MHz (the fastest core)"),
    "cpu_power": ("cpu", "Power (W)", "cpu_power", "cpu_load", "watts drawn now"),
    "core_load": ("cpu", "Per-core load", "core_load", None, "one line per core (tall)"),
    "ram": ("mem", "RAM", "ram", None, "used system memory"),
    "swap": ("mem", "Swap", "swap", "ram", "used swap, in the RAM row"),
    "present_mode": ("session", "V-Sync state", "present_mode", None, "how frames reach the screen (FIFO = V-Sync)"),
    "resolution": ("session", "Resolution", "resolution", None, "the game's picture size"),
    "api": ("session", "Graphics API + version", "engine_version", None, "Vulkan / OpenGL, translation layer version"),
    "driver": ("session", "Driver version", "vulkan_driver", None, "the graphics driver"),
    "wine": ("session", "Wine / Proton version", "wine", None, "for games run through Wine or Proton"),
    "time": ("session", "Clock", "time", None, "the time of day"),
    "battery": ("session", "Battery", "battery", None, "charge on a laptop"),
    "network": ("session", "Network traffic", "network", None, "upload / download (off in every preset)"),
    "g_gpu_load": ("history", "GPU load", None, None, "a small history graph"),
    "g_gpu_temp": ("history", "GPU temperature", None, None, "a small history graph"),
    "g_gpu_clock": ("history", "GPU core clock", None, None, "a small history graph"),
    "g_gpu_mem_clock": ("history", "GPU memory clock", None, None, "a small history graph"),
    "g_cpu_load": ("history", "CPU load", None, None, "a small history graph"),
    "g_cpu_temp": ("history", "CPU temperature", None, None, "a small history graph"),
    "g_vram": ("history", "Video memory", None, None, "a small history graph"),
    "g_ram": ("history", "RAM", None, None, "a small history graph"),
}
ORDER = tuple(ITEMS)
METRICS = (("avg", "avg"), ("low1", "0.01"), ("low01", "0.001"))
GRAPHS = (("g_gpu_load", "gpu_load"), ("g_cpu_load", "cpu_load"), ("g_gpu_clock", "gpu_core_clock"),
          ("g_gpu_mem_clock", "gpu_mem_clock"), ("g_vram", "vram"), ("g_ram", "ram"), ("g_cpu_temp", "cpu_temp"),
          ("g_gpu_temp", "gpu_temp"))
NEVER_ZERO = {"network"}              # takes interface names: never written as =0

PRESET_NAMES = (("minimal", "Minimal"), ("pro", "Pro"), ("detailed", "Detailed"), ("custom", "Custom"))
PRO = ("fps", "avg", "low1", "low01", "frametime", "frame_graph", "gpu_load", "gpu_temp", "gpu_power", "vram",
       "throttling", "cpu_load", "cpu_temp", "ram")
PRESETS = {
    "minimal": {"items": ("fps",),
                "look": {"hud_scale": 80, "hud_opacity": 30, "hud_layout": "vertical", "hud_outline": True,
                         "hud_labels": "plain", "hud_compact": True}},
    "pro": {"items": PRO,
            "look": {"hud_scale": 100, "hud_opacity": 40, "hud_layout": "vertical", "hud_outline": True,
                     "hud_labels": "classic", "hud_compact": False}},
    "detailed": {"items": PRO + ("fps_limit", "gpu_clock", "gpu_hotspot", "gpu_fan", "gpu_mem_clock", "cpu_clock",
                             "present_mode", "resolution", "api", "time", "g_gpu_load", "g_gpu_temp",
                             "g_cpu_load"),
             "look": {"hud_scale": 85, "hud_opacity": 55, "hud_layout": "vertical", "hud_outline": True,
                      "hud_labels": "classic", "hud_compact": False}},
}
LOOK_KEYS = ("hud_scale", "hud_opacity", "hud_layout", "hud_outline", "hud_labels", "hud_compact")
POSITIONS = ("top-left", "top-center", "top-right", "bottom-left", "bottom-right")
PRESET_HELP = {
    "minimal": "FPS only, small, in a corner",
    "pro": "FPS, average and 1 % / 0.1 % lows, frame time and its graph, graphics card load / temperature / "
           "power, processor load / temperature, video memory and RAM",
    "detailed": "all of Pro plus clocks, fan, hotspot, V-Sync state and session info, as labelled rows with history "
            "graphs, a see-through background and outlined text",
    "custom": "your own set: tick the items below",
}
# label colours: classic = high-contrast colour per row; accent = labels in the NFUA accent; plain = all one colour
CLASSIC = {"gpu_color": "2ECC71", "cpu_color": "38BDF8", "vram_color": "F59E0B", "ram_color": "C084FC",
           "engine_color": "FB7185", "io_color": "A491D3", "frametime_color": "22D3EE", "wine_color": "FB7185",
           "battery_color": "FF9078", "network_color": "E07B85"}
FPS_COLOR = "E63946,F59E0B,2ECC71"
FPS_VALUE = "30,60"


def items_text(items):
    return ",".join(i for i in ORDER if i in set(items))


def parse_items(text):
    """'fps,low1, frametime' -> canonical text; ValueError for an unknown item."""
    if not isinstance(text, str):
        raise ValueError("a comma list of items")
    got = [t.strip() for t in text.split(",") if t.strip()]
    bad = [t for t in got if t not in ITEMS]
    if bad:
        raise ValueError("unknown item %s (items: %s)" % (", ".join(bad), ", ".join(ORDER)))
    return items_text(got)


def model(s):
    """{'preset', 'items' (set), look keys, position keys} in force for a settings dict."""
    preset = s.get("hud_preset", "pro")
    out = {k: s.get(k) for k in ("hud_position", "hud_offset_x", "hud_offset_y", "hud_start", "hud_sampling_ms",
                                 "hud_text_colour")}
    if preset in PRESETS:
        out["items"] = set(PRESETS[preset]["items"])
        out.update(PRESETS[preset]["look"])
    else:
        out["items"] = set(i for i in (s.get("hud_items") or "").split(",") if i in ITEMS)
        out.update({k: s.get(k) for k in LOOK_KEYS})
    out["preset"] = preset
    return out


def custom_from(s):
    """The settings that turn the preset in force into Custom with the same set and look
    (what the menu writes when the user changes one item or look option)."""
    m = model(s)
    d = {"hud_preset": "custom", "hud_items": items_text(m["items"])}
    d.update({k: m[k] for k in LOOK_KEYS})
    return d


def shown(m, caps=None):
    """The items that are really drawn: chosen, available, and their row on."""
    caps = caps or {}
    have = {i for i in m["items"] if i not in caps}
    out = set()
    for i in ORDER:
        if i not in have:
            continue
        need = ITEMS[i][3]
        chain, ok = need, True
        while chain:
            if chain not in have:
                ok = False
                break
            chain = ITEMS[chain][3]
        if ok:
            out.add(i)
    return out


def _hex(c):
    return (c or "#f8fafc").lstrip("#").upper()


def lines(s, caps=None, accent=ACCENT, factor=1.0):
    """MangoHud.conf lines of the HUD (without the keys, folder and live keys). `factor`: the desktop's
    scale (2 on a 4K screen at 200 %): the counter's 24 px text is sized for a 1080p picture."""
    m = model(s)
    on = shown(m, caps)
    out = []
    for i in ORDER:
        key = ITEMS[i][2]
        if not key:
            continue
        if i in on:
            out.append(key)
        elif i not in NEVER_ZERO:
            out.append(key + "=0")
    metrics = [v for i, v in METRICS if i in on]
    if metrics:
        out.append("fps_metrics=" + ",".join(metrics))
    graphs = [v for i, v in GRAPHS if i in on]
    if graphs:
        out.append("graphs=" + ",".join(graphs))
    out.append("fps_sampling_period=%d" % int(m.get("hud_sampling_ms") or 500))
    out.append("position=" + (m.get("hud_position") or "top-left"))
    if m.get("hud_offset_x"):
        out.append("offset_x=%d" % m["hud_offset_x"])
    if m.get("hud_offset_y"):
        out.append("offset_y=%d" % m["hud_offset_y"])
    out.append("font_size=%d" % max(12, int(round(24 * (factor or 1.0)))))
    out.append("font_scale=%.2f" % ((m.get("hud_scale") or 100) / 100.0))
    out.append("background_alpha=%.2f" % ((m.get("hud_opacity") if m.get("hud_opacity") is not None else 40) / 100.0))
    out.append("text_outline" if m.get("hud_outline") else "text_outline=0")
    if on == {"fps"}:
        out.append("fps_only")                           # Minimal: the number alone, in a small box
    if m.get("hud_compact"):
        out.append("hud_compact")
        out.append("engine_short_names")
    else:
        out.append("hud_compact=0")
    if m.get("hud_layout") == "horizontal":
        out.append("horizontal")
    else:
        out.append("horizontal=0")
    text = _hex(m.get("hud_text_colour"))
    out.append("text_color=" + text)
    labels = m.get("hud_labels") or "classic"
    for k in sorted(CLASSIC):
        out.append("%s=%s" % (k, CLASSIC[k] if labels == "classic" else (_hex(accent) if labels == "accent" else text)))
    if labels == "classic" and ("fps" in on or metrics):
        out.append("fps_color=" + FPS_COLOR)
        out.append("fps_value=" + FPS_VALUE)
        out.append("fps_color_change")
    out.append("round_corners=4")
    if m.get("hud_start") == "hidden":
        out.append("no_display")
    return out


# ---------------------------------------------------------------- one game's choice (Game Library)
ENV_PRESETS = ("current", "minimal", "pro", "detailed", "custom")
ENV_NEVER = ("no_display", "toggle_hud", "reset_fps_metrics", "toggle_logging", "output_folder", "fps_limit",
             "vsync", "gl_vsync")
ENV_FLAGS = ("fps_only", "hud_compact", "engine_short_names", "horizontal", "text_outline", "fps_color_change")


def env_line(s, preset="current", caps=None, accent=ACCENT, factor=1.0):
    """A MANGOHUD_CONFIG fragment that shows `preset` in one game without touching MangoHud.conf
    (`nfua-overlay --hud-env PRESET`; the Game Library's `--run` appends it after Game Mode's
    options: environment options beat the file, and the file keeps giving the live frame cap).
    `current` = the user's choice in force, `custom` = their custom set; position, offset and
    number colour are always the user's. The full set (items that are off as `=0`, the flags
    fps_only / hud_compact / ... spelled out) so nothing from the file's block leaks in; list
    values joined with '+' (MangoHud's env form: commas split options). Never no_display (the
    user's choice: hidden until the key), keys, the log folder or Presets' fps_limit / vsync /
    gl_vsync. ValueError for an unknown preset."""
    if preset not in ENV_PRESETS:
        raise ValueError("unknown preset %r (one of: %s)" % (preset, ", ".join(ENV_PRESETS)))
    s = dict(s)
    if preset != "current":
        s["hud_preset"] = preset
    out, seen = [], set()
    for ln in lines(s, caps, accent=accent, factor=factor):
        key, sep, val = ln.partition("=")
        if key in ENV_NEVER:
            continue
        seen.add(key)
        out.append(key + (sep + val.replace(",", "+") if sep else ""))
    for f in ENV_FLAGS:
        if f not in seen:
            out.append(f + "=0")
    return ",".join(out)


# ---------------------------------------------------------------- what this computer can give
def _p(env, *parts):
    from . import gpuinfo
    return gpuinfo.path(env, *parts)


def _hwmon_names(env):
    out = set()
    for d in glob.glob(_p(env, "sys/class/hwmon/hwmon*")):
        try:
            with open(os.path.join(d, "name")) as f:
                out.add(f.read().strip())
        except OSError:
            pass
    return out


def _readable(p):
    try:
        with open(p) as f:
            f.read(1)
        return True
    except OSError:
        return False


def game_card(env=None):
    """The card a game renders on, for the HUD: an NVIDIA / AMD card before an integrated one."""
    from . import gpuinfo
    cs = gpuinfo.usable_cards(env)
    for v in ("nvidia", "amd", "intel"):
        for c in cs:
            if c["vendor"] == v and (v != "intel" or not any(o["vendor"] in ("nvidia", "amd") for o in cs)):
                return c
    return None


LIBS = ("usr/lib/x86_64-linux-gnu/mangohud/libMangoHud.so", "usr/lib/mangohud/libMangoHud.so",
        "usr/lib64/mangohud/libMangoHud.so", "usr/lib/x86_64-linux-gnu/mangohud/lib/libMangoHud.so")
_LIB = {}


def counter_lib(env=None):
    """The in-game counter's library: {'path', 'nvml'} (nvml: it can read the NVIDIA management
    library: power, power limit, throttling) or None when it is not installed.
    `$NFUA_OVERLAY_MANGOHUD_LIB` names the file in tests."""
    env = os.environ if env is None else env
    cands = [env["NFUA_OVERLAY_MANGOHUD_LIB"]] if env.get("NFUA_OVERLAY_MANGOHUD_LIB") else [_p(env, x) for x in LIBS]
    for c in cands:
        if c in _LIB:
            return _LIB[c]
        try:
            with open(c, "rb") as f:
                data = f.read()
        except OSError:
            continue
        _LIB[c] = {"path": c, "nvml": b"libnvidia-ml" in data}
        return _LIB[c]
    return None


GPU_ITEMS = ("gpu_load", "gpu_temp", "gpu_hotspot", "gpu_clock", "gpu_power", "gpu_power_limit", "gpu_fan", "vram",
             "gpu_mem_clock", "gpu_mem_temp", "throttling", "throttle_graph", "g_gpu_load", "g_gpu_temp",
             "g_gpu_clock", "g_gpu_mem_clock", "g_vram")


def caps(env=None):
    """{item: why it cannot be shown on this computer} (read only)."""
    env = os.environ if env is None else env
    out = {}
    c = game_card(env)
    drv = c["driver"] if c else None
    if not c:
        for i in GPU_ITEMS:
            out[i] = "no graphics card with numbers found"
    elif drv == "nouveau":
        for i in GPU_ITEMS:
            out[i] = "the open nouveau driver gives no numbers"
    elif c["vendor"] == "nvidia":
        for i in ("gpu_hotspot", "gpu_mem_temp"):
            out[i] = "this card's driver does not report it"
        lib = counter_lib(env)
        if lib and not lib["nvml"]:
            for i in ("gpu_power", "gpu_power_limit", "throttling", "throttle_graph"):
                out[i] = ("the installed in-game counter was built without this card's power and throttling "
                          "reader (only load, temperature, clocks, fan and memory)")
    elif c["vendor"] == "intel":
        for i in ("gpu_hotspot", "gpu_mem_temp", "gpu_fan", "gpu_mem_clock", "g_gpu_mem_clock"):
            out[i] = "this card's driver does not report it"
        for i in ("vram", "g_vram"):
            out[i] = "an integrated card uses the system memory (see RAM)"
        hwmon = _p(env, "sys/class/drm", c["card"], "device/hwmon/hwmon*")
        if not any(_readable(p) for p in glob.glob(os.path.join(hwmon, "temp*_input"))):
            out["gpu_temp"] = out["g_gpu_temp"] = "this integrated graphics card does not report temperature"
        power_paths = (glob.glob(os.path.join(hwmon, "power*_input"))
                       + glob.glob(os.path.join(hwmon, "energy*_input"))
                       + [_p(env, "sys/class/powercap/intel-rapl:0/energy_uj")]
                       + glob.glob(_p(env, "sys/class/powercap/intel-rapl:0:*/energy_uj")))
        if not any(_readable(p) for p in power_paths):
            out["gpu_power"] = out["gpu_power_limit"] = "integrated graphics power counter can be read only as root"
    names = _hwmon_names(env)
    if not names & {"k10temp", "coretemp", "zenpower", "cpu_thermal", "acpitz"}:
        out["cpu_temp"] = out["g_cpu_temp"] = "no processor temperature sensor found"
    if not (names & {"zenpower", "amd_energy", "zenergy"} or _readable(_p(env, "sys/class/powercap/intel-rapl:0/energy_uj"))):
        out["cpu_power"] = "the processor's energy counter can be read only as root"
    if not glob.glob(_p(env, "sys/class/power_supply/BAT*")):
        out["battery"] = "no battery (a desktop computer)"
    try:
        with open(_p(env, "proc/swaps")) as f:
            if len(f.read().strip().splitlines()) < 2:
                out["swap"] = "no swap is set up"
    except OSError:
        pass
    return out


def card_name(env=None):
    c = game_card(env)
    return c["name"] if c else ""
