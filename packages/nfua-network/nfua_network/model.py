"""One read of everything NetworkManager knows, as plain dicts (the windows and --list --json use it).

    snap = snapshot(client)         {"running", "version", "state", "connectivity", "primary", "networking",
                                     "wireless": {"enabled", "hardware"}, "wwan": {...}, "devices": [...],
                                     "profiles": [...], "checkpoints": [...], "error"}
    find_device(snap, key) / find_profile(snap, key)   by object path, interface, uuid or name
    device_state_text(dev)          what the adapter list writes under a tile
"""
import ipaddress

from . import consts as K
from . import linkinfo
from .nm import NMError, plain  # noqa: F401


def _ip4(client, path):
    p = client.props(path, K.I_IP4) if path and path != K.NO_PATH else {}
    addrs = [(a.get("address"), int(a.get("prefix", 0))) for a in p.get("AddressData", []) if a.get("address")]
    dns = [d.get("address") for d in p.get("NameserverData", []) if d.get("address")]
    if not dns and p.get("Nameservers"):
        from .nm import u32_to_ip4
        dns = [u32_to_ip4(n) for n in p.get("Nameservers", [])]
    return {"addresses": addrs, "gateway": p.get("Gateway") or "", "dns": dns,
            "domains": list(p.get("Domains", [])), "searches": list(p.get("Searches", []))}


def _ip6(client, path):
    p = client.props(path, K.I_IP6) if path and path != K.NO_PATH else {}
    addrs = [(a.get("address"), int(a.get("prefix", 0))) for a in p.get("AddressData", []) if a.get("address")]
    dns = []
    for d in p.get("Nameservers", []):
        try:
            from .nm import bytes_to_ip6
            dns.append(bytes_to_ip6(d))
        except ValueError:
            pass
    return {"addresses": addrs, "gateway": p.get("Gateway") or "", "dns": dns,
            "domains": list(p.get("Domains", [])), "searches": list(p.get("Searches", []))}


def _dhcp(client, path, iface):
    if not path or path == K.NO_PATH:
        return {}
    opts = client.props(path, iface).get("Options", {})
    return {k: str(v) for k, v in opts.items()}


def security_of(flags, wpa, rsn):
    km = (wpa or 0) | (rsn or 0)
    if km & (K.SEC_KEY_MGMT_8021X | K.SEC_KEY_MGMT_EAP_SUITE_B_192):
        return "wpa-eap"
    if (rsn or 0) & K.SEC_KEY_MGMT_SAE and not km & K.SEC_KEY_MGMT_PSK:
        return "sae"
    if km & K.SEC_KEY_MGMT_PSK:
        return "wpa-psk"
    if km & (K.SEC_KEY_MGMT_OWE | K.SEC_KEY_MGMT_OWE_TM):
        return "owe"
    if (flags or 0) & K.AP_PRIVACY:
        return "wep"
    return "open"


def ssid_text(raw):
    if not raw:
        return ""
    try:
        return bytes(raw).decode("utf-8")
    except UnicodeDecodeError:
        return bytes(raw).decode("latin-1")


def bars(strength):
    """Signal bars 0..4 from NM's strength percent (the same steps as the familiar flyout)."""
    s = int(strength or 0)
    return 4 if s >= 75 else 3 if s >= 50 else 2 if s >= 25 else 1 if s > 5 else 0


def _ap(client, path):
    p = client.props(path, K.I_AP)
    return {"path": path, "ssid": ssid_text(p.get("Ssid")), "bssid": p.get("HwAddress", ""),
            "strength": int(p.get("Strength", 0)), "bars": bars(p.get("Strength", 0)),
            "frequency": int(p.get("Frequency", 0)), "max_bitrate": int(p.get("MaxBitrate", 0)),
            "security": security_of(p.get("Flags"), p.get("WpaFlags"), p.get("RsnFlags")),
            "mode": int(p.get("Mode", 2))}


def networks(aps, active_ap=None, profiles=()):
    """Access points grouped by SSID (strongest first), hidden ones apart, saved profiles marked."""
    by = {}
    saved = {}
    for pr in profiles:
        if pr.get("kind") == "wifi" and pr.get("ssid"):
            saved.setdefault(pr["ssid"], pr)
    for ap in aps:
        if not ap["ssid"]:
            continue
        cur = by.get(ap["ssid"])
        if cur is None or ap["strength"] > cur["strength"]:
            keep = dict(ap)
            keep["connected"] = bool(cur and cur.get("connected"))
            by[ap["ssid"]] = keep
        if active_ap and ap["path"] == active_ap:
            by[ap["ssid"]]["connected"] = True
    out = []
    for ssid, ap in by.items():
        ap.setdefault("connected", False)
        ap["saved"] = saved.get(ssid, {}).get("path")
        ap["band"] = "5 GHz" if ap["frequency"] >= 4900 and ap["frequency"] < 5900 else (
            "6 GHz" if ap["frequency"] >= 5900 else "2.4 GHz" if ap["frequency"] else "")
        out.append(ap)
    out.sort(key=lambda a: (not a["connected"], -a["strength"], a["ssid"].lower()))
    return out


