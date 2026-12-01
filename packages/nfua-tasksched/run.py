#!/usr/bin/env python3
"""Task Scheduler for this desktop.

    nfua-tasksched                      open Task Scheduler, or bring the open window to the front
    nfua-tasksched --select TASK        open it on a task (name, unit or id)
    nfua-tasksched --list [--json]      every task with its folder, status, triggers, next / last
                                        run and last result (no window; read-only)
    nfua-tasksched --create OPTIONS --dry-run
                                        print the unit files Create Task WOULD write (nothing
                                        is written; safe for scripts and sessions)
    nfua-tasksched --create OPTIONS     open the Create Task dialog filled in: the task is made
                                        only when the user presses OK
    nfua-tasksched --status             JSON: running, pid, task counts per folder, theme fields
    nfua-tasksched --get KEY | --set KEY=VALUE | --do refresh
    nfua-tasksched --quit               close the open window

--create OPTIONS: --name NAME --program PATH [--arguments TEXT] [--start-in DIR]
    [--description TEXT] [--trigger daily|weekly|monthly|once|boot|logon] [--time HH:MM]
    [--days Mon,Fri] [--months 1,7] [--monthdays 1,15,last] [--date YYYY-MM-DD] [--delay SPAN]
    [--repeat SPAN] [--random-delay SPAN] [--timeout SPAN] [--no-persistent] [--ac-power]
    [--disabled]                                 (SPAN as systemd writes it: 30s, 15min, 1h)

Not resident. A change to the schedule happens only when the user presses a button in the
window; every change is written to ~/.local/share/nfua/tasksched/changes.log with an undo hint.
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (finds the library)
from nfua_common import cli, config, embed, instance, paths, scale   # no Qt here

APP = wire.APP
SETTINGS = paths.config_dir(wire.FILES, "settings.json")
SOCK = instance.socket_path(APP)
KEYS = {"theme": cli.Word("follow", ("follow", "dark", "light"),
                          "View > Theme: follow the shell (apps key), or pin Dark / Light"),
        "actions_pane": cli.Bool(True, "View > Action Pane: the Actions pane on the right"),
        "refresh": cli.Action("read every task again (Refresh)")}
CREATE_VALUES = ("name", "program", "arguments", "start-in", "description", "trigger", "time", "days",
                 "months", "monthdays", "date", "delay", "repeat", "random-delay", "timeout", "author")
CREATE_FLAGS = ("no-persistent", "ac-power", "disabled", "dry-run")


def stopped_state():
    import model
    from nfua_common import theme
    st = {"visible": False}
    st.update(theme.status_fields("apps", has_light=True,
                                  setting=config.read(SETTINGS).get("theme", "follow")))
    try:
        st["counts"] = model.quick_counts()
    except Exception as e:                 # a status must answer
        st["error"] = repr(e)
    return st


def parse_create(args):
    opts = {}
    i = 0
    while i < len(args):
        a = args[i]
        if not a.startswith("--"):
            raise ValueError("unexpected %r" % a)
        k = a[2:]
        if "=" in k:
            k, v = k.split("=", 1)
            if k not in CREATE_VALUES:
                raise ValueError("unknown option --%s" % k)
            opts[k] = v
        elif k in CREATE_FLAGS:
            opts[k] = True
        elif k in CREATE_VALUES:
            if i + 1 >= len(args):
                raise ValueError("--%s needs a value" % k)
            opts[k] = args[i + 1]
            i += 1
        else:
            raise ValueError("unknown option --%s" % k)
        i += 1
    return opts


def list_tasks(as_json):
    import model
    from nfua_common import fmt
    s = model.scan()
    if as_json:
        print(json.dumps({"counts": s.counts(), "errors": s.errors, "tasks": [t.as_json() for t in s.tasks]},
                         indent=1))
        return 0

    def w(t):
        return ("%s %s" % (fmt.date(t), fmt.time(t, long=True))) if t else "-"
    for folder, tasks in s.by_folder().items():
        print("\\" + folder if folder else "\\ (Task Scheduler Library)")
        for t in tasks:
            print("  %-34s %-8s next %-20s last %-20s %s" % (t.name[:34], t.status, w(t.next_run), w(t.last_run),
                                                            t.last_result))
            print("      " + t.trigger_text)
    for e in s.errors:
        print("error: " + e, file=sys.stderr)
    return 0


def main():
    try:
        emb = embed.parse(sys.argv)           # Computer Management: --embed-into SLOT --embed-top TOP
    except ValueError as e:
        print(APP + ": %s" % e, file=sys.stderr)
        return 2
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] and args[0] in cli.HOOKS:
        wire.migrate()                    # once, before the first settings write in the new folder
        return cli.run_hooks(args, APP, KEYS, SOCK, SETTINGS,
                             stopped=stopped_state, strict=True, running=lambda: instance.lock_pid(APP))
    if args[:1] == ["--list"]:
        return list_tasks("--json" in args[1:])
    if args[:1] == ["--quit"]:
        instance.ask(SOCK, "QUIT", timeout=3)
        return 0
    select = create = None
    if args[:1] == ["--select"]:
        if len(args) < 2:
            print(APP + ": --select needs a task name", file=sys.stderr)
            return 2
        select = " ".join(args[1:])
    elif args[:1] == ["--create"]:
        import units
        import model
        try:
            opts = parse_create(args[1:])
            dry = opts.pop("dry-run", False)
            spec = units.spec_from_args({k: (v if v is not True else "1") for k, v in opts.items()})
        except ValueError as e:
            print(APP + ": %s" % e, file=sys.stderr)
            return 2
        if dry:
            for path, text in model.dry_run(spec):
                print("# ---- %s (would be written; nothing was)" % path)
                print(text)
            return 0
        create = spec
    elif args:
        print(APP + ": unknown argument %s (see --help)" % args[0], file=sys.stderr)
        return 2
    line = ("SELECT\t" + select) if select else ("CREATE\t" + json.dumps(create)) if create else "SHOW"
    reply = None if emb else instance.ask(SOCK, line, timeout=5)
    if reply:
        if reply.startswith("ERR"):
            print(APP + ": %s" % reply[4:], file=sys.stderr)
            return 1
        return 0
    if reply == "":
        print(APP + ": the open Task Scheduler does not answer", file=sys.stderr)
        return 1
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    import app
    return app.main(select=select, create=create, embed=emb)


if __name__ == "__main__":
    sys.exit(main())
