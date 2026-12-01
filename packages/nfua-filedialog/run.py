#!/usr/bin/env python3
"""The file dialog (Open / Save As / Select Folder) as this desktop's file chooser.

    run.py --serve              the portal backend (D-Bus activation starts it; not by hand)
    run.py --status             JSON: running, pid, open dialogs, settings (also when not running)
    run.py --get KEY | --set KEY VALUE        idle_minutes, view, save_collapsed
    run.py --quit               the running backend cancels its dialogs and quits
    run.py --try open|save|folder|multi       ask the portal for a dialog, print the answer
                                (a by-hand check for the user; refused from an automation session)
No Qt is loaded here unless the backend itself starts."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import fdwire                                   # noqa: E402  (library path)
fdwire.setup()
from fdwire import APP                           # noqa: E402
from nfua_common import automation, cli          # noqa: E402

KEYS = fdwire.keys()
USAGE = __doc__


def try_dialog(kind):
    if automation.in_environ() and not os.environ.get("NFUA_FILEDIALOG_TRY_OK"):
        print("%s: --try opens a dialog on the screen; not from an %s" % (APP, automation.label()),
              file=sys.stderr)
        return cli.REFUSED
    import dbus
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib
    DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()
    loop, out = GLib.MainLoop(), {}
    token = "fdtry%d" % os.getpid()
    handle = "/org/freedesktop/portal/desktop/request/%s/%s" % (bus.get_unique_name()[1:].replace(".", "_"), token)

    def response(code, results):
        out["code"] = int(code)
        out["results"] = {str(k): (list(map(str, v)) if k == "uris" else str(v)) for k, v in results.items()}
        loop.quit()
    bus.add_signal_receiver(response, "Response", "org.freedesktop.portal.Request", path=handle)
    fc = dbus.Interface(bus.get_object("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop"),
                        "org.freedesktop.portal.FileChooser")
    opts = {"handle_token": token}
    if kind == "folder":
        opts["directory"] = True
    if kind == "multi":
        opts["multiple"] = True
    if kind == "save":
        opts["current_name"] = "New Text Document.txt"
        opts["filters"] = dbus.Array([dbus.Struct(("Text Documents", dbus.Array(
            [dbus.Struct((dbus.UInt32(0), "*.txt"), signature="us")], signature="(us)")), signature="sa(us)"),
            dbus.Struct(("All Files", dbus.Array([dbus.Struct((dbus.UInt32(0), "*"), signature="us")],
                                                 signature="(us)")), signature="sa(us)")], signature="(sa(us))")
    title = {"open": "Open", "multi": "Open", "save": "Save As", "folder": "Select Folder"}[kind]
    (fc.SaveFile if kind == "save" else fc.OpenFile)("", title, dbus.Dictionary(opts, signature="sv"))
    loop.run()
    print(json.dumps(out, indent=1))
    return cli.OK


def send(line, timeout=2.5):
    """The hooks' transport: the backend's command socket."""
    from nfua_common import instance
    for p in fdwire.socket_paths():
        r = instance.ask(p, line, timeout=timeout)
        if r is not None:
            return r
    return None


def main(args):
    rc = cli.run_hooks(args, APP, KEYS, send, fdwire.config_file(), strict=True,
                       stopped=lambda: {"dialogs": [], "bus_name": fdwire.BUS_NAME})
    if rc is not None:
        return rc
    if args == ["--serve"]:
        import portal
        return portal.main()
    if args == ["--quit"]:
        r = fdwire.ask("QUIT")
        if r is None:
            print(APP + ": not running")
            return cli.OK
        return cli.OK if r.startswith("OK") else cli.REFUSED
    if len(args) == 2 and args[0] == "--try" and args[1] in ("open", "save", "folder", "multi"):
        return try_dialog(args[1])
    print(USAGE, file=sys.stderr)
    return cli.USAGE


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
