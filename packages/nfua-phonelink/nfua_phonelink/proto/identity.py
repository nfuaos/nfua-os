"""Device identity: our own id and name, and checks of a peer's identity packet."""
import ipaddress
import re
import uuid

from . import names
from .packet import Packet

DEVICE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{32,38}$")
_NAME_BAD = re.compile(r"[\"',;:.!?()\[\]<>\x00-\x1f\x7f​-‏ -‮⁦-⁩]")
NAME_MAX = 32
DEVICE_TYPES = ("desktop", "laptop", "phone", "tablet", "tv")


class BadIdentity(ValueError):
    pass


_DNS_SAFE = re.compile(r"^[A-Za-z0-9-]{1,63}$")


def new_device_id():
    """Our own id: a UUID v4 as 32 hex digits. The protocol allows "_" in ids, but the iOS app sends
    OUR id as the TLS server name (SNI), and GnuTLS refuses a server name that is not a DNS name
    (no "_"): so ours never has one."""
    return uuid.uuid4().hex


def valid_id(s):
    return isinstance(s, str) and bool(DEVICE_ID_RE.match(s))


def dns_safe(s):
    """Can this id be a TLS server name (a DNS label)? Required for OUR id only."""
    return valid_id(s) and bool(_DNS_SAFE.match(s))


def filter_name(s):
    """The protocol's name rule (no "',;:.!?()[]<>, at most 32 characters), plus no control or
    direction-changing characters, so a name can never fake text around it on screen."""
    if not isinstance(s, str):
        return ""
    return " ".join(_NAME_BAD.sub("", s).split())[:NAME_MAX].strip()


def device_type(s):
    if s == "smartphone":
        return "phone"
    return s if s in DEVICE_TYPES else "desktop"


class Me:
    """Our own side: id, shown name, type, capabilities."""

    def __init__(self, device_id, name, incoming=(), outgoing=(), type="desktop"):
        if not valid_id(device_id):
            raise BadIdentity("own device id")
        self.id = device_id
        self.name = filter_name(name) or "NFUA PC"
        self.type = type
        self.incoming = sorted(set(incoming))
        self.outgoing = sorted(set(outgoing))

    def identity(self, **extra):
        body = {"deviceId": self.id, "deviceName": self.name, "deviceType": self.type,
                "protocolVersion": names.PROTOCOL_VERSION,
                "incomingCapabilities": self.incoming, "outgoingCapabilities": self.outgoing}
        body.update(extra)
        return Packet(names.T_IDENTITY, body)

    def udp_identity(self, tcp_port):
        return self.identity(tcpPort=tcp_port)

    def connection_identity(self, target_id, target_protocol):
        # The full identity plus who it is meant for (newer peers check the target fields).
        return self.identity(targetDeviceId=target_id, targetProtocolVersion=target_protocol)


class Peer:
    """What a peer's identity packet says, checked."""

    __slots__ = ("id", "name", "type", "protocol", "incoming", "outgoing", "tcp_port",
                 "target_id", "target_protocol")

    @classmethod
    def from_packet(cls, pkt, need_name=True):
        if pkt.type != names.T_IDENTITY:
            raise BadIdentity("not an identity packet")
        p = cls()
        p.id = pkt.get_str("deviceId")
        if not valid_id(p.id):
            raise BadIdentity("bad device id")
        p.name = filter_name(pkt.get_str("deviceName", ""))
        if need_name and not p.name:
            raise BadIdentity("no device name")
        p.type = device_type(pkt.get_str("deviceType", ""))
        p.protocol = pkt.get_int("protocolVersion", 0)
        p.incoming = sorted(set(pkt.get_list("incomingCapabilities", []) or []))[:500]
        p.outgoing = sorted(set(pkt.get_list("outgoingCapabilities", []) or []))[:500]
        p.tcp_port = pkt.get_int("tcpPort")
        p.target_id = pkt.get_str("targetDeviceId")
        p.target_protocol = pkt.get_int("targetProtocolVersion")
        return p

    def snapshot(self):
        return {"id": self.id, "name": self.name, "type": self.type, "protocol": self.protocol,
                "incoming": self.incoming, "outgoing": self.outgoing}


# The local network: the RFC 1918 private ranges, link-local, IPv6 unique-local and link-local.
# (Python's is_private also counts documentation and other special ranges: not used.)
LAN_NETS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16",
                                                "fc00::/7", "fe80::/10")]


def address_allowed(addr, allow_loopback=False):
    """Only devices on the local network may talk to us."""
    try:
        ip = ipaddress.ip_address(addr.split("%", 1)[0])
    except (ValueError, AttributeError):
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.is_loopback:
        return allow_loopback
    return any(ip in n for n in LAN_NETS if n.version == ip.version)
