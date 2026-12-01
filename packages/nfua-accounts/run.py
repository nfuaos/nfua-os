#!/usr/bin/env python3
"""User Accounts for this PC: Control Panel User Accounts (nusrmgr.cpl), the netplwiz dialog
(control userpasswords2) and Local Users and Groups (lusrmgr.msc), on AccountsService + polkit.

    nfua-accounts                          User Accounts (Control Panel)
    nfua-accounts --page PAGE [NAME]       home | manage | create | user | name | password | picture | type | delete
    nfua-accounts --netplwiz               the User Accounts dialog (netplwiz, control userpasswords2)
    nfua-accounts --account NAME           that account's page (NAME = you: User Accounts home)
    nfua-accounts --lusrmgr [users|groups] Local Users and Groups (lusrmgr.msc)
    nfua-accounts --lusrmgr [users|groups] --embed-into SLOT --embed-top TOP
                                           the same inside Computer Management (its window ids; no
                                           single instance, no saved window place)
    nfua-accounts --dialog WHAT [NAME]     one dialog in its own process, for Settings > Accounts:
                                           password | add | type | remove | picture | name | autologin
                                           exit 0 = changed, 1 = not changed or refused, 2 = usage
    nfua-accounts --list [--json]          accounts, groups, automatic sign-in, the gate (read-only)
    nfua-accounts --autologin status       the effective automatic sign-in (read-only)
    nfua-accounts --autologin on USER|off --yes    change it (polkit asks; refused from an automation session)
    nfua-accounts --plan VERB ARGS...      what a change would check and send, without sending it:
                                           create DISPLAY LOGIN [standard|administrator] | delete NAME
                                           [delete|leave|keep] | name NAME TEXT | rename NAME NEW | type NAME
                                           standard|administrator | password NAME [empty] | disable NAME |
                                           enable NAME | autologin NAME|off | never-expires NAME yes|no
    nfua-accounts --changes [--json]       the change journal; --undo ID --yes undoes one
    nfua-accounts --status | --get KEY | --set KEY=VALUE | --do refresh | --quit

Nothing changes without a click (or --yes) AND polkit's password prompt. A copy started from an
automation session only shows: every change path refuses there."""

import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: E402  (finds the library)
from nfua_common import cli, config, embed, instance   # noqa: E402  (no Qt here)

APP = wire.APP
SOCK = instance.socket_path(APP)
KEYS = {"theme": cli.Word("follow", ("follow", "dark", "light"),
                          "View > Theme: follow the shell (apps key), or pin Dark / Light"),
        "show_all_groups": cli.Bool(False, "Local Users and Groups: View > Show all groups (personal and daemon groups)"),
        "show_system_accounts": cli.Bool(False, "Local Users and Groups: View > Show system accounts"),
        "refresh": cli.Action("read the accounts again (Refresh)")}
PAGES = ("home", "manage", "create", "user", "name", "password", "picture", "type", "delete")
DIALOGS = ("password", "add", "type", "remove", "picture", "name", "autologin")


def usage(text):
    print("%s: %s (see --help)" % (APP, text), file=sys.stderr)
    return 2


def stopped_state():
    from nfua_common import theme
    st = {"visible": False}
    st.update(theme.status_fields("apps", has_light=True,
                                  setting=config.read(wire.config_dir("settings.json")).get("theme", "follow")))
    return st


def list_accounts(as_json):
    import accounts as A
    import autologin as AL
    import changes as C
    import helperclient
    bus = A.Bus()
    st = A.read_state(bus)
    try:
        helper = helperclient.installed(bus)
    except A.AccountsError:
        helper = False
    out = st.to_json()
    out["groups"] = [g.to_json() for g in st.groups]
    out["autologin"] = AL.status(st)
    out["helper_installed"] = helper
    why = C.gate(bus)
    out["read_only"] = why is not None
    out["read_only_reason"] = why
    if as_json:
        print(json.dumps(out, indent=1, ensure_ascii=False))
        return 0 if st.accounts_ok else 1
    print("Accounts on this PC%s:" % (" (stand-in)" if st.stand_in else ""))
    for u in st.users:
        print("  %-16s %-24s %-14s %-20s%s%s" % (u.name, u.display[:24], "Administrator" if u.admin else "Standard user",
                                               u.password_text, "  signed in" if u.signed_in else "",
                                               "  (you)" if u.me else ""))
    a = out["autologin"]
    print("Automatic sign-in: %s%s" % (a["effective_user"] or "off",
                                       " (from %s)" % a["from"] if a["from"] else ""))
    if a["blockers"]:
        print("  set outside AccountsService in: %s" % ", ".join(a["blockers"]))
    print("Accounts helper (groups, Keep Files): %s" % ("installed" if helper else "not installed"))
    if why:
        print("Read-only: %s" % why)
    for e in st.errors:
        print("Note: %s" % e)
    return 0 if st.accounts_ok else 1


