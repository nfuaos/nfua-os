"""Finding the shared library, Dictation's Whisper venv and this app's own names and places.

Standard library only: the client (system python3), the daemon (the Whisper venv) and the pill
all import this first.

Library order:
  1. $NFUA_COMMON, when it holds nfua_common (the test harness, a scratch copy of the library);
  2. the `nfua-common` folder next to this app's folder (a checkout on a development PC, where a
     `-dev` worktree sits beside its main folder too);
  3. if `nfua_common` is not already importable (e.g. inside a speech-engine venv without system
     site-packages), `/usr/lib/python3/dist-packages` when it holds `nfua_common`;
  4. nothing: the installed library (python3-nfua-common in dist-packages) is imported as it is.
No user name, home folder or folder layout of one PC is built in.

Other apps are found only through `nfua_common.apps` (new name first, then the old names of the
library's transition table).
"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APP = "nfua-voice"              # command, user unit, socket, window class of the pill
FILES = "voice"                 # ~/.config/nfua/voice, ~/.cache/nfua/voice
DICTATE = "nfua-dictate"        # Dictation: its venv holds faster-whisper + the CUDA libraries
ENV = "NFUA_VOICE_"             # prefix of this app's environment variables
LIBRARY = "0.2.47"              # nfua_common.automation (0.2.47 M-126 UID-0 boundary)
DIST_PACKAGES = "/usr/lib/python3/dist-packages"


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def library_dir():
    """The checkout of the library to put on sys.path, or None (use the installed one)."""
    env_dir = os.environ.get("NFUA_COMMON")
    if _has_lib(env_dir):
        return env_dir
    beside = os.path.join(os.path.dirname(HERE), "nfua-common")
    if _has_lib(beside):
        return beside
    if importlib.util.find_spec("nfua_common") is None and _has_lib(DIST_PACKAGES):
        return DIST_PACKAGES
    return None


def setup():
    lib = library_dir()
    if lib:
        if lib not in sys.path:
            sys.path.insert(0, lib)
        if lib != DIST_PACKAGES:
            os.environ.setdefault("NFUA_COMMON", lib)
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    return lib


def require():
    import nfua_common
    return nfua_common.require(1, LIBRARY)


def env(name, default=None):
    """This app's setting NAME from the environment ($NFUA_VOICE_<NAME>)."""
    return os.environ.get(ENV + name, default)


def old_names():
    """The app's old names (folder = command = settings folder), from the transition table."""
    from nfua_common import apps
    return apps.names(APP, "folder")[1:]


def whisper_python():
    """The python of the speech engine's venv (faster-whisper + CUDA libs): $NFUA_VOICE_PYTHON, else
    the shared ~/.local/share/nfua/speech/venv, else the .venv in Dictation's folder
    (`nfua_common.apps.folder`), else next to Dictation's command (links resolved)."""
    given = env("PYTHON")
    if given:
        return given
    from nfua_common import apps, paths
    shared = os.path.join(paths.data_dir("speech", "venv"), "bin", "python")     # nfua-dictate --speech-engine
    if os.path.exists(shared):
        return shared
    places = []
    folder = apps.folder(DICTATE)
    if folder:
        places.append(folder)
    cmd = apps.command(DICTATE)
    if cmd:
        places.append(os.path.dirname(os.path.realpath(cmd)))
    for d in places:
        py = os.path.join(d, ".venv", "bin", "python")
        if os.path.exists(py):
            return py
    return os.path.join(places[0], ".venv", "bin", "python") if places else shared


# keyboard layout -> Whisper language (the layout active at the key press picks the language)
LAYOUT_LANG = {"us": "en", "gb": "en", "ua": "uk", "ru": "ru", "de": "de", "pl": "pl", "fr": "fr", "es": "es",
               "it": "it", "cz": "cs", "pt": "pt", "nl": "nl"}


