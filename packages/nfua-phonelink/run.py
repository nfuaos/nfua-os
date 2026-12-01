#!/usr/bin/env python3
"""nfua-phonelink: Phone Link.

    nfua-phonelink                          the window (a second start shows the open one)
    nfua-phonelink --settings | --device ID the window on its Settings page / on a device
    nfua-phonelink --reply DEVICE --reply-id ID [--app A] [--title T] [--text X]   the reply box
    nfua-phonelink --start                  start the daemon (as a user unit) unless it runs; with no
                                            paired phone it exits 0 at once (the window starts the
                                            daemon on demand for the first pairing)
    nfua-phonelink --restart                quit the daemon and start it again (deploying; also from an
                                            automation session: it changes no data, the new copy gets the
                                            desktop session's environment)
    nfua-phonelink --daemon                 the resident part (network, features, D-Bus API)
    nfua-phonelink --status [--json]        this PC, paired devices (asks the daemon when it runs)
    nfua-phonelink --list --json            paired devices as JSON
    nfua-phonelink --send FILE... [--to ID] send files to the phone (the only connected one, or ID)
    nfua-phonelink --ring [ID]              make the phone ring
    nfua-phonelink --refresh                look for phones again
    nfua-phonelink --connect ADDRESS        tell the phone at ADDRESS (local network) that this PC is
                                            here, now and at every look (when the network hides it)
    nfua-phonelink --version

--status and --list never open the network and never create files: safe from anywhere, an automation
session included. Everything that sends something is refused from an automation session.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_phonelink import wire   # noqa: E402,F401
from nfua_phonelink import APP, COMMAND, DISPLAY_NAME, VERSION, safety   # noqa: E402


def store_folder():
    from nfua_common import paths
    return paths.config_dir(APP)


def read_store():
    from nfua_phonelink.proto import store
    s = store.Store(store_folder())
    if not os.path.isdir(s.folder) or not s.load(create=False):
        return None
    return s


def devices(s):
    if s is None:
        return []
    return [{"id": dev_id, "name": d["name"], "type": d["type"], "paired": True, "protocol": d["protocol"],
             "address": d["address"], "paired_since": d["paired"]} for dev_id, d in sorted(s.devices.items())]


# ---------------------------------------------------------------- the running daemon
class NoDaemon(Exception):
    pass


def call(method, args=None, sig=None, timeout=10000):
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib
    from nfua_phonelink.dbus_api import IFACE, NAME, PATH
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        owner = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                              "NameHasOwner", GLib.Variant("(s)", (NAME,)), GLib.VariantType("(b)"),
                              Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]
    except GLib.Error as e:
        raise NoDaemon(e.message)
    if not owner:
        raise NoDaemon("not running")
    params = GLib.Variant(sig, tuple(args)) if sig else None
    try:
        return bus.call_sync(NAME, PATH, IFACE, method, params, None, Gio.DBusCallFlags.NONE, timeout, None).unpack()
    except GLib.Error as e:
        msg = Gio.DBusError.get_remote_error(e) or ""
        raise RuntimeError("%s: %s" % (msg.rsplit(".", 1)[-1] or "error", Gio.DBusError.strip_remote_error(e) or
                                       e.message))


def daemon_pid():
    """The pid of the process that owns Phone Link's bus name, or None (no owner, no answer)."""
    try:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib
        from nfua_phonelink.dbus_api import NAME
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        pid = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                            "GetConnectionUnixProcessID", GLib.Variant("(s)", (NAME,)), GLib.VariantType("(u)"),
                            Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]
        return int(pid) or None
    except Exception:                       # noqa: a pid is extra information, never an error
        return None


def status():
    """--status data. `running` + `pid` follow the nfua_common.cli convention (exit 0 either way):
    running true + the daemon's pid when the daemon answered, running false + pid null when it does
    not run (then the paired phones come from the files, read-only)."""
    try:
        st = json.loads(call("Status")[0])
        st["daemon"] = True
        st.setdefault("running", True)
        st["pid"] = daemon_pid()
        st["read_only"] = safety.gate() is not None
        return st
    except NoDaemon:
        pass
    from nfua_phonelink.proto import certs
    s = read_store()
    ident = None
    if s is not None and s.cert is not None:
        ident = {"id": s.device_id, "name": s.name, "fingerprint": certs.fingerprint(s.cert)}
    return {"app": COMMAND, "name": DISPLAY_NAME, "version": VERSION, "running": False, "pid": None,
            "identity": ident, "daemon": False,
            "devices": devices(s), "notes": s.notes if s else [], "read_only": safety.gate() is not None,
            "folder": store_folder()}


