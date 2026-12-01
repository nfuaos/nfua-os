"""Settings of the Game Library window (`--get / --set`):

  ~/.config/nfua/games/settings.json
"""
import os

from nfua_common import cli, config, paths

from . import SHORT

VIEWS = ("all", "recent", "favourites", "steam", "local", "running", "hidden")
VIEW_TITLES = {"all": "All games", "recent": "Recently played", "favourites": "Favourites", "steam": "Steam",
               "local": "Other games", "running": "Running now", "hidden": "Hidden"}
KEYS = {
    "theme": cli.Word("follow", ("follow", "light", "dark"), "look: follow the apps setting, or pinned light / dark"),
    "tile_size": cli.Word("large", ("small", "medium", "large"), "size of the game tiles"),
    "layout": cli.Word("tiles", ("tiles", "list"), "the games as tiles (covers) or as a list (dense rows for big "
                                                   "libraries: sortable columns, type to find)"),
    "sort": cli.Word("recent", ("recent", "name", "playtime"), "order of the tiles: last played, name, play time"),
    "start_view": cli.Word("all", VIEWS[:-1], "the list on the left the window opens with: the last one chosen "
                                              "(Hidden is not kept)"),
    "list_sort": cli.Word("none", ("none", "name", "source", "state", "size", "last", "time"),
                          "the list view's column sort (a header click); none = the sort box's order"),
    "list_sort_desc": cli.Bool(False, "the list view's column sort goes downwards"),
    "show": cli.Word("all", ("installed", "not_installed", "all"),
                     "the filter on top (all owned / installed / not installed): the last choice, kept across starts"),
    "confirm_play": cli.Bool(False, "ask before starting a game"),
    "pick_not_installed": cli.Bool(True, "What to play?: also pick games that are not installed (the first pick is "
                                         "still one that is, when there is one)"),
    "ask_password": cli.Bool(True, "ask for my password before installing or running programs (polkit's window; "
                                   "off = only the are-you-sure confirmation)"),
    "steam_options_all": cli.Bool(False, "the automatic Steam setup: every Steam game (new ones too) gets the Game "
                                         "Library's launch option whenever Steam is closed; off = only games "
                                         "switched on one by one"),
    "steam_setup_asked": cli.Bool(False, "the first-start card about the Steam setup was answered"),
    "steam_online": cli.Bool(False, "the full list of owned games through Steam's Web API (the user's own key in "
                                    "the keyring; refreshed on request or once a day)"),
    "online_covers": cli.Bool(False, "download covers of games that are not installed from Steam's picture server"),
    "steam_shader_precaching": cli.Bool(False, "Steam shader pre-caching in config.vdf (off by default once "
                                               "applied; requires Steam closed)"),
}


def settings_path():
    return os.path.join(paths.config_dir(SHORT), "settings.json")


def settings():
    return cli.effective(KEYS, config.read(settings_path()) or {})


def hook_settings():
    """Settings dict for `--status` / `--get`, including live Steam shader pre-caching state."""
    d = dict(config.read(settings_path()) or {})
    from . import shaders
    en = shaders.is_enabled()
    if en is not None:
        d["steam_shader_precaching"] = en
    return d


def apply_hook(key, value):
    """Store one setting from `--set` (routes `steam_shader_precaching` to Steam config.vdf)."""
    if key == "steam_shader_precaching":
        from . import launch, shaders
        try:
            shaders.set_enabled(bool(value))
        except launch.Refused as e:
            raise ValueError(str(e)) from None
        return
    config.merge_write(settings_path(), {key: value})


def apply_many_hook(values):
    """Store several settings from `--set K1=V1 K2=V2` (all or nothing)."""
    vals = dict(values)
    if "steam_shader_precaching" in vals:
        apply_hook("steam_shader_precaching", vals.pop("steam_shader_precaching"))
    if vals:
        config.merge_write(settings_path(), vals)


def save(key, value):
    """Check and store one setting (the window's own path; --set goes through the same keys)."""
    v = cli.parse(KEYS, key, value)
    apply_hook(key, v)
    return v
