"""The Game Library's own windows reopen where the user left them (nfua_common.qt.winstate.remember, one call per
window): the main window, the install window, Settings and Connect your Steam library. Places
live in ~/.config/nfua/games/windows.json, one key per window. Questions and confirmations
(Uninstall ...) stay centred and are not remembered."""
import os

from nfua_common import config, paths

from .. import SHORT

FILE = "windows.json"


def app_dir():
    """The config folder of the Game Library as winstate.remember names it (relative to the
    config home): the same folder as its settings."""
    return os.path.relpath(paths.config_dir(SHORT), config.config_home())


def file_path():
    return config.path(app_dir(), FILE)


def remember(window, key, default):
    """Before window.show(): its last place (or DEFAULT (w, h) centred under the pointer the first
    time); saved when it hides or closes."""
    from nfua_common.qt import winstate as qws
    window.place_saver = qws.remember(window, app_dir(), key, default=default, file=FILE)
    return window.place_saver
