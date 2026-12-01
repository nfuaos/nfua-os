"""Command line of Restore points (no Qt is loaded for it).

    nfua-restore                              the System Restore wizard (window)
    nfua-restore --wizard | --create-dialog | --configure-dialog | --result-dialog
    nfua-restore --after-sign-in              shows the result of a restore once (autostart; quiet otherwise)
    nfua-restore --list [--json]              restore points, newest first
    nfua-restore --status [--json]            protection, engine, space, scheduled restore, last result, helper
    nfua-restore --scan ID [--json]           affected programs: what a restore to ID removes, puts back, changes
    nfua-restore --plan create | restore ID | delete ID... | configure KEY=VALUE...
                                              a dry run (JSON); changes nothing; allowed from an automation session
    nfua-restore --result [--json]            the last restore's result
    nfua-restore --create DESCRIPTION         make a point now (password)
    nfua-restore --create --type driver|install|update|settings|manual --reason TEXT [--json]
                                              the same for other programs (Device Manager, App Installer;
                                              --description is the same as --reason): always ONE JSON line on
                                              stdout, {"ok": true, "id": ...} or {"ok": false, "error",
                                              "message"}; progress goes to stderr
    nfua-restore --restore ID [--yes]         restore at the next start (password); then restart the computer
    nfua-restore --cancel-restore             forget a scheduled restore that has not started
    nfua-restore --delete ID... [--yes]       delete points (password)
    nfua-restore --pin ID | --unpin ID        a pinned point is never removed to make room
    nfua-restore --configure KEY=VALUE...     enabled, keep_count, max_percent, floor_gb, schedule (none|daily|
                                              weekly), auto_before_changes, rate_minutes, extra_excludes (a:b)
    nfua-restore --version

Exit codes: 0 done, 1 failed, 2 usage, 4 refused (automation session, no permission, helper missing, busy,
protection off). Other programs find Restore points by `nfua-restore` on PATH and `--status --json` "enabled".
Console recovery when the desktop does not start: sudo /usr/local/libexec/nfua-restore/nfua-restore-helper
--list, then --restore ID and sudo reboot.
"""

import json
import sys

from nfua_restore import config, engine, gate, info, names

USAGE = __doc__
REFUSED = 4
REFUSED_KINDS = ("AutomationSession", "NotAuthorized", "Dismissed", "NotInstalled", "Busy", "ProtectionOff")
DIALOG_WORDS = ("--wizard", "--create-dialog", "--configure-dialog", "--result-dialog", "--after-sign-in")
SIMPLE = ("--list", "--status", "--result", "--version", "--cancel-restore")


def fmt_size(n):
    if n is None:
        return "not measured"
    try:
        from nfua_common import fmt
        return fmt.size(n)
    except Exception:
        return "%.1f GB" % (n / engine.GB)


def when(m):
    return (m.get("created") or "").replace("T", " ")[:16]


TYPE_WORDS = {t.lower(): t for t in names.TYPES if t != "Undo"}


def parse(argv):
    a = {"mode": None, "json": False, "yes": False, "args": [], "type": None, "description": None}
    argv = list(argv)
    i = 0
    while i < len(argv):
        x = argv[i]
        nxt = argv[i + 1] if i + 1 < len(argv) else None
        i += 1
        if x in DIALOG_WORDS:
            a["mode"] = "window"
            a["args"] = [x]
        elif x in SIMPLE:
            a["mode"] = x[2:]
        elif x == "--create" and (nxt is None or nxt.startswith("--")):
            a["mode"] = "create"                      # --create --type T --description TEXT
        elif x in ("--type", "--description", "--reason"):
            if nxt is None or (x != "--type" and a["description"] is not None):
                raise SystemExit(2)
            a["type" if x == "--type" else "description"] = nxt
            i += 1
        elif x in ("--scan", "--restore", "--pin", "--unpin", "--create"):
            if nxt is None:
                raise SystemExit(2)
            a["mode"], a["args"] = x[2:], [nxt]
            i += 1
        elif x in ("--plan", "--delete", "--configure"):
            a["mode"] = x[2:]
            a["args"] = []
        elif x == "--json":
            a["json"] = True
        elif x == "--yes":
            a["yes"] = True
        elif x in ("-h", "--help"):
            a["mode"] = "help"
        elif not x.startswith("--") and a["mode"] in ("plan", "delete", "configure"):
            a["args"].append(x)
        else:
            raise SystemExit(2)
    if (a["type"] is not None or a["description"] is not None) and a["mode"] != "create":
        raise SystemExit(2)
    if a["mode"] == "create":
        if a["description"] is not None:
            if a["args"]:
                raise SystemExit(2)
            a["args"] = [a["description"]]
            a["json"] = True                          # the callers' form always answers in one JSON line
        if not a["args"]:
            raise SystemExit(2)
        t = (a["type"] or "manual").lower()
        if t not in TYPE_WORDS:
            raise SystemExit(2)
        a["type"] = TYPE_WORDS[t]
    return a


