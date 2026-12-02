"""Settings of the desktop: defaults, loading, saving.

The user's file (~/.config/nfua/desktop/config.json) only needs the keys that differ from
DEFAULTS; nested groups are merged key by key.  The desktop watches the file: saving it applies
at once, and a broken file falls back to the defaults (the error shows in the log and in
`nfua-desktop --status`).  Icon positions live in their own file (positions.json), because they
are written often.

Folders (rebrand phase 4): any legacy config folder (from nfua_common.apps) is copied once,
whole, to ~/.config/nfua/desktop the first time (nfua_common paths.migrate; the legacy folder
stays as it was, install.py retires it); the log is ~/.cache/nfua/desktop/desktop.log.
"""
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import wire                                     # noqa: E402  (finds nfua_common)
wire.setup()

HOME = os.path.expanduser("~")
OLD_NAME = wire.OLD_APP            # legacy folder name when a transition table is present


def _env(name):
    return wire.env(name)


def config_dir():
    """`$NFUA_DESKTOP_CONFIG_DIR` (or legacy prefix), else ~/.config/nfua/desktop, copied once
    from the legacy folder when present.  Where the copy cannot be made (a test harness that reads
    the real home refuses it) and only the legacy folder exists, it is used."""
    o = _env("CONFIG_DIR")
    if o:
        return o
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config")
    old = os.path.join(base, OLD_NAME) if OLD_NAME else None
    new = os.path.join(base, "nfua", "desktop")
    try:
        from nfua_common import paths
        new = paths.config_dir("desktop")
        if old:
            paths.migrate("desktop", old)
    except Exception:
        pass
    return old if (old and not os.path.isdir(new) and os.path.isdir(old)) else new


CONFIG_DIR = config_dir()
CONFIG = os.path.join(CONFIG_DIR, "config.json")
POSITIONS = os.path.join(CONFIG_DIR, "positions.json")
CACHE_DIR = os.environ.get("XDG_CACHE_HOME") or os.path.join(HOME, ".cache")
LOG = _env("LOG") or os.path.join(CACHE_DIR, "nfua", "desktop", "desktop.log")


def command(argv):
    """ARGV with its first word as a path: a bare app name (nfua-settings) is found through
    nfua_common.apps (its new command, else its old one), at the time it is used; "~" expands."""
    if not argv:
        return argv
    first = argv[0]
    if "/" not in first:
        try:
            import wire                                 # noqa: F401  (the library path lines)
            from nfua_common import apps
            found = apps.command(first)
        except Exception:
            found = None
        first = found or os.path.join(HOME, ".local", "bin", first)
    return [os.path.expanduser(first)] + list(argv[1:])

