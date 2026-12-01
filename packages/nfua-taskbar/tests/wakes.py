#!/usr/bin/env python3
"""Idle cost of the taskbar, per source, on the private display of tests/hidden.sh:
    tests/hidden.sh <workdir> python3 tests/wakes.py [seconds] [busy | busy=title,files,names]
Starts the taskbar in this process with every GLib timer / idle / fd watch counted by the line that
made it, opens a few stand-in windows and tray icons, lets it settle, then counts for `seconds`
(default 10) while nothing is touched. Prints the wake-ups of the main thread (voluntary context
switches, what `win10shell --doctor` measures) and the calls per source, to the terminal and into
the taskbar's log. It is a test (tests/idle.sh runs it in the sweep); the last line is
"N checks, M failed". The checks:
  - nothing repeats: no timer, idle or fd source ran more often than once in 5 seconds;
  - the resident helpers: one `pactl subscribe` shared by the speaker icon and the microphone rule
    (pasub.py), no `pw-dump --monitor` while the machine has no camera device node;
  - the solar clock's timer runs at most once a minute (when its countdown's minute changes);
  - the bar's own X connection reads no PropertyNotify of other programs' windows (XApp progress
    comes from GDK's connection, where libwnck selected those events anyway);
  - the Task View button (on by default) is there, its state file (written "closed" before the
    start, as Alt+Tab does) is watched by inotify on that one file (not a timer, not its folder),
    and no source of items.py ran;
  - the main thread woke at most once in 2 seconds, not counting the solar clock's minute step
    (about 10 questions to the X server = up to 12 wake-ups).
With `busy` other programs work meanwhile (tests/fakebusy.py: a window whose title changes 5 times a
second, temp files in the runtime folder 5 a second, a D-Bus name coming and going twice a second);
then every entry into the taskbar's code is counted too (which handler ran, how often) and the
helper threads are listed. A title change costs the main thread about 5 switches that the taskbar
cannot avoid (libwnck reads the window's four name properties from the X server, one blocking
question each), so with `busy` the verdict is: the taskbar's own handlers do no more than follow
the titles (nothing else runs more than once a second) and the helper threads stay asleep.
"""
import os
import runpy
import subprocess
import sys
import time
import traceback

assert os.environ.get("DISPLAY") not in (":0", ":0.0", None, ""), "never :0"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
ARGS = sys.argv[1:]
BUSY = any(a.startswith("busy") for a in ARGS)                 # busy  or  busy=title,files,names
KINDS = next((a[5:].split(",") for a in ARGS if a.startswith("busy=")), [])
SECONDS = float(next((a for a in ARGS if a.replace(".", "").isdigit()), 10))
sys.path.insert(0, ROOT)
import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
from gi.repository import GLib  # noqa: E402

counts = {}
intervals = {}           # (kind, where) -> the shortest interval (ms) a timer of that place was made with


def site():
    for f in reversed(traceback.extract_stack()[:-2]):
        if f.filename.startswith(ROOT) and not f.filename.startswith(HERE):
            return "%s:%d" % (os.path.basename(f.filename), f.lineno)
    return "?"


def counted(kind, where, fn):
    def call(*a, **k):
        counts[(kind, where)] = counts.get((kind, where), 0) + 1
        return fn(*a, **k)
    return call


def wrap(name, kind, pos):
    real = getattr(GLib, name)

    def patched(*a, **k):
        a = list(a)
        i = pos if callable(a[pos]) else next(n for n, x in enumerate(a) if callable(x))
        where = site()
        if kind == "timer" and i > 0 and isinstance(a[i - 1], (int, float)):
            ms = a[i - 1] * (1000 if name == "timeout_add_seconds" else 1)
            intervals[(kind, where)] = min(ms, intervals.get((kind, where), ms))
        a[i] = counted(kind, where, a[i])
        return real(*a, **k)
    setattr(GLib, name, patched)


wrap("timeout_add", "timer", 1)
wrap("timeout_add_seconds", "timer", 1)
wrap("idle_add", "idle", 0)
wrap("io_add_watch", "fd", 2)


def switches(tid=None):
    with open("/proc/self/task/%d/status" % (tid or os.getpid())) as f:
        return int(next(l for l in f if l.startswith("voluntary")).split()[1])


