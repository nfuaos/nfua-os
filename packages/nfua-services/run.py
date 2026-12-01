#!/usr/bin/env python3
"""Services for this desktop (the Run box alias services.msc opens it).

    nfua-services                   open Services, or bring the open window to the front
    nfua-services --select SERVICE  open it on a service (unit name, with or without .service,
                                    or its display name)
    nfua-services --list [--json] [--system | --user]
                                    every service with Name, Description, Status, Startup Type,
                                    Log On As, protection and allowed actions (read-only)
    nfua-services --status          JSON: running, pid, visible, counts, theme fields
    nfua-services --get KEY | --set KEY=VALUE | --do refresh
    nfua-services --quit            close the open window

Exit codes: 0 done, 1 refused / nothing matches / not readable, 2 usage.
Read-only from the command line: a service is started, stopped, paused or changed only when the
user clicks in the window; every change is written to ~/.local/share/nfua/services/changes.log.
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (finds the library)
from nfua_common import cli, config, embed, instance, paths, scale   # no Qt here

APP = wire.APP
SETTINGS = paths.config_dir(wire.FILES, "settings.json")
SOCK = instance.socket_path(APP)
KEYS = {"theme": cli.Word("follow", ("follow", "dark", "light"),
                          "View > Theme: follow the shell (apps key), or pin Dark / Light"),
        "actions_pane": cli.Bool(True, "View > Action Pane: the Actions pane on the right"),
        "view": cli.Word("extended", ("extended", "standard"), "the Extended / Standard tab under the list"),
        "refresh": cli.Action("read every service again (Refresh)")}


def stopped_state():
    from nfua_common import theme
    st = {"visible": False}
    st.update(theme.status_fields("apps", has_light=True,
                                  setting=config.read(SETTINGS).get("theme", "follow")))
    return st


def list_services(args):
    import model
    scopes = [s for s in ("system", "user") if "--" + s in args] or ["system", "user"]
    sc = model.scan()
    services = [s for s in sc.services if s.scope in scopes]
    errors = {k: v for k, v in sc.errors.items() if k in scopes}
    if "--json" in args:
        print(json.dumps({"counts": sc.counts(), "errors": errors, "took": round(sc.took, 3),
                          "services": [s.as_json() for s in services]}, indent=1))
    else:
        for scope in scopes:
            print("Services (Local)" if scope == "system" else "Services (User: %s)" % model.me())
            for s in [x for x in services if x.scope == scope]:
                print("  %-44s %-8s %-26s %-18s %s%s" % (s.display[:44], s.status, s.startup, s.logon[:18], s.name,
                                                         ("  [warning]" if s.protected else "") +
                                                         ("  [blocked: %s]" % ",".join(sorted(s.blocks)) if s.blocks else "")))
        for k, v in errors.items():
            print("error (%s): %s" % (k, v), file=sys.stderr)
    return 1 if len(errors) == len(scopes) else 0


def main():
    try:
        emb = embed.parse(sys.argv)           # Computer Management: --embed-into SLOT --embed-top TOP
    except ValueError as e:
        print(APP + ": %s" % e, file=sys.stderr)
        return 2
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] and args[0] in cli.HOOKS:
        wire.migrate()                    # once, before the first settings write in the new folder
        return cli.run_hooks(args, APP, KEYS, SOCK, SETTINGS,
                             stopped=stopped_state, strict=True, running=lambda: instance.lock_pid(APP))
    if args[:1] == ["--list"]:
        bad = [a for a in args[1:] if a not in ("--json", "--system", "--user")]
        if bad:
            print(APP + ": unknown option %s for --list" % bad[0], file=sys.stderr)
            return 2
        return list_services(args[1:])
    if args[:1] == ["--quit"]:
        instance.ask(SOCK, "QUIT", timeout=3)
        return 0
    select = None
    if args[:1] == ["--select"]:
        if len(args) < 2:
            print(APP + ": --select needs a service name", file=sys.stderr)
            return 2
        select = " ".join(args[1:])
    elif args:
        print(APP + ": unknown argument %s (see --help)" % args[0], file=sys.stderr)
        return 2
    reply = None if emb else instance.ask(SOCK, ("SELECT\t" + select) if select else "SHOW", timeout=5)
    if reply:
        if reply.startswith("ERR"):
            print(APP + ": %s" % reply[4:], file=sys.stderr)
            return 1
        return 0
    if reply == "":
        print(APP + ": the open Services window does not answer", file=sys.stderr)
        return 1
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    import app
    return app.main(select=select, embed=emb)


if __name__ == "__main__":
    sys.exit(main())
