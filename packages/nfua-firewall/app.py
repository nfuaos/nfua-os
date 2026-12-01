"""The NFUA Firewall app (PyQt6), started by run.py with Qt's own scaling off.

One process, two windows: the Control Panel item (firewall.cpl) and
NFUA Firewall with Advanced Security (wf.msc). They share one controller (state,
reads, changes). A second start hands its page to this process (socket PAGE line)."""

import os

from PyQt6.QtCore import QEvent, QObject, QTimer
from PyQt6.QtWidgets import QApplication

import wire  # noqa: F401  (finds the library)
from nfua_common import apps, cli, config, instance, paths, restart, scale
from nfua_common.qt import accesskeys, leave, widgets
from nfua_common.qt import mode as qmode
from nfua_common.qt import winstate as qws
from nfua_common.qt.instance import QtLineServer

import cpl
import ctrl as ctrlmod
import dialogs
import icons
import look as looks
import model
import wfmsc
from look import Look

APP = wire.APP


class FrameFit(qws.Remembered):
    """The library's fit of the WHOLE frame (title bar included) into the work area right after the
    window manager frames the window (nfua_common.qt.winstate.Remembered.fit_frame), without its
    saving: this app keeps its places in its own state file (_closing). A default 1300 x 760
    window on a 1366 x 768 screen at 100 % had its title bar or bottom edge off the screen.
    Library candidate: winstate.fit_after_show(window, first_open=False)."""

    def __init__(self, window, first_open=False):
        super().__init__(window, None, None, None, False, first_open=first_open)

    def __call__(self):
        return None
SOCK = instance.socket_path(APP)
DEFAULTS = {"theme": "follow", "actions_pane": True, "notify_private": True, "notify_public": True,
            "filters": {"profile": "", "state": "", "group": ""},
            "trusted_hosts": [list(x) for x in model.DEFAULT_TRUSTED]}
KEYS = {"theme": cli.Word("follow", ("follow", "dark", "light"),
                          "View > Theme: follow the shell (apps key), or pin Dark / Light"),
        "actions_pane": cli.Bool(True, "wf.msc View > Action Pane"),
        "notify_private": cli.Bool(True, "Notify me when NFUA Firewall blocks a new app (private networks)"),
        "notify_public": cli.Bool(True, "Notify me when NFUA Firewall blocks a new app (public networks)"),
        "refresh": cli.Action("read the firewall again (Refresh)")}
PAGES = ("status", "apps", "onoff", "notify", "defaults", "troubleshoot", "advanced")


def settings_path():
    return paths.config_dir(wire.FILES, "settings.json")


def state_path():
    return paths.config_dir(wire.FILES, "state.json")


