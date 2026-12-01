#!/usr/bin/env python3
"""Stand-in system services on a PRIVATE bus (never the real system bus): BlueZ (org.bluez),
udisks2 (org.freedesktop.UDisks2), systemd's manager (org.freedesktop.systemd1: the CUPS units'
file / active states, Enable / DisableUnitFiles, Start / StopUnit, LoadUnit) and Avahi
(org.freedesktop.Avahi: ServiceBrowserPrepare + Start, ResolveService) with announced printers.
dbus-python + GLib main loop. Every method call is appended to $FAKESYS_LOG as a JSON line.

    python3 fakesys.py ADDRESS

Switches (environment):
  FAKESYS_BT     on (default) | off (adapter powered off) | none (service, no adapter) | absent (no service)
  FAKESYS_DENY   comma list of method names that answer AccessDenied (polkit said no)
  FAKESYS_CUPS_STATE  the stand-in print service's JSON file ("running" follows cups.socket /
                      cups.service being active; "units" holds the unit states)
  FAKESYS_AVAHI  on (default) | absent
"""

import json
import os
import sys

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

PROPS = "org.freedesktop.DBus.Properties"
OM = "org.freedesktop.DBus.ObjectManager"
LOG = os.environ.get("FAKESYS_LOG")
DENY = set(filter(None, os.environ.get("FAKESYS_DENY", "").split(",")))
BT = os.environ.get("FAKESYS_BT", "on")


def log(**kw):
    if LOG:
        with open(LOG, "a") as f:
            f.write(json.dumps(kw) + "\n")


def deny(name):
    if name in DENY:
        raise dbus.exceptions.DBusException("Not authorized", name="org.freedesktop.DBus.Error.AccessDenied")


class PropObject(dbus.service.Object):
    """An object with properties per interface and Properties.Get / GetAll / Set."""

    def __init__(self, bus, path, props, writable=()):
        super().__init__(bus, path)
        self.path = path
        self.props = props            # {iface: {name: value}}
        self.writable = set(writable)

    @dbus.service.method(PROPS, in_signature="ss", out_signature="v")
    def Get(self, iface, name):
        return self.props[iface][name]

    @dbus.service.method(PROPS, in_signature="s", out_signature="a{sv}")
    def GetAll(self, iface):
        return self.props.get(iface, {})

    @dbus.service.method(PROPS, in_signature="ssv")
    def Set(self, iface, name, value):
        log(call="Set", path=self.path, iface=iface, name=name, value=value)
        deny("Set")
        if (iface, name) not in self.writable:
            raise dbus.exceptions.DBusException("read-only", name="org.freedesktop.DBus.Error.PropertyReadOnly")
        self.props[iface][name] = value
        self.PropertiesChanged(iface, {name: value}, [])

    @dbus.service.signal(PROPS, signature="sa{sv}as")
    def PropertiesChanged(self, iface, changed, invalidated):
        pass


class Manager(dbus.service.Object):
    def __init__(self, bus, path, objects):
        super().__init__(bus, path)
        self.objects = objects        # {path: PropObject}

    @dbus.service.method(OM, out_signature="a{oa{sa{sv}}}")
    def GetManagedObjects(self):
        return {dbus.ObjectPath(p): o.props for p, o in self.objects.items()}

    @dbus.service.signal(OM, signature="oa{sa{sv}}")
    def InterfacesAdded(self, path, ifaces):
        pass

    @dbus.service.signal(OM, signature="oas")
    def InterfacesRemoved(self, path, ifaces):
        pass


# ------------------------------------------------------------------ BlueZ
AD = "org.bluez.Adapter1"
DEV = "org.bluez.Device1"
BAT = "org.bluez.Battery1"
HCI = "/org/bluez/hci0"


