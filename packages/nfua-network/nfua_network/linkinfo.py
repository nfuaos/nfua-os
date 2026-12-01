"""Read-only facts NetworkManager does not give: counters, duplex, link speed fallback, the adapter's
product name, and how long an address has been on an interface.

    stats(iface)         {"rx_bytes", "tx_bytes", "rx_packets", "tx_packets"} from /sys/class/net/<if>/statistics
    link(iface)          {"speed": Mb/s or None, "duplex": "full"|"half"|None, "carrier": bool|None, "operstate"}
    description(iface)   the adapter's product name from the udev database ("" when unknown)
    address_ages()       {iface: seconds since its oldest global address was added} (kernel netlink, cstamp)

$NFUA_NETWORK_SYSFS points everything at a stand-in folder (tests): <dir>/class/net/<if>/..., <dir>/udev/n<index>,
<dir>/address-ages.json and <dir>/uptime.
"""
import json
import os
import socket
import struct
import time


def _root():
    return os.environ.get("NFUA_NETWORK_SYSFS") or ""


def sysfs_root():
    """The stand-in /sys of a test ($NFUA_NETWORK_SYSFS), "" = the real one."""
    return _root()


def _read(path, default=None):
    try:
        with open(path) as f:
            return f.read().strip()
    except (OSError, ValueError):
        return default


def _net(iface, *parts):
    if not iface or "/" in iface or iface.startswith("."):
        return None
    base = os.path.join(_root() or "/sys", "class", "net", iface)
    return os.path.join(base, *parts)


def stats(iface):
    out = {}
    for k in ("rx_bytes", "tx_bytes", "rx_packets", "tx_packets", "rx_errors", "tx_errors"):
        p = _net(iface, "statistics", k)
        v = _read(p) if p else None
        try:
            out[k] = int(v) if v is not None else None
        except ValueError:
            out[k] = None
    return out


def link(iface):
    def num(name):
        p = _net(iface, name)
        v = _read(p) if p else None      # reading speed of a link that is down gives EINVAL: None
        try:
            return int(v)
        except (TypeError, ValueError):
            return None
    speed = num("speed")
    if speed is not None and speed <= 0:
        speed = None
    duplex = _read(_net(iface, "duplex")) if _net(iface) else None
    carrier = num("carrier")
    return {"speed": speed, "duplex": duplex if duplex in ("full", "half") else None,
            "carrier": None if carrier is None else bool(carrier),
            "operstate": _read(_net(iface, "operstate")) if _net(iface) else None}


def description(iface):
    """ID_MODEL_FROM_DATABASE / ID_MODEL of the udev record of the interface ("" when unknown)."""
    p = _net(iface, "ifindex")
    idx = _read(p) if p else None
    if not idx or not idx.isdigit():
        return ""
    db = os.path.join(_root(), "udev") if _root() else "/run/udev/data"
    vals = {}
    try:
        with open(os.path.join(db, "n" + idx)) as f:
            for line in f:
                if line.startswith("E:") and "=" in line:
                    k, v = line[2:].rstrip("\n").split("=", 1)
                    vals[k] = v
    except OSError:
        return ""
    vendor = vals.get("ID_VENDOR_FROM_DATABASE", "")
    model = vals.get("ID_MODEL_FROM_DATABASE") or vals.get("ID_MODEL", "").replace("_", " ")
    if model and vendor and not model.lower().startswith(vendor.split()[0].lower()):
        return "%s %s" % (vendor.split(" ")[0].rstrip(","), model)
    return model or vendor


def _uptime():
    v = _read(os.path.join(_root(), "uptime") if _root() else "/proc/uptime", "0")
    try:
        return float(v.split()[0])
    except (ValueError, IndexError):
        return 0.0


