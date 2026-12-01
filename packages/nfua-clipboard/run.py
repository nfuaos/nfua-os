#!/usr/bin/env python3
"""Launcher.  With a daemon running, the request goes over its socket and this process
ends after a few milliseconds without loading Qt; otherwise it becomes the daemon.

    run.py              open the flyout (start the daemon first when needed)
    run.py --emoji      open the emoji and symbol picker (--emoji --toggle: close when open)
    run.py --daemon     start the daemon only (autostart at login)
    run.py --quit       stop the daemon
    run.py --restart    quit the daemon and start a clean one as the systemd user unit nfua-clipboard
                        (refused while the flyout is open; same environment as the session)
    run.py --stats      print the daemon's statistics (JSON)
    run.py --status     state and every setting as JSON (also when no daemon runs)
    run.py --get KEY    one setting's value
    run.py --set KEY VALUE   change a setting (applies at once; saved in the config file)
    run.py --keys [--json]   the key table in the shell's common form (nfua_common.cli); no daemon,
                        no display, nothing read or written
    run.py --pin N | --unpin N | --clear   pin / unpin history item N (0 = newest), clear all

The Meta+V shortcut runs the C client ~/.local/bin/nfua-clipboard (client.c), which does the same as
`run.py` in ~1 ms and falls back to this file when no daemon answers; every other command line
(--keys, --status, --set, --daemon ...) it hands to this file unchanged.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import wire                                    # sets the library path first
from wire import cli, instance, server_path
from nfua_common import theme         # noqa: F401  (tests use run.server_path)


def ask(message, timeout=2.5):
    """The daemon's answer line ('' when it took the request but did not answer in time),
    or None when no daemon answers."""
    r = instance.ask(server_path(), message, timeout=timeout)
    if r is None and wire.old_socket_path():            # a daemon of the former name, until its restart
        r = instance.ask(wire.old_socket_path(), message, timeout=timeout)
    return None if r is None else r + "\n"


def hooks(args):
    """The outside hooks; returns an exit code, or None when args are not one of them."""
    import settings
    rc = cli.run_hooks(args, wire.APP, settings.KEYS, server_path(), settings.path(),
                            stopped=lambda: {"config_file": settings.path(), **theme.status_fields("apps")})
    if rc is not None:
        return rc

    def fail(msg):
        print(f"nfua-clipboard: {msg}", file=sys.stderr)
        return cli.REFUSED
    for flag, cmd in (("--pin", "PIN"), ("--unpin", "UNPIN")):
        if flag in args:
            rest = args[args.index(flag) + 1:]
            if not rest:
                print(f"usage: nfua-clipboard {flag} N", file=sys.stderr)
                return cli.USAGE
            r = ask(f"{cmd}\t{rest[0]}")
            if r is None:
                return fail("clipboard daemon is not running")
            if not r.startswith("OK"):
                return fail(r.strip().removeprefix("ERR "))
            return 0
    if "--clear" in args:
        r = ask("CLEAR")
        if r is None:
            return fail("clipboard daemon is not running")
        return 0
    return None


def quit_all():
    """QUIT to the daemon, and to one of the former name (its socket) that still runs."""
    r = instance.ask(server_path(), "QUIT")
    old = wire.old_socket_path()
    if old:
        o = instance.ask(old, "QUIT")
        r = r if r is not None else o
    return r


def restart_daemon():
    """--restart: the library's restart (the session's own environment, a fixed systemd user
    unit that is restarted on failure); never while the flyout is open."""
    import json
    from nfua_common import restart
    try:
        st = json.loads(ask("STATUS") or "{}")
    except ValueError:
        st = {}
    if st.get("visible"):
        print("nfua-clipboard: not restarted, the flyout is open; try again when it is closed", file=sys.stderr)
        return cli.REFUSED
    ok, detail = restart.restart([sys.executable, os.path.abspath(__file__), "--daemon"], "nfua-clipboard",
                                 quit=quit_all,
                                 alive=lambda: instance.ask(server_path(), instance.PING) is not None,
                                 restart_on_failure=True, description="Clipboard history")
    print(f"nfua-clipboard: {'restarted' if ok else 'restart failed'}: {detail}", file=None if ok else sys.stderr)
    return cli.OK if ok else cli.REFUSED


def main():
    args = sys.argv[1:]
    if "--keys" not in args:               # --keys prints the key table only: nothing to copy first
        wire.migrate()                     # once: the former settings file / history folder
    rc = hooks(args)
    if rc is not None:
        return rc
    if "--restart" in args:
        return restart_daemon()
    if "--quit" in args:
        print((ask("QUIT") or "not running").strip())
        return 0
    if "--stats" in args:
        print((ask("STATS") or "not running").strip())
        return 0
    if "--daemon" in args:
        if ask("PING") is not None:
            return 0                       # one daemon per session
    else:
        cmd = ("EMOJI_TOGGLE" if "--toggle" in args else "EMOJI") if "--emoji" in args else \
              "TOGGLE" if "--toggle" in args else "SHOW"
        r = instance.deliver(server_path(), cmd, wait=10, starting=False)
        if r is None and wire.old_socket_path():    # the daemon of the former name still runs: it takes it
            r = instance.deliver(wire.old_socket_path(), cmd, wait=10, starting=False)
        if r == "":                                 # taken but never answered: hung, never send it twice
            print(instance.hung_text("nfua-clipboard"), file=sys.stderr)
            return 1
        if r is not None:
            return 0
        sys.argv = [sys.argv[0], "--show-emoji" if "--emoji" in args else "--show"]
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import clipboard
    return clipboard.main()


if __name__ == "__main__":
    sys.exit(main())
