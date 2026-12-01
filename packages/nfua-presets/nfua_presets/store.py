"""The presets (settings.json) and the state (state.json: the active preset, the saved snapshot).

settings.json  ~/.config/nfua/presets/settings.json
  {"presets": [{"id", "name", "colour", "icon", "restore": bool, "show_text": bool (default true:
                false = the wheel shows the icon only), "icon_file": path | null (a picture the user
                picked; drawn instead of the icon slot while it can be read),
                "settings": {"gamemode": true|false|null, "fps_cap": 0|N|"auto"|null,
                             "vsync": true|false|null, "gpu_watts": N|null, "power_plan": name|null,
                             "gamemode_cpu": "auto"|"manual"|"off"|null, "compositor": true|false|null,
                             "window_effects": true|{...}|null (beauty.py)}}],
   "osd": true, "theme": "follow", "colour_max_fps": "#ff374b", ...}
  null (or a missing key) = left as is. 2 to 6 presets. A preset with "restore" puts back what
  was there before the first preset (the snapshot) and sets nothing else.
state.json     ~/.local/state/nfua/presets/state.json
  {"active": id|null, "active_name": name|null, "active_colour": "#rrggbb"|null, "applied_at": t,
   "snapshot": {...} | null, "last": {...result}}
  active_colour = the active preset's wheel colour lifted for a glow on the dark taskbar (same hue,
  brighter: glow_colour()); null for a preset that puts the settings back (Normal) and when no
  preset is active. The taskbar reads "active" + "active_colour" for the Start logo glow. The file
  is always replaced atomically (temp file + fsync + rename).
"""
import colorsys
import copy
import json
import os
import re
import time

from nfua_common import config, paths
from nfua_presets import ID, fence
from nfua_presets.levers import SETTINGS, beauty

MIN_PRESETS, MAX_PRESETS = 2, 6
_BEAUTY_VISIBLE = bool(beauty and getattr(beauty, "BETA1_VISIBLE", True))
ICONS = ("presets.maxfps", "presets.smooth", "presets.normal", "presets.custom") + \
    (("presets.beauty",) if _BEAUTY_VISIBLE else ())

# the fixed Beta 1 sectors: top-left, top-right, bottom (zero-compositor path)
DEFAULTS = [
    {"id": "max-fps", "name": "Max FPS", "colour": "#ff374b", "icon": "presets.maxfps", "restore": False,
     "settings": {"compositor": False, "gamemode": None, "fps_cap": 0, "vsync": False, "gpu_watts": None,
                  "power_plan": "performance"}},
    {"id": "smooth", "name": "Max smoothness", "colour": "#a855f7", "icon": "presets.smooth", "restore": False,
     "settings": {"compositor": False, "gamemode": None, "fps_cap": "auto", "vsync": True, "gpu_watts": None,
                  "power_plan": None}},
    {"id": "normal", "name": "Normal", "colour": "#ffffff", "icon": "presets.normal", "restore": True,
     "settings": {}},
] + ([beauty.PRESET] if _BEAUTY_VISIBLE else [])
PLACES = ("max-fps", "smooth", "normal", "beauty") if _BEAUTY_VISIBLE else ("max-fps", "smooth", "normal")
# legacy built-in settings (before Game Mode was decoupled from default presets)
_LEGACY_DEFAULT_SETTINGS = {}
for _d in DEFAULTS:
    if _d["id"] in ("max-fps", "smooth"):
        _st = {k: _d["settings"].get(k) for k in SETTINGS}
        _st["gamemode"] = True
        _LEGACY_DEFAULT_SETTINGS[_d["id"]] = _st
# settings keys for the colours of the fixed presets (empty = the default above)
COLOUR_KEYS = {"colour_max_fps": "max-fps", "colour_smooth": "smooth", "colour_normal": "normal"}
if _BEAUTY_VISIBLE:
    COLOUR_KEYS["colour_beauty"] = "beauty"
DROPPED = ("window_effects",)                            # settings of a removed part: dropped at load


def settings_path():
    return paths.config_dir(ID, "settings.json")


def state_path():
    return paths.state_dir(ID, "state.json")


def _colour(v):
    return v if isinstance(v, str) and re.match(r"^#[0-9a-fA-F]{6}$", v) else None


