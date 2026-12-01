#!/usr/bin/env python3
"""Backup and Restore (NFUA OS): versioned backups of files and settings to a folder or drive.

    nfua-backup                         open the window
    nfua-backup --run [--anyway]        back up now (JSON result; --anyway: also while Game Mode
                                        or power saving is on)
    nfua-backup --scheduled             what the timer runs (waits for the drive / Game Mode)
    nfua-backup --cancel                stop the running backup
    nfua-backup --target PATH           choose the backup folder or drive ('' = none)
    nfua-backup --list --json [--sizes] settings, drive, versions, schedule, last result
    nfua-backup --plan backup           what a backup would copy now (dry run, JSON)
    nfua-backup --plan restore VERSION [--item PATH]... [--to DIR] [--conflict keep_both|replace|skip]
    nfua-backup --restore VERSION [--item PATH]... [--to DIR] [--conflict ...] --yes
    nfua-backup --delete VERSION --yes  remove one version
    nfua-backup --set-password          the password of the encrypted backup (first line of stdin),
                                        checked against the drive's backup, kept in the keyring
    nfua-backup --status | --get KEY | --set KEY=VALUE [...] | --keys
    nfua-backup --quit | --version

VERSION: a name from --list (2026-11-19_190000), a date prefix (2026-11-19) or `latest`.
PATH inside a version: home/Documents, home/.config, root/srv/data ... (default: everything).
Changes (run, restore, delete, schedule, target, cancel) are refused from an agent session.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_backup import wire   # noqa: E402,F401  (finds the library)
from nfua_backup import APP, CFG_APP, VERSION   # noqa: E402
from nfua_common import cli, config, instance, theme   # noqa: E402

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
    print(json.dumps(d, indent=1, default=str))


def stopped_state():
    from nfua_backup import settings
    st = {"visible": False}
    st.update(theme.status_fields("apps", has_light=True, setting=settings.load().get("theme", "follow")))
    return st


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] == ["--version"]:
        print("%s %s" % (APP, VERSION))
        return 0
    from nfua_backup import apply, settings
    if args[:1] == ["--keys"]:
        print(cli.markdown_table(settings.KEYS))
        return 0
    if args[:1] and args[0] in cli.HOOKS:
        os.makedirs(os.path.dirname(settings.path()), exist_ok=True)
        return cli.run_hooks(args, APP, settings.KEYS, SOCK, settings.path(), stopped=stopped_state,
                             strict=True, write_many=apply.write_many, write=lambda k, v: apply.write_many({k: v}))
    if "--list" in args:
        if "--json" not in args:
            return fail("--list needs --json (the only output form)")
        from nfua_backup import listing
        dump(listing.everything(sizes="--sizes" in args))
        return 0
    if args[:1] == ["--plan"]:
        from nfua_backup import listing, restore
        if args[1:2] == ["backup"]:
            dump(listing.plan_backup())
            return 0
        if args[1:2] == ["restore"] and len(args) >= 3:
            c = opt(args, "--conflict", "keep_both")
            if c not in restore.CONFLICTS:
                return fail("--conflict keep_both|replace|skip")
            dump(listing.plan_restore(args[2], opts(args, "--item"), opt(args, "--to"), c))
            return 0
        return fail("--plan backup | --plan restore VERSION [...]")
    if args[:1] in (["--run"], ["--scheduled"]):
        from nfua_backup import runner
        rc, res = runner.run(scheduled=args[0] == "--scheduled", anyway="--anyway" in args,
                             out=(lambda d: print(json.dumps({"progress": d}), flush=True)) if "--progress" in args else None)
        dump(res)
        return rc
    if args[:1] == ["--cancel"]:
        from nfua_backup import runner, safety
        try:
            err = runner.cancel()
        except safety.Refused as e:
            err = str(e)
        dump({"done": not err, "why": err})
        return 0 if not err else 1
    if args[:1] == ["--target"]:
        if len(args) != 2:
            return fail("--target PATH")
        from nfua_backup import runner, safety
        why = safety.gate()
        if why:
            dump({"done": False, "why": why})
            return 1
        try:
            dump({"done": True, "drive": runner.set_target(args[1])})
            return 0
        except safety.Refused as e:
            dump({"done": False, "why": str(e)})
            return 1
    if args[:1] == ["--set-password"]:
        from nfua_backup import repo, runner, safety
        why = safety.gate()
        if why:
            dump({"done": False, "why": why})
            return 1
        s = settings.load()
        target, why = runner.where(s)
        if not target:
            dump({"done": False, "why": why})
            return 1
        pw = sys.stdin.readline().rstrip("\n")
        if not pw:
            return fail("--set-password reads the password from the first line of standard input")
        try:
            repo.ResticRepo(s, target).set_password(pw)
        except Exception as e:
            dump({"done": False, "why": str(e)})
            return 1
        dump({"done": True})
        return 0
    if args[:1] in (["--restore"], ["--delete"]):
        if len(args) < 2:
            return fail("%s VERSION ... --yes" % args[0])
        from nfua_backup import listing, repo, restore, runner, safety
        why = safety.gate()
        if why:
            dump({"done": False, "why": why})
            return 1
        if "--yes" not in args:
            dump({"done": False, "why": "nothing done: add --yes after checking --plan / --list"})
            return 1
        s = settings.load()
        target, why = runner.where(s)
        if not target:
            dump({"done": False, "why": why})
            return 1
        rp = repo.open_repo(s, target)
        try:
            v = rp.find(args[1])
            if not v:
                dump({"done": False, "why": "no version %r" % args[1]})
                return 1
            if args[0] == "--delete":
                rp.delete(v)
                dump({"done": True, "deleted": v["name"]})
                return 0
            c = opt(args, "--conflict", "keep_both")
            if c not in restore.CONFLICTS:
                return fail("--conflict keep_both|replace|skip")
            items = opts(args, "--item") or listing.default_items(rp, v)
            for it in items:
                restore.check_item(it)
            with rp.opened(v, items) as view:
                r = restore.run(view, items, to=opt(args, "--to"), conflict=c)
        except (safety.Refused, repo.NeedPassword) as e:
            dump({"done": False, "why": str(e)})
            return 1
        except Exception as e:
            dump({"done": False, "why": "%s" % e})
            return 1
        r.update(done=r["failed"] == 0, version=v["name"], items=items)
        dump(r)
        return 0 if r["done"] else 1
    if args[:1] == ["--quit"]:
        instance.ask(SOCK, "QUIT", timeout=3)
        return 0
    for a in args:
        if a.startswith("-"):
            return fail("unknown argument %s (see --help)" % a)
    reply = instance.ask(SOCK, "SHOW", timeout=5)
    if reply:
        return 0
    if reply == "":
        return fail("the open %s window does not answer" % APP, 1)
    from nfua_common import scale
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    from nfua_backup.ui import app
    return app.main()


if __name__ == "__main__":
    sys.exit(main())
