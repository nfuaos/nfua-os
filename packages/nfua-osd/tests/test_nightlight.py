#!/usr/bin/env python3
"""Night light on the harness's private hidden screen (:100+): ramps warm up and come back
EXACTLY on off / --quit / SIGTERM / SIGKILL (+ --restore); a ramp set by someone else is
adopted; schedule maths with no screen."""

import datetime
import json
import os
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import common as c  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

import nightlight as nl  # noqa: E402
import wire  # noqa: E402

t = Checks("nfua-osd nightlight")
disp = os.environ.get("DISPLAY", "")
assert disp.lstrip(":").split(".")[0].isdigit() and int(disp.lstrip(":").split(".")[0]) >= 100, \
    "hidden screens :100 and up only"

print("==", "colour and schedule (pure)")
t.eq(nl.whitepoint(6500), (1.0, 1.0, 1.0), "6500 K = neutral")
r, g, b = nl.whitepoint(nl.temperature(50))
t.ok(r == 1.0 and 0.6 < g < 0.95 and 0.3 < b < g, "strength 50: red kept, green lower, blue lowest")
t.ok(nl.whitepoint(2000)[2] < nl.whitepoint(4000)[2], "stronger = less blue")
t.eq(nl.warm({"r": [0, 65535], "g": [0, 65535], "b": [0, 65535]}, (1, 0.5, 0.25)),
     {"r": [0, 65535], "g": [0, 32768], "b": [0, 16384]}, "gains scale the original ramp")
S = dict(wire.settings(), nightlight_schedule="hours", nightlight_from="21:00", nightlight_to="07:00")
D = datetime.datetime
t.eq(nl.scheduled(S, D(2026, 11, 20, 22, 0)), (True, D(2026, 11, 21, 7, 0)), "22:00: on until 07:00")
t.eq(nl.scheduled(S, D(2026, 11, 20, 6, 0)), (True, D(2026, 11, 20, 7, 0)), "06:00: on until 07:00")
t.eq(nl.scheduled(S, D(2026, 11, 20, 12, 0)), (False, D(2026, 11, 20, 21, 0)), "noon: off until 21:00")
S2 = dict(S, nightlight_from="13:00", nightlight_to="15:00")
t.eq(nl.scheduled(S2, D(2026, 11, 20, 14, 0))[0], True, "a same-day window")
rise, sset = nl.sun_times(50.45, 30.52, datetime.date(2026, 6, 21))
t.ok(3 * 60 < rise < 6 * 60 and 20 * 60 < sset < 22 * 60, "Kyiv midsummer: sunrise %d, sunset %d" % (rise, sset))
t.eq(nl.sun_times(78.0, 15.0, datetime.date(2026, 6, 21)), None, "polar day: None")
SS = dict(S, nightlight_schedule="sunset", nightlight_lat="", nightlight_lon="")
t.eq(nl.window(SS, datetime.date(2026, 11, 20)), (21 * 60, 7 * 60), "sunset without a place: the hours")
st = {"on": True, "until": D(2026, 11, 20, 21, 0).timestamp()}
t.eq(nl.wanted(S, D(2026, 11, 20, 12, 0), st)[:2], (True, "manual"), "on now at noon holds ...")
t.eq(nl.wanted(S, D(2026, 11, 20, 22, 0), st)[:2], (True, "schedule"), "... until the schedule takes over")
t.eq(nl.wanted(dict(S, nightlight_schedule="off"), D(2026, 11, 20, 12, 0), {})[:2], (False, "off"), "schedule off: off")

print("==", "the hidden screen's ramps")
xg = nl.XGamma()
crtcs = xg.crtcs()
t.ok(crtcs, "the hidden screen has a CRTC with a gamma ramp: %s" % crtcs)
if not crtcs:
    sys.exit(t.finish())
C, N = crtcs[0]
# a non-identity original (calibrated look) must come back bit for bit
orig = {k: [min(65535, int((i / (N - 1)) ** 0.9 * 65535) + o) for i in range(N)]
        for k, o in (("r", 0), ("g", 3), ("b", 7))}
xg.set(C, orig)
xg.sync()
t.eq(xg.get(C), orig, "a custom original ramp is in place")


def ramp():
    return xg.get(C)


