"""Which application does a window belong to?

Builds an index of the installed .desktop launchers and matches windows to them by the
launcher name the window announces, its WM_CLASS, or its program name. The result decides
grouping, the button icon and what "pin" stores.
"""
import os
import shlex

from gi.repository import Gio, GLib

# first words of an Exec line that say nothing about the app
WRAPPERS = {"env", "sh", "bash", "python", "python3", "flatpak", "snap", "gtk-launch", "nice",
            "sudo", "pkexec", "exec", "systemd-run", "bwrap", "wine", "steam", "java", "electron"}
# script names too common to tell which app a window belongs to
GENERIC = {"run.py", "main.py", "app.py", "__main__.py", "start.py", "run.sh", "start.sh", "launch.sh", "run"}
# browsers whose "app" windows (--app=URL, installed web apps) share the browser's class
CHROME_LIKE = ("google-chrome", "chromium", "brave", "vivaldi")


def _is_chrome_like(name):
    return name.startswith(CHROME_LIKE) or name.endswith("-edge")


def strip_id(desktop_id):
    return desktop_id[:-8] if desktop_id.endswith(".desktop") else desktop_id


class AppIndex:
    def __init__(self):
        self.by_id = {}
        self.by_class = {}
        self.by_exec = {}
        self.reload()
        self.monitor = Gio.AppInfoMonitor.get()
        self.monitor.connect("changed", lambda *_: self.reload())
        self.on_changed = None

    def reload(self):
        by_id, by_class, by_exec = {}, {}, {}
        # launchers shown in menus win over hidden helper launchers that start the same program
        for app in sorted(Gio.AppInfo.get_all(), key=lambda a: not a.should_show()):
            did = app.get_id()
            if not did:
                continue
            key = strip_id(did).lower()
            by_id.setdefault(key, app)
            by_id.setdefault(key.rsplit(".", 1)[-1], app)       # org.xfce.mousepad -> mousepad
            wm = app.get_startup_wm_class()
            if wm:
                by_class.setdefault(wm.lower(), app)
            exe = self._program(app)
            if exe and exe not in GENERIC:
                by_exec.setdefault(exe, app)
        self.by_id, self.by_class, self.by_exec = by_id, by_class, by_exec
        if getattr(self, "on_changed", None):
            self.on_changed()

    def add(self, app, wm_class=None):
        """Make a launcher known right away (GIO notices new files a moment later)."""
        self.by_id[strip_id(app.get_id() or "").lower()] = app
        wm = wm_class or app.get_startup_wm_class()
        if wm:
            self.by_class[wm.lower()] = app

    def forget(self, app):
        for table in (self.by_id, self.by_class, self.by_exec):
            for k in [k for k, v in table.items() if v is app or v.get_filename() == app.get_filename()]:
                del table[k]

    @staticmethod
    def _program(app):
        try:
            words = shlex.split(app.get_commandline() or "")
        except ValueError:
            return None
        for w in words:
            if "=" in w and not w.startswith("/"):        # VAR=value after env
                continue
            if w.startswith("-") or w.startswith("%"):
                continue
            base = os.path.basename(w).lower()
            if base in WRAPPERS:
                continue
            return base
        return None

    def lookup(self, name, strict=False, exact=False):
        """A pinned entry -> DesktopAppInfo (name = desktop id with or without .desktop, or a path).
        strict: the name comes from outside (a window's hint, a D-Bus call): a path is only taken
        from the folders launchers normally live in, not from anywhere a program could write one.
        exact: only that very id (no other name of the app: "is the new launcher installed?")."""
        if not name:
            return None
        try:
            if os.path.isabs(name):
                if strict and not launcher_path_ok(name):
                    return None
                return Gio.DesktopAppInfo.new_from_filename(name)
            for one in [strip_id(name)] if exact else launcher_candidates(name):   # its new id first
                try:
                    return Gio.DesktopAppInfo.new(one + ".desktop")
                except TypeError:                          # not found: PyGObject raises TypeError
                    continue
            raise TypeError(name)
        except TypeError:
            return None if exact else self.by_id.get(strip_id(name).lower())

    def match(self, res_class, res_name, hint=""):
        """(group key, DesktopAppInfo or None) for a window.
        res_class / res_name = the two WM_CLASS strings, hint = launcher name set by the app itself."""
        cls = (res_class or "").lower()
        inst = (res_name or "").lower()
        for h in (hint or "").split("\n"):
            app = self.lookup(h.strip()) if h.strip() else None
            if app:
                return app_key(app), app
        if _is_chrome_like(cls) and inst and inst != cls and not _is_chrome_like(inst):
            app = self.by_class.get(inst)                  # an installed web app has its own launcher
            return (app_key(app), app) if app else ("win:%s:%s" % (cls, inst), None)
        for table in (self.by_class, self.by_id):
            for name in (cls, inst):
                app = table.get(name) if name else None
                if app:
                    return app_key(app), app
        # a renamed launcher: the window may still carry an old name, or the new one before / after
        # its launcher is installed (resolved via nfua_common.apps)
        for name in [h.strip() for h in (hint or "").split("\n") if h.strip()] + [cls, inst]:
            for other in sorted(aliases(name) - {strip_id(name).lower()}) if name else []:
                app = self.lookup(other) or self.by_class.get(other) or self.by_id.get(other)
                if app:
                    return app_key(app), app
        for name in (inst, cls):
            app = self.by_exec.get(name) if name else None
            if app:
                return app_key(app), app
        return "win:%s" % (cls or inst or "unknown"), None


