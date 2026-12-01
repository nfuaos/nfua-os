"""Keyboard bits on the greeter's own X server (ctypes, no tools): NumLock and layout names.

The greeter's X server starts with the system keyboard (/etc/X11/xorg.conf.d/00-keyboard.conf:
us,ua + caps:menu on this PC). The layout list is read from the server's _XKB_RULES_NAMES; the
group is switched with XkbLockGroup (vendor/x11.py), never with setxkbmap.
"""
import ctypes
import ctypes.util

_x = ctypes.cdll.LoadLibrary(ctypes.util.find_library("X11") or "libX11.so.6")
_x.XkbKeysymToModifiers.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
_x.XkbKeysymToModifiers.restype = ctypes.c_uint
_x.XkbLockModifiers.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint]
_x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
_x.XInternAtom.restype = ctypes.c_ulong
_x.XGetWindowProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long,
                                  ctypes.c_int, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
                                  ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_ulong),
                                  ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_void_p)]
_x.XFree.argtypes = [ctypes.c_void_p]
_x.XFlush.argtypes = [ctypes.c_void_p]
XK_NUM_LOCK = 0xFF7F
XKB_USE_CORE_KBD = 0x100

NAMES = {"us": "English (United States)", "gb": "English (United Kingdom)", "ua": "Ukrainian",
         "ru": "Russian", "de": "German", "fr": "French", "pl": "Polish"}


def numlock_mask(x):
    return _x.XkbKeysymToModifiers(x.d, XK_NUM_LOCK)


def set_numlock(x, on=True):
    m = numlock_mask(x)
    if not m:
        return False
    _x.XkbLockModifiers(x.d, XKB_USE_CORE_KBD, m, m if on else 0)
    _x.XFlush(x.d)
    return True


def rules_names(x):
    """[rules, model, layout, variant, options] from the root window's _XKB_RULES_NAMES."""
    atom = _x.XInternAtom(x.d, b"_XKB_RULES_NAMES", 1)
    if not atom:
        return []
    typ, fmt = ctypes.c_ulong(), ctypes.c_int()
    n, after, data = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_void_p()
    rc = _x.XGetWindowProperty(x.d, x.root, atom, 0, 4096, 0, 0, ctypes.byref(typ), ctypes.byref(fmt),
                               ctypes.byref(n), ctypes.byref(after), ctypes.byref(data))
    if rc != 0 or not data.value:
        return []
    try:
        raw = ctypes.string_at(data.value, n.value)
    finally:
        _x.XFree(data)
    return [s.decode("utf-8", "replace") for s in raw.split(b"\0")][:5]


def layouts(x):
    """['us', 'ua'] in group order (['us'] when the server says nothing)."""
    names = rules_names(x)
    if len(names) >= 3 and names[2].strip():
        return [p.strip() for p in names[2].split(",") if p.strip()] or ["us"]
    return ["us"]
