#!/usr/bin/env python3
"""NFUA OS Polkit Authentication Agent (`nfua-polkit-agent`).

    nfua-polkit-agent --daemon                 run resident user-space authentication agent
    nfua-polkit-agent --demo [--destructive]   show read-only UI preview dialog
    nfua-polkit-agent --preview [--destructive]
                                               alias for --demo
    nfua-polkit-agent --status [--json]        print daemon status JSON
    nfua-polkit-agent --quit                   stop the running agent daemon
    nfua-polkit-agent --version | --help
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_polkit_agent import wire  # noqa: E402,F401
from nfua_polkit_agent import APP, OBJECT_PATH, VERSION  # noqa: E402
from nfua_common import instance, theme  # noqa: E402

SOCK = instance.socket_path(APP)


def _stopped_status():
    st = {
        "running": False,
        "registered": False,
        "visible": False,
        "pending_count": 0,
        "active_action": None,
        "object_path": OBJECT_PATH,
        "tray_icon": False,
    }
    st.update(theme.status_fields("apps", has_light=True))
    return st


def _cmd_status():
    reply = instance.ask(SOCK, "STATUS", timeout=2.0)
    if reply:
        try:
            data = json.loads(reply)
            print(json.dumps(data, indent=1, ensure_ascii=False))
            return 0
        except ValueError:
            pass
    data = _stopped_status()
    if reply == "":
        data["note"] = "agent socket present but did not answer"
    print(json.dumps(data, indent=1, ensure_ascii=False))
    return 0


def _unknown(args, allowed):
    for a in args:
        if a not in allowed:
            return a
    return None


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] == ["--version"]:
        print("%s %s" % (APP, VERSION))
        return 0
    if "--status" in args:
        bad = _unknown(args, ("--status", "--json"))
        if bad:
            print("%s: unknown argument %s" % (APP, bad), file=sys.stderr)
            return 2
        return _cmd_status()
    if "--quit" in args:
        bad = _unknown(args, ("--quit",))
        if bad:
            print("%s: unknown argument %s" % (APP, bad), file=sys.stderr)
            return 2
        instance.ask(SOCK, "QUIT", timeout=3.0)
        return 0
    if "--demo" in args or "--preview" in args:
        bad = _unknown(args, ("--demo", "--preview", "--destructive", "--amber", "--light", "--dark"))
        if bad:
            print("%s: unknown argument %s" % (APP, bad), file=sys.stderr)
            return 2
        destructive = "--destructive" in args or "--amber" in args
        pin = "light" if "--light" in args else ("dark" if "--dark" in args else None)
        from nfua_polkit_agent.ui import app
        return app.run_demo(destructive=destructive, mode_pin=pin)

    bad = _unknown(args, ("--daemon",))
    if bad:
        print("%s: unknown argument %s (see --help)" % (APP, bad), file=sys.stderr)
        return 2

    from nfua_polkit_agent.ui import app
    return app.run_daemon()


if __name__ == "__main__":
    sys.exit(main())
