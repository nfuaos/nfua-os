"""Read-only checks of one adapter's connection, with plain advice. Nothing here changes anything; the
Diagnose window offers "Try reconnecting" separately (a change, gated and confirmed).

    rows = run(snap, dev, probe=None)      [{"check", "status": ok|warn|fail|skip, "text", "advice"}]
    verdict(rows)                          (status, sentence) for the top of the window

The gateway check sends one ping; the DNS check sends one query (the root zone's name servers) to each DNS
server. Both leave through the adapter being diagnosed (H-26, 2026-11-26: `ping -I <iface>`, link-local IPv6
with the adapter as scope; the DNS socket tied to the adapter and bound to its own address), never through
another adapter. A test sets $NFUA_NETWORK_PROBE to a JSON file {"ping": {ip: true}, "dns": {ip: true}} (keys
"ip@iface" answer only through that adapter; only honoured on the stand-in bus): no packet leaves the test then.
"""
import errno
import ipaddress
import json
import os
import random
import socket
import struct
import subprocess

from . import consts as K
from . import gate, model


def _standin():
    path = os.environ.get("NFUA_NETWORK_PROBE")
    if not path:
        return None
    if not gate.test_bus():
        return None
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _standin_answer(table, ip, iface):
    """The stand-in's answer: "ip@iface" (an answer through that adapter only) first, else "ip"."""
    table = table if isinstance(table, dict) else {}
    if iface and (ip + "@" + iface) in table:
        return bool(table[ip + "@" + iface])
    return bool(table.get(ip))


def _link_local6(ip):
    try:
        a = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return False
    return a.version == 6 and a.is_link_local


def ping_argv(ip, iface="", timeout=1.5):
    """The ping command for one probe through `iface` (H-26: with two adapters an unbound ping left through
    the other one): `-I iface`, and an IPv6 link-local address gets the interface as its scope (fe80::1%eth1),
    without which it cannot be reached at all."""
    argv = ["ping", "-n", "-c", "1", "-W", str(max(1, int(timeout)))]
    target = ip
    if iface:
        argv += ["-I", iface]
        if "%" not in ip and _link_local6(ip):
            target = ip + "%" + iface
    return argv + [target]


def ping(ip, iface="", timeout=1.5):
    s = _standin()
    if s is not None:
        return _standin_answer(s.get("ping"), ip, iface)
    if gate.in_harness():
        return False            # never a real packet from a test
    try:
        r = subprocess.run(ping_argv(ip, iface, timeout), capture_output=True, timeout=timeout + 2)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def source_address(dev, server):
    """The adapter's own address to send a DNS query to `server` from: the same family; for an IPv6 server a
    link-local source for a link-local server, else a global one. "" when the adapter has none."""
    try:
        a = ipaddress.ip_address(server.split("%")[0])
    except ValueError:
        return ""
    if a.version == 4:
        cands = [x for x, _p in (dev or {}).get("ip4", {}).get("addresses", [])]
        good = [x for x in cands if not ipaddress.ip_address(x).is_link_local]
        return (good or cands or [""])[0]
    cands = [x for x, _p in (dev or {}).get("ip6", {}).get("addresses", [])]
    want_ll = a.is_link_local
    good = [x for x in cands if ipaddress.ip_address(x.split("%")[0]).is_link_local == want_ll]
    return (good or [""])[0]


def dns_socket(server, iface="", source="", sockmod=socket):
    """(socket, destination) for one query to `server` through `iface` (H-26): the socket is tied to the
    adapter (SO_BINDTODEVICE; allowed without privileges on an unbound socket) and bound to the adapter's own
    address `source`, so neither the query nor the answer takes the other adapter. When the kernel refuses
    the device tie, the source address alone is used. An IPv6 link-local server gets the adapter as scope."""
    a = ipaddress.ip_address(server.split("%")[0])
    v6 = a.version == 6
    scope = 0
    if v6 and iface:
        try:
            scope = sockmod.if_nametoindex(iface)
        except OSError:
            scope = 0
    sock = sockmod.socket(sockmod.AF_INET6 if v6 else sockmod.AF_INET, sockmod.SOCK_DGRAM)
    try:
        if iface:
            try:
                sock.setsockopt(sockmod.SOL_SOCKET, getattr(sockmod, "SO_BINDTODEVICE", 25), iface.encode() + b"\0")
            except OSError as e:
                if e.errno not in (errno.EPERM, errno.EACCES) or not source:
                    raise                           # the adapter is gone (ENODEV) or no fallback
        if source:
            src = source.split("%")[0]
            sock.bind((src, 0, 0, scope if _link_local6(src) else 0) if v6 else (src, 0))
    except Exception:
        sock.close()
        raise
    if not v6:
        dest = (str(a), 53)
    elif a.is_link_local and not scope:
        dest = (server, 53)                         # no adapter: whatever scope the address names itself
    else:
        dest = (str(a), 53, 0, scope if a.is_link_local else 0)
    return sock, dest


