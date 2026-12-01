#!/usr/bin/python3
"""The doctor's idle-cost check (idle_wakeups + idle_check) on stand-in readings: no X server, no
real process is read.  The wake-up counts, the X server's idle time, the X listener and the
clock are all stand-ins put into nfua_shell's module.  Run: python3 tests/test_idlewake.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
import nfua_shell as W

TALKS_X = W.talks_x                 # the real one, checked at the end

n_fail = n_pass = 0


def check(name, ok, why=""):
    global n_pass, n_fail
    n_pass, n_fail = n_pass + bool(ok), n_fail + (not ok)
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "  (%s)" % why if why else ""), flush=True)


class Clock:
    """A clock that moves only when the doctor sleeps (and a few ms per reading)."""
    def __init__(self):
        self.t = 1000.0

    def now(self):
        self.t += 0.001
        return self.t

    def sleep(self, s):
        self.t += s


class NoWatch:
    """The X property listener's stand-in: no window changed (or None: it could not listen)."""
    result = (0, 0)

    def __init__(self, display=None):
        self.dpy = None

    def stop(self):
        return NoWatch.result


def stage(apps, plan, idle, x_libs):
    """Put stand-ins into the module.  PLAN: {pid: [(main, all threads, X thread or None) per window]}
    = the wake-ups in each window; IDLE: the X server's idle time (ms) read after each window, or None;
    X_LIBS: {pid: True / False / None} = the X client library loaded."""
    clock = Clock()
    W.idle_clock, W.idle_sleep = clock.now, clock.sleep
    W.XWatch = NoWatch
    W.scan = lambda: []
    W.find_procs = lambda a, table: ([{"role": "main", "pid": a["pid"], "started": 1}], [])
    W.busy_fields = lambda a: ""
    W.talks_x = lambda pid: x_libs.get(pid)
    counters = {pid: [0, 0, 0] for pid in plan}
    reads = {pid: 0 for pid in plan}

    def switches(pid):
        k = reads[pid]
        reads[pid] += 1
        if k % 2 == 1:                              # the reading after a window: add that window's wake-ups
            m, t, x = plan[pid][k // 2]
            counters[pid][0] += m
            counters[pid][1] += t
            if x is not None:
                counters[pid][2] += x
        c = counters[pid]
        return c[0], c[1], (c[2] if plan[pid][0][2] is not None else None)
    W.switches = switches
    seq = list(idle)
    W.user_idle_ms = lambda: seq.pop(0) if seq else None
    rows = W.idle_wakeups(apps, seconds=10)
    return {r["id"]: r for r in rows}, len(idle) - len(seq)


def app(i, pid, **kw):
    return dict({"id": i, "kind": "resident", "pid": pid}, **kw)


QT, C, PY = 101, 102, 103          # a Qt app (own X thread), a single-threaded C daemon, a daemon with no X at all
APPS = [app("qtapp", QT), app("cdaemon", C), app("nox", PY)]
LIBS = {QT: True, C: True, PY: False}

# 1. the user moves the mouse in every window: the C daemon is not judged, the others are
plan = {QT: [(40, 60, 38)] * 3, C: [(90, 90, None), (80, 80, None), (70, 70, None)], PY: [(2, 2, None)] * 3}
rows, asked = stage(APPS, plan, [1200, 300, 4000], LIBS)
check("input in every window: three windows tried", asked == 3, str(asked))
c = rows["cdaemon"]
check("the single-threaded C daemon is not judged", not c["judged"] and c["input_seen"] == 3, str(c))
check("the Qt app is still judged by subtraction (40 - 38 = 2)", rows["qtapp"]["judged"] and rows["qtapp"]["main"] == 2,
      str(rows["qtapp"]))
check("a daemon with no X client library is judged in any window", rows["nox"]["judged"] and rows["nox"]["main"] == 2,
      str(rows["nox"]))
name, bad, rest, unknown, known = W.idle_check(list(rows.values()))
check("no problem is reported for the C daemon's 70..90 wake-ups", not bad, str(bad))
check("it reads 'not judged (user active)'", "cdaemon 70 (raw 70) (not judged (user active)" in rest, rest)
check("the known line names it too", "not judged (user active): cdaemon" in known, known)
check("the check is not unknown", not unknown)

# 2. the same, but the same daemon idles at 90 wake-ups with nobody at the desk: it is a problem
plan = {QT: [(40, 60, 38)], C: [(90, 90, None)], PY: [(2, 2, None)]}
rows, asked = stage(APPS, plan, [60000], LIBS)
check("a quiet window (idle 60 s): one window is enough", asked == 1, str(asked))
check("the C daemon is judged there", rows["cdaemon"]["judged"] and rows["cdaemon"]["main"] == 90, str(rows["cdaemon"]))
name, bad, rest, unknown, known = W.idle_check(list(rows.values()))
check("and its 90 wake-ups are reported", len(bad) == 1 and bad[0].startswith("cdaemon: 90 of its own"), str(bad))

# 3. input in the first two windows, quiet in the third: the quiet window's count is the one judged,
#    even though a busy window had fewer wake-ups (the busy ones never count)
plan = {QT: [(40, 60, 38)] * 3, C: [(3, 3, None), (1, 1, None), (4, 4, None)], PY: [(2, 2, None)] * 3}
rows, asked = stage(APPS, plan, [500, 900, 15000], LIBS)
c = rows["cdaemon"]
check("busy, busy, quiet: three windows, the C daemon judged on the quiet one (4, not the busy 1)",
      asked == 3 and c["judged"] and c["main"] == 4 and c["input_seen"] is None, str(c))
name, bad, rest, unknown, known = W.idle_check(list(rows.values()))
check("... 4 is under the limit: no problem, no 'user active' note", not bad and "user active" not in rest
      and "user active" not in known, rest)

# 4. the idle time must cover the whole window: input 2 s before the end of a 10 s window is not quiet
plan = {QT: [(40, 60, 38)] * 3, C: [(50, 50, None)] * 3, PY: [(2, 2, None)] * 3}
rows, asked = stage(APPS, plan, [9999, 9000, 2000], LIBS)
check("idle 9999 ms after a 10 s window is not quiet", not rows["cdaemon"]["judged"] and asked == 3, str(rows["cdaemon"]))

# 5. the idle time cannot be read (no screen saver extension): the C daemon is not judged, said so
plan = {QT: [(40, 60, 38)], C: [(50, 50, None)], PY: [(2, 2, None)]}
rows, asked = stage(APPS, plan, [None], LIBS)
c = rows["cdaemon"]
check("no idle reading: not judged", not c["judged"] and c["input_seen"] == 0, str(c))
name, bad, rest, unknown, known = W.idle_check(list(rows.values()))
check("... 'user input could not be read', no problem", not bad and "user input could not be read" in rest, rest)

# 6. maps that cannot be read: treated as an X client (no false problem while the user is active)
plan = {QT: [(40, 60, 38)] * 3, C: [(90, 90, None)] * 3, PY: [(2, 2, None)] * 3}
rows, asked = stage(APPS, plan, [10, 10, 10], {QT: True, C: None, PY: False})
check("unreadable maps: judged only in quiet windows", not rows["cdaemon"]["judged"], str(rows["cdaemon"]))

# 7. the GTK taskbar rule stays: x_events = "windows" + a window change = event-driven, even when quiet
apps = [app("gtkbar", C, x_events="windows")]
NoWatch.result = (3, 2)
rows, asked = stage(apps, {C: [(30, 30, None)] * 3}, [20000, 20000, 20000], {C: True})
NoWatch.result = (0, 0)
g = rows["gtkbar"]
check("x_events = windows with 5 window changes in a quiet window: event-driven, not judged",
      not g["judged"] and g["input_seen"] is None and g["changes"] == 5, str(g))
name, bad, rest, unknown, known = W.idle_check([g])
check("... its text is the event-driven one", "event-driven, not judged: 5 window property changes" in rest, rest)

# 8. no resident app runs: unknown, as before
name, bad, rest, unknown, known = W.idle_check([])
check("no rows: 'no resident app runs', unknown", rest == "no resident app runs" and unknown and not bad)

# 9. the real talks_x reads /proc/<pid>/maps
check("talks_x: this test process has no X client library", TALKS_X(os.getpid()) is False)
check("talks_x: a pid that does not exist gives None", TALKS_X(2 ** 22 + 7) is None)

print("\n%d checks passed, %d failed" % (n_pass, n_fail))
sys.exit(1 if n_fail else 0)
