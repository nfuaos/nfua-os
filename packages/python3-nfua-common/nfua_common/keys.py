"""Sending keys to the user's own desktop (0.2.2): paste, type text, activate a window (XTest by
ctypes; no xdotool).

    from nfua_common import keys
    keys.activate(window_id, timeout=2.0)   # True once the window really is the active one
    keys.paste()                            # Ctrl+V, after letting go of the keys the user still holds
    keys.type_text("Привіт, world ✓\\n")    # any Unicode text, whatever layout is active

`paste()`: first releases the modifier keys that are down on the server (Ctrl, Shift, Alt, Super,
Meta, AltGr, Scroll Lock: a dictation key the user still holds would turn Ctrl+V into
Ctrl+Alt+V), then presses Control_L + the V KEY found by its POSITION in the first keyboard
layout (with the Ukrainian layout active the keysym "v" is not on any key; apps match Ctrl+V by
that key, as with a real keyboard). The modifiers are not pressed again afterwards (a key the
user let go meanwhile would stay down).

`type_text(text)`: releases the held modifiers too, then types each character. A character the
ACTIVE layout has on a key (first or Shift level) is typed by that key (Caps Lock taken into
account). Every other character gets a spare keycode of its own (a keycode with no symbol):
all of them are mapped at once, `settle` seconds pass (an app reads the new keymap when it
handles the change, so it must not see it put back before it handled the keys), the keys are
typed, `settle` passes again, and the keycodes are emptied. Text with more such characters than
there are spare keycodes goes in parts. Nothing stays remapped: an error or SIGTERM / SIGINT /
SIGHUP (main thread) empties them before the exception or signal goes on; a SIGKILL leaves a mark
on the root window (`_NFUA_KEYS_REMAP`) and the next call of any process on that display repairs
it first (`repair()`). Newline = Return, tab = Tab; other control characters are refused
(ValueError) before anything is sent. Not handled: a letter that only a spare keycode can type
while Caps Lock is on arrives in capitals (the app applies Caps Lock to it).

`activate(window_id, timeout)`: `_NET_ACTIVE_WINDOW` from a pager (`x11.activate`), then waits
until the window manager reports that window active. False when it is not within `timeout`.

Guard (`check()`, before any connection), the same promise as `testing.keys`:
  - in a test run (`$NFUA_HARNESS` or `$NFUA_HIDDEN_DISPLAY` set) only the harness's own hidden
    Xvfb is accepted (`testing.keys.check_display`);
  - from an agent session (any marker variable in `nfua_common.automation`) nothing is ever sent;
  - otherwise `$DISPLAY` (or the `display=` given) must be set.
A refusal raises `keys.Refused` (the very class of `testing.keys.Refused`).

Recorder: `$NFUA_KEYS_RECORD=<file>` sends NOTHING and opens no display; every call appends one
JSON line (`{"op": "paste"}`, `{"op": "type", "text": ...}`, `{"op": "activate", "window": N,
"timeout": T}`) and reports success. An app test checks what would be sent with no display, no
fake binary and no guard in the way; `recorded(path)` reads the lines back.
"""

import ctypes
import ctypes.util
import json
import os
import signal
import threading
import time

from nfua_common import legacy
from nfua_common.testing.keys import Refused, check_display as _harness_display

__all__ = ["Refused", "check", "paste", "type_text", "activate", "repair", "recorded", "RECORD_ENV"]

RECORD_ENV = "NFUA_KEYS_RECORD"
MARK = "_NFUA_KEYS_REMAP"
STEP = 0.012                # seconds between a remap and its key, and between keys (xdotool's 12 ms)
MODIFIERS = ("Control_L", "Control_R", "Shift_L", "Shift_R", "Alt_L", "Alt_R", "Super_L", "Super_R",
             "Meta_L", "Meta_R", "Hyper_L", "Hyper_R", "ISO_Level3_Shift", "ISO_Level5_Shift", "Mode_switch",
             "Scroll_Lock")
_CONTROL = {"\n": 0xFF0D, "\t": 0xFF09}           # Return, Tab
_lib = {}
_lock = threading.Lock()


# ------------------------------------------------------------------------------ guard + recorder
def in_test_run(env=None):
    e = os.environ if env is None else env
    return bool(legacy.getenv("NFUA_HARNESS", None, e) or legacy.getenv("NFUA_HIDDEN_DISPLAY", None, e))


