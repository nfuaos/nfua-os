"""The running program: one process for every window (main window, Network Connections, Status, Properties,
Diagnose), one command socket, the dark / light look of the shell."""
import json
import os
import sys

from PyQt6.QtWidgets import QApplication

from nfua_common import cli, config, instance, theme
from nfua_common.qt import accesskeys, leave, widgets as qw
from nfua_common.qt import mode as qmode
from nfua_common.qt.instance import QtLineServer

from .. import APP, NAME, front, model
from . import look, placement
from .controller import Controller


class Shell:
    """Opens and remembers the windows; the pages and dialogs call these."""

    def __init__(self, app, ctl=None):
        self.app = app
        self.ctl = ctl or Controller()
        self.ctl.shell = self
        self.cfg_path = front.config_path()
        self.cfg = config.Config(self.cfg_path, {k: v.default for k, v in front.keys().items() if not isinstance(v, cli.Action)})
        self.main = None
        self.adapters = None
        self.dialogs = {}               # (kind, key) -> dialog

    # ---- settings
    def setting(self, key, default=None):
        k = front.keys().get(key)
        try:
            return k.effective(self.cfg.data.get(key, k.default)) if k else default
        except Exception:
            return default

    def set_setting(self, key, value):
        try:
            self.cfg.set(key, value)
        except (OSError, ValueError):
            pass

    # ---- windows
    def _raise(self, w):
        w.show()
        qw.raise_window(w)
        return w

    def open_main(self, page=None):
        from .mainwin import MainWindow
        if self.main is None:
            self.main = MainWindow(self, page or self.setting("start_page", "status"))
            placement.attach(self.main, "main")
        elif page:
            self.main.set_page(page)
        return self._raise(self.main)

    def open_adapters(self):
        from .adapters import AdaptersWindow
        if self.adapters is None:
            self.adapters = AdaptersWindow(self)
            placement.attach(self.adapters, "adapters")
        return self._raise(self.adapters)

    def _dialog(self, kind, key, make):
        d = self.dialogs.get((kind, key))
        if d is not None:
            try:
                d.isVisible()
            except RuntimeError:
                d = None
        if d is None:
            d = make()
            placement.attach(d, kind)            # last place of this kind, first time centred
            self.dialogs[(kind, key)] = d
            d.finished.connect(lambda _r, k=(kind, key): self._closed(k))
        d.show()
        qw.raise_window(d)
        return d

    def _closed(self, key):
        d = self.dialogs.pop(key, None)
        if d is not None:
            d.deleteLater()

    def _parent(self):
        return None

    def open_status(self, iface):
        from .statusdlg import StatusDialog
        return self._dialog("status", iface, lambda: StatusDialog(self, iface, self._parent()))

    def open_details(self, iface, parent=None):
        from .statusdlg import DetailsDialog
        return self._dialog("details", iface, lambda: DetailsDialog(self, iface, parent))

    def open_diagnose(self, dev):
        from .statusdlg import DiagnoseDialog
        if dev is None:
            from . import dialogs
            return dialogs.info(None, "Network troubleshooter", "No network connection is in use to check.")
        return self._dialog("diagnose", dev["iface"], lambda: DiagnoseDialog(self, dev["iface"], self._parent()))

    def _profile_path(self, key):
        p = model.find_profile(self.ctl.snap, key)
        return p["path"] if p else None

    def open_properties(self, key):
        from .props import PropertiesDialog
        path = self._profile_path(key)
        if path is None:
            from . import dialogs
            return dialogs.info(None, NAME, "No connection profile \"%s\" was found." % key)
        return self._dialog("props", path, lambda: PropertiesDialog(self, path, self._parent()))

    def open_ip(self, key, fam):
        from .props import Editor, IpDialog
        path = self._profile_path(key)
        if path is None:
            return None
        return self._dialog("ip%d" % fam, path, lambda: IpDialog(Editor(self.ctl, path), fam, self._parent(), standalone=True))

    def open_reset(self):
        from .resetdlg import ResetDialog
        return self._dialog("reset", "", lambda: ResetDialog(self, self._parent()))

    def open_vpn_import(self, path=None):
        from .vpnui import ImportDialog
        return self._dialog("vpnimport", "", lambda: ImportDialog(self, self._parent(), path))

    def open_known(self):
        from .wifiui import KnownNetworks
        return self._dialog("known", "", lambda: KnownNetworks(self, self._parent()))

    def open_overview(self):
        from .mainwin import overview_text
        from .statusdlg import TextDialog
        return self._dialog("overview", "", lambda: TextDialog("Hardware and connection properties",
                                                               overview_text(self.ctl.snap), self._parent()))

    def handle(self, req):
        """A window request from the command line ({"page", "properties", "details"})."""
        if req.get("properties"):
            return self.open_properties(req["properties"])
        if req.get("details"):
            return self.open_status(req["details"])
        if req.get("import_vpn"):
            self.open_main("vpn")
            return self.open_vpn_import(req["import_vpn"])
        if req.get("page") == "reset":
            return self.open_reset()
        if req.get("page") == "adapters":
            return self.open_adapters()
        return self.open_main(req.get("page"))

    def windows(self):
        out = []
        if self.main is not None and self.main.isVisible():
            out.append("main:" + self.main.page())
        if self.adapters is not None and self.adapters.isVisible():
            out.append("adapters")
        for (kind, key), d in self.dialogs.items():
            try:
                if d.isVisible():
                    out.append("%s:%s" % (kind, key.rsplit("/", 1)[-1] if key else ""))
            except RuntimeError:
                pass
        return out


