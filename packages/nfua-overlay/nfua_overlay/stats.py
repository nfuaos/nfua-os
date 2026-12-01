"""Numbers: the graphics card (NVML, read only, asked only while the panel is open) and the
in-game FPS counter (MangoHud).

A game has ONE launch-options field, and it holds Game Mode's line (MangoHud with
`read_cfg,no_display,output_folder=…,toggle_logging=…`). `read_cfg` makes MangoHud also read its
own `~/.config/MangoHud/MangoHud.conf`, so the overlay keeps its HUD settings there, in a marked
block merged with whatever else is in the file (keys set outside the block stay and win). The
counter is hidden at the start (`no_display` in the line) and the FPS key is MangoHud's own
`toggle_hud`, so the key works inside the game. Frame cap / V-Sync of the benchmark window are
written in place (`fps_limit`, `vsync`, `gl_vsync`). MangoHud reloads the file when it changes
(a reload hides a shown counter again: `no_display` comes back from the line)."""
import ctypes
import json
import os
import re
import shutil
import subprocess

from nfua_common import config, paths

from . import SHORT, settings

MANGO_MODS = {"Ctrl": "Control_L", "Shift": "Shift_L", "Alt": "Alt_L", "Super": "Super_L"}


# ---------------------------------------------------------------- graphics card
class _Util(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


class _Mem(ctypes.Structure):
    _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


_NVML = {}


def _nvml():
    if "lib" not in _NVML:
        try:
            lib = ctypes.CDLL("libnvidia-ml.so.1")
            ok = lib.nvmlInit_v2() == 0
            _NVML["lib"] = lib if ok else None
        except OSError:
            _NVML["lib"] = None
    return _NVML["lib"]


class _Proc(ctypes.Structure):                         # nvmlProcessInfo_t (v2 / v3 layout)
    _fields_ = [("pid", ctypes.c_uint), ("used", ctypes.c_ulonglong), ("gi", ctypes.c_uint), ("ci", ctypes.c_uint)]


def _fake(env):
    try:
        with open(env["NFUA_OVERLAY_GPU_FAKE"]) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def gpu(index=0, env=None, pid=None):
    """{'name', 'temp' °C, 'load' %, 'vram_used', 'vram_total' bytes, 'clock' MHz, 'fan' %, 'power' W,
    'power_limit' W} or None, of the card that renders `pid` (a pid or a callable giving one; only
    asked on computers with several cards or an Intel card). Read only. NVIDIA through NVML
    (nvidia-smi as the fallback), AMD / Intel / nouveau through sysfs (`gpuinfo`).
    `$NFUA_OVERLAY_GPU_FAKE` (a JSON file) stands in for the NVIDIA reader in tests (with
    `"by_pci": {bus: {...}}` for several NVIDIA cards); without `$NFUA_GPU_ROOT` it answers alone."""
    env = os.environ if env is None else env
    if env.get("NFUA_OVERLAY_GPU_FAKE") and not env.get("NFUA_GPU_ROOT"):
        return _fake(env)
    from . import gpuinfo
    return gpuinfo.numbers(env=env, pid=pid, nvidia=lambda bus: nvidia(index if bus is None else bus, env),
                           nvidia_pids=lambda bus: nvidia_pids(bus, env))


def nvidia(sel=0, env=None):
    """NVML numbers of one NVIDIA card: `sel` = NVML index (the single-card path) or PCI bus id."""
    env = os.environ if env is None else env
    if env.get("NFUA_OVERLAY_GPU_FAKE"):
        d = _fake(env)
        if isinstance(d, dict) and "by_pci" in d:
            return d["by_pci"].get(sel) if isinstance(sel, str) else None
        return d
    lib = _nvml()
    if lib is None:
        return _smi(None if isinstance(sel, int) else sel)
    h = ctypes.c_void_p()
    if isinstance(sel, str):
        if lib.nvmlDeviceGetHandleByPciBusId_v2(sel.encode(), ctypes.byref(h)) != 0:
            return None
    elif lib.nvmlDeviceGetHandleByIndex_v2(sel, ctypes.byref(h)) != 0:
        return None
    out = {}
    name = ctypes.create_string_buffer(96)
    if lib.nvmlDeviceGetName(h, name, 96) == 0:
        out["name"] = name.value.decode("utf-8", "replace").replace("NVIDIA ", "")
    v = ctypes.c_uint()
    if lib.nvmlDeviceGetTemperature(h, 0, ctypes.byref(v)) == 0:
        out["temp"] = v.value
    u = _Util()
    if lib.nvmlDeviceGetUtilizationRates(h, ctypes.byref(u)) == 0:
        out["load"] = u.gpu
    m = _Mem()
    if lib.nvmlDeviceGetMemoryInfo(h, ctypes.byref(m)) == 0:
        out["vram_used"], out["vram_total"] = m.used, m.total
    if lib.nvmlDeviceGetClockInfo(h, 0, ctypes.byref(v)) == 0:
        out["clock"] = v.value
    if lib.nvmlDeviceGetFanSpeed(h, ctypes.byref(v)) == 0:
        out["fan"] = v.value
    if lib.nvmlDeviceGetPowerUsage(h, ctypes.byref(v)) == 0:
        out["power"] = round(v.value / 1000.0)
    if lib.nvmlDeviceGetEnforcedPowerLimit(h, ctypes.byref(v)) == 0:
        out["power_limit"] = round(v.value / 1000.0)
    return out


def nvidia_pids(bus, env=None):
    """Pids NVML lists as graphics processes on the NVIDIA card at PCI bus id `bus` (fake: "pids")."""
    env = os.environ if env is None else env
    if env.get("NFUA_OVERLAY_GPU_FAKE"):
        d = _fake(env)
        return set((d.get("pids") or {}).get(bus, ())) if isinstance(d, dict) else set()
    lib = _nvml()
    if lib is None:
        return set()
    h = ctypes.c_void_p()
    if lib.nvmlDeviceGetHandleByPciBusId_v2(bus.encode(), ctypes.byref(h)) != 0:
        return set()
    n = ctypes.c_uint(64)
    arr = (_Proc * 64)()
    try:
        fn = lib.nvmlDeviceGetGraphicsRunningProcesses_v3
    except AttributeError:
        return set()
    if fn(h, ctypes.byref(n), arr) != 0:
        return set()
    return {arr[i].pid for i in range(min(n.value, 64))}


def _smi(bus=None):
    if not shutil.which("nvidia-smi"):
        return None
    q = "name,temperature.gpu,utilization.gpu,memory.used,memory.total,clocks.gr,fan.speed,power.draw,power.limit"
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=" + q, "--format=csv,noheader,nounits"]
                           + (["--id=" + bus] if bus else []),
                           capture_output=True, text=True, timeout=3)
        v = [x.strip() for x in r.stdout.splitlines()[0].split(",")]
    except (OSError, subprocess.SubprocessError, IndexError):
        return None

    def num(x):
        try:
            return float(x)
        except ValueError:
            return None
    mib = 1024 * 1024
    return {"name": v[0].replace("NVIDIA ", ""), "temp": num(v[1]), "load": num(v[2]),
            "vram_used": (num(v[3]) or 0) * mib, "vram_total": (num(v[4]) or 0) * mib, "clock": num(v[5]),
            "fan": num(v[6]), "power": num(v[7]), "power_limit": num(v[8])}


