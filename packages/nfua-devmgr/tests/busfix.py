"""A private dbus-daemon (no service directories: nothing is ever activated on it) with the stand-in
helper on it. f = busfix.start(root); f.address; f.polkit(change="no"); f.polkit_calls(); f.stop()"""

import json
import os
import signal
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
BUS_CONF = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>nfua-devmgr-test</type>
  <listen>unix:path=%s</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow user="*"/>
    <allow own="*"/>
    <allow send_destination="*" eavesdrop="true"/>
    <allow eavesdrop="true"/>
  </policy>
</busconfig>
"""


class Fixture:
    def __init__(self, root, stop_pid=None, idle=3600):
        self.root = root
        sock = os.path.join(root, "bus")
        conf = os.path.join(root, "bus.conf")
        with open(conf, "w") as f:
            f.write(BUS_CONF % sock)
        self.bus = subprocess.Popen(["dbus-daemon", "--config-file=" + conf, "--nofork", "--nopidfile",
                                     "--print-address=1"], stdout=subprocess.PIPE, text=True,
                                    env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")})
        self.address = self.bus.stdout.readline().strip()
        self.svc = subprocess.Popen([sys.executable, os.path.join(HERE, "svc_main.py"), "--bus", self.address,
                                     "--root", root, "--stop-pid", str(stop_pid or os.getpid()),
                                     "--idle", str(idle)], stdout=subprocess.PIPE, text=True)
        line = self.svc.stdout.readline().strip()
        if not line.startswith("READY"):
            raise RuntimeError("stand-in helper did not start: %r" % line)

    def polkit(self, **kw):
        with open(os.path.join(self.root, "polkit.json"), "w") as f:
            json.dump(kw, f)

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
    return Fixture(root, **kw)
