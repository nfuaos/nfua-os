#!/usr/bin/python3
"""Stand-in for Thunar in fmproxy's tests (Thunar was uninstalled 2026-11-16).  It behaves
toward fmproxy the way Thunar 4.20 did; nothing more.  Run only inside fmproxy_test.sh's
private bus and hidden X server.

  thunar_standin.py --daemon      like `Thunar --daemon`: no window, stays until Terminate
  thunar_standin.py FOLDER        like `Thunar FOLDER`: a window (WM_CLASS "Thunar"); ends
                                  when its last window closes

On the session bus it asks for org.xfce.Thunar, org.xfce.FileManager and
org.freedesktop.FileManager1 WITHOUT replacing anyone and without allowing replacement, so it
queues behind fmproxy and holds the names against fmproxy's REPLACE, as Thunar does.
org.xfce.Thunar.Terminate ends it.  The calls fmproxy forwards are answered:
org.xfce.Trash.QueryTrash (true when ~/.local/share/Trash/files has something),
org.xfce.FileManager.CopyInto (copies), DisplayFolder (opens a window), and TrashChanged is
sent when the Recycle Bin folder changes."""

import os
import shutil
import sys

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import GLib   # noqa: E402

GLib.set_prgname("Thunar")             # WM_CLASS instance, what fmproxy's window check looks for
from gi.repository import Gdk, Gio, Gtk   # noqa: E402
Gdk.set_program_class("Thunar")        # WM_CLASS class

PATH = "/org/xfce/FileManager"
XML = """<node>
<interface name="org.xfce.Thunar"><method name="Terminate"/></interface>
<interface name="org.xfce.FileManager">
 <method name="DisplayFolder"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/></method>
 <method name="CopyInto"><arg type="s" direction="in"/><arg type="as" direction="in"/><arg type="s" direction="in"/>
  <arg type="s" direction="in"/><arg type="s" direction="in"/></method>
</interface>
<interface name="org.xfce.Trash">
 <method name="QueryTrash"><arg type="b" direction="out"/></method>
 <signal name="TrashChanged"/>
</interface></node>"""
TRASH = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "Trash", "files")
daemon = "--daemon" in sys.argv[1:]
windows = []


def local(uri):
    return Gio.File.new_for_uri(uri).get_path() if uri.startswith("file:") else uri


def open_window(folder):
    w = Gtk.Window(title=os.path.basename(folder.rstrip("/")) or folder)
    w.set_default_size(500, 350)
    w.add(Gtk.Label(label="Thunar stand-in: " + folder))

    def closed(*_):
        windows.remove(w)
        if not windows and not daemon:
            Gtk.main_quit()               # Thunar without --daemon ends with its last window
        return False
    w.connect("delete-event", closed)
    w.show_all()
    windows.append(w)


def on_call(conn, sender, path, iface, method, params, inv):
    args = params.unpack()
    if method == "Terminate":
        inv.return_value(None)
        GLib.idle_add(Gtk.main_quit)
    elif method == "QueryTrash":
        try:
            full = bool(os.listdir(TRASH))
        except OSError:
            full = False
        inv.return_value(GLib.Variant("(b)", (full,)))
    elif method == "CopyInto":
        _wd, sources, target = args[0], args[1], local(args[2])
        for s in sources:
            p = local(s)
            if os.path.isdir(p):
                shutil.copytree(p, os.path.join(target, os.path.basename(p)))
            else:
                shutil.copy2(p, target)
        inv.return_value(None)
    elif method == "DisplayFolder":
        open_window(local(args[0]))
        inv.return_value(None)
    else:
        inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)


bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
for iface in Gio.DBusNodeInfo.new_for_xml(XML).interfaces:
    bus.register_object(PATH, iface, on_call, None, None)
for name in ("org.xfce.Thunar", "org.xfce.FileManager", "org.freedesktop.FileManager1"):
    Gio.bus_own_name_on_connection(bus, name, Gio.BusNameOwnerFlags.NONE, None, None)

os.makedirs(TRASH, exist_ok=True)
mon = Gio.File.new_for_path(TRASH).monitor_directory(Gio.FileMonitorFlags.NONE, None)
mon.connect("changed", lambda *_: bus.emit_signal(None, PATH, "org.xfce.Trash", "TrashChanged", None))
for a in sys.argv[1:]:
    if not a.startswith("--"):
        open_window(a)
Gtk.main()
