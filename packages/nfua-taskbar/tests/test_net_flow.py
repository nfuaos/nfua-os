#!/usr/bin/env python3
"""M-69 & M-70 regression tests on a real taskbar + NetFlyout on the hidden screen (tests/hidden.sh).

Covers:
  - M-69: wrong Wi-Fi password deadlock fix (detecting nmcli auth/PSK/secrets errors, deleting
    the broken profile via `nmcli connection delete`, automatically reopening the password prompt
    row with wrapped human-readable error "Incorrect password — try again", never stranding
    known=True; Forget button + right-click -> Forget; error label wrapping with WORD_CHAR so
    long raw nmcli errors never widen/clip the flyout).
  - M-70: taskbar tray network icon and flyout Airplane tile highlight updating cleanly when
    nfua_common.airplane toggles on/off with Wi-Fi + Bluetooth in fake sysfs + stand-in rfkill.
"""
import json
import os
import stat
import subprocess
import sys
import time

DISPLAY = os.environ.get("DISPLAY")
assert DISPLAY not in (":0", ":0.0", None, ""), "never :0"
W = os.environ["W"]
HERE = os.path.dirname(os.path.realpath(__file__))
PROG = os.path.dirname(HERE)
TASKBAR = os.path.join(PROG, "taskbar.py")
sys.path.insert(0, PROG)
from nfua_common.testing import keys as kb, mouse  # noqa: E402

count = fails = 0
procs = []


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)[:500]), flush=True)
    return ok


def read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


def write_atom(path, text):
    with open(path + ".tmp", "w") as f:
        f.write(text)
    os.replace(path + ".tmp", path)


def state():
    for _ in range(5):
        out = subprocess.run([sys.executable, TASKBAR, "--status"], capture_output=True, text=True, timeout=15).stdout
        try:
            return json.loads(out)
        except ValueError:
            time.sleep(0.2)
    return {}


def nw():
    return state().get("network") or {}


def fly():
    return nw().get("flyout") or {}


def row(rid):
    return next((r for r in fly().get("rows", []) if r["id"] == rid), None)


def wait(cond, timeout=6.0, step=0.1):
    end = time.time() + timeout
    v = None
    while time.time() < end:
        try:
            v = cond()
        except Exception:
            v = None
        if v:
            return v
        time.sleep(step)
    return v


def centre(r):
    return r[0] + r[2] // 2, r[1] + r[3] // 2


def click(r, button=1):
    x, y = centre(r) if len(r) == 4 else r
    mouse.click(x, y, button=button)
    time.sleep(0.25)


def tap(name):
    kb.down(name)
    time.sleep(0.06)
    kb.up(name)
    time.sleep(0.25)


def radio(sysroot, idx, kind, soft):
    d = os.path.join(sysroot, "class", "rfkill", "rfkill%d" % idx)
    os.makedirs(d, exist_ok=True)
    for name, v in (("type", kind), ("name", "%s%d" % (kind, idx)), ("soft", soft), ("hard", 0)):
        write_atom(os.path.join(d, name), "%s\n" % v)


def softs(sysroot):
    base = os.path.join(sysroot, "class", "rfkill")
    return {n: read(os.path.join(base, n, "soft")).strip() for n in sorted(os.listdir(base))}


FLOW = os.path.join(W, "netflow")
FLOWBIN = os.path.join(FLOW, "bin")
SYS = os.path.join(FLOW, "sys")
os.makedirs(FLOWBIN, exist_ok=True)
os.makedirs(os.path.join(SYS, "class", "net", "wlan0", "wireless"), exist_ok=True)
os.makedirs(os.path.join(SYS, "class", "rfkill"), exist_ok=True)

# Unit checks for auth detection & error humanization (without display)
import net  # noqa: E402
from nfua_common import airplane as lib_airplane  # noqa: E402

for sample in (
    "Error: Connection activation failed: (7) Secrets were required, but not provided.",
    "Error: password for '802-11-wireless-security.psk' not given in 'passwd-file'.",
    "Error: Connection activation failed: No agents were available for this request.",
    "Error: Invalid argument: 802-11-wireless-security.key-mgmt unsupported.",
):
    if "Invalid argument" in sample:
        check("is_auth_error false on bare 802-11-wireless-security setting error", not net.is_auth_error(sample))
    else:
        check("is_auth_error matches %r" % sample[:42], net.is_auth_error(sample))
        check("humanize_error maps auth error cleanly", net.humanize_error(sample) == net.AUTH_ERROR,
              net.humanize_error(sample))
check("is_auth_error false on timeout", not net.is_auth_error("Error: Connection activation failed: Timeout"))
check("humanize_error checks auth error on later lines",
      net.humanize_error("Connection failed\nSecrets were required, but not provided.") == net.AUTH_ERROR)