def dns_exchange(server, iface="", source="", timeout=1.5, port=53, sockmod=socket):
    """One query for the root zone's NS records through `iface`; True when the server answers at all (any
    reply code but a refusal counts: the server is there and talks DNS). No gate here: callers gate."""
    try:
        sock, dest = dns_socket(server, iface, source, sockmod)
    except (OSError, ValueError):
        return False
    dest = (dest[0], port) + tuple(dest[2:])
    qid = random.randint(0, 0xFFFF)
    pkt = struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0) + b"\x00" + struct.pack(">HH", 2, 1)
    try:
        sock.settimeout(timeout)
        sock.sendto(pkt, dest)
        data, _src = sock.recvfrom(4096)
        if len(data) < 12:
            return False
        rid, flags = struct.unpack(">HH", data[:4])
        return bool(rid == qid and (flags & 0x8000) and (flags & 0x000F) != 5)
    except OSError:
        return False
    finally:
        sock.close()


def dns_query(server, iface="", source="", timeout=1.5):
    """One DNS probe of `server` through the adapter `iface` from its address `source` (see dns_exchange)."""
    s = _standin()
    if s is not None:
        return _standin_answer(s.get("dns"), server, iface)
    if gate.in_harness():
        return False
    return dns_exchange(server, iface, source, timeout)


def row(check, status, text, advice=""):
    return {"check": check, "status": status, "text": text, "advice": advice}


