"""D-Bus face of the daemon: service io.github.nfuaos.ActionCenter1 (object /io/github/nfuaos/ActionCenter1),
and the old name net.local.ActionCenter (object /ActionCenter) served the same way while callers move.

    properties (PropertiesChanged is emitted, so listeners (the taskbar) follow
    them live without polling):
        Unseen      int   notifications not seen since the panel was last opened
        Total       int   notifications in the history
        FocusAssist bool  our do-not-disturb
        Visible     bool  panel open
        FocusAssistHolds  as  the `who` of every hold (read-only)
    methods: Toggle(), Show(), Hide(),
        HoldFocusAssist(s who) -> u cookie, ReleaseFocusAssist(u cookie)

Focus assist holds (2026-11-19, for Game Mode): while at least one hold exists focus assist is
on (effective = the user's own setting OR any Inhibit OR any hold); the user's own setting is
never changed.  A hold belongs to the caller's unique bus name: only that caller can release it,
and when the caller leaves the bus (quit, crash, kill) its holds go at once
(QDBusServiceWatcher = NameOwnerChanged), so nothing stays on forever.

The taskbar's Notification Center button (nfua-taskbar) shows Unseen as its badge.
"""

from PyQt6.QtCore import QMetaType, QObject, pyqtClassInfo, pyqtProperty, pyqtSlot
from PyQt6.QtDBus import (QDBusAbstractAdaptor, QDBusArgument, QDBusConnection, QDBusMessage,
                          QDBusServiceWatcher)

MAX_HOLDS = 64          # per caller: a runaway client cannot grow the table without bound

# the new names (nfua_common.dbus) and the old ones, served side by side while callers move
# (the taskbar's badge, Game Mode's focus-assist hold): every name, path and interface answers
# the same; property changes are sent on both
NEW_SERVICE = NEW_IFACE = "io.github.nfuaos.ActionCenter1"
NEW_PATH = "/io/github/nfuaos/ActionCenter1"
SERVICE = "net.local.ActionCenter"            # old
PATH = "/ActionCenter"
IFACE = "net.local.ActionCenter"
NAMES = [(NEW_SERVICE, NEW_PATH, NEW_IFACE), (SERVICE, PATH, IFACE)]


class _Adaptor(QDBusAbstractAdaptor):
    def __init__(self, parent, svc):
        super().__init__(parent)
        self.svc = svc

    @pyqtProperty(int)
    def Unseen(self):
        return self.svc.values["Unseen"]

    @pyqtProperty(int)
    def Total(self):
        return self.svc.values["Total"]

    @pyqtProperty(bool)
    def FocusAssist(self):
        return self.svc.values["FocusAssist"]

    @pyqtProperty(bool)
    def Visible(self):
        return self.svc.values["Visible"]

    @pyqtProperty("QStringList")
    def FocusAssistHolds(self):
        return self.svc.hold_names()

    @pyqtSlot(str, QDBusMessage, result="uint")
    def HoldFocusAssist(self, who, msg):
        return self.svc.hold(who, msg.service())

    @pyqtSlot("uint", QDBusMessage)
    def ReleaseFocusAssist(self, cookie, msg):
        self.svc.release(int(cookie), msg.service())

    @pyqtSlot()
    def Toggle(self):
        self.svc.daemon.toggle()

    @pyqtSlot()
    def Show(self):
        self.svc.daemon.show()

    @pyqtSlot()
    def Hide(self):
        self.svc.daemon.panel.dismiss()

    @pyqtSlot(result=bool)
    def ToggleFocusAssist(self):
        return bool(self.svc.daemon.toggle_dnd())

    @pyqtSlot(bool)
    def SetFocusAssist(self, on):
        self.svc.daemon.set_dnd(bool(on))
        self.svc.daemon.refresh_tiles(only={"dnd"}, volume=False)


@pyqtClassInfo("D-Bus Interface", NEW_IFACE)
class _NewAdaptor(_Adaptor):
    pass


@pyqtClassInfo("D-Bus Interface", IFACE)
class _OldAdaptor(_Adaptor):
    pass


class Service:
    def __init__(self, daemon, bus=None):
        self.daemon = daemon
        self.bus = bus or QDBusConnection.sessionBus()
        self.values = {"Unseen": 0, "Total": 0, "FocusAssist": False, "Visible": False}
        self.holds = {}                 # cookie -> (who, unique bus name of the caller)
        self._next = 1
        self.on_holds = None            # callback(was_effective) set by the daemon
        self.watch = QDBusServiceWatcher()
        self.watch.setConnection(self.bus)
        self.watch.setWatchMode(QDBusServiceWatcher.WatchModeFlag.WatchForUnregistration)
        self.watch.serviceUnregistered.connect(self._gone)
        self.objs = []
        ok = self.bus.isConnected()
        for (svc, path, _iface), cls in zip(NAMES, (_NewAdaptor, _OldAdaptor)):
            o = QObject()
            o._adaptor = cls(o, self)
            self.objs.append(o)
            ok = ok and self.bus.registerObject(path, o) and self.bus.registerService(svc)
        self.ok = ok

    # ------------------------------------------------------------------ focus assist holds
    def hold_names(self):
        return [w for _c, (w, _o) in sorted(self.holds.items())]

    def _changed(self, before):
        if self.on_holds:
            self.on_holds(before)
        self._emit({"FocusAssistHolds": QDBusArgument(self.hold_names(), QMetaType.Type.QStringList.value)})

    def hold(self, who, owner):
        who = (str(who) or "unknown").strip()[:64] or "unknown"
        if sum(1 for _w, o in self.holds.values() if o == owner) >= MAX_HOLDS:
            return 0
        before = bool(self.holds)
        c = self._next
        self._next += 1
        self.holds[c] = (who, owner)
        if owner and owner not in self.watch.watchedServices():
            self.watch.addWatchedService(owner)
        self._changed(before)
        return c

    def release(self, cookie, owner):
        """Only the caller that took the hold can release it; unknown cookies are ignored."""
        h = self.holds.get(cookie)
        if not h or h[1] != owner:
            return False
        before = bool(self.holds)
        del self.holds[cookie]
        self._unwatch(owner)
        self._changed(before)
        return True

    def _gone(self, name):
        dead = [c for c, (_w, o) in self.holds.items() if o == name]
        self.watch.removeWatchedService(name)
        if dead:
            before = bool(self.holds)
            for c in dead:
                del self.holds[c]
            self._changed(before)

    def _unwatch(self, owner):
        if owner and not any(o == owner for _w, o in self.holds.values()):
            self.watch.removeWatchedService(owner)

    def update(self, **kw):
        changed = {k: v for k, v in kw.items() if self.values.get(k) != v}
        if not changed:
            return
        self.values.update(changed)
        self._emit(changed)

    def _emit(self, changed):
        if not self.ok:
            return
        for _svc, path, iface in NAMES:
            m = QDBusMessage.createSignal(path, "org.freedesktop.DBus.Properties", "PropertiesChanged")
            m.setArguments([iface, changed, QDBusArgument([], QMetaType.Type.QStringList.value)])
            self.bus.send(m)

    def close(self):
        if self.ok:
            for svc, path, _iface in NAMES:
                self.bus.unregisterService(svc)
                self.bus.unregisterObject(path)
            self.ok = False
