"""One-time copy of the settings, data and cache of a pre-rename build (when a legacy-names table
is present).

The legacy folders are only COPIED (never moved or deleted) the first time the new folders are
missing; the old copy stays for older builds, the installer's undo and backups.  Legacy folder
and command names come from `nfua_common.apps` (the transition table), never hardcoded here.
"""
import os

import libpath  # noqa: F401
from nfua_common import apps, legacy, paths

APP = "eventviewer"                      # nfua_common.paths app folder: ~/.config/nfua/eventviewer ...
FULL_APP = "nfua-eventviewer"
OVERRIDES = ("NFUA_EVENTVIEWER_CONFIG", "NFUA_EVENTVIEWER_WATCHER_CONFIG", "NFUA_EVENTVIEWER_DATA")


def old_names(environ=None):
    """Legacy folder names from the transition table (empty when no table is installed)."""
    env = os.environ if environ is None else environ
    return apps.names(FULL_APP, "folder", apps_dir=env.get(legacy.APPS_ENV))[1:]


def old_commands(environ=None):
    return tuple(old_names(environ))


def old_autostart(environ=None):
    olds = old_names(environ)
    return olds[0] + "-watcher" if olds else ""


def old_dir(kind, environ=None):
    olds = old_names(environ)
    if not olds:
        return None
    return os.path.join(paths.base(kind, environ), olds[0])


def migrate(environ=None):
    """Copy the old config / data / cache folders once.  Returns {kind: result of paths.migrate}.
    Skipped while a test points the app at its own files.  A copy that fails is reported (and tried
    again at the next start); it never stops the start."""
    env = os.environ if environ is None else environ
    if any(env.get(k) for k in OVERRIDES):
        return {}
    if not old_names(env):
        return {}
    out = {}
    for kind in ("config", "data", "cache"):
        old = old_dir(kind, env)
        if not old:
            continue
        try:
            out[kind] = paths.migrate(APP, old, kind=kind, environ=env)
        except OSError as e:
            out[kind] = {"done": False, "why": "failed: %s" % e}
    return out


def old_lock(environ=None):
    """The lock file of a watcher of the build before the rename (None under a test override or when
    that folder does not exist): the new watcher holds it too, so an old copy and a new one never
    run side by side while the live switch swaps them."""
    env = os.environ if environ is None else environ
    if any(env.get(k) for k in OVERRIDES):
        return None
    d = old_dir("data", env)
    return os.path.join(d, "watcher.lock") if d and os.path.isdir(d) else None
