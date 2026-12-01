"""Start again after exit 75 of the display wait, a bounded number of times (standard library only).

An autostart entry starts its program once. When `nfua_common.x11.require_display` gives up (the X display
did not answer within `NFUA_DISPLAY_WAIT`, default 8 s) the program exits 75 (EX_TEMPFAIL, "try again
later"), and nothing would start it again until the next sign-in. `call(fn, app, prefix)` runs FN, the step
that may exit 75. On exit 75 it notes one line, waits `<PREFIX>_DISPLAY_PAUSE` seconds (default 2) and
starts this same program again with the same command line (os.execve: same pid, fresh process, so every
start-up check runs again), at most `<PREFIX>_DISPLAY_TRIES` times in a row (default 5, 0 = never; with the
8 s wait about 50 s in all). Then it gives up: one log line, exit 75. Any other exit and any return pass
through unchanged. The same rule as the taskbar's launcher loop, without a launcher process or a new
autostart command line.

    displayretry.call(lambda: x11.require_display(APP), APP, "NFUA_<APP>", log_path=..., before_retry=...,
                      stop=...)

BEFORE_RETRY runs before the pause (free a one-copy lock there, so the lock is free after every 75);
STOP is asked during the pause (True = a quit signal came: exit 0 instead of starting again). The count of
starts so far travels in `<PREFIX>_DISPLAY_RETRY` from one start to the next and is taken out of the
environment again at once, so programs this one starts later never see it.
"""
import os
import sys
import time

EX_TEMPFAIL = 75
DEFAULT_TRIES = 5
DEFAULT_PAUSE = 2.0


def _number(text, default, kind):
    try:
        v = kind(text)
    except (TypeError, ValueError):
        return default
    return v if v >= 0 else default


def settings(prefix, environ=None):
    """(tries, pause) from `<PREFIX>_DISPLAY_TRIES` / `_PAUSE`; anything unreadable = the default."""
    e = os.environ if environ is None else environ
    return (_number(e.get(prefix + "_DISPLAY_TRIES"), DEFAULT_TRIES, int),
            _number(e.get(prefix + "_DISPLAY_PAUSE"), DEFAULT_PAUSE, float))


def note(app, text, log_path=None):
    line = "%s %s: %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), app, text)
    print(line, file=sys.stderr, flush=True)
    if log_path:
        try:
            os.makedirs(os.path.dirname(log_path), mode=0o700, exist_ok=True)
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass


def call(fn, app, prefix, log_path=None, before_retry=None, stop=None):
    key = prefix + "_DISPLAY_RETRY"
    done = _number(os.environ.pop(key, None), 0, int)       # starts before this one that ended with 75
    try:
        return fn()
    except SystemExit as e:
        if e.code != EX_TEMPFAIL:
            raise
    tries, pause = settings(prefix)
    display = os.environ.get("DISPLAY") or "(DISPLAY not set)"
    if done >= tries:
        note(app, "no X display %s after %d start(s), giving up (exit %d)" % (display, done + 1, EX_TEMPFAIL),
             log_path)
        raise SystemExit(EX_TEMPFAIL)
    note(app, "display %s not there yet (exit %d), start %d of %d in %g s" %
         (display, EX_TEMPFAIL, done + 2, tries + 1, pause), log_path)
    if before_retry is not None:
        before_retry()
    end = time.monotonic() + pause
    while True:
        if stop is not None and stop():
            note(app, "asked to quit while waiting for the display", log_path)
            raise SystemExit(0)
        left = end - time.monotonic()
        if left <= 0:
            break
        time.sleep(min(0.1, left))
    sys.stdout.flush()
    sys.stderr.flush()
    env = dict(os.environ)
    env[key] = str(done + 1)
    argv = list(getattr(sys, "orig_argv", None) or [sys.executable] + sys.argv)
    os.execve(sys.executable, argv, env)
