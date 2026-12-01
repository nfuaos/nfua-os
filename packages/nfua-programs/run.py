#!/usr/bin/env python3
"""Uninstall a program ("Uninstall or change a program").

    nfua-programs                  open the window, or bring the open one to the front
    nfua-programs --select NAME    open with that program selected (a name, part of one, a
                                   package name, or a row key such as deb:htop)
    nfua-programs --list [--tools | --all]
                                   print the installed programs (--tools: with the tools you
                                   installed; --all: with those and the system components)
    nfua-programs --simulate NAME  print what uninstalling NAME would do. A simulation only:
                                   nothing is changed, and nothing can be uninstalled this way
    nfua-programs --status         JSON: running or not, pid, counts by kind, protected count
    nfua-programs --get KEY | --set KEY VALUE | --do refresh
    nfua-programs --quit           close the open window (refused while an uninstall runs)

Not resident. Uninstalling happens only in the window, after a simulation and a confirmation.
"""

import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire                                         # noqa: E402  (puts nfua_common on the path)
from nfua_common import cli, config, fmt, instance, scale    # noqa: E402  (standard library only)

APP, SOCK, KEYS = wire.APP, wire.SOCK, wire.KEYS


def scan(session=False):
    import inventory
    import protect
    inv = inventory.scan()
    prot = protect.Protection(inv)
    if session:
        prot.read_session()
    prot.mark()
    return inv, prot


def stopped_state():
    from nfua_common import theme
    st = {"visible": False}
    st.update(theme.status_fields("apps", has_light=True))
    try:
        inv, prot = scan()
        st.update(inv.counts())
        st["protected_set"] = prot.summary()
    except Exception as e:                 # a status must answer, whatever the package tools say
        st["error"] = repr(e)
    return st


def print_list(tools_too, everything):
    inv, prot = scan(session=True)
    rows = [p for p in inv.programs if everything or not (p.system or (p.tool and not tools_too))]
    rows.sort(key=lambda p: p.name.lower())
    import cpucheck
    chk = cpucheck.Checker()
    for p in rows:
        p.cpu_gap = chk.gap(p)
        print("%-40s  %-24s  %-10s  %10s  %-28s %s" % (
            p.name[:40], p.publisher[:24], fmt.date(p.installed) if p.installed else "",
            fmt.size(p.size) if p.size else "", p.version[:28],
            "  ".join(w for w in ("tool" if p.tool else "", "protected" if p.protected else "",
                                  p.cpu_gap["text"] if p.cpu_gap else "") if w)))
    c = inv.counts()
    print("%d programs%s%s" % (c["programs"], (", %d tools" % c["tools"]) if tools_too or everything else "",
                              (" and %d system components" % c["system_components"]) if everything else ""))
    return 0


def print_simulation(text):
    import uninstall
    inv, prot = scan(session=True)
    p = inv.find(text)
    if p is None:
        print("nfua-programs: no installed program matches %r" % text, file=sys.stderr)
        return 1
    limit = int(cli.effective(KEYS, config.read(wire.settings_file()))["max_also_removed"])
    patches = uninstall.patched_packages()
    pl = uninstall.plan(p, inv, prot, limit, patches, uninstall.baseline_orphans() if p.kind == "deb" else None)
    print("%s  (%s)" % (p.name, p.key))
    if pl.sim is not None:
        print("simulation: " + " ".join(pl.sim.command))
    if not pl.ok:
        print("REFUSED")
        for head, details in pl.refused:
            print("  " + head)
            for d in details:
                print("      " + d)
        return 0
    print("would be uninstalled" + (" by its own uninstaller: " + " ".join(pl.handoff) if pl.handoff else ""))
    for n, v, s in pl.also:
        print("  also removes: %s %s (%s)" % (n, v, fmt.size(s)))
    for path, what in pl.trash:
        print("  to the Trash: %s (%s)" % (path, what))
    for path, why in pl.kept:
        print("  stays: %s (%s)" % (path, why))
    if pl.freed:
        print("  space freed: " + fmt.size(pl.freed))
    if pl.orphans:
        print("  no longer needed afterwards (stay installed): " + " ".join(pl.orphans))
    for note in pl.notes:
        print("  note: " + note)
    return 0


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    wire.migrate()          # once: the old settings + the user's protected.toml, the old logs
    if args[:1] and args[0] in cli.HOOKS:
        return cli.run_hooks(args, APP, KEYS, SOCK, wire.settings_file(), stopped=stopped_state, strict=True,
                             running=lambda: instance.lock_pid(APP))
    if args[:1] == ["--list"]:
        return print_list("--tools" in args, "--all" in args)
    if args[:1] == ["--simulate"]:
        if len(args) < 2:
            print("nfua-programs: --simulate needs a program name", file=sys.stderr)
            return 2
        return print_simulation(" ".join(args[1:]))
    if args[:1] == ["--quit"]:
        r = instance.ask(SOCK, "QUIT", timeout=3)
        if r and r.startswith("ERR"):
            print("nfua-programs: %s" % r[4:], file=sys.stderr)
            return 1
        return 0
    select = None
    if args[:1] == ["--select"]:
        if len(args) < 2:
            print("nfua-programs: --select needs a program name", file=sys.stderr)
            return 2
        select = " ".join(args[1:])
    elif args:
        print("nfua-programs: unknown argument %s (see --help)" % args[0], file=sys.stderr)
        return 2
    # starting=False: when nobody listens this returns at once (the default would keep trying
    # for 10 s, i.e. every cold start would wait 10 s). A copy that is still starting is found
    # in app.main through the lock, and gets the request by hand_over.
    reply = instance.deliver(SOCK, ("SELECT\t" + select) if select else "SHOW", starting=False)
    if reply and not reply.startswith("BUSY"):          # BUSY: that window is leaving; start a new one
        if reply.startswith("ERR"):
            print("nfua-programs: %s" % reply[4:], file=sys.stderr)
            return 1
        return 0
    if reply == "":
        print(instance.hung_text(APP), file=sys.stderr)
        return 1
    # Qt's own 2x scaling off: text 1:1 in device pixels (hard pixels); the window scales its
    # own sizes by the session's factor (NFUA_PROGRAMS_SCALE).
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    import app
    rc = app.main(select)
    # The window is closed, its state saved and the workers have ended (app.main). Leave without
    # taking the interpreter and Qt apart object by object: that order is not ours to choose,
    # and with a thread still inside a package-tool call it ends in a native crash.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)


if __name__ == "__main__":
    sys.exit(main())