check("humanize_error strips raw prefix on non-auth error",
      net.humanize_error("Error: Connection activation failed: (5) Device not ready") == "Device not ready")

# Unit test: NetState preserves Wi-Fi UUIDs separately from VPN profiles sharing the same name
st_uuid = net.NetState.parse(
    "disconnected:none:enabled:enabled:missing:enabled\n---\n"
    "wlan0:wifi:disconnected::/dev/4\n---\n"
    ":DupNet:80:WPA2:wlan0:/ap/1\n---\n"
    "DupNet:vpn:uuid-vpn-1\nDupNet:802-11-wireless:uuid-wifi-1\nDupNet:802-11-wireless:uuid-wifi-2\n"
)
check("NetState collects only 802-11-wireless UUIDs for SSID",
      st_uuid.has_uuids and st_uuid.wifi_uuids.get("DupNet") == ["uuid-wifi-1", "uuid-wifi-2"],
      st_uuid.wifi_uuids)

# M-156 unit tests: WPA3-SAE key-mgmt + psk-flags, Wi-Fi A->B switch race, intermediate 60, reason 11 timeout, auth fail
from gi.repository import GLib as _GLib  # noqa: E402

st_sec = net.NetState.parse(
    "disconnected:none:enabled:enabled:missing:enabled\n---\n"
    "wlan0:wifi:disconnected::/dev/4\n---\n"
    ":Net3:90:WPA3:wlan0:/ap/3\n"
    ":NetSae:85:SAE:wlan0:/ap/4\n"
    ":NetMix:80:WPA2 WPA3:wlan0:/ap/5\n"
    ":Net2:75:WPA2:wlan0:/ap/2\n"
    ":NetOpen:70:--:wlan0:/ap/0\n---\n"
)
sec_map = {a["ssid"]: a.get("security") for a in st_sec.aps}
check("NetState stores security column on AP dicts",
      sec_map == {"Net3": "WPA3", "NetSae": "SAE", "NetMix": "WPA2 WPA3", "Net2": "WPA2", "NetOpen": "--"},
      sec_map)
check("_key_mgmt selects sae for pure WPA3/SAE and wpa-psk for mixed/WPA2",
      net._key_mgmt("WPA3") == "sae"
      and net._key_mgmt("SAE") == "sae"
      and net._key_mgmt("wpa3") == "sae"
      and net._key_mgmt("WPA2 WPA3") == "wpa-psk"
      and net._key_mgmt("WPA1 WPA3") == "wpa-psk"
      and net._key_mgmt("WPA2") == "wpa-psk"
      and net._key_mgmt("") == "wpa-psk")


class _FakeBus:
    def __init__(self, active_conn=""):
        self.calls = []
        self.subs = {}
        self.unsubscribed = []
        self.next_id = 1
        self.active_conn = active_conn
        self.raise_on_get = False

    def call(self, _dest, _path, _iface, method, params, _reply, _flags, _timeout, _cancellable, cb):
        self.calls.append((method, params.unpack() if params is not None else None))

    def call_finish(self, res):
        return res

    def call_sync(self, _dest, _path, _iface, method, params, _reply, _flags, _timeout, _cancellable):
        if self.raise_on_get:
            raise _GLib.Error("dbus unavailable")
        return _GLib.Variant("(v)", (_GLib.Variant("o", self.active_conn or "/"),))

    def signal_subscribe(self, _sender, iface, signal, path, _arg0, _flags, cb):
        sid = self.next_id
        self.next_id += 1
        self.subs[sid] = (iface, signal, path, cb)
        return sid

    def signal_unsubscribe(self, sid):
        self.unsubscribed.append(sid)
        self.subs.pop(sid, None)


def _make_net_stub(bus, st=None):
    obj = net.Network.__new__(net.Network)
    obj._alive = True
    obj._pending_new = None
    obj._dbus_bus = bus
    obj._dbus_sub = 0
    obj._dbus_active_sub = 0
    obj._pending_timer = 0
    obj.net = st or st_sec
    obj.auth_fails = []
    obj.errors = []
    obj.read_soon = lambda *_a: None
    obj._auth_failed = lambda ssid, profile_path=None: obj.auth_fails.append((ssid, profile_path))
    obj._failed = lambda text: obj.errors.append(text)
    return obj


