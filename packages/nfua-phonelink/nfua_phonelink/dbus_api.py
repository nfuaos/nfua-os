"""The daemon's session D-Bus face: io.github.nfuaos.PhoneLink1 at /io/github/nfuaos/PhoneLink1.

Read calls answer anyone on the session bus. Calls that change or send something are refused
when the CALLING process was started from an automation session (marker variable in /proc/<pid>/environ),
or when its environment cannot be read: the daemon itself runs outside any such session, so the
gate must look at the caller. Events go out as one signal: Event(kind, JSON).
"""
import json
import logging

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib   # noqa: E402

from nfua_common import automation, dbus as nfua_dbus   # noqa: E402

from . import safety   # noqa: E402
from .proto.engine import NotReachable   # noqa: E402

log = logging.getLogger("nfua-phonelink.dbus")
NAME = nfua_dbus.bus_name("PhoneLink")
PATH = nfua_dbus.object_path("PhoneLink")
IFACE = nfua_dbus.interface("PhoneLink")
ERR = IFACE + ".Error."

XML = """<node>
  <interface name="%s">
    <method name="Status"><arg direction="out" type="s" name="json"/></method>
    <method name="Devices"><arg direction="out" type="s" name="json"/></method>
    <method name="Pair"><arg type="s" name="device"/><arg direction="out" type="s" name="key"/></method>
    <method name="AcceptPair"><arg type="s" name="device"/></method>
    <method name="RefusePair"><arg type="s" name="device"/></method>
    <method name="Unpair"><arg type="s" name="device"/></method>
    <method name="Ring"><arg type="s" name="device"/></method>
    <method name="StopRinging"/>
    <method name="SendFiles"><arg type="s" name="device"/><arg type="as" name="paths"/>
      <arg direction="out" type="u" name="count"/></method>
    <method name="SendText"><arg type="s" name="device"/><arg type="s" name="text"/></method>
    <method name="SendUrl"><arg type="s" name="device"/><arg type="s" name="url"/></method>
    <method name="SendClipboard"><arg type="s" name="device"/></method>
    <method name="Reply"><arg type="s" name="device"/><arg type="s" name="reply_id"/><arg type="s" name="message"/></method>
    <method name="Ping"><arg type="s" name="device"/></method>
    <method name="Refresh"><arg direction="out" type="u" name="sent"/></method>
    <method name="SetOption"><arg type="s" name="key"/><arg type="v" name="value"/></method>
    <method name="SetName"><arg type="s" name="name"/><arg direction="out" type="s" name="name"/></method>
    <method name="AddAddress"><arg type="s" name="address"/><arg direction="out" type="u" name="sent"/></method>
    <method name="RemoveAddress"><arg type="s" name="address"/></method>
    <signal name="Event"><arg type="s" name="kind"/><arg type="s" name="json"/></signal>
  </interface>
</node>""" % IFACE

READ = {"Status", "Devices"}


def caller_from_agent(bus, sender, proc="/proc"):
    """True when the calling process (or its ancestor chain outside a harness) has agent-session markers, or when unreadable."""
    try:
        pid = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                            "GetConnectionUnixProcessID", GLib.Variant("(s)", (sender,)),
                            GLib.VariantType("(u)"), Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]
        with open("%s/%d/environ" % (proc, int(pid)), "rb") as f:
            raw = f.read()
    except (GLib.Error, OSError, ValueError):
        return True
    if automation.env_keys(raw):
        return True
    if not safety.in_harness():
        return automation.in_tree(int(pid), proc=proc) is not None
    return False


