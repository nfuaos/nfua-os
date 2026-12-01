"""The other game programs of the shell, only through their own command lines (never their files):

  Game Mode            nfua-gamemode  --status, --get cpu_mode, --set cpu_mode=..., --run CMD...,
                                      --launch-option
  Performance Presets  nfua-presets   --list --json, --apply NAME --quiet, --restore
  NFUA Overlay         nfua-overlay   --hud-env PRESET (per-game HUD line), --get hud_preset,
                                      --set hud_preset=... (only when the line cannot reach the game)

Each is found through `nfua_common.apps` (missing = that part is greyed with "not installed").
Reading is allowed everywhere; the calls that change something go through `launch` (gated).
"""
import json
import shlex
import subprocess

from nfua_common import apps

GAMEMODE, PRESETS, OVERLAY = "nfua-gamemode", "nfua-presets", "nfua-overlay"
NAMES = {GAMEMODE: "Game Mode", PRESETS: "Performance Presets", OVERLAY: "NFUA Overlay"}
TIMEOUT = 8


def argv(app, *args):
    return apps.run_args(app, *args)


def available():
    return {a: apps.command(a) is not None for a in NAMES}


def _run(app, *args, timeout=TIMEOUT):
    a = argv(app, *args)
    if a is None:
        return None
    try:
        r = subprocess.run(a, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return r.stdout


def _json(text):
    if text is None:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


def gamemode_status():
    return _json(_run(GAMEMODE, "--status"))


def gamemode_cpu():
    v = _json(_run(GAMEMODE, "--get", "cpu_mode"))
    if isinstance(v, dict):
        v = v.get("cpu_mode") or v.get("value")
    return v if isinstance(v, str) else None


def gamemode_line():
    """Game Mode's Steam launch line (MangoHud recordings + its --run wrapper), or None."""
    out = _run(GAMEMODE, "--launch-option")
    return out.strip() if out and out.strip() else None


def split_line(line):
    """Game Mode's line → (env pairs before the command, wrapper argv before %command%)."""
    try:
        parts = shlex.split(line or "")
    except ValueError:
        return [], []
    env, wrap = [], []
    i = 0
    while i < len(parts) and "=" in parts[i] and not parts[i].startswith("%") and "/" not in parts[i].split("=")[0]:
        k, _, v = parts[i].partition("=")
        env.append((k, v))
        i += 1
    for p in parts[i:]:
        if p == "%command%":
            break
        wrap.append(p)
    return env, wrap


def presets():
    """[{id, name, colour?}] of Performance Presets, or None when it is not there."""
    data = _json(_run(PRESETS, "--list", "--json"))
    if isinstance(data, dict):
        data = data.get("presets")
    if not isinstance(data, list):
        return None
    out = []
    for p in data:
        if isinstance(p, dict) and (p.get("id") or p.get("name")):
            out.append({"id": str(p.get("id") or p.get("name")), "name": str(p.get("name") or p.get("id")),
                        "colour": p.get("colour") or ""})
    return out


def overlay_hud():
    """The overlay's HUD preset, or None (overlay missing, or a version without the HUD)."""
    v = _json(_run(OVERLAY, "--get", "hud_preset"))
    if isinstance(v, dict):
        v = v.get("hud_preset") or v.get("value")
    return v if isinstance(v, str) and v else None


HUD_FORBIDDEN = ("no_display", "toggle_hud", "reset_fps_metrics", "toggle_logging", "output_folder", "fps_limit",
                 "vsync", "gl_vsync", "log_duration", "log_interval")


def hud_env(preset):
    """The overlay's MangoHud options for one HUD layout (`nfua-overlay --hud-env PRESET`): one
    comma-separated line for MANGOHUD_CONFIG (lists inside use '+'), or None when the overlay
    has no such command or refuses the preset. Keys that belong to others (hiding, logging,
    frame cap, V-Sync) are dropped even if a line carried them."""
    out = _run(OVERLAY, "--hud-env", preset)
    if out is None:
        return None
    line = out.strip()
    if not line or "\n" in line:
        return None
    items = [x.strip() for x in line.split(",") if x.strip() and x.split("=", 1)[0].strip() not in HUD_FORBIDDEN]
    return ",".join(items) or None


def snapshot():
    """Everything the window shows about the three programs, in one read (slow parts: each is a
    short program start; called off the GUI thread)."""
    av = available()
    return {
        "available": av,
        "gamemode": gamemode_status() if av[GAMEMODE] else None,
        "cpu_mode": gamemode_cpu() if av[GAMEMODE] else None,
        "gamemode_line": gamemode_line() if av[GAMEMODE] else None,
        "presets": presets() if av[PRESETS] else None,
        "hud": overlay_hud() if av[OVERLAY] else None,
        "hud_env": bool(av[OVERLAY]) and hud_env("current") is not None,
    }