# M-156 scenario 5: _connect_new sends sae/wpa-psk and psk-flags=0
bus_conn = _FakeBus()
stub_conn = _make_net_stub(bus_conn, st_sec)
for ssid, exp_km in (("Net3", "sae"), ("NetSae", "sae"), ("NetMix", "wpa-psk"), ("Net2", "wpa-psk")):
    bus_conn.calls.clear()
    stub_conn._connect_new(ssid, "passphrase123")
    sec_cfg = (bus_conn.calls[0][1][0] or {}).get("802-11-wireless-security", {}) if bus_conn.calls else {}
    check("AddAndActivateConnection for %s uses key-mgmt=%s and psk-flags=0" % (ssid, exp_km),
          len(bus_conn.calls) == 1
          and sec_cfg.get("key-mgmt") == exp_km
          and sec_cfg.get("psk") == "passphrase123"
          and sec_cfg.get("psk-flags") == 0,
          bus_conn.calls)

# _device_active_conn defaults safely to '' on D-Bus error
bus_conn.raise_on_get = True
check("_device_active_conn returns '' on D-Bus error", stub_conn._device_active_conn("/dev/4") == "")

DEV = "/org/freedesktop/NetworkManager/Devices/4"
PROF = "/org/freedesktop/NetworkManager/Settings/9"
ACT_A = "/org/freedesktop/NetworkManager/ActiveConnection/1"
ACT_B = "/org/freedesktop/NetworkManager/ActiveConnection/2"


def _begin_new(active_on_dev=ACT_A):
    bus = _FakeBus(active_conn=active_on_dev)
    stub = _make_net_stub(bus)
    stub._new_done(bus, _GLib.Variant("(oo)", (PROF, ACT_B)), ssid="NetB", dev_path=DEV, has_sec=True)
    return bus, stub


# M-156 scenario 1: Wi-Fi A -> B switch race ignores 110 -> 30 reason=8 before new ActiveConnection enters 40/50
bus1, stub1 = _begin_new(active_on_dev=ACT_A)
check("new_done subscribes to both Device and Connection.Active StateChanged",
      stub1._dbus_sub in bus1.subs and stub1._dbus_active_sub in bus1.subs
      and stub1._pending_new == {"ssid": "NetB", "dev": DEV, "profile": PROF, "active": ACT_B, "seen_connecting": False},
      (bus1.subs, stub1._pending_new))
stub1._on_new_dev_state(bus1, None, DEV, "org.freedesktop.NetworkManager.Device", "StateChanged",
                        _GLib.Variant("(uuu)", (110, 100, 0)))
stub1._on_new_dev_state(bus1, None, DEV, "org.freedesktop.NetworkManager.Device", "StateChanged",
                        _GLib.Variant("(uuu)", (30, 110, 8)))
stub1._on_new_dev_state(bus1, None, DEV, "org.freedesktop.NetworkManager.Device", "StateChanged",
                        _GLib.Variant("(uuu)", (40, 30, 0)))  # still ACT_A on device -> must not arm yet
stub1._on_new_dev_state(bus1, None, DEV, "org.freedesktop.NetworkManager.Device", "StateChanged",
                        _GLib.Variant("(uuu)", (30, 110, 8)))
check("Wi-Fi A teardown (110->30 reason=8) ignored while new ActiveConnection has not started",
      stub1.auth_fails == [] and stub1._pending_new is not None and not stub1._pending_new["seen_connecting"],
      (stub1.auth_fails, stub1._pending_new))

# Now ACT_B enters ACTIVATING via Connection.Active, then Device enters 40/50
stub1._on_new_active_state(bus1, None, ACT_B, "org.freedesktop.NetworkManager.Connection.Active", "StateChanged",
                           _GLib.Variant("(uu)", (1, 0)))
check("Connection.Active state=1 sets seen_connecting=True", stub1._pending_new["seen_connecting"] is True)

# M-156 scenario 2: intermediate 60 (NEED_AUTH) -> 70 (IP_CONFIG) -> 100 (ACTIVATED) does not trigger _auth_failed
stub1._on_new_dev_state(bus1, None, DEV, "org.freedesktop.NetworkManager.Device", "StateChanged",
                        _GLib.Variant("(uuu)", (60, 50, 0)))
stub1._on_new_dev_state(bus1, None, DEV, "org.freedesktop.NetworkManager.Device", "StateChanged",
                        _GLib.Variant("(uuu)", (70, 60, 0)))
check("intermediate 60->70 does not trigger _auth_failed or clear pending",
      stub1.auth_fails == [] and stub1._pending_new is not None)
stub1._on_new_dev_state(bus1, None, DEV, "org.freedesktop.NetworkManager.Device", "StateChanged",
                        _GLib.Variant("(uuu)", (100, 70, 0)))
check("Device 100 clears pending and unsubscribes both D-Bus signals without _auth_failed",
      stub1.auth_fails == [] and stub1._pending_new is None and not bus1.subs and len(bus1.unsubscribed) == 2,
      (stub1.auth_fails, stub1._pending_new, bus1.subs, bus1.unsubscribed))

