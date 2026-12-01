"""The xdg-desktop-portal backend: org.freedesktop.impl.portal.FileChooser on the session bus,
answered with chooser.Chooser.

Started by D-Bus activation (the user unit nfua-filedialog.service, BusName below) the first
time an app asks for a file dialog; stays resident while it is used and quits after
`idle_minutes` (setting, default 30, 0 = never) with no dialog open. The next request starts it
again (~0.2 s). One backend per session (instance lock + the bus name).

D-Bus is dbus-python on the GLib main context, which Qt's event dispatcher already runs: no
thread, no second loop. Replies are asynchronous, so several dialogs can be open at once, each
transient for its own caller's window.
"""
import json
import os
import sys
import time

import fdwire
fdwire.setup()
from fdwire import APP, BUS_NAME, IFACE, OBJECT_PATH, REQ_IFACE, VERSION

MARKS = os.environ.get("NFUA_FILEDIALOG_MARKS")      # tests: JSON lines with time.monotonic() marks


def mark(event, **kw):
    if not MARKS:
        return
    kw.update(ev=event, t=time.monotonic(), pid=os.getpid())
    try:
        with open(MARKS, "a") as f:
            f.write(json.dumps(kw, default=str) + "\n")
    except OSError:
        pass


def log(msg):
    sys.stderr.write("%s: %s\n" % (APP, msg))
    sys.stderr.flush()


def plain(v):
    """dbus-python values -> plain Python (bytes for `ay`)."""
    import dbus
    if isinstance(v, dbus.Array) and v.signature == "y":
        return bytes(v)
    if isinstance(v, dbus.ByteArray):
        return bytes(v)
    if isinstance(v, (dbus.Array, dbus.Struct, list, tuple)):
        return [plain(x) for x in v]
    if isinstance(v, (dbus.Dictionary, dict)):
        return {str(k): plain(x) for k, x in v.items()}
    if isinstance(v, dbus.Boolean):
        return bool(v)
    if isinstance(v, (dbus.Byte, dbus.Int16, dbus.UInt16, dbus.Int32, dbus.UInt32, dbus.Int64, dbus.UInt64)):
        return int(v)
    if isinstance(v, (dbus.String, dbus.ObjectPath, dbus.Signature)):
        return str(v)
    return v


def typed_results(res):
    """fdcore.answer(...) -> a{sv} with the portal's types."""
    import dbus
    out = {}
    if "uris" in res:
        out["uris"] = dbus.Array([str(u) for u in res["uris"]], signature="s")
    if "choices" in res:
        out["choices"] = dbus.Array([dbus.Struct((str(a), str(b)), signature="ss") for a, b in res["choices"]],
                                    signature="(ss)")
    if "current_filter" in res:
        name, rules = res["current_filter"]
        out["current_filter"] = dbus.Struct(
            (str(name), dbus.Array([dbus.Struct((dbus.UInt32(k), str(p)), signature="us") for k, p in rules],
                                   signature="(us)")), signature="sa(us)")
    if "writable" in res:
        out["writable"] = dbus.Boolean(res["writable"])
    return dbus.Dictionary(out, signature="sv")


