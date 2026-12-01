"""NetworkManager over D-Bus (Gio), no Qt. Reads for everybody; writes only past gate.gate().

    c = Client()                       # the system bus (a test's private one when it says so)
    c.running()                        # NM owns its name?
    c.props(path, iface)               # GetAll, unpacked to plain Python
    p = c.profile(conn_path)           # Profile: GetSettings with every value kept as its GLib.Variant
    c.update_profile(p.path, p.changed({...}))      # Update2 to disk (Update on an old NM)
    c.activate(conn, dev) / c.deactivate(active) / c.disconnect(dev) / c.reapply(dev)
    c.checkpoint_create([dev], timeout) / checkpoint_destroy / checkpoint_rollback

Every write is called with interactive authorization: NM asks polkit, polkit asks the user (password dialog of
the desktop's agent) when the rule says so. Errors come out as NMError(kind, message), kind one of
NotRunning, Denied, Refused, Invalid, Failed, Timeout, Bus.
"""
import ipaddress
import socket
import struct
import threading

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from . import consts as K  # noqa: E402
from . import gate  # noqa: E402

READ_TIMEOUT = 5000
WRITE_TIMEOUT = 120000          # a polkit password dialog may take the user a while


class NMError(Exception):
    def __init__(self, kind, message=""):
        Exception.__init__(self, "%s: %s" % (kind, message) if message else kind)
        self.kind, self.message = kind, message or kind


DELETE = object()               # Profile.changed(): remove this key

# D-Bus types of every profile key this program writes (everything else is passed back untouched)
KEY_TYPES = {
    ("connection", "id"): "s", ("connection", "uuid"): "s", ("connection", "type"): "s",
    ("connection", "autoconnect"): "b", ("connection", "interface-name"): "s", ("connection", "metered"): "i",
    ("connection", "lldp"): "i", ("connection", "autoconnect-priority"): "i",
    ("ipv4", "method"): "s", ("ipv4", "address-data"): "aa{sv}", ("ipv4", "gateway"): "s",
    ("ipv4", "dns"): "au", ("ipv4", "dns-data"): "as", ("ipv4", "dns-search"): "as", ("ipv4", "ignore-auto-dns"): "b",
    ("ipv4", "dns-priority"): "i", ("ipv4", "route-metric"): "x", ("ipv4", "may-fail"): "b", ("ipv4", "never-default"): "b",
    ("ipv6", "method"): "s", ("ipv6", "address-data"): "aa{sv}", ("ipv6", "gateway"): "s",
    ("ipv6", "dns"): "aay", ("ipv6", "dns-data"): "as", ("ipv6", "dns-search"): "as", ("ipv6", "ignore-auto-dns"): "b",
    ("ipv6", "dns-priority"): "i", ("ipv6", "route-metric"): "x", ("ipv6", "may-fail"): "b", ("ipv6", "never-default"): "b",
    ("802-3-ethernet", "mtu"): "u", ("802-3-ethernet", "auto-negotiate"): "b", ("802-3-ethernet", "speed"): "u",
    ("802-3-ethernet", "duplex"): "s", ("802-3-ethernet", "wake-on-lan"): "u",
    ("802-3-ethernet", "cloned-mac-address"): "s",
    ("802-11-wireless", "ssid"): "ay", ("802-11-wireless", "mode"): "s", ("802-11-wireless", "hidden"): "b",
    ("802-11-wireless", "mtu"): "u", ("802-11-wireless", "band"): "s", ("802-11-wireless", "channel"): "u",
    ("802-11-wireless", "powersave"): "u",
    ("802-11-wireless-security", "proto"): "as", ("802-11-wireless-security", "pairwise"): "as",
    ("802-11-wireless-security", "group"): "as", ("802-11-wireless-security", "psk-flags"): "u",
    ("802-11-wireless-security", "key-mgmt"): "s", ("802-11-wireless-security", "psk"): "s",
    ("802-11-wireless-security", "wep-key0"): "s", ("802-11-wireless-security", "wep-key-type"): "u",
    ("802-11-wireless-security", "auth-alg"): "s",
    ("vpn", "data"): "a{ss}", ("vpn", "secrets"): "a{ss}", ("vpn", "user-name"): "s", ("vpn", "service-type"): "s",
    ("wireguard", "private-key"): "s", ("wireguard", "private-key-flags"): "u",
    ("wireguard", "ip4-auto-default-route"): "i", ("wireguard", "ip6-auto-default-route"): "i",
    ("user", "data"): "a{ss}",
}
SECRET_KEYS = {("802-11-wireless-security", "psk"), ("802-11-wireless-security", "wep-key0"),
               ("802-11-wireless-security", "leap-password"), ("802-1x", "password"), ("vpn", "secrets"),
               ("wireguard", "private-key")}


