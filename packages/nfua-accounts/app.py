"""The User Accounts app (PyQt6), started by run.py with Qt's own scaling off (model B).

One process, three windows: Control Panel User Accounts (nusrmgr.cpl), the
User Accounts dialog (netplwiz) and Local Users and Groups (lusrmgr.msc). They share one
controller. A second start hands its line (PAGE / NETPLWIZ / LUSRMGR) to this process.
`dialog_main` runs one dialog on its own for Settings > Accounts (`--dialog`)."""

import os
import sys

from PyQt6.QtCore import QObject, QTimer
from PyQt6.QtWidgets import QApplication

import wire  # noqa: F401  (finds the library)
from nfua_common import cli, config, instance, restart, scale
from nfua_common.qt import accesskeys, leave, widgets
from nfua_common.qt import mode as qmode
from nfua_common.qt import winstate as qws
from nfua_common.qt.instance import QtLineServer

import accountdialogs as AD
import cpl
import ctrl as ctrlmod
import dialogs
import icons
import look as looks
from look import Look

APP = wire.APP
SOCK = instance.socket_path(APP)
DEFAULTS = {"theme": "follow", "show_all_groups": False, "show_system_accounts": False}
KEYS = {"theme": cli.Word("follow", ("follow", "dark", "light"),
                          "View > Theme: follow the shell (apps key), or pin Dark / Light"),
        "show_all_groups": cli.Bool(False, "Local Users and Groups: View > Show all groups (personal and daemon groups)"),
        "show_system_accounts": cli.Bool(False, "Local Users and Groups: View > Show system accounts"),
        "refresh": cli.Action("read the accounts again (Refresh)")}


def settings_path():
    return wire.config_dir("settings.json")


def state_path():
    return wire.config_dir("state.json")