def _profile_summary(client, path):
    pr = client.profile(path)
    p = {"path": path, "id": pr.id, "uuid": pr.uuid, "type": pr.type,
         "kind": K.PROFILE_KINDS.get(pr.type, pr.type or "other"),
         "interface": pr.get("connection", "interface-name", "") or "",
         "autoconnect": bool(pr.get("connection", "autoconnect", True)),
         "metered": int(pr.get("connection", "metered", 0) or 0),
         "ipv4": ip_settings(pr, "ipv4"), "ipv6": ip_settings(pr, "ipv6")}
    p["needs_secret"] = needs_secret(pr)
    if pr.type in ("vpn", "wireguard"):
        from . import vpnimport
        sm = vpnimport.summary(pr)
        p.update(vpn_kind=sm["kind"], server=sm["server"], full_tunnel=sm["full_tunnel"], auth=sm["auth"],
                 dns_leak=sm["dns_leak"], allow_lan=sm["allow_lan"], endpoints=sm["endpoints"])
    if pr.type == "802-11-wireless":
        p["ssid"] = ssid_text(pr.get("802-11-wireless", "ssid", b""))
        p["hidden"] = bool(pr.get("802-11-wireless", "hidden", False))
        p["security"] = pr.get("802-11-wireless-security", "key-mgmt", "") or "none"
        p["hotspot"] = pr.get("802-11-wireless", "mode", "") == "ap"
        p["band"] = pr.get("802-11-wireless", "band", "") or ""
        p["powersave"] = int(pr.get("802-11-wireless", "powersave", 0) or 0)
    try:
        flags = client.props(path, K.I_CONN)
        p["unsaved"] = bool(flags.get("Unsaved", False))
        p["file"] = bool(flags.get("Filename"))
    except NMError:
        pass
    return p


def needs_secret(pr):
    """True when the profile works only with a password or key (secured Wi-Fi, VPN, WireGuard, 802.1X):
    such a profile comes back from a backup without it."""
    if pr.has("802-1x") or pr.type in ("vpn", "wireguard", "gsm", "cdma", "pppoe"):
        return True
    if pr.type == "802-11-wireless":
        km = pr.get("802-11-wireless-security", "key-mgmt", "") or ""
        return bool(km) and km not in ("owe",)
    return False


def ip_settings(profile, fam):
    """The IP part of a profile as plain values: method, addresses [(addr, prefix)], gateway, dns, search,
    ignore_auto_dns, metric (-1 = automatic), may_fail."""
    from .nm import u32_to_ip4, bytes_to_ip6
    if not profile.has(fam):
        return {"method": "auto" if fam == "ipv4" else "auto", "addresses": [], "gateway": "", "dns": [],
                "search": [], "ignore_auto_dns": False, "metric": -1}
    addrs = []
    for a in profile.get(fam, "address-data", []) or []:
        if a.get("address"):
            addrs.append((str(a["address"]), int(a.get("prefix", 32 if fam == "ipv4" else 64))))
    if not addrs and profile.get(fam, "addresses"):
        for a in profile.get(fam, "addresses") or []:
            try:
                if fam == "ipv4":
                    addrs.append((u32_to_ip4(a[0]), int(a[1])))
                else:
                    addrs.append((bytes_to_ip6(a[0]), int(a[1])))
            except (ValueError, IndexError, TypeError):
                pass
    dns = []
    if profile.get(fam, "dns-data"):
        dns = [str(x) for x in profile.get(fam, "dns-data")]
    elif profile.get(fam, "dns"):
        for d in profile.get(fam, "dns"):
            try:
                dns.append(u32_to_ip4(d) if fam == "ipv4" else bytes_to_ip6(d))
            except (ValueError, TypeError):
                pass
    return {"method": profile.get(fam, "method", "auto") or "auto", "addresses": addrs,
            "gateway": profile.get(fam, "gateway", "") or "", "dns": dns,
            "search": [str(x) for x in (profile.get(fam, "dns-search", []) or [])],
            "ignore_auto_dns": bool(profile.get(fam, "ignore-auto-dns", False)),
            "metric": int(profile.get(fam, "route-metric", -1) if profile.get(fam, "route-metric") is not None else -1)}


