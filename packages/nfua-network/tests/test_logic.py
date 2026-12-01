#!/usr/bin/env python3
"""Logic without any bus: IP forms and their checks, the profile changes they mean, plans and warning tiers,
Wi-Fi key rules, the gate, link facts from a stand-in /sys, backups without secrets."""
import json
import os
import socket
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from nfua_network import wire  # noqa: E402,F401
from nfua_common.testing import require_harness  # noqa: E402
require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

sys.path.insert(0, HERE)
import fixture  # noqa: E402
from nfua_network import gate, ipconf, journal, linkinfo, model, regdomain, wifi  # noqa: E402
from nfua_network.nm import DELETE, Profile, ip4_to_u32, u32_to_ip4, plain  # noqa: E402

t = Checks("nfua-network logic")
W = os.environ["W"]


def problems_of(form, fam=4):
    return {(f, lvl) for f, _txt, lvl in ipconf.check(form, fam)}


def base_form(**kw):
    f = {"auto": False, "addresses": [("192.0.2.10", 24)], "gateway": "192.0.2.1", "dns_auto": False,
         "dns": ["192.0.2.53", "192.0.2.54"], "search": [], "metric": -1, "enabled": True, "method_other": "",
         "method": "auto", "dns_also_auto": False}
    f.update(kw)
    return f


def logic_ipv4_checks():
    t.eq(ipconf.check(base_form(), 4), [], "a good static IPv4 form has no problems")
    t.eq(ipconf.parse_mask("255.255.255.0"), 24, "mask 255.255.255.0 = /24")
    t.eq(ipconf.parse_mask("/16"), 16, "prefix /16 accepted")
    t.raises(ValueError, lambda: ipconf.parse_mask("255.0.255.0"), "a mask with a hole is refused")
    t.raises(ValueError, lambda: ipconf.parse_mask("0.0.0.0"), "mask 0.0.0.0 refused")
    t.raises(ValueError, lambda: ipconf.parse_mask("33"), "prefix 33 refused")
    t.ok(("address0", "error") in problems_of(base_form(addresses=[("192.0.2.300", 24)])), "address 192.0.2.300 is an error")
    t.ok(("address0", "error") in problems_of(base_form(addresses=[("192.0.2.0", 24)])), "the network address is an error")
    t.ok(("address0", "error") in problems_of(base_form(addresses=[("192.0.2.255", 24)])), "the broadcast address is an error")
    t.ok(("address0", "error") in problems_of(base_form(addresses=[("224.0.0.5", 24)])), "a multicast address is an error")
    t.ok(("address0", "error") in problems_of(base_form(addresses=[("127.0.0.2", 8)])), "a loopback address is an error")
    t.ok(("address0", "error") in problems_of(base_form(addresses=[])), "manual without an address is an error")
    t.ok(("gateway", "error") in problems_of(base_form(gateway="192.0.2.10")), "gateway = own address is an error")
    t.ok(("gateway", "warn") in problems_of(base_form(gateway="198.51.100.1")), "gateway outside the subnet is a warning")
    t.ok(("gateway", "warn") in problems_of(base_form(gateway="")), "no gateway is a warning, not an error")
    t.ok(("gateway", "error") in problems_of(base_form(gateway="2001:db8::1")), "an IPv6 gateway in the IPv4 dialog is an error")
    t.ok(("dns0", "error") in problems_of(base_form(dns=["", ""])), "manual DNS without servers is an error")
    t.ok(("dns1", "error") in problems_of(base_form(dns=["192.0.2.53", "nonsense"])), "a bad alternate DNS server is an error")
    t.ok(("dns1", "warn") in problems_of(base_form(dns=["192.0.2.53", "192.0.2.53"])), "the same DNS server twice is a warning")
    t.ok(("search0", "error") in problems_of(base_form(search=["bad_suffix!"])), "a bad DNS suffix is an error")
    t.eq(ipconf.check(base_form(search=["office.example"]), 4), [], "a good DNS suffix passes")
    t.ok(("metric", "error") in problems_of(base_form(metric="x")), "a bad metric is an error")
    t.eq(ipconf.check(base_form(auto=True, addresses=[], gateway="", dns_auto=True, dns=[]), 4), [], "automatic everything passes")
    t.eq(ipconf.check(base_form(enabled=False, addresses=[("bad", 99)]), 4), [], "a switched-off protocol is not checked")
    t.ok(("address1", "error") in problems_of(base_form(addresses=[("192.0.2.10", 24), ("192.0.2.10", 24)])),
         "the same address twice is an error")


def logic_ipv6_checks():
    f6 = base_form(addresses=[("2001:db8::10", 64)], gateway="fe80::1", dns=["2001:db8::53"])
    t.eq(ipconf.check(f6, 6), [], "static IPv6 with a link-local gateway passes")
    t.ok(("address0", "error") in problems_of(dict(f6, addresses=[("192.0.2.1", 64)]), 6), "an IPv4 address in the IPv6 dialog is an error")
    t.ok(("prefix0", "error") in problems_of(dict(f6, addresses=[("2001:db8::10", 129)]), 6), "prefix 129 is an error")
    t.ok(("address0", "error") in problems_of(dict(f6, addresses=[("ff02::1", 64)]), 6), "an IPv6 multicast address is an error")
    t.eq(ipconf.parse_prefix6("64"), 64, "IPv6 prefix 64 parsed")
    t.raises(ValueError, lambda: ipconf.parse_prefix6("0"), "IPv6 prefix 0 refused")


