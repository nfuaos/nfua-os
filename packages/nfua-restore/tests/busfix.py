"""A private dbus-daemon (no service folders: nothing is ever activated on it) with the stand-in helper.
f = busfix.start(fx); f.address; f.polkit(create="no"); f.polkit_calls(); f.stop()
# nfua-harness: exempt (imported by the tests)"""

import atexit
import json
import os
import signal
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
BUS_CONF = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>nfua-restore-test</type>
  <listen>unix:path=%s</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow user="*"/>
    <allow own="*"/>
    <allow send_destination="*" eavesdrop="true"/>
    <allow receive_sender="*"/>
    <allow eavesdrop="true"/>
  </policy>
</busconfig>
"""


class Fixture:
    def __init__(self, fx, idle=3600, name="bus", env=None):
        self.fx = fx
        self.folder = fx.folder
        sock = os.path.join(fx.folder, name)
        conf = os.path.join(fx.folder, name + ".conf")
        with open(conf, "w") as f:
            f.write(BUS_CONF % sock)
        run = os.path.join(fx.folder, name + "-run")
        os.makedirs(run, mode=0o700, exist_ok=True)
        self.errlog = open(os.path.join(fx.folder, name + "-stderr.log"), "a")
        atexit.register(self.stop)                  # never leave the private bus behind (a crashed test)
        self.bus = subprocess.Popen(["dbus-daemon", "--config-file=" + conf, "--nofork", "--nopidfile",
                                     "--print-address=1"], stdout=subprocess.PIPE, stderr=self.errlog, text=True,
                                    env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "XDG_RUNTIME_DIR": run})
        self.address = self.bus.stdout.readline().strip()
        e = fx.env(NFUA_TEST_DISK="1000,600")
        e.update(env or {})
        self.svc = subprocess.Popen([sys.executable, os.path.join(HERE, "svc_main.py"), "--bus", self.address,
                                     "--root", fx.root, "--proc", fx.proc, "--folder", fx.folder,
                                     "--stop-pid", str(os.getpid()), "--idle", str(idle)],
                                    stdout=subprocess.PIPE, stderr=self.errlog, text=True, env=e)
        line = self.svc.stdout.readline().strip()
        if not line.startswith("READY"):
            self.stop()
            raise RuntimeError("stand-in helper did not start: %r" % line)

    def polkit(self, **kw):
        with open(os.path.join(self.folder, "polkit.json"), "w") as f:
            json.dump(kw, f)

    def polkit_calls(self):
        try:
            with open(os.path.join(self.folder, "polkit-calls.jsonl")) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def log(self):
        try:
            with open(os.path.join(self.fx.root, "var/lib/nfua-restore/changes.log")) as f:
                return f.read()
        except OSError:
            return ""

    def stop(self):
        for p in (getattr(self, "svc", None), getattr(self, "bus", None)):
            if p is not None and p.poll() is None:
                p.send_signal(signal.SIGTERM)
                try:
                    p.wait(5)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()


def start(fx, **kw):
    return Fixture(fx, **kw)