# M-156 scenario 3: reason=11 timeout clears pending without calling _auth_failed
bus3, stub3 = _begin_new(active_on_dev=ACT_B)
stub3._on_new_dev_state(bus3, None, DEV, "org.freedesktop.NetworkManager.Device", "StateChanged",
                        _GLib.Variant("(uuu)", (40, 30, 0)))
check("Device 40 with matching ActiveConnection sets seen_connecting=True", stub3._pending_new["seen_connecting"] is True)
stub3._on_new_dev_state(bus3, None, DEV, "org.freedesktop.NetworkManager.Device", "StateChanged",
                        _GLib.Variant("(uuu)", (120, 60, 11)))
check("reason=11 SUPPLICANT_TIMEOUT clears pending without calling _auth_failed",
      stub3.auth_fails == [] and stub3._pending_new is None and not bus3.subs,
      (stub3.auth_fails, stub3._pending_new, bus3.subs))

# M-156 scenario 4a: genuine auth failure via Device 120 reason=8 after seen_connecting on ACT_B (and '/' after failure)
bus4a, stub4a = _begin_new(active_on_dev=ACT_B)
stub4a._on_new_dev_state(bus4a, None, DEV, "org.freedesktop.NetworkManager.Device", "StateChanged",
                         _GLib.Variant("(uuu)", (50, 40, 0)))
bus4a.active_conn = "/"
stub4a._on_new_dev_state(bus4a, None, DEV, "org.freedesktop.NetworkManager.Device", "StateChanged",
                         _GLib.Variant("(uuu)", (120, 60, 8)))
check("genuine Device 120 reason=8 failure on new ActiveConnection calls _auth_failed(ssid, profile_path=prof)",
      stub4a.auth_fails == [("NetB", PROF)] and stub4a._pending_new is None and not bus4a.subs,
      (stub4a.auth_fails, stub4a._pending_new, bus4a.subs))

# M-156 scenario 4b: genuine auth failure via Connection.Active state=4 reason=10 (LOGIN_FAILED)
bus4b, stub4b = _begin_new(active_on_dev=ACT_B)
stub4b._on_new_active_state(bus4b, None, ACT_B, "org.freedesktop.NetworkManager.Connection.Active", "StateChanged",
                            _GLib.Variant("(uu)", (4, 10)))
check("Connection.Active state=4 reason=10 calls _auth_failed(ssid, profile_path=prof)",
      stub4b.auth_fails == [("NetB", PROF)] and stub4b._pending_new is None and not bus4b.subs,
      (stub4b.auth_fails, stub4b._pending_new, bus4b.subs))

# M-156 scenario 4c: Device 30 from old_st=60 reason=7 calls _auth_failed
bus4c, stub4c = _begin_new(active_on_dev=ACT_B)
stub4c._on_new_dev_state(bus4c, None, DEV, "org.freedesktop.NetworkManager.Device", "StateChanged",
                         _GLib.Variant("(uuu)", (40, 30, 0)))
stub4c._on_new_dev_state(bus4c, None, DEV, "org.freedesktop.NetworkManager.Device", "StateChanged",
                         _GLib.Variant("(uuu)", (30, 60, 7)))
check("Device 30 from old_st=60 reason=7 calls _auth_failed(ssid, profile_path=prof)",
      stub4c.auth_fails == [("NetB", PROF)] and stub4c._pending_new is None and not bus4c.subs,
      (stub4c.auth_fails, stub4c._pending_new, bus4c.subs))

# Stateful stand-in nmcli and rfkill in FLOWBIN
CALLS = os.path.join(FLOW, "calls.log")
NM_DIR = os.path.join(FLOW, "nm")
os.makedirs(NM_DIR, exist_ok=True)

