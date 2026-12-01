"""Bluetooth through BlueZ (org.bluez on the system bus). Reads: adapters and devices. Changes
(only by the user's click, each after gate.check): turn the adapter on, search, pair, remove.

    state()  {"state": "on" | "off" | "no-adapter" | "no-service" | "unreadable", "text": ...,
              "adapters": [...], "devices": [...]}
"""

from nfua_devices import gate, sysbus

DEST = "org.bluez"
ADAPTER = "org.bluez.Adapter1"
DEVICE = "org.bluez.Device1"

STATE_TEXT = {
    "on": "Bluetooth is on",
    "off": "Bluetooth is off",
    "no-adapter": "This PC has no Bluetooth adapter",
    "no-service": "The Bluetooth service is not running",
    "unreadable": "Bluetooth cannot be read",
}

# errors that mean "no Bluetooth service here" (not running and not startable)
GONE = ("ServiceUnknown", "NoSuchUnit", "Spawn", "NameHasNoOwner", "UnknownObject")

# BlueZ's icon names (freedesktop names, from the device class) -> our device kinds
ICON_KIND = {
    "audio-headset": "headset", "audio-headphones": "headset", "audio-card": "speakers",
    "audio-speakers": "speakers", "input-keyboard": "keyboard", "input-mouse": "mouse",
    "input-tablet": "mouse", "input-gaming": "gamepad", "phone": "phone", "camera-video": "webcam",
    "camera-photo": "webcam", "computer": "computer_other", "printer": "printer",
    "modem": "phone", "multimedia-player": "speakers", "video-display": "monitor",
}


def _adapter(path, p):
    return {"path": path, "address": p.get("Address", ""), "name": p.get("Alias") or p.get("Name", ""),
            "powered": bool(p.get("Powered")), "discovering": bool(p.get("Discovering")),
            "pairable": bool(p.get("Pairable"))}


def _device(path, p):
    return {"path": path, "address": p.get("Address", ""), "name": p.get("Alias") or p.get("Name") or
            p.get("Address", ""), "icon": p.get("Icon", ""), "kind": ICON_KIND.get(p.get("Icon", ""), "bluetooth"),
            "paired": bool(p.get("Paired")), "bonded": bool(p.get("Bonded")), "trusted": bool(p.get("Trusted")),
            "connected": bool(p.get("Connected")), "blocked": bool(p.get("Blocked")),
            "adapter": p.get("Adapter", ""), "rssi": p.get("RSSI"), "class": p.get("Class"),
            "battery": None}


def state():
    out = {"state": "unreadable", "adapters": [], "devices": [], "fake": sysbus.fake()}
    try:
        if not sysbus.has_owner(DEST):
            out["state"] = "no-service"
        else:
            objs = sysbus.managed_objects(DEST, "/")
            for path, ifaces in sorted(objs.items()):
                if ADAPTER in ifaces:
                    out["adapters"].append(_adapter(path, ifaces[ADAPTER]))
                if DEVICE in ifaces:
                    d = _device(path, ifaces[DEVICE])
                    bat = ifaces.get("org.bluez.Battery1")
                    if bat and "Percentage" in bat:
                        d["battery"] = int(bat["Percentage"])
                    out["devices"].append(d)
            if not out["adapters"]:
                out["state"] = "no-adapter"
            else:
                out["state"] = "on" if any(a["powered"] for a in out["adapters"]) else "off"
    except sysbus.BusRefused as e:
        out["why"] = str(e)
    except sysbus.BusError as e:
        out["why"] = str(e)
        if any(w in e.name for w in GONE):
            out["state"] = "no-service"
    out["text"] = STATE_TEXT[out["state"]]
    return out


def paired(st):
    return [d for d in st["devices"] if d["paired"] or d["bonded"]]


def found(st):
    """Devices a search found that are not paired yet (the Add a device list)."""
    return [d for d in st["devices"] if not (d["paired"] or d["bonded"])]


# ------------------------------------------------------------------ changes
class Refused(Exception):
    pass


def _check():
    why = gate.check(sysbus.fake())
    if why:
        raise Refused(why)


def power_on(adapter):
    _check()
    sysbus.set_property(DEST, adapter, ADAPTER, "Powered", True, "b")


def start_search(adapter):
    _check()
    sysbus.call(DEST, adapter, ADAPTER, "StartDiscovery", auth=True)


def stop_search(adapter):
    try:
        _check()
        sysbus.call(DEST, adapter, ADAPTER, "StopDiscovery")
    except (Refused, sysbus.BusError, sysbus.BusRefused):
        pass


def pair(device):
    """Pair, trust (so it reconnects by itself) and connect."""
    _check()
    sysbus.call(DEST, device, DEVICE, "Pair", auth=True, timeout=sysbus.AUTH_TIMEOUT)
    sysbus.set_property(DEST, device, DEVICE, "Trusted", True, "b")
    try:
        sysbus.call(DEST, device, DEVICE, "Connect", auth=True, timeout=60000)
    except sysbus.BusError:
        pass            # paired; it connects when it is used


def connect(device):
    _check()
    sysbus.call(DEST, device, DEVICE, "Connect", auth=True, timeout=60000)


def disconnect(device):
    _check()
    sysbus.call(DEST, device, DEVICE, "Disconnect", auth=True)


def remove(adapter, device):
    """Unpair: the adapter forgets the device."""
    _check()
    sysbus.call(DEST, adapter, ADAPTER, "RemoveDevice", (device,), "(o)", auth=True)


def plan(action, target):
    return {"remove": "org.bluez %s Adapter1.RemoveDevice(%s)" % (target.get("adapter"), target.get("path")),
            "pair": "org.bluez %s Device1.Pair(), Trusted=true, Connect()" % target.get("path"),
            }.get(action, "")
