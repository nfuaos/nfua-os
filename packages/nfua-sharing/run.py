#!/usr/bin/env python3
"""nfua-sharing: network folder sharing (Samba usershares) for this desktop.

    nfua-sharing --share PATH             Give access to > Specific people... (Network access)
    nfua-sharing --stop PATH              Give access to > Remove access
    nfua-sharing --properties PATH        "<folder> Properties" with the Sharing tab
    nfua-sharing --advanced-sharing PATH  Advanced Sharing for one folder
    nfua-sharing --advanced [shares]      Control Panel: Advanced sharing settings (one window;
                                          "shares" opens its list of shared folders)
    nfua-sharing --password               set your network (Samba) password
    nfua-sharing --list [--json]          shares, Samba / wsdd state, settings (read-only)
    nfua-sharing --check PATH [--json]    may this folder be shared, and why not (read-only)
    nfua-sharing --status | --get KEY | --set KEY=VALUE      the Advanced sharing settings window
    nfua-sharing --quit                   close the Advanced sharing settings window

Exit codes: 0 done (a dialog: OK / Done), 1 refused / cancelled / nothing to show, 2 usage.
Read-only from the command line: a folder is shared, a share removed or a switch changed only by
the user's click in a window. Opened from an automation session every window is read-only."""

import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import sharenames as N                                       # noqa: E402  (puts the library on sys.path)
N.use_library()
from nfua_common import cli, config, instance, scale          # noqa: E402  (no Qt here)

APP = N.APP
SOCK = instance.socket_path(APP)
OLD_APP = N.old_name()
OLD_SOCK = instance.socket_path(OLD_APP) if OLD_APP else None   # a window of the build before the rename


def live_sock():
    """The socket of the open Advanced sharing settings window: ours, or the old build's while only
    that one runs (side by side for one restart after the rename)."""
    if OLD_APP and instance.lock_pid(APP) is None and instance.lock_pid(OLD_APP) is not None:
        return OLD_SOCK
    return SOCK


def running():
    return instance.lock_pid(APP) or (instance.lock_pid(OLD_APP) if OLD_APP else None)


def settings_path():
    return N.config_file("settings.json")
KEYS = {"theme": cli.Word("follow", ("follow", "dark", "light"),
                          "dark / light: follow the shell (apps key), or pin Dark / Light"),
        "warn_folders": cli.Names([], "folders under home that get the red warning before sharing "
                                      "(top-level names, e.g. Projects)", most=50)}
PATH_WORDS = ("--share", "--stop", "--properties", "--advanced-sharing")


def stopped_state():
    from nfua_common import theme
    st = {"visible": False}
    st.update(theme.status_fields("apps", has_light=True,
                                  setting=config.read(settings_path()).get("theme", "follow")))
    return st


def onoff(b):
    return "on" if b else "off"


def list_state(as_json):
    import shares as S
    st = S.state()
    if as_json:
        print(json.dumps(st, indent=1))
        return 0
    u = st["units"]
    print("Samba (smbd): %s" % ("%s, %s at start-up" % ("running" if u["smbd"]["active"] else "stopped",
                                                      "starts" if u["smbd"]["enabled"] else "doesn't start")
                                if u["smbd"]["installed"] else "not installed"))
    print("Network discovery (wsdd): %s" % (
        ("on" if u["wsdd"]["active"] else "off") if u["wsdd"]["installed"] else "not installed"))
    print("Password protected sharing: %s (usershare allow guests = %s, map to guest = %s)" % (
        onoff(st["password_protected"]), "no" if st["password_protected"] else "yes", st["map_to_guest"]))
    print("User shares: %s (%s)" % (st["usershares"], st["usershare_dir"]))
    print("System part: %s; settings file included in smb.conf: %s" % (
        "installed" if st["service_installed"] else "not installed", "yes" if st["include"] else "no"))
    print("This PC on the network: \\\\%s  %s" % (st["host"], " ".join(st["addresses"])))
    if st["write_gate"]:
        print("Changes: %s" % st["write_gate"])
    print("Shared folders:" if st["shares"] else "Shared folders: none")
    for s in st["shares"]:
        people = ", ".join("%s %s" % (p["name"], p["level"]) for p in s["people"])
        print("  %-20s %-40s %s%s" % (s["network_path"], s["path"], people, "  (guests too)" if s["guest_ok"] else ""))
    return 0


def check(path, as_json):
    import shares as S
    v = S.check_folder(os.path.abspath(path))
    if as_json:
        print(json.dumps(dict(v.as_json(), path=os.path.realpath(path),
                              shares=[s.as_json() for s in S.shares_for(path)]), indent=1))
    else:
        print({"ok": "Can be shared.", "warn": "Can be shared after a warning:",
               "refuse": "Can't be shared:"}[v.level])
        for r in v.reasons:
            print("  " + r)
        if v.note:
            print("  " + v.note)
    return 1 if v.level == "refuse" else 0


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] and args[0] in cli.HOOKS:
        if args[:1] == ["--set"]:
            N.migrate()                  # a change goes to the new settings file
        return cli.run_hooks(args, APP, KEYS, live_sock(), settings_path(),
                             stopped=stopped_state, strict=True, running=running)
    if args[:1] == ["--list"]:
        bad = [a for a in args[1:] if a != "--json"]
        if bad:
            print("nfua-sharing: unknown option %s for --list" % bad[0], file=sys.stderr)
            return 2
        return list_state("--json" in args)
    if args[:1] == ["--check"]:
        rest = [a for a in args[1:] if a != "--json"]
        if len(rest) != 1:
            print("nfua-sharing: --check needs one folder", file=sys.stderr)
            return 2
        return check(rest[0], "--json" in args)
    if args[:1] == ["--quit"]:
        instance.ask(live_sock(), "QUIT", timeout=3)
        return 0
    if args[:1] and args[0] in PATH_WORDS:
        if len(args) != 2:
            print("nfua-sharing: %s needs one folder" % args[0], file=sys.stderr)
            return 2
        path = os.path.abspath(args[1])
        if not os.path.isdir(path):
            print("nfua-sharing: %s is not a folder" % args[1], file=sys.stderr)
            return 1
        kind, extra = args[0][2:], None
    elif args[:1] == ["--password"] and len(args) == 1:
        kind, path, extra = "password", None, None
    elif args[:1] == ["--advanced"] and len(args) <= 2:
        kind, path = "advanced", None
        extra = args[1] if len(args) == 2 else None
        if extra not in (None, "shares", "list", "all"):
            print("nfua-sharing: --advanced takes 'shares' or nothing", file=sys.stderr)
            return 2
        reply = instance.ask(live_sock(), "SHOW\t" + (extra or ""), timeout=5)
        if reply:
            return 0 if reply.startswith("OK") else 1
        if reply == "":
            print("nfua-sharing: the open Advanced sharing settings window does not answer", file=sys.stderr)
            return 1
    elif not args:
        kind, path, extra = "advanced", None, None
        if instance.ask(live_sock(), "SHOW\t", timeout=5):
            return 0
    else:
        print("nfua-sharing: unknown argument %s (see --help)" % args[0], file=sys.stderr)
        return 2
    N.migrate()                          # old config / data folders: copied once
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    import app
    return app.main(kind, path, extra)


if __name__ == "__main__":
    sys.exit(main())
