#!/usr/bin/env python3
"""The backend against the stand-in NetworkManager on a private bus: reading everything, DHCP <-> static round
trips with keep / revert, checkpoint rollback on timeout, no permission for a checkpoint (own undo), rejected
input, Wi-Fi (list, connect, wrong key, hidden network, forget, airplane mode), Network reset (rfkill soft blocks
cleared, hard blocks left), Disable / Enable, a device that
appears and vanishes, NetworkManager not running, the gate."""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from nfua_network import wire  # noqa: E402,F401
from nfua_common.testing import require_harness  # noqa: E402
require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

sys.path.insert(0, HERE)
import fixture  # noqa: E402

W = os.environ["W"]
S = fixture.Standin.start(os.path.join(W, "bus"), "nm", step_ms=20)
os.environ["FAKENM_TIME_SCALE"] = "1"
os.environ["NFUA_NETWORK_GSETTINGS"] = "memory"

from nfua_network import actions, gate, ipconf, journal, model, nm, wifi  # noqa: E402
from nfua_network.nm import NMError  # noqa: E402

t = Checks("nfua-network bus")
c = nm.Client()


def snap():
    return model.snapshot(c)


def dev(s, iface):
    return model.find_device(s, iface)


def wait_dev(iface, cond, seconds=3.0):
    return fixture.wait_state(S, lambda st: iface in st["devices"] and cond(st["devices"][iface]), seconds)


def bus_read():
    s = snap()
    t.ok(s["running"] and s["error"] is None, "the stand-in answers", s["error"])
    t.eq(sorted(d["iface"] for d in s["devices"]), ["eth0", "eth1", "lo", "wlan0"], "all four devices are read")
    t.eq([d["iface"] for d in model.visible_devices(s)], ["eth0", "eth1", "wlan0"], "loopback is hidden from the adapter list")
    e0 = dev(s, "eth0")
    t.eq(e0["state"], 100, "eth0 is connected")
    t.ok(e0["primary"], "eth0 carries the primary connection")
    t.eq(e0["ip4"]["addresses"], [("192.0.2.50", 24)], "eth0's DHCP address")
    t.eq(e0["ip4"]["gateway"], "192.0.2.1", "eth0's gateway")
    t.eq(e0["ip4"]["dns"], ["192.0.2.53"], "eth0's DNS server")
    t.eq(e0["dhcp4"].get("dhcp_lease_time"), "86400", "the DHCP lease is read")
    t.eq(e0["speed"], 1000, "link speed from Device.Wired")
    t.eq(e0["duplex"], "full", "duplex from /sys")
    t.eq(e0["description"], "Example Gigabit Adapter", "adapter description")
    t.eq(e0["stats"]["tx_packets"], 50100, "packets sent from /sys")
    t.eq(e0["age"], 3725.0, "connection duration from the address age")
    t.eq(model.device_state_text(dev(s, "eth1")), "Network cable unplugged", "eth1: cable unplugged")
    t.eq(model.device_state_text(dev(s, "wlan0")), "Not connected", "wlan0: not connected")
    nets = dev(s, "wlan0")["networks"]
    t.eq([n["ssid"] for n in nets], ["HomeNet", "Library", "CafeOpen", "Corp", "Neighbour"],
         "Wi-Fi list: by strength, one row per name, hidden left out")
    t.eq(nets[0]["band"], "5 GHz", "HomeNet's strongest AP is on 5 GHz")
    t.ok(nets[1]["saved"], "the saved Library profile is marked")
    t.eq(model.find_profile(s, "eth0")["id"], "Wired connection 1", "profile by interface")
    t.eq(model.find_profile(s, "33333333-3333-4333-8333-333333333333")["id"], "Office static", "profile by uuid")
    off = model.find_profile(s, "Office static")
    t.eq(off["ipv4"]["dns"], ["198.51.100.53", "198.51.100.54"], "static DNS of a profile is read (uint32 order right)")
    t.eq(off["ipv4"]["search"], ["office.example"], "DNS suffix of a profile")


def bus_static_roundtrip():
    s = snap()
    prof = model.find_profile(s, "Wired connection 1")
    p = c.profile(prof["path"])
    form = ipconf.form_of(model.ip_settings(p, "ipv4"), 4)
    form.update(auto=False, addresses=[("192.0.2.10", 24)], gateway="192.0.2.1", dns_auto=False, dns=["192.0.2.53", "192.0.2.54"])
    t.eq(ipconf.errors(ipconf.check(form, 4)), [], "the static form is valid")
    raw = p.changed(ipconf.changes_of(form, 4))
    pl = ipconf.plan(p, raw, dev(s, "eth0"), s)
    t.eq(pl["tier"], "red", "the plan for the connection in use is red")
    pend = actions.apply_profile(c, s, prof["path"], raw, keep_seconds=30)
    t.ok(pend.checkpoint, "a checkpoint was made before the change")
    st = wait_dev("eth0", lambda d: d["ip4"] == [["192.0.2.10", 24]])
    t.eq(st["devices"]["eth0"]["ip4"], [["192.0.2.10", 24]], "the new static address is live (Reapply)")
    t.eq(st["devices"]["eth0"]["dns"], ["192.0.2.53", "192.0.2.54"], "the new DNS servers are live")
    t.eq(len(st["checkpoints"]), 1, "the checkpoint waits for the answer")
    t.ok(os.path.exists(pend.backup), "a backup of the old profile was written")
    t.ok(actions.keep(c, pend), "Keep changes")
    st = S.state()
    t.eq(st["checkpoints"], [], "Keep destroyed the checkpoint")
    t.eq(st["devices"]["eth0"]["ip4"], [["192.0.2.10", 24]], "the kept address stays")
    # and back to DHCP, this time Revert
    s = snap()
    p = c.profile(prof["path"])
    form = ipconf.form_of(model.ip_settings(p, "ipv4"), 4)
    t.ok(not form["auto"], "the profile now reads as static")
    form.update(auto=True, dns_auto=True)
    pend = actions.apply_profile(c, s, prof["path"], p.changed(ipconf.changes_of(form, 4)))
    st = wait_dev("eth0", lambda d: d["ip4"] == [["192.0.2.50", 24]])
    t.eq(st["devices"]["eth0"]["ip4"], [["192.0.2.50", 24]], "DHCP again: the lease address is live")
    t.ok(actions.revert(c, pend), "Revert")
    st = wait_dev("eth0", lambda d: d["ip4"] == [["192.0.2.10", 24]])
    t.eq(st["devices"]["eth0"]["ip4"], [["192.0.2.10", 24]], "Revert brought the static address back (rollback)")
    t.eq(S.state()["profiles"][prof["path"]]["ipv4"]["method"], "manual", "Revert: the saved profile is static again")
    # finally back to DHCP and keep, so the next tests start from the fixture's state
    s = snap()
    p = c.profile(prof["path"])
    form = ipconf.form_of(model.ip_settings(p, "ipv4"), 4)
    form.update(auto=True, dns_auto=True)
    pend = actions.apply_profile(c, s, prof["path"], p.changed(ipconf.changes_of(form, 4)))
    actions.keep(c, pend)
    st = wait_dev("eth0", lambda d: d["ip4"] == [["192.0.2.50", 24]])
    t.eq(ipconf.diff(c.profile(prof["path"]).raw, c.profile(prof["path"]).raw), [], "profile readable after the round trips")
    t.eq(st["profiles"][prof["path"]]["ipv4"]["method"], "auto", "DHCP <-> static round trip ends on DHCP")
    t.eq(st["profiles"][prof["path"]]["ipv4"].get("ignore-auto-dns"), False, "and DNS from the network")


