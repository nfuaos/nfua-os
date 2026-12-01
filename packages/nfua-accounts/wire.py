"""Finding the shared library, and the app's own names and folders (no toolkit imports here:
run.py, install.py and the tests load this first).

Library order: $NFUA_COMMON; the apps folder's `nfua-common`;
else any other folder next to this repo that holds `nfua_common/__init__.py` (not a `-dev`
worktree). No old folder is named here.

Environment variables of this app: `NFUA_ACCOUNTS_<X>`.
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APP = "nfua-accounts"           # command, desktop file, window class, socket / lock name
FILES = "accounts"              # ~/.config/nfua/accounts, ~/.local/share/nfua/accounts, ~/.cache/nfua/accounts
ENV = "NFUA_ACCOUNTS_"


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def library_dir():
    env_dir = os.environ.get("NFUA_COMMON")
    if _has_lib(env_dir):
        return env_dir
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
    """$NFUA_ACCOUNTS_<NAME>, else DEFAULT."""
    v = os.environ.get(ENV + name)
    return default if v is None else v


def old_names():
    """The app's old names (folder = command = settings folder), from the transition table."""
    from nfua_common import apps
    return apps.names(APP, "folder")[1:]


def config_dir(*parts, create=False):
    """~/.config/nfua/accounts[/parts]."""
    from nfua_common import paths
    return paths.config_dir(FILES, *parts, create=create)


def data_dir(*parts, create=False):
    """~/.local/share/nfua/accounts[/parts]."""
    from nfua_common import paths
    return paths.data_dir(FILES, *parts, create=create)


def cache_dir(*parts, create=False):
    """~/.cache/nfua/accounts[/parts]."""
    from nfua_common import paths
    return paths.cache_dir(FILES, *parts, create=create)


def command(new):
    """The command to start another app by its new name: its path (new name first, an old one
    while only that is installed), else the bare new name (the launch then reports it missing)."""
    from nfua_common import apps
    return apps.command(new) or new


def old_sockets():
    """The instance sockets of the old names: a copy started under the old name still runs side
    by side for one restart, and a new start hands its line to it instead of opening a second."""
    from nfua_common import instance
    return [instance.socket_path(old) for old in old_names()]


def migrate():
    """Once: copy the old settings folder (window places, settings, change journal, pictures) to
    ~/.config/nfua/accounts and the old data folder (install-root.json of the helper) to
    ~/.local/share/nfua/accounts (copy, never move; the old copies stay until the clean-up).
    Returns {kind: result of paths.migrate or None}."""
    from nfua_common import config, installer, paths
    out = {}
    for kind, base in (("config", config.config_home()), ("data", installer.data_home())):
        out[kind] = None
        for old in old_names():
            p = os.path.join(base, old)
            if os.path.isdir(p) and not os.path.islink(p):
                try:
                    out[kind] = paths.migrate(FILES, p, kind=kind)
                except (OSError, paths.RealHome):    # RealHome: a test with the real HOME
                    out[kind] = None
                break
    return out


setup()