class Api:
    def __init__(self, service, bus):
        self.s = service
        self.bus = bus
        self.reg = None
        self.owner = None
        self.node = Gio.DBusNodeInfo.new_for_xml(XML)

    def register(self):
        self.reg = self.bus.register_object(PATH, self.node.interfaces[0], self._call, None, None)
        self.s.listeners.append(self._event)

    def own(self, on_acquired, on_lost):
        self.owner = Gio.bus_own_name_on_connection(self.bus, NAME, Gio.BusNameOwnerFlags.DO_NOT_QUEUE,
                                                    lambda *a: on_acquired(), lambda *a: on_lost())

    def unregister(self):
        if self.reg:
            self.bus.unregister_object(self.reg)
            self.reg = None
        if self.owner:
            Gio.bus_unown_name(self.owner)
            self.owner = None
        if self._event in self.s.listeners:
            self.s.listeners.remove(self._event)

    def _event(self, kind, info):
        try:
            data = json.dumps(info, default=str, ensure_ascii=False)
            self.bus.emit_signal(None, PATH, IFACE, "Event", GLib.Variant("(ss)", (kind, data)))
        except (GLib.Error, TypeError, ValueError) as e:
            log.warning("event signal: %s", e)

    def _call(self, bus, sender, _path, _iface, method, params, inv):
        args = params.unpack()
        if method not in READ and caller_from_agent(bus, sender):
            inv.return_dbus_error(ERR + "Refused", safety.AGENT_GATE)
            return
        s = self.s
        try:
            if method == "Status":
                out = GLib.Variant("(s)", (json.dumps(s.status(), default=str, ensure_ascii=False),))
            elif method == "Devices":
                out = GLib.Variant("(s)", (json.dumps(s.devices(), default=str, ensure_ascii=False),))
            elif method == "Pair":
                out = GLib.Variant("(s)", (s.pair(args[0]) or "",))
            elif method == "AcceptPair":
                s.accept(args[0])
                out = None
            elif method == "RefusePair":
                s.refuse(args[0])
                out = None
            elif method == "Unpair":
                s.unpair(args[0])
                out = None
            elif method == "Ring":
                s.ring(args[0])
                out = None
            elif method == "StopRinging":
                s.stop_ringing()
                out = None
            elif method == "SendFiles":
                out = GLib.Variant("(u)", (s.send_files(args[0], list(args[1])),))
            elif method == "SendText":
                s.send_text(args[0], args[1])
                out = None
            elif method == "SendUrl":
                s.send_url(args[0], args[1])
                out = None
            elif method == "SendClipboard":
                s.send_clipboard(args[0])
                out = None
            elif method == "Reply":
                s.reply(args[0], args[1], args[2])
                out = None
            elif method == "Ping":
                s.ping(args[0])
                out = None
            elif method == "Refresh":
                out = GLib.Variant("(u)", (s.refresh(),))
            elif method == "SetOption":
                s.settings.set(args[0], args[1])
                out = None
            elif method == "SetName":
                out = GLib.Variant("(s)", (s.set_name(args[0]),))
            elif method == "AddAddress":
                out = GLib.Variant("(u)", (int(s.add_address(args[0]) or 0),))
            elif method == "RemoveAddress":
                s.remove_address(args[0])
                out = None
            else:
                inv.return_dbus_error(ERR + "Unknown", method)
                return
        except safety.Refused as e:
            inv.return_dbus_error(ERR + "Refused", str(e))
            return
        except KeyError as e:
            inv.return_dbus_error(ERR + "NoSuchDevice", str(e))
            return
        except NotReachable as e:
            inv.return_dbus_error(ERR + "NotReachable", str(e))
            return
        except PermissionError as e:
            inv.return_dbus_error(ERR + "NotPaired", str(e))
            return
        except FileNotFoundError as e:
            inv.return_dbus_error(ERR + "NoSuchFile", str(e))
            return
        except (ValueError, TypeError) as e:
            inv.return_dbus_error(ERR + "Invalid", str(e))
            return
        except Exception as e:                    # a bug answers the caller, never ends the daemon
            log.exception("D-Bus %s", method)
            inv.return_dbus_error(ERR + "Failed", repr(e))
            return
        inv.return_value(out)
