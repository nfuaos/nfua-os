"""Tile states by event, never by polling (2026-11-15, quick actions at the bottom).

    xfconf      session bus  org.xfce.Xfconf.PropertyChanged(xfwm4, /general/use_compositing)
                -> Compositor tile (the same switch F12 flips)
    network     system bus   org.freedesktop.NetworkManager StateChanged + PropertiesChanged
                -> Network tile
    pipewire    `pactl subscribe` (a child process, ONLY while the panel is open; stopped by its
                own pid through QProcess when the panel closes) -> Microphone tile, volume
                slider, mixer
    bluez       system bus   org.bluez ObjectManager InterfacesAdded / Removed + PropertiesChanged
                -> Bluetooth tile, the Connect pane (adapter on / off, a device connects, its
                battery level); $NFUA_AC_BLUEZ_BUS = a stand-in BlueZ's private bus in tests
    focus       own code: set_dnd, the timer, Inhibit/UnInhibit on our server -> Focus assist

The D-Bus matches cost nothing while nothing changes: the daemon still has 0 idle wake-ups.
Each change is coalesced for 120 ms, then only the affected tiles are read again (in the pool).
Tests: NFUA_AC_NO_DBUS=1 skips the bus matches (they call `changed(...)` themselves);
NFUA_AC_PACTL names a fake `pactl` that prints subscribe lines.
"""

import os

from PyQt6.QtCore import QObject, QProcess, QTimer, pyqtSlot
from PyQt6.QtDBus import QDBusMessage

XFCONF = ("org.xfce.Xfconf", "/org/xfce/Xfconf", "org.xfce.Xfconf", "PropertyChanged")
NM = ("org.freedesktop.NetworkManager", "/org/freedesktop/NetworkManager")


class Events(QObject):
    def __init__(self, daemon):
        super().__init__()
        self.d = daemon
        self.pending = set()
        self.counts = {"xfconf": 0, "network": 0, "pipewire": 0, "focus": 0, "bluez": 0}
        self.bus_ok = {}
        self._timer = QTimer(self, singleShot=True, interval=120, timeout=self._flush)
        self.proc = None
        if os.environ.get("NFUA_AC_NO_DBUS") != "1":
            self._connect_bus()
        self._connect_bluez()

    # ------------------------------------------------------------------ D-Bus matches
    def _connect_bus(self):
        from PyQt6.QtDBus import QDBusConnection
        s = QDBusConnection.sessionBus()
        self.bus_ok["xfconf"] = s.isConnected() and s.connect(
            "", XFCONF[1], XFCONF[2], XFCONF[3], self._xfconf)
        y = QDBusConnection.systemBus()
        ok = y.isConnected()
        self.bus_ok["network"] = ok and y.connect(NM[0], NM[1], NM[0], "StateChanged", self._nm_state)
        if ok:
            y.connect(NM[0], NM[1], "org.freedesktop.DBus.Properties", "PropertiesChanged", self._nm_props)

    def _connect_bluez(self):
        """BlueZ's signals: on the stand-in's private bus when $NFUA_AC_BLUEZ_BUS is set, else on the
        system bus (not in tests: bluetooth.in_test())."""
        from PyQt6.QtDBus import QDBusConnection
        import bluetooth
        addr = os.environ.get(bluetooth.ENV)
        if addr:
            bus = QDBusConnection.connectToBus(addr, "nfua-ac-bluez")
        elif bluetooth.in_test() or os.environ.get("NFUA_AC_NO_DBUS") == "1":
            return
        else:
            bus = QDBusConnection.systemBus()
        self._bluez_bus = bus
        ok = bus.isConnected()
        om = "org.freedesktop.DBus.ObjectManager"
        if ok:
            ok = bus.connect(bluetooth.DEST, "/", om, "InterfacesAdded", self._bluez)
            bus.connect(bluetooth.DEST, "/", om, "InterfacesRemoved", self._bluez)
            bus.connect(bluetooth.DEST, "", "org.freedesktop.DBus.Properties", "PropertiesChanged", self._bluez)
        self.bus_ok["bluez"] = ok

    @pyqtSlot(QDBusMessage)
    def _bluez(self, msg):
        self.changed("bluez", {"bluetooth", "connect_pane"})

    @pyqtSlot(QDBusMessage)
    def _xfconf(self, msg):
        a = msg.arguments()
        if len(a) >= 2 and a[0] == "xfwm4" and a[1] == "/general/use_compositing":
            self.changed("xfconf")

    @pyqtSlot(QDBusMessage)
    def _nm_state(self, msg):
        self.changed("network")

    @pyqtSlot(QDBusMessage)
    def _nm_props(self, msg):
        a = msg.arguments()
        if a and a[0] == "org.freedesktop.NetworkManager":
            self.changed("network")

    # ------------------------------------------------------------------ PipeWire, panel open only
    def panel_open(self, is_open):
        if is_open and self.proc is None:
            p = QProcess(self)
            p.setProgram(os.environ.get("NFUA_AC_PACTL") or "pactl")
            p.setArguments(["subscribe"])
            p.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
            p.readyReadStandardOutput.connect(self._pw_lines)
            p.finished.connect(self._pw_gone)
            self.proc = p
            p.start()
        elif not is_open and self.proc is not None:
            p, self.proc = self.proc, None
            try:
                p.finished.disconnect(self._pw_gone)
            except TypeError:
                pass
            p.kill()                         # our own child, by its pid
            p.waitForFinished(500)
            p.deleteLater()

    def _pw_gone(self, *_a):
        if self.proc is not None:
            self.proc.deleteLater()
        self.proc = None

    def _pw_lines(self):
        if self.proc is None:
            return
        data = bytes(self.proc.readAllStandardOutput()).decode(errors="replace")
        for line in data.splitlines():
            # Event 'change' on source #57 / sink #56 / sink-input #91 / server
            if " on source" in line or " on server" in line:
                self.changed("pipewire", {"mic"})
            if " on sink" in line or " on server" in line:
                self.changed("pipewire", {"volume"})

    # ------------------------------------------------------------------ coalescing
    def changed(self, source, what=None):
        self.counts[source] = self.counts.get(source, 0) + 1
        self.pending |= what or {{"xfconf": "compositor", "network": "network", "focus": "dnd"}.get(source, source)}
        if source == "network":
            self.pending |= {"wifi", "airplane"}
        self._timer.start()

    def _flush(self):
        what, self.pending = self.pending, set()
        if not self.d.panel.isVisible():      # read afresh when it opens anyway
            return
        if "connect_pane" in what:
            self.d.refresh_bt()
        tiles = {w for w in what if w not in ("volume", "connect_pane")}
        if tiles:
            self.d.refresh_tiles(only=tiles, volume=False)
        if "volume" in what:
            self.d.refresh_volume()
            self.d.refresh_mixer()