def bus_timeout_rollback():
    s = snap()
    prof = model.find_profile(s, "Wired connection 1")
    p = c.profile(prof["path"])
    form = ipconf.form_of(model.ip_settings(p, "ipv4"), 4)
    form.update(auto=False, addresses=[("192.0.2.99", 24)], gateway="192.0.2.1")
    old_margin = actions.MARGIN
    actions.MARGIN = 0
    try:
        pend = actions.apply_profile(c, s, prof["path"], p.changed(ipconf.changes_of(form, 4)), keep_seconds=1)
    finally:
        actions.MARGIN = old_margin
    wait_dev("eth0", lambda d: d["ip4"] == [["192.0.2.99", 24]], 2)
    st = wait_dev("eth0", lambda d: d["ip4"] == [["192.0.2.50", 24]], 4)
    t.eq(st["devices"]["eth0"]["ip4"], [["192.0.2.50", 24]], "nobody answered: NetworkManager rolled back by itself")
    t.ok(any(x.startswith("rollback-timeout") for x in S.calls()), "the stand-in logged the timeout rollback")
    t.eq(st["checkpoints"], [], "the checkpoint is gone after the rollback")
    t.ok(not actions.keep(c, pend), "Keep after the rollback says it came too late")
    t.eq(pend.done, "reverted", "the pending change knows it was reverted")


def bus_no_checkpoint_permission():
    S.control({"op": "deny", "what": ["checkpoint"]})
    try:
        s = snap()
        prof = model.find_profile(s, "Wired connection 1")
        p = c.profile(prof["path"])
        form = ipconf.form_of(model.ip_settings(p, "ipv4"), 4)
        form.update(dns_auto=False, dns=["192.0.2.77"])
        pend = actions.apply_profile(c, s, prof["path"], p.changed(ipconf.changes_of(form, 4)))
        t.eq(pend.checkpoint, None, "no checkpoint without the permission")
        t.ok("permission" in pend.note, "the note says why", pend.note)
        st = wait_dev("eth0", lambda d: d["dns"] == ["192.0.2.77"])
        t.eq(st["devices"]["eth0"]["dns"], ["192.0.2.77"], "the DNS change is live")
        actions.revert(c, pend)
        st = wait_dev("eth0", lambda d: d["dns"] == ["192.0.2.53"])
        t.eq(st["devices"]["eth0"]["dns"], ["192.0.2.53"], "Revert without a checkpoint puts the saved copy back")
        t.eq(st["profiles"][prof["path"]]["ipv4"].get("ignore-auto-dns"), False, "the saved copy is exact")
    finally:
        S.control({"op": "deny", "what": []})


def bus_bad_input():
    s = snap()
    prof = model.find_profile(s, "Wired connection 2")
    p = c.profile(prof["path"])
    bad = p.changed({"ipv4": {"method": "manual", "address-data": []}})
    before = S.state()["profiles"][prof["path"]]
    try:
        actions.apply_profile(c, s, prof["path"], bad)
        t.ok(False, "manual without an address is refused by NetworkManager")
    except NMError as e:
        t.eq(e.kind, "Invalid", "manual without an address: NM's refusal reaches us as Invalid", e.message)
    t.eq(S.state()["profiles"][prof["path"]], before, "a refused change leaves the profile as it was")
    S.control({"op": "deny", "what": ["update"]})
    try:
        actions.rename(c, prof["path"], "New name")
        t.ok(False, "a denied rename raises")
    except NMError as e:
        t.eq(e.kind, "Denied", "polkit's no reaches us as Denied")
    finally:
        S.control({"op": "deny", "what": []})
    t.raises(NMError, lambda: actions.rename(c, prof["path"], "  "), "an empty name is refused before NM is asked")
    actions.rename(c, prof["path"], "Spare port")
    t.eq(S.state()["profiles"][prof["path"]]["connection"]["id"], "Spare port", "rename")
    actions.rename(c, prof["path"], "Wired connection 2")
    actions.set_metered(c, prof["path"], True)
    t.eq(S.state()["profiles"][prof["path"]]["connection"]["metered"], 1, "metered on")
    actions.set_metered(c, prof["path"], False)
    pend = actions.apply_profile(c, s, prof["path"], c.profile(prof["path"]).changed({"ipv4": {"route-metric": 50}}))
    t.ok(not pend.active and pend.checkpoint is None, "a profile not in use: no checkpoint, no countdown")