def logic_changes():
    p = Profile.from_plain({"connection": {"id": "Wired connection 1", "uuid": "u-1", "type": "802-3-ethernet"},
                            "ipv4": {"method": "auto", "address-data": [], "dns-search": []},
                            "ipv6": {"method": "auto"}, "802-3-ethernet": {"wake-on-lan": 64}})
    ip = model.ip_settings(p, "ipv4")
    form = ipconf.form_of(ip, 4)
    t.ok(form["auto"] and form["dns_auto"], "a DHCP profile reads as automatic address + automatic DNS")
    # DHCP -> static
    form.update(auto=False, addresses=[("192.0.2.10", 24)], gateway="192.0.2.1", dns_auto=False, dns=["192.0.2.53"])
    raw = p.changed(ipconf.changes_of(form, 4))
    st = Profile(None, raw)
    t.eq(st.get("ipv4", "method"), "manual", "static: method manual")
    t.eq(plain(raw["ipv4"]["address-data"]), [{"address": "192.0.2.10", "prefix": 24}], "static: address-data written")
    t.eq(st.get("ipv4", "gateway"), "192.0.2.1", "static: gateway written")
    t.eq([u32_to_ip4(x) for x in st.get("ipv4", "dns")], ["192.0.2.53"], "static: DNS as NM's uint32 list")
    t.eq(st.get("ipv4", "ignore-auto-dns"), True, "static DNS ignores DHCP's DNS")
    t.eq(st.get("802-3-ethernet", "wake-on-lan"), 64, "untouched keys keep their value")
    t.eq(raw["802-3-ethernet"]["wake-on-lan"].get_type_string(), "u", "untouched keys keep their D-Bus type")
    # static -> DHCP (round trip)
    back = ipconf.form_of(model.ip_settings(st, "ipv4"), 4)
    t.ok(not back["auto"] and back["addresses"] == [("192.0.2.10", 24)], "the static profile reads back as the same form")
    back.update(auto=True, dns_auto=True)
    raw2 = st.changed(ipconf.changes_of(back, 4))
    p2 = Profile(None, raw2)
    t.eq(p2.get("ipv4", "method"), "auto", "back to DHCP: method auto")
    t.eq(plain(raw2["ipv4"]["address-data"]), [], "back to DHCP: the fixed address is gone")
    t.ok("gateway" not in raw2["ipv4"], "back to DHCP: the gateway is gone")
    t.eq(p2.get("ipv4", "ignore-auto-dns"), False, "back to DHCP: DNS from the network again")
    t.eq(ipconf.diff(p.raw, raw2), [], "DHCP -> static -> DHCP leaves no difference")
    # DNS only on a DHCP profile keeps the automatic address
    f3 = ipconf.form_of(ip, 4)
    f3.update(dns_auto=False, dns=["192.0.2.53"])
    raw3 = p.changed(ipconf.changes_of(f3, 4))
    keys = {k for k, _a, _b in ipconf.diff(p.raw, raw3)}
    t.eq(keys, {"ipv4.dns", "ipv4.ignore-auto-dns"}, "a DNS-only change touches only the DNS keys", sorted(keys))
    # IPv4 switched off
    off = ipconf.form_of(ip, 4)
    off["enabled"] = False
    raw4 = p.changed(ipconf.changes_of(off, 4))
    t.eq(Profile(None, raw4).get("ipv4", "method"), "disabled", "unticked IPv4 = method disabled")
    # extra DNS next to DHCP's (NM can do both) is kept as such
    both = Profile.from_plain({"connection": {"id": "x", "type": "802-3-ethernet"},
                               "ipv4": {"method": "auto", "dns": [ip4_to_u32("192.0.2.99")], "ignore-auto-dns": False}})
    fb = ipconf.form_of(model.ip_settings(both, "ipv4"), 4)
    t.ok(fb["dns_also_auto"] and not fb["dns_auto"], "extra servers next to the network's are recognised")
    t.eq(ipconf.diff(both.raw, both.changed(ipconf.changes_of(fb, 4))), [], "an unchanged dialog writes no difference")
    # IPv6 static
    f6 = ipconf.form_of(model.ip_settings(p, "ipv6"), 6)
    f6.update(auto=False, addresses=[("2001:db8::10", 64)], gateway="2001:db8::1", dns_auto=False, dns=["2001:db8::53"])
    raw6 = p.changed(ipconf.changes_of(f6, 6))
    t.eq(raw6["ipv6"]["dns"].get_type_string(), "aay", "IPv6 DNS travels as byte arrays")
    t.eq(model.ip_settings(Profile(None, raw6), "ipv6")["dns"], ["2001:db8::53"], "IPv6 DNS reads back")
    t.eq(ipconf.summary(model.ip_settings(st, "ipv4"), 4), ("Manual", "Manual"), "summary of a static profile")
    t.eq(ipconf.summary(ip, 4), ("Automatic (DHCP)", "Automatic"), "summary of a DHCP profile")
    t.ok(DELETE is not None, "DELETE marker exists")


def logic_plan():
    p = Profile.from_plain({"connection": {"id": "Wired connection 1", "uuid": "u-1", "type": "802-3-ethernet"},
                            "ipv4": {"method": "auto"}}, path="/p/1")
    dev = {"connection": "/p/1", "active": "/a/1", "primary": True}
    f = ipconf.form_of(model.ip_settings(p, "ipv4"), 4)
    f.update(auto=False, addresses=[("192.0.2.10", 24)], gateway="192.0.2.1")
    pl = ipconf.plan(p, p.changed(ipconf.changes_of(f, 4)), dev)
    t.eq(pl["tier"], "red", "an address change on the connection in use is red")
    t.ok("30 seconds" in pl["why"], "the red text names the 30 second countdown")
    f2 = ipconf.form_of(model.ip_settings(p, "ipv4"), 4)
    f2.update(dns_auto=False, dns=["192.0.2.53"])
    t.eq(ipconf.plan(p, p.changed(ipconf.changes_of(f2, 4)), dev)["tier"], "yellow", "a DNS-only change in use is yellow")
    t.eq(ipconf.plan(p, p.changed(ipconf.changes_of(f, 4)), {"connection": "/p/2", "active": "/a/2"})["tier"], "none",
         "a change to a profile not in use has no warning")
    t.eq(ipconf.plan(p, p.raw, dev)["diff"], [], "no change, no diff")
    t.eq(ipconf.plan(p, p.changed({"connection": {"id": "Renamed"}}), dev)["tier"], "none", "a rename in use has no warning")


def logic_wifi():
    t.eq(wifi.check_key("wpa-psk", "correct horse"), None, "an 13-character WPA key is fine")
    t.ok(wifi.check_key("wpa-psk", "short") is not None, "a 5-character WPA key is refused")
    t.eq(wifi.check_key("wpa-psk", "a" * 64), None, "64 hex digits are a raw WPA key")
    t.ok(wifi.check_key("wpa-psk", "g" * 64) is not None, "64 characters that are not hex are refused")
    t.ok(wifi.check_key("wpa-psk", "pässwört") is not None, "non-ASCII characters in a WPA key are refused")
    t.eq(wifi.check_key("wep", "abcde"), None, "a 5-character WEP key is fine")
    t.ok(wifi.check_key("wep", "abcdef") is not None, "a 6-character WEP key is refused")
    t.ok(wifi.check_key("wpa-eap", "x") is not None, "enterprise Wi-Fi says it is not supported yet")
    t.eq(wifi.check_ssid(""), "Enter the network name (SSID).", "an empty SSID is refused")
    t.ok(wifi.check_ssid("x" * 33) is not None, "a 33-byte SSID is refused")
    np = Profile.from_plain(wifi.new_profile("HomeNet", "wpa-psk", "correct horse", autoconnect=False, hidden=True))
    t.eq(np.get("802-11-wireless", "ssid"), b"HomeNet", "new Wi-Fi profile: SSID as bytes")
    t.eq(np.get("802-11-wireless", "hidden"), True, "new Wi-Fi profile: hidden flag")
    t.eq(np.get("connection", "autoconnect"), False, "new Wi-Fi profile: connect automatically off")
    t.ok("correct horse" not in np.text(), "the profile text never shows the key")
    t.ok("<hidden>" in np.text(), "the key shows as <hidden>")
    t.eq(model.security_of(1, 0, 0x100), "wpa-psk", "RSN PSK = WPA2-Personal")
    t.eq(model.security_of(1, 0, 0x400), "sae", "RSN SAE only = WPA3")
    t.eq(model.security_of(1, 0, 0x500), "wpa-psk", "WPA2/WPA3 transition = connect with the key as WPA2")
    t.eq(model.security_of(1, 0, 0x200), "wpa-eap", "802.1X = enterprise")
    t.eq(model.security_of(1, 0, 0), "wep", "privacy flag alone = WEP")
    t.eq(model.security_of(0, 0, 0), "open", "no flags = open")
    t.eq([model.bars(s) for s in (0, 10, 30, 60, 90)], [0, 1, 2, 3, 4], "signal bars")
    aps = [{"path": "/a1", "ssid": "A", "strength": 40, "frequency": 2412}, {"path": "/a2", "ssid": "A", "strength": 80, "frequency": 5180},
           {"path": "/a3", "ssid": "", "strength": 90, "frequency": 2412}, {"path": "/a4", "ssid": "B", "strength": 20, "frequency": 2437}]
    nets = model.networks(aps, active_ap="/a4", profiles=[{"kind": "wifi", "ssid": "A", "path": "/p/9"}])
    t.eq([n["ssid"] for n in nets], ["B", "A"], "networks: the connected one first, hidden APs left out")
    t.eq(nets[1]["path"], "/a2", "networks: the strongest AP of an SSID is kept")
    t.eq(nets[1]["saved"], "/p/9", "networks: a saved profile is marked")
    t.eq(nets[1]["band"], "5 GHz", "networks: band from the frequency")
    t.eq(wifi.channel_of(2437), 6, "2437 MHz = channel 6")


