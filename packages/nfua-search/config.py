"""Settings for Search (nfua-search): built-in defaults merged with ~/.config/nfua/search/config.json.

Only changed keys need to be in config.json.  The daemon watches the file; saving applies at
once.  Exclusions are compiled into an `Excluder` here so the indexer, the query engine and the
settings window all decide "is this path indexed?" with the same code.

Folders (nfua_common.paths layout, since the rename's phase 4): ~/.config/nfua/search,
~/.local/share/nfua/search (history), ~/.cache/nfua/search (the index).  install.py moves the old
folders there once (see `OLD_DIRS`; no link is left at the old names); until then (an install
that has not run yet) the old folder is used when only it exists.

Environment overrides (used by the tests so nothing touches the real setup), each NFUA_SEARCH_<X>:
  CONFIG_DIR, CACHE_DIR, DATA_DIR, RUNTIME_DIR, SOCKET, FLYOUT_SOCKET
"""
import copy
import fcntl
import fnmatch
import getpass
import glob
import json
import os
import re
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
HOME = os.path.expanduser("~")
UID = os.getuid()
APP = "search"                       # the app's name under the library's folders (nfua/<APP>)
NAME = "nfua-search"                 # sockets, lock, journal, window class
ENV_PREFIX = "NFUA_SEARCH_"
ENV_PREFIXES = (ENV_PREFIX,)


def _legacy_names(app, kind="folder"):
    try:
        import libpath  # noqa: F401
        from nfua_common import apps
        return [n for n in apps.names(app, kind) if n != app]
    except Exception:                                    # noqa: BLE001
        return []


def _legacy_runtime(short):
    try:
        import libpath  # noqa: F401
        from nfua_common import legacy
        return legacy.old("runtime", "nfua/" + short)
    except Exception:                                    # noqa: BLE001
        return []


def _legacy_exclude_paths():
    """Pre-rebrand exclusion paths derived dynamically from nfua_common.apps."""
    out = []
    for app, base, suffix in (
        ("nfua-clipboard", "~/.local/share", ()),
        ("nfua-actioncenter", "~/.local/share", ()),
        ("nfua-search", "~/.local/share", ()),
        ("nfua-search", "~/.config", ()),
        ("nfua-search", "~/.cache", ()),
        ("nfua-overlay", "~/.local/share", ()),
        ("nfua-overlay", "~/.cache", ()),
        ("nfua-taskbar", "~/.config", ("calendars.json",)),
        ("nfua-startup", "~/.config", ("backups",)),
    ):
        for old in _legacy_names(app, "folder"):
            out.append("/".join([base, old, *suffix]))
    return out


def _legacy_path_map():
    mapping = {}
    for app in ("nfua-clipboard", "nfua-actioncenter", "nfua-search", "nfua-taskbar", "nfua-startup", "nfua-overlay"):
        short = app.split("-", 1)[1]
        for old in _legacy_names(app, "folder"):
            for base in ("~/.config", "~/.local/share", "~/.cache", "~/.local/state"):
                mapping[f"{base}/{old}"] = f"{base}/nfua/{short}"
    return mapping


_OLD_NAMES = _legacy_names(NAME, "folder")
OLD_NAME = _OLD_NAMES[0] if _OLD_NAMES else ""


def env(key, default=None):
    """$NFUA_SEARCH_<KEY>, else DEFAULT (empty counts as unset)."""
    return os.environ.get(ENV_PREFIX + key) or default


def _base(xdg, *default):
    return os.environ.get(xdg) or os.path.join(HOME, *default)


# kind: (XDG base, the new folder, any old folder)
_BASES = {"config": _base("XDG_CONFIG_HOME", ".config"), "data": _base("XDG_DATA_HOME", ".local", "share"),
          "cache": _base("XDG_CACHE_HOME", ".cache")}
NEW_DIRS = {k: os.path.join(b, "nfua", APP) for k, b in _BASES.items()}
OLD_DIRS = {k: os.path.join(b, OLD_NAME) for k, b in _BASES.items()} if OLD_NAME else {}


def _dir(key, kind):
    """The override, else the new folder, else the old one while only it exists (not moved yet)."""
    o = env(key)
    if o:
        return o
    new, old = NEW_DIRS[kind], OLD_DIRS.get(kind)
    return old if old and not os.path.lexists(new) and os.path.isdir(old) else new


CONFIG_DIR = _dir("CONFIG_DIR", "config")
CACHE_DIR = _dir("CACHE_DIR", "cache")
DATA_DIR = _dir("DATA_DIR", "data")
RUNTIME_DIR = env("RUNTIME_DIR") or os.environ.get("XDG_RUNTIME_DIR") or "/tmp"

CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
INDEX_DB = os.path.join(CACHE_DIR, "index.db")        # names, folders, sizes, dates (rebuildable)
CONTENT_DB = os.path.join(CACHE_DIR, "content.db")    # words inside files + typo dictionary (rebuildable)
USAGE_DB = os.path.join(DATA_DIR, "usage.db")         # what was opened / searched (not rebuildable)
STATUS_FILE = os.path.join(RUNTIME_DIR, f"{NAME}-{UID}.status.json")
SOCKET = env("SOCKET") or os.path.join(RUNTIME_DIR, f"{NAME}-{UID}.sock")
FLYOUT_SOCKET = env("FLYOUT_SOCKET") or os.path.join(RUNTIME_DIR, f"{NAME}-flyout-{UID}.sock")
# the old names of the sockets: never created; clients still try them as a fallback, and a
# link an earlier build left to the new socket is removed when that socket closes
OLD_SOCKET = os.path.join(RUNTIME_DIR, f"{OLD_NAME}-{UID}.sock") if OLD_NAME else SOCKET
OLD_FLYOUT_SOCKET = os.path.join(RUNTIME_DIR, f"{OLD_NAME}-flyout-{UID}.sock") if OLD_NAME else FLYOUT_SOCKET
# the flyout's systemd user unit (fixed name + description of the shell's units table, 2026-11-20)
FLYOUT_UNIT = "nfua-search-flyout"
FLYOUT_UNIT_DESC = "Search box (Win+S)"
OLD_FLYOUT_UNITS = (f"{OLD_NAME}-flyout",) if OLD_NAME else ()   # retired unit name: stopped on every start
LOCK_FILE = os.path.join(RUNTIME_DIR, f"{NAME}-{UID}.lock")


def unlink_old(old, new):
    """Remove a link at an old socket name that an earlier build made to NEW (only while it points there)."""
    try:
        if os.path.islink(old) and os.readlink(old) in (new, os.path.basename(new)):
            os.unlink(old)
    except OSError:
        pass


OWN_DIRS = sorted({CONFIG_DIR, CACHE_DIR, DATA_DIR, *NEW_DIRS.values(), *OLD_DIRS.values()})
# other apps' private files that are never indexed, whatever config.json lists: the taskbar's
# calendar accounts (new folder first, plus any legacy folder from the transition table)
PRIVATE_PATHS = tuple(
    [os.path.join(_BASES["config"], "nfua", "taskbar", "calendars.json")]
    + [os.path.join(_BASES["config"], old, "calendars.json") for old in _legacy_names("nfua-taskbar", "folder")]
)