def bus_wifi():
    s = snap()
    w = dev(s, "wlan0")
    try:
        actions.wifi_connect(c, s, w["path"], "HomeNet", "wpa-psk", "short")
        t.ok(False, "a too short key is refused")
    except NMError as e:
        t.eq(e.kind, "Invalid", "a too short key is refused before NM is asked")
    r = actions.wifi_connect(c, s, w["path"], "HomeNet", "wpa-psk", "wrong password")
    t.ok(r["new"], "a new profile for HomeNet")
    st = wait_dev("wlan0", lambda d: d["state"] == 30 and d["reason"] == 7, 3)
    t.eq((st["devices"]["wlan0"]["state"], st["devices"]["wlan0"]["reason"]), (30, 7),
         "a wrong key ends in 'no secrets' (reason 7)")
    t.ok(any(x.startswith("AddAndActivateConnection") for x in S.calls()), "the connect went through AddAndActivateConnection")
    t.ok(all("wrong password" not in x for x in S.calls()), "the key never appears in the stand-in's call log")
    t.ok(all("wrong password" not in x for x in journal.lines(200)), "the key never appears in the change log")
    actions.wifi_forget(c, r["profile"])
    t.ok(r["profile"] not in S.state()["profiles"], "the failed profile can be forgotten")
    r = actions.wifi_connect(c, snap(), w["path"], "HomeNet", "wpa-psk", "correct horse", autoconnect=False)
    st = wait_dev("wlan0", lambda d: d["state"] == 100, 3)
    t.eq(st["devices"]["wlan0"]["active_profile"], "HomeNet", "the right key connects")
    t.eq(st["devices"]["wlan0"]["ip4"], [["203.0.113.20", 24]], "Wi-Fi got its address")
    t.eq(st["profiles"][r["profile"]]["connection"]["autoconnect"], False, "connect automatically off was saved")
    t.eq(st["profiles"][r["profile"]]["802-11-wireless-security"]["psk"], "<secret>", "the key is stored by NM")
    s = snap()
    t.ok(dev(s, "wlan0")["networks"][0]["connected"] and dev(s, "wlan0")["networks"][0]["ssid"] == "HomeNet",
         "the connected network is first and marked")
    actions.disconnect(c, s, dev(s, "wlan0")["path"])
    wait_dev("wlan0", lambda d: d["state"] == 30)
    r2 = actions.wifi_connect(c, snap(), w["path"], "Library", "wpa-psk", "")
    t.ok(not r2["new"], "a saved network connects with its saved profile")
    st = wait_dev("wlan0", lambda d: d["state"] == 100, 3)
    t.eq(st["devices"]["wlan0"]["active_profile"], "Library Wi-Fi", "the saved profile is used")
    # hidden network
    r3 = actions.wifi_connect(c, snap(), w["path"], "Hidden Lab", "wpa-psk", "lab-secret-1", hidden=True)
    st = wait_dev("wlan0", lambda d: d["state"] == 100 and d["active_profile"] == "Hidden Lab", 3)
    t.eq(st["devices"]["wlan0"]["active_profile"], "Hidden Lab", "a hidden network connects by name")
    t.eq(st["profiles"][r3["profile"]]["802-11-wireless"]["hidden"], True, "the hidden flag is saved")
    try:
        actions.wifi_connect(c, snap(), w["path"], "Nowhere", "wpa-psk", "some-key-123", hidden=True)
        t.ok(False, "a network that is not there fails")
    except NMError as e:
        t.eq(e.kind, "Failed", "a hidden network that is not there: NM says it was not found", e.message)
    t.ok(not any(p["connection"]["id"] == "Nowhere" for p in S.state()["profiles"].values()),
         "no profile is left behind for a network that was not found")
    try:
        actions.wifi_connect(c, snap(), w["path"], "Corp", "wpa-eap", "")
        t.ok(False, "enterprise refused")
    except NMError as e:
        t.eq(e.kind, "Invalid", "enterprise Wi-Fi is refused with a clear text")
    # airplane mode
    s = snap()
    t.eq(actions.airplane_tier(s), ("none", ""), "airplane mode while on Ethernet: no warning")
    actions.set_airplane(c, True)
    st = wait_dev("wlan0", lambda d: d["state"] == 20)
    t.ok(not st["wireless"] and not st["wwan"], "airplane mode turns the radios off")
    t.eq(st["devices"]["wlan0"]["state"], 20, "Wi-Fi is unavailable in airplane mode")
    t.ok(actions.airplane_on(snap()), "airplane mode reads as on")
    t.eq(model.device_state_text(dev(snap(), "wlan0")), "Wi-Fi is turned off", "the adapter says Wi-Fi is off")
    actions.set_airplane(c, False)
    st = wait_dev("wlan0", lambda d: d["state"] == 30)
    t.ok(st["wireless"], "airplane mode off: Wi-Fi radio back")
    # the shell's one Airplane mode (nfua_common.airplane): the kernel's radios too, Bluetooth included, back as
    # they were; a stand-in rfkill over a stand-in /sys/class/rfkill (never the real radios)
    from nfua_common import airplane
    rk = os.path.join(os.environ["NFUA_NETWORK_SYSFS"], "class", "rfkill")
    for idx, typ, name, soft in (("0", "wlan", "phy0", "0"), ("1", "bluetooth", "hci0", "0"), ("2", "bluetooth", "hci1", "1")):
        os.makedirs(os.path.join(rk, "rfkill" + idx), exist_ok=True)
        for k, v in (("type", typ), ("name", name), ("soft", soft), ("hard", "0")):
            with open(os.path.join(rk, "rfkill" + idx, k), "w") as f:
                f.write(v + "\n")
    rf_calls = []

    def rfkill(argv, timeout=5):
        rf_calls.append(" ".join(argv))
        if argv[0] != "rfkill":
            return 127, ""
        for d in (sorted(os.listdir(rk)) if argv[2] == "all" else ["rfkill" + argv[2]]):
            with open(os.path.join(rk, d, "soft"), "w") as f:
                f.write(("1" if argv[1] == "block" else "0") + "\n")
        return 0, ""

    def softs():
        return {d[6:]: open(os.path.join(rk, d, "soft")).read().strip() for d in sorted(os.listdir(rk))}
    t.ok(not actions.airplane_on(snap()), "kernel radios on: airplane mode reads off")
    actions.set_airplane(c, True, run=rfkill)
    st = wait_dev("wlan0", lambda d: d["state"] == 20)
    t.ok("rfkill block all" in rf_calls and softs() == {"0": "1", "1": "1", "2": "1"} and not st["wireless"],
         "airplane on: Wi-Fi AND Bluetooth soft-blocked, NetworkManager's Wi-Fi switch off", (rf_calls, softs()))
    t.ok(os.path.exists(airplane.snapshot_path()) and actions.airplane_on(snap()),
         "airplane on: the shell's shared snapshot is saved, the switch reads on", airplane.snapshot_path())
    t.ok(not any(x.startswith("nmcli") for x in rf_calls), "NetworkManager is switched over D-Bus, never nmcli", rf_calls)
    actions.set_airplane(c, False, run=rfkill)
    st = wait_dev("wlan0", lambda d: d["state"] == 30)
    t.ok(softs() == {"0": "0", "1": "0", "2": "1"} and st["wireless"] and not os.path.exists(airplane.snapshot_path()),
         "airplane off: Wi-Fi + hci0 back, hci1 (off before) stays off, NetworkManager's Wi-Fi back", (rf_calls, softs()))
    for d in os.listdir(rk):
        for k in os.listdir(os.path.join(rk, d)):
            os.unlink(os.path.join(rk, d, k))
        os.rmdir(os.path.join(rk, d))
    os.rmdir(rk)
    actions.wifi_forget(c, r3["profile"])
    actions.wifi_forget(c, r["profile"])


def bus_disable_enable():
    s = snap()
    e1 = dev(s, "eth1")
    t.eq(actions.disable_tier(e1)[0], "none", "disabling an unplugged port has no warning")
    actions.disable_device(c, s, e1["path"])
    s = snap()
    t.ok(dev(s, "eth1")["disabled"], "eth1 shows as disabled")
    actions.enable_device(c, s, e1["path"])
    t.ok(not dev(snap(), "eth1")["disabled"], "eth1 enabled again")
    e0 = dev(s, "eth0")
    t.eq(actions.disable_tier(e0)[0], "red", "disabling the adapter in use is red")
    pend = actions.disable_device(c, s, e0["path"])
    t.ok(pend and pend.checkpoint, "disabling the primary adapter makes a checkpoint")
    st = wait_dev("eth0", lambda d: d["state"] == 30)
    t.eq((st["devices"]["eth0"]["state"], st["devices"]["eth0"]["autoconnect"]), (30, False), "eth0 disconnected and held")
    actions.revert_disable(c, pend)
    st = wait_dev("eth0", lambda d: d["state"] == 100)
    t.eq(st["devices"]["eth0"]["active_profile"], "Wired connection 1", "Revert brings the connection back")
    t.ok(st["devices"]["eth0"]["autoconnect"], "and its automatic connection")


def bus_hotplug():
    seen = []
    stop = c.watch(lambda kind, path: seen.append(kind))
    p = S.control({"op": "add_device", "device": {"iface": "usb0", "kind": "ethernet", "carrier": True, "speed": 100}})
    fixture.pump(1.0, lambda: "added" in seen)
    t.ok("added" in seen, "DeviceAdded reaches the watcher")
    t.ok(dev(snap(), "usb0") is not None, "a new adapter shows up")
    S.control({"op": "remove_device", "iface": "usb0"})
    fixture.pump(1.0, lambda: "removed" in seen)
    t.ok("removed" in seen, "DeviceRemoved reaches the watcher")
    t.eq(dev(snap(), "usb0"), None, "the adapter is gone from the list")
    S.control({"op": "carrier", "iface": "eth1", "on": True})
    t.eq(model.device_state_text(dev(snap(), "eth1")), "Disconnected", "cable plugged in: eth1 is no longer unplugged")
    S.control({"op": "carrier", "iface": "eth1", "on": False})
    stop()
    t.ok(p.startswith("/org/freedesktop/NetworkManager/Devices/"), "stand-in device path")