def _device(client, path, actives, ages):
    d = client.props(path, K.I_DEVICE)
    kind = K.DEVICE_KINDS.get(int(d.get("DeviceType", 0)), "other")
    iface = d.get("Interface", "")
    dev = {"path": path, "iface": iface, "ip_iface": d.get("IpInterface", "") or iface, "kind": kind,
           "type": int(d.get("DeviceType", 0)), "driver": d.get("Driver", ""), "hw": d.get("HwAddress", ""),
           "state": int(d.get("State", 0)), "reason": int((d.get("StateReason") or (0, 0))[1]),
           "managed": bool(d.get("Managed", True)), "autoconnect": bool(d.get("Autoconnect", True)),
           "real": bool(d.get("Real", True)), "mtu": int(d.get("Mtu", 0)),
           "metered": int(d.get("Metered", 0)), "ip4_connectivity": int(d.get("Ip4Connectivity", 0)),
           "ip6_connectivity": int(d.get("Ip6Connectivity", 0)),
           "available": list(d.get("AvailableConnections", [])), "active": None, "connection": None,
           "connection_id": "", "uuid": "", "description": linkinfo.description(iface),
           "firmware_missing": bool(d.get("FirmwareMissing", False))}
    ac = d.get("ActiveConnection")
    if ac and ac != K.NO_PATH:
        a = actives.get(ac) or {}
        dev.update(active=ac, connection=a.get("connection"), connection_id=a.get("id", ""), uuid=a.get("uuid", ""),
                   active_state=a.get("state"), default4=a.get("default"), default6=a.get("default6"))
    on = dev["state"] >= K.IP_CONFIG and dev["state"] <= K.DEACTIVATING
    dev["ip4"] = _ip4(client, d.get("Ip4Config")) if on else {"addresses": [], "gateway": "", "dns": [], "domains": [], "searches": []}
    dev["ip6"] = _ip6(client, d.get("Ip6Config")) if on else {"addresses": [], "gateway": "", "dns": [], "domains": [], "searches": []}
    dev["dhcp4"] = _dhcp(client, d.get("Dhcp4Config"), K.I_DHCP4) if on else {}
    dev["dhcp6"] = _dhcp(client, d.get("Dhcp6Config"), K.I_DHCP6) if on else {}
    li = linkinfo.link(iface)
    if kind == "ethernet":
        w = client.props(path, K.I_WIRED)
        sp = int(w.get("Speed", 0) or 0)
        dev["speed"] = sp or li["speed"] or 0
        carrier = w.get("Carrier")
        dev["carrier"] = bool(carrier) if carrier is not None else bool(li["carrier"])
        dev["duplex"] = li["duplex"]
        dev["perm_hw"] = w.get("PermHwAddress", "")
    elif kind == "wifi":
        w = client.props(path, K.I_WIRELESS)
        dev["wifi_caps"] = int(w.get("WirelessCapabilities", 0) or 0)
        dev["ap_capable"] = bool(dev["wifi_caps"] & K.WIFI_CAP_AP)
        dev["wifi_mode"] = int(w.get("Mode", 2) or 2)
        dev["speed"] = int(w.get("Bitrate", 0) or 0) // 1000
        dev["active_ap"] = w.get("ActiveAccessPoint") if w.get("ActiveAccessPoint") != K.NO_PATH else None
        aps = []
        for ap in w.get("AccessPoints", []):
            try:
                aps.append(_ap(client, ap))
            except NMError:
                pass
        dev["aps"] = aps
        dev["last_scan"] = int(w.get("LastScan", -1))
        dev["carrier"] = dev["state"] == K.ACTIVATED
        dev["duplex"] = None
    else:
        dev["speed"] = li["speed"] or 0
        dev["carrier"] = li["carrier"]
        dev["duplex"] = li["duplex"]
    dev["stats"] = linkinfo.stats(dev["ip_iface"] or iface)
    dev["age"] = ages.get(dev["ip_iface"] or iface)
    dev["disabled"] = (dev["managed"] and not dev["autoconnect"] and dev["state"] in (K.DISCONNECTED, K.UNAVAILABLE)
                       and not dev["active"])
    return dev


