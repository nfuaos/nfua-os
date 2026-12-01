"""Read-only command line output: --list [--json] and --plan WHAT ... (what a change would write, never writes).

    --plan ipv4|ipv6 PROFILE [method=auto|manual|disabled] [address=A/P[,A/P]] [gateway=G|none]
                             [dns=auto|S1[,S2]] [search=a.example[,b]] [metric=auto|N]
    --plan rename PROFILE NEW-NAME       --plan metered PROFILE on|off      --plan autoconnect PROFILE on|off
    --plan disable IFACE | enable IFACE | disconnect IFACE
    --plan airplane on|off               --plan wifi on|off
    --plan wifi-connect SSID [security=open|wpa-psk|sae|wep] [hidden=yes]   (the key is never taken here)
    --plan forget PROFILE
    --plan powersave PROFILE default|ignore|off|on   Wi-Fi power saving of a Wi-Fi profile
    --plan reset                         what Network reset would delete and set
    --plan hotspot on|off [name=NAME] [band=any|2.4|5]   (the password is never taken here)
    --plan vpn-import FILE [type=wireguard|openvpn|...]   what a VPN file would add (read by NM's importer)
    --plan vpn-privacy PROFILE [dns_leak=on|off] [allow_lan=on|off] [autoconnect=on|off]
    --plan vpn-killswitch on|off [PROFILE] [allow_lan=on|off]
    --plan proxy mode=none|manual|auto [address=HOST:PORT] [script=URL] [bypass=a,b] [local=on|off]
PROFILE: name, uuid or the interface it is used on.
"""
import ipaddress
import json
import os

from . import actions, ipconf, model, regdomain, wifi
from .nm import Profile


def _dev_json(d):
    out = {k: d.get(k) for k in ("iface", "kind", "state", "driver", "hw", "managed", "autoconnect", "disabled",
                                 "connection_id", "uuid", "speed", "duplex", "carrier", "mtu", "description", "primary",
                                 "ip4", "ip6", "stats", "age")}
    out["state_text"] = model.device_state_text(d)
    out["dhcp4"] = {k: v for k, v in d.get("dhcp4", {}).items() if k in (
        "dhcp_lease_time", "expiry", "dhcp_server_identifier", "domain_name", "ip_address", "routers")}
    if d["kind"] == "wifi":
        out["networks"] = [{k: n.get(k) for k in ("ssid", "strength", "bars", "security", "band", "connected", "saved")}
                           for n in d.get("networks", [])]
    return out


def as_json(snap):
    out = {"running": snap["running"], "error": snap["error"], "version": snap["version"],
            "connectivity": model.connectivity_text(snap["connectivity"]),
            "airplane_mode": actions.airplane_on(snap) if snap["running"] else None,
            "wifi": snap["wireless"], "mobile_broadband": snap["wwan"],
            "primary": next((d["iface"] for d in snap["devices"] if d.get("primary")), None),
            "devices": [_dev_json(d) for d in snap["devices"]],
            "profiles": [_prof_json(p) for p in snap["profiles"]],
            "checkpoints": len(snap["checkpoints"])}
    if any(d["kind"] == "wifi" for d in snap["devices"]):       # only with a Wi-Fi adapter: iw is not run otherwise
        out["regdomain"] = regdomain.read()
    return out


def _prof_json(p):
    out = {k: p.get(k) for k in ("id", "uuid", "kind", "interface", "autoconnect", "metered", "ipv4", "ipv6", "ssid",
                                 "hidden", "security")}
    if p.get("kind") == "wifi":
        out["powersave"] = wifi.powersave_word(p.get("powersave", 0))
    if p.get("kind") in ("vpn", "wireguard"):
        out["vpn_kind"] = p.get("vpn_kind")
        out["dns_leak"] = bool(p.get("dns_leak"))
        out["allow_lan"] = bool(p.get("allow_lan", True))
    return out


