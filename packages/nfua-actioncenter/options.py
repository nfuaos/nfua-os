"""Settings other programs may read and change, as a nfua_common.cli key table (no Qt; used by
run.py and the daemon).  Also the place of the library path lines and the socket path.

    run.py --status            JSON, FLAT: running, pid, visible, unseen, entries and every key
                               below at the top level (the Settings app reads this shape)
    run.py --get KEY           one value as JSON
    run.py --set KEY VALUE     (or KEY=VALUE, or K1=V1 K2=V2 all or nothing) checked here; a
                               running daemon applies it through the same code as its own menus
                               (socket SET / SETMANY), otherwise config.json gets that key only

The file keeps focus assist as "dnd" + "dnd_until"; public() is the outside view of it.
Nothing here accepts a path or a command.
"""

import os
import re
import sys
import time



def _library():
    """The library's folder: $NFUA_COMMON, else the nfua-common folder next to this app's folder,
    else Python's installed nfua_common package."""
    given = os.environ.get("NFUA_COMMON")
    if given:
        return given
    here = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    near = os.path.join(here, "nfua-common")
    return near if os.path.isdir(near) else None


_lib = _library()
if _lib and _lib not in sys.path:
    sys.path.insert(0, _lib)
import nfua_common  # noqa: E402
LIBRARY = "0.2.51"                              # needs nfua_common.airplane, UID-0 boundary, and lockwatch
nfua_common.require(1, LIBRARY)
from nfua_common import apps, cli, config, instance, paths  # noqa: E402

APP = "nfua-actioncenter"                       # socket, lock, unit, app name
_olds = [n for n in apps.names(APP) if n != APP]
OLD_APP = _olds[0] if _olds else None           # legacy name while transition table is present
DIRS = "actioncenter"                           # ~/.config/nfua/actioncenter, ~/.local/share/nfua/actioncenter
if os.environ.get("NFUA_AC_SERVER"):            # our own override name (tests, client.c) is kept
    os.environ[instance.env_name(APP, "SERVER")] = os.environ["NFUA_AC_SERVER"]
SOCK = instance.socket_path(APP)                # $XDG_RUNTIME_DIR/nfua-actioncenter-UID.sock
# a daemon of the legacy name still running (for one restart after the update): run.py asks it too
OLD_SOCK = None if (not OLD_APP or os.environ.get("NFUA_AC_SERVER")) else instance.socket_path(OLD_APP)


def moved_dir(kind, old_name):
    """~/.<kind base>/nfua/actioncenter, copied once from the legacy folder (paths.migrate); the legacy
    folder itself if the copy cannot be made (nothing is ever lost)."""
    if not old_name:
        return paths.app_dir(kind, DIRS)
    old = os.path.join(paths.base(kind), old_name)
    try:
        paths.migrate(DIRS, old, kind=kind)
        return paths.app_dir(kind, DIRS)
    except (OSError, RuntimeError, ValueError):
        return old


def config_path():
    return os.environ.get("NFUA_AC_CONFIG") or os.path.join(moved_dir("config", OLD_APP), "config.json")


# tile ids of tiles.ALL (tests check that both lists match)
TILE_IDS = ["settings", "network", "wifi", "airplane", "battery_saver", "dnd", "snip", "compositor", "ventilation",
            "mic", "screen_off", "clipboard", "bluetooth", "connect", "nightlight", "brightness", "taskmgr", "search"]
DEFAULT_TILES = ["settings", "network", "wifi", "airplane", "battery_saver", "dnd", "snip", "mic",
                 "screen_off", "clipboard", "bluetooth", "connect", "nightlight"]


def _list(value):
    """A list given as itself, as JSON text or as comma separated words."""
    if not isinstance(value, list):
        import json
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            value = [p.strip() for p in str(value).split(",") if p.strip()]
    if not isinstance(value, list):
        raise ValueError("expected a list")
    return value


def _sources(value):
    v = _list(value)
    out, seen = [], set()
    for item in v:
        if isinstance(item, str):
            item = [item, item]
        if (not isinstance(item, (list, tuple)) or len(item) != 2
                or not all(isinstance(x, str) for x in item)):
            raise ValueError("each item must be a key or [key, name]")
        k, n = item[0].strip(), item[1].strip() or item[0].strip()
        if not k or len(k) > 200 or len(n) > 200 or re.search(r"[\x00-\x1f]", k + n):
            raise ValueError(f"bad app key {item[0]!r}")
        if k not in seen:
            seen.add(k)
            out.append([k, n])
    return out


def _tiles(value):
    v = _list(value)
    if not all(isinstance(x, str) for x in v):
        raise ValueError("expected a list of tile ids")
    bad = [x for x in v if x not in TILE_IDS]
    if bad:
        raise ValueError(f"unknown tile {bad[0]!r} (known: {', '.join(TILE_IDS)})")
    if len(set(v)) != len(v):
        raise ValueError("a tile is listed twice")
    return v