def logic_gate():
    from nfua_common import automation
    w = W
    base = {"W": w, "PATH": "/usr/bin"}
    t.eq(gate.gate(dict(base), parents=False), None, "outside a harness and automation, changes are allowed")
    for pfx in automation.prefixes():
        t.eq(gate.gate(dict(base, **{pfx + "TEST": "1"}), parents=False), gate.AUTOMATION_GATE,
             "%s* variable refuses changes" % pfx)
    t.eq(gate.gate(dict(base, NFUA_HARNESS="1"), parents=False), gate.HARNESS_GATE, "inside a harness the real NM is refused")
    tb = dict(base, NFUA_HARNESS="1", NFUA_NETWORK_TEST_BUS="1", DBUS_SYSTEM_BUS_ADDRESS="unix:path=%s/x/bus.sock" % w)
    t.eq(gate.gate(tb, parents=False), None, "the stand-in bus inside the harness may be changed")
    t.eq(gate.gate(dict(tb, DBUS_SYSTEM_BUS_ADDRESS="unix:path=/run/dbus/system_bus_socket"), parents=False), gate.HARNESS_GATE,
         "the test flag with the REAL bus address is refused")
    t.eq(gate.gate(dict(tb, NFUA_NETWORK_TEST_BUS="0"), parents=False), gate.HARNESS_GATE,
         "a private address without the test flag is refused")
    t.eq(gate.gate(dict(base, NFUA_NETWORK_READONLY="1"), parents=False), gate.READONLY_GATE, "read-only mode refuses changes")
    t.ok(gate.real_bus_refused(dict(base, NFUA_HARNESS="1")) is not None, "inside a harness even reading the real NM is refused")
    t.ok(gate.automation_session() is False or True, "parent check runs without error")


def logic_gate_uid_boundary():
    """M-126: non-root app under UID-0 ancestor (lightdm) must allow actions, while marked ancestor still blocks."""
    import builtins
    import types
    from nfua_common import automation
    from nfua_network import actions
    from nfua_network.nm import NMError

    pfx = automation.prefixes()
    m0 = pfx[0] + "SESSION"
    m1 = (pfx[1] if len(pfx) > 1 else pfx[0]) + "AGENT"
    proc = os.path.join(W, "fakeproc-m126")
    nodes = {
        3000: (1, "lightdm", b"PATH=/usr/sbin\x00"),
        3001: (3000, "xfce4-session", b"PATH=/usr/bin\x00HOME=/home/user\x00"),
        3002: (3001, "nfua-network", b"PATH=/usr/bin\x00HOME=/home/user\x00"),
        3011: (3001, "agent-host-1", b"PATH=/usr/bin\x00" + m0.encode() + b"=1\x00"),
        3012: (3011, "nfua-network", b"PATH=/usr/bin\x00HOME=/home/user\x00"),
        3021: (3001, "agent-host-2", b"PATH=/usr/bin\x00" + m1.encode() + b"=1\x00"),
        3022: (3021, "nfua-network", b"PATH=/usr/bin\x00HOME=/home/user\x00"),
    }
    for pid, (ppid, comm, env_bytes) in nodes.items():
        pdir = os.path.join(proc, str(pid))
        os.makedirs(pdir, exist_ok=True)
        with open(os.path.join(pdir, "stat"), "wb") as f:
            f.write(("%d (%s) S %d 0 0 0 -1 0 0 0 0 0 0 0 0 20 0 1 0 1 0 0\n" % (pid, comm, ppid)).encode())
        with open(os.path.join(pdir, "environ"), "wb") as f:
            f.write(env_bytes)

    lightdm_dir = os.path.realpath(os.path.join(proc, "3000"))
    lightdm_env = os.path.realpath(os.path.join(proc, "3000", "environ"))
    os.chmod(lightdm_env, 0o000)

    class RecordingClient:
        def __init__(self):
            self.calls = []

        def _check_write(self):
            why = gate.gate()
            if why:
                raise NMError("Refused", why)

        def add_and_activate(self, raw, dev_path, ap_path):
            self._check_write()
            self.calls.append(("add_and_activate", dev_path, ap_path))
            return "/org/freedesktop/NetworkManager/Settings/99", "/org/freedesktop/NetworkManager/ActiveConnection/99"

        def activate(self, profile_path, dev_path, ap_path):
            self._check_write()
            self.calls.append(("activate", profile_path, dev_path, ap_path))
            return "/org/freedesktop/NetworkManager/ActiveConnection/100"

    saved_env = dict(os.environ)
    orig_in_tree = automation.in_tree
    orig_geteuid = os.geteuid
    orig_getpid = os.getpid
    orig_stat = os.stat
    orig_open = builtins.open
    state = {"euid": 1000, "pid": 3002}

    def fake_stat(path, *a, **kw):
        real = os.path.realpath(path)
        if real == lightdm_dir:
            return types.SimpleNamespace(st_uid=0)
        if real.startswith(os.path.realpath(proc) + os.sep):
            return types.SimpleNamespace(st_uid=1000)
        return orig_stat(path, *a, **kw)

    def fake_open(path, *a, **kw):
        if isinstance(path, (str, bytes, os.PathLike)) and os.path.realpath(path) == lightdm_env:
            raise PermissionError(13, "Permission denied", path)
        return orig_open(path, *a, **kw)

    try:
        for k in list(os.environ):
            if (k in ("NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY", "NFUA_COMMON_RESTART_TEST",
                      "DBUS_SYSTEM_BUS_ADDRESS", "W")
                    or k.startswith("NFUA_NETWORK_")
                    or automation.is_marker(k)):
                os.environ.pop(k, None)
        automation.in_tree = lambda pid, stop_pid=1, proc=proc, max_depth=automation.MAX_DEPTH: orig_in_tree(
            pid, stop_pid=stop_pid, proc=proc, max_depth=max_depth)
        os.geteuid = lambda: state["euid"]
        os.getpid = lambda: state["pid"]
        os.stat = fake_stat
        builtins.open = fake_open

        # 1. Non-root user: app(1000) -> xfce4-session(1000) -> lightdm(0, chmod 000 environ) => ALLOWED
        state["euid"] = 1000
        state["pid"] = 3002
        t.eq(gate.automation_session(), False, "M-126: UID-0 lightdm ancestor does not trigger automation_session")
        t.eq(gate.gate(), None, "M-126: gate allows actions under UID-0 lightdm ancestor")
        rc = RecordingClient()
        wres = actions.wifi_connect(rc, {"profiles": []}, "/dev/wlan0", "HomeNet", "wpa-psk", "correct-horse")
        vres = actions.vpn_connect(rc, "/org/freedesktop/NetworkManager/Settings/10")
        t.eq((wres["new"], vres, len(rc.calls)),
             (True, "/org/freedesktop/NetworkManager/ActiveConnection/100", 2),
             "M-126: Wi-Fi Connect and VPN Connect are allowed under UID-0 lightdm ancestor")

        # 2. Genuine agent marker in same-UID ancestor => BLOCKED
        for label, pid in ((m0, 3012), (m1, 3022)):
            state["pid"] = pid
            t.eq(gate.automation_session(), True, "M-126: marked ancestor (%s) triggers automation_session" % label)
            t.eq(gate.gate(), gate.AUTOMATION_GATE, "M-126: marked ancestor (%s) triggers AUTOMATION_GATE" % label)
            try:
                actions.wifi_connect(rc, {"profiles": []}, "/dev/wlan0", "HomeNet", "wpa-psk", "correct-horse")
                t.ok(False, "M-126: Wi-Fi Connect should be blocked under %s ancestor" % label)
            except NMError as e:
                t.eq((e.kind, e.message), ("Refused", gate.AUTOMATION_GATE),
                     "M-126: Wi-Fi Connect blocked under %s ancestor" % label)
            try:
                actions.vpn_connect(rc, "/org/freedesktop/NetworkManager/Settings/10")
                t.ok(False, "M-126: VPN Connect should be blocked under %s ancestor" % label)
            except NMError as e:
                t.eq((e.kind, e.message), ("Refused", gate.AUTOMATION_GATE),
                     "M-126: VPN Connect blocked under %s ancestor" % label)

        # 3. Root (euid 0) hitting PermissionError on ancestor still fails closed
        state["euid"] = 0
        state["pid"] = 3002
        t.eq(gate.automation_session(), True, "M-126: root euid 0 still fails closed on unreadable ancestor")
        t.eq(gate.gate(), gate.AUTOMATION_GATE, "M-126: root euid 0 still triggers AUTOMATION_GATE")
    finally:
        builtins.open = orig_open
        os.stat = orig_stat
        os.getpid = orig_getpid
        os.geteuid = orig_geteuid
        automation.in_tree = orig_in_tree
        os.environ.clear()
        os.environ.update(saved_env)
        try:
            os.chmod(lightdm_env, 0o600)
        except OSError:
            pass


