#!/usr/bin/env python3
"""Launcher.  With a daemon running, the request goes over its socket and this process
ends without loading Qt; otherwise it becomes the daemon.

    run.py              open the Action Center (start the daemon first when needed)
    run.py --toggle     open, or close when open (Meta+A, tray)
    run.py --daemon     start the daemon only (autostart at login)
    run.py --quit       stop the daemon
    run.py --stats      print the daemon's statistics (JSON)
    run.py --status     JSON: running, pid, visible, unseen and every setting (read only;
                        also when the daemon is not running)
    run.py --get KEY    one setting as JSON
    run.py --set KEY VALUE | --set KEY=VALUE | --set K1=V1 K2=V2 (all or nothing)
                        change a setting (keys and values: options.py / README); exit 1 with
                        a reason on stderr for an unknown key or a bad value, 2 for usage
    run.py --keys [--json]
                        the key table (README form; --json: for editors), no screen, no daemon
    run.py --help       this text
    Anything else: an error line on stderr, exit 2, nothing done.
    The installed command `nfua-actioncenter` (client.c) takes all of these options too.
    run.py --restart    quit the daemon and start a clean one as the user unit
                        nfua-actioncenter with the desktop session's environment (exit 0 once
                        the new one answers)

Meta+A runs the C client ~/.local/bin/nfua-actioncenter (client.c), which does the same
as `run.py --toggle` in ~1 ms and falls back to this file when no daemon answers.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import options  # noqa: E402  (library path lines, socket path, key table; no Qt)
from nfua_common import instance  # noqa: E402

UNIT = "nfua-actioncenter"


def ask(message, timeout=2.5):
    """The daemon's reply line, "" when it took the line but did not answer, None when no
    daemon listens."""
    r = instance.ask(options.SOCK, message, timeout=timeout)
    if r is None and options.OLD_SOCK:          # a daemon of the old name, until its restart
        r = instance.ask(options.OLD_SOCK, message, timeout=timeout)
    return r


def real_session():
    """True when this process talks to the user's real session bus (/run/user/UID/bus) with
    the real runtime folder.  An app's private test bus (dbus-run-session) can D-Bus-activate
    us through ~/.local/share/dbus-1/services; such a start is refused unless the caller
    gave it a private history and config (NFUA_AC_DATA + NFUA_AC_CONFIG), as our tests do."""
    real = f"/run/user/{os.getuid()}"
    addr = os.environ.get("DBUS_STARTER_ADDRESS") or os.environ.get("DBUS_SESSION_BUS_ADDRESS") or ""
    paths = [p.split(",")[0] for p in addr.split("path=")[1:]]
    if addr and not any(os.path.realpath(p) == real + "/bus" for p in paths):
        return False
    return os.path.realpath(os.environ.get("XDG_RUNTIME_DIR") or real) == real


def start_allowed():
    if real_session():
        return True
    if os.environ.get("NFUA_AC_DATA") and os.environ.get("NFUA_AC_CONFIG"):
        return True                     # a test with its own history and config
    sys.stderr.write("nfua-actioncenter: not the real session bus (a private test bus?): "
                     "refusing to start without NFUA_AC_DATA and NFUA_AC_CONFIG\n")
    return False


def restart():
    """Quit the running daemon, wait until it is gone, start a clean one as the fixed user unit
    nfua-actioncenter with the desktop session's environment, wait until it answers."""
    from nfua_common import restart as rs
    ok, detail = rs.restart(["/usr/bin/python3", os.path.realpath(__file__), "--daemon"], UNIT,
                            quit=lambda: ask("QUIT"), alive=lambda: ask("PING") is not None,
                            quit_wait=10.0, restart_on_failure=True, description="Notification Center")
    print(detail if ok else "nfua-actioncenter: " + detail, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


def main():
    args = sys.argv[1:]
    rc = options.hooks(args)
    if rc is not None:
        return rc
    known = {"--restart", "--quit", "--stats", "--daemon", "--toggle", "--show", "--toggle-dnd", "--toggle-focus-assist", "--help", "-h"}
    bad = [a for a in args if a not in known]
    if bad or len(args) > 1:
        sys.stderr.write(f"nfua-actioncenter: unknown option {(bad or args[1:])[0]!r}; see --help\n")
        return 2
    if args and args[0] in ("--help", "-h"):
        print(__doc__.strip())
        return 0
    if "--toggle-dnd" in args or "--toggle-focus-assist" in args:
        if (ask("TOGGLE_DND") or "").startswith("OK"):
            return 0
        from nfua_common import config
        path = options.config_path()
        cur = bool(config.read(path).get("dnd"))
        config.merge_write(path, {"dnd": not cur, "dnd_until": 0}, replace_broken=True)
        return 0
    if "--restart" in args:
        return restart()
    if "--quit" in args:
        print((ask("QUIT") or "not running").strip())
        return 0
    if "--stats" in args:
        print((ask("STATS") or "not running").strip())
        return 0
    if "--daemon" in args:
        if ask("PING") is not None:
            return 0
    else:
        cmd = "TOGGLE" if "--toggle" in args else "SHOW"
        if (ask(cmd) or "").startswith("OK"):
            return 0
        sys.argv = [sys.argv[0], "--show"]
    if not start_allowed():
        return 3
    import actioncenter
    return actioncenter.main()


if __name__ == "__main__":
    sys.exit(main())
