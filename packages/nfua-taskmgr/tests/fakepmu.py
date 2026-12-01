#!/usr/bin/env python3
"""Stand-in for nfua-taskmgr-gpu-pmu (the cap_perfmon helper that reads an old Intel iGPU's i915 PMU): the
same line protocol, with busy counters that grow at $TM_FAKE_PMU_BUSY of the wall clock for the render
engine (rcs0) and 0 for the copy / video engines. $TM_FAKE_PMU_LOG: one line per start / request
("start SLOT", "pid N", "read", "end").

$TM_FAKE_PMU_MODE (fault cases for the app's side):
  empty   answers "ok" without one engine name, then waits for the end of its input
  die     answers one request, then exits (the app's next request meets a closed pipe)
  linger  as usual, but stays 3 s after the end of its input (shows who ends it)"""
import os
import sys
import time

log = os.environ.get("TM_FAKE_PMU_LOG")
mode = os.environ.get("TM_FAKE_PMU_MODE", "")


def note(text):
    if log:
        with open(log, "a") as f:
            f.write(text + "\n")


if len(sys.argv) != 2:
    print("no usage", flush=True)
    sys.exit(2)
note("start " + sys.argv[1])
note(f"pid {os.getpid()}")
busy = float(os.environ.get("TM_FAKE_PMU_BUSY", "0.5"))
t0 = time.monotonic()
if mode == "empty":
    print("ok", flush=True)
    for _ in sys.stdin:
        pass
    note("end")
    sys.exit(0)
print("ok rcs0 bcs0 vcs0", flush=True)
for _ in sys.stdin:
    t = time.monotonic() - t0
    note("read")
    print(f"{int(t * busy * 1e9)} 0 0", flush=True)
    if mode == "die":
        note("died")
        sys.exit(1)
if mode == "linger":
    time.sleep(3)
note("end")