DEFAULTS = {
    # Where to look.  Globs; every match that is a folder becomes an indexed location.
    # /run/media, /media and /mnt entries only count while something is mounted there.  Network
    # shares (e.g. "/mnt/shares/*") are added by the user in Search settings > Add a location.
    "locations": ["~", "/run/media/{user}/*", "/media/{user}/*"],
    # Per-location switches, keyed by the location's path:
    #   {"/mnt/shares/Photos": {"enabled": false}, "/run/media/user/Games": {"content": false}}
    "location_options": {},

    "content": {
        "enabled": True,
        "network": False,             # read file contents over network shares too
        "max_text_kb": 1024,          # plain text / code: larger files are indexed by name only
        "max_doc_mb": 64,             # PDF / office documents: larger ones by name only
        "max_words_kb": 512,          # at most this much extracted text is indexed per file
        "timeout_s": 20,              # per document (pdftotext, catdoc)
        "pdf_pages": 400,
        # extensions read as plain text (files without one of these are sniffed when small)
        "text_ext": ["txt", "md", "markdown", "rst", "log", "csv", "tsv", "json", "jsonl", "xml", "yml", "yaml",
                     "toml", "ini", "cfg", "conf", "desktop", "service", "timer", "rules", "nfo", "srt", "vtt",
                     "ass", "sub", "tex", "bib", "org", "adoc", "diff", "patch", "m3u", "m3u8", "cue", "url",
                     "reg", "inf", "properties",
                     "py", "pyw", "js", "mjs", "cjs", "ts", "tsx", "jsx", "c", "h", "cc", "cpp", "cxx", "hpp",
                     "hh", "cs", "java", "kt", "go", "rs", "rb", "php", "pl", "pm", "lua", "sh", "bash", "zsh",
                     "fish", "ps1", "bat", "cmd", "vbs", "sql", "r", "m", "swift", "dart", "scala", "hs", "ml",
                     "clj", "ex", "exs", "erl", "asm", "s", "ino", "glsl", "hlsl", "vert", "frag", "css", "scss",
                     "less", "html", "htm", "xhtml", "vue", "svelte", "svg", "qml", "ui", "cmake", "mk", "make",
                     "gradle", "dockerfile", "tf", "nix", "el", "vim", "awk", "sed", "gd", "qss", "pro", "pri",
                     "spec", "rc", "ahk", "au3", "nsi", "iss", "gitignore", "gitattributes", "editorconfig"],
        "sniff_unknown_kb": 256,      # files with an unknown / no extension: read when this small and textual
        "skip_private": True,         # files only their owner may read (mode 0600 / inside a 0700 folder):
                                      # listed by name, content never read
    },

    # --- what is never indexed -------------------------------------------------------------
    # Folder or file NAMES skipped wherever they are (shell patterns allowed).
    "exclude_names": [
        ".git", ".svn", ".hg", ".bzr", "node_modules", "__pycache__", ".cache", ".venv", "venv", ".tox",
        ".mypy_cache", ".pytest_cache", ".ruff_cache", ".gradle", ".m2", ".npm", ".yarn", ".pnpm-store",
        ".cargo", ".rustup", ".nuget", ".dotnet", "site-packages", ".ipynb_checkpoints",
        "Cache", "cache", "Caches", "Code Cache", "GPUCache", "ShaderCache", "GrShaderCache", "DawnCache",
        "CachedData", "Service Worker", "CacheStorage", "blob_storage", "IndexedDB", "Local Storage",
        "Session Storage", "Crashpad", "Crash Reports", "shadercache", "steamapps", "compatdata",
        ".nfua-overlay-incoming", ".nfua-overlay-rec-*",
        "$RECYCLE.BIN", "$Recycle.Bin", "System Volume Information", "lost+found", ".Trash", ".Trash-*",
        ".Trashes", ".thumbnails", ".fseventsd", ".Spotlight-V100", ".TemporaryItems", "$WinREAgent",
        "$SysReset", "Config.Msi", "MSOCache",
        # secrets
        ".ssh", ".gnupg", ".pki", ".password-store", ".aws", ".azure", ".kube", ".docker", "keyrings",
        ".mozilla", ".thunderbird",
    ],
    # File names never listed at all (temporary / lock / system litter).
    "exclude_files": [
        "*.tmp", "*.temp", "*.swp", "*.swo", "*~", "~$*", ".~lock.*#", "*.crdownload", "*.part", "*.partial",
        "*.!qB", "*.pyc", "*.pyo", "*.o", "*.obj", "*.class", "desktop.ini", "Thumbs.db", "ehthumbs.db",
        ".DS_Store", "._*", "pagefile.sys", "swapfile.sys", "hiberfil.sys", "swapfile",
        ".directory", "core.[0-9]*", "*.dmp",
    ],
    # Full paths skipped (shell patterns; ~ = home; {root}/ = top of any indexed drive).
    "exclude_paths": [
        "~/.steam", "~/.local/share/Steam", "~/.local/share/Trash", "~/.local/share/keyrings",
        "~/.local/share/icons", "~/.local/share/fonts", "~/.local/share/flatpak", "~/.local/lib",
        "~/.local/share/gvfs-metadata", "~/.local/share/recently-used.xbel*", "~/.local/state",
        "~/.local/share/nfua/clipboard", "~/.local/share/nfua/actioncenter", "~/.local/share/nfua/search",
        "~/.local/share/nfua/overlay", "~/.cache/nfua/overlay",
        "~/.config/nfua/search", "~/.cache/nfua/search", "~/.config/nfua/taskbar/calendars.json",
        "~/.config/nfua/startup/backups",
        *_legacy_exclude_paths(),
        "~/.local/share/xorg", "~/.local/share/user-session-migration", "~/.local/share/pki",
        "~/.config/pulse", "~/.config/dconf", "~/.config/ibus", "~/.config/procps",
        "~/.icons", "~/.themes", "~/.fonts", "~/.var/app/*/cache", "~/.var/app/*/.cache", "~/snap/*/common/.cache",
        "~/.config/google-chrome*", "~/.config/chromium*", "~/.config/BraveSoftware",
        "~/.config/Code", "~/.config/discord", "~/.config/obs-studio/logs",
        "~/.local/opt/ungoogled-chromium",
        "~/.config/homeassistant", "~/.config/gh", "~/.config/rclone", "~/.config/gcloud", "~/.config/op",
        "~/.config/keepassxc", "~/.config/Bitwarden*", "~/.config/sops",
        "~/.netrc", "~/.git-credentials", "~/.pgpass", "~/.npmrc", "~/.pypirc", "~/.Xauthority", "~/.ICEauthority",
        "~/.arduino15", "~/.nv", "~/.parsec", "~/.parsec-persistent",
        "~/.xsession-errors*", "~/.wget-hsts", "~/.bash_history", "~/.python_history", "~/.lesshst", "~/.viminfo",
        "~/.sudo_as_admin_successful",
        # a Linux system at the top of a drive (bootable clones): keep only the user's own folders
        "{root}/bin", "{root}/boot", "{root}/dev", "{root}/etc", "{root}/lib", "{root}/lib32", "{root}/lib64",
        "{root}/libx32", "{root}/media", "{root}/mnt", "{root}/opt", "{root}/proc", "{root}/root", "{root}/run",
        "{root}/sbin", "{root}/snap", "{root}/srv", "{root}/sys", "{root}/tmp", "{root}/usr", "{root}/var",
        # another OS system at the top of a drive (matched case-insensitively on drive roots)
        "{root}/windows", "{root}/Program Files", "{root}/Program Files (x86)", "{root}/ProgramData",
        "{root}/Recovery", "{root}/PerfLogs", "{root}/Documents and Settings", "{root}/Users/*/AppData",
        "{root}/Users/All Users", "{root}/Users/Default", "{root}/Users/Default User", "{root}/msdownld.tmp",
    ],
    "skip_wine_prefixes": True,       # folders holding drive_c + system.reg (Proton / Wine prefixes)
    "skip_marked": True,              # folders holding CACHEDIR.TAG, .nosearch or .noindex
    "skip_browser_profiles": True,    # folders that are a browser / Electron profile (cookies, saved logins)
    "index_hidden": True,             # dot files / dot folders are indexed (ranked lower) unless excluded above

    # --- live updates and background work -----------------------------------------------------
    "watch": {
        "enabled": True,
        "max_watches": 300000,        # inotify watches searchd may use (also capped to 80 % of the kernel limit)
        "debounce_ms": 250,
    },
    "pause": {
        "fullscreen": True,           # background indexing waits while a full-screen window is in front
        "cpu_percent": 40,            # ... and while the whole CPU is busier than this (0 = never)
        "resume_after_s": 20,         # stay paused this long after the reason is gone
    },
    "nightly": "03:30",               # full re-check of every location ("" = never)
    "network_deep_days": 7,           # network shares get the full (every file) re-check this often
    "offline_keep_days": 60,          # forget a drive's entries after it has been gone this long

    # --- results --------------------------------------------------------------------------------
    "results": {
        "per_group": 5,
        "history": True,              # remember recent searches and what was opened (ranking)
        "short_query": 3,             # up to this many letters: apps and settings go even further above files
        "app_bonus": 30,              # an app outranks a file that matches equally well
        "setting_bonus": 20,
    },
    "web": {
        "enabled": True,
        "url": "https://www.google.com/search?q={q}",
        "command": ["google-chrome"],
    },
    "flyout": {
        "width": 790,                 # logical px (1 px = 2 screen px at 200 %): the Full layout
        "height": 646,
        # "auto" = Full (width x height above) on a big work area, Compact when the logical work area
        # (the screen minus the taskbar) is narrower than 1280 or lower than 800 px; "full" / "compact"
        # = always that one.  Compact: one narrow list (~440 px), the preview pane hidden until > or
        # Right Arrow opens it (Left / Esc closes it), at most 78 % of the work area high, tighter rows.
        # Read at every opening (nfua-search --set flyout.layout VALUE; placement.layout_mode).
        "layout": "auto",
        "top_apps": 6,
        "recent": 8,
        "admin_confirm": True,        # ask before "Run as administrator"
    },
    "log_level": "info",

    # --- memory (Low-RAM, 2026-11-26) ------------------------------------------------------------
    # "auto" = capped while NFUA Startup's Low-RAM session profile is applied (its config.json
    # "profile" = "low-ram"), else today's values; "on" = always capped; "off" = never.
    # What the cap changes: LIMITS / CAPPED_SETTINGS below.
    "memory_cap": "auto",
}
MEMORY_CAP_CHOICES = ("auto", "on", "off")
LAYOUT_CHOICES = ("auto", "full", "compact")    # flyout.layout