def run(snap, dev):
    rows = []
    if not snap.get("running"):
        rows.append(row("NetworkManager", "fail", "NetworkManager is not running.",
                        "Start it again (it runs as a system service), or restart the computer."))
        return rows
    rows.append(row("NetworkManager", "ok", "NetworkManager is running."))
    if dev is None:
        rows.append(row("Adapter", "fail", "The network adapter is not there any more.",
                        "Check that it is plugged in (USB) or enabled in the firmware settings."))
        return rows
    name = dev.get("connection_id") or dev["iface"]
    if not dev["managed"]:
        rows.append(row("Adapter", "fail", "%s is not managed by NetworkManager." % dev["iface"],
                        "Another program or a configuration file controls it."))
        return rows
    if dev.get("disabled"):
        rows.append(row("Adapter", "fail", "%s is disabled." % dev["iface"], "Enable it in Network Connections."))
        return rows
    if dev.get("firmware_missing"):
        rows.append(row("Adapter", "fail", "The driver's firmware for %s is missing." % dev["iface"],
                        "Install the firmware package for this adapter."))
        return rows
    rows.append(row("Adapter", "ok", "%s is present and enabled." % (dev.get("description") or dev["iface"])))
    st = dev["state"]
    if dev["kind"] == "ethernet":
        if not dev.get("carrier"):
            rows.append(row("Cable", "fail", "No network cable is connected to %s." % dev["iface"],
                            "Plug the cable in firmly at both ends, or try another cable or port."))
            return rows
        sp = model.speed_text(dev.get("speed"))
        rows.append(row("Cable", "ok", "The cable is connected%s." % ((" (" + sp + ")") if sp else "")))
    elif dev["kind"] == "wifi":
        if not snap["wireless"]["enabled"] or not snap["wireless"]["hardware"]:
            rows.append(row("Wi-Fi", "fail", "Wi-Fi is turned off.",
                            "Turn Wi-Fi on (and airplane mode off)." if snap["wireless"]["hardware"] else
                            "A switch or key on the computer turned the radio off."))
            return rows
        if st != K.ACTIVATED:
            reason = K.REASON_WORDS.get(dev.get("reason"), "")
            rows.append(row("Wi-Fi", "fail", "Not connected to a Wi-Fi network%s." % ((": " + reason) if reason else ""),
                            "Pick a network in the Wi-Fi list." if dev.get("reason") not in K.WRONG_KEY_REASONS else
                            "Check the network security key and connect again."))
            return rows
        rows.append(row("Wi-Fi", "ok", "Connected to \"%s\"." % name))
    if st in K.ACTIVATING_STATES:
        rows.append(row("Connection", "warn", "%s is still connecting." % name, "Wait a moment and run the check again."))
        return rows
    if st != K.ACTIVATED:
        reason = K.REASON_WORDS.get(dev.get("reason"), "")
        rows.append(row("Connection", "fail", "%s is not connected%s." % (dev["iface"], (": " + reason) if reason else ""),
                        "Connect it from Network Connections." if dev.get("reason") not in (5, 17) else
                        "The network's address service (DHCP) did not answer: restart the router, or set a fixed address."))
        return rows
    v4 = [a for a, _p in dev["ip4"]["addresses"]]
    v6g = [a for a, _p in dev["ip6"]["addresses"] if not ipaddress.ip_address(a).is_link_local]
    if not v4 and not v6g:
        rows.append(row("Address", "fail", "%s has no IP address." % dev["iface"],
                        "The network did not give an address: restart the router, or set a fixed address in IPv4 properties."))
        return rows
    if v4 and all(ipaddress.ip_address(a).is_link_local for a in v4) and not v6g:
        rows.append(row("Address", "fail", "Only an automatic private address (%s): no answer from the network's "
                        "address service." % v4[0], "Restart the router, or set a fixed address in IPv4 properties."))
        return rows
    rows.append(row("Address", "ok", "IP address %s." % ", ".join(v4 + v6g)))
    gw = dev["ip4"]["gateway"] or dev["ip6"]["gateway"]
    via = dev.get("ip_iface") or dev["iface"]      # every probe leaves through this adapter (H-26)
    if not gw:
        rows.append(row("Gateway", "warn", "No default gateway: only the local network can be reached.",
                        "Set the default gateway in IPv4 properties, or obtain the settings automatically."))
    elif ping(gw, via):
        rows.append(row("Gateway", "ok", "The default gateway %s answers." % gw))
    else:
        rows.append(row("Gateway", "fail", "The default gateway %s does not answer." % gw,
                        "Restart the router. If the address was set by hand, check the gateway address."))
    servers = dev["ip4"]["dns"] + dev["ip6"]["dns"]
    if not servers:
        rows.append(row("DNS", "warn", "No DNS server: names (web addresses) cannot be looked up.",
                        "Set a DNS server in IPv4 properties, or obtain it automatically."))
    else:
        good = [sv for sv in servers if dns_query(sv, via, source_address(dev, sv))]
        if good:
            rows.append(row("DNS", "ok", "DNS server %s answers." % ", ".join(good)))
        else:
            rows.append(row("DNS", "fail", "No DNS server answers (%s)." % ", ".join(servers),
                            "Check the DNS server addresses in IPv4 properties, or obtain them automatically."))
    c = snap.get("connectivity", 0)
    if dev.get("primary"):
        if c == K.CONN_FULL:
            rows.append(row("Internet", "ok", "The Internet can be reached."))
        elif c == K.CONN_PORTAL:
            rows.append(row("Internet", "warn", "A sign-in page stands between this network and the Internet.",
                            "Open a web browser and sign in."))
        elif c == K.CONN_UNKNOWN:
            rows.append(row("Internet", "skip", "Internet access is not checked on this computer."))
        else:
            rows.append(row("Internet", "fail", "No Internet access through this connection.",
                            "Restart the router and modem; check with the provider."))
    return rows


def verdict(rows):
    for r in rows:
        if r["status"] == "fail":
            return "fail", "Problem found: %s" % r["text"]
    for r in rows:
        if r["status"] == "warn":
            return "warn", "Something to look at: %s" % r["text"]
    return "ok", "No problem found."