GLOW_MIN_L = 0.68          # lightness floor of the glow (HLS) so it reads on the dark bar


def glow_colour(preset):
    """The Start logo glow colour for PRESET: its wheel colour, same hue, lifted to read as a glow
    on the dark taskbar (lightness at least GLOW_MIN_L, a quarter of the way to white). None for a
    preset that puts the settings back (Normal) or without a valid colour."""
    if not preset or preset.get("restore"):
        return None
    c = _colour(preset.get("colour"))
    if not c:
        return None
    r, g, b = (int(c[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    l = max(GLOW_MIN_L, l + (1 - l) * 0.25)
    return "#%02x%02x%02x" % tuple(round(x * 255) for x in colorsys.hls_to_rgb(h, min(l, 1.0), s))


def check_value(setting, v):
    """The value as stored, or raise ValueError."""
    if v is None:
        return None
    if setting == "gamemode_cpu":
        if v in ("auto", "manual", "off"):
            return v
        raise ValueError("gamemode_cpu: auto, manual, off or null")
    if beauty and setting == beauty.SETTING:
        return beauty.check(v)
    if setting in ("gamemode", "vsync", "compositor"):
        if isinstance(v, bool):
            return v
        raise ValueError("%s: true, false or null" % setting)
    if setting == "fps_cap":
        if v == "auto":
            return v
        if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 1000:
            return v
        raise ValueError("fps_cap: 0 (no cap), 1 to 1000, \"auto\" or null")
    if setting == "gpu_watts":
        if isinstance(v, int) and not isinstance(v, bool) and 30 <= v <= 1000:
            return v
        raise ValueError("gpu_watts: 30 to 1000 or null")
    if setting == "power_plan":
        if isinstance(v, str) and re.match(r"^[a-z][a-z0-9-]{0,31}$", v):
            return v
        raise ValueError("power_plan: a plan name or null")
    raise ValueError("unknown setting %s" % setting)


def check_presets(items):
    """A cleaned copy of a preset list, or raise ValueError (2 to 6, unique ids and names)."""
    if not isinstance(items, list) or not MIN_PRESETS <= len(items) <= MAX_PRESETS:
        raise ValueError("between %d and %d presets" % (MIN_PRESETS, MAX_PRESETS))
    out, ids, names = [], set(), set()
    for i, p in enumerate(items):
        if not isinstance(p, dict):
            raise ValueError("preset %d is not an object" % (i + 1))
        name = str(p.get("name") or "").strip()
        if not name or len(name) > 32:
            raise ValueError("preset %d: a name of 1 to 32 characters" % (i + 1))
        pid = str(p.get("id") or "").strip() or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "p%d" % i
        if pid in ids:
            pid = "%s-%d" % (pid, i + 1)
        if name.lower() in names:
            raise ValueError("two presets are called %s" % name)
        ids.add(pid)
        names.add(name.lower())
        st = {}
        for k, v in (p.get("settings") or {}).items():
            if k in DROPPED and k not in SETTINGS:
                continue
            if k not in SETTINGS:
                raise ValueError("preset %s: unknown setting %s" % (name, k))
            st[k] = check_value(k, v)
        icon = p.get("icon") if p.get("icon") in ICONS else "presets.custom"
        icon_file = p.get("icon_file")
        if icon_file is not None and not (isinstance(icon_file, str) and icon_file.strip()
                                          and len(icon_file) <= 4096 and "\0" not in icon_file):
            raise ValueError("preset %s: icon_file must be a path or null" % name)
        out.append({"id": pid, "name": name, "colour": _colour(p.get("colour")) or "#6b6b6b", "icon": icon,
                    "icon_file": icon_file.strip() if icon_file else None,
                    "show_text": p.get("show_text") is not False,
                    "restore": bool(p.get("restore")), "settings": {k: st.get(k) for k in SETTINGS}})
    return out


def filter_visible(items):
    """In Beta 1, hide legacy Max beauty from visible wheel presets while keeping compatibility."""
    if _BEAUTY_VISIBLE:
        return list(items)
    kept = [p for p in items if p.get("id") != "beauty"]
    return kept if len(kept) >= MIN_PRESETS else check_presets(copy.deepcopy(DEFAULTS))


def load():
    """(presets, error): the file's presets when valid, else the defaults and the reason. The
    colour keys (colour_max_fps, ...) give the fixed presets their colours."""
    data = config.read(settings_path())
    data = data if isinstance(data, dict) else {}
    items = data.get("presets")
    err = None
    if items is None:
        out = check_presets(copy.deepcopy(DEFAULTS))
    else:
        try:
            out = filter_visible(check_presets(items))
        except ValueError as e:
            out, err = check_presets(copy.deepcopy(DEFAULTS)), str(e)
    if err is None and not data.get("gamemode_decoupled"):
        for p in out:
            legacy = _LEGACY_DEFAULT_SETTINGS.get(p["id"])
            if legacy is not None and not p.get("restore") and p["settings"] == legacy:
                p["settings"]["gamemode"] = None
    for key, pid in COLOUR_KEYS.items():
        c = _colour(data.get(key))
        if c:
            for p in out:
                if p["id"] == pid:
                    p["colour"] = c.lower()
    return out, err


def wheel_order(items):
    """The presets around the wheel from the top, clockwise. When the fixed presets are
    exactly the list, they keep their places whatever the list order."""
    ids = [p["id"] for p in items]
    for places in (PLACES, ("max-fps", "smooth", "normal", "beauty")):
        if len(items) == len(places) and sorted(ids) == sorted(places):
            return sorted(items, key=lambda p: places.index(p["id"]))
    return list(items)


def colour_key(pid):
    """The settings key holding the colour of fixed preset PID, or None."""
    return next((k for k, v in COLOUR_KEYS.items() if v == pid), None)


def save(items):
    """Save the list; a fixed preset's colour goes to its colour key too (so the key and the
    editor never disagree)."""
    clean = check_presets(items)
    p = settings_path()
    fence.check_path(p)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    data = {"presets": clean, "gamemode_decoupled": True}
    for pr in clean:
        k = colour_key(pr["id"])
        if k:
            data[k] = pr["colour"]
    config.merge_write(p, data, replace_broken=True)
    return clean


def find(items, name):
    """A preset by id, name (any case) or number 1..n."""
    n = (name or "").strip().lower()
    for i, p in enumerate(items):
        if n in (p["id"].lower(), p["name"].lower(), str(i + 1)):
            return p
    return None


def read_state():
    try:
        with open(state_path(), encoding="utf-8") as f:
            st = json.load(f)
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(st):
    p = state_path()
    fence.check_path(p)
    os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    st = dict(st, written_at=time.time())
    st.setdefault("active_colour", None)          # the taskbar's contract: always present
    config.atomic_write(p, st)
    return st


def prune_dead_sessions(st, proc_root="/proc"):
    """Remove persisted game sessions whose PID is no longer alive in PROC_ROOT."""
    sessions = dict(st.get("active_sessions") or {})
    if not sessions:
        return sessions, False
    changed = False
    for sid in list(sessions):
        entry = sessions.get(sid)
        pid = entry.get("pid") if isinstance(entry, dict) else None
        try:
            p = int(pid)
        except (TypeError, ValueError):
            p = 0
        if p <= 0 or (proc_root and not os.path.isdir(os.path.join(proc_root, str(p)))):
            sessions.pop(sid, None)
            changed = True
    return sessions, changed


def acquire_session(session_id, pid, preset_id=None, proc_root="/proc"):
    """Record an active game session PID atomically (persisted ref-count across concurrent games)."""
    sid = str(session_id or "").strip()
    if not sid:
        raise ValueError("session_id required")
    p = int(pid)
    if p <= 0:
        raise ValueError("positive pid required")
    st = read_state()
    sessions, _ = prune_dead_sessions(st, proc_root=proc_root)
    if not proc_root or os.path.isdir(os.path.join(proc_root, str(p))):
        sessions[sid] = {"pid": p, "preset": preset_id, "at": time.time()}
    st["active_sessions"] = sessions
    write_state(st)
    return sessions


def release_session(session_id, proc_root="/proc"):
    """Remove SESSION_ID and prune any dead PIDs; return remaining live sessions dict."""
    sid = str(session_id or "").strip()
    st = read_state()
    sessions, _ = prune_dead_sessions(st, proc_root=proc_root)
    if sid in sessions:
        sessions.pop(sid, None)
    st["active_sessions"] = sessions
    write_state(st)
    return sessions