def main():
    from nfua_common import instance
    lock = instance.lock(APP)
    if lock is None:                       # another backend is starting: it takes the bus name
        return 0
    mark("exec")
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication
    from nfua_common.qt import widgets
    with widgets.plain_platform_theme():   # never qt6ct here: a dialog of ours must not go through
        app = QApplication([sys.argv[0]])  # the portal back to ourselves
    from nfua_common.qt import crash
    crash.install(app, "nfua-filedialog")
    app.setApplicationName(APP)
    app.setDesktopFileName(APP)
    app.setQuitOnLastWindowClosed(False)
    import chooser as CH
    import fdcore as C
    CH.setup(app)
    mark("qt_ready")

    import dbus
    import dbus.service
    from dbus.mainloop.glib import DBusGMainLoop
    DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()

    dialogs = {}                           # handle -> Chooser
    idle = QTimer(app)
    idle.setSingleShot(True)
    idle.timeout.connect(lambda: (not dialogs) and (log("idle: quitting"), app.quit()))

    def idle_check():
        if dialogs:
            idle.stop()
            return
        try:
            minutes = int(CH.settings().get("idle_minutes"))
        except (TypeError, ValueError):
            minutes = 30
        if minutes > 0:
            idle.start(int(minutes * 60000))
        else:
            idle.stop()

    class Request(dbus.service.Object):
        def __init__(self, path, dlg):
            super().__init__(bus, path)
            self.dlg = dlg

        @dbus.service.method(REQ_IFACE, in_signature="", out_signature="")
        def Close(self):
            mark("request_close")
            if self.dlg is not None:
                QTimer.singleShot(0, self.dlg.close_by_caller)

    class Backend(dbus.service.Object):
        def _run(self, kind, handle, app_id, parent, title, options, ok, err):
            t0 = time.monotonic()
            handle, parent = str(handle), str(parent)
            try:
                opts = plain(options)
                req = C.Request(kind, plain(title), opts, plain(app_id), parent)
                mark("request", kind=kind, mode=req.mode, app_id=req.app_id, parent=parent,
                     options={k: v for k, v in opts.items() if k not in ("filters", "choices")})
                dlg = CH.Chooser(req)
            except Exception as e:                       # noqa: BLE001  (the caller gets a D-Bus error)
                import traceback
                traceback.print_exc()
                err(dbus.exceptions.DBusException("org.freedesktop.portal.Error.Failed", str(e)))
                return
            robj = Request(handle, dlg)
            dialogs[handle] = dlg
            idle_check()

            def done(code, res):
                mark("answer", code=code, mode=req.mode, results=res)
                dialogs.pop(handle, None)
                try:
                    robj.remove_from_connection()
                except Exception:                        # noqa: BLE001
                    pass
                robj.dlg = None
                QTimer.singleShot(0, idle_check)
                try:
                    payload = typed_results(res) if code == 0 else dbus.Dictionary({}, signature="sv")
                    ok(dbus.UInt32(code), payload)
                except Exception as e:                   # noqa: BLE001
                    err(dbus.exceptions.DBusException("org.freedesktop.portal.Error.Failed", str(e)))
            dlg.finished.connect(done)
            if req.modal and parent.startswith("x11:"):
                from PyQt6.QtCore import Qt
                dlg.setWindowModality(Qt.WindowModality.WindowModal)
            dlg.place_for(parent)
            mark("built", dt_ms=(time.monotonic() - t0) * 1000)

            def painted():
                mark("painted", dt_ms=(time.monotonic() - t0) * 1000, wid=int(dlg.winId()))
            _first_paint(dlg, painted)
            widgets.raise_window(dlg)
            mark("shown", dt_ms=(time.monotonic() - t0) * 1000)

        @dbus.service.method(IFACE, in_signature="osssa{sv}", out_signature="ua{sv}", async_callbacks=("ok", "err"))
        def OpenFile(self, handle, app_id, parent, title, options, ok, err):
            self._run("open", handle, app_id, parent, title, options, ok, err)

        @dbus.service.method(IFACE, in_signature="osssa{sv}", out_signature="ua{sv}", async_callbacks=("ok", "err"))
        def SaveFile(self, handle, app_id, parent, title, options, ok, err):
            self._run("save", handle, app_id, parent, title, options, ok, err)

        @dbus.service.method(IFACE, in_signature="osssa{sv}", out_signature="ua{sv}", async_callbacks=("ok", "err"))
        def SaveFiles(self, handle, app_id, parent, title, options, ok, err):
            self._run("savefiles", handle, app_id, parent, title, options, ok, err)

        @dbus.service.method(dbus.PROPERTIES_IFACE, in_signature="ss", out_signature="v")
        def Get(self, iface, prop):
            if iface == IFACE and prop == "version":
                return dbus.UInt32(VERSION)
            raise dbus.exceptions.DBusException("org.freedesktop.DBus.Error.UnknownProperty", prop)

        @dbus.service.method(dbus.PROPERTIES_IFACE, in_signature="s", out_signature="a{sv}")
        def GetAll(self, iface):
            return {"version": dbus.UInt32(VERSION)} if iface == IFACE else {}

    Backend(bus, OBJECT_PATH)
    try:
        name = dbus.service.BusName(BUS_NAME, bus, do_not_queue=True)
    except dbus.exceptions.NameExistsException:
        log("%s is already owned: another backend runs" % BUS_NAME)
        return 0
    mark("on_bus")

    # the command socket: --status / --get / --set / --quit
    from nfua_common import cli, instance as inst
    from nfua_common.qt.instance import QtLineServer
    import fdwire
    KEYS = fdwire.keys()

    def apply(key, value):
        CH.settings().set(key, value)
        if key == "idle_minutes":
            idle_check()

    def state():
        return {"bus_name": BUS_NAME, "version": VERSION, "theme": CH.look.K.mode, "theme_which": "apps", "dialogs": [d.state() for d in dialogs.values()],
                "idle_quit_in_s": round(idle.remainingTime() / 1000) if idle.isActive() else None}

    def command(line, pid=None):
        r = cli.serve_hook(line, KEYS, settings=lambda: CH.settings().cfg.fresh(), apply=apply, state=state)
        if r is not None:
            return r
        if line == "QUIT":
            for d in list(dialogs.values()):
                d.cancel()
            return "OK", app.quit
        return "ERR unknown command"
    server = QtLineServer(inst.socket_path(APP), command, parent=app)
    server.listen()
    idle_check()
    rc = app.exec()
    server.close()
    del name
    from nfua_common.qt import leave
    return leave.leave(rc)


def _first_paint(win, fn):
    """fn() once the window painted for the first time (plus one turn of the loop)."""
    from PyQt6.QtCore import QEvent, QObject, QTimer
    from PyQt6.QtWidgets import QApplication

    class Watch(QObject):
        def eventFilter(self, obj, e):
            if e.type() == QEvent.Type.Paint and isinstance(obj, QObject) and hasattr(obj, "window") \
                    and callable(obj.window) and obj.window() is win:
                QApplication.instance().removeEventFilter(self)
                QTimer.singleShot(0, fn)
                self.deleteLater()
            return False
    w = Watch(win)
    QApplication.instance().installEventFilter(w)


if __name__ == "__main__":
    sys.exit(main())