def helper_state():
    from nfua_restore import client
    if not client.installed():
        return {"installed": False}
    try:
        i = client.Client().info()
        i["installed"] = True
        return i
    except client.ServiceError as e:
        return {"installed": True, "error": e.words()}


def progress_printer():
    last = {}

    def p(phase, percent, text):
        pc = int(percent)
        if text and phase in ("prepare", "authorize"):
            print("  %s" % text, flush=True)
        elif pc >= last.get(phase, -10) + 10 or (pc == 100 and last.get(phase) != 100):
            last[phase] = pc
            print("  %s: %d %%" % ({"copy": "copying", "restore": "restoring"}.get(phase, phase), pc), flush=True)
    return p


def create(a):
    """--create: a point through the helper. With --json exactly one JSON line on stdout."""
    from nfua_restore import client
    out = sys.stderr if a["json"] else sys.stdout
    try:
        desc = names.clean_description(a["args"][0])
    except names.Invalid as e:
        if a["json"]:
            print(json.dumps({"ok": False, "error": "Invalid", "message": str(e)}))
        print("nfua-restore: %s" % e, file=sys.stderr)
        return 2
    real = sys.stdout
    try:
        sys.stdout = out                                  # progress lines: stderr when --json
        m = client.Client().create(desc, a["type"], on_progress=progress_printer())
    except client.ServiceError as e:
        sys.stdout = real
        refused = e.kind in REFUSED_KINDS
        if a["json"]:
            print(json.dumps({"ok": False, "error": e.kind, "message": e.words()}))
        print("nfua-restore: %s" % e.words(), file=sys.stderr)
        return REFUSED if refused else 1
    finally:
        sys.stdout = real
    if a["json"]:
        print(json.dumps({"ok": True, "id": m["id"], "type": m["type"], "description": m["description"],
                          "time": m["time"]}))
    else:
        print("Restore point %s made: %s" % (m["id"], m["description"]))
    return 0


def confirm(text, yes):
    if yes:
        return True
    print(text + " [y/N] ", end="", flush=True)
    return sys.stdin.readline().strip().lower() in ("y", "yes")


