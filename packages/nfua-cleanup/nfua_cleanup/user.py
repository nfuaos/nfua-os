"""The categories a user may clean without a password (no root). Each one: roots, scan, clean."""

import os
import re
import stat
import urllib.parse

from nfua_cleanup import base, guard
from nfua_cleanup.base import FileCategory, Scan, Cleaned


class Trash(FileCategory):
    id = "trash"
    name = "Recycle Bin"
    description = ("Files and folders you deleted to the Recycle Bin. They stay there until you empty it; "
                   "after the clean-up they cannot be brought back.")
    default = False
    kept_subdirs = ("files", "info", "expunged")

    def roots(self, ctx):
        return [os.path.join(ctx.data_home(), "Trash")]

    def originals(self, ctx):
        """(original path, deletion date) per item, read from the .trashinfo files."""
        info = os.path.join(self.roots(ctx)[0], "info")
        out = []
        try:
            names = sorted(os.listdir(info))
        except OSError:
            return out
        for n in names:
            if not n.endswith(".trashinfo"):
                continue
            path = date = ""
            try:
                with open(os.path.join(info, n), encoding="utf-8", errors="replace") as f:
                    for line in f.read(8192).splitlines():
                        if line.startswith("Path="):
                            path = urllib.parse.unquote(line[5:])
                        elif line.startswith("DeletionDate="):
                            date = line[13:]
            except OSError:
                continue
            out.append({"name": n[:-len(".trashinfo")], "path": path, "deleted": date})
        return out

    def scan(self, ctx):
        s = super().scan(ctx)
        if s.available:
            orig = self.originals(ctx)
            s.extra["originals"] = orig[:base.SAMPLE]
            s.extra["entries"] = len(orig)
            s.view = os.path.join(self.roots(ctx)[0], "files")
        return s


class Thumbnails(FileCategory):
    id = "thumbnails"
    name = "Thumbnails"
    description = ("Small preview pictures of your pictures, videos and documents, kept so folders open "
                   "faster. They are made again when needed.")
    default = True

    def roots(self, ctx):
        return [os.path.join(ctx.cache_home(), "thumbnails")]


class TempFiles(FileCategory):
    id = "temp"
    name = "Temporary files"
    description = ("Temporary files of yours in the shared temporary folders that nobody changed or "
                   "opened for more than a week. Programs usually remove these themselves.")
    default = True
    min_age_days = 7
    owner_only = True
    keep_dirs = False
    SKIP = re.compile(
        r"(\.X\d*-?lock|\.X11-unix|\.ICE-unix|\.XIM-unix|\.font-unix|\.Test-unix|"
        r"\.xfsm-ICE-.*|systemd-private-.*|"
        r"\.?com\.google\.Chrome\..*|\.?org\.chromium\.Chromium\..*|"
        r"\.?com\.brave\.Browser\..*|\.?com\.vivaldi\.Vivaldi\..*|"
        r"dbus-.*|ssh-.*|tmux-.*)"
    )
    SINGLETON_FILES = ("SingletonCookie", "SingletonLock", "SingletonSocket")

    def roots(self, ctx):
        return [ctx.at("/tmp"), ctx.at("/var/tmp")]

    def wanted(self, ctx, path, st):
        if path:
            for r in self.roots(ctx):
                if guard.inside(path, r) and path != r:
                    first = path[len(r):].lstrip("/").split("/")[0]
                    if self.SKIP.fullmatch(first):
                        return False
            if os.path.basename(path) in self.SINGLETON_FILES:
                return False
            if not stat.S_ISDIR(st.st_mode) and os.path.lexists(
                    os.path.join(os.path.dirname(path), "SingletonSocket")):
                return False
        return super().wanted(ctx, path, st)


