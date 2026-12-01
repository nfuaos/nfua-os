"""Shared fullscreen-window and Game Mode active detection (toolkit-neutral, zero subprocesses).

    from nfua_common import gameactive
    if gameactive.is_game_in_front():
        ...

Combines:
  1. `is_game_mode_active()`: reads `nfua-gamemode`'s runtime state file
     (`$XDG_RUNTIME_DIR/nfua/gamemode/state.json`), handling missing or corrupt files cleanly.
  2. `active_window_fullscreen()`: queries `_NET_ACTIVE_WINDOW` over a persistent `x11.XWins`
     connection (ctypes `libX11` + `libXrandr`, zero subprocesses) for `_NET_WM_STATE_FULLSCREEN`
     or whole-monitor / >=99% RandR monitor coverage, ignoring desktop/dock/panel windows.
  3. `is_game_in_front()` / `is_active()`: returns True when either signal is active, with an
     optional TTL cache (`max_age=0.25` by default) so frequent callers avoid spamming X requests.
"""

import json
import os
import threading
import time

from nfua_common import paths, x11

DEFAULT_MAX_AGE = 0.25
DEFAULT_EXCLUDE_CLASSES = ("nfua-desktop", "xfdesktop", "nfua-taskbar", "xfce4-panel")
_MAX_STATE_BYTES = 1 << 20
_CACHE_LIMIT = 32

_cache_lock = threading.Lock()
_state_cache = {}   # path -> ((dev, ino, mtime_ns, size), bool)
_active_cache = {}  # (disp_key, state_key, excl_key) -> (monotonic_ts, bool)


def gamemode_state_path(environ=None, state_file=None):
    """Return the path to `nfua-gamemode`'s state file, or None when runtime dir is unavailable."""
    if state_file is not None:
        return state_file or None
    if not paths.base("runtime", environ):
        return None
    return paths.runtime_dir("gamemode", "state.json", environ=environ)


def _parse_gamemode_state(data):
    if not isinstance(data, dict):
        return False
    if "active" in data and data["active"] is not None:
        return bool(data["active"])
    if "on" in data and data["on"] is not None:
        return bool(data["on"])
    since = data.get("since")
    return isinstance(since, (int, float)) and not isinstance(since, bool) and since > 0


def is_game_mode_active(environ=None, state_file=None):
    """Return True when `nfua-gamemode`'s state file indicates Game Mode is active."""
    path = gamemode_state_path(environ=environ, state_file=state_file)
    if not path:
        return False
    try:
        st = os.stat(path)
    except OSError:
        with _cache_lock:
            _state_cache.pop(path, None)
        return False
    sig = (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size)
    with _cache_lock:
        cached = _state_cache.get(path)
        if cached is not None and cached[0] == sig:
            return cached[1]
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            raw = f.read(_MAX_STATE_BYTES)
        data = json.loads(raw) if raw.strip() else None
        active = _parse_gamemode_state(data)
    except (OSError, ValueError, TypeError):
        active = False
    with _cache_lock:
        if len(_state_cache) >= _CACHE_LIMIT:
            _state_cache.clear()
        _state_cache[path] = (sig, active)
    return active


def _normalized_excludes(exclude_classes):
    src = DEFAULT_EXCLUDE_CLASSES if exclude_classes is None else exclude_classes
    return frozenset(str(c).strip().lower() for c in src if c and str(c).strip())


def _covers_monitor(wx, wy, ww, wh, mx, my, mw, mh):
    if mw <= 0 or mh <= 0 or ww <= 0 or wh <= 0:
        return False
    if wx <= mx and wy <= my and (wx + ww) >= (mx + mw) and (wy + wh) >= (my + mh):
        return True
    ix1 = max(wx, mx)
    iy1 = max(wy, my)
    ix2 = min(wx + ww, mx + mw)
    iy2 = min(wy + wh, my + mh)
    if ix2 <= ix1 or iy2 <= iy1:
        return False
    return (ix2 - ix1) * (iy2 - iy1) * 100 >= mw * mh * 99


def active_window_fullscreen(display=None, exclude_classes=None):
    """Return True when `_NET_ACTIVE_WINDOW` is fullscreen or covers a RandR monitor."""
    xw = x11.cached_wins(display)
    if xw is None or not xw.ok:
        return False
    wid = xw.active_window()
    if not wid or wid < x11.MIN_CLIENT_XID:
        return False
    wtypes = xw.cardinals(wid, "_NET_WM_WINDOW_TYPE")
    if wtypes:
        desktop_atom = xw.atom("_NET_WM_WINDOW_TYPE_DESKTOP")
        dock_atom = xw.atom("_NET_WM_WINDOW_TYPE_DOCK")
        if desktop_atom in wtypes or dock_atom in wtypes:
            return False
    excl = _normalized_excludes(exclude_classes)
    if excl:
        res_name, res_class = xw.wm_class(wid)
        if res_name.lower() in excl or res_class.lower() in excl:
            return False
    geom = xw.window_geometry(wid)
    if geom is None:
        return False
    wx, wy, ww, wh, viewable = geom
    if not viewable or ww <= 0 or wh <= 0:
        return False
    states = xw.cardinals(wid, "_NET_WM_STATE")
    if states and xw.atom("_NET_WM_STATE_FULLSCREEN") in states:
        return True
    for mx, my, mw, mh in xw.monitors():
        if _covers_monitor(wx, wy, ww, wh, mx, my, mw, mh):
            return True
    return False


def is_game_in_front(display=None, environ=None, state_file=None, exclude_classes=None,
                     max_age=DEFAULT_MAX_AGE):
    """Return True when Game Mode is active OR the active window is fullscreen."""
    disp_key = x11.default_display() if display is None else display
    state_key = gamemode_state_path(environ=environ, state_file=state_file)
    excl_key = None if exclude_classes is None else tuple(sorted(_normalized_excludes(exclude_classes)))
    cache_key = (disp_key, state_key, excl_key)
    ttl = 0.0 if max_age is None else max(0.0, float(max_age))
    if ttl > 0.0:
        now = time.monotonic()
        with _cache_lock:
            hit = _active_cache.get(cache_key)
            if hit is not None and (now - hit[0]) < ttl:
                return hit[1]
    active = bool(
        is_game_mode_active(environ=environ, state_file=state_file)
        or active_window_fullscreen(display=display, exclude_classes=exclude_classes)
    )
    if ttl > 0.0:
        now = time.monotonic()
        with _cache_lock:
            if len(_active_cache) >= _CACHE_LIMIT:
                _active_cache.clear()
            _active_cache[cache_key] = (now, active)
    return active


def is_active(display=None, environ=None, state_file=None, exclude_classes=None,
              max_age=DEFAULT_MAX_AGE):
    """Alias for `is_game_in_front(...)`."""
    return is_game_in_front(
        display=display,
        environ=environ,
        state_file=state_file,
        exclude_classes=exclude_classes,
        max_age=max_age,
    )


def clear_cache():
    """Clear cached Game Mode state and TTL results."""
    with _cache_lock:
        _state_cache.clear()
        _active_cache.clear()


def close():
    """Clear caches and close cached X11 connections."""
    clear_cache()
    x11.close_cached_wins()
