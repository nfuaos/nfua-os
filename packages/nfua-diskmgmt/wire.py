"""Finding the shared library, the app's own names and its settings folder (no toolkit imports
here: run.py and install.py load this first).

Library order: $NFUA_COMMON; the apps folder's `nfua-common`; else any other folder next to
this repo that holds `nfua_common/__init__.py` (not a `-dev` worktree). The last step covers
the time before the live switch gives the library its new folder name, without naming any old
folder here.
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APP = "nfua-diskmgmt"           # command, desktop file, window class, socket / lock name
FILES = "diskmgmt"              # ~/.config/nfua/diskmgmt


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


def config_dir(*parts, environ=None):
    """~/.config/nfua/diskmgmt[/parts]."""
    from nfua_common import paths
    return paths.config_dir(FILES, *parts, environ=environ)


def migrate():
    """Once: copy the old settings folder to ~/.config/nfua/diskmgmt (copy, never move). The
    window state, keep.json, boot.json, protected.json and changes.log all live there."""
    from nfua_common import config, paths
    for old in old_names():
        p = os.path.join(config.config_home(), old)
        if os.path.isdir(p):
            try:
                return paths.migrate(FILES, p)
            except OSError:
                return None
    return {"done": False, "why": "no old"}


setup()
