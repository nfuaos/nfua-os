"""Test plumbing: a PRIVATE bus (its own dbus-daemon in the test's work folder) used as the system bus, the
stand-in NetworkManager on it, and a stand-in /sys for link facts. Only for files that already passed
require_harness(); everything lives under $W (the harness's work folder).

    env = Standin.start(W, name="nm1", fixture=DEFAULT)    sets DBUS_SYSTEM_BUS_ADDRESS, NFUA_NETWORK_TEST_BUS,
                                                            NFUA_NETWORK_SYSFS in os.environ
    env.control({"op": "state"}) ; env.calls() ; env.stop_nm() (NM "not running") ; env.stop()
"""
import atexit
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# neutral stand-ins only (documentation ranges, locally administered MACs)
DEFAULT = {
    "leases": {
        "eth0": {"address": "192.0.2.50", "prefix": 24, "gateway": "192.0.2.1", "dns": ["192.0.2.53"],
                 "domain": "example.test", "address6": "2001:db8::50"},
        "eth1": {"address": "198.51.100.77", "prefix": 24, "gateway": "198.51.100.1", "dns": ["198.51.100.53"]},
        "wlan0": {"address": "203.0.113.20", "prefix": 24, "gateway": "203.0.113.1", "dns": ["203.0.113.53"]},
        "br0": {"address": "10.200.0.1", "prefix": 24},
    },
    "profiles": [
        {"id": "Wired connection 1", "kind": "ethernet", "interface": "eth0", "uuid": "11111111-1111-4111-8111-111111111111"},
        {"id": "Wired connection 2", "kind": "ethernet", "interface": "eth1", "uuid": "22222222-2222-4222-8222-222222222222"},
        {"id": "Office static", "kind": "ethernet", "interface": "eth1", "uuid": "33333333-3333-4333-8333-333333333333",
         "autoconnect": False,
         "ipv4": {"method": "manual", "addresses": ["198.51.100.10/24"], "gateway": "198.51.100.1",
                  "dns": ["198.51.100.53", "198.51.100.54"], "search": ["office.example"]}},
        {"id": "lo", "kind": "loopback", "interface": "lo", "uuid": "44444444-4444-4444-8444-444444444444",
         "ipv4": {"method": "manual", "addresses": ["127.0.0.1/8"]}},
        {"id": "Library Wi-Fi", "kind": "wifi", "ssid": "Library", "psk": "books-and-more",
         "uuid": "55555555-5555-4555-8555-555555555555"},
    ],
    "devices": [
        {"iface": "eth0", "kind": "ethernet", "speed": 1000, "carrier": True, "driver": "standin-e1", "active": "Wired connection 1",
         "hw": "02:00:00:00:10:01"},
        {"iface": "eth1", "kind": "ethernet", "speed": 0, "carrier": False, "driver": "standin-e1", "hw": "02:00:00:00:10:02"},
        {"iface": "wlan0", "kind": "wifi", "driver": "standin-wl", "hw": "02:00:00:00:20:01", "aps": [
            {"ssid": "HomeNet", "security": "wpa-psk", "strength": 82, "freq": 5180, "password": "correct horse"},
            {"ssid": "HomeNet", "security": "wpa-psk", "strength": 40, "freq": 2412, "password": "correct horse"},
            {"ssid": "CafeOpen", "security": "open", "strength": 55, "freq": 2437},
            {"ssid": "Neighbour", "security": "sae", "strength": 22, "freq": 2462, "password": "their-own-key"},
            {"ssid": "Library", "security": "wpa-psk", "strength": 61, "freq": 2412, "password": "books-and-more"},
            {"ssid": "Corp", "security": "wpa-eap", "strength": 45, "freq": 5240},
            {"ssid": "Hidden Lab", "security": "wpa-psk", "strength": 48, "freq": 2437, "password": "lab-secret-1",
             "hidden": True}]},
        {"iface": "lo", "kind": "loopback", "active": "lo", "hw": "00:00:00:00:00:00"},
    ],
}

SYSFS = {
    "eth0": {"speed": "1000", "duplex": "full", "carrier": "1", "operstate": "up", "ifindex": "2",
             "stats": {"rx_bytes": 123456789, "tx_bytes": 9876543, "rx_packets": 100200, "tx_packets": 50100},
             "udev": "E:ID_VENDOR_FROM_DATABASE=Example Networks Inc.\nE:ID_MODEL_FROM_DATABASE=Example Gigabit Adapter\n"},
    "eth1": {"speed": "-1", "duplex": "unknown", "carrier": "0", "operstate": "down", "ifindex": "3",
             "stats": {"rx_bytes": 0, "tx_bytes": 0, "rx_packets": 0, "tx_packets": 0},
             "udev": "E:ID_MODEL_FROM_DATABASE=Example Fast Ethernet\n"},
    "wlan0": {"carrier": "0", "operstate": "down", "ifindex": "4",
              "stats": {"rx_bytes": 0, "tx_bytes": 0, "rx_packets": 0, "tx_packets": 0},
              "udev": "E:ID_MODEL_FROM_DATABASE=Example Wireless AC\n"},
    "lo": {"carrier": "1", "operstate": "unknown", "ifindex": "1",
           "stats": {"rx_bytes": 5000, "tx_bytes": 5000, "rx_packets": 50, "tx_packets": 50}},
}