def _renamed_pairs():
    """{old_id: new_id} resolved dynamically from nfua_common.apps transition rows."""
    out = {}
    try:
        ca = _common()
        tb = ca.table()
        for kind in ("launcher", "folder"):
            for new, olds in tb.get(kind, {}).items():
                for old in olds:
                    out.setdefault(old, new)
        for old in ca.names("nfua-eventviewer", "folder")[1:]:
            out.setdefault(old + "-watcher", "nfua-eventviewer-watcher")
    except Exception:
        pass
    return out


def other_names(iid):
    """The exact other name(s) of a renamed id (tray icon ids keep their case): old <-> new."""
    out = set()
    for old, new in _renamed_pairs().items():
        if iid == old:
            out.add(new)
        elif iid == new:
            out.add(old)
    return out


def new_id(old):
    """The id an old launcher id has now, or None (not renamed)."""
    key = strip_id(str(old or "")).lower()
    try:
        __import__("wire")
        from nfua_common import apps as common_apps
        fn = getattr(common_apps, "launcher_id", None)
        if fn is not None:
            new = fn(key)
            if new and strip_id(new).lower() != key:
                return strip_id(new)
    except Exception:
        pass
    return _renamed_pairs().get(key)


def _common():
    __import__("wire")
    from nfua_common import apps as common_apps
    return common_apps


def launcher_candidates(did):
    """The launcher ids to try for DID (another app's .desktop id, old or new name), the NEW name
    first: the one nfua_common.apps.launcher_id gives (the new id when its file exists, else the
    old one that does), the new name, DID itself, then the old names of the app's launcher / folder
    rows (an app's launcher was named like its folder). Without ".desktop"."""
    base = strip_id(str(did or ""))
    out = []
    try:
        ca = _common()
        new = ca.new_name(base)
        tb = ca.table()
        olds = list(tb["launcher"].get(new, [])) + ca.names(new, "folder")[1:]
        lid = strip_id(ca.launcher_id(base) or base)        # (the old id only when the new file is missing)
        for n in ([lid] if lid != base else []) + [new, base] + olds:
            if n and n not in out:
                out.append(n)
    except Exception:
        pass
    if base and base not in out:
        out.append(base)
    for n in sorted(other_names(base)):
        if n not in out:
            out.append(n)
    return out


