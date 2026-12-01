"""The app's names, the shared library, its old names and the other apps (no toolkit imports here:
run.py and install.py load this first).

Library order: $NFUA_COMMON; the apps folder's `nfua-common`; else any other folder next to this
repo that holds `nfua_common/__init__.py` (not a `-dev` worktree).

Old names (the command, the menu entry, the settings folder, the socket of a window started
before the update) come from the shell's transition table through `nfua_common.apps`, so this
repo names none of them; they stop being recognised when the table is retired (phase 4).
"""
import os
import pwd
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APP = "nfua-compmgmt"           # command, desktop file, window class, socket / lock name
FILES = "compmgmt"              # ~/.config/nfua/compmgmt, ~/.cache/nfua/compmgmt
ENV = "NFUA_COMPMGMT_"          # test / override variables; legacy prefix read via old_names() when present


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def home():
    return pwd.getpwuid(os.getuid()).pw_dir


def library_dir():
    d = os.environ.get("NFUA_COMMON")
    if _has_lib(d):
        return d
    base = os.path.dirname(HERE)
    cand = os.path.join(base, "nfua-common")
    if _has_lib(cand):
        return cand
    try:
        names = sorted(os.listdir(base))
    except OSError:
        names = []
    for n in names:
        d = os.path.join(base, n)
        if not n.endswith("-dev") and _has_lib(d):
            return d
    return os.environ.get("NFUA_COMMON") or cand


def setup():
    lib = library_dir()
    if lib not in sys.path:
        sys.path.insert(0, lib)
    os.environ.setdefault("NFUA_COMMON", lib)
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    return lib


def env(name, default=None):
    """$NFUA_COMPMGMT_<NAME>, else any legacy prefix from the transition table, else DEFAULT."""
    v = os.environ.get(ENV + name)
    if v is None:
        for old in old_names():
            v = os.environ.get(old.upper() + "_" + name)
            if v is not None:
                break
    return default if v is None else v


_OLD = None


def old_names():
    """The app's old names (folder = command = menu entry = settings folder), from the table."""
    global _OLD
    if _OLD is None:
        try:
            from nfua_common import apps
            _OLD = [n for n in apps.names(APP, "folder")[1:] if n]
        except Exception:
            _OLD = []
    return list(_OLD)


def old_sockets():
    """Sockets a window started before the update may still listen on (one restart)."""
    from nfua_common import instance
    return [instance.socket_path(n) for n in old_names()]


def migrate():
    """Once: copy the old settings folder to ~/.config/nfua/compmgmt (copy, never move)."""
    from nfua_common import paths
    base = paths.base("config")
    for old in old_names():
        p = os.path.join(base, old)
        if os.path.isdir(p) and not os.path.islink(p):
            try:
                return paths.migrate(FILES, p)
            except (OSError, RuntimeError) as e:     # RuntimeError: paths.RealHome inside a test
                return {"done": False, "why": str(e)}
    return {"done": False, "why": "no old"}


# ------------------------------------------------------------------ the other apps
def apps_dir():
    """Where the apps' folders are ($NFUA_COMPMGMT_APPS for tests): next to our own folder."""
    return env("APPS") or os.path.dirname(HERE)


def folder(new):
    """The live folder of app NEW (e.g. "nfua-devmgr"), new name first; None when there is none."""
    from nfua_common import apps
    return apps.folder(new, apps_dir())


def bin_dir():
    """$NFUA_COMPMGMT_BIN (tests) or ~/.local/bin."""
    return env("BIN") or os.path.join(home(), ".local", "bin")


def command(new):
    """The command of app NEW, new name first: in $NFUA_COMPMGMT_BIN only when that is set (tests),
    else on PATH / in ~/.local/bin (nfua_common.apps.command). None when it is not installed."""
    from nfua_common import apps
    if env("BIN"):
        for n in apps.names(new, "command", apps_dir()):
            p = os.path.join(bin_dir(), n)
            if os.path.isfile(p) and os.access(p, os.X_OK):
                return p
        return None
    return apps.command(new)


setup()
