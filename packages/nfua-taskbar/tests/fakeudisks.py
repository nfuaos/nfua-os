#!/usr/bin/env python3
"""fakeudisks.py ADDRESS STATE.json LOG
A stand-in udisks2 for the drives tests, on a PRIVATE bus (ADDRESS, a dbus-daemon of the test):
never the system bus, never a real disk. STATE.json says what is plugged in; SIGUSR1 reads it again
(drives plugged in / pulled out, volumes mounted) and the changes go out as udisks signals.

STATE: {"busy": false, "drives": [{"id", "vendor", "model", "usb": true, "power_off": true,
         "volumes": [{"dev": "/dev/sdz1", "label": "KINGSTON", "mount": "/some/folder" | null,
                      "type": "vfat", "ignore": false, "system": false, "auto": true}]}]}
Methods: Filesystem.Mount (a made-up mount point /fake-media/test/<label>), Filesystem.Unmount (busy -> org.freedesktop.UDisks2.Error.DeviceBusy; else the volume is
unmounted), Drive.PowerOff / Drive.Eject (the drive is gone, as if pulled out). Every call is a line
in LOG; the state file is written back after every change."""
import json
import os
import signal
import sys

from gi.repository import Gio, GLib

ADDR, STATE, LOG = sys.argv[1:4]
assert ADDR.startswith("unix:path=") and "/run/dbus/" not in ADDR, "a private test bus only"
ROOT = "/org/freedesktop/UDisks2"
I = "org.freedesktop.UDisks2."