def snapshot(client):
    snap = {"running": False, "version": "", "state": 0, "connectivity": 0, "primary": None, "networking": True,
            "wireless": {"enabled": False, "hardware": False}, "wwan": {"enabled": False, "hardware": False},
            "devices": [], "profiles": [], "checkpoints": [], "error": None}
    try:
        if not client.running():
            snap["error"] = "NetworkManager is not running"
            return snap
        root = client.props(K.ROOT, K.IFACE)
    except NMError as e:
        snap["error"] = e.message
        return snap
    snap.update(running=True, version=root.get("Version", ""), state=int(root.get("State", 0)),
                connectivity=int(root.get("Connectivity", 0)), networking=bool(root.get("NetworkingEnabled", True)),
                wireless={"enabled": bool(root.get("WirelessEnabled", False)),
                          "hardware": bool(root.get("WirelessHardwareEnabled", False))},
                wwan={"enabled": bool(root.get("WwanEnabled", False)), "hardware": bool(root.get("WwanHardwareEnabled", False))},
                checkpoints=list(root.get("Checkpoints", [])))
    prim = root.get("PrimaryConnection")
    actives = {}
    for ac in root.get("ActiveConnections", []):
        try:
            a = client.props(ac, K.I_ACTIVE)
        except NMError:
            continue
        actives[ac] = {"path": ac, "connection": a.get("Connection"), "id": a.get("Id", ""), "uuid": a.get("Uuid", ""),
                       "type": a.get("Type", ""), "state": int(a.get("State", 0)), "default": bool(a.get("Default")),
                       "default6": bool(a.get("Default6")), "vpn": bool(a.get("Vpn")), "devices": list(a.get("Devices", []))}
    snap["actives"] = list(actives.values())
    by_conn = {a["connection"]: a for a in actives.values()}
    snap["primary"] = prim if prim and prim != K.NO_PATH else None
    ages = linkinfo.address_ages()
    try:
        for path in client.devices():
            try:
                snap["devices"].append(_device(client, path, actives, ages))
            except NMError:
                pass      # a device that vanished while being read
        for path in client.profiles():
            try:
                snap["profiles"].append(_profile_summary(client, path))
            except NMError:
                pass
    except NMError as e:
        snap["error"] = e.message
    prof_by_path = {p["path"]: p for p in snap["profiles"]}
    for p in snap["profiles"]:
        a = by_conn.get(p["path"])
        p["active"] = a["path"] if a else None
        p["active_state"] = a["state"] if a else None
        if a and p.get("kind") in ("vpn", "wireguard"):
            dev = next((d for d in snap["devices"] if d.get("active") == a["path"]), None) or next(
                (d for d in snap["devices"] if d["path"] in a.get("devices", [])), None)
            if dev:
                p["device_iface"] = dev.get("ip_iface") or dev.get("iface") or ""
                p["stats"] = dev.get("stats") or {}
                p["ip4_live"] = dev.get("ip4") or {}
    for dev in snap["devices"]:
        dev["primary"] = bool(snap["primary"] and dev["active"] == snap["primary"])
        if dev["kind"] == "wifi":
            dev["networks"] = networks(dev.get("aps", []), dev.get("active_ap"), snap["profiles"])
        pr = prof_by_path.get(dev.get("connection"))
        if pr:
            dev["profile_kind"] = pr["kind"]
    snap["devices"].sort(key=lambda d: (d["kind"] in K.HIDDEN_KINDS, {"ethernet": 0, "wifi": 1}.get(d["kind"], 2), d["iface"]))
    return snap


def visible_devices(snap, show_hidden=False):
    return [d for d in snap["devices"] if show_hidden or (d["kind"] not in K.HIDDEN_KINDS and d["real"])]


def device_ip(dev):
    """Primary local IPv4 address (else first non-link-local IPv6 address) of one device, or ''."""
    if not dev:
        return ""
    ip4 = [a for a, _p in dev.get("ip4", {}).get("addresses", []) if a]
    if ip4:
        return ip4[0]
    ip6 = [a for a, _p in dev.get("ip6", {}).get("addresses", [])
           if a and not ipaddress.ip_address(a).is_link_local]
    return ip6[0] if ip6 else ""


def local_ips(snap):
    """Active non-hidden adapters with IPv4 / non-link-local IPv6 addresses (primary first)."""
    devs = [d for d in visible_devices(snap) if d["state"] == K.ACTIVATED]
    devs.sort(key=lambda d: (not d.get("primary"), d["kind"] not in ("ethernet", "wifi"), d["iface"]))
    out = []
    for d in devs:
        ip4 = [a for a, _p in d.get("ip4", {}).get("addresses", [])]
        ip6 = [a for a, _p in d.get("ip6", {}).get("addresses", []) if not ipaddress.ip_address(a).is_link_local]
        if ip4 or ip6:
            out.append({"iface": d["iface"], "kind": d["kind"], "name": d.get("connection_id") or d["iface"],
                        "primary": bool(d.get("primary")), "ip4": ip4, "ip6": ip6})
    return out