# What Search holds in memory: {name: (today's value = the Full profile, the capped value, what)}.
# Full must stay exactly these numbers (tests/memcap_test.py checks them against the code they
# replaced); the capped column is for 4 GB machines.
LIMITS = {
    "pool": (4, 1, "idle database connection sets searchd keeps for the next request"),
    "content_workers": (4, 1, "searchd threads that look up words inside files beside the name look-up"),
    "read_cache_kb": (16000, 2000, "SQLite page cache of each search connection to index.db (KiB)"),
    "mmap_mb": (256, 0, "index.db mapped into each search connection (MB; resident file pages)"),
    "small_cache_kb": (8000, 1000, "SQLite page cache of the content.db and short connections (KiB)"),
    "write_cache_kb": (48000, 8000, "SQLite page cache of the indexer's index.db writer (KiB)"),
    "snippet_cache": (200, 20, "searchd: preview excerpts kept"),
    "calc_cache": (500, 50, "calculator answers kept"),
    "path_cache": (5000, 1000, "indexer: document paths kept while reading contents"),
    "tool_as_mb": (2048, 512, "address-space limit of pdftotext / catdoc / xls2csv / catppt (MB)"),
    "thumbs": (80, 8, "flyout: preview pictures kept"),
    "icons": (0, 200, "flyout: icon pictures kept (0 = no limit)"),
    "thumb_threads": (2, 1, "flyout: threads making preview pictures"),
}
# Settings the cap lowers (the smaller of config.json's value and this one is in force).
CAPPED_SETTINGS = {
    ("watch", "max_watches"): 20000,       # inotify watches (kernel memory, ~1 KB each)
    ("content", "max_text_kb"): 256,       # larger text files: by name only
    ("content", "max_doc_mb"): 16,         # larger PDF / office documents: by name only
    ("content", "max_words_kb"): 128,      # text indexed per file
    ("content", "pdf_pages"): 100,
}
FULL_LIMITS = {k: v[0] for k, v in LIMITS.items()}
CAPPED_LIMITS = {k: v[1] for k, v in LIMITS.items()}
LOW_RAM_PROFILE = "low-ram"


