"""What "open X" / "close X" can name: the apps of the desktop's .desktop files, the installed
Steam games, and spoken aliases (built-in ones plus aliases.conf in the settings folder,
~/.config/nfua/voice).

Standard library and the toolkit-free part of nfua_common only (runs in the system python3 and
in the Whisper venv).

    cat = Catalog.load()
    app, score = cat.find("chrome")        # App("Google Chrome"), 101 (a built-in alias)
    cat.apps                               # every launchable App

Entries that could end the session or lose data are never in the catalog (BLOCK below), so no
spoken name can reach them.
"""

import difflib
import glob
import json
import os
import pwd
import re
import subprocess

import wire  # first: finds the library
from nfua_common import apps as shell_apps

HOME = os.environ.get("HOME") or pwd.getpwuid(os.getuid()).pw_dir

# Never launchable by voice (matched against the entry's id, Name and Exec, lower case).
# Whole words where a word could sit inside a harmless name ("format" in "Information").
BLOCK = re.compile(r"shut ?down|power ?off|poweroff|reboot|restart-pc|log ?out|logout|sign ?out|"
                   r"suspend|hibernate|uninstall|\bhalt\b|screen-off|\bx?kill(?:all)?\b|\brm\b|\bformat\b|"
                   r"paste-rotation|brightness-toggle|display-fix|install\.py", re.I)

# Programs that start other programs: their name says nothing about the window they make.
GENERIC_EXEC = {"python", "python3", "sh", "bash", "env", "java", "wine", "steam", "xdg-open", "exo-open",
                "gio", "gtk-launch", "flatpak", "snap", "env", "nohup", "setsid", "systemd-run", "dbus-launch",
                "electron", "node", "perl", "ruby", "mono", "pkexec", "sudo"}

NUMBER_WORDS = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
                "seven": "7", "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12"}

# spoken name -> desktop id (without .desktop) of a program that is not part of the shell. Only
# used when that id exists. Names for the user's own launchers and games belong in aliases.conf
# (read_aliases), not here.
BUILTIN_ALIASES = {
    "chrome": "google-chrome", "google chrome": "google-chrome", "browser": "google-chrome",
    "web browser": "google-chrome", "internet": "google-chrome",
    "terminal": "xfce4-terminal", "console": "xfce4-terminal", "command prompt": "xfce4-terminal",
    "cmd": "xfce4-terminal", "shell": "xfce4-terminal",
    "steam": "steam",
    "torrent": "org.qbittorrent.qBittorrent", "torrents": "org.qbittorrent.qBittorrent",
    "q bittorrent": "org.qbittorrent.qBittorrent", "qbittorrent": "org.qbittorrent.qBittorrent",
    "parsec": "parsecd", "davinci": "com.blackmagicdesign.resolve", "resolve": "com.blackmagicdesign.resolve",
    "davinci resolve": "com.blackmagicdesign.resolve",
}

