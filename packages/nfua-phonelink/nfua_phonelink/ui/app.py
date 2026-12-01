"""Starting the windows: one main window per session (a second start hands over to it through the
command socket), the reply box, quitting at once on SIGTERM / SIGINT / SIGHUP."""
import json

from PyQt6.QtCore import QTimer

from nfua_common import instance
from nfua_common.qt import leave, widgets
from nfua_common.qt.instance import QtLineServer
from nfua_common.qt.signals import quit_on_signals

from .. import COMMAND
from . import window

SOCK = instance.socket_path(COMMAND)


def main(page=None, device=None):
    lock = instance.lock(COMMAND)
    line = "SHOW\t%s\t%s" % (page or "", device or "")
    if lock is None:
        return 0 if instance.hand_over(SOCK, line, wait=8) else 1
    app, win = window.build(start_on_open=True)     # the daemon on demand (no phone paired yet)

    def show(page, device):
        if win.isMinimized():
            win.showNormal()
        win.show()
        widgets.raise_window(win)
        if device:
            win.selected = device
            win.show_page("device")
        elif page:
            win.show_page(page)

    def command(text, pid):
        if text.startswith("SHOW"):
            parts = (text.split("\t") + ["", ""])[1:3]
            show(parts[0] or None, parts[1] or None)
            return "OK"
        if text == "PING":
            return "OK"
        if text == "STATE":
            return json.dumps(win.state())
        if text == "QUIT":
            def bye():
                win.leaving = True
                win.close()
                app.quit()
            return "OK", bye
        return "ERR unknown command"

    server = QtLineServer(SOCK, command, parent=app)
    server.listen()
    win.show()
    widgets.raise_window(win)
    if device or page:
        QTimer.singleShot(0, lambda: show(page, device))

    def quit_now():
        win.leaving = True
        win.close()
        app.quit()
    keep = quit_on_signals(app, quit_now)   # noqa: F841  (kept alive for the run)
    app.exec()
    server.close()
    return leave.leave(0)


def reply(device, reply_id, app_name="", title="", text=""):
    from . import reply as reply_mod
    app, lk = window.build_app()
    box = reply_mod.open_box(lk, device, reply_id, app_name, title, text)
    box.finished.connect(lambda _r: app.quit())
    keep = quit_on_signals(app, box.reject)   # noqa: F841
    box.show()
    widgets.raise_window(box)
    app.exec()
    return leave.leave(0 if box.sent else 1)