def autologin_cmd(args):
    import accounts as A
    import autologin as AL
    import changes as C
    import rules
    if not args or args[0] == "status":
        st = A.read_state(A.Bus())
        print(json.dumps(AL.status(st), indent=1))
        return 0
    yes = "--yes" in args
    args = [a for a in args if a != "--yes"]
    if args[0] == "on" and len(args) == 2:
        target = args[1]
    elif args[0] == "off" and len(args) == 1:
        target = None
    else:
        return usage("--autologin status | on USER | off")
    ch = C.Changes()
    try:
        st = ch.state()
    except C.Refused as e:
        print(str(e), file=sys.stderr)
        return 1
    if target:
        u = st.user(target)
        if u is None:
            print("There is no account called %s." % target, file=sys.stderr)
            return 1
        v = rules.autologin(st, u, True)
    else:
        v = rules.Verdict(level="confirm", warning="Ask for a user name and password when this PC starts?")
    if v.warning and not yes:
        print(v.warning)
        print("Add --yes to go ahead (polkit will ask for the password).")
        return 1
    try:
        r = ch.set_autologin(target)
    except C.Refused as e:
        print(str(e), file=sys.stderr)
        return 1
    except C.Failed as e:
        print("Not changed: %s" % e, file=sys.stderr)
        return 1
    print(r.note or "Done. Takes effect the next time the PC starts.")
    return 0


def plan_cmd(args):
    """--plan: rules verdict + the calls, never sent."""
    import accounts as A
    import changes as C
    import rules
    if not args:
        return usage("--plan needs a verb")
    ch = C.Changes(plan=True)
    st = ch.state()
    verb, rest = args[0], args[1:]
    verdict = None
    try:
        if verb == "create" and len(rest) in (2, 3):
            t = A.ADMINISTRATOR if (rest[2:] or ["standard"])[0] == "administrator" else A.STANDARD
            r = ch.create(rest[0], rest[1], t, password="plan-only" if t else None)
            if t:
                verdict = rules.Verdict(level="typed", typed=rest[1], warning="Make %s an administrator?" % rest[0])
        elif verb == "delete" and len(rest) in (1, 2):
            files = (rest[1:] or ["delete"])[0]
            u = st.user(rest[0])
            verdict = (rules.keep_files(st, u, ch.helper_installed()) if files == "keep"
                       else rules.delete(st, u, files == "delete")) if u else None
            r = ch.delete(rest[0], files)
        elif verb == "name" and len(rest) == 2:
            r = ch.set_real_name(rest[0], rest[1])
        elif verb == "rename" and len(rest) == 2:
            u = st.user(rest[0])
            verdict = rules.rename(st, u) if u else None
            r = ch.set_user_name(rest[0], rest[1])
        elif verb == "type" and len(rest) == 2:
            t = A.ADMINISTRATOR if rest[1] == "administrator" else A.STANDARD
            u = st.user(rest[0])
            verdict = rules.set_type(st, u, t) if u else None
            r = ch.set_account_type(rest[0], t)
        elif verb == "password" and len(rest) in (1, 2):
            empty = rest[1:] == ["empty"]
            u = st.user(rest[0])
            verdict = rules.password(st, u, empty=empty) if u else None
            r = ch.set_password(rest[0], None if empty else "plan-only")
        elif verb in ("disable", "enable") and len(rest) == 1:
            u = st.user(rest[0])
            verdict = rules.set_locked(st, u, verb == "disable") if u else None
            r = ch.set_locked(rest[0], verb == "disable")
        elif verb == "autologin" and len(rest) == 1:
            u = st.user(rest[0]) if rest[0] != "off" else None
            verdict = rules.autologin(st, u, True) if u else None
            r = ch.set_autologin(None if rest[0] == "off" else rest[0])
        elif verb == "never-expires" and len(rest) == 2:
            r = ch.set_expiry(rest[0], never_expires=rest[1] == "yes",
                              current={"min": 0, "max": -1, "warn": 7, "inactive": -1})
        else:
            return usage("unknown --plan verb or wrong arguments: %s" % " ".join(args))
    except C.Refused as e:
        print(json.dumps({"verb": verb, "refused": str(e)}, indent=1, ensure_ascii=False))
        return 1
    out = r.to_json()
    out["calls"] = [c.replace("plan-only", "…") for c in out["calls"]]
    if verdict is not None:
        out["verdict"] = verdict.to_json()
    out["gate"] = ch.gate()
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0


