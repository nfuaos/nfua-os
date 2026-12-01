"""Files, settings and the published state (standard library + nfua_common's neutral parts).

  settings  ~/.config/nfua/clock/settings.json          (cli keys below; --get / --set)
  state     ~/.local/state/nfua/clock/clock.json         (timers, stopwatch, focus, alarms: survives
                                                         a restart and a sign-out)
  published $XDG_RUNTIME_DIR/nfua/clock/state.json       (for the taskbar's Start logo; the format
                                                         is in the notes, `publish()` below)
"""
import json
import os

from nfua_common import cli, config, paths

from . import APP, SHORT, durations, engine

PUBLISH_VERSION = 1
DEFAULT_PRESETS = [60, 180, 300, 600, 1500]
MAX_PRESETS = 12


def _presets(value):
    if isinstance(value, str):
        items = [x for x in value.replace(";", ",").split(",") if x.strip()]
    elif isinstance(value, list):
        items = value
    else:
        raise ValueError("a list of lengths, e.g. 1m,3m,5m,10m,25m")
    out = []
    for x in items:
        s = durations.parse(x)
        if s not in out:
            out.append(s)
    if len(out) > MAX_PRESETS:
        raise ValueError("at most %d presets" % MAX_PRESETS)
    return sorted(out)


def _sound(value):
    t = str(value).strip()
    if t.lower() == "off":
        return "off"
    if not t or len(t) > 200 or any(ord(c) < 32 for c in t):
        raise ValueError("a sound name of the sound theme (e.g. alarm-clock-elapsed), a file, or off")
    return t


KEYS = {
    "theme": cli.Word("follow", ("follow", "light", "dark"), "look: follow the apps setting, or pinned light / dark"),
    "presets": cli.Custom(list(DEFAULT_PRESETS), _presets, "preset buttons of the Timer tab (lengths)",
                          takes="lengths, comma separated: 1m,3m,5m,10m,25m"),
    "sound": cli.Custom("alarm-clock-elapsed", _sound, "sound at the end: a name of the sound theme, a file, or off",
                        takes="sound name, file or off"),
    "sound_repeat": cli.Int(3, 1, 20, "how many times the end sound plays (until dismissed)"),
    "notify": cli.Bool(True, "a notification at the end of a timer, focus phase or alarm"),
    "snooze_minutes": cli.Int(5, 1, 60, "length of Snooze"),
    "focus_minutes": cli.Int(25, 1, 180, "length of a focus round"),
    "short_break_minutes": cli.Int(5, 1, 60, "length of a short break"),
    "long_break_minutes": cli.Int(15, 1, 120, "length of a long break"),
    "rounds_before_long": cli.Int(4, 1, 12, "focus rounds before a long break"),
    "focus_auto_start": cli.Bool(False, "start the next focus phase on its own"),
    "focus_dnd": cli.Bool(False, "Do not disturb (the Notification Center's focus assist) while focusing"),
    "logo_progress": cli.Bool(True, "show the running timer on the Start logo"),
}


def settings_path():
    return paths.config_dir(SHORT, "settings.json")


def state_path():
    return paths.state_dir(SHORT, "clock.json")


def publish_path():
    return paths.runtime_dir(SHORT, "state.json")


def settings():
    """Effective settings (defaults + file, bad values = defaults)."""
    return cli.effective(KEYS, config.cached(settings_path()))


def _has_state(d):
    if not isinstance(d, dict):
        return False
    sw = d.get("stopwatch") or {}
    fc = d.get("focus") or {}
    today = fc.get("today") or {}
    return bool(d.get("timers") or d.get("alarms")
                or sw.get("running") or sw.get("base") or sw.get("laps")
                or fc.get("phase", "idle") != "idle" or today.get("count"))


def load_state():
    p = state_path()
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            return d
        err = True
    except FileNotFoundError:
        d, err = None, False
    except (OSError, ValueError, UnicodeDecodeError):
        d, err = None, True
    if err:
        broken = p + ".broken"
        if not os.path.exists(broken):
            try:
                os.replace(p, broken)
            except OSError:
                pass
    good, gerr = config.read_checked(p + ".lastgood")
    if not gerr and good:
        return good
    return {}


def save_state(eng):
    p = state_path()
    d = eng.to_dict()
    os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    config.atomic_write(p, d)
    if _has_state(d):
        config.atomic_write(p + ".lastgood", d)


def publish_dict(eng, logo=True, now=None):
    now = eng.now() if now is None else now
    # a running item carries its end time, a paused one its time left: nothing in the file
    # changes while time passes, so the file is written only when something really changed
    items = [dict(i, left=i["left"] if i["paused"] else None) for i in eng.live_items(now)]
    return {"version": PUBLISH_VERSION, "app": APP, "updated": now, "show_on_logo": bool(logo),
            "active": items[0] if items else None, "items": items,
            "ringing": [{"kind": "timer", "id": t["id"], "label": t["label"], "done_at": t["done_at"]}
                        for t in eng.ringing(now)],
            "stopwatch": {k: eng.stopwatch[k] for k in ("running", "started_at", "base")}}


def publish(eng, logo=True):
    """Write the state for the Start logo (only when it changed; never on a tick)."""
    try:
        p = paths.runtime_dir(SHORT, create=True)
    except RuntimeError:
        return None
    path = os.path.join(p, "state.json")
    d = publish_dict(eng, logo)
    old = config.read(path)
    if old and {k: v for k, v in old.items() if k != "updated"} == {k: v for k, v in d.items() if k != "updated"}:
        return path
    config.atomic_write(path, d)
    return path


def make_engine(clock=None):
    return engine.Engine(clock=clock, options=settings, data=load_state())
