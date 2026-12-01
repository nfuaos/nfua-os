#!/usr/bin/env python3
"""A stand-in MPRIS player on the harness's PRIVATE session bus (refuses to run without one).
    fake_player.py LOGFILE     name org.mpris.MediaPlayer2.osdtest, Playing "Bus Song" by
                               "Bus Artist"; PlayPause / Next / Previous / Stop / Pause / Play
                               are appended to LOGFILE (PlayPause flips Playing <-> Paused, Next
                               goes to "Bus Song 2", Stop / Pause / Play set the status)."""

import os
import sys

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

bus_addr = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
assert bus_addr and "/run/user/" not in bus_addr, "private bus only"
LOG = sys.argv[1]
XML = """<node>
 <interface name="org.mpris.MediaPlayer2">
  <property name="Identity" type="s" access="read"/>
 </interface>
 <interface name="org.mpris.MediaPlayer2.Player">
  <method name="PlayPause"/><method name="Next"/><method name="Previous"/>
  <method name="Stop"/><method name="Pause"/><method name="Play"/>
  <property name="PlaybackStatus" type="s" access="read"/>
  <property name="Metadata" type="a{sv}" access="read"/>
  <property name="CanGoNext" type="b" access="read"/>
  <property name="CanGoPrevious" type="b" access="read"/>
  <property name="CanPlay" type="b" access="read"/>
  <property name="CanPause" type="b" access="read"/>
 </interface>
</node>"""
state = {"status": "Playing", "title": "Bus Song"}


def method(conn, sender, path, iface, name, params, inv):
    with open(LOG, "a") as f:
        f.write(name + "\n")
    if name == "PlayPause":
        state["status"] = "Paused" if state["status"] == "Playing" else "Playing"
    elif name == "Next":
        state["title"] = "Bus Song 2"
    elif name in ("Stop", "Pause", "Play"):
        state["status"] = {"Stop": "Stopped", "Pause": "Paused", "Play": "Playing"}[name]
    inv.return_value(None)


def prop(conn, sender, path, iface, name):
    if name == "Identity":
        return GLib.Variant("s", "Test Player")
    if name == "PlaybackStatus":
        return GLib.Variant("s", state["status"])
    if name == "Metadata":
        return GLib.Variant("a{sv}", {"xesam:title": GLib.Variant("s", state["title"]),
                                      "xesam:artist": GLib.Variant("as", ["Bus Artist"])})
    return GLib.Variant("b", True)


node = Gio.DBusNodeInfo.new_for_xml(XML)
conn = Gio.bus_get_sync(Gio.BusType.SESSION)
for iface in node.interfaces:
    conn.register_object("/org/mpris/MediaPlayer2", iface, method, prop, None)
Gio.bus_own_name_on_connection(conn, "org.mpris.MediaPlayer2.osdtest", Gio.BusNameOwnerFlags.NONE,
                               lambda *a: print("ready", flush=True), None)
GLib.MainLoop().run()
