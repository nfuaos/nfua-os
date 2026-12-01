"""Which launcher does a window belong to? (decides the small icon on a tile)

The same rules as the taskbar's `apps.AppIndex.match` (the taskbar's apps.py), kept as
an own small copy so the switcher never depends on the taskbar's files: the launcher name the
window announces, then WM_CLASS against StartupWMClass / launcher ids, then the program name.
"""
import os
import shlex

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio  # noqa: E402

WRAPPERS = {"env", "sh", "bash", "python", "python3", "flatpak", "snap", "gtk-launch", "nice",
            "sudo", "pkexec", "exec", "systemd-run", "bwrap", "wine", "steam", "java", "electron"}
GENERIC = {"run.py", "main.py", "app.py", "__main__.py", "start.py", "run.sh", "start.sh", "launch.sh", "run"}
CHROME_LIKE = ("google-chrome", "chromium", "brave", "vivaldi")


def _is_chrome_like(name):
    return name.startswith(CHROME_LIKE) or name.endswith("-edge")


def strip_id(desktop_id):
    return desktop_id[:-8] if desktop_id.endswith(".desktop") else desktop_id


class AppIndex:
    def __init__(self):
        self.by_id, self.by_class, self.by_exec = {}, {}, {}
        self.stale = True                      # rebuilt on the next use, not on every change
        self.serial = 0
        self.monitor = Gio.AppInfoMonitor.get()
        self.monitor.connect("changed", self._changed)

    def _changed(self, *_):
        self.stale = True

    def reload(self):
        by_id, by_class, by_exec = {}, {}, {}
        for app in sorted(Gio.AppInfo.get_all(), key=lambda a: not a.should_show()):
            did = app.get_id()
            if not did:
                continue
            key = strip_id(did).lower()
            by_id.setdefault(key, app)
            by_id.setdefault(key.rsplit(".", 1)[-1], app)
            wm = app.get_startup_wm_class()
            if wm:
                by_class.setdefault(wm.lower(), app)
            exe = self._program(app)
            if exe and exe not in GENERIC:
                by_exec.setdefault(exe, app)
        self.by_id, self.by_class, self.by_exec = by_id, by_class, by_exec
        self.stale = False
        self.serial += 1

    @staticmethod
    def _program(app):
        try:
            words = shlex.split(app.get_commandline() or "")
        except ValueError:
            return None
        for w in words:
            if "=" in w and not w.startswith("/"):
                continue
            if w.startswith("-") or w.startswith("%"):
                continue
            base = os.path.basename(w).lower()
            if base in WRAPPERS:
                continue
            return base
        return None

    def lookup(self, name):
        if not name or os.path.isabs(name):
            return None
        try:
            return Gio.DesktopAppInfo.new(name if name.endswith(".desktop") else name + ".desktop")
        except TypeError:                                  # not found
            return self.by_id.get(strip_id(name).lower())

    def match(self, res_class, res_name, hint=""):
        """DesktopAppInfo for a window, or None."""
        if self.stale:
            self.reload()
        cls = (res_class or "").lower()
        inst = (res_name or "").lower()
        for h in (hint or "").split("\n"):
            app = self.lookup(h.strip()) if h.strip() else None
            if app:
                return app
        if _is_chrome_like(cls) and inst and inst != cls and not _is_chrome_like(inst):
            return self.by_class.get(inst)
        for table in (self.by_class, self.by_id):
            for name in (cls, inst):
                app = table.get(name) if name else None
                if app:
                    return app
        for name in (inst, cls):
            app = self.by_exec.get(name) if name else None
            if app:
                return app
        return None