def _peers_without_psk(v):
    """wireguard.peers with every preshared-key taken out (a secret inside a list)."""
    rows = []
    for i in range(v.n_children()):
        peer = v.get_child_value(i)
        row = {}
        for j in range(peer.n_children()):
            kv = peer.get_child_value(j)
            k = kv.get_child_value(0).get_string()
            if k != "preshared-key":
                row[k] = kv.get_child_value(1).get_variant()
        rows.append(row)
    return GLib.Variant("aa{sv}", rows)


def ip4_to_u32(text):
    """ipv4.dns travels as uint32 in network byte order (as NM's own 'au' does)."""
    return struct.unpack("=I", socket.inet_aton(str(ipaddress.IPv4Address(text))))[0]


def u32_to_ip4(n):
    return socket.inet_ntoa(struct.pack("=I", int(n) & 0xFFFFFFFF))


def ip6_to_bytes(text):
    return list(ipaddress.IPv6Address(text).packed)


def bytes_to_ip6(b):
    return str(ipaddress.IPv6Address(bytes(bytearray(b))))


def variant(sig, value):
    """A GLib.Variant of signature SIG from plain Python (the shapes this program writes)."""
    if sig == "aa{sv}":
        rows = []
        for row in value:
            out = {}
            for k, v in row.items():
                out[k] = v if isinstance(v, GLib.Variant) else (GLib.Variant("u", v) if k == "prefix" else GLib.Variant("s", str(v)))
            rows.append(out)
        return GLib.Variant("aa{sv}", rows)
    if sig == "ay":
        if isinstance(value, str):
            value = value.encode("utf-8")
        return GLib.Variant("ay", bytes(value))
    if sig == "aay":
        return GLib.Variant("aay", [bytes(bytearray(x)) for x in value])
    return GLib.Variant(sig, value)


def plain(v):
    """Unpack a variant; byte strings (ay) become bytes."""
    if isinstance(v, GLib.Variant):
        if v.get_type_string() == "ay":
            return bytes(v.get_data_as_bytes().get_data() or b"")
        if v.get_type_string() == "aay":
            return [bytes(v.get_child_value(i).get_data_as_bytes().get_data() or b"") for i in range(v.n_children())]
        return v.unpack()
    return v


class Profile:
    """A connection profile as NM gave it: {section: {key: GLib.Variant}} plus its object path."""

    def __init__(self, path, raw):
        self.path, self.raw = path, raw

    @classmethod
    def from_variant(cls, path, v):
        raw = {}
        for i in range(v.n_children()):
            entry = v.get_child_value(i)
            sec = entry.get_child_value(0).get_string()
            inner = entry.get_child_value(1)
            d = {}
            for j in range(inner.n_children()):
                kv = inner.get_child_value(j)
                d[kv.get_child_value(0).get_string()] = kv.get_child_value(1).get_variant()
            raw[sec] = d
        return cls(path, raw)

    @classmethod
    def from_plain(cls, sections, path=None):
        """New profile from {section: {key: plain value}} (KEY_TYPES say the types)."""
        raw = {}
        for sec, keys in sections.items():
            raw[sec] = {}
            for k, val in keys.items():
                raw[sec][k] = val if isinstance(val, GLib.Variant) else variant(KEY_TYPES.get((sec, k), _guess(val)), val)
        return cls(path, raw)

    def get(self, section, key, default=None):
        v = self.raw.get(section, {}).get(key)
        return default if v is None else plain(v)

    def has(self, section, key=None):
        return section in self.raw and (key is None or key in self.raw[section])

    @property
    def id(self):
        return self.get("connection", "id", "")

    @property
    def uuid(self):
        return self.get("connection", "uuid", "")

    @property
    def type(self):
        return self.get("connection", "type", "")

    def changed(self, changes):
        """A NEW raw dict with CHANGES ({section: {key: value | DELETE}}) applied; untouched keys keep their
        variants exactly. Deprecated twins of a written key are dropped (addresses for address-data)."""
        raw = {sec: dict(keys) for sec, keys in self.raw.items()}
        for sec, keys in changes.items():
            d = raw.setdefault(sec, {})
            for k, val in keys.items():
                if val is DELETE:
                    d.pop(k, None)
                    continue
                d[k] = val if isinstance(val, GLib.Variant) else variant(KEY_TYPES.get((sec, k), _guess(val)), val)
                if k == "address-data":
                    d.pop("addresses", None)
        return raw

    def variant(self, raw=None):
        return to_variant(self.raw if raw is None else raw)

    def without_secrets(self):
        raw = {sec: {k: v for k, v in keys.items() if (sec, k) not in SECRET_KEYS} for sec, keys in self.raw.items()}
        if "peers" in raw.get("wireguard", {}):
            raw["wireguard"]["peers"] = _peers_without_psk(raw["wireguard"]["peers"])
        return Profile(self.path, raw)

    def text(self, raw=None):
        """GVariant text (backups, --plan): secrets are replaced by <hidden>."""
        r = self.raw if raw is None else raw
        safe = {sec: {k: (GLib.Variant("s", "<hidden>") if (sec, k) in SECRET_KEYS else v) for k, v in keys.items()}
                for sec, keys in r.items()}
        if "peers" in safe.get("wireguard", {}):
            safe["wireguard"]["peers"] = _peers_without_psk(safe["wireguard"]["peers"])
        return to_variant(safe).print_(True)