class DevCaches(FileCategory):
    id = "devcaches"
    name = "Developer download caches"
    description = ("Packages that pip, npm and yarn downloaded once and keep in case they are needed again. "
                   "They are downloaded again when a program asks for them.")

    def roots(self, ctx):
        c = ctx.cache_home()
        return [os.path.join(c, "pip"), os.path.join(ctx.home, ".npm", "_cacache"), os.path.join(c, "yarn")]


class FontCache(FileCategory):
    id = "fontcache"
    name = "Font cache"
    description = "The list of your fonts kept for a quick start of programs. It is built again at the next start."

    def roots(self, ctx):
        return [os.path.join(ctx.cache_home(), "fontconfig")]


class ShaderCaches(FileCategory):
    id = "shadercache"
    name = "Graphics shader caches"
    description = ("Compiled graphics programs of games and apps (Mesa and NVIDIA caches). Removing them "
                   "frees space; the first start of a game afterwards may stutter while they are built again.")

    def roots(self, ctx):
        c = ctx.cache_home()
        return [os.path.join(c, "mesa_shader_cache"), os.path.join(c, "mesa_shader_cache_db"),
                os.path.join(c, "nvidia", "GLCache"), os.path.join(ctx.home, ".nv", "GLCache"),
                os.path.join(c, "radv_builtin_shaders")]


APP_DIRS = ("/usr/share/applications", "/usr/local/share/applications",
            "/var/lib/flatpak/exports/share/applications", "/var/lib/snapd/desktop/applications")


def desktop_name(ctx, ids):
    """The Name= of the first menu entry (<id>.desktop, the user's own folders first) that exists, else
    None: a browser is shown by the name its own menu entry gives, so no product name lives in this code."""
    dirs = [os.path.join(ctx.data_home(), "applications"),
            os.path.join(ctx.data_home(), "flatpak", "exports", "share", "applications")]
    dirs += [ctx.at(d) for d in APP_DIRS]
    for i in ids:
        for d in dirs:
            try:
                with open(os.path.join(d, i + ".desktop"), encoding="utf-8", errors="replace") as f:
                    lines = f.read(65536).splitlines()
            except OSError:
                continue
            group = None
            for ln in lines:
                ln = ln.strip()
                if ln.startswith("["):
                    group = ln
                elif group == "[Desktop Entry]" and ln.startswith("Name="):
                    n = " ".join(ln[5:].split())[:60]
                    if n:
                        return n
    return None


class BrowserCache(FileCategory):
    """A browser's disk cache. Greyed while the browser runs (its lock names a live process). Shown by the
    name of the browser's own menu entry (`apps`: desktop ids), else by its cache folder."""
    default = True
    kind = "singleton"         # "singleton": <config>/SingletonLock -> host-pid; "profiles": <config>/<profile>/lock
    config = ""                # below the config home ("singleton") or the home ("profiles")
    cache = ""                 # below the cache home

    def __init__(self, bid, apps, config, cache, kind="singleton"):
        self.id = "browser-" + bid
        self.apps = tuple(apps)
        self.config, self.cache, self.kind = config, cache, kind
        self.named(None)

    def named(self, ctx):
        """Name, title and description for CTX (None: by the cache folder only)."""
        title = desktop_name(ctx, self.apps) if ctx is not None else None
        if title:
            self.title, self.name = title, "%s cache" % title
            who = title
        else:
            self.title = "The web browser"
            self.name = "Web browser cache (~/.cache/%s)" % self.cache
            who = "the browser"
        self.description = ("Copies of web pages, pictures and scripts %s keeps to show sites faster. Your "
                            "history, passwords and sign-ins are not touched. %s must be closed."
                            % (who, who[0].upper() + who[1:]))
        return self.name

    def roots(self, ctx):
        return [os.path.join(ctx.cache_home(), self.cache)]

    def installed(self, ctx):
        return os.path.isdir(self.roots(ctx)[0])

    def running(self, ctx):
        """The pid of the running browser (from its lock), else None."""
        if self.kind == "singleton":
            locks = [os.path.join(ctx.config_home(), self.config, "SingletonLock")]
        else:
            prof_dirs = [os.path.join(ctx.home, self.config)]
            xdg_sub = self.config.lstrip(".")
            if xdg_sub:
                xdg_prof = os.path.join(ctx.config_home(), xdg_sub)
                if xdg_prof not in prof_dirs:
                    prof_dirs.append(xdg_prof)
            locks = []
            for prof in prof_dirs:
                try:
                    for n in sorted(os.listdir(prof)):
                        locks.append(os.path.join(prof, n, "lock"))
                except OSError:
                    pass
        for lk in locks:
            try:
                target = os.readlink(lk)
            except OSError:
                continue
            m = re.search(r"(\d+)\Z", target)
            if m and base.pid_alive(ctx, m.group(1)):
                return int(m.group(1))
        return None

    def scan(self, ctx):
        self.named(ctx)
        pid = self.running(ctx)
        s = super().scan(ctx)
        if pid and s.available:
            s.available = False
            s.reason = "%s is open. Close it to clean its cache." % self.title
            s.extra["pid"] = pid
        return s

    def clean(self, ctx, options=None, report=None):
        self.named(ctx)
        if self.running(ctx):
            return Cleaned(skipped=[self.id], detail="%s is open: its cache was left alone" % self.title)
        return super().clean(ctx, options, report)