DEFAULTS = {
    # The folder whose files are shown.  "" = the XDG Desktop folder (~/Desktop).
    "desktop_dir": "",
    # Alt+C / View > Show desktop icons.
    "show_icons": True,
    # Icon size in logical px (1 logical px = 2 screen px at 200 %).
    # 32 = Small icons, 48 = Medium icons, 96 = Large icons.  Ctrl+wheel steps through SIZES.
    "icon_size": 48,
    # View > Auto arrange icons / Align icons to grid.
    "auto_arrange": False,
    "align_to_grid": True,
    # Last "Sort by": name | size | type | date, and descending.
    "sort": ["name", False],
    # Built-in icons (Personalize > Desktop icon settings).
    "special": {"pc": True, "home": True, "trash": True, "network": False},
    # Own names for built-in icons (F2 on one), e.g. {"pc": "My PC"}.
    "special_names": {},
    # A launcher file in the Desktop folder that does the same as a built-in icon (the Explorer's
    # "This PC" launcher, an old trash link) is not shown a second time.
    "hide_duplicates": True,
    # Wallpaper.  image "" = solid colour (not set in config.json: DEFAULT_PICTURE below while it is
    # installed, see defaults()).  style: fill | fit | stretch | center | tile | span.
    # mode: "" (picture when image is set, else colour) | picture | color | slideshow.
    # slideshow: folder of pictures (subfolders too), minutes per picture 1-1440, random order;
    # the pictures use "style".  Settings > Personalisation > Background writes these.
    "wallpaper": {"image": "", "style": "fill", "color": "#000000", "mode": "",
                  "slideshow": {"folder": "", "interval_min": 30, "shuffle": False}},
    # The last pictures used (Personalize shows them under "Choose your picture").
    "wallpaper_history": [],
    # Slow ambient wallpaper hue shift: off | slow (~5 min) | medium (~2 min) | fast (~1 min).
    "wallpaper_hue_shift": "off",
    # Icon names: font ("" = the shell's interface font role, nfua_common.fonts "ui"; a family
    # name picks that family), size in points (9.375 pt = 25 screen px at 200 %), smooth = antialiased
    # like patched xfdesktop labels, shadow = soft drop shadow, lines = most lines
    # of an unselected name (a selected one shows in full), line_height in logical px.
    # letter_spacing: extra px between letters (0 = the font's own).
    "label": {"font": "", "size_pt": 9.375, "smooth": True, "shadow": True, "lines": 2,
              "line_height": 16, "letter_spacing": 0},
    # Grid cell per icon size: [cell width, cell height, icon top inside the cell] in logical px.
    # 48 gives a 152 x 202 screen px cell at 200 % (icon 7 px down).
    "grid": {"32": [76, 85, 3.5], "48": [76, 101, 3.5], "64": [92, 117, 3.5], "96": [124, 149, 3.5],
             "128": [156, 181, 3.5], "256": [284, 309, 3.5]},
    # Free space kept at the left / top screen edge, logical px (0 = flush to edge).
    "margin": [0, 0],
    # What a close request from the window manager starts (Alt+F4 while the desktop is active):
    # the classic shutdown box, which belongs to the taskbar. [] = Alt+F4 does nothing.
    # The desktop itself never closes on it.
    "close_command": ["nfua-taskbar", "--shutdown-dialog"],      # a bare name: config.command finds it
    # Properties of the This PC icon (its menu, Alt+Enter): the System page, which is the
    # Settings app's. Missing or [] = the Explorer's own choice (xfce4-about).
    "system_command": ["nfua-settings", "--system"],
    # Open with one click instead of two (single-click to open an item).
    "single_click": False,
    # Thumbnails for pictures / videos, and a picture of the contents on folder icons.
    # null = follow the Explorer's own switch (its "folder_previews").
    "thumbnails": True,
    "folder_previews": None,
    # Small arrow on links and launchers.
    "shortcut_arrow": True,
    # Middle click on empty desktop: "" nothing, or a command (through /bin/sh). Default: the
    # Performance Presets wheel (nfua-presets, in NFUA OS's base set; its user installer writes the
    # same). A config.json that names the key keeps its own value.
    "middle_click": "nfua-presets --wheel",
    # What "Display settings" runs: "" = Settings' Display page (nfua-settings --page display),
    # else this command (through /bin/sh).
    "display_settings": "",
    # Dropped text (a selection dragged from a browser or editor) becomes a text file.
    "drop_text": True,
}
SIZES = [32, 48, 64, 96, 128, 256]

# The distro's default picture (package nfua-backgrounds, a Recommends of nfua-desktop). A user whose
# config.json names no wallpaper.image gets it while the file is there; without the file the default
# stays what it always was (the black colour). `NFUA_DESKTOP_DEFAULT_PICTURE` points elsewhere (tests).
DEFAULT_PICTURE = "/usr/share/backgrounds/nfua/nfua-crimson-chevron-4k.jpg"

# Launchers the first start of a fresh account puts on its Desktop (NFUA OS: App Installer), found
# by id in the menu folders ($XDG_DATA_HOME, then $XDG_DATA_DIRS: applications/<id>); a missing one
# is left out. Done once per account (FIRST_START_STATE), never again after the user deletes one.
FIRST_START_SHORTCUTS = ["nfua-install.desktop"]
FIRST_START_STATE = os.path.join(CONFIG_DIR, "first-start.json")


def default_picture():
    p = _env("DEFAULT_PICTURE")
    return DEFAULT_PICTURE if p is None else p


def defaults():
    """DEFAULTS with the distro picture filled in when it is installed (a copy)."""
    d = copy.deepcopy(DEFAULTS)
    pic = default_picture()
    if pic and os.path.isfile(pic):
        d["wallpaper"]["image"] = pic
    return d


