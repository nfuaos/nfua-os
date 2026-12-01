"""Finding the shared library, and the app's names (no toolkit imports here: run.py loads this
first).

Library order: $NFUA_COMMON; the apps folder's `nfua-common`; else any other folder next to this
repo that holds `nfua_common/__init__.py` (not a `-dev` worktree). The last step covers the time
before the live switch gives the library its new folder name, without naming any old folder here.

Other apps import `hw.py` from this folder (System Information, Devices and Printers); hw.py
does not import this module by name (theirs may also be called `wire`): it loads this file by
its path when `nfua_common` is not importable yet.
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APP = "nfua-devmgr"             # command, desktop file, window class, socket / lock name
FILES = "devmgr"                # ~/.config/nfua/devmgr, ~/.local/share/nfua/devmgr, ~/.cache/nfua/devmgr


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def library_dir():
    env = os.environ.get("NFUA_COMMON")
    if _has_lib(env):
        return env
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
    return env or cand


def setup():
    lib = library_dir()
    if lib not in sys.path:
        sys.path.insert(0, lib)
    os.environ.setdefault("NFUA_COMMON", lib)
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    return lib


def old_names():
    """The app's old names (folder = command = settings folder), from the transition table."""
    from nfua_common import apps
    return apps.names(APP, "folder")[1:]


def migrate():
    """Once: copy the old settings and data folders to ~/.config/nfua/devmgr and
    ~/.local/share/nfua/devmgr (copy, never move; the old copies stay until the clean-up).
    Returns {kind: result of paths.migrate or None}."""
    from nfua_common import config, installer, paths
    out = {}
    for kind, base in (("config", config.config_home()), ("data", installer.data_home())):
        out[kind] = None
        for old in old_names():
            p = os.path.join(base, old)
            if os.path.isdir(p):
                try:
                    out[kind] = paths.migrate(FILES, p, kind=kind)
                except OSError:
                    out[kind] = None
                break
    return out


def retire():
    """After migrate (library 0.2.26, rebrand phase 4): the old settings and data folders are renamed
    <old>.migrated-<date> so nothing reads them by mistake; never deleted. Only install.py calls
    this (the app itself never renames anything). Returns {kind: new name of the old folder or None}."""
    from nfua_common import config, installer, paths
    out = {}
    if not hasattr(paths, "retire"):
        return out
    for kind, base in (("config", config.config_home()), ("data", installer.data_home())):
        out[kind] = None
        for old in old_names():
            p = os.path.join(base, old)
            if os.path.isdir(p) and not os.path.islink(p):
                out[kind] = paths.retire(FILES, p, kind=kind)
                break
    return out


def unretire():
    """Undo of retire (install.py --undo): the old folders get their names back."""
    from nfua_common import config, installer, paths
    out = {}
    if not hasattr(paths, "unretire"):
        return out
    for kind, base in (("config", config.config_home()), ("data", installer.data_home())):
        for old in old_names():
            out[kind] = paths.unretire(os.path.join(base, old))
            if out[kind]:
                break
    return out


setup()