def as_text(snap):
    if not snap["running"]:
        return "NetworkManager: %s" % (snap["error"] or "not running")
    lines = ["NetworkManager %s, %s; Wi-Fi %s, airplane mode %s" % (
        snap["version"], model.connectivity_text(snap["connectivity"]),
        "on" if snap["wireless"]["enabled"] else "off", "on" if actions.airplane_on(snap) else "off")]
    for d in model.visible_devices(snap, show_hidden=True):
        speed = model.speed_text(d.get("speed"))
        lines.append("%-12s %-10s %s%s%s" % (d["iface"], model.kind_word(d["kind"]), model.device_state_text(d),
                                             (", " + speed) if speed else "", " (primary)" if d.get("primary") else ""))
        for a, p in d["ip4"]["addresses"]:
            lines.append("    IPv4 %s/%d  gateway %s  DNS %s" % (a, p, d["ip4"]["gateway"] or "-", ", ".join(d["ip4"]["dns"]) or "-"))
        for a, p in d["ip6"]["addresses"]:
            lines.append("    IPv6 %s/%d" % (a, p))
    if any(d["kind"] == "wifi" for d in snap["devices"]):
        lines.append("Wi-Fi country (regulatory domain): %s" % regdomain.summary(regdomain.read()))
    lines.append("Profiles:")
    for p in snap["profiles"]:
        a4, d4 = ipconf.summary(p["ipv4"], 4)
        lines.append("    %-28s %-9s IPv4 %s, DNS %s%s" % (p["id"], p["kind"], a4, d4, "" if p["autoconnect"] else ", manual connect"))
    return "\n".join(lines)


class PlanError(ValueError):
    pass


def _onoff(v):
    if v in ("on", "yes", "true", "1"):
        return True
    if v in ("off", "no", "false", "0"):
        return False
    raise PlanError("say on or off, not %r" % v)


def _kv(args):
    out = {}
    for a in args:
        if "=" not in a:
            raise PlanError("expected key=value, got %r" % a)
        k, v = a.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _ip_form(profile_ip, fam, kv):
    form = ipconf.form_of(profile_ip, fam)
    m = kv.pop("method", None)
    if m:
        if m not in ("auto", "manual", "disabled"):
            raise PlanError("method is auto, manual or disabled")
        form["enabled"] = m != "disabled"
        form["auto"] = m == "auto"
        form["method_other"] = ""
    if "address" in kv:
        addrs = []
        for item in kv.pop("address").split(","):
            if "/" not in item:
                raise PlanError("address needs a prefix: %s/24" % item)
            a, p = item.split("/", 1)
            p = ipconf.parse_mask(p) if fam == 4 else ipconf.parse_prefix6(p)
            addrs.append((a, p))
        form["addresses"] = addrs
        form["auto"] = False
    if "gateway" in kv:
        g = kv.pop("gateway")
        form["gateway"] = "" if g in ("none", "") else g
    if "dns" in kv:
        d = kv.pop("dns")
        if d == "auto":
            form["dns_auto"], form["dns"] = True, []
        else:
            form["dns_auto"], form["dns"] = False, [x for x in d.split(",") if x]
            form["dns_also_auto"] = False
    if "search" in kv:
        form["search"] = [x for x in kv.pop("search").split(",") if x]
    if "metric" in kv:
        v = kv.pop("metric")
        form["metric"] = -1 if v == "auto" else v
    if kv:
        raise PlanError("unknown setting(s): %s" % ", ".join(sorted(kv)))
    return form


