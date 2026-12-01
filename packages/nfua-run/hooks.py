"""Settings keys, the settings file and the history (standard library only).

Files (folder: ~/.config/nfua/run, or the folder of $NFUA_RUN_CONFIG):
    config.json    the settings below (only keys that were changed are written)
    history.json   {"items": [...]} most recent first, no duplicates
"""

import os

import wire
from nfua_common import cli, config

APP = wire.APP
HISTORY_CAP = 26          # one line per letter a..z, as the familiar box keeps

KEYS = {
    "history": cli.Bool(True, "remember what was run (the drop-down list and inline completion)"),
    "history_size": cli.Int(HISTORY_CAP, 1, 100, "how many lines the history keeps"),
    "autocomplete": cli.Bool(True, "complete the typed text inline (history, known names, paths)"),
    "clear_history": cli.Action("empty the history now (`--do clear_history`, also `--clear-history`)"),
}


def config_file():
    return wire.config_dir("config.json")


def history_file():
    return os.path.join(os.path.dirname(config_file()), "history.json")


def settings(data=None):
    return cli.effective(KEYS, config.read(config_file()) if data is None else data)


# ------------------------------------------------------------------ history
def load_history():
    items = config.read(history_file()).get("items")
    if not isinstance(items, list):
        return []
    out = []
    for x in items:
        if isinstance(x, str) and x.strip() and x not in out and "\n" not in x:
            out.append(x)
    return out


def add_history(text, size=None):
    """Put `text` first (an older copy goes away), cut to the size. Returns the new list."""
    text = text.strip()
    if not text or "\n" in text:
        return load_history()
    s = settings()
    if not s["history"]:
        return load_history()
    size = size or s["history_size"]
    items = [text] + [x for x in load_history() if x != text]
    items = items[:size]
    try:
        config.merge_write(history_file(), {"items": items}, replace_broken=True)
    except OSError:
        pass
    return items


def clear_history():
    try:
        config.merge_write(history_file(), {"items": []}, replace_broken=True)
    except OSError as e:
        raise ValueError("cannot clear the history: %s" % e)


def write_setting(key, value):
    """--set while the dialog is not open (and the open dialog's own path, after it applied)."""
    config.merge_write(config_file(), {key: value})
    if key == "history_size":
        items = load_history()
        if len(items) > value:
            config.merge_write(history_file(), {"items": items[:value]}, replace_broken=True)


def do(name, arg=None):
    """--do with the box closed (cli.Action); the open box runs RunDialog.do_action."""
    if name == "clear_history":
        clear_history()


def stopped_state():
    from nfua_common import theme
    return dict({"visible": False, "history_items": len(load_history())},
                **theme.status_fields("apps", has_light=True))