def logic_link():
    root = fixture.write_sysfs(os.path.join(W, "sys-logic"))
    os.environ["NFUA_NETWORK_SYSFS"] = root
    try:
        t.eq(linkinfo.link("eth0"), {"speed": 1000, "duplex": "full", "carrier": True, "operstate": "up"}, "eth0 link facts")
        t.eq(linkinfo.link("eth1")["speed"], None, "an unplugged port has no speed")
        t.eq(linkinfo.stats("eth0")["rx_packets"], 100200, "packets from statistics")
        t.eq(linkinfo.description("eth0"), "Example Gigabit Adapter", "description from the udev record")
        t.eq(linkinfo.description("../etc"), "", "a path in an interface name is refused")
        t.eq(linkinfo.address_ages(), {"eth0": 3725.0}, "address ages from the stand-in")
    finally:
        del os.environ["NFUA_NETWORK_SYSFS"]
    t.eq(linkinfo.duration_text(3725), "01:02:05", "duration text")
    t.eq(linkinfo.duration_text(90061), "1 day 01:01:01", "duration text with a day")
    t.eq(model.speed_text(2500), "2.5 Gbps", "speed 2500 = 2.5 Gbps")
    t.eq(model.speed_text(1000), "1 Gbps", "speed 1000 = 1 Gbps")
    t.eq(model.speed_text(100), "100 Mbps", "speed 100 = 100 Mbps")
    t.eq(model.prefix_to_mask(20), "255.255.240.0", "prefix 20 as a mask")


def logic_journal():
    p = Profile.from_plain(wifi.new_profile("HomeNet", "wpa-psk", "correct horse"))
    path = journal.save_backup(p)
    t.ok(path.startswith(os.environ["HOME"]), "backups live in the (throwaway) home", path)
    with open(path) as f:
        text = f.read()
    t.ok("correct horse" not in text and "'psk'" not in text and "<hidden>" not in text, "a backup never holds the Wi-Fi key")
    t.eq(oct(os.stat(path).st_mode & 0o777), "0o600", "a backup is private to the user")
    back = journal.load_backup(path)
    t.eq(back.get("802-11-wireless", "ssid"), b"HomeNet", "a backup reads back")
    t.eq(journal.backups(p.uuid)[0][0], path, "backups() lists it")
    journal.log("change settings", "Wired connection 1", "saved", "detail\twith tab")
    t.ok(journal.lines()[-1].count("\t") == 4, "a log line has five fields")


def logic_states():
    dev = {"state": 20, "managed": True, "kind": "ethernet", "carrier": False, "disabled": False}
    t.eq(model.device_state_text(dev), "Network cable unplugged", "unplugged ethernet")
    t.eq(model.device_state_text(dict(dev, state=100, connection_id="Wired connection 1")), "Wired connection 1", "connected shows its name")
    t.eq(model.device_state_text(dict(dev, state=30, disabled=True)), "Disabled", "disabled")
    t.eq(model.device_state_text(dict(dev, managed=False)), "Not managed", "unmanaged")
    t.eq(model.device_state_text(dict(dev, kind="wifi", state=20)), "Wi-Fi is turned off", "Wi-Fi off")
    t.eq(model.device_state_text(dict(dev, state=50)), "Connecting…", "connecting")


# the user's Tray-Net pictures (2026-11-20): slot -> picture name in "Taskbar & Tray/Tray-Net"
TRAY_NET = {"network.nav-ethernet": "wired", "network.adapter-ethernet": "wired",
            "network.adapter-ethernet-warn": "wired-warn", "network.adapter-ethernet-off": "disconnected",
            "network.nav-wifi": "wifi-4", "network.adapter-wifi": "wifi-4", "network.adapter-wifi-warn": "wifi-4-warn",
            "network.adapter-wifi-off": "disconnected", "network.nav-airplane": "airplane",
            "network.status-link": "disconnected"}
for _i in range(5):
    TRAY_NET.update({"network.wifi-%d" % _i: "wifi-%d" % _i, "network.wifi-%d-lock" % _i: "wifi-%d-lock" % _i,
                     "network.wifi-%d-warn" % _i: "wifi-%d-warn" % _i})


