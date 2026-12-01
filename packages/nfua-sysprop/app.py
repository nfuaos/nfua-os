"""The System Properties process (PyQt6), started by run.py with Qt's own scaling off. One copy:
a second start hands its tab or dialog to this process (socket TAB / OPEN lines)."""

import json
import os
import time

from PyQt6 import sip
from PyQt6.QtCore import QObject, Qt, QTimer
from PyQt6.QtWidgets import QApplication

import wire                    # noqa: F401  (finds nfua_common)
from nfua_common import brand
from nfua_common import cli, config, instance, restart, scale
from nfua_common.qt import accesskeys, leave, widgets
from nfua_common.qt import mode as qmode
from nfua_common.qt.instance import QtLineServer

import envdlg
import icons
import look as looks
import perf
import profiles
import props
import startup
import sysbus
import sysinfo
import ui
from look import Look

APP = wire.APP
SOCK = instance.socket_path(APP)
DEFAULTS = {"theme": "follow", "import_all": True}
KEYS = {"theme": cli.Word("follow", ("follow", "dark", "light"), "the look: follow the shell, or pin Dark / Light"),
        "import_all": cli.Bool(True, "the sign-in importer also applies your other ~/.config/environment.d files to "
                                     "programs started from the desktop (off: only 99-nfua-sysprop.conf)")}
DIALOGS = ("env", "performance", "startup", "profiles")


def settings_path():
    return config.path(wire.CONFIG_APP, "settings.json")


def changes_log():
    from nfua_common import paths
    return paths.data_dir(wire.FILES, "changes.log")


def remember(win, key):
    """WIN (a top-level window, before show()) opens at its last place and size
    (nfua_common.qt.winstate.remember: ~/.config/nfua/sysprop/windows.json, KEY; the first time
    its own size centred on the pointer's screen)."""
    from nfua_common.qt import winstate as qws
    hint = win.size() if win.testAttribute(Qt.WidgetAttribute.WA_Resized) else win.sizeHint()
    return qws.remember(win, wire.CONFIG_APP, key, default=(hint.width(), hint.height()))


class App(QObject):
    def __init__(self, qapp, look, cfg):
        super().__init__()
        self.qapp = qapp
        self.look = look
        self.cfg = cfg
        self.helper = sysbus.Helper()
        self.hostnamed = sysbus.Hostnamed()
        self.timedated = sysbus.Timedated()
        self.props = None
        self.standalone = []
        self.dialogs = []
        self.messages = []
        self.launched = []
        self.changes = []
        self.follow = None

    # ---------------------------------------------------------------- helper
    def helper_installed(self, again=False):
        """The helper's own answer: a yes is kept until a call finds it gone, a no is asked again (H-28)."""
        return self.helper.installed(again)

    # ---------------------------------------------------------------- windows
    def open_props(self, tab="name"):
        if self.props is None:
            self.props = props.SystemProperties(self.look, self)
            self.props.saver = remember(self.props, "main")
            self.props.finished.connect(self._props_closed)
        self.props.show_tab(tab)
        self.props.show()
        widgets.raise_window(self.props)
        return self.props

    def _props_closed(self, *_):
        p, self.props = self.props, None
        if p is not None:
            p.deleteLater()

    def make(self, kind, parent):
        if kind == "env":
            return envdlg.EnvVars(self.look, parent, self)
        if kind == "performance":
            return perf.Performance(self.look, parent, self)
        if kind == "startup":
            return startup.Startup(self.look, parent, self)
        if kind == "profiles":
            return profiles.Profiles(self.look, parent, self)
        raise ValueError(kind)

    def open_dialog(self, kind, parent=None):
        """A sub-dialog: modal on System Properties, or on its own (nfua-sysprop --env)."""
        for d in self.live_dialogs():
            if d.objectName() == {"env": "envvars"}.get(kind, kind):
                d.show()
                widgets.raise_window(d)
                return d
        d = self.make(kind, parent)
        if parent is None:                     # on its own: back at its last place (modal ones stay on their parent)
            d.saver = remember(d, kind)
            self.standalone.append(d)
            d.finished.connect(lambda *_: self.standalone.remove(d) if d in self.standalone else None)
        self.run(d)
        widgets.raise_window(d)
        return d

    def live_dialogs(self):
        self.dialogs = [d for d in self.dialogs if not sip.isdeleted(d)]
        return list(self.dialogs)

    def run(self, d, finished=None, modal=False):
        """Show a dialog. modal: wait for it (nested loop) and return True on OK; else open() and
        call finished(result) later."""
        self.dialogs.append(d)
        d.destroyed.connect(lambda *_: self.live_dialogs())

        def end(r):
            if d in self.dialogs:
                self.dialogs.remove(d)
            if finished:
                finished(r)
        if modal:
            r = d.exec()
            end(r)
            return bool(r)
        d.finished.connect(end)
        d.open() if d.parent() is not None else d.show()
        return d

    def message(self, title, text, icon="info", parent=None, detail=None, mono=None):
        self.messages.append((title, text))
        d = ui.Message(self.look, parent or self.active(), title, text, icon=icon, detail=detail, mono=mono)
        return self.run(d)

    def not_changed(self, parent, title, text, e):
        """A change that did not happen: polkit's password window closed (Dismissed) is said too, never
        silent; any other failure as an error with its reason."""
        if getattr(e, "kind", "") == "Dismissed":
            return self.message(title, text + "\n\nThe password window was closed, so nothing was changed.", "info",
                                parent=parent)
        return self.message(title, text + "\n\n%s" % getattr(e, "message", e), "error", parent=parent)

    def active(self):
        a = self.qapp.activeWindow()
        return a if a is not None else self.props

    def launch(self, name, args=()):
        path = sysinfo.tool(name)
        self.launched.append([name] + list(args))
        if not path:
            self.message("System Properties", "%s is not installed." % name, "error")
            return False
        return self.launch_argv([path] + list(args), label=name, record=False)

    def launch_argv(self, argv, label=None, record=True):
        if record:
            self.launched.append(list(argv))
        try:
            restart.launch(list(argv), drop_prefixes=("NFUA_SYSPROP_",))
            return True
        except OSError as e:
            self.message("System Properties", "Could not start %s: %s" % (label or argv[0], e), "error")
            return False

    def ask_restart(self, parent):
        m = ui.Message(self.look, None, brand.OS_NAME, "You must restart your computer to apply these changes",
                       (("now", "Restart Now"), ("later", "Restart Later")), icon="info", name="restartQuestion",
                       detail="Before restarting, save any open files and close all programs.", default="later")
        self.messages.append((brand.OS_NAME, "restart"))

        def answered(key):
            if key == "now":
                if sysbus.gate():
                    self.message("System Properties", sysbus.gate(), "warning")
                    return
                self.launch("xfce4-session-logout", ["--reboot"])
        m.answered.connect(answered)
        return self.run(m)

    def log_change(self, kind, user_names, sys_set, sys_remove):
        """~/.local/share/nfua/sysprop/changes.log: what changed, by name only (never a value)."""
        rec = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind, "user": list(user_names),
               "system_set": list(sys_set), "system_remove": list(sys_remove)}
        self.changes.append(rec)
        try:
            p = changes_log()
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "a") as f:
                f.write(json.dumps(rec) + "\n")
        except OSError:
            pass

    def set_theme(self, which):
        self.cfg.set("theme", which)
        if self.follow is not None:
            self.follow.apply()

    def restyle(self):
        """After a theme switch: drawn icons in the new colours, then a repaint."""
        for w in self.qapp.topLevelWidgets():
            if sip.isdeleted(w):
                continue
            ui.refresh_icons(w)
            w.update()

    # ---------------------------------------------------------------- status
    def status(self):
        p = self.props
        out = {"visible": bool((p is not None and p.isVisible()) or any(d.isVisible() for d in self.standalone)),
               "tab": props.TABS[p.tabs.currentIndex()] if p is not None else None,
               "dialogs": [d.objectName() for d in self.live_dialogs()],
               "messages": [m[0] + ": " + m[1][:80] for m in self.messages[-6:]],
               "launched": self.launched[-6:], "changes": self.changes[-6:],
               "gate": sysbus.gate(), "changes_allowed": sysbus.gate() is None,
               "helper_installed": self.helper_installed(), "helper_current":
               None if sysbus.service_outdated() is None else not sysbus.service_outdated(),
               "jobs": len(ui.Job.alive), "import_all": self.cfg.data.get("import_all", True)}
        if self.follow is not None:
            out.update(self.follow.status_fields())
        return out


