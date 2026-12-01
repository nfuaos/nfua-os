#!/usr/bin/env python3
"""Clock (NFUA OS): timers, a stopwatch, focus rounds and alarms.

    nfua-clock [--tab timer|stopwatch|focus|alarm]   open the window (or bring it up at that tab)
    nfua-clock --timer LENGTH [--label TEXT] [--paused]
                                start a timer (LENGTH: 5m, 90s, 1:30, 1h20m; a bare number = minutes)
    nfua-clock --stopwatch start|lap|stop|reset|toggle
    nfua-clock --focus start|stop|pause|resume|skip
    nfua-clock --stop [NAME|all|focus]
                                stop what rings: the sound stops, the notification goes, a finished
                                timer is dismissed (a running one by NAME is removed), focus stops
    nfua-clock --cancel [LABEL|all|focus]
                                cancel a timer by its name (none: the one that ends first)
    nfua-clock --pause LABEL | --resume LABEL | --plus LABEL [SECONDS]
    nfua-clock --alarm HH:MM [--label TEXT] [--days once|daily|weekdays|weekends|mon,tue,...]
    nfua-clock --list --json    timers, stopwatch, focus and alarms (read only)
    nfua-clock --status [--json] | --get KEY | --set KEY=VALUE
    nfua-clock --service        the background holder alone (no window)
    nfua-clock --resume-saved   at sign-in: start the holder only if a saved timer, focus round
                                or alarm needs it (reports what ended while it was not running)
    nfua-clock --quit           close the window and stop the background holder, waiting until it is
                                gone (running timers are kept; one that ends meanwhile is reported
                                as missed at the next start); prints {"was_running", "pid", "stopped"}
    nfua-clock --version

Everything that starts, stops or changes something is refused from an automation session.
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_clock import wire   # noqa: E402,F401  (finds the library)
from nfua_clock import APP, TABS, VERSION   # noqa: E402
from nfua_common import cli, config, instance, theme   # noqa: E402

SOCK = instance.socket_path(APP)


def fail(text, rc=cli.USAGE):
    print("%s: %s" % (APP, text), file=sys.stderr)
    return rc


def opt(args, name, default=None):
    if name in args:
        i = args.index(name)
        if i + 1 >= len(args) or args[i + 1].startswith("--"):
            raise SystemExit(fail("%s needs a value" % name))
        return args[i + 1]
    return default


def stopped_state():
    from nfua_clock import store
    st = {"visible": False, "holder": False}
    st.update(theme.status_fields("apps", has_light=True, setting=store.settings()["theme"]))
    st.update(store.make_engine().snapshot())
    return st


def start_holder():
    """Start the background holder (detached) and wait until it answers."""
    env = dict(os.environ)
    subprocess.Popen([sys.executable, os.path.join(HERE, "run.py"), "--service"], env=env,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, close_fds=True)
    end = time.monotonic() + 10
    while time.monotonic() < end:
        if instance.ask(SOCK, "PING", timeout=1) is not None:
            return True
        time.sleep(0.05)
    return False


def send(op, start=True):
    """Send one operation to the holder (started when needed); prints the JSON answer."""
    from nfua_clock import outputs
    why = outputs.gate()
    if why and op["op"] != "list":
        print(json.dumps({"done": False, "why": why}))
        return cli.REFUSED
    line = "CMD " + json.dumps(op, ensure_ascii=False)
    r = instance.ask(SOCK, line, timeout=5)
    if r is None and start:
        if not start_holder():
            return fail("the background holder did not start", cli.REFUSED)
        r = instance.ask(SOCK, line, timeout=5)
    if r is None:
        return fail("Clock is not running", cli.REFUSED)
    if r == "":
        return fail("the running Clock does not answer", cli.REFUSED)
    if r.startswith("OK"):
        body = r[3:].strip()
        print(body if body else json.dumps({"done": True}))
        return cli.OK
    print(json.dumps({"done": False, "why": r[4:] if r.startswith("ERR ") else r}))
    return cli.REFUSED


def parse_op(args):
    """The operation of an action flag, or None when there is none. Bad forms exit 2."""
    from nfua_clock import durations, engine
    if "--timer" in args:
        length = opt(args, "--timer")
        try:
            durations.parse(length)
        except ValueError as ex:
            raise SystemExit(fail(str(ex)))
        return {"op": "timer", "length": length, "label": opt(args, "--label"), "paused": "--paused" in args}
    if "--stopwatch" in args:
        what = opt(args, "--stopwatch")
        if what not in ("start", "lap", "stop", "reset", "toggle"):
            raise SystemExit(fail("--stopwatch start|lap|stop|reset|toggle"))
        return {"op": "stopwatch", "what": what}
    if "--focus" in args:
        what = opt(args, "--focus")
        if what not in ("start", "stop", "pause", "resume", "skip"):
            raise SystemExit(fail("--focus start|stop|pause|resume|skip"))
        return {"op": "focus", "what": what}
    if "--stop" in args:
        i = args.index("--stop")
        ref = args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("--") else None
        return {"op": "stop", "ref": ref}
    if "--cancel" in args:
        i = args.index("--cancel")
        ref = args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("--") else None
        return {"op": "cancel", "ref": ref}
    for flag, what in (("--pause", "pause"), ("--resume", "resume"), ("--plus", "plus")):
        if flag in args:
            i = args.index(flag)
            ref = opt(args, flag)
            op = {"op": "timer_action", "what": what, "ref": ref}
            if what == "plus" and i + 2 < len(args) and args[i + 2].isdigit():
                op["seconds"] = int(args[i + 2])
            return op
    if "--alarm" in args:
        try:
            hhmm = engine.parse_hhmm(opt(args, "--alarm"))
            days = engine.parse_days(opt(args, "--days", "once"))
        except ValueError as ex:
            raise SystemExit(fail(str(ex)))
        return {"op": "alarm", "time": hhmm, "label": opt(args, "--label"), "days": days}
    return None


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] == ["--version"]:
        print("%s %s" % (APP, VERSION))
        return 0
    if args[:1] == ["--status"] and args[1:] == ["--json"]:
        args = ["--status"]                       # the status is always JSON
    if args[:1] and args[0] in cli.HOOKS:
        from nfua_clock import outputs, store
        if args[0] == "--set" and outputs.gate():
            return fail(outputs.gate(), cli.REFUSED)
        return cli.run_hooks(args, APP, store.KEYS, SOCK, store.settings_path(), stopped=stopped_state,
                             strict=True, running=lambda: instance.lock_pid(APP))
    if "--list" in args:
        if "--json" not in args:
            return fail("--list needs --json (the only output form)")
        r = instance.ask(SOCK, 'CMD {"op": "list"}', timeout=5)
        if r and r.startswith("OK "):
            print(r[3:])
        else:
            from nfua_clock import store
            print(json.dumps(store.make_engine().snapshot(), ensure_ascii=False))
        return 0
    if args[:1] == ["--quit"]:
        # close the window and stop the holder; running timers stay saved (reported as missed
        # if they end before the next start). Waits until the process is gone.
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
    op = parse_op(args)
    if op is not None:
        return send(op)
    if args[:1] in (["--service"], ["--resume-saved"]):
        from nfua_clock import outputs, store
        if args[0] == "--resume-saved":
            if outputs.gate():
                return fail(outputs.gate(), cli.REFUSED)
            e = store.make_engine()
            if not (e.next_deadline() is not None or e.ringing()
                    or any(t["state"] == "running" for t in e.timers)):
                return 0
        if instance.ask(SOCK, "PING", timeout=2) is not None:
            return 0
        from nfua_common import scale
        scale.qt_scaling_off(APP)
        sys.argv[0] = APP
        from nfua_clock.ui import app
        return app.main(window=False)
    tab = opt(args, "--tab")
    if tab is not None and tab not in TABS:
        return fail("unknown tab %s (one of %s)" % (tab, ", ".join(TABS)))
    for a in args:
        if a.startswith("-") and a != "--tab":
            return fail("unknown argument %s (see --help)" % a)
    reply = instance.ask(SOCK, "SHOW\t" + (tab or ""), timeout=5)
    if reply:
        return 0
    if reply == "":
        return fail("the open Clock does not answer", 1)
    from nfua_common import scale
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    from nfua_clock.ui import app
    return app.main(tab, window=True)


if __name__ == "__main__":
    sys.exit(main())
