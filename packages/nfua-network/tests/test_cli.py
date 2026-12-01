#!/usr/bin/env python3
"""The command line against the stand-in: --list [--json], every --plan (never writes), --status / --get / --set,
bad arguments, and the real NetworkManager never being asked from inside the harness."""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from nfua_network import wire  # noqa: E402,F401
from nfua_common.testing import require_harness  # noqa: E402
require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

sys.path.insert(0, HERE)
import fixture  # noqa: E402

W = os.environ["W"]
S = fixture.Standin.start(os.path.join(W, "cli"), "nm", step_ms=20)
t = Checks("nfua-network cli")
RUN = [sys.executable, os.path.join(ROOT, "run.py")]
os.environ["NFUA_NETWORK_GSETTINGS"] = "memory"
WRITES = ("Update", "Activate", "AddAndActivate", "Deactivate", "Delete", "Set ", "Checkpoint", "Disconnect", "Reapply",
          "AddConnection")


def run(*args, env=None):
    e = dict(os.environ)
    if env is not None:
        e = env
    r = subprocess.run(RUN + list(args), capture_output=True, text=True, env=e, timeout=60)
    return r.returncode, r.stdout, r.stderr


def writes():
    return [c for c in S.calls() if c.startswith(WRITES)]


def cli_list():
    rc, out, err = run("--list", "--json")
    t.eq(rc, 0, "--list --json exits 0", err)
    d = json.loads(out)
    t.eq(sorted(x["iface"] for x in d["devices"]), ["eth0", "eth1", "lo", "wlan0"], "--list --json: every device")
    t.eq(d["primary"], "eth0", "--list --json: the primary adapter")
    e0 = next(x for x in d["devices"] if x["iface"] == "eth0")
    t.eq((e0["speed"], e0["duplex"], e0["state_text"]), (1000, "full", "Wired connection 1"), "--list --json: link facts")
    t.eq(e0["ip4"]["addresses"], [["192.0.2.50", 24]], "--list --json: IPv4 address")
    w = next(x for x in d["devices"] if x["iface"] == "wlan0")
    t.eq(w["networks"][0]["ssid"], "HomeNet", "--list --json: Wi-Fi networks")
    t.ok(not any("psk" in json.dumps(p) and "books" in json.dumps(p) for p in d["profiles"]), "--list never shows a key")
    rc, out, _ = run("--list")
    t.ok(rc == 0 and "eth0" in out and "Network cable unplugged" in out, "--list as text")