def build(scale_factor=None):
    qapp = QApplication.instance()
    if qapp is None:
        with widgets.plain_platform_theme():
            qapp = QApplication([APP])
    qapp.setApplicationName(APP)
    qapp.setApplicationDisplayName("")
    qapp.setDesktopFileName(APP)
    if not isinstance(getattr(qapp, "_nfua_common_accesskey_style", None), ui.Style):
        accesskeys.install(qapp, style=ui.Style(qapp.style().name() or "Fusion"))
    s = scale_factor or scale.app_scale(APP)
    if not s or s < 1:
        s = 1.0
    look = Look(s)
    qapp.setFont(look.font())
    cfg = config.Config(settings_path(), DEFAULTS)
    app = App(qapp, look, cfg)

    def restyle(c, m):
        qapp.setStyleSheet(look.qss())
        app.restyle()

    app.follow = qmode.follow(qapp, restyle, "apps", colours=looks.use, pin=lambda: cfg.data.get("theme", "follow"))
    qapp.setWindowIcon(icons.app_icon())
    return qapp, app


def apply_setting(app, key, value):
    if key == "theme":
        app.set_theme(value)
    elif key == "import_all":
        app.cfg.set("import_all", bool(value))


def show(app, what):
    kind, _, arg = what.partition("\t")
    if kind == "TAB":
        app.open_props(arg if arg in props.TABS else "name")
    elif kind == "OPEN":
        if arg not in DIALOGS:
            return "ERR no dialog %s" % arg
        app.open_dialog(arg)
    return "OK"


def main(first="TAB\tname"):
    lock = instance.lock(APP)
    if lock is None:
        return 0 if instance.hand_over(SOCK, first, wait=8) else 1
    qapp, app = build()

    def command(line, pid):
        r = cli.serve_hook(line, KEYS, settings=lambda: dict(app.cfg.data),
                           apply=lambda k, v: apply_setting(app, k, v), state=app.status)
        if r is not None:
            return r
        if line == "SHOW":
            app.open_props(props.TABS[app.props.tabs.currentIndex()] if app.props is not None else "name")
            return "OK"
        if line.startswith(("TAB\t", "OPEN\t")):
            return show(app, line)
        if line == "PING":
            return "OK"
        if line == "QUIT":
            return "OK", lambda: [w.close() for w in app.qapp.topLevelWidgets() if w.isVisible()]
        return None

    server = QtLineServer(SOCK, command, parent=qapp)
    server.listen()
    QTimer.singleShot(0, lambda: show(app, first))
    qapp.exec()
    server.close()
    return leave.leave(0, threads=ui.threads())
