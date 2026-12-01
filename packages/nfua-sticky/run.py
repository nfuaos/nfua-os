#!/usr/bin/env python3
"""Sticky Notes (NFUA OS): small quick notes on the desktop.

    nfua-sticky                 bring up the open notes (none open: the notes list; no notes at
                                all: a new note)
    nfua-sticky --new [TEXT]    a new note (with TEXT in it)
    nfua-sticky --notes         the notes list (search, open, delete, recently deleted)
    nfua-sticky --restore       at sign-in: reopen the notes that were open (exits 0 with no tray
                                process when 0 open notes or restore is off); runs them in the fixed
                                user unit nfua-sticky-tray ("Sticky Notes (tray)") and ends
    nfua-sticky --list --json   every note as JSON (read only; also from an agent session)
    nfua-sticky --status | --get KEY | --set KEY=VALUE
    nfua-sticky --quit          save every note and stop (open notes come back at the next start)
    nfua-sticky --version

Settings (--get / --set): theme (follow / light / dark), colour (of a new note), tray, restore,
font_size. Everything that writes is refused from an agent session.
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_sticky import wire   # noqa: E402,F401  (finds the library)
from nfua_sticky import APP, VERSION   # noqa: E402
from nfua_common import cli, instance   # noqa: E402

SOCK = instance.socket_path(APP)


def fail(text, rc=cli.USAGE):
    print("%s: %s" % (APP, text), file=sys.stderr)
    return rc


def stopped_state():
    from nfua_sticky import store
    from nfua_common import theme
    notes, bad = store.load_all()
    st = {"visible_notes": 0, "tray": False, "saved_notes": sum(1 for d in notes if d["deleted"] is None),
          "open_at_start": sum(1 for d in notes if d["open"] and d["deleted"] is None),
          "recently_deleted": sum(1 for d in notes if d["deleted"] is not None), "unreadable": len(bad)}
    st.update(theme.status_fields("apps", has_light=True, setting=store.settings()["theme"]))
    return st


def start_gui(mode, text=""):
    from nfua_common import scale
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    from nfua_sticky.ui import app
    return app.main(mode, text)


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] == ["--version"]:
        print("%s %s" % (APP, VERSION))
        return 0
    from nfua_sticky import store
    if args[:1] == ["--status"] and args[1:] == ["--json"]:
        args = ["--status"]                       # the status is always JSON
    if args[:1] and args[0] in cli.HOOKS:
        if args[0] in ("--set", "--do") and store.gate():
            return fail(store.gate(), cli.REFUSED)
        return cli.run_hooks(args, APP, store.KEYS, SOCK, store.settings_path(), stopped=stopped_state,
                             strict=True, running=lambda: instance.lock_pid(APP))
    if "--list" in args:
        if "--json" not in args:
            return fail("--list needs --json (the only output form)")
        r = instance.ask(SOCK, "LISTJSON", timeout=5)
        print(r[3:] if r and r.startswith("OK ") else json.dumps(store.listing(), ensure_ascii=False))
        return 0
    if args[:1] == ["--quit"]:
        if store.gate():
            return fail(store.gate(), cli.REFUSED)
        pid = instance.lock_pid(APP)
        r = instance.ask(SOCK, "QUIT", timeout=3)
        gone = r is None
        end = time.monotonic() + 8
        while not gone and time.monotonic() < end:
            gone = instance.lock_pid(APP) is None
            if not gone:
                time.sleep(0.05)
        print(json.dumps({"was_running": r is not None or pid is not None, "pid": pid, "stopped": gone}))
        return cli.OK if gone else cli.REFUSED
    mode, text, line = "show", "", "SHOW"
    if args[:1] == ["--new"]:
        text = " ".join(args[1:])
        mode, line = "new", "NEW\t" + text.replace("\n", "\\n")
    elif args[:1] == ["--notes"] and len(args) == 1:
        mode, line = "list", "LIST"
    elif args[:1] == ["--restore"] and len(args) == 1:
        mode, line = "restore", "RESTORE"
    elif args:
        return fail("unknown argument %s (see --help)" % args[0])
    if store.gate():
        return fail(store.gate(), cli.REFUSED)
    reply = instance.ask(SOCK, line, timeout=5)
    if reply is not None:
        if reply.startswith("OK"):
            return 0
        return fail("the open Sticky Notes does not answer" if reply == "" else reply, cli.REFUSED)
    if mode == "restore":
        if not store.settings()["restore"]:
            return 0
        notes, _bad = store.load_all()
        if not any(d["open"] and d["deleted"] is None for d in notes):
            return 0                              # 0 open notes: exit 0 without starting Qt or the tray unit
        from nfua_sticky import unit
        if not unit.inside():                     # the sign-in start: hand over to the fixed unit
            ok, detail = unit.start([sys.executable, os.path.join(HERE, "run.py"), "--restore"])
            if ok:
                return 0
            print("%s: %s; starting here instead" % (APP, detail), file=sys.stderr)
    return start_gui(mode, text)


if __name__ == "__main__":
    sys.exit(main())
