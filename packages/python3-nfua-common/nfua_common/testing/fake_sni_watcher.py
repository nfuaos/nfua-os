#!/usr/bin/python3
"""Stand-in for the taskbar's tray service (org.kde.StatusNotifierWatcher, a wire name) on a
PRIVATE test bus: every icon that registers is logged to <log>, one line each.

    python3 fake_sni_watcher.py <log>

Refuses to run on the real session bus (it would take the real tray's name). Importing the
module does nothing (since 0.1.12): the service starts only when the file is run.
Model: nfua-clipboard/tests/fake_sni_watcher.py (same code in nfua-shell and the taskbar tests).
"""
import os
import sys
import time

from PyQt6.QtCore import QCoreApplication, QObject, pyqtClassInfo, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtDBus import QDBusAbstractAdaptor, QDBusConnection, QDBusMessage

LOG = None                      # set by main()


@pyqtClassInfo("D-Bus Interface", "org.kde.StatusNotifierWatcher")
class Watcher(QDBusAbstractAdaptor):
    StatusNotifierItemRegistered = pyqtSignal(str)
    StatusNotifierItemUnregistered = pyqtSignal(str)
    StatusNotifierHostRegistered = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self._items = []

    @pyqtSlot(str, QDBusMessage)
    def RegisterStatusNotifierItem(self, service, msg):
        who = msg.service()
        self._items.append(who + service)
        with open(LOG, "a") as f:
            f.write("%.3f %s %s\n" % (time.time(), who, service))
        self.StatusNotifierItemRegistered.emit(who + service)

    @pyqtSlot(str)
    def RegisterStatusNotifierHost(self, service):
        pass

    @pyqtProperty(bool)
    def IsStatusNotifierHostRegistered(self):
        return True

    @pyqtProperty(int)
    def ProtocolVersion(self):
        return 0

    @pyqtProperty("QStringList")
    def RegisteredStatusNotifierItems(self):
        return self._items


def main(argv=None):
    global LOG
    argv = sys.argv if argv is None else argv
    if os.environ.get("XDG_RUNTIME_DIR", "").startswith("/run/user/") or not os.environ.get("DBUS_SESSION_BUS_ADDRESS") \
            or os.environ["DBUS_SESSION_BUS_ADDRESS"].startswith("unix:path=/nonexistent/"):
        sys.exit("fake_sni_watcher: not inside a private test bus: refusing")
    if len(argv) != 2:
        sys.exit("usage: fake_sni_watcher.py <log>")
    LOG = argv[1]
    app = QCoreApplication(argv[:1])
    obj = QObject()
    Watcher(obj)
    bus = QDBusConnection.sessionBus()
    bus.registerObject("/StatusNotifierWatcher", obj, QDBusConnection.RegisterOption.ExportAdaptors)
    if not bus.registerService("org.kde.StatusNotifierWatcher"):
        sys.exit("fake_sni_watcher: name taken")
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
