"""IPv4 / IPv6 properties: the form a dialog edits, checks of every field, and the profile changes it means.

    form = form_of(profile_ip_settings, fam=4)       {"auto": bool, "addresses": [(addr, prefix)], "gateway",
                                                      "dns_auto": bool, "dns": [...], "search": [...],
                                                      "metric": -1|n, "method_other": "" | "shared" ...}
    problems = check(form, fam)                       [(field, text, level)] level "error" (blocks OK) or "warn"
    changes = changes_of(form, fam)                   {"ipv4": {key: value | DELETE}} for nm.Profile.changed()
    p = plan(profile, raw_new, device, snap)          {"diff": [(key, old, new)], "tier": "red"|"yellow"|"none",
                                                       "why": text, "active": bool}

Semantics (the familiar dialog on NetworkManager):
  Obtain an IP address automatically   -> method auto (IPv6: auto = router advertisements + DHCPv6), no static
                                          addresses, no gateway
  Use the following IP address          -> method manual, address-data, gateway
  Obtain DNS server address automatically -> dns empty, ignore-auto-dns false
  Use the following DNS server addresses  -> dns = the list, ignore-auto-dns true (also with an automatic address)
  The item unticked in Properties       -> method disabled
"""
import ipaddress
import re

from .nm import DELETE, ip4_to_u32, ip6_to_bytes

LABEL_RE = re.compile(r"^(?!-)[A-Za-z0-9-]{1,63}(?<!-)$")


def form_of(ip, fam):
    m = ip.get("method", "auto")
    other = "" if m in ("auto", "manual", "disabled", "ignore") else m      # dhcp (IPv6), shared, link-local ...
    dns = list(ip.get("dns", []))
    return {"auto": m != "manual", "addresses": list(ip.get("addresses", [])), "gateway": ip.get("gateway", ""),
            "dns_auto": not dns, "dns": dns,
            # servers set in the profile AND the ones the network offers (NM can do both; the dialog keeps it)
            "dns_also_auto": bool(dns) and not ip.get("ignore_auto_dns", False) and m != "manual",
            "search": list(ip.get("search", [])), "metric": int(ip.get("metric", -1)),
            "enabled": m not in ("disabled", "ignore"), "method_other": other, "method": m}


def parse_mask(text):
    """A dotted mask ("255.255.255.0") or a prefix ("24", "/24") -> prefix, or raise ValueError."""
    t = (text or "").strip().lstrip("/")
    if not t:
        raise ValueError("Enter a subnet mask.")
    if t.isdigit():
        n = int(t)
        if not 1 <= n <= 32:
            raise ValueError("A prefix length is between 1 and 32.")
        return n
    try:
        mask = ipaddress.IPv4Address(t)
    except ValueError:
        raise ValueError("%s is not a subnet mask." % t)
    bits = bin(int(mask))[2:].zfill(32)
    if "01" in bits:
        raise ValueError("%s is not a valid subnet mask: its ones must come first." % t)
    n = bits.count("1")
    if n == 0:
        raise ValueError("A subnet mask of 0.0.0.0 is not allowed.")
    return n


def parse_prefix6(text):
    t = (text or "").strip().lstrip("/")
    if not t.isdigit() or not 1 <= int(t) <= 128:
        raise ValueError("A subnet prefix length is a number from 1 to 128.")
    return int(t)


def check_address(text, fam, what="IP address"):
    """The address object, or raise ValueError with a sentence the dialog shows."""
    t = (text or "").strip()
    if not t:
        raise ValueError("Enter the %s." % what)
    try:
        a = ipaddress.IPv4Address(t) if fam == 4 else ipaddress.IPv6Address(t.split("%")[0])
    except ValueError:
        raise ValueError("%s is not a valid IPv%d address." % (t, fam))
    if a.is_unspecified:
        raise ValueError("%s cannot be used as an %s." % (t, what))
    if a.is_multicast:
        raise ValueError("%s is a multicast address and cannot be used as an %s." % (t, what))
    if a.is_loopback:
        raise ValueError("%s is the computer's own loopback address." % t)
    if fam == 4 and (a.is_reserved or t == "255.255.255.255"):
        raise ValueError("%s is a reserved address." % t)
    return a


