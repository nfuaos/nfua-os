#!/usr/bin/env python3
"""Resource Monitor (NFUA OS): CPU, memory, disk and network use per process, live.

    nfua-resmon [--tab overview|cpu|memory|disk|network]
                                open it (or bring the open window up at that tab)
    nfua-resmon --list --json [--tab TAB[,TAB...]] [--interval S] [--filter PID,...]
                                one snapshot without a window (read only)
    nfua-resmon --plan end|end-tree|suspend|resume PID
                                what an action would do (JSON), nothing is changed
    nfua-resmon --end PID | --end-tree PID | --suspend PID | --resume PID [--yes]
                                the action itself (refused from an automation session; a protected
                                process needs --yes after reading the warning)
    nfua-resmon --status | --get KEY | --set KEY=VALUE | --do refresh
    nfua-resmon --quit          close the open window
    nfua-resmon --version
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_resmon import wire   # noqa: E402,F401  (finds the library)
from nfua_resmon import APP, TABS, VERSION   # noqa: E402
from nfua_common import cli, config, instance, theme   # noqa: E402

SOCK = instance.socket_path(APP)
KEYS = {
    "graph_size": cli.Word("medium", ("large", "medium", "small"), "size of the graphs (Views menu)"),
    "theme": cli.Word("follow", ("follow", "light", "dark"), "look: follow the apps setting, or pinned light / dark (View > Theme)"),
    "refresh": cli.Action("read everything again now"),
}
ACTION_FLAGS = {"--end": "end", "--end-tree": "end-tree", "--suspend": "suspend", "--resume": "resume"}


def cfg_path():
    return config.path(APP, "settings.json")


def stopped_state():
    st = {"visible": False}
    setting = config.read(cfg_path()).get("theme", "follow")
    st.update(theme.status_fields("apps", has_light=True, setting=setting))
    return st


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


def parse_tabs(text):
    tabs = [t.strip().lower() for t in text.split(",") if t.strip()]
    bad = [t for t in tabs if t not in TABS]
    if bad:
        raise SystemExit(fail("unknown tab %s (one of %s)" % (", ".join(bad), ", ".join(TABS))))
    return tabs


def parse_pid(text):
    try:
        pid = int(text)
        if pid > 0:
            return pid
    except (TypeError, ValueError):
        pass
    raise SystemExit(fail("not a process number: %r" % text))


def do_action(action, pid, yes):
    from nfua_resmon import actions, details, sampler
    try:
        comm, _argv, warning = actions.check(pid, action=action)
    except actions.Refused as e:
        print(json.dumps({"action": action, "pid": pid, "done": False, "why": str(e)}))
        return cli.REFUSED
    if warning and not yes:
        print(json.dumps({"action": action, "pid": pid, "done": False, "warning": warning,
                          "why": "protected: run again with --yes to go ahead"}))
        return cli.REFUSED
    ident = actions.identity(pid)
    if ident is None:
        print(json.dumps({"action": action, "pid": pid, "done": False,
                          "why": "Process %d has already ended." % pid}))
        return cli.REFUSED
    start = ident[0]
    targets = [(pid, start)]
    if action == "end-tree":
        s = sampler.Sampler()
        s.tick(("procs",))
        by_pid = {p.pid: p for p in s.live()}
        targets = [(c, by_pid[c].start) for c in details.children(by_pid, pid) if c in by_pid] + targets
    fn = {"end": actions.end, "end-tree": actions.end, "suspend": actions.suspend,
          "resume": actions.resume}[action]
    errors = {}
    for p, st in targets:
        try:
            e = fn(p, st)
        except actions.Refused as ex:
            e = str(ex)
        if e:
            errors[p] = e
    if action in ("end", "end-tree"):
        import time
        end = time.monotonic() + 2.0
        while time.monotonic() < end and any(actions.alive(p, st) for p, st in targets):
            time.sleep(0.05)
        for p, st in targets:
            if actions.alive(p, st):
                try:
                    actions.kill(p, st)
                except actions.Refused:
                    pass
    print(json.dumps({"action": action, "pid": pid, "image": comm, "targets": [p for p, _ in targets],
                      "done": not errors, "errors": errors}))
    return cli.OK if not errors else cli.REFUSED


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] == ["--version"]:
        print("%s %s" % (APP, VERSION))
        return 0
    if args[:1] and args[0] in cli.HOOKS:
        return cli.run_hooks(args, APP, KEYS, SOCK, cfg_path(), stopped=stopped_state, strict=True,
                             running=lambda: instance.lock_pid(APP))
    if "--list" in args:
        if "--json" not in args:
            return fail("--list needs --json (the only output form)")
        from nfua_resmon import listing
        tabs = parse_tabs(opt(args, "--tab", ",".join(TABS)))
        try:
            interval = float(opt(args, "--interval", "1"))
        except ValueError:
            return fail("--interval needs seconds")
        interval = max(0.2, min(10.0, interval))
        flt = opt(args, "--filter")
        pids = {parse_pid(x) for x in flt.split(",") if x.strip()} if flt else None
        print(listing.dumps(listing.snapshot(tabs, interval, pids)))
        return 0
    if args[:1] == ["--plan"]:
        if len(args) != 3 or args[1] not in ACTION_FLAGS.values():
            return fail("--plan end|end-tree|suspend|resume PID")
        from nfua_resmon import actions, sampler
        by_pid = None
        if args[1] == "end-tree":
            s = sampler.Sampler()
            s.tick(("procs",))
            by_pid = {p.pid: p for p in s.live()}
        print(json.dumps(actions.plan(args[1], parse_pid(args[2]), procs_by_pid=by_pid), indent=1))
        return 0
    if args[:1] and args[0] in ACTION_FLAGS:
        if len(args) < 2 or any(a not in ("--yes",) for a in args[2:]):
            return fail("%s PID [--yes]" % args[0])
        return do_action(ACTION_FLAGS[args[0]], parse_pid(args[1]), "--yes" in args)
    if args[:1] == ["--quit"]:
        instance.ask(SOCK, "QUIT", timeout=3)
        return 0
    tab = opt(args, "--tab")
    if tab is not None:
        tab = parse_tabs(tab)[0] if tab else None
    for i, a in enumerate(args):
        if a.startswith("-") and a != "--tab":
            return fail("unknown argument %s (see --help)" % a)
    reply = instance.ask(SOCK, "SHOW\t" + (tab or ""), timeout=5)
    if reply:
        return 0
    if reply == "":
        return fail("the open Resource Monitor does not answer", 1)
    from nfua_common import scale
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    from nfua_resmon.ui import app
    return app.main(tab)


if __name__ == "__main__":
    sys.exit(main())