def startup_config_file():
    """NFUA Startup's settings file (where `--profile apply` records the session profile): the
    library's place ~/.config/nfua/startup/config.json, the folder of its old name while only that
    one exists (as config.py's own folders)."""
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    new, old = os.path.join(base, "nfua", "startup"), os.path.join(base, "autorunstuner")
    use = old if not os.path.lexists(new) and os.path.isdir(old) else new
    return os.path.join(use, "config.json")


def startup_watch_dirs():
    """The folders to watch so a session profile applied in NFUA Startup is seen at once: the folder
    of startup_config_file() when it is there, and, while the new-name folder is not there yet (NFUA
    Startup never applied a profile on this machine), the nearest folder above it that exists, so its
    creation by the first-ever `--profile apply` is seen too.  Nothing is created."""
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    new = os.path.join(base, "nfua", "startup")
    out = []
    cur = os.path.dirname(startup_config_file())
    if os.path.isdir(cur):
        out.append(cur)
    if not os.path.isdir(new):
        up = os.path.dirname(new)
        while not os.path.isdir(up) and os.path.dirname(up) != up:
            up = os.path.dirname(up)
        out.append(up)
    return out


def startup_profile(path=None):
    """The session profile NFUA Startup last applied ("full", "low-ram", "headless"), or None: never
    applied, undone, NFUA Startup not installed, a file that cannot be read.  Read-only.
    (Library candidate: nfua_common.profile.applied().)"""
    try:
        with open(path or startup_config_file(), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    p = d.get("profile") if isinstance(d, dict) else None
    return p if isinstance(p, str) and p else None


def memory_cap_state(data, profile=False):
    """{"on", "setting", "profile", "why"}: whether the Low-RAM memory cap is in force for the
    settings DATA.  PROFILE: the applied startup profile (False = read it now)."""
    setting = data.get("memory_cap", "auto")
    if setting not in MEMORY_CAP_CHOICES:
        setting = "auto"
    if profile is False:
        profile = startup_profile() if setting == "auto" else None
    if setting == "on":
        on, why = True, "memory_cap is on"
    elif setting == "off":
        on, why = False, "memory_cap is off"
    elif profile == LOW_RAM_PROFILE:
        on, why = True, "the Low-RAM session profile is applied (NFUA Startup)"
    else:
        on, why = False, "session profile %s" % (profile or "Full (none applied)")
    return {"on": on, "setting": setting, "profile": profile, "why": why}

# file systems whose permission bits are made up by the mount, so "private" cannot be read from them
MODELESS_FS = {"ntfs", "ntfs3", "fuseblk", "vfat", "exfat", "msdos", "iso9660", "udf", "cifs", "smb3", "smbfs",
               "fuse.sshfs", "9p", "fuse.rclone", "davfs", "fuse.gvfsd-fuse"}
NETWORK_FS = {"cifs", "smb3", "smbfs", "nfs", "nfs4", "sshfs", "fuse.sshfs", "fuse.rclone", "davfs", "fuse.davfs2",
              "ncpfs", "afs", "9p", "ceph", "glusterfs", "fuse.gvfsd-fuse", "curlftpfs", "fuse.curlftpfs"}


_LIST_MERGE_KEYS = ("exclude_names", "exclude_files", "exclude_paths")


def _migrate_path_list(items):
    mapping = _legacy_path_map()
    if not mapping:
        return list(items)
    out = []
    for item in items:
        if not isinstance(item, str):
            continue
        out.append(item)
        for old_prefix, new_prefix in mapping.items():
            if item == old_prefix:
                out.append(new_prefix)
            elif item.startswith(old_prefix + "/"):
                out.append(new_prefix + item[len(old_prefix):])
    return out


def _merge_lists(base_list, over_list, migrate_paths=False):
    items = (*base_list, *(_migrate_path_list(over_list) if migrate_paths else over_list))
    seen, out = set(), []
    for item in items:
        if isinstance(item, str) and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _merge(base, over):
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict) and k != "location_options":
            _merge(base[k], v)
        elif k in _LIST_MERGE_KEYS and isinstance(v, list) and isinstance(base.get(k), list):
            base[k] = _merge_lists(base[k], v, migrate_paths=(k == "exclude_paths"))
        else:
            base[k] = v
    return base


def _key_parts(key):
    return list(key) if isinstance(key, (tuple, list)) else key.split(".")


def _set_dotted(data, key, value):
    parts = _key_parts(key)
    cur = data
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = cur[part] = {}
        cur = nxt
    cur[parts[-1]] = value


def _del_dotted(data, key):
    parts = _key_parts(key)
    cur = data
    for part in parts[:-1]:
        cur = cur.get(part) if isinstance(cur, dict) else None
        if not isinstance(cur, dict):
            return
    cur.pop(parts[-1], None)


