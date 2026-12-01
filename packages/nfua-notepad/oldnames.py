"""One-time copy of the settings, data and cache of a pre-rename build (when a legacy-names table
is present).

The legacy folders are only COPIED (never moved or deleted) the first time the new folders are
missing; the old copy stays for older builds, the installer's undo and backups.  Legacy folder
names come from `nfua_common.apps` (the transition table), never hardcoded here.
"""
import os

import wire  # noqa: F401
from nfua_common import apps, legacy, paths

APP = "notepad"
FULL_APP = "nfua-notepad"


def old_names(environ=None):
    """Legacy folder names from the transition table (empty when no table is installed)."""
    env = os.environ if environ is None else environ
    return apps.names(FULL_APP, "folder", apps_dir=env.get(legacy.APPS_ENV))[1:]


def migrate(environ=None):
    """Copy the old config / data / cache folders once.  Returns {kind: result of paths.migrate}.
    A copy that fails is reported (and tried again at the next start); it never stops the start."""
    olds = old_names(environ)
    if not olds:
        return {}
    old_name = olds[0]
    out = {}
    for kind in ("config", "data", "cache"):
        old = os.path.join(paths.base(kind, environ), old_name)
        try:
            out[kind] = paths.migrate(APP, old, kind=kind, environ=environ)
        except OSError as e:
            out[kind] = {"done": False, "why": "failed: %s" % e}
    return out