def local_ip(snap):
    """Primary local IPv4 address (else first active IPv4 / global IPv6 address), or ''."""
    rows = local_ips(snap)
    for r in rows:
        if r["ip4"]:
            return r["ip4"][0]
    for r in rows:
        if r["ip6"]:
            return r["ip6"][0]
    return ""


def find_device(snap, key):
    for d in snap["devices"]:
        if key in (d["path"], d["iface"], d["ip_iface"]):
            return d
    return None


def find_profile(snap, key):
    """By path, uuid, then name (connection id), then the interface it is active on or bound to."""
    for p in snap["profiles"]:
        if key in (p["path"], p["uuid"]):
            return p
    for p in snap["profiles"]:
        if p["id"] == key:
            return p
    d = find_device(snap, key)
    if d and d.get("connection"):
        for p in snap["profiles"]:
            if p["path"] == d["connection"]:
                return p
    for p in snap["profiles"]:
        if p["interface"] == key:
            return p
    return None


def profile_for_device(snap, dev):
    """The profile an adapter's Properties edit: the one in use, else one made for this interface, else one NM
    offers for it (Wi-Fi: only the one in use; a Wi-Fi profile belongs to a network, not to the adapter)."""
    if dev is None:
        return None
    if dev.get("connection"):
        return dev["connection"]
    if dev["kind"] == "wifi":
        return None
    want = {"ethernet": "802-3-ethernet"}.get(dev["kind"])
    bound = [p for p in snap["profiles"] if p["interface"] == dev["iface"] and (not want or p["type"] == want)]
    if bound:
        auto = [p for p in bound if p["autoconnect"]]
        return (auto or bound)[0]["path"]
    if dev.get("available"):
        return dev["available"][0]
    return None


def device_of_profile(snap, profile_path):
    for d in snap["devices"]:
        if d.get("connection") == profile_path:
            return d
    for d in snap["devices"]:
        if profile_path in d.get("available", []):
            return d
    return None


def kind_word(kind):
    return K.KIND_WORDS.get(kind, kind.capitalize() if kind else "Network adapter")


def device_state_text(dev):
    """The line under a tile in Network Connections."""
    s = dev["state"]
    if not dev["managed"] or s == K.UNMANAGED:
        return "Not managed"
    if dev.get("disabled"):
        return "Disabled"
    if s == K.ACTIVATED:
        return dev.get("connection_id") or "Connected"
    if s in K.ACTIVATING_STATES:
        return "Identifying…" if s >= K.IP_CONFIG else "Connecting…"
    if s == K.DEACTIVATING:
        return "Disconnecting…"
    if s == K.UNAVAILABLE:
        if dev["kind"] == "ethernet" and not dev.get("carrier"):
            return "Network cable unplugged"
        if dev["kind"] == "wifi":
            return "Wi-Fi is turned off"
        if dev.get("firmware_missing"):
            return "Driver firmware missing"
        return "Not available"
    if s == K.FAILED:
        return "Connection failed"
    if dev["kind"] == "wifi":
        return "Not connected"
    return "Disconnected"


def connectivity_text(n):
    return K.CONNECTIVITY_WORDS.get(int(n or 0), "Unknown")


def ip_connectivity_text(dev, fam):
    n = dev.get("ip4_connectivity" if fam == 4 else "ip6_connectivity", 0)
    has = dev.get("ip4" if fam == 4 else "ip6", {}).get("addresses")
    if not has:
        return "No network access"
    if fam == 6 and all(ipaddress.ip_address(a).is_link_local for a, _p in has):
        return "No network access"
    return {4: "Internet", 3: "No Internet access", 2: "Sign-in page (portal)", 1: "Local network"}.get(int(n), "Connected")


def prefix_to_mask(prefix):
    return str(ipaddress.IPv4Network("0.0.0.0/%d" % int(prefix)).netmask)


def speed_text(mbps):
    if not mbps:
        return ""
    if mbps >= 1000 and mbps % 1000 == 0:
        return "%d Gbps" % (mbps // 1000)
    if mbps >= 1000:
        return ("%.1f Gbps" % (mbps / 1000.0)).replace(".0 ", " ")
    return "%d Mbps" % mbps
