"""The one Game Library process: the window, its command socket (SHOW, PING, QUIT, the hook
words) and a quick exit on SIGTERM / SIGINT / SIGHUP."""
from PyQt6.QtWidgets import QApplication

from nfua_common import cli, config, instance, scale
from nfua_common.qt import accesskeys, crash, leave, widgets
from nfua_common.qt import mode as qmode
from nfua_common.qt.instance import QtLineServer

from .. import APP, store
from . import look

SOCK = instance.socket_path(APP)


class Shell:
    def __init__(self, scale_factor=None):
        app = QApplication.instance()
        if app is None:
            with widgets.plain_platform_theme():
                app = QApplication([APP])
        crash.install(app, APP)
        self.app = app
        app.setApplicationName(APP)
        app.setApplicationDisplayName("")
        app.setDesktopFileName(APP)
        if not getattr(app, "_nfua_common_accesskey_style", None):
            accesskeys.install(app)
        s = scale_factor or scale.app_scale(APP)
        self.lk = look.Look(s if s and s >= 1 else 1.0)
        app.setFont(self.lk.font())
        self.win = None

        def restyle(c, m):
            look.use(m)
            app.setStyleSheet(self.lk.qss())
            if self.win is not None:
                self.win.restyle()

        self.follow = qmode.follow(app, restyle, which="apps", colours=look.table,
                                   pin=lambda: store.settings()["theme"])
        from .window import LibraryWindow, app_icon
        app.setWindowIcon(app_icon())
        self.win = LibraryWindow(self.lk, self.follow)
        self.win.restyle()
        from . import places
        places.remember(self.win, "main", (self.lk.px(1480), self.lk.px(920)))

    def show(self, game=""):
        w = self.win
        if not w.isVisible():
            w.show()
            w.reload()
        widgets.raise_window(w)
        if game:
            w.select_game(game)
        return w

    def status(self):
        return self.win.status()

    def command(self, line, pid):
        def apply_one(k, v):
            if k == "steam_shader_precaching":
                store.apply_hook(k, v)
                return
            config.merge_write(store.settings_path(), {k: v})
            self.win.apply_setting(k, v)

        def apply_many(vals):
            if "steam_shader_precaching" in vals:
                store.apply_hook("steam_shader_precaching", vals["steam_shader_precaching"])
            rest = {k: v for k, v in vals.items() if k != "steam_shader_precaching"}
            if rest:
                config.merge_write(store.settings_path(), rest)
                for k, v in rest.items():
                    self.win.apply_setting(k, v)

        r = cli.serve_hook(line, store.KEYS, settings=store.hook_settings, apply=apply_one,
                           apply_many=apply_many, state=self.status, pid=None)
        if r is not None:
            return r
        if line.startswith("SHOW"):
            self.show(line[5:] if "\t" in line else "")
            return "OK"
        if line == "PING":
            return "OK"
        if line == "QUIT":
            return "OK", self.quit
        return "ERR unknown command"

    def quit(self):
        if self.win is not None:
            self.win.hide()
            self.win.loader.shutdown()
        self.app.quit()


def main(game=None):
    lock = instance.lock(APP)
    if lock is None:
        return 0 if instance.hand_over(SOCK, "SHOW\t" + (game or ""), wait=8) else 1
    sh = Shell()
    server = QtLineServer(SOCK, sh.command, parent=sh.app)
    server.listen()
    sh.app.setQuitOnLastWindowClosed(True)
    sh.show(game or "")
    from PyQt6.QtCore import QTimer
    QTimer.singleShot(2000, sh.win.auto_steam_options)     # opt-in Steam launch options, new games too
    QTimer.singleShot(3000, sh.win.online_start)           # opt-in owned list (daily) and covers
    from nfua_common.qt import quit_on_signals
    sh.sig = quit_on_signals(sh.app, sh.quit)
    sh.app.exec()
    server.close()
    return leave.leave(0)


def ask_play_main(game):
    """`nfua-games --play GAME` with Ask before starting a game on: "Start <game>?" on its own
    (a desktop / menu shortcut, the install window's Play). True = Play."""
    app = QApplication.instance()
    if app is None:
        with widgets.plain_platform_theme():
            app = QApplication([APP])
    crash.install(app, APP)
    app.setApplicationName(APP)
    app.setDesktopFileName(APP)
    if not getattr(app, "_nfua_common_accesskey_style", None):
        accesskeys.install(app)
    s = scale.app_scale(APP)
    lk = look.Look(s if s and s >= 1 else 1.0)
    app.setFont(lk.font())

    def restyle(c, m):
        look.use(m)
        app.setStyleSheet(lk.qss())

    follow = qmode.follow(app, restyle, which="apps", colours=look.table, pin=lambda: store.settings()["theme"])
    look.use(look.MODE["now"])
    app.setStyleSheet(lk.qss())
    from .window import app_icon
    from .installer import PlayDialog
    app.setWindowIcon(app_icon())
    dlg = PlayDialog(lk, game)
    dlg.show()
    widgets.raise_window(dlg)
    ok = dlg.exec() == PlayDialog.DialogCode.Accepted
    del follow
    return ok


def open_main(path, mode=None):
    """`nfua-games --open FILE` (a double-click, the right-click menu): the install window on its
    own, without the library window. Play / Show in the library hand over to the library."""
    import os
    import sys
    from PyQt6.QtWidgets import QApplication
    from nfua_common import paths, restart
    app = QApplication.instance()
    if app is None:
        with widgets.plain_platform_theme():
            app = QApplication([APP])
    crash.install(app, APP)
    app.setApplicationName(APP)
    app.setDesktopFileName(APP)
    if not getattr(app, "_nfua_common_accesskey_style", None):
        accesskeys.install(app)
    s = scale.app_scale(APP)
    lk = look.Look(s if s and s >= 1 else 1.0)
    app.setFont(lk.font())
    holder = {}

    def restyle(c, m):
        look.use(m)
        app.setStyleSheet(lk.qss())
        if holder.get("dlg") is not None:
            holder["dlg"].update()

    follow = qmode.follow(app, restyle, which="apps", colours=look.table, pin=lambda: store.settings()["theme"])
    look.use(look.MODE["now"])
    app.setStyleSheet(lk.qss())
    from .window import app_icon
    from .installer import InstallWindow
    app.setWindowIcon(app_icon())
    run_py = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "run.py")

    def hand_over(*args):
        env = dict(os.environ) if paths.in_test() else scale.child_env()
        restart.start_detached([sys.executable, run_py] + list(args), env)

    dlg = InstallWindow(lk, path=path, mode=mode, choose=mode is None)
    from . import places
    places.remember(dlg, "installer", (lk.px(680), lk.px(520)))
    holder["dlg"] = dlg
    dlg.play_game.connect(lambda gid: hand_over("--play", gid))
    dlg.show_game.connect(lambda gid: instance.ask(SOCK, "SHOW\t" + gid, timeout=3) or hand_over("--game", gid))
    dlg.finished.connect(lambda _r: app.quit())
    dlg.show()
    widgets.raise_window(dlg)
    from nfua_common.qt import quit_on_signals
    sig = quit_on_signals(app, lambda: (dlg.cancel(), app.quit()))
    app.exec()
    del sig, follow
    return leave.leave(0)
