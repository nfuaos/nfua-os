"""The key overlay without Qt: settings, the game / full-screen guard, held keys, the socket.

The overlay is opt-in: no key starts it until the user binds one (shell action `key-overlay` =
`nfua-keybinder --overlay`). It never takes input: no focus, no grab, clicks and keys pass
through; held keys are READ with XQueryKeymap. It refuses to show (and hides) when the active
window is full screen or a game, so it never covers a full-screen game."""
import ctypes
import json
import os

from . import lib  # noqa: F401
from . import combo, store
from nfua_common import instance, x11

APP = "nfua-keybinder-overlay"
DEFAULTS = {"mode": "toggle", "idle_s": 30}
MODES = ("toggle", "hold")
GAME_CLASSES = ("steam_app_", "cs2", "gamescope")


def settings_file():
    return os.path.join(store.folder(), "overlay.json")


def settings():
    d = dict(DEFAULTS)
    try:
        with open(settings_file(), encoding="utf-8") as f:
            got = json.load(f)
        if got.get("mode") in MODES:
            d["mode"] = got["mode"]
        if isinstance(got.get("idle_s"), int) and 3 <= got["idle_s"] <= 600:
            d["idle_s"] = got["idle_s"]
    except (OSError, ValueError, AttributeError):
        pass
    return d


def save_settings(d):
    from . import gate
    ok, why = gate.writes_allowed()
    if not ok:
        raise PermissionError(why)
    clean = {"mode": d.get("mode") if d.get("mode") in MODES else DEFAULTS["mode"],
             "idle_s": int(d.get("idle_s", DEFAULTS["idle_s"]))}
    clean["idle_s"] = max(3, min(600, clean["idle_s"]))
    os.makedirs(store.folder(), exist_ok=True)
    with open(settings_file() + ".tmp", "w", encoding="utf-8") as f:
        json.dump(clean, f, indent=1)
    os.replace(settings_file() + ".tmp", settings_file())
    return clean


def socket_path():
    return instance.socket_path(APP, per_display=True)


def _environ_of(pid):
    try:
        with open("/proc/%d/environ" % pid, "rb") as f:
            return dict(e.split(b"=", 1) for e in f.read().split(b"\0") if b"=" in e)
    except (OSError, ValueError):
        return {}


def guard_reason(display=None):
    """Why the overlay must not show now (None = it may): the active window is full screen, or it
    is a game (a game launcher's game id / Wine prefix in its process, or a game window class)."""
    with x11.Display(display) as d:
        if not d.ok:
            return None
        act = d.cardinals(d.root, "_NET_ACTIVE_WINDOW")
        win = act[0] if act else 0
        if not win:
            return None
        if d.atom("_NET_WM_STATE_FULLSCREEN") in d.cardinals(win, "_NET_WM_STATE"):
            return "a full-screen window is active"
        cls = d.text(win, "WM_CLASS").replace("\0", " ").lower()
        if any(g in cls for g in GAME_CLASSES):
            return "a game window is active (%s)" % cls.strip()
        pid = d.cardinals(win, "_NET_WM_PID")
        if pid:
            env = _environ_of(pid[0])
            sg = env.get(b"SteamGameId", b"0").strip()
            if sg and sg != b"0":
                return "a game is active (a game id in its process)"
            if env.get(b"WINEPREFIX"):
                return "a Wine program is active"
    return None


class Keys:
    """Held keys, read (never grabbed) with XQueryKeymap on one open connection."""

    def __init__(self, display=None):
        self.x = ctypes.CDLL("libX11.so.6")
        self.x.XOpenDisplay.restype = ctypes.c_void_p
        self.x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self.x.XQueryKeymap.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        self.x.XCloseDisplay.argtypes = [ctypes.c_void_p]
        name = display or os.environ.get("DISPLAY") or ""
        self.d = self.x.XOpenDisplay(name.encode()) if name else None

    def held(self):
        """Set of keycodes held now (empty without a display)."""
        if not self.d:
            return set()
        buf = ctypes.create_string_buffer(32)
        self.x.XQueryKeymap(self.d, buf)
        out = set()
        for i, byte in enumerate(buf.raw):
            for bit in range(8):
                if byte & (1 << bit):
                    out.add(i * 8 + bit)
        return out

    def close(self):
        if self.d:
            self.x.XCloseDisplay(self.d)
            self.d = None


MOD_KEYS = {"ctrl": ("LCTL", "RCTL"), "shift": ("LFSH", "RTSH"), "alt": ("LALT", "RALT"), "super": ("LWIN", "RWIN")}


def layer_of(held, keymap):
    """The modifier layer of the held keycodes."""
    if not keymap:
        return frozenset()
    out = set()
    for m, names in MOD_KEYS.items():
        if any(keymap.codes.get(n) in held for n in names):
            out.add(m)
    return frozenset(out)


def bound_keys(result):
    """Combinations that start the overlay now (for the settings dialog)."""
    return [b.combo for b in result.active() if b.action.get("shell") == "key-overlay"]


def layer_text(layer):
    return combo.layer_name(layer) if layer else "no modifier"
