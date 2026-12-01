"""The command-socket server on the GLib main loop (GTK 3 apps: the taskbar).

    from nfua_common import instance
    from nfua_common.gtk.instance import GLibLineServer
    srv = GLibLineServer(instance.socket_path("nfua-taskbar", per_display=True), handler)
    if not srv.listen(): ...
"""

import time

from gi.repository import GLib

from nfua_common.instance import LineServer


class GLibLineServer(LineServer):
    def __init__(self, path, handler):
        super().__init__(path, handler)
        self._reaper = 0
        self._armed = None

    def close(self):
        self._disarm()
        super().close()

    def _disarm(self):
        if self._reaper:
            GLib.source_remove(self._reaper)
        self._reaper, self._armed = 0, None

    def _reap_now(self):
        self._reaper, self._armed = 0, None
        self.reap()
        self._activity()
        return False

    def _activity(self):
        # no periodic timer: one single shot at the next deadline (see QtLineServer)
        due = self.next_deadline()
        if due is None:
            self._disarm()
        elif self._armed is None or abs(due - self._armed) > 0.005:
            self._disarm()
            self._armed = due
            self._reaper = GLib.timeout_add(max(0, int((due - time.monotonic()) * 1000) + 10), self._reap_now)

    def _watch(self, fd, callback):
        def ready(*_a):
            callback()
            return True
        return GLib.io_add_watch(fd, GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN, ready)

    def _after(self, seconds, callback):
        GLib.timeout_add(int(seconds * 1000), lambda: callback() and False)

    def _unwatch(self, handle):
        if handle:
            GLib.source_remove(handle)
