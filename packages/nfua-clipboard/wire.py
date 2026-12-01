"""Where things are, for every started file (no toolkit imports: the light run.py loads it).

    APP    "nfua-clipboard"   command, socket, lock, systemd unit, window class, icon name
    ID     "clipboard"        its folders: ~/.config/nfua/clipboard, ~/.local/share/nfua/clipboard,
                              ~/.cache/nfua/clipboard
    env(W) $NFUA_CLIPBOARD_<W>, else the variable of the former name (a caller not moved yet)

Finding the library: $NFUA_COMMON (if valid), else the sibling `nfua-common` folder next to this
repo (if `nfua_common/__init__.py` exists there), else Python's installed `nfua_common` package."""
import os
import pwd
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APPS_DIR = os.path.dirname(HERE)
APP = "nfua-clipboard"
ID = "clipboard"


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

from nfua_common import apps, cli, instance, paths  # noqa: E402,F401

PREFIX = instance.env_name(APP, "")                 # NFUA_CLIPBOARD_


def old_names():
    """The former command / folder names from the transition table (empty when none)."""
    try:
        return [n for n in apps.names(APP, "command") if n != APP]
    except Exception:                               # noqa: BLE001
        return []


def _old_app():
    olds = old_names()
    return olds[0] if olds else None


def env_names(what):
    return [PREFIX + what] + [instance.env_name(o, what) for o in old_names()]


def env(what, default=None, environ=None):
    """$NFUA_CLIPBOARD_<WHAT>, else the same variable of the former name."""
    e = os.environ if environ is None else environ
    for n in env_names(what):
        if n in e:
            return e[n]
    return default


def _home_dir(var, fallback):
    return os.environ.get(var) or os.path.join(os.path.expanduser("~"), *fallback)


def old_config_file():
    """The former settings file: it lay directly in ~/.config (None when no legacy name)."""
    old = _old_app()
    return os.path.join(_home_dir("XDG_CONFIG_HOME", [".config"]), old + ".json") if old else None


def old_data_dir():
    old = _old_app()
    return os.path.join(_home_dir("XDG_DATA_HOME", [".local", "share"]), old) if old else None


def old_cache_log(name):
    return os.path.join(_home_dir("XDG_CACHE_HOME", [".cache"]), name)


def config_dir(*parts):
    return paths.config_dir(ID, *parts)


def data_dir(*parts):
    return paths.data_dir(ID, *parts)


def cache_dir(*parts):
    return paths.cache_dir(ID, *parts)


def config_file():
    """`$NFUA_CLIPBOARD_CONFIG` (a test's file), else ~/.config/nfua/clipboard/clipboard.json."""
    return env("CONFIG") or config_dir("clipboard.json")


def log_file(name="clipboard.log"):
    """`$NFUA_CLIPBOARD_LOG` for the main log, else ~/.cache/nfua/clipboard/<name>."""
    if name == "clipboard.log" and env("LOG"):
        return env("LOG")
    return cache_dir(name)


def may_migrate():
    """The copy is made only by the live copy of the app (<apps>/<its folder>), or when the
    folders are not the user's real ones (a test's): a worktree or a scratch copy started by
    hand must not leave a stale copy that the live app would then take as done."""
    real = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".config")
    cfg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    if os.path.realpath(cfg) != os.path.realpath(real):
        return True
    try:
        live = apps.folder(APP)
    except Exception:                               # noqa: BLE001
        live = None
    return bool(live) and os.path.realpath(live) == os.path.realpath(HERE)


def _rename_config():
    """The settings file keeps its own name inside the folder it was copied into: rename it once."""
    old = _old_app()
    if not old:
        return
    src = os.path.join(paths.config_dir(ID), old + ".json")
    dst = paths.config_dir(ID, "clipboard.json")
    if os.path.isfile(src) and not os.path.lexists(dst):
        try:
            os.replace(src, dst)
        except OSError:
            pass


def migrate():
    """Once, before the history is opened: copy the former settings file and the history folder
    to the new folders (the old ones stay; install / undo and an older build still find them).
    A failed copy is tried again at the next start. Returns the two results (or None)."""
    _rename_config()
    old_cfg = old_config_file()
    old_dat = old_data_dir()
    if not old_cfg and not old_dat:
        return None
    # the settings file is copied when it is missing in the new folder, even if install.py (or
    # anything else) made the folder first; the history folder only when the new one is absent
    cfg_todo = bool(old_cfg) and os.path.isfile(old_cfg) and not os.path.lexists(config_file())
    todo = [(kind, old) for kind, old in (("config", old_cfg), ("data", old_dat))
            if old and os.path.lexists(old) and not os.path.lexists(paths.app_dir(kind, ID)) and kind != "config"]
    if not (todo or cfg_todo) or not may_migrate():     # the usual start: a few lookups, nothing else
        return None
    out = {}
    if cfg_todo and not env("CONFIG"):
        try:
            import shutil
            os.makedirs(paths.config_dir(ID), mode=0o700, exist_ok=True)
            shutil.copy2(old_cfg, config_file())
            out["config"] = {"done": True, "why": "copied", "new": config_file(), "old": old_cfg}
        except OSError:
            pass
    for kind, old in todo:
        try:
            out[kind] = paths.migrate(ID, old, kind=kind)
        except OSError:
            continue
    _rename_config()
    return out or None


def socket_path():
    """$NFUA_CLIPBOARD_SERVER (or the former name's), else <runtime>/nfua-clipboard-UID.sock."""
    s = env("SERVER")
    if s:
        return s if s.startswith("/") else os.path.join(instance.runtime_dir(), s + ".sock")
    return instance.socket_path(APP)


server_path = socket_path


def old_socket_path():
    """The former daemon's socket, or None when absent or $NFUA_CLIPBOARD_SERVER is set."""
    old = _old_app()
    if not old or env("SERVER"):
        return None
    return instance.socket_path(old)