def paired_count(folder=None):
    """How many phones devices.json lists as paired: no files written, nothing renamed, no network
    (the store's own load moves a broken file aside; this only looks). None = the file is there but
    unreadable (the daemon then reports and sets it aside)."""
    path = os.path.join(folder or store_folder(), "devices.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return 0
    except (OSError, ValueError):
        return None
    devs = data.get("devices") if isinstance(data, dict) else None
    return len([d for d in devs.values() if isinstance(d, dict)]) if isinstance(devs, dict) else 0


def start_daemon():
    """Start the daemon as the user unit nfua-phonelink unless it runs (refused from an automation session).
    With no paired phone (devices.json missing or empty) nothing starts and the exit is 0 at once:
    the sign-in autostart costs nothing on a PC without a phone; opening the window starts the
    daemon on demand for the first pairing (ui.window.Main start_on_open)."""
    if paired_count() == 0:
        print("%s: no paired phone, nothing to start (opening %s starts it for pairing)" % (COMMAND, DISPLAY_NAME))
        return 0
    why = safety.gate()
    if why:
        sys.stderr.write("nfua-phonelink: %s\n" % why)
        return 1
    try:
        call("Status")
        return 0
    except NoDaemon:
        pass
    from nfua_common import restart
    restart.start_unit([sys.executable, os.path.join(HERE, "run.py"), "--daemon"], "nfua-phonelink",
                       restart_on_failure=True, description=DISPLAY_NAME)
    return 0


def daemon_pid():
    """The pid that owns the daemon's bus name, when it is a Phone Link daemon (else None)."""
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib
    from nfua_phonelink.dbus_api import NAME
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        pid = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                            "GetConnectionUnixProcessID", GLib.Variant("(s)", (NAME,)), GLib.VariantType("(u)"),
                            Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            argv = [a.decode(errors="replace") for a in f.read().split(b"\0") if a]
    except (GLib.Error, OSError):
        return None
    ours = "--daemon" in argv and any(a.endswith("/run.py") and "phonelink" in a for a in argv)
    return pid if ours else None


def restart_daemon():
    import signal
    from nfua_common import restart

    def quit_old():
        pid = daemon_pid()
        if pid:
            os.kill(pid, signal.SIGTERM)

    def alive():
        try:
            call("Status", timeout=2000)
            return True
        except (NoDaemon, RuntimeError):
            return False
    ok, detail = restart.restart([sys.executable, os.path.join(HERE, "run.py"), "--daemon"], "nfua-phonelink",
                                 quit=quit_old, alive=alive, restart_on_failure=True, description=DISPLAY_NAME)
    print(detail)
    return 0 if ok else 1


def pick_device(want):
    devs = json.loads(call("Devices")[0])
    up = [d for d in devs if d.get("paired") and d.get("reachable")]
    if want:
        hit = [d for d in devs if d["id"] == want or d.get("name") == want]
        if not hit:
            raise RuntimeError("no device %r" % want)
        return hit[0]["id"]
    if len(up) != 1:
        raise RuntimeError("no connected phone" if not up else "several phones are connected: name one with --to")
    return up[0]["id"]


def main(argv):
    args = argv[1:]
    as_json = "--json" in args
    args = [a for a in args if a != "--json"]
    if args == ["--version"]:
        print("%s %s" % (COMMAND, VERSION))
        return 0
    if args == ["--daemon"]:
        from nfua_phonelink import daemon
        return daemon.main()
    if not args or args == ["--settings"] or (len(args) == 2 and args[0] == "--device"):
        from nfua_common import scale
        scale.qt_scaling_off(COMMAND)
        from nfua_phonelink.ui import app
        return app.main(page="settings" if args == ["--settings"] else None,
                        device=args[1] if len(args) == 2 else None)
    if args and args[0] == "--reply":
        opts = dict(zip(args[::2], args[1::2]))
        if len(args) % 2 or not opts.get("--reply") or not opts.get("--reply-id"):
            sys.stderr.write(__doc__)
            return 2
        from nfua_common import scale
        scale.qt_scaling_off(COMMAND)
        from nfua_phonelink.ui import app
        return app.reply(opts["--reply"], opts["--reply-id"], opts.get("--app", ""), opts.get("--title", ""),
                         opts.get("--text", ""))
    if args == ["--start"]:
        return start_daemon()
    if args == ["--restart"]:
        return restart_daemon()
    if args == ["--list"]:
        out = devices(read_store())
        if as_json:
            print(json.dumps({"devices": out}, ensure_ascii=False, indent=1))
        else:
            for d in out:
                print("%s  %s  (%s)" % (d["id"], d["name"], d["type"]))
            if not out:
                print("No paired devices.")
        return 0
    if args == ["--status"]:
        st = status()
        if as_json:
            print(json.dumps(st, ensure_ascii=False, indent=1, default=str))
        else:
            ident = st.get("identity") or ({"id": st["id"], "name": st["name"]} if st.get("daemon") else None)
            print("%s %s (%s)" % (DISPLAY_NAME, VERSION, "running" if st.get("daemon") else "not running"))
            print("This PC: %s" % ("not set up yet" if not ident else "%s (%s)" % (ident["name"], ident["id"])))
            for d in st.get("devices", []):
                print("  %s  %s%s" % (d["name"], "paired" if d.get("paired") else "not paired",
                                     ", connected" if d.get("reachable") else ""))
            if st["read_only"]:
                print("Read-only here: %s" % safety.gate())
        return 0
    try:
        if args and args[0] == "--send":
            to = None
            files = args[1:]
            if "--to" in files:
                i = files.index("--to")
                to = files[i + 1] if i + 1 < len(files) else None
                files = files[:i] + files[i + 2:]
            if not files:
                raise ValueError("no files")
            n = call("SendFiles", [pick_device(to), [os.path.abspath(f) for f in files]], "(sas)")[0]
            print("Sending %d file(s)." % n)
            return 0
        if args and args[0] == "--ring" and len(args) <= 2:
            call("Ring", [pick_device(args[1] if len(args) == 2 else None)], "(s)")
            return 0
        if args == ["--refresh"]:
            call("Refresh")
            return 0
        if len(args) == 2 and args[0] == "--connect":
            call("AddAddress", [args[1]], "(s)")
            print("Told %s that this PC is here." % args[1])
            return 0
    except NoDaemon as e:
        sys.stderr.write("nfua-phonelink: %s is not running (%s)\n" % (DISPLAY_NAME, e))
        return 1
    except (RuntimeError, ValueError) as e:
        sys.stderr.write("nfua-phonelink: %s\n" % e)
        return 1
    sys.stderr.write(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