def plan(client, snap, words):
    """A dict that says exactly what would be written and how it would be warned about. Never writes."""
    if not words:
        raise PlanError("what to plan? (ipv4, ipv6, rename, metered, autoconnect, disable, enable, disconnect, "
                        "airplane, wifi, wifi-connect, forget, powersave)")
    what, rest = words[0], words[1:]
    out = {"what": what, "written": False}
    if what in ("ipv4", "ipv6", "rename", "metered", "autoconnect", "forget"):
        if not rest:
            raise PlanError("which connection profile?")
        prof = model.find_profile(snap, rest[0])
        if not prof:
            raise PlanError("no connection profile %r" % rest[0])
        p = client.profile(prof["path"])
        dev = model.device_of_profile(snap, prof["path"])
        if what in ("ipv4", "ipv6"):
            fam = 4 if what == "ipv4" else 6
            form = _ip_form(model.ip_settings(p, what), fam, _kv(rest[1:]))
            probs = ipconf.check(form, fam)
            out["problems"] = [{"field": f, "text": txt, "level": lvl} for f, txt, lvl in probs]
            if ipconf.errors(probs):
                out["refused"] = True
                return out
            new = p.changed(ipconf.changes_of(form, fam))
        elif what == "rename":
            if len(rest) < 2 or not rest[1].strip():
                raise PlanError("the new name is missing")
            new = p.changed({"connection": {"id": rest[1].strip()}})
        elif what == "metered":
            new = p.changed({"connection": {"metered": 1 if _onoff(rest[1] if len(rest) > 1 else "") else 2}})
        elif what == "autoconnect":
            new = p.changed({"connection": {"autoconnect": _onoff(rest[1] if len(rest) > 1 else "")}})
        else:
            pl = {"tier": "red" if dev and dev.get("connection") == prof["path"] and dev.get("primary") else "none",
                  "why": "The saved connection \"%s\" is deleted (a copy without its key is kept)." % prof["id"],
                  "diff": [("connection", prof["id"], None)], "profile": prof["id"]}
            out.update(_jsonable(pl))
            return out
        out.update(_jsonable(ipconf.plan(p, new, dev, snap)))
        out["profile_text"] = Profile(prof["path"], new).text()
        return out
    if what == "powersave":
        if not rest:
            raise PlanError("which Wi-Fi connection profile?")
        prof = model.find_profile(snap, rest[0])
        if not prof:
            raise PlanError("no connection profile %r" % rest[0])
        if prof["kind"] != "wifi":
            raise PlanError("power saving is a Wi-Fi setting; %r is not a Wi-Fi connection" % prof["id"])
        val = wifi.powersave_of_word(rest[1] if len(rest) > 1 else "")
        if val is None or len(rest) > 2:
            raise PlanError("powersave PROFILE default|ignore|off|on")
        p = client.profile(prof["path"])
        new = p.changed({"802-11-wireless": {"powersave": val}})
        dflt, src = wifi.powersave_default(os.environ.get("NFUA_NETWORK_NMCONF", ""))
        same = prof.get("powersave", 0) == val
        out.update(tier="none", profile=prof["id"], value=wifi.powersave_word(val),
                   was=wifi.powersave_word(prof.get("powersave", 0)),
                   system_default=wifi.powersave_word(dflt), system_default_file=src,
                   why=("Nothing changes: it is %s already." % wifi.powersave_word(val)) if same else
                   wifi.POWERSAVE_WHEN, writes=[] if same else
                   ["Update2(802-11-wireless.powersave = %d, to disk)" % val],
                   profile_text=Profile(prof["path"], new).text())
        return out
    if what in ("disable", "enable", "disconnect"):
        dev = model.find_device(snap, rest[0] if rest else "")
        if not dev:
            raise PlanError("no adapter %r" % (rest[0] if rest else ""))
        if what == "disable":
            tier, why = actions.disable_tier(dev)
            out.update(tier=tier, why=why or "The adapter stops connecting until it is enabled.",
                       writes=["Device.Autoconnect = false", "Device.Disconnect()"])
        elif what == "enable":
            out.update(tier="none", why="The adapter connects again.", writes=["Device.Autoconnect = true",
                                                                              "ActivateConnection(best profile)"])
        else:
            tier, why = actions.disable_tier(dev)
            out.update(tier=tier, why=why or "The connection ends.", writes=["DeactivateConnection(active)"])
        out["adapter"] = dev["iface"]
        return out
    if what in ("airplane", "wifi"):
        on = _onoff(rest[0] if rest else "")
        if what == "airplane":
            tier, why = actions.airplane_tier(snap) if on else ("none", "")
            out.update(tier=tier, why=why or ("Every radio goes off." if on else "The radios come back on as they were."),
                       writes=(["save the radios' state (the shell's airplane snapshot)", "rfkill block all",
                                "WirelessEnabled = false", "WwanEnabled = false"] if on else
                               ["rfkill unblock: the radios that were on (all without a snapshot)",
                                "WirelessEnabled / WwanEnabled = true where they were on"]))
        else:
            prim = next((d for d in snap["devices"] if d.get("primary")), None)
            red = (not on) and prim and prim["kind"] == "wifi"
            out.update(tier="red" if red else "none", why="Wi-Fi goes %s." % ("on" if on else "off"),
                       writes=["WirelessEnabled = %s" % str(on).lower()])
        return out
    if what == "vpn-import":
        from . import vpnimport
        import shutil
        import tempfile
        if not rest:
            raise PlanError("which file?")
        kv = _kv(rest[1:])
        kind = kv.pop("type", "") or vpnimport.guess(rest[0])
        if kv:
            raise PlanError("unknown setting(s): %s" % ", ".join(sorted(kv)))
        if not kind:
            raise PlanError("the kind of file is not clear: add type=wireguard or type=openvpn")
        home = tempfile.mkdtemp(prefix="nfua-network-plan-")     # an importer's certificate files land here, then go
        try:
            r = vpnimport.read(rest[0], kind, home=home)
        finally:
            shutil.rmtree(home, ignore_errors=True)
        if not r["ok"]:
            out.update(refused=True, problems=[{"field": "file", "text": r["error"], "level": "error"}])
            return out
        p = actions.vpn_prepare(snap, r["profile"])
        sm = vpnimport.summary(p)
        tier, why = actions.vpn_tier(snap, dict(sm, id=p.id, kind=p.type))
        out.update(tier="none", why="A VPN connection \"%s\" is added; it connects only when you say so. %s" % (p.id, why),
                   summary=sm, writes=["AddConnection"], profile_text=p.text())
        return out
    if what == "vpn-privacy":
        if not rest:
            raise PlanError("which VPN profile?")
        prof = model.find_profile(snap, rest[0])
        if not prof:
            raise PlanError("no connection profile %r" % rest[0])
        if prof["kind"] not in ("vpn", "wireguard"):
            raise PlanError("%r is not a VPN connection" % prof["id"])
        kv = _kv(rest[1:])
        dl = _onoff(kv.pop("dns_leak")) if "dns_leak" in kv else None
        al = _onoff(kv.pop("allow_lan")) if "allow_lan" in kv else None
        ac = _onoff(kv.pop("autoconnect")) if "autoconnect" in kv else None
        if kv:
            raise PlanError("unknown setting(s): %s" % ", ".join(sorted(kv)))
        p = client.profile(prof["path"])
        ch = {}
        if ac is not None:
            ch.setdefault("connection", {})["autoconnect"] = ac
        if dl is not None:
            ch.update(actions.vpn_dns_leak_changes(p, dl))
        if al is not None:
            ch.update(actions.vpn_allow_lan_changes(p, al))
        new = p.changed(ch)
        out.update(_jsonable(ipconf.plan(p, new, model.device_of_profile(snap, prof["path"]), snap)))
        out["profile_text"] = Profile(prof["path"], new).text()
        return out
    if what == "vpn-killswitch":
        if not rest:
            raise PlanError("vpn-killswitch on|off [PROFILE] [allow_lan=on|off]")
        on = _onoff(rest[0])
        kv_args = [a for a in rest[1:] if "=" in a]
        pos_args = [a for a in rest[1:] if "=" not in a]
        kv = _kv(kv_args)
        allow_lan = _onoff(kv.pop("allow_lan")) if "allow_lan" in kv else True
        if kv or len(pos_args) > 1:
            raise PlanError("vpn-killswitch on|off [PROFILE] [allow_lan=on|off]")
        prof = model.find_profile(snap, pos_args[0]) if pos_args else None
        if pos_args and not prof:
            raise PlanError("no connection profile %r" % pos_args[0])
        if on:
            out.update(tier="red", why="All outgoing traffic outside the VPN tunnel is blocked by NFUA Firewall "
                       "(%s). If the VPN disconnects, Internet stops until Kill Switch is turned off."
                       % ("local network allowed" if allow_lan else "local network blocked"),
                       allow_lan=allow_lan, writes=["io.github.nfuaos.Firewall1.SetVpnKillSwitch(true)"])
        else:
            out.update(tier="none", why="VPN Kill Switch rules are removed and the firewall returns to its prior state.",
                       writes=["io.github.nfuaos.Firewall1.SetVpnKillSwitch(false)"])
        return out
    if what == "hotspot":
        on = _onoff(rest[0] if rest else "")
        kv = _kv(rest[1:])
        band = {"any": "", "2.4": "bg", "5": "a"}.get(kv.pop("band", "any"))
        name = kv.pop("name", None)
        if kv or band is None:
            raise PlanError("hotspot on|off [name=NAME] [band=any|2.4|5] (a password is never taken here)")
        st = actions.hotspot_state(snap)
        if not on:
            out.update(tier="none", why="The hotspot goes off." if st["on"] else "The hotspot is off already.",
                       writes=["DeactivateConnection(hotspot)"] if st["on"] else [])
            return out
        if st["why"]:
            out.update(refused=True, problems=[{"field": "hotspot", "text": st["why"], "level": "error"}])
            return out
        tier, why = actions.hotspot_tier(snap)
        writes = [] if st["profile"] else ["AddConnection(Hotspot: access point, IPv4 shared, WPA2, key kept by NM)"]
        if st["profile"] and (name or band is not None):
            writes.append("Update2(Hotspot: name / band)")
        writes.append("ActivateConnection(Hotspot on %s)" % st["device"]["iface"])
        out.update(tier=tier, why=why or "The hotspot comes on; other devices can join it.", writes=writes,
                   share_from=st["share_from"]["iface"] if st["share_from"] else None)
        return out
    if what == "reset":
        pl = actions.reset_plan(snap)
        out.update(tier="red", why="Every saved connection is deleted and fresh automatic ones are made; the "
                   "connection drops for a moment. A copy is saved first and a 60 second countdown can put it all back.",
                   steps=pl["steps"], delete=[p["id"] for p in pl["delete"]], fresh=[d["iface"] for d in pl["fresh"]],
                   confirm_word=actions.RESET_WORD, passwords=pl["passwords"],
                   passwords_text=actions.passwords_text(pl["passwords"]),
                   rfkill={"unblock": [actions.radio_label(r) for r in pl["rfkill"]["unblock"]],
                           "hard": [actions.radio_label(r) for r in pl["rfkill"]["hard"]],
                           "writes": ["rfkill unblock %d" % r["idx"] for r in pl["rfkill"]["unblock"]] +
                                     ["drop the shell's airplane snapshot"]})
        return out
    if what == "proxy":
        from . import proxy
        kv = _kv(rest)
        cur = proxy.read()
        cfg = {"mode": kv.pop("mode", cur["mode"]), "host": cur["host"], "port": cur["port"], "script": cur["script"],
               "bypass": cur["bypass"], "bypass_local": cur["bypass_local"]}
        if "address" in kv:
            a = kv.pop("address")
            host, _sep, port = a.rpartition(":")
            if not host:
                raise PlanError("address is HOST:PORT, for example proxy.example:3128")
            cfg["host"], cfg["port"] = host, int(port) if port.isdigit() else port
        if "script" in kv:
            cfg["script"] = kv.pop("script")
        if "bypass" in kv:
            cfg["bypass"] = [b for b in kv.pop("bypass").split(",") if b]
        if "local" in kv:
            cfg["bypass_local"] = _onoff(kv.pop("local"))
        if kv:
            raise PlanError("unknown setting(s): %s" % ", ".join(sorted(kv)))
        probs = proxy.check(cfg)
        out["problems"] = [{"field": f, "text": t, "level": "error"} for f, t in probs]
        if probs:
            out["refused"] = True
            return out
        pl = proxy.plan(cfg)
        out.update(tier="yellow" if cfg["mode"] != "none" else "none",
                   why="A wrong proxy stops web pages and downloads; the old settings are saved first.",
                   described=pl["changes"], env_file=pl["env_file"], env_text=pl["env"], gsettings=pl["gsettings"],
                   next_sign_in=pl["next_sign_in"])
        return out
    if what == "wifi-connect":
        if not rest:
            raise PlanError("which network (SSID)?")
        kv = _kv(rest[1:])
        sec = kv.pop("security", "wpa-psk")
        hidden = _onoff(kv.pop("hidden", "no"))
        if kv:
            raise PlanError("unknown setting(s): %s (a key is never taken on the command line)" % ", ".join(sorted(kv)))
        bad = wifi.check_ssid(rest[0])
        if bad:
            raise PlanError(bad)
        saved = next((p for p in snap["profiles"] if p.get("kind") == "wifi" and p.get("ssid") == rest[0]), None)
        if saved:
            out.update(tier="none", why="The saved connection \"%s\" is used." % saved["id"], writes=["ActivateConnection"])
        else:
            prof = Profile.from_plain(wifi.new_profile(rest[0], sec, "<key>" if wifi.needs_key(sec) else "", hidden=hidden))
            out.update(tier="none", why="A new connection is saved and started.", writes=["AddAndActivateConnection"],
                       profile_text=prof.text())
        return out
    raise PlanError("unknown plan %r" % what)


