"""Settings, CLI hook key table, and window geometry persistence for `nfua-terminal`."""
import os

from nfua_common import cli, config, paths, winstate
from nfua_terminal import APP, CFG_APP

KEYS = {
    "mode": cli.Word("easy", ("standard", "easy"),
                     "input mode: easy (smart Ctrl+C/V default) or standard (classic Linux)"),
    "theme": cli.Word("follow", ("follow", "dark", "light"),
                      "colour theme: follow shell, dark, or light"),
    "font_family": cli.Text("default", "monospace font family, or 'default' for system mono role"),
    "font_size": cli.Int(11, 6, 48, "terminal font size in points"),
    "scrollback_lines": cli.Int(10000, 100, 200000, "scrollback history lines"),
    "helper_bar": cli.Bool(False, "show the optional beginner helper toolbar when in Easy mode"),
    "suggestions": cli.Bool(True, "show local IDE-style command suggestions and inline ghost-text completion"),
    "easy_right_click_paste": cli.Bool(True, "in Easy mode, right-click pastes when nothing is selected"),
    "safe_paste_warn": cli.Bool(True, "in Easy mode, confirm multi-line or risky commands before pasting"),
    "cursor_shape": cli.Word("block", ("block", "ibeam", "underline"), "terminal cursor shape"),
    "cursor_blink": cli.Bool(True, "blink terminal cursor"),
    "audible_bell": cli.Bool(False, "play bell sound on BEL"),
    "confirm_close_running": cli.Bool(True, "warn before closing a tab with an active foreground command"),
}

DEFAULTS = {k: spec.default for k, spec in KEYS.items()}


def path():
    """Settings JSON file (`$NFUA_TERMINAL_CONFIG` or `~/.config/nfua/terminal/settings.json`)."""
    given = os.environ.get("NFUA_TERMINAL_CONFIG")
    if given:
        return given
    return os.path.join(paths.config_dir(CFG_APP), "settings.json")


def windows_path():
    """Window geometry JSON file (`~/.config/nfua/terminal/windows.json` or beside `$NFUA_TERMINAL_CONFIG`)."""
    given = os.environ.get("NFUA_TERMINAL_CONFIG")
    if given:
        stem = os.path.basename(given)
        stem = stem[:-5] if stem.endswith(".json") else stem
        return os.path.join(os.path.dirname(given), "%s.%s" % (stem or "settings", config.PLACES_FILE))
    return os.path.join(paths.config_dir(CFG_APP), config.PLACES_FILE)


def load():
    """Return effective settings dict (defaults merged with validated disk values)."""
    raw = config.read(path())
    out = {}
    for k, spec in KEYS.items():
        out[k] = spec.effective(raw.get(k)) if k in raw else spec.default
    return out


def save(changes):
    """Validate and atomically merge CHANGES into settings.json."""
    clean = {}
    for k, v in (changes or {}).items():
        if k not in KEYS:
            raise cli.Bad("unknown setting %r" % (k,))
        clean[k] = KEYS[k].parse(v)
    if clean:
        p = path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        config.merge_write(p, clean, replace_broken=clean)
    return load()


def load_window_geometry(screens, default=(920, 580), min_size=(420, 260)):
    """Return `(x, y, w, h, maximized)` fitted to SCREENS."""
    raw = config.read(windows_path()).get("main")
    parsed = winstate.parse(raw)
    fitted = winstate.fit(parsed, screens, min_size=min_size, default=default)
    if fitted is None:
        return None
    x, y, w, h = fitted
    return (x, y, w, h, bool(parsed and parsed.get("max", False)))


def save_window_geometry(x, y, w, h, maximized=False):
    """Persist window geometry cleanly without touching settings.json."""
    if w <= 0 or h <= 0:
        return
    p = windows_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    config.merge_write(p, {"main": winstate.pack(x, y, w, h, maximized=maximized)})
