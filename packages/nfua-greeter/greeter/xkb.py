"""Keyboard bits on the greeter's own X server: NumLock and layout names.

The greeter's X server starts with the system keyboard (/etc/X11/xorg.conf.d/00-keyboard.conf:
us,ua + caps:menu on this PC). The layout list is read from the server's _XKB_RULES_NAMES; the
group is switched with XkbLockGroup (vendor/x11.py), never with setxkbmap.
NumLock prefers `numlockx on` when available (timeout-bounded, fail-open) and falls back to
libX11/XKB `XkbLockModifiers` directly on the greeter's X connection.
"""
import ctypes
import ctypes.util
import os
import shutil
import subprocess
import xml.etree.ElementTree as ET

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

EVDEV_XML = "/usr/share/X11/xkb/rules/evdev.xml"
FALLBACK_NAMES = {"us": "English (United States)", "gb": "English (United Kingdom)", "ua": "Ukrainian",
                  "ru": "Russian", "de": "German", "fr": "French", "pl": "Polish"}
_CATALOG_CACHE = {}


def load_catalog(xml_path=None):
    """Return ({code: description}, {code: shortDescription}) parsed from evdev.xml (cached)."""
    p = xml_path or EVDEV_XML
    cached = _CATALOG_CACHE.get(p)
    if cached is not None:
        return cached
    names = dict(FALLBACK_NAMES)
    shorts = {}
    try:
        root = ET.parse(p).getroot()
        for lay in root.findall(".//layoutList/layout"):
            ci = lay.find("configItem")
            if ci is None:
                continue
            code = (ci.findtext("name") or "").strip()
            if not code:
                continue
            desc = (ci.findtext("description") or "").strip()
            short = (ci.findtext("shortDescription") or "").strip()
            if desc:
                names[code] = desc
            if short:
                shorts[code] = short
    except (OSError, ET.ParseError):
        pass
    res = (names, shorts)
    _CATALOG_CACHE[p] = res
    return res


def layout_names(xml_path=None):
    """Return {code: description} from evdev.xml (cached, with minimal fallback)."""
    return load_catalog(xml_path)[0]


def layout_name(code, xml_path=None):
    """Human-readable display name for XKB layout `code`."""
    return layout_names(xml_path).get(code, code)


def layout_label(code, overrides=None, xml_path=None):
    """Short uppercase badge label for XKB layout `code`."""
    if overrides and code in overrides:
        return overrides[code]
    shorts = load_catalog(xml_path)[1]
    short = shorts.get(code) or code
    return short[:3].upper()


NAMES = layout_names()


def numlock_mask(x):
    if x is None or not getattr(x, "d", None):
        return 0
    return _x.XkbKeysymToModifiers(x.d, XK_NUM_LOCK)


def set_numlock(x, on=True):
    m = numlock_mask(x)
    if not m:
        return False
    _x.XkbLockModifiers(x.d, XKB_USE_CORE_KBD, m, m if on else 0)
    _x.XFlush(x.d)
    return True


def _numlock_disabled(env=None):
    src = os.environ if env is None else env
    return str(src.get("NFUA_GREETER_NO_NUMLOCK", "")).strip().lower() in ("1", "true", "yes", "on")


def _find_numlockx(numlockx_bin=None, env=None):
    if numlockx_bin is not None:
        return numlockx_bin if numlockx_bin else None
    if env is not None and "PATH" in env:
        return shutil.which("numlockx", path=env["PATH"])
    exe = shutil.which("numlockx")
    if exe:
        return exe
    if os.path.isfile("/usr/bin/numlockx") and os.access("/usr/bin/numlockx", os.X_OK):
        return "/usr/bin/numlockx"
    return None


def enable_numlock(x=None, *, numlockx_bin=None, timeout=2.0, env=None):
    """Best-effort NumLock ON for the login screen (fail-open, timeout-bounded, never raises).

    1. Skip cleanly if NFUA_GREETER_NO_NUMLOCK is truthy (1/true/yes/on).
    2. Prefer `numlockx on` when available.
    3. Fall back to direct libX11/XKB `XkbLockModifiers` on X handle `x`.
    Returns (ok, method) with method in {"disabled", "numlockx", "xkb", "unavailable"}.
    """
    if _numlock_disabled(env):
        return False, "disabled"
    exe = _find_numlockx(numlockx_bin=numlockx_bin, env=env)
    if exe:
        try:
            r = subprocess.run(
                [exe, "on"],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=timeout,
                check=False,
            )
            if r.returncode == 0:
                return True, "numlockx"
        except (OSError, subprocess.SubprocessError):
            pass
    if x is not None and getattr(x, "d", None):
        try:
            if set_numlock(x, True):
                return True, "xkb"
        except Exception:  # noqa: BLE001
            pass
    return False, "unavailable"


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