def bus_proxy():
    from nfua_network import proxy
    t.ok(proxy.available(), "the proxy schema is there (memory backend)")
    cur = proxy.read()
    t.eq(cur["mode"], "none", "proxy starts off")
    bad = dict(cur, mode="manual", host="http://proxy.example", port=99999)
    fields = {f for f, _t in proxy.check(bad)}
    t.eq(fields, {"host", "port"}, "proxy: a URL as host and a bad port are refused")
    t.ok(proxy.check(dict(cur, mode="auto", script="proxy.example/x.pac")), "proxy: a script address needs http(s)://")
    t.ok(proxy.check(dict(cur, mode="manual", host="proxy.example", port=3128, bypass=["bad name!"])),
         "proxy: a bad bypass entry is refused")
    cfg = dict(cur, mode="manual", host="proxy.example", port=3128, bypass=["*.intra.example", "192.0.2.0/24"],
               bypass_local=True)
    t.eq(proxy.check(cfg), [], "a good proxy setting passes")
    pl = proxy.plan(cfg)
    t.ok(pl["next_sign_in"] and any(c[0] == "Proxy server" for c in pl["changes"]), "proxy plan lists the server", pl["changes"])
    b1 = proxy.write(cfg)
    now = proxy.read()
    t.eq((now["mode"], now["host"], now["port"]), ("manual", "proxy.example", 3128), "proxy written to GSettings")
    t.eq(sorted(now["bypass"]), ["*.intra.example", "192.0.2.0/24"], "bypass list written")
    t.ok(now["bypass_local"], "local addresses bypass the proxy")
    with open(proxy.env_path()) as f:
        env = f.read()
    t.ok("http_proxy=http://proxy.example:3128/" in env and "HTTPS_PROXY=http://proxy.example:3128/" in env,
         "the sign-in variables are written")
    t.ok("no_proxy=localhost,127.0.0.0/8,::1,.local,.intra.example,192.0.2.0/24" in env, "no_proxy written", env)
    t.ok(proxy.env_path().startswith(os.environ["HOME"]), "the variables file is in the (throwaway) home")
    proxy.write(dict(cfg, mode="auto", script="http://proxy.example/proxy.pac"))
    t.eq((proxy.read()["mode"], proxy.read()["script"]), ("auto", "http://proxy.example/proxy.pac"), "setup script written")
    t.ok(not os.path.exists(proxy.env_path()), "a setup script removes the variables file (variables cannot hold it)")
    proxy.undo(b1)
    t.eq(proxy.read()["mode"], "none", "undo of the first backup: proxy off again")
    t.ok(not os.path.exists(proxy.env_path()), "undo: no variables file, as before")
    keep = os.environ.pop("NFUA_NETWORK_GSETTINGS")
    try:
        proxy.write(cfg)
        t.ok(False, "inside the harness the real proxy settings are refused")
    except proxy.ProxyError:
        t.ok(True, "inside the harness the real proxy settings are refused")
    finally:
        os.environ["NFUA_NETWORK_GSETTINGS"] = keep


def bus_reset():
    from nfua_network import proxy
    proxy.write({"mode": "manual", "host": "proxy.example", "port": 3128, "script": "", "bypass": [], "bypass_local": False})
    s = snap()
    actions.disable_device(c, s, dev(s, "eth1")["path"])
    c.set_radio("WirelessEnabled", False)
    wait_dev("wlan0", lambda d: d["state"] == 20)
    s = snap()
    before = {p["uuid"] for p in s["profiles"]}
    pl = actions.reset_plan(s)
    t.eq(sorted(p["id"] for p in pl["delete"]), sorted(p["id"] for p in s["profiles"] if p["kind"] != "loopback"),
         "the reset plan deletes every profile but loopback")
    t.eq(sorted(pl["passwords"]), ["Library Wi-Fi"], "the reset plan names the connections whose password is asked again")
    t.ok("Passwords will be asked again for: Library Wi-Fi" in actions.passwords_text(pl["passwords"]),
         "the password sentence names them")
    t.ok("nothing has to be typed" in actions.passwords_text([]), "with none, it says so")
    pend = actions.network_reset(c, s, keep_seconds=30)
    t.eq(actions.backup_passwords(pend.backup), ["Library Wi-Fi"], "the reset copy remembers which ones come back without a password")
    st = wait_dev("eth0", lambda d: d["state"] == 100, 3)
    names = sorted(p["connection"]["id"] for p in st["profiles"].values())
    t.eq(names, ["Wired connection 1", "Wired connection 2", "lo"], "after the reset: one fresh profile per Ethernet port", names)
    t.eq(st["devices"]["eth0"]["active_profile"], "Wired connection 1", "eth0 connects with its fresh profile")
    t.ok(st["devices"]["eth0"]["ip4"] == [["192.0.2.50", 24]], "with DHCP")
    t.ok(st["wireless"] and st["devices"]["eth1"]["autoconnect"], "Wi-Fi on and eth1 enabled again")
    t.eq(proxy.read()["mode"], "none", "the proxy is off")
    t.ok(pend.checkpoint, "a rollback point was made")
    t.ok(os.path.isfile(os.path.join(pend.backup, "manifest.json")), "every profile was backed up first")
    t.ok(all("books-and-more" not in open(os.path.join(pend.backup, f)).read() for f in os.listdir(pend.backup)),
         "the reset backup holds no Wi-Fi key")
    actions.revert_reset(c, pend)
    st = wait_dev("eth0", lambda d: d["state"] == 100, 3)
    after = {p["connection"]["uuid"] for p in st["profiles"].values()}
    t.eq(after, before, "Revert: exactly the old profiles are back (same uuids, fresh ones gone)")
    t.eq(st["devices"]["eth0"]["active_profile"], "Wired connection 1", "Revert: eth0 on its old profile")
    t.ok(not st["wireless"] and not st["devices"]["eth1"]["autoconnect"], "Revert: Wi-Fi off and eth1 disabled again, as before")
    t.eq(proxy.read()["mode"], "manual", "Revert: the proxy is back")
    lib = next(p for p in st["profiles"].values() if p["connection"]["id"] == "Library Wi-Fi")
    t.eq(lib["802-11-wireless-security"].get("psk"), "<secret>", "Revert within the countdown: the Wi-Fi key is back too")
    t.eq(pend.in_memory, {}, "after the revert no password is held any more")
    # Keep, then restore later from the backup folder
    s = snap()
    pend = actions.network_reset(c, s, keep_seconds=30)
    wait_dev("eth0", lambda d: d["state"] == 100, 3)
    t.ok(actions.keep(c, pend), "Keep after a reset")
    t.eq(S.state()["checkpoints"], [], "Keep: no rollback point left")
    folder = actions.reset_backups()[0][0]
    t.eq(folder, pend.backup, "the reset backup is listed")
    t.eq(pend.in_memory, {}, "Keep drops the passwords held for a revert")
    n = actions.restore_reset_backup(c, folder)
    st = S.state()
    lib = next(p for p in st["profiles"].values() if p["connection"]["id"] == "Library Wi-Fi")
    t.eq(lib["802-11-wireless-security"].get("psk"), None, "a later restore brings Library Wi-Fi back without its key")
    t.ok(n >= 3 and before <= {p["connection"]["uuid"] for p in st["profiles"].values()},
         "Restore later: every saved profile is added back", n)
    # tidy: back to the fixture's state for the rest
    for p in list(st["profiles"]):
        if st["profiles"][p]["connection"]["uuid"] not in before:
            c.delete_profile(p)
    c.set_radio("WirelessEnabled", True)
    s = snap()
    c.activate(c.profile_by_uuid("11111111-1111-4111-8111-111111111111"), dev(s, "eth0")["path"])
    wait_dev("eth0", lambda d: d["state"] == 100, 3)
    s = snap()
    for d in s["devices"]:
        if not d["autoconnect"]:
            c.set_autoconnect(d["path"], True)
    proxy.write({"mode": "none", "host": "", "port": 8080, "script": "", "bypass": [], "bypass_local": False})
    S.control({"op": "deny", "what": ["checkpoint"]})
    try:
        s = snap()
        before2 = {p["uuid"] for p in s["profiles"]}
        pend = actions.network_reset(c, s, keep_seconds=30)
        t.eq(pend.checkpoint, None, "no checkpoint permission: the reset still runs on its own backup")
        actions.revert_reset(c, pend)
        st = wait_dev("eth0", lambda d: d["state"] == 100, 3)
        t.eq({p["connection"]["uuid"] for p in st["profiles"].values()}, before2,
             "Revert without a checkpoint: the backup brings every profile back")
        t.eq(st["devices"]["eth0"]["active_profile"], "Wired connection 1", "and eth0 connects with its old profile again")
    finally:
        S.control({"op": "deny", "what": []})