def _diff_nested(now, prev, prefix=()):
    """Recursively compute leaf (changes, remove) key-tuple diffs between two dicts."""
    changes, remove = {}, []
    for k, v in now.items():
        p = prefix + (k,)
        if k not in prev:
            changes[p] = v
        elif isinstance(v, dict) and isinstance(prev[k], dict) and v and prev[k]:
            c, r = _diff_nested(v, prev[k], p)
            changes.update(c)
            remove.extend(r)
        elif prev[k] != v:
            changes[p] = v
    for k in prev:
        if k not in now:
            remove.append(prefix + (k,))
    return changes, remove


def atomic_write(path, data, indent=2):
    real = os.path.realpath(path)
    folder = os.path.dirname(real) or "."
    os.makedirs(folder, exist_ok=True)
    mode = None
    try:
        mode = os.stat(real).st_mode & 0o7777
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(prefix=".nfua-search-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            if isinstance(data, str):
                f.write(data)
            else:
                json.dump(data, f, indent=indent, ensure_ascii=False)
                f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, real)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _preserve_broken(path):
    real = os.path.realpath(path)
    if not os.path.lexists(real):
        return None
    dst = real + ".broken"
    if os.path.lexists(dst):
        stamp = time.strftime("%Y%m%d-%H%M%S")
        dst = "%s.broken.%s" % (real, stamp)
        n = 1
        while os.path.lexists(dst):
            n += 1
            dst = "%s.broken.%s-%d" % (real, stamp, n)
    os.replace(real, dst)
    return dst


def merge_write(path, changes=None, remove=(), indent=2, fallback_data=None):
    """Re-read, update, and atomically write JSON under <realpath>.lock (fcntl.LOCK_EX).
    Follows symlinks via os.path.realpath(path). If the target file on disk cannot be parsed
    as a JSON object, preserve it as <realpath>.broken (or <realpath>.broken.<timestamp> if
    .broken already exists) instead of overwriting it."""
    real = os.path.realpath(path)
    os.makedirs(os.path.dirname(real) or ".", exist_ok=True)
    with open(real + ".lock", "a+", encoding="utf-8") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            try:
                with open(real, encoding="utf-8") as f:
                    disk = json.load(f)
                if not isinstance(disk, dict):
                    raise ValueError("config.json must hold one { } object")
            except FileNotFoundError:
                disk = {}
            except (OSError, ValueError):
                _preserve_broken(real)
                disk = copy.deepcopy(fallback_data) if isinstance(fallback_data, dict) else {}
            for k, v in (changes or {}).items():
                _set_dotted(disk, k, v)
            for k in (remove or ()):
                _del_dotted(disk, k)
            atomic_write(real, disk, indent=indent)
            return disk
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


