"""`nfua-devices --watch`: the small resident part (autostarted by install.py; no Qt, no window).
Listens to Avahi for IPP printers (network printers and ipp-usb's USB printers) and shows
"Printer ready: NAME" the first time each one appears; a click opens Devices and Printers at
the Printers group. Changes nothing on the system.

    --watch           run until stopped (one instance per session)
    --watch --once    look once (a few seconds), tell about new printers, exit (tests, cron)
"""

import fcntl
import os
import sys

from nfua_devices import APP, avahi, cups, notify, sysbus


def lock_path():
    run = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    return os.path.join(run, "%s-watch.lock" % APP)


def queued(p):
    """Has the print service a queue for this printer already? (read-only; False when off)"""
    try:
        if cups.service_state()[0] != "on":
            return False
        rc, text = cups.run("lpstat", "-e")
    except cups.Unavailable:
        return False
    names = {l.strip().lower() for l in text.splitlines() if l.strip()} if rc == 0 else set()
    return cups.queue_name(p["name"]).lower() in names


def tell(found):
    """Notify the printers found for the first time. One that already has a queue is told about
    only when cups-browsed made it (printing on: "set up, ready to print"); a queue the user made
    is no news."""
    on = False
    try:
        on = cups.service_state()[0] == "on"
    except cups.Unavailable:
        pass
    browsed = cups.units().get("cups-browsed.service", {}).get("active") == "active" if on else False
    q = [p for p in found if queued(p)]
    if not browsed:
        notify.first_time(q)
        found = [p for p in found if p not in q]
    return notify.printers_found(found, on, {notify.key(p) for p in q})


def open_page():
    from nfua_common import restart
    exe = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "run.py")
    try:
        restart.launch([sys.executable, exe, "--printers"], drop_prefixes=("NFUA_DEVICES_",))
    except OSError:
        pass


def main(args):
    if "--once" in args:
        st = avahi.state(timeout=3.0)
        if not st["ok"]:
            print("%s --watch: %s" % (APP, st["why"]), file=sys.stderr)
            return 1
        told = tell(st["printers"])
        for p in told:
            print("told: %s" % p["name"])
        return 0
    lk = open(lock_path(), "a")
    try:
        fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("%s --watch runs already" % APP, file=sys.stderr)
        return 0
    from gi.repository import Gio, GLib
    try:
        avahi.Watcher(lambda p: tell([p]))
    except sysbus.BusRefused as e:
        print("%s --watch: %s" % (APP, e), file=sys.stderr)
        return 1
    if not os.environ.get(notify.ENV):
        try:        # a click on the notification opens the page
            sess = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            sess.signal_subscribe("org.freedesktop.Notifications", "org.freedesktop.Notifications",
                                  "ActionInvoked", "/org/freedesktop/Notifications", None,
                                  Gio.DBusSignalFlags.NONE,
                                  lambda *a: a[5].unpack()[0] in notify.SENT and open_page())
        except Exception:       # noqa: BLE001
            pass
    try:
        GLib.MainLoop().run()
    except KeyboardInterrupt:
        pass
    return 0