def children():
    """The resident helper programs this taskbar runs: [(pid, argv)] of its child processes."""
    out = []
    me = os.getpid()
    for p in os.listdir("/proc"):
        if not p.isdigit():
            continue
        try:
            with open("/proc/%s/stat" % p) as f:
                ppid = int(f.read().rsplit(")", 1)[1].split()[1])
            if ppid != me:
                continue
            with open("/proc/%s/cmdline" % p, "rb") as f:
                argv = [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a]
        except (OSError, ValueError, IndexError):
            continue
        out.append((int(p), argv))
    return out


def own_property_events():
    """PropertyNotify events read on the bar's own X connection so far (xutil.X.property_events)."""
    import gc
    xu = sys.modules.get("xutil")
    return sum(getattr(o, "property_events", 0) for o in gc.get_objects() if xu is not None and type(o) is getattr(xu, "X", None))


def threads():
    out = {}
    for t in os.listdir("/proc/self/task"):
        try:
            with open("/proc/self/task/%s/comm" % t) as f:
                out[int(t)] = (f.read().strip(), switches(int(t)))
        except OSError:
            pass
    return out


entries = {}


def profile(frame, event, _arg):
    """Every entry from outside (GLib, GTK, wnck) into the taskbar's own code."""
    if event == "call":
        code = frame.f_code
        if code.co_filename.startswith(ROOT) and not code.co_filename.startswith(HERE):
            back = frame.f_back
            if back is None or not back.f_code.co_filename.startswith(ROOT) or back.f_code.co_filename.startswith(HERE):
                k = "%s:%s:%d" % (os.path.basename(code.co_filename), code.co_name, code.co_firstlineno)
                entries[k] = entries.get(k, 0) + 1