# spoken name -> an app of the shell by its NEW name, or "<new name>:<entry>" for one more menu
# entry of that app (<name>-<entry>.desktop). The desktop file is found by the new name or, while
# the app has not moved yet, by an old name of the library's transition table (shell_entry).
SHELL_ALIASES = {
    "paint": "nfua-paint",
    "explorer": "nfua-explorer", "file explorer": "nfua-explorer", "files": "nfua-explorer",
    "file manager": "nfua-explorer",
    "this pc": "nfua-explorer:this-pc", "my computer": "nfua-explorer:this-pc",
    "task manager": "nfua-taskmgr", "settings": "nfua-settings", "control panel": "nfua-settings",
    "calculator": "nfua-calc", "calc": "nfua-calc",
    "notepad": "nfua-notepad", "text editor": "nfua-notepad",
    "commander": "nfua-commander", "nfua commander": "nfua-commander",
    "run": "nfua-run", "run box": "nfua-run", "run dialog": "nfua-run",
    "snipping tool": "snip", "snip": "snip",
    "notification center": "nfua-actioncenter", "notifications": "nfua-actioncenter",
    "clipboard": "nfua-clipboard", "clipboard history": "nfua-clipboard",
    "start menu": "nfua-startmenu", "start": "nfua-startmenu",
    "photos": "nfua-photoviewer", "photo viewer": "nfua-photoviewer", "regedit": "nfua-regedit",
    "registry": "nfua-regedit", "registry editor": "nfua-regedit", "services": "nfua-services",
    "event viewer": "nfua-eventviewer", "device manager": "nfua-devmgr", "disk management": "nfua-diskmgmt",
    "computer management": "nfua-compmgmt", "task scheduler": "nfua-tasksched", "sound": "nfua-sound",
    "sound settings": "nfua-sound", "installed programs": "nfua-programs", "fonts": "nfua-fontmgr",
    "firewall": "nfua-firewall", "system information": "nfua-msinfo", "power options": "nfua-power",
    "user accounts": "nfua-accounts", "system properties": "nfua-sysprop", "search": "nfua-search",
}


def norm(s):
    """Lower case words: punctuation and marks out, "&" -> "and", number words -> digits,
    letters glued to digits split ("cs2" -> "cs 2"), one space between words."""
    s = (s or "").lower().replace("®", "").replace("™", "").replace("©", "").replace("&", " and ")
    s = s.replace("'", "").replace("’", "")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = re.sub(r"(?<=[a-z])(?=[0-9])|(?<=[0-9])(?=[a-z])", " ", s)
    words = [NUMBER_WORDS.get(w, w) for w in s.split()]
    return " ".join(words)


def squash(s):
    return s.replace(" ", "")


class App:
    def __init__(self, id, name, exec_argv, path="", generic="", keywords=(), wm_class="",
                 hidden=False, steam_id=""):
        self.id = id
        self.name = re.sub(r"\s+", " ", name.replace("®", "").replace("™", "")).strip()
        self.exec_argv = list(exec_argv)
        self.path = path
        self.generic = generic
        self.keywords = list(keywords)
        self.wm_class = wm_class
        self.hidden = hidden                 # NoDisplay=true: launchable, ranked a little lower
        self.steam_id = steam_id
        self.aliases = []                    # spoken names given by an alias

    def __repr__(self):
        return "App(%r, %r)" % (self.id, self.name)

    def launch_argv(self):
        """What starts it: `gio launch FILE` for a desktop file (field codes, Terminal=, the
        desktop's own launch rules), `steam steam://rungameid/N` for a bare Steam game."""
        if self.path:
            return ["gio", "launch", self.path]
        return list(self.exec_argv)

    def spoken_names(self):
        """(normalized name, weight) pairs, best first."""
        out = [(norm(a), 101) for a in self.aliases]      # an alias wins a tie with a plain name
        out.append((norm(self.name), 100))
        if self.generic:
            out.append((norm(self.generic), 80))
        for k in self.keywords:
            out.append((norm(k), 70))
        return [(n, w) for n, w in out if n]

    @property
    def label(self):
        """The name to show: "Open Home Assistant App" -> "Home Assistant", "Notes (focus/open)"
        -> "Notes"."""
        t = re.sub(r"\s*\(.*?\)", "", self.name)
        t = re.sub(r"^(?:open|launch|toggle|start)\s+|\s+app$", "", t, flags=re.I).strip()
        return t or self.name

    def wm_keys(self):
        """Lower-case WM_CLASS names (instance or class) whose windows belong to this app."""
        keys = set()
        if self.wm_class:
            keys.add(self.wm_class.lower())
        if self.steam_id:
            keys.add("steam_app_%s" % self.steam_id)
            return keys
        argv = self.exec_argv
        web_app = [a for a in argv if a.startswith(("--app-id=", "--app="))]
        if web_app:                      # a Chrome web app: its windows are crx_<id>, never the browser's
            for a in web_app:
                if a.startswith("--app-id="):
                    keys.add("crx_" + a.split("=", 1)[1].lower())
            return {k for k in keys if len(k) >= 3}
        if self.wm_class:
            return {k for k in keys if len(k) >= 3}
        stem = self.id.lower()
        keys.add(stem)
        if "." in stem:
            keys.add(stem.rsplit(".", 1)[1])
        if argv:
            prog = os.path.basename(argv[0]).lower()
            if prog not in GENERIC_EXEC and not prog.startswith("python"):
                keys.add(prog)
            elif prog.startswith("python") and len(argv) > 1 and argv[1].endswith(".py"):
                keys.add(os.path.basename(os.path.dirname(argv[1])).lower())
        return {k for k in keys if len(k) >= 3}