def fix_command(command):
    """COMMAND with another shell app's command name (old or new)
    replaced by the one that is installed, new name first (nfua_common.apps.command). Strings: the
    first program word after `env` / VAR=value; a ~/.local/bin path counts as its name. Lists:
    argv[0]. Anything else (or an unknown program) comes back unchanged."""
    def one(word):
        if not isinstance(word, str) or not word:
            return None
        name = word
        if "/" in word:
            d, name = os.path.split(os.path.expanduser(word))
            if os.path.realpath(d) != os.path.realpath(os.path.expanduser("~/.local/bin")):
                return None
        if not name or not all(c.isalnum() or c in "-_." for c in name):
            return None
        try:
            ca = _common()
            new = ca.new_name(name)
            if new == name and name not in ca.table()["folder"] and name not in ca.table()["command"]:
                return None
            if shutil_which(name) and new == name:
                return None                                  # the new command is installed
            found = ca.command(new)
        except Exception:
            return None
        return found if found and os.path.basename(found) != name else None
    if isinstance(command, (list, tuple)):
        if command:
            r = one(command[0])
            if r:
                return [r] + list(command[1:])
        return command
    if not isinstance(command, str) or not command.strip() or command.startswith("@"):
        return command
    words = command.split(" ")
    k = 0
    while k < len(words) and (words[k] in ("", "env") or ("=" in words[k] and "/" not in words[k].split("=")[0])):
        k += 1
    if k < len(words):
        r = one(words[k])
        if r:
            words[k] = shlex.quote(r)
            return " ".join(words)
    return command


def shutil_which(name):
    import shutil
    return shutil.which(name)


def aliases(name):
    """A name with its other name (old <-> new) of a renamed launcher, lower case."""
    key = strip_id(str(name or "")).lower()
    out = {key}
    for old, new in _renamed_pairs().items():
        if key in (old, new):
            out.update((old, new))
    n = new_id(key)
    if n:
        out.add(n.lower())
    return out


def app_key(app):
    return "app:" + strip_id(app.get_id() or app.get_filename() or app.get_name()).lower()


GENERATED = "X-NFUA-Taskbar-Generated"


def _prefixes():
    try:
        return tuple(n + "-" for n in _common().names("nfua-taskbar", "command"))
    except Exception:
        return ("nfua-taskbar-",)


PREFIXES = _prefixes()


def is_generated(app):
    """A launcher the taskbar wrote itself for "Pin to taskbar" on a program that had none."""
    try:
        return app is not None and app.get_string(GENERATED) == "true"
    except Exception:
        return False


def launcher_path_ok(path):
    """Is this .desktop file in a folder where launchers normally live (or on the Desktop)?"""
    real = os.path.realpath(path)
    roots = [os.path.join(d, "applications") for d in [GLib.get_user_data_dir()] + list(GLib.get_system_data_dirs())]
    desk = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DESKTOP)
    if desk:
        roots.append(desk)
    return real.endswith(".desktop") and any(real.startswith(os.path.realpath(r) + os.sep) for r in roots if r)


def _one_line(text):
    """A value for a .desktop key: no line breaks (a title with one could add its own keys)."""
    return " ".join(str(text or "").split())


def _exec_quote(arg):
    """One argument for a .desktop Exec line. In a key file a backslash is written twice, so the
    quoted-argument escapes \\" \\` \\$ \\\\ of the Exec rules need two (four for a backslash itself)."""
    arg = arg.replace("%", "%%")
    if arg and all(c.isalnum() or c in "-_./=:,+@%" for c in arg):
        return arg
    out = []
    for ch in arg:
        if ch == "\\":
            out.append("\\\\\\\\")
        elif ch in '"`$':
            out.append("\\\\" + ch)
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        else:
            out.append(ch)
    return '"%s"' % "".join(out)


