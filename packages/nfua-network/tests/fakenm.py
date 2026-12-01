#!/usr/bin/env python3
# nfua-harness: exempt (a stand-in service started by the tests on their own private bus; writes nothing but its log)
"""Stand-in NetworkManager for the tests, on a PRIVATE bus only (refuses the real system bus).

    fakenm.py BUS-ADDRESS FIXTURE.json

Enough of NetworkManager's real D-Bus API for Network Settings: the root object (devices, active connections,
primary connection, radios, connectivity, checkpoints, Activate / AddAndActivate / Deactivate, CheckpointCreate /
Destroy / Rollback / AdjustRollbackTimeout, GetPermissions), Settings (ListConnections, GetConnectionByUuid,
AddConnection, NewConnection / ConnectionRemoved), Settings.Connection (GetSettings without secrets, Update,
Update2, Delete; secrets kept when an update has none, as NM does), Device (+ Wired, Wireless, Statistics;
Disconnect, Reapply, Autoconnect), AccessPoint, Connection.Active, IP4Config, IP6Config, DHCP4Config, Checkpoint.
Activation walks the real device states in steps of $FAKENM_STEP_MS (default 30 ms). A Wi-Fi key that is not the
fixture's password ends in NEED_AUTH -> FAILED with reason 7 (no secrets), as a real network does.

Test control: object /io/github/nfuaos/test/FakeNM, interface io.github.nfuaos.test.FakeNM1, method Control(s) -> s
with a JSON request: {"op": "state"} (everything, plain), "calls" (the method log, never a secret), "deny"
(["checkpoint", "update", "activate", "radio", "all"]), "add_device" / "remove_device", "carrier", "add_ap" /
"remove_ap", "radio_hw", "set_step", "connectivity" (NM's Internet check: {"value": 1-4}).
"""
import copy
import json
import os
import sys
import time
import uuid as uuidlib
import warnings

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

warnings.filterwarnings("ignore", category=DeprecationWarning)    # register_object with Python callbacks

N = "org.freedesktop.NetworkManager"
R = "/org/freedesktop/NetworkManager"
ERR = "org.freedesktop.NetworkManager."
CTRL_PATH, CTRL_IFACE = "/io/github/nfuaos/test/FakeNM", "io.github.nfuaos.test.FakeNM1"
SECRET = {("802-11-wireless-security", "psk"), ("802-11-wireless-security", "wep-key0"), ("vpn", "secrets"),
          ("wireguard", "private-key")}
TYPES = {"ethernet": 1, "wifi": 2, "bridge": 13, "tun": 16, "loopback": 32, "modem": 8, "wireguard": 29}
PTYPE = {"ethernet": "802-3-ethernet", "wifi": "802-11-wireless", "bridge": "bridge", "loopback": "loopback", "tun": "tun",
         "wireguard": "wireguard"}

XML = """<node>
 <interface name="org.freedesktop.NetworkManager">
  <method name="GetDevices"><arg type="ao" direction="out"/></method>
  <method name="GetAllDevices"><arg type="ao" direction="out"/></method>
  <method name="GetDeviceByIpIface"><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
  <method name="ActivateConnection"><arg type="o" direction="in"/><arg type="o" direction="in"/><arg type="o" direction="in"/><arg type="o" direction="out"/></method>
  <method name="AddAndActivateConnection"><arg type="a{sa{sv}}" direction="in"/><arg type="o" direction="in"/><arg type="o" direction="in"/><arg type="o" direction="out"/><arg type="o" direction="out"/></method>
  <method name="DeactivateConnection"><arg type="o" direction="in"/></method>
  <method name="GetPermissions"><arg type="a{ss}" direction="out"/></method>
  <method name="CheckConnectivity"><arg type="u" direction="out"/></method>
  <method name="CheckpointCreate"><arg type="ao" direction="in"/><arg type="u" direction="in"/><arg type="u" direction="in"/><arg type="o" direction="out"/></method>
  <method name="CheckpointDestroy"><arg type="o" direction="in"/></method>
  <method name="CheckpointRollback"><arg type="o" direction="in"/><arg type="a{su}" direction="out"/></method>
  <method name="CheckpointAdjustRollbackTimeout"><arg type="o" direction="in"/><arg type="u" direction="in"/></method>
  <property name="Devices" type="ao" access="read"/><property name="AllDevices" type="ao" access="read"/>
  <property name="ActiveConnections" type="ao" access="read"/><property name="PrimaryConnection" type="o" access="read"/>
  <property name="PrimaryConnectionType" type="s" access="read"/>
  <property name="State" type="u" access="read"/><property name="Connectivity" type="u" access="read"/>
  <property name="NetworkingEnabled" type="b" access="read"/><property name="Version" type="s" access="read"/>
  <property name="WirelessEnabled" type="b" access="readwrite"/><property name="WirelessHardwareEnabled" type="b" access="read"/>
  <property name="WwanEnabled" type="b" access="readwrite"/><property name="WwanHardwareEnabled" type="b" access="read"/>
  <property name="Checkpoints" type="ao" access="read"/><property name="Metered" type="u" access="read"/>
  <signal name="DeviceAdded"><arg type="o"/></signal><signal name="DeviceRemoved"><arg type="o"/></signal>
  <signal name="StateChanged"><arg type="u"/></signal>
 </interface>
 <interface name="org.freedesktop.NetworkManager.Settings">
  <method name="ListConnections"><arg type="ao" direction="out"/></method>
  <method name="GetConnectionByUuid"><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
  <method name="AddConnection"><arg type="a{sa{sv}}" direction="in"/><arg type="o" direction="out"/></method>
  <method name="AddConnectionUnsaved"><arg type="a{sa{sv}}" direction="in"/><arg type="o" direction="out"/></method>
  <property name="Connections" type="ao" access="read"/><property name="CanModify" type="b" access="read"/>
  <property name="Hostname" type="s" access="read"/>
  <signal name="NewConnection"><arg type="o"/></signal><signal name="ConnectionRemoved"><arg type="o"/></signal>
 </interface>
 <interface name="org.freedesktop.NetworkManager.Settings.Connection">
  <method name="GetSettings"><arg type="a{sa{sv}}" direction="out"/></method>
  <method name="GetSecrets"><arg type="s" direction="in"/><arg type="a{sa{sv}}" direction="out"/></method>
  <method name="Update"><arg type="a{sa{sv}}" direction="in"/></method>
  <method name="UpdateUnsaved"><arg type="a{sa{sv}}" direction="in"/></method>
  <method name="Update2"><arg type="a{sa{sv}}" direction="in"/><arg type="u" direction="in"/><arg type="a{sv}" direction="in"/><arg type="a{sv}" direction="out"/></method>
  <method name="Delete"/>
  <property name="Unsaved" type="b" access="read"/><property name="Flags" type="u" access="read"/>
  <property name="Filename" type="s" access="read"/>
  <signal name="Updated"/><signal name="Removed"/>
 </interface>
 <interface name="org.freedesktop.NetworkManager.Device">
  <method name="Disconnect"/>
  <method name="Reapply"><arg type="a{sa{sv}}" direction="in"/><arg type="t" direction="in"/><arg type="u" direction="in"/></method>
  <property name="Interface" type="s" access="read"/><property name="IpInterface" type="s" access="read"/>
  <property name="DeviceType" type="u" access="read"/><property name="Driver" type="s" access="read"/>
  <property name="HwAddress" type="s" access="read"/><property name="State" type="u" access="read"/>
  <property name="StateReason" type="(uu)" access="read"/><property name="Managed" type="b" access="read"/>
  <property name="Autoconnect" type="b" access="readwrite"/><property name="Real" type="b" access="read"/>
  <property name="Mtu" type="u" access="read"/><property name="Metered" type="u" access="read"/>
  <property name="ActiveConnection" type="o" access="read"/><property name="AvailableConnections" type="ao" access="read"/>
  <property name="Ip4Config" type="o" access="read"/><property name="Ip6Config" type="o" access="read"/>
  <property name="Dhcp4Config" type="o" access="read"/><property name="Dhcp6Config" type="o" access="read"/>
  <property name="Ip4Connectivity" type="u" access="read"/><property name="Ip6Connectivity" type="u" access="read"/>
  <property name="FirmwareMissing" type="b" access="read"/>
  <signal name="StateChanged"><arg type="u"/><arg type="u"/><arg type="u"/></signal>
 </interface>
 <interface name="org.freedesktop.NetworkManager.Device.Wired">
  <property name="Speed" type="u" access="read"/><property name="Carrier" type="b" access="read"/>
  <property name="HwAddress" type="s" access="read"/><property name="PermHwAddress" type="s" access="read"/>
 </interface>
 <interface name="org.freedesktop.NetworkManager.Device.Wireless">
  <method name="RequestScan"><arg type="a{sv}" direction="in"/></method>
  <method name="GetAllAccessPoints"><arg type="ao" direction="out"/></method>
  <property name="AccessPoints" type="ao" access="read"/><property name="ActiveAccessPoint" type="o" access="read"/>
  <property name="Bitrate" type="u" access="read"/><property name="LastScan" type="x" access="read"/>
  <property name="HwAddress" type="s" access="read"/>
  <property name="WirelessCapabilities" type="u" access="read"/><property name="Mode" type="u" access="read"/>
  <signal name="AccessPointAdded"><arg type="o"/></signal><signal name="AccessPointRemoved"><arg type="o"/></signal>
 </interface>
 <interface name="org.freedesktop.NetworkManager.AccessPoint">
  <property name="Ssid" type="ay" access="read"/><property name="Strength" type="y" access="read"/>
  <property name="Flags" type="u" access="read"/><property name="WpaFlags" type="u" access="read"/>
  <property name="RsnFlags" type="u" access="read"/><property name="Frequency" type="u" access="read"/>
  <property name="HwAddress" type="s" access="read"/><property name="MaxBitrate" type="u" access="read"/>
  <property name="Mode" type="u" access="read"/>
 </interface>
 <interface name="org.freedesktop.NetworkManager.Connection.Active">
  <property name="Connection" type="o" access="read"/><property name="Id" type="s" access="read"/>
  <property name="Uuid" type="s" access="read"/><property name="Type" type="s" access="read"/>
  <property name="State" type="u" access="read"/><property name="Default" type="b" access="read"/>
  <property name="Default6" type="b" access="read"/><property name="Vpn" type="b" access="read"/>
  <property name="Devices" type="ao" access="read"/><property name="SpecificObject" type="o" access="read"/>
  <signal name="StateChanged"><arg type="u"/><arg type="u"/></signal>
 </interface>
 <interface name="org.freedesktop.NetworkManager.IP4Config">
  <property name="AddressData" type="aa{sv}" access="read"/><property name="Gateway" type="s" access="read"/>
  <property name="NameserverData" type="aa{sv}" access="read"/><property name="Domains" type="as" access="read"/>
  <property name="Searches" type="as" access="read"/>
 </interface>
 <interface name="org.freedesktop.NetworkManager.IP6Config">
  <property name="AddressData" type="aa{sv}" access="read"/><property name="Gateway" type="s" access="read"/>
  <property name="Nameservers" type="aay" access="read"/><property name="Domains" type="as" access="read"/>
  <property name="Searches" type="as" access="read"/>
 </interface>
 <interface name="org.freedesktop.NetworkManager.DHCP4Config">
  <property name="Options" type="a{sv}" access="read"/>
 </interface>
 <interface name="org.freedesktop.NetworkManager.Checkpoint">
  <property name="Devices" type="ao" access="read"/><property name="Created" type="x" access="read"/>
  <property name="RollbackTimeout" type="u" access="read"/>
 </interface>
 <interface name="org.freedesktop.NetworkManager.AgentManager">
  <method name="Register"><arg type="s" direction="in"/></method>
  <method name="RegisterWithCapabilities"><arg type="s" direction="in"/><arg type="u" direction="in"/></method>
  <method name="Unregister"/>
 </interface>
 <interface name="io.github.nfuaos.test.FakeNM1">
  <method name="Control"><arg type="s" direction="in"/><arg type="s" direction="out"/></method>
 </interface>
</node>"""


