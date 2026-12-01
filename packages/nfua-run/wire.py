"""The Run box's names, folders and the way to the library, in ONE toolkit-free module (standard
library + nfua_common only). Import it before any nfua_common import.

    APP     "nfua-run"   command, .desktop id, icon name, socket, window class
    ID      "run"        its folders: ~/.config/nfua/run, ~/.cache/nfua/run
    env(W)  $NFUA_RUN_<W>, else the variable of the app's former name (during the move)

Finding the library: $NFUA_COMMON (if valid), else the sibling `nfua-common` folder next to this
repo (if `nfua_common/__init__.py` exists there), else Python's installed `nfua_common` package.
"""
import os
import pwd
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APPS_DIR = os.path.dirname(HERE)
APP = "nfua-run"
ID = "run"


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def find_lib():
    lib = os.environ.get("NFUA_COMMON")
    if _has_lib(lib):
        return lib
    cand = os.path.join(APPS_DIR, "nfua-common")
    if _has_lib(cand):
        return cand
    return None


LIB = find_lib()
if LIB and LIB not in sys.path:
    sys.path.insert(0, LIB)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from nfua_common import apps, instance, paths     # noqa: E402

PREFIX = instance.env_name(APP, "")                 # NFUA_RUN_


def old_names():
    """The app's former command / folder names (empty once the move is over)."""
    try:
        return [o for o in apps.names(APP, "command")[1:] if o]
    except Exception:                               # noqa: BLE001 - no table: no old names
        return []


def env_names(what):
    return [PREFIX + what] + [instance.env_name(o, what) for o in old_names()]


def env(what, default=None, environ=None):
    """$NFUA_RUN_<WHAT>, else the same variable of a former name (a caller not moved yet)."""
    e = os.environ if environ is None else environ
    for n in env_names(what):
        if n in e:
            return e[n]
    return default


def config_dir(*parts):
    """~/.config/nfua/run (or the folder of $NFUA_RUN_CONFIG)."""
    f = env("CONFIG")
    if f:
        return os.path.join(os.path.dirname(f), *parts)
    return paths.config_dir(ID, *parts)


def old_config_dirs():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return [os.path.join(base, o) for o in old_names()]


def may_migrate():
    """The copy is made only by the live copy of the app (<apps>/<its folder>), or into a
    config folder that is not the user's real one (a test's): a worktree or a scratch copy
    started by hand must not leave a stale copy that the live app would then take as done."""
    real = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".config")
    cfg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    if os.path.realpath(cfg) != os.path.realpath(real):
        return True
    try:
        live = apps.folder(APP)
    except Exception:                               # noqa: BLE001
        live = None
    return bool(live) and os.path.realpath(live) == os.path.realpath(HERE)


def migrate():
    """Once: copy the former settings folder (history, settings, install record) to the new one.
    Never with $NFUA_RUN_CONFIG (tests), never from a copy that is not the live one
    (may_migrate); a failed copy is tried again at the next start."""
    if env("CONFIG") or not may_migrate():
        return None
    for old in old_config_dirs():
        if os.path.isdir(old):
            try:
                return paths.migrate(ID, old)
            except OSError:
                return None
    return None


def socket_path():
    """$NFUA_RUN_SERVER (or the former name's), else <runtime>/nfua-run-UID.sock."""
    s = env("SERVER")
    if s:
        return s if s.startswith("/") else os.path.join(instance.runtime_dir(), s + ".sock")
    return instance.socket_path(APP)