def cli_plan():
    before = S.state()["profiles"]
    rc, out, err = run("--plan", "ipv4", "Wired connection 1", "method=manual", "address=192.0.2.10/24",
                       "gateway=192.0.2.1", "dns=192.0.2.53,192.0.2.54", "--json")
    t.eq(rc, 0, "--plan ipv4 static exits 0", err)
    p = json.loads(out)
    t.eq((p["tier"], p["written"]), ("red", False), "--plan: red tier, nothing written")
    keys = {d["key"] for d in p["diff"]}
    t.ok({"ipv4.method", "ipv4.address-data", "ipv4.gateway", "ipv4.dns"} <= keys, "--plan lists the keys", keys)
    dns = next(d for d in p["diff"] if d["key"] == "ipv4.dns")
    t.eq(dns["new"], ["192.0.2.53", "192.0.2.54"], "--plan shows DNS as addresses")
    rc, out, _ = run("--plan", "ipv4", "eth0", "dns=192.0.2.99")
    t.ok(rc == 0 and "Warning (yellow)" in out and "IPv4 DNS servers: (none) -> 192.0.2.99" in out, "--plan text: DNS change is yellow", out)
    rc, out, _ = run("--plan", "ipv4", "eth0", "address=192.0.2.300/24")
    t.ok(rc == 1 and "not a valid IPv4 address" in out, "--plan refuses a bad address (exit 1)", out)
    rc, out, _ = run("--plan", "ipv6", "eth0", "method=manual", "address=2001:db8::10/64", "gateway=fe80::1", "--json")
    t.eq(json.loads(out)["tier"], "red", "--plan ipv6 static is red on the connection in use")
    rc, out, _ = run("--plan", "ipv4", "Office static", "method=auto", "dns=auto", "--json")
    t.eq(json.loads(out)["tier"], "none", "--plan on a profile not in use: no warning")
    rc, out, _ = run("--plan", "rename", "Wired connection 2", "Spare", "--json")
    t.eq(json.loads(out)["diff"][0]["new"], "Spare", "--plan rename")
    rc, out, _ = run("--plan", "disable", "eth0", "--json")
    t.eq(json.loads(out)["tier"], "red", "--plan disable eth0 is red")
    rc, out, _ = run("--plan", "airplane", "on", "--json")
    t.eq(json.loads(out)["writes"], ["save the radios' state (the shell's airplane snapshot)", "rfkill block all",
                                     "WirelessEnabled = false", "WwanEnabled = false"],
         "--plan airplane on: the kernel's radios (Bluetooth too) and NetworkManager's switches")
    rc, out, _ = run("--plan", "wifi-connect", "CafeOpen", "security=open", "--json")
    t.eq(json.loads(out)["writes"], ["AddAndActivateConnection"], "--plan wifi-connect a new network")
    rc, out, err = run("--plan", "wifi-connect", "HomeNet", "key=abcdefgh")
    t.eq(rc, 2, "--plan never takes a Wi-Fi key on the command line", err)
    rc, out, err = run("--plan", "ipv4", "nonexistent")
    t.eq(rc, 2, "--plan for an unknown profile is a usage error", err)
    rc, out, _ = run("--plan", "reset", "--json")
    p = json.loads(out)
    t.ok(rc == 0 and p["tier"] == "red" and "Library Wi-Fi" in p["delete"] and "lo" not in p["delete"],
         "--plan reset lists what it deletes", p)
    t.eq(p["fresh"], ["eth0", "eth1"], "--plan reset: fresh profiles for both ports")
    t.ok("Passwords will be asked again for: Library Wi-Fi" in p["passwords_text"], "--plan reset says which passwords are asked again")
    # the rfkill step: a stand-in /sys/class/rfkill with a soft-blocked and a hard-blocked radio (read only here)
    rk = os.path.join(os.environ["NFUA_NETWORK_SYSFS"], "class", "rfkill")
    for idx, typ, name, soft, hard in (("0", "wlan", "phy0", "1", "0"), ("1", "bluetooth", "hci0", "0", "1")):
        os.makedirs(os.path.join(rk, "rfkill" + idx), exist_ok=True)
        for k, v in (("type", typ), ("name", name), ("soft", soft), ("hard", hard)):
            with open(os.path.join(rk, "rfkill" + idx, k), "w") as f:
                f.write(v + "\n")
    rc, out, _ = run("--plan", "reset", "--json")
    p = json.loads(out)
    t.eq(p.get("rfkill"), {"unblock": ["Wi-Fi phy0"], "hard": ["Bluetooth hci0"],
                           "writes": ["rfkill unblock 0", "drop the shell's airplane snapshot"]},
         "--plan reset: the rfkill step (soft blocks only) and the radio a hardware switch keeps off", p.get("rfkill"))
    t.eq(p["tier"], "red", "--plan reset: still the red tier")
    rc, out, _ = run("--plan", "reset")
    t.ok("rfkill unblock, soft blocks only): Wi-Fi phy0" in out and "a hardware switch keeps Bluetooth hci0 off" in out,
         "--plan reset (text): the rfkill step and the hardware switch", out)
    t.eq([open(os.path.join(rk, d, "soft")).read().strip() for d in sorted(os.listdir(rk))], ["1", "0"],
         "--plan reset changed no radio")
    for d in os.listdir(rk):
        for k in os.listdir(os.path.join(rk, d)):
            os.unlink(os.path.join(rk, d, k))
        os.rmdir(os.path.join(rk, d))
    os.rmdir(rk)
    rc, out, _ = run("--plan", "proxy", "mode=manual", "address=proxy.example:3128", "bypass=*.intra.example", "--json")
    p = json.loads(out)
    t.ok(rc == 0 and "http_proxy=http://proxy.example:3128/" in (p.get("env_text") or ""), "--plan proxy shows the variables file", p)
    rc, out, _ = run("--plan", "proxy", "mode=manual", "address=http://x:99999")
    t.eq(rc, 1, "--plan proxy refuses a bad address")
    t.ok(not os.path.exists(os.path.join(os.environ["HOME"], ".config", "environment.d", "60-nfua-proxy.conf")),
         "--plan proxy wrote nothing")
    vf = fixture.write_vpn_files(os.path.join(W, "cli-vpn"))
    rc, out, err = run("--plan", "vpn-import", vf["wireguard"], "--json")
    p = json.loads(out) if out.strip().startswith("{") else {}
    t.ok(rc == 0 and p.get("summary", {}).get("server") == "vpn.example:51820" and p.get("writes") == ["AddConnection"],
         "--plan vpn-import reads a WireGuard file through NM's importer", (rc, err[-200:]))
    t.ok("AQEBAQ" not in out, "--plan vpn-import never prints the private key")
    rc, out, _ = run("--plan", "vpn-import", vf["junk"], "type=wireguard")
    t.eq(rc, 1, "--plan vpn-import of a wrong file is refused (exit 1)")
    rc, out, _ = run("--plan", "vpn-import", vf["junk"])
    t.eq(rc, 2, "--plan vpn-import without a clear type asks for type= (exit 2)")
    t.ok(not os.path.exists(os.path.join(os.environ["HOME"], ".local", "share", "networkmanagement")),
         "--plan vpn-import leaves no certificate files in the home")
    rc, out, _ = run("--plan", "vpn-import", vf["openvpn"], "--json")
    if rc == 0:
        t.ok(not os.path.exists(os.path.join(os.environ["HOME"], ".local", "share", "networkmanagement")),
             "--plan of an OpenVPN file with an inline certificate writes nothing into the home")
    rc, out, _ = run("--plan", "hotspot", "on", "band=5", "--json")
    p = json.loads(out)
    t.ok(rc == 0 and p["tier"] == "none" and p["share_from"] == "eth0" and any("access point" in w for w in p["writes"]),
         "--plan hotspot on: shares eth0, makes the access point profile", p)
    rc, out, _ = run("--plan", "hotspot", "on", "password=x")
    t.eq(rc, 2, "--plan hotspot never takes a password")
    t.eq(S.state()["profiles"], before, "no --plan changed a profile")
    t.eq(writes(), [], "the stand-in saw no write at all from the command line", writes())


