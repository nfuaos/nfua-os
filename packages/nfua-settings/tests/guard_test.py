#!/usr/bin/env python3
"""mouse-flat-guard (system/mouse-flat-guard) lives and dies with ITS session.

Each case starts a private Xvfb of its own (display :100 and up, never below), runs the guard
on it with a sandbox runtime folder and no login session id, and ends the server by its pid:
  - the server dies: the guard and all its helpers are gone within a few seconds;
  - a new server comes up on the same number right after: nothing of the guard is left to use it;
  - another server already holds the number when the guard wakes up: it leaves, does not attach;
  - its login session id is not an active session: it leaves at once and applies nothing;
  - idle (stand-in xinput / udevadm from tests/fakemouse.py, whose watch-props prints the whole
    property list at start as the real one does): 10 s without a single new process or tool call;
    a real change of the accel speed by someone else is put back once, then quiet again.
Real xinput / xset / xev / udevadm against the private servers only (read, or `xset m` on the
private server); nothing of the real session is touched.
"""
import os
import signal
import subprocess
import sys
import time

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
GUARD = os.environ.get("GUARD_UNDER_TEST") or os.path.join(ROOT, "system", "mouse-flat-guard")   # another copy: to show a test catches an old fault
RUN = os.path.join(W, "guard-run")
os.makedirs(RUN, exist_ok=True)
fails, checks = 0, 0
servers = []


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def wait(fn, secs=6.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if fn():
            return True
        time.sleep(0.1)
    return fn()


def _start_xvfb(n, env):
    """Xvfb on :n; None when the number is taken. `-displayfd` with a number: Xvfb writes it to the pipe only
    once it serves that display itself (a taken number is fatal, it never searches on), so another
    test's server on the same number is never mistaken for ours."""
    import select
    r, w = os.pipe()
    p = subprocess.Popen(["Xvfb", ":%d" % n, "-displayfd", str(w), "-nolisten", "tcp", "-screen", "0", "640x480x24"],
                         pass_fds=(w,), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.close(w)
    got = ""
    try:
        end = time.monotonic() + 8
        while time.monotonic() < end and "\n" not in got:
            ready, _x, _y = select.select([r], [], [], 0.2)
            if ready:
                chunk = os.read(r, 32).decode()
                if not chunk:
                    break
                got += chunk
            elif p.poll() is not None:
                break
    finally:
        os.close(r)
    if got.strip() == str(n) and p.poll() is None:
        return p
    if p.poll() is None:
        p.kill()
    p.wait()
    return None


def xvfb(number=None):
    """A private Xvfb: (proc, ":N"), N from 100 upward (house rule: :0-:99 belong to LightDM's seats
    and Claude's browser, never a test). With `number`: exactly that one (only ever one this test freed)."""
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "XAUTHORITY")}
    for n in ([int(number)] if number is not None else range(100, 200)):
        assert n >= 100, "never a display number below 100"
        p = _start_xvfb(n, env)
        if p is not None:
            servers.append(p)
            return p, ":%d" % n
    raise RuntimeError("no free display number from 100 up")


def stop(p):
    if p.poll() is None:
        p.send_signal(signal.SIGTERM)
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def group(pgid):
    """Pids still in the guard's process group (the guard and its helpers)."""
    out = []
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                if os.getpgid(int(d)) == pgid:
                    out.append(int(d))
            except (ProcessLookupError, PermissionError):
                pass
    return out


def guard(display, session=None):
    env = {k: v for k, v in os.environ.items() if k not in ("XDG_SESSION_ID",)}
    env.update(DISPLAY=display, XDG_RUNTIME_DIR=RUN)
    if session:
        env["XDG_SESSION_ID"] = session
    assert display not in (":0", ":0.0")
    return subprocess.Popen(["bash", GUARD], env=env, start_new_session=True,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)


def ended(g, secs=5.0):
    return wait(lambda: g.poll() is not None and not group(g.pid), secs)


def end_guard(g):
    if g.poll() is None:
        os.killpg(g.pid, signal.SIGTERM)
        g.wait(5)
    for pid in group(g.pid):                    # helpers of this guard only, by pid
        os.kill(pid, signal.SIGKILL)