class Adapter(PropObject):
    def __init__(self, bus, objs, mgr):
        super().__init__(bus, HCI, {AD: {"Address": "00:1A:7D:00:00:01", "Name": "test-pc", "Alias": "test-pc",
                                          "Powered": dbus.Boolean(BT == "on"), "Discovering": dbus.Boolean(False),
                                          "Pairable": dbus.Boolean(True)}},
                         writable=[(AD, "Powered"), (AD, "Alias")])
        self.objs, self.mgr = objs, mgr

    @dbus.service.method(AD)
    def StartDiscovery(self):
        log(call="StartDiscovery", path=self.path)
        deny("StartDiscovery")
        if not self.props[AD]["Powered"]:
            raise dbus.exceptions.DBusException("Resource Not Ready", name="org.bluez.Error.NotReady")
        self.props[AD]["Discovering"] = dbus.Boolean(True)
        p = HCI + "/dev_AA_BB_CC_DD_EE_03"
        if p not in self.objs:
            d = Device(self.connection, p, "AA:BB:CC:DD:EE:03", "BT Speaker", "audio-card", False, False)
            self.objs[p] = d
            self.mgr.InterfacesAdded(p, d.props)

    @dbus.service.method(AD)
    def StopDiscovery(self):
        log(call="StopDiscovery", path=self.path)
        self.props[AD]["Discovering"] = dbus.Boolean(False)

    @dbus.service.method(AD, in_signature="o")
    def RemoveDevice(self, path):
        log(call="RemoveDevice", path=self.path, device=str(path))
        deny("RemoveDevice")
        d = self.objs.pop(str(path), None)
        if d is None:
            raise dbus.exceptions.DBusException("Does Not Exist", name="org.bluez.Error.DoesNotExist")
        d.remove_from_connection()
        self.mgr.InterfacesRemoved(path, list(d.props))


class Device(PropObject):
    def __init__(self, bus, path, addr, name, icon, paired, connected, battery=None):
        props = {DEV: {"Address": addr, "Name": name, "Alias": name, "Icon": icon,
                       "Paired": dbus.Boolean(paired), "Bonded": dbus.Boolean(paired),
                       "Trusted": dbus.Boolean(paired), "Connected": dbus.Boolean(connected),
                       "Blocked": dbus.Boolean(False), "Adapter": dbus.ObjectPath(HCI)}}
        if battery is not None:
            props[BAT] = {"Percentage": dbus.Byte(battery)}
        super().__init__(bus, path, props, writable=[(DEV, "Trusted"), (DEV, "Blocked"), (DEV, "Alias")])

    @dbus.service.method(DEV)
    def Pair(self):
        log(call="Pair", path=self.path)
        deny("Pair")
        self.props[DEV]["Paired"] = dbus.Boolean(True)
        self.props[DEV]["Bonded"] = dbus.Boolean(True)

    @dbus.service.method(DEV)
    def Connect(self):
        log(call="Connect", path=self.path)
        deny("Connect")
        self.props[DEV]["Connected"] = dbus.Boolean(True)

    @dbus.service.method(DEV)
    def Disconnect(self):
        log(call="Disconnect", path=self.path)
        self.props[DEV]["Connected"] = dbus.Boolean(False)


# ------------------------------------------------------------------ udisks2
UD = "/org/freedesktop/UDisks2"
DRIVE = "org.freedesktop.UDisks2.Drive"
BLOCK = "org.freedesktop.UDisks2.Block"
FS = "org.freedesktop.UDisks2.Filesystem"


def ay(s):
    return dbus.Array([dbus.Byte(b) for b in s.encode() + b"\0"], signature="y")


class Drive(PropObject):
    def __init__(self, bus, objs, mgr, name, vendor, model, usb, size):
        super().__init__(bus, UD + "/drives/" + name, {DRIVE: {
            "Vendor": vendor, "Model": model, "ConnectionBus": "usb" if usb else "",
            "Removable": dbus.Boolean(usb), "Ejectable": dbus.Boolean(usb), "CanPowerOff": dbus.Boolean(usb),
            "Size": dbus.UInt64(size), "Id": name}})
        self.objs, self.mgr = objs, mgr

    @dbus.service.method(DRIVE, in_signature="a{sv}")
    def PowerOff(self, opts):
        log(call="PowerOff", path=self.path)
        deny("PowerOff")
        for p in [p for p, o in self.objs.items() if p == self.path or
                  o.props.get(BLOCK, {}).get("Drive") == self.path]:
            o = self.objs.pop(p)
            o.remove_from_connection()
            self.mgr.InterfacesRemoved(p, list(o.props))

    @dbus.service.method(DRIVE, in_signature="a{sv}")
    def Eject(self, opts):
        log(call="Eject", path=self.path)
        deny("Eject")