def check(form, fam):
    """Every problem of the form: [(field, text, level)]. Fields: address<i>, prefix<i>, gateway, dns<i>,
    search<i>, metric, form."""
    out = []
    if not form.get("enabled", True):
        return out
    nets = []
    if not form.get("auto"):
        if not form.get("addresses"):
            out.append(("address0", "Enter an IP address, or choose to obtain one automatically.", "error"))
        seen = set()
        for i, (addr, prefix) in enumerate(form.get("addresses", [])):
            try:
                a = check_address(addr, fam)
            except ValueError as e:
                out.append(("address%d" % i, str(e), "error"))
                continue
            if fam == 4 and a.is_link_local:
                out.append(("address%d" % i, "%s is an automatic private address (169.254.x.x); a fixed address "
                            "should come from your network's range." % a, "warn"))
            try:
                p = int(prefix)
                if not (1 <= p <= (32 if fam == 4 else 128)):
                    raise ValueError
            except (TypeError, ValueError):
                out.append(("prefix%d" % i, "The subnet mask is not valid." if fam == 4 else
                            "The subnet prefix length is not valid.", "error"))
                continue
            net = ipaddress.ip_network("%s/%d" % (a, p), strict=False)
            if fam == 4 and p <= 30 and a in (net.network_address, net.broadcast_address):
                which = "the network's own address" if a == net.network_address else "the network's broadcast address"
                out.append(("address%d" % i, "%s is %s for this subnet mask; choose another address." % (a, which), "error"))
                continue
            if str(a) in seen:
                out.append(("address%d" % i, "%s is in the list twice." % a, "error"))
            seen.add(str(a))
            nets.append((a, net))
        gw = (form.get("gateway") or "").strip()
        if gw:
            try:
                g = check_address(gw, fam, "default gateway")
                if any(g == a for a, _n in nets):
                    out.append(("gateway", "The default gateway cannot be this computer's own address.", "error"))
                elif nets and not any(g in n for _a, n in nets) and not (fam == 6 and g.is_link_local):
                    out.append(("gateway", "The default gateway %s is not in the same network as the address. "
                                "The connection may not reach other networks." % g, "warn"))
            except ValueError as e:
                out.append(("gateway", str(e), "error"))
        elif nets:
            out.append(("gateway", "No default gateway: this computer will only reach its own network.", "warn"))
    if not form.get("dns_auto"):
        dns = [d for d in form.get("dns", []) if (d or "").strip()]
        if not dns:
            out.append(("dns0", "Enter at least one DNS server, or choose to obtain the DNS server address "
                        "automatically.", "error"))
        seen = set()
        for i, d in enumerate(form.get("dns", [])):
            if not (d or "").strip():
                continue
            try:
                a = check_address(d, fam, "DNS server")
            except ValueError as e:
                out.append(("dns%d" % i, str(e), "error"))
                continue
            if str(a) in seen:
                out.append(("dns%d" % i, "%s is in the list twice." % a, "warn"))
            seen.add(str(a))
    for i, s in enumerate(form.get("search", [])):
        s = (s or "").strip().rstrip(".")
        if not s:
            continue
        if len(s) > 253 or not all(LABEL_RE.match(x) for x in s.split(".")):
            out.append(("search%d" % i, "%s is not a valid DNS suffix (letters, digits, hyphens and dots)." % s, "error"))
    m = form.get("metric", -1)
    try:
        m = int(m)
        if m != -1 and not 0 <= m <= 4294967295:
            raise ValueError
    except (TypeError, ValueError):
        out.append(("metric", "The interface metric is a number from 0 to 4294967295 (or automatic).", "error"))
    return out


def errors(problems):
    return [p for p in problems if p[2] == "error"]


def changes_of(form, fam):
    sec = "ipv4" if fam == 4 else "ipv6"
    c = {}
    if not form.get("enabled", True):
        c["method"] = "disabled"
        c["address-data"] = DELETE
        c["gateway"] = DELETE
        return {sec: c}
    if form.get("auto"):
        if form.get("method_other"):
            c["method"] = form["method_other"]
        else:
            c["method"] = "auto"
        if form.get("method") == "manual":         # from fixed to automatic: the fixed address goes
            c["address-data"] = []
            c["gateway"] = DELETE
        # else: extra fixed addresses NM keeps next to an automatic one stay as they are
    else:
        c["method"] = "manual"
        c["address-data"] = [{"address": str(ipaddress.ip_address(a.strip().split("%")[0])), "prefix": int(p)}
                             for a, p in form.get("addresses", [])]
        gw = (form.get("gateway") or "").strip()
        c["gateway"] = str(ipaddress.ip_address(gw.split("%")[0])) if gw else DELETE
    if form.get("dns_auto"):
        c["dns"] = []
        c["ignore-auto-dns"] = False
        c["dns-data"] = DELETE
    else:
        servers = [str(ipaddress.ip_address(d.strip())) for d in form.get("dns", []) if (d or "").strip()]
        c["dns"] = [ip4_to_u32(s) for s in servers] if fam == 4 else [ip6_to_bytes(s) for s in servers]
        c["ignore-auto-dns"] = not (form.get("auto") and form.get("dns_also_auto"))
        c["dns-data"] = DELETE
    c["dns-search"] = [s.strip().rstrip(".") for s in form.get("search", []) if (s or "").strip()]
    c["route-metric"] = int(form.get("metric", -1))
    return {sec: c}


