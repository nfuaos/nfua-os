"""Command line of Disk Cleanup.

    nfua-cleanup [--drive PATH]                     the window (drive picker first when there are several)
    nfua-cleanup --scan [--json] [--drive PATH] [--system]
                                                    sizes per category, read only
    nfua-cleanup --plan [--drive PATH] [--only ID,ID] [--journal SIZE|AGE] [--kernel VERSION]...
                                                    what a clean would remove now, read only
    nfua-cleanup --list --json                      drives and categories (names, descriptions)
    nfua-cleanup --clean ID,ID [--drive PATH] [--journal ...] [--kernel ...] [--yes]
                                                    delete (asks first unless --yes; refused from automation sessions)
    nfua-cleanup --status                           JSON: version, helper installed, read-only or not
"""

import json
import sys

from nfua_cleanup import base, clean, gate, scan, sense
from nfua_cleanup import drives as drv

VERSION = "0.1.0"
USAGE = __doc__


def fmt_size(n):
    try:
        from nfua_common import fmt
        return fmt.size(n)
    except Exception:
        for u in ("bytes", "KB", "MB", "GB", "TB"):
            if n < 1024 or u == "TB":
                return "%d %s" % (n, u) if u == "bytes" else "%.1f %s" % (n, u)
            n /= 1024.0


def parse(argv):
    a = {"mode": None, "json": False, "drive": None, "system": False, "only": None, "journal": None,
         "kernels": [], "yes": False, "dry_run": False, "force": False, "rest": []}
    it = iter(argv)
    for x in it:
        if x in ("--scan", "--plan", "--list", "--status", "--version", "--keys", "--get", "--set",
                 "--storage-sense"):
            if a["mode"]:
                raise SystemExit(2)
            a["mode"] = x[2:]
            if x in ("--get", "--set", "--storage-sense"):
                a["rest"] = list(it)
                break
        elif x == "--clean":
            a["mode"] = "clean"
            a["only"] = next(it, "")
        elif x == "--json":
            a["json"] = True
        elif x == "--system":
            a["system"] = True
        elif x == "--yes":
            a["yes"] = True
        elif x in ("--dry-run",):
            a["dry_run"] = True
        elif x == "--force":
            a["force"] = True
        elif x in ("--drive", "--only", "--journal", "--kernel"):
            v = next(it, None)
            if v is None:
                raise SystemExit(2)
            if x == "--kernel":
                a["kernels"].append(v)
            else:
                a[x[2:]] = v
        elif x.startswith("--drive="):
            a["drive"] = x[8:]
        else:
            raise SystemExit(2)
    if isinstance(a["only"], str):
        a["only"] = [i for i in a["only"].split(",") if i]
    return a


def options_of(a):
    o = {}
    if a["journal"]:
        o["journal"] = {"vacuum_size" if a["journal"][-1] in "KMG" else "vacuum_time": a["journal"]}
    if a["kernels"]:
        o["kernels"] = {"versions": a["kernels"]}
    return o


