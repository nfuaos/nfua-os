#!/usr/bin/env python3
"""Import photos and videos (NFUA OS): new photos and videos from a phone, iPhone, camera or
memory card into Pictures and Videos, grouped by date, without duplicates.

    nfua-import                          open the window (picks the device, or asks)
    nfua-import --device URI|ID|PATH     open the window on that device (mtp://..., afc://...,
                                         gphoto2://..., an id from --list, a mounted card's folder)
    nfua-import --list --json            connected devices, what was imported before, settings
    nfua-import --plan [--device X] [--all]
                                         what an import would do now (dry run, JSON): groups,
                                         new items, target folders. --all: old items selected too
    nfua-import --import [--device X] [--all] [--group N]... [--delete | --keep] --yes
                                         import without the window (JSON result); --group: only
                                         these groups of --plan; --delete: delete from the device
                                         after a verified copy (default: the setting, off)
    nfua-import --forget ID --yes        forget what was imported from a device
    nfua-import --status | --get KEY | --set KEY=VALUE [...] | --keys
    nfua-import --quit | --version

Importing, deleting and forgetting are refused from an agent session (--list / --plan work).
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_import import wire   # noqa: E402,F401  (finds the library)
from nfua_import import APP, VERSION   # noqa: E402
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


def opts(args, name):
    return [args[i + 1] for i, a in enumerate(args[:-1]) if a == name]


def dump(d):
    print(json.dumps(d, indent=1, default=str, ensure_ascii=False))


def stopped_state():
    from nfua_import import settings
    st = {"visible": False}
    st.update(theme.status_fields("apps", has_light=True, setting=settings.load().get("theme", "follow")))
    return st


def cli_import(args):
    from nfua_import import importer, listing, notify, plan as planmod, safety, settings
    why = safety.gate()
    if why:
        dump({"done": False, "why": why})
        return 1
    if "--yes" not in args:
        dump({"done": False, "why": "nothing done: add --yes after checking --plan"})
        return 1
    dev, why = listing.pick(opt(args, "--device"))
    if not dev:
        dump({"done": False, "why": why})
        return 1
    try:
        p, why = listing.make_plan(dev, all_items="--all" in args)
    except Exception as e:
        p, why = None, str(e)
    if not p:
        from nfua_import import devices
        dump({"done": False, "why": devices.LOCKED_TEXT if why == "locked" else why, "locked": why == "locked"})
        return 1
    only = set()
    for g in opts(args, "--group"):
        try:
            only.add(int(g))
        except ValueError:
            return fail("--group takes a number from --plan")
    if only:
        for g in p["groups"]:
            if g["index"] not in only:
                for b in g["bundles"]:
                    b["selected"] = False
    delete = True if "--delete" in args else False if "--keep" in args else None
    s = settings.load()
    if not planmod.selected(p):
        dump({"done": True, "imported": 0, "why": "nothing new to import"})
        return 0
    try:
        res = importer.run(dev, p, s=s, delete=delete)
    except safety.Refused as e:
        dump({"done": False, "why": str(e)})
        return 1
    if s.get("notify"):
        notify.send("Import finished" if res["done"] else "Import stopped", importer.text(res))
    dump(res)
    return 0 if res["done"] else 1


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] == ["--version"]:
        print("%s %s" % (APP, VERSION))
        return 0
    from nfua_import import settings
    if args[:1] == ["--keys"]:
        print(cli.markdown_table(settings.KEYS))
        return 0
    if args[:1] and args[0] in cli.HOOKS:
        os.makedirs(os.path.dirname(settings.path()), exist_ok=True)
        return cli.run_hooks(args, APP, settings.KEYS, SOCK, settings.path(), stopped=stopped_state, strict=True,
                             write_many=settings.save, write=lambda k, v: settings.save({k: v}))
    if "--list" in args:
        if "--json" not in args:
            return fail("--list needs --json (the only output form)")
        from nfua_import import listing
        dump(listing.everything())
        return 0
    if args[:1] == ["--plan"]:
        from nfua_import import listing
        r = listing.plan_json(opt(args, "--device"), all_items="--all" in args)
        dump(r)
        return 0 if r.get("done") else 1
    if args[:1] == ["--import"]:
        return cli_import(args)
    if args[:1] == ["--forget"]:
        from nfua_import import safety, state
        why = safety.gate()
        if why or len(args) < 2 or "--yes" not in args:
            dump({"done": False, "why": why or "--forget ID --yes"})
            return 1
        st = state.State()
        st.forget(args[1])
        try:
            st.save()
        except safety.Refused as e:
            dump({"done": False, "why": str(e)})
            return 1
        dump({"done": True, "forgot": args[1]})
        return 0
    if args[:1] == ["--quit"]:
        instance.ask(SOCK, "QUIT", timeout=3)
        return 0
    device = opt(args, "--device", "")
    rest = [a for a in args if a not in ("--device", device)]
    for a in rest:
        if a.startswith("-"):
            return fail("unknown argument %s (see --help)" % a)
    if rest:
        device = rest[0]                         # a bare URI / path works too
    reply = instance.ask(SOCK, "SHOW\t" + device if device else "SHOW", timeout=5)
    if reply:
        return 0
    if reply == "":
        return fail("the open %s window does not answer" % APP, 1)
    from nfua_common import scale
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    from nfua_import.ui import app
    return app.main(device)


if __name__ == "__main__":
    sys.exit(main())
