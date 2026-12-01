"""Settings of the overlay (one JSON file, the library's key kinds; `--get / --set / --status`)."""
import os
import subprocess

from nfua_common import cli, config, paths

from . import SHORT

HOTKEY_ACTIONS = ("panel", "save_replay", "replay", "record", "mic", "screenshot", "open_last", "fps", "hud_reset",
                  "bench")
IN_GAME = ("fps", "hud_reset")                        # keys MangoHud itself reads inside the game
HOTKEY_DEFAULTS = {
    "panel": "Alt+Z", "save_replay": "Alt+F10", "replay": "Alt+Shift+F10",
    "record": "Alt+F9", "mic": "Alt+F8", "fps": "Alt+R", "bench": "Alt+Shift+F2", "open_last": "Alt+F7",
    "screenshot": "Alt+F1", "hud_reset": "Alt+Shift+R",
}
HOTKEY_TEXTS = {
    "panel": "open / close the overlay panel", "save_replay": "save the instant replay",
    "replay": "instant replay on / off", "record": "start / stop recording", "mic": "microphone on / off",
    "screenshot": "screenshot of the whole screen (Snip), into the clips folder",
    "open_last": "open the last saved clip",
    "fps": "Performance overlay on / off (in the game)",
    "hud_reset": "start the average and the 1 % / 0.1 % lows again (in the game)",
    "bench": "start / stop a benchmark run",
}