class App(QApplication):
    def __init__(self, argv):
        QApplication.__init__(self, argv)
        self.setApplicationName(APP)
        self.setApplicationDisplayName(NAME)
        self.setDesktopFileName(APP)
        self.setQuitOnLastWindowClosed(False)       # quit_now first puts back changes still waiting for Keep
        self.quitting = False
        self.lastWindowClosed.connect(self.quit_now)

    def quit_now(self):
        if self.quitting:
            return
        self.quitting = True
        shell = getattr(self, "shell", None)
        if shell is not None:
            shell.ctl.revert_all_now()          # a change still waiting for Keep goes back
            shell.ctl.stop()
        leave.quit_loop(0)


def restyle(app):
    def apply(_c, m):
        look.use(m)
        app.setStyleSheet(look.qss())
        shell = getattr(app, "shell", None)
        if shell is not None:
            shell.ctl.changed.emit()            # pictures are drawn again in the new colours
        from .. import appicon
        ic = appicon.icon()                     # the window icon follows the accent too
        app.setWindowIcon(ic)
        for w in app.topLevelWidgets():
            if w.isWindow() and not w.windowIcon().isNull():
                w.setWindowIcon(ic)
            w.update()
    return apply


def main(req=None, argv=None):
    req = req or {}
    lock = instance.lock(APP)
    if lock is None:
        line = "SHOW " + json.dumps(req)
        return 0 if instance.hand_over(front.sock_path(), line, wait=8) else 1
    with qw.plain_platform_theme():
        app = App(argv or sys.argv[:1])
    from nfua_common.qt import crash
    crash.install(app, "nfua-network")
    accesskeys.install(app)
    stop_mode = qmode.follow(app, restyle(app), which="apps")
    shell = Shell(app)
    app.shell = shell

    def state():
        st = {"windows": shell.windows(), "network_manager": shell.ctl.snap["running"],
              "read_only": shell.ctl.gate is not None, "pending_changes": len(shell.ctl.pending),
              "painted": bool(shell.main and getattr(shell.main, "isVisible", lambda: False)())}
        st.update(theme.status_fields("apps"))
        return st

    def apply_setting(key, value):
        shell.set_setting(key, value)
        if key == "adapters_view" and shell.adapters is not None:
            shell.adapters.set_view(value, save=False)
        if key == "show_hidden_adapters" and shell.adapters is not None:
            shell.adapters.v_hidden.setChecked(bool(value))

    def do(name, arg=None):
        if name == "refresh":
            shell.ctl.refresh()
            return "OK"
        return None

    def command(line, pid):
        r = cli.serve_hook(line, front.keys(), settings=lambda: shell.cfg.data, apply=apply_setting, state=state, do=do)
        if r is not None:
            return r
        if line.startswith("SHOW"):
            try:
                rq = json.loads(line[4:].strip() or "{}")
            except ValueError:
                return "ERR bad request"
            shell.handle(rq)
            return "OK"
        if line == "QUIT":
            return "OK", app.quit_now
        return None

    server = QtLineServer(front.sock_path(), command, parent=app)
    server.listen()
    shell.handle(req)
    rc = app.exec()
    stop_mode()
    server.close()
    del lock
    return leave.leave(rc)


if __name__ == "__main__":
    sys.exit(main(os.environ.get("NFUA_NETWORK_REQ") and json.loads(os.environ["NFUA_NETWORK_REQ"])))