class Config:
    def __init__(self, path=None):
        self.path = path or CONFIG_FILE
        self.data = copy.deepcopy(DEFAULTS)
        self.user = {}
        self._disk_user = {}
        self.error = None
        self.fallback = None
        self.mtime = None
        self.load()

    # ------------------------------------------------------------------ file
    def load(self):
        """Read config.json.  A file that cannot be read as JSON (a typo from a hand edit) changes
        nothing: the last settings that could be read stay in force - in this process, and across
        restarts through the copy kept in config.json.lastgood - so exclusions and switched-off
        locations never vanish because of a typo.  Only without any good copy the defaults apply.
        No file at all = defaults (that is how settings are reset)."""
        had = getattr(self, "_good", None)
        data, user = copy.deepcopy(DEFAULTS), {}
        self.error = None
        self.fallback = None              # what is in force when the file is broken
        try:
            st = os.stat(self.path)
            self.mtime = st.st_mtime_ns
            with open(self.path, encoding="utf-8") as f:
                raw = f.read()
            user = json.loads(raw)
            if not isinstance(user, dict):
                raise ValueError("config.json must hold one { } object")
            _merge(data, copy.deepcopy(user))
            self.data, self.user = data, user
            self._disk_user = copy.deepcopy(user)
            self._good = (data, user)
            self._keep_copy(raw)
        except FileNotFoundError:
            self.mtime = None
            self.data, self.user = data, {}
            self._disk_user = {}
            self._good = (self.data, self.user)
        except Exception as e:            # a typo in the file must not take search down
            self.error = "%s: %s" % (self.path, e)
            good = had or self._read_copy()
            if good:
                self.data, self.user = good
                self._disk_user = copy.deepcopy(good[1])
                self._good = good
                self.fallback = "the last good settings stay in force"
            else:
                self.data, self.user = data, {}
                self._disk_user = {}
                self.fallback = "defaults in use"
        self._cap()
        return self

    def _cap(self):
        """The Low-RAM memory cap (memory_cap_state): `self.cap` says whether it is on and why,
        `self.limits` holds the values in force (LIMITS), and the CAPPED_SETTINGS in `self.data`
        are lowered to the cap.  `self.user` (what config.json holds) is never changed.  With the
        cap off nothing differs from the defaults / config.json."""
        self.cap = memory_cap_state(self.data)
        self.limits = dict(CAPPED_LIMITS if self.cap["on"] else FULL_LIMITS)
        if self.cap["on"]:
            for (sect, key), most in CAPPED_SETTINGS.items():
                d = self.data.get(sect)
                if isinstance(d, dict):
                    try:
                        d[key] = min(int(d.get(key, most)), most)
                    except (TypeError, ValueError):
                        d[key] = most

    def _keep_copy(self, raw):
        """config.json.lastgood = the newest config.json that could be read (see load)."""
        good = os.path.realpath(self.path) + ".lastgood"
        try:
            with open(good, encoding="utf-8") as f:
                if f.read() == raw:
                    return
        except (OSError, ValueError):
            pass
        try:
            atomic_write(good, raw)
        except OSError:
            pass

    def _read_copy(self):
        try:
            with open(os.path.realpath(self.path) + ".lastgood", encoding="utf-8") as f:
                user = json.load(f)
            if not isinstance(user, dict):
                return None
            return _merge(copy.deepcopy(DEFAULTS), copy.deepcopy(user)), user
        except (OSError, ValueError):
            return None

    def changed_on_disk(self):
        try:
            m = os.stat(self.path).st_mtime_ns
        except OSError:
            m = None
        return m != self.mtime

    def _apply_written(self, merged):
        self.user = merged
        self._disk_user = copy.deepcopy(merged)
        self.data = _merge(copy.deepcopy(DEFAULTS), copy.deepcopy(merged))
        self._good = (self.data, self.user)
        self.error = None
        self.fallback = None
        self.mtime = os.stat(self.path).st_mtime_ns
        self._keep_copy(json.dumps(merged, indent=2, ensure_ascii=False) + "\n")
        self._cap()

    def save(self):
        """Persist `self.user` via locked merge_write using recursive leaf diffs so concurrent
        writers' changes to sibling sub-keys are preserved and a broken file moves to .broken."""
        prev = getattr(self, "_disk_user", {})
        changes, remove = _diff_nested(self.user, prev)
        merged = merge_write(self.path, changes, remove, fallback_data=self.user)
        self._apply_written(merged)

    def __getitem__(self, key):
        return self.data[key]

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, dotted, value):
        """Change one setting ('pause.fullscreen', 'exclude_paths', ...) and write config.json."""
        merged = merge_write(self.path, {dotted: value}, fallback_data=self.user)
        self._apply_written(merged)

    # ------------------------------------------------------------------ user's own exclusions
    def user_excluded_paths(self):
        """Paths the user added on top of the built-in list (shown in the settings window)."""
        return [p for p in self.data["exclude_paths"] if p not in DEFAULTS["exclude_paths"]]

    def add_excluded_path(self, path):
        lst = list(self.data["exclude_paths"])
        path = tilde(path)
        if path not in lst:
            lst.append(path)
            self.set("exclude_paths", lst)

    def remove_excluded_path(self, path):
        lst = [p for p in self.data["exclude_paths"] if p not in (path, tilde(path))]
        self.set("exclude_paths", lst)

    # ------------------------------------------------------------------ locations
    def location_enabled(self, path):
        return self.data["location_options"].get(path, {}).get("enabled", True)

    def location_content(self, path, network):
        c = self.data["content"]
        if not c["enabled"]:
            return False
        opt = self.data["location_options"].get(path, {})
        if "content" in opt:
            return bool(opt["content"])
        return c["network"] if network else True

    def location_listed(self, path):
        """True when `path` is one of the configured locations, mounted right now or not."""
        user = os.environ.get("USER") or getpass.getuser()
        for pat in self.data["locations"]:
            pat = os.path.abspath(os.path.expanduser(pat.replace("{user}", user)))
            if path == pat or (_has_glob(pat) and re.match(_path_glob(pat), path)):
                return True
        return False

    def expand_locations(self):
        """Candidate location paths (existing folders), in the order they are listed."""
        out, seen = [], set()
        user = os.environ.get("USER") or getpass.getuser()
        fence = fence_dirs()
        for pat in self.data["locations"]:
            pat = os.path.expanduser(pat.replace("{user}", user))
            matches = sorted(glob.glob(pat)) if any(c in pat for c in "*?[") else [pat]
            for m in matches:
                m = os.path.abspath(m)
                if fence and not inside_fence(m, fence):
                    continue                     # a test sandbox never reaches real folders
                if m not in seen and os.path.isdir(m):
                    seen.add(m)
                    out.append(m)
        return out


def fence_dirs():
    """Tests only.  NFUA_SEARCH_FENCE=<dir>[:<dir>...] limits search locations to folders inside
    those directories, whatever config.json (or the built-in default list, which names the real
    data drives) says.  tests/hidden.sh and tests/harness.py always set it to the sandbox: on
    2026-11-14 a sandbox test without a config file of its own listed the real drives."""
    return [os.path.realpath(p) for p in (env("FENCE") or "").split(":") if p]


def inside_fence(path, fence):
    real = os.path.realpath(path)
    return any(real == f or real.startswith(f.rstrip(os.sep) + os.sep) for f in fence)