NMCLI_SH = '''#!/usr/bin/env python3
import os, sys, time

D = os.environ["FLOW_NM_DIR"]
CALLS = os.environ["FLOW_CALLS"]
args = sys.argv[1:]

def rd(name, default=""):
    try:
        return open(os.path.join(D, name)).read()
    except OSError:
        return default

def wr(name, text):
    p = os.path.join(D, name)
    with open(p + ".tmp", "w") as f:
        f.write(text)
    os.replace(p + ".tmp", p)

def notify():
    with open(os.path.join(D, "events"), "a") as f:
        f.write("changed\\n")

cmd = " ".join(args)
if args == ["monitor"]:
    ev = os.path.join(D, "events")
    if not os.path.exists(ev):
        open(ev, "w").close()
    os.execvp("tail", ["tail", "-n0", "-F", ev])

if cmd.endswith("general status"):
    sys.stdout.write(rd("general"))
elif cmd.endswith("device status"):
    sys.stdout.write(rd("devices"))
elif cmd.endswith("device wifi list --rescan no"):
    sys.stdout.write(rd("wifi"))
elif cmd.endswith("connection show"):
    sys.stdout.write(rd("connections"))
elif args[:2] == ["-t", "radio"] and len(args) == 3:
    kind = args[2]
    sys.stdout.write(rd("radio-" + kind, "enabled\\n"))
else:
    with open(CALLS, "a") as f:
        f.write("nmcli " + cmd + "\\n")
    if args[:3] == ["device", "wifi", "connect"] and len(args) >= 4:
        ssid = args[3]
        if ssid == "BrokenNet":
            sys.stderr.write("Error: Connection activation failed: (7) Secrets were required, but not provided.\\n")
            sys.exit(7)
        if ssid == "LongErrNet":
            sys.stderr.write(
                "Error: Connection activation failed: /org/freedesktop/NetworkManager/ActiveConnection/"
                "unbroken_token_abcdefghijklmnopqrstuvwxyz_0123456789_extra_long_detail_text\\n"
            )
            sys.exit(4)
    elif args[:2] == ["connection", "delete"]:
        if len(args) >= 4 and args[2] == "uuid":
            targets = set(args[3:])
            lines = [ln for ln in rd("connections").splitlines()
                     if ln and (ln.split(":")[2] if len(ln.split(":")) >= 3 else "") not in targets]
        else:
            target = args[3] if len(args) >= 4 and args[2] == "id" else (args[2] if len(args) >= 3 else "")
            lines = [ln for ln in rd("connections").splitlines() if ln and ln.split(":")[0] != target]
        wr("connections", ("\\n".join(lines) + "\\n") if lines else "")
        notify()
    elif args[:2] == ["radio", "all"] and len(args) == 3:
        st = "enabled" if args[2] == "on" else "disabled"
        wr("radio-wifi", st + "\\n")
        wr("radio-wwan", st + "\\n")
        if args[2] == "off":
            wr("general", "disconnected:none:enabled:disabled:missing:disabled\\n")
            wr("devices", "wlan0:wifi:unavailable::/org/freedesktop/NetworkManager/Devices/4\\n")
            wr("wifi", "")
        else:
            wr("general", "connected:full:enabled:enabled:missing:enabled\\n")
            wr("devices", "wlan0:wifi:connected:Home_5G:/org/freedesktop/NetworkManager/Devices/4\\n")
            wr("wifi", "*:Home_5G:88:WPA2:wlan0:/org/freedesktop/NetworkManager/AccessPoint/5\\n")
        notify()
    elif args[:2] == ["radio", "wifi"] and len(args) == 3:
        st = "enabled" if args[2] == "on" else "disabled"
        wr("radio-wifi", st + "\\n")
        ww = rd("radio-wwan", "enabled\\n").strip()
        if args[2] == "on":
            wr("general", f"connected:full:enabled:enabled:missing:{ww}\\n")
            wr("devices", "wlan0:wifi:connected:Home_5G:/org/freedesktop/NetworkManager/Devices/4\\n")
            wr("wifi", "*:Home_5G:88:WPA2:wlan0:/org/freedesktop/NetworkManager/AccessPoint/5\\n")
        else:
            wr("general", f"disconnected:none:enabled:disabled:missing:{ww}\\n")
            wr("devices", "wlan0:wifi:unavailable::/org/freedesktop/NetworkManager/Devices/4\\n")
            wr("wifi", "")
        notify()
'''

RFKILL_SH = '''#!/bin/sh
echo "rfkill $*" >> "$FLOW_CALLS"
case "$1 $2" in
  "block all") for f in "$FLOW_SYS"/class/rfkill/*/soft; do echo 1 > "$f"; done ;;
  "unblock all") for f in "$FLOW_SYS"/class/rfkill/*/soft; do echo 0 > "$f"; done ;;
  unblock*) echo 0 > "$FLOW_SYS/class/rfkill/rfkill$2/soft" ;;
esac
'''

for name, text in (("nmcli", NMCLI_SH), ("rfkill", RFKILL_SH)):
    p = os.path.join(FLOWBIN, name)
    write_atom(p, text)
    os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)

# Initial radio + NM state
radio(SYS, 0, "wlan", 0)
radio(SYS, 1, "bluetooth", 0)
write_atom(os.path.join(NM_DIR, "radio-wifi"), "enabled\n")
write_atom(os.path.join(NM_DIR, "radio-wwan"), "enabled\n")
write_atom(os.path.join(NM_DIR, "general"), "disconnected:none:enabled:enabled:missing:enabled\n")
write_atom(os.path.join(NM_DIR, "devices"), "wlan0:wifi:disconnected::/org/freedesktop/NetworkManager/Devices/4\n")
APS = (
    ":BrokenNet:86:WPA2:wlan0:/org/freedesktop/NetworkManager/AccessPoint/1\n"
    ":Home_5G:82:WPA2:wlan0:/org/freedesktop/NetworkManager/AccessPoint/5\n"
    ":LongErrNet:70:WPA2:wlan0:/org/freedesktop/NetworkManager/AccessPoint/6\n"
)
write_atom(os.path.join(NM_DIR, "wifi"), APS)
write_atom(os.path.join(NM_DIR, "connections"),
           "BrokenNet:802-11-wireless:uuid-wifi-broken\n"
           "BrokenNet:vpn:uuid-vpn-broken\n"
           "Home_5G:802-11-wireless:uuid-wifi-home\n"
           "Home_5G:vpn:uuid-vpn-home\n"
           "LongErrNet:802-11-wireless:uuid-wifi-long\n")