class App(QObject):
    def __init__(self, qapp, look, cfg, bus=None):
        super().__init__()
        self.qapp = qapp
        self.look = look
        self.cfg = cfg
        self.ctrl = ctrlmod.Controller(bus)
        self.ctrl.result.connect(self.on_result)
        self.cpl = None
        self.net = None
        self.lus = None
        self.dialogs = []
        self.messages = []
        self.follow = None
        self.launched = []

    # ---------------------------------------------------------------- windows
    def windows(self):
        return [w for w in (self.cpl, self.net, self.lus) if w is not None]

    def open_page(self, page, who=None):
        if self.cpl is None:
            self.cpl = cpl.UserAccounts(self.look, self.ctrl, self)
            self._place(self.cpl, "cpl", (900, 640))
        self.cpl.show_page(page, who or None, remember=self.cpl.isVisible())
        self._show(self.cpl)
        return self.cpl

    def open_netplwiz(self):
        if self.net is None:
            import netplwiz
            self.net = netplwiz.Netplwiz(self.look, self.ctrl, self)
            self._place(self.net, "netplwiz", (420, 470))
        self.net.fill()
        self._show(self.net)
        return self.net

    def open_lusrmgr(self, node="users", embed=None):
        """embed: an embed.Spec from Computer Management: the window appears inside its slot (no window
        place restored or saved: the place is the host's)."""
        if self.lus is None:
            import lusrmgr
            self.lus = lusrmgr.Lusrmgr(self.look, self.ctrl, self)
            if embed is None:
                self._place(self.lus, "lusrmgr", (900, 560))
        self.lus.show_node(node)
        if embed is not None:
            from nfua_common.qt import embed as qembed
            self.embedded = qembed.attach(self.lus, embed, command=self.embed_command,
                                          quit=lambda: [w.close() for w in self.windows()],
                                          tree=self.lus.tree, toolbar=self.lus.toolbar, pane=self.lus.actions_pane)
            return self.lus
        if qembed_on(self.lus):
            return self.lus
        self._show(self.lus)
        return self.lus

    def embed_command(self, line, pid):
        """The embedded copy's command lines (the host relays them): the same words as the socket."""
        return command_line(self, line)

    def _place(self, win, key, default):
        st = config.read(state_path())
        qws.restore(win, st.get(key), default=(self.look.px(default[0]), self.look.px(default[1])))
        win.track = qws.NormalTracker(win)
        old = win.closeEvent

        def closing(e, w=win, k=key):
            config.merge_write(state_path(), {k: qws.save(w, w.track)})
            for d in list(self.dialogs):
                if d.parent() is w:
                    d.close()
            old(e)
        win.closeEvent = closing

    def _show(self, win):
        if win.isMinimized():
            win.showNormal()
        win.show()
        widgets.raise_window(win)

    def restyle(self):
        for w in self.windows():
            w.restyle_glyphs()

    def set_theme(self, which):
        self.cfg.set("theme", which)
        if self.follow is not None:
            self.follow.apply()

    def launch(self, argv):
        self.launched.append(list(argv))
        if wire.env("LAUNCH_LOG"):
            with open(wire.env("LAUNCH_LOG"), "a") as f:
                f.write(" ".join(argv) + "\n")
            return
        try:
            restart.launch(list(argv))
        except Exception as e:                                          # noqa: BLE001
            self.message("User Accounts", "Could not start %s: %s" % (argv[0], e), "error")

    # ---------------------------------------------------------------- dialogs
    def active_window(self):
        a = self.qapp.activeWindow()
        return a if a is not None else (self.cpl or self.net or self.lus)

    def run_dialog(self, d, finished=None):
        self.dialogs.append(d)

        def end(r):
            if d in self.dialogs:
                self.dialogs.remove(d)
            if finished:
                finished(r)
        d.finished.connect(end)
        d.open()
        return d

    def message(self, title, text, icon="info", parent=None):
        self.messages.append((title, text))
        d = dialogs.Message(self.look, parent or self.active_window(), title, text, icon=icon)
        return self.run_dialog(d)

    def on_result(self, kind, title, text):
        if kind in ("ok",):
            return
        icon = "error" if kind in ("Failed", "NoReply", "ServiceUnknown") else "warning"
        self.message("User Accounts", "%s\n\n%s" % (title, text), icon)

    # ---------------------------------------------------------------- status
    def status(self):
        st = self.ctrl.state
        out = {"visible": any(w.isVisible() for w in self.windows()),
               "windows": {k: w.isVisible() for k, w in (("cpl", self.cpl), ("netplwiz", self.net),
                                                         ("lusrmgr", self.lus)) if w is not None},
               "users": [u.name for u in st.users], "me": st.me.name if st.me else None,
               "helper": self.ctrl.helper, "reads": self.ctrl.reads, "busy": self.ctrl.working,
               "changes_allowed": self.ctrl.gate() is None, "gate": self.ctrl.gate(),
               "dialogs": [d.objectName() for d in self.dialogs], "messages": [m[0] for m in self.messages[-5:]],
               "changes": [list(h) for h in self.ctrl.history[-10:]], "launched": self.launched[-5:],
               "errors": list(st.errors)}
        if self.cpl is not None:
            out["cpl"] = self.cpl.status()
        if self.net is not None:
            out["netplwiz"] = self.net.status()
        if self.lus is not None:
            out["lusrmgr"] = self.lus.status()
        out["embedded"] = getattr(self, "embedded", None) is not None
        if self.follow is not None:
            out.update(self.follow.status_fields())
        return out


def build(scale_factor=None, bus=None):
    qapp = QApplication.instance()
    if qapp is None:
        scale.qt_scaling_off(APP)
        with widgets.plain_platform_theme():
            qapp = QApplication([APP])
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
    app = App(qapp, look, cfg, bus)

    def restyle(c, m):
        qapp.setStyleSheet(look.qss())
        app.restyle()

    app.follow = qmode.follow(qapp, restyle, "apps", colours=looks.use, pin=lambda: cfg.data.get("theme", "follow"))
    qapp.setWindowIcon(icons.app_icon())
    return qapp, app


def apply_setting(app, key, value):
    if key == "theme":
        app.set_theme(value)
    elif key in ("show_all_groups", "show_system_accounts"):
        app.cfg.set(key, bool(value))
        if app.lus is not None:
            (app.lus.show_all if key == "show_all_groups" else app.lus.show_sys).setChecked(bool(value))


def qembed_on(win):
    from nfua_common.qt import embed as qembed
    return qembed.is_embedded(win)


