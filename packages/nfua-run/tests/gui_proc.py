#!/usr/bin/env python3
"""The Run box as real processes on the harness's private hidden screen (never :0): cold start
time, a second start raises the open box (and hands over its text), hooks while it is open,
--quit, four starts at once -> one box. Launches go to the NFUA_RUN_DRYRUN stand-in."""

import json
import os
import statistics
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from sandbox import Sandbox, HERE  # noqa: E402

from nfua_common import x11  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "hidden screen only"
t = Checks("run processes")
sb = Sandbox()
RUN = os.path.join(HERE, "run.py")
ENV = dict(os.environ)
ENV.update({k: v for k, v in sb.env.items() if k != "PATH"})
ENV["PATH"] = sb.bin + ":/usr/bin:/bin"
RESULTS = {}


def cli(*args, timeout=20):
    t0 = time.monotonic()
    p = subprocess.run([sys.executable, RUN, *args], env=ENV, capture_output=True, text=True, timeout=timeout)
    p.ms = (time.monotonic() - t0) * 1000
    return p


def status():
    return json.loads(cli("--status").stdout)


def start(*args, t0=True):
    env = dict(ENV)
    if t0:
        env["NFUA_RUN_T0"] = "%.6f" % time.time()
    return subprocess.Popen([sys.executable, RUN, *args], env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)


def wait(cond, s=8.0):
    end = time.monotonic() + s
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return cond()


def visible_ms(p):
    """The 'visible after N ms' line the box prints on its first paint (NFUA_RUN_T0)."""
    line = p.stderr.readline()
    try:
        return float(line.split("after")[1].split("ms")[0])
    except (IndexError, ValueError):
        return None


def quit_box(p):
    cli("--quit")
    try:
        p.wait(8)
    except subprocess.TimeoutExpired:
        p.kill()
        return False
    return True


def cold_start():
    times = []
    for _ in range(5):
        p = start("notepad")
        ms = visible_ms(p)
        if ms is not None:
            times.append(ms)
        wait(lambda: status().get("visible"))
        quit_box(p)
    med = statistics.median(times) if times else None
    RESULTS["cold_start_ms"] = times
    print("cold start to the first paint: %s ms (median %s)" % (", ".join("%.0f" % x for x in times),
                                                                  "%.0f" % med if med else "?"), flush=True)
    t.ok(len(times) == 5, "five cold starts printed their time", times)
    t.ok(med is not None and med < 400, "cold start under 400 ms (median %s ms)" % med, times)


def single_instance():
    p = start("notepad", t0=False)
    t.ok(wait(lambda: status().get("visible")), "the box is open")
    st = status()
    t.ok(st["running"] and st["text"] == "notepad" and st["ok_enabled"], "--status while open: text, OK enabled", st)
    pid = st["pid"]
    r = cli("calc")
    RESULTS["hand_over_ms"] = round(r.ms)
    print("second start (hand-over, no Qt): %.0f ms" % r.ms, flush=True)
    t.ok(r.returncode == 0 and r.ms < 1500, "a second start ends at once (%.0f ms)" % r.ms, r.stderr)
    st = status()
    t.ok(st["pid"] == pid and st["text"] == "calc", "... and hands its text to the open box", st)
    cli()
    t.eq(status()["text"], "calc", "a second start without text keeps the text")
    active = x11.active_window()
    t.ok(active is not None, "a window is active after the raise", active)
    r = cli("--get", "history_size")
    t.ok(r.returncode == 0 and r.stdout.strip() == "26", "--get while open", r.stdout + r.stderr)
    r = cli("--set", "autocomplete", "off")
    t.ok(r.returncode == 0 and status()["settings"]["autocomplete"] is False, "--set while open applies", r.stderr)
    cli("--set", "autocomplete", "on")
    r = cli("--set", "history_size", "0")
    t.ok(r.returncode == 1, "--set bad value while open -> exit 1", r.stderr)
    import hooks
    os.environ.update({k: v for k, v in sb.env.items() if k.startswith(("XDG_", "NFUA_RUN_"))})
    hooks.add_history("one")
    r = cli("--do", "clear_history")
    t.ok(r.returncode == 0 and status()["history_items"] == 0, "--do clear_history while open", r.stderr)
    t.ok(quit_box(p), "--quit closes the box and the process ends")
    t.eq(status()["running"], False, "--status after quit: not running")
    t.eq(p.returncode, 0, "exit code 0")


def race():
    ps = [start("race%d" % i, t0=False) for i in range(4)]
    wait(lambda: status().get("visible"))
    time.sleep(1.0)
    alive = [p for p in ps if p.poll() is None]
    t.eq(len(alive), 1, "four starts at once: one box stays")
    t.ok(all(p.returncode == 0 for p in ps if p.poll() is not None), "the others ended with exit 0",
         [p.returncode for p in ps])
    for p in alive:
        quit_box(p)


def launch_from_box():
    p = start("~/Downloads", t0=False)
    wait(lambda: status().get("visible"))
    n = len(sb.launches())
    # OK from outside the box: the box's own path, through the socket? No such command on
    # purpose; the GUI test presses Enter in-process. Here: only that nothing ran on its own.
    t.eq(len(sb.launches()), n, "opening the box starts nothing by itself")
    quit_box(p)


for fn in (cold_start, single_instance, race, launch_from_box):
    t.section(fn)
t.eq(sb.ran(), [], "no stand-in program was started")
print("RESULTS " + json.dumps(RESULTS), flush=True)
sb.cleanup()
sys.exit(t.finish())