def write_launcher(name, argv, cwd, wm_class, icon_pixbuf=None):
    """Create a launcher for a running program that has none, so it can be pinned.
    Returns the DesktopAppInfo (or None). Files: ~/.local/share/applications/nfua-taskbar-<name>.desktop
    and, for the icon, ~/.local/share/nfua/taskbar/icons/<name>.png."""
    import re
    slug = re.sub(r"[^a-z0-9]+", "-", (wm_class or name or "app").lower()).strip("-") or "app"
    data = GLib.get_user_data_dir()
    path = os.path.join(data, "applications", "nfua-taskbar-%s.desktop" % slug)
    icon = "application-x-executable"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if icon_pixbuf is not None:
            icon_dir = os.path.join(data, "nfua", "taskbar", "icons")
            os.makedirs(icon_dir, exist_ok=True)
            icon = os.path.join(icon_dir, slug + ".png")
            icon_pixbuf.savev(icon, "png", [], [])
        lines = ["[Desktop Entry]", "Type=Application", "Name=%s" % (_one_line(name) or slug),
                 "Comment=Made by the taskbar for Pin to taskbar; removed again on Unpin",
                 "Exec=%s" % " ".join(_exec_quote(a) for a in argv), "Icon=%s" % icon,
                 "StartupWMClass=%s" % _one_line(wm_class), "NoDisplay=true", "Terminal=false",
                 "%s=true" % GENERATED]
        if cwd and os.path.isdir(cwd) and "\n" not in cwd and "\r" not in cwd:
            lines.insert(5, "Path=%s" % cwd)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        os.replace(tmp, path)
        return Gio.DesktopAppInfo.new_from_filename(path)
    except (OSError, GLib.Error, TypeError) as e:
        print("nfua-taskbar: cannot write a launcher for %s: %s" % (_one_line(name)[:80], e), flush=True)
        for leftover in (path, path + ".tmp", icon):                 # nothing half-made stays behind
            if os.path.isabs(leftover):
                try:
                    os.remove(leftover)
                except OSError:
                    pass
        return None


def remove_launcher(app):
    """Delete a launcher the taskbar made, and its icon. Only its own two folders are touched."""
    data = os.path.realpath(GLib.get_user_data_dir())
    path, icon = app.get_filename(), app.get_string("Icon")
    doomed = []
    if path and os.path.dirname(os.path.realpath(path)) == os.path.join(data, "applications") \
            and os.path.basename(path).startswith(PREFIXES) and path.endswith(".desktop"):
        doomed.append(path)
        try:
            icon_dirs = {os.path.join(data, "nfua", "taskbar", "icons")} | {
                os.path.join(data, n, "icons") for n in _common().names("nfua-taskbar", "folder")}
        except Exception:
            icon_dirs = {os.path.join(data, "nfua", "taskbar", "icons")}
        if icon and os.path.dirname(os.path.realpath(icon)) in icon_dirs:
            doomed.append(icon)
    for one in doomed:
        try:
            os.remove(one)
        except OSError:
            pass


def launch(app, uris=None, context=None, action=None):
    """Start an application (optionally one of its jump-list actions, or with files)."""
    try:
        if action:
            app.launch_action(action, context)
        else:
            app.launch_uris(uris or [], context)
        return True
    except GLib.Error as e:
        print("nfua-taskbar: cannot start %s: %s" % (app.get_id(), e.message), flush=True)
        return False


def helper_argv(argv):
    """Command line for a helper process that must not outlive the taskbar (dies with it,
    even if the taskbar is killed)."""
    import shutil
    setpriv = shutil.which("setpriv")
    return [setpriv, "--pdeathsig", "TERM"] + list(argv) if setpriv else list(argv)


def spawn(command, cwd=None):
    """Run a shell command detached from the taskbar."""
    if not command:
        return False
    try:
        command = fix_command(command)
        argv = command if isinstance(command, list) else ["/bin/sh", "-c", command]
        GLib.spawn_async(argv, working_directory=cwd or os.path.expanduser("~"),
                         flags=GLib.SpawnFlags.SEARCH_PATH | GLib.SpawnFlags.STDOUT_TO_DEV_NULL
                         | GLib.SpawnFlags.STDERR_TO_DEV_NULL)
        return True
    except GLib.Error as e:
        print("nfua-taskbar: cannot run %r: %s" % (command, e.message), flush=True)
        return False
