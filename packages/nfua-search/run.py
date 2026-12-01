#!/usr/bin/env python3
"""Launcher of the search flyout.  With the flyout daemon running, the request goes over its
socket and this process ends without loading Qt; otherwise it becomes the daemon.

    run.py              open / close the flyout (Win+S)
    run.py --show       open it
    run.py --query TEXT open it with TEXT typed in
    run.py --daemon     start the hidden, pre-loaded flyout only (autostart at login)
    run.py --quit       stop the flyout daemon
    run.py --stats      print the flyout's state and timings (JSON)
    run.py --toggle     the same as no option (what the C client hands over when no flyout runs)
    run.py --keys [--json]  the settings keys --get / --set take (the shell's common form): two,
                        memory_cap and flyout.layout; every other setting is the file
                        ~/.config/nfua/search/config.json and the Search settings window
    run.py --get KEY        a key's value in force (memory_cap: auto / on / off;
                        flyout.layout: auto / full / compact)
    run.py --set KEY VALUE  change it (also KEY=VALUE); written to config.json, which searchd watches
    run.py --status         JSON: the keys, the memory cap (on / off and why), what the running
                        searchd uses; read-only, never the flyout
    run.py --help | -h  this text
    Anything else is a usage error (exit 2): nothing is sent to the flyout and none is started
    (2026-11-26: an unknown option was sent as TOGGLE and opened the flyout on the real screen).

Win+S runs the C client ~/.local/bin/nfua-search (client.c): the same as `run.py` in ~1 ms.

A new flyout always runs as the user unit nfua-search-flyout ("Search box (Win+S)"): started from
the login autostart or the first Win+S, this process hands its arguments to that unit and ends
(start_as_unit).  Inline instead in a sandbox / test (NFUA_SEARCH_* set), from an automation session,
inside the unit itself, or without a systemd user manager.
"""
import os
import socket
import sys


def _flyout_names():
    try:
        import libpath  # noqa: F401
        from nfua_common import apps
        return apps.names("nfua-search", "folder")
    except Exception:                                    # noqa: BLE001
        return ["nfua-search"]


def server_path():
    """The flyout's socket: an override, else the new name, else the old one while only it is there
    (a flyout of an older build still running for one restart)."""
    e = lambda k: os.environ.get("NFUA_SEARCH_" + k)  # noqa: E731
    if e("FLYOUT_SOCKET"):
        return e("FLYOUT_SOCKET")
    rt = e("RUNTIME_DIR") or os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    ps = [os.path.join(rt, "%s-flyout-%d.sock" % (n, os.getuid())) for n in _flyout_names()]
    return next((p for p in ps if os.path.exists(p)), ps[0])


def ask(message, timeout=3.0):
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(0.3)
            s.connect(server_path())
            s.settimeout(timeout)
            s.sendall(message.encode("utf-8") + b"\n")
            data = b""
            while not data.endswith(b"\n"):
                chunk = s.recv(65536)
                if not chunk:
                    break
                data += chunk
        return data.decode("utf-8", "replace")
    except OSError:
        return None


def _cgroup_unit():
    try:
        with open("/proc/self/cgroup") as f:
            return f.read().strip().rsplit("/", 1)[-1]
    except OSError:
        return ""