# ---------------------------------------------------------------- MangoHud
def mango_key(text):
    """Our hotkey text -> MangoHud's key form (Alt+F11 -> Alt_L+F11)."""
    if not text:
        return ""
    parts = text.split("+")
    key = parts[-1].lower() if len(parts[-1]) == 1 else parts[-1]       # Alt+R -> Alt_L+r (the keysym)
    return "+".join([MANGO_MODS.get(p, p) for p in parts[:-1]] + [key])


def bench_state_path():
    return os.path.join(paths.config_dir(SHORT), "bench-settings.json")


def bench_settings():
    """What the benchmark window changes live: {'fps_limit': 0 = none, 'vsync': 'game' | 'off' | 'on'}."""
    d = config.read(bench_state_path())
    lim = d.get("fps_limit", 0)
    return {"fps_limit": int(lim) if isinstance(lim, (int, float)) and 0 <= lim <= 1000 else 0,
            "vsync": d.get("vsync") if d.get("vsync") in ("game", "off", "on") else "game"}


# ---------------------------------------------------------------- Game Mode's launch option
FALLBACK_LINE = "MANGOHUD=1 MANGOHUD_CONFIG=read_cfg,no_display %command%"


def gamemode_line(env=None):
    """Game Mode's Steam launch option (its own command prints it), or None without Game Mode."""
    try:
        from nfua_common import apps
        argv = apps.run_args("nfua-gamemode", "--launch-option", environ=env)
    except Exception:                                    # noqa: BLE001
        argv = None
    if not argv:
        return None
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    line = r.stdout.strip().splitlines()[-1] if r.returncode == 0 and r.stdout.strip() else ""
    return line if "%command%" in line else None


