#!/usr/bin/env python3
"""The X display wait before the instance builds its QApplication (src/displaywait.*, Polish item 2).

When DISPLAY never answers (X slow at sign-in, X restarting) the copy that would become the instance
waits for it (default 8 s, every 0.25 s, $NFUA_DISPLAY_WAIT) and then prints one line and exits 75
(EX_TEMPFAIL) instead of aborting in Qt's xcb plugin (SIGABRT + core). Offscreen / other platforms
never wait; a working display answers at the first try (no line, no measurable delay).

Every display this suite names is :100 or higher (dead ones from :700 up, never served by anyone),
every run of the app is its own instance with its own runtime folder and HOME, and every run that
may crash runs with a core limit of 1 byte (`core_off`, as `prlimit --core=1`): no core, nothing in
the journal. The X servers it starts itself are ended by their Popen handle (pid), never by name."""
import os
import re
import resource
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *  # noqa: E402,F403

LINE = re.compile(r"^nfua-taskmgr: no X display (\S+|\(DISPLAY not set\)) after ([0-9.]+) s \((.*)\); "
                  r"exit 75 so it can be started again$")


def core_off():
    """In the child before exec (as `prlimit --core=1`): a core limit of 1 byte, or 0 when the caller's hard limit
    is already 0. 1 byte = the kernel skips the core handler (CLAUDE.md); with 0 systemd-coredump still logs
    "terminated abnormally" for a crash (seen 2026-11-26 with the old build)."""
    hard = resource.getrlimit(resource.RLIMIT_CORE)[1]
    lim = 1 if hard == resource.RLIM_INFINITY or hard >= 1 else 0
    resource.setrlimit(resource.RLIMIT_CORE, (lim, lim))


def free_display(start):
    """A display number nobody serves (no lock file, no socket), from START up; :700 and up so the other
    suites' private screens (:100 up) never take it in the second this suite waits before starting it."""
    for n in range(start, 1000):
        if not os.path.exists(f"/tmp/.X{n}-lock") and not os.path.exists(f"/tmp/.X11-unix/X{n}"):
            return n
    raise RuntimeError("no free display number")


def env_for(s, tag, **extra):
    """The session's environment (throwaway HOME, own config folders, test hook) with an instance and a
    runtime folder of this run's own; DISPLAY / QT_QPA_PLATFORM as the run names them (None = unset)."""
    e = dict(s.env)
    rt = os.path.join(s.tmp, "rt-" + tag)
    os.makedirs(rt, mode=0o700, exist_ok=True)
    e.update(XDG_RUNTIME_DIR=rt, NFUA_TASKMGR_INSTANCE=f"{s.instance}{tag}")
    e.pop("WAYLAND_DISPLAY", None)
    for k, v in extra.items():
        if v is None:
            e.pop(k, None)
        else:
            e[k] = v
    return e


def run_app(env, *args, timeout=30):
    t = time.monotonic()
    p = subprocess.run([BIN, *args], env=env, capture_output=True, text=True, timeout=timeout, preexec_fn=core_off)
    return p.returncode, p.stderr, time.monotonic() - t


def wait_lines(err):
    return [ln for ln in err.splitlines() if ln.startswith("nfua-taskmgr: ") and " display " in ln]