class Block(PropObject):
    def __init__(self, bus, name, node, drive, label="", fstype="", mounts=None):
        props = {BLOCK: {"Device": ay(node), "Drive": dbus.ObjectPath(drive), "IdLabel": label,
                         "IdType": fstype, "HintSystem": dbus.Boolean(False)}}
        if mounts is not None:
            props[FS] = {"MountPoints": dbus.Array([ay(m) for m in mounts], signature="ay")}
        super().__init__(bus, UD + "/block_devices/" + name, props)

    @dbus.service.method(FS, in_signature="a{sv}")
    def Unmount(self, opts):
        log(call="Unmount", path=self.path)
        deny("Unmount")
        if os.environ.get("FAKESYS_BUSY"):
            raise dbus.exceptions.DBusException("target is busy", name="org.freedesktop.UDisks2.Error.DeviceBusy")
        self.props[FS]["MountPoints"] = dbus.Array([], signature="ay")


# ------------------------------------------------------------------ systemd
SDM = "org.freedesktop.systemd1.Manager"
SDU = "org.freedesktop.systemd1.Unit"
CUPS_UNITS = ("cups.service", "cups.socket", "cups.path", "cups-browsed.service")


def _cups_load():
    st = os.environ.get("FAKESYS_CUPS_STATE")
    if not st or not os.path.exists(st):
        return None, None
    with open(st) as f:
        return st, json.load(f)


def _cups_save(st, d):
    d["running"] = any(d["units"][u]["active"] == "active" for u in ("cups.service", "cups.socket"))
    with open(st + ".tmp", "w") as f:
        json.dump(d, f, indent=1)
    os.replace(st + ".tmp", st)


def _units(d):
    if "units" not in d:
        on = d.get("running", False)
        d["units"] = {u: {"file": "enabled" if on else "disabled", "active": "active" if on else "inactive"}
                      for u in CUPS_UNITS}
    return d["units"]


class Unit(dbus.service.Object):
    def __init__(self, bus, name):
        self.name = name
        super().__init__(bus, "/org/freedesktop/systemd1/unit/" + name.replace(".", "_2e").replace("-", "_2d"))

    @dbus.service.method(PROPS, in_signature="ss", out_signature="v")
    def Get(self, iface, prop):
        _st, d = _cups_load()
        if prop == "ActiveState" and d is not None:
            return _units(d).get(self.name, {}).get("active", "inactive")
        return "inactive" if prop == "ActiveState" else ""


