"""Outside hooks (2026-11-14; on nfua_common.cli since 2026-11-15): what other programs may
read and set.  No Qt, no core: run.py loads this for its hook words and must stay fast.

Command line (run.py; README "Outside hooks"): --status, --get KEY, --set KEY VALUE |
KEY=VALUE [KEY=VALUE ...], exit 0 done / 1 refused / 2 usage (nfua_common's rule).

Socket lines (one line in, the running Explorer answers one line):
    STATUS                   -> {json}                                  (nfua_common.cli)
    GET key                  -> "OK <json>"            or "ERR <reason>"
    SET key <json>           -> "OK <json>"            or "ERR <reason>"
    SETMANY <json object>    -> "OK <json object>"     or "ERR <reason>"   all or nothing
    PROPS:COPY\tp1\x1fp2...  -> "OK COPY <n>"          or "ERR <reason>"
    PROPS:CUT\tp1\x1fp2...   -> "OK CUT <n>"           or "ERR <reason>"
    PROPS:PASTE\t<folder>    -> "OK PASTE <n>"         or "ERR <reason>"
    PROPS:EXTRACT\tarchive[\x1fdest]   -> "OK EXTRACT 1"   or "ERR <reason>"
    PROPS:COMPRESS\tout.zip\x1fp1...   -> "OK COMPRESS <n>" or "ERR <reason>"
(the window lines OPEN / QUIT / PROPS / PROPS:CFG are in explorer.py `serve`).
"""

import json
import os

import exwire as wire                                # the library path lines; before any library import
from nfua_common import cli, config

APP = wire.APP
VIEWS = ("xlarge", "large", "medium", "small", "list", "details")
SORT_COLS = ("name", "date", "type", "size")
WRITE_STEPS = (64, 128, 256, 512, 1024, 0, -1)       # same as core.FileJob.WRITE_STEPS
WRITE_DEPTHS = (1, 2, 3, 4, 5, 6, 7, 8)
_BOOL = cli.Bool(False)


def _sort(v):
    """Command-line text (`date,desc`, `[1, 1]`) or the stored list -> [column 0..3, 0/1]."""
    if isinstance(v, str):
        t = v.strip()
        if t.startswith("["):
            try:
                v = json.loads(t)
            except ValueError:
                raise ValueError("bad sort value")
        else:
            parts = [x.strip().lower() for x in t.split(",")]
            if len(parts) == 1:
                parts.append("asc")
            if len(parts) != 2 or parts[1] not in ("asc", "desc", "0", "1"):
                raise ValueError("sort needs COLUMN[,asc|desc]; columns: " + ", ".join(SORT_COLS))
            col = SORT_COLS.index(parts[0]) if parts[0] in SORT_COLS else parts[0]
            v = [col, parts[1] in ("desc", "1")]
    if not isinstance(v, (list, tuple)) or len(v) != 2:
        raise ValueError("sort needs [column, descending]")
    try:
        col = int(v[0])
        desc = _BOOL.parse(v[1])
    except (TypeError, ValueError):
        raise ValueError("sort needs [column 0..3, descending 0/1]")
    if isinstance(v[0], bool) or not 0 <= col <= 3:
        raise ValueError("sort column must be 0..3 or one of: " + ", ".join(SORT_COLS))
    return [col, int(desc)]


def _one_of(allowed):
    def parse(v):
        try:
            if isinstance(v, bool) or (isinstance(v, float) and v != int(v)):
                raise ValueError
            n = int(v.strip()) if isinstance(v, str) else int(v)
        except (TypeError, ValueError, AttributeError):
            n = None
        if n not in allowed:
            raise ValueError("must be one of: " + ", ".join(str(x) for x in allowed))
        return n
    return parse


PIN_SEPARATOR = "---"                                # same as widgets.SEPARATOR: a line among the pinned folders
MAX_PINS = 200


def default_pins():
    """Quick access of a settings file that has no "pins" yet: the usual folders that exist."""
    home = os.path.expanduser("~")
    pins = [p for p in (os.path.join(home, n) for n in ("Desktop", "Downloads", "Documents", "Pictures")) if os.path.isdir(p)]
    return pins


