#!/usr/bin/env python3
"""Fast launcher for Photo Viewer.

When the viewer is already running (it stays loaded in the background), the picture is
handed to it over its local socket and this process ends after a few milliseconds,
without loading Qt.  Only when nobody answers is the viewer itself started.

    run.py [picture | folder | file:// URL] [--background] [--quit]
    run.py --restart             quit the running copy, start the background copy again as the unit
                                 nfua-photoviewer-bg (the session's environment), wait until it answers
    run.py --status              JSON: running, pid, windows, visible, settings (read-only)
    run.py --get KEY             print one setting
    run.py --set KEY VALUE       change a setting of the running viewer (applied, saved); also KEY=VALUE.
                                 When the viewer is not running the settings file is edited instead.
Exit 0 on success; non-zero with one line on stderr for a bad key or value.
"""

import os
import sys
import time

T0 = float(os.environ.get("NFUA_PHOTOVIEWER_T0") or time.time())   # tests pass the spawn time
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)

import wire  # noqa: E402  (finds nfua_common; no Qt)
from nfua_common import cli, instance  # noqa: E402


def file_arg(arg):
    if arg.startswith("file://"):
        from urllib.parse import unquote, urlparse
        u = urlparse(arg)
        if u.netloc not in ("", "localhost"):
            return arg
        return unquote(u.path)
    return os.path.abspath(os.path.expanduser(arg))


def quit_running():
    """Ask the running copy to quit; a copy still running under the legacy name (before the
    rename's live switch) is asked too, so a restart never leaves two resident viewers."""
    ok = instance.hand_over(wire.SOCK, "QUIT", wait=1.5, ok=lambda r: r.startswith("OK"))
    if wire.OLD_SOCK and instance.ask(wire.OLD_SOCK, "PING", timeout=0.5) is not None:
        ok = instance.hand_over(wire.OLD_SOCK, "QUIT", wait=1.5, ok=lambda r: r.startswith("OK")) or ok
    return ok


def restart():
    from nfua_common import restart as rs
    argv = ["/usr/bin/python3", os.path.join(HERE, "run.py"), "--background"]
    socks = [s for s in (wire.SOCK, wire.OLD_SOCK) if s]
    ok, detail = rs.restart(
        argv, wire.UNIT,
        quit=quit_running,
        alive=lambda: any(instance.ask(s, "PING", timeout=0.5) is not None for s in socks),
        ready=lambda: instance.ask(wire.SOCK, "PING", timeout=0.5) == "OK")
    print(("restarted: " if ok else "not restarted: ") + detail, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


def main():
    args = sys.argv[1:]
    wire.migrate()                    # the old settings folder is copied once (so --set edits the migrated file)
    rc = cli.run_hooks(args, wire.APP, wire.KEYS, wire.SOCK, wire.CONFIG, strict=True)
    if rc is not None:
        sys.exit(rc)
    if "--restart" in args:
        sys.exit(restart())
    plain = [a for a in args if not a.startswith("--")]
    if "--quit" in args:
        # a viewer still starting up listens a moment later: keep asking for 1.5 s
        quit_running()
        return
    if "--background" not in args:
        arg = file_arg(plain[0]) if plain else ""
        r = instance.deliver(wire.SOCK, f"OPEN\t{arg}\t{T0:.6f}", starting=False)
        if r:                             # answered, or busy and done by now (the request is sent once)
            return
        if r == "":                       # taken but never answered: hung. No second copy.
            sys.exit(instance.hung_text(wire.APP) + " (run.py --restart)")
        sys.argv[1:] = [arg] if arg else []
    else:
        r = instance.deliver(wire.SOCK, "PING", starting=False)
        if r:
            return
        if r == "":
            sys.exit(instance.hung_text(wire.APP) + " (run.py --restart)")
    import viewer
    viewer.main(t0=T0)


if __name__ == "__main__":
    main()