def changes_cmd(args):
    import changes as C
    entries = C.read_journal()
    if "--json" in args:
        print(json.dumps(entries, indent=1, ensure_ascii=False))
        return 0
    if not entries:
        print("No changes made with User Accounts yet.")
    for e in entries:
        print("%4d  %s  %-10s %-14s %s -> %s%s" % (e.get("id", 0), e.get("time", ""), e.get("verb", ""),
                                                   e.get("user", ""), e.get("before"), e.get("after"),
                                                   "  (undone)" if e.get("undone") else ""))
    return 0


def undo_cmd(args):
    import changes as C
    yes = "--yes" in args
    args = [a for a in args if a != "--yes"]
    if len(args) != 1 or not args[0].isdigit():
        return usage("--undo ID --yes")
    if not yes:
        for e in C.read_journal():
            if e.get("id") == int(args[0]):
                print("Undo change %d (%s of %s: %s -> %s)? Add --yes to go ahead (polkit will ask)."
                      % (e["id"], e.get("verb"), e.get("user"), e.get("after"), e.get("before")))
                return 1
        print("There is no change %s." % args[0], file=sys.stderr)
        return 1
    try:
        C.Changes().undo(int(args[0]))
    except C.Refused as e:
        print(str(e), file=sys.stderr)
        return 1
    except C.Failed as e:
        print("Not changed: %s" % e, file=sys.stderr)
        return 1
    print("Undone.")
    return 0


def main(argv):
    args = list(argv)
    wire.migrate()                          # once: the old settings folder to ~/.config/nfua/accounts
    try:
        spec = embed.parse(args)            # Computer Management: --embed-into SLOT --embed-top TOP
    except ValueError as e:
        return usage(str(e))
    if spec is not None:
        if not args or args[0] != "--lusrmgr":
            return usage("--embed-into goes with --lusrmgr only")
        node = args[1] if len(args) > 1 else "users"
        if node not in ("users", "groups") or len(args) > 2:
            return usage("--lusrmgr [users|groups] --embed-into SLOT --embed-top TOP")
        from nfua_common import scale
        scale.qt_scaling_off(APP)
        import app
        return app.main("LUSRMGR\t" + node, embed=spec)
    if args and args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if args and args[0] == "--list":
        return list_accounts("--json" in args)
    if args and args[0] == "--autologin":
        return autologin_cmd(args[1:])
    if args and args[0] == "--plan":
        return plan_cmd(args[1:])
    if args and args[0] == "--changes":
        return changes_cmd(args[1:])
    if args and args[0] == "--undo":
        return undo_cmd(args[1:])
    if args and args[0] == "--quit":
        r = instance.ask(SOCK, "QUIT")
        for old in wire.old_sockets():      # a copy still running under the old name
            r = instance.ask(old, "QUIT") if r is None else r
        return 0 if r is not None else 1
    if args and args[0] == "--dialog":
        if len(args) < 2 or args[1] not in DIALOGS:
            return usage("--dialog %s [NAME]" % "|".join(DIALOGS))
        import app
        return app.dialog_main(args[1], args[2] if len(args) > 2 else None)
    rc = cli.run_hooks(args, APP, KEYS, SOCK, wire.config_dir("settings.json"), stopped=stopped_state)
    if rc is not None:
        return rc
    line = "PAGE\thome\t"
    if args and args[0] == "--page":
        if len(args) < 2 or args[1] not in PAGES:
            return usage("--page %s [NAME]" % "|".join(PAGES))
        line = "PAGE\t%s\t%s" % (args[1], args[2] if len(args) > 2 else "")
    elif args and args[0] == "--account":
        if len(args) != 2:
            return usage("--account NAME")
        line = "PAGE\tuser\t%s" % args[1]
    elif args and args[0] == "--netplwiz":
        line = "NETPLWIZ"
    elif args and args[0] == "--lusrmgr":
        node = args[1] if len(args) > 1 else "users"
        if node not in ("users", "groups"):
            return usage("--lusrmgr [users|groups]")
        line = "LUSRMGR\t" + node
    elif args:
        return usage("unknown option %s" % args[0])
    reply = instance.ask(SOCK, line)
    if reply is None:
        for old in wire.old_sockets():      # a copy started under the old name, until its restart
            reply = instance.ask(old, line)
            if reply is not None:
                break
    if reply is not None and reply.startswith("OK"):
        return 0
    if reply == "":
        print("%s: the running copy does not answer" % APP, file=sys.stderr)
        return 1
    import app
    return app.main(line)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
