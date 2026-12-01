"""App settings (`~/.config/nfua/bench/settings.json`) through `nfua_common.cli`."""
import os

from nfua_common import cli, config, paths

from . import CFG_APP

KEYS = {
    "theme": cli.Word("follow", ("follow", "light", "dark"), "look: follow the apps setting, or light / dark"),
    "quick_default": cli.Bool(False, "default UI run button to quick (~2 s) mode"),
    "display_handle": cli.Text("", "optional display handle for opt-in leaderboard submissions", max=32, empty=True),
}


def path():
    return os.path.join(paths.config_dir(CFG_APP), "settings.json")


def load():
    return cli.effective(KEYS, config.read(path()))


def save(changes):
    vals = {k: cli.parse(KEYS, k, v) for k, v in changes.items()}
    os.makedirs(os.path.dirname(path()), exist_ok=True)
    config.merge_write(path(), vals, replace_broken=True)
    return vals