def bus_reset_rfkill():
    """Network reset clears the kernel's SOFT radio blocks (airplane mode through nfua_common.airplane, or rfkill by
    hand) and drops the shell's airplane snapshot; a HARD block (a hardware switch) is never touched and is reported;
    Revert blocks the same radios again and puts the snapshot back. A stand-in rfkill over a stand-in
    /sys/class/rfkill (never the real radios)."""
    import json
    from nfua_common import airplane
    rk = os.path.join(os.environ["NFUA_NETWORK_SYSFS"], "class", "rfkill")
    radios = (("0", "wlan", "phy0", "1", "0"),         # airplane mode
              ("1", "bluetooth", "hci0", "1", "0"),    # airplane mode
              ("2", "wlan", "phy1", "0", "1"),         # a hardware switch only
              ("3", "bluetooth", "hci1", "1", "1"))    # both: the soft block goes, the hard one stays
    for idx, typ, name, soft, hard in radios:
        os.makedirs(os.path.join(rk, "rfkill" + idx), exist_ok=True)
        for k, v in (("type", typ), ("name", name), ("soft", soft), ("hard", hard)):
            with open(os.path.join(rk, "rfkill" + idx, k), "w") as f:
                f.write(v + "\n")
    calls = []

    def rfkill(argv, timeout=5):
        calls.append(" ".join(argv))
        if argv[0] != "rfkill" or argv[1] not in ("block", "unblock"):
            return 127, ""
        for d in (sorted(os.listdir(rk)) if argv[2] == "all" else ["rfkill" + argv[2]]):
            with open(os.path.join(rk, d, "soft"), "w") as f:      # rfkill changes soft blocks only
                f.write(("1" if argv[1] == "block" else "0") + "\n")
        return 0, ""

    def blocks():
        return {d[6:]: (open(os.path.join(rk, d, "soft")).read().strip(), open(os.path.join(rk, d, "hard")).read().strip())
                for d in sorted(os.listdir(rk))}
    snap_file = airplane.snapshot_path()
    os.makedirs(os.path.dirname(snap_file), exist_ok=True)
    saved = {"v": 1, "time": 1, "rfkill": [{"idx": 0, "type": "wlan", "name": "phy0", "soft": False, "hard": False}],
             "nm": {"wifi": "enabled", "wwan": None}, "bluez": None, "rfkill_ok": True}
    with open(snap_file, "w") as f:
        json.dump(saved, f)
    s = snap()
    pl = actions.reset_plan(s)
    prk = pl.get("rfkill") or {"unblock": [], "hard": []}
    t.eq(([r["idx"] for r in prk["unblock"]], [r["idx"] for r in prk["hard"]]), ([0, 1, 3], [2, 3]),
         "the reset plan: soft-blocked radios to unblock, hard-blocked ones named")
    t.ok(any("rfkill unblock" in x and "Bluetooth hci0" in x for x in pl["steps"]) and
         any("hardware switch" in x and "Wi-Fi phy1" in x for x in pl["steps"]),
         "the reset dialog's steps name the rfkill step and the hardware switch", pl["steps"])
    log_before = len(journal.lines(10 ** 6))
    try:
        pend = actions.network_reset(c, s, keep_seconds=30, run=rfkill)
    except TypeError:                                  # a reset without the rfkill step (no runner to give)
        pend = actions.network_reset(c, s, keep_seconds=30)
    wait_dev("eth0", lambda d: d["state"] == 100, 3)
    t.eq(blocks(), {"0": ("0", "0"), "1": ("0", "0"), "2": ("0", "1"), "3": ("0", "1")},
         "after the reset: every soft block cleared, the hard blocks untouched", (calls, blocks()))
    t.eq(sorted(calls), ["rfkill unblock 0", "rfkill unblock 1", "rfkill unblock 3"],
         "only the soft-blocked radios are unblocked, one by one (never 'all', never the hard-only one)", calls)
    t.ok(not os.path.exists(snap_file), "after the reset: the shell's airplane snapshot is dropped", snap_file)
    t.ok(not actions.airplane_on(snap()), "after the reset: airplane mode reads off")
    res = getattr(pend, "rfkill", None) or {"unblocked": [], "failed": [], "hard": []}
    t.eq((res["unblocked"], res["failed"], [r["idx"] for r in res["hard"]]), ([0, 1, 3], [], [2, 3]),
         "the result reports the radios unblocked and the ones a hardware switch keeps off")
    t.eq(((pend.as_dict().get("rfkill") or {}).get("hard") or [{}])[0].get("name"), "phy1",
         "the pending reset's dict carries the rfkill result")
    new = journal.lines(10 ** 6)[log_before:]
    t.ok(any("\tnetwork reset\tall\tdone\t" in x for x in new), "the reset's own journal line is kept", new)
    t.ok(any("\tnetwork reset\tradios\tunblocked 0,1,3\t" in x and "Wi-Fi phy1" in x for x in new),
         "a journal line for the radios (hardware switch named)", new)
    calls[:] = []
    actions.revert_reset(c, pend)
    wait_dev("eth0", lambda d: d["state"] == 100, 3)
    t.eq(blocks(), {"0": ("1", "0"), "1": ("1", "0"), "2": ("0", "1"), "3": ("1", "1")},
         "Revert: the same radios are soft-blocked again, the hard-only one left alone", (calls, blocks()))
    with open(snap_file) as f:
        t.eq(json.load(f), saved, "Revert: the airplane snapshot of that moment is back")
    # no rfkill program that works: the reset still runs and says which radios stayed blocked
    calls[:] = []
    pend = actions.network_reset(c, snap(), keep_seconds=30, run=lambda argv, timeout=5: (calls.append(argv), (1, ""))[1])
    wait_dev("eth0", lambda d: d["state"] == 100, 3)
    t.eq((pend.rfkill["unblocked"], pend.rfkill["failed"]), ([], [0, 1, 3]), "rfkill failing: the reset goes on and reports it")
    actions.revert_reset(c, pend)
    wait_dev("eth0", lambda d: d["state"] == 100, 3)
    for d in os.listdir(rk):
        for k in os.listdir(os.path.join(rk, d)):
            os.unlink(os.path.join(rk, d, k))
        os.rmdir(os.path.join(rk, d))
    os.rmdir(rk)
    try:
        os.unlink(snap_file)
    except OSError:
        pass


