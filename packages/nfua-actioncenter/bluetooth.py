"""Bluetooth through BlueZ (org.bluez on the system bus) for the Bluetooth quick action and the
Connect pane.  No Qt here: reads and changes run in the daemon's worker threads (Gio, sync).

    state()                {"present": bool, "powered": bool, "adapter": path, "devices": [...],
                            "why": text when it could not be read}
    set_powered(on)        the Bluetooth tile (Adapter1.Powered)
    connect(path) / disconnect(path)
                           one paired device (Device1.Connect / Disconnect)

`present` is False when there is no adapter, no BlueZ service or the bus cannot be reached: the
tiles and the pane are hidden then (this PC has no adapter).  Devices are the PAIRED ones only
(pairing new ones is Devices and Printers' job: "Pair a new device" opens it), sorted connected
first, then by name; `battery` is Battery1.Percentage when BlueZ reports it, else None.

Stand-in (tests): $NFUA_AC_BLUEZ_BUS = the address of a private bus where a stand-in BlueZ runs;
nothing real is reached then.  In a test (NFUA_AC_STUB or a harness variable) without it, the
real bus is never opened, not even to read: Bluetooth reads as absent.

Changes go to the real adapter only by the user's click in the running Action Center: from an
agent session (any marker variable in this process or a parent) they are refused (the shell's
full-control rule: agent sessions stay read-only)."""

import os
import threading

DEST = "org.bluez"
ADAPTER = "org.bluez.Adapter1"
DEVICE = "org.bluez.Device1"
BATTERY = "org.bluez.Battery1"
PROPS = "org.freedesktop.DBus.Properties"
OBJMGR = "org.freedesktop.DBus.ObjectManager"
ENV = "NFUA_AC_BLUEZ_BUS"
HARNESS_VARS = ("NFUA_HARNESS", "NFUA_COMMON_RESTART_TEST", "NFUA_HIDDEN_DISPLAY", "NFUA_TEST_NO_ROOT")
READ_MS = 4000
CONNECT_MS = 30000          # headphones can take a while to answer

# BlueZ's icon names (from the device class) -> the pane's kind (picture + order)
KIND = {
    "audio-headset": "headset", "audio-headphones": "headset", "audio-card": "speaker_box",
    "audio-speakers": "speaker_box", "multimedia-player": "speaker_box",
    "input-gaming": "gamepad", "input-keyboard": "keyboard", "input-mouse": "mouse",
    "input-tablet": "mouse", "phone": "phone", "modem": "phone", "computer": "computer",
}

_lock = threading.Lock()
_conn = None
_present = False            # last read: the tiles' presence without a bus call


class Refused(Exception):
    pass


def fake():
    return bool(os.environ.get(ENV))


def in_test():
    from nfua_common import paths
    return bool(os.environ.get("NFUA_AC_STUB")) or paths.in_test() or any(os.environ.get(v) for v in HARNESS_VARS)


def agent_in_chain(pid=None):
    """The first process (this one or a parent) carrying an agent marker variable, else None."""
    from nfua_common import automation
    if pid is None:
        if automation.in_environ():
            return "%d (this process)" % os.getpid()
        pid = os.getppid()
    hit = automation.in_tree(pid)
    if hit is None:
        return None
    return "%d" % hit if hit > 0 else "unreadable parent chain (fail closed)"


def check_change():
    """None when this process may change Bluetooth, else the reason."""
    if fake():
        return None
    if in_test():
        return "a test never changes the real Bluetooth adapter"
    who = agent_in_chain()
    if who:
        from nfua_common import automation
        return "started from a %s (process %s): read-only" % (automation.label(), who)
    return None


def _connection():
    """The bus BlueZ is on (the stand-in's private bus in tests), or None (= absent)."""
    global _conn
    from gi.repository import Gio
    with _lock:
        if _conn is not None and not _conn.is_closed():
            return _conn
        addr = os.environ.get(ENV)
        if addr:
            flags = (Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                     Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION)
            _conn = Gio.DBusConnection.new_for_address_sync(addr, flags, None, None)
        elif in_test():
            return None
        else:
            _conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        return _conn


