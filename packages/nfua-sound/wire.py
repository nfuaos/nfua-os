"""Finding the shared library, the app's names and its files (no toolkit imports here: run.py
loads this first).

Library order: $NFUA_COMMON (if valid), else sibling `nfua-common` next to this repo, else any
other non-`-dev` sibling folder that holds `nfua_common/__init__.py`, else Python's installed
`nfua_common` package.

Names: command, desktop file, window class, socket / lock `nfua-sound`; settings, state, window
places and changes.log in ~/.config/nfua/sound (`config.path(CFG, name)`, override
$NFUA_SOUND_CONFIG for tests), icon cache ~/.cache/nfua/sound. The old settings folder is copied
there once (`migrate()`, at every start and by install.py; copy, never move).
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APPS = os.path.dirname(HERE)
APP = "nfua-sound"              # command, desktop file, window class, socket / lock name
FILES = "sound"                 # ~/.config/nfua/sound, ~/.cache/nfua/sound
CFG = "nfua/" + FILES           # as nfua_common.config.path takes it


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def library_dir():
    env = os.environ.get("NFUA_COMMON")
    if _has_lib(env):
        return env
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


def old_names():
    """The app's old names (folder = command = settings folder), from the transition table."""
    from nfua_common import apps
    return apps.names(APP, "folder")[1:]


def old_config_dirs():
    """Old settings folders that exist now (~/.config/<old name>)."""
    from nfua_common import config
    out = []
    for old in old_names():
        p = os.path.join(config.config_home(), old)
        if os.path.isdir(p) and not os.path.islink(p):
            out.append(p)
    return out


def migrate():
    """Once: copy the old settings folder to ~/.config/nfua/sound (copy, never move). Returns
    nfua_common.paths.migrate's result, or None (no old folder, or the copy failed: the next
    start tries again)."""
    from nfua_common import paths
    if os.environ.get("NFUA_SOUND_CONFIG"):
        return None                     # a test's own settings file: nothing to move
    for p in old_config_dirs():
        try:
            return paths.migrate(FILES, p)
        except OSError:
            return None
    return None


setup()
