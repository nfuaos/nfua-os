"""The command-socket server on Qt's event loop (QSocketNotifier, no QLocalServer).

    from nfua_common import instance
    from nfua_common.qt.instance import QtLineServer
    srv = QtLineServer(instance.socket_path("nfua-calc"), handler, parent=app)
    if not srv.listen(): ...            # another copy answers there
"""

import time

from PyQt6.QtCore import QObject, QSocketNotifier, QTimer

from nfua_common.instance import LineServer


class QtLineServer(LineServer):
    def __init__(self, path, handler, parent=None):
        super().__init__(path, handler)
        self._owner = QObject(parent)
        self._reaper = QTimer(self._owner)
        self._reaper.setSingleShot(True)
        self._reaper.timeout.connect(self._reap_now)
        self._armed = None

    def _reap_now(self):
        self._armed = None
        self.reap()
        self._activity()

    def _activity(self):
        # no periodic timer at all: ONE single shot at the moment the next silent client or
        # open reply runs out (0.1.10; a 1 s tick while busy in 0.1.9, for the whole life before)
        due = self.next_deadline()
        if due is None:
            if self._armed is not None:
                self._reaper.stop()
                self._armed = None
        elif self._armed is None or abs(due - self._armed) > 0.005:
            self._armed = due
            self._reaper.start(max(0, int((due - time.monotonic()) * 1000) + 10))

    def close(self):
        self._reaper.stop()
        self._armed = None
        super().close()

    def _watch(self, fd, callback):
        n = QSocketNotifier(fd, QSocketNotifier.Type.Read, self._owner)
        n.activated.connect(lambda *_a: callback())
        return n

    def _after(self, seconds, callback):
        QTimer.singleShot(int(seconds * 1000), callback)

    def _unwatch(self, handle):
        if handle is not None:
            handle.setEnabled(False)
            handle.deleteLater()
