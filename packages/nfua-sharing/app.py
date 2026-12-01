"""Qt start of the sharing app's windows (model B: Qt scaling off, sizes x the desktop scale)."""

from PyQt6.QtWidgets import QApplication

import sharenames as N
N.use_library()

from nfua_common import cli, config, instance, scale  # noqa: E402
from nfua_common.qt import accesskeys, leave, widgets  # noqa: E402
from nfua_common.qt import mode as qmode  # noqa: E402
from nfua_common.qt.instance import QtLineServer  # noqa: E402

import sharelook as looks  # noqa: E402
from sharelook import Look  # noqa: E402

APP = N.APP
SOCK = instance.socket_path(APP)
OLD_APP = N.old_name()
OLD_SOCK = instance.socket_path(OLD_APP) if OLD_APP else None   # the build before the rename (side by side for one restart)
DEFAULTS = {"theme": "follow", "warn_folders": []}
KEYS = {"theme": cli.Word("follow", ("follow", "dark", "light"),
                          "dark / light: follow the shell (apps key), or pin Dark / Light"),
        "warn_folders": cli.Names([], "folders under home that get the red warning before sharing "
                                      "(top-level names, e.g. Projects)", most=50)}


def settings_path():
    return N.config_file("settings.json")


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
    cfg = config.Config(settings_path(), DEFAULTS)

    def restyle(c, m):
        app.setStyleSheet(look.qss())
        import icons as _icons
        _icons.redraw_all()                      # glyphs drawn with the old look's colours
    app._nfua_sharing_follow = qmode.follow(app, restyle, "apps", colours=looks.use,
                                            pin=lambda: cfg.data.get("theme", "follow"))
    import icons
    app.setWindowIcon(icons.app_icon())
    return app, look, cfg


def make_window(kind, ctx, path=None, expand=None):
    import dialogs as D
    if kind == "share":
        return D.NetworkAccess(ctx, path)
    if kind == "stop":
        return D.StopSharing(ctx, path)
    if kind == "properties":
        return D.PropertiesWindow(ctx, path)
    if kind == "advanced-sharing":
        return D.AdvancedSharing(ctx, path)
    if kind == "password":
        return D.PasswordDialog(ctx)
    if kind == "advanced":
        import cpl
        return cpl.AdvancedSettings(ctx, expand)
    raise ValueError(kind)


PLACES = {"advanced": "main", "properties": "properties", "share": "share", "advanced-sharing": "advanced_sharing"}


def open_window(kind, ctx, path=None, expand=None):
    """make_window(), and the windows the user keeps open come back at their last place and size
    (nfua_common.qt.winstate.remember: ~/.config/nfua/sharing/windows.json, key PLACES[kind]; the
    first time centred on the pointer's screen). The small questions (stop, password) stay centred."""
    win = make_window(kind, ctx, path, expand)
    if kind in PLACES:
        from nfua_common.qt import winstate as qws
        win.saver = qws.remember(win, APP, PLACES[kind], default=(win.width(), win.height()),
                                 file=N.config_file("windows.json"))
    return win


def run_dialog(kind, path=None):
    """One dialog in its own process; exit code 0 = OK / Done, 1 = cancelled."""
    import dialogs as D
    app, look, _cfg = build()
    ctx = D.Ctx(look)
    win = open_window(kind, ctx, path)
    win.setModal(False)
    rc = {"v": 1}
    win.finished.connect(lambda r: (rc.__setitem__("v", 0 if r else 1), app.quit()))
    win.show()
    widgets.raise_window(win)
    app.exec()
    return leave.leave(rc["v"])


def apply_setting(cfg, key, value):
    cfg.set(key, value)
    f = getattr(QApplication.instance(), "_nfua_sharing_follow", None)
    if f is not None:
        f.apply()


def run_advanced(expand=None):
    if OLD_APP and instance.lock_pid(OLD_APP) is not None:  # the old build's window is open: it shows itself
        return 0 if instance.hand_over(OLD_SOCK, "SHOW\t" + (expand or ""), wait=8) else 1
    lock = instance.lock(APP)
    if lock is None:
        return 0 if instance.hand_over(SOCK, "SHOW\t" + (expand or ""), wait=8) else 1
    import dialogs as D
    app, look, cfg = build()
    ctx = D.Ctx(look)
    win = open_window("advanced", ctx, expand=expand)

    def command(line, pid):
        def state():
            st = win.status()
            f = getattr(app, "_nfua_sharing_follow", None)
            if f is not None:
                st.update(f.status_fields())
            return st
        r = cli.serve_hook(line, KEYS, settings=lambda: dict(cfg.data),
                           apply=lambda k, v: apply_setting(cfg, k, v), state=state)
        if r is not None:
            return r
        if line.startswith("SHOW"):
            part = line[5:].strip()
            if part in ("shares", "list"):
                win.list_sec.set_open(True)
            if win.isMinimized():
                win.showNormal()
            widgets.raise_window(win)
            return "OK"
        if line == "PING":
            return "OK"
        if line == "QUIT":
            return "OK", win.close
        return None

    server = QtLineServer(SOCK, command, parent=app)
    server.listen()
    win.show()
    widgets.raise_window(win)
    app.setQuitOnLastWindowClosed(True)
    app.exec()
    server.close()
    return leave.leave(0)


def main(kind, path=None, expand=None):
    if kind == "advanced":
        return run_advanced(expand)
    return run_dialog(kind, path)

