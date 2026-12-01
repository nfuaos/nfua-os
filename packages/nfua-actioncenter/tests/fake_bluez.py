#!/usr/bin/env python3
"""Stand-in BlueZ (org.bluez) on a PRIVATE bus, never the real system bus.

    python3 tests/fake_bluez.py ADDRESS      prints "ready" once the name is owned

One adapter /org/bluez/hci0 (powered) with:
    dev_A  "WH-1000XM4"       audio-headset   paired, connected, Battery1 80 %
    dev_B  "Xbox Controller"  input-gaming    paired, not connected
    dev_C  "Kitchen Speaker"  audio-speakers  paired, not connected, Connect FAILS (out of range)
    dev_D  "Someone's phone"  phone           NOT paired (found by a search: never listed)

Test control on /test (interface test.Control): DropAdapter(), AddAdapter(), Battery(path, n),
Calls() -> the method calls received so far ("Connect /org/bluez/hci0/dev_B", "Set Powered False")."""

import sys

import dbus
import dbus.mainloop.glib
import dbus.service
from gi.repository import GLib

AD = "org.bluez.Adapter1"
DEV = "org.bluez.Device1"
BAT = "org.bluez.Battery1"
PROPS = "org.freedesktop.DBus.Properties"
HCI = "/org/bluez/hci0"
CALLS = []


class Obj(dbus.service.Object):
    def __init__(self, bus, path, ifaces):
        super().__init__(bus, path)
        self.path = path
        self.ifaces = ifaces          # iface -> {name: value}

    @dbus.service.method(PROPS, in_signature="ss", out_signature="v")
    def Get(self, iface, name):
        return self.ifaces[iface][name]

    @dbus.service.method(PROPS, in_signature="s", out_signature="a{sv}")
    def GetAll(self, iface):
        return self.ifaces.get(iface, {})

    @dbus.service.method(PROPS, in_signature="ssv")
    def Set(self, iface, name, value):
        CALLS.append(f"Set {name} {bool(value)}")
        self.ifaces[iface][name] = value
        self.PropertiesChanged(iface, {name: value}, [])

    @dbus.service.signal(PROPS, signature="sa{sv}as")
    def PropertiesChanged(self, iface, changed, invalidated):
        pass

    def change(self, iface, **kw):
        self.ifaces[iface].update(kw)
        self.PropertiesChanged(iface, kw, [])


class Device(Obj):
    def __init__(self, bus, name, addr, icon, paired, connected, battery=None, fails=False):
        path = HCI + "/dev_" + addr.replace(":", "_")
        ifs = {DEV: {"Address": addr, "Alias": name, "Name": name, "Icon": icon, "Adapter": dbus.ObjectPath(HCI),
                     "Paired": dbus.Boolean(paired), "Bonded": dbus.Boolean(paired), "Trusted": dbus.Boolean(paired),
                     "Connected": dbus.Boolean(connected)}}
        if battery is not None:
            ifs[BAT] = {"Percentage": dbus.Byte(battery)}
        super().__init__(bus, path, ifs)
        self.fails = fails

    @dbus.service.method(DEV)
    def Connect(self):
        CALLS.append("Connect " + self.path)
        if self.fails:
            raise dbus.exceptions.DBusException("Page Timeout", name="org.bluez.Error.Failed")
        self.change(DEV, Connected=dbus.Boolean(True))

    @dbus.service.method(DEV)
    def Disconnect(self):
        CALLS.append("Disconnect " + self.path)
        self.change(DEV, Connected=dbus.Boolean(False))


class Root(dbus.service.Object):
    def __init__(self, bus, objs):
        super().__init__(bus, "/")
        self.objs = objs

    @dbus.service.method("org.freedesktop.DBus.ObjectManager", out_signature="a{oa{sa{sv}}}")
    def GetManagedObjects(self):
        return {dbus.ObjectPath(o.path): o.ifaces for o in self.objs}

    @dbus.service.signal("org.freedesktop.DBus.ObjectManager", signature="oa{sa{sv}}")
    def InterfacesAdded(self, path, ifaces):
        pass

    @dbus.service.signal("org.freedesktop.DBus.ObjectManager", signature="oas")
    def InterfacesRemoved(self, path, ifaces):
        pass


class Control(dbus.service.Object):
    def __init__(self, bus, root, adapter, devices):
        super().__init__(bus, "/test")
        self.root, self.adapter, self.devices = root, adapter, devices

    @dbus.service.method("test.Control")
    def DropAdapter(self):
        for o in [self.adapter] + self.devices:
            if o in self.root.objs:
                self.root.objs.remove(o)
                self.root.InterfacesRemoved(o.path, list(o.ifaces))

    @dbus.service.method("test.Control")
    def AddAdapter(self):
        for o in [self.adapter] + self.devices:
            if o not in self.root.objs:
                self.root.objs.append(o)
                self.root.InterfacesAdded(o.path, o.ifaces)

    @dbus.service.method("test.Control", in_signature="sy")
    def Battery(self, path, n):
        for o in self.devices:
            if o.path == path:
                o.ifaces.setdefault(BAT, {})["Percentage"] = dbus.Byte(n)
                o.PropertiesChanged(BAT, {"Percentage": dbus.Byte(n)}, [])

    @dbus.service.method("test.Control", out_signature="as")
    def Calls(self):
        return CALLS


def main():
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.bus.BusConnection(sys.argv[1])
    adapter = Obj(bus, HCI, {AD: {"Address": "00:1A:7D:DA:71:13", "Alias": "nfua-test", "Powered": dbus.Boolean(True),
                                  "Discovering": dbus.Boolean(False), "Pairable": dbus.Boolean(True)}})
    devices = [Device(bus, "WH-1000XM4", "AA:00:00:00:00:01", "audio-headset", True, True, battery=80),
               Device(bus, "Xbox Controller", "AA:00:00:00:00:02", "input-gaming", True, False),
               Device(bus, "Kitchen Speaker", "AA:00:00:00:00:03", "audio-speakers", True, False, fails=True),
               Device(bus, "Someone's phone", "AA:00:00:00:00:04", "phone", False, False)]
    root = Root(bus, [adapter] + devices)
    keep = [root, Control(bus, root, adapter, devices), dbus.service.BusName("org.bluez", bus)]
    print("ready", flush=True)
    GLib.MainLoop().run()
    del keep


if __name__ == "__main__":
    main()
