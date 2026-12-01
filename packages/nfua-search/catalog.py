"""Things that are searched besides files: installed apps (.desktop launchers), settings pages
and the recent-files list.  Small enough to live in memory inside searchd and be matched with
the full fuzzy matcher on every keystroke.

Nothing here launches anything: results carry the command line and the client starts it."""
import os
import re
import shlex
import shutil
import time
from urllib.parse import unquote, urlparse

from textutil import fold, split_words, translit

HOME = os.path.expanduser("~")


def _real_home():
    import pwd
    return pwd.getpwuid(os.getuid()).pw_dir


# ----------------------------------------------------------------------------- old and new app names
# During the rename waves an app's launcher, command and folder may carry a legacy name
# or its new one (nfua-msinfo).  Every table here is keyed by app name and looked up through
# app_name(), which asks nfua_common.apps for the new name (no library: the name as it is).

_names_cache = {}


def _new_name(name):
    if name not in _names_cache:
        try:
            import libpath  # noqa: F401  (puts the shared library on sys.path)
            from nfua_common import apps
            _names_cache[name] = apps.new_name(name) or name
        except Exception:                               # noqa: BLE001 - no library: the name itself
            _names_cache[name] = name
    return _names_cache[name]


def app_name(name):
    """The new name of an app, a command or a launcher stem (".desktop" dropped);
    a launcher of an app with a suffix keeps it (e.g. -env).
    Names with no row (xfce4-about, nfua-msinfo) come back as they are."""
    if name.endswith(".desktop"):
        name = name[:-8]
    new = _new_name(name)
    if new != name:
        return new
    parts = name.split("-")
    for i in range(len(parts) - 1, 0, -1):
        head = "-".join(parts[:i])
        new = _new_name(head)
        if new != head:
            return new + "-" + "-".join(parts[i:])
    return name


def _app_command(new, fallback):
    """Path of app NEW's command in the real ~/.local/bin or PATH (new name, else an old one)."""
    try:
        import libpath  # noqa: F401
        from nfua_common import apps
        found = apps.command(new, environ=dict(os.environ, HOME=_real_home()))
        if found:
            return found
    except Exception:                                   # noqa: BLE001
        pass
    return fallback


def _argv_key(argv):
    """An argv as a key that is the same under the old and the new command name."""
    if not argv:
        return ()
    return (app_name(os.path.basename(argv[0])),) + tuple(argv[1:])


# ----------------------------------------------------------------------------- other apps' own lists
# Search never keeps a copy of another app's vocabulary: the Settings app lists its pages, the Run
# box keeps its command aliases in one data file.  Both are read when the catalog is (re)built.

def _env(key):
    """$NFUA_SEARCH_<KEY> (tests' stand-ins)."""
    return os.environ.get("NFUA_SEARCH_" + key)


def _searchable(entry):
    """A hidden launcher that asks to be found: X-NFUA-Search=true."""
    return _true(entry.get("X-NFUA-Search"))


def _taskbar_config():
    """The taskbar's config.json: its new folder (nfua/taskbar), else its old one."""
    import others
    return others.app_file("taskbar", "config", "config.json")


def settings_bin():
    return _env("SETTINGS_BIN") or \
        _app_command("nfua-settings", os.path.join(_real_home(), ".local", "bin", "nfua-settings"))


def run_names_file():
    if _env("RUN_NAMES"):
        return _env("RUN_NAMES")
    try:
        import libpath  # noqa: F401
        from nfua_common import apps
        folder = apps.folder("nfua-run")                 # the Run box's folder, new name or old
        if folder:
            return os.path.join(folder, "names.toml")
    except Exception:                                   # noqa: BLE001
        pass
    import others
    return os.path.join(others.APPS, "nfua-run", "names.toml")


def run_bin():
    """The Run box's command, asked for `--table`: $NFUA_SEARCH_RUN_BIN (tests' stand-in), else
    nfua_common.apps.command("nfua-run") (new name or its old ones). None when a test names only a
    names file ($NFUA_SEARCH_RUN_NAMES) or the library / command is not there."""
    exe = _env("RUN_BIN")
    if exe:
        return exe
    if _env("RUN_NAMES"):
        return None
    try:
        import libpath  # noqa: F401  (puts the shared library on sys.path)
        from nfua_common import apps
        return apps.command("nfua-run")
    except Exception:                                   # noqa: BLE001 - no library: the file
        return None


