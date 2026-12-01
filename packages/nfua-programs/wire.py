"""The one place for the library path, the app name, the socket and the settings table.
No toolkit imports: run.py, install.py and the tests load it first.

Library order: $NFUA_COMMON; the apps folder's `nfua-common`; else any other folder next to
this repo that holds `nfua_common/__init__.py` (not a `-dev` worktree). The last step covers
the time before the live switch gives the library its new folder name, without naming any old
folder here.
"""

import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

APP = "nfua-programs"           # command, desktop file, window class, socket / lock name
FILES = "programs"              # ~/.config/nfua/programs, ~/.local/share/nfua/programs, ~/.cache/nfua/programs
TITLE = "Uninstall a program"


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
    return None


LIB = library_dir()
if LIB:
    if LIB not in sys.path:
        sys.path.insert(0, LIB)
    os.environ.setdefault("NFUA_COMMON", LIB)
from nfua_common import cli, instance, paths    # noqa: E402  (standard library only)

SOCK = instance.socket_path(APP)

# The limit of OTHER packages one uninstall may take with it (see README "Protected programs").
ALSO_LIMIT_DEFAULT = 10

KEYS = {
    "show_tools": cli.Bool(False, "show the tools you installed by name that have no launcher (command-line and build tools)"),
    "show_system": cli.Bool(False, "show system components (libraries, base packages) in the list"),
    "max_also_removed": cli.Int(ALSO_LIMIT_DEFAULT, 0, 25,
                                "an uninstall that would remove more OTHER packages than this is refused"),
    "refresh": cli.Action("read the installed programs again"),
}


def config_dir(*parts):
    """~/.config/nfua/programs[/parts] (follows $XDG_CONFIG_HOME)."""
    return paths.config_dir(FILES, *parts)


def settings_file():
    return os.environ.get(instance.env_name(APP, "CONFIG")) or config_dir("config.json")


def state_file():
    return config_dir("state.json")


def old_names():
    """The app's old names (folder = command = config folder), from the transition table."""
    from nfua_common import apps
    return apps.names(APP, "folder")[1:]


def migrate():
    """Called at every start and at install; copies once: the old settings folder (settings,
    window state and the user's own protected.toml) to ~/.config/nfua/programs and the old
    data folder (the uninstall logs) to ~/.local/share/nfua/programs. Copy, never move: the old
    folders stay until the old names are retired. Nothing happens when a new folder exists
    already. Returns {kind: paths.migrate result} for the kinds that had an old folder."""
    out = {}
    for kind in ("config", "data"):
        for old in old_names():
            p = os.path.join(paths.base(kind), old)
            if os.path.isdir(p):
                try:
                    out[kind] = paths.migrate(FILES, p, kind=kind)
                except OSError as e:          # the next start tries again
                    out[kind] = {"done": False, "why": "copy failed: %s" % e}
                break
    return out