class App(QObject):
    def __init__(self, qapp, look, cfg, client=None):
        super().__init__()
        self.qapp = qapp
        self.look = look
        self.cfg = cfg
        self.ctrl = ctrlmod.Controller(client)
        self.ctrl.result.connect(self.on_result)
        self.cpl = None
        self.adv = None
        self.dialogs = []
        self.messages = []
        self.follow = None
        self.launched = []

    # ---------------------------------------------------------------- windows
    def windows(self):
        return [w for w in (self.cpl, self.adv) if w is not None]

    def open_page(self, page):
        if page == "advanced":
            return self.open_advanced()
        if self.cpl is None:
            self.cpl = cpl.ControlPanel(self.look, self.ctrl, self)
            self._place(self.cpl, "cpl", (980, 720))
        self.cpl.show_page(page if page in cpl.PAGES or page == "notify" else "status", remember=self.cpl.isVisible())
        self._show(self.cpl)
        return self.cpl

    def open_advanced(self):
        if self.adv is None:
            self.adv = wfmsc.Advanced(self.look, self.ctrl, self)
            self._place(self.adv, "advanced", (1300, 760))
            self.adv.fill()
        self._show(self.adv)
        return self.adv

    def _place(self, win, key, default):
        st = config.read(state_path())
        stored = st.get(key)
        qws.restore(win, stored, default=(self.look.px(default[0]), self.look.px(default[1])))
        win.track = qws.NormalTracker(win)
        win.fitter = FrameFit(win, first_open=not stored)   # X5: the whole frame inside a small work area
        if key == "advanced" and st.get("splitter"):
            win.split.setSizes(st["splitter"])
        win.closeEvent = lambda e, w=win, k=key: self._closing(w, k, e)
        win.installEventFilter(self)

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.WindowActivate and obj in self.windows():
            self.ctrl.activated()
        return False

    def _show(self, win):
        if win.isMinimized():
            win.showNormal()
        win.show()
        widgets.raise_window(win)

    def _closing(self, win, key, e):
        changes = {key: qws.save(win, win.track)}
        if key == "advanced":
            changes["splitter"] = win.split.sizes()
        config.merge_write(state_path(), changes)
        for d in list(self.dialogs):
            if d.parent() is win:
                d.close()
        e.accept()

    def restyle(self):
        for w in self.windows():
            w.restyle_glyphs()

    def set_theme(self, which):
        self.cfg.set("theme", which)
        if self.follow is not None:
            self.follow.apply()
        if self.adv is not None:
            self.adv.sync_checks()

    def launch(self, cmd):
        """Start another shell app by its new name (nfua_common.apps finds its old command while
        it has not moved yet)."""
        self.launched.append(cmd)
        try:
            argv = apps.run_args(cmd)
            if argv is None:
                raise OSError("%s is not installed" % cmd)
            restart.launch(argv)
        except Exception as e:
            self.message("NFUA Firewall", "Could not start %s: %s" % (cmd, e), "error")

    # ---------------------------------------------------------------- dialogs
    def active_window(self):
        a = self.qapp.activeWindow()
        return a if a is not None else (self.cpl or self.adv)

    def run_dialog(self, d, finished=None):
        self.dialogs.append(d)

        def end(r):
            if d in self.dialogs:
                self.dialogs.remove(d)
            if finished:
                finished(r)
        d.finished.connect(end)
        if getattr(d, "fitter", None) is None:
            d.fitter = FrameFit(d)          # X5: a tall dialog shrinks (it scrolls) into a 1366 x 768 work area
        d.open()
        return d

    def message(self, title, text, icon="info", parent=None):
        self.messages.append((title, text))
        d = dialogs.Message(self.look, parent or self.active_window(), title, text, icon=icon)
        return self.run_dialog(d)

    def ask(self, parent, title, text, yes):
        d = dialogs.Message(self.look, parent, title, text, buttons=(("yes", "Yes"), ("no", "No")), icon="warning",
                            name="question", default="no")
        self.messages.append((title, text))
        return self.run_dialog(d, lambda r: r and yes())

    def on_result(self, kind, title, text):
        if kind in ("ok", "Dismissed"):
            return
        icon = "error" if kind in ("Failed", "Invalid", "Bus", "NoReply") else "warning"
        self.message("NFUA Firewall", "%s\n\n%s" % (title, text), icon)

    def trusted(self):
        out = []
        for x in self.cfg.data.get("trusted_hosts") or []:
            if isinstance(x, (list, tuple)) and len(x) == 2:
                out.append((str(x[0]), str(x[1])))
        return tuple(out)

    def turn_on(self, parent, then_block=(), then_logging=None, back_to=None):
        d = dialogs.TurnOn(self.look, parent, self.ctrl, self.trusted())

        def finished(r):
            if not r:
                return
            rules = d.rules()

            def work(c):
                c.set_enabled(True, rules)
                for p, v in then_block:
                    c.set_block_all(p, v)
                if then_logging:
                    c.set_logging(then_logging)

            def done(kind, _v):
                if kind == "ok" and back_to and self.cpl is not None:
                    self.cpl.show_page(back_to)
            self.ctrl.change("Turn on NFUA Firewall", work, done=done, quiet_ok=True)
        self.run_dialog(d, finished)
        return d

    def allow_port(self, spec):
        """--allow-port (the Event Viewer's "Allow access"): Allowed apps with Add an app filled in.
        The change itself is still the user's Add and polkit's prompt."""
        cp = self.open_page("apps")
        return cp.add_app(prefill=spec)

    def network_category(self, parent, iface):
        d = dialogs.NetworkCategory(self.look, parent, self.ctrl, iface)

        def finished(r):
            if r:
                cat = d.category()
                if cat != self.ctrl.state.get("categories", {}).get(iface):
                    self.ctrl.change("Network profile of %s" % iface,
                                     lambda c: c.set_network_category(iface, cat), quiet_ok=True)
        self.run_dialog(d, finished)
        return d

    # ---------------------------------------------------------------- status
    def status(self):
        st = self.ctrl.state
        rules = st.get("rules")
        out = {"visible": any(w.isVisible() for w in self.windows()),
               "windows": {k: w.isVisible() for k, w in (("cpl", self.cpl), ("advanced", self.adv)) if w is not None},
               "page": self.cpl.page if self.cpl is not None else None,
               "node": self.adv.node if self.adv is not None else None,
               "enabled": st.get("enabled"), "firewall_status": st.get("status"),
               "rules": None if rules is None else len(rules), "service": st.get("service"),
               "installed": self.ctrl.installed, "error": self.ctrl.error, "reads": self.ctrl.reads,
               "service_current": None if self.ctrl.outdated is None else not self.ctrl.outdated,
               "changes_allowed": self.ctrl.gate() is None, "gate": self.ctrl.gate(), "busy": self.ctrl.working,
               "dialogs": [d.objectName() for d in self.dialogs], "messages": [m[0] for m in self.messages[-5:]],
               "changes": [list(h) for h in self.ctrl.history[-10:]],
               "watching": list(self.ctrl.watched), "outside_events": self.ctrl.outside_events}
        if self.adv is not None:
            out["advanced"] = self.adv.status()
        if self.follow is not None:
            out.update(self.follow.status_fields())
        return out


