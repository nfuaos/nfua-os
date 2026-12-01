#!/usr/bin/env python3
"""Runs the REAL helper code (helper/accounts_helper.py) on a test's private bus, as the test user, with the
sandbox's files and the stand-in group tools (tests/fakedb.py) instead of /etc and /usr/sbin. cp and chown
are the real ones (inside the sandbox only). polkit is fake_system.py's stand-in authority.

    helper_main.py SANDBOX BUS-ADDRESS STOP-PID [nogate]
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [os.path.join(os.path.dirname(HERE), "helper"), HERE]
import warnings  # noqa: E402
warnings.filterwarnings("ignore", category=DeprecationWarning)
import accounts_helper as H  # noqa: E402
import fakedb  # noqa: E402
from gi.repository import Gio, GLib  # noqa: E402

sb, addr, stop_pid = sys.argv[1], sys.argv[2], int(sys.argv[3])
gate = "nogate" not in sys.argv[4:]
paths = H.Paths()
paths.passwd, paths.group, paths.shadow = (os.path.join(sb, n) for n in ("passwd", "group", "shadow"))
paths.lightdm = os.path.join(sb, "lightdm")
paths.state_dir = os.path.join(sb, "helper-state")
paths.home_owner_check = False
paths.tools.update(fakedb.write_tools(sb, HERE))


def swap_desktop():
    """Test only: when SB/swap-desktop names a folder, swap the owner's Desktop for a link to it AFTER the
    helper opened and checked it (the race a caller could try)."""
    trigger = os.path.join(sb, "swap-desktop")
    if not os.path.exists(trigger):
        return
    target = open(trigger).read().strip()
    os.remove(trigger)
    desk = os.path.join(fakedb.load(sb)["users"]["alice"]["home"], "Desktop")
    os.rename(desk, desk + ".real")
    os.symlink(target, desk)


paths.after_open = swap_desktop
conn = Gio.DBusConnection.new_for_address_sync(
    addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
loop = GLib.MainLoop()
svc = H.Service(conn, H.Accounts(paths), H.PolkitAuthority(conn), stop_pid=stop_pid, idle=3600, on_idle=loop.quit,
                gate=gate)
for name in (H.BUS_NAME,):                       # the new name only, as the real one
    conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                   GLib.Variant("(su)", (name, 4)), GLib.VariantType("(u)"), Gio.DBusCallFlags.NONE, 5000, None)
print("ready", flush=True)
loop.run()