def logic_icons():
    import hashlib
    import pwd
    from nfua_network.ui import look
    eth = {"kind": "ethernet", "state": 100, "carrier": True, "disabled": False, "ip4_connectivity": 4, "ip6_connectivity": 1}
    t.eq(look.adapter_slot(eth), "network.adapter-ethernet", "cable in, Internet: wired")
    for c, why in ((3, "limited"), (1, "none"), (2, "sign-in page")):
        t.eq(look.adapter_slot(dict(eth, ip4_connectivity=c)), "network.adapter-ethernet-warn", "cable in, no Internet (%s): wired-warn" % why)
    t.eq(look.adapter_slot(dict(eth, ip4_connectivity=3, ip6_connectivity=4)), "network.adapter-ethernet",
         "IPv6 reaches the Internet: no warning")
    t.eq(look.adapter_slot(dict(eth, ip4_connectivity=0, ip6_connectivity=0)), "network.adapter-ethernet",
         "connectivity unknown (check off): no warning")
    t.eq(look.adapter_slot(dict(eth, state=70, ip4_connectivity=1)), "network.adapter-ethernet",
         "cable in, still connecting: no warning yet")
    t.eq(look.adapter_slot(dict(eth, state=20, carrier=False, ip4_connectivity=1)), "network.adapter-ethernet-off",
         "cable out: disconnected")
    t.eq(look.adapter_slot(dict(eth, state=10, disabled=True)), "network.adapter-ethernet-off", "disabled: disconnected")
    t.eq(look.adapter_slot(dict(eth, disabled=True, ip4_connectivity=3)), "network.adapter-ethernet-off",
         "disabled wins over no Internet")
    t.eq(look.adapter_slot(eth, connectivity=3), "network.adapter-ethernet-warn", "the Status page's overall check is used when given")
    wl = {"kind": "wifi", "state": 100, "disabled": False, "ip4_connectivity": 4, "networks": [
        {"ssid": "A", "bars": 2, "connected": True}, {"ssid": "B", "bars": 4, "connected": False}]}
    t.eq(look.adapter_slot(wl), "network.adapter-wifi", "Wi-Fi connected: wifi-4 tile")
    t.eq(look.adapter_slot(dict(wl, ip4_connectivity=3)), "network.adapter-wifi-warn", "Wi-Fi without Internet: wifi-4-warn tile")
    t.eq(look.adapter_slot(dict(wl, state=20)), "network.adapter-wifi-off", "Wi-Fi off: disconnected")
    t.eq(look.adapter_slot(dict(wl, state=30)), "network.adapter-wifi", "Wi-Fi on, not connected: wifi tile")
    t.eq(look.link_slot(None), "network.status-link", "Status link: nothing connected")
    t.eq(look.link_slot(dict(eth, state=20, carrier=False)), "network.status-link", "Status link: cable out")
    t.eq(look.link_slot(eth, 4), "network.adapter-ethernet", "Status link: wired")
    t.eq(look.link_slot(eth, 3), "network.adapter-ethernet-warn", "Status link: wired, no Internet")
    t.eq(look.link_slot(wl, 4), "network.wifi-2", "Status link: Wi-Fi by the bars of the network in use")
    t.eq(look.link_slot(wl, 1), "network.wifi-2-warn", "Status link: Wi-Fi, no Internet")
    t.eq(look.link_slot(dict(wl, networks=[], aps=[{"path": "/ap/1", "bars": 1}], active_ap="/ap/1"), 4), "network.wifi-1",
         "Status link: bars from the access point in use")
    t.eq(look.link_slot({"kind": "vpn", "state": 100}, 4), "network.adapter-vpn", "Status link: other kinds keep their adapter slot")
    t.eq([look.wifi_slot(b, "wpa-psk") for b in range(5)], ["network.wifi-%d-lock" % b for b in range(5)],
         "Wi-Fi list: secured rows use the set's lock pictures")
    t.eq([look.wifi_slot(3, s) for s in ("open", "owe", "sae", "wpa-eap")],
         ["network.wifi-3", "network.wifi-3", "network.wifi-3-lock", "network.wifi-3-lock"], "Wi-Fi list: open / OWE without a lock")
    # every assigned slot draws the user's file: the repo copy (sha256 of SOURCE.txt) = the set's file
    m = look.manifest()
    src = {}
    with open(os.path.join(look.ROOT, "icons", "net", "SOURCE.txt")) as f:
        for line in f:
            parts = line.split()
            if len(parts) == 2 and len(parts[0]) == 64:
                src[parts[1]] = parts[0]
    have = sorted(os.listdir(os.path.join(look.ROOT, "icons", "net", "svg-tintable")))
    t.eq(sorted(os.path.basename(k) for k in src), have, "SOURCE.txt lists every copied picture", sorted(src))
    concepts = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, "Desktop", "NFUA concepts", "Taskbar & Tray", "Tray-Net",
                            "svg-tintable")
    bad = []
    for sid, name in sorted(TRAY_NET.items()):
        sl = m.slot(sid)
        if sl.get("fallback") or sl.get("source") != "Taskbar & Tray/Tray-Net/" + name or not sl.get("tint"):
            bad.append("%s: manifest %r" % (sid, sl))
            continue
        for z in sl["sizes"]:
            r = m.resolve(sid, z)
            if r.kind != "file" or r.step not in ("current", "source", "user"):
                bad.append("%s@%d: %s" % (sid, z, r))
                continue
            with open(r.path, "rb") as f:
                h = hashlib.sha256(f.read()).hexdigest()
            if h != src.get("svg-tintable/%s.svg" % name):
                bad.append("%s@%d: %s is not the copied %s.svg" % (sid, z, r.path, name))
            user = os.path.join(concepts, name + ".svg")
            if os.path.isfile(user):
                with open(user, "rb") as f:
                    if hashlib.sha256(f.read()).hexdigest() != h:
                        bad.append("%s@%d: differs from the user's %s" % (sid, z, user))
    t.eq(bad, [], "%d Tray-Net slots resolve to the user's pictures at every size (sha256), no drawn fallback" % len(TRAY_NET))
    if not os.path.isdir(concepts):
        print("note: the user's Tray-Net set is not on this computer: compared with SOURCE.txt only")
    t.ok("network.wifi-secured" not in m.order, "the separate drawn lock slot is gone")


