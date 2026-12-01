"""N quick starts and quits of an app: none may end in a native crash.

A program can do everything right and still crash while it leaves (Qt taken apart in the
wrong order, a worker thread still inside a library call). It shows only some of the time, so
one start in a suite does not find it. This starts the app, waits until it is up, tells it to
quit and looks at HOW it ended, N times:

    from nfua_common.testing import startquit
    r = startquit.run([sys.executable, "run.py"], app="nfua-x", n=40)       # socket: PING, then QUIT
    t.eq(r["crashed"], [], "40 quick starts and quits: no crash")
    t.eq(r["stuck"], [], "...and every copy ended")

    nfua_quick_starts -n 40 --app nfua-x -- python3 run.py                    # bash, inside nfua_hidden

How the app is found and told to quit:
  app="NAME" / sock=PATH   up = its command socket answers PING; quit = the line `quit_line`
                           ("QUIT") on that socket, or `quit_cmd` (an argv: `run.py --quit`)
  window="TITLE"           an app without a socket: up = a visible window whose title contains
                           TITLE; quit = the window manager's close request to it (needs the
                           harness's window manager, so not with --no-wm)

Only inside the harness (`nfua_hidden`, or offscreen for the socket way): it refuses the real
desktop. A crash is known from the way the process ended (killed by a signal); the starts run
with core dumps switched off (RLIMIT_CORE = 1: the kernel then skips the dump handler), so a
crash found here leaves nothing in the real journal's crash list. `dumps=True` keeps them.
"""

import os
import resource
import signal
import subprocess
import sys
import time

from .. import instance


class Refused(RuntimeError):
    pass


def _check_place(env, window):
    display = env.get("DISPLAY", "")
    offscreen = env.get("QT_QPA_PLATFORM", "").split(":")[0] in ("offscreen", "minimal")
    if window or (display and not offscreen):
        from . import keys
        try:
            keys.check_display(display, env)
        except keys.Refused as e:
            raise Refused(str(e).replace("keys:", "startquit:"))
    elif not offscreen:
        raise Refused("startquit: no hidden screen and not offscreen: run it through nfua_hidden or nfua_offscreen")


def _no_dumps():
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (1, 1))
    except (OSError, ValueError):
        pass


def _signal_name(n):
    try:
        return signal.Signals(n).name
    except ValueError:
        return "signal %d" % n


def _close_window(xid, display):
    from .. import x11
    with x11.Display(display) as d:
        d.root_message("_NET_CLOSE_WINDOW", xid, [0, 2])       # source 2: a pager / tool


def run(start, n=20, app=None, sock=None, quit_line="QUIT", quit_cmd=None, window=None,
        ready=20.0, exit_wait=10.0, hold=0.0, env=None, dumps=False, cwd=None, log=None):
    """Start `start` (an argv), wait until it is up, tell it to quit, wait for its end; `n`
    times. Returns {"runs": n, "crashed": [(run, "SIGSEGV")…], "stuck": [(run, why)…],
    "codes": {exit code: count}, "seconds": total}. `hold` = seconds between "up" and the quit
    (0: at once, the hardest case). A copy that does not end is killed and listed in "stuck"."""
    e = dict(os.environ if env is None else env)
    _check_place(e, window)
    if app and not sock:
        old, os.environ = os.environ, e                 # socket_path reads $<APP>_SERVER and the runtime folder
        try:
            sock = instance.socket_path(app)
        finally:
            os.environ = old
    if not sock and not window:
        raise ValueError("startquit.run needs app=, sock= or window=")
    res = {"runs": 0, "crashed": [], "stuck": [], "codes": {}, "seconds": 0.0}
    t0 = time.monotonic()
    for i in range(1, n + 1):
        res["runs"] = i
        p = subprocess.Popen(start, env=e, cwd=cwd, stdin=subprocess.DEVNULL,
                             stdout=log or subprocess.DEVNULL, stderr=log or subprocess.DEVNULL,
                             preexec_fn=None if dumps else _no_dumps)
        try:
            up, xid, end = False, 0, time.monotonic() + ready
            while time.monotonic() < end and p.poll() is None:
                if sock:
                    up = bool(instance.ask(sock, instance.PING, timeout=1.0))
                else:
                    from . import keys
                    try:
                        xid = keys.find_window(window, seconds=0.2) or 0
                    except RuntimeError:                # not there yet
                        xid = 0
                    up = bool(xid)
                if up:
                    break
                time.sleep(0.02)
            if not up:
                if p.poll() is None:
                    res["stuck"].append((i, "not up after %g s" % ready))
                elif p.returncode < 0:
                    res["crashed"].append((i, _signal_name(-p.returncode) + " while starting"))
                else:
                    res["stuck"].append((i, "ended while starting, exit %d" % p.returncode))
                continue
            if hold:
                time.sleep(hold)
            if quit_cmd:
                subprocess.run(quit_cmd, env=e, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=ready + exit_wait)
            elif sock:
                instance.ask(sock, quit_line, timeout=exit_wait)
            else:
                _close_window(xid, e.get("DISPLAY"))
            try:
                p.wait(exit_wait)
            except subprocess.TimeoutExpired:
                res["stuck"].append((i, "still running %g s after the quit" % exit_wait))
                continue
            if p.returncode < 0:
                res["crashed"].append((i, _signal_name(-p.returncode)))
            else:
                res["codes"][p.returncode] = res["codes"].get(p.returncode, 0) + 1
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
    res["seconds"] = round(time.monotonic() - t0, 2)
    return res


def text(res):
    """One line for a suite's output."""
    s = "%d quick starts and quits in %.1f s: %d crashed, %d stuck" % (
        res["runs"], res["seconds"], len(res["crashed"]), len(res["stuck"]))
    for what in ("crashed", "stuck"):
        if res[what]:
            s += "; %s: %s" % (what, ", ".join("run %d %s" % x for x in res[what][:6]))
    return s


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="startquit", description="N quick starts and quits of an app; exit 1 when one crashed or got stuck")
    ap.add_argument("-n", type=int, default=20)
    ap.add_argument("--app")
    ap.add_argument("--sock")
    ap.add_argument("--quit-line", default="QUIT")
    ap.add_argument("--quit-cmd", help="command line that makes the app quit (split like a shell does)")
    ap.add_argument("--window", help="title text of the window, for an app without a socket")
    ap.add_argument("--ready", type=float, default=20.0)
    ap.add_argument("--exit-wait", type=float, default=10.0)
    ap.add_argument("--hold", type=float, default=0.0)
    ap.add_argument("--dumps", action="store_true")
    ap.add_argument("start", nargs="+")
    a = ap.parse_args(argv)
    import shlex
    try:
        res = run(a.start, n=a.n, app=a.app, sock=a.sock, quit_line=a.quit_line,
                  quit_cmd=shlex.split(a.quit_cmd) if a.quit_cmd else None, window=a.window,
                  ready=a.ready, exit_wait=a.exit_wait, hold=a.hold, dumps=a.dumps)
    except (Refused, ValueError) as e:
        print(e, file=sys.stderr)
        return 2
    bad = res["crashed"] or res["stuck"]
    print(("FAIL " if bad else "PASS ") + text(res))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