# ---- kernel addresses: RTM_GETADDR dump, IFA_CACHEINFO (cstamp: hundredths of a second since boot)
RTM_GETADDR, RTM_NEWADDR, NLMSG_DONE, NLMSG_ERROR = 22, 20, 3, 2
NLM_F_REQUEST, NLM_F_DUMP = 0x1, 0x300
IFA_ADDRESS, IFA_LOCAL, IFA_LABEL, IFA_CACHEINFO = 1, 2, 3, 6
RT_SCOPE_UNIVERSE = 0


def _dump_addresses():
    """[(ifindex, family, scope, cstamp_hundredths)] of the kernel's addresses (read-only netlink dump)."""
    out = []
    s = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, 0)   # NETLINK_ROUTE
    try:
        s.settimeout(1.0)
        s.bind((0, 0))
        req = struct.pack("=LHHLL", 16 + 8, RTM_GETADDR, NLM_F_REQUEST | NLM_F_DUMP, 1, 0) + struct.pack("=BBBBI", 0, 0, 0, 0, 0)
        s.send(req)
        done = False
        while not done:
            data = s.recv(65536)
            off = 0
            while off + 16 <= len(data):
                ln, typ, _fl, _seq, _pid = struct.unpack_from("=LHHLL", data, off)
                if ln < 16:
                    done = True
                    break
                if typ in (NLMSG_DONE, NLMSG_ERROR):
                    done = True
                    break
                if typ == RTM_NEWADDR:
                    fam, _plen, _flags, scope, idx = struct.unpack_from("=BBBBI", data, off + 16)
                    a = off + 16 + 8
                    cstamp = None
                    while a + 4 <= off + ln:
                        rlen, rtype = struct.unpack_from("=HH", data, a)
                        if rlen < 4:
                            break
                        if rtype == IFA_CACHEINFO and rlen >= 4 + 16:
                            _pref, _valid, cstamp, _tstamp = struct.unpack_from("=IIII", data, a + 4)
                        a += (rlen + 3) & ~3
                    if cstamp is not None:
                        out.append((idx, fam, scope, cstamp))
                off += (ln + 3) & ~3
    finally:
        s.close()
    return out


def address_ages():
    """{iface: seconds} for each interface with a global (scope universe) address: the age of the oldest one."""
    if _root():
        try:
            with open(os.path.join(_root(), "address-ages.json")) as f:
                return {k: float(v) for k, v in json.load(f).items()}
        except (OSError, ValueError):
            return {}
    try:
        rows = _dump_addresses()
    except OSError:
        return {}
    up = _uptime()
    names = {}
    try:
        for idx, name in socket.if_nameindex():
            names[idx] = name
    except OSError:
        pass
    out = {}
    for idx, _fam, scope, cstamp in rows:
        if scope != RT_SCOPE_UNIVERSE or idx not in names:
            continue
        age = max(0.0, up - cstamp / 100.0)
        name = names[idx]
        out[name] = max(out.get(name, 0.0), age)
    return out


def duration_text(seconds):
    """'1 day 03:04:05' / '03:04:05' (the counter of the Status dialog)."""
    if seconds is None:
        return ""
    s = int(seconds)
    d, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    hms = "%02d:%02d:%02d" % (h, m, s)
    if d:
        return "%d day%s %s" % (d, "" if d == 1 else "s", hms)
    return hms


def now():
    return time.time()


def hotspot_clients(iface, now_ts=None):
    """[(mac, ip, name)] of the devices on this computer's hotspot: NetworkManager's dnsmasq leases
    (/var/lib/NetworkManager/dnsmasq-<iface>.leases; $NFUA_NETWORK_SYSFS/leases/... in tests). Read-only."""
    if not iface or "/" in iface:
        return []
    base = os.path.join(_root(), "leases") if _root() else "/var/lib/NetworkManager"
    out = []
    now_ts = now_ts or time.time()
    try:
        with open(os.path.join(base, "dnsmasq-%s.leases" % iface)) as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 4:
                    try:
                        if int(parts[0]) and int(parts[0]) < now_ts:
                            continue
                    except ValueError:
                        pass
                    out.append((parts[1], parts[2], "" if parts[3] == "*" else parts[3]))
    except OSError:
        return []
    return out
