"""The process that shows the Fonts folder and the Font Viewer windows (PyQt6, Qt's own scaling
off: model B). One process per user: a second start hands its request to the running one
through the command socket (SHOW, VIEW <file>, REFRESH, QUIT, and the library's STATUS / SET /
DO lines). Not resident: it ends when its last window closes."""

import os
import sys

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from nfua_common import cli, config, instance, scale, theme
from nfua_common.qt import accesskeys, leave, widgets
from nfua_common.qt import mode as qmode
from nfua_common.qt.instance import QtLineServer

import appconf
import fontdb
import icons
import look as looks
import smooth
from look import Look

APP = appconf.APP
SOCK = instance.socket_path(APP)
KEYS = {"view": cli.Word("icons", ("icons", "details"), "the Fonts folder's view: Large icons or Details"),
        "refresh": cli.Action("read the installed fonts again (F5)")}


options_file = appconf.options_file
state_file = appconf.state_file


class Host:
    def __init__(self, app, look):
        self.app = app
        self.look = look
        self.cfg = config.Config(options_file(), {"view": "icons"})
        self.folder = None
        self.viewers = []
        self.installed_plans = 0

    # windows
    def show_folder(self):
        if self.folder is None:
            import folder
            self.folder = folder.FontsFolder(self.look, self.cfg, self)
            self.folder.load()
            geo = config.read(state_file()).get("geometry")
            if geo:
                from nfua_common.qt import winstate as qws
                qws.restore(self.folder, geo, default=(self.look.px(900), self.look.px(620)))
            self.folder.show()
        if self.folder.isMinimized():
            self.folder.showNormal()
        widgets.raise_window(self.folder)
        return self.folder

    def open_viewer(self, path, index=0):
        if not os.path.isfile(path):
            return None
        for v in self.viewers:
            if v.path == os.path.abspath(path) and (v.face is None or v.face.index == (index or 0)):
                widgets.raise_window(v)
                return v
        import viewer
        v = viewer.FontViewer(self.look, path, index, self)
        n = len(self.viewers)
        self.viewers.append(v)
        if self.folder is not None and self.folder.isVisible():
            g = self.folder.geometry()
            v.move(g.x() + self.look.px(40) + n * self.look.px(24), g.y() + self.look.px(40) + n * self.look.px(24))
        v.show()
        widgets.raise_window(v)
        return v

    def viewer_closed(self, v):
        if v in self.viewers:
            self.viewers.remove(v)

    def folder_closed(self, f):
        try:
            from nfua_common.qt import winstate as qws
            config.merge_write(state_file(), {"geometry": qws.save(f, None)})
        except Exception:
            pass
        if self.folder is f:
            self.folder = None

    def installed(self, plans):
        self.installed_plans += len([p for p in plans if p.result in ("installed", "replaced")])
        icons.forget_families()
        if self.folder is not None:
            self.folder.load()
        for v in self.viewers:
            v.update_state()

    def save_option(self, key, value):
        try:
            self.cfg.set(key, value)
        except Exception:
            pass

    def apply_setting(self, key, value):
        if key == "view":
            self.save_option(key, value)
            if self.folder is not None:
                self.folder.set_view(value, save=False)

    def restyle(self):
        if self.folder is not None:
            self.folder.restyle_glyphs()
        for v in self.viewers:
            v.restyle()

    def status(self):
        st = {"visible": bool(self.folder and self.folder.isVisible()) or any(v.isVisible() for v in self.viewers),
              "folder": self.folder.status() if self.folder else None,
              "viewers": [v.status() for v in self.viewers],
              "installed_this_run": self.installed_plans,
              "hidden_files": len(fontdb.hidden_files()), "hidden_file": fontdb.hidden_file(),
              "user_font_dir": fontdb.user_font_dir(),
              "dialogs": [d.windowTitle() for d in __import__("dialogs").OPEN]}
        st.update(theme.status_fields("apps", has_light=True))
        st.update(smooth.status_fields())
        return st


def build(scale_factor=None):
    app = QApplication.instance()
    if app is None:
        with widgets.plain_platform_theme():
            app = QApplication([APP])
    app.setApplicationName(APP)
    app.setApplicationDisplayName("")
    app.setDesktopFileName(APP)
    if not getattr(app, "_nfua_common_accesskey_style", None):
        accesskeys.install(app)
    s = scale_factor or scale.app_scale(APP)
    if not s or s < 1:
        s = 1.0
    look = Look(s)
    app.setFont(look.font())
    host = Host(app, look)

    def restyle(c, m):                      # the ONE place that applies colours (dark / light)
        looks.use(m)
        app.setStyleSheet(look.qss())
        host.restyle()

    app._fontmgr_follow = qmode.follow(app, restyle, which="apps", colours=looks.table)
    app.setWindowIcon(icons.app_icon())
    return app, host


def command_handler(host):
    def command(line, pid):
        r = cli.serve_hook(line, KEYS, settings=lambda: dict(host.cfg.data), apply=host.apply_setting,
                           state=host.status,
                           do=lambda name, arg: (host.folder.refresh() if host.folder else None, None)[1])
        if r is not None:
            return r
        if line == "SHOW":
            host.show_folder()
            return "OK"
        if line.startswith("VIEW\t"):
            path = line[5:]
            v = host.open_viewer(path)
            return "OK" if v else "ERR not a file: %s" % path
        if line == "REFRESH":
            if host.folder:
                host.folder.refresh()
            for v in host.viewers:
                v.update_state()
            return "OK"
        if line == "PING":
            return "OK"
        if line == "QUIT":
            def quit_all():
                for v in list(host.viewers):
                    v.close()
                if host.folder:
                    host.folder.close()
                host.app.quit()
            return "OK", quit_all
        return "ERR unknown command"
    return command


def main(view=None):
    lock = instance.lock(APP)
    if lock is None:                          # another copy is starting right now
        line = ("VIEW\t" + view) if view else "SHOW"
        return 0 if instance.hand_over(SOCK, line, wait=8) else 1
    app, host = build()
    server = QtLineServer(SOCK, command_handler(host), parent=app)
    server.listen()
    if view:
        if host.open_viewer(view) is None:
            print("nfua-fontmgr: not a file: %s" % view, file=sys.stderr)
            return 1
    else:
        host.show_folder()
    QTimer.singleShot(0, lambda: None)
    app.exec()
    server.close()
    return leave.leave(0)