def logic_diagnose_binding():
    """H-26: with two adapters, the gateway ping and the DNS query of the adapter being diagnosed leave through
    that adapter (ping -I, IPv6 link-local scope, a DNS socket tied to the adapter and bound to its address)."""
    import errno
    import threading
    from nfua_network import consts as K, diagnose

    # the ping command
    t.eq(diagnose.ping_argv("192.0.2.1", "eth1"), ["ping", "-n", "-c", "1", "-W", "1", "-I", "eth1", "192.0.2.1"],
         "ping through eth1: -I eth1")
    t.eq(diagnose.ping_argv("fe80::1", "eth1")[-3:], ["-I", "eth1", "fe80::1%eth1"],
         "an IPv6 link-local gateway gets the adapter as scope (fe80::1%eth1)")
    t.eq(diagnose.ping_argv("2001:db8::1", "eth1")[-1], "2001:db8::1", "a global IPv6 gateway keeps its form")
    t.ok("-I" not in diagnose.ping_argv("192.0.2.1"), "no adapter given: no -I (as before)")

    # two adapters on two networks that both use 198.51.100.1 / .53 (two routers with the same factory numbers)
    def dev(iface, addr, primary, ip_iface=None):
        return {"iface": iface, "ip_iface": ip_iface or iface, "kind": "ethernet", "managed": True, "disabled": False,
                "firmware_missing": False, "description": iface, "connection_id": iface, "state": K.ACTIVATED,
                "carrier": True, "speed": 1000, "primary": primary, "reason": 0,
                "ip4": {"addresses": [(addr, 24)], "gateway": "198.51.100.1", "dns": ["198.51.100.53"]},
                "ip6": {"addresses": [("fe80::%s" % addr.split(".")[-1], 64)], "gateway": "", "dns": []}}
    snap = {"running": True, "connectivity": K.CONN_FULL, "wireless": {"enabled": True, "hardware": True}}
    eth0, eth1 = dev("eth0", "198.51.100.10", True), dev("eth1", "198.51.100.20", False)
    calls = []
    real_ping, real_dns = diagnose.ping, diagnose.dns_query
    diagnose.ping = lambda ip, iface="", timeout=1.5: calls.append(("ping", ip, iface)) or True
    diagnose.dns_query = lambda sv, iface="", source="", timeout=1.5: calls.append(("dns", sv, iface, source)) or True
    try:
        diagnose.run(snap, eth1)
        t.eq(calls, [("ping", "198.51.100.1", "eth1"), ("dns", "198.51.100.53", "eth1", "198.51.100.20")],
             "Diagnose eth1: the ping and the DNS query go through eth1, the query from eth1's own address")
        del calls[:]
        diagnose.run(snap, dev("ttyUSB0", "10.64.0.2", False, ip_iface="ppp0"))
        t.eq([c[2] for c in calls], ["ppp0", "ppp0"], "an adapter whose IP runs on another interface: probes use that one (ppp0)")
    finally:
        diagnose.ping, diagnose.dns_query = real_ping, real_dns

    # the stand-in answers per adapter: only eth0's network has a router at 198.51.100.1
    probe = os.path.join(W, "probe-h26.json")
    with open(probe, "w") as f:
        json.dump({"ping": {"198.51.100.1@eth0": True}, "dns": {"198.51.100.53@eth0": True}}, f)
    keep = {k: os.environ.get(k) for k in ("NFUA_NETWORK_PROBE", "NFUA_NETWORK_TEST_BUS", "DBUS_SYSTEM_BUS_ADDRESS")}
    os.environ.update(NFUA_NETWORK_PROBE=probe, NFUA_NETWORK_TEST_BUS="1",
                      DBUS_SYSTEM_BUS_ADDRESS="unix:path=%s/h26-no-bus" % W)
    try:
        st0, _ = diagnose.verdict(diagnose.run(snap, eth0))
        rows1 = diagnose.run(snap, eth1)
        st1, txt1 = diagnose.verdict(rows1)
        t.eq(st0, "ok", "two adapters: eth0 (its router answers) has no problem")
        t.ok(st1 == "fail" and "198.51.100.1 does not answer" in txt1,
             "two adapters: eth1's silent gateway is found, not hidden by eth0's answer", txt1)
        t.ok(any(r["check"] == "DNS" and r["status"] == "fail" for r in rows1), "two adapters: eth1's DNS server is silent too")
    finally:
        for k, v in keep.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    t.eq(diagnose.source_address(eth1, "198.51.100.53"), "198.51.100.20", "DNS source for an IPv4 server: the adapter's IPv4")
    t.eq(diagnose.source_address(eth1, "fe80::53"), "fe80::20", "DNS source for a link-local server: the adapter's link-local")
    t.eq(diagnose.source_address(eth1, "2001:db8::53"), "", "no global IPv6 on the adapter: no source for a global server")

    # the DNS socket, with a stand-in socket module that records what is done to it
    class FakeSock:
        def __init__(self, mod, fam):
            self.mod, self.fam, self.opts, self.bound, self.closed = mod, fam, [], None, False
            mod.made.append(self)

        def setsockopt(self, level, opt, val):
            if self.mod.refuse:
                raise OSError(self.mod.refuse, os.strerror(self.mod.refuse))
            self.opts.append((level, opt, val))

        def bind(self, addr):
            self.bound = addr

        def close(self):
            self.closed = True

    class FakeMod:
        AF_INET, AF_INET6, SOCK_DGRAM, SOL_SOCKET, SO_BINDTODEVICE = socket.AF_INET, socket.AF_INET6, 2, 1, 25

        def __init__(self, refuse=0):
            self.made, self.refuse = [], refuse

        def socket(self, fam, kind):
            return FakeSock(self, fam)

        def if_nametoindex(self, name):
            return 7

    m = FakeMod()
    sock, dest = diagnose.dns_socket("198.51.100.53", "eth1", "198.51.100.20", m)
    t.eq((sock.opts, sock.bound, dest), ([(1, 25, b"eth1\0")], ("198.51.100.20", 0), ("198.51.100.53", 53)),
         "DNS socket: tied to eth1 (SO_BINDTODEVICE) and bound to eth1's address")
    sock, dest = diagnose.dns_socket("fe80::53", "eth1", "fe80::20", m)
    t.eq((sock.fam, sock.bound, dest), (socket.AF_INET6, ("fe80::20", 0, 0, 7), ("fe80::53", 53, 0, 7)),
         "DNS socket to a link-local server: the adapter's index as scope on both ends")
    m = FakeMod(refuse=errno.EPERM)
    sock, dest = diagnose.dns_socket("198.51.100.53", "eth1", "198.51.100.20", m)
    t.eq((sock.opts, sock.bound), ([], ("198.51.100.20", 0)), "kernel refuses the device tie: the source address alone")
    m = FakeMod(refuse=errno.ENODEV)
    t.raises(OSError, lambda: diagnose.dns_socket("198.51.100.53", "eth1", "198.51.100.20", m),
             "the adapter is gone (ENODEV): no query through another adapter")
    t.ok(m.made[-1].closed, "the refused socket is closed")

    # a real round trip on the loopback adapter (nothing leaves this computer): a stand-in DNS server on 127.0.0.1
    srv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    srv.bind(("127.0.0.1", 0))
    srv.settimeout(3)
    seen = []

    def answer():
        try:
            data, peer = srv.recvfrom(512)
            seen.append(peer)
            srv.sendto(data[:2] + b"\x81\x80" + data[4:], peer)
        except OSError:
            pass
    th = threading.Thread(target=answer, daemon=True)
    th.start()
    ok = diagnose.dns_exchange("127.0.0.1", "lo", "127.0.0.1", timeout=2, port=srv.getsockname()[1])
    th.join(3)
    srv.close()
    t.ok(ok and seen and seen[0][0] == "127.0.0.1", "a real query tied to lo reaches a stand-in DNS server and its answer counts",
         str(seen))
    t.eq(diagnose.dns_exchange("127.0.0.1", "nfuanone0", "127.0.0.1", timeout=0.5, port=9),
         False, "an adapter that does not exist: no answer, no query through another adapter")