def launch_option(env=None):
    """The ONE line a game needs: Game Mode's (MangoHud with read_cfg, so MangoHud also reads its
    own MangoHud.conf, where the overlay keeps its HUD settings), or a plain MangoHud line."""
    return gamemode_line(env) or FALLBACK_LINE


def mango_env_options(line):
    """MANGOHUD_CONFIG options of a launch line as a dict (keys without a value -> True)."""
    m = re.search(r"MANGOHUD_CONFIG=(\S+)", line or "")
    out = {}
    for part in (m.group(1).split(",") if m else []):
        k, sep, v = part.partition("=")
        out[k.strip()] = v.strip() if sep else True
    return out


def bench_root(env=None):
    env = os.environ if env is None else env
    if env.get("NFUA_OVERLAY_BENCH"):
        return env["NFUA_OVERLAY_BENCH"]
    home = env.get("HOME") or os.path.expanduser("~")
    try:
        r = subprocess.run(["xdg-user-dir", "DOCUMENTS"], capture_output=True, text=True, timeout=3)
        d = r.stdout.strip()
        if r.returncode == 0 and d and d.rstrip("/") != home.rstrip("/"):
            return os.path.join(d, "Benchmarks")
    except (OSError, subprocess.SubprocessError):
        pass
    return os.path.join(home, "Documents", "Benchmarks")


def bench_logs_dir():
    """Where MangoHud writes the frame logs: Game Mode's folder from its launch line (that line's
    options win over the config file), else the overlay's own Benchmarks/logs."""
    folder = mango_env_options(gamemode_line() or "").get("output_folder")
    return folder if isinstance(folder, str) and folder else os.path.join(bench_root(), "logs")


def logging_key():
    """MangoHud's frame-log key in force: Game Mode's line's toggle_logging, else ours."""
    k = mango_env_options(gamemode_line() or "").get("toggle_logging")
    return k if isinstance(k, str) and k else mango_key(settings.load().get("key_bench", ""))


# ---------------------------------------------------------------- MangoHud's own config file
BEGIN = "# --- NFUA Overlay: start (managed; the lines below up to the end mark are rewritten) ---"
END = "# --- NFUA Overlay: end ---"
LIVE_KEYS = ("fps_limit", "vsync", "gl_vsync")       # set where they stand (the presets wheel writes fps_limit too)


def mango_conf(env=None):
    env = os.environ if env is None else env
    base = env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME") or os.path.expanduser("~"), ".config")
    return os.path.join(base, "MangoHud", "MangoHud.conf")


def _key(line):
    t = line.strip()
    if not t or t.startswith("#"):
        return None
    return t.split("=", 1)[0].strip()


def block_lines(s=None, caps=None, env=None):
    """The overlay's HUD settings: the Performance overlay (`hud.lines`: preset / items / look),
    hidden at the start unless hud_start is shown (Game Mode's line sets no_display anyway),
    shown / hidden in the game with the FPS key (MangoHud's own toggle_hud), the lows started
    again with the reset key (reset_fps_metrics)."""
    from . import hud
    if s is None:
        if env is not None:
            s = settings.complete(config.Config(settings.path(environ=env), {}).data)
        else:
            s = settings.load()
    caps, accent, factor = hud_context(caps, env=env)
    out = hud.lines(s, caps, accent=accent, factor=factor)
    key = mango_key(s.get("key_fps", ""))
    if key:
        out.append("toggle_hud=" + key)
    rk = mango_key(s.get("key_hud_reset", ""))
    if rk:
        out.append("reset_fps_metrics=" + rk)
    lk = mango_key(s.get("key_bench", ""))
    if lk:
        out.append("toggle_logging=" + lk)                # Game Mode's line overrides it when it sets one
    out.append("output_folder=" + os.path.join(bench_root(env), "logs"))
    return out