def check(display=None, env=None):
    """The display keys may be sent to, or `Refused` (see the module text). Opens nothing except,
    in a test run, the harness's socket check."""
    from nfua_common import automation
    e = os.environ if env is None else env
    name = e.get("DISPLAY", "") if display is None else display
    if in_test_run(e):
        return _harness_display(name, e)
    hit = automation.keys(e)
    if hit:
        raise Refused("keys: refusing to send keys from an agent session (%s in the environment)" % hit[0])
    if not name:
        raise Refused("keys: no display ($DISPLAY is empty)")
    return name


def _record(entry, env=None):
    """True when the recorder is on (the entry was written and nothing may be sent)."""
    e = os.environ if env is None else env
    path = e.get(RECORD_ENV)
    if not path:
        return False
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return True


def recorded(path):
    """The entries a recorder file holds ([] when it does not exist)."""
    try:
        with open(path, encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]
    except FileNotFoundError:
        return []


# ------------------------------------------------------------------------------ X by ctypes
_ERRORS = []
_ERROR_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)


@_ERROR_HANDLER
def _on_error(_dpy, _event):
    _ERRORS.append(1)          # never exit the process (Xlib's default handler would)
    return 0


def _libs():
    if not _lib:
        x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        xt = ctypes.CDLL(ctypes.util.find_library("Xtst") or "libXtst.so.6")
        P, UL, I, UI, UC = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_uint, ctypes.c_ubyte
        x.XOpenDisplay.restype = P
        x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x.XCloseDisplay.argtypes = [P]
        x.XSync.argtypes = [P, I]
        x.XFree.argtypes = [P]
        x.XDisplayKeycodes.argtypes = [P, ctypes.POINTER(I), ctypes.POINTER(I)]
        x.XGetKeyboardMapping.restype = ctypes.POINTER(UL)
        x.XGetKeyboardMapping.argtypes = [P, UC, I, ctypes.POINTER(I)]
        x.XChangeKeyboardMapping.argtypes = [P, I, I, ctypes.POINTER(UL), I]
        x.XkbKeycodeToKeysym.restype = UL
        x.XkbKeycodeToKeysym.argtypes = [P, UC, I, I]
        x.XStringToKeysym.restype = UL
        x.XStringToKeysym.argtypes = [ctypes.c_char_p]
        x.XQueryKeymap.argtypes = [P, ctypes.c_char * 32]
        x.XDefaultRootWindow.restype = UL
        x.XDefaultRootWindow.argtypes = [P]
        x.XInternAtom.restype = UL
        x.XInternAtom.argtypes = [P, ctypes.c_char_p, I]
        x.XChangeProperty.argtypes = [P, UL, UL, UL, I, I, ctypes.POINTER(ctypes.c_long), I]
        x.XDeleteProperty.argtypes = [P, UL, UL]
        x.XGetWindowProperty.argtypes = [P, UL, UL, ctypes.c_long, ctypes.c_long, I, UL, ctypes.POINTER(UL),
                                         ctypes.POINTER(I), ctypes.POINTER(UL), ctypes.POINTER(UL),
                                         ctypes.POINTER(ctypes.POINTER(UC))]
        x.XkbGetState.argtypes = [P, UI, P]
        x.XSetErrorHandler.restype = P
        x.XSetErrorHandler.argtypes = [P]
        xt.XTestFakeKeyEvent.argtypes = [P, UI, I, UL]
        _lib.update(x=x, xt=xt)
    return _lib["x"], _lib["xt"]