def layouts_now():
    """(the layout codes set up, the active one's index) on $DISPLAY; ([], None) when unknown.
    $NFUA_VOICE_LAYOUT ("ua" or "us,ua:1") stands in for tests."""
    given = env("LAYOUT")
    if given:
        names, _, idx = given.partition(":")
        names = names.split(",")
        return names, int(idx) if idx else (0 if len(names) == 1 else None)
    if not os.environ.get("DISPLAY"):
        return [], None
    import subprocess
    try:
        out = subprocess.run(["setxkbmap", "-query"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        return [], None
    names = next((ln.split(":", 1)[1].strip().split(",") for ln in out.splitlines() if ln.startswith("layout:")), [])
    try:
        from nfua_common import x11
        with x11.Display() as d:
            if not d.ok:
                return names, None
            return names, xkb_group(d.d)
    except Exception:
        return names, None


_XKB = None


def xkb():
    """Our own libX11 handle for the XKB calls, with their argument types declared. Without them
    ctypes passes the Display pointer as a 32-bit int: harmless while the pointer is low (a display
    opened on the main thread, whose heap sits low), a SIGSEGV in XkbGetState once the display is
    opened on another thread (its malloc arena sits high): every Menu key press, 2026-11-19.
    A separate CDLL object, so nfua_common.x11's own handle is never changed."""
    global _XKB
    if _XKB is None:
        import ctypes
        import ctypes.util
        lib = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        lib.XkbGetState.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p]
        lib.XkbGetState.restype = ctypes.c_int
        lib.XkbLockGroup.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint]
        lib.XkbLockGroup.restype = ctypes.c_int
        _XKB = lib
    return _XKB


def xkb_group(dpy):
    """The active layout (XKB group) of the open display pointer DPY (XkbUseCoreKbd)."""
    import ctypes
    state = (ctypes.c_ubyte * 32)()                     # XkbStateRec (18 bytes); .group is the first byte
    xkb().XkbGetState(dpy, 0x100, ctypes.byref(state))
    return state[0]


def language_now(setting=None):
    """(the language for Whisper or None = detect, the languages detection may choose from).
    setting: "layout" (default: from the active keyboard layout), "auto", or a language code."""
    setting = (setting or env("LANG", "layout")).strip().lower()
    if setting not in ("layout", "auto", ""):
        return setting, None
    names, idx = layouts_now()
    allowed = sorted({LAYOUT_LANG[n] for n in names if n in LAYOUT_LANG}) or None
    if setting == "layout" and idx is not None and idx < len(names) and names[idx] in LAYOUT_LANG:
        return LAYOUT_LANG[names[idx]], allowed
    return None, allowed


def runtime_dir():
    return os.environ.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid()


def sock_path():
    return env("SOCK") or os.path.join(runtime_dir(), APP + ".sock")


def log_path():
    """~/.cache/nfua/voice/voice.log (every heard sentence and what was done)."""
    from nfua_common import paths
    return paths.cache_dir(FILES, "voice.log")


def old_log_paths():
    """The log files of the old names (read by --log until the new log exists)."""
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return [os.path.join(base, old + ".log") for old in old_names()]


def old_config_dirs():
    """The old settings folders that exist (from the transition table)."""
    from nfua_common import config
    olds = [os.path.join(config.config_home(), o) for o in old_names()]
    return [p for p in olds if os.path.isdir(p)]


def migrate_settings():
    """Copy the old settings folder to ~/.config/nfua/voice once (copy, never move; nothing when
    the new folder exists or there is no old one). Returns nfua_common.paths.migrate's result."""
    from nfua_common import paths
    olds = old_config_dirs()
    if not olds:
        return {"done": False, "why": "no old", "new": paths.config_dir(FILES), "old": None}
    return paths.migrate(FILES, olds[0])


def config_dir(migrate=True):
    """~/.config/nfua/voice (aliases.conf). The old settings folder is copied there once (copy,
    never move) by install.py or at the first start that may write; until that copy exists (an
    agent session or a test harness never writes the real one) the old folder is read."""
    from nfua_common import paths
    new = paths.config_dir(FILES)
    if os.path.isdir(new):
        return new
    if migrate and may_write():
        try:
            migrate_settings()
        except OSError:
            pass
        if os.path.isdir(new):
            return new
    olds = old_config_dirs()
    return olds[0] if olds else new


def may_write():
    """False inside an agent session or a test harness that did not ask for a private config."""
    from nfua_common import automation, legacy
    if automation.in_environ(os.environ) or legacy.getenv("NFUA_HARNESS"):
        return bool(env("CONFIG_TEST"))            # tests: a private XDG_CONFIG_HOME
    return True


setup()
require()
