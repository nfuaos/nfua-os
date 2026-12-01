"""Find my phone: ring the phone from here, and ring this PC when the phone looks for it.
A second request stops the ringing, as the phone app does."""
from ..proto import names
from ..texts import _
from . import Plugin


class FindMyPhone(Plugin):
    incoming = (names.T_FINDMYPHONE,)
    outgoing = (names.T_FINDMYPHONE,)
    tag = "find"

    def ring(self, dev_id):
        dev = self.engine._dev(dev_id)
        if not self.wants(dev, names.T_FINDMYPHONE):
            raise ValueError("the phone does not take ring requests (is its find-my-phone feature on?)")
        self.engine.send(dev_id, names.T_FINDMYPHONE, {})

    def on_packet(self, dev, pkt, payload):
        if self.s.ringer.ringing:
            self.stop_ringing()
            return
        self.s.ringer.start(self.s.settings.get("ring_seconds"), on_end=self._ended)
        self.s.notify("find:ring", self.name(dev), _("%s is looking for this PC") % self.name(dev),
                      _("This PC is ringing."), actions=[("stop", _("Stop ringing"))], urgency=2, sound=False)
        self.s.emit("ringing", {"device": dev.id, "ringing": True})

    def stop_ringing(self):
        if self.s.ringer.ringing:
            self.s.ringer.stop()
        self._ended()

    def _ended(self):
        self.s.close("find:ring")
        self.s.emit("ringing", {"ringing": False})

    def on_action(self, tag, key):
        if tag == "find:ring":
            self.stop_ringing()

    def on_closed(self, tag, reason):
        if tag == "find:ring" and reason == 2 and self.s.ringer.ringing:
            self.s.ringer.stop()

    def stop(self):
        if self.s.ringer.ringing:
            self.s.ringer.stop()
