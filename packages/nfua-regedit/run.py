#!/usr/bin/env python3
"""The Registry Editor (regedit) over this PC's real settings stores.

    nfua-regedit                       open the Registry Editor, or bring the open window up
    nfua-regedit --key PATH            open (or switch the open window) at a key, e.g.
                                       "HKCU\\Software\\Xfce\\xfwm4\\general"
    nfua-regedit --query PATH [NAME]   print a key's subkeys and values (as `reg query`)
    nfua-regedit --export PATH FILE|-  write a key and everything below it as an export text
    nfua-regedit --import FILE [--dry-run] [--yes]
                                       apply an export text (old values to the undo journal
                                       first); --dry-run only prints what would change; rows
                                       of protected keys are listed with the red warning and
                                       written only with --yes
    nfua-regedit --undo [--yes]        undo the newest change that is not undone yet (--yes
                                       when it changes a protected key)
    nfua-regedit --changes             the undo journal, newest first
    nfua-regedit --guards              the protected keys (critical / danger = red warning)
                                       and the careful ones (warn)
    nfua-regedit --status | --do refresh | --quit

HKEY_CURRENT_USER\\Software\\Xfce = xfconf, \\dconf = dconf, \\NFUA = each shell app's own
options (through its --set); HKEY_LOCAL_MACHINE = the system defaults, read-only. No root ever.
Started from an automation session on the real desktop it only reads.
"""

import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire                                               # noqa: E402  (finds the library)
from nfua_common import cli, instance, scale, theme      # noqa: E402  standard library only: no Qt here

APP = wire.APP
SOCK = instance.socket_path(APP)
KEYS = {"refresh": cli.Action("read every store again (View > Refresh)")}


def stopped_state():
    st = {"visible": False}
    st.update(theme.status_fields("apps", has_light=True))
    return st


def need(args, i, what):
    if i >= len(args):
        print("nfua-regedit: %s needs %s" % (args[i - 1], what), file=sys.stderr)
        sys.exit(2)
    return args[i]


def query(reg, R, path, name=None):
    found, missing = reg.find_path(R.parse_path(path))
    if missing is not None:
        print("ERROR: The system was unable to find the specified registry key or value.", file=sys.stderr)
        return 1
    vals = reg.values(found)
    print(R.path_text(found))
    if name is not None:
        if name not in vals:
            print("ERROR: The system was unable to find the specified registry key or value.", file=sys.stderr)
            return 1
        vals = {name: vals[name]}
    for n in sorted(vals, key=str.lower):
        print("    %s    %s    %s" % (n, vals[n].reg_type(), vals[n].data_text()))
    if name is None:
        print()
        for k in reg.keys(found):
            print(R.path_text(found + (k,)))
    return 0