pidfile = os.path.join(RUN, "mouse-flat-guard.pid")
try:
    # ---------------------------------------------------------------- the server dies
    x1, d1 = xvfb()
    g = guard(d1)
    check("the guard runs on its private server and writes its pid file",
          wait(lambda: os.path.exists(pidfile) and open(pidfile).read().strip() == str(g.pid)) and g.poll() is None)
    time.sleep(1.0)
    check("it keeps running while its server lives (one lifeline + watchers, no busy loop)",
          g.poll() is None and len(group(g.pid)) >= 2, str(group(g.pid)))
    t0 = time.monotonic()
    stop(x1)
    check("its X server ends: the guard and every helper are gone within 5 s", ended(g, 5.0),
          "still there: %s" % group(g.pid))
    took = time.monotonic() - t0
    err = g.stderr.read()                       # another suite's server may take the freed number at once: either reason
    check("it left by itself (exit 0) and said why", g.returncode == 0 and ("went away" in err or "another X server" in err),
          "rc %s" % g.returncode)
    check("its pid file is removed", not os.path.exists(pidfile))
    # ---------------------------------------------------------------- a new server on the same number
    try:
        x2, d2 = xvfb(d1.lstrip(":"))
    except RuntimeError:                       # another test's server took the number first: a new server on it all the same
        x2, d2 = None, d1
    check("a new server on the same number finds no guard of the old one", d2 == d1 and not group(g.pid))
    if x2:
        stop(x2)

    # ---------------------------------------------------------------- the number is taken over before it wakes
    x3, d3 = xvfb()
    g = guard(d3)
    wait(lambda: os.path.exists(pidfile))
    time.sleep(1.0)
    # the lifeline stopped by hand (as if the "server gone" news never came), then the server swapped
    life = [p for p in group(g.pid) if p != g.pid and open("/proc/%d/cmdline" % p).read().startswith("xev")]
    for p in life:
        os.kill(p, signal.SIGSTOP)                # xev frozen: it cannot report anything
    stop(x3)
    try:
        x4, d4 = xvfb(d3.lstrip(":"))
    except RuntimeError:
        x4 = None
    os.kill(g.pid, signal.SIGUSR1)                # a wake-up ("read the file again")
    check("woken while another server holds its number: it leaves instead of attaching",
          wait(lambda: g.poll() is not None and not [p for p in group(g.pid) if p not in life], 5.0),
          "still there: %s" % group(g.pid))
    err = g.stderr.read()
    check("and says so", "another X server" in err or "went away" in err, err)
    for p in life:
        os.kill(p, signal.SIGCONT)                # thawed: the stop it was sent on the way out takes effect
    check("the frozen lifeline ends too once it runs again", wait(lambda: not group(g.pid), 5.0), str(group(g.pid)))
    for p in group(g.pid):
        os.kill(p, signal.SIGKILL)
    if x4:
        stop(x4)

    # ---------------------------------------------------------------- a login session that is not active
    x5, d5 = xvfb()
    before = subprocess.run(["xset", "-display", d5, "q"], capture_output=True, text=True).stdout
    g = guard(d5, session="c-nfua-settings-test-no-such-session")
    check("a guard whose login session is not active leaves at once", ended(g, 5.0), "still there: %s" % group(g.pid))
    check("and says so, without writing a pid file", "no longer active" in g.stderr.read() and not os.path.exists(pidfile))
    check("it applied nothing on the way out", subprocess.run(["xset", "-display", d5, "q"], capture_output=True,
                                                               text=True).stdout == before)
    stop(x5)
    # ---------------------------------------------------------------- idle: no loop; a change is put back once
    sys.path.insert(0, HERE)
    import fixtures  # noqa: E402
    fixtures.seed_mouse(W)
    calls_file = os.environ["NFUA_SETTINGS_CALLS"]
    os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]      # the stand-ins (xinput, udevadm, xset)

    def log():
        try:
            with open(calls_file) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def speed(dev="6"):
        import json
        with open(W + "/mouse-state.json") as f:
            return json.load(f)["xinput"][dev]["props"]["libinput Accel Speed"]

    x6, d6 = xvfb()
    g = guard(d6)
    check("guard on the stand-in mice: running, one watcher per mouse",
          wait(lambda: len([l for l in log() if l.startswith("xinput watch-props")]) >= 2) and g.poll() is None,
          str([l for l in log() if "watch" in l]))
    time.sleep(2.0)                               # its start, and the one wake-up of the watchers' first lists
    kids0, n0 = sorted(group(g.pid)), len(log())
    time.sleep(10.0)
    kids1, n1 = sorted(group(g.pid)), len(log())
    check("idle 10 s: not one tool call (no wake-up)", n1 == n0, "\n    " + "\n    ".join(log()[n0:n1][:20]))
    check("idle 10 s: the same helpers, no new process", kids1 == kids0 and g.poll() is None, "%s -> %s" % (kids0, kids1))
    subprocess.run(["xinput", "set-prop", "6", "libinput Accel Speed", "0.5"], check=True)
    check("someone else sets the accel speed: the guard puts it back", wait(lambda: speed() == "0.000000", 5.0), speed())
    time.sleep(1.5)
    sets = [l for l in log()[n1:] if l.startswith("xinput set-prop 6 libinput Accel Speed")]
    check("put back once (the change and one answer)", len(sets) == 2 and sets[1].endswith(" 0.000000"), str(sets))
    n2 = len(log())
    time.sleep(5.0)
    check("then quiet again (5 s, no tool call)", len(log()) == n2, "\n    " + "\n    ".join(log()[n2:][:20]))
    end_guard(g)
    stop(x6)
finally:
    for p in servers:
        stop(p)

print("guard: %d checks, %s (server gone -> guard gone in %.1f s)" % (checks, "ALL OK" if not fails else "%d failed" % fails, took))
sys.exit(1 if fails else 0)