def _colour(text):
    import re
    if not isinstance(text, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", text.strip()):
        raise ValueError("a colour like #4cd37a")
    return text.strip().lower()


def _combo(text):
    """A hotkey as typed: Alt+F10, Ctrl+Shift+R ... ('' = no key)."""
    from . import keys
    return keys.normal(text)


KEYS = {
    "backend": cli.Word("auto", ("auto", "gsr", "ffmpeg"),
                        "capture program: auto = gpu-screen-recorder (the window in front, on the graphics card) "
                        "when installed, else ffmpeg (the whole screen)"),
    "replay_seconds": cli.Int(120, 30, 1200, "length of the instant replay kept in memory (seconds, 30 s to 20 min)"),
    "quality": cli.Word("balanced", ("low", "balanced", "high", "custom"),
                        "video quality: low 20, balanced 35, high 60 Mbit/s, or custom (the bitrate key)"),
    "fps": cli.Word("60", ("30", "60", "120"), "frames per second captured"),
    "resolution": cli.Word("native", ("native", "2160", "1440", "1080", "720"),
                           "video height (native = the screen's own size)"),
    "codec": cli.Word("hevc", ("hevc", "h264", "av1"), "video codec (on the graphics card when it can)"),
    "bitrate": cli.Int(50, 5, 200, "video bit rate in Mbit/s when quality is custom"),
    "container": cli.Word("mkv", ("mkv", "mp4"), "file type of saved clips and recordings"),
    "cursor": cli.Bool(True, "show the mouse pointer in the video"),
    "desktop_audio": cli.Bool(True, "record the desktop sound (its own track)"),
    "mic": cli.Bool(True, "record the microphone (its own track)"),
    "separate_tracks": cli.Bool(False, "also keep desktop sound and microphone as tracks 2 and 3 (track 1 is "
                                       "always both mixed, so every player hears the voice)"),
    "mic_gain_db": cli.Int(0, 0, 20, "microphone boost in dB, in the overlay's own mix (the system level is untouched)"),
    "desktop_source": cli.Text("", "sound device for the desktop track ('' = what is playing now)"),
    "mic_source": cli.Text("", "microphone device ('' = the default input)"),
    "folder": cli.Text("", "folder of clips and recordings ('' = the Videos folder); a folder per game inside"),
    "replay_at_signin": cli.Bool(False, "turn the instant replay on at sign-in"),
    "replay_mode": cli.Word("game", ("game", "always"),
                            "game = the replay runs only while a game is in front or running (default); always"),
    "replay_mic": cli.Word("game", ("game", "always", "never"),
                           "microphone in the instant replay: game = only while a game runs (default), always, never"),
    "min_free_gb": cli.Int(2, 0, 100000, "recording stops when the disk has less free space (GB)"),
    "cleanup_days": cli.Int(0, 0, 3650, "clips older than this many days go to the Trash (0 = never)"),
    "mic_on_colour": cli.Custom("#4cd37a", _colour, "colour of MIC and its icon on the status sign while the "
                                "microphone is on", takes="#rrggbb"),
    "mic_off_colour": cli.Custom("#8a8a8a", _colour, "colour of MIC OFF and its icon (with a red slash) while it is "
                                 "off", takes="#rrggbb"),
    "dot": cli.Word("top-right", ("top-right", "top-left", "bottom-right", "bottom-left", "off"),
                    "status dot (red = recording, grey = instant replay on)"),
    "panel_corner": cli.Word("top", ("top", "left", "right"), "where the overlay panel opens"),
    "gpu_stats": cli.Bool(True, "graphics card numbers in the panel (read only while it is open)"),
    "fps_cap_last": cli.Int(0, 0, 1000, "last non-zero frame cap remembered for quick toggle (0 = monitor Hz - 3)"),
    "hotkeys_enabled": cli.Bool(False, "listen for global X11 hotkeys in the background (opt-in; off by default)"),
}

def _items(text):
    from . import hud
    return hud.parse_items(text)


def _hudcolour(text):
    return _colour(text)


KEYS.update({
    "hud_preset": cli.Word("pro", ("minimal", "pro", "detailed", "custom"),
                           "Performance overlay preset: minimal = FPS only; pro = FPS, average, 1 % / 0.1 % lows, frame "
                           "time + graph, graphics card and processor load / temperature, memory; detailed = all of pro "
                           "plus clocks, fan, session info and history graphs; custom = hud_items + the look keys"),
    "hud_items": cli.Custom("fps,avg,low1,low01,frametime,frame_graph,gpu_load,gpu_temp,gpu_power,vram,throttling,"
                            "cpu_load,cpu_temp,ram", _items,
                            "items of the custom Performance overlay (a comma list; `--hud-items` lists them)",
                            takes="item,item,..."),
    "hud_position": cli.Word("top-left", ("top-left", "top-center", "top-right", "bottom-left", "bottom-right"),
                             "where the Performance overlay sits on the game's picture"),
    "hud_offset_x": cli.Int(0, 0, 4000, "Performance overlay: pixels in from the side"),
    "hud_offset_y": cli.Int(0, 0, 4000, "Performance overlay: pixels in from the top / bottom"),
    "hud_scale": cli.Int(100, 50, 300, "Performance overlay size in % (custom preset)"),
    "hud_opacity": cli.Int(40, 0, 100, "Performance overlay background opacity in % (custom preset)"),
    "hud_layout": cli.Word("vertical", ("vertical", "horizontal"),
                           "Performance overlay as a table (vertical) or one line (horizontal) (custom preset)"),
    "hud_outline": cli.Bool(True, "outlined text in the Performance overlay (custom preset)"),
    "hud_labels": cli.Word("classic", ("classic", "accent", "plain"),
                           "label colours: classic = color-coded per row, accent = the NFUA accent, plain = the text "
                           "colour (custom preset)"),
    "hud_compact": cli.Bool(False, "tighter rows, short labels (custom preset)"),
    "hud_text_colour": cli.Custom("#f8fafc", _hudcolour, "colour of the numbers in the Performance overlay",
                                  takes="#rrggbb"),
    "hud_start": cli.Word("hidden", ("hidden", "shown"),
                          "Performance overlay at the game's start (the toggle key shows / hides it)"),
    "hud_sampling_ms": cli.Int(500, 100, 2000, "how often the FPS number updates (ms); the lows count every frame"),
})

for _a in HOTKEY_ACTIONS:
    KEYS["key_" + _a] = cli.Custom(HOTKEY_DEFAULTS[_a], _combo, "hotkey: " + HOTKEY_TEXTS[_a],
                                   takes="a key like Alt+F10 ('' = none)")


def path(environ=None):
    return os.path.join(paths.config_dir(SHORT, environ=environ), "settings.json")


QUALITY = {"low": 20, "balanced": 35, "high": 60}


def complete(data):
    """The values in force for a settings dict: defaults filled in, older keys carried over
    (replay_minutes -> replay_seconds), and the derived values the capture uses:
    `bitrate_now` (Mbit/s from the quality preset) and `replay_minutes` (a float)."""
    data = dict(data or {})
    if "replay_seconds" not in data and isinstance(data.get("replay_minutes"), (int, float)):
        data["replay_seconds"] = int(data["replay_minutes"] * 60)
    if "quality" not in data and "bitrate" in data:
        data["quality"] = "custom"                        # a file written before the presets keeps its bit rate
    s = cli.effective(KEYS, data)
    s["bitrate_now"] = QUALITY.get(s["quality"], s["bitrate"])
    s["replay_minutes"] = s["replay_seconds"] / 60.0
    return s


def load():
    """The settings now in force (defaults for missing or broken values)."""
    return complete(config.Config(path(), {}).data)


def mic_muted(env=None):
    """The microphone switch (Alt+F8): runtime state in its own file, not a setting, so a toggle
    never rewrites settings.json (the key helper reloads on every settings change)."""
    from nfua_common import paths
    try:
        with open(paths.state_dir("overlay", "mic-muted", environ=env)) as f:
            return f.read().strip() == "1"
    except OSError:
        return False


def set_mic_muted(muted, env=None):
    from nfua_common import paths
    try:
        p = paths.state_dir("overlay", create=True, environ=env)
        with open(os.path.join(p, "mic-muted"), "w") as f:
            f.write("1" if muted else "0")
    except OSError:
        pass


LOW_RAM_BYTES = 8 * 1024 * 1024 * 1024


def is_low_ram(env=None, ram_bytes=None):
    """True on machines with <= 8 GB total RAM (where Instant Replay defaults to OFF)."""
    from . import plan
    total = ram_bytes if ram_bytes is not None else plan.total_ram_bytes(env)
    return bool(total is not None and total <= LOW_RAM_BYTES)


def default_replay_at_signin(env=None, ram_bytes=None):
    """Default for replay_at_signin: always False (and explicitly OFF on <= 8 GB RAM)."""
    if is_low_ram(env, ram_bytes=ram_bytes):
        return False
    return bool(KEYS["replay_at_signin"].default)


def defaults(env=None, ram_bytes=None):
    d = {k: v.default for k, v in cli.settings_of(KEYS).items()}
    d["replay_at_signin"] = default_replay_at_signin(env, ram_bytes=ram_bytes)
    return d


def store():
    return config.Config(path(), {})


def videos_dir(env=None):
    env = os.environ if env is None else env
    home = env.get("HOME") or os.path.expanduser("~")
    try:
        r = subprocess.run(["xdg-user-dir", "VIDEOS"], capture_output=True, text=True, timeout=3,
                           env=dict(env))
        d = r.stdout.strip()
        if r.returncode == 0 and d and d.rstrip("/") != home.rstrip("/"):
            return d
    except (OSError, subprocess.SubprocessError):
        pass
    return os.path.join(home, "Videos")


def clips_root(s=None, env=None):
    s = load() if s is None else s
    return os.path.expanduser(s["folder"]) if s.get("folder") else videos_dir(env)


def apply_many(values):
    """Write settings the way `--set` does: through the daemon when it runs, else the file.
    (ok, reason)."""
    import json
    from nfua_common import instance
    from . import APP, gate
    why = gate.gate()
    if why:
        return False, why
    values = cli.parse_many(KEYS, values)
    r = instance.ask(instance.socket_path(APP), "SETMANY " + json.dumps(values), timeout=3)
    if r and r.startswith("ERR"):
        return False, r[4:]
    if not (r and r.startswith("OK")):
        config.merge_write(path(), values)
    from . import stats
    stats.sync(values)                                   # the Performance overlay's MangoHud block
    return True, ""