def bus_vpn():
    from nfua_network import vpnimport
    files = fixture.write_vpn_files(os.path.join(W, "vpnfiles"))
    kinds = [k for k, _s, _l in vpnimport.kinds()]
    t.ok("wireguard" in kinds, "WireGuard import is always offered (libnm)")
    t.eq(vpnimport.guess(files["wireguard"]), "wireguard", "a WireGuard file is recognised")
    t.eq(vpnimport.guess(files["openvpn"]), "openvpn", "an OpenVPN file is recognised")
    t.eq(vpnimport.guess(files["junk"]), "", "a text file is not taken for a VPN file")
    r = vpnimport.read(files["junk"], "wireguard")
    t.ok(not r["ok"] and "WireGuard" in r["error"], "a wrong file: libnm's own refusal is shown", r)
    r = vpnimport.read(files["wireguard"], "wireguard")
    t.ok(r["ok"], "libnm imports the WireGuard file", r.get("error"))
    p = r["profile"]
    sm = vpnimport.summary(p)
    t.eq((sm["kind"], sm["server"], sm["full_tunnel"], sm["interface"]), ("wireguard", "vpn.example:51820", True, "wg-office"),
         "WireGuard summary: server, all traffic, interface")
    t.ok("<hidden>" in p.text() and "AQEBAQ" not in p.text(), "the private key never shows in the profile text")
    s0 = snap()
    path = actions.vpn_add(c, s0, p)
    st = S.state()
    t.eq(st["profiles"][path]["connection"]["id"], "wg-office", "the WireGuard profile was added")
    t.eq(st["profiles"][path]["wireguard"].get("private-key"), "<secret>", "NetworkManager keeps the private key")
    t.eq(st["profiles"][path]["connection"]["autoconnect"], False, "a new VPN never connects on its own")
    b = journal.backups(st["profiles"][path]["connection"]["uuid"])
    t.ok(b and "AQEBAQ" not in open(b[0][0]).read() and "AwMDAw" not in open(b[0][0]).read(),
         "the backup holds neither the private nor the preshared key")
    pr = model.find_profile(snap(), "wg-office")
    t.eq((pr["kind"], pr["vpn_kind"], pr["full_tunnel"]), ("wireguard", "wireguard", True), "the snapshot knows the VPN")
    t.eq(actions.vpn_tier(snap(), pr)[0], "yellow", "connecting a full-tunnel VPN is yellow")
    actions.vpn_connect(c, path)
    st = wait_dev("wg-office", lambda d: d["state"] == 100, 3)
    t.ok("wg-office" in st["devices"] and st["devices"]["wg-office"]["ip4"] == [["10.66.0.2", 32]],
         "WireGuard connects: its device appears with the file's address")
    pr = model.find_profile(snap(), "wg-office")
    t.ok(pr["active"] and pr["active_state"] == 2, "the profile reads as connected")
    actions.vpn_disconnect(c, pr["active"])
    fixture.wait_state(S, lambda st: "wg-office" not in st["devices"], 3)
    t.ok("wg-office" not in S.state()["devices"], "Disconnect removes the WireGuard device")
    s0 = snap()
    path2 = actions.vpn_add(c, s0, p)
    t.eq(S.state()["profiles"][path2]["connection"]["id"], "wg-office 2", "importing the same file twice gets a new name")
    actions.wifi_forget(c, path2)
    if "openvpn" not in kinds:
        t.ok(True, "SKIP OpenVPN checks: no OpenVPN plugin on this computer")
        return
    r = vpnimport.read(files["openvpn"], "openvpn")
    t.ok(r["ok"], "the OpenVPN plugin imports the .ovpn file", r.get("error"))
    p = r["profile"]
    kp = actions.vpn_prepare(snap(), p, password="pw-1", store="keyring")
    t.eq((kp.get("vpn", "data")["password-flags"], kp.get("vpn", "secrets").get("password")), ("1", "pw-1"),
         "keyring choice: agent-owned, password handed over once for the agent to keep")
    ap = actions.vpn_prepare(snap(), p, password="pw-1", store="ask")
    t.eq((ap.get("vpn", "data")["password-flags"], ap.get("vpn", "secrets").get("password")), ("2", None),
         "ask-every-time choice: not saved, no password in the profile")
    sm = vpnimport.summary(p)
    t.eq((sm["kind"], sm["server"], sm["needs_password"]), ("openvpn", "vpn.example:1194", True), "OpenVPN summary")
    ca = (p.get("vpn", "data", {}) or {}).get("ca", "")
    t.ok(ca.startswith(os.environ["HOME"]), "the inline certificate went into the (throwaway) home", ca)
    path = actions.vpn_add(c, snap(), p, name="Office VPN", username="jdoe")
    actions.vpn_connect(c, path)
    fixture.wait_state(S, lambda st: any("vpn-no-secrets" in x for x in S.calls()), 3)
    t.ok(any("vpn-no-secrets Office VPN" in x for x in S.calls()), "without a password the VPN cannot connect (no secret agent)")
    actions.wifi_forget(c, path)
    path = actions.vpn_add(c, snap(), p, name="Office VPN", username="jdoe", password="s3cret-word")
    st = S.state()
    t.eq(st["profiles"][path]["vpn"]["data"]["password-flags"], "0", "a password given at import is kept by NetworkManager")
    t.eq(st["profiles"][path]["vpn"]["data"]["username"], "jdoe", "and the user name")
    t.ok(all("s3cret-word" not in x for x in S.calls()) and all("s3cret-word" not in x for x in journal.lines(300)),
         "the password is in no log")
    a = actions.vpn_connect(c, path)
    st = fixture.wait_state(S, lambda st: any(1 for x in [0]) and model.find_profile(snap(), "Office VPN")["active_state"] == 2, 3)
    t.eq(model.find_profile(snap(), "Office VPN")["active_state"], 2, "with the password the OpenVPN connection comes up")
    actions.vpn_disconnect(c, a)
    actions.wifi_forget(c, path)


def bus_hotspot():
    import time as _t
    leases = os.path.join(S.sysfs, "leases")
    os.makedirs(leases, exist_ok=True)
    with open(os.path.join(leases, "dnsmasq-wlan0.leases"), "w") as f:
        f.write("%d 02:aa:bb:cc:00:01 10.42.0.23 phone-of-alice *\n%d 02:aa:bb:cc:00:02 10.42.0.57 * *\n"
                "%d 02:aa:bb:cc:00:03 10.42.0.90 old-tablet *\n" % (_t.time() + 3600, _t.time() + 3600, _t.time() - 60))
    st = actions.hotspot_state(snap())
    t.ok(st["capable"] and not st["on"] and st["profile"] is None and st["why"] == "", "hotspot: capable, off, no profile yet")
    t.eq(st["share_from"]["iface"], "eth0", "hotspot shares the Ethernet connection")
    try:
        actions.hotspot_on(c, snap())
        t.ok(False, "on without a profile is refused")
    except NMError as e:
        t.ok("name and password" in e.message, "on without a profile asks for name and password first")
    try:
        actions.hotspot_save(c, snap(), "NFUA-test", "short")
        t.ok(False, "a short hotspot password is refused")
    except NMError as e:
        t.eq(e.kind, "Invalid", "a short hotspot password is refused before NetworkManager is asked")
    pw = wifi.random_password()
    t.ok(len(pw) == 12 and wifi.check_key("wpa-psk", pw) is None, "the suggested password is a valid WPA2 key")
    path = actions.hotspot_save(c, snap(), "NFUA-test", "phone-friendly-1", "bg")
    p = S.state()["profiles"][path]
    t.eq((p["802-11-wireless"]["mode"], p["802-11-wireless"]["band"], p["ipv4"]["method"], p["connection"]["autoconnect"],
          p["802-11-wireless-security"]["psk-flags"]), ("ap", "bg", "shared", False, 0),
         "hotspot profile: access point, 2.4 GHz, IPv4 shared, not automatic, key kept by NetworkManager")
    t.eq(actions.hotspot_tier(snap()), ("none", ""), "turning the hotspot on while on Ethernet needs no warning")
    t.eq(actions.hotspot_on(c, snap()), None, "no countdown when the shared connection is not on Wi-Fi")
    st2 = wait_dev("wlan0", lambda d: d["state"] == 100, 3)
    t.eq(st2["devices"]["wlan0"]["ip4"], [["10.42.0.1", 24]], "the hotspot is up with NetworkManager's shared address")
    t.eq(st2["devices"]["eth0"]["active_profile"], "Wired connection 1", "Ethernet stays connected")
    st = actions.hotspot_state(snap())
    t.ok(st["on"], "hotspot reads as on")
    t.eq([cl[1] for cl in st["clients"]], ["10.42.0.23", "10.42.0.57"], "connected devices from the leases (expired left out)")
    t.eq(st["clients"][0][2], "phone-of-alice", "a device's name")
    t.eq(actions.hotspot_password(c, snap()), "phone-friendly-1", "the password is read back for the page")
    actions.hotspot_save(c, snap(), "NFUA-test", "a-new-password-2", "")
    t.eq(S.state()["profiles"][path]["802-11-wireless"].get("band"), None, "band back to any")
    t.eq(actions.hotspot_password(c, snap()), "a-new-password-2", "the new password is saved")
    actions.hotspot_save(c, snap(), "NFUA-renamed", "", "a")
    t.eq(S.state()["profiles"][path]["802-11-wireless"]["ssid"], "NFUA-renamed", "hotspot_save updates SSID")
    t.eq(S.state()["profiles"][path]["802-11-wireless"].get("band"), "a", "hotspot_save updates band")
    t.eq(actions.hotspot_password(c, snap()), "a-new-password-2",
         "hotspot_save with blank password keeps the existing hotspot PSK untouched")
    t.ok(all("phone-friendly-1" not in x and "a-new-password-2" not in x for x in journal.lines(300)), "no password in the log")
    actions.hotspot_off(c, snap())
    st2 = wait_dev("wlan0", lambda d: d["state"] == 30, 3)
    t.eq(st2["devices"]["wlan0"]["state"], 30, "hotspot off")
    # on the adapter that carries the connection: red, checkpoint, revert brings the Wi-Fi back
    s0 = snap()
    c.deactivate(dev(s0, "eth0")["active"])
    wait_dev("eth0", lambda d: d["state"] == 30)
    cafe = actions.wifi_connect(c, snap(), dev(snap(), "wlan0")["path"], "CafeOpen", "open")
    wait_dev("wlan0", lambda d: d["state"] == 100, 3)
    s1 = snap()
    t.eq(actions.hotspot_tier(s1)[0], "red", "hotspot on the Wi-Fi that carries the connection: red")
    pend = actions.hotspot_on(c, s1, keep_seconds=30)
    t.ok(pend is not None and pend.checkpoint, "a checkpoint guards it")
    wait_dev("wlan0", lambda d: d["active_profile"] == "Hotspot" and d["state"] == 100, 3)
    actions.revert_for(pend)(c, pend)
    st2 = wait_dev("wlan0", lambda d: d["active_profile"] == "CafeOpen" and d["state"] == 100, 3)
    t.eq(st2["devices"]["wlan0"]["active_profile"], "CafeOpen", "Revert: the Wi-Fi connection is back")
    c.deactivate(dev(snap(), "wlan0")["active"])
    actions.wifi_forget(c, cafe["profile"])
    c.activate(model.find_profile(snap(), "Wired connection 1")["path"], dev(snap(), "eth0")["path"])
    wait_dev("eth0", lambda d: d["state"] == 100, 3)
    # adapters that cannot
    S.control({"op": "caps", "iface": "wlan0", "caps": 0x3f})
    st = actions.hotspot_state(snap())
    t.ok(not st["capable"] and "access point" in st["why"], "an adapter without AP mode is explained", st["why"])
    try:
        actions.hotspot_on(c, snap())
        t.ok(False, "refused")
    except NMError as e:
        t.ok("access point" in e.message, "and refused")
    S.control({"op": "caps", "iface": "wlan0", "caps": 0x7ff})
    c.set_radio("WirelessEnabled", False)
    wait_dev("wlan0", lambda d: d["state"] == 20)
    t.ok("Wi-Fi is turned off" in actions.hotspot_state(snap())["why"], "Wi-Fi off is explained")
    c.set_radio("WirelessEnabled", True)
    wait_dev("wlan0", lambda d: d["state"] == 30)
    c.delete_profile(path)


