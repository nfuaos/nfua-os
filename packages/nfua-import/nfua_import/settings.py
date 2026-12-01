"""Settings (`~/.config/nfua/import/settings.json`) read through `nfua_common.cli` keys, so
`--get / --set` and the window use the same table."""
import os
import re

from nfua_common import cli, config, paths

from . import CFG_APP

DEFAULT_PATTERN = "YYYY-MM-DD Name"
TOKENS = ("YYYY", "YY", "MM", "DD", "Name")
BAD_CHARS = re.compile(r'[\x00-\x1f\\:*?"<>|]')


def _pattern(v):
    v = str(v).strip().strip("/")
    if not v:
        raise ValueError("needs a folder pattern, e.g. %s" % DEFAULT_PATTERN)
    if BAD_CHARS.search(v):
        raise ValueError("a folder pattern cannot hold \\ : * ? \" < > | or control characters")
    if any(p in ("", ".", "..") for p in v.split("/")):
        raise ValueError("no empty, . or .. parts")
    return v


def _folder(v):
    v = str(v).strip()
    if v and not os.path.isabs(os.path.expanduser(v)):
        raise ValueError("needs a full path (or empty: the standard folder)")
    return v


KEYS = {
    "pictures": cli.Custom("", _folder, "where photos go (empty: the Pictures folder)", takes="a full path or empty"),
    "videos": cli.Custom("", _folder, "where videos go (empty: the Videos folder)", takes="a full path or empty"),
    "pattern": cli.Custom(DEFAULT_PATTERN, _pattern, "folder made for each group: YYYY YY MM DD Name, / for "
                          "subfolders (Name empty: the date part only)", takes="a pattern like " + DEFAULT_PATTERN),
    "gap_hours": cli.Num(4, 0, 720, "a new group starts after this many hours without photos (0: one group per day)"),
    "only_new": cli.Bool(True, "select only items not imported from this device before"),
    "delete_after": cli.Bool(False, "delete from the device after importing (only items whose copy is verified)"),
    "notify": cli.Bool(True, "a notification when an import ends"),
    "theme": cli.Word("follow", ("follow", "light", "dark"), "look: follow the apps setting, or light / dark"),
}


def path():
    return os.path.join(paths.config_dir(CFG_APP), "settings.json")


def load():
    return cli.effective(KEYS, config.read(path()))


def save(changes):
    """Check and write some keys (all or nothing)."""
    vals = {k: cli.parse(KEYS, k, v) for k, v in changes.items()}
    os.makedirs(os.path.dirname(path()), exist_ok=True)
    config.merge_write(path(), vals, replace_broken=True)
    return vals


def home():
    return os.path.realpath(os.path.expanduser("~"))


def user_dir(kind):
    """XDG user folder PICTURES / VIDEOS from user-dirs.dirs, else ~/Pictures / ~/Videos."""
    fallback = {"PICTURES": "Pictures", "VIDEOS": "Videos"}[kind]
    cfg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home(), ".config")
    try:
        with open(os.path.join(cfg, "user-dirs.dirs"), encoding="utf-8") as f:
            for line in f:
                m = re.match(r'\s*XDG_%s_DIR\s*=\s*"(.*)"\s*$' % kind, line)
                if m:
                    v = m.group(1).replace("$HOME", home())
                    if os.path.isabs(v) and os.path.realpath(v) != home():
                        return v
    except OSError:
        pass
    return os.path.join(home(), fallback)


def destinations(s=None):
    s = load() if s is None else s
    pic = os.path.expanduser(s.get("pictures") or "") or user_dir("PICTURES")
    vid = os.path.expanduser(s.get("videos") or "") or user_dir("VIDEOS")
    return {"photo": pic, "video": vid}
