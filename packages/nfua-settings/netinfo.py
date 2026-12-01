"""Network & Internet > Status: the reader. No Qt, read-only: it only asks NetworkManager
(`nmcli ... device show`, `nmcli ... general`; without nmcli: `ip -j`) and reads /sys/class/net.
Every command has a time limit and is abandoned when it hangs. Nothing here connects,
disconnects or changes an adapter, DNS, proxy or VPN.
"""
import json
import os
import re

import storage
import store
import wire  # noqa: F401  (finds nfua-common)
from nfua_common import fmt

CMD_TIMEOUT = 3.0
NM_FIELDS = ("GENERAL.DEVICE,GENERAL.TYPE,GENERAL.STATE,GENERAL.CONNECTION,GENERAL.PRODUCT,GENERAL.HWADDR,"
             "IP4.ADDRESS,IP4.GATEWAY,IP4.DNS,IP6.ADDRESS,IP6.GATEWAY,IP6.DNS")
KINDS = {"ethernet": "Ethernet", "wifi": "Wi-Fi", "802-11-wireless": "Wi-Fi", "802-3-ethernet": "Ethernet"}
INTERNET = {"full": (True, "You're connected to the Internet"),
            "limited": (False, "No Internet access (connected to a network only)"),
            "portal": (False, "No Internet access (the network asks for a sign-in page)"),
            "none": (False, "Not connected")}


def _root(p):
    return os.environ.get("NFUA_SETTINGS_ROOT", "") + p


def _sys(dev, name):
    try:
        with open(_root("/sys/class/net/%s/%s" % (dev, name)), encoding="utf-8") as f:
            return f.read().strip()
    except (OSError, ValueError):
        return ""


def _int(text):
    try:
        return int(text)
    except ValueError:
        return None


def _run(cmd):
    """Output text, or None when the program is missing, failed or gave no answer in time."""
    if not store.which(cmd[0]):
        return None
    rc, text = storage.run_abandon(cmd, CMD_TIMEOUT)
    return text if rc == 0 else None


def speed_text(mbps):
    if not mbps or mbps <= 0:
        return ""
    return "%s Gbps" % fmt.num(mbps / 1000.0, 1) if mbps >= 1000 else "%s Mbps" % fmt.num(mbps)


def state_text(code, raw, carrier, kind):
    if code == 100:
        return "Connected"
    if code == 20:
        return "Network cable unplugged" if (kind == "Ethernet" and carrier == "0") else "Not available"
    if code == 30:
        return "Not connected"
    if code == 10:
        return "Not managed by NetworkManager"
    if code is not None and 40 <= code <= 90:
        return "Connecting"
    if code == 110:
        return "Disconnecting"
    if code == 120:
        return "Connection failed"
    return raw.capitalize() if raw else "Unknown"


def _adapter(dev):
    return {"name": dev, "kind": "", "product": "", "state": "Unknown", "connected": False, "connection": "",
            "speed": "", "ipv4": [], "ipv6": [], "gateway": [], "dns": [], "mac": "", "rx": None, "tx": None}


def _finish(a, code=None, raw=""):
    """The /sys part: is it a real adapter, kind, link speed, traffic since the start."""
    dev = a["name"]
    if not os.path.exists(_root("/sys/class/net/%s/device" % dev)):
        return None                                   # loopback, bridges, tunnels: not adapters
    if not a["kind"]:
        a["kind"] = "Wi-Fi" if os.path.isdir(_root("/sys/class/net/%s/wireless" % dev)) else "Ethernet"
    carrier = _sys(dev, "carrier")
    a["state"] = state_text(code, raw, carrier, a["kind"])
    a["connected"] = code == 100 if code is not None else carrier == "1"
    if code is None:
        a["state"] = "Connected" if (carrier == "1" and a["ipv4"] + a["ipv6"]) else (
            "Network cable unplugged" if carrier == "0" and a["kind"] == "Ethernet" else "Not connected")
        a["connected"] = a["state"] == "Connected"
    a["speed"] = speed_text(_int(_sys(dev, "speed"))) if carrier == "1" else ""
    a["mac"] = (a["mac"] or _sys(dev, "address")).upper()
    a["rx"], a["tx"] = _int(_sys(dev, "statistics/rx_bytes")), _int(_sys(dev, "statistics/tx_bytes"))
    return a


