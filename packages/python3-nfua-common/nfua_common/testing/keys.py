"""Real key presses for tests on the harness's hidden screen (XTest through ctypes).

The ONE key sender for every suite. Not `xdotool key`: the house rules forbid it, on the
harness's Xvfb it presses Alt_L together with every function key (F11 arrives as Alt+F11),
and `xdotool key --window` sends a synthetic event that can land in the next window.

    from nfua_common.testing import keys
    keys.target(int(win.winId()))        # every press first waits until this window is active
    keys.press("F11")                    # one key, exactly as a keyboard sends it
    keys.press("alt+d")                  # modifiers down, key, modifiers up
    keys.press("ctrl+shift+Escape")
    keys.hold("alt"); ...; keys.release("alt")        # or:  with keys.held("alt"): ...
    keys.type_text("Hello, world 123")   # characters, Shift and layout group as needed
    keys.layouts("us,ua"); keys.group(1) # the session's two layouts, Ukrainian active
    keys.press("alt+d")                  # the D KEY (named by the first layout): types "в" now
    keys.down("ctrl"); keys.up("ctrl")   # bare events for timing tests: no window wait, no pause
The mouse, with the same guard: `nfua_common.testing.mouse` (move, click, drag, scroll).

Bash (inside `nfua_hidden`):   nfua_key press alt+d      nfua_key --window 0x1a00007 press F11
    nfua_key type 'some text'   nfua_key hold alt   nfua_key release alt
    nfua_key layouts us,ua      nfua_key group 1     nfua_key --title Notepad press ctrl+s

Key names: X keysym names (`F11`, `Escape`, `Return`, `Tab`, `Menu`, `Left`, `a`, `A`, `1`,
`minus`, `Print`...) or a single character; short forms alt ctrl shift super win esc enter
del ins pgup pgdn space bksp. A key is found by POSITION: `d` is the key that types d in the
FIRST layout, whatever group is active (a real keyboard has no other way). `type_text` goes
by character instead.

Safety, checked before every connection: the display must be the one this harness session
started (`$NFUA_HIDDEN_DISPLAY`), must not be `:0`, and the X server behind it must be an Xvfb
process. Anything else raises `keys.Refused`: nothing is pressed on a real desktop, ever.

Model: nfua-photoviewer/tests/xkeys.py (XTest by ctypes, the Alt_L finding),
nfua-devmgr/tests/keys_test.py (layouts us,ua, XkbLockGroup, keys by position, the focus
race), nfua-run/tests/gui_keys.py.
"""

import contextlib
import ctypes
import ctypes.util
import os
import socket
import struct
import subprocess
import sys
import time
from nfua_common import legacy

ALIASES = {"alt": "Alt_L", "ctrl": "Control_L", "control": "Control_L", "shift": "Shift_L", "super": "Super_L",
           "win": "Super_L", "meta": "Meta_L", "altgr": "ISO_Level3_Shift", "esc": "Escape", "enter": "Return",
           "return": "Return", "del": "Delete", "ins": "Insert", "pgup": "Prior", "pgdn": "Next",
           "pageup": "Prior", "pagedown": "Next", "space": "space", "bksp": "BackSpace", "backspace": "BackSpace",
           "tab": "Tab", "menu": "Menu", "up": "Up", "down": "Down", "left": "Left", "right": "Right",
           "home": "Home", "end": "End", "print": "Print", "pause": "Pause", "capslock": "Caps_Lock"}
USE_CORE_KBD = 0x100
STEP = 0.03                 # seconds a key stays down, and between keys
_state = {"target": 0, "dpy": None, "name": None}


class Refused(RuntimeError):
    """The display is not this harness session's own hidden screen."""


