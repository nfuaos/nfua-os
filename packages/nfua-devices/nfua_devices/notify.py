"""The "Printer ready: NAME" notification, once per printer (the first time it is found).

Which printers were already told about: `~/.config/nfua/<app>/printers-seen.json` (by UUID,
else by name), written under a lock so the window and the `--watch` mode never tell twice.

Sent to the desktop's notification server (org.freedesktop.Notifications on the session bus).
Stand-in (tests): $NFUA_DEVICES_NOTIFY_LOG = a file; each notification is a JSON line there.
Inside a test harness without it nothing is sent."""

import fcntl
import json
import os

from nfua_common import config

from nfua_devices import APP, TITLE, gate

ENV = "NFUA_DEVICES_NOTIFY_LOG"
SENT = set()        # ids of the notifications this process showed (their click opens the page)
ICON = APP          # the app's own icon (install.py puts it in hicolor)


def seen_file():
    return os.path.join(os.path.dirname(config.path(APP, "state.json")), "printers-seen.json")


def key(p):
    return (p.get("uuid") or p.get("name", "")).lower()


def first_time(printers):
    """The printers in `printers` never told about before; marks them as told."""
    path = seen_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    new = []
    with open(path + ".lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            with open(path, encoding="utf-8") as f:
                seen = json.load(f)
            if not isinstance(seen, dict):
                seen = {}
        except (OSError, ValueError):
            seen = {}
        for p in printers:
            k = key(p)
            if k and k not in seen:
                seen[k] = p.get("name", "")
                new.append(p)
        if new:
            config.atomic_write(path, seen)
    return new


def body(p, printing_on, has_queue):
    where = "on USB" if p.get("usb") else "on the network"
    if has_queue:
        return "Found %s and set up: it is ready to print." % where
    if printing_on:
        return "Found %s. Open %s to add it with one click." % (where, TITLE)
    return "Found %s. Open %s and turn on printing to use it." % (where, TITLE)


def send(summary, text, open_cmd=None):
    """Show one notification; returns its id (0 when nothing could be sent)."""
    log = os.environ.get(ENV)
    if log:
        with open(log, "a") as f:
            f.write(json.dumps({"summary": summary, "body": text, "app": TITLE}) + "\n")
        return 1
    if gate.in_harness():
        return 0
    try:
        from gi.repository import Gio, GLib
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        actions = ["default", "Open"] if open_cmd else []
        v = bus.call_sync("org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                          "org.freedesktop.Notifications", "Notify",
                          GLib.Variant("(susssasa{sv}i)", (TITLE, 0, ICON, summary, text, actions,
                                                           {"desktop-entry": GLib.Variant("s", APP)}, -1)),
                          GLib.VariantType("(u)"), Gio.DBusCallFlags.NONE, 3000, None)
        nid = v.unpack()[0]
        SENT.add(nid)
        return nid
    except Exception:       # noqa: BLE001  (no notification server: nothing to show)
        return 0


def printers_found(found, printing_on, queued_ids=()):
    """Tell about each printer in `found` seen for the first time. Returns what was told."""
    new = first_time(found)
    for p in new:
        send("Printer ready: %s" % p["name"], body(p, printing_on, key(p) in queued_ids), open_cmd=True)
    return new