def main(argv):
    try:
        a = parse(argv)
    except SystemExit:
        print(USAGE, file=sys.stderr)
        return 2
    if a["mode"] == "window" and a["args"] == ["--after-sign-in"]:
        if info.unseen_result(info.user_ctx()) is None:
            return 0                                  # the usual sign-in: nothing new, Qt never loaded
    if a["mode"] in (None, "window"):
        return None
    if a["mode"] == "help":
        print(USAGE)
        return 0
    if a["mode"] == "version":
        print(names.VERSION)
        return 0
    ctx = info.user_ctx()
    try:
        if a["mode"] == "status":
            st = info.status(ctx, helper=helper_state())
            st["enabled"] = st["protection"]
            st["limit_bytes"] = st["disk"]["limit"]
            st["last_point"] = st["newest"]
            st["read_only"] = bool(gate.refusal())
            if a["json"]:
                print(json.dumps(st, indent=1))
            else:
                d = st["disk"]
                print("System protection: %s (%s engine)" % ("On" if st["protection"] else "Off", st["engine"]))
                print("Restore points: %d, using %s; %s free, %s always stays free" % (
                    st["points"], fmt_size(st["used_bytes"]), fmt_size(d["free"]), fmt_size(d["floor"])))
                if st["pending"]:
                    print("Scheduled: restore to %s at the next start" % st["pending"]["id"])
                if st["last_result"]:
                    print("Last restore: %s" % st["last_result"].get("message"))
                print("Helper: %s" % ("installed" if st["helper"].get("installed") else "not installed"))
            return 0
        if a["mode"] == "list":
            pts = info.points(ctx)
            if a["json"]:
                on = bool(config.load(ctx.root)["enabled"])
                print(json.dumps({"protection": on, "enabled": on, "points": pts}, indent=1))
            else:
                if not pts:
                    print("No restore points.")
                for m in pts:
                    print("%-18s %-16s %-9s %s%s" % (m["id"], when(m), m.get("type", ""), m.get("description", ""),
                                                      "  [pinned]" if m.get("pinned") else ""))
            return 0
        if a["mode"] == "result":
            r = info.boot.last_result(ctx)
            if a["json"]:
                print(json.dumps(r, indent=1))
            else:
                print(r.get("message") if r else "No restore has run yet.")
            return 0
        if a["mode"] == "scan":
            s = info.scan(ctx, a["args"][0])
            if a["json"]:
                print(json.dumps(s, indent=1))
            else:
                p = s["point"]
                print("Restore point %s, %s: %s" % (p["id"], when(p), p.get("description")))
                d = s["packages"] or {}
                for key, title in (("removed", "Removed by the restore"), ("added", "Put back by the restore")):
                    print("%s (%d):" % (title, len(d.get(key, []))))
                    for x in d.get(key, []):
                        print("  %s %s" % (x["name"], x["version"]))
                print("Changed to the point's version (%d):" % len(d.get("changed", [])))
                for x in d.get("changed", []):
                    print("  %s %s -> %s" % (x["name"], x["now"], x["then"]))
                for n in s["notes"] + [s["boot_loader"]]:
                    print("* " + n)
            return 0
        if a["mode"] == "plan":
            if not a["args"]:
                raise names.Invalid("--plan takes create, restore ID, delete ID... or configure KEY=VALUE...")
            print(json.dumps(info.plan(ctx, a["args"][0], a["args"][1:]), indent=1))
            return 0
        # ---- changes: through the helper only, never from an automation session
        why = gate.refusal()
        if why:
            if a["json"] and a["mode"] == "create":
                print(json.dumps({"ok": False, "error": "AutomationSession", "message": why}))
            print("nfua-restore: " + why, file=sys.stderr)
            return REFUSED
        from nfua_restore import client
        if a["mode"] == "create":
            return create(a)
        c = client.Client()
        if a["mode"] == "restore":
            s = info.scan(ctx, a["args"][0])
            cnt = s["counts"]
            if not confirm("Restore the system to %s (%s)? %d package(s) removed, %d put back, %d changed. The "
                           "computer has to restart." % (s["id"], s["point"].get("description"), cnt.get("removed", 0),
                                                         cnt.get("added", 0), cnt.get("changed", 0)), a["yes"]):
                print("nothing scheduled")
                return 1
            c.restore(a["args"][0])
            print("The restore runs at the next start. Restart the computer to begin (save your work first).")
            return 0
        if a["mode"] == "cancel-restore":
            print("Scheduled restore cancelled." if c.cancel_restore() else "No restore was scheduled.")
            return 0
        if a["mode"] == "delete":
            if not a["args"]:
                raise names.Invalid("--delete takes restore point ids")
            for i in a["args"]:
                names.check_id(i)
            if not confirm("Delete %d restore point(s)? This cannot be undone." % len(a["args"]), a["yes"]):
                print("nothing deleted")
                return 1
            r = c.delete(a["args"])
            print(json.dumps(r, indent=1))
            return 0 if not r.get("missing") else 1
        if a["mode"] in ("pin", "unpin"):
            m = c.pin(names.check_id(a["args"][0]), a["mode"] == "pin")
            print("%s is %s" % (m["id"], "pinned" if m["pinned"] else "not pinned"))
            return 0
        if a["mode"] == "configure":
            changes = {}
            for x in a["args"]:
                k, sep, v = x.partition("=")
                if not sep:
                    raise names.Invalid("--configure takes KEY=VALUE")
                changes[k] = config.parse_value(k, v)
            if not changes:
                raise names.Invalid("--configure takes KEY=VALUE")
            print(json.dumps(c.configure(config.check(changes)), indent=1))
            return 0
    except names.Invalid as e:
        print("nfua-restore: %s" % e, file=sys.stderr)
        return 2
    except engine.Failure as e:
        print("nfua-restore: %s" % e.message, file=sys.stderr)
        return 1
    except Exception as e:
        from nfua_restore import client
        if isinstance(e, client.ServiceError):
            print("nfua-restore: %s" % e.words(), file=sys.stderr)
            return REFUSED if e.kind in REFUSED_KINDS else 1
        raise
    return 2
