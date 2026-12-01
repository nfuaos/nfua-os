#!/usr/bin/env python3
"""Idle wake-ups while the window is not looked at (Wave B2 G6):

  * the tray copy (window hidden, or minimised: the same demand path; tray icon on) reads once every 2 s
    (Core::kTrayHiddenMs == 2000), not at the update speed (1 s): fewer wake-ups of the sampler thread and
    of the main thread (doctor's count); showing the window reads at once and goes back to the update speed
  * the GPU monitor thread does not wake every 20 s for ever when it has no helper to let go of (a
    computer without an NVIDIA GPU never asks it anything)

Counted on a stand-in GPU tree with one AMD card ($NFUA_GPU_ROOT; no NVIDIA, no NVML), on the test's
private X screen and bus."""
import os
import re
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *  # noqa: E402,F403
from test_gpu import tree  # noqa: E402


def switches(pid, tid):
    with open(f"/proc/{pid}/task/{tid}/status") as f:
        return int(re.search(r"voluntary_ctxt_switches:\s+(\d+)", f.read())[1])


def thread(pid, name):
    for t in os.listdir(f"/proc/{pid}/task"):
        try:
            with open(f"/proc/{pid}/task/{t}/comm") as f:
                if f.read().strip() == name:
                    return int(t)
        except OSError:
            pass
    return None


def wakeups(pid, seconds, names):
    """Voluntary context switches over SECONDS: of each named thread, and the main thread's own (minus Qt's
    X event thread, as nfua-shell --doctor counts them)."""
    tids = {n: thread(pid, n) for n in names + ["QXcbEventQueue"]}
    a = {n: switches(pid, t) for n, t in tids.items() if t}
    m0 = switches(pid, pid)
    time.sleep(seconds)
    b = {n: switches(pid, t) for n, t in tids.items() if t}
    m1 = switches(pid, pid)
    out = {n: b[n] - a[n] for n in a}
    out["main"] = max(0, (m1 - m0) - out.get("QXcbEventQueue", 0))
    return out


def main():
    base = tempfile.mkdtemp(prefix="w10tm-idle.")
    root = tree(base, "amd", "idle-amd")
    s = Session(extra_env={"NFUA_GPU_ROOT": root})
    try:
        s.start()
        pid = s.app.pid
        s.client("--set", "appHistory", "false")       # no once-a-minute App history tick inside the counted time
        s.tm("probe", "0")                                # the test build's stall probe (4 ms timer) off: counted alone
        check("the GPU monitor's thread is named (gpu)", thread(pid, "gpu") is not None, sorted(
            open(f"/proc/{pid}/task/{t}/comm").read().strip() for t in os.listdir(f"/proc/{pid}/task")))
        check("the sampler's thread is named (sampler)", thread(pid, "sampler") is not None)
        d = s.dump()
        check("open window: the sampler reads at the update speed (1 s)", d.get("tickMs") == 1000, d.get("tickMs"))

        # ---- tray copy: hidden with the tray icon on (default on missing config)
        check("fresh start: tray icon is on by default", s.dump().get("tray") is True, s.dump().get("tray"))
        s.client("--hide")
        hidden = wait_for(lambda: s.dump().get("tickMs") == 2000 and not s.dump().get("visible"), 4)
        check("tray icon on, window hidden: one reading every 2 s (kTrayHiddenMs == 2000)", hidden, s.dump().get("tickMs"))
        st = s.client("--status")[1]
        check("--status reports the interval", '"tickMs": 2000' in st or '"tickMs":2000' in st, st[:300])
        time.sleep(1.5)
        # the smallest of three 10 s windows, as nfua-shell --doctor counts (a busy machine adds X traffic)
        ws = [wakeups(pid, 10, ["sampler", "gpu"]) for _ in range(3)]
        w = {k: min(x.get(k, 99) for x in ws) for k in ws[0]}
        print(f"   tray copy, hidden, 10 s: sampler {w.get('sampler')}, main (own) {w['main']}, gpu {w.get('gpu')} wake-ups")
        check("tray copy hidden: the sampler wakes at most 6 times in 10 s (was ~10 at 1 s)", w.get("sampler", 99) <= 6, w)
        check("tray copy hidden: at most 7 own wake-ups of the main thread in 10 s", w["main"] <= 7, w)
        tip = s.dump().get("trayTip", "")
        check("tray copy hidden: the tooltip still has the load", "CPU" in tip and "Memory" in tip, tip)

        # ---- shown again: read at once, back to the update speed
        before = s.dump()["stats"]["snapshotMs"]
        t0 = time.monotonic()
        s.client("--show")
        fresh = wait_for(lambda: s.dump()["stats"]["snapshotMs"] != before, 2, 0.02)
        took = time.monotonic() - t0
        check("shown again: a fresh reading at once (under 1 s)", fresh and took < 1.0, took)
        check("shown again: the update speed again", wait_for(lambda: s.dump().get("tickMs") == 1000, 2), s.dump().get("tickMs"))

        # ---- no tray icon, hidden, no App history: nothing ticks at all; the GPU thread sleeps for good
        s.tm("option", "trayIcon", 0)
        s.client("--hide")
        wait_for(lambda: s.dump().get("tickMs") == 0, 4)
        check("hidden without tray icon or App history: the sampler stops", s.dump().get("tickMs") == 0, s.dump().get("tickMs"))
        time.sleep(1.0)
        w = wakeups(pid, 25, ["sampler", "gpu"])
        print(f"   hidden, no tray, 25 s: sampler {w.get('sampler')}, main (own) {w['main']}, gpu {w.get('gpu')} wake-ups")
        check("no NVIDIA GPU: the GPU monitor thread never wakes (was every 20 s)", w.get("gpu") == 0, w)
        check("hidden: the sampler thread does not wake", w.get("sampler", 99) == 0, w)
        s.client("--show")
    finally:
        s.close()
        if base.startswith(tempfile.gettempdir() + "/w10tm-idle."):
            import shutil
            shutil.rmtree(base, ignore_errors=True)
    return summary("idle")


if __name__ == "__main__":
    sys.exit(main())