def bus_not_running():
    S.stop_nm()
    c2 = nm.Client()
    s = model.snapshot(c2)
    t.ok(not s["running"], "NM not running is reported, not a crash")
    t.eq(s["error"], "NetworkManager is not running", "with a plain message")
    t.eq(s["devices"], [], "no devices then")
    try:
        c2.activate("/x", "/y")
        t.ok(False, "a call without NM raises")
    except NMError as e:
        t.eq(e.kind, "NotRunning", "a call without NM says NotRunning", e.message)
    S.start_nm()
    t.ok(model.snapshot(nm.Client())["running"], "NM back: read again")


def bus_gate():
    keep = dict(os.environ)
    try:
        os.environ["NFUA_NETWORK_TEST_BUS"] = "0"
        c3 = nm.Client()
        try:
            c3.profiles()
            t.ok(False, "the real bus is refused inside the harness")
        except NMError as e:
            t.eq(e.kind, "Refused", "inside the harness the real system bus is never even read")
        from nfua_common import automation
        pfx = automation.prefixes()[0]
        os.environ["NFUA_NETWORK_TEST_BUS"] = "1"
        os.environ[pfx + "SOMETHING"] = "1"
        t.eq(gate.gate(), None, "the stand-in bus may be changed whatever the environment")
    finally:
        os.environ.clear()
        os.environ.update(keep)
    # an automation process outside the harness: the CLI child refuses every write
    env = {k: v for k, v in os.environ.items() if not k.startswith("NFUA_HARNESS") and k not in (
        "NFUA_NETWORK_TEST_BUS", "NFUA_COMMON_RESTART_TEST", "NFUA_HIDDEN_DISPLAY")}
    env[automation.prefixes()[0] + "TEST"] = "1"
    code = ("import sys; sys.path.insert(0, %r); from nfua_network import wire, gate; print(gate.gate(parents=False))"
            % os.path.dirname(HERE))
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True).stdout.strip()
    t.eq(out, gate.AUTOMATION_GATE, "an automation session outside any harness is read-only")


def bus_wifi_powersave():
    s = snap()
    lib = model.find_profile(s, "Library Wi-Fi")
    t.eq(lib["powersave"], 0, "a Wi-Fi profile without the key reads as default (0)")
    eth = model.find_profile(s, "Wired connection 1")
    t.ok("powersave" not in eth, "an Ethernet profile has no power saving")
    n = len(S.calls())
    for bad in (4, -1, "off"):
        t.raises(NMError, lambda b=bad: actions.set_wifi_powersave(c, lib["path"], b), "value %r refused before NM" % (bad,))
    t.raises(NMError, lambda: actions.set_wifi_powersave(c, eth["path"], wifi.PS_DISABLE),
             "an Ethernet profile is refused (power saving is a Wi-Fi setting)")
    t.eq([x for x in S.calls()[n:] if x.startswith("Update")], [], "nothing refused reached NetworkManager")
    backups = len(os.listdir(journal._backup_dir(create=True)))
    t.ok(actions.set_wifi_powersave(c, lib["path"], wifi.PS_DISABLE), "power saving off is written")
    st = S.state()["profiles"][lib["path"]]
    t.eq(st["802-11-wireless"].get("powersave"), 2, "the stand-in NetworkManager holds powersave = 2 (disable)")
    t.ok(any(x.startswith("Update2") for x in S.calls()[n:]), "written with Update2 (NetworkManager asks polkit)")
    t.ok(not any(x.startswith(("Reapply", "Activate", "Deactivate", "Disconnect")) for x in S.calls()[n:]),
         "nothing is reconnected: it applies at the next connect")
    t.eq(model.find_profile(snap(), lib["path"])["powersave"], 2, "read back as off")
    t.eq(len(os.listdir(journal._backup_dir(create=True))), backups + 1, "a copy of the profile was kept first")
    t.ok(any("wifi power saving" in x and "Library Wi-Fi" in x and "off" in x for x in journal.lines(20)),
         "one change-log line names the network and the value")
    n = len(S.calls())
    t.eq(actions.set_wifi_powersave(c, lib["path"], wifi.PS_DISABLE), False, "the same value again: no write")
    t.eq([x for x in S.calls()[n:] if x.startswith("Update")], [], "and NetworkManager is not asked")
    actions.set_wifi_powersave(c, lib["path"], wifi.PS_ENABLE)
    t.eq(S.state()["profiles"][lib["path"]]["802-11-wireless"].get("powersave"), 3, "on = 3 (enable)")
    actions.set_wifi_powersave(c, lib["path"], wifi.PS_DEFAULT)
    st = S.state()["profiles"][lib["path"]]
    t.eq(st["802-11-wireless"].get("powersave"), 0, "back to the system default (0)")
    t.eq(st["802-11-wireless"]["ssid"], "Library", "the rest of the profile is untouched (SSID)")
    t.eq(st["802-11-wireless-security"]["psk"], "<secret>", "the key NetworkManager keeps is untouched")
    S.control({"op": "deny", "what": ["update"]})
    try:
        t.raises(NMError, lambda: actions.set_wifi_powersave(c, lib["path"], wifi.PS_DISABLE),
                 "polkit says no: the error reaches the caller")
    finally:
        S.control({"op": "deny", "what": []})
    t.eq(S.state()["profiles"][lib["path"]]["802-11-wireless"].get("powersave"), 0, "a refused write changes nothing")


