"""A stand-in org.freedesktop.Notifications server for tests on a private session bus: records
cards, answers Notify / CloseNotification, and can press buttons or dismiss cards (signals from the
name's real owner, as the real server sends them). Runs on the GLib default context."""
import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib   # noqa: E402

PATH, IFACE = "/org/freedesktop/Notifications", "org.freedesktop.Notifications"


class Notifications:
    XML = """<node><interface name="org.freedesktop.Notifications">
      <method name="Notify"><arg type="s"/><arg type="u"/><arg type="s"/><arg type="s"/><arg type="s"/>
        <arg type="as"/><arg type="a{sv}"/><arg type="i"/><arg direction="out" type="u"/></method>
      <method name="CloseNotification"><arg type="u"/></method>
      <method name="GetCapabilities"><arg direction="out" type="as"/></method>
      <method name="GetServerInformation"><arg direction="out" type="s"/><arg direction="out" type="s"/>
        <arg direction="out" type="s"/><arg direction="out" type="s"/></method>
      <signal name="ActionInvoked"><arg type="u"/><arg type="s"/></signal>
      <signal name="NotificationClosed"><arg type="u"/><arg type="u"/></signal>
    </interface></node>"""

    def __init__(self, bus, spin=None):
        self.bus = bus
        self.spin = spin
        self.cards = {}
        self.calls = []
        self.closed = []
        self.n = 0
        node = Gio.DBusNodeInfo.new_for_xml(self.XML)
        bus.register_object("/org/freedesktop/Notifications", node.interfaces[0], self._call, None, None)
        self.owned = False
        Gio.bus_own_name_on_connection(bus, "org.freedesktop.Notifications", Gio.BusNameOwnerFlags.NONE,
                                       lambda *a: setattr(self, "owned", True), None)

    def _call(self, _bus, _sender, _path, _iface, method, params, inv):
        a = params.unpack()
        if method == "Notify":
            app, rep, _icon, summary, body, actions, hints, _to = a
            nid = rep if rep in self.cards else self._new()
            card = {"id": nid, "app": app, "app_icon": _icon, "summary": summary, "body": body,
                    "actions": [actions[i] for i in range(0, len(actions), 2)], "hints": hints}
            self.cards[nid] = card
            self.calls.append(card)
            inv.return_value(GLib.Variant("(u)", (nid,)))
        elif method == "CloseNotification":
            if self.cards.pop(a[0], None) is not None:
                self.closed.append(a[0])
                self.emit("NotificationClosed", "(uu)", (a[0], 3))
            inv.return_value(None)
        elif method == "GetCapabilities":
            inv.return_value(GLib.Variant("(as)", (["actions", "body", "body-markup"],)))
        else:
            inv.return_value(GLib.Variant("(ssss)", ("stand-in", "test", "1", "1.2")))

    def _new(self):
        self.n += 1
        return self.n

    def emit(self, sig, fmt, args, conn=None):
        (conn or self.bus).emit_signal(None, "/org/freedesktop/Notifications", "org.freedesktop.Notifications", sig,
                                  GLib.Variant(fmt, args))

    def find(self, pred):
        hits = [c for c in self.cards.values() if pred(c)]
        return hits[-1] if hits else None

    def wait(self, pred, timeout=5):
        self.spin(lambda: self.find(pred), timeout)
        return self.find(pred)

    def click(self, card, key, conn=None):
        self.emit("ActionInvoked", "(us)", (card["id"], key), conn)

    def click_and_close(self, card, key):
        """As Notification Center does it for a card without the resident hint."""
        self.cards.pop(card["id"], None)
        self.emit("ActionInvoked", "(us)", (card["id"], key))
        self.emit("NotificationClosed", "(uu)", (card["id"], 2))

    def dismiss(self, card):
        self.cards.pop(card["id"], None)
        self.emit("NotificationClosed", "(uu)", (card["id"], 2))
