"""Battery: the phone reports its charge; a note when it runs low (once per discharge)."""
from ..proto import names
from ..texts import _
from . import Plugin


class Battery(Plugin):
    incoming = (names.T_BATTERY,)
    outgoing = (names.T_BATTERY_REQUEST,)
    tag = "battery"

    def __init__(self, service):
        super().__init__(service)
        self.warned = set()

    def on_packet(self, dev, pkt, payload):
        charge = pkt.get_int("currentCharge")
        charging = pkt.get_bool("isCharging", False)
        low = pkt.get_int("thresholdEvent", 0) == 1
        if charge is None or not -1 <= charge <= 100:
            return
        st = self.s.state(dev.id)
        st["battery"] = {"charge": charge, "charging": charging, "low": low and not charging}
        self.s.emit("battery", dict(st["battery"], device=dev.id))
        tag = "battery:%s" % dev.id
        if low and not charging and charge >= 0:
            if dev.id not in self.warned and self.s.settings.get("battery_low"):
                self.warned.add(dev.id)
                self.s.notify(tag, self.name(dev), _("%s: battery low") % self.name(dev),
                              _("%d %% left") % charge)
        elif charging or not low:
            if dev.id in self.warned:
                self.warned.discard(dev.id)
                self.s.close(tag)

    def connected(self, dev):
        if self.wants(dev, names.T_BATTERY_REQUEST):
            self.engine.send(dev.id, names.T_BATTERY_REQUEST, {"request": True})

    def unpaired(self, dev_id):
        self.s.state(dev_id).pop("battery", None)
        self.warned.discard(dev_id)