def run_table():
    """`<run box> --table`: the names table with every [apps] entry already resolved to the command
    line that would run now (None when its program is missing). None when the command is missing,
    has no --table (an older Run box refuses unknown options) or prints no JSON table."""
    exe = run_bin()
    if not exe or not os.path.isfile(exe):
        return None
    import json
    import subprocess
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
    try:
        r = subprocess.run([exe, "--table"], capture_output=True, text=True, timeout=10, env=env,
                           stdin=subprocess.DEVNULL)
        if r.returncode != 0 or not r.stdout.lstrip().startswith("{"):
            return None
        t = json.loads(r.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return t if isinstance(t, dict) and isinstance(t.get("apps"), dict) else None


def _names_file_table():
    """Today's names.toml read directly ("~/..." = the real home, "@apps/..." = the folder holding
    the Run box's folder, as the Run box itself reads them); its [apps] entries resolved here to
    the first candidate whose program exists."""
    try:
        import tomllib
        with open(run_names_file(), "rb") as f:
            t = tomllib.load(f)
    except (OSError, ValueError, ImportError):
        return None
    home = _real_home()
    apps_dir = os.path.dirname(os.path.dirname(os.path.realpath(run_names_file())))   # "@apps/<app>/..."
    apps = {}
    for app, cands in (t.get("apps") or {}).items():
        apps[app] = None
        for c in cands or []:
            argv = [os.path.join(home, a[2:]) if a.startswith("~/") else
                    os.path.join(apps_dir, a[6:]) if a.startswith("@apps/") else a for a in c]
            if argv and (os.path.isfile(argv[0]) or shutil.which(argv[0])):
                apps[app] = argv
                break
    t["apps"] = apps
    return t


_PAGE_LINE = re.compile(r"^  (\S+)\s{2,}(.+?)(?:\s{3}\(also: (.*)\))?\s*$")


def _page_exec(ex, exe):
    """The command a page entry gives ("exec": list or string); a bare Settings command (new or old
    name) is the binary we asked. None when the entry has none, or it names a program that is not there."""
    import shlex
    if isinstance(ex, str):
        try:
            ex = shlex.split(ex)
        except ValueError:
            return None
    if not isinstance(ex, list) or not ex or not all(isinstance(a, str) and a for a in ex):
        return None
    if app_name(os.path.basename(ex[0])) == "nfua-settings":
        ex = [exe] + ex[1:]
    elif not os.path.isabs(ex[0]):
        found = shutil.which(ex[0])
        if not found:
            return None
        ex = [found] + ex[1:]
    return ex if os.path.isfile(ex[0]) else None


def settings_pages():
    """[{name, title, group, aliases, keywords}] from `nfua-settings --list-pages` (its JSON form
    when it has one, else its text form: group lines, then "  name   Title   (also: a, b)")."""
    exe = settings_bin()
    if not os.path.isfile(exe):
        return []
    import json
    import subprocess
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
    try:
        r = subprocess.run([exe, "--list-pages", "--json"], capture_output=True, text=True, timeout=10, env=env)
        if r.returncode == 0 and r.stdout.lstrip().startswith(("[", "{")):
            data = json.loads(r.stdout)
            data = data.get("pages", data) if isinstance(data, dict) else data
            out = []
            for p in data:
                if isinstance(p, dict) and p.get("name") and p.get("title"):
                    kw = p.get("keywords") or ""
                    out.append({"name": p["name"], "title": p["title"], "group": p.get("group", ""),
                                "aliases": list(p.get("aliases") or []),
                                "keywords": " ".join(kw) if isinstance(kw, list) else str(kw),
                                "exec": _page_exec(p.get("exec"), exe),
                                "icon": p.get("icon") if isinstance(p.get("icon"), str) else "",
                                "icon_file": p.get("icon_file") if isinstance(p.get("icon_file"), str) else ""})
            return out
        r = subprocess.run([exe, "--list-pages"], capture_output=True, text=True, timeout=10, env=env)
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    out, group = [], ""
    for line in r.stdout.splitlines():
        if line and not line.startswith(" "):
            group = line.strip()
            continue
        m = _PAGE_LINE.match(line)
        if m:
            out.append({"name": m.group(1), "title": m.group(2).strip(), "group": group,
                        "aliases": [a.strip() for a in (m.group(3) or "").split(",") if a.strip()], "keywords": "",
                        "exec": None, "icon": "", "icon_file": ""})
    return out


def _hicolor_names():
    """Every app icon name in the hicolor themes (the user's, then the system's): where installers put
    the apps' own icons (nfua-settings puts its Control Panel item pictures there as nfua-settings-cp-*)."""
    dirs = [os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share"), "icons")]
    dirs += [os.path.join(d, "icons") for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    names = set()
    for d in dirs:
        base = os.path.join(d, "hicolor")
        try:
            sizes = os.listdir(base)
        except OSError:
            continue
        for sz in sizes:
            try:
                names.update(os.path.splitext(f)[0] for f in os.listdir(os.path.join(base, sz, "apps")))
            except OSError:
                pass
    return names


def page_icon(pg, fallback, known=None):
    """The icon of a Settings entry from `--list-pages` (protocol P2): its own "icon" theme name when an icon
    theme has it, else its "icon_file" picture (an absolute path), else FALLBACK (the Settings app's gear).
    Settings pages carry no icon (they keep the gear); Control Panel items and classic windows carry theirs."""
    name, f = pg.get("icon") or "", pg.get("icon_file") or ""
    if name and not os.path.isabs(name) and name in (known if known is not None else _hicolor_names()):
        return name
    if f and os.path.isabs(f) and os.path.isfile(f):
        return f
    if name and os.path.isabs(name) and os.path.isfile(name):
        return name
    return fallback


HABIT_EXTS = (".exe", ".msc", ".cpl")          # names.toml [names]: "may be added (calc.exe, eventvwr.msc)"


def run_names():
    """The Run box's table: ({app: first existing argv}, {app: [names]}, {page: [names]}).
    Names are classic command aliases typed into Run (appwiz.cpl, devmgmt, sndvol, intl.cpl ...).
    Read from `<run box> --table`, else (an older Run box, or it failed) from names.toml itself."""
    t = run_table() or _names_file_table()
    if not t:
        return {}, {}, {}
    apps = {}
    for app, argv in (t.get("apps") or {}).items():
        if isinstance(argv, list) and argv and all(isinstance(a, str) and a for a in argv):
            apps[app] = argv
    by_app, by_page = {}, {}
    for name, v in (t.get("names") or {}).items():
        if isinstance(v, dict) and v.get("app") and not v.get("applet"):
            # the Run box takes a familiar name with ".exe", ".msc" or ".cpl" added (services.msc)
            forms = [name] + ([name + ext for ext in HABIT_EXTS] if "." not in name else [])
            if v.get("page"):
                by_page.setdefault(v["page"], []).extend(forms)
            elif not v.get("args"):
                by_app.setdefault(v["app"], []).extend(forms)
    for name, v in (t.get("control") or {}).items():
        if isinstance(v, str):
            if v.startswith("@"):
                by_app.setdefault(v[1:], []).append(name)
            else:
                by_page.setdefault(v, []).append(name)
    for name, v in (t.get("ms_settings") or {}).items():
        if isinstance(v, str):
            by_page.setdefault(v, []).append("ms-settings:" + name)
    return apps, by_app, by_page


# ----------------------------------------------------------------------------- .desktop files

def data_dirs():
    dirs = [os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share")]
    dirs += [d for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    out, seen = [], set()
    for d in dirs:
        d = os.path.join(d, "applications")
        if d not in seen:
            seen.add(d)
            out.append(d)
    return out


def desktops():
    return [d for d in (os.environ.get("XDG_CURRENT_DESKTOP") or "XFCE").split(":") if d]


_UNESC = {"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}


def _unescape(v):
    return re.sub(r"\\(.)", lambda m: _UNESC.get(m.group(1), m.group(1)), v)


def parse_desktop(path):
    """{group: {key: value}} of a .desktop file (only what is needed; tolerant of junk)."""
    groups, cur = {}, None
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line or line[0] == "#":
                    continue
                if line[0] == "[" and line[-1] == "]":
                    cur = groups.setdefault(line[1:-1], {})
                elif cur is not None and "=" in line:
                    k, v = line.split("=", 1)
                    cur[k.rstrip()] = _unescape(v.lstrip())
    except OSError:
        return {}
    return groups


def exec_argv(exec_line, name="", icon="", path=""):
    """Command line of an Exec= entry with its field codes removed (no file argument)."""
    try:
        parts = shlex.split(exec_line)
    except ValueError:
        parts = exec_line.split()
    out = []
    for p in parts:
        if p in ("%f", "%F", "%u", "%U", "%d", "%D", "%n", "%N", "%v", "%m"):
            continue
        if p == "%i":
            if icon:
                out += ["--icon", icon]
            continue
        if p == "%c":
            out.append(name)
            continue
        if p == "%k":
            out.append(path)
            continue
        p = re.sub(r"%[fFuUdDnNvmk]", "", p).replace("%%", "%")
        out.append(p)
    while out and out[-1] == "--":
        out.pop()
    return out


def program_exists(argv):
    """False when a launcher's program is gone (uninstalled, its folder moved): such launchers are
    left out, as in the start menu, instead of offering a result that does nothing.  Unsure = True."""
    argv = list(argv)
    if argv and os.path.basename(argv[0]) == "env":           # env VAR=x prog ...
        argv = [t for t in argv[1:] if "=" not in t and not t.startswith("-")]
    if not argv:
        return True
    prog = argv[0]
    if os.path.basename(prog).startswith(("python", "bash", "sh")) and len(argv) > 1 \
            and os.path.isabs(argv[1]) and argv[1].endswith((".py", ".sh")):
        return os.path.exists(argv[1])                         # interpreter + script: the script counts
    if os.path.isabs(prog):
        return os.path.exists(prog)
    return shutil.which(prog) is not None


def _true(v):
    return (v or "").strip().lower() == "true"


def _list(v):
    return [x for x in (v or "").split(";") if x]


class Item:
    """One app or settings page."""
    __slots__ = ("type", "key", "name", "nfold", "words", "match_name", "mfold", "mwords",
                 "generic", "comment", "keywords", "kfold", "kwords",
                 "exec", "argv", "icon", "path", "terminal", "actions", "binary", "wmclass",
                 "install", "entry_id")

    def to_dict(self):
        sub = (self.comment or self.generic) if self.install else (self.generic or self.comment)
        d = {"type": self.type, "key": self.key, "name": self.name, "sub": sub,
             "icon": self.icon, "argv": self.argv, "desktop": self.path, "terminal": self.terminal,
             "actions": self.actions}
        if self.install:
            d["install"] = True
            d["entry_id"] = self.entry_id
        return d


def _make(type_, key, name, generic, comment, keywords, argv, icon, path="", terminal=False, actions=(), wmclass="",
          match_name=None, install=False, entry_id=""):
    it = Item()
    it.type, it.key, it.name = type_, key, name
    it.nfold = fold(name)
    it.words = split_words(name)
    it.match_name = match_name if match_name is not None else name
    it.mfold = fold(it.match_name)
    it.mwords = split_words(it.match_name)
    it.generic, it.comment = generic, comment
    extra = list(keywords)
    it.binary = os.path.basename(argv[0]) if argv else ""
    if not install:
        if generic:
            extra.append(generic)
        if it.binary and it.binary not in ("env", "sh", "bash", "python3", "flatpak", "snap"):
            extra.append(it.binary)
    tr = translit(it.match_name)
    if tr != it.mfold:
        extra.append(tr)
    it.keywords = extra
    it.kfold = [fold(k) for k in extra]
    it.kwords = [w for k in extra for w in split_words(k)]
    it.exec = " ".join(argv)
    it.argv = list(argv)
    it.icon, it.path, it.terminal, it.wmclass = icon, path, terminal, wmclass
    it.actions = list(actions)
    it.install = bool(install)
    it.entry_id = entry_id or ""
    return it


# Settings dialogs whose program was replaced by a shell app and no longer applies: never listed.
# xfce4-power-manager-settings: Power Options (nfua-power) replaced xfce4-power-manager 2026-11-16.
RETIRED_SETTINGS = {"xfce4-power-manager-settings"}

# Classic vocabulary for the Xfce settings dialogs and the shell's own tools: found by the names
# and words users search for.  binary -> (display name or None, extra keywords)
SETTINGS_ALIASES = {
    "xfce4-display-settings": ("Display settings", "resolution refresh rate hz monitor screen scale scaling dpi orientation multiple displays"),
    "xfce4-mouse-settings": ("Mouse settings", "pointer cursor speed touchpad scroll buttons"),
    "xfce4-keyboard-settings": ("Keyboard settings", "shortcuts hotkeys layout language repeat delay typing"),
    "xfce4-appearance-settings": ("Themes and related settings", "theme colors fonts icons dark mode appearance personalization style"),
    "xfdesktop-settings": ("Background settings", "wallpaper desktop background picture slideshow personalization icons"),
    "xfwm4-settings": ("Window Manager", "title bar window borders focus snap keyboard window shortcuts"),
    "xfwm4-tweaks-settings": ("Window Manager Tweaks", "compositor transparency shadows vsync cycling alt tab placement"),
    "xfwm4-workspace-settings": ("Workspaces", "virtual desktops task view"),
    "nfua-power": ("Power Options", "power plan sleep screen off display turn off power button powercfg balanced power saver"),
    "xfce4-session-settings": ("Session and Startup", "startup apps autostart login logout saved session"),
    "xfce4-mime-settings": ("Default apps", "default programs file associations open with browser mail choose default"),
    "xfce4-settings-manager": ("Settings", "control panel all settings system preferences"),
    "xfce4-settings-editor": ("Settings Editor", "xfconf advanced"),   # regedit / registry: Registry Editor (nfua-regedit)
    "xfce4-accessibility-settings": ("Ease of Access settings", "accessibility sticky keys mouse keys narrator magnifier"),
    "xfce4-notifyd-config": ("Notifications & actions", "notification settings toasts do not disturb"),
    "xfce4-screensaver-preferences": ("Lock screen settings", "screen saver lock screen timeout"),
    "xfce4-color-settings": ("Color management", "color profile icc calibration"),
    "thunar-volman-settings": ("AutoPlay settings", "removable drives usb autoplay media cameras"),
    "xfce4-clipman-settings": ("Clipboard settings", "clipboard history"),
    "pavucontrol": ("Sound settings", "volume audio speakers microphone output input device mixer playback recording"),
    "nm-connection-editor": ("Network connections", "wifi wi-fi ethernet vpn network adapter ip address dns proxy internet"),
    "blueman-manager": ("Bluetooth & other devices", "bluetooth pair device headphones"),
    "system-config-printer": ("Printers & scanners", "printer add printer print queue"),
    "qt6ct": ("Qt6 Settings", "qt theme fonts style"),
    "qt5ct": ("Qt5 Settings", "qt theme fonts style"),
    "lightdm-gtk-greeter-settings": ("Sign-in screen settings", "login screen greeter lightdm"),
    "gnome-disks": ("Disks", "partitions format drive disks storage"),   # "Disk Management" is nfua-diskmgmt
    "gparted": ("Disk Management (GParted)", "partitions format drive disks storage"),
    "software-properties-gtk": ("Software & Updates", "repositories drivers updates sources"),
    "nvidia-settings": ("NVIDIA Control Panel", "graphics gpu display driver gsync vsync"),
    "xfce4-about": ("About your PC", "system information version specs about"),
    "nfua-startup": ("Startup apps", "autoruns autostart startup programs login items msconfig"),
    "nfua-tray": ("Notification Area Icons", "tray icons taskbar corner system icons"),
    "nfua-taskmgr": (None, "task manager processes performance taskmgr services startup app history resource monitor"),
    "nfua-eventviewer": (None, "event viewer logs errors journal eventvwr"),
    "timeshift-launcher": (None, "system restore backup restore point snapshot"),
    # Restore points (nfua-restore): the wizard (rstrui); "Create a restore point" is its own NoDisplay launcher
    "nfua-restore": (None, "rstrui rstrui.exe system restore restore point restore points system protection"),
    "galculator": (None, "calculator calc"),
    "xfce4-taskmanager": (None, "task manager processes"),
    "xfce4-terminal": (None, "command prompt cmd console powershell terminal"),
    "xfce4-appfinder": (None, "run"),
    "baobab": (None, "storage disk usage space"),
}

# NoDisplay launchers made for Search alone (by file name; NoDisplay entries in general stay out).
# Compared by app_name(), so the launchers count under their old and new names.
SEARCHABLE_NODISPLAY = {
    "nfua-sysprop-env",                    # "Edit environment variables for your account" (--env)
    "nfua-sysprop-advanced",               # "Edit the system environment variables" (--tab advanced)
    "nfua-restore-create",                 # "Create a restore point" (Restore points' Create window)
}

# The binaries whose display name in SETTINGS_ALIASES makes them a settings entry.
ALIAS_AS_SETTING = ("pavucontrol", "nm-connection-editor", "blueman-manager", "system-config-printer", "qt6ct",
                    "qt5ct", "nfua-startup", "nfua-tray", "xfce4-about", "gnome-disks",
                    "lightdm-gtk-greeter-settings", "software-properties-gtk", "nvidia-settings")


def _by_app_name(table):
    """{app_name(key): value}: a table keyed by old or new names, looked up by app_name()."""
    return {app_name(k): v for k, v in table.items()}

# Classic phrases that open a tab of System Properties (nfua-sysprop); listed while its launcher is.
SYSPROP_PHRASES = [
    ("advanced", "View advanced system settings", ["--tab", "advanced"],
     "advanced system settings systempropertiesadvanced"),
    ("performance", "Adjust the appearance and performance of NFUA OS", ["--performance"],
     "performance options visual effects animations systempropertiesperformance"),
    ("name", "Rename this PC (advanced)", ["--tab", "name"],
     "computer name rename pc hostname systempropertiescomputername"),
    ("protection", "Create a restore point", ["--tab", "protection"],
     "restore point system protection systempropertiesprotection"),
]

# Settings that have no launcher of their own on this PC.  (key, name, keywords, argv, icon)
EXTRA_SETTINGS = [
    ("search-settings", "NFUA Search", "indexing options search settings index locations excluded folders rebuild index",
     ["/usr/bin/python3", "{here}/settings.py"], "system-search"),
    ("taskbar-settings", "Taskbar settings", "taskbar pin tray clock buttons panel",
     ["{notepad}", "{taskbar_config}"], "preferences-desktop"),
    ("date-time", "Date & time settings", "clock time zone timezone date format calendar",
     ["xfce4-settings-manager"], "preferences-system-time"),
]


class Catalog:
    """Apps + settings, re-read when a launcher folder changes."""

    def __init__(self, here):
        self.here = here
        self.items = []
        self.by_key = {}
        self.stamp = None
        self.checked = 0.0
        self.recent = []
        self.recent_stamp = None
        self.recent_checked = 0.0

    # ---- apps / settings
    def _stamp(self):
        out = []
        dirs = list(data_dirs())
        cat_dir = install_catalog_dir()
        if cat_dir:
            dirs.append(cat_dir)
            for fn in ("programs.json", "featured.json", "gaming.json"):
                dirs.append(os.path.join(cat_dir, fn))
        for d in dirs:
            try:
                st = os.stat(d)
                out.append((d, st.st_mtime_ns))
            except OSError:
                out.append((d, 0))
        return tuple(out)

    def refresh(self, force=False):
        now = time.monotonic()
        if not force and now - self.checked < 5:
            return False
        self.checked = now
        stamp = self._stamp()
        if stamp == self.stamp and not force:
            return False
        self.stamp = stamp
        self.items = self._load()
        self.by_key = {it.key: it for it in self.items}
        return True

    def _load(self):
        desks = set(desktops())
        seen, items = set(), []
        run_apps, run_by_app, run_by_page = run_names()
        run_alias = {}                            # argv (command by its new name) -> the Run box's names
        run_by_launcher = {}                      # launcher's new name (nfua-<app>) -> the Run box's names
        for app, names in run_by_app.items():
            if app in run_apps:
                run_alias.setdefault(_argv_key(run_apps[app]), []).extend(names)
            run_by_launcher.setdefault(app_name("nfua-" + app), []).extend(names)
        aliases = _by_app_name(SETTINGS_ALIASES)
        as_setting = {app_name(b) for b in ALIAS_AS_SETTING}
        nodisplay_ok = {app_name(f) for f in SEARCHABLE_NODISPLAY}
        listing = []
        for d in data_dirs():
            try:
                listing.append((d, sorted(os.listdir(d))))
            except OSError:
                continue
        every = {fn for d, names in listing for fn in names if fn.endswith(".desktop")}
        for d, names in listing:
            for fn in names:
                if not fn.endswith(".desktop") or fn in seen:
                    continue
                seen.add(fn)                      # the first folder (the user's) wins, also when it hides the app
                stem = app_name(fn)
                if stem + ".desktop" != fn and stem + ".desktop" in every:
                    continue                      # an old-named launcher next to its new one: the new one counts
                path = os.path.join(d, fn)
                g = parse_desktop(path)
                e = g.get("Desktop Entry")
                if not e or e.get("Type", "Application") != "Application" or _true(e.get("Hidden")):
                    continue
                only, never = _list(e.get("OnlyShowIn")), _list(e.get("NotShowIn"))
                if (only and not desks & set(only)) or (never and desks & set(never)):
                    continue
                name, ex = e.get("Name", ""), e.get("Exec", "")
                if not name or not ex:
                    continue
                tryexec = e.get("TryExec")
                if tryexec and not (shutil.which(tryexec) or os.path.isfile(tryexec)):
                    continue
                cats = set(_list(e.get("Categories")))
                is_setting = _true(e.get("X-XFCE-SettingsDialog")) or "X-XFCE-SettingsDialog" in cats \
                    or ("Settings" in cats and "X-XFCE" in " ".join(cats))
                # hidden from menus, but a launcher can ask to be searchable (X-NFUA-Search=true)
                if _true(e.get("NoDisplay")) and not is_setting and not _searchable(e) \
                        and stem not in nodisplay_ok:
                    continue
                icon = e.get("Icon", "")
                argv = exec_argv(ex, name, icon, path)
                if not argv or not program_exists(argv):
                    continue
                keywords = _list(e.get("Keywords"))
                if stem in nodisplay_ok:
                    keywords = []          # found by their own names; shared words (sysdm.cpl ...) go to the main entry
                else:                      # the Run box's classic aliases: by command, else by app (nfua-<app>)
                    for n in run_alias.get(_argv_key(argv), []) + run_by_launcher.get(stem, []):
                        if n not in keywords:
                            keywords.append(n)
                for loc in ("uk", "ru"):
                    for k in ("Name[%s]" % loc, "GenericName[%s]" % loc):
                        if e.get(k):
                            keywords.append(e[k])
                binary = os.path.basename(argv[0])
                if binary in RETIRED_SETTINGS:
                    continue
                alias = None if stem in nodisplay_ok else aliases.get(app_name(binary))
                generic, comment = e.get("GenericName", ""), e.get("Comment", "")
                if alias:
                    keywords.append(alias[1])
                    if alias[0] and (is_setting or app_name(binary) in as_setting):
                        if fold(alias[0]) != fold(name):
                            keywords.append(name)
                        is_setting = True
                        generic = generic or name
                        name = alias[0]
                actions = []
                for a in _list(e.get("Actions")):
                    ag = g.get("Desktop Action " + a)
                    if ag and ag.get("Name") and ag.get("Exec"):
                        actions.append({"name": ag["Name"], "argv": exec_argv(ag["Exec"], name, icon, path),
                                        "icon": ag.get("Icon", "")})
                items.append(_make("setting" if is_setting else "app", ("set:" if is_setting else "app:") + fn,
                                   name, generic, comment, keywords, argv, icon, path, _true(e.get("Terminal")),
                                   actions, e.get("StartupWMClass", "")))
        # every page of the Settings app ("System settings" group, gear icon), Control Panel items and classic
        # windows with their own icon (P2: "icon" in --list-pages; the gear when it has none); its Run names too
        pages = settings_pages()
        page_names = set()
        sicon = "preferences-system"
        for it in items:
            if it.path and app_name(os.path.basename(it.path)) == "nfua-settings" and it.icon:
                sicon = it.icon
        known = _hicolor_names() if any(pg.get("icon") for pg in pages) else set()
        for pg in pages:
            kw = list(pg["aliases"]) + [pg["keywords"], pg["group"], "settings"] + run_by_page.get(pg["name"], [])
            items.append(_make("setting", "set:page:" + pg["name"], pg["title"], "%s settings" % pg["group"]
                               if pg["group"] else "Settings", "", kw, pg.get("exec") or [settings_bin(), "--page", pg["name"]],
                               page_icon(pg, sicon, known)))
            page_names.add(fold(pg["title"]))
        if pages:
            # an Xfce dialog under the same name as a Settings page would show twice: the page wins
            items = [it for it in items if not (it.type == "setting" and not it.key.startswith("set:page:")
                                                 and it.nfold in page_names)]
        cfg_dir = os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config")
        superseded = {"taskbar-settings": "taskbar", "date-time": "dateandtime", "search-settings": "search-index"}
        have = {pg["name"] for pg in pages}
        for key, name, kw, argv, icon in EXTRA_SETTINGS:
            if superseded.get(key) in have:
                continue                             # the Settings app has this page now
            argv = [a.replace("{here}", self.here).replace("{bin}", os.path.join(HOME, ".local", "bin"))
                    .replace("{config}", cfg_dir).replace("{taskbar_config}", _taskbar_config())
                    .replace("{notepad}", _app_command("nfua-notepad", os.path.join(HOME, ".local", "bin", "nfua-notepad")))
                    for a in argv]
            if not (os.path.isfile(argv[0]) or shutil.which(argv[0])):
                continue
            if any(a.startswith("/") and i and not os.path.exists(a) for i, a in enumerate(argv)):
                continue
            items.append(_make("setting", "set:" + key, name, "", "", [kw], argv, icon))
        sysprop = next((it for it in items if it.path
                        and app_name(os.path.basename(it.path)) == "nfua-sysprop"), None)
        if sysprop is not None:
            restore_create = any(it.path and app_name(os.path.basename(it.path)) == "nfua-restore-create"
                                 for it in items)
            for key, name, args, kw in SYSPROP_PHRASES:
                if key == "protection" and restore_create:
                    continue                     # Restore points' own Create window answers "Create a restore point"
                argv = [sysprop.argv[0]] + args          # + the Run box's names for this tab (SystemProperties*)
                items.append(_make("setting", "set:sysprop:" + key, name, "System Properties", "",
                                   [kw] + run_alias.get(_argv_key(argv), []), argv, sysprop.icon))
        items.extend(load_install_catalog(items, icon_names=known if pages else None))
        items.sort(key=lambda it: it.nfold)
        return items

    # ---- recent files (GTK's recently-used.xbel)
    def recent_files(self, limit=60):
        path = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share"), "recently-used.xbel")
        now = time.monotonic()
        if now - self.recent_checked > 5:
            self.recent_checked = now
            try:
                stamp = os.stat(path).st_mtime_ns
            except OSError:
                stamp = None
            if stamp != self.recent_stamp:
                self.recent_stamp = stamp
                self.recent = _read_xbel(path) if stamp else []
        return self.recent[:limit]


# ----------------------------------------------------------------------------- nfua-install curated catalog

_INSTALL_SUFFIXES = ("-installer", "-stable", "-studio")


def install_catalog_dir():
    """Directory holding nfua-install's curated JSON catalog (packaged, dev checkout, or test override).
    Returns None when nfua-install is not present."""
    if "NFUA_SEARCH_INSTALL_CATALOG" in os.environ:
        p = os.environ["NFUA_SEARCH_INSTALL_CATALOG"]
        return p if p and os.path.isdir(p) else None
    cands = []
    try:
        import others
        f = others.folder("nfua-install")
        if f:
            cands.append(os.path.join(f, "catalog"))
    except Exception:                                   # noqa: BLE001
        pass
    cands.append("/usr/lib/nfua/nfua-install/catalog")
    sibling = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "nfua-install", "catalog")
    if sibling not in cands:
        cands.append(sibling)
    for c in cands:
        if c and os.path.isdir(c):
            return c
    return None


def install_bin():
    """Executable for launching nfua-install --entry <id>."""
    if _env("INSTALL_BIN"):
        return _env("INSTALL_BIN")
    cmd = _app_command("nfua-install", "")
    if cmd and os.path.isfile(cmd) and os.access(cmd, os.X_OK):
        return cmd
    return shutil.which("nfua-install") or "nfua-install"


def _install_roots(catalog_dir=None):
    roots = []
    if catalog_dir:
        roots.append(os.path.dirname(os.path.abspath(catalog_dir)))
    try:
        import others
        f = others.folder("nfua-install")
        if f and f not in roots:
            roots.append(f)
    except Exception:                                   # noqa: BLE001
        pass
    for r in ("/usr/lib/nfua/nfua-install",
              os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "nfua-install")):
        if r not in roots:
            roots.append(r)
    return [r for r in roots if r and os.path.isdir(r)]


def _candidate_stems(entry_id, package="", flatpak_id=""):
    out = []
    for raw in (flatpak_id, package, entry_id):
        if raw and raw not in out:
            out.append(raw)
        for suf in _INSTALL_SUFFIXES:
            if raw and raw.endswith(suf):
                stem = raw[:-len(suf)]
                if stem and stem not in out:
                    out.append(stem)
    return out


def install_icon(entry_id, package="", flatpak_id="", catalog_dir=None, known=None):
    """Best crisp icon path or theme icon name for an uninstalled catalog entry, without failing
    when nfua-install or icon caches are missing."""
    cands = _candidate_stems(entry_id, package, flatpak_id)
    cache_base = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.join(HOME, ".cache"),
                              "nfua", "install", "icons")
    if os.path.isdir(cache_base):
        for c in cands:
            safe = re.sub(r"[^A-Za-z0-9._-]+", "_", c).strip("._-")
            for sz in (48, 64, 32, 96, 128):
                p = os.path.join(cache_base, "%s_%d.png" % (safe, sz))
                if os.path.isfile(p) and os.path.getsize(p) > 0:
                    return p
    # System/user AppStream icon caches (for uninstalled packages / flatpaks)
    for sw_root in ("/var/cache/swcatalog/icons", "/var/lib/swcatalog/icons", "/var/lib/app-info/icons"):
        if not os.path.isdir(sw_root):
            continue
        try:
            origins = sorted(os.listdir(sw_root))
        except OSError:
            continue
        for origin in origins:
            for sz in ("48x48", "64x64", "128x128", "64x64@2"):
                sdir = os.path.join(sw_root, origin, sz)
                if not os.path.isdir(sdir):
                    continue
                try:
                    files = os.listdir(sdir)
                except OSError:
                    continue
                low_map = {fn.lower(): fn for fn in files if fn.endswith(".png")}
                for c in cands:
                    cl = c.lower()
                    for fn_l, fn in low_map.items():
                        if fn_l == cl + ".png" or fn_l.startswith(cl + "_") or fn_l.endswith("_" + cl + ".png") or fn_l.endswith("." + cl + ".png"):
                            return os.path.join(sdir, fn)
    # hicolor theme / pixmaps
    hicolor = known if known is not None else _hicolor_names()
    for c in cands:
        if c in hicolor:
            return c
        for ext in ("png", "svg", "xpm"):
            p = os.path.join("/usr/share/pixmaps", "%s.%s" % (c, ext))
            if os.path.isfile(p):
                return p
    # nfua-install's own packaged or checkout icons/ directory
    for root in _install_roots(catalog_dir):
        idir = os.path.join(root, "icons")
        if not os.path.isdir(idir):
            continue
        for c in cands:
            for rel in ("%s.png" % c, "%s.svg" % c, os.path.join("apps", "%s.png" % c),
                        os.path.join("apps", "%s.svg" % c)):
                p = os.path.join(idir, rel)
                if os.path.isfile(p):
                    return p
        for rel in (os.path.join("app", "png-full", "app-installer_48.png"),
                    os.path.join("app", "png-full", "app-installer_32.png"),
                    os.path.join("app", "svg", "app-installer.svg"),
                    os.path.join("tabs", "png-full", "tab-browse-apps_48.png")):
            p = os.path.join(idir, rel)
            if os.path.isfile(p):
                return p
    return "nfua-install" if "nfua-install" in hicolor else "system-software-install"


def _installed_matcher(items):
    """Build fast lookup sets for detecting already-installed .desktop entries and executables."""
    names, stems, bins, wms, flatpaks = set(), set(), set(), set(), set()
    for it in items:
        if it.nfold:
            names.add(it.nfold)
        if it.binary and it.binary not in ("env", "sh", "bash", "python3", "flatpak", "snap"):
            bins.add(fold(it.binary))
        if it.wmclass:
            wms.add(fold(it.wmclass))
        if it.path:
            stem = os.path.splitext(os.path.basename(it.path))[0]
            stems.add(fold(stem))
            stems.add(fold(app_name(stem)))
        for arg in (it.argv or ()):
            if "." in arg and not arg.startswith(("/", "-")) and re.fullmatch(r"[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+){2,}", arg):
                flatpaks.add(fold(arg))
    all_tokens = names | stems | bins | wms | flatpaks

    def is_installed(entry_id, title, package="", flatpak_id="", aliases=()):
        checks = [title, entry_id, package, flatpak_id]
        for suf in _INSTALL_SUFFIXES:
            if package and package.endswith(suf):
                checks.append(package[:-len(suf)])
        for c in checks:
            if c and fold(c) in all_tokens:
                return True
        if flatpak_id and fold(flatpak_id) in flatpaks:
            return True
        for a in aliases:
            if a and " " not in a and fold(a) in (stems | bins | wms):
                return True
        for c in _candidate_stems(entry_id, package, ""):
            if c and "." not in c and shutil.which(c):
                return True
        return False

    return is_installed


_ENTRY_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:+-]{0,63}")


def _cstr(v):
    return v.strip() if isinstance(v, str) else ""


def _read_json(path):
    import json
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load_install_catalog(installed_items=(), icon_names=None):
    """Index nfua-install's curated catalog (programs.json, featured.json, gaming.json) as
    1-click 'Install <App>' items for apps that are not already installed."""
    cat_dir = install_catalog_dir()
    if not cat_dir:
        return []
    prog_data = _read_json(os.path.join(cat_dir, "programs.json"))
    feat_data = _read_json(os.path.join(cat_dir, "featured.json"))
    game_data = _read_json(os.path.join(cat_dir, "gaming.json"))
    if not prog_data and not feat_data:
        return []

    entries = []
    by_id = {}
    by_pkg = {}

    raw_progs = prog_data.get("programs")
    for p in (raw_progs if isinstance(raw_progs, list) else ()):
        if not isinstance(p, dict):
            continue
        eid = _cstr(p.get("id"))
        title = _cstr(p.get("title"))
        if not eid or not title or not _ENTRY_ID_RE.fullmatch(eid):
            continue
        raw_route = p.get("route")
        route = raw_route if isinstance(raw_route, dict) else {}
        via = _cstr(route.get("via"))
        pkg = _cstr(route.get("package"))
        fpid = _cstr(route.get("id")) if via == "flathub" else ""
        raw_names = p.get("names")
        names = [n.strip() for n in raw_names if isinstance(n, str) and n.strip()] if isinstance(raw_names, list) else []
        rec = {
            "id": eid,
            "title": title,
            "about": _cstr(p.get("about")),
            "names": names,
            "package": pkg,
            "flatpak_id": fpid,
            "keywords": [],
        }
        pub = _cstr(p.get("publisher"))
        if pub:
            rec["keywords"].append(pub)
        entries.append(rec)
        by_id[eid] = rec
        if pkg:
            by_pkg[pkg] = rec

    raw_secs = game_data.get("sections")
    for sec in (raw_secs if isinstance(raw_secs, list) else ()):
        if not isinstance(sec, dict):
            continue
        sec_name = _cstr(sec.get("name"))
        raw_pids = sec.get("programs")
        for pid in (raw_pids if isinstance(raw_pids, list) else ()):
            if not isinstance(pid, str):
                continue
            rec = by_id.get(pid.strip())
            if rec is not None:
                rec["keywords"].extend([w for w in ("gaming", sec_name) if w])

    raw_meta = feat_data.get("meta")
    meta = raw_meta if isinstance(raw_meta, dict) else {}
    raw_cats = feat_data.get("categories")
    for cat in (raw_cats if isinstance(raw_cats, list) else ()):
        if not isinstance(cat, dict):
            continue
        cat_name = _cstr(cat.get("name"))
        raw_pkgs = cat.get("packages")
        for pkg in (raw_pkgs if isinstance(raw_pkgs, list) else ()):
            if not isinstance(pkg, str):
                continue
            pkg = pkg.strip()
            if not pkg:
                continue
            if pkg.startswith("program:"):
                rec = by_id.get(pkg[8:].strip())
                if rec is not None and cat_name:
                    rec["keywords"].append(cat_name)
                continue
            if pkg in by_pkg or pkg in by_id:
                rec = by_pkg.get(pkg) or by_id.get(pkg)
                if cat_name:
                    rec["keywords"].append(cat_name)
                continue
            if not _ENTRY_ID_RE.fullmatch(pkg):
                continue
            m_raw = meta.get(pkg)
            m = m_raw if isinstance(m_raw, dict) else {}
            title = _cstr(m.get("title")) or pkg
            about = _cstr(m.get("summary"))
            rec = {
                "id": pkg,
                "title": title,
                "about": about,
                "names": [pkg, title],
                "package": pkg,
                "flatpak_id": "",
                "keywords": [cat_name] if cat_name else [],
            }
            entries.append(rec)
            by_id[pkg] = rec
            by_pkg[pkg] = rec

    raw_cur = feat_data.get("curated")
    for cur in (raw_cur if isinstance(raw_cur, list) else ()):
        if not isinstance(cur, dict):
            continue
        eid = _cstr(cur.get("id"))
        title = _cstr(cur.get("title"))
        if not eid or not title or not _ENTRY_ID_RE.fullmatch(eid):
            continue
        pkg = _cstr(cur.get("package"))
        if eid in by_id or (pkg and pkg in by_pkg):
            continue
        rec = {
            "id": eid,
            "title": title,
            "about": _cstr(cur.get("subtitle")),
            "names": [eid, title] + ([pkg] if pkg else []),
            "package": pkg,
            "flatpak_id": "",
            "keywords": [],
        }
        entries.append(rec)
        by_id[eid] = rec

    is_installed = _installed_matcher(installed_items)
    known = icon_names if icon_names is not None else _hicolor_names()
    exe = install_bin()
    out = []
    for rec in entries:
        if is_installed(rec["id"], rec["title"], rec["package"], rec["flatpak_id"], rec["names"]):
            continue
        icon = install_icon(rec["id"], package=rec["package"], flatpak_id=rec["flatpak_id"],
                            catalog_dir=cat_dir, known=known)
        kws = []
        seen_kw = set()
        for w in ([rec["title"], rec["id"]] + rec["names"] + rec["keywords"]
                  + ([rec["package"]] if rec["package"] else []) + ([rec["flatpak_id"]] if rec["flatpak_id"] else [])):
            if w and w not in seen_kw:
                seen_kw.add(w)
                kws.append(w)
        out.append(_make("app", "install:" + rec["id"], "Install " + rec["title"],
                         "App Installer", rec["about"], kws, [exe, "--entry", rec["id"]], icon,
                         match_name=rec["title"], install=True, entry_id=rec["id"]))
    return out


_BOOKMARK = re.compile(r'<bookmark\s+href="([^"]+)"([^>]*)>', re.S)
_ATTR = re.compile(r'(modified|visited|added)="([^"]+)"')


def _ts(s):
    try:
        s = s.strip().rstrip("Z")
        base, _, frac = s.partition(".")
        return time.mktime(time.strptime(base, "%Y-%m-%dT%H:%M:%S")) - time.timezone
    except (ValueError, OverflowError):
        return 0.0


def _read_xbel(path):
    """[(path, last used)] newest first; local files only."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read(8 << 20)
    except OSError:
        return []
    out = {}
    for m in _BOOKMARK.finditer(text):
        href = m.group(1).replace("&amp;", "&")
        u = urlparse(href)
        if u.scheme != "file":
            continue
        p = unquote(u.path)
        attrs = dict(_ATTR.findall(m.group(2)))
        t = max(_ts(attrs.get("modified", "")), _ts(attrs.get("visited", "")))
        if p and t > out.get(p, 0):
            out[p] = t
    return sorted(out.items(), key=lambda kv: -kv[1])
