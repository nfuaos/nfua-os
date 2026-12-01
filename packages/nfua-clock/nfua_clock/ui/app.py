"""The one Clock process: the holder of the timers, its command socket and (when asked) the window.

main(tab, window=True): with a window (`nfua-clock`); window=False: the background holder only
(`nfua-clock --service`, started by the command line when it sends a timer and nothing runs).
The window is made on the first SHOW. The process ends when the window is closed and nothing
is armed or ringing.
"""
import signal

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from nfua_common import cli, instance, scale
from nfua_common.qt import accesskeys, crash, leave, widgets
from nfua_common.qt import mode as qmode
from nfua_common.qt.instance import QtLineServer

from .. import APP, TABS, outputs, store
from ..service import Holder
from . import look

SOCK = instance.socket_path(APP)


class Shell:
    """QApplication + holder + window made on demand."""

    def __init__(self, scale_factor=None, clock=None):
        app = QApplication.instance()
        if app is None:
            with widgets.plain_platform_theme():
                app = QApplication([APP])
        crash.install(app, APP)
        self.app = app
        app.setApplicationName(APP)
        app.setApplicationDisplayName("")
        app.setDesktopFileName(APP)
        app.setQuitOnLastWindowClosed(False)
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
                self.win.retheme()
            for w in app.topLevelWidgets():
                w.update()

        self.follow = qmode.follow(app, restyle, which="apps", colours=look.table,
                                   pin=lambda: store.settings()["theme"])
        from .window import app_icon
        app.setWindowIcon(app_icon())
        self.holder = Holder(clock=clock)
        self.holder.window_open = lambda: self.win is not None and self.win.isVisible()
        self.holder.show_requested.connect(self.show)

    def window(self):
        """The window, made once and back at its last place and size (nfua_common.qt.winstate.remember:
        ~/.config/nfua-clock/windows.json, key "main"; the first time its default size centred on
        the pointer's screen; a place off every screen comes back inside the work area)."""
        if self.win is None:
            from nfua_common.qt import winstate as qws
            from .window import ClockWindow
            self.win = ClockWindow(self.holder, self.lk, self.follow)
            self.win.saver = qws.remember(self.win, APP, "main",
                                          default=(self.lk.px(640), self.lk.px(560)))
        return self.win

    def show(self, tab=""):
        w = self.window()
        w.show_tab(tab or "")
        return w

    def status(self):
        if self.win is not None:
            return self.win.status()
        return self.holder.status()

    def apply_setting(self, key, value):
        if self.win is not None:
            self.win.apply_setting(key, value)
        else:
            if key == "theme":
                self.follow.set_pin(value)
            self.holder.after_change()

    def command(self, line, pid):
        from nfua_common import config

        def apply_setting(key, value):
            why = outputs.gate() or outputs.peer_gate(pid)
            if why:
                raise ValueError(why)
            config.merge_write(store.settings_path(), {key: value})
            self.apply_setting(key, value)

        r = cli.serve_hook(line, store.KEYS, settings=lambda: config.read(store.settings_path()),
                           apply=apply_setting, state=self.status, pid=None)
        if r is not None:
            return r
        r = self.holder.handle(line, pid)
        if r is not None:
            return r
        if line.startswith("SHOW"):
            t = line[5:] if "\t" in line else ""
            self.show(t if t in TABS else "")
            return "OK"
        if line == "CLOSE":                      # close the window as its own close button does
            if self.win is not None and self.win.isVisible():
                self.win.close()
            return "OK"
        if line == "PING":
            return "OK"
        if line == "QUIT":
            return "OK", self.quit
        return "ERR unknown command"

    def quit(self):
        if self.win is not None:
            self.win.hide()
        self.app.quit()


def wake_on_signals(app, quit_fn, signals=(signal.SIGTERM, signal.SIGINT)):
    """Quit at once on SIGTERM / SIGINT. Python runs a signal handler only when the interpreter
    gets control, and Qt's loop may sleep in C for a long time (an idle holder: systemd waited
    up to 90 s and then killed it), so the C-level handler also writes a byte into a socket pair
    that Qt's loop watches: the loop wakes, the Python handler runs. No timer, nothing while idle.
    (Same as nfua-sticky's; a library version will replace both.)"""
    import socket
    from PyQt6.QtCore import QSocketNotifier
    r, w = socket.socketpair()
    r.setblocking(False)
    w.setblocking(False)
    signal.set_wakeup_fd(w.fileno(), warn_on_full_buffer=False)

    def drain():
        try:
            while r.recv(64):
                pass
        except OSError:
            pass

    note = QSocketNotifier(r.fileno(), QSocketNotifier.Type.Read, app)
    note.activated.connect(lambda *_: drain())
    for sig in signals:
        signal.signal(sig, lambda *_: QTimer.singleShot(0, quit_fn))
    return r, w, note


def main(tab=None, window=True, clock=None):
    lock = instance.lock(APP)
    if lock is None:
        if window:
            return 0 if instance.hand_over(SOCK, "SHOW\t" + (tab or ""), wait=8) else 1
        return 0
    sh = Shell(clock=clock)
    sh.holder.quit_fn = sh.quit
    server = QtLineServer(SOCK, sh.command, parent=sh.app)
    server.listen()
    if window:
        sh.show(tab or "")
    else:
        sh.holder.maybe_quit()
    sh.wake = wake_on_signals(sh.app, sh.quit)
    sh.app.exec()
    sh.holder.stop_player()                  # a ringing sound ends with us (the timer stays rung)
    sh.holder.dnd.release()                  # a hold would go with our bus name anyway; --set is turned off
    store.save_state(sh.holder.eng)
    store.publish(sh.holder.eng, logo=store.settings()["logo_progress"])
    server.close()
    return leave.leave(0)