def merge(*parts):
    out = {}
    for p in parts:
        for sec, keys in p.items():
            out.setdefault(sec, {}).update(keys)
    return out


# ---- what a change means for the running connection
CUT_KEYS = {("ipv4", "method"), ("ipv4", "address-data"), ("ipv4", "gateway"), ("ipv6", "method"),
            ("ipv6", "address-data"), ("ipv6", "gateway"), ("connection", "interface-name"),
            ("802-3-ethernet", "auto-negotiate"), ("802-3-ethernet", "speed"), ("802-3-ethernet", "duplex"),
            ("802-3-ethernet", "cloned-mac-address"), ("802-11-wireless", "ssid"),
            ("802-11-wireless-security", "key-mgmt"), ("802-11-wireless-security", "psk")}
QUIET_KEYS = {("connection", "id"), ("connection", "autoconnect"), ("connection", "metered"),
              ("connection", "timestamp"), ("connection", "lldp")}


DEFAULTS = {}         # NetworkManager's value when a key is missing (a write of the default is no change)
for _f in ("ipv4", "ipv6"):
    DEFAULTS.update({(_f, "ignore-auto-dns"): False, (_f, "route-metric"): -1, (_f, "may-fail"): True,
                     (_f, "never-default"): False, (_f, "dns-search"): [], (_f, "dns"): [], (_f, "address-data"): []})
DEFAULTS.update({("connection", "autoconnect"): True, ("connection", "metered"): 0, ("802-3-ethernet", "mtu"): 0,
                 ("802-11-wireless", "hidden"): False})


def diff(old_raw, new_raw):
    from .nm import plain
    out = []
    for sec in sorted(set(old_raw) | set(new_raw)):
        a, b = old_raw.get(sec, {}), new_raw.get(sec, {})
        for k in sorted(set(a) | set(b)):
            va, vb = a.get(k), b.get(k)
            if va is None and vb is None:
                continue
            if va is not None and vb is not None and va.equal(vb):
                continue
            pa, pb = (plain(va) if va is not None else None), (plain(vb) if vb is not None else None)
            dflt = DEFAULTS.get((sec, k))
            if (pa if pa is not None else dflt) == (pb if pb is not None else dflt):
                continue
            if _empty(pa) and _empty(pb):
                continue
            out.append(("%s.%s" % (sec, k), pa, pb))
    return out


def _empty(v):
    return v is None or v == [] or v == {} or v == b""


def plan(profile, new_raw, device=None, snap=None):
    """The diff and its warning tier. red = the connection in use can be cut; yellow = names or tuning only;
    none = the profile is not in use or nothing that matters changes."""
    d = diff(profile.raw, new_raw)
    active = bool(device and device.get("connection") == profile.path and device.get("active"))
    keys = {tuple(x[0].split(".", 1)) for x in d}
    primary = bool(device and device.get("primary"))
    tier, why = "none", ""
    if not d:
        why = "Nothing changes."
    elif not active:
        why = ("The connection \"%s\" is not in use: the new settings are saved and take effect the next time it "
               "connects. A copy of the old settings is kept." % profile.id)
    elif keys & CUT_KEYS:
        tier = "red"
        why = ("The connection \"%s\" is in use%s. Wrong settings cut this computer off the network: other "
               "computers, shared folders and the Internet stop answering until the settings are set back. "
               "You get 30 seconds to keep the new settings; without an answer the old ones come back."
               % (profile.id, " and carries this computer's Internet traffic" if primary else ""))
    elif keys - QUIET_KEYS:
        tier = "yellow"
        why = ("The connection \"%s\" is in use. Wrong DNS servers stop names from working (web pages, devices by "
               "name); addresses keep working. You get 30 seconds to keep the new settings." % profile.id)
    else:
        why = "The change does not interrupt the connection \"%s\"." % profile.id
    return {"diff": d, "tier": tier, "why": why, "active": active, "profile": profile.id, "uuid": profile.uuid}