open(os.path.join(NM_DIR, "events"), "w").close()
open(CALLS, "w").close()

cfgfile = os.path.join(os.environ["NFUA_TASKBAR_CONFIG_DIR"], "config.json")
write_atom(cfgfile, json.dumps({
    "items": ["start", "tasks", "tray", "network", "volume", "layout", "clock", "actioncenter", "peek"],
    "network": {"settings": "", "app": ""},
}))

env = dict(os.environ)
env.pop("NFUA_TASKBAR_NET_DRYRUN", None)
env["PATH"] = FLOWBIN + os.pathsep + env.get("PATH", "")
env["NFUA_TASKBAR_SYSFS"] = SYS
env["FLOW_NM_DIR"] = NM_DIR
env["FLOW_CALLS"] = CALLS
env["FLOW_SYS"] = SYS
os.environ.update(env)

# Stop any prior taskbar on this display and start a clean one without DRYRUN
subprocess.run([sys.executable, TASKBAR, "--quit"], capture_output=True, timeout=10)
tb = subprocess.Popen([sys.executable, TASKBAR], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
procs.append(tb)

try:
    st = wait(lambda: "network" in (state().get("parts") or {}) and nw().get("ok") and state(), 10)
    check("taskbar started with network part", bool(st), st)

    # Open flyout
    click(st["parts"]["network"])
    f = wait(lambda: fly().get("rect") and fly(), 5)
    check("flyout opened", bool(f), f)

    # ---- M-69 part 1: wrong Wi-Fi password deadlock -> auto delete + reopen password prompt
    click(row("wifi:BrokenNet")["rect"])
    b_conn = wait(lambda: row("wifi:BrokenNet") and row("wifi:BrokenNet")["buttons"].get("connect"), 4)
    b_forg = row("wifi:BrokenNet")["buttons"].get("forget")
    check("saved BrokenNet row shows Connect and Forget buttons", bool(b_conn) and bool(b_forg), row("wifi:BrokenNet"))
    click(b_conn)

    pw = wait(lambda: fly().get("password"), 5)
    check("auth failure automatically reopens password prompt for BrokenNet",
          bool(pw) and fly().get("selected") == "wifi:BrokenNet", fly())
    r_bn = row("wifi:BrokenNet")
    check("broken profile deleted by Wi-Fi UUID only, leaving same-named VPN intact, and error humanized",
          wait(lambda: "nmcli connection delete uuid uuid-wifi-broken" in read(CALLS)
               and "BrokenNet:802-11-wireless:" not in read(os.path.join(NM_DIR, "connections")), 5)
          and "BrokenNet:vpn:uuid-vpn-broken" in read(os.path.join(NM_DIR, "connections"))
          and nw().get("error") == net.AUTH_ERROR
          and (r_bn or {}).get("note") == net.AUTH_ERROR,
          (read(CALLS), read(os.path.join(NM_DIR, "connections")), nw().get("error"), r_bn))
    f_bn = wait(lambda: fly().get("rect") and fly(), 3)
    check("reopened flyout width stays wrapped within 360 logical px",
          bool(f_bn) and f_bn["rect"][2] <= 724, f_bn)
    # Retry entry works (types password and submits cleanly without stranding)
    kb.type_text("secret123")
    tap("Return")
    check("retry password clears entry and submits wifi-connect-new",
          wait(lambda: nw().get("last_action") == ["wifi-connect-new", "BrokenNet"] and not fly().get("password"), 4),
          (nw().get("last_action"), fly()))

    # Verify BrokenNet is no longer known (no Forget button on reopen)
    click(row("wifi:Home_5G")["rect"])
    wait(lambda: fly().get("selected") == "wifi:Home_5G", 3)
    click(row("wifi:BrokenNet")["rect"])
    b_bn2 = wait(lambda: row("wifi:BrokenNet") and row("wifi:BrokenNet")["buttons"].get("connect"), 4)
    check("BrokenNet no longer has Forget button (not stranded known=True)",
          bool(b_bn2) and "forget" not in (row("wifi:BrokenNet") or {}).get("buttons", {}), row("wifi:BrokenNet"))

    # ---- M-69 part 2: long unspaced nmcli error wraps without widening flyout
    click(row("wifi:LongErrNet")["rect"])
    wait(lambda: fly().get("selected") == "wifi:LongErrNet", 3)
    b_le = wait(lambda: row("wifi:LongErrNet") and row("wifi:LongErrNet")["buttons"].get("connect"), 4)
    time.sleep(0.1)
    b_le = (row("wifi:LongErrNet") or {}).get("buttons", {}).get("connect") or b_le
    click(b_le)
    f_le = wait(lambda: nw().get("error") and "unbroken_token" in (nw().get("error") or "")
                and (fly().get("rect") and fly()), 5)
    check("long raw nmcli error is humanized and wrapped cleanly inside flyout width",
          bool(f_le) and not nw().get("error", "").startswith("Error:") and f_le["rect"][2] <= 724,
          (nw().get("error"), f_le))

    # ---- M-69 part 3: Forget button and right-click -> Forget
    time.sleep(0.25)
    click(row("wifi:Home_5G")["rect"])
    wait(lambda: fly().get("selected") == "wifi:Home_5G", 3)
    b_f = wait(lambda: row("wifi:Home_5G") and row("wifi:Home_5G")["buttons"].get("forget"), 4)
    check("saved Home_5G row has Forget button", bool(b_f))
    click(b_f)
    check("Forget button deletes only Home_5G Wi-Fi UUID (VPN kept) and drops Forget button",
          wait(lambda: "nmcli connection delete uuid uuid-wifi-home" in read(CALLS)
               and "Home_5G:802-11-wireless:" not in read(os.path.join(NM_DIR, "connections"))
               and "Home_5G:vpn:uuid-vpn-home" in read(os.path.join(NM_DIR, "connections"))
               and "forget" not in (row("wifi:Home_5G") or {}).get("buttons", {}), 5),
          (read(CALLS), read(os.path.join(NM_DIR, "connections")), row("wifi:Home_5G")))

    # Re-add Home_5G to test right-click -> Forget
    write_atom(os.path.join(NM_DIR, "connections"), "Home_5G:802-11-wireless:uuid-wifi-home2\nHome_5G:vpn:uuid-vpn-home\n")
    with open(os.path.join(NM_DIR, "events"), "a") as f:
        f.write("changed\n")
    wait(lambda: "forget" in (row("wifi:Home_5G") or {}).get("buttons", {}), 5)
    open(CALLS, "w").close()
    click(row("wifi:Home_5G")["rect"], button=3)
    time.sleep(0.35)
    tap("Down")
    tap("Return")
    check("right-click -> Forget deletes Home_5G Wi-Fi UUID only",
          wait(lambda: "nmcli connection delete uuid uuid-wifi-home2" in read(CALLS)
               and "Home_5G:802-11-wireless:" not in read(os.path.join(NM_DIR, "connections"))
               and "Home_5G:vpn:uuid-vpn-home" in read(os.path.join(NM_DIR, "connections")), 5),
          (read(CALLS), read(os.path.join(NM_DIR, "connections"))))

    # ---- M-70: Tray network icon & flyout Airplane tile highlight with Wi-Fi + Bluetooth in fake sysfs + rfkill
    write_atom(os.path.join(NM_DIR, "general"), "connected:full:enabled:enabled:missing:enabled\n")
    write_atom(os.path.join(NM_DIR, "devices"), "wlan0:wifi:connected:Home_5G:/org/freedesktop/NetworkManager/Devices/4\n")
    write_atom(os.path.join(NM_DIR, "wifi"), "*:Home_5G:88:WPA2:wlan0:/org/freedesktop/NetworkManager/AccessPoint/5\n")
    write_atom(os.path.join(NM_DIR, "connections"), "Home_5G:802-11-wireless:uuid-wifi-home3\n")
    with open(os.path.join(NM_DIR, "events"), "a") as f:
        f.write("changed\n")
    check("Wi-Fi connected: tray icon is wifi-4 and Airplane tile is off",
          wait(lambda: nw().get("icon") == "wifi-4"
               and (nw().get("icon_file") or "").endswith("/icons/net/wifi-4.svg")
               and (fly().get("tiles") or {}).get("airplane", {}).get("on") is False, 5),
          (nw(), fly().get("tiles")))

    from PIL import Image  # noqa: E402

    def tile_pixel(rect):
        mouse.move(10, 10)
        time.sleep(0.15)
        p = os.path.join(W, "tile-shot.png")
        subprocess.run([sys.executable, os.path.join(HERE, "shot.py"), p,
                        str(rect[0] + 4), str(rect[1] + 4), "2", "2"], check=True)
        return Image.open(p).convert("RGB").getpixel((0, 0))

    ap_rect0 = fly()["tiles"]["airplane"]["rect"]
    px_off = tile_pixel(ap_rect0)

    # Toggle Airplane ON via flyout tile (with confirmation because Wi-Fi is the only connection)
    click(ap_rect0)
    yes = wait(lambda: fly().get("asking") and (row("ask") or {}).get("buttons", {}).get("yes"), 4)
    check("turning Airplane on while Wi-Fi is the only connection asks first", bool(yes))
    time.sleep(0.25)
    yes = (row("ask") or {}).get("buttons", {}).get("yes") or yes
    click(yes)
    check("Airplane ON: both Wi-Fi and Bluetooth soft-blocked, tray icon is airplane, tile highlighted",
          wait(lambda: nw().get("icon") == "airplane"
               and (nw().get("icon_file") or "").endswith("/icons/net/airplane.svg")
               and (fly().get("tiles") or {}).get("airplane", {}).get("on") is True, 5)
          and softs(SYS) == {"rfkill0": "1", "rfkill1": "1"},
          (nw(), fly().get("tiles"), softs(SYS)))
    time.sleep(0.25)
    px_on = tile_pixel(fly()["tiles"]["airplane"]["rect"])
    check("Airplane tile highlight color changed on screen when ON", px_on != px_off, (px_off, px_on))

    # Toggle Airplane OFF via flyout tile
    click(fly()["tiles"]["airplane"]["rect"])
    check("Airplane OFF: Wi-Fi & Bluetooth unblocked, tray icon back to wifi-4, tile unhighlighted",
          wait(lambda: nw().get("icon") == "wifi-4"
               and (fly().get("tiles") or {}).get("airplane", {}).get("on") is False, 5)
          and softs(SYS) == {"rfkill0": "0", "rfkill1": "0"},
          (nw(), fly().get("tiles"), softs(SYS)))
    px_back = tile_pixel(fly()["tiles"]["airplane"]["rect"])
    check("Airplane tile highlight color restored when OFF", px_back == px_off, (px_off, px_back))

    # External nfua_common.airplane.set_mode() syncs tray icon and open flyout Airplane tile highlight
    lib_airplane.set_mode(True, sysfs=SYS)
    with open(os.path.join(NM_DIR, "events"), "a") as f:
        f.write("changed\n")
    check("external airplane.set_mode(True) updates tray icon and flyout tile highlight",
          wait(lambda: nw().get("icon") == "airplane"
               and (fly().get("tiles") or {}).get("airplane", {}).get("on") is True, 5),
          (nw(), fly().get("tiles")))
    lib_airplane.set_mode(False, sysfs=SYS)
    with open(os.path.join(NM_DIR, "events"), "a") as f:
        f.write("changed\n")
    check("external airplane.set_mode(False) restores tray icon and clears tile highlight",
          wait(lambda: nw().get("icon") == "wifi-4"
               and (fly().get("tiles") or {}).get("airplane", {}).get("on") is False, 5),
          (nw(), fly().get("tiles")))

    # ---- M-156 scenario 6: wired-only PC (not net.wifi_hw) with cable unplugged shows "Ethernet cable unplugged"
    write_atom(os.path.join(NM_DIR, "general"), "disconnected:none:missing:disabled:missing:disabled\n")
    write_atom(os.path.join(NM_DIR, "devices"), "eth0:ethernet:unavailable::/org/freedesktop/NetworkManager/Devices/1\n")
    write_atom(os.path.join(NM_DIR, "wifi"), "")
    write_atom(os.path.join(NM_DIR, "connections"), "")
    with open(os.path.join(NM_DIR, "events"), "a") as f:
        f.write("changed\n")
    check("wired-only PC with unplugged cable displays 'Ethernet cable unplugged'",
          wait(lambda: nw().get("wifi_device") is False and fly().get("rows") == []
               and fly().get("empty") == "Ethernet cable unplugged", 5),
          (nw(), fly()))

    # N-21: nmcli monitor line filter drops blanks and p2p-dev-* chatter
    import net as net_mod
    check("N-21: nmcli monitor filter skips blank lines and p2p-dev-* noise",
          not net_mod.Network._monitor_line_relevant("")
          and not net_mod.Network._monitor_line_relevant("   \n")
          and not net_mod.Network._monitor_line_relevant("p2p-dev-wlp0s20f3: disconnected")
          and net_mod.Network._monitor_line_relevant("wlp0s20f3: connected")
          and net_mod.Network._monitor_line_relevant("Connectivity is now 'full'"))
finally:
    subprocess.run([sys.executable, TASKBAR, "--quit"], capture_output=True, timeout=5)
    for p in procs:
        if p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()

print("\n%d passed, %d failed" % (count - fails, fails))
sys.exit(1 if fails else 0)
