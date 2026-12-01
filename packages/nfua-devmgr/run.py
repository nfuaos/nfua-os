#!/usr/bin/env python3
"""Device Manager.

    nfua-devmgr                    open Device Manager, or bring the open window to the front
    nfua-devmgr --device X         open the Properties of device X (a sysfs path such as
                                   /sys/devices/pci0000:00/0000:00:01.0/0000:01:00.0, or a name
                                   or part of one) in the open window or a new one
    nfua-devmgr --view V           open (or switch the open window) to view V: type, connection,
                                   resources or drivers
    nfua-devmgr --list [--hidden]  print the device tree by type (no window; read-only)
    nfua-devmgr --drivers [--json] the display adapter's driver, the drivers the distribution
                                   offers, the one used before, variable refresh, module builds
    nfua-devmgr --drivers --firmware [--json]
                                   firmware versions and waiting updates (fwupd)
    nfua-devmgr --drivers --plan PACKAGE|rollback [--device ID] [--json]
                                   what a driver change would do, with its recovery note (dry run)
    nfua-devmgr --drivers --plan-firmware FWUPD-ID [--json]
                                   what a firmware update would do (dry run)
    nfua-devmgr --drivers --check [--json]
                                   can App Installer and nfua-restore do their part of a change
    nfua-devmgr --status           JSON: running or not, pid, device / category / problem
                                   counts (read-only, also when not running)
    nfua-devmgr --do rescan        Scan for hardware changes in the running window
    nfua-devmgr --quit             close the open window
    nfua-devmgr --embed-into SLOT --embed-top TOP
                                   (Computer Management) shown inside its window

Not resident: the window lives while it is open. Changes, never from an automation session: Enable /
Disable device through the root helper (install.py --helper) and polkit; a driver change through
App Installer (packages) after a restore point and a recovery note; a firmware update through fwupd.
Every --drivers form only reads and is allowed from an automation session.
"""

import json
import os
import pwd
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: E402  (finds the library)
from nfua_common import cli, embed, instance, scale   # standard library only: no Qt here

APP = wire.APP
SOCK = instance.socket_path(APP)
KEYS = {"rescan": cli.Action("read the hardware again (Scan for hardware changes)")}


def stopped_state():
    import hw
    from nfua_common import theme
    st = {"visible": False}
    st.update(theme.status_fields("apps", has_light=True))
    try:
        st.update(hw.scan(counts_only=True).counts())
    except Exception as e:                 # a status must answer, whatever the hardware says
        st["error"] = repr(e)
    return st


