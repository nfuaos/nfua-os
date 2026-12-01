"""Where the desktop is found by other processes: its command socket and its lifetime lock.
No toolkit imports (the light front end in desktop.py and install.py load this first), and the
ONE place with the lines that find the shared library nfua_common.

Names (rebrand phase 4): socket / lock `nfua-desktop:<display>`, environment `NFUA_DESKTOP_*`
(with any legacy prefix from nfua_common.apps when present).  Since audit H-29 (2026-11-26) the
previous socket is neither served nor tried and its lock is not looked at: nothing under a legacy
name is made in the runtime folder."""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APPS = os.path.dirname(HERE)


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def library_dir():
    env_dir = os.environ.get("NFUA_COMMON")
    if _has_lib(env_dir):
        return env_dir
    cand = os.path.join(APPS, "nfua-common")
    if _has_lib(cand):
        return cand
    try:
        names = sorted(os.listdir(APPS))
    except OSError:
        names = []
    for n in names:
        d = os.path.join(APPS, n)
        if not n.endswith("-dev") and _has_lib(d):
            return d
    return None


def setup():
    lib = library_dir()
    if lib and lib not in sys.path:
        sys.path.insert(0, lib)
    if lib:
        os.environ.setdefault("NFUA_COMMON", lib)
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    return lib


setup()
from nfua_common import apps, instance          # noqa: E402

APP = "nfua-desktop"
_OLD_APPS = [n for n in apps.names(APP, kind="folder")[1:] if n != APP]
OLD_APP = _OLD_APPS[0] if _OLD_APPS else None
_ENV_PREFIXES = ("NFUA_DESKTOP_",) + tuple(n.upper() + "_" for n in _OLD_APPS)


def env(name, default=None):
    """`$NFUA_DESKTOP_<NAME>`, else any legacy prefix from nfua_common.apps, else DEFAULT."""
    for prefix in _ENV_PREFIXES:
        v = os.environ.get(prefix + name)
        if v is not None:
            return v
    return default


def pop_env(name):
    """Pop `$NFUA_DESKTOP_<NAME>` and any legacy prefix, returning the first non-empty value."""
    val = ""
    for prefix in _ENV_PREFIXES:
        v = os.environ.pop(prefix + name, None)
        if not val and v:
            val = v
    return val


def _disp():
    return (os.environ.get("DISPLAY") or ":0").split(".")[0].replace("/", "_")


def server_path():
    """One desktop per X display: `$XDG_RUNTIME_DIR/nfua-desktop:0.sock`.  `NFUA_DESKTOP_SERVER`
    (or the old variable) = another name in that folder, or a full path."""
    name = env("SERVER")
    if name and name.startswith("/"):
        return name
    return os.path.join(instance.runtime_dir(), (name or APP) + _disp() + ".sock")


def paths():
    """The sockets a client tries (one since H-29; a list for the callers)."""
    return [server_path()]


def _lock_of(p):
    return (p[:-5] if p.endswith(".sock") else p) + ".lock"


def lock_file():
    """Beside the socket, same name: held for the whole life of the desktop of this display,
    gone with the process (also after a crash)."""
    return _lock_of(server_path())


def ask(message, timeout=1.5):
    """One line to this display's desktop; None = none answers."""
    for p in paths():
        r = instance.ask(p, message, timeout=timeout)
        if r is not None:
            return r
    return None


def live_path():
    """The socket the desktop of this display answers on (kept as a name for the callers)."""
    return server_path()


def answers(timeout=1.5):
    """True when a desktop answers on this display's socket (any answer counts)."""
    return bool(ask(instance.PING, timeout=timeout))
