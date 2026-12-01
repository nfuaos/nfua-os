#!/usr/bin/env python3
"""Computer Management (compmgmt.msc) for this desktop.

    nfua-compmgmt [SNAP-IN]          open Computer Management (or bring it to the front) on a
                                     snap-in: taskschd, eventvwr, fsmgmt, lusrmgr, users, groups,
                                     perfmon, devmgmt, diskmgmt, services, wmimgmt, compmgmt
                                     (with or without .msc)
    nfua-compmgmt --list [--json]    the console tree: every node, where it comes from and its
                                     state (embed / window / not_installed / builtin / absent);
                                     read-only, no window
    nfua-compmgmt --status           JSON: running, pid, the node shown, the hosted apps and their
                                     processes, theme fields (also when not running)
    nfua-compmgmt --get KEY | --set KEY=VALUE | --do refresh
    nfua-compmgmt --quit             close the window (and the apps shown in it)

Exit codes: 0 done, 1 refused / not running / nothing matches, 2 usage.
Nothing here changes the system. The snap-ins are the shell's own apps, each in its own process,
each with its own change gate (an automation session stays read-only in every one of them).
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire                                                     # noqa: E402  (finds the library)
from nfua_common import cli, config, instance, paths, scale     # noqa: E402  no Qt here

APP = wire.APP
SOCK = instance.socket_path(APP)


def settings_path():
    return paths.config_dir(wire.FILES, "settings.json")


def ask(message, timeout):
    """Ask the open window: ours, else one started before the update under the old name (it
    keeps its old socket until it is closed). None when no window listens."""
    reply = instance.ask(SOCK, message, timeout=timeout)
    if reply is None:
        for old in wire.old_sockets():
            reply = instance.ask(old, message, timeout=timeout)
            if reply is not None:
                break
    return reply
KEYS = {"theme": cli.Word("follow", ("follow", "dark", "light"),
                          "View > Theme: follow the shell (apps key), or pin Dark / Light"),
        "actions_pane": cli.Bool(True, "View > Customize > Action pane"),
        "console_tree": cli.Bool(True, "View > Customize > Console tree"),
        "toolbar": cli.Bool(True, "View > Customize > Standard toolbar"),
        "statusbar": cli.Bool(True, "View > Customize > Status bar"),
        "refresh": cli.Action("read the shown page again (Refresh)")}


def stopped_state():
    from nfua_common import theme
    st = {"visible": False}
    st.update(theme.status_fields("apps", has_light=True,
                                  setting=config.read(settings_path()).get("theme", "follow")))
    return st


def list_nodes(as_json):
    import snapins
    rows = snapins.listing()
    if as_json:
        print(json.dumps({"nodes": rows}, indent=1))
        return 0
    depth = {}
    for r in rows:
        d = depth[r["id"]] = (depth[r["parent"]] + 1) if r["parent"] else 0
        extra = ""
        if r["kind"] == "hosted":
            extra = {"embed": "shown inside", "window": "opens its own window (no embedding hook yet)",
                     "not_installed": "greyed: not installed", "missing": "greyed: not found"}.get(r["state"], r["state"])
        elif r["kind"] == "absent":
            extra = "greyed: not available on this PC"
        elif r["kind"] == "users" and r["state"] == "embed":
            extra = "shown inside (User Accounts)"
        elif r["kind"] == "shares":
            extra = "built in, read-only" if r["state"] == "builtin" else "greyed: folder sharing isn't installed"
        elif r["kind"] in ("users", "perf"):
            extra = "built in" + (", read-only" if r["kind"] == "users" else "")
        print("%s%-*s %s" % ("  " * d, 34 - 2 * d, snapins.BY_ID[r["id"]]["name"], extra))
    return 0


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] != ["--list"]:
        wire.migrate()               # once: the old settings folder is copied to the new place
    if args[:1] and args[0] in cli.HOOKS:
        return cli.run_hooks(args, APP, KEYS, SOCK, settings_path(),
                             stopped=stopped_state, strict=True, running=lambda: instance.lock_pid(APP))
    if args[:1] == ["--list"]:
        bad = [a for a in args[1:] if a != "--json"]
        if bad:
            print(APP + ": unknown option %s for --list" % bad[0], file=sys.stderr)
            return 2
        return list_nodes("--json" in args)
    if args[:1] == ["--quit"]:
        ask("QUIT", 3)
        return 0
    select = None
    if args:
        if args[0].startswith("-") or len(args) > 1:
            print(APP + ": unknown argument %s (see --help)" % args[0], file=sys.stderr)
            return 2
        import snapins
        if snapins.resolve(args[0]) is None:
            print(APP + ": no snap-in called %s (see --list)" % args[0], file=sys.stderr)
            return 2
        select = args[0]
    reply = ask(("SELECT\t" + select) if select else "SHOW", 5)
    if reply:
        if reply.startswith("ERR"):
            print(APP + ": %s" % reply[4:], file=sys.stderr)
            return 1
        return 0
    if reply == "":
        print(APP + ": the open Computer Management does not answer", file=sys.stderr)
        return 1
    scale.qt_scaling_off(APP)        # model B: we draw 1:1 in device pixels; hosted apps get the session's own
    sys.argv[0] = APP
    import app
    return app.main(select)


if __name__ == "__main__":
    sys.exit(main())