def tilde(path):
    """/home/user/x -> ~/x (how paths are written in config.json)."""
    if path == HOME:
        return "~"
    if path.startswith(HOME + "/"):
        return "~" + path[len(HOME):]
    return path


def untilde(path):
    return HOME + path[1:] if path == "~" or path.startswith("~/") else path


# ---------------------------------------------------------------------------- exclusions

def _has_glob(s):
    return any(c in s for c in "*?[")


class Excluder:
    """Decides what is left out of the index.  Built once per config load."""

    def __init__(self, cfg, roots=()):
        d = cfg.data if isinstance(cfg, Config) else cfg
        self.index_hidden = d.get("index_hidden", True)
        self.skip_wine = d.get("skip_wine_prefixes", True)
        self.skip_marked = d.get("skip_marked", True)
        self.skip_profiles = d.get("skip_browser_profiles", True)
        self.names = set()
        name_globs = []
        for n in d.get("exclude_names", ()):
            (name_globs.append(n) if _has_glob(n) else self.names.add(n))
        self.name_re = _globs_re(name_globs)
        self.files = set()
        file_globs = []
        for n in d.get("exclude_files", ()):
            (file_globs.append(n) if _has_glob(n) else self.files.add(n))
        self.file_re = _globs_re(file_globs)
        self.set_roots(roots, d)

    def set_roots(self, roots, d=None):
        if d is not None:
            self._raw_paths = list(d.get("exclude_paths", ()))
        self.paths = set()
        globs = []
        for p in self._raw_paths:
            if p.startswith("{root}/"):
                tail = p[7:]
                cands = [os.path.join(r, tail) for r in roots if r != HOME]
                if tail == "windows":
                    cands += [os.path.join(r, tail.capitalize()) for r in roots if r != HOME]
            else:
                cands = [untilde(p)]
            for c in cands:
                c = c.rstrip("/") or "/"
                (globs.append(c) if _has_glob(c) else self.paths.add(c))
        # the app's own folders (index, history, settings) are never indexed, whatever the list says
        # (a config.json saved before the move names only the old folders)
        self.paths.update(p.rstrip("/") for p in OWN_DIRS)
        self.paths.update(PRIVATE_PATHS)
        self.path_re = _globs_re(globs, path=True)

    def name_excluded(self, name, is_dir):
        """By name alone (cheap, checked for every directory entry)."""
        if name in self.names:
            return True
        if self.name_re is not None and self.name_re.match(name):
            return True
        if not is_dir:
            if name in self.files or (self.file_re is not None and self.file_re.match(name)):
                return True
        if not self.index_hidden and name.startswith("."):
            return True
        return False

    def path_excluded(self, path):
        """By full path (this entry itself, not its parents)."""
        if path in self.paths:
            return True
        return self.path_re is not None and self.path_re.match(path) is not None

    def excluded(self, path, name, is_dir):
        return self.name_excluded(name, is_dir) or self.path_excluded(path)

    def covers(self, path, root):
        """True when `path` (inside `root`) and none of its parents below the root is excluded.
        For questions about a single path; the scanner never needs it."""
        if path == root:
            return True
        rel = path[len(root):].strip("/")
        cur = root
        parts = rel.split("/")
        for i, part in enumerate(parts):
            cur = cur.rstrip("/") + "/" + part
            if self.excluded(cur, part, i < len(parts) - 1 or os.path.isdir(cur)):
                return False
        return True

    def dir_marked(self, names):
        """`names`: the set of entry names in a folder.  True = do not look inside it."""
        if self.skip_marked and ("CACHEDIR.TAG" in names or ".nosearch" in names or ".noindex" in names):
            return True
        if self.skip_wine and "drive_c" in names and ("system.reg" in names or "user.reg" in names):
            return True
        if self.skip_profiles:
            # Chromium / Electron / Qt WebEngine and Firefox profiles: cookies, saved logins, history
            if ("Cookies" in names or "Network" in names or "Local Storage" in names or "Login Data" in names) and \
                    ("Preferences" in names or "Local State" in names or "Session Storage" in names):
                return True
            if "Local State" in names and ("Default" in names or "First Run" in names or "Last Version" in names):
                return True
            if "cookies.sqlite" in names or ("prefs.js" in names and "places.sqlite" in names):
                return True
        return False


def _globs_re(globs, path=False):
    if not globs:
        return None
    parts = []
    for g in globs:
        r = fnmatch.translate(g)
        if path:
            # in path patterns a * stays inside one folder level
            r = _path_glob(g)
        parts.append("(?:%s)" % r)
    return re.compile("|".join(parts))


def _path_glob(g):
    out = []
    i = 0
    while i < len(g):
        c = g[i]
        if c == "*":
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "[":
            j = g.find("]", i + 1)
            if j < 0:
                out.append(re.escape(c))
            else:
                out.append(g[i:j + 1])
                i = j
        else:
            out.append(re.escape(c))
        i += 1
    return "".join(out) + r"\Z"
