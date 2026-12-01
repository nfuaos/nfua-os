"""The battery charge-limit helper for tests: a fake root (fake sysfs files, ROOT/FAKE-ROOT marker), a private
dbus-daemon and the helper's code on it (tests/chargelimit_svc.py) with a stand-in polkit. Never the system bus,
never the real /.

    world(root, kind="standard", batteries=1, value=100, start=None)
        kind "standard": BAT0.. with charge_control_end_threshold; "vendor": only the vendor driver's
        battery_care_limit; "both": the two; None: a battery without any limit file
    b = start(root); b.address; b.polkit("no"); b.polkit_calls(); b.stop()
"""
import json
import os
import signal
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "service"))
import chargelimit_helper as ch  # noqa: E402
sys.path.pop(0)
import gpufix  # noqa: E402  (the private bus configuration)


def _w(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode)


def end_file(root, n=0):
    return os.path.join(root, ch.PS.lstrip("/"), "BAT%d" % n, ch.STANDARD)


def vendor_file(root):
    return os.path.join(root, ch.VENDOR.lstrip("/"))


def world(root, kind="standard", batteries=1, value=100, start=None):
    _w(os.path.join(root, "FAKE-ROOT"), "a test's fake root\n")
    ps = os.path.join(root, ch.PS.lstrip("/"))
    for n in range(batteries):
        _w(os.path.join(ps, "BAT%d" % n, "type"), "Battery\n")
        _w(os.path.join(ps, "BAT%d" % n, "capacity"), "70\n")
        if kind in ("standard", "both"):
            _w(end_file(root, n), "%d\n" % value)
            if start is not None:
                _w(os.path.join(ps, "BAT%d" % n, ch.START), "%d\n" % start)
    _w(os.path.join(ps, "AC", "type"), "Mains\n")
    _w(os.path.join(ps, "mouse_battery_0", "type"), "Battery\n")          # a mouse's battery with a limit file:
    _w(os.path.join(ps, "mouse_battery_0", "scope"), "Device\n")          # never the computer's
    _w(os.path.join(ps, "mouse_battery_0", ch.STANDARD), "100\n")
    if kind in ("vendor", "both"):
        _w(vendor_file(root), "%d\n" % value)
    return root


def read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


class Bus:
    def __init__(self, root, idle=3600):
        self.root = root
        sock = os.path.join(root, "bus")
        conf = os.path.join(root, "bus.conf")
        _w(conf, gpufix.BUS_CONF.replace("nfua-settings-gpu-test", "nfua-settings-charge-test") % sock)
        self.bus = subprocess.Popen(["dbus-daemon", "--config-file=" + conf, "--nofork", "--nopidfile",
                                     "--print-address=1"], stdout=subprocess.PIPE, text=True,
                                    env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")})
        self.address = self.bus.stdout.readline().strip()
        self.svc = subprocess.Popen([sys.executable, os.path.join(HERE, "chargelimit_svc.py"), "--bus", self.address,
                                     "--root", root, "--stop-pid", str(os.getpid()), "--idle", str(idle)],
                                    stdout=subprocess.PIPE, text=True)
        line = self.svc.stdout.readline().strip()
        if not line.startswith("READY"):
            self.stop()
            raise RuntimeError("stand-in helper did not start: %r" % line)

    def polkit(self, verdict, wait=0):
        _w(os.path.join(self.root, "polkit.json"), json.dumps({"set-limit": verdict, "wait": wait}))

    def polkit_calls(self):
        try:
            with open(os.path.join(self.root, "polkit-calls.jsonl")) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def stop(self):
        for p in (self.svc, self.bus):
            if p.poll() is None:
                p.send_signal(signal.SIGTERM)
                try:
                    p.wait(5)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()


def start(root, **kw):
    return Bus(root, **kw)