def red_ok(reg, guards, ops, yes):
    """Print the red warning of every protected row (stderr); False when there are any and
    the user did not confirm with --yes."""
    red = []
    for p, n, _v in ops:
        r = reg.guard_value(p, n)
        if guards.is_red(r) and r not in red:
            red.append(r)
    for r in red:
        print("WARNING (%s): %s" % (r.level, r.text().replace("\n\n", " ")), file=sys.stderr)
    if red and not yes:
        print("nfua-regedit: this changes protected settings of this PC; add --yes to go on "
              "(the old values go to the undo journal first)", file=sys.stderr)
        return False
    return True


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"], ["/?"]):
        print(__doc__.strip())
        return 0
    if args[:1] and args[0] in cli.HOOKS:
        return cli.run_hooks(args, APP, KEYS, SOCK, None, stopped=stopped_state, strict=True,
                             running=lambda: instance.lock_pid(APP))
    if args[:1] == ["--quit"]:
        for path in [SOCK] + wire.old_socket_paths():     # an older build's window too (old name)
            instance.ask(path, "QUIT", timeout=3)
        return 0
    if args[:1] == ["--guards"]:
        import guards
        print("\n".join(guards.table()))
        return 0
    if args[:1] in (["--query"], ["--export"], ["--import"], ["--undo"], ["--changes"]):
        import registry as R
        import values as V
        from stores import StoreError
        op = args[0]
        if op != "--query":
            wire.migrate()                  # the undo journal's old folder, once
        if op == "--changes":
            for e in reversed(R.journal_read()):
                if e.get("done"):
                    state = "done"
                elif e.get("done") is False:
                    tag = ("ROLLED BACK" if e.get("state") == "rolled_back"
                           else ("PARTIAL" if e.get("state") == "partial" else "FAILED"))
                    state = "%s: %s" % (tag, e.get("error"))
                else:
                    state = "not finished"
                print("#%d %s %s (%s)%s" % (e["id"], e["time"], e["what"], state,
                                           " undone by #%s" % e["undone_by"] if e.get("undone_by") else ""))
                for r in e["rows"]:
                    print("    %s  %s: %s -> %s" % (r["path"], r["name"], r["old"], r["new"]))
            return 0
        import guards
        yes = "--yes" in args
        args = [a for a in args if a != "--yes"]
        why = R.session_guard()
        if why and (op == "--undo" or (op == "--import" and "--dry-run" not in args)):
            print("nfua-regedit: refused: %s" % why, file=sys.stderr)       # before any store is read
            return 1
        reg = R.Registry()
        if op == "--query":
            return query(reg, R, need(args, 1, "a key path"), args[2] if len(args) > 2 else None)
        if op == "--export":
            path = R.parse_path(need(args, 1, "a key path"))
            fn = need(args, 2, "a file name (or -)")
            found, missing = reg.find_path(path)
            if missing is not None:
                print("nfua-regedit: no key %s" % R.path_text(path), file=sys.stderr)
                return 1
            text = reg.export_text(found)
            if fn == "-":
                sys.stdout.write(text)
            else:
                R.write_export_file(fn, text)
            return 0
        try:
            if op == "--undo":
                entry, uops, _ch = reg.undo_plan()
                if entry is not None and not red_ok(reg, guards, uops, yes):
                    return 1
                e = reg.undo(entry, force_red=yes)
                print("undone: #%d" % e["id"])
                return 0
            fn = need(args, 1, "a file name")
            with open(fn, encoding="utf-8") as f:
                text = f.read()
            ops, problems = reg.import_plan(text)
            for p in problems:
                print("nfua-regedit: %s" % p, file=sys.stderr)
            if problems:
                return 1
            for p, n, v in ops:
                old = reg.get(p, n)
                print("%s  %s: %s -> %s" % (R.path_text(p), n, old.to_text() if old else None,
                                           v.to_text() if v else "(delete)"))
            if "--dry-run" in args or not ops:
                red_ok(reg, guards, ops, True)
                return 0
            if not red_ok(reg, guards, ops, yes):
                return 1
            reg.apply(ops, "Import " + os.path.basename(fn), force_red=yes)
            return 0
        except R.Refused as e:
            print("nfua-regedit: refused: %s" % str(e).replace("\n\n", " "), file=sys.stderr)
            return 1
        except (StoreError, V.Bad, OSError) as e:
            print("nfua-regedit: %s" % e, file=sys.stderr)
            return 1
    key = None
    rest = list(args)
    if rest[:1] == ["--key"]:
        key = need(rest, 1, "a key path")
        rest = rest[2:]
    if rest:
        print("nfua-regedit: unknown argument %s (see --help)" % rest[0], file=sys.stderr)
        return 2
    for path in [SOCK] + wire.old_socket_paths():         # an older build's open window (old name) is reused
        reply = instance.ask(path, "SHOW\t" + (key or ""), timeout=5)
        if reply:
            return 0
        if reply == "":
            print("nfua-regedit: the open Registry Editor does not answer", file=sys.stderr)
            return 1
    wire.migrate()                          # the old settings / journal folders, once
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    import app
    return app.main(key)


if __name__ == "__main__":
    sys.exit(main())