def summary(ip, fam):
    """Two short lines for the Ethernet page: IP assignment and DNS assignment."""
    m = ip.get("method", "auto")
    if m in ("disabled", "ignore"):
        return ("Off", "")
    a = ("Automatic (DHCP)" if fam == 4 else "Automatic") if m in ("auto", "dhcp") else "Manual" if m == "manual" else m.capitalize()
    d = "Manual" if (ip.get("dns") and (ip.get("ignore_auto_dns") or m == "manual")) else "Automatic"
    return (a, d)


KEY_WORDS = {
    "ipv4.method": "IPv4 address setting", "ipv4.address-data": "IPv4 address", "ipv4.gateway": "IPv4 default gateway",
    "ipv4.dns": "IPv4 DNS servers", "ipv4.dns-search": "IPv4 DNS suffixes", "ipv4.route-metric": "IPv4 interface metric",
    "ipv6.method": "IPv6 address setting", "ipv6.address-data": "IPv6 address", "ipv6.gateway": "IPv6 default gateway",
    "ipv6.dns": "IPv6 DNS servers", "ipv6.dns-search": "IPv6 DNS suffixes", "ipv6.route-metric": "IPv6 interface metric",
    "connection.id": "Name", "connection.autoconnect": "Connect automatically", "connection.metered": "Metered connection",
    "connection.lldp": "Link-layer discovery (LLDP)", "802-3-ethernet.mtu": "MTU", "802-11-wireless.mtu": "MTU",
    "802-3-ethernet.auto-negotiate": "Auto negotiation", "802-3-ethernet.speed": "Link speed (Mbps)",
    "802-3-ethernet.duplex": "Duplex", "802-3-ethernet.wake-on-lan": "Wake on LAN",
    "802-3-ethernet.cloned-mac-address": "Network address", "802-11-wireless.hidden": "Hidden network",
}
HIDDEN_KEYS = ("ipv4.ignore-auto-dns", "ipv6.ignore-auto-dns", "ipv4.dns-data", "ipv6.dns-data", "ipv4.addresses",
               "ipv6.addresses")
METHOD_WORDS = {"auto": "automatic", "manual": "fixed", "disabled": "off", "ignore": "off", "dhcp": "automatic (DHCPv6 only)",
                "link-local": "link-local only", "shared": "shared with other computers"}


def value_text(key, v):
    import ipaddress as _ip
    from .nm import u32_to_ip4
    if v is None or v == [] or v == "" or v == b"":
        return "(none)"
    if key.endswith(".method"):
        return METHOD_WORDS.get(v, str(v))
    if key == "ipv4.dns":
        return ", ".join(u32_to_ip4(x) for x in v)
    if key == "ipv6.dns":
        return ", ".join(str(_ip.IPv6Address(bytes(bytearray(x)))) for x in v)
    if key.endswith("address-data"):
        return ", ".join("%s/%s" % (x.get("address"), x.get("prefix")) for x in v)
    if key.endswith("route-metric") and int(v) < 0:
        return "automatic"
    if key == "connection.metered":
        return {0: "decided by the system", 1: "on", 2: "off", 3: "on (guessed)", 4: "off (guessed)"}.get(int(v), str(v))
    if isinstance(v, bool):
        return "on" if v else "off"
    if isinstance(v, (list, tuple)):
        return ", ".join(str(x) for x in v)
    if key.endswith(".mtu") and int(v) == 0:
        return "automatic"
    return str(v)


def describe(d):
    """[(label, old text, new text)] of a diff for people (the warning and --plan)."""
    out = []
    keys = {k for k, _a, _b in d}
    for k, a, b in d:
        if k in HIDDEN_KEYS:
            if k.endswith("ignore-auto-dns") and k.replace("ignore-auto-dns", "dns") not in keys:
                fam = k.split(".")[0]
                out.append(("%s DNS from the network" % ("IPv4" if fam == "ipv4" else "IPv6"),
                            "not used" if a else "used", "not used" if b else "used"))
            continue
        out.append((KEY_WORDS.get(k, k), value_text(k, a), value_text(k, b)))
    return out