def start_as_unit(args):
    """Start `run.py ARGS` as the flyout's fixed unit; True when that unit now runs it."""
    env = os.environ
    if any(k.startswith("NFUA_SEARCH_") for k in env):
        return False                                  # tests, sandboxes: inline
    here = os.path.dirname(os.path.realpath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import config as C
    unit = _cgroup_unit()
    if unit == C.FLYOUT_UNIT + ".service" or unit.startswith(C.FLYOUT_UNIT + "-"):
        return False                                  # we are the unit
    try:
        import libpath  # noqa: F401
        from nfua_common import automation, restart as R
    except Exception:                                 # noqa: BLE001 - no library: inline
        return False
    if automation.in_environ(env) or not R.have_user_manager(dict(env)):
        return False
    # the marker keeps a detached fallback start (no user manager after all) from coming back here
    uenv = {k: v for k, v in env.items()}
    uenv["NFUA_SEARCH_IN_UNIT"] = "1"
    for u in C.OLD_FLYOUT_UNITS:
        R.stop_unit(u, env=dict(env), settle=0)
    ok, detail = R.start_unit(["/usr/bin/python3", os.path.join(here, "run.py")] + list(args), C.FLYOUT_UNIT,
                              env=uenv, description=C.FLYOUT_UNIT_DESC, kill_children=False, fallback=False)
    if not ok:
        print("nfua-search: %s; the flyout runs inline" % detail, file=sys.stderr)
    return ok


MODES = ("--toggle", "--show", "--daemon", "--quit", "--stats")   # each alone; --query takes the rest
HOOKS = ("--keys", "--get", "--set", "--status")                    # nfua_common.cli checks the rest of the line


def keys():
    """The --get / --set keys (nfua_common.cli form)."""
    from nfua_common import cli
    return {"memory_cap": cli.Word("auto", ("auto", "on", "off"),
                                   "Low-RAM memory cap: smaller caches, 1 connection set and 1 content thread, "
                                   "20 000 watched folders, smaller files read for text; auto = on while NFUA "
                                   "Startup's Low-RAM session profile is applied"),
            "flyout.layout": cli.Word("auto", ("auto", "full", "compact"),
                                      "Search box size: full = 790 x 646 with the preview pane beside the results; "
                                      "compact = one narrow list (440 px, at most 78 % of the work area high, "
                                      "tighter rows), the preview pane shown by > or Right Arrow; auto = compact "
                                      "when the work area (screen minus taskbar) is under 1280 x 800, else full. "
                                      "Taken at the next opening")}


def run_hooks(args):
    """--keys / --get / --set / --status through the library's front end (no flyout, no window)."""
    here = os.path.dirname(os.path.realpath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import libpath  # noqa: F401
    import config as C
    from nfua_common import cli

    def write(key, value):
        c = C.Config()
        if c.error:                      # a hand-edited file with a typo is never overwritten
            raise ValueError("config.json cannot be read (%s); fix or delete it first" % c.error)
        c.set(key, value)

    def service():
        import client
        st = client.call("status", timeout=2)
        return None if st is None else {"pid": st.get("pid"), "memory_cap": st.get("memory_cap")}

    def stopped():
        c = C.Config()
        out = {"memory_cap": dict(c.cap, limits=c.limits, watch_budget=c["watch"]["max_watches"])}
        svc = service()
        out["service"] = svc or {"running": False}
        if svc and svc.get("memory_cap") is None:
            out["note"] = "the running searchd is older than the memory cap (it runs today's values)"
        elif svc and svc["memory_cap"].get("on") != c.cap["on"]:
            out["note"] = "the running searchd has not read the change yet (it does at its next settings reload)"
        return out

    def running():
        import client
        r = client.call("ping", timeout=1)
        return r.get("pid") if r else None

    return cli.run_hooks(args, app="nfua-search", keys=keys(), sock=None, cfg=lambda: C.Config().user,
                         write=write, stopped=stopped, running=running, strict=True)


def usage_error(args):
    """None when ARGS is a command line this launcher takes, else the message for a usage error."""
    if not args or args[0] == "--query":
        return None
    if args[0] in ("--help", "-h"):
        return None if len(args) == 1 else "unexpected %s after %s" % (args[1], args[0])
    if args[0] in HOOKS:
        return None                      # the library's front end checks the rest (exit 2 on a wrong form)
    for i, a in enumerate(args):
        if i == 0 and a in MODES:
            continue
        return "%s %s (see nfua-search --help)" % ("unknown option" if a.startswith("-") else "unexpected argument", a)
    return None


def main():
    args = sys.argv[1:]
    bad = usage_error(args)
    if bad:                              # never TOGGLE for a typo or another app's option
        print(bad if bad.startswith("usage:") else "nfua-search: " + bad, file=sys.stderr)
        return 2
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] and args[0] in HOOKS:
        return run_hooks(args)
    first = args[0] if args else "--toggle"   # the mode (a --query text is never read as one)
    if first == "--quit":
        print((ask("QUIT") or "not running").strip())
        return 0
    if first == "--stats":
        print((ask("STATS") or "not running").strip())
        return 0
    if first == "--daemon":
        if ask("PING") is not None:
            return 0
    else:
        if first == "--query":
            cmd = "QUERY " + " ".join(args[1:])
        else:
            cmd = "SHOW" if first == "--show" else "TOGGLE"
        if (ask(cmd) or "").startswith("OK"):
            return 0
        if first != "--query":           # a cold start keeps --query TEXT: the new flyout opens with it
            sys.argv = [sys.argv[0], "--show"]
    if start_as_unit(["--daemon"] if first == "--daemon" else sys.argv[1:]):
        return 0
    here = os.path.dirname(os.path.realpath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import flyout
    return flyout.main()


if __name__ == "__main__":
    rc = 1
    try:
        rc = main()
    finally:
        sys.stdout.flush()
        os._exit(rc or 0)
