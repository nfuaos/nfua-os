"""Ping: a small "hello" from the phone shows as a notification; the window can ping back."""
from ..proto import names
from ..texts import _
from . import Plugin, clean


class Ping(Plugin):
    incoming = (names.T_PING,)
    outgoing = (names.T_PING,)
    tag = "ping"

    def on_packet(self, dev, pkt, payload):
        msg = clean(pkt.get_str("message", ""), 500)
        self.s.notify("ping:%s" % dev.id, self.name(dev), _("Ping from %s") % self.name(dev), msg)
        self.s.emit("ping", {"device": dev.id, "message": msg})