def write_sysfs(root, data=SYSFS, ages=None):
    for iface, d in data.items():
        base = os.path.join(root, "class", "net", iface)
        os.makedirs(os.path.join(base, "statistics"), exist_ok=True)
        for k in ("speed", "duplex", "carrier", "operstate", "ifindex"):
            if k in d:
                with open(os.path.join(base, k), "w") as f:
                    f.write(d[k] + "\n")
        for k, v in d.get("stats", {}).items():
            with open(os.path.join(base, "statistics", k), "w") as f:
                f.write("%d\n" % v)
        if d.get("udev"):
            os.makedirs(os.path.join(root, "udev"), exist_ok=True)
            with open(os.path.join(root, "udev", "n" + d["ifindex"]), "w") as f:
                f.write(d["udev"])
    with open(os.path.join(root, "address-ages.json"), "w") as f:
        json.dump(ages if ages is not None else {"eth0": 3725.0}, f)
    return root


class Standin:
    def __init__(self, work, name):
        self.work, self.name = work, name
        self.bus = self.nm = None
        self.addr = ""

    @classmethod
    def start(cls, work, name="nm", fixture=None, nm=True, step_ms=None, env=True):
        w = os.environ.get("W", "")
        assert w and os.path.realpath(work).startswith(os.path.realpath(w)), "work folder must be inside $W"
        s = cls(work, name)
        os.makedirs(work, exist_ok=True)
        sock = os.path.join(work, name + "-sysbus.sock")
        s.bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--nopidfile", "--address=unix:path=" + sock,
                                  "--print-address=1"], stdout=subprocess.PIPE, text=True)
        s.addr = s.bus.stdout.readline().strip()
        assert w in s.addr, s.addr
        s.fixture_path = os.path.join(work, name + "-fixture.json")
        with open(s.fixture_path, "w") as f:
            json.dump(fixture or DEFAULT, f)
        s.sysfs = write_sysfs(os.path.join(work, name + "-sys"))
        s.log = os.path.join(work, name + "-calls.log")
        if step_ms is not None:
            os.environ["FAKENM_STEP_MS"] = str(step_ms)
        if nm:
            s.start_nm()
        if env:
            s.use()
        atexit.register(s.stop)
        return s

    def use(self):
        os.environ["W"] = os.environ["W"]
        os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = self.addr
        os.environ["NFUA_NETWORK_TEST_BUS"] = "1"
        os.environ["NFUA_NETWORK_SYSFS"] = self.sysfs

    def env(self):
        return {"DBUS_SYSTEM_BUS_ADDRESS": self.addr, "NFUA_NETWORK_TEST_BUS": "1", "NFUA_NETWORK_SYSFS": self.sysfs}

    def start_nm(self):
        e = dict(os.environ, FAKENM_LOG=self.log)
        self.nm = subprocess.Popen([sys.executable, os.path.join(HERE, "fakenm.py"), self.addr, self.fixture_path],
                                   stdout=subprocess.PIPE, text=True, env=e)
        line = self.nm.stdout.readline().strip()
        assert line == "ready", "stand-in NetworkManager did not start: %r" % line

    def stop_nm(self):
        if self.nm and self.nm.poll() is None:
            self.nm.terminate()
            try:
                self.nm.wait(5)
            except subprocess.TimeoutExpired:
                self.nm.kill()
        self.nm = None
        time.sleep(0.1)

    def start_secrets(self):
        """A second private bus with the stand-in Secret Service (the keyring of the tests)."""
        sock = os.path.join(self.work, self.name + "-secretsbus.sock")
        self.sbus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--nopidfile", "--address=unix:path=" + sock,
                                      "--print-address=1"], stdout=subprocess.PIPE, text=True)
        self.saddr = self.sbus.stdout.readline().strip()
        assert os.environ["W"] in self.saddr, self.saddr
        self.secrets = subprocess.Popen([sys.executable, os.path.join(HERE, "fakekeyring.py"), self.saddr],
                                        stdout=subprocess.PIPE, text=True)
        assert self.secrets.stdout.readline().strip() == "ready", "stand-in keyring did not start"
        os.environ["NFUA_NETWORK_SECRETS_BUS"] = self.saddr
        return self.saddr

    def keyring(self, req):
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib
        c = Gio.DBusConnection.new_for_address_sync(
            self.saddr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
            None, None)
        try:
            r = c.call_sync("org.freedesktop.secrets", "/io/github/nfuaos/test/FakeSecrets", "io.github.nfuaos.test.FakeSecrets1",
                            "Control", GLib.Variant("(s)", (json.dumps(req),)), GLib.VariantType("(s)"),
                            Gio.DBusCallFlags.NONE, 5000, None)
        finally:
            c.close_sync(None)
        return json.loads(r.unpack()[0])

    def start_hwhelper(self, info=None, answer=""):
        """The stand-in hardware setup helper (tests/fakehwhelper.py) on this private bus. INFO: its GetInfo."""
        self.hw_state = os.path.join(self.work, self.name + "-hwhelper")
        os.makedirs(self.hw_state, exist_ok=True)
        with open(os.path.join(self.hw_state, "info.json"), "w") as f:
            json.dump(info if info is not None else HW_INFO, f)
        self.hw_answer(answer)
        self.hw = subprocess.Popen([sys.executable, os.path.join(HERE, "fakehwhelper.py"), self.addr, self.hw_state],
                                   stdout=subprocess.PIPE, text=True)
        assert self.hw.stdout.readline().strip() == "ready", "stand-in hardware setup helper did not start"

    def hw_answer(self, answer):
        with open(os.path.join(self.hw_state, "answer"), "w") as f:
            f.write(answer)

    def hw_calls(self):
        try:
            with open(os.path.join(self.hw_state, "calls.log")) as f:
                return [x for x in f.read().splitlines() if x]
        except (OSError, AttributeError):
            return []

    def stop_hwhelper(self):
        p = getattr(self, "hw", None)
        if p is not None and p.poll() is None:
            p.terminate()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
        self.hw = None
        time.sleep(0.1)

    def start_fwhelper(self, state=None, answer=""):
        """The stand-in nfua-firewall helper (tests/fakefwhelper.py) on this private bus."""
        self.fw_state = os.path.join(self.work, self.name + "-fwhelper")
        os.makedirs(self.fw_state, exist_ok=True)
        with open(os.path.join(self.fw_state, "state.json"), "w") as f:
            json.dump(state if state is not None else {
                "active": False, "allow_lan": True, "vpn_name": "", "interfaces": [], "endpoints": []}, f)
        self.fw_answer(answer)
        self.fw = subprocess.Popen([sys.executable, os.path.join(HERE, "fakefwhelper.py"), self.addr, self.fw_state],
                                   stdout=subprocess.PIPE, text=True)
        assert self.fw.stdout.readline().strip() == "ready", "stand-in firewall helper did not start"

    def fw_answer(self, answer):
        with open(os.path.join(self.fw_state, "answer"), "w") as f:
            f.write(answer)

    def fw_calls(self):
        try:
            with open(os.path.join(self.fw_state, "calls.log")) as f:
                return [x for x in f.read().splitlines() if x]
        except (OSError, AttributeError):
            return []

    def stop_fwhelper(self):
        p = getattr(self, "fw", None)
        if p is not None and p.poll() is None:
            p.terminate()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
        self.fw = None
        time.sleep(0.1)

    def stop(self):
        self.stop_fwhelper()
        self.stop_hwhelper()
        for p in (getattr(self, "secrets", None), getattr(self, "sbus", None)):
            if p is not None and p.poll() is None:
                p.terminate()
                try:
                    p.wait(5)
                except subprocess.TimeoutExpired:
                    p.kill()
        self.stop_nm()
        if self.bus and self.bus.poll() is None:
            self.bus.terminate()
            try:
                self.bus.wait(5)
            except subprocess.TimeoutExpired:
                self.bus.kill()
        self.bus = None

    def control(self, req):
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib
        c = Gio.DBusConnection.new_for_address_sync(
            self.addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
            None, None)
        try:
            r = c.call_sync("org.freedesktop.NetworkManager", "/io/github/nfuaos/test/FakeNM", "io.github.nfuaos.test.FakeNM1",
                            "Control", GLib.Variant("(s)", (json.dumps(req),)), GLib.VariantType("(s)"),
                            Gio.DBusCallFlags.NONE, 5000, None)
        finally:
            c.close_sync(None)
        return json.loads(r.unpack()[0])

    def state(self):
        return self.control({"op": "state"})

    def calls(self):
        return self.control({"op": "calls"})