def cli_hooks():
    rc, out, _ = run("--status")
    st = json.loads(out)
    t.ok(rc == 0 and st["running"] is False, "--status without a running copy")
    rc, _o, err = run("--set", "adapters_view=details")
    t.eq(rc, 0, "--set adapters_view=details", err)
    rc, out, _ = run("--get", "adapters_view")
    t.eq(json.loads(out), "details", "--get reads it back")
    cfg = os.path.join(os.environ["HOME"], ".config", "nfua", "network", "settings.json")
    t.ok(os.path.exists(cfg), "settings live in ~/.config/nfua/network (throwaway home)", cfg)
    rc, _o, _e = run("--set", "adapters_view=sideways")
    t.eq(rc, 1, "--set with a bad value is refused (exit 1)")
    rc, _o, _e = run("--page", "bogus")
    t.eq(rc, 2, "--page bogus is a usage error")
    rc, out, _ = run("--help")
    t.ok(rc == 0 and "--plan" in out, "--help")
    rc, out, _ = run("--version")
    t.ok(rc == 0 and out.startswith("Network Settings "), "--version")


def cli_wifi_power_and_country():
    log = fixture.write_iw(os.path.join(W, "cli", "iw"), fixture.IW_WORLD)
    os.environ["NFUA_NETWORK_NMCONF"] = fixture.write_nmconf(os.path.join(W, "cli", "nmconf"), {
        "etc/NetworkManager/conf.d/default-wifi-powersave-on.conf": "[connection]\nwifi.powersave = 3\n"})
    rc, out, err = run("--list", "--json")
    d = json.loads(out)
    lib = next(p for p in d["profiles"] if p["id"] == "Library Wi-Fi")
    t.eq(lib.get("powersave"), "default", "--list --json: a Wi-Fi profile's power saving")
    t.ok(all("powersave" not in p for p in d["profiles"] if p["kind"] != "wifi"), "--list --json: none on other profiles")
    t.eq((d["regdomain"]["country"], d["regdomain"]["world"]), ("00", True), "--list --json: the regulatory domain (00 = world)")
    t.eq(fixture.iw_calls(log), ["reg get"], "iw is asked `reg get` once, nothing else")
    rc, out, _ = run("--list")
    t.ok("Wi-Fi country (regulatory domain): World (00)" in out, "--list: the country line", out[-300:])
    before = S.state()["profiles"]
    n = len(writes())
    rc, out, err = run("--plan", "powersave", "Library Wi-Fi", "off", "--json")
    pl = json.loads(out) if out.strip().startswith("{") else {}
    t.eq(rc, 0, "--plan powersave exits 0", err[-300:])
    t.eq((pl.get("tier"), pl.get("value"), pl.get("was"), pl.get("system_default")), ("none", "off", "default", "on"),
         "--plan powersave: no warning, off, was default, the system default here is on")
    t.eq(pl.get("writes"), ["Update2(802-11-wireless.powersave = 2, to disk)"], "--plan powersave: the one write it would make")
    t.ok("powersave" in pl.get("profile_text", "") and "books-and-more" not in pl.get("profile_text", ""),
         "--plan powersave: the new profile without its key")
    rc, out, _ = run("--plan", "powersave", "Library Wi-Fi", "default", "--json")
    t.eq(json.loads(out).get("writes"), [], "--plan powersave to the value it has: nothing to write")
    rc, _o, err = run("--plan", "powersave", "Wired connection 1", "off")
    t.ok(rc != 0 and "Wi-Fi setting" in err + _o, "--plan powersave on an Ethernet profile is refused", (rc, err[-200:]))
    rc, _o, err = run("--plan", "powersave", "Library Wi-Fi", "loud")
    t.ok(rc != 0 and "default|ignore|off|on" in err + _o, "--plan powersave with a bad word is refused", (rc, err[-200:]))
    t.eq(len(writes()), n, "--plan powersave never writes")
    t.eq(S.state()["profiles"], before, "the stand-in's profiles are unchanged by --plan")
    # a PC like this one: no Wi-Fi adapter -> nothing new is shown and iw is never run
    S2 = fixture.Standin.start(os.path.join(W, "cli", "nowifi"), "nm2", env=False, fixture=dict(
        fixture.DEFAULT, devices=[x for x in fixture.DEFAULT["devices"] if x["kind"] != "wifi"],
        profiles=[x for x in fixture.DEFAULT["profiles"] if x["kind"] != "wifi"]))
    try:
        e = dict(os.environ, **S2.env())
        k = len(fixture.iw_calls(log))
        rc, out, err = run("--list", "--json", env=e)
        d = json.loads(out)
        t.eq(sorted(x["kind"] for x in d["devices"]), ["ethernet", "ethernet", "loopback"], "(the stand-in has no Wi-Fi)")
        t.ok("regdomain" not in d and all("powersave" not in p for p in d["profiles"]),
             "no Wi-Fi adapter: --list --json shows nothing new")
        rc, out, _ = run("--list", env=e)
        t.ok("regulatory" not in out, "no Wi-Fi adapter: --list text shows nothing new")
        t.eq(len(fixture.iw_calls(log)), k, "no Wi-Fi adapter: iw is never run")
    finally:
        S2.stop()
        os.environ.pop("NFUA_NETWORK_NMCONF", None)


