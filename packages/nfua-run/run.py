#!/usr/bin/env python3
"""The Run box (Win+R).

    nfua-run [TEXT]            open the Run box (pre-filled with TEXT), or bring the open one
                               to the front (TEXT, when given, replaces its text)
    nfua-run --exec TEXT       resolve and run TEXT without the box: exit 0, or 1 with the error
                               line on stderr (for the start menu, Search, the Win+X menu)
    nfua-run --resolve TEXT    print what TEXT would run, as JSON; runs nothing (exit 1 when
                               nothing matches)
    nfua-run --table           the names table as JSON, every program entry resolved to the
                               command line that runs now (for Search; runs nothing)
    nfua-run --quit            close the open Run box
    nfua-run --status          JSON: open or not, pid, every setting (read only)
    nfua-run --get KEY         one setting as JSON
    nfua-run --set KEY VALUE   change a setting (KEY=VALUE too); keys: history, history_size,
                               autocomplete
    nfua-run --do clear_history   empty the history (also: nfua-run --clear-history)

The box is not resident: it starts on demand (about 60-100 ms to a visible window) and ends
when it closes. A second start hands its request to the open box over a local socket without
loading Qt. NFUA_RUN_DRYRUN=<file> (tests): nothing is ever started, launches are written there.
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import wire                                           # noqa: E402  (finds the library first)
from nfua_common import cli, instance, scale          # noqa: E402  standard library only: no Qt here

import launch                                         # noqa: E402

APP = wire.APP
SOCK = wire.socket_path()                             # $XDG_RUNTIME_DIR/nfua-run-UID.sock or $NFUA_RUN_SERVER


def text_arg(args, flag):
    i = args.index(flag)
    rest = args[i + 1:]
    if not rest:
        print(APP + ": %s needs the text to run" % flag, file=sys.stderr)
        return None
    return " ".join(rest)


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    wire.migrate()                                    # once: the former settings folder, copied
    if args[:1] == ["--resolve"] or args[:1] == ["--exec"]:
        text = text_arg(args, args[0])
        if text is None:
            return 2
        import resolver
        r = resolver.resolve(text)
        if args[0] == "--resolve":
            print(json.dumps(r, indent=1, ensure_ascii=False))
            return 0 if r["ok"] else 1
        if not r["ok"]:
            print(APP + ": %s" % r["message"].replace("\n", " "), file=sys.stderr)
            return 1
        done, err = launch.start(r)
        if not done:
            print(APP + ": %s" % err, file=sys.stderr)
            return 1
        return 0
    if args[:1] == ["--table"]:
        import resolver
        print(json.dumps(resolver.table(), indent=1, ensure_ascii=False))
        return 0
    if args[:1] == ["--clear-history"]:
        args = ["--do", "clear_history"]
    if args[:1] and args[0] in cli.HOOKS:
        import hooks
        return cli.run_hooks(args, APP, hooks.KEYS, SOCK, hooks.config_file(),
                             write=hooks.write_setting, stopped=hooks.stopped_state,
                             do=hooks.do, strict=True)
    if args[:1] == ["--quit"]:
        instance.ask(SOCK, "QUIT", timeout=3)
        return 0
    if args[:1] and args[0].startswith("--"):
        print(APP + ": unknown option %s (see --help)" % args[0], file=sys.stderr)
        return 2
    text = " ".join(args) if args else None
    reply = instance.ask(SOCK, "SHOW\t%s" % ("" if text is None else "=" + text), timeout=3)
    if reply:
        return 0
    if reply == "":
        print(APP + ": the open Run box does not answer", file=sys.stderr)
        return 1
    # Qt's own 2x scaling is turned off so text is drawn 1:1 in device pixels (hard pixels);
    # the box scales its own metrics by the factor the session asked Qt for (NFUA_RUN_SCALE).
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    import app
    return app.main(text)


if __name__ == "__main__":
    sys.exit(main())