def build(scale_factor=None, client=None):
    qapp = QApplication.instance()
    if qapp is None:
        with widgets.plain_platform_theme():
            qapp = QApplication([APP])
    from nfua_common.qt import crash
    crash.install(qapp, APP)
    qapp.setApplicationName(APP)
    qapp.setApplicationDisplayName("")
    qapp.setDesktopFileName(APP)
    if not getattr(qapp, "_nfua_common_accesskey_style", None):
        accesskeys.install(qapp)
    s = scale_factor or scale.app_scale(APP)
    if not s or s < 1:
        s = 1.0
    look = Look(s)
    qapp.setFont(look.font())
    cfg = config.Config(settings_path(), DEFAULTS)
    app = App(qapp, look, cfg, client)

    def restyle(c, m):
        qapp.setStyleSheet(look.qss())
        app.restyle()

    app.follow = qmode.follow(qapp, restyle, "apps", colours=looks.use, pin=lambda: cfg.data.get("theme", "follow"))
    qapp.setWindowIcon(icons.app_icon())
    return qapp, app


def apply_setting(app, key, value):
    if key == "theme":
        app.set_theme(value)
    elif key == "actions_pane":
        app.cfg.set("actions_pane", bool(value))
        if app.adv is not None:
            app.adv.set_actions_pane(bool(value), save=False)
    elif key in ("notify_private", "notify_public"):
        app.cfg.set(key, bool(value))
        if app.cpl is not None:
            app.cpl.notify[key[7:]] = bool(value)
            app.cpl.rebuild()


def main(page="status", allow=None):
    import json
    line0 = ("ALLOW\t" + json.dumps(allow)) if allow else ("PAGE\t" + page)
    for old in wire.old_names():          # a window still open under the old name: it takes the page
        if instance.lock_pid(old):
            return 0 if instance.hand_over(instance.socket_path(old), line0, wait=8) else 1
    lock = instance.lock(APP)
    if lock is None:
        return 0 if instance.hand_over(SOCK, line0, wait=8) else 1
    wire.migrate()                       # once: the old settings / data folders -> ~/.config/nfua/firewall, ...
    qapp, app = build()

    def command(line, pid):
        r = cli.serve_hook(line, KEYS, settings=lambda: dict(app.cfg.data),
                           apply=lambda k, v: apply_setting(app, k, v), state=app.status,
                           do=lambda name, arg: (app.ctrl.refresh(), None)[1])
        if r is not None:
            return r
        if line == "SHOW":
            app.open_page(app.cpl.page if app.cpl is not None else "status")
            return "OK"
        if line.startswith("PAGE\t"):
            p = line[5:]
            if p not in PAGES:
                return "ERR no page %s" % p
            app.open_page(p)
            return "OK"
        if line.startswith("ALLOW\t"):
            try:
                spec = json.loads(line[6:])
                app.allow_port(spec)
            except (ValueError, KeyError, TypeError) as e:
                return "ERR %s" % e
            return "OK"
        if line == "PING":
            return "OK"
        if line == "QUIT":
            return "OK", lambda: [w.close() for w in app.windows()]
        return None

    app.ctrl.load_now()
    server = QtLineServer(SOCK, command, parent=qapp)
    server.listen()
    app.open_page(page)
    if allow:
        QTimer.singleShot(0, lambda: app.allow_port(allow))
    qapp.exec()
    server.close()
    app.ctrl.stop()
    return leave.leave(0, threads=[w for w in app.ctrl.workers if w.is_alive()])


__all__ = ["main", "build", "App", "QTimer", "os"]
