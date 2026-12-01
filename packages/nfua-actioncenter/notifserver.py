"""The Action Center as the notification server itself (Xfce).

What the daemon uses:
signals received(dict) / closed(owner, id, reason) / ownerChanged(str) / registered(bool),
methods register(), unregister(), invoke_action(), close_notification(), inhibit(),
uninhibit(), inhibited().  `owner` is our own unique bus name, so every entry stays "alive"
(clickable) for as long as this process runs.

Implements org.freedesktop.Notifications 1.2: Notify, CloseNotification, GetCapabilities,
GetServerInformation, signals NotificationClosed and ActionInvoked (+ ActivationToken).
Reasons: 1 expired (only when the app asked for a timeout), 2 dismissed by the user,
3 closed by CloseNotification.  Without a timeout a notification stays in the history.
After an action on a non-resident notification it is closed (2), per the spec.

The name is requested without queueing: if another server (xfce4-notifyd) holds it, we
retry every 2 s for a minute and log it, rather than sitting in the queue unnoticed.
"""

from PyQt6.QtCore import QObject, QTimer, pyqtClassInfo, pyqtSignal, pyqtSlot
from PyQt6.QtDBus import (QDBusAbstractAdaptor, QDBusConnection, QDBusConnectionInterface,
                          QDBusMessage)

SERVICE = "org.freedesktop.Notifications"
PATH = "/org/freedesktop/Notifications"
IFACE = "org.freedesktop.Notifications"
CAPS = ["actions", "body", "body-hyperlinks", "body-markup", "icon-static", "persistence",
        "sound", "inhibitions"]
MAX_TRACKED = 2000                       # live ids kept for replaces/close; oldest dropped


@pyqtClassInfo("D-Bus Interface", IFACE)
@pyqtClassInfo("D-Bus Introspection", """
  <interface name="org.freedesktop.Notifications">
    <method name="Notify">
      <arg direction="in" type="s" name="app_name"/>
      <arg direction="in" type="u" name="replaces_id"/>
      <arg direction="in" type="s" name="app_icon"/>
      <arg direction="in" type="s" name="summary"/>
      <arg direction="in" type="s" name="body"/>
      <arg direction="in" type="as" name="actions"/>
      <arg direction="in" type="a{sv}" name="hints"/>
      <annotation name="org.qtproject.QtDBus.QtTypeName.In6" value="QVariantMap"/>
      <arg direction="in" type="i" name="expire_timeout"/>
      <arg direction="out" type="u" name="id"/>
    </method>
    <method name="CloseNotification"><arg direction="in" type="u" name="id"/></method>
    <method name="GetCapabilities"><arg direction="out" type="as" name="caps"/></method>
    <method name="GetServerInformation">
      <arg direction="out" type="s" name="name"/>
      <arg direction="out" type="s" name="vendor"/>
      <arg direction="out" type="s" name="version"/>
      <arg direction="out" type="s" name="spec_version"/>
    </method>
    <method name="Inhibit">
      <arg direction="in" type="s" name="desktop_entry"/>
      <arg direction="in" type="s" name="reason"/>
      <arg direction="in" type="a{sv}" name="hints"/>
      <annotation name="org.qtproject.QtDBus.QtTypeName.In2" value="QVariantMap"/>
      <arg direction="out" type="u" name="cookie"/>
    </method>
    <method name="UnInhibit"><arg direction="in" type="u" name="cookie"/></method>
    <signal name="NotificationClosed">
      <arg type="u" name="id"/><arg type="u" name="reason"/>
    </signal>
    <signal name="ActionInvoked">
      <arg type="u" name="id"/><arg type="s" name="action_key"/>
    </signal>
    <signal name="ActivationToken">
      <arg type="u" name="id"/><arg type="s" name="activation_token"/>
    </signal>
  </interface>""")
class _ServerAdaptor(QDBusAbstractAdaptor):
    NotificationClosed = pyqtSignal("uint", "uint")
    ActionInvoked = pyqtSignal("uint", str)
    ActivationToken = pyqtSignal("uint", str)

    def __init__(self, parent, server):
        super().__init__(parent)
        self.s = server
        self.setAutoRelaySignals(False)

    @pyqtSlot(str, "uint", str, str, str, "QStringList", "QVariantMap", int, QDBusMessage, result="uint")
    def Notify(self, app, replaces, icon, summary, body, actions, hints, timeout, msg):
        return self.s._notify(msg.service(), app, replaces, icon, summary, body, actions, hints, timeout)

    @pyqtSlot("uint", QDBusMessage)
    def CloseNotification(self, nid, msg):
        self.s._close_by_app(int(nid))

    @pyqtSlot(result="QStringList")
    def GetCapabilities(self):
        return list(CAPS)

    @pyqtSlot(QDBusMessage)
    def GetServerInformation(self, msg):
        msg.setDelayedReply(True)        # four out args: answer by hand, no automatic empty reply
        r = msg.createReply(["NFUA Notification Center", "NFUA OS", "1.0", "1.2"])
        self.s.bus.send(r)

    @pyqtSlot(str, str, "QVariantMap", result="uint")
    def Inhibit(self, desktop_entry, reason, hints):
        return self.s.inhibit(reason)

    @pyqtSlot("uint")
    def UnInhibit(self, cookie):
        self.s.uninhibit(int(cookie))