class Systemd(dbus.service.Object):
    def __init__(self, bus, path):
        super().__init__(bus, path)
        self.bus = bus
        self.unit_objs = {}

    def _set(self, names, key, value):
        import fcntl
        path = os.environ.get("FAKESYS_CUPS_STATE")
        if not path:
            return
        with open(path + ".lock", "a") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            self._set_locked(names, key, value)

    def _set_locked(self, names, key, value):
        st, d = _cups_load()
        if d is None:
            return
        u = _units(d)
        for n in names:
            if n in u:
                u[n][key] = value
            elif key == "active" and n not in u:
                raise dbus.exceptions.DBusException("Unit %s not loaded." % n,
                                                    name="org.freedesktop.systemd1.NoSuchUnit")
        if key == "active" and value == "active" and "cups-browsed.service" in names:
            u["cups.service"]["active"] = "active"         # Requires=cups.service
        _cups_save(st, d)

    @dbus.service.method(SDM, in_signature="ss", out_signature="o")
    def StartUnit(self, unit, mode):
        log(call="StartUnit", unit=unit, mode=mode)
        deny("StartUnit")
        self._set([unit], "active", "active")
        return dbus.ObjectPath("/org/freedesktop/systemd1/job/1")

    @dbus.service.method(SDM, in_signature="ss", out_signature="o")
    def StopUnit(self, unit, mode):
        log(call="StopUnit", unit=unit, mode=mode)
        deny("StopUnit")
        self._set([unit], "active", "inactive")
        return dbus.ObjectPath("/org/freedesktop/systemd1/job/2")

    @dbus.service.method(SDM, in_signature="asbb", out_signature="ba(sss)")
    def EnableUnitFiles(self, files, runtime, force):
        log(call="EnableUnitFiles", files=[str(f) for f in files], runtime=bool(runtime))
        deny("EnableUnitFiles")
        self._set([str(f) for f in files], "file", "enabled")
        return dbus.Boolean(True), dbus.Array([("symlink", "/etc/systemd/system/x.wants/" + str(f), "")
                                               for f in files], signature="(sss)")

    @dbus.service.method(SDM, in_signature="asb", out_signature="a(sss)")
    def DisableUnitFiles(self, files, runtime):
        log(call="DisableUnitFiles", files=[str(f) for f in files], runtime=bool(runtime))
        deny("DisableUnitFiles")
        self._set([str(f) for f in files], "file", "disabled")
        return dbus.Array([("unlink", "/etc/systemd/system/x.wants/" + str(f), "") for f in files],
                          signature="(sss)")

    @dbus.service.method(SDM, in_signature="s", out_signature="s")
    def GetUnitFileState(self, name):
        _st, d = _cups_load()
        if d is None or name not in _units(d):
            raise dbus.exceptions.DBusException("No such file", name="org.freedesktop.DBus.Error.FileNotFound")
        return _units(d)[name]["file"]

    @dbus.service.method(SDM, in_signature="s", out_signature="o")
    def LoadUnit(self, name):
        if name not in self.unit_objs:
            self.unit_objs[name] = Unit(self.bus, str(name))
        return dbus.ObjectPath(self.unit_objs[name].__dbus_object_path__)


# ------------------------------------------------------------------ Avahi
AV_SERVER = "org.freedesktop.Avahi.Server"
AV_SERVER2 = "org.freedesktop.Avahi.Server2"
AV_BROWSER = "org.freedesktop.Avahi.ServiceBrowser"
# (name, type, interface, host, address, port, txt)
SERVICES = [
    ("Hall Printer", "_ipp._tcp", 2, "hall-printer.local", "192.0.2.20", 631,
     {"rp": "ipp/print", "ty": "Hall Co Printer 5", "UUID": "0000aaaa-0000-0000-0000-000000000001",
      "note": "Hall", "Color": "T", "adminurl": "http://hall-printer.local/"}),
    ("Hall Printer", "_ipps._tcp", 2, "hall-printer.local", "192.0.2.20", 631,
     {"rp": "ipp/print", "ty": "Hall Co Printer 5", "UUID": "0000aaaa-0000-0000-0000-000000000001",
      "note": "Hall", "Color": "T", "adminurl": "http://hall-printer.local/"}),
    ("Office Laser", "_ipp._tcp", 2, "office-laser.local", "192.0.2.5", 631,
     {"rp": "ipp/print", "ty": "Office Laser 2000", "UUID": "0000bbbb-0000-0000-0000-000000000002"}),
    ("Print Co InkJet 7 (USB)", "_ipp._tcp", 1, "test-pc.local", "127.0.0.1", 60000,
     {"rp": "ipp/print", "ty": "Print Co InkJet 7", "UUID": "0000cccc-0000-0000-0000-000000000003"}),
]


def _aay(d):
    return dbus.Array([dbus.Array([dbus.Byte(b) for b in ("%s=%s" % kv).encode()], signature="y")
                       for kv in d.items()], signature="ay")


