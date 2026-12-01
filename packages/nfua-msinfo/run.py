#!/usr/bin/env python3
"""System Information, read-only.

    nfua-msinfo                      open System Information, or bring the open window up
    nfua-msinfo --category NAME      open (or switch the open window) at a category, e.g.
                                     "Components", "Display", "Environment Variables"
    nfua-msinfo --export FILE [--category NAME]
                                     write the report as text (the classic File > Export layout)
                                     without a window; the whole tree or one category
    nfua-msinfo --list               the category tree
    nfua-msinfo --status             JSON: running or not, pid, category shown, theme
    nfua-msinfo --do refresh         View > Refresh in the open window
    nfua-msinfo --quit               close the open window

Never changes anything: no root, no network, secret-looking environment values hidden.
"""

import os
import pwd
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (finds the library)
from nfua_common import cli, instance, scale, theme      # standard library only: no Qt here

APP = wire.APP
SOCK = instance.socket_path(APP)
KEYS = {"refresh": cli.Action("read everything again (View > Refresh)")}


def stopped_state():
    st = {"visible": False}
    st.update(theme.status_fields("apps", has_light=True))
    return st


def opt(args, name):
    if name in args:
        i = args.index(name)
        if i + 1 >= len(args):
            print("nfua-msinfo: %s needs a value" % name, file=sys.stderr)
            sys.exit(2)
        return args[i + 1]
    return None


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] and args[0] in cli.HOOKS:
        return cli.run_hooks(args, APP, KEYS, SOCK, None, stopped=stopped_state, strict=True,
                             running=lambda: instance.lock_pid(APP))
    import info
    if args[:1] == ["--list"]:
        for path, _p in info.walk(info.tree()):
            print("  " * (len(path) - 1) + path[-1])
        return 0
    if args[:1] == ["--quit"]:
        instance.ask(SOCK, "QUIT", timeout=3)
        return 0
    category = opt(args, "--category")
    path = None
    if category:
        path, _p = info.find_page(category)
        if not path:
            print("nfua-msinfo: no category %r (see --list)" % category, file=sys.stderr)
            return 2
    if args[:1] == ["--export"]:
        fn = opt(args, "--export")
        text = info.export_text(info.Src(), info.tree(), path)
        if fn == "-":
            sys.stdout.write(text)
        else:
            with open(fn, "w", encoding="utf-8") as f:
                f.write(text)
        return 0
    known = {"--category"}
    for i, a in enumerate(args):
        if a.startswith("-") and a not in known:
            print("nfua-msinfo: unknown argument %s (see --help)" % a, file=sys.stderr)
            return 2
    reply = instance.ask(SOCK, "SHOW\t" + (category or ""), timeout=5)
    if reply:
        return 0
    if reply == "":
        print("nfua-msinfo: the open System Information does not answer", file=sys.stderr)
        return 1
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    import app
    return app.main(category)


if __name__ == "__main__":
    sys.exit(main())