def _jsonable(pl):
    def j(v):
        if isinstance(v, bytes):
            try:
                return v.decode("utf-8")
            except UnicodeDecodeError:
                return v.hex()
        if isinstance(v, (list, tuple)):
            return [j(x) for x in v]
        if isinstance(v, dict):
            return {k: j(x) for k, x in v.items()}
        return v
    out = dict(pl)
    out["diff"] = [{"key": k, "old": _show(k, j(a)), "new": _show(k, j(b))} for k, a, b in pl.get("diff", [])]
    try:
        out["described"] = ipconf.describe(pl.get("diff", []))
    except Exception:
        out["described"] = [(d["key"], json.dumps(d["old"]), json.dumps(d["new"])) for d in out["diff"]]
    return out


def _show(key, v):
    """ipv4.dns travels as NM's uint32 numbers: show them as addresses."""
    if key == "ipv4.dns" and isinstance(v, list):
        from .nm import u32_to_ip4
        return [u32_to_ip4(x) for x in v]
    if key == "ipv6.dns" and isinstance(v, list):
        out = []
        for x in v:
            try:
                out.append(str(ipaddress.IPv6Address(bytes(bytearray(x)))))
            except (ValueError, TypeError):
                out.append(x)
        return out
    if key.endswith(("psk", "wep-key0")):
        return "<hidden>"
    return v


def plan_text(p):
    if p.get("refused"):
        return "Not possible:\n" + "\n".join("  %s: %s" % (x["field"], x["text"]) for x in p["problems"] if x["level"] == "error")
    lines = ["Plan (nothing written): %s" % p["what"]]
    tier = p.get("tier", "none")
    if tier != "none":
        lines.append("Warning (%s): %s" % (tier, p.get("why", "")))
    elif p.get("why"):
        lines.append(p["why"])
    for x in p.get("problems", []):
        lines.append("  note: %s" % x["text"])
    for label, old, new in p.get("described", []):
        lines.append("  %s: %s -> %s" % (label, old, new))
    for w in p.get("writes", []):
        lines.append("  would call: %s" % w)
    for st in p.get("steps", []):
        lines.append("  - %s" % st)
    if p.get("delete"):
        lines.append("  deleted: %s" % ", ".join(p["delete"]))
    if p.get("passwords_text"):
        lines.append("  %s" % p["passwords_text"])
    return "\n".join(lines)