class AvBrowser(dbus.service.Object):
    def __init__(self, bus, path, stype):
        super().__init__(bus, path)
        self.stype = stype

    @dbus.service.method(AV_BROWSER)
    def Start(self):
        log(call="AvahiStart", type=self.stype)
        for name, stype, iface, *_r in SERVICES:
            if stype == self.stype:
                for proto in (0, 1):
                    self.ItemNew(iface, proto, name, stype, "local", 0)
        self.AllForNow()

    @dbus.service.method(AV_BROWSER)
    def Free(self):
        self.remove_from_connection()

    @dbus.service.signal(AV_BROWSER, signature="iisssu")
    def ItemNew(self, iface, proto, name, stype, domain, flags):
        pass

    @dbus.service.signal(AV_BROWSER, signature="")
    def AllForNow(self):
        pass


class Avahi(dbus.service.Object):
    def __init__(self, bus):
        super().__init__(bus, "/")
        self.bus = bus
        self.n = 0

    @dbus.service.method(AV_SERVER2, in_signature="iissu", out_signature="o")
    def ServiceBrowserPrepare(self, iface, proto, stype, domain, flags):
        self.n += 1
        b = AvBrowser(self.bus, "/Client1/ServiceBrowser%d" % self.n, str(stype))
        return dbus.ObjectPath(b.__dbus_object_path__)

    @dbus.service.method(AV_SERVER, in_signature="iisssiu", out_signature="iissssisqaayu")
    def ResolveService(self, iface, proto, name, stype, domain, aproto, flags):
        for n, t, i, host, addr, port, txt in SERVICES:
            if n == name and t == stype:
                return (i, proto, n, t, "local", host, 0, addr, dbus.UInt16(port), _aay(txt), dbus.UInt32(0))
        raise dbus.exceptions.DBusException("Timeout reached", name="org.freedesktop.Avahi.TimeoutError")

    @dbus.service.method(AV_SERVER, out_signature="s")
    def GetVersionString(self):
        return "avahi 0.8 (stand-in)"


def main():
    DBusGMainLoop(set_as_default=True)
    bus = dbus.bus.BusConnection(sys.argv[1])
    keep = []
    if BT != "absent":
        objs = {}
        mgr = Manager(bus, "/", objs)
        if BT != "none":
            objs[HCI] = Adapter(bus, objs, mgr)
            for addr, name, icon, conn, bat in (("AA:BB:CC:DD:EE:01", "BT Keyboard", "input-keyboard", True, None),
                                                ("AA:BB:CC:DD:EE:02", "BT Headphones", "audio-headphones", False, 80)):
                p = HCI + "/dev_" + addr.replace(":", "_")
                objs[p] = Device(bus, p, addr, name, icon, True, conn, bat)
        keep.append(dbus.service.BusName("org.bluez", bus))
        keep.append(mgr)
    uobjs = {}
    umgr = Manager(bus, UD, uobjs)
    for d in (Drive(bus, uobjs, umgr, "Stick_Co_USB_Flash", "Stick Co", "USB Flash", True, 8004304896),
              Drive(bus, uobjs, umgr, "TESTDISK_500GB", "", "TESTDISK 500GB", False, 500107862016)):
        uobjs[d.path] = d
    for b in (Block(bus, "sdb", "/dev/sdb", UD + "/drives/Stick_Co_USB_Flash"),
              Block(bus, "sdb1", "/dev/sdb1", UD + "/drives/Stick_Co_USB_Flash", "STICK", "vfat",
                    ["/media/jdoe/STICK"]),
              Block(bus, "sda", "/dev/sda", UD + "/drives/TESTDISK_500GB"),
              Block(bus, "sda1", "/dev/sda1", UD + "/drives/TESTDISK_500GB", "", "ext4", ["/"])):
        uobjs[b.path] = b
    keep.append(dbus.service.BusName("org.freedesktop.UDisks2", bus))
    keep += [umgr, Systemd(bus, "/org/freedesktop/systemd1"),
             dbus.service.BusName("org.freedesktop.systemd1", bus)]
    if os.environ.get("FAKESYS_AVAHI", "on") != "absent":
        abus = dbus.bus.BusConnection(sys.argv[1])        # its own connection: "/" is BlueZ's here
        keep += [abus, Avahi(abus), dbus.service.BusName("org.freedesktop.Avahi", abus)]
    print("ready", flush=True)
    GLib.MainLoop().run()


if __name__ == "__main__":
    main()
