"""Features on top of the engine. Each plugin names the packet types it takes and sends (they go
into our identity, and the phone loads its matching features from them) and reacts to paired
devices coming and going. Plugins reach the desktop only through the service's adapters
(notifier, clipboard, ringer, opener, launcher), so tests run them with stand-ins."""
import re

_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f‪-‮⁦-⁩]")


def clean(text, limit):
    """Text from the phone for display: no control or direction marks, at most `limit` characters."""
    if not isinstance(text, str):
        return ""
    return _CTRL.sub("", text)[:limit].strip()


class Plugin:
    incoming = ()                 # packet types we handle
    outgoing = ()                 # packet types we may send

    def __init__(self, service):
        self.s = service
        self.engine = service.engine

    def attach(self):
        for t in self.incoming:
            self.engine.add_handler(t, self.on_packet)
        self.engine.outgoing.update(self.outgoing)

    # hooks
    def on_packet(self, dev, pkt, payload):
        pass

    def connected(self, dev):
        """A paired device's link came up."""

    def disconnected(self, dev_id):
        """A paired device's link went down."""

    def unpaired(self, dev_id):
        """A device is not paired any more."""

    def stop(self):
        pass

    # helpers
    def name(self, dev):
        if dev is None:
            return "?"
        if dev.peer is not None:
            return dev.peer.name
        return self.s.engine.store.devices.get(dev.id, {}).get("name", dev.id[:8])

    @staticmethod
    def wants(dev, ptype):
        """Does the device take packets of this type? (its identity's incoming capabilities)"""
        return dev is not None and dev.peer is not None and ptype in dev.peer.incoming

    @staticmethod
    def sends(dev, ptype):
        return dev is not None and dev.peer is not None and ptype in dev.peer.outgoing
