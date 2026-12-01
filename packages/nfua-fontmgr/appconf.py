"""Where the app keeps its own options (no Qt here: run.py loads it for --get / --set / --status).

Options and the window place live in ~/.config/nfua/fontmgr/ (nfua_common.paths); the first start
copies the folder of the old name there once (`migrate`; the old copy stays until the old names
are retired). `$NFUA_FONTMGR_CONFIG` names another options file (tests)."""

import os

from nfua_common import apps, config, paths

APP = "nfua-fontmgr"
SHORT = "fontmgr"                # the folder under ~/.config/nfua


def options_file():
    return os.environ.get("NFUA_FONTMGR_CONFIG") or paths.config_dir(SHORT, "config.json")


def state_file():
    return os.path.join(os.path.dirname(options_file()), "state.json")


def old_dirs():
    """The options folders of the old names (named like the app's old folder)."""
    return [os.path.join(config.config_home(), n) for n in apps.names(APP, "folder")[1:]]


def migrate():
    """Once per account: copy the first old options folder that exists to the new one. Never
    fails a start; does nothing when a test names its own options file."""
    if os.environ.get("NFUA_FONTMGR_CONFIG"):
        return None
    for old in old_dirs():
        if os.path.isdir(old):
            try:
                return paths.migrate(SHORT, old)
            except OSError:
                return None
    return None
