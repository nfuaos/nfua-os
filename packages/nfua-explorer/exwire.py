"""The one place that knows where the shared library is and where this app's socket is.
Standard library + nfua_common.instance only (about 2 ms): run.py loads it on every start.

Every started file of the Explorer imports this first (README "Finding the library" of
nfua_common: the path lines, written once per app).

Names (rebrand phase 4 wave 1, 2026-11-20): the socket, lock and environment names are
`nfua-explorer` / `NFUA_EXPLORER_*` (with any legacy prefix from nfua_common.apps when present).
Since audit H-29 (2026-11-26) the previous socket name is neither served nor tried: nothing
under a legacy name is made in the runtime folder any more."""

import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def _library_dir():
    env_dir = os.environ.get("NFUA_COMMON")
    if _has_lib(env_dir):
        return env_dir
    beside = os.path.join(os.path.dirname(HERE), "nfua-common")
    if _has_lib(beside):
        return beside
    return None


_LIB = _library_dir()
if _LIB and _LIB not in sys.path:
    sys.path.insert(0, _LIB)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from nfua_common import apps, instance          # noqa: E402

APP = "nfua-explorer"
_OLD_APPS = [n for n in apps.names(APP, kind="folder")[1:] if n != APP]
OLD_APP = _OLD_APPS[0] if _OLD_APPS else None     # legacy config / data folder read once (app_dir)
_ENV_PREFIXES = ("NFUA_EXPLORER_",) + tuple(n.upper() + "_" for n in _OLD_APPS)
HUNG_AFTER = 4.0      # seconds a running Explorer may stay silent before a window request stops waiting


def env(name, default=None):
    """`$NFUA_EXPLORER_<NAME>`, else any legacy prefix from nfua_common.apps, else DEFAULT."""
    for prefix in _ENV_PREFIXES:
        v = os.environ.get(prefix + name)
        if v is not None:
            return v
    return default


def _override():
    name = env("SERVER")
    if not name:
        return None
    return name if name.startswith("/") else os.path.join(instance.runtime_dir(), name + ".sock")


def server_path():
    """`$NFUA_EXPLORER_SERVER` (a full path, or a bare name in the runtime folder), else
    `<runtime>/nfua-explorer-<uid>.sock`."""
    return _override() or instance.socket_path(APP)


def lock_path():
    """Beside the socket: `x.sock` -> `x.lock`."""
    p = server_path()
    return (p[:-5] if p.endswith(".sock") else p) + ".lock"


def jobs_path():
    """Active file-jobs marker beside the socket: `x.sock` -> `x.jobs`."""
    p = server_path()
    return (p[:-5] if p.endswith(".sock") else p) + ".jobs"


def active_jobs():
    """Number of active file jobs recorded by the live instance (0 when none or stale)."""
    import json
    p = jobs_path()
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return 0
    if not isinstance(data, dict):
        return 0
    pid = data.get("pid")
    jobs = data.get("jobs", 0)
    if not isinstance(pid, int) or pid <= 0 or not isinstance(jobs, int) or jobs <= 0:
        return 0
    holder = instance.lock_pid(path=lock_path())
    if holder is not None and holder != pid:
        return 0
    if not os.path.isdir("/proc/%d" % pid):
        return 0
    return jobs


def paths():
    """The sockets a client tries (one since H-29; a list for the callers)."""
    return [server_path()]


def ask(message, timeout=2.5):
    """One line to the running Explorer, its one-line answer back.  None = none is running;
    "" = one took the connection but did not answer in time."""
    for p in paths():
        r = instance.ask(p, message, timeout=timeout)
        if r is not None:
            return r
    return None


def deliver(message, wait=HUNG_AFTER):
    """A request for the running Explorer, given to it exactly once (README "A silent
    Explorer").  The reply; None = nobody listens; "" = it took the request and stayed silent
    for `wait` seconds."""
    for p in paths():
        r = instance.deliver(p, message.rstrip("\n"), wait=wait, starting=False)
        if r is not None:
            return r
    return None


def old_copy():
    """True while an Explorer from before the move onto the library (2026-11-15) still runs:
    it answers on the socket but holds no lifetime lock.  It would take the hook lines of
    today (STATUS, SET ...) for a folder to open, so they are not sent to it."""
    if instance.lock_pid(path=lock_path()) is not None:
        return False
    return ask("PROPS:", timeout=1.0) is not None


_DIRS = {}


def _xdg(kind):
    var, dflt = {"config": ("XDG_CONFIG_HOME", ".config"), "data": ("XDG_DATA_HOME", ".local/share"),
                 "cache": ("XDG_CACHE_HOME", ".cache")}[kind]
    return os.environ.get(var) or os.path.join(os.path.expanduser("~"), dflt)


def app_dir(kind="config"):
    """The Explorer's folder of KIND (config / data / cache): `<base>/nfua/explorer` (nfua_common
    paths).  Any legacy config/data folder is copied there once, the first
    time (paths.migrate: a copy, the old folder stays).  Where the copy cannot be made (a test
    harness that reads the real home refuses it) and only the old folder exists, the old one is
    used."""
    key = (kind, _xdg(kind))
    if key in _DIRS:
        return _DIRS[key]
    old = os.path.join(_xdg(kind), OLD_APP) if OLD_APP else None
    try:
        from nfua_common import paths
        new = paths.app_dir(kind, "explorer")
        if kind != "cache" and old:            # a cache is made again, nothing to copy
            paths.migrate("explorer", old, kind=kind)
    except Exception:                          # paths.RealHome in a test, a failed copy (next start tries again)
        new = os.path.join(_xdg(kind), "nfua", "explorer")
    d = old if (old and not os.path.isdir(new) and os.path.isdir(old) and kind != "cache") else new
    _DIRS[key] = d
    return d


def config_file(name="config.json"):
    """config.json: `$NFUA_EXPLORER_CONFIG` (or the old variable) when set, else in app_dir()."""
    if name == "config.json":
        o = env("CONFIG")
        if o:
            return o
    return os.path.join(app_dir("config"), name)


def cache_path(*parts):
    """A file or folder in the Explorer's cache folder (`~/.cache/nfua/explorer`)."""
    return os.path.join(app_dir("cache"), *parts)


HAS_LIGHT_LOOK = True        # the light look is complete: follow the shell-wide dark / light mode


def theme_status():
    """The dark / light fields of "--status" (contract the shell notes' theme-mode.md): "theme"
    is the look the Explorer shows (it has both and follows the mode)."""
    from nfua_common import theme
    return theme.status_fields("apps", has_light=HAS_LIGHT_LOOK)
