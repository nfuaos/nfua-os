"""What to back up, where, how long to keep it, when: one flat settings file
(`~/.config/nfua/backup/settings.json`) read through `nfua_common.cli` keys, so `--get / --set`
and the window use the same table.

The drive's identity (filesystem UUID or network source + the folder inside it) is kept apart in
`drive.json`: it is written when a target is chosen and is never typed by hand.
"""
import os
import re

from nfua_common import cli, config, paths

from . import CFG_APP

MY_FILES = ("Documents", "Pictures", "Music", "Videos", "Desktop", "Downloads")
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

# "Settings": the whole config folder (NFUA's own settings are in ~/.config/nfua) and the
# dot-files programs read at sign-in. Extra dot-folders the user may tick.
SETTINGS_ITEMS = (".config", ".local/share/applications", ".local/share/fonts", ".bashrc", ".profile",
                  ".bash_aliases", ".xsessionrc", ".gitconfig")
SETTINGS_EXTRA = {
    "keyrings": (".local/share/keyrings", "Saved passwords (keyrings)"),
    "ssh": (".ssh", "SSH keys"),
    "gnupg": (".gnupg", "GnuPG keys"),
    "mozilla": (".mozilla", "Firefox profiles"),
    "thunderbird": (".thunderbird", "Thunderbird profiles"),
}

# Never worth a copy: caches, the trash, game libraries, virtual machine disks, build trees.
# Anchored ones ("/x") are relative to the home folder; the others match anywhere.
DEFAULT_EXCLUDES = (
    "/.cache/", "/.local/share/Trash/", "/.thumbnails/",
    "/.local/share/Steam/", "/.steam/", "steamapps/", "/.var/app/*/cache/",
    "/.local/share/containers/", "/.local/share/gnome-boxes/", "/VirtualBox VMs/", "/.local/share/libvirt/",
    "*.vdi", "*.vmdk", "*.qcow2", "*.vhd", "*.vhdx",
    "node_modules/", "__pycache__/", "/.npm/", "/.cargo/registry/", "/.rustup/", "/.gradle/caches/",
    "Cache/", "Code Cache/", "GPUCache/", "ShaderCache/", "GrShaderCache/", "/.config/*/Crash Reports/",
    "/.local/share/recently-used.xbel", "/.xsession-errors*", "*.tmp", "*.swp", "*~",
)


def _hhmm(v):
    if not isinstance(v, str) or not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", v.strip()):
        raise ValueError("needs a time HH:MM (24 hours)")
    h, m = v.strip().split(":")
    return "%02d:%02d" % (int(h), int(m))


def _extras(v):
    v = cli.Names([]).parse(v)
    bad = [x for x in v if x not in SETTINGS_EXTRA]
    if bad:
        raise ValueError("unknown: %s (known: %s)" % (", ".join(bad), ", ".join(SETTINGS_EXTRA)))
    return v


KEYS = {
    "kind": cli.Word("folders", ("folders", "encrypted"), "backup type: plain folders (default) or encrypted "
                                                          "(restic; the password is kept in the keyring)"),
    "target": cli.Text("", "the folder or drive the backups go to (empty: not chosen yet)", max=4096),
    "my_files": cli.Names(list(MY_FILES), "folders of the home folder under \"My files\"", max=4096),
    "settings": cli.Bool(True, "back up settings (~/.config and the sign-in dot-files)"),
    "settings_extra": cli.Custom([], _extras, "extra settings: " + ", ".join(SETTINGS_EXTRA),
                                 takes="a list of: " + ", ".join(SETTINGS_EXTRA)),
    "everything": cli.Bool(False, "back up the whole home folder (with the standard excludes)"),
    "custom": cli.Names([], "more folders (any path)", max=4096),
    "excludes": cli.Names([], "own exclude patterns (rsync form: name, dir/, /from-home, *.ext)", max=4096),
    "keep_last": cli.Int(10, 1, 1000, "always keep the newest N versions"),
    "keep_daily": cli.Int(7, 0, 3650, "and one a day for N days"),
    "keep_weekly": cli.Int(4, 0, 520, "and one a week for N weeks"),
    "keep_monthly": cli.Int(12, 0, 1200, "and one a month for N months"),
    "schedule": cli.Word("off", ("off", "hourly", "daily", "weekly"), "back up on its own (a user timer)"),
    "schedule_time": cli.Custom("19:00", _hhmm, "time of the daily / weekly backup", takes="HH:MM"),
    "schedule_day": cli.Word("mon", DAYS, "day of the weekly backup"),
    "wait_minutes": cli.Int(120, 0, 1440, "a scheduled backup waits this long for the drive, "
                                          "Game Mode or power saving to end"),
    "notify": cli.Bool(True, "a notification when a backup ends or fails"),
    "theme": cli.Word("follow", ("follow", "light", "dark"), "look: follow the apps setting, or light / dark"),
}
SCHEDULE_KEYS = ("schedule", "schedule_time", "schedule_day")


def path():
    return os.path.join(paths.config_dir(CFG_APP), "settings.json")


def drive_path():
    return os.path.join(paths.config_dir(CFG_APP), "drive.json")


def load():
    """Settings in force: defaults + the file (bad values fall back to the default)."""
    return cli.effective(KEYS, config.read(path()))


def save(changes):
    """Check and write some keys (all or nothing)."""
    vals = {k: cli.parse(KEYS, k, v) for k, v in changes.items()}
    os.makedirs(os.path.dirname(path()), exist_ok=True)
    config.merge_write(path(), vals, replace_broken=True)
    return vals


def home():
    return os.path.realpath(os.path.expanduser("~"))


def sources(s, home_dir=None):
    """[(kind, path)] of what to back up: kind 'home' = a path relative to the home folder
    ('' = all of it), 'root' = an absolute path outside the home folder."""
    h = home_dir or home()
    out = []
    if s.get("everything"):
        out.append(("home", ""))
    else:
        for n in s.get("my_files") or []:
            out.append(("home", n.strip("/")))
        if s.get("settings"):
            out += [("home", x) for x in SETTINGS_ITEMS]
            out += [("home", SETTINGS_EXTRA[x][0]) for x in s.get("settings_extra") or [] if x in SETTINGS_EXTRA]
    for c in s.get("custom") or []:
        p = os.path.realpath(os.path.expanduser(c))
        if p == h or p.startswith(h + os.sep):
            rel = os.path.relpath(p, h)
            out.append(("home", "" if rel == "." else rel))
        else:
            out.append(("root", p))
    seen, res = set(), []
    if ("home", "") in out:                                     # all of home covers every home item
        out = [x for x in out if x[0] == "root"] + [("home", "")]
    for x in out:
        if x not in seen:
            seen.add(x)
            res.append(x)
    return res


def present_sources(src, home_dir=None):
    """Only the sources that exist now (a missing Music folder is no error)."""
    h = home_dir or home()
    out = []
    for kind, p in src:
        full = os.path.join(h, p) if kind == "home" else p
        if os.path.lexists(full):
            out.append((kind, p))
    return out


def excludes(s):
    return list(DEFAULT_EXCLUDES) + [x for x in (s.get("excludes") or []) if x.strip()]
