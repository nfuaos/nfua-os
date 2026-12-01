#!/usr/bin/env python3
"""Security (NFUA OS): whether this PC is protected, one tile per area, each opening the app
that owns the fix. It reads only; it changes nothing on the system itself.

    nfua-security                       open the window (home page)
    nfua-security --page AREA           open it at one area's page
    nfua-security --list --json         every check (the tiles as JSON); --area AREA[,AREA] for some
    nfua-security --summary --json      the headline only (state, counts)
    nfua-security --plan open AREA      what the area's button would open (dry run, JSON)
    nfua-security --status | --get KEY | --set KEY=VALUE [...] | --keys
    nfua-security --quit | --version

AREA: firewall, updates, restore, backup, encryption, secureboot, account, firmware, antivirus.
Opening an app and saving settings are refused from an automation session (the plan still prints).
Exit code of --list / --summary: 0 protected, 1 something to look at, 2 usage error.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_security import wire   # noqa: E402,F401  (finds the library)
from nfua_security import APP, VERSION   # noqa: E402
from nfua_common import cli, instance, theme   # noqa: E402

SOCK = instance.socket_path(APP)


def fail(text, rc=2):
    print("%s: %s" % (APP, text), file=sys.stderr)
    return rc


def opt(args, name, default=None):
    if name in args:
        i = args.index(name)
        if i + 1 >= len(args):
            raise SystemExit(fail("%s needs a value" % name))
        return args[i + 1]
    return default


def dump(d):
    print(json.dumps(d, indent=1, ensure_ascii=False, default=str))


def stopped_state():
    from nfua_security import settings
    st = {"visible": False}
    st.update(theme.status_fields("apps", has_light=True, setting=settings.load().get("theme", "follow")))
    return st


def write_many(vals):
    from nfua_security import safety, settings
    why = safety.gate()
    if why:
        raise ValueError(why)
    settings.save(vals)


def areas_arg(args):
    from nfua_security import checks
    a = opt(args, "--area")
    if not a:
        return None
    names = [x.strip() for x in a.split(",") if x.strip()]
    bad = [x for x in names if x not in checks.CHECKS]
    if bad:
        raise SystemExit(fail("unknown area %s (known: %s)" % (", ".join(bad), ", ".join(checks.ORDER))))
    return names


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] == ["--version"]:
        print("%s %s" % (APP, VERSION))
        return 0
    from nfua_security import settings
    if args[:1] == ["--keys"]:
        print(cli.markdown_table(settings.KEYS))
        return 0
    if args[:1] and args[0] in cli.HOOKS:
        from nfua_security import safety
        why = safety.gate()
        if why and args[0] in ("--set", "--do"):
            dump({"done": False, "why": why})
            return cli.REFUSED
        return cli.run_hooks(args, APP, settings.KEYS, SOCK, settings.path(), stopped=stopped_state,
                             strict=True, write_many=write_many, write=lambda k, v: write_many({k: v}))
    if "--list" in args or "--summary" in args:
        if "--json" not in args:
            return fail("%s needs --json (the only output form)" % ("--list" if "--list" in args else "--summary"))
        from nfua_security import checks
        tiles = checks.apply_dismissed(checks.run_all(areas_arg(args)), settings.load().get("dismissed"))
        s = checks.summary(tiles)
        dump({"summary": s, "tiles": tiles} if "--list" in args else s)
        return 0 if s["state"] == checks.GOOD else 1
    if args[:1] == ["--plan"]:
        if args[1:2] != ["open"] or len(args) < 3:
            return fail("--plan open AREA")
        from nfua_security import checks, launch
        if args[2] not in checks.CHECKS:
            return fail("unknown area %s" % args[2])
        dump(launch.plan(checks.run_one(args[2])))
        return 0
    if args[:1] == ["--quit"]:
        instance.ask(SOCK, "QUIT", timeout=3)
        return 0
    page = opt(args, "--page", "")
    rest = [a for a in args if a not in ("--page", page)]
    for a in rest:
        if a.startswith("-"):
            return fail("unknown argument %s (see --help)" % a)
    if page:
        from nfua_security import checks
        if page not in checks.CHECKS and page != "home":
            return fail("unknown page %s (home, %s)" % (page, ", ".join(checks.ORDER)))
    reply = instance.ask(SOCK, "SHOW\t" + page if page else "SHOW", timeout=5)
    if reply:
        return 0
    if reply == "":
        return fail("the open %s window does not answer" % APP, 1)
    from nfua_common import scale
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    from nfua_security.ui import app
    return app.main(page=page)


if __name__ == "__main__":
    sys.exit(main())
