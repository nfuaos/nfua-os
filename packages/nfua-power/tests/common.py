"""Shared parts of the suites. Every suite runs INSIDE nfua_hidden: private Xvfb, private session
bus (which also serves as the "system bus" of the stand-in logind), throwaway HOME, stand-in
programs from tests/bin first on PATH."""

import json
import os
import signal
import subprocess
import sys
import time

TESTS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)

W = os.environ["W"]
assert os.environ.get("NFUA_COMMON_HIDDEN") == "1", "run inside nfua_hidden"
assert os.environ.get("DISPLAY") not in (":0", ":0.0", "", None)
os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = os.environ["DBUS_SESSION_BUS_ADDRESS"]      # stand-in logind's bus
os.environ["PATH"] = os.path.join(TESTS, "bin") + ":" + os.environ["PATH"]
os.environ.setdefault("NFUA_POWER_KEY_DEVICES", "xtest keyboard")
os.environ["NFUA_POWER_TEST_PRESS"] = "1"

import power  # noqa: E402,F401  (puts nfua_common on the path)
from nfua_common.testing.check import Checks  # noqa: E402

CALLS = os.path.join(W, "calls.log")
LOGIND = os.path.join(W, "logind.log")
RUN = [sys.executable, os.path.join(ROOT, "run.py")]
procs = []


def read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


def calls():
    return [line for line in read(CALLS).splitlines() if line]


def clear_calls():
    open(CALLS, "w").close()


def wait(cond, seconds=5.0, step=0.05):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        v = cond()
        if v:
            return v
        time.sleep(step)
    return cond()


def logind(*args):
    """Start the stand-in logind; returns its Popen (stopped by stop())."""
    before = read(LOGIND).count("ready")
    p = subprocess.Popen([sys.executable, os.path.join(TESTS, "fakelogind.py")] + list(args),
                         stderr=subprocess.DEVNULL)
    procs.append(p)
    if not wait(lambda: read(LOGIND).count("ready") > before, 5):
        raise SystemExit("stand-in logind did not start")
    return p


UPOWER = os.path.join(W, "upower.log")


def upower(*args):
    """Start the stand-in UPower (--laptop [--on-battery] [--percent N]); stopped by stop()."""
    before = read(UPOWER).count("ready")
    p = subprocess.Popen([sys.executable, os.path.join(TESTS, "fakeupower.py")] + list(args),
                         stderr=subprocess.DEVNULL)
    procs.append(p)
    if not wait(lambda: read(UPOWER).count("ready") > before, 5):
        raise SystemExit("stand-in UPower did not start")
    return p


def up_set(which, **values):
    """Change the stand-in UPower ("manager": LidIsClosed / OnBattery / LidIsPresent;
    "display": Percentage / State / IsPresent / Type)."""
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib
    sig = {"LidIsPresent": "b", "LidIsClosed": "b", "OnBattery": "b", "IsPresent": "b", "Type": "u",
           "Percentage": "d", "State": "u", "TimeToEmpty": "x", "WarningLevel": "u"}
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    bus.call_sync("org.freedesktop.UPower", "/org/freedesktop/UPower", "io.github.nfuaos.Test", "Set",
                  GLib.Variant("(sa{sv})", (which, {k: GLib.Variant(sig[k], v) for k, v in values.items()})),
                  None, Gio.DBusCallFlags.NONE, 2000, None)


def daemon(env=None, log="daemon.log"):
    e = dict(os.environ, **(env or {}))
    p = subprocess.Popen(RUN + ["--daemon"], env=e, stdout=subprocess.DEVNULL,
                         stderr=open(os.path.join(W, log), "a"))
    procs.append(p)
    import power
    if not wait(lambda: power.keys_holder(power.inhibitors(), power.WHO) == p.pid, 8):
        raise SystemExit("handler did not take the inhibitor; log:\n" + read(os.path.join(W, log)))
    wait(lambda: power.daemon_status(timeout=0.5), 5)
    return p


def cli(*args, env=None):
    r = subprocess.run(RUN + list(args), capture_output=True, text=True, timeout=30,
                       env=dict(os.environ, **(env or {})))
    return r.returncode, r.stdout, r.stderr


def status():
    rc, out, err = cli("--status")
    return json.loads(out)


def key(name):
    subprocess.run([sys.executable, "-m", "nfua_common.testing.keys", "press", name], check=False,
                   capture_output=True)


def stop(p, sig=signal.SIGTERM):
    if p.poll() is None:
        p.send_signal(sig)
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def stop_all():
    for p in reversed(procs):
        stop(p)
    procs.clear()


def ctx_switches(pid):
    """Voluntary + involuntary context switches of every thread of pid."""
    n = 0
    for t in os.listdir("/proc/%d/task" % pid):
        for line in read("/proc/%d/task/%s/status" % (pid, t)).splitlines():
            if line.startswith(("voluntary_ctxt_switches", "nonvoluntary_ctxt_switches")):
                n += int(line.split()[1])
    return n
