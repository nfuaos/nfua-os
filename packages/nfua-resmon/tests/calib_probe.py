"""Calibration probe for perf_test.py: the program's own data part (Sampler.tick with one tab's
`want`), once a second like the window's timer, in a separate process without any GUI. Its CPU
time, taken in the same seconds as the window's, is what the data costs at this moment (the
number of processes and the load of the machine both included); the window minus the probe is
the GUI's own cost. Ends when its stdin closes."""
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
from nfua_resmon.sampler import Sampler   # noqa: E402

want = tuple(w for w in sys.argv[1].split(",") if w)
stop = threading.Event()
threading.Thread(target=lambda: (sys.stdin.read(), stop.set()), daemon=True).start()
s = Sampler()
nxt = time.monotonic()
while not stop.is_set():
    s.tick(want)
    nxt += 1.0
    stop.wait(max(0.0, nxt - time.monotonic()))