def pump(seconds=0.3, until=None):
    """Run the GLib default context (signals, stand-in steps reach us) for up to SECONDS, or until until()."""
    from gi.repository import GLib
    ctx = GLib.MainContext.default()
    end = time.time() + seconds
    while time.time() < end:
        while ctx.pending():
            ctx.iteration(False)
        if until and until():
            return True
        time.sleep(0.01)
    return bool(until and until())


def wait_state(standin, check, seconds=3.0):
    end = time.time() + seconds
    st = None
    while time.time() < end:
        st = standin.state()
        if check(st):
            return st
        time.sleep(0.03)
    return st


def write_vpn_files(folder):
    """Neutral sample VPN files (documentation names, keys made of repeated bytes)."""
    import base64
    os.makedirs(folder, exist_ok=True)

    def key(b):
        return base64.b64encode(bytes([b]) * 32).decode()
    wg = os.path.join(folder, "wg-office.conf")
    with open(wg, "w") as f:
        f.write("[Interface]\nPrivateKey = %s\nAddress = 10.66.0.2/32, fd00:66::2/128\nDNS = 10.66.0.1\nListenPort = 51820\n\n"
                "[Peer]\nPublicKey = %s\nPresharedKey = %s\nEndpoint = vpn.example:51820\nAllowedIPs = 0.0.0.0/0, ::/0\n"
                "PersistentKeepalive = 25\n" % (key(1), key(2), key(3)))
    ovpn = os.path.join(folder, "office.ovpn")
    with open(ovpn, "w") as f:
        f.write("client\ndev tun\nproto udp\nremote vpn.example 1194\nresolv-retry infinite\nnobind\nauth-user-pass\n"
                "remote-cert-tls server\n<ca>\n-----BEGIN CERTIFICATE-----\n"
                "MIIBszCCAVmgAwIBAgIUStandInOnlyNotARealCertificateAAAAAAAAwCgYIKoZIzj0EAwIw\n"
                "-----END CERTIFICATE-----\n</ca>\n")
    split = os.path.join(folder, "lab-split.conf")
    with open(split, "w") as f:
        f.write("[Interface]\nPrivateKey = %s\nAddress = 10.77.0.2/32\n\n[Peer]\nPublicKey = %s\n"
                "Endpoint = 198.51.100.200:51820\nAllowedIPs = 10.77.0.0/16\n" % (key(4), key(5)))
    junk = os.path.join(folder, "notes.txt")
    with open(junk, "w") as f:
        f.write("this is not a VPN file\n")
    return {"wireguard": wg, "openvpn": ovpn, "split": split, "junk": junk}