def main(argv):
    try:
        a = parse(argv)
    except SystemExit:
        print(USAGE, file=sys.stderr)
        return 2
    if a["mode"] is None:
        return None                            # the window
    ctx = base.Ctx.for_user()
    if a["mode"] == "version":
        print(VERSION)
        return 0
    if a["mode"] == "status":
        from nfua_cleanup import client
        print(json.dumps({"app": scan.APP, "name": scan.NAME, "version": VERSION, "read_only": bool(gate.refusal()),
                          "helper": client.installed(), "settings": sense.load_settings(ctx)}, indent=1))
        return 0
    if a["mode"] == "keys":
        if a["json"]:
            print(json.dumps(sense.KEYS, indent=1))
        else:
            for k, spec in sense.KEYS.items():
                print("%-18s %-6s default=%r  %s" % (k, spec["type"], spec["default"], spec["about"]))
        return 0
    if a["mode"] == "get":
        if len(a["rest"]) != 1:
            return 2
        key = a["rest"][0]
        cfg = sense.load_settings(ctx)
        if key not in cfg:
            print("nfua-cleanup: unknown key %r" % key, file=sys.stderr)
            return 1
        print(json.dumps(cfg[key]))
        return 0
    if a["mode"] == "set":
        why = gate.refusal()
        if why:
            print("nfua-cleanup: " + why, file=sys.stderr)
            return 1
        rest = a["rest"]
        if len(rest) == 1 and "=" in rest[0]:
            rest = rest[0].split("=", 1)
        if len(rest) != 2 or "=" in rest[0]:
            return 2
        try:
            res = sense.save_settings(ctx, {rest[0]: rest[1]})
        except ValueError as e:
            print("nfua-cleanup: %s" % e, file=sys.stderr)
            return 1
        print(json.dumps(res[rest[0]]))
        return 0
    if a["mode"] == "storage-sense":
        rest = a["rest"]
        dry = a["dry_run"] or ("--dry-run" in rest) or ("--plan" in rest)
        force = a["force"] or ("--force" in rest)
        other = [x for x in rest if x not in ("--dry-run", "--plan", "--force", "--json")]
        if other == ["--on"] or other == ["on"]:
            why = gate.refusal()
            if why:
                print("nfua-cleanup: " + why, file=sys.stderr)
                return 1
            sense.save_settings(ctx, {"storage_sense": True})
            print(json.dumps({"ok": True, "enabled": True, "settings": sense.load_settings(ctx)}, indent=1))
            return 0
        if other == ["--off"] or other == ["off"]:
            why = gate.refusal()
            if why:
                print("nfua-cleanup: " + why, file=sys.stderr)
                return 1
            sense.save_settings(ctx, {"storage_sense": False})
            print(json.dumps({"ok": True, "enabled": False, "settings": sense.load_settings(ctx)}, indent=1))
            return 0
        if other:
            return 2
        rep = sense.run(ctx, dry_run=dry, force=force)
        print(json.dumps(rep, indent=1))
        return 0 if rep.get("ok") else 1
    try:
        if a["mode"] == "list":
            cats = [c.meta() for c in scan.categories()]
            ds = [{k: v for k, v in d.items() if k != "dev"} for d in drv.drives(ctx)]
            print(json.dumps({"drives": ds, "categories": cats}, indent=1))
            return 0
        if a["mode"] == "scan":
            rep = scan.run(ctx, drive=a["drive"], system_too=a["system"], only=set(a["only"]) if a["only"] else None)
            if a["json"]:
                print(json.dumps(rep, indent=1))
            else:
                print("%s for %s" % (scan.NAME, (rep["drive"] or {}).get("name", "?")))
                for e in rep["categories"]:
                    print("  [%s] %-40s %12s%s" % ("x" if e["default"] else " ", e["name"], fmt_size(e["size"]),
                                                  "" if e["available"] else "  (%s)" % e["reason"]))
                print("Total of ticked categories: %s" % fmt_size(rep["total_default"]))
            return 0
        if a["mode"] == "plan":
            ids = a["only"] or [e["id"] for e in scan.run(ctx, drive=a["drive"], system_too=a["system"])["categories"]
                                if e["default"]]
            print(json.dumps(clean.plan(ctx, ids, drive=a["drive"], options=options_of(a)), indent=1))
            return 0
        if a["mode"] == "clean":
            why = gate.refusal()
            if why:
                print("nfua-cleanup: " + why, file=sys.stderr)
                return 1
            if not a["only"]:
                print("nfua-cleanup --clean: name the categories (see --scan)", file=sys.stderr)
                return 2
            p = clean.plan(ctx, a["only"], drive=a["drive"], options=options_of(a))
            if p["unknown_or_other_drive"]:
                print("nfua-cleanup: not on this drive or unknown: %s" % ", ".join(p["unknown_or_other_drive"]),
                      file=sys.stderr)
                return 1
            if not a["yes"]:
                print("Are you sure you want to permanently delete these files? (%s) [y/N] " % fmt_size(p["total"]),
                      end="", flush=True)
                if sys.stdin.readline().strip().lower() not in ("y", "yes"):
                    print("nothing deleted")
                    return 1
            helper = None
            if any(scan.by_id(i) and scan.by_id(i).system for i in a["only"]):
                from nfua_cleanup import client
                helper = client.Client() if client.installed() else None
            res = clean.run(ctx, a["only"], options=options_of(a), helper=helper)
            print(json.dumps({"results": res, "freed": sum(r.get("freed", 0) for r in res)}, indent=1))
            return 0 if not any(r.get("problems") for r in res) else 1
    except ValueError as e:
        print("nfua-cleanup: %s" % e, file=sys.stderr)
        return 1
    except clean.Refused as e:
        print("nfua-cleanup: %s" % e, file=sys.stderr)
        return 1
    return 2