def _guess(val):
    if isinstance(val, bool):
        return "b"
    if isinstance(val, int):
        return "i"
    if isinstance(val, (bytes, bytearray)):
        return "ay"
    if isinstance(val, (list, tuple)):
        return "as"
    return "s"


def to_variant(raw):
    return GLib.Variant("a{sa{sv}}", {sec: dict(keys) for sec, keys in raw.items()})


def parse_profile_text(text, path=None):
    return Profile.from_variant(path, GLib.Variant.parse(GLib.VariantType("a{sa{sv}}"), text, None, None))


class Client:
    """NetworkManager on the system bus. Thread-safe (Gio connections are); connects lazily, again after
    NM or the bus went away."""

    def __init__(self, address=None):
        self.address = address
        self._conn = None
        self._lock = threading.Lock()

    # ---- plumbing
    def conn(self):
        with self._lock:
            if self._conn is not None and not self._conn.is_closed():
                return self._conn
            why = gate.real_bus_refused() if not self.address else None
            if why:
                raise NMError("Refused", why)
            try:
                if self.address:
                    self._conn = Gio.DBusConnection.new_for_address_sync(
                        self.address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                        Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
                else:
                    self._conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
                    # Gio's shared bus connection raises SIGTERM in this process when the bus goes away
                    # (exit-on-close): a window must not vanish with the bus; conn() connects again instead
                    self._conn.set_exit_on_close(False)
            except GLib.Error as e:
                raise NMError("Bus", e.message)
            return self._conn

    def running(self):
        try:
            r = self.conn().call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                      "NameHasOwner", GLib.Variant("(s)", (K.BUS,)), GLib.VariantType("(b)"),
                                      Gio.DBusCallFlags.NONE, READ_TIMEOUT, None)
            return bool(r.unpack()[0])
        except NMError:
            raise
        except GLib.Error:
            return False

    def call(self, path, iface, method, args=None, out=None, write=False, timeout=None):
        if write:
            why = gate.gate()
            if why:
                raise NMError("Refused", why)
        c = self.conn()
        flags = Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION if write else Gio.DBusCallFlags.NONE
        try:
            r = c.call_sync(K.BUS, path, iface, method, args, GLib.VariantType(out) if out else None, flags,
                            timeout or (WRITE_TIMEOUT if write else READ_TIMEOUT), None)
        except GLib.Error as e:
            raise _error(e)
        return r

    def call_service(self, bus, path, iface, method, args=None, out=None, write=False, timeout=None):
        """A call to another service on the same system bus (the hardware setup's root helper): the same
        connection and the same gate as NetworkManager's writes. Raises the raw GLib.Error."""
        if write:
            why = gate.gate()
            if why:
                raise NMError("Refused", why)
        flags = Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION if write else Gio.DBusCallFlags.NONE
        return self.conn().call_sync(bus, path, iface, method, args, GLib.VariantType(out) if out else None, flags,
                                     timeout or (WRITE_TIMEOUT if write else READ_TIMEOUT), None)

    def has_service(self, bus):
        """BUS is running or can be started by the bus (its .service file is installed)."""
        for method, args in (("NameHasOwner", GLib.Variant("(s)", (bus,))), ("ListActivatableNames", None)):
            try:
                r = self.conn().call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                          method, args, None, Gio.DBusCallFlags.NONE, READ_TIMEOUT, None).unpack()[0]
            except GLib.Error:
                continue
            if (bus in r) if isinstance(r, (list, tuple)) else r:
                return True
        return False

    def props(self, path, iface):
        if not path or path == K.NO_PATH:
            return {}
        r = self.call(path, K.PROPS, "GetAll", GLib.Variant("(s)", (iface,)), "(a{sv})")
        d = r.get_child_value(0)
        out = {}
        for i in range(d.n_children()):
            kv = d.get_child_value(i)
            out[kv.get_child_value(0).get_string()] = plain(kv.get_child_value(1).get_variant())
        return out

    def prop(self, path, iface, name):
        r = self.call(path, K.PROPS, "Get", GLib.Variant("(ss)", (iface, name)), "(v)")
        return plain(r.get_child_value(0).get_variant())

    def set_prop(self, path, iface, name, value):
        self.call(path, K.PROPS, "Set", GLib.Variant("(ssv)", (iface, name, value)), None, write=True)

    # ---- reads
    def devices(self):
        try:
            return list(self.call(K.ROOT, K.IFACE, "GetAllDevices", None, "(ao)").unpack()[0])
        except NMError as e:
            if e.kind != "Unknown":
                raise
            return list(self.call(K.ROOT, K.IFACE, "GetDevices", None, "(ao)").unpack()[0])

    def profiles(self):
        return list(self.call(K.SETTINGS, K.I_SETTINGS, "ListConnections", None, "(ao)").unpack()[0])

    def profile(self, path):
        r = self.call(path, K.I_CONN, "GetSettings", None, "(a{sa{sv}})")
        return Profile.from_variant(path, r.get_child_value(0))

    def secrets(self, path, setting, interactive=False):
        """GetSecrets of one setting ({section: {key: GLib.Variant}}); NM decides who may read them."""
        r = self.call(path, K.I_CONN, "GetSecrets", GLib.Variant("(s)", (setting,)), "(a{sa{sv}})",
                      write=bool(interactive))
        return Profile.from_variant(path, r.get_child_value(0)).raw

    def profile_by_uuid(self, uuid):
        r = self.call(K.SETTINGS, K.I_SETTINGS, "GetConnectionByUuid", GLib.Variant("(s)", (uuid,)), "(o)")
        return r.unpack()[0]

    def permissions(self):
        return dict(self.call(K.ROOT, K.IFACE, "GetPermissions", None, "(a{ss})").unpack()[0])

    def check_connectivity(self):
        return int(self.call(K.ROOT, K.IFACE, "CheckConnectivity", None, "(u)").unpack()[0])

    # ---- writes (each one past the gate, with interactive authorization)
    def update_profile(self, path, raw, save=True):
        v = to_variant(raw)
        try:
            self.call(path, K.I_CONN, "Update2",
                      GLib.Variant.new_tuple(v, GLib.Variant("u", K.UPDATE2_TO_DISK if save else K.UPDATE2_IN_MEMORY),
                                             GLib.Variant("a{sv}", {})), "(a{sv})", write=True)
        except NMError as e:
            if e.kind != "Unknown":
                raise
            self.call(path, K.I_CONN, "Update" if save else "UpdateUnsaved", GLib.Variant.new_tuple(v), None, write=True)

    def add_profile(self, raw, save=True):
        r = self.call(K.SETTINGS, K.I_SETTINGS, "AddConnection" if save else "AddConnectionUnsaved",
                      GLib.Variant.new_tuple(to_variant(raw)), "(o)", write=True)
        return r.unpack()[0]

    def delete_profile(self, path):
        self.call(path, K.I_CONN, "Delete", None, None, write=True)

    def activate(self, conn_path, dev_path=K.NO_PATH, specific=K.NO_PATH):
        r = self.call(K.ROOT, K.IFACE, "ActivateConnection",
                      GLib.Variant("(ooo)", (conn_path or K.NO_PATH, dev_path or K.NO_PATH, specific or K.NO_PATH)),
                      "(o)", write=True)
        return r.unpack()[0]

    def add_and_activate(self, raw, dev_path, specific=K.NO_PATH):
        r = self.call(K.ROOT, K.IFACE, "AddAndActivateConnection",
                      GLib.Variant.new_tuple(to_variant(raw), GLib.Variant("o", dev_path),
                                             GLib.Variant("o", specific or K.NO_PATH)), "(oo)", write=True)
        return tuple(r.unpack())

    def deactivate(self, active_path):
        self.call(K.ROOT, K.IFACE, "DeactivateConnection", GLib.Variant("(o)", (active_path,)), None, write=True)

    def disconnect(self, dev_path):
        self.call(dev_path, K.I_DEVICE, "Disconnect", None, None, write=True)

    def reapply(self, dev_path):
        self.call(dev_path, K.I_DEVICE, "Reapply",
                  GLib.Variant("(a{sa{sv}}tu)", ({}, 0, 0)), None, write=True)

    def set_autoconnect(self, dev_path, on):
        self.set_prop(dev_path, K.I_DEVICE, "Autoconnect", GLib.Variant("b", bool(on)))

    def set_radio(self, which, on):
        """which: 'WirelessEnabled' or 'WwanEnabled'."""
        if which not in ("WirelessEnabled", "WwanEnabled"):
            raise NMError("Invalid", "no such switch: %s" % which)
        self.set_prop(K.ROOT, K.IFACE, which, GLib.Variant("b", bool(on)))

    def request_scan(self, dev_path):
        self.call(dev_path, K.I_WIRELESS, "RequestScan", GLib.Variant("(a{sv})", ({},)), None, write=True)

    def checkpoint_create(self, devices, timeout, flags=0):
        r = self.call(K.ROOT, K.IFACE, "CheckpointCreate", GLib.Variant("(aouu)", (list(devices), int(timeout), int(flags))),
                      "(o)", write=True)
        return r.unpack()[0]

    def checkpoint_destroy(self, path):
        self.call(K.ROOT, K.IFACE, "CheckpointDestroy", GLib.Variant("(o)", (path,)), None, write=True)

    def checkpoint_rollback(self, path):
        r = self.call(K.ROOT, K.IFACE, "CheckpointRollback", GLib.Variant("(o)", (path,)), "(a{su})", write=True)
        return dict(r.unpack()[0])

    def checkpoint_adjust(self, path, timeout):
        self.call(K.ROOT, K.IFACE, "CheckpointAdjustRollbackTimeout", GLib.Variant("(ou)", (path, int(timeout))),
                  None, write=True)

    # ---- signals (needs a running GLib main context: the Qt loop on Linux is one)
    def watch(self, callback):
        """callback(kind, path) on any NM change: 'props', 'added', 'removed', 'owner'. Returns a stop function."""
        c = self.conn()
        ids = []

        def on_props(_c, sender, path, iface, signal, params):
            callback("props", path)

        def on_dev(_c, sender, path, iface, signal, params):
            callback("added" if signal.endswith("Added") or signal == "NewConnection" else "removed", path)

        def on_owner(_c, sender, path, iface, signal, params):
            if params.unpack()[0] == K.BUS:
                callback("owner", path)

        ids.append(c.signal_subscribe(K.BUS, K.PROPS, "PropertiesChanged", None, None, Gio.DBusSignalFlags.NONE, on_props))
        for sig in ("DeviceAdded", "DeviceRemoved"):
            ids.append(c.signal_subscribe(K.BUS, K.IFACE, sig, K.ROOT, None, Gio.DBusSignalFlags.NONE, on_dev))
        for sig in ("NewConnection", "ConnectionRemoved"):
            ids.append(c.signal_subscribe(K.BUS, K.I_SETTINGS, sig, K.SETTINGS, None, Gio.DBusSignalFlags.NONE, on_dev))
        ids.append(c.signal_subscribe(K.BUS, K.I_DEVICE, "StateChanged", None, None, Gio.DBusSignalFlags.NONE, on_props))
        ids.append(c.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
                                      "/org/freedesktop/DBus", K.BUS, Gio.DBusSignalFlags.NONE, on_owner))

        def stop():
            for i in ids:
                c.signal_unsubscribe(i)
            ids.clear()
        return stop


def _error(e):
    name = Gio.DBusError.get_remote_error(e) or ""
    Gio.DBusError.strip_remote_error(e)
    msg = e.message
    if name in ("org.freedesktop.DBus.Error.ServiceUnknown", "org.freedesktop.DBus.Error.NameHasNoOwner"):
        return NMError("NotRunning", "NetworkManager is not running")
    if name in ("org.freedesktop.DBus.Error.UnknownMethod", "org.freedesktop.DBus.Error.UnknownObject",
                "org.freedesktop.DBus.Error.UnknownInterface", "org.freedesktop.DBus.Error.UnknownProperty"):
        return NMError("Unknown", msg)
    if name == "org.freedesktop.DBus.Error.NoReply" or "Timeout" in name or "TimedOut" in name:
        return NMError("Timeout", msg)
    if "PermissionDenied" in name or name == "org.freedesktop.DBus.Error.AccessDenied" or "NotAuthorized" in name:
        return NMError("Denied", msg)
    if "InvalidProperty" in name or "InvalidArguments" in name or "InvalidSetting" in name or "MissingProperty" in name:
        return NMError("Invalid", msg)
    if name.startswith(K.IFACE):
        return NMError("Failed", msg)
    return NMError("Bus", msg)
