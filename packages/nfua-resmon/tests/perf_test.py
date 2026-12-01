"""What the open window costs: the real program (run.py) on the hidden 4K screen, CPU time of
its process per tab (median of 3 runs of 8 s, nanoseconds from schedstat), and the memory it holds.

Robust under load (2026-11-19: 2.6-3.0 % for the Overview tab while other suites ran, 1.8 % quiet):
the cost of the data part grows with the number of processes on the machine (other suites start
hundreds) and with CPU contention, which says nothing about the program. So a calibration probe
(tests/calib_probe.py: the same Sampler.tick with the same tab's `want`, once a second, no GUI)
runs in the same seconds, and the checks are split:
* GUI part = window - probe, against GUI_LIMIT (does not depend on the process count);
* data part = probe ms per tick per 100 processes, against DATA_LIMIT (a sampler regression
  still fails on a busy machine);
* the whole window against a hard ceiling HARD_LIMIT (scaled by the process count above 300),
  so nothing can hide behind a slow probe.
The old single 2.5 % check is applied only when the machine is quiet (< 350 processes); this
PC idles at ~650 now, so the three checks above are the ones that normally decide."""
import json
import os
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
if os.environ.get("DISPLAY", "") in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen")
from nfua_resmon import wire   # noqa: E402,F401
from nfua_common import automation, instance   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

t = Checks("perf")
LIMIT = float(os.environ.get("NFUA_RESMON_CPU_LIMIT", "2.5"))     # % of one core, quiet machine
GUI_LIMIT = 2.2          # % of one core: window minus probe (overview 1.4 % quiet, 1.6 % loaded; +40 % like the old 2.5 / 1.8)
DATA_LIMIT = 3.0         # ms per tick per 100 processes (overview 1.6 quiet, 2.1 loaded at 650; doubling fails)
HARD_LIMIT = 3.0         # % of one core for the whole window, scaled by processes / 300 above 300
QUIET_PROCS = 350
PROBE = os.path.join(HERE, "tests", "calib_probe.py")
WANT = {"overview": "procs,io,net,freq", "cpu": "procs,freq", "memory": "procs",
        "disk": "procs,io,files", "network": "procs,net,listen"}
env = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
p = subprocess.Popen([sys.executable, os.path.join(HERE, "run.py")], env=env)
SOCK = instance.socket_path("nfua-resmon")


def cpu_ns(pid):
    """CPU time of every thread of pid in ns (schedstat: no 10 ms tick steps)."""
    total = 0
    d = "/proc/%d/task" % pid
    for tid in os.listdir(d):
        try:
            with open("%s/%s/schedstat" % (d, tid)) as f:
                total += int(f.read().split()[0])
        except (OSError, ValueError, IndexError):
            pass                               # thread gone
    return total


def nprocs():
    return sum(1 for n in os.listdir("/proc") if n.isdigit())


def ask(line):
    return instance.ask(SOCK, line, timeout=5)


def status():
    r = ask("STATUS")
    try:
        return json.loads(r)
    except (TypeError, ValueError):
        return {}


results = {}
try:
    end = time.monotonic() + 20
    while time.monotonic() < end and not status().get("painted"):
        time.sleep(0.2)
    t.ok(status().get("painted"), "the program starts and paints")
    for tab in ("overview", "cpu", "memory", "disk", "network"):
        subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--tab", tab], env=env, timeout=20)
        probe = subprocess.Popen([sys.executable, PROBE, WANT[tab]], env=env, stdin=subprocess.PIPE)
        try:
            time.sleep(3.0)                    # first fill, graphs made, probe warm
            app, data, procs = [], [], []
            for _ in range(3):
                a, b, t0 = cpu_ns(p.pid), cpu_ns(probe.pid), time.monotonic()
                time.sleep(8.0)
                dt = time.monotonic() - t0
                app.append(100.0 * (cpu_ns(p.pid) - a) / 1e9 / dt)
                data.append(100.0 * (cpu_ns(probe.pid) - b) / 1e9 / dt)
                procs.append(nprocs())
        finally:
            probe.stdin.close()
            probe.wait(10)
        med, dmed, n = statistics.median(app), statistics.median(data), statistics.median(procs)
        gui = statistics.median(x - y for x, y in zip(app, data))
        per100 = 10.0 * dmed * 100.0 / n       # % of a core at 1 tick/s = 10 ms per tick per 1 %
        results[tab] = {"window": round(med, 2), "probe": round(dmed, 2), "gui": round(gui, 2),
                        "data_ms_per_100": round(per100, 2), "procs": n}
        hard = HARD_LIMIT * max(1.0, n / 300.0)
        t.ok(gui < GUI_LIMIT, "%s tab GUI part: %.2f %% of one core (window %.2f - probe %.2f; limit %.1f %%)"
             % (tab, gui, med, dmed, GUI_LIMIT))
        t.ok(per100 < DATA_LIMIT, "%s tab data part: %.2f ms per tick per 100 processes (%d processes; limit %.1f)"
             % (tab, per100, n, DATA_LIMIT))
        t.ok(med < hard, "%s tab whole window: %.2f %% of one core (runs %s; ceiling %.1f %% at %d processes)"
             % (tab, med, [round(x, 2) for x in app], hard, n))
        if n < QUIET_PROCS:
            t.ok(med < LIMIT, "%s tab on a quiet machine: %.2f %% (limit %.1f %%)" % (tab, med, LIMIT))
        else:
            print("NOTE %s tab: %d processes, quiet-machine limit %.1f %% not applied (window %.2f %%)"
                  % (tab, n, LIMIT, med))
    with open("/proc/%d/status" % p.pid) as f:
        rss = [int(l.split()[1]) for l in f if l.startswith("VmRSS")][0] // 1024
    results["rss_mb"] = rss
    t.ok(rss < 160, "memory held: %d MB" % rss)
    st = status()
    results["status"] = {k: st.get(k) for k in ("last_tick_ms", "costs", "ticks")}
    print("MEASURED " + json.dumps(results))
    ask("QUIT")
    p.wait(10)
    t.eq(p.returncode, 0, "Quit ends the program cleanly")
finally:
    if p.poll() is None:
        p.kill()
        p.wait()
sys.exit(t.finish())