def V(sig, val):
    return GLib.Variant(sig, val)


class Fake:
    def __init__(self, conn, fixture):
        self.conn = conn
        self.node = Gio.DBusNodeInfo.new_for_xml(XML)
        self.ifs = {i.name: i for i in self.node.interfaces}
        self.regs = {}                      # path -> [registration ids]
        self.n = {"dev": 0, "con": 0, "ac": 0, "ip4": 0, "ip6": 0, "dhcp4": 0, "ap": 0, "cp": 0}
        self.devices, self.profiles, self.actives, self.aps, self.ipcfg, self.checkpoints = {}, {}, {}, {}, {}, {}
        self.deny = set(fixture.get("deny", []))
        self.step = int(os.environ.get("FAKENM_STEP_MS", "30"))
        self.calls = []
        self.root = {"wireless": True, "wireless_hw": fixture.get("wireless_hw", True), "wwan": True, "wwan_hw": False,
                     "connectivity": fixture.get("connectivity", 4)}
        self.leases = fixture.get("leases", {})
        self.register(R, [N])
        self.register(R + "/Settings", [N + ".Settings"])
        self.register(R + "/AgentManager", [N + ".AgentManager"])
        self.agents = []          # [{"sender", "id", "caps"}] (NM asks the newest one)
        self.register(CTRL_PATH, [CTRL_IFACE])
        for p in fixture.get("profiles", []):
            self.add_profile(self.raw_from_json(p), emit=False)
        for d in fixture.get("devices", []):
            self.add_device(d, emit=False)
        for d in fixture.get("devices", []):
            if d.get("active"):
                prof = self.profile_by_id(d["active"])
                if prof:
                    dp = self.dev_by_iface(d["iface"])
                    ap = next((a for a in self.devices[dp]["aps"] if self.aps[a]["ssid"] == d.get("active_ssid")), None)
                    self.activate(prof, dp, ap=ap, instant=True)      # active_ssid: the Wi-Fi network in use

    # ---------------------------------------------------------------- registration and properties
    def register(self, path, ifaces):
        ids = []
        for i in ifaces:
            ids.append(self.conn.register_object(path, self.ifs[i], self.on_call, self.on_get, None))
        self.regs[path] = ids

    def unregister(self, path):
        for i in self.regs.pop(path, []):
            self.conn.unregister_object(i)

    def emit(self, path, iface, signal, params=None):
        self.conn.emit_signal(None, path, iface, signal, params)

    def changed(self, path, iface, names):
        vals = {}
        for n in names:
            v = self.prop(path, iface, n)
            if v is not None:
                vals[n] = v
        self.emit(path, "org.freedesktop.DBus.Properties", "PropertiesChanged", V("(sa{sv}as)", (iface, vals, [])))

    def on_get(self, conn, sender, path, iface, name):
        v = self.prop(path, iface, name)
        return v

    def prop(self, path, iface, name):
        try:
            return self._prop(path, iface, name)
        except (KeyError, IndexError):
            return None

    def _prop(self, path, iface, name):
        if path == R:
            r = self.root
            primary = self.primary()
            return {
                "Devices": lambda: V("ao", [p for p, d in self.devices.items() if d["real"]]),
                "AllDevices": lambda: V("ao", list(self.devices)),
                "ActiveConnections": lambda: V("ao", list(self.actives)),
                "PrimaryConnection": lambda: V("o", primary or "/"),
                "PrimaryConnectionType": lambda: V("s", self.actives[primary]["type"] if primary else ""),
                "State": lambda: V("u", 70 if primary and r["connectivity"] == 4 else 60 if primary else 20),
                "Connectivity": lambda: V("u", r["connectivity"] if primary else 1),
                "NetworkingEnabled": lambda: V("b", True), "Version": lambda: V("s", "1.54.0-standin"),
                "WirelessEnabled": lambda: V("b", r["wireless"]), "WirelessHardwareEnabled": lambda: V("b", r["wireless_hw"]),
                "WwanEnabled": lambda: V("b", r["wwan"]), "WwanHardwareEnabled": lambda: V("b", r["wwan_hw"]),
                "Checkpoints": lambda: V("ao", list(self.checkpoints)), "Metered": lambda: V("u", 4),
            }[name]()
        if path == R + "/Settings":
            return {"Connections": lambda: V("ao", list(self.profiles)), "CanModify": lambda: V("b", True),
                    "Hostname": lambda: V("s", "standin")}[name]()
        if path in self.profiles:
            p = self.profiles[path]
            return {"Unsaved": V("b", p["unsaved"]), "Flags": V("u", 0),
                    "Filename": V("s", "" if p["unsaved"] else "/etc/standin/%s.nmconnection" % path.rsplit("/", 1)[1])}[name]
        if path in self.devices:
            d = self.devices[path]
            if iface == N + ".Device":
                ac = d["active"]
                a = self.actives.get(ac) if ac else None
                return {
                    "Interface": V("s", d["iface"]), "IpInterface": V("s", d["iface"] if d["state"] >= 70 else ""),
                    "DeviceType": V("u", TYPES.get(d["kind"], 14)), "Driver": V("s", d.get("driver", "standin")),
                    "HwAddress": V("s", d["hw"]), "State": V("u", d["state"]), "StateReason": V("(uu)", (d["state"], d["reason"])),
                    "Managed": V("b", d["managed"]), "Autoconnect": V("b", d["autoconnect"]), "Real": V("b", d["real"]),
                    "Mtu": V("u", d.get("mtu", 1500)), "Metered": V("u", 4),
                    "ActiveConnection": V("o", ac or "/"), "AvailableConnections": V("ao", self.available(path)),
                    "Ip4Config": V("o", a["ip4"] if a and a.get("ip4") else "/"),
                    "Ip6Config": V("o", a["ip6"] if a and a.get("ip6") else "/"),
                    "Dhcp4Config": V("o", a["dhcp4"] if a and a.get("dhcp4") else "/"), "Dhcp6Config": V("o", "/"),
                    "Ip4Connectivity": V("u", (self.root["connectivity"] if a and a.get("default") else 3) if d["state"] == 100 else 1),
                    "Ip6Connectivity": V("u", 1), "FirmwareMissing": V("b", False),
                }[name]
            if iface == N + ".Device.Wired":
                return {"Speed": V("u", d.get("speed", 0) if d["carrier"] else 0), "Carrier": V("b", d["carrier"]),
                        "HwAddress": V("s", d["hw"]), "PermHwAddress": V("s", d["hw"])}[name]
            if iface == N + ".Device.Wireless":
                return {"AccessPoints": V("ao", [a for a in d.get("aps", []) if a in self.aps]),
                        "ActiveAccessPoint": V("o", d.get("active_ap") or "/"),
                        "Bitrate": V("u", 866000 if d["state"] == 100 else 0), "LastScan": V("x", int(time.monotonic() * 1000)),
                        "HwAddress": V("s", d["hw"]), "WirelessCapabilities": V("u", d.get("caps", 0x7ff)),
                        "Mode": V("u", 3 if (d["active"] and self.actives.get(d["active"], {}).get("ap_mode")) else 2)}[name]
        if path in self.aps:
            a = self.aps[path]
            return {"Ssid": GLib.Variant("ay", a["ssid"].encode("utf-8") if not a.get("hidden") else b""),
                    "Strength": V("y", a["strength"]), "Flags": V("u", a["flags"]), "WpaFlags": V("u", a["wpa"]),
                    "RsnFlags": V("u", a["rsn"]), "Frequency": V("u", a["freq"]), "HwAddress": V("s", a["bssid"]),
                    "MaxBitrate": V("u", 866000), "Mode": V("u", 2)}[name]
        if path in self.actives:
            a = self.actives[path]
            return {"Connection": V("o", a["conn"]), "Id": V("s", self.pget(a["conn"], "connection", "id", "")),
                    "Uuid": V("s", self.pget(a["conn"], "connection", "uuid", "")), "Type": V("s", a["type"]),
                    "State": V("u", a["state"]), "Default": V("b", bool(a.get("default"))), "Default6": V("b", False),
                    "Vpn": V("b", bool(a.get("vpn"))), "Devices": V("ao", [a["dev"]]), "SpecificObject": V("o", a.get("ap") or "/")}[name]
        if path in self.ipcfg:
            c = self.ipcfg[path]
            if c["fam"] == 4:
                return {"AddressData": V("aa{sv}", [{"address": V("s", x), "prefix": V("u", p)} for x, p in c["addresses"]]),
                        "Gateway": V("s", c["gateway"]), "Domains": V("as", c.get("domains", [])),
                        "Searches": V("as", c.get("searches", [])),
                        "NameserverData": V("aa{sv}", [{"address": V("s", x)} for x in c["dns"]])}[name]
            if c["fam"] == 6:
                import ipaddress
                return {"AddressData": V("aa{sv}", [{"address": V("s", x), "prefix": V("u", p)} for x, p in c["addresses"]]),
                        "Gateway": V("s", c["gateway"]), "Domains": V("as", []), "Searches": V("as", c.get("searches", [])),
                        "Nameservers": GLib.Variant("aay", [ipaddress.IPv6Address(x).packed for x in c["dns"]])}[name]
            if c["fam"] == "dhcp4":
                return {"Options": V("a{sv}", {k: V("s", str(v)) for k, v in c["options"].items()})}[name]
        if path in self.checkpoints:
            c = self.checkpoints[path]
            return {"Devices": V("ao", c["devices"]), "Created": V("x", c["created"]),
                    "RollbackTimeout": V("u", c["timeout"])}[name]
        raise KeyError(name)

    # ---------------------------------------------------------------- helpers
    def log(self, text):
        self.calls.append(text)
        f = os.environ.get("FAKENM_LOG")
        if f:
            with open(f, "a") as fh:
                fh.write(text + "\n")

    def pget(self, path, sec, key, default=None):
        p = self.profiles.get(path)
        if not p:
            return default
        v = p["raw"].get(sec, {}).get(key)
        if v is None:
            return default
        if v.get_type_string() == "ay":
            return bytes(v.get_data_as_bytes().get_data() or b"")
        return v.unpack()

    def raw_from_json(self, p):
        import ipaddress
        sec = {"connection": {"id": V("s", p["id"]), "uuid": V("s", p.get("uuid") or str(uuidlib.uuid4())),
                              "type": V("s", PTYPE.get(p["kind"], p["kind"])), "autoconnect": V("b", p.get("autoconnect", True))}}
        if p.get("interface"):
            sec["connection"]["interface-name"] = V("s", p["interface"])
        if p["kind"] == "ethernet":
            sec["802-3-ethernet"] = {"auto-negotiate": V("b", False), "wake-on-lan": V("u", 64)}
        if p["kind"] == "wifi":
            sec["802-11-wireless"] = {"ssid": GLib.Variant("ay", p["ssid"].encode()), "mode": V("s", "infrastructure")}
            if p.get("powersave") is not None:
                sec["802-11-wireless"]["powersave"] = V("u", p["powersave"])
            if p.get("psk"):
                sec["802-11-wireless-security"] = {"key-mgmt": V("s", "wpa-psk"), "psk": V("s", p["psk"])}
        v4 = p.get("ipv4", {"method": "auto"})
        sec["ipv4"] = {"method": V("s", v4["method"]), "address-data": V("aa{sv}", [
            {"address": V("s", a.split("/")[0]), "prefix": V("u", int(a.split("/")[1]))} for a in v4.get("addresses", [])]),
            "dns": V("au", [int.from_bytes(ipaddress.IPv4Address(x).packed, sys.byteorder) for x in v4.get("dns", [])]),
            "dns-search": V("as", v4.get("search", []))}
        if v4.get("gateway"):
            sec["ipv4"]["gateway"] = V("s", v4["gateway"])
        sec["ipv6"] = {"method": V("s", p.get("ipv6", {}).get("method", "auto")), "address-data": V("aa{sv}", [])}
        sec["proxy"] = {}
        return sec

    def profile_by_id(self, name):
        return next((p for p in self.profiles if self.pget(p, "connection", "id") == name), None)

    def dev_by_iface(self, iface):
        return next((p for p, d in self.devices.items() if d["iface"] == iface), None)

    def available(self, dev_path):
        d = self.devices[dev_path]
        out = []
        for p in self.profiles:
            t = self.pget(p, "connection", "type")
            ifn = self.pget(p, "connection", "interface-name")
            if t == PTYPE.get(d["kind"]) and (not ifn or ifn == d["iface"]):
                if d["kind"] == "wifi":
                    ssid = self.pget(p, "802-11-wireless", "ssid", b"").decode("utf-8", "replace")
                    if not any(self.aps[a]["ssid"] == ssid for a in d.get("aps", []) if a in self.aps):
                        continue
                if d["kind"] == "ethernet" and not d["carrier"]:
                    continue
                out.append(p)
        return out

    def primary(self):
        best = None
        for p, a in self.actives.items():
            if a["state"] == 2 and a.get("default"):
                best = best or p
        return best

    def snapshot_raw(self, path):
        return {s: dict(k) for s, k in self.profiles[path]["raw"].items()}

    # ---------------------------------------------------------------- objects
    def add_profile(self, raw, unsaved=False, emit=True):
        self.n["con"] += 1
        path = "%s/Settings/%d" % (R, self.n["con"])
        self.profiles[path] = {"raw": raw, "unsaved": unsaved}
        self.register(path, [N + ".Settings.Connection"])
        if emit:
            self.emit(R + "/Settings", N + ".Settings", "NewConnection", V("(o)", (path,)))
            self.changed(R + "/Settings", N + ".Settings", ["Connections"])
            for d in self.devices:
                self.changed(d, N + ".Device", ["AvailableConnections"])
        return path

    def remove_profile(self, path):
        for ac, a in list(self.actives.items()):
            if a["conn"] == path:
                self.deactivate(ac, reason=38, instant=True)
        self.profiles.pop(path)
        self.emit(path, N + ".Settings.Connection", "Removed")
        self.unregister(path)
        self.emit(R + "/Settings", N + ".Settings", "ConnectionRemoved", V("(o)", (path,)))
        self.changed(R + "/Settings", N + ".Settings", ["Connections"])

    def add_device(self, d, emit=True):
        self.n["dev"] += 1
        path = "%s/Devices/%d" % (R, self.n["dev"])
        dev = {"iface": d["iface"], "kind": d["kind"], "hw": d.get("hw", "02:00:00:00:00:%02x" % self.n["dev"]),
               "driver": d.get("driver", "standin"), "speed": d.get("speed", 0), "carrier": d.get("carrier", True),
               "managed": d.get("managed", True), "autoconnect": d.get("autoconnect", True), "real": True,
               "state": 30, "reason": 0, "active": None, "aps": [], "active_ap": None, "mtu": d.get("mtu", 1500),
               "caps": d.get("caps", 0x7ff)}
        if not dev["managed"]:
            dev["state"] = 10
        elif d["kind"] == "ethernet" and not dev["carrier"]:
            dev["state"] = 20
        elif d["kind"] == "wifi" and not self.root["wireless"]:
            dev["state"] = 20
        self.devices[path] = dev
        ifaces = [N + ".Device"] + ([N + ".Device.Wired"] if d["kind"] == "ethernet" else []) + (
            [N + ".Device.Wireless"] if d["kind"] == "wifi" else [])
        self.register(path, ifaces)
        for ap in d.get("aps", []):
            self.add_ap(path, ap, emit=False)
        if emit:
            self.emit(R, N, "DeviceAdded", V("(o)", (path,)))
            self.changed(R, N, ["Devices", "AllDevices"])
        return path

    def remove_device(self, path):
        d = self.devices[path]
        if d["active"]:
            self.deactivate(d["active"], reason=36, instant=True)
        for ap in list(d.get("aps", [])):
            self.aps.pop(ap, None)
            self.unregister(ap)
        self.devices.pop(path)
        self.unregister(path)
        self.emit(R, N, "DeviceRemoved", V("(o)", (path,)))
        self.changed(R, N, ["Devices", "AllDevices"])

    def add_ap(self, dev_path, ap, emit=True):
        self.n["ap"] += 1
        path = "%s/AccessPoint/%d" % (R, self.n["ap"])
        sec = ap.get("security", "open")
        flags, wpa, rsn = 0, 0, 0
        if sec == "wpa-psk":
            flags, rsn = 1, 0x100 | 0x88
        elif sec == "sae":
            flags, rsn = 1, 0x400 | 0x88
        elif sec == "wep":
            flags = 1
        elif sec == "wpa-eap":
            flags, rsn = 1, 0x200
        self.aps[path] = {"ssid": ap["ssid"], "strength": ap.get("strength", 50), "flags": flags, "wpa": wpa, "rsn": rsn,
                          "freq": ap.get("freq", 2437), "bssid": ap.get("bssid", "02:aa:00:00:00:%02x" % self.n["ap"]),
                          "password": ap.get("password", ""), "hidden": ap.get("hidden", False), "security": sec}
        self.register(path, [N + ".AccessPoint"])
        self.devices[dev_path]["aps"].append(path)
        if emit:
            self.emit(dev_path, N + ".Device.Wireless", "AccessPointAdded", V("(o)", (path,)))
            self.changed(dev_path, N + ".Device.Wireless", ["AccessPoints"])
        return path

    def set_dev_state(self, path, state, reason=0):
        d = self.devices.get(path)
        if not d:
            return
        old = d["state"]
        d["state"], d["reason"] = state, reason
        self.emit(path, N + ".Device", "StateChanged", V("(uuu)", (state, old, reason)))
        self.changed(path, N + ".Device", ["State", "StateReason", "ActiveConnection", "Ip4Config", "Ip6Config",
                                           "Dhcp4Config", "IpInterface", "Ip4Connectivity"])

    def ip_config(self, prof, dev_path):
        """IP4/IP6/DHCP4 objects for a profile on a device (static from the profile, else the fixture's lease)."""
        import ipaddress
        d = self.devices[dev_path]
        m4 = self.pget(prof, "ipv4", "method", "auto")
        lease = self.leases.get(d["iface"], {})
        dns_static = []
        for n in self.pget(prof, "ipv4", "dns", []) or []:
            dns_static.append(str(ipaddress.IPv4Address(int(n).to_bytes(4, sys.byteorder))))
        ignore = self.pget(prof, "ipv4", "ignore-auto-dns", False)
        out = {}
        if m4 == "manual":
            addrs = [(a["address"], int(a["prefix"])) for a in self.pget(prof, "ipv4", "address-data", [])]
            gw = self.pget(prof, "ipv4", "gateway", "") or ""
            dns = dns_static
            dhcp = None
        elif m4 == "disabled":
            addrs, gw, dns, dhcp = [], "", [], None
        elif m4 == "shared":                       # NetworkManager's own default for sharing
            addrs, gw, dns, dhcp = [("10.42.0.1", 24)], "", [], None
        elif m4 == "loopback" or d["kind"] == "loopback":
            addrs, gw, dns, dhcp = [("127.0.0.1", 8)], "", [], None
        else:
            addrs = [(lease["address"], int(lease.get("prefix", 24)))] if lease.get("address") else []
            addrs += [(a["address"], int(a["prefix"])) for a in self.pget(prof, "ipv4", "address-data", [])]
            gw = lease.get("gateway", "")
            dns = dns_static if ignore else dns_static + list(lease.get("dns", []))
            dhcp = {"ip_address": lease.get("address", ""), "subnet_mask": str(ipaddress.IPv4Network("0.0.0.0/%d" % int(lease.get("prefix", 24))).netmask),
                    "routers": gw, "domain_name_servers": " ".join(lease.get("dns", [])), "dhcp_lease_time": "86400",
                    "expiry": str(int(time.time()) + 86400), "dhcp_server_identifier": gw,
                    "domain_name": lease.get("domain", "")} if lease.get("address") else None
        self.n["ip4"] += 1
        p4 = "%s/IP4Config/%d" % (R, self.n["ip4"])
        self.ipcfg[p4] = {"fam": 4, "addresses": addrs, "gateway": gw, "dns": dns,
                          "searches": list(self.pget(prof, "ipv4", "dns-search", []) or [])}
        self.register(p4, [N + ".IP4Config"])
        out["ip4"] = p4
        m6 = self.pget(prof, "ipv6", "method", "auto")
        self.n["ip6"] += 1
        p6 = "%s/IP6Config/%d" % (R, self.n["ip6"])
        a6 = [("fe80::%x:ff:fe00:%x" % (self.n["dev"], self.n["ip6"]), 64)] if m6 not in ("disabled", "ignore") else []
        if m6 == "manual":
            a6 = [(a["address"], int(a["prefix"])) for a in self.pget(prof, "ipv6", "address-data", [])] + a6
        elif m6 == "auto" and lease.get("address6"):
            a6 = [(lease["address6"], 64)] + a6
        self.ipcfg[p6] = {"fam": 6, "addresses": a6, "gateway": self.pget(prof, "ipv6", "gateway", "") or "", "dns": []}
        self.register(p6, [N + ".IP6Config"])
        out["ip6"] = p6
        if dhcp:
            self.n["dhcp4"] += 1
            pd = "%s/DHCP4Config/%d" % (R, self.n["dhcp4"])
            self.ipcfg[pd] = {"fam": "dhcp4", "options": dhcp}
            self.register(pd, [N + ".DHCP4Config"])
            out["dhcp4"] = pd
        out["default"] = bool(gw)
        return out

    def drop_ip(self, a):
        for k in ("ip4", "ip6", "dhcp4"):
            if a.get(k):
                self.ipcfg.pop(a[k], None)
                self.unregister(a[k])
                a[k] = None

    # ---------------------------------------------------------------- activation
    def activate(self, prof, dev_path, ap=None, instant=False, key_ok=True, hold=False):
        d = self.devices[dev_path]
        if d["active"]:
            self.deactivate(d["active"], reason=0, instant=True)
        self.n["ac"] += 1
        ac = "%s/ActiveConnection/%d" % (R, self.n["ac"])
        self.actives[ac] = {"conn": prof, "dev": dev_path, "state": 1, "type": self.pget(prof, "connection", "type"),
                            "ap": ap}
        self.register(ac, [N + ".Connection.Active"])
        d["active"] = ac
        d["autoconnect"] = True
        self.changed(R, N, ["ActiveConnections"])

        def finish():
            a = self.actives.get(ac)
            if not a:
                return
            if not key_ok:
                self.set_dev_state(dev_path, 60, 7)
                self.later(lambda: self.fail(ac, 7))
                return
            a.update(self.ip_config(prof, dev_path))
            if a.get("default") and any(o.get("default") and o is not a for o in self.actives.values()):
                a["default"] = False
            a["state"] = 2
            if ap:
                d["active_ap"] = ap
                self.changed(dev_path, N + ".Device.Wireless", ["ActiveAccessPoint", "Bitrate"])
            self.set_dev_state(dev_path, 100)
            self.emit(ac, N + ".Connection.Active", "StateChanged", V("(uu)", (2, 0)))
            self.changed(ac, N + ".Connection.Active", ["State", "Default"])
            self.changed(R, N, ["PrimaryConnection", "State", "Connectivity", "PrimaryConnectionType"])

        if hold:                    # waiting for a secret agent: NEED_AUTH until release(ac, ok)
            self.actives[ac]["finish"] = finish
            self.set_dev_state(dev_path, 40)
            self.later(lambda: self.set_dev_state(dev_path, 60) if ac in self.actives else None)
            return ac
        if instant:
            finish()
        else:
            self.set_dev_state(dev_path, 40)
            self.later(lambda: self.set_dev_state(dev_path, 50) if ac in self.actives else None)
            self.later(lambda: self.set_dev_state(dev_path, 70) if (ac in self.actives and key_ok) else None, 2)
            self.later(finish, 3)
        return ac

    # ---------------------------------------------------------------- secret agents
    AGENT_FLAGS_KEYS = {"802-11-wireless-security": (("psk", "psk-flags"), ("wep-key0", "wep-key-flags"))}

    def agent_owned(self, raw):
        """[(setting, key)] of secrets in RAW whose flags leave them to agents (agent-owned or not saved)."""
        out = []
        for sec, pairs in self.AGENT_FLAGS_KEYS.items():
            for key, fkey in pairs:
                f = raw.get(sec, {}).get(fkey)
                if f is not None and f.unpack() & 0x3:
                    out.append((sec, key))
        data = raw.get("vpn", {}).get("data")
        if data is not None:
            d = data.unpack()
            for k, v in d.items():
                if k.endswith("-flags") and str(v).isdigit() and int(v) & 0x3:
                    out.append(("vpn", k[:-6]))
        return out

    def strip_agent_secrets(self, raw):
        for sec, key in self.agent_owned(raw):
            if sec == "vpn" and "secrets" in raw.get("vpn", {}):
                s2 = {k: v for k, v in raw["vpn"]["secrets"].unpack().items() if k != key}
                raw["vpn"]["secrets"] = V("a{ss}", s2)
            else:
                raw.get(sec, {}).pop(key, None)
        return raw

    def to_agent(self, method, raw, path, setting=None, hints=(), flags=0, done=None):
        if not self.agents:
            if done:
                done(None, "no agent")
            return False
        ag = self.agents[-1]
        if method == "GetSecrets":
            args = GLib.Variant.new_tuple(GLib.Variant("a{sa{sv}}", raw), V("o", path), V("s", setting),
                                          V("as", list(hints)), V("u", flags))
            out = GLib.VariantType("(a{sa{sv}})")
        else:
            args, out = GLib.Variant.new_tuple(GLib.Variant("a{sa{sv}}", raw), V("o", path)), None
        self.log("agent %s %s%s" % (method, self.pget(path, "connection", "id") or path.rsplit("/", 1)[-1],
                                    (" " + setting + " flags=%d" % flags) if setting else ""))

        def cb(conn, res):
            try:
                r = conn.call_finish(res)
                if done:
                    done(r, None)
            except GLib.Error as e:
                name = Gio.DBusError.get_remote_error(e) or e.message
                self.log("agent %s error %s" % (method, name.rsplit(".", 1)[-1]))
                if done:
                    done(None, name)
        self.conn.call(ag["sender"], "/org/freedesktop/NetworkManager/SecretAgent",
                       "org.freedesktop.NetworkManager.SecretAgent", method, args, out, Gio.DBusCallFlags.NONE, 120000,
                       None, cb)
        return True

    def secretless(self, path):
        return {s2: {k: v for k, v in keys.items() if (s2, k) not in SECRET} for s2, keys in self.profiles[path]["raw"].items()}

    def ask_and_activate(self, prof, dev, ap, setting, check, tries=3):
        """Activation that needs an agent's secret: GetSecrets, check it, REQUEST_NEW on a wrong one."""
        ac = self.activate(prof, dev, ap=ap, hold=True)

        def ask(flags):
            def done(r, err):
                if ac not in self.actives:
                    return
                if err or r is None:
                    self.fail(ac, 7)
                    return
                got = r.get_child_value(0).unpack()
                if check(got):
                    self.actives[ac]["finish"]()
                elif flags & 0x2 and ask.left <= 0:
                    self.fail(ac, 7)
                else:
                    ask.left -= 1
                    ask(0x1 | 0x2)
            self.to_agent("GetSecrets", self.secretless(prof), prof, setting, [], flags, done)
        ask.left = tries - 1
        ask(0x1)
        return ac

    def activate_vpn(self, prof, inv):
        base = self.primary()
        if not base:
            return inv.return_dbus_error(ERR + "ConnectionNotAvailable", "A VPN needs a working network connection first")
        data = self.pget(prof, "vpn", "data", {}) or {}
        secrets = self.pget(prof, "vpn", "secrets", {}) or {}
        ok = not (data.get("connection-type", "").startswith("password")) or bool(secrets.get("password"))
        if not ok and self.agents and int(data.get("password-flags", "0") or 0) & 0x3:
            return self.vpn_via_agent(prof, inv)
        self.n["ac"] += 1
        ac = "%s/ActiveConnection/%d" % (R, self.n["ac"])
        self.actives[ac] = {"conn": prof, "dev": self.actives[base]["dev"], "state": 1, "type": "vpn", "vpn": True}
        self.register(ac, [N + ".Connection.Active"])
        self.changed(R, N, ["ActiveConnections"])

        def finish():
            a = self.actives.get(ac)
            if not a:
                return
            if not ok:
                self.log("vpn-no-secrets %s" % self.pget(prof, "connection", "id"))
                a["state"] = 4
                self.emit(ac, N + ".Connection.Active", "StateChanged", V("(uu)", (4, 9)))
                self.deactivate(ac, instant=True)
                return
            a["state"] = 2
            self.emit(ac, N + ".Connection.Active", "StateChanged", V("(uu)", (2, 0)))
            self.changed(ac, N + ".Connection.Active", ["State"])
        self.later(finish, 3)
        return inv.return_value(V("(o)", (ac,)))

    def vpn_via_agent(self, prof, inv):
        base = self.primary()
        self.n["ac"] += 1
        ac = "%s/ActiveConnection/%d" % (R, self.n["ac"])
        self.actives[ac] = {"conn": prof, "dev": self.actives[base]["dev"], "state": 1, "type": "vpn", "vpn": True}
        self.register(ac, [N + ".Connection.Active"])
        self.changed(R, N, ["ActiveConnections"])

        def done(r, err):
            a = self.actives.get(ac)
            if not a:
                return
            pw = r.get_child_value(0).unpack().get("vpn", {}).get("secrets", {}).get("password") if r is not None else None
            if err or not pw:
                self.log("vpn-no-secrets %s" % self.pget(prof, "connection", "id"))
                self.deactivate(ac, instant=True)
                return
            a["state"] = 2
            self.emit(ac, N + ".Connection.Active", "StateChanged", V("(uu)", (2, 0)))
            self.changed(ac, N + ".Connection.Active", ["State"])
        self.to_agent("GetSecrets", self.secretless(prof), prof, "vpn", ["password"], 0x1, done)
        return inv.return_value(V("(o)", (ac,)))

    def fail(self, ac, reason):
        a = self.actives.get(ac)
        if not a:
            return
        dev_path = a["dev"]
        self.set_dev_state(dev_path, 120, reason)
        self.deactivate(ac, reason=reason, instant=True, end_state=30)

    def deactivate(self, ac, reason=39, instant=False, end_state=30):
        a = self.actives.get(ac)
        if not a:
            return
        dev_path = a["dev"]
        d = self.devices.get(dev_path)

        if a.get("vpn"):
            self.actives.pop(ac, None)
            self.unregister(ac)
            self.changed(R, N, ["ActiveConnections"])
            return

        def finish():
            self.drop_ip(a)
            self.actives.pop(ac, None)
            self.unregister(ac)
            if d is not None and d["kind"] == "wireguard":         # a software device goes with its connection
                d["active"] = None
                self.remove_device(dev_path)
                self.changed(R, N, ["ActiveConnections", "PrimaryConnection", "State"])
                return
            if d is not None:
                d["active"] = None
                d["active_ap"] = None
                st = end_state
                if d["kind"] == "ethernet" and not d["carrier"]:
                    st = 20
                self.set_dev_state(dev_path, st, reason)
                if d["kind"] == "wifi":
                    self.changed(dev_path, N + ".Device.Wireless", ["ActiveAccessPoint", "Bitrate"])
            self.changed(R, N, ["ActiveConnections", "PrimaryConnection", "State", "Connectivity", "PrimaryConnectionType"])

        if instant:
            finish()
        else:
            a["state"] = 3
            if d is not None:
                self.set_dev_state(dev_path, 110, reason)
            self.later(finish)

    def later(self, fn, steps=1):
        def run():
            fn()
            return False
        GLib.timeout_add(self.step * steps, run)

    def pick_device(self, prof):
        t = self.pget(prof, "connection", "type")
        ifn = self.pget(prof, "connection", "interface-name")
        for p, d in self.devices.items():
            if PTYPE.get(d["kind"]) == t and (not ifn or ifn == d["iface"]) and d["managed"]:
                return p
        return None

    def wifi_key_ok(self, prof, ap_path):
        ap = self.aps.get(ap_path) if ap_path else None
        if ap is None:
            return True
        if ap["security"] in ("open",):
            return True
        return (self.pget(prof, "802-11-wireless-security", "psk", "") or self.pget(prof, "802-11-wireless-security", "wep-key0", "")) == ap["password"]

    def find_ap(self, dev_path, prof):
        ssid = (self.pget(prof, "802-11-wireless", "ssid", b"") or b"").decode("utf-8", "replace")
        best = None
        for a in self.devices[dev_path].get("aps", []):
            ap = self.aps.get(a)
            if ap and ap["ssid"] == ssid and (not ap["hidden"] or self.pget(prof, "802-11-wireless", "hidden", False)):
                if best is None or ap["strength"] > self.aps[best]["strength"]:
                    best = a
        return best

    # ---------------------------------------------------------------- checkpoints
    def cp_take(self, devices):
        snap = {"profiles": {p: copy.copy(self.snapshot_raw(p)) for p in self.profiles}, "devices": {}}
        for dp in devices:
            d = self.devices[dp]
            a = self.actives.get(d["active"]) if d["active"] else None
            snap["devices"][dp] = {"profile": a["conn"] if a else None, "autoconnect": d["autoconnect"],
                                   "ap": a.get("ap") if a else None}
        return snap

    def cp_rollback(self, path):
        cp = self.checkpoints.pop(path)
        if cp.get("timer"):
            GLib.source_remove(cp["timer"])
        self.unregister(path)
        snap = cp["snap"]
        # as NetworkManager: the profiles of the checkpoint's devices come back (a deleted one is added again,
        # with a new object path); with DELETE_NEW_CONNECTIONS the profiles made since are deleted
        if cp.get("flags", 0) & 0x2:
            for p in list(self.profiles):
                if p not in snap["profiles"]:
                    self.remove_profile(p)
        readded = {}
        dev_profiles = {st["profile"] for st in snap["devices"].values() if st["profile"]}
        for p, raw in snap["profiles"].items():
            if p in self.profiles:
                self.profiles[p]["raw"] = raw
                self.emit(p, N + ".Settings.Connection", "Updated")
            elif p in dev_profiles:
                readded[p] = self.add_profile(raw)
        result = {}
        for dp, st in snap["devices"].items():
            d = self.devices.get(dp)
            if d is None:
                continue
            if d["active"]:
                self.deactivate(d["active"], reason=0, instant=True)
            d["autoconnect"] = st["autoconnect"]
            prof = readded.get(st["profile"], st["profile"])
            if prof and prof in self.profiles and (self.devices[dp]["kind"] != "ethernet" or self.devices[dp]["carrier"]):
                self.activate(prof, dp, ap=st.get("ap"), instant=True)
            self.changed(dp, N + ".Device", ["Autoconnect"])
            result[dp] = 0
        self.changed(R, N, ["Checkpoints"])
        self.log("rollback %s" % path.rsplit("/", 1)[1])
        return result

    def cp_timeout(self, path):
        if path in self.checkpoints:
            self.checkpoints[path]["timer"] = None
            self.log("rollback-timeout %s" % path.rsplit("/", 1)[1])
            self.cp_rollback(path)
        return False

    # ---------------------------------------------------------------- method calls
    def denied(self, inv, what):
        if what in self.deny or "all" in self.deny:
            inv.return_dbus_error(ERR + "PermissionDenied", "Not authorized to %s (stand-in polkit said no)." % what)
            self.log("denied %s" % what)
            return True
        return False

    def on_call(self, conn, sender, path, iface, method, params, inv):
        try:
            self._call(path, iface, method, params, inv, sender)
        except Exception as e:      # a stand-in bug must answer, not hang the test
            import traceback
            traceback.print_exc()
            inv.return_dbus_error(ERR + "Failed", "stand-in error: %r" % e)

    def _call(self, path, iface, method, params, inv, sender=None):
        if iface == "org.freedesktop.DBus.Properties" and method == "Set":
            pif, name, val = params.unpack()
            self.log("Set %s %s=%r" % (path.rsplit("/", 1)[-1], name, val))
            if self.denied(inv, "radio" if path == R else "device"):
                return
            if path == R and name == "WirelessEnabled":
                self.root["wireless"] = bool(val)
                for dp, d in self.devices.items():
                    if d["kind"] == "wifi":
                        if not val and d["active"]:
                            self.deactivate(d["active"], reason=0, instant=True)
                        self.set_dev_state(dp, 30 if val else 20)
                self.changed(R, N, ["WirelessEnabled"])
            elif path == R and name == "WwanEnabled":
                self.root["wwan"] = bool(val)
                self.changed(R, N, ["WwanEnabled"])
            elif path in self.devices and name == "Autoconnect":
                self.devices[path]["autoconnect"] = bool(val)
                self.changed(path, N + ".Device", ["Autoconnect"])
            else:
                inv.return_dbus_error("org.freedesktop.DBus.Error.PropertyReadOnly", name)
                return
            inv.return_value(None)
            return
        if iface == CTRL_IFACE:
            inv.return_value(V("(s)", (json.dumps(self.control(json.loads(params.unpack()[0]))),)))
            return
        args = params.unpack() if params is not None else ()
        secretless = method not in ("Update", "Update2", "UpdateUnsaved", "AddConnection", "AddAndActivateConnection",
                                    "AddConnectionUnsaved")
        self.log("%s %s%s" % (method, path.rsplit("/", 1)[-1] if path != R else "nm",
                              (" " + json.dumps(args, default=str)) if secretless and args else ""))
        if path == R + "/AgentManager":
            if method in ("Register", "RegisterWithCapabilities"):
                if self.denied(inv, "agent"):
                    return
                self.agents = [a for a in self.agents if a["sender"] != sender]
                self.agents.append({"sender": sender, "id": args[0], "caps": args[1] if len(args) > 1 else 0})
                return inv.return_value(None)
            if method == "Unregister":
                self.agents = [a for a in self.agents if a["sender"] != sender]
                return inv.return_value(None)
        if path == R:
            return self.root_call(method, params, args, inv)
        if path == R + "/Settings":
            if method == "ListConnections":
                return inv.return_value(V("(ao)", (list(self.profiles),)))
            if method == "GetConnectionByUuid":
                p = next((p for p in self.profiles if self.pget(p, "connection", "uuid") == args[0]), None)
                if not p:
                    return inv.return_dbus_error(ERR + "Settings.InvalidConnection", "No connection with the UUID was found.")
                return inv.return_value(V("(o)", (p,)))
            if method in ("AddConnection", "AddConnectionUnsaved"):
                if self.denied(inv, "update"):
                    return
                raw = self.unpack_raw(params.get_child_value(0))
                bad = self.validate(raw)
                if bad:
                    return inv.return_dbus_error(ERR + "Settings.InvalidProperty", bad)
                full = {k: dict(v) for k, v in raw.items()}
                path = self.add_profile(self.strip_agent_secrets(raw), unsaved=method.endswith("Unsaved"))
                if self.agent_owned(full):
                    self.to_agent("SaveSecrets", full, path)
                return inv.return_value(V("(o)", (path,)))
        if path in self.profiles:
            if method == "GetSettings":
                raw = {s: {k: v for k, v in keys.items() if (s, k) not in SECRET} for s, keys in self.profiles[path]["raw"].items()}
                if "peers" in raw.get("wireguard", {}):
                    peers = [{k: v for k, v in p.items() if k != "preshared-key"} for p in
                             [dict((kv.get_child_value(0).get_string(), kv.get_child_value(1).get_variant())
                                   for kv in (pe.get_child_value(j) for j in range(pe.n_children())))
                              for pe in (raw["wireguard"]["peers"].get_child_value(i)
                                         for i in range(raw["wireguard"]["peers"].n_children()))]]
                    raw["wireguard"]["peers"] = GLib.Variant("aa{sv}", peers)
                return inv.return_value(GLib.Variant.new_tuple(GLib.Variant("a{sa{sv}}", raw)))
            if method == "GetSecrets":
                if self.denied(inv, "secrets"):
                    return
                sec = args[0]
                raw = {s2: {k: v for k, v in keys.items() if (s2, k) in SECRET} for s2, keys in self.profiles[path]["raw"].items()
                       if (not sec or s2 == sec)}
                raw = {k: v for k, v in raw.items() if v}
                ao = [s2 for s2, _k in self.agent_owned(self.profiles[path]["raw"]) if (not sec or s2 == sec)]
                if ao and self.agents:
                    def got(r, err):
                        if r is not None and err is None:
                            ag_sec = self.unpack_raw(r.get_child_value(0))
                            for s2, keys in ag_sec.items():
                                if not sec or s2 == sec:
                                    raw.setdefault(s2, {}).update(keys)
                        inv.return_value(GLib.Variant.new_tuple(GLib.Variant("a{sa{sv}}", {k: v for k, v in raw.items() if v})))
                    self.to_agent("GetSecrets", self.secretless(path), path, sec or ao[0], [], 0, got)
                    return
                return inv.return_value(GLib.Variant.new_tuple(GLib.Variant("a{sa{sv}}", raw)))
            if method in ("Update", "Update2", "UpdateUnsaved"):
                if self.denied(inv, "update"):
                    return
                new = self.unpack_raw(params.get_child_value(0))
                bad = self.validate(new)
                if bad:
                    return inv.return_dbus_error(ERR + "Settings.InvalidProperty", bad)
                old = self.profiles[path]["raw"]
                ao = self.agent_owned(new)
                vpn_sec = new.get("vpn", {}).get("secrets")
                vpn_sec_keys = vpn_sec.unpack() if vpn_sec is not None else {}
                has_ao = any((s2 == "vpn" and k in vpn_sec_keys) or (s2 != "vpn" and k in new.get(s2, {})) for s2, k in ao)
                if ao and has_ao:
                    self.to_agent("SaveSecrets", {k: dict(v) for k, v in new.items()}, path)
                    self.strip_agent_secrets(new)
                if not any((s, k) in SECRET for s, keys in new.items() for k in keys):
                    for s, k in SECRET:            # NM keeps the stored secrets when an update has none
                        if k in old.get(s, {}) and s in new:
                            new[s][k] = old[s][k]
                self.profiles[path]["raw"] = new
                self.profiles[path]["unsaved"] = method == "UpdateUnsaved" or (method == "Update2" and not (args[1] & 1))
                self.emit(path, N + ".Settings.Connection", "Updated")
                self.changed(path, N + ".Settings.Connection", ["Unsaved"])
                for ac, a in self.actives.items():
                    if a["conn"] == path:
                        self.changed(ac, N + ".Connection.Active", ["Id"])
                return inv.return_value(V("(a{sv})", ({},)) if method == "Update2" else None)
            if method == "Delete":
                if self.denied(inv, "update"):
                    return
                if self.agent_owned(self.profiles[path]["raw"]):
                    self.to_agent("DeleteSecrets", self.secretless(path), path)
                self.remove_profile(path)
                return inv.return_value(None)
        if path in self.devices:
            d = self.devices[path]
            if method == "Disconnect":
                if self.denied(inv, "activate"):
                    return
                if not d["active"]:
                    return inv.return_dbus_error(ERR + "Device.NotActive", "This device is not active")
                d["autoconnect"] = False         # as NM: no automatic connection until the user acts
                self.changed(path, N + ".Device", ["Autoconnect"])
                self.deactivate(d["active"], reason=39)
                return inv.return_value(None)
            if method == "Reapply":
                if self.denied(inv, "activate"):
                    return
                a = self.actives.get(d["active"]) if d["active"] else None
                if not a or a["state"] != 2:
                    return inv.return_dbus_error(ERR + "Device.NotActive", "Device is not activated")
                self.drop_ip(a)
                a.update(self.ip_config(a["conn"], path))
                self.changed(path, N + ".Device", ["Ip4Config", "Ip6Config", "Dhcp4Config"])
                self.changed(R, N, ["PrimaryConnection"])
                return inv.return_value(None)
            if method == "RequestScan":
                if self.denied(inv, "scan"):
                    return
                if d["state"] < 30:
                    return inv.return_dbus_error(ERR + "Device.NotAllowed", "Scanning not allowed while unavailable")
                self.changed(path, N + ".Device.Wireless", ["LastScan", "AccessPoints"])
                return inv.return_value(None)
            if method == "GetAllAccessPoints":
                return inv.return_value(V("(ao)", (list(d.get("aps", [])),)))
        inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", "stand-in: no %s.%s on %s" % (iface, method, path))

    def unpack_raw(self, v):
        raw = {}
        for i in range(v.n_children()):
            e = v.get_child_value(i)
            sec = e.get_child_value(0).get_string()
            inner = e.get_child_value(1)
            raw[sec] = {}
            for j in range(inner.n_children()):
                kv = inner.get_child_value(j)
                raw[sec][kv.get_child_value(0).get_string()] = kv.get_child_value(1).get_variant()
        return raw

    def validate(self, raw):
        c = raw.get("connection", {})
        ps = raw.get("802-11-wireless", {}).get("powersave")
        if ps is not None:              # as NetworkManager: uint32, one of default / ignore / disable / enable
            if ps.get_type_string() != "u":
                return "802-11-wireless.powersave: can't set property of type 'u' from value of type '%s'" % ps.get_type_string()
            if ps.unpack() > 3:
                return "802-11-wireless.powersave: invalid value"
        if "id" in c and not c["id"].unpack():
            return "connection.id: property is missing"
        for fam in ("ipv4", "ipv6"):
            s = raw.get(fam, {})
            m = s.get("method").unpack() if s.get("method") else "auto"
            ad = s.get("address-data").unpack() if s.get("address-data") else []
            if m == "manual" and not ad:
                return "%s.addresses: this property cannot be empty for 'method=manual'" % fam
            if m in ("disabled", "ignore") and ad:
                return "%s.addresses: this property is not allowed for 'method=%s'" % (fam, m)
        return None

    def root_call(self, method, params, args, inv):
        if method in ("GetDevices", "GetAllDevices"):
            return inv.return_value(V("(ao)", ([p for p, d in self.devices.items() if d["real"] or method == "GetAllDevices"],)))
        if method == "GetDeviceByIpIface":
            p = self.dev_by_iface(args[0])
            if not p:
                return inv.return_dbus_error(ERR + "UnknownDevice", "No device found for the requested iface.")
            return inv.return_value(V("(o)", (p,)))
        if method == "GetPermissions":
            perms = {"org.freedesktop.NetworkManager.%s" % k: ("no" if k in self.deny else "yes") for k in
                     ("network-control", "settings.modify.system", "enable-disable-wifi", "wifi.scan")}
            perms["org.freedesktop.NetworkManager.checkpoint-rollback"] = "no" if "checkpoint" in self.deny else "auth"
            return inv.return_value(V("(a{ss})", (perms,)))
        if method == "CheckConnectivity":
            return inv.return_value(V("(u)", (self.root["connectivity"] if self.primary() else 1,)))
        if method == "ActivateConnection":
            if self.denied(inv, "activate"):
                return
            prof, dev, spec = args
            if prof == "/" and dev != "/":
                cands = self.available(dev)
                prof = cands[0] if cands else "/"
            if prof not in self.profiles:
                return inv.return_dbus_error(ERR + "UnknownConnection", "Connection not found")
            ptype = self.pget(prof, "connection", "type")
            if ptype == "vpn":
                return self.activate_vpn(prof, inv)
            if ptype == "wireguard" and not (dev in self.devices):
                ifn = self.pget(prof, "connection", "interface-name") or "wg0"
                dev = self.dev_by_iface(ifn) or self.add_device({"iface": ifn, "kind": "wireguard", "carrier": True})
            dev = dev if dev in self.devices else self.pick_device(prof)
            if not dev:
                return inv.return_dbus_error(ERR + "UnknownDevice", "No suitable device found for this connection")
            d = self.devices[dev]
            if d["kind"] == "ethernet" and not d["carrier"]:
                return inv.return_dbus_error(ERR + "ConnectionNotAvailable",
                                             "Connection is not available on device %s because device has no carrier" % d["iface"])
            if d["kind"] == "wifi" and not self.root["wireless"]:
                return inv.return_dbus_error(ERR + "ConnectionNotAvailable", "Wi-Fi is turned off")
            if d["kind"] == "wifi" and self.pget(prof, "802-11-wireless", "mode") == "ap":
                if not d.get("caps", 0x7ff) & 0x40:
                    return inv.return_dbus_error(ERR + "ConnectionNotAvailable", "Device does not support Access Point mode")
                ac = self.activate(prof, dev, key_ok=True)
                self.actives[ac]["ap_mode"] = True
                self.log("hotspot on %s" % d["iface"])
                return inv.return_value(V("(o)", (ac,)))
            ap = spec if spec in self.aps else (self.find_ap(dev, prof) if d["kind"] == "wifi" else None)
            if d["kind"] == "wifi" and not ap:
                return inv.return_dbus_error(ERR + "ConnectionNotAvailable", "The network was not found")
            if d["kind"] == "wifi" and self.agent_owned(self.profiles[prof]["raw"]):
                want = self.aps[ap]["password"]
                return inv.return_value(V("(o)", (self.ask_and_activate(
                    prof, dev, ap, "802-11-wireless-security",
                    lambda got: got.get("802-11-wireless-security", {}).get("psk") == want),)))
            ok = self.wifi_key_ok(prof, ap) if d["kind"] == "wifi" else True
            return inv.return_value(V("(o)", (self.activate(prof, dev, ap=ap, key_ok=ok),)))
        if method == "AddAndActivateConnection":
            if self.denied(inv, "activate"):
                return
            raw = self.unpack_raw(params.get_child_value(0))
            dev, spec = args[1], args[2]
            if dev not in self.devices:
                return inv.return_dbus_error(ERR + "UnknownDevice", "Device not found")
            raw.setdefault("connection", {}).setdefault("uuid", V("s", str(uuidlib.uuid4())))
            bad = self.validate(raw)
            if bad:
                return inv.return_dbus_error(ERR + "Settings.InvalidProperty", bad)
            prof = self.add_profile(raw)
            d = self.devices[dev]
            ap = spec if spec in self.aps else (self.find_ap(dev, prof) if d["kind"] == "wifi" else None)
            if d["kind"] == "wifi" and not ap:
                self.remove_profile(prof)
                return inv.return_dbus_error(ERR + "ConnectionNotAvailable", "The network was not found")
            ok = self.wifi_key_ok(prof, ap) if d["kind"] == "wifi" else True
            return inv.return_value(V("(oo)", (prof, self.activate(prof, dev, ap=ap, key_ok=ok))))
        if method == "DeactivateConnection":
            if self.denied(inv, "activate"):
                return
            if args[0] not in self.actives:
                return inv.return_dbus_error(ERR + "ConnectionNotActive", "The connection was not active.")
            self.deactivate(args[0])
            return inv.return_value(None)
        if method == "CheckpointCreate":
            if self.denied(inv, "checkpoint"):
                return
            devs, timeout, flags = args
            devs = list(devs) or list(self.devices)
            for dp in devs:
                if dp not in self.devices:
                    return inv.return_dbus_error(ERR + "UnknownDevice", "device %s does not exist" % dp)
                if not flags & 0x8 and any(dp in c["devices"] for c in self.checkpoints.values()):
                    return inv.return_dbus_error(ERR + "InvalidArguments", "a checkpoint for device already exists")
            self.n["cp"] += 1
            path = "%s/Checkpoint/%d" % (R, self.n["cp"])
            cp = {"devices": devs, "timeout": int(timeout), "created": int(time.monotonic() * 1000),
                  "snap": self.cp_take(devs), "timer": None, "flags": int(flags)}
            if timeout:
                cp["timer"] = GLib.timeout_add(int(timeout * 1000 * float(os.environ.get("FAKENM_TIME_SCALE", "1"))),
                                               self.cp_timeout, path)
            self.checkpoints[path] = cp
            self.register(path, [N + ".Checkpoint"])
            self.changed(R, N, ["Checkpoints"])
            return inv.return_value(V("(o)", (path,)))
        if method == "CheckpointDestroy":
            if self.denied(inv, "checkpoint"):
                return
            cp = self.checkpoints.pop(args[0], None)
            if cp is None:
                return inv.return_dbus_error(ERR + "InvalidArguments", "checkpoint does not exist")
            if cp.get("timer"):
                GLib.source_remove(cp["timer"])
            self.unregister(args[0])
            self.changed(R, N, ["Checkpoints"])
            return inv.return_value(None)
        if method == "CheckpointRollback":
            if self.denied(inv, "checkpoint"):
                return
            if args[0] not in self.checkpoints:
                return inv.return_dbus_error(ERR + "InvalidArguments", "checkpoint does not exist")
            return inv.return_value(V("(a{su})", (self.cp_rollback(args[0]),)))
        if method == "CheckpointAdjustRollbackTimeout":
            cp = self.checkpoints.get(args[0])
            if cp is None:
                return inv.return_dbus_error(ERR + "InvalidArguments", "checkpoint does not exist")
            if cp.get("timer"):
                GLib.source_remove(cp["timer"])
            cp["timeout"] = int(args[1])
            cp["timer"] = GLib.timeout_add(int(args[1] * 1000), self.cp_timeout, args[0]) if args[1] else None
            return inv.return_value(None)
        inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", "stand-in: no %s" % method)

    # ---------------------------------------------------------------- control
    def control(self, req):
        op = req.get("op")
        if op == "state":
            return self.state()
        if op == "calls":
            return self.calls
        if op == "caps":
            self.devices[self.dev_by_iface(req["iface"])]["caps"] = int(req["caps"])
            return True
        if op == "agents":
            return [{"id": a["id"], "caps": a["caps"]} for a in self.agents]
        if op == "ap_password":
            for a in self.aps.values():
                if a["ssid"] == req["ssid"]:
                    a["password"] = req["password"]
            return True
        if op == "deny":
            self.deny = set(req.get("what", []))
            return sorted(self.deny)
        if op == "add_device":
            return self.add_device(req["device"])
        if op == "remove_device":
            p = self.dev_by_iface(req["iface"])
            if p:
                self.remove_device(p)
            return p
        if op == "carrier":
            p = self.dev_by_iface(req["iface"])
            d = self.devices[p]
            d["carrier"] = bool(req["on"])
            if not d["carrier"] and d["active"]:
                self.deactivate(d["active"], reason=40, instant=True)
            elif d["carrier"] and d["state"] == 20:
                self.set_dev_state(p, 30)
            elif not d["carrier"]:
                self.set_dev_state(p, 20, 40)
            self.changed(p, N + ".Device.Wired", ["Carrier", "Speed"])
            return True
        if op == "add_ap":
            return self.add_ap(self.dev_by_iface(req["iface"]), req["ap"])
        if op == "remove_ap":
            dp = self.dev_by_iface(req["iface"])
            for a in list(self.devices[dp]["aps"]):
                if self.aps[a]["ssid"] == req["ssid"]:
                    self.devices[dp]["aps"].remove(a)
                    self.aps.pop(a)
                    self.unregister(a)
                    self.emit(dp, N + ".Device.Wireless", "AccessPointRemoved", V("(o)", (a,)))
            self.changed(dp, N + ".Device.Wireless", ["AccessPoints"])
            return True
        if op == "radio_hw":
            self.root["wireless_hw"] = bool(req["on"])
            self.changed(R, N, ["WirelessHardwareEnabled"])
            return True
        if op == "set_step":
            self.step = int(req["ms"])
            return self.step
        if op == "connectivity":                 # what NM's Internet check found: 1 none, 2 portal, 3 limited, 4 full
            self.root["connectivity"] = int(req["value"])
            self.changed(R, N, ["Connectivity", "State"])
            for p in self.devices:
                self.changed(p, N + ".Device", ["Ip4Connectivity"])
            return self.root["connectivity"]
        return {"error": "unknown op %r" % op}

    def state(self):
        def plainv(v):
            if v.get_type_string() == "ay":
                return bytes(v.get_data_as_bytes().get_data() or b"").decode("utf-8", "replace")
            return v.unpack()
        profiles = {}
        for p, rec in self.profiles.items():
            profiles[p] = {s: {k: ("<secret>" if (s, k) in SECRET else plainv(v)) for k, v in keys.items()}
                           for s, keys in rec["raw"].items()}
            profiles[p]["_unsaved"] = rec["unsaved"]
        devices = {}
        for p, d in self.devices.items():
            a = self.actives.get(d["active"]) if d["active"] else None
            ip4 = self.ipcfg.get(a["ip4"]) if a and a.get("ip4") else None
            devices[d["iface"]] = {"path": p, "state": d["state"], "reason": d["reason"], "autoconnect": d["autoconnect"],
                                   "active_profile": self.pget(a["conn"], "connection", "id") if a else None,
                                   "active_state": a["state"] if a else None,
                                   "ip4": ip4["addresses"] if ip4 else [], "gateway": ip4["gateway"] if ip4 else "",
                                   "dns": ip4["dns"] if ip4 else [], "carrier": d["carrier"]}
        return {"profiles": profiles, "devices": devices, "checkpoints": list(self.checkpoints),
                "wireless": self.root["wireless"], "wwan": self.root["wwan"], "primary": self.primary()}


def main(addr, fixture_path):
    if not addr.startswith("unix:path=") or "/run/dbus" in addr or "system_bus_socket" in addr:
        sys.exit("fakenm: refusing a bus that is not a test's private one: %s" % addr)
    with open(fixture_path) as f:
        fixture = json.load(f)
    conn = Gio.DBusConnection.new_for_address_sync(
        addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    Fake(conn, fixture)
    loop = GLib.MainLoop()

    def owned(*_a):
        print("ready", flush=True)

    def lost(*_a):
        loop.quit()
    Gio.bus_own_name_on_connection(conn, N, Gio.BusNameOwnerFlags.DO_NOT_QUEUE, owned, lost)
    loop.run()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