def drivers_cli(args):
    import drivers
    import drvjob
    as_json = "--json" in args
    rest = [a for a in args[1:] if a != "--json"]

    def out(obj, lines):
        if as_json:
            print(json.dumps(obj, indent=1, ensure_ascii=False, default=str))
        else:
            print("\n".join(lines))
    if not rest:
        st = drivers.state()
        out(st, drivers.summary_lines(st))
        return 0
    if rest[0] == "--firmware":
        fw = drivers.firmware()
        lines = ["%s%s: %s%s%s" % (x["name"], (" (" + x["vendor"] + ")") if x["vendor"] else "", x["version"] or "?",
                                   ("  -> update %s" % x["updates"][0]["version"]) if x["updates"] else "",
                                   "  [boot signature list]" if x["risk"] == "boot-keys" else "")
                 for x in fw["devices"]] + ([fw["error"]] if fw["error"] else [])
        out(fw, lines)
        return 0
    if rest[0] == "--check":
        res = {"installer": drvjob.installer(), "restore": drvjob.restore(), "gate": drvjob.gate()}
        res["hold"] = drvjob.hold_reason(res["installer"], res["restore"])
        out(res, ["App Installer: %s" % ("ready" if res["installer"]["jobs"] else res["installer"]["why"]),
                  "Restore points: %s" % ("ready" if res["restore"]["enabled"] else res["restore"]["why"]),
                  "Driver changes: %s" % (res["hold"] or "can be made"),
                  "This session: %s" % (res["gate"] or "may ask for changes")])
        return 0
    if rest[0] == "--plan" and len(rest) >= 2:
        st = drivers.state()
        dev = None
        if "--device" in rest:
            i = rest.index("--device")
            dev = rest[i + 1] if i + 1 < len(rest) else None
            dev = dev[4:] if dev and dev.startswith("/sys/") else dev
        if dev is None:
            dev = st["display"]["id"] if st.get("display") else None
        if dev is None:
            print("nfua-devmgr: no display adapter with a driver list; name one with --device", file=sys.stderr)
            return 1
        plan = drivers.plan_rollback(st, dev) if rest[1] == "rollback" else drivers.plan_switch(st, dev, rest[1])
        plan["gate"] = drvjob.gate()
        lines = ["%s: %s -> %s" % (plan["device"], plan["from_label"], plan["to_label"])]
        if plan["refused"]:
            lines.append("Refused: " + plan["refused"])
        lines += ["Install: " + (", ".join(plan["install"]) or "-"), "Remove: " + (", ".join(plan["remove"]) or "-")]
        lines += list(plan.get("system_actions") or ())
        lines += ["! " + r for r in plan["red"]] + ["", plan["recovery"]]
        out(plan, lines)
        return 1 if plan["refused"] else 0
    if rest[0] == "--plan-firmware" and len(rest) >= 2:
        plan = drivers.plan_firmware(drivers.firmware(), rest[1])
        plan["gate"] = drvjob.gate()
        lines = ["%s: %s -> %s" % (plan["device"], plan.get("from"), plan.get("to"))]
        lines += (["Refused: " + plan["refused"]] if plan["refused"] else []) + ["! " + r for r in plan["red"]]
        out(plan, lines)
        return 1 if plan["refused"] else 0
    print("nfua-devmgr: --drivers takes --firmware, --check, --plan PACKAGE|rollback or --plan-firmware ID",
          file=sys.stderr)
    return 2


def main():
    try:
        spec = embed.parse(sys.argv)           # Computer Management: --embed-into SLOT --embed-top TOP
    except ValueError as e:
        print("nfua-devmgr: %s" % e, file=sys.stderr)
        return 2
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] and args[0] in cli.HOOKS:
        return cli.run_hooks(args, APP, KEYS, SOCK, None, stopped=stopped_state, strict=True)
    if args[:1] == ["--list"]:
        import hw
        s = hw.scan()
        hidden = "--hidden" in args
        cats = s.categories(hidden)
        print(s.host)
        for k in sorted(cats, key=lambda k: hw.CATEGORIES.get(k, k).lower()):
            print("  " + hw.CATEGORIES.get(k, k))
            for d in cats[k]:
                print("    %s%s" % ("(!) " if d.problem else "", d.name))
        return 0
    if args[:1] == ["--drivers"]:
        return drivers_cli(args)
    if args[:1] == ["--quit"]:
        instance.ask(SOCK, "QUIT", timeout=3)
        return 0
    device = None
    view = None
    if args[:1] == ["--view"]:
        if len(args) < 2 or args[1] not in ("type", "connection", "resources", "drivers"):
            print("nfua-devmgr: --view takes type, connection, resources or drivers", file=sys.stderr)
            return 2
        view = args[1]
    elif args[:1] == ["--device"]:
        if len(args) < 2:
            print("nfua-devmgr: --device needs a sysfs path or a device name", file=sys.stderr)
            return 2
        device = " ".join(args[1:])
    elif args:
        print("nfua-devmgr: unknown argument %s (see --help)" % args[0], file=sys.stderr)
        return 2
    line = ("DEVICE\t" + device) if device else ("VIEW\t" + view) if view else "SHOW"
    reply = None if spec else instance.ask(SOCK, line, timeout=5)
    if reply:
        if reply.startswith("ERR"):
            print("nfua-devmgr: %s" % reply[4:], file=sys.stderr)
            return 1
        return 0
    if reply == "":
        print("nfua-devmgr: the open Device Manager does not answer", file=sys.stderr)
        return 1
    # Qt's own 2x scaling off: text 1:1 in device pixels (hard pixels); the window scales its
    # own sizes by the session's factor (NFUA_DEVMGR_SCALE).
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    import app
    return app.main(device, embed=spec, view=view)


if __name__ == "__main__":
    sys.exit(main())