def from_nmcli(text):
    """Adapters from `nmcli -t -f <NM_FIELDS> device show` (blocks divided by empty lines)."""
    out = []
    for block in re.split(r"\n\s*\n", text.strip()):
        f = {}
        for line in block.splitlines():
            key, sep, val = line.partition(":")
            if sep:
                f.setdefault(re.sub(r"\[\d+\]$", "", key.strip()), []).append(val.strip())
        dev = (f.get("GENERAL.DEVICE") or [""])[0]
        if not dev:
            continue
        one = lambda k: (f.get(k) or [""])[0]         # noqa: E731
        a = _adapter(dev)
        a["kind"] = KINDS.get(one("GENERAL.TYPE"), "")
        if not a["kind"] and one("GENERAL.TYPE") not in ("", "ethernet", "wifi"):
            continue                                  # loopback, bridge, tun, ...
        a["product"], a["connection"], a["mac"] = one("GENERAL.PRODUCT"), one("GENERAL.CONNECTION"), one("GENERAL.HWADDR")
        a["ipv4"] = [v for v in f.get("IP4.ADDRESS", []) if v]
        a["ipv6"] = [v for v in f.get("IP6.ADDRESS", []) if v]
        a["gateway"] = [v for v in f.get("IP4.GATEWAY", []) + f.get("IP6.GATEWAY", []) if v and v != "--"]
        a["dns"] = [v for v in f.get("IP4.DNS", []) + f.get("IP6.DNS", []) if v]
        m = re.match(r"(\d+)\s*\((.*)\)\s*$", one("GENERAL.STATE"))
        a = _finish(a, int(m.group(1)) if m else None, m.group(2) if m else one("GENERAL.STATE"))
        if a:
            out.append(a)
    return out


def from_ip(addr_json, route_json):
    """Adapters from `ip -j addr` and `ip -j route show default` (no NetworkManager)."""
    try:
        links, routes = json.loads(addr_json or "[]"), json.loads(route_json or "[]")
    except ValueError:
        return []
    dns = re.findall(r"^nameserver\s+(\S+)", _read(_root("/etc/resolv.conf")), re.M)
    out = []
    for ln in links:
        a = _adapter(ln.get("ifname", ""))
        a["mac"] = ln.get("address", "")
        for ad in ln.get("addr_info", []):
            a["ipv4" if ad.get("family") == "inet" else "ipv6"].append("%s/%s" % (ad.get("local"), ad.get("prefixlen")))
        a["gateway"] = [r["gateway"] for r in routes if r.get("dev") == a["name"] and r.get("gateway")]
        a["dns"] = dns if a["gateway"] else []
        a = _finish(a)
        if a:
            out.append(a)
    return out


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def hostname():
    return _read(_root("/etc/hostname")).strip() or os.uname().nodename


def collect(with_shares=True):
    d = {"host": hostname(), "adapters": [], "internet": None, "status": "", "source": "", "error": "",
         "network": "", "shares": []}
    text = _run(["nmcli", "-t", "-f", NM_FIELDS, "device", "show"])
    if text is not None:
        d["source"] = "NetworkManager"
        d["adapters"] = from_nmcli(text)
        conn = (_run(["nmcli", "-t", "-f", "CONNECTIVITY", "general"]) or "").strip().lower()
        if conn in INTERNET:
            d["internet"], d["status"] = INTERNET[conn]
    else:
        addr = _run(["ip", "-j", "addr"])
        if addr is None:
            d["error"] = "The network could not be read: nmcli and ip gave no answer within %s seconds." % fmt.num(CMD_TIMEOUT)
        else:
            d["source"] = "ip"
            d["adapters"] = from_ip(addr, _run(["ip", "-j", "route", "show", "default"]))
    d["adapters"].sort(key=lambda a: (not a["connected"], a["kind"] != "Ethernet", a["name"]))
    up = [a for a in d["adapters"] if a["connected"]]
    if not d["status"]:
        if not up:
            d["internet"], d["status"] = False, "Not connected"
        elif any(a["gateway"] for a in up):
            d["status"] = "Connected to a network (whether the Internet answers was not checked)"
        else:
            d["internet"], d["status"] = False, "No Internet access (connected to a network only)"
    if up:
        d["network"] = up[0]["connection"] or up[0]["name"]
    if with_shares:
        try:
            d["shares"] = storage.shares()
        except Exception as e:                        # the shares block must never take the page down
            d["shares"], d["error"] = [], d["error"] or "Network shares could not be read: %s" % e
    return d


if __name__ == "__main__":
    print(json.dumps(collect(), indent=1))