def hud_context(caps=None, env=None):
    """(caps, accent, desktop scale) for the HUD lines."""
    from . import hud
    if caps is None:
        try:
            caps = hud.caps(env)
        except Exception:                                # noqa: BLE001
            caps = {}
    try:
        from nfua_common import theme
        accent = theme.DARK.get("accent") or hud.ACCENT
    except Exception:                                    # noqa: BLE001
        accent = hud.ACCENT
    from .hotkeys import scale
    return caps, accent, scale()


HUD_KEYS = ("key_fps", "key_hud_reset", "key_bench")


def touches_hud(keys):
    return any(k.startswith("hud_") or k in HUD_KEYS for k in keys)


def sync(keys):
    """Rewrite the block after settings changed when they touch the HUD (MangoHud reloads the
    file in a running game). False when nothing was written."""
    if not touches_hud(keys):
        return False
    try:
        write_mango()
        return True
    except OSError:
        return False


def merge_text(old, ours, live=None):
    """MangoHud.conf text with our block (keys the user set outside it are left alone and win)
    and the live keys (fps_limit / vsync / gl_vsync) set in place. Pure."""
    lines = old.splitlines()
    outside, inblock = [], False
    for ln in lines:
        if ln.strip() == BEGIN:
            inblock = True
            continue
        if ln.strip() == END:
            inblock = False
            continue
        if not inblock:
            outside.append(ln)
    live = live or {}
    for k, v in live.items():
        found = False
        for i, ln in enumerate(outside):
            if _key(ln) == k:
                found = True
                outside[i] = None if v is None else "%s=%s" % (k, v)
        outside = [x for x in outside if x is not None]
        if not found and v is not None:
            outside.append("%s=%s" % (k, v))
    user_keys = {_key(ln) for ln in outside if _key(ln)}
    mine = [ln for ln in ours if _key(ln) not in user_keys]
    block = [BEGIN] + mine + [END]
    text = "\n".join(block + outside).rstrip("\n") + "\n"
    return text


def write_mango(s=None, live=None, env=None):
    """Merge the block (and live keys) into MangoHud.conf; a copy of the user's file is kept once
    as MangoHud.conf.nfua-overlay-backup. MangoHud reloads the file when it changes."""
    p = mango_conf(env)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    try:
        with open(p, encoding="utf-8") as f:
            old = f.read()
    except OSError:
        old = None
    text = merge_text(old or "", block_lines(s, env=env), live)
    if old == text:
        return p
    bak = p + ".nfua-overlay-backup"
    if old is not None and not os.path.exists(bak) and BEGIN not in old:
        with open(bak, "w", encoding="utf-8") as f:
            f.write(old)
    tmp = p + ".nfua-overlay.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, p)
    return p


def ensure_initialized(s=None, env=None):
    """Ensure MangoHud.conf exists and has our managed block (idempotent, gated).
    Returns True if written, False if already initialized, gated, or on OSError."""
    from . import gate
    if gate.gate(env):
        return False
    p = mango_conf(env)
    if os.path.isfile(p):
        try:
            with open(p, encoding="utf-8") as f:
                if BEGIN in f.read():
                    return False
        except OSError:
            return False
    try:
        write_mango(s, env=env)
        return True
    except OSError:
        return False


def remove_block():
    """Take the overlay's block out of MangoHud.conf (install --undo); the file goes when only
    our block was in it."""
    p = mango_conf()
    try:
        with open(p, encoding="utf-8") as f:
            old = f.read()
    except OSError:
        return False
    if BEGIN not in old:
        return False
    rest = merge_text(old, [])
    rest = "\n".join(ln for ln in rest.splitlines() if ln.strip() not in (BEGIN, END)).strip("\n")
    if rest:
        with open(p, "w", encoding="utf-8") as f:
            f.write(rest + "\n")
    else:
        os.unlink(p)
    return True


def live_values(b):
    """bench settings -> the live MangoHud keys (None = remove the line)."""
    return {"fps_limit": b["fps_limit"] or None,
            "vsync": None if b["vsync"] == "game" else (1 if b["vsync"] == "off" else 3),
            "gl_vsync": None if b["vsync"] == "game" else (0 if b["vsync"] == "off" else 1)}