def measure():
    counts.clear()
    t0, v0, th0 = time.monotonic(), switches(), threads()
    p0 = own_property_events()
    if BUSY:
        sys.setprofile(profile)

    def done():
        dt = time.monotonic() - t0
        v = switches() - v0
        out = sys.__stdout__                         # the taskbar made its log the standard output

        def say(text):
            print(text)
            if out is not sys.stdout:
                print(text, file=out, flush=True)
        say("idle for %.1f s: %d wake-ups of the main thread = %.2f a second" % (dt, v, v / dt))
        for (kind, where), n in sorted(counts.items(), key=lambda kv: -kv[1]):
            say("  %-5s %-22s %5d   %.2f a second" % (kind, where, n, n / dt))
        sys.setprofile(None)
        # (xutil.py:_filter: GDK's global event filter looking at the events GDK reads anyway, for the
        # XApp progress atoms; it costs no wake-up)
        expected = ("xutil.py:prepare", "xutil.py:check", "xutil.py:_filter", "tasks.py:_name_changed", "taskbar.py:write")
        extra = sum(n for k, n in entries.items() if not k.startswith(expected))
        helpers = sum(n - th0[tid][1] for tid, (name, n) in threads().items() if tid != os.getpid() and tid in th0)
        for k, n in sorted(entries.items(), key=lambda kv: -kv[1])[:25]:
            say("  entry %-40s %5d   %.2f a second" % (k, n, n / dt))
        for tid, (name, n) in sorted(threads().items()):
            if tid != os.getpid() and tid in th0 and n - th0[tid][1]:
                say("  thread %-20s %5d   %.2f a second" % (name, n - th0[tid][1], (n - th0[tid][1]) / dt))
        props = own_property_events() - p0
        kids_now = children()
        say("  the bar's own X connection: %d PropertyNotify events" % props)
        for pid, argv in kids_now:
            say("  helper %d %s" % (pid, " ".join(argv)[:120]))
        sys.stdout.flush()
        for p in kids:
            p.terminate()
        # every run: the resident helpers (one `pactl subscribe` for volume and the microphone, `pw-dump`
        # only while a camera device is there) and the solar clock's timer (once a minute at most)
        def is_cmd(argv, name, *args):
            i = next((n for n, a in enumerate(argv) if os.path.basename(a) == name), None)
            return i is not None and list(argv[i + 1:i + 1 + len(args)]) == list(args)
        mine = [a for _p, a in kids_now if not any(os.path.basename(x) in ("fakewins.py", "fakexembed.py", "fakebusy.py")
                                                   for x in a[:2])]
        subs = sum(1 for a in mine if is_cmd(a, "pactl", "subscribe") or (a and os.path.basename(a[0]) == "pactl-subscribe"))
        cams = [n for n in os.listdir("/dev") if n.startswith(("video", "media"))]
        pw = sum(1 for a in mine if is_cmd(a, "pw-dump"))
        solar_ms = [ms for (kind, where), ms in intervals.items() if kind == "timer" and where.startswith("solar.py")]
        solar_runs = sum(n for (kind, where), n in counts.items() if kind == "timer" and where.startswith("solar.py"))
        common = [("the bar's own X connection gets no PropertyNotify of other programs' windows (%d)" % props,
                   props == 0),
                  ("one `pactl subscribe` for the volume icon and the microphone state together (%d running)" % subs,
                   subs <= 1),
                  ("no resident `pw-dump` while this machine has no camera device (%d running, /dev: %s)"
                   % (pw, ", ".join(cams) or "none"), pw == 0 if not cams else pw <= 1),
                  ("the solar clock wakes at most once a minute, when its countdown changes (%d times in %.0f s, "
                   "waits %s ms)" % (solar_runs, dt, sorted(set(solar_ms)) or "-"),
                   solar_runs <= int(dt / 60.0) + 1 and all(ms >= 1000 for ms in solar_ms))]
        if BUSY:
            say("  other entries %.2f a second, helper threads %.2f a second" % (extra / dt, helpers / dt))
            oks = [("busy: the taskbar's own handlers do no more than follow the titles (%.2f other entries a second)"
                    % (extra / dt), extra / dt <= 1.0),
                   ("busy: the helper threads stay asleep (%.2f wake-ups a second)" % (helpers / dt), helpers / dt <= 1.0)]
        else:
            solar = sum(n for (kind, where), n in counts.items() if kind == "timer" and where.startswith("solar.py"))
            clock = sum(n for (kind, where), n in counts.items() if kind == "timer" and where.startswith("cal.py"))
            often = ["%s %s x%d" % (kind, where, n) for (kind, where), n in counts.items()
                     if n > dt / 5.0 + 1 and not where.startswith("solar.py")]
            rest = max(0, v - 12 * solar - 12 * min(clock, 1))
            import gc
            tv = [o for o in gc.get_objects() if type(o).__name__ == "TaskView" and getattr(o, "get_realized", lambda: False)()]
            tvw = tv[0].state() if tv else {}
            mine = ["%s %s x%d" % (kind, where, n) for (kind, where), n in counts.items() if where.startswith("items.py")]
            oks = [("the Task View button is on the bar, its state file watched by inotify on the file itself (%s), "
                    "and none of its code ran while idle%s" % (tvw.get("watching"), (": " + ", ".join(mine)) if mine else ""),
                    len(tv) == 1 and tvw.get("watching") == "file" and not mine),
                   ("nothing repeats while idle (no source more than once in 5 s)%s"
                    % ((": " + ", ".join(often)) if often else ""), not often),
                   ("the main thread wakes at most once in 2 s besides the solar clock's %d refreshes "
                    "(%d of %d wake-ups left = %.2f a second)" % (solar, rest, v, rest / dt), rest / dt <= 0.5)]
        oks = common + oks
        for name, ok in oks:
            say("%s  %s" % ("ok  " if ok else "FAIL", name))
        bad = sum(1 for _n, ok in oks if not ok)
        say("\n%d checks, %d failed" % (len(oks), bad))
        sys.stdout.flush()
        out.flush()
        os._exit(1 if bad else 0)
    GLib.timeout_add(int(SECONDS * 1000), done)
    return False


kids = [subprocess.Popen([sys.executable, os.path.join(HERE, "fakewins.py"), "idle", "6"], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)] if os.path.exists(os.path.join(HERE, "fakewins.py")) else []
kids.append(subprocess.Popen([sys.executable, os.path.join(HERE, "fakexembed.py"), "legacy", "dialog-information",
                              os.path.join(os.environ["W"], "xembed.log"), "legacyapp"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
if BUSY:
    kids.append(subprocess.Popen([sys.executable, os.path.join(HERE, "fakebusy.py")] + KINDS, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL))
# the state files the start menu and Alt+Tab write when they start ("closed"): with them there the
# taskbar watches the files themselves (without them: their folder, until they appear)
for _n in ("nfua-startmenu.state", "nfua-alttab-taskview.state"):
    with open(os.path.join(os.environ["XDG_RUNTIME_DIR"], _n), "w") as _f:
        _f.write("closed\n")
GLib.timeout_add(6000, measure)                 # start-up, first pictures and icon docking are over
sys.argv = [os.path.join(ROOT, "taskbar.py")]
runpy.run_path(sys.argv[0], run_name="__main__")