class Server(QObject):
    received = pyqtSignal(dict)
    closed = pyqtSignal(str, int, int)
    ownerChanged = pyqtSignal(str)
    registered = pyqtSignal(bool)
    inhibitedChanged = pyqtSignal()

    def __init__(self, bus=None, parent=None, log=None):
        super().__init__(parent)
        self.bus = bus or QDBusConnection.sessionBus()
        self.log = log or (lambda m: None)
        self.owner = ""
        self.is_registered = False
        self.notifies = 0
        self.rejected = 0
        self.closes = 0
        self._next = 1
        self._live = {}                  # id -> {"resident": bool, "sender": str}
        self._expiry = {}                # id -> QTimer
        self._cookies = {}
        self._cookie_next = 1
        self._tries = 0
        self._retry = QTimer(self, singleShot=True, interval=2000, timeout=self.register)
        self._obj = QObject(self)
        self._adaptor = _ServerAdaptor(self._obj, self)
        if self.bus.isConnected():
            self.bus.registerObject(PATH, self._obj)

    # ------------------------------------------------------------------ name
    def register(self):
        if not self.bus.isConnected():
            return False
        iface = self.bus.interface()
        r = iface.registerService(SERVICE, QDBusConnectionInterface.ServiceQueueOptions.DontQueueService,
                                  QDBusConnectionInterface.ServiceReplacementOptions.DontAllowReplacement)
        ok = r.isValid() and r.value() == QDBusConnectionInterface.RegisterServiceReply.ServiceRegistered
        if ok:
            self.owner = self.bus.baseService()
            self.is_registered = True
            self._tries = 0
            self.ownerChanged.emit(self.owner)
        else:
            self.is_registered = False
            holder = iface.serviceOwner(SERVICE)
            holder = holder.value() if holder.isValid() else "?"
            self._tries += 1
            if self._tries in (1, 10, 30):
                self.log(f"{SERVICE} is held by {holder}; retrying")
            if self._tries < 30:
                self._retry.start()
        self.registered.emit(ok)
        return ok

    def unregister(self):
        if self.is_registered and self.bus.isConnected():
            self.bus.interface().unregisterService(SERVICE)
        self.is_registered = False

    # ------------------------------------------------------------------ incoming
    def _new_id(self):
        nid = self._next
        self._next = self._next + 1 if self._next < 0xFFFFFFF0 else 1
        return nid

    def _notify(self, sender, app, replaces, icon, summary, body, actions, hints, timeout):
        replaces = int(replaces)
        nid = replaces if replaces and replaces in self._live else self._new_id()
        h = dict(hints)
        self._live[nid] = {"resident": bool(h.get("resident")), "sender": sender}
        while len(self._live) > MAX_TRACKED:
            old = next(iter(self._live))
            self._live.pop(old, None)
            t = self._expiry.pop(old, None)
            if t:
                t.stop()
        self._stop_expiry(nid)
        timeout = int(timeout)
        if timeout > 0:
            t = QTimer(self, singleShot=True, interval=timeout)
            t.timeout.connect(lambda n=nid: self._closed_now(n, 1))
            self._expiry[nid] = t
            t.start()
        self.notifies += 1
        self.received.emit({"nid": nid, "app": app, "replaces": replaces if replaces == nid else 0,
                            "icon": icon, "summary": summary, "body": body, "actions": list(actions),
                            "hints": h, "timeout": timeout, "owner": self.owner})
        return nid

    def _stop_expiry(self, nid):
        t = self._expiry.pop(nid, None)
        if t:
            t.stop()
            t.deleteLater()

    def _closed_now(self, nid, reason):
        """Forget the id, tell the apps (signal) and the daemon (closed)."""
        if nid not in self._live:
            return
        self._live.pop(nid, None)
        self._stop_expiry(nid)
        self.closes += 1
        self._adaptor.NotificationClosed.emit(nid, reason)
        self.closed.emit(self.owner, nid, reason)

    def _close_by_app(self, nid):
        self._closed_now(nid, 3)

    # ------------------------------------------------------------------ from the Action Center
    def invoke_action(self, nid, key="default"):
        nid = int(nid)
        if nid not in self._live:
            return None
        self._adaptor.ActionInvoked.emit(nid, key)
        if not self._live[nid]["resident"]:
            self._closed_now(nid, 2)
        return True

    def close_notification(self, nid):
        """The user dismissed it here (panel X, Clear all, muted source)."""
        self._closed_now(int(nid), 2)
        return True

    # ------------------------------------------------------------------ do not disturb
    def inhibit(self, reason="Focus assist"):
        c = self._cookie_next
        self._cookie_next += 1
        self._cookies[c] = reason
        self.inhibitedChanged.emit()
        return c

    def uninhibit(self, cookie):
        ok = self._cookies.pop(int(cookie), None) is not None
        if ok:
            self.inhibitedChanged.emit()
        return ok

    def inhibited(self):
        return bool(self._cookies)
