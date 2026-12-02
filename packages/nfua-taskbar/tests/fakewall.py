#!/usr/bin/env python3
"""Disposable GUI window fixture for Taskbar Wall (R25) live tests on a private hidden screen.

Never runs on :0. Supports:
  --class CLS          WM_CLASS instance & class
  --title TITLE        window title
  --hide-after MS      withdraw/hide the window (WM_STATE: Withdrawn) after MS while process stays alive
  --ignore-term        ignore SIGTERM (to test SIGTERM -> SIGKILL escalation)
  --with-sni ID        also register a live SNI tray icon from this same PID
  --background         dummy flag (to simulate a resident --background helper)
  SIGUSR1              hide/withdraw window while keeping process alive
  SIGUSR2              re-map/show window again
"""
import argparse
import ctypes
import ctypes.util
import os
import signal
import sys

assert os.environ.get("DISPLAY") not in (":0", ":0.0", None, ""), "never :0"

import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

_x11 = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
_x11.XOpenDisplay.restype = ctypes.c_void_p
_x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
_x11.XWithdrawWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int]
_x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
_x11.XCloseDisplay.argtypes = [ctypes.c_void_p]


def x11_withdraw(xid):
    d = _x11.XOpenDisplay(None)
    if d:
        _x11.XWithdrawWindow(d, int(xid), 0)
        _x11.XSync(d, 0)
        _x11.XCloseDisplay(d)

SNI_XML = """<node><interface name="org.kde.StatusNotifierItem">
<property name="Id" type="s" access="read"/>
<property name="Title" type="s" access="read"/>
<property name="Status" type="s" access="read"/>
<property name="IconName" type="s" access="read"/>
</interface></node>"""


def register_sni(item_id, title):
    conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    props = {
        "Id": GLib.Variant("s", item_id),
        "Title": GLib.Variant("s", title),
        "Status": GLib.Variant("s", "Active"),
        "IconName": GLib.Variant("s", "application-x-executable"),
    }
    info = Gio.DBusNodeInfo.new_for_xml(SNI_XML).interfaces[0]

    def get_prop(_c, _s, _p, _i, prop):
        return props.get(prop)

    conn.register_object("/StatusNotifierItem", info, None, get_prop, None)
    conn.call_sync(
        "org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher",
        "org.kde.StatusNotifierWatcher", "RegisterStatusNotifierItem",
        GLib.Variant("(s)", ("/StatusNotifierItem",)), None,
        Gio.DBusCallFlags.NONE, 3000, None,
    )
    return conn


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wmclass", dest="cls", default="WallFixture")
    ap.add_argument("--title", default="Wall Fixture")
    ap.add_argument("--hide-after", type=int, default=0)
    ap.add_argument("--ignore-term", action="store_true")
    ap.add_argument("--with-sni", default="")
    ap.add_argument("--background", action="store_true")
    ap.add_argument("--x11-withdraw", action="store_true")
    args, _extra = ap.parse_known_args()

    if args.ignore_term:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)

    GLib.set_prgname(args.cls)
    win = Gtk.Window(title=args.title)
    win.set_wmclass(args.cls, args.cls)
    win.set_default_size(400, 260)
    win.add(Gtk.Label(label=args.title))
    win.connect("delete-event", lambda *_a: True)  # stay alive if delete-event arrives
    win.show_all()

    sni_conn = None
    if args.with_sni:
        try:
            sni_conn = register_sni(args.with_sni, args.title)
        except Exception as e:
            print("fakewall sni error: %s" % e, file=sys.stderr, flush=True)

    def do_hide():
        if args.x11_withdraw and win.get_window() is not None:
            x11_withdraw(win.get_window().get_xid())
        else:
            win.hide()
        return False

    def do_show():
        win.show_all()
        win.present()
        return False

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, lambda: (do_hide(), True)[1])
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR2, lambda: (do_show(), True)[1])

    if args.hide_after > 0:
        GLib.timeout_add(args.hide_after, do_hide)

    _ = sni_conn
    print("ready pid=%d" % os.getpid(), flush=True)
    Gtk.main()


if __name__ == "__main__":
    main()