def cli_real_refused():
    env = {k: v for k, v in os.environ.items() if k not in ("NFUA_NETWORK_TEST_BUS", "DBUS_SYSTEM_BUS_ADDRESS")}
    rc, out, err = run("--list", "--json", env=env)
    d = json.loads(out) if out.strip().startswith("{") else {}
    t.ok(rc == 1 and not d.get("running") and "harness" in (d.get("error") or ""),
         "inside the harness the REAL NetworkManager is not even read", (rc, d.get("error"), err[-200:]))


def cli_local_ip_and_vpn():
    from nfua_network import front
    rc, out, err = run("--local-ip")
    t.eq((rc, out.strip()), (0, "192.0.2.50"), "--local-ip prints primary IPv4", err)
    rc, out, err = run("--local-ip", "--json")
    d = json.loads(out)
    t.eq((rc, d.get("ip")), (0, "192.0.2.50"), "--local-ip --json returns primary IP and interfaces", d)
    t.ok(any(a["iface"] == "eth0" and "192.0.2.50" in a["ip4"] for a in d.get("interfaces", [])),
         "--local-ip --json includes eth0 address list", d)
    t.eq(writes(), [], "--local-ip makes no writes")
    parsed = front.parse_window(["--import", "/tmp/sample.ovpn"])
    t.eq(parsed.get("import_vpn"), "/tmp/sample.ovpn", "front.parse_window supports --import <file>")
    rc, out, _ = run("--plan", "vpn-killswitch", "on", "--json")
    ks = json.loads(out)
    t.eq((rc, ks.get("tier")), (0, "red"), "--plan vpn-killswitch on is red tier", ks)
    rc, out, _ = run("--plan", "vpn-killswitch", "off", "--json")
    t.eq((rc, json.loads(out).get("tier")), (0, "none"), "--plan vpn-killswitch off is none tier")


for fn in (cli_list, cli_plan, cli_hooks, cli_wifi_power_and_country, cli_local_ip_and_vpn, cli_real_refused):
    t.section(fn)
S.stop()
sys.exit(t.finish())
