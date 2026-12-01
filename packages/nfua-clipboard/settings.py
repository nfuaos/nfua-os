"""Settings keys of ~/.config/nfua/clipboard/clipboard.json: names, types, ranges, defaults, as a
nfua_common.cli key table (the checks, `--status/--get/--set` front end and the daemon's
answers all come from it).  No Qt here, so run.py can read, validate and write them without
loading anything big.  The secret-skipping rules are not settings and cannot be switched off."""
import os

import wire                                   # first: puts nfua_common on the path
from nfua_common import cli, config

POSITIONS = ("tray", "screen", "window", "mouse")

KEYS = {
    "history_size":   cli.Int(25, 1, 500, "unpinned items kept"),
    "pinned_limit":   cli.Int(100, 1, 500, "most items that can be pinned"),
    "size_budget_mb": cli.Int(256, 16, 4096, "disk budget of all unpinned items, in MB"),
    "persistence":    cli.Bool(True, "keep unpinned history across daemon restarts"),
    "excluded_apps":  cli.Names([], "window classes whose copies are not recorded"),
    "position":       cli.Word("tray", POSITIONS, "where the flyout opens"),
    "emoji_position": cli.Word("mouse", POSITIONS, "where the emoji and symbol picker opens"),
}


def path():
    """~/.config/nfua/clipboard/clipboard.json (`$NFUA_CLIPBOARD_CONFIG` names another file)."""
    return wire.config_file()


def read(p=None):
    return config.read(p or path())


def effective(cfg=None):
    """key -> the value in force: the file's when it is a valid one, else the default."""
    return cli.effective(KEYS, read() if cfg is None else cfg)


def write(key, val, p=None):
    """Atomic merge into the file on disk (other keys stay untouched)."""
    config.merge_write(p or path(), {key: val})