def _call(conn, path, iface, method, args=None, sig=None, timeout=READ_MS, auth=False):
    from gi.repository import Gio, GLib
    params = GLib.Variant(sig, args) if sig else None
    flags = Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION if auth else Gio.DBusCallFlags.NONE
    r = conn.call_sync(DEST, path, iface, method, params, None, flags, timeout, None)
    return r.unpack() if r is not None else None


def _has_owner(conn):
    from gi.repository import Gio, GLib
    r = conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                       "NameHasOwner", GLib.Variant("(s)", (DEST,)), None, Gio.DBusCallFlags.NONE, READ_MS, None)
    return bool(r.unpack()[0])


def present():
    """The last read's answer (no bus call): are there Bluetooth tiles to show?"""
    return _present


def state():
    global _present
    out = {"present": False, "powered": False, "adapter": "", "devices": []}
    try:
        conn = _connection()
        if conn is None or not _has_owner(conn):
            # BlueZ not running: activating it would start the service on a PC without an
            # adapter, so it is left alone (absent)
            _present = False
            return out
        objs = _call(conn, "/", OBJMGR, "GetManagedObjects")[0]
    except Exception as e:          # GLib.Error, a closed bus, a broken reply
        out["why"] = str(e)
        _present = False
        return out
    adapters = sorted(p for p, ifs in objs.items() if ADAPTER in ifs)
    if not adapters:
        _present = False
        return out
    # the powered adapter if there is one, else the first
    ad = next((a for a in adapters if objs[a][ADAPTER].get("Powered")), adapters[0])
    out.update(present=True, adapter=ad, powered=bool(objs[ad][ADAPTER].get("Powered")))
    devs = []
    for path, ifs in objs.items():
        d = ifs.get(DEVICE)
        if not d or d.get("Adapter") != ad or not (d.get("Paired") or d.get("Bonded")):
            continue
        bat = ifs.get(BATTERY) or {}
        icon = d.get("Icon") or ""
        devs.append({"path": path, "name": d.get("Alias") or d.get("Name") or d.get("Address") or "Device",
                     "address": d.get("Address", ""), "icon": icon, "kind": KIND.get(icon, "device"),
                     "connected": bool(d.get("Connected")),
                     "battery": int(bat["Percentage"]) if "Percentage" in bat else None})
    devs.sort(key=lambda d: (not d["connected"], d["name"].casefold()))
    out["devices"] = devs
    _present = True
    return out


# ------------------------------------------------------------------ changes
def _change():
    why = check_change()
    if why:
        raise Refused(why)
    conn = _connection()
    if conn is None:
        raise Refused("no Bluetooth here")
    return conn


def set_powered(on):
    """Turn the adapter on / off; returns the new state()."""
    from gi.repository import GLib
    conn = _change()
    st = state()
    if not st["present"]:
        raise Refused("no Bluetooth adapter")
    _call(conn, st["adapter"], PROPS, "Set", (ADAPTER, "Powered", GLib.Variant("b", bool(on))), "(ssv)",
          auth=True)
    return state()


def connect(path):
    conn = _change()
    _call(conn, path, DEVICE, "Connect", timeout=CONNECT_MS, auth=True)


def disconnect(path):
    conn = _change()
    _call(conn, path, DEVICE, "Disconnect", timeout=CONNECT_MS, auth=True)


def device_line(d, busy=None):
    """The pane's second line for one device: "Connected · 80 %", "Paired", "Connecting…"."""
    if busy == "connect":
        return "Connecting…"
    if busy == "disconnect":
        return "Disconnecting…"
    if busy and busy.startswith("error:"):
        return busy[6:]
    s = "Connected" if d.get("connected") else "Paired"
    if d.get("battery") is not None:
        s += " · %d %%" % d["battery"]
    return s
