"""The windows' link to the daemon: asynchronous Gio D-Bus calls (the window never waits) on the
GLib loop that Qt runs anyway, turned into Qt signals."""
import json

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib   # noqa: E402
from PyQt6.QtCore import QObject, QTimer, pyqtSignal   # noqa: E402

from ..dbus_api import IFACE, NAME, PATH   # noqa: E402


class Client(QObject):
    changed = pyqtSignal()                 # status / devices are new
    daemon_event = pyqtSignal(str, object)  # an event of the daemon (kind, info); not "event": QObject.event()
    running_changed = pyqtSignal(bool)

    def __init__(self, bus=None):
        super().__init__()
        self.bus = bus or Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.running = False
        self.status = {}
        self.devices = []
        self._again = QTimer(self)
        self._again.setSingleShot(True)
        self._again.setInterval(120)
        self._again.timeout.connect(self.refresh)
        self.sub = self.bus.signal_subscribe(NAME, IFACE, "Event", PATH, None, Gio.DBusSignalFlags.NONE,
                                             self._event, None)
        self.watch = Gio.bus_watch_name_on_connection(self.bus, NAME, Gio.BusNameWatcherFlags.NONE,
                                                      self._appeared, self._vanished)

    def close(self):
        if self.sub:
            self.bus.signal_unsubscribe(self.sub)
            self.sub = None
        if self.watch:
            Gio.bus_unwatch_name(self.watch)
            self.watch = None

    # ---- the daemon comes and goes ----
    def _appeared(self, *_a):
        self.running = True
        self.running_changed.emit(True)
        self.refresh()

    def _vanished(self, *_a):
        self.running = False
        self.status, self.devices = {}, []
        self.running_changed.emit(False)
        self.changed.emit()

    def _event(self, _bus, _sender, _path, _iface, _sig, params, _data):
        kind, data = params.unpack()
        try:
            info = json.loads(data)
        except ValueError:
            info = {}
        self.daemon_event.emit(kind, info)
        if kind != "transfer" or info.get("ok") is not None:
            self._again.start()

    # ---- calls ----
    def refresh(self):
        if not self.running:
            return
        self.call("Status", on_ok=self._got_status)

    def _got_status(self, res):
        try:
            st = json.loads(res[0])
        except (ValueError, IndexError, TypeError):
            return
        self.status = st
        self.devices = st.get("devices", [])
        self.changed.emit()

    def call(self, method, args=None, sig=None, on_ok=None, on_err=None, timeout=15000):
        params = GLib.Variant(sig, tuple(args)) if sig else None

        def done(bus, res, _data):
            try:
                out = bus.call_finish(res).unpack()
            except GLib.Error as e:
                name = (Gio.DBusError.get_remote_error(e) or "").rsplit(".", 1)[-1]
                msg = Gio.DBusError.strip_remote_error(e) or e.message
                if on_err:
                    on_err(name, msg)
                return
            if on_ok:
                on_ok(out)
        self.bus.call(NAME, PATH, IFACE, method, params, None, Gio.DBusCallFlags.NONE, timeout, None, done, None)

    def device(self, dev_id):
        for d in self.devices:
            if d.get("id") == dev_id:
                return d
        return None