def _pins(v):
    """Command-line text (a JSON list) or the stored list -> the checked list of Quick access.
    Rule: every entry is text and an ABSOLUTE path (written tidy: no "..", no doubled or
    trailing slash) or the separator "---"; no folder twice; at most 200 entries.  A folder
    need NOT exist: pins on a drive or share that is not connected right now are kept (the
    navigation pane shows only the ones that exist)."""
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            raise ValueError("pins needs a JSON list of absolute folder paths")
    if not isinstance(v, list):
        raise ValueError("pins needs a JSON list of absolute folder paths")
    if len(v) > MAX_PINS:
        raise ValueError("pins: at most %d entries" % MAX_PINS)
    out = []
    for p in v:
        if p == PIN_SEPARATOR:
            out.append(p)
            continue
        if not isinstance(p, str) or not p.startswith("/") or "\0" in p or "\n" in p or "\r" in p:
            raise ValueError("pins: not an absolute folder path: %s" % json.dumps(p)[:80])
        p = os.path.normpath(p)
        if p.startswith("//"):
            p = p[1:]
        if p in out:
            raise ValueError("pins: listed twice: %s" % p[:80])
        out.append(p)
    return out


KEYS = {
    "pins": cli.Custom(default_pins(), _pins, "Quick access: the pinned folders in order (\"---\" = separator line)",
                       takes="JSON list of absolute folder paths"),
    "show_hidden": cli.Bool(False, "Hidden items are listed"),
    "show_ext": cli.Bool(True, "File name extensions are shown"),
    "hide_empty_drives": cli.Bool(False, "Hide empty drives in This PC"),
    "view": cli.Word("details", VIEWS, "Default view of folders without their own choice"),
    "sort": cli.Custom([0, 0], _sort, "Default sort order of folders without their own choice",
                       takes="COLUMN[,asc|desc] (name, date, type, size) or [column, descending]"),
    "folders_first": cli.Bool(True, "Folders stay on top, also when sorting descending"),
    "folder_previews": cli.Bool(True, "Folder icons show a picture of their contents"),
    "nav_visible": cli.Bool(True, "Navigation pane is shown"),
    "confirm_trash": cli.Bool(True, "Ask before moving items to the Recycle Bin"),
    "index_search": cli.Bool(True, "Search uses the shell's Search index"),
    "autoscroll": cli.Bool(True, "Middle click starts autoscroll"),
    "double_click_up": cli.Bool(True, "Double-click empty space to go up one folder"),
    "folder_icons": cli.Word("classic", ("classic", "esports"), "Folder icon set: classic (rounded) or esports "
                                                                 "(sharp chamfered corners)"),
    "menu_tools": cli.Bool(True, "Right-click menus show \"Edit this menu\" and \"Arrange this menu...\" "
                                 "(Shift+right-click always shows them)"),
    "resolve_convert_menu": cli.Word("auto", ("auto", "always", "off"),
                                     "Show 'Convert for DaVinci Resolve...' on video files: auto (when Resolve "
                                     "is installed), always, or off"),
}

# the copy window's own file (copydialog.py set KEY VALUE)
COPY_KEYS = {
    "classic": cli.Bool(False, "Original plain progress windows instead of the full copy window"),
    "more_details": cli.Bool(False, "Copy window opens with More details"),
    "write_step": cli.Custom(64, _one_of(WRITE_STEPS), "MB sent to the disk at a time for big files; 0 = RAM cache, -1 = plain copier",
                             takes=", ".join(str(x) for x in WRITE_STEPS)),
    "write_depth": cli.Custom(3, _one_of(WRITE_DEPTHS), "Steps being written at once (1..8)", takes="1..8"),
    "parallel": cli.Bool(False, "Copy queue: all operations at once instead of one after another"),
    "flush_moves": cli.Bool(True, "Moves between drives delete originals only once the copies are on disk"),
}


def parse(key, value, keys=KEYS):
    """The checked value for `key` (from text or from JSON); ValueError (cli.Bad) says why not."""
    return cli.parse(keys, key, value)


def settings_of(data, keys=KEYS):
    """Current value of every key, defaults filled in; a broken stored value shows the default."""
    return cli.effective(keys, data)


# ------------------------------------------------------------------ files and socket

def config_path():
    """`$NFUA_EXPLORER_CONFIG`, else `~/.config/nfua/explorer/config.json` (exwire.config_file)."""
    return wire.config_file()


def copy_prefs_path():
    return wire.config_file("copydialog.json")


server_path = wire.server_path
ask = wire.ask


def fence():
    """NFUA_EXPLORER_FENCE=<folder> (tests): the copy / cut / paste commands refuse every path
    outside that folder."""
    f = wire.env("FENCE")
    return os.path.realpath(f) if f else None


def fenced_out(path):
    f = fence()
    if not f:
        return False
    rp = os.path.realpath(path)
    return not (rp == f or rp.startswith(f + os.sep))


def stopped_state():
    """The status fields that are not settings, for when no Explorer runs (run.py --status)."""
    return dict({"windows": [], "jobs": [],
                 "copy_window": settings_of(config.read(copy_prefs_path()), COPY_KEYS),
                 "config": config_path(), "socket": server_path(), "options_dialog": None},
                **wire.theme_status())
