#!/usr/bin/env python3
"""Stand-in logind for the tests: owns org.freedesktop.login1 on the PRIVATE bus of the hidden
session (the tests point DBUS_SYSTEM_BUS_ADDRESS at it). Inhibit hands out the write end of a
pipe and drops the entry when every copy of it is closed (as logind does with its FIFO);
Suspend / Hibernate / PowerOff only write a line to $FAKE_LOGIND_LOG. Never a real action.

    fakelogind.py [--can-suspend yes|no] [--can-hibernate na|yes]"""

import argparse
import os
import sys

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

XML = """<node><interface name="org.freedesktop.login1.Manager">
 <method name="Inhibit"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/>
  <arg type="s" direction="in"/><arg type="h" direction="out"/></method>
 <method name="ListInhibitors"><arg type="a(ssssuu)" direction="out"/></method>
 <method name="CanSuspend"><arg type="s" direction="out"/></method>
 <method name="CanHibernate"><arg type="s" direction="in" name="unused_never"/></method>
 <method name="Suspend"><arg type="b" direction="in"/></method>
 <method name="Hibernate"><arg type="b" direction="in"/></method>
 <method name="PowerOff"><arg type="b" direction="in"/></method>
 <method name="Reboot"><arg type="b" direction="in"/></method>
 <property name="PreparingForShutdown" type="b" access="read"/>
 <property name="Docked" type="b" access="read"/>
 <property name="HandleLidSwitchDocked" type="s" access="read"/>
</interface></node>"""
# CanHibernate is given its real signature below (the XML above is replaced)
XML = XML.replace('<method name="CanHibernate"><arg type="s" direction="in" name="unused_never"/></method>',
                  '<method name="CanHibernate"><arg type="s" direction="out"/></method>')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--can-suspend", default="yes")
    ap.add_argument("--can-hibernate", default="na")
    a = ap.parse_args()
    addr = os.environ.get("DBUS_SYSTEM_BUS_ADDRESS")
    if not addr or "/run/dbus" in addr or os.environ.get("NFUA_COMMON_HIDDEN") != "1":
        sys.exit("fakelogind: only on a hidden session's private bus")
    logf = os.environ.get("FAKE_LOGIND_LOG") or os.path.join(os.environ["W"], "logind.log")
    bus = Gio.DBusConnection.new_for_address_sync(
        addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    node = Gio.DBusNodeInfo.new_for_xml(XML)
    entries = {}            # read fd -> (what, who, why, mode, uid, pid)
    loop = GLib.MainLoop()

    def write(line):
        with open(logf, "a") as f:
            f.write(line + "\n")

    def sender_pid(sender):
        r = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                          "GetConnectionUnixProcessID", GLib.Variant("(s)", (sender,)), GLib.VariantType("(u)"),
                          Gio.DBusCallFlags.NONE, 2000, None)
        return r.unpack()[0]

    def dropped(fd, _cond, key):
        e = entries.pop(key, None)
        os.close(fd)
        if e:
            write("released %s %s pid %d" % (e[1], e[0], e[5]))
        return False

    def call(_c, sender, _path, _iface, method, params, inv):
        args = params.unpack()
        if method == "Inhibit":
            what, who, why, mode = args
            r, w = os.pipe()
            entries[r] = (what, who, why, mode, os.getuid(), sender_pid(sender))
            GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, r, GLib.IOCondition.HUP | GLib.IOCondition.ERR, dropped, r)
            write("inhibit %s %s %s pid %d" % (who, what, mode, entries[r][5]))
            fds = Gio.UnixFDList.new()
            fds.append(w)
            os.close(w)
            inv.return_value_with_unix_fd_list(GLib.Variant("(h)", (0,)), fds)
            return
        if method == "ListInhibitors":
            inv.return_value(GLib.Variant("(a(ssssuu))", (list(entries.values()),)))
            return
        if method == "CanSuspend":
            inv.return_value(GLib.Variant("(s)", (a.can_suspend,)))
            return
        if method == "CanHibernate":
            inv.return_value(GLib.Variant("(s)", (a.can_hibernate,)))
            return
        write("%s %s" % (method, args))
        inv.return_value(None)

    def get_property(_c, _sender, _path, _iface, name):
        if name == "PreparingForShutdown":           # tests switch it with the file $W/preparing-for-shutdown
            return GLib.Variant("b", os.path.exists(os.path.join(os.environ["W"], "preparing-for-shutdown")))
        if name == "Docked":                         # $W/docked: an external display is connected
            return GLib.Variant("b", os.path.exists(os.path.join(os.environ["W"], "docked")))
        if name == "HandleLidSwitchDocked":          # $W/lid-docked-rule holds another rule than "ignore"
            try:
                return GLib.Variant("s", open(os.path.join(os.environ["W"], "lid-docked-rule")).read().strip())
            except OSError:
                return GLib.Variant("s", "ignore")
        return None

    bus.register_object("/org/freedesktop/login1", node.interfaces[0], call, get_property, None)
    r = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                      GLib.Variant("(su)", ("org.freedesktop.login1", 4)), GLib.VariantType("(u)"),
                      Gio.DBusCallFlags.NONE, 2000, None)
    if r.unpack()[0] != 1:
        sys.exit("fakelogind: name taken")
    write("ready")
    loop.run()


if __name__ == "__main__":
    main()