# ---------------------------------------------------------------- reading the desktop files --

def _data_dirs():
    env = wire.env("DATA_DIRS")
    if env is not None:
        return [d for d in env.split(":") if d]
    home_data = os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share")
    dirs = [home_data] + (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    dirs += [os.path.join(HOME, ".local/share/flatpak/exports/share"), "/var/lib/flatpak/exports/share",
             "/var/lib/snapd/desktop"]
    out = []
    for d in dirs:
        if d and d not in out:
            out.append(d)
    return out


def _unescape_exec(value):
    """Exec= split into argv: quoting per the desktop entry spec, field codes (%f %U ...) out."""
    argv, cur, quoted, esc, have = [], [], False, False, False
    for ch in value:
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == '"':
            quoted = not quoted
            have = True
        elif ch.isspace() and not quoted:
            if cur or have:
                argv.append("".join(cur))
            cur, have = [], False
        else:
            cur.append(ch)
    if cur or have:
        argv.append("".join(cur))
    return [a.replace("%%", "%") for a in argv if not re.fullmatch(r"%[a-zA-Z]", a)]


def read_desktop_file(path):
    """The [Desktop Entry] group as a dict (unlocalized keys only), {} when unreadable."""
    out, inside = {}, False
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("["):
                    inside = line == "[Desktop Entry]"
                    continue
                if inside and "=" in line:
                    k, v = line.split("=", 1)
                    k = k.strip()
                    if "[" not in k:
                        out[k] = v.strip()
    except OSError:
        return {}
    return out


def _shown_in_xfce(d):
    only = [x for x in d.get("OnlyShowIn", "").split(";") if x]
    nots = [x for x in d.get("NotShowIn", "").split(";") if x]
    if only and "XFCE" not in only:
        return False
    return "XFCE" not in nots


def _app_from_desktop(path, did):
    d = read_desktop_file(path)
    if d.get("Type", "Application") != "Application" or d.get("Hidden", "").lower() == "true":
        return None
    if not d.get("Name") or not d.get("Exec") or not _shown_in_xfce(d):
        return None
    if BLOCK.search(did) or BLOCK.search(d.get("Name", "")) or BLOCK.search(d.get("Exec", "")):
        return None
    argv = _unescape_exec(d["Exec"])
    if not argv:
        return None
    m = re.search(r"steam://rungameid/(\d+)", d["Exec"])
    return App(did, d["Name"], argv, path=path, generic=d.get("GenericName", ""),
               keywords=[k for k in d.get("Keywords", "").split(";") if k.strip()],
               wm_class=d.get("StartupWMClass", ""), hidden=d.get("NoDisplay", "").lower() == "true",
               steam_id=m.group(1) if m else "")


def _steam_libraries():
    env = wire.env("STEAM_LIBS")
    if env is not None:
        return [d for d in env.split(":") if d]
    out = []
    for vdf in (os.path.join(HOME, ".steam/steam/steamapps/libraryfolders.vdf"),
                os.path.join(HOME, ".local/share/Steam/steamapps/libraryfolders.vdf")):
        try:
            with open(vdf, encoding="utf-8", errors="replace") as f:
                for m in re.finditer(r'"path"\s+"([^"]+)"', f.read()):
                    if m.group(1) not in out:
                        out.append(m.group(1))
        except OSError:
            pass
    return out


STEAM_TOOLS = re.compile(r"proton|steam linux runtime|steamworks|redistributable|steamvr", re.I)


def _steam_games():
    games = {}
    for lib in _steam_libraries():
        for acf in glob.glob(os.path.join(lib, "steamapps", "appmanifest_*.acf")):
            try:
                with open(acf, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            aid = re.search(r'"appid"\s+"(\d+)"', text)
            name = re.search(r'"name"\s+"([^"]+)"', text)
            if aid and name and not STEAM_TOOLS.search(name.group(1)):
                games[aid.group(1)] = name.group(1)
    return games


def read_aliases(path):
    """User aliases: `spoken name = desktop-id` lines (also `= url:https://...` and
    `= folder:~/Path`); # starts a comment."""
    out = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.split("#", 1)[0].strip()
                if "=" in line:
                    k, v = line.split("=", 1)
                    if norm(k) and v.strip():
                        out[norm(k)] = v.strip()
    except OSError:
        pass
    return out


def config_dir():
    """The settings folder (~/.config/nfua/voice; see wire.config_dir)."""
    return wire.config_dir()


def _exec_names(app):
    """Names an app's Exec= starts: the program's file name, and for `python3 <folder>/x.py` the
    script's folder name."""
    argv = app.exec_argv
    if not argv:
        return set()
    prog = os.path.basename(argv[0])
    if prog.startswith("python") and len(argv) > 1 and argv[1].endswith(".py"):
        return {os.path.basename(os.path.dirname(argv[1]))}
    return {prog}


def shell_entry(target, by_id, apps):
    """The App of a SHELL_ALIASES target, None when the app is not installed.

    "<new>" or "<new>:<entry>": the desktop id <name>[-<entry>] or net.local.<name>[-<entry>] for the
    new name first, then each old name (nfua_common.apps); a shown entry beats a hidden one. With
    no such id (a menu entry named otherwise), the app whose Exec= starts one of those names."""
    new, _, entry = target.partition(":")
    names = []
    for kind in ("folder", "command"):
        names += [n for n in shell_apps.names(new, kind) if n not in names]
    found = []
    for n in names:
        stem = n + "-" + entry if entry else n
        for did in (stem, "net.local." + stem):
            if did in by_id:
                found.append(by_id[did])
    if not found and not entry:
        found = [a for a in apps if _exec_names(a) & set(names)]
    shown = [a for a in found if not a.hidden]
    return (shown or found or [None])[0]


def read_settings_pages():
    """The Settings app's pages: [{"name", "title", "aliases", ...}] from `nfua-settings --list-pages
    --json` (its own list; $NFUA_VOICE_SETTINGS_PAGES names a JSON file instead, for tests)."""
    given = wire.env("SETTINGS_PAGES")
    try:
        if given:
            with open(given, encoding="utf-8") as f:
                data = json.load(f)
        else:
            cmd = shell_apps.command("nfua-settings")
            if not cmd:
                return []
            r = subprocess.run([cmd, "--list-pages", "--json"], capture_output=True, text=True, timeout=10)
            data = json.loads(r.stdout) if r.returncode == 0 else []
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    return [p for p in data if isinstance(p, dict) and p.get("name")] if isinstance(data, list) else []


class Catalog:
    def __init__(self, apps, aliases=None):
        self.apps = apps
        self._pages = None
        self.by_id = {a.id: a for a in apps}
        self.targets = {}                    # alias -> "url:..." / "folder:..." (not an app)
        self.add_aliases(aliases or {})

    def add_aliases(self, aliases):
        for spoken, target in aliases.items():
            spoken = norm(spoken)
            if target.startswith(("url:", "folder:")):
                self.targets[spoken] = target
            else:
                app = self.by_id.get(target[:-8] if target.endswith(".desktop") else target)
                if app is not None and spoken not in app.aliases:
                    app.aliases.append(spoken)

    @classmethod
    def load(cls, alias_file=None):
        apps, seen = [], set()
        for base in _data_dirs():
            root = os.path.join(base, "applications")
            for path in sorted(glob.glob(os.path.join(root, "**", "*.desktop"), recursive=True)):
                did = os.path.relpath(path, root)[:-8].replace("/", "-")
                if did in seen:
                    continue
                seen.add(did)                    # the first folder wins (user's own over system)
                app = _app_from_desktop(path, did)
                if app is not None:
                    apps.append(app)
        have_steam = {a.steam_id for a in apps if a.steam_id}
        for aid, name in sorted(_steam_games().items()):
            if aid not in have_steam:
                apps.append(App("steam:" + aid, name, ["steam", "steam://rungameid/" + aid], steam_id=aid))
        cat = cls(apps)
        aliases = {norm(k): v for k, v in BUILTIN_ALIASES.items()}
        for spoken, target in SHELL_ALIASES.items():
            app = shell_entry(target, cat.by_id, apps)
            if app is not None:
                aliases[norm(spoken)] = app.id
        for spoken, target in read_aliases(alias_file or os.path.join(config_dir(), "aliases.conf")).items():
            if target.startswith(("url:", "folder:")):
                cat.targets[spoken] = target     # a site / folder name keeps a built-in app alias of that name
            else:
                aliases[spoken] = target         # an app name replaces the built-in one
        cat.add_aliases(aliases)
        return cat

    # ------------------------------------------------------------------------- matching --

    @staticmethod
    def score(spoken, name):
        """How well the spoken words fit one name (0..100)."""
        if not spoken or not name:
            return 0
        if spoken == name:
            return 100
        if squash(spoken) == squash(name):
            return 97
        sw, nw = spoken.split(), name.split()
        if nw[:len(sw)] == sw:                               # "dota" -> "dota 2"
            return 90 if len(sw) * 2 >= len(nw) else 84
        if set(sw) <= set(nw):                                # "chrome" -> "google chrome"
            return 86 if len(sw) * 2 >= len(nw) else 80
        r = difflib.SequenceMatcher(None, squash(spoken), squash(name)).ratio()
        return int(r * 88) if r >= 0.8 else 0

    def find(self, spoken, minimum=80):
        """(App, score) of the best match for the spoken name, (None, 0) below `minimum`."""
        spoken = norm(spoken)
        best, best_score = None, 0
        for app in self.apps:
            s = 0
            for name, weight in app.spoken_names():
                s = max(s, self.score(spoken, name) * weight // 100)
            if s and app.hidden and not app.aliases:
                s -= 2                                        # a menu app beats a helper entry
            if s > best_score:
                best, best_score = app, s
        if best_score < minimum:
            return None, 0
        return best, best_score

    def settings_page(self, spoken):
        """The Settings page a spoken name means ("display", "mouse", "default apps"), else None."""
        if self._pages is None:
            self._pages = read_settings_pages()
        spoken = norm(spoken)
        for page in self._pages:
            names = [page.get("title", ""), page["name"]] + list(page.get("aliases") or [])
            if spoken in {norm(n) for n in names}:
                return page
        return None

    def target(self, spoken):
        """A user alias that is a url: / folder: target, else None."""
        return self.targets.get(norm(spoken))

    def vocabulary(self, limit=60):
        """Short names to prime Whisper with (aliases and games first)."""
        words = [app.name for app in self.apps if app.steam_id and not app.hidden]
        for app in self.apps:
            words += [a.title() for a in app.aliases if len(a) > 4 and min(len(x) for x in a.split()) > 1]
        out, seen = [], set()
        for w in words:
            if squash(norm(w)) not in seen:
                seen.add(squash(norm(w)))
                out.append(w)
        return out[:limit]