def _focus(value, now=None):
    if isinstance(value, dict):                 # the stored form (public view of dnd + dnd_until)
        return {"on": bool(value.get("on")), "until": float(value.get("until") or 0) if value.get("on") else 0}
    now = time.time() if now is None else now
    t = str(value).strip().lower()
    if t in cli.FALSE:
        return {"on": False, "until": 0}
    if t in cli.TRUE:
        return {"on": True, "until": 0}
    m = re.fullmatch(r"\+(\d{1,4})", t)
    if m and 0 < int(m.group(1)) <= 1440:
        return {"on": True, "until": float(int(now) + 60 * int(m.group(1)))}
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", t)
    if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
        lt = time.localtime(now)
        until = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, int(m.group(1)), int(m.group(2)), 0, 0, 0, -1))
        if until <= now:
            until = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + 1, int(m.group(1)), int(m.group(2)), 0, 0, 0, -1))
        return {"on": True, "until": float(until)}
    if re.fullmatch(r"\d{9,11}(\.\d+)?", t):
        u = float(t)
        if now < u <= now + 7 * 86400:
            return {"on": True, "until": u}
        raise ValueError("the time must be in the next 7 days")
    raise ValueError("expected off, on, +MINUTES (1-1440), HH:MM or a unix time")


KEYS = {
    "toast_ms": cli.Int(0, 1000, 60000, "time a toast stays on screen in ms: 0 (= 5000) or 1000-60000", also=(0,)),
    "keep_low_urgency": cli.Bool(True, "keep low-urgency notifications in the history"),
    "toasts_over_fullscreen": cli.Bool(False, "show toasts over a full-screen window"),
    "low_urgency_toasts": cli.Bool(False, "show toasts for low-urgency notifications"),
    "tray_icon": cli.Bool(False, "own tray icon (the taskbar button already shows the count)"),
    "tiles": cli.Custom(DEFAULT_TILES, _tiles, "pinned quick actions in order",
                        takes="tile ids: a,b,c or a JSON list"),
    "muted": cli.Custom([], _sources, "turned-off apps", takes="app keys or [key, name]: a,b or a JSON list"),
    "quiet": cli.Custom([], _sources, "apps delivered quietly (history, no toast)",
                        takes="app keys or [key, name]: a,b or a JSON list"),
    "focus_assist": cli.Custom({"on": False, "until": 0}, _focus, "focus assist",
                               takes="off | on | +MINUTES | HH:MM | a unix time"),
    # look (presets: NFUA Studio)
    "panel_width": cli.Int(396, 320, 640, "width of the panel in px (logical)"),
    "tile_columns": cli.Int(4, 3, 5, "quick action tiles per row"),
    "tile_height": cli.Int(58, 44, 84, "height of a quick action tile in px (logical)"),
    "accent_tiles": cli.Bool(True, "lit quick actions in the accent colour (off: a lighter grey)"),
    "toast_corner": cli.Word("auto", ("auto", "bottom-right", "top-right", "bottom-left", "top-left"),
                             "where toasts appear (auto: the corner nearest the taskbar's clock)"),
}
LOOK_KEYS = ("panel_width", "tile_columns", "tile_height", "accent_tiles", "toast_corner")


def public(s):
    """The outside view of the daemon's (or the file's) settings dict: focus assist from
    dnd + dnd_until, unknown tile ids left out."""
    out = {k: s[k] for k in KEYS if k in s and k not in ("focus_assist", "tiles")}
    on = bool(s.get("dnd"))
    out["focus_assist"] = {"on": on, "until": float(s.get("dnd_until") or 0) if on else 0}
    if s.get("tiles"):
        out["tiles"] = [i for i in s["tiles"] if i in TILE_IDS]
    return out


def stored(values):
    """{key: value} in the file's form (focus_assist -> dnd + dnd_until)."""
    out = {}
    for k, v in values.items():
        if k == "focus_assist":
            out["dnd"], out["dnd_until"] = v["on"], v["until"]
        else:
            out[k] = v
    return out


def flat(st):
    """The library's status ({..., "settings": {...}}) in our flat shape (the Settings app reads
    the keys at the top level), with the "settings" object kept as well (NFUA Studio presets)."""
    st = dict(st)
    s = st.get("settings") or {}
    st.update(s)
    st["settings"] = s
    return st


def hooks(args):
    """--status / --get / --set; None when none of them is in args."""
    if not cli.wants_hook(args):
        return None
    path = config_path()
    view = lambda: public(config.read(path))          # noqa: E731
    if next(a for a in args if a in cli.HOOKS) == "--status":
        import json
        st = cli.status(KEYS, SOCK, view, stopped=lambda: {"visible": False})
        print(json.dumps(flat(st), indent=1, ensure_ascii=False))
        return cli.OK
    return cli.run_hooks(args, APP, KEYS, SOCK, view,
                         write=lambda key, value: config.merge_write(path, stored({key: value}), replace_broken=True),
                         write_many=lambda values: config.merge_write(path, stored(values), replace_broken=True))