def logic_powersave():
    t.eq([wifi.powersave_word(v) for v in (0, 1, 2, 3)], ["default", "ignore", "off", "on"], "powersave words")
    t.eq([wifi.powersave_of_word(w) for w in ("default", "ignore", "off", "on", "disable", "Enable", "maybe", "")],
         [0, 1, 2, 3, 2, 3, None, None], "powersave words back to values (disable / enable too)")
    root = os.path.join(W, "nmconf-empty")
    os.makedirs(root, exist_ok=True)
    t.eq(wifi.powersave_default(root), (wifi.PS_IGNORE, ""), "no NetworkManager setting: its built-in default is ignore")
    root = fixture.write_nmconf(os.path.join(W, "nmconf1"), {
        "etc/NetworkManager/NetworkManager.conf": "[main]\nplugins=keyfile\n[connection]\nwifi.powersave = 2\n",
        "usr/lib/NetworkManager/conf.d/20-vendor.conf": "[connection]\nwifi.powersave=2\n",
        "etc/NetworkManager/conf.d/default-wifi-powersave-on.conf": "[connection]\nwifi.powersave = 3\n",
        "etc/NetworkManager/conf.d/90-one-card.conf": "[connection-card]\nmatch-device=interface-name:wlan9\n"
                                                      "wifi.powersave=2\n"})
    v, src = wifi.powersave_default(root)
    t.eq(v, wifi.PS_ENABLE, "the later conf.d file wins; a section for one device only is left out")
    t.ok(src.endswith("default-wifi-powersave-on.conf"), "the file that decides is named", src)
    root = fixture.write_nmconf(os.path.join(W, "nmconf2"), {
        "usr/lib/NetworkManager/conf.d/50-x.conf": "[connection]\nwifi.powersave=3\n",
        "etc/NetworkManager/conf.d/50-x.conf": "[connection]\nwifi.powersave=2\n[connection-first]\nwifi.powersave=1\n"})
    t.eq(wifi.powersave_default(root)[0], wifi.PS_IGNORE,
         "a file in /etc replaces the same name in /usr/lib; [connection-*] before plain [connection]")
    root = fixture.write_nmconf(os.path.join(W, "nmconf3"), {
        "etc/NetworkManager/conf.d/bad.conf": "[connection]\nwifi.powersave = loud\n",
        "etc/NetworkManager/conf.d/zero.conf": "[connection]\nwifi.powersave = 0\n"})
    t.eq(wifi.powersave_default(root)[0], wifi.PS_IGNORE, "a value that is not a number or says default changes nothing")
    os.environ["NFUA_NETWORK_NMCONF"] = os.path.join(W, "nmconf1")
    try:
        rows = wifi.powersave_items(0)
        t.eq([v for v, _ in rows], [0, 3, 2, 1], "choice order: default, on, off, driver")
        t.eq(rows[0][1], "Use the system default (here: on)", "the default row says what default means here")
        t.eq(wifi.powersave_items(7)[-1], (7, "Value 7 (set elsewhere)"), "an unknown value keeps its own row")
    finally:
        os.environ.pop("NFUA_NETWORK_NMCONF")
    t.ok("battery" in wifi.POWERSAVE_WHY and "drop" in wifi.POWERSAVE_WHY and "slower replies" in wifi.POWERSAVE_WHY,
         "the text names the trade-off: battery against latency and drop-outs")
    p = Profile.from_plain({"connection": {"id": "x", "type": "802-11-wireless"}, "802-11-wireless": {"ssid": b"x"}})
    t.eq(p.raw["802-11-wireless"].get("ssid").get_type_string(), "ay", "(sanity) ssid stays bytes")
    new = p.changed({"802-11-wireless": {"powersave": 2}})
    t.eq(new["802-11-wireless"]["powersave"].get_type_string(), "u", "powersave is written as uint32 (NM's type)")


def logic_regdomain():
    t.eq(regdomain.parse(fixture.IW_WORLD), ("00", "DFS-UNSET", []), "iw reg get: the world domain")
    c, dfs, phys = regdomain.parse(fixture.IW_SET)
    t.eq((c, dfs), ("DE", "DFS-ETSI"), "iw reg get: the global country")
    t.eq(phys, [{"phy": "phy#0", "country": "FR", "self_managed": True}], "iw reg get: a self-managed adapter's own domain")
    seen = []

    def run_ok(out, rc=0, err=""):
        def run(argv):
            seen.append(argv)
            return rc, out, err
        return run
    os.environ["NFUA_NETWORK_IW"] = "/nonexistent/stand-in-iw"
    try:
        r = regdomain.read(run_ok(fixture.IW_WORLD))
        t.eq(seen[-1], ["/nonexistent/stand-in-iw", "reg", "get"], "read() asks `iw reg get` only (read-only)")
        t.ok(r["available"] and r["world"] and r["country"] == "00", "00 reads as the world domain", r)
        t.ok("World (00)" in regdomain.summary(r) and "limit" in regdomain.summary(r), "the summary says it limits",
             regdomain.summary(r))
        r = regdomain.read(run_ok(fixture.IW_SET))
        t.ok(r["available"] and not r["world"], "a set country is not the world domain", r)
        t.ok("(FR)" in regdomain.summary(r), "a self-managed adapter's own country is what is shown", regdomain.summary(r))
        r = regdomain.read(run_ok("global\ncountry 00: DFS-UNSET\n\nphy#1 (self-managed)\ncountry 00: DFS-UNSET\n"))
        t.ok(r["world"], "a self-managed adapter on 00 is the world domain too")
        r = regdomain.read(run_ok("", 1, "command failed: No such file or directory (-2)\n"))
        t.ok(not r["available"] and "No such file" in r["error"], "iw failing: unknown, with its reason", r)
        t.ok(regdomain.summary(r).startswith("Unknown ("), "unknown is said as unknown")

        def boom(argv):
            raise OSError("no exec")
        t.ok(not regdomain.read(boom)["available"], "iw that cannot run: unknown, no exception")
    finally:
        os.environ.pop("NFUA_NETWORK_IW")
    n = len(seen)
    r = regdomain.read(run_ok(fixture.IW_WORLD))
    t.ok(not r["available"] and len(seen) == n, "inside a harness without a stand-in the real iw is never run", r)
    t.eq((regdomain.country_name("00"), regdomain.country_name("")), ("World", "Unknown"), "country names: 00, none")
    t.ok("needs the Hardware setup helper" in regdomain.CHANGE_NEEDS_HELPER,
         "without the helper Change… says it needs the Hardware setup helper")
    t.ok("administrator password" in regdomain.CHANGE_HOW, "with it, Change… says it asks the administrator password")
    t.ok(not hasattr(regdomain, "CHANGE_LATER"), "the old \"comes in a later update\" text is gone")
    from nfua_network.nm import NMError
    for bad in ("", "U", "UKR", "1A", None, "u1"):
        t.raises(NMError, lambda b=bad: regdomain.set_country(None, b), "a bad code %r is refused before any bus" % (bad,))
    t.eq((regdomain.HELPER_BUS, regdomain.HELPER_OBJ, regdomain.HELPER_IFACE),
         ("io.github.nfuaos.HwSetup1", "/io/github/nfuaos/HwSetup1", "io.github.nfuaos.HwSetup1"),
         "the helper's names are the hardware setup's")

    class Broken:
        def has_service(self, bus):
            raise RuntimeError("no bus")
    t.eq(regdomain.helper_ready(Broken()), False, "helper_ready: any error means not installed")