XML = """<node>
<interface name="org.freedesktop.UDisks2.Drive">
 <property name="Vendor" type="s" access="read"/><property name="Model" type="s" access="read"/>
 <property name="Removable" type="b" access="read"/><property name="MediaRemovable" type="b" access="read"/>
 <property name="Ejectable" type="b" access="read"/><property name="CanPowerOff" type="b" access="read"/>
 <property name="ConnectionBus" type="s" access="read"/>
 <method name="PowerOff"><arg type="a{sv}" direction="in"/></method>
 <method name="Eject"><arg type="a{sv}" direction="in"/></method>
</interface>
<interface name="org.freedesktop.UDisks2.Block">
 <property name="Device" type="ay" access="read"/><property name="PreferredDevice" type="ay" access="read"/>
 <property name="IdLabel" type="s" access="read"/><property name="IdUsage" type="s" access="read"/>
 <property name="Drive" type="o" access="read"/>
 <property name="HintIgnore" type="b" access="read"/><property name="HintSystem" type="b" access="read"/>
</interface>
<interface name="org.freedesktop.UDisks2.Filesystem">
 <property name="MountPoints" type="aay" access="read"/>
 <method name="Unmount"><arg type="a{sv}" direction="in"/></method>
 <method name="Mount"><arg type="a{sv}" direction="in"/><arg type="s" direction="out"/></method>
</interface>
<interface name="org.freedesktop.DBus.ObjectManager">
 <method name="GetManagedObjects"><arg type="a{oa{sa{sv}}}" direction="out"/></method>
 <signal name="InterfacesAdded"><arg type="o"/><arg type="a{sa{sv}}"/></signal>
 <signal name="InterfacesRemoved"><arg type="o"/><arg type="as"/></signal>
</interface>
</node>"""
NODE = Gio.DBusNodeInfo.new_for_xml(XML)
IFACE = {i.name: i for i in NODE.interfaces}
conn = Gio.DBusConnection.new_for_address_sync(
    ADDR, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
objects = {}            # path -> {iface: {prop: Variant}}
regs = {}               # path -> [registration ids]
state = {}


def note(text):
    with open(LOG, "a") as f:
        f.write(text + "\n")


def load():
    try:
        with open(STATE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"drives": []}


def save():
    with open(STATE + ".tmp", "w") as f:
        json.dump(state, f)
    os.replace(STATE + ".tmp", STATE)


def b(text):
    return GLib.Variant("ay", text.encode() + b"\0")


def wanted(st):
    """path -> {iface: {prop: Variant}} for a state."""
    out = {}
    for d in st.get("drives", []):
        dp = ROOT + "/drives/" + d["id"]
        out[dp] = {I + "Drive": {
            "Vendor": GLib.Variant("s", d.get("vendor", "")), "Model": GLib.Variant("s", d.get("model", "")),
            "Removable": GLib.Variant("b", True), "MediaRemovable": GLib.Variant("b", False),
            "Ejectable": GLib.Variant("b", bool(d.get("eject", False))),
            "CanPowerOff": GLib.Variant("b", bool(d.get("power_off", True))),
            "ConnectionBus": GLib.Variant("s", "usb" if d.get("usb", True) else "")}}
        for v in d.get("volumes", []):
            bp = ROOT + "/block_devices/" + os.path.basename(v["dev"])
            out[bp] = {I + "Block": {
                "Device": b(v["dev"]), "PreferredDevice": b(v["dev"]), "IdLabel": GLib.Variant("s", v.get("label", "")),
                "IdUsage": GLib.Variant("s", "filesystem"), "Drive": GLib.Variant("o", dp),
                "HintIgnore": GLib.Variant("b", bool(v.get("ignore"))), "HintSystem": GLib.Variant("b", bool(v.get("system"))),
                "HintAuto": GLib.Variant("b", bool(v.get("auto", True))), "IdType": GLib.Variant("s", v.get("type", "vfat")),
                "ReadOnly": GLib.Variant("b", v.get("type") == "iso9660")},
                I + "Filesystem": {"MountPoints": GLib.Variant("aay", [v["mount"].encode() + b"\0"] if v.get("mount") else [])}}
    return out


def find(path):
    """(drive, volume or None) of the state for an object path."""
    for d in state.get("drives", []):
        if path == ROOT + "/drives/" + d["id"]:
            return d, None
        for v in d.get("volumes", []):
            if path == ROOT + "/block_devices/" + os.path.basename(v["dev"]):
                return d, v
    return None, None


def method(_c, _sender, path, iface, name, _params, inv):
    d, v = find(path)
    if name == "GetManagedObjects":
        inv.return_value(GLib.Variant.new_tuple(GLib.Variant("a{oa{sa{sv}}}", objects)))
        return
    note("%s %s" % (name, v["dev"] if v else d["id"] if d else path))
    if name == "Mount":                       # mounted "as the user": a made-up folder, nothing real
        if v.get("mount"):
            inv.return_dbus_error(I.rstrip(".") + ".Error.AlreadyMounted", "already mounted")
            return
        v["mount"] = "/fake-media/test/" + (v.get("label") or os.path.basename(v["dev"]))
        save()
        inv.return_value(GLib.Variant("(s)", (v["mount"],)))
        GLib.idle_add(sync)
        return
    if name == "Unmount":
        if state.get("busy"):
            inv.return_dbus_error(I.rstrip(".") + ".Error.DeviceBusy", "Error unmounting %s: target is busy" % v["dev"])
            return
        v["mount"] = None
    elif name in ("PowerOff", "Eject"):
        state["drives"].remove(d)
    save()
    inv.return_value(None)
    GLib.idle_add(sync)


def getprop(_c, _sender, path, iface, prop):
    return objects[path][iface][prop]


def sync():
    """Make the served objects what the state says, with the signals udisks sends."""
    want = wanted(state)
    for path in list(objects):
        if path not in want:
            for r in regs.pop(path, []):
                conn.unregister_object(r)
            gone = list(objects.pop(path))
            conn.emit_signal(None, ROOT, "org.freedesktop.DBus.ObjectManager", "InterfacesRemoved",
                             GLib.Variant("(oas)", (path, gone)))
    for path, ifs in want.items():
        if path not in objects:
            objects[path] = ifs
            regs[path] = [conn.register_object(path, IFACE[i], method, getprop, None) for i in ifs]
            conn.emit_signal(None, ROOT, "org.freedesktop.DBus.ObjectManager", "InterfacesAdded",
                             GLib.Variant("(oa{sa{sv}})", (path, ifs)))
            continue
        for i, props in ifs.items():
            changed = {k: val for k, val in props.items() if objects[path][i].get(k) != val}
            if changed:
                objects[path][i].update(changed)
                conn.emit_signal(None, path, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                                 GLib.Variant("(sa{sv}as)", (i, changed, [])))
    return False


def reload():
    global state
    state = load()
    sync()
    note("state %d drives" % len(state.get("drives", [])))
    return True


state = load()
conn.register_object(ROOT, IFACE["org.freedesktop.DBus.ObjectManager"], method, None, None)
sync()
GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, reload)
GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: sys.exit(0))


def owned(*_a):
    note("ready")
    print("READY", flush=True)


Gio.bus_own_name_on_connection(conn, "org.freedesktop.UDisks2", 0, owned, None)
GLib.MainLoop().run()