# ------------------------------------------------------------------------------ the guard
def _server_comm(display):
    """Name of the process that serves the display's socket, '' when it cannot be told."""
    try:
        n = int(display.rpartition(":")[2].split(".")[0])
    except ValueError:
        return ""
    for address in ("/tmp/.X11-unix/X%d" % n, "\0/tmp/.X11-unix/X%d" % n):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(2)
                s.connect(address)
                pid = struct.unpack("3i", s.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[0]
            with open("/proc/%d/comm" % pid) as f:
                return f.read().strip()
        except (OSError, ValueError):
            continue
    return ""


def check_display(display=None, env=None):
    """The display keys may be pressed on, or `Refused` with the reason."""
    e = os.environ if env is None else env
    display = e.get("DISPLAY", "") if display is None else display
    own = legacy.getenv("NFUA_HIDDEN_DISPLAY", "", e)
    if not display.startswith(":") or display.split(".")[0] in (":", ":0"):
        raise Refused("keys: refusing display %r: never the real desktop" % display)
    if not own or display.split(".")[0] != own.split(".")[0]:
        raise Refused("keys: refusing display %r: not this harness session's own screen "
                      "($NFUA_HIDDEN_DISPLAY=%r); run the test through nfua_hidden" % (display, own))
    comm = _server_comm(display)
    if comm != "Xvfb":
        raise Refused("keys: refusing display %r: its X server is %r, not Xvfb" % (display, comm or "unknown"))
    return display


# ------------------------------------------------------------------------------ X
def _libs():
    if "x" not in _state:
        x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        xt = ctypes.CDLL(ctypes.util.find_library("Xtst") or "libXtst.so.6")
        P, UL, I, UI = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_uint
        x.XOpenDisplay.restype = P
        x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x.XCloseDisplay.argtypes = [P]
        x.XSync.argtypes = [P, I]
        x.XStringToKeysym.restype = UL
        x.XStringToKeysym.argtypes = [ctypes.c_char_p]
        x.XkbKeycodeToKeysym.restype = UL
        x.XkbKeycodeToKeysym.argtypes = [P, ctypes.c_ubyte, I, I]
        x.XDisplayKeycodes.argtypes = [P, ctypes.POINTER(I), ctypes.POINTER(I)]
        x.XkbLockGroup.argtypes = [P, UI, UI]
        x.XkbGetState.argtypes = [P, UI, P]
        xt.XTestFakeKeyEvent.argtypes = [P, UI, I, UL]
        xt.XTestFakeButtonEvent.argtypes = [P, UI, I, UL]
        xt.XTestFakeMotionEvent.argtypes = [P, I, I, I, UL]
        x.XQueryPointer.argtypes = [P, UL, ctypes.POINTER(UL), ctypes.POINTER(UL), ctypes.POINTER(I), ctypes.POINTER(I),
                                    ctypes.POINTER(I), ctypes.POINTER(I), ctypes.POINTER(UI)]
        x.XDefaultRootWindow.restype = UL
        x.XDefaultRootWindow.argtypes = [P]
        _state["x"], _state["xt"] = x, xt
    return _state["x"], _state["xt"]


def _dpy():
    """The connection, opened after the guard passed; one per display name."""
    name = check_display()
    if _state["dpy"] is None or _state["name"] != name:
        close()
        x, _xt = _libs()
        d = x.XOpenDisplay(name.encode())
        if not d:
            raise RuntimeError("keys: cannot open display %s" % name)
        _state.update(dpy=d, name=name, table=None)
    return _state["dpy"]


def close():
    """Drop the connection (keys still held stay held on the server: release them first)."""
    if _state["dpy"] is not None:
        _libs()[0].XCloseDisplay(_state["dpy"])
    _state.update(dpy=None, name=None, table=None)


def _table():
    """keysym -> [(group, level, keycode)] for groups 0..3, levels 0..1."""
    if _state.get("table") is None:
        x, _xt = _libs()
        d = _dpy()
        lo, hi = ctypes.c_int(), ctypes.c_int()
        x.XDisplayKeycodes(d, ctypes.byref(lo), ctypes.byref(hi))
        table = {}
        for group in range(4):
            for level in range(2):
                for kc in range(lo.value, hi.value + 1):
                    ks = x.XkbKeycodeToKeysym(d, kc, group, level)
                    if ks:
                        table.setdefault(ks, []).append((group, level, kc))
        _state["table"] = table
    return _state["table"]


def _chars():
    """character -> [(group, level, keycode)]: what each key TYPES (the X server names
    Cyrillic and other letters by its own key symbols, not by their Unicode numbers)."""
    if _state.get("chars") is None or _state.get("chars_of") is not _table():
        xkb = ctypes.CDLL(ctypes.util.find_library("xkbcommon") or "libxkbcommon.so.0")
        xkb.xkb_keysym_to_utf32.restype = ctypes.c_uint32
        xkb.xkb_keysym_to_utf32.argtypes = [ctypes.c_uint32]
        chars = {}
        for ks, places in _table().items():
            cp = xkb.xkb_keysym_to_utf32(ks & 0xFFFFFFFF)
            if cp >= 0x20 and cp != 0x7f:
                chars.setdefault(chr(cp), []).extend(places)
        _state.update(chars=chars, chars_of=_table())
    return _state["chars"]


def _keysym(name):
    name = ALIASES.get(name.lower(), name) if len(name) > 1 else name
    if len(name) == 1:
        cp = ord(name)
        return cp if cp < 0x100 else 0x01000000 + cp
    ks = _libs()[0].XStringToKeysym(name.encode())
    if not ks:
        raise KeyError("keys: unknown key name %r" % name)
    return ks


def _position(name):
    """(keycode, needs_shift) of the key NAMED `name`: looked up in the first layout, then in
    the others (a key that exists only in the second layout)."""
    places = _chars().get(name) if len(name) == 1 else None
    places = places or _table().get(_keysym(name))
    if not places:
        raise KeyError("keys: no key for %r in the layouts of this screen" % name)
    group, level, kc = min(places)
    return kc, level == 1


def _fake(keycode, down):
    x, xt = _libs()
    xt.XTestFakeKeyEvent(_dpy(), keycode, 1 if down else 0, 0)
    x.XSync(_dpy(), 0)


# ------------------------------------------------------------------------------ the target window
def target(window=0):
    """Every later press / type_text first waits until this window (X id; 0 = no check) is the
    active one. Qt: `keys.target(int(win.winId()))`."""
    _state["target"] = int(window or 0)


def active_window():
    from nfua_common import x11
    return x11.active_window(check_display())


def wait_active(window=None, seconds=3.0):
    """Wait until `window` (default: the target) is the active window. RuntimeError when it is
    not within `seconds`: a key pressed now would go to another window. No window given and no
    target set: nothing is checked."""
    window = _state["target"] if window is None else int(window)
    if not window:
        return True
    end = time.monotonic() + seconds
    while True:
        now = active_window()
        if now == window:
            return True
        if time.monotonic() >= end:
            raise RuntimeError("keys: window 0x%x is not active (active: 0x%x): nothing pressed" % (window, now))
        time.sleep(0.02)


def find_window(title, seconds=3.0):
    """X id of the first managed window whose title contains `title` (for the bash form)."""
    from nfua_common import x11
    end = time.monotonic() + seconds
    while True:
        with x11.Display(check_display()) as d:
            for w in (d.cardinals(d.root, "_NET_CLIENT_LIST") if d.ok else []):
                if title in (d.text(w, "_NET_WM_NAME") or d.text(w, "WM_NAME") or ""):
                    return w
        if time.monotonic() >= end:
            raise RuntimeError("keys: no window with %r in its title" % title)
        time.sleep(0.05)


# ------------------------------------------------------------------------------ pressing
def _split(combo):
    parts = [p for p in (combo.split("+") if len(combo) > 1 else [combo]) if p] or ["plus"]
    if combo.endswith("+") and len(combo) > 1:
        parts.append("plus")
    return parts


def press(combo, window=None, step=STEP):
    """One key or a combination: "F11", "alt+d", "ctrl+shift+Escape", "A" (Shift is added for
    a key's upper level). Waits for the target window first (see `target`)."""
    wait_active(window)
    codes = []
    for name in _split(combo):
        kc, shift = _position(name)
        if shift and not any(c == _position("Shift_L")[0] for c in codes):
            codes.append(_position("Shift_L")[0])
        codes.append(kc)
    for kc in codes:
        _fake(kc, True)
        time.sleep(step / 3)
    time.sleep(step)
    for kc in reversed(codes):
        _fake(kc, False)
    time.sleep(step)


def hold(name, window=None, settle=STEP):
    """Press a key and leave it down (a modifier, normally): `keys.hold("alt")`. Afterwards it
    pauses `settle` seconds (30 ms) so the app has seen the key; a latency test passes
    `settle=0` (or uses `down` / `up`) so the pause is not in its measurement."""
    wait_active(window)
    _fake(_position(name)[0], True)
    if settle:
        time.sleep(settle)


def release(name, settle=STEP):
    """Let go of a key held with `hold` (no window check: a held key must always come up)."""
    _fake(_position(name)[0], False)
    if settle:
        time.sleep(settle)


def down(name):
    """The bare key-down event: no wait for the target window, no pause. For timing tests."""
    _fake(_position(name)[0], True)


def up(name):
    """The bare key-up event, as `down`."""
    _fake(_position(name)[0], False)


@contextlib.contextmanager
def held(*names):
    """`with keys.held("alt"): keys.press("Tab")`: released also when the block fails."""
    done = []
    try:
        for n in names:
            hold(n)
            done.append(n)
        yield
    finally:
        for n in reversed(done):
            release(n)


def type_text(text, window=None, step=STEP):
    """Type characters. Each is found in the active layout group first, then in the others
    (the group is switched for it and put back); Shift is added where needed. A Cyrillic
    character on a screen without a Cyrillic layout adds "ua" behind the layouts it has (a fresh
    hidden screen has "us" only), so `layouts("us,ua")` first is no longer needed. KeyError for
    a character no layout of this screen has."""
    wait_active(window)
    start = group()
    now = start
    shift_kc = _position("Shift_L")[0]
    try:
        for ch in text:
            places = _table().get(_keysym({"\n": "Return", "\t": "Tab"}[ch])) if ch in "\n\t" else _chars().get(ch)
            if not places and "\u0400" <= ch <= "\u04ff" and _add_layout("ua"):
                now = group()                            # the layout was added on demand (0.1.11)
                places = _chars().get(ch)
            if not places:
                raise KeyError("keys: no key types %r in the layouts of this screen" % ch)
            g, level, kc = min(places, key=lambda p: (p[0] != now, p))
            if g != now and ch not in "\n\t ":
                now = group(g)
            if level:
                _fake(shift_kc, True)
            _fake(kc, True)
            time.sleep(step / 2)
            _fake(kc, False)
            if level:
                _fake(shift_kc, False)
            time.sleep(step / 2)
    finally:
        if now != start:
            group(start)


# ------------------------------------------------------------------------------ layouts
def layouts(names="us,ua", options=""):
    """Give the hidden screen keyboard layouts (setxkbmap on ITS display only), first one
    active. The real session has us,ua. Returns True when setxkbmap succeeded."""
    name = check_display()
    r = subprocess.run(["setxkbmap", "-display", name, "-layout", names, "-option", options],
                       capture_output=True, text=True, timeout=20)
    _state["table"] = None
    if r.returncode == 0:
        _dpy()
        _libs()[0].XSync(_state["dpy"], 0)
        group(0)
    return r.returncode == 0


def current_layouts():
    """The layout names of the hidden screen, as setxkbmap reports them (["us", "ua"])."""
    name = check_display()
    try:
        r = subprocess.run(["setxkbmap", "-display", name, "-query"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return []
    for line in r.stdout.splitlines():
        if line.startswith("layout:"):
            return [x for x in line.split(":", 1)[1].strip().split(",") if x]
    return []


def _add_layout(name):
    """Add one layout behind the ones the screen has (their group numbers stay). False when it
    is there already or setxkbmap failed."""
    have = current_layouts()
    if name in have or len(have) >= 4:
        return False
    return layouts(",".join(have + [name]))


def group(n=None):
    """The active layout group (0 = first layout); `group(1)` switches to the second. Returns
    the group now active."""
    x, _xt = _libs()
    d = _dpy()
    if n is not None:
        x.XkbLockGroup(d, USE_CORE_KBD, int(n))
        x.XSync(d, 0)
        time.sleep(STEP)
    st = (ctypes.c_ubyte * 32)()
    x.XkbGetState(d, USE_CORE_KBD, st)
    return st[0]


# ------------------------------------------------------------------------------ bash form
def main(argv):
    usage = ("usage: nfua_key [--window ID | --title TEXT] press COMBO... | type TEXT | hold KEY... | "
             "release KEY... | down KEY | up KEY | layouts NAMES | group N | active")
    window = None
    try:
        while argv[:1] and argv[0] in ("--window", "--title"):
            if len(argv) < 2:
                raise ValueError
            window = int(argv[1], 0) if argv[0] == "--window" else find_window(argv[1])
            argv = argv[2:]
        if not argv:
            raise ValueError
        op, rest = argv[0], argv[1:]
        if op == "press" and rest:
            for combo in rest:
                press(combo, window)
        elif op == "type" and len(rest) == 1:
            type_text(rest[0], window)
        elif op == "hold" and rest:
            for k in rest:
                hold(k, window)
        elif op == "release" and rest:
            for k in rest:
                release(k)
        elif op in ("down", "up") and rest:
            for k in rest:
                (down if op == "down" else up)(k)
        elif op == "layouts" and len(rest) == 1:
            return 0 if layouts(rest[0]) else 1
        elif op == "group" and len(rest) <= 1:
            print(group(int(rest[0]) if rest else None))
        elif op == "active" and not rest:
            print("0x%x" % active_window())
        else:
            raise ValueError
    except ValueError:
        print(usage, file=sys.stderr)
        return 2
    except (Refused, RuntimeError, KeyError) as e:
        print(str(e).strip("'\""), file=sys.stderr)
        return 3 if isinstance(e, Refused) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