def logic_radio_tier():
    """Wave B2: the Airplane mode page's Wi-Fi / mobile broadband switches warn when they cut the connection."""
    from nfua_network import actions
    wifi_snap = {"devices": [{"kind": "wifi", "primary": True, "connection_id": "Home"}, {"kind": "ethernet"}]}
    wired_snap = {"devices": [{"kind": "ethernet", "primary": True, "connection_id": "Wired"}, {"kind": "wifi"}]}
    modem_snap = {"devices": [{"kind": "modem", "primary": True, "connection_id": "Mobile"}]}
    t.eq(actions.radio_tier(wifi_snap, "WirelessEnabled", False)[0], "red", "Wi-Fi off while Wi-Fi is primary: red")
    t.ok("Home" in actions.radio_tier(wifi_snap, "WirelessEnabled", False)[1], "... naming the connection")
    t.eq(actions.radio_tier(wifi_snap, "WirelessEnabled", True)[0], "none", "Wi-Fi on: no warning")
    t.eq(actions.radio_tier(wired_snap, "WirelessEnabled", False)[0], "none", "Wi-Fi off while wired is primary: none")
    t.eq(actions.radio_tier(wifi_snap, "WwanEnabled", False)[0], "none", "mobile broadband off while Wi-Fi is primary: none")
    t.eq(actions.radio_tier(modem_snap, "WwanEnabled", False)[0], "red", "mobile broadband off while it is primary: red")
    t.eq(actions.radio_tier({"devices": []}, "WirelessEnabled", False)[0], "none", "no primary device: none")
    from nfua_network.ui import look
    t.eq(look.amp("Cafe & Bar"), "Cafe && Bar", "dynamic label text: & doubled")


def logic_qrcode_and_vpn():
    from nfua_network import qrcode, vpnimport
    from nfua_network.ui import look
    t.eq(qrcode.wifi_payload("Home;Net\\1", "wpa-psk", "a:b,c\"d", True),
         'WIFI:T:WPA;S:Home\\;Net\\\\1;P:a\\:b\\,c\\"d;H:true;;',
         "QR Wi-Fi payload escapes special characters and marks hidden")
    t.eq(qrcode.wifi_payload("CafeOpen", "open", "", False),
         "WIFI:T:nopass;S:CafeOpen;;", "open Wi-Fi QR omits password")
    t.eq(wifi.qr_payload("Library", "wpa-psk", "books-and-more"),
         "WIFI:T:WPA;S:Library;P:books-and-more;;", "wifi.qr_payload formats WPA QR")
    m = qrcode.encode("WIFI:T:WPA;S:Library;P:books-and-more;;")
    n = len(m)
    t.ok(n in (25, 29, 33) and all(len(r) == n for r in m), "QR matrix is square (%dx%d)" % (n, n))
    # All three 7x7 finder cores have solid outer ring and 3x3 black center
    for r0, c0 in ((0, 0), (0, n - 7), (n - 7, 0)):
        t.ok(all(m[r0][c0 + dc] and m[r0 + 6][c0 + dc] for dc in range(7)), "finder (%d,%d) top/bottom black" % (r0, c0))
        t.ok(all(m[r0 + 2 + dr][c0 + 2 + dc] for dr in range(3) for dc in range(3)), "finder (%d,%d) 3x3 center" % (r0, c0))
    m_long = qrcode.encode("WIFI:T:WPA;S:" + ("X" * 60) + ";P:" + ("Y" * 60) + ";;")
    t.ok(len(m_long) >= 37, "longer payload steps up QR version cleanly (%d)" % len(m_long))
    img = qrcode.render_qimage(qrcode.encode("WIFI:T:WPA;S:Test;P:12345678;;"), module_px=4, quiet=2)
    t.ok(not img.isNull() and img.width() == img.height() and img.width() > 80, "QImage rendered (%dx%d)" % (img.width(), img.height()))
    t.eq(vpnimport.guess_text("[Interface]\nPrivateKey = abc\n[Peer]\nEndpoint = 198.51.100.1:51820\n"), "wireguard",
         "guess_text detects WireGuard")
    t.eq(vpnimport.guess_text("client\ndev tun\nremote 203.0.113.10 1194\n"), "openvpn",
         "guess_text detects OpenVPN")
    t.eq(vpnimport.guess_text("just plain notes\n"), "", "guess_text ignores non-VPN text")
    snap = {"devices": [
        {"iface": "lo", "kind": "loopback", "real": False, "state": 100, "primary": False, "ip4": {"addresses": [("127.0.0.1", 8)]}, "ip6": {"addresses": []}},
        {"iface": "wlan0", "kind": "wifi", "real": True, "state": 100, "primary": False, "connection_id": "Home",
         "ip4": {"addresses": [("203.0.113.20", 24)]}, "ip6": {"addresses": [("fe80::1", 64)]}},
        {"iface": "eth0", "kind": "ethernet", "real": True, "state": 100, "primary": True, "connection_id": "Wired",
         "ip4": {"addresses": [("192.0.2.50", 24)]}, "ip6": {"addresses": [("2001:db8::50", 64)]}},
    ]}
    t.eq(model.local_ip(snap), "192.0.2.50", "local_ip picks primary adapter IPv4")
    rows = model.local_ips(snap)
    t.eq([r["iface"] for r in rows], ["eth0", "wlan0"], "local_ips skips loopback and orders primary first")
    t.eq(model.device_ip(snap["devices"][1]), "203.0.113.20", "device_ip extracts device IPv4")
    t.eq(wifi.check_hotspot("MyHotspot", "", "")[0], "password", "check_hotspot rejects empty password by default")
    t.eq(wifi.check_hotspot("MyHotspot", "", "", allow_empty_password=True), None,
         "check_hotspot allows empty password only when keeping an unreadable existing key")
    t.eq(wifi.check_hotspot("MyHotspot", "short", "", allow_empty_password=True)[0], "password",
         "check_hotspot still rejects short non-empty passwords even when unreadable")


for fn in (logic_radio_tier, logic_ipv4_checks, logic_ipv6_checks, logic_changes, logic_plan, logic_wifi, logic_gate,
           logic_gate_uid_boundary, logic_link, logic_journal, logic_states, logic_icons, logic_diagnose_binding,
           logic_powersave, logic_regdomain, logic_qrcode_and_vpn):
    t.section(fn)
sys.exit(t.finish())