def bus_regdomain_helper():
    from nfua_network import regdomain
    t.eq(regdomain.helper_ready(c), False, "without the hardware setup's helper: not ready")
    t.raises(NMError, lambda: regdomain.helper_info(c), "GetInfo without the helper: an error, no hang")
    S.start_hwhelper()
    try:
        t.eq(regdomain.helper_ready(c), True, "the stand-in helper on the private system bus: ready")
        info = regdomain.helper_info(c)
        t.eq((info["derived"]["country"], info["configured"]), ("UA", None), "GetInfo: UA derived, nothing set")
        res = regdomain.set_country(c, "ua")
        t.eq((res["applied"], res["applied_now"]), ("UA", True), "SetRegdomain through the app's own D-Bus client")
        t.eq(S.hw_calls(), ["SetRegdomain UA"], "the helper got the upper-case code once")
        t.ok(any("wifi country" in x and "UA" in x for x in journal.lines(20)), "one change-log line")
        t.eq(regdomain.helper_info(c)["configured"], "UA", "read back")
        for answer, kind in (("deny", "Denied"), ("dismiss", "Denied"), ("invalid", "Invalid"), ("automation", "Refused")):
            S.hw_answer(answer)
            try:
                regdomain.set_country(c, "DE")
                t.ok(False, "helper answer %s: an error" % answer)
            except NMError as e:
                t.eq(e.kind, kind, "helper answer %s -> %s" % (answer, kind))
        S.hw_answer("")
        n = len(S.hw_calls())
        keep = dict(os.environ)
        try:
            os.environ["NFUA_NETWORK_TEST_BUS"] = "0"           # the gate: inside a harness only the test bus
            t.raises(NMError, lambda: regdomain.set_country(nm.Client(), "DE"), "the gate refuses the change")
        finally:
            os.environ.clear()
            os.environ.update(keep)
        t.eq(len(S.hw_calls()), n, "a refused change never reaches the helper")
    finally:
        S.stop_hwhelper()
    t.eq(regdomain.helper_ready(c), False, "helper gone: not ready again")


def bus_wifi_password_qr():
    lib = model.find_profile(snap(), "Library Wi-Fi")
    info = actions.wifi_password(c, lib["path"])
    t.eq((info["ssid"], info["security"], info["password"]), ("Library", "WPA", "books-and-more"),
         "saved Wi-Fi password retrieved on demand")
    t.eq(info["qr"], "WIFI:T:WPA;S:Library;P:books-and-more;;", "QR payload matches")
    t.ok(all("books-and-more" not in x for x in journal.lines(200)), "revealed password never enters the journal")
    S.control({"op": "deny", "what": ["secrets"]})
    try:
        try:
            actions.wifi_password(c, lib["path"])
            t.ok(False, "polkit denial on secrets raises NMError")
        except NMError as e:
            t.eq(e.kind, "Denied", "secrets denial maps to Denied")
    finally:
        S.control({"op": "deny", "what": []})
    keep = dict(os.environ)
    try:
        os.environ["NFUA_NETWORK_TEST_BUS"] = "0"
        t.raises(NMError, lambda: actions.wifi_password(nm.Client(), lib["path"]), "gate refuses password reveal")
    finally:
        os.environ.clear()
        os.environ.update(keep)


def bus_vpn_privacy_and_kill_switch():
    import base64
    from nfua_network import vpnimport
    key = lambda b: base64.b64encode(bytes([b]) * 32).decode()
    wg_txt = ("[Interface]\nPrivateKey = %s\nAddress = 10.66.0.2/32\nDNS = 10.66.0.1\n\n"
              "[Peer]\nPublicKey = %s\nEndpoint = 203.0.113.10:51820\nAllowedIPs = 0.0.0.0/0, ::/0\n"
              % (key(11), key(12)))
    res = vpnimport.read_text(wg_txt, "wireguard")
    t.ok(res["ok"], "read_text imports pasted WireGuard config", res)
    p = res["profile"]
    path = actions.vpn_add(c, snap(), p, name="WG Privacy", dns_leak=True, allow_lan=False, autoconnect=True)
    raw = S.state()["profiles"][path]
    t.eq(raw["ipv4"]["dns-priority"], -50, "dns_leak sets ipv4.dns-priority = -50")
    t.ok("~." in (raw["ipv4"].get("dns-search") or []), "dns_leak sets ipv4.dns-search = ~.")
    t.eq(raw["user"]["data"].get("nfua.allow-lan"), "0", "allow_lan=False saved in user.data")
    t.eq(raw["connection"]["autoconnect"], True, "autoconnect saved")
    actions.set_vpn_options(c, snap(), path, dns_leak=False, allow_lan=True, autoconnect=False)
    raw2 = S.state()["profiles"][path]
    t.ok(raw2["ipv4"].get("dns-priority", 0) >= 0, "dns_leak=False clears negative dns-priority")
    t.eq(raw2["user"]["data"].get("nfua.allow-lan"), "1", "allow_lan=True saved in user.data")
    t.eq(raw2["connection"]["autoconnect"], False, "autoconnect=False saved")
    t.eq(actions.kill_switch_ready(c) if hasattr(actions, "kill_switch_ready") else actions.kill_switch_available(c), False,
         "kill switch unavailable without nfua-firewall service")
    S.start_fwhelper()
    try:
        t.eq(actions.kill_switch_available(c), True, "stand-in firewall helper makes kill switch available")
        prof = model.find_profile(snap(), path)
        st = actions.set_kill_switch(c, snap(), True, profile=prof, allow_lan=True)
        t.ok(st["active"] and st["allow_lan"] and st["vpn_name"] == "WG Privacy", "kill switch activated", st)
        t.ok("203.0.113.10:51820/udp" in st["endpoints"], "resolved RFC 5737 endpoint passed to firewall", st["endpoints"])
        for ans, kind in (("deny", "Denied"), ("dismiss", "Denied"), ("automation", "Refused")):
            S.fw_answer(ans)
            try:
                actions.set_kill_switch(c, snap(), True, profile=prof, allow_lan=True)
                t.ok(False, "firewall helper %s should raise" % ans)
            except NMError as e:
                t.eq(e.kind, kind, "firewall helper %s -> %s" % (ans, kind))
        S.fw_answer("")
        n = len(S.fw_calls())
        keep = dict(os.environ)
        try:
            os.environ["NFUA_NETWORK_TEST_BUS"] = "0"
            t.raises(NMError, lambda: actions.set_kill_switch(nm.Client(), snap(), False),
                     "gate refuses kill switch mutation")
        finally:
            os.environ.clear()
            os.environ.update(keep)
        t.eq(len(S.fw_calls()), n, "refused kill switch never reaches firewall helper")
        st2 = actions.set_kill_switch(c, snap(), False)
        t.eq(st2["active"], False, "1-click disable turns kill switch off")
    finally:
        S.stop_fwhelper()
    actions.wifi_forget(c, path)


for fn in (bus_read, bus_static_roundtrip, bus_timeout_rollback, bus_no_checkpoint_permission, bus_bad_input, bus_wifi, bus_wifi_powersave,
           bus_disable_enable, bus_hotplug, bus_proxy, bus_reset, bus_reset_rfkill, bus_vpn, bus_hotspot, bus_not_running, bus_gate,
           bus_regdomain_helper, bus_wifi_password_qr, bus_vpn_privacy_and_kill_switch):
    t.section(fn)
S.stop()
sys.exit(t.finish())
