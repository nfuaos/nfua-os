#!/usr/bin/env python3
"""Devices and Printers (NFUA OS): one picture per device, grouped into Devices, Printers and
Unspecified, with Add a device (Bluetooth), Add a printer, See what's printing, Eject, Remove
device, Set as default printer, Properties and Troubleshoot.

    nfua-devices                     open the page (a second start brings the open window up)
    nfua-devices --printers          open it at the Printers group
    nfua-devices --list [--json]     every tile without a window (read-only)
    nfua-devices --plan ACTION TILE [ARG]   (printing-on / printing-off: any TILE, e.g. -)
                                     what an action would do (dry run; also says whether this
                                     process may change anything)
    nfua-devices --watch             stay running: "Printer ready: NAME" the first time a printer
                                     is announced on the network or by ipp-usb (autostarted)
    nfua-devices --status            JSON: running, pid, visible, counts, theme
    nfua-devices --do refresh        read everything again in the open window
    nfua-devices --quit              close the open window

Changes happen only by the user's click in the window, each through its owner's D-Bus API or
command (BlueZ, udisks2, CUPS, systemd: Turn on / off printing) with polkit asking for a
password where needed. Started
from an agent session every change is refused (agent-session variable check)."""

import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_devices import wire  # noqa: E402,F401  (puts the library on sys.path)
from nfua_devices import APP  # noqa: E402
from nfua_common import cli, instance, theme  # noqa: E402

SOCK = instance.socket_path(APP)
KEYS = {"refresh": cli.Action("read every device again")}
ACTIONS = ("eject", "remove", "set-default", "delete-printer", "add-printer", "add-found", "test-page",
           "cancel-job", "printing-on", "printing-off", "start-print-service", "import", "open-device",
           "pair", "connect", "disconnect")
NO_TILE = ("start-print-service", "printing-on", "printing-off", "add-printer", "pair")


def stopped_state():
    st = {"visible": False}
    st.update(theme.status_fields("apps", has_light=True))
    return st


def plan(args):
    from nfua_devices import actions, model
    if len(args) < 2:
        print("%s: --plan ACTION TILE [ARG]  (actions: %s)" % (APP, ", ".join(ACTIONS)), file=sys.stderr)
        return 2
    action, target, extra = args[0], args[1], (args[2] if len(args) > 2 else "")
    page = model.Page()
    tile = page.find(target) if action not in NO_TILE else None
    res = actions.plan(action, tile, extra, page)
    print(json.dumps(res, indent=1, ensure_ascii=False))
    return 0 if res.get("possible") else 1


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] and args[0] in cli.HOOKS:
        return cli.run_hooks(args, APP, KEYS, SOCK, None, stopped=stopped_state, strict=True,
                             running=lambda: instance.lock_pid(APP))
    if args[:1] == ["--list"]:
        from nfua_devices import model
        page = model.Page()
        if "--json" in args:
            print(json.dumps(page.as_json(), indent=1, ensure_ascii=False))
        else:
            print(page.text())
        return 0
    if args[:1] == ["--plan"]:
        return plan(args[1:])
    if args[:1] == ["--watch"]:
        from nfua_devices import watch
        return watch.main(args[1:])
    if args[:1] == ["--quit"]:
        instance.ask(SOCK, "QUIT", timeout=3)
        return 0
    for a in args:
        if a not in ("--printers",):
            print("%s: unknown argument %s (see --help)" % (APP, a), file=sys.stderr)
            return 2
    where = "printers" if "--printers" in args else ""
    reply = instance.ask(SOCK, "SHOW\t" + where, timeout=5)
    if reply:
        return 0
    if reply == "":
        print("%s: the open window does not answer" % APP, file=sys.stderr)
        return 1
    from nfua_common import scale
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    from nfua_devices import app
    return app.main(where)


if __name__ == "__main__":
    sys.exit(main())