def merged(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merged(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _valid(cfg):
    """Type checks strict enough that a typo can't crash the desktop."""
    d = DEFAULTS
    for k, v in d.items():
        if v is None:
            continue
        if isinstance(v, bool):
            ok = isinstance(cfg.get(k), bool)
        elif isinstance(v, (int, float)):
            ok = isinstance(cfg.get(k), (int, float)) and not isinstance(cfg.get(k), bool)
        else:
            ok = isinstance(cfg.get(k), type(v))
        if not ok:
            raise ValueError("%s: expected %s" % (k, type(v).__name__))
    if cfg["wallpaper"].get("style") not in ("fill", "fit", "stretch", "center", "tile", "span"):
        raise ValueError("wallpaper.style: fill, fit, stretch, center, tile or span")
    if cfg["wallpaper"].get("mode") not in ("", "picture", "color", "slideshow"):
        raise ValueError("wallpaper.mode: \"\", picture, color or slideshow")
    if cfg.get("wallpaper_hue_shift") not in ("off", "slow", "medium", "fast"):
        raise ValueError("wallpaper_hue_shift: off, slow, medium or fast")
    ss = cfg["wallpaper"].get("slideshow")
    if not (isinstance(ss, dict) and isinstance(ss.get("folder"), str) and isinstance(ss.get("shuffle"), bool)
            and isinstance(ss.get("interval_min"), int) and not isinstance(ss.get("interval_min"), bool)
            and 1 <= ss["interval_min"] <= 1440):
        raise ValueError("wallpaper.slideshow: folder text, interval_min 1-1440, shuffle true/false")
    if "pictures" in ss:
        pics = ss["pictures"]
        if not (isinstance(pics, list) and len(pics) <= 5000 and all(isinstance(p, str) for p in pics)):
            raise ValueError("wallpaper.slideshow.pictures: list of picture paths")
    if "source" in ss and ss["source"] not in ("", "folder", "pictures"):
        raise ValueError("wallpaper.slideshow.source: \"\", folder or pictures")
    if not (8 <= float(cfg["icon_size"]) <= 512):
        raise ValueError("icon_size: 8 to 512")
    if len(cfg["sort"]) != 2 or cfg["sort"][0] not in ("name", "size", "type", "date"):
        raise ValueError("sort: [name|size|type|date, true|false]")
    for k, g in cfg["grid"].items():
        if not (isinstance(g, list) and len(g) == 3 and all(isinstance(n, (int, float)) for n in g)
                and g[0] >= 16 and g[1] >= 16):
            raise ValueError("grid.%s: [cell width, cell height, icon top]" % k)
    if not (isinstance(cfg["margin"], list) and len(cfg["margin"]) == 2):
        raise ValueError("margin: [left, top]")
    lab = cfg["label"]
    if not (4 <= float(lab.get("size_pt", 0)) <= 40 and 1 <= int(lab.get("lines", 0)) <= 6
            and 6 <= float(lab.get("line_height", 0)) <= 80):
        raise ValueError("label: size_pt 4-40, lines 1-6, line_height 6-80")
    return cfg


def read_user():
    """The user's own keys ({} when there is no file).  Raises on a broken file."""
    try:
        with open(CONFIG, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError("config.json must hold one { } object")
    return data


def load():
    """-> (settings, error text or None).  Never raises."""
    try:
        return _valid(merged(defaults(), read_user())), None
    except (OSError, ValueError) as e:
        return defaults(), "%s: %s" % (CONFIG, e)


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def _read_or_set_aside():
    """The user's keys for a change; a broken file is put aside as config.json.broken (never
    silently overwritten) and the change starts from no keys."""
    try:
        return read_user()
    except (OSError, ValueError):
        try:
            os.replace(CONFIG, CONFIG + ".broken")
        except OSError:
            pass
        return {}


def set_keys(changes):
    """Change keys in the user's file (nested groups merged), keeping everything else in it.
    A broken file is put aside as config.json.broken, never silently overwritten."""
    user = merged(_read_or_set_aside(), changes)
    write_json(CONFIG, user)
    return user


def set_top(key, value):
    """Set one top-level key of the user's file to exactly `value` (not merged: a name taken out
    of a group stays out), keeping everything else.  A broken file is put aside like set_keys."""
    user = _read_or_set_aside()
    user[key] = value
    write_json(CONFIG, user)
    return user


def grid_for(cfg, size):
    """[cell w, cell h, icon top] for an icon size; sizes without an entry get one worked out
    from the 48 px cell (the cell grows with the icon)."""
    g = cfg["grid"].get(str(int(size)))
    if g:
        return [float(g[0]), float(g[1]), float(g[2])]
    base = cfg["grid"].get("48") or DEFAULTS["grid"]["48"]
    grow = float(size) - 48
    return [max(float(base[0]) + max(grow, 0), 24.0), max(float(base[1]) + grow, 24.0), float(base[2])]
