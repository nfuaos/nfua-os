"""Per-game choices of the Game Library (its own file; nothing of Steam's or of a game is written).

  ~/.config/nfua/games/profiles.json   {"format": 1, "games": {"<game id>": {field: value}}}

Only fields that differ from the default are stored. "default" everywhere means: the Game
Library leaves that part alone (Game Mode, Performance Presets and the NFUA Overlay keep what
they have).
"""
import os
import re

from nfua_common import config, paths

from . import SHORT

FORMAT = 1
CHOICES = {
    "game_mode": ("default", "on", "off"),
    "cpu_mode": ("default", "auto", "manual", "off"),
    "hud": ("default", "off", "minimal", "pro", "detailed", "custom"),
    "steam_option": ("default", "on", "off"),
    "wow64": ("auto", "on", "off"),
}
DEFAULTS = {"game_mode": "default", "cpu_mode": "default", "hud": "default", "fps_cap": 0, "preset": "",
            "restore_after": True, "cover": "", "favourite": False, "hidden": False, "env": "",
            "steam_option": "default", "wow64": "auto"}
FPS_MAX = 1000
WORDS = {
    "game_mode": "Game Mode while this game runs: default (leave it), on, off",
    "cpu_mode": "Game Mode CPUs for this game: default (leave it), auto, manual, off",
    "hud": "Performance overlay for this game: default (leave it), off (MangoHud not loaded), minimal, pro, detailed, custom",
    "fps_cap": "frame cap for this game in FPS (0 = none from the Game Library)",
    "preset": "Performance Presets preset applied before the game starts (empty = none)",
    "restore_after": "after the game quits: put back what was changed for it (Normal preset, overlay, CPUs)",
    "cover": "a picture file used as this game's cover (empty = Steam's or the folder's)",
    "favourite": "shown under Favourites",
    "hidden": "left out of the library (shown under Hidden)",
    "env": "extra environment for this game's start: NAME=value NAME2=value (games started by the Game Library)",
    "steam_option": "Steam games: write the Game Library's launch option into Steam for this game: default (the "
                    "all-games setting decides), on, off",
    "wow64": "32-bit games in Proton: run in Proton's 64-bit mode so the overlay works: auto (when needed), on, off",
}
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def path():
    return os.path.join(paths.config_dir(SHORT), "profiles.json")


def _all():
    data = config.read(path()) or {}
    games = data.get("games") if isinstance(data, dict) else None
    return games if isinstance(games, dict) else {}


def get(game_id):
    """The full profile of one game (defaults filled in)."""
    out = dict(DEFAULTS)
    stored = _all().get(game_id)
    if isinstance(stored, dict):
        for k, v in stored.items():
            if k in DEFAULTS:
                try:
                    out[k] = check(k, v)
                except ValueError:
                    pass
    return out


def all_profiles():
    return {gid: get(gid) for gid in _all()}


def parse_env(text):
    """[(name, value)] from "A=1 B=two"; ValueError on a bad item."""
    import shlex
    out = []
    try:
        items = shlex.split(text or "")
    except ValueError as e:
        raise ValueError("environment: %s" % e)
    for it in items:
        name, eq, val = it.partition("=")
        if not eq or not ENV_NAME.match(name):
            raise ValueError("environment: %r is not NAME=value" % it)
        out.append((name, val))
    return out


def check(key, value):
    """The value in its stored form, or ValueError."""
    if key not in DEFAULTS:
        raise ValueError("unknown field %s (one of %s)" % (key, ", ".join(DEFAULTS)))
    if key in CHOICES:
        v = str(value).strip().lower()
        if v not in CHOICES[key]:
            raise ValueError("%s: one of %s" % (key, ", ".join(CHOICES[key])))
        return v
    if key == "fps_cap":
        if isinstance(value, bool):
            raise ValueError("fps_cap: a number 0..%d" % FPS_MAX)
        v = str(value).strip().lower()
        if v in ("", "off", "none", "default"):
            return 0
        try:
            n = int(v)
        except ValueError:
            raise ValueError("fps_cap: a number 0..%d (0 = none)" % FPS_MAX)
        if not (0 <= n <= FPS_MAX) or 0 < n < 10:
            raise ValueError("fps_cap: 10..%d, or 0 for none" % FPS_MAX)
        return n
    if key in ("restore_after", "favourite", "hidden"):
        if isinstance(value, bool):
            return value
        v = str(value).strip().lower()
        if v in ("1", "true", "yes", "on"):
            return True
        if v in ("0", "false", "no", "off"):
            return False
        raise ValueError("%s: true or false" % key)
    if key == "preset":
        v = str(value).strip()
        if len(v) > 80 or any(ord(c) < 32 for c in v):
            raise ValueError("preset: a preset name or id of Performance Presets")
        return v
    if key == "cover":
        v = str(value).strip()
        if v and not os.path.isabs(v):
            raise ValueError("cover: an absolute path to a picture, or empty")
        return v
    if key == "env":
        v = str(value).strip()
        parse_env(v)
        return v
    raise ValueError(key)


def set_fields(game_id, changes):
    """Validate all, then write all (or nothing). Returns the new full profile."""
    if not game_id or len(game_id) > 200:
        raise ValueError("a game id")
    clean = {k: check(k, v) for k, v in changes.items()}
    games = _all()
    cur = dict(games.get(game_id) or {})
    for k, v in clean.items():
        if v == DEFAULTS[k]:
            cur.pop(k, None)
        else:
            cur[k] = v
    if cur:
        games[game_id] = cur
    else:
        games.pop(game_id, None)
    config.atomic_write(path(), {"format": FORMAT, "games": games})
    return get(game_id)
