#!/usr/bin/env python3
"""nfua-cad: the Ctrl+Alt+Del screen (emergency page over everything).

    nfua-cad --show            show the page (what Ctrl+Alt+Del runs); starts the resident when
                               it is not running
    nfua-cad --hide            hide it
    nfua-cad --status          JSON: running, shown, mode, timings, counts, settings
    nfua-cad --list [--json]   the client windows now: process, answering _NET_WM_PING or not,
                               protected or not, Wine game group (read-only, ~0.4 s)
    nfua-cad --get KEY | --set KEY=VALUE [KEY=VALUE ...] | --keys
    nfua-cad --daemon          start the resident without showing it (autostart)
    nfua-cad --quit | --restart

Nothing but `--show` / `--daemon` imports Qt.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from nfua_cad import wire                                 # noqa: E402  (library path first)
from nfua_common import cli, instance, theme              # noqa: E402

APP = wire.APP
USAGE = ("usage: nfua-cad --show | --hide | --status | --list [--json] | --get K | --set K=V | --keys | "
         "--daemon | --quit | --restart")


def ask(line, timeout=3.0):
    """Ask the resident; during the switch-over an old copy (old socket name) answers too."""
    r = instance.ask(wire.SOCK, line, timeout=timeout)
    if r is None and wire.OLD_SOCK and os.path.exists(wire.OLD_SOCK) and not os.path.islink(wire.OLD_SOCK):
        r = instance.ask(wire.OLD_SOCK, line, timeout=timeout)
    return r


def stopped():
    return {"visible": False, "config_file": wire.config_file(), "socket": wire.SOCK, **theme.status_fields("shell")}


def start_daemon(show):
    from nfua_common import restart
    argv = [sys.executable, os.path.realpath(__file__), "--daemon"] + (["--show"] if show else [])
    restart.start_detached(argv, restart.clean_env(os.environ))


def show():
    r = ask("SHOW cli", timeout=3.5)
    if r is None:
        if instance.lock_pid(APP):
            r = instance.hand_over(wire.SOCK, "SHOW cli", wait=5)
            return 0 if r else 1
        start_daemon(True)
        return 0
    if r == "":
        print(instance.hung_text(APP), file=sys.stderr)
        return 1
    if not r.startswith("OK"):
        print("nfua-cad: %s" % r, file=sys.stderr)
        return 1
    return 0


def ensure_built(what):
    """The C helper must match src/cadx.c before anything loads it (build/ is not in git)."""
    from nfua_cad import build
    ok, msg = build.ensure()
    if not ok:
        print("nfua-cad: %s refused: %s" % (what, msg), file=sys.stderr)
    elif "built" in msg:
        print("nfua-cad: %s" % msg, file=sys.stderr)
    return ok


def restart_daemon():
    if not ensure_built("restart"):                  # before the running copy is stopped
        print("nfua-cad: the running copy was left alone", file=sys.stderr)
        return cli.REFUSED
    from nfua_common import restart
    ok, detail = restart.restart([sys.executable, os.path.realpath(__file__), "--daemon"], APP,
                                 quit=lambda: (ask("QUIT"), ask("QUIT")),      # new, then an old copy
                                 alive=lambda: ask(instance.PING) is not None,
                                 restart_on_failure=True, description="Ctrl+Alt+Del screen")
    print("nfua-cad: %s: %s" % ("restarted" if ok else "restart failed", detail),
          file=sys.stdout if ok else sys.stderr)
    return cli.OK if ok else cli.REFUSED


def list_windows(as_json):
    if not ensure_built("--list"):
        return cli.REFUSED
    from nfua_cad import cadx, listing
    try:
        data = listing.snapshot(ping_ms=wire.settings()["ping_ms"])
    except cadx.DisplayError as e:
        print("nfua-cad: %s" % e, file=sys.stderr)
        return cli.USAGE
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=1))
        return 0
    for w in data["windows"]:
        state = "not responding" if w["hung"] else "ok" if w["answered"] else "no ping support"
        print("0x%08x  %-7s %-16s %-26s %s%s" % (w["window"], w["pid"] or "?", (w["comm"] or "")[:16], state,
                                                 w["title"][:60], "  [protected]" if w["protection"] == "critical" else ""))
    for g in data.get("hidden_games") or []:
        print("%-10s  %-7s %-16s %-26s %s" % ("(hidden)", g["pid"] or "?", (g["comm"] or "")[:16],
                                              "window hidden", g["title"][:60]))
    return 0


def _env_number(name, default, kind):
    try:
        v = kind(os.environ.get(name, ""))
    except ValueError:
        return default
    return v if v >= 0 else default


def run_resident(start, first):
    """The resident's start with a bounded retry when the X display does not answer (2026-11-26).
    The library's display gate (nfua_common 0.2.38: instance.lock -> x11.require_display) waits up to
    $NFUA_DISPLAY_WAIT s (8) and exits 75. Neither starter could take that as "not there yet": the
    autostart entry has no restarter, and the unit's Restart=on-failure (RestartSec=1) would run the
    8 s wait every ~9 s for ever (systemd's start limit, 5 in 10 s, is never reached). So here: start
    again $NFUA_CAD_DISPLAY_PAUSE s later (2), at most $NFUA_CAD_DISPLAY_TRIES times in a row (5), then
    exit 0 with a line (the unit leaves it); TRIES 0 = exit 75 at once for an outside restarter.
    Any other exit is unchanged. The lock is released between the tries (the library closes it)."""
    tries = _env_number("NFUA_CAD_DISPLAY_TRIES", 5, int)
    pause = _env_number("NFUA_CAD_DISPLAY_PAUSE", 2.0, float)
    n = 0
    while True:
        try:
            return start(first)
        except SystemExit as e:
            if e.code != 75 or tries == 0:
                raise
            where = os.environ.get("DISPLAY", "") or "(DISPLAY not set)"
            if n >= tries:
                print("nfua-cad: display %s did not answer, %d tries in a row: giving up (exit 0, no restart)"
                      % (where, n + 1), file=sys.stderr, flush=True)
                return 0
            n += 1
            print("nfua-cad: display %s not there yet, try %d of %d in %g s" % (where, n + 1, tries + 1, pause),
                  file=sys.stderr, flush=True)
            import time
            time.sleep(pause)


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0 if args else cli.USAGE
    if args[0] in ("--daemon", "--set", "--restart"):
        wire.migrate()                      # once: the old settings folder is copied to the new one
    if args[0] in cli.HOOKS:
        return cli.run_hooks(args, APP, wire.KEYS, wire.SOCK, wire.config_file(), stopped=stopped,
                             running=lambda: instance.lock_pid(APP), strict=True)
    if args[0] == "--keys":
        print(cli.markdown_table(wire.KEYS))
        return 0
    if args[0] == "--show" and len(args) == 1:
        return show()
    if args[0] == "--hide":
        r = ask("HIDE", timeout=2)
        return 0 if r is None or r.startswith("OK") else 1
    if args[0] == "--list" and args[1:] in ([], ["--json"]):
        return list_windows(args[1:] == ["--json"])
    if args[0] == "--quit":
        r = ask("QUIT", timeout=3)
        print("nfua-cad: %s" % ("stopped" if r else "not running"))
        return 0
    if args[0] == "--restart":
        return restart_daemon()
    if args[0] == "--daemon" and args[1:] in ([], ["--show"]):
        first = "cli" if args[1:] == ["--show"] else None
        if instance.ask(wire.SOCK, instance.PING, timeout=1) is not None:
            if first:
                instance.ask(wire.SOCK, "SHOW cli", timeout=3)
            return 0
        if not ensure_built("start"):
            return 1
        from nfua_cad import app
        return run_resident(app.main, first)
    print(USAGE, file=sys.stderr)
    return cli.USAGE


if __name__ == "__main__":
    sys.exit(main())