def run_d():
    p = subprocess.Popen([sys.executable, os.path.join(c.ROOT, "run.py"), "nightlight", "--daemon"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    t.ok(c.wait(lambda: nl.ask("PING") is not None, 5), "daemon up (pid %d)" % p.pid)
    return p


def status():
    return json.loads(c.run("nightlight", "status", "--json")[1])


c.run("--set", "nightlight_fade_ms=0", "nightlight_strength=50", "nightlight_schedule=off")
t.eq(status()["running"], False, "status with no daemon: not running")
rc, out, err = c.run("nightlight", "on")
t.eq(rc, 0, "nightlight on: starts the daemon")
t.ok(c.wait(lambda: ramp() != orig, 5), "the ramp warmed")
w = ramp()
t.ok(w["r"] == orig["r"] and w["b"][-1] < w["g"][-1] < orig["g"][-1], "red kept, blue < green < before")
t.ok(os.path.exists(nl.ramps_file()), "originals saved in the crash file while warm")
s = status()
t.eq((s["running"], s["on"], s["why"], s["level"]), (True, True, "manual", 1.0), "status: on (manual), full")
c.run("--set", "nightlight_strength=100")
t.ok(c.wait(lambda: ramp()["b"][-1] < w["b"][-1], 5), "strength 100: bluer channel lower at once")
c.run("nightlight", "off")
t.ok(c.wait(lambda: ramp() == orig, 5), "off: the original ramp EXACTLY")
t.ok(not os.path.exists(nl.ramps_file()), "crash file gone when neutral")
c.run("nightlight", "toggle")
t.ok(c.wait(lambda: ramp() != orig, 5), "toggle: on again")

print("==", "someone else's ramp")
t.ok(c.wait(lambda: status()["level"] == 1.0, 5), "settled")
time.sleep(1.2)
other = {k: [v // 2 for v in orig[k]] for k in "rgb"}
xg.set(C, other)
xg.sync()
xg.sync()
c.run("--set", "nightlight_strength=60")              # wakes a check
t.ok(c.wait(lambda: ramp()["r"] == other["r"] and ramp()["b"] != other["b"], 5),
     "a ramp set elsewhere is the new original, warmth on top")
c.run("nightlight", "off")
t.ok(c.wait(lambda: ramp() == other, 5), "off: back to that ramp exactly")
xg.set(C, orig)
xg.sync()
c.run("--set", "nightlight_strength=50")
c.wait(lambda: False, 0.5)

print("==", "fade")
c.run("--set", "nightlight_fade_ms=1500")
c.run("nightlight", "on")
time.sleep(0.5)
mid = ramp()
t.ok(orig["b"][-1] > mid["b"][-1] > 0, "half way through the fade: partly warm")
t.ok(c.wait(lambda: status()["level"] == 1.0, 5), "fade ends at full strength")
c.run("--set", "nightlight_fade_ms=0")

print("==", "idle cost (Wave B2 G7)")
# `nfua-shell --doctor` judges a resident by its main thread's voluntary context switches in 10 s of
# quiet (limit 5). The daemon used to stat its two files once a second (10 in 10 s) and rewrite the
# crash file with every fade frame (~30 a second).
import ctypes  # noqa: E402
import struct  # noqa: E402


def main_wakes(pid, secs):
    def vol():
        with open("/proc/%d/task/%d/status" % (pid, pid)) as f:
            for line in f:
                if line.startswith("voluntary_ctxt_switches"):
                    return int(line.split()[1])
        return 0
    a = vol()
    time.sleep(secs)
    return vol() - a


class Writes:
    """Counts finished writes / renames of one file name (inotify on its folder)."""

    def __init__(self, path):
        self.libc = ctypes.CDLL(None, use_errno=True)
        self.fd = self.libc.inotify_init1(os.O_NONBLOCK)
        self.name = os.fsencode(os.path.basename(path))
        self.libc.inotify_add_watch(self.fd, os.fsencode(os.path.dirname(path)), 0x8 | 0x80)
        self.n = 0

    def count(self):
        while True:
            try:
                data = os.read(self.fd, 65536)
            except BlockingIOError:
                return self.n
            at = 0
            while at + 16 <= len(data):
                _wd, _mask, _c, ln = struct.unpack_from("iIII", data, at)
                if data[at + 16:at + 16 + ln].rstrip(b"\0") == self.name:
                    self.n += 1
                at += 16 + ln


c.run("--set", "nightlight_fade_ms=0", "nightlight_strength=50")
c.run("nightlight", "off")
t.ok(c.wait(lambda: ramp() == orig and status()["level"] == 0, 5), "off and settled")
pid = status()["pid"]
time.sleep(1.5)
n = main_wakes(pid, 10)
print("info: night light off, idle: %d main-thread wake-ups in 10 s" % n)
t.ok(n <= 5, "idle (off): %d wake-ups in 10 s (limit 5)" % n)
c.run("nightlight", "on")
t.ok(c.wait(lambda: status()["level"] == 1.0, 5), "on and settled")
time.sleep(1.5)
n = main_wakes(pid, 10)
print("info: night light on, idle: %d main-thread wake-ups in 10 s" % n)
t.ok(n <= 5, "idle (on): %d wake-ups in 10 s (limit 5)" % n)
c.run("nightlight", "off")
t.ok(c.wait(lambda: status()["level"] == 0, 5), "off again")
c.run("--set", "nightlight_fade_ms=1000")
wr = Writes(nl.ramps_file())
p0 = status().get("paints", 0)
c.run("nightlight", "on")
t.ok(c.wait(lambda: status()["level"] == 1.0, 5), "a 1 s fade to full strength")
k = wr.count()
paints = status().get("paints", 0) - p0
print("info: 1 s fade: %d crash-file writes, %d ramp paints" % (k, paints))
t.ok(1 <= k <= 2, "the crash file is written once per fade, not per frame (%d writes)" % k)
t.ok(paints >= 10, "the fade itself stays smooth (%d ramp paints in 1 s)" % paints)
t.ok(os.path.exists(nl.ramps_file()), "the crash file is there while warm")
# a slider drag: many settings writes in a row are one paint once they settle
from nfua_common import config  # noqa: E402
p0 = status().get("paints", 0)
for v in range(51, 71):
    config.merge_write(wire.config_file(), {"nightlight_strength": v})
    time.sleep(0.005)
t.ok(c.wait(lambda: status()["strength"] == 70, 3), "the last strength applies")
time.sleep(0.3)
paints = status().get("paints", 0) - p0
t.ok(1 <= paints <= 4, "20 quick strength writes: %d paints (they settle first)" % paints)
c.run("--set", "nightlight_fade_ms=0", "nightlight_strength=50")
t.ok(c.wait(lambda: status()["strength"] == 50 and status()["level"] == 1.0, 5), "back to strength 50, still on")
# the schedule's next change comes from a wall-clock timer, not a once-a-second look
c.run("nightlight", "off")
c.wait(lambda: status()["level"] == 0, 5)
# The wait always spans the daemon's 30 s ramp check after the --set below: that check is skipped
# while off (before 2026-11-27 evening it was one select() wake-up + 3 X round trips = 4, so this
# check passed or failed by the second of the minute it started at). At least CHECK_S + 5 s ahead.
nxt_ts = (int(time.time()) // 60 + 1) * 60
if nxt_ts - time.time() < nl.CHECK_S + 5:
    nxt_ts += 60
nxt = datetime.datetime.fromtimestamp(nxt_ts)
t_set = time.time()
os.unlink(nl.state_file())                      # no "on / off now": the schedule alone
c.run("--set", "nightlight_schedule=hours", "nightlight_from=%s" % nxt.strftime("%H:%M"),
      "nightlight_to=%s" % (nxt + datetime.timedelta(hours=2)).strftime("%H:%M"))
t.ok(c.wait(lambda: status()["schedule"] == "hours" and status()["on"] is False, 3), "schedule: starts at %s" % nxt)
time.sleep(0.5)
secs = nxt.timestamp() - time.time() - 1.0
t.ok(time.time() + secs - t_set > nl.CHECK_S + 1, "the wait (%.1f s) spans the 30 s ramp check" % secs)
n = main_wakes(pid, max(0.5, secs))
print("info: off, waiting %.1f s for the schedule: %d main-thread wake-ups" % (secs, n))
t.ok(n <= 3, "waiting for the schedule: %d wake-ups (no 1 s look, no ramp check while off)" % n)
t.ok(c.wait(lambda: status()["level"] == 1.0, 4), "warm at the scheduled minute (%s)" % datetime.datetime.now().time())
c.run("--set", "nightlight_schedule=off", "nightlight_from=21:00", "nightlight_to=07:00")
c.run("nightlight", "on")
t.ok(c.wait(lambda: status()["level"] == 1.0 and status()["why"] == "manual", 5), "schedule off, on again")

print("==", "ending")
r = c.run("nightlight", "--quit")
t.ok(c.wait(lambda: ramp() == orig, 5), "--quit: original ramp exactly")
p = run_d()                                             # state still 'on'
t.ok(c.wait(lambda: ramp() != orig, 5), "a fresh start follows the saved 'on'")
p.send_signal(signal.SIGTERM)
p.wait(5)
t.eq(ramp(), orig, "SIGTERM: original ramp exactly")
p = run_d()
t.ok(c.wait(lambda: ramp() != orig, 5), "warm again")
p.kill()
p.wait(5)
t.ok(ramp() != orig and os.path.exists(nl.ramps_file()), "SIGKILL leaves warmth + the crash file")
rc, out, err = c.run("nightlight", "--restore")
t.eq((rc, ramp()), (0, orig), "--restore: original ramp exactly")
c.run("nightlight", "on")
t.ok(c.wait(lambda: ramp() != orig, 5), "on")
c.run("nightlight", "--quit")
p = run_d()                     # killed copy case: start restores first, then follows state
p.kill(); p.wait(5)
p = run_d()
t.ok(c.wait(lambda: status()["on"], 5), "a start after a SIGKILL")
c.run("nightlight", "off")
t.ok(c.wait(lambda: ramp() == orig, 5), "... still ends on the true original (not the warm one)")
c.run("nightlight", "--quit")
t.eq(c.run("nightlight", "sideways")[0], 2, "unknown word: exit 2")
xg.close()
sys.exit(t.finish())