def start_server(n, auth):
    return subprocess.Popen(["Xvfb", f":{n}", "-auth", auth, "-nolisten", "tcp", "-screen", "0", "640x480x24",
                             "-noreset"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def stop(p):
    if p and p.poll() is None:
        p.terminate()
        try:
            p.wait(3)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def ask(env, *args):
    p = subprocess.run([BIN, *args], env=env, capture_output=True, text=True, timeout=10)
    return p.returncode, p.stdout


def cookie_file(path, n, hexkey):
    open(path, "wb").close()
    subprocess.run(["xauth", "-f", path, "add", f":{n}", ".", hexkey], capture_output=True, check=True,
                   env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": os.path.dirname(path)})


def main():
    s = Session(wm=False)
    try:
        dead_display(s)
        no_display(s)
        harness_guard(s)
        no_wait_offscreen(s)
        working_display(s)
        late_display(s)
    finally:
        s.close()
    return summary("display")


def dead_display(s):
    n = free_display(700 + os.getpid() % 100)
    rc, err, secs = run_app(env_for(s, "dead", DISPLAY=f":{n}", QT_QPA_PLATFORM=None, NFUA_DISPLAY_WAIT="1"), "--hidden")
    lines = [ln for ln in err.splitlines() if ln.strip()]
    m = LINE.match(lines[0]) if len(lines) == 1 else None
    check("dead display: exit 75, no signal (no SIGABRT in Qt's xcb plugin)", rc == 75, (rc, err[-400:]))
    check("dead display: exactly one line naming the app and the display",
          m is not None and m.group(1) == f":{n}" and m.group(2) == "1" and m.group(3).startswith("cannot connect ("),
          lines)
    check("dead display: gives up after about NFUA_DISPLAY_WAIT=1 s", 0.85 <= secs <= 3.0, round(secs, 2))
    rc, err, secs = run_app(env_for(s, "xcb", DISPLAY=f":{n}", QT_QPA_PLATFORM="xcb", NFUA_DISPLAY_WAIT="0.5"), "--hidden")
    check("QT_QPA_PLATFORM=xcb waits too (0.5 s), then 75", rc == 75 and 0.4 <= secs <= 2.5 and len(wait_lines(err)) == 1,
          (rc, round(secs, 2), err[-300:]))
    # the same semantics as the library: a value that is no number is the default (8 s); shown in the line
    rc, err, secs = run_app(env_for(s, "dflt", DISPLAY="no-display-here", QT_QPA_PLATFORM=None,
                                    NFUA_DISPLAY_WAIT="x"), "--hidden")
    check("an unreadable DISPLAY: 75 at once, the library's reason, the default wait in the line",
          rc == 75 and secs < 1.5 and wait_lines(err) == [
              "nfua-taskmgr: no X display no-display-here after 8 s (cannot read DISPLAY 'no-display-here'); "
              "exit 75 so it can be started again"], (rc, round(secs, 2), err[-300:]))


def no_display(s):
    rc, err, secs = run_app(env_for(s, "unset", DISPLAY=None, QT_QPA_PLATFORM="xcb"), "--hidden")
    check("DISPLAY not set (xcb): exit 75 at once with the one line",
          rc == 75 and secs < 1.5 and wait_lines(err) == [
              "nfua-taskmgr: no X display (DISPLAY not set) after 8 s (no DISPLAY); exit 75 so it can be started again"],
          (rc, round(secs, 2), err[-300:]))


def harness_guard(s):
    # :5 is never served here (and the probe must not even try it inside a harness)
    rc, err, secs = run_app(env_for(s, "guard", DISPLAY=":5", QT_QPA_PLATFORM=None, NFUA_HARNESS="1",
                                    NFUA_DISPLAY_WAIT="3"), "--hidden")
    check("inside a test harness a display below :100 is never tried (75 at once)",
          rc == 75 and secs < 1.5 and any("a test never connects to :5 (only :100 and up)" in ln for ln in wait_lines(err)),
          (rc, round(secs, 2), err[-300:]))


def no_wait_offscreen(s):
    n = free_display(800 + os.getpid() % 100)
    for tag, extra, args in (("off", {"QT_QPA_PLATFORM": "offscreen"}, ()),
                             ("arg", {"QT_QPA_PLATFORM": None}, ("-platform", "offscreen"))):
        e = env_for(s, tag, DISPLAY=f":{n}", NFUA_DISPLAY_WAIT="5", **extra)
        errf = open(os.path.join(s.tmp, f"stderr-{tag}.log"), "w+")
        t = time.monotonic()
        p = subprocess.Popen([BIN, "--hidden", *args], env=e, stdout=subprocess.DEVNULL,
                             stderr=errf, start_new_session=True, preexec_fn=core_off)
        up = wait_for(lambda: ask(e, "--status")[0] == 0, 4)
        took = time.monotonic() - t
        ask(e, "--quit")
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
        errf.seek(0)
        err = errf.read()
        label = "QT_QPA_PLATFORM=offscreen" if tag == "off" else "-platform offscreen"
        check(f"{label} with a dead DISPLAY: starts without waiting (NFUA_DISPLAY_WAIT=5 unused)",
              up and took < 3.0 and not wait_lines(err), (up, round(took, 2), err[-300:]))


def working_display(s):
    """The harness's own screen (:100 and up): the copy starts as before, answered at the first try."""
    s.start("--hidden")
    err = s.stderr()
    check("harness display: the app starts as before", s.app.poll() is None, err[-300:])
    check("harness display: answered at the first try (no wait line)", not wait_lines(err), wait_lines(err))
    rc, out, secs = s.client("--status")
    check("harness display: the running copy answers", rc == 0 and '"running":true' in out.replace(" ", ""), out[:200])


def late_display(s):
    """X comes up while the copy waits: the later tries do the full X11 setup with the Xauthority cookie, the
    copy starts once the server serves and says so in one line. With the wrong cookie it never gets in: 75."""
    n = free_display(900 + os.getpid() % 90)
    good = os.path.join(s.tmp, "auth-good")
    wrong = os.path.join(s.tmp, "auth-wrong")
    cookie_file(good, n, "00112233445566778899aabbccddeeff")
    cookie_file(wrong, n, "ffeeddccbbaa99887766554433221100")
    # wrong cookie: refused on every try after the server is up
    srv = None
    try:
        e = env_for(s, "wrong", DISPLAY=f":{n}", QT_QPA_PLATFORM=None, XAUTHORITY=wrong, NFUA_DISPLAY_WAIT="2.5")
        p = subprocess.Popen([BIN, "--hidden"], env=e, stdout=subprocess.DEVNULL,
                             stderr=subprocess.PIPE, text=True, start_new_session=True,
                             preexec_fn=core_off)
        time.sleep(0.6)
        srv = start_server(n, good)
        try:
            _out, err = p.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            _out, err = p.communicate()
        lines = wait_lines(err)
        check("wrong cookie: the later tries do the full setup and are refused: exit 75, one line",
              p.returncode == 75 and len(lines) == 1 and "refused:" in lines[0], (p.returncode, err[-400:]))
    finally:
        stop(srv)
    for _ in range(40):                                   # the server's lock and socket are gone
        if not os.path.exists(f"/tmp/.X{n}-lock"):
            break
        time.sleep(0.05)
    srv = None
    try:
        e = env_for(s, "late", DISPLAY=f":{n}", QT_QPA_PLATFORM=None, XAUTHORITY=good, NFUA_DISPLAY_WAIT="8")
        errf = open(os.path.join(s.tmp, "stderr-late.log"), "w+")
        t = time.monotonic()
        p = subprocess.Popen([BIN, "--hidden"], env=e, stdout=subprocess.DEVNULL,
                             stderr=errf, start_new_session=True, preexec_fn=core_off)
        time.sleep(1.0)
        alive_while_waiting = p.poll() is None
        srv = start_server(n, good)
        up = wait_for(lambda: ask(e, "--status")[0] == 0, 12)
        took = time.monotonic() - t
        ask(e, "--quit")
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
        errf.seek(0)
        lines = wait_lines(errf.read())
        check("late display: the copy keeps waiting (no abort) while X is not there", alive_while_waiting)
        check("late display: starts once X serves (right cookie), well inside the 8 s", up and took < 7, (up, round(took, 2)))
        check("late display: one line 'display :N answered after S s (T tries)'",
              len(lines) == 1 and re.match(rf"^nfua-taskmgr: display :{n} answered after [0-9.]+ s \(\d+ tries\)$", lines[0]),
              lines)
        check("late display: exits normally on --quit", p.returncode == 0, p.returncode)
    finally:
        stop(srv)


if __name__ == "__main__":
    sys.exit(main())
