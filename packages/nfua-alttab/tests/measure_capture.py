#!/usr/bin/env python3
"""NOT RUN BY THE SUITE: a benchmark (prints timings, no PASS / FAIL); run it by hand.
Measure the thumbnail paths on the hidden screen (run through the shared harness:
   . nfua-common/nfua_common/testing/hidden.sh; nfua_hidden --app nfua-alttab -- python3 tests/measure_capture.py)
plain read of the screen's picture of a window, redirect + read, with 15 big windows.
Xvfb draws in software, so these numbers are an upper bound for the real GPU."""
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
import x as xmod  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 15
SIZE = sys.argv[2] if len(sys.argv) > 2 else "3000x1800"
p = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(__file__), "fakewin.py"), str(N), "--size", SIZE],
                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
xids = []
for line in p.stdout:
    if line.startswith("xid"):
        xids.append(int(line.split()[2]))
    if line.strip() == "ready":
        break
time.sleep(1.5)
X = xmod.X()
frames = [X.frame_of(i) for i in xids]


def ms(f):
    t = time.perf_counter()
    r = f()
    X.sync()
    return (time.perf_counter() - t) * 1000, r


t, _ = ms(lambda: [X.frame_of(i) for i in xids])
print("frame lookup of %d windows: %.2f ms" % (N, t))
top = frames[-1]
t, got = ms(lambda: X.shrink(top, 480, 288))
print("top window, plain read, shrink to 480x288: %.2f ms (%s)" % (t, "ok" if got else "none"))
t, _ = ms(lambda: [X.redirect(f) for f in frames])
print("redirect %d windows: %.2f ms" % (N, t))
time.sleep(0.5)
times = []
for f in frames:
    t, got = ms(lambda: X.shrink(f, 480, 288, named=True))
    times.append(t)
print("redirected read + shrink, per window: min %.2f  avg %.2f  max %.2f ms; all %d: %.1f ms"
      % (min(times), sum(times) / N, max(times), N, sum(times)))
t, _ = ms(lambda: [X.unredirect(f) for f in frames])
print("unredirect %d windows: %.2f ms" % (N, t))
print("X errors:", xmod.X.errors)
p.stdin.write("quit\n")
p.stdin.close()
p.wait(5)