def command_line(app, text):
    """One command line (socket or embedding host): the hook words, PING, QUIT, PAGE / NETPLWIZ / LUSRMGR,
    SELECT<TAB>users|groups. None = not understood."""
    r = cli.serve_hook(text, KEYS, settings=lambda: dict(app.cfg.data),
                       apply=lambda k, v: apply_setting(app, k, v), state=app.status,
                       do=lambda name, arg: (app.ctrl.refresh(), None)[1])
    if r is not None:
        return r
    if text == "PING":
        return "OK"
    if text == "QUIT":
        return "OK", lambda: [w.close() for w in app.windows()] or app.qapp.quit()
    if text.startswith("SELECT\t"):
        node = text.split("\t", 1)[1]
        if node not in ("users", "groups") or app.lus is None:
            return "ERR no node %s" % node
        app.lus.show_node(node)
        return "OK"
    if getattr(app, "embedded", None) is not None and not text.startswith("LUSRMGR"):
        return None                   # embedded: only Local Users and Groups lives in this copy
    if handle_line(app, text):
        return "OK"
    return None


def handle_line(app, line):
    if line.startswith("PAGE\t"):
        parts = line.split("\t")
        app.open_page(parts[1], parts[2] if len(parts) > 2 else None)
    elif line == "NETPLWIZ":
        app.open_netplwiz()
    elif line.startswith("LUSRMGR"):
        app.open_lusrmgr(line.split("\t")[1] if "\t" in line else "users")
    elif line == "SHOW":
        w = app.windows()
        if w:
            app._show(w[0])
        else:
            app.open_page("home")
    else:
        return False
    return True


def main(line="PAGE\thome\t", embed=None):
    """embed: an embed.Spec (Computer Management's --embed-into / --embed-top, lusrmgr only): no
    single-instance lock, no hand-over, no socket server; the window lives inside the host."""
    lock = instance.lock(APP) if embed is None else "embedded"
    if lock is None:
        return 0 if instance.hand_over(SOCK, line, wait=8) else 1
    qapp, app = build()
    app.ctrl.load_now()
    server = None
    if embed is None:
        server = QtLineServer(SOCK, lambda text, pid: command_line(app, text), parent=qapp)
        server.listen()
        handle_line(app, line)
    else:
        try:
            app.open_lusrmgr(line.split("\t")[1] if "\t" in line else "users", embed=embed)
        except RuntimeError as e:     # not X11: the app shows its own window instead
            print("%s: %s" % (APP, e), file=sys.stderr)
            app.open_lusrmgr(line.split("\t")[1] if "\t" in line else "users")
    qapp.setQuitOnLastWindowClosed(True)
    qapp.exec()
    if server is not None:
        server.close()
    app.ctrl.stop()
    return leave.leave(0, threads=[w for w in app.ctrl.workers if w.is_alive()])


def dialog_main(what, name=None):
    """One dialog in its own process (Settings > Accounts): 0 = changed, 1 = not changed / refused."""
    qapp, app = build()
    app.ctrl.load_now()
    st = app.ctrl.state
    user = st.user(name) if name else st.me
    if what in ("password", "type", "remove", "picture", "name") and user is None:
        print("%s: there is no account called %s" % (APP, name))
        return leave.leave(1)
    if what == "password":
        d = AD.PasswordDialog(app.look, None, app.ctrl, user)
    elif what == "add":
        d = AD.AddUserDialog(app.look, None, app.ctrl)
    elif what == "type":
        d = AD.TypeDialog(app.look, None, app.ctrl, user)
    elif what == "remove":
        d = AD.DeleteDialog(app.look, None, app.ctrl, user)
    elif what == "picture":
        d = AD.PictureDialog(app.look, None, app.ctrl, user)
    elif what == "name":
        d = AD.NameDialog(app.look, None, app.ctrl, user)
    else:
        d = AD.AutologinDialog(app.look, None, app.ctrl, preselect=user.name if user else None)
    app.dialogs.append(d)
    if wire.env("DIALOG_STATUS"):
        # tests: answer STATUS on a private socket while the dialog is open
        srv = QtLineServer(wire.env("DIALOG_STATUS"),
                           lambda text, pid: _dialog_command(app, d, text), parent=qapp)
        srv.listen()
    d.show()
    widgets.raise_window(d)
    d.exec()
    changed = bool(getattr(d, "changed", False))
    app.ctrl.stop()
    return leave.leave(0 if changed else 1, threads=[w for w in app.ctrl.workers if w.is_alive()])


def _dialog_command(app, d, text):
    import json
    if text == "STATUS":
        return json.dumps({"dialog": d.objectName(), "visible": d.isVisible(), "status": app.status()})
    if text == "PING":
        return "OK"
    if text == "CANCEL":
        return "OK", lambda: d.done(0)
    return None


__all__ = ["main", "build", "App", "QTimer", "dialog_main"]