class _Conn:
    """One short-lived connection for one call; X errors are counted, never fatal."""

    def __init__(self, name):
        self.name = name

    def __enter__(self):
        self.x, self.xt = _libs()
        self.d = self.x.XOpenDisplay(self.name.encode())
        if not self.d:
            raise RuntimeError("keys: cannot open display %s" % self.name)
        self.old_handler = self.x.XSetErrorHandler(ctypes.cast(_on_error, ctypes.c_void_p))
        self.root = self.x.XDefaultRootWindow(self.d)
        lo, hi = ctypes.c_int(), ctypes.c_int()
        self.x.XDisplayKeycodes(self.d, ctypes.byref(lo), ctypes.byref(hi))
        self.lo, self.hi = lo.value, hi.value
        return self

    def __exit__(self, *exc):
        self.x.XSync(self.d, 0)
        self.x.XSetErrorHandler(self.old_handler)
        self.x.XCloseDisplay(self.d)

    def sync(self):
        self.x.XSync(self.d, 0)

    def key(self, keycode, down):
        self.xt.XTestFakeKeyEvent(self.d, keycode, 1 if down else 0, 0)
        self.sync()

    def keysym(self, keycode, group=0, level=0):
        return self.x.XkbKeycodeToKeysym(self.d, keycode, group, level)

    def position(self, name, groups=(0, 1, 2, 3)):
        """Keycode of the key whose first-layout, first-level symbol is NAME (then other groups)."""
        ks = self.x.XStringToKeysym(name.encode())
        for g in groups:
            for kc in range(self.lo, self.hi + 1):
                if self.keysym(kc, g, 0) == ks:
                    return kc
        raise KeyError("keys: no key for %r on this display" % name)

    def mapping(self, keycode):
        n = ctypes.c_int()
        syms = self.x.XGetKeyboardMapping(self.d, keycode, 1, ctypes.byref(n))
        if not syms:
            return []
        try:
            return [syms[i] for i in range(n.value)]
        finally:
            self.x.XFree(syms)

    def set_mapping(self, keycode, syms):
        arr = (ctypes.c_ulong * len(syms))(*syms)
        self.x.XChangeKeyboardMapping(self.d, keycode, len(syms), arr, 1)
        self.sync()

    def spares(self):
        """Every keycode with no symbol at all, highest first."""
        out = [kc for kc in range(self.hi, self.lo - 1, -1) if not any(self.mapping(kc))]
        if not out:
            raise RuntimeError("keys: no spare keycode on this display")
        return out

    def atom(self, name):
        return self.x.XInternAtom(self.d, name.encode(), 0)

    def mark(self, keycodes):
        """Note (or clear, empty list) the remapped keycodes on the root window."""
        if not keycodes:
            self.x.XDeleteProperty(self.d, self.root, self.atom(MARK))
        else:
            v = (ctypes.c_long * len(keycodes))(*keycodes)
            self.x.XChangeProperty(self.d, self.root, self.atom(MARK), 6, 32, 0, v, len(keycodes))   # CARDINAL
        self.sync()

    def marked(self):
        typ, fmt, n, left = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_ulong(), ctypes.c_ulong()
        data = ctypes.POINTER(ctypes.c_ubyte)()
        rc = self.x.XGetWindowProperty(self.d, self.root, self.atom(MARK), 0, 256, 0, 6, ctypes.byref(typ),
                                       ctypes.byref(fmt), ctypes.byref(n), ctypes.byref(left), ctypes.byref(data))
        if rc != 0 or not data:
            return []
        try:
            arr = ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong))
            return [arr[i] & 0xFF for i in range(n.value)] if fmt.value == 32 else []
        finally:
            self.x.XFree(data)

    def group_and_caps(self):
        """(active layout group, Caps Lock locked)."""
        st = (ctypes.c_ubyte * 32)()
        self.x.XkbGetState(self.d, 0x100, st)
        return st[0], bool(st[9] & 2)          # XkbStateRec.group, .locked_mods & LockMask

    def direct(self, group):
        """character -> (keycode, shift) for what the keys type in GROUP (levels 1 and 2)."""
        out = {}
        for level in (0, 1):
            for kc in range(self.lo, self.hi + 1):
                ks = self.keysym(kc, group, level)
                if not ks or 0xFF80 <= ks <= 0xFFBD:            # keypad keys depend on Num Lock
                    continue
                cp = _utf32(ks)
                if cp >= 0x20 and cp != 0x7F:
                    out.setdefault(chr(cp), (kc, level == 1))
                elif ks in (0xFF0D, 0xFF09):
                    out.setdefault({0xFF0D: "\n", 0xFF09: "\t"}[ks], (kc, level == 1))
        return out

    def keys_down(self):
        bits = (ctypes.c_char * 32)()
        self.x.XQueryKeymap(self.d, bits)
        raw = bytes(bits)
        return [kc for kc in range(self.lo, self.hi + 1) if raw[kc // 8] >> (kc % 8) & 1]


def _repair(c):
    kcs = [kc for kc in c.marked() if c.lo <= kc <= c.hi]
    for kc in kcs:
        c.set_mapping(kc, [0, 0])
    if kcs or c.marked():
        c.mark([])
    return kcs


def _release_modifiers(c):
    mods = {c.x.XStringToKeysym(n.encode()) for n in MODIFIERS}
    out = []
    for kc in c.keys_down():
        if any(c.keysym(kc, g, lv) in mods for g in (0, 1) for lv in (0, 1)):
            c.key(kc, False)
            out.append(kc)
    if out:
        time.sleep(STEP)
    return out


# ------------------------------------------------------------------------------ the calls
def repair(display=None):
    """Map the keycodes a killed `type_text` left behind back to nothing. Returns them."""
    if _record({"op": "repair"}):
        return []
    with _lock, _Conn(check(display)) as c:
        return _repair(c)


def paste(display=None):
    """Ctrl+V into the active window (see the module text). True when sent."""
    if _record({"op": "paste"}):
        return True
    name = check(display)
    with _lock, _Conn(name) as c:
        _repair(c)
        _release_modifiers(c)
        ctrl, v = c.position("Control_L"), c.position("v")
        c.key(ctrl, True)
        time.sleep(STEP)
        c.key(v, True)
        time.sleep(STEP)
        c.key(v, False)
        c.key(ctrl, False)
        return True


def _keysym_of(ch):
    if ch in _CONTROL:
        return _CONTROL[ch]
    cp = ord(ch)
    if cp < 0x20 or 0x7F <= cp < 0xA0:
        raise ValueError("keys: control character %r cannot be typed" % ch)
    return cp if cp < 0x100 else 0x01000000 + cp


def _utf32(keysym):
    if "xkb" not in _lib:
        xkb = ctypes.CDLL(ctypes.util.find_library("xkbcommon") or "libxkbcommon.so.0")
        xkb.xkb_keysym_to_utf32.restype = ctypes.c_uint32
        xkb.xkb_keysym_to_utf32.argtypes = [ctypes.c_uint32]
        _lib["xkb"] = xkb
    return _lib["xkb"].xkb_keysym_to_utf32(keysym & 0xFFFFFFFF)


class _Interrupted(BaseException):
    def __init__(self, sig):
        super().__init__(sig)
        self.sig = sig


def type_text(text, display=None, step=STEP, settle=0.25):
    """Type TEXT into the active window (see the module text). Returns the number of characters
    sent."""
    for ch in text:
        _keysym_of(ch)                              # refuse before anything is sent
    if _record({"op": "type", "text": text}):
        return len(text)
    if not text:
        return 0
    name = check(display)
    caught, old, guard = [], {}, {"restoring": False}
    if threading.current_thread() is threading.main_thread():
        def on_signal(sig, _frame):
            caught.append(sig)
            if not guard["restoring"] and len(caught) == 1:
                raise _Interrupted(sig)             # never while the keycodes are emptied
        for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            old[s] = signal.signal(s, on_signal)
    sent = [0]
    try:
        with _lock, _Conn(name) as c:
            _repair(c)
            _release_modifiers(c)
            _type(c, text, step, settle, sent, guard)
    except _Interrupted:
        pass
    finally:
        for s, h in old.items():
            signal.signal(s, h)
    if caught:
        os.kill(os.getpid(), caught[0])            # the signal goes on to the old handler now
    return sent[0]


def _type(c, text, step, settle, sent, guard):
    group, caps = c.group_and_caps()
    direct = c.direct(group)
    shift = c.position("Shift_L")
    free = c.spares()
    i = 0
    while i < len(text):
        # the next part: as many characters as fit with the spare keycodes there are
        need, j = {}, i
        while j < len(text):
            ch = text[j]
            if ch not in direct and ch not in need:
                if len(need) == len(free):
                    break
                need[ch] = free[len(need)]
            j += 1
        try:
            if need:
                c.mark(list(need.values()))
                for ch, kc in need.items():
                    ks = _keysym_of(ch)
                    c.set_mapping(kc, [ks, ks])
                time.sleep(settle)
            for ch in text[i:j]:
                if ch in need:
                    kc, up = need[ch], False
                else:
                    kc, up = direct[ch]
                    if caps and ch.lower() != ch.upper():
                        up = not up                 # Caps Lock turns the level of letters round
                if up:
                    c.key(shift, True)
                c.key(kc, True)
                c.key(kc, False)
                if up:
                    c.key(shift, False)
                sent[0] += 1
                time.sleep(step)
        finally:
            if need:
                guard["restoring"] = True
                time.sleep(settle)
                for kc in need.values():
                    c.set_mapping(kc, [0, 0])
                c.mark([])
                guard["restoring"] = False
        i = j


def activate(window, timeout=2.0, display=None):
    """Activate WINDOW (X id) and wait until it is the active one. True / False."""
    window = int(window)
    if _record({"op": "activate", "window": window, "timeout": timeout}):
        return True
    from nfua_common import x11
    name = check(display)
    end = time.monotonic() + timeout
    asked = 0.0
    while True:
        if x11.active_window(name) == window:
            return True
        now = time.monotonic()
        if now >= end:
            return False
        if now - asked > 0.5:                      # ask again now and then (a busy WM may drop it)
            if not x11.activate(window, display=name):
                return False
            asked = now
        time.sleep(0.02)