HW_INFO = {"version": "1.0", "configured": None, "configured_in": None,
           "derived": {"country": "UA", "source": "time zone Europe/Kyiv"},
           "countries": ["00", "DE", "FR", "GB", "UA", "US"], "countries_from": "the wireless regulatory database",
           "iw": True, "file": "/etc/modprobe.d/nfua-regdom.conf"}

IW_WORLD = ("global\ncountry 00: DFS-UNSET\n\t(2402 - 2472 @ 40), (N/A, 20), (N/A)\n"
            "\t(5170 - 5250 @ 80), (N/A, 20), (N/A), AUTO-BW, PASSIVE-SCAN\n")
IW_SET = ("global\ncountry DE: DFS-ETSI\n\t(2400 - 2483 @ 40), (N/A, 20), (N/A)\n\n"
          "phy#0 (self-managed)\ncountry FR: DFS-ETSI\n\t(2402 - 2482 @ 40), (6, 22), (N/A)\n")


def write_iw(folder, output=IW_WORLD, rc=0):
    """A stand-in `iw` (only `reg get` is known): prints OUTPUT, exits RC, logs each call to <folder>/iw-calls.log.
    Sets $NFUA_NETWORK_IW (the program honours it only inside a harness). Returns the call log's path."""
    os.makedirs(folder, exist_ok=True)
    out, log, exe = (os.path.join(folder, n) for n in ("iw-output.txt", "iw-calls.log", "iw"))
    with open(out, "w") as f:
        f.write(output)
    with open(exe, "w") as f:
        f.write("#!/bin/sh\necho \"$*\" >> '%s'\n[ \"$1 $2\" = \"reg get\" ] || { echo 'stand-in iw: only reg get' >&2; "
                "exit 2; }\ncat '%s'\nexit %d\n" % (log, out, rc))
    os.chmod(exe, 0o755)
    os.environ["NFUA_NETWORK_IW"] = exe
    return log


def iw_calls(log):
    try:
        with open(log) as f:
            return [x for x in f.read().splitlines() if x]
    except OSError:
        return []


def write_nmconf(root, files):
    """A stand-in NetworkManager configuration tree: {relative path: text}. Returns ROOT."""
    for rel, text in files.items():
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
    return root