class UserCrashReports(FileCategory):
    id = "crash-user"
    name = "Your old crash reports"
    description = ("Reports written when one of your programs stopped unexpectedly, older than a week. "
                   "They are only useful for reporting that problem.")
    default = True
    min_age_days = 7
    owner_only = True
    keep_dirs = True

    def roots(self, ctx):
        return [ctx.at("/var/crash")]

    def wanted(self, ctx, path, st):
        name = os.path.basename(path)            # crash reports are named <program>.<uid>.crash
        return name.endswith((".crash", ".upload", ".uploaded")) and ".%d." % ctx.uid in name \
            and super().wanted(ctx, path, st)


class ShellLogs(FileCategory):
    id = "shell-logs"
    name = "Old logs of the desktop's own programs"
    description = ("Log files the desktop's programs wrote more than a week ago. Recent logs are kept so a "
                   "problem of today can still be looked into.")
    default = True
    min_age_days = 7
    keep_dirs = True
    LOG = re.compile(r"(\.log|\.log\.\d+|\.log\.gz|\.log\.old|\.old)\Z")

    def roots(self, ctx):
        return [os.path.join(ctx.state_home(), "nfua"), os.path.join(ctx.cache_home(), "nfua")]

    def wanted(self, ctx, path, st):
        return bool(self.LOG.search(os.path.basename(path) if path else ".log")) and super().wanted(ctx, path, st)


BROWSERS = [      # id, desktop ids of the menu entry (deb / flatpak / snap), config folder, cache folder
    BrowserCache("chrome", ("google-chrome", "com.google.Chrome"), "google-chrome", "google-chrome"),
    BrowserCache("chromium", ("chromium", "chromium-browser", "chromium_chromium", "org.chromium.Chromium"),
                 "chromium", "chromium"),
    BrowserCache("brave", ("brave-browser", "com.brave.Browser"), "BraveSoftware/Brave-Browser",
                 "BraveSoftware/Brave-Browser"),
    BrowserCache("vivaldi", ("vivaldi-stable", "vivaldi", "com.vivaldi.Vivaldi"), "vivaldi", "vivaldi"),
    BrowserCache("firefox", ("firefox", "firefox_firefox", "firefox-esr", "org.mozilla.firefox"), ".mozilla/firefox",
                 "mozilla/firefox", kind="profiles"),
]

CATEGORIES = [Trash(), Thumbnails(), TempFiles(), *BROWSERS, UserCrashReports(), ShellLogs(),
              DevCaches(), FontCache(), ShaderCaches()]
