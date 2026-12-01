#!/usr/bin/env python3
"""The watcher's cost on stand-ins (NFUA_GAMEMODE_TEST_ROOT = this pid): a tick with nothing new
reads one stat line per process and looks at no thread's CPU mask; a new process is placed on
the next tick; a full pass comes back every FULL_EVERY ticks; the time per tick is printed."""
import os, signal, subprocess, sys, time
HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (finds the shared library)
from nfua_common.testing import require_harness, check
require_harness()

t = check.Checks("watch")
W = os.environ.get("W") or os.environ["HOME"]
os.environ["NFUA_GAMEMODE_LOGS"] = os.path.join(W, "logs")
os.environ["NFUA_GAMEMODE_TEST_ROOT"] = str(os.getpid())
BIN = os.path.join(W, "bin")
os.makedirs(BIN, exist_ok=True)
with open(os.path.join(BIN, "pactl"), "w") as f:
    f.write("#!/bin/sh\necho '[]'\n")
os.chmod(os.path.join(BIN, "pactl"), 0o755)
os.environ["PATH"] = BIN + os.pathsep + os.environ["PATH"]
import core  # noqa: E402

kids = []
# 30 stand-ins with 8 threads each, and a game
THREADS = "import threading, time\nfor _ in range(7): threading.Thread(target=time.sleep, args=(600,), daemon=True).start()\ntime.sleep(600)\n"
for _ in range(30):
    kids.append(subprocess.Popen([sys.executable, "-c", THREADS]))
game = subprocess.Popen([sys.executable, "-c", THREADS], env=dict(os.environ, SteamGameId="730"))
kids.append(game)
time.sleep(1.0)
S = dict(core.DEFAULTS, cpu_mode="auto")
if not core.cpu_choice(S).split:
    S = dict(S, cpu_mode="manual", manual_game={core.cpu_choice(S).layout.machine_key(): [0]})
r = core.on(S)
t.ok(r.get("on"), "on with the split", r)
nprocs = len(core.processes())
time.sleep(core.YOUNG_S + 0.5)              # the stand-ins are no longer "young"
nuser = sum(1 for n in os.listdir("/proc") if n.isdigit() and os.path.exists("/proc/" + n)
            and os.stat("/proc/" + n).st_uid == os.getuid())
core.tick(full=True)


def cost(**kw):
    core.STATS.update(reads=0, affinity=0)
    t0 = time.perf_counter()
    core.tick(**kw)
    return core.STATS["reads"], core.STATS["affinity"], (time.perf_counter() - t0) * 1000


reads, aff, ms = cost(full=False)
print("steady tick: %d reads, %d mask reads, %.1f ms (%d processes of the user, %d of the test)" % (reads, aff, ms, nuser, nprocs))
core.STATS.update(reads=0)
core.processes()                                   # the same scan without the cache
plain = core.STATS["reads"]
print("uncached scan: %d reads" % plain)
t.ok(reads * 2 < plain, "a quiet tick costs less than half of a scan without the cache", (reads, plain))
t.eq(aff, 0, "a quiet tick looks at no thread's CPU mask")
freads, faff, fms = cost(full=True)
print("full tick: %d reads, %d mask reads, %.1f ms" % (freads, faff, fms))
t.ok(faff >= 8 * 30, "a full pass looks at every thread", faff)
core.tick(full=False)
new = subprocess.Popen([sys.executable, "-c", THREADS])
kids.append(new)
time.sleep(0.5)
reads, aff, ms = cost(full=False)
t.ok(8 <= aff <= 20, "a new process: only its threads are looked at", aff)
t.eq(set(os.sched_getaffinity(new.pid)), core.cpu_choice(S).rest, "...and it is placed on the background")
n = core.FULL_EVERY - (core._TICKS["n"] % core.FULL_EVERY)
for _ in range(n - 1):
    core.tick()
core.STATS.update(affinity=0)
core.tick()
t.ok(core.STATS["affinity"] >= 8 * 30, "every FULL_EVERY ticks a full pass", core.STATS["affinity"])
os.sched_setaffinity(kids[0].pid, core.ALL_CPUS)          # an app moved itself back
for _ in range(core.FULL_EVERY):
    core.tick()
t.eq(set(os.sched_getaffinity(kids[0].pid)), core.cpu_choice(S).rest, "the full pass puts it back")
core.off()
for k in kids:
    k.kill()
sys.exit(t.finish())
